"""Staff communications, station policy and the durable Hoppie transmission journal."""
from __future__ import annotations

from contextlib import closing
from datetime import date, datetime, timedelta, timezone
import json
import math
import re
import sqlite3
import time
import unicodedata
from uuid import uuid4

from flask import Blueprint, jsonify, request, session
from itsdangerous import BadData, URLSafeTimedSerializer

import hoppie
import hoppie_retention
import site_mode

STATIONS = {"PACLD": "Load Control", "PACOPS": "Operations"}
SOURCES = ("inbox", "outbox", "ops", "printer")
MAX_MESSAGE = 1000
MAX_INBOUND = 2000
MAX_JSON = 8192
REVIEW_LIMIT = 256
OUT_HISTORY = 30 * 86400
MANUAL_DAY_LIMIT = 250


def migrate(con):
    """Extend the reliability journals in the caller's migration transaction."""
    have = {r[1] for r in con.execute("PRAGMA table_info(hoppie_inbox)")}
    if "station" not in have:
        con.execute("ALTER TABLE hoppie_inbox ADD COLUMN station TEXT NOT NULL DEFAULT 'PACLD'")
    if "classification" not in have:
        con.execute("ALTER TABLE hoppie_inbox ADD COLUMN classification TEXT")
    # The reliability build writes the gate with a positional two-column INSERT.
    con.execute("""CREATE TABLE IF NOT EXISTS hoppie_station_policy (
        station TEXT PRIMARY KEY, enabled INTEGER NOT NULL, last_attempt REAL, last_success REAL,
        last_error TEXT, changed_by TEXT, changed_at REAL
    )""")
    con.executemany("INSERT OR IGNORE INTO hoppie_station(station,next_poll_at) VALUES (?,0)", [(station,) for station in STATIONS])
    con.executemany("INSERT OR IGNORE INTO hoppie_station_policy(station,enabled) VALUES (?,?)",
                    [(station, int(station == "PACLD")) for station in STATIONS])
    con.execute("CREATE INDEX IF NOT EXISTS hoppie_inbox_station_status ON hoppie_inbox(station,status,id)")
    con.execute("""CREATE TABLE IF NOT EXISTS hoppie_outbound (
        id TEXT PRIMARY KEY, request_key TEXT UNIQUE NOT NULL, station TEXT NOT NULL, recipient TEXT NOT NULL,
        kind TEXT NOT NULL, body TEXT, created_at REAL NOT NULL, attempt_at REAL, updated_at REAL NOT NULL,
        status TEXT NOT NULL, detail TEXT, actor TEXT, pilot_id TEXT, booking_at REAL, reply_to INTEGER
    )""")
    con.execute("CREATE INDEX IF NOT EXISTS hoppie_outbound_station_status ON hoppie_outbound(station,status,created_at)")
    con.execute("CREATE INDEX IF NOT EXISTS hoppie_outbound_actor_time ON hoppie_outbound(actor,created_at)")
    con.execute("""CREATE TABLE IF NOT EXISTS hoppie_review (
        source TEXT NOT NULL, ref TEXT NOT NULL, actor TEXT NOT NULL, note TEXT, reviewed_at REAL NOT NULL,
        PRIMARY KEY (source, ref)
    )""")


def enabled(con, station):
    row = con.execute("SELECT enabled FROM hoppie_station_policy WHERE station=?", (station,)).fetchone()
    return bool(row and row[0])


def unresolved_outbound_count(con, station):
    return con.execute("""SELECT COUNT(*) FROM hoppie_outbound t WHERE t.station=? AND t.status='unconfirmed'
        AND NOT EXISTS(SELECT 1 FROM hoppie_review r WHERE r.source='outbox' AND r.ref=t.id)""", (station,)).fetchone()[0]


def prune(con, now):
    cutoff = now - OUT_HISTORY
    con.execute("""DELETE FROM hoppie_inbox WHERE status='review' AND EXISTS(
        SELECT 1 FROM hoppie_review r WHERE source='inbox' AND r.ref=CAST(hoppie_inbox.id AS TEXT) AND reviewed_at<?)""", (cutoff,))
    con.execute("""DELETE FROM hoppie_outbound WHERE
        (status IN ('sent','failed') AND updated_at<? AND NOT EXISTS(
            SELECT 1 FROM hoppie_review r WHERE source='outbox' AND r.ref=hoppie_outbound.id AND reviewed_at>=?)) OR EXISTS(
            SELECT 1 FROM hoppie_review r WHERE source='outbox' AND r.ref=hoppie_outbound.id AND reviewed_at<?)""", (cutoff, cutoff, cutoff))
    for station in STATIONS:
        con.execute("""DELETE FROM hoppie_outbound WHERE id IN (SELECT id FROM hoppie_outbound
            WHERE station=? AND actor IS NULL AND status IN ('sent','failed')
            ORDER BY created_at DESC,id DESC LIMIT -1 OFFSET 5000)""", (station,))
        con.execute("""DELETE FROM hoppie_inbox WHERE id IN (SELECT t.id FROM hoppie_inbox t JOIN hoppie_review r
            ON r.source='inbox' AND r.ref=CAST(t.id AS TEXT) WHERE t.station=? AND r.reviewed_at<?
            ORDER BY r.reviewed_at DESC,t.id DESC LIMIT -1 OFFSET 3000)""", (station, now - 86400))
    con.execute("""DELETE FROM hoppie_oooi WHERE status='unconfirmed' AND EXISTS(
        SELECT 1 FROM hoppie_review r WHERE source='ops' AND r.ref=hoppie_oooi.uplink_id AND reviewed_at<?)""", (cutoff,))
    for source, table in (("inbox", "hoppie_inbox"), ("outbox", "hoppie_outbound"), ("ops", "hoppie_oooi")):
        key = "uplink_id" if source == "ops" else "id"
        con.execute(f"""DELETE FROM hoppie_review WHERE source=? AND NOT EXISTS(
            SELECT 1 FROM {table} t WHERE CAST(t.{key} AS TEXT)=hoppie_review.ref)""", (source,))


def redacted(value, code):
    """Apply the current credential filter at storage and on legacy audit data."""
    if isinstance(value, str) and code and code.lower() in value.lower():
        return re.sub(re.escape(code), "[redacted]", value, flags=re.I)
    return value


def incoming_text(body):
    safe = "".join(ch if ch == "\n" or not unicodedata.category(ch).startswith("C") else " "
                   for ch in body.replace("\r\n", "\n").replace("\r", "\n"))
    return safe[:MAX_INBOUND]


def start_outbound(con, message_id, station, recipient, kind, body, code, *, request_key=None,
                   actor=None, pilot_id=None, booking_at=None, reply_to=None):
    """Record intent before network I/O. An interrupted intent is never replayed."""
    if unresolved_outbound_count(con, station) >= REVIEW_LIMIT:
        return False
    now = time.time()
    con.execute("""INSERT INTO hoppie_outbound VALUES (?,?,?,?,?,?,?,?,?,'unconfirmed',NULL,?,?,?,?)""",
                (message_id, request_key or message_id, station, redacted(recipient, code), kind, redacted(body, code), now,
                 now, now, actor, pilot_id, booking_at, reply_to))
    return True


def finish_outbound(con, message_id, reason, *, attempted=True):
    con.execute("""UPDATE hoppie_outbound SET status=?,detail=?,updated_at=?,attempt_at=CASE WHEN ? THEN attempt_at END
                   WHERE id=? AND status='unconfirmed'""",
                (hoppie.delivery_status(reason), reason, time.time(), int(attempted), message_id))


QUERIES = {
    "inbox": """SELECT CAST(id AS TEXT) AS ref, received_at AS at, updated_at,
        station, 'in' AS direction, NULLIF(sender,'') AS callsign, kind,
        CASE WHEN classification='general' THEN body ELSE NULLIF(body,'') END AS body, status, detail,
        pilot_id, booking_at, NULL AS actor, NULL AS attempt_at, NULL AS reply_to, classification FROM hoppie_inbox""",
    "outbox": """SELECT id AS ref, created_at AS at, updated_at, station, 'out' AS direction, recipient AS callsign,
        kind, body, status, detail, pilot_id, booking_at, actor, attempt_at, reply_to, NULL AS classification FROM hoppie_outbound""",
    "ops": """SELECT o.uplink_id AS ref, COALESCE(t.created_at,o.updated_at) AS at, o.updated_at,
        'PACOPS' AS station, 'out' AS direction, t.recipient AS callsign, o.event AS kind, t.body, o.status,
        o.detail, o.pilot_id, o.booking_at, NULL AS actor, t.attempt_at, NULL AS reply_to, NULL AS classification
        FROM hoppie_oooi o LEFT JOIN hoppie_outbound t ON t.id=o.uplink_id""",
    "printer": """SELECT json_extract(u.value,'$.id') AS ref,
        json_extract(u.value,'$.at') AS at, json_extract(u.value,'$.at') AS updated_at,
        json_extract(u.value,'$.from') AS station, 'out' AS direction,
        COALESCE(t.recipient, json_extract(u.value,'$.recipient')) AS callsign,
        json_extract(u.value,'$.kind') AS kind, json_extract(u.value,'$.text') AS body,
        CASE WHEN json_extract(u.value,'$.hoppie') IS NULL THEN 'printer'
             WHEN json_extract(u.value,'$.hoppie')='sent' THEN 'sent'
             WHEN lower(json_extract(u.value,'$.hoppie')) LIKE '%unconfirmed%' THEN 'unconfirmed'
             ELSE 'failed' END AS status,
        t.detail, b.pilot_id, b.requested_at AS booking_at, NULL AS actor,
        t.attempt_at, NULL AS reply_to, NULL AS classification
        FROM bookings b JOIN json_each(CASE WHEN json_valid(b.data)
             THEN json_extract(b.data,'$.uplinks') ELSE '[]' END) u
        LEFT JOIN hoppie_outbound t ON t.id=json_extract(CASE WHEN u.type='object' THEN u.value END,'$.id')
        WHERE CASE WHEN u.type='object' THEN json_extract(u.value,'$.from') END IN ('PACLD','PACOPS')""",
}


def audit_page(con, source="inbox", status="", callsign="", page=1, size=25, *, code="", **filters):
    if source not in SOURCES:
        raise ValueError("Unknown journal.")
    if not 1 <= page <= 1000 or not 1 <= size <= 100:
        raise ValueError("Invalid page or page size.")
    sql = "SELECT q.*,r.actor AS reviewed_by,r.note AS resolution,r.reviewed_at FROM (" + QUERIES[source] + ") q "
    sql += "LEFT JOIN hoppie_review r ON r.source=? AND r.ref=q.ref WHERE 1=1"
    args = [source]
    for key, value, pattern in (("status", status, r"[a-z_]{1,24}"), ("callsign", callsign, r"[A-Z0-9]{1,8}"),
                                ("station", filters.get("station"), r"PACLD|PACOPS"), ("kind", filters.get("kind"), r"[A-Za-z0-9_-]{1,24}"),
                                ("direction", filters.get("direction"), r"in|out"),
                                ("pilot_id", filters.get("pilot_id"), r"[A-Z0-9_-]{1,24}")):
        if value:
            if not isinstance(value, str) or not re.fullmatch(pattern, value):
                raise ValueError(f"Invalid {key.replace('_', ' ')}.")
            if key == "status" and value == "reviewed":
                sql += " AND r.reviewed_at IS NOT NULL"
                continue
            if key == "status" and value == "review":
                sql += " AND r.reviewed_at IS NULL"
            sql += f" AND q.{key}=?"
            args.append(value)
    for key, comparison, shift in (("after", ">=", 0), ("through", "<", 1)):
        if filters.get(key):
            day = date.fromisoformat(filters[key]) + timedelta(days=shift)
            sql += f" AND q.at{comparison}?"
            args.append(datetime.combine(day, datetime.min.time(), tzinfo=timezone.utc).timestamp())
    if filters.get("booking_at"):
        booked = float(filters["booking_at"])
        if not math.isfinite(booked) or booked <= 0:
            raise ValueError("Invalid booking timestamp.")
        sql += " AND q.booking_at=?"
        args.append(booked)
    if filters.get("attention") == "1":
        sql += " AND r.reviewed_at IS NULL AND q.status IN ('review','unconfirmed','failed')"
    sql += " ORDER BY q.at DESC,q.ref DESC,q.pilot_id DESC,q.booking_at DESC LIMIT ? OFFSET ?"
    args.extend((size + 1, (page - 1) * size))
    rows = [{key: redacted(value, code) for key, value in dict(row).items()} for row in con.execute(sql, args)]
    return {"source": source, "page": page, "size": size, "has_more": len(rows) > size, "rows": rows[:size]}


def station_status(con, configured, staging):
    output = []
    for row in con.execute("""SELECT p.*,g.next_poll_at FROM hoppie_station_policy p
                             JOIN hoppie_station g ON g.station=p.station ORDER BY p.station"""):
        if row["station"] not in STATIONS:
            continue
        station = row["station"]
        review = hoppie_retention.count_reviews(con, station)
        output.append(dict(station=station, role=STATIONS[station], configured=configured, enabled=bool(row["enabled"]),
                           last_attempt=row["last_attempt"], last_success=row["last_success"], last_error=row["last_error"],
                           next_poll_at=max(row["next_poll_at"], row["last_attempt"] + 45 if row["last_attempt"] else 0),
                           pending=con.execute("SELECT COUNT(*) FROM hoppie_inbox WHERE station=? AND status IN ('pending','processing')", (station,)).fetchone()[0],
                           review=review, review_backlog=review >= hoppie_retention.REVIEW_WARNING,
                           outbound_issues=con.execute("SELECT COUNT(*) FROM hoppie_outbound WHERE station=? AND status IN ('failed','unconfirmed')", (station,)).fetchone()[0],
                           outbound_unresolved=unresolved_outbound_count(con, station),
                           can_send=bool(configured and not staging and row["enabled"])))
    return output


class Rejected(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def send_manual(db, data, booking_index, actor, body, can_relay):
    station, recipient = body.get("station"), body.get("recipient")
    if not isinstance(station, str) or station not in STATIONS:
        raise Rejected("Choose an authorized company station.")
    if not isinstance(recipient, str) or not hoppie.valid_callsign(recipient.strip().upper()):
        raise Rejected("Enter a callsign with 1–8 letters or digits.")
    recipient = recipient.strip().upper()
    text = body.get("message")
    if not isinstance(text, str):
        raise Rejected("Enter a TELEX message.")
    text = text.replace("\r\n", "\n").strip(" \n")
    if not 1 <= len(text) <= MAX_MESSAGE or not re.fullmatch(r"[\x20-\x7e\n]+", text) or any(ch in text for ch in "{}"):
        raise Rejected("Use 1–1000 printable ASCII characters or line breaks. Braces are reserved for Hoppie framing.")
    key = body.get("request_id")
    if not isinstance(key, str) or not re.fullmatch(r"[a-f0-9]{32}", key) or body.get("confirmed") is not True:
        raise Rejected("Confirm the transmission before sending.")
    if site_mode.staging():
        raise Rejected("Hoppie transmission is unavailable on this test site.", 409)
    reply = body.get("reply_to")
    if reply is not None and (type(reply) is not int or not 1 <= reply < 2**63):
        raise Rejected("Invalid inbound message reference.")
    code = hoppie.logon(data)
    if code and any(code.lower() in field.lower() for field in (text, station, recipient)):
        raise Rejected("The message contains protected text.")
    request_key = f"manual:{actor}:{key}"
    now = time.time()
    with closing(db()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        previous = con.execute("SELECT * FROM hoppie_outbound WHERE request_key=?", (request_key,)).fetchone()
        if previous:
            if (previous["station"], previous["recipient"], previous["body"], previous["reply_to"]) != (station, recipient, text, reply):
                raise Rejected("That request ID was already used for another message.", 409)
            return dict(id=previous["id"], status=previous["status"], detail=previous["detail"], duplicate=True)
        if not code or not enabled(con, station):
            raise Rejected("Enable this station and configure Hoppie before sending.", 409)
        pilot, booking_at = None, None
        if reply is not None:
            original = con.execute("SELECT * FROM hoppie_inbox WHERE id=?", (reply,)).fetchone()
            if not original or original["station"] != station or original["sender"] != recipient or original["kind"] != "telex":
                raise Rejected("Reply station and recipient must match the saved incoming TELEX.", 409)
            pilot, booking_at = original["pilot_id"], original["booking_at"]
        else:
            matches = booking_index(con).get(recipient, ())
            if len(matches) == 1:
                pilot, booking_at, _ = matches[0]
        if (con.execute("SELECT 1 FROM hoppie_outbound WHERE actor=? AND created_at>? LIMIT 1 OFFSET 5", (actor, now - 60)).fetchone()
                or con.execute("SELECT 1 FROM hoppie_outbound WHERE actor IS NOT NULL AND station=? AND created_at>?", (station, now - 3)).fetchone()):
            raise Rejected("This station is pacing manual transmissions. Try again shortly.", 429)
        if con.execute("""SELECT COUNT(*) FROM hoppie_outbound WHERE station=? AND actor IS NOT NULL AND created_at>?""",
                       (station, now - 86400)).fetchone()[0] >= MANUAL_DAY_LIMIT:
            raise Rejected("This station has reached its daily Staff transmission limit.", 429)
        message_id = uuid4().hex
        if not start_outbound(con, message_id, station, recipient, "telex", text, code, request_key=request_key,
                              actor=actor, pilot_id=pilot, booking_at=booking_at, reply_to=reply):
            raise Rejected("Resolve the station's uncertain outbound messages before sending.", 409)
    # No database lock is held while the relay request is in flight.
    with hoppie.station_lock(data, station, manual_send=True) as owner:
        with closing(db()) as con:
            station_ready = owner and enabled(con, station) and hoppie.logon(data) == code
            revoked = station_ready and not can_relay(con)
        permitted = station_ready and not revoked
        if not owner:
            why = "Another Staff TELEX is in progress at this station."
        elif revoked:
            why = "Transmission skipped because Communications Center access was revoked."
        elif not station_ready:
            why = "Hoppie transmission skipped (station settings changed)."
        else:
            try:
                why = hoppie.send(code, recipient, text, station=station)
            except Exception:
                why = hoppie.UNCONFIRMED + " (interrupted attempt)."
    why = redacted(why, code)
    with closing(db()) as con, con:
        finish_outbound(con, message_id, why, attempted=permitted)
    if revoked:
        raise Rejected(why, 403)
    return dict(id=message_id, status=hoppie.delivery_status(why), detail=why, duplicate=False)


def register(app, db, data, booking_index):
    import auth

    bp = Blueprint("staff_hoppie", __name__, url_prefix="/api/staff/hoppie")

    def signer():
        return URLSafeTimedSerializer(app.secret_key, salt="pac-hoppie-staff-csrf-v1")

    def csrf_scope():
        return [auth.current_id(), session.get("hoppie_csrf_scope")]

    @bp.before_request
    def authorize():
        pilot = auth.current()
        if not pilot or session.get("pid") != pilot["id"]:
            return jsonify(error="Sign in to the website to use the Communications Center."), 403
        if not pilot["staff"]:
            with closing(db()) as con:
                if not auth.may_staff_path(con, pilot, request.path, request.method):
                    return jsonify(error="You do not have access to this Communications Center operation."), 403
        if request.method == "POST":
            token = request.headers.get("X-Hoppie-CSRF", "")
            if len(token) > 400 or not token.isascii() or request.headers.get("Sec-Fetch-Site") == "cross-site" or not request.is_json:
                return jsonify(error="Refresh the Communications Center and try again."), 403
            try:
                valid = signer().loads(token, max_age=3600) == csrf_scope()
            except BadData:
                valid = False
            if not valid:
                return jsonify(error="Refresh the Communications Center and try again."), 403

    @bp.after_request
    def private(response):
        response.headers["Cache-Control"] = "private, no-store"
        return response

    @bp.errorhandler(ValueError)
    def invalid(exc):
        return jsonify(error=str(exc)), 400

    @bp.errorhandler(Rejected)
    def rejected(exc):
        return jsonify(error=str(exc)), exc.status

    @bp.errorhandler(sqlite3.Error)
    def unavailable(exc):
        app.logger.warning("Communications database operation interrupted (%s)", type(exc).__name__)
        return jsonify(error="Local journal temporarily unavailable. Check the saved outcome before sending again."), 503

    def payload():
        raw = request.stream.read(MAX_JSON + 1)
        if len(raw) > MAX_JSON:
            raise Rejected("Request exceeds the Communications Center size limit.", 413)
        try:
            value = json.loads(raw)
        except (ValueError, UnicodeDecodeError, RecursionError):
            raise Rejected("Invalid JSON request.") from None
        if not isinstance(value, dict):
            raise Rejected("Expected a JSON object.")
        return value

    @bp.get("/audit")
    def audit():
        if len(request.query_string) > 2048:
            raise Rejected("Filters are too long.", 413)
        args = request.args
        filters = {name: args.get(name, "").strip() for name in ("station", "direction", "kind", "pilot_id", "after", "through", "booking_at", "attention")}
        try:
            with closing(db()) as con:
                result = audit_page(con, args.get("source", "inbox"), args.get("status", ""), args.get("callsign", "").strip().upper(),
                                    int(args.get("page", "1")), int(args.get("size", "25")), code=hoppie.logon(data), **filters)
        except (ValueError, OverflowError):
            raise Rejected("The journal filters or page are invalid.") from None
        return jsonify(result)

    @bp.get("/stations")
    def stations():
        staging = site_mode.staging()
        with closing(db()) as con:
            rows = station_status(con, bool(hoppie.logon(data)), staging)
        return jsonify(stations=rows, staging=staging, can_configure=auth.is_staff(), csrf_token=signer().dumps(csrf_scope()))

    @bp.post("/stations/<station>")
    def configure(station):
        if not auth.is_staff():
            raise Rejected("Only full Staff can configure Hoppie stations.", 403)
        body = payload()
        if station not in STATIONS or type(body.get("enabled")) is not bool:
            raise Rejected("Choose an authorized station and polling state.")
        if body["enabled"] and (site_mode.staging() or not hoppie.logon(data)):
            raise Rejected("Hoppie must be configured on a live site before enabling polling.", 409)
        with closing(db()) as con, con:
            con.execute("UPDATE hoppie_station_policy SET enabled=?,changed_by=?,changed_at=? WHERE station=?",
                        (int(body["enabled"]), auth.current_id(), time.time(), station))
        return jsonify(ok=True)

    @bp.post("/send")
    def send():
        actor = auth.current_id()

        def can_relay(con):
            # The per-request pilot was loaded before journaling and taking the station lock.
            pilot = con.execute("SELECT id,staff,password_hash,status FROM pilots WHERE id=?", (actor,)).fetchone()
            return auth.active_pilot(pilot) and auth.may_staff_path(con, pilot, request.path, request.method)

        return jsonify(send_manual(db, data, booking_index, actor, payload(), can_relay))

    @bp.post("/review")
    def review():
        body = payload()
        source, ref, note = body.get("source"), body.get("ref"), body.get("note", "")
        tables = {"inbox": ("hoppie_inbox", "id", ("review",)), "outbox": ("hoppie_outbound", "id", ("unconfirmed", "failed")),
                  "ops": ("hoppie_oooi", "uplink_id", ("unconfirmed", "failed"))}
        if (not isinstance(source, str) or source not in tables or not isinstance(ref, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", ref)
                or not isinstance(note, str) or len(note) > 500):
            raise Rejected("Invalid review record or resolution note.")
        if source == "inbox":
            if not ref.isascii() or not ref.isdigit() or not 1 <= int(ref) < 2**63:
                raise Rejected("Invalid incoming message reference.")
            ref = str(int(ref))
        table, key, allowed = tables[source]
        with closing(db()) as con, con:
            con.execute("BEGIN IMMEDIATE")
            row = con.execute(f"SELECT status{',updated_at' if source != 'inbox' else ''} FROM {table} WHERE {key}=?", (ref,)).fetchone()
            if not row or row["status"] not in allowed:
                raise Rejected("This message does not have an unresolved outcome.", 409)
            if source != "inbox" and row["status"] == "unconfirmed" and time.time() - row["updated_at"] < 60:
                raise Rejected("This transmission may still be in progress. Wait one minute before resolving it.", 409)
            con.execute("INSERT OR IGNORE INTO hoppie_review VALUES (?,?,?,?,?)",
                        (source, ref, auth.current_id(), redacted(incoming_text(note.strip()), hoppie.logon(data)), time.time()))
            linked = {"ops": "outbox", "outbox": "ops"}.get(source)
            if linked:
                target, target_key, _ = tables[linked]
                con.execute(f"""INSERT OR IGNORE INTO hoppie_review SELECT ?,ref,actor,note,reviewed_at FROM hoppie_review
                    WHERE source=? AND ref=? AND EXISTS(SELECT 1 FROM {target} WHERE {target_key}=?)""", (linked, source, ref, ref))
        return jsonify(ok=True)

    app.register_blueprint(bp)
