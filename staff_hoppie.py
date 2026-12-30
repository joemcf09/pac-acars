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

import communications
from communications import Rejected
import hoppie
import hoppie_retention
import site_mode

STATIONS = {"PACLD": "Load Control", "PACOPS": "Operations"}
SOURCES = ("all", "inbox", "outbox", "ops", "printer")
MAX_MESSAGE = 1000
MAX_INBOUND = 2000
MAX_JSON = 8192
REVIEW_LIMIT = 256
OUT_HISTORY = 30 * 86400
MANUAL_DAY_LIMIT = 250


def migrate(con):
    """Extend the reliability journals in the caller's migration transaction."""
    communications.migrate(con)
    con.execute("""CREATE INDEX IF NOT EXISTS native_comms_inbox ON native_communications(status,id)
        WHERE direction='in'""")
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
    con.execute("CREATE INDEX IF NOT EXISTS hoppie_inbox_review ON hoppie_inbox(id) WHERE status='review'")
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

    con.execute("""CREATE TABLE IF NOT EXISTS hoppie_flight_context (
        journal TEXT NOT NULL, ref TEXT NOT NULL, flight_number TEXT, registration TEXT,
        asset_id TEXT, sector_id TEXT, contract_id TEXT, native_reply_to TEXT,
        PRIMARY KEY (journal, ref)
    )""")


def remember_flight(con, journal, ref, pid, key, native_reply_to=None):
    if pid is None or key is None:
        return
    row = con.execute("SELECT data FROM bookings WHERE pilot_id=? AND requested_at=?", (pid, key)).fetchone()
    if not row:
        return
    fields = communications.context(json.loads(row[0]))
    con.execute("INSERT OR IGNORE INTO hoppie_flight_context VALUES (?,?,?,?,?,?,?,?)",
                (journal, str(ref), *fields.values(), native_reply_to))



def enabled(con, station):
    row = con.execute("SELECT enabled FROM hoppie_station_policy WHERE station=?", (station,)).fetchone()
    return bool(row and row[0])


def unresolved_outbound_count(con, station):
    return con.execute("""SELECT COUNT(*) FROM hoppie_outbound t WHERE t.station=? AND t.status='unconfirmed'
        AND NOT EXISTS(SELECT 1 FROM hoppie_review r WHERE r.source='outbox' AND r.ref=t.id)""", (station,)).fetchone()[0]


def inbound_awaiting_review(con, *, native_access):
    count = con.execute("""SELECT COUNT(*) FROM hoppie_inbox t WHERE t.status='review'
        AND NOT EXISTS (SELECT 1 FROM hoppie_review r WHERE r.source='inbox' AND r.ref=CAST(t.id AS TEXT))""").fetchone()[0]
    if native_access:
        count += con.execute("""SELECT COUNT(*) FROM native_communications t WHERE t.direction='in'
            AND t.status IN ('review','processed','available')
            AND COALESCE(t.attention,1)=1
            AND NOT EXISTS (SELECT 1 FROM hoppie_outbound o WHERE o.id=t.id)
            AND NOT EXISTS (SELECT 1 FROM hoppie_oooi o WHERE o.uplink_id=t.id AND o.status!='printer')
            AND NOT EXISTS (SELECT 1 FROM hoppie_review r WHERE r.source='native' AND r.ref=t.id)""").fetchone()[0]
    return count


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
            SELECT 1 FROM {table} t WHERE t.{key}=hoppie_review.ref)""", (source,))
    for journal, table in (("inbox", "hoppie_inbox"), ("outbox", "hoppie_outbound")):
        con.execute(f"""DELETE FROM hoppie_flight_context WHERE journal=? AND NOT EXISTS
                        (SELECT 1 FROM {table} t WHERE t.id=hoppie_flight_context.ref)""", (journal,))
    communications.prune(con, now)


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
                   actor=None, pilot_id=None, booking_at=None, reply_to=None, native_reply_to=None):
    """Record intent before network I/O. An interrupted intent is never replayed."""
    if unresolved_outbound_count(con, station) >= REVIEW_LIMIT:
        return False
    now = time.time()
    con.execute("""INSERT INTO hoppie_outbound VALUES (?,?,?,?,?,?,?,?,?,'unconfirmed',NULL,?,?,?,?)""",
                (message_id, request_key or message_id, station, redacted(recipient, code), kind, redacted(body, code), now,
                 now, now, actor, pilot_id, booking_at, reply_to))
    remember_flight(con, "outbox", message_id, pilot_id, booking_at, native_reply_to)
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
        kind, body, status, detail, pilot_id, booking_at, actor, attempt_at,
        reply_to, NULL AS classification FROM hoppie_outbound""",
    "ops": """SELECT o.uplink_id AS ref, COALESCE(t.created_at,o.updated_at) AS at, o.updated_at,
        'PACOPS' AS station, 'out' AS direction, t.recipient AS callsign, o.event AS kind, t.body, o.status,
        o.detail, o.pilot_id, o.booking_at, NULL AS actor, t.attempt_at, NULL AS reply_to, NULL AS classification
        FROM hoppie_oooi o LEFT JOIN hoppie_outbound t ON t.id=o.uplink_id""",
    "printer": """SELECT json_extract(u.value,'$.id') AS ref,
        json_extract(u.value,'$.at') AS at, json_extract(u.value,'$.at') AS updated_at,
        json_extract(u.value,'$.from') AS station, 'out' AS direction,
        COALESCE(t.recipient,n.callsign,json_extract(u.value,'$.recipient')) AS callsign,
        json_extract(u.value,'$.kind') AS kind, json_extract(u.value,'$.text') AS body,
        CASE WHEN n.request_key IS NOT NULL THEN n.status
             WHEN json_extract(u.value,'$.hoppie') IS NULL THEN 'printer'
             WHEN json_extract(u.value,'$.hoppie')='sent' THEN 'sent'
             WHEN lower(json_extract(u.value,'$.hoppie')) LIKE '%unconfirmed%' THEN 'unconfirmed'
             ELSE 'failed' END AS status,
        t.detail, b.pilot_id, b.requested_at AS booking_at, n.actor,
        t.attempt_at, COALESCE(t.reply_to,n.reply_to) AS reply_to, NULL AS classification
        FROM bookings b JOIN json_each(CASE WHEN json_valid(b.data)
             THEN json_extract(b.data,'$.uplinks') ELSE '[]' END) u
        LEFT JOIN hoppie_outbound t ON t.id=json_extract(CASE WHEN u.type='object' THEN u.value END,'$.id')
        LEFT JOIN native_communications n ON n.id=json_extract(CASE WHEN u.type='object' THEN u.value END,'$.id')
        WHERE CASE WHEN u.type='object' THEN json_extract(u.value,'$.from') END IN ('PACLD','PACOPS','PAC OCC')""",
}

NATIVE_QUERY = """SELECT n.id AS ref, n.at, n.at AS updated_at, n.station, n.direction,
    n.callsign, n.kind, n.body, n.status, NULL AS detail, n.pilot_id, n.booking_at, n.actor,
    NULL AS attempt_at, n.reply_to, NULL AS classification, 'native' AS journal,
    'native' AS transport, n.origin, n.flight_number, n.registration, n.asset_id, n.sector_id, n.contract_id,
    NULL AS printer_status, NULL AS native_reply_to, n.priority, n.response_requested, n.received_at, n.read_at, n.attention
    FROM native_communications n LEFT JOIN hoppie_outbound t ON t.id=n.id
    WHERE t.id IS NULL AND NOT EXISTS (SELECT 1 FROM hoppie_oooi o WHERE o.uplink_id=n.id AND o.status!='printer')"""


def hoppie_query(source):
    origin = ("CASE WHEN q.callsign IS NULL THEN 'automated' ELSE 'external' END" if source == "inbox" else
              "CASE WHEN COALESCE(q.actor,n.actor) IS NOT NULL THEN 'staff' ELSE 'automated' END")
    transport = "CASE WHEN q.status='printer' OR n.request_key IS NOT NULL THEN 'native' ELSE 'hoppie' END" if source in ("ops", "printer") else "'hoppie'"
    return f"""SELECT q.*, '{source}' AS journal, {transport} AS transport, {origin} AS origin,
        COALESCE(f.flight_number,n.flight_number,json_extract(b.data,'$.flight_number')) AS flight_number,
        COALESCE(f.registration,n.registration,json_extract(b.data,'$.airframe')) AS registration,
        COALESCE(f.asset_id,n.asset_id,json_extract(b.data,'$.asset_id')) AS asset_id,
        COALESCE(f.sector_id,n.sector_id,json_extract(b.data,'$.sector_id'),json_extract(b.data,'$.mission.sector_id'),
                 json_extract(b.data,'$.mission.soc.id')) AS sector_id,
        COALESCE(f.contract_id,n.contract_id) AS contract_id, n.status AS printer_status, f.native_reply_to,
        n.priority, n.response_requested, n.received_at, n.read_at, n.attention
        FROM ({QUERIES[source]}) q LEFT JOIN bookings b ON b.pilot_id=q.pilot_id AND b.requested_at=q.booking_at
        AND json_valid(b.data)
        LEFT JOIN hoppie_flight_context f ON f.journal='{source}' AND f.ref=q.ref
        LEFT JOIN native_communications n ON n.id=q.ref AND '{source}'!='inbox'"""


def journal_query(source):
    if source in ("ops", "printer"):
        return hoppie_query(source)
    parts = []
    if source in ("all", "inbox"):
        parts.append(hoppie_query("inbox"))
    if source in ("all", "outbox"):
        parts.append(hoppie_query("outbox"))
    if source == "all":
        # Older acknowledgments can predate the outbound journal.
        parts.append(hoppie_query("ops") + " WHERE NOT EXISTS (SELECT 1 FROM hoppie_outbound t WHERE t.id=q.ref) AND (n.id IS NULL OR q.status!='printer')")
    parts.append(NATIVE_QUERY)
    return " UNION ALL ".join(parts)



def audit_page(con, source="inbox", status="", callsign="", page=1, size=25, *, code="", native_access=True,
               chronological=False, **filters):
    if source not in SOURCES:
        raise ValueError("Unknown journal.")
    if not 1 <= page <= 1000 or not 1 <= size <= 100:
        raise ValueError("Invalid page or page size.")
    sql = "SELECT q.*,r.actor AS reviewed_by,r.note AS resolution,r.reviewed_at FROM (" + journal_query(source) + ") q "
    sql += "LEFT JOIN hoppie_review r ON r.source=q.journal AND r.ref=q.ref WHERE 1=1"
    args = []
    if source in ("inbox", "outbox"):
        sql += " AND q.direction=?"
        args.append("in" if source == "inbox" else "out")
    if not native_access:
        sql += " AND q.journal!='native' AND (q.journal!='printer' OR q.origin!='staff')"
    if callsign:
        if not re.fullmatch(r"[A-Z0-9_-]{1,24}", callsign):
            raise ValueError("Invalid callsign or flight number.")
        sql += " AND (q.callsign=? OR q.flight_number=?)"
        args.extend((callsign, callsign))
    review = filters.get("review_state")
    if review:
        if review not in ("reviewed", "unreviewed"):
            raise ValueError("Invalid review state.")
        sql += " AND r.reviewed_at IS " + ("NOT NULL" if review == "reviewed" else "NULL")
    for key, value, pattern in (("status", status, r"[a-z_]{1,24}"),
                                ("transport", filters.get("transport"), r"native|hoppie"),
                                ("origin", filters.get("origin"), r"automated|pilot|staff|external"),
                                ("station", filters.get("station"), r"PACLD|PACOPS|PAC OCC|WX"), ("kind", filters.get("kind"), r"[A-Za-z0-9_-]{1,24}"),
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
            if key == "transport" and value == "native":
                sql += " AND (q.transport=? OR q.printer_status='available')"
            else:
                sql += f" AND q.{key}=?"
            args.append(value)
    for key, comparison, shift in (("after", ">=", 0), ("through", "<", 1)):
        if filters.get(key):
            value = filters[key]
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2})?", value):
                moment = datetime.fromisoformat(value).replace(tzinfo=timezone.utc)
                comparison = ">=" if key == "after" else "<="
            else:
                day = date.fromisoformat(value) + timedelta(days=shift)
                moment = datetime.combine(day, datetime.min.time(), tzinfo=timezone.utc)
            sql += f" AND q.at{comparison}?"
            args.append(moment.timestamp())
    if filters.get("booking_at"):
        booked = float(filters["booking_at"])
        if not math.isfinite(booked) or booked <= 0:
            raise ValueError("Invalid booking timestamp.")
        sql += " AND q.booking_at=?"
        args.append(booked)
    if filters.get("attention") == "1":
        sql += " AND r.reviewed_at IS NULL AND (q.status IN ('review','unconfirmed','failed') OR (q.journal='native' AND q.direction='in' AND COALESCE(q.attention,1)=1))"
    if chronological:
        sql += " ORDER BY q.at,q.ref,q.journal LIMIT ? OFFSET ?"
    else:
        sql += " ORDER BY q.at DESC,q.ref DESC,q.journal,q.pilot_id DESC,q.booking_at DESC LIMIT ? OFFSET ?"
    args.extend((size + 1, (page - 1) * size))
    rows = [{key: redacted(value, code) for key, value in dict(row).items()} for row in con.execute(sql, args)]
    return {"source": source, "page": page, "size": size, "has_more": len(rows) > size, "rows": rows[:size]}


# Read only saved associations. In particular, a present-day callsign match
# cannot add an unbound Hoppie receipt to an earlier flight.
CONVERSATION_BOOKINGS = """
    SELECT pilot_id,requested_at AS booking_at FROM bookings
    UNION SELECT pilot_id,booking_at FROM native_communications
    UNION SELECT pilot_id,booking_at FROM hoppie_inbox WHERE pilot_id IS NOT NULL
    UNION SELECT pilot_id,booking_at FROM hoppie_outbound WHERE pilot_id IS NOT NULL
    UNION SELECT pilot_id,booking_at FROM hoppie_oooi
"""


def conversation_summary(con, pid, key, tracking, code):
    row = con.execute("""SELECT data FROM bookings WHERE pilot_id=? AND requested_at=?
                         AND json_valid(data)""", (pid, key)).fetchone()
    booking = json.loads(row["data"]) if row else {}
    mission = booking.get("mission") or {}
    summary = dict(pilot_id=pid, booking_at=key, active=False, flight_number=booking.get("flight_number"),
                   dep=(mission.get("origin") or {}).get("icao"), arr=(mission.get("destination") or {}).get("icao"))
    if row:
        try:
            communications.destination(con, tracking, pid, key)
            summary["active"] = True
        except Rejected:
            pass

    # The existing booking snapshot keeps the original route after cancellation
    # or filing. Early journal history can predate those snapshots.
    if not all(summary[field] for field in ("flight_number", "dep", "arr")):
        saved = con.execute("""SELECT flight AS flight_number,dep,arr FROM manual_pirep_booking_snapshots
            WHERE pilot_id=? AND booked_at=? LIMIT 1""", (pid, key)).fetchone()
        if not saved:
            text_key = str(float(key))
            legacy_key = str(int(key)) if key == int(key) else text_key
            saved = con.execute("""SELECT flight_number,dep,arr FROM pireps
                WHERE pilot_id=? AND booking_key IN (?,?) ORDER BY id DESC LIMIT 1""", (pid, text_key, legacy_key)).fetchone()
        if saved:
            for field in ("flight_number", "dep", "arr"):
                summary[field] = summary[field] or saved[field]
    if not summary["flight_number"]:
        saved = con.execute("""SELECT flight_number FROM native_communications
            WHERE pilot_id=? AND booking_at=? AND flight_number IS NOT NULL ORDER BY at DESC LIMIT 1""", (pid, key)).fetchone()
        if not saved:
            saved = con.execute("""SELECT f.flight_number FROM hoppie_flight_context f
                WHERE f.flight_number IS NOT NULL AND (
                    (f.journal='inbox' AND f.ref IN (SELECT CAST(id AS TEXT) FROM hoppie_inbox WHERE pilot_id=? AND booking_at=?))
                    OR (f.journal='outbox' AND f.ref IN (SELECT id FROM hoppie_outbound WHERE pilot_id=? AND booking_at=?)))
                LIMIT 1""", (pid, key, pid, key)).fetchone()
        if saved:
            summary["flight_number"] = saved["flight_number"]
    return {field: redacted(value, code) for field, value in summary.items()}


def conversation_page(con, tracking, list_page, page, pid="", booked="", *, code=""):
    size = 25
    if not 1 <= list_page <= 1000 or not 1 <= page <= 1000:
        raise ValueError("Invalid conversation page.")
    if bool(pid) != bool(booked) or pid and not re.fullmatch(r"[A-Z0-9_-]{1,24}", pid):
        raise ValueError("Invalid conversation booking.")
    key = float(booked) if booked else None
    if key is not None and not 0 < key < 2**53:
        raise ValueError("Invalid booking timestamp.")
    candidates = f"SELECT pilot_id,booking_at FROM ({CONVERSATION_BOOKINGS}) WHERE booking_at>0 AND pilot_id<>''"
    rows = list(con.execute(candidates + " ORDER BY booking_at DESC,pilot_id LIMIT ? OFFSET ?",
                            (size + 1, (list_page - 1) * size)))
    flights = [conversation_summary(con, row["pilot_id"], row["booking_at"], tracking, code) for row in rows[:size]]
    flight = history = None
    if key is not None and con.execute(candidates + " AND pilot_id=? AND booking_at=? LIMIT 1", (pid, key)).fetchone():
        flight = next((item for item in flights if (item["pilot_id"], item["booking_at"]) == (pid, key)), None)
        if flight is None:
            flight = conversation_summary(con, pid, key, tracking, code)
        history = audit_page(con, "all", page=page, code=code, chronological=True, pilot_id=pid, booking_at=key)
    return dict(flights=flights, flight=flight, history=history, list_page=list_page, more_flights=len(rows) > size)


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


def send_manual(db, data, booking_index, actor, body, can_relay, resolve=None):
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
    request_key = communications.request_key(actor, body)
    if site_mode.staging():
        raise Rejected("Hoppie transmission is unavailable on this test site.", 409)
    reply = body.get("reply_to")
    if reply is not None and (type(reply) is not int or not 1 <= reply < 2**63):
        raise Rejected("Invalid inbound message reference.")
    code = hoppie.logon(data)
    if code and any(code.lower() in field.lower() for field in (text, station, recipient)):
        raise Rejected("The message contains protected text.")
    native_reply = body.get("reply_ref") if resolve and isinstance(body.get("reply_ref"), str) and body["reply_ref"].startswith("native:") else None
    now = time.time()
    with closing(db()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        previous = con.execute("""SELECT t.*,f.native_reply_to FROM hoppie_outbound t
            LEFT JOIN hoppie_flight_context f ON f.journal='outbox' AND f.ref=t.id WHERE t.request_key=?""", (request_key,)).fetchone()
        if previous:
            if ((previous["station"], previous["recipient"], previous["body"], previous["reply_to"], previous["native_reply_to"])
                    != (station, recipient, text, reply, native_reply)
                    or resolve and body.get("pilot_id") is not None
                    and (previous["pilot_id"], previous["booking_at"]) != (body.get("pilot_id"), body.get("booking_at"))):
                raise Rejected("That request ID was already used for another message.", 409)
            return dict(id=previous["id"], status=previous["status"], detail=previous["detail"], duplicate=True)
        if con.execute("SELECT 1 FROM native_communications WHERE request_key=?", (request_key,)).fetchone():
            raise Rejected("That request ID already has a Native PAC ACARS outcome.", 409)
        if not code or not enabled(con, station):
            raise Rejected("Enable this station and configure Hoppie before sending.", 409)
        pilot, booking_at = None, None
        if resolve:
            _, route = resolve(con, body)
            pilot, booking_at = route["pilot_id"], route["booking_at"]
        elif reply is not None:
            original = con.execute("SELECT * FROM hoppie_inbox WHERE id=?", (reply,)).fetchone()
            if not original or original["station"] != station or original["sender"] != recipient or original["kind"] != "telex":
                raise Rejected("Reply station and recipient must match the saved incoming TELEX.", 409)
            pilot, booking_at = original["pilot_id"], original["booking_at"]
        else:
            matches = booking_index(con).get(recipient, ())
            if len(matches) > 1:
                raise Rejected("This callsign matches more than one current booking. Select the correct flight and use Native PAC ACARS.", 409)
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
                              actor=actor, pilot_id=pilot, booking_at=booking_at, reply_to=reply, native_reply_to=native_reply):
            raise Rejected("Resolve the station's uncertain outbound messages before sending.", 409)
    # No database lock is held while the relay request is in flight.
    with hoppie.station_lock(data, station, manual_send=True) as owner:
        with closing(db()) as con:
            station_ready = owner and enabled(con, station) and hoppie.logon(data) == code
            revoked = station_ready and not can_relay(con)
            changed = False
            if station_ready and not revoked and resolve:
                try:
                    resolve(con, body)
                except Rejected:
                    changed = True
        permitted = station_ready and not revoked and not changed
        if not owner:
            why = "Another Staff TELEX is in progress at this station."
        elif revoked:
            why = "Transmission skipped because Communications Center access was revoked."
        elif changed:
            why = "Hoppie transmission skipped because the reviewed destination changed."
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


def register(app, db, data, booking_index, booking_callsign, tracking, important):
    import auth
    import company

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


    def resolve_route(con, body):
        pid, key = body.get("pilot_id"), body.get("booking_at")
        choice = body.get("transport", "auto")
        if choice not in ("auto", *communications.TRANSPORTS):
            raise Rejected("Choose a communications transport.")
        station, recipient = body.get("station"), body.get("recipient")
        reply = body.get("reply_ref")
        origin = None
        if reply is not None:
            if not isinstance(reply, str) or not re.fullmatch(r"(?:inbox:[0-9]{1,19}|native:[a-f0-9]{32})", reply):
                raise Rejected("Choose a saved incoming message to reply to.")
            source, ref = reply.split(":")
            if source == "inbox":
                original = con.execute("""SELECT pilot_id,booking_at,station,sender FROM hoppie_inbox
                                           WHERE id=? AND kind='telex'""", (ref,)).fetchone()
                origin = communications.HOPPIE
            else:
                original = con.execute("""SELECT pilot_id,booking_at,station,callsign AS sender FROM native_communications
                                           WHERE id=? AND direction='in'""", (ref,)).fetchone()
                origin = communications.NATIVE
            if not original:
                raise Rejected("The incoming message is no longer available.", 409)
            if (pid, key) != (original["pilot_id"], original["booking_at"]):
                raise Rejected("The reply must reference the original booking.", 409)
            if choice == "auto":
                choice = origin
            if origin == choice == communications.HOPPIE:
                station, recipient = original["station"], original["sender"]

        booking = None
        if pid is not None or key is not None:
            try:
                booking = communications.destination(con, tracking, pid, key)
            except Rejected:
                # A reply can still use the original external address after filing, while it has no current owner.
                if origin != communications.HOPPIE or choice != communications.HOPPIE or booking_index(con).get(recipient):
                    raise
        elif choice != communications.HOPPIE:
            raise Rejected("Choose a current booking for automatic or native routing.")
        transport = communications.effective(booking) if choice == "auto" else choice
        if transport == communications.NATIVE:
            communications.message_options(body)
            recipient, station = booking_callsign(booking, {}), "PAC OCC"
        else:
            if communications.message_options(body) != ("normal", False):
                raise Rejected("Priority and response requests are available for Native PAC ACARS messages.")
            if not isinstance(station, str) or station not in STATIONS:
                raise Rejected("Choose an enabled Hoppie sending station. You can explicitly select Native PAC ACARS for a current booking.", 409)
            if site_mode.staging() or not hoppie.logon(data) or not enabled(con, station):
                raise Rejected("This Hoppie station cannot transmit. You can explicitly select Native PAC ACARS for a current booking.", 409)
            if booking:
                row = con.execute("SELECT prefs FROM pilots WHERE id=?", (pid,)).fetchone()
                try:
                    prefs = json.loads(row[0] or "{}") if row else {}
                except ValueError:
                    prefs = {}
                callsign = booking_callsign(booking, prefs if isinstance(prefs, dict) else {})
                matches = booking_index(con).get(callsign, ())
                same_origin = origin == communications.HOPPIE and recipient != callsign
                if same_origin or not hoppie.valid_callsign(callsign) or len(matches) != 1 or matches[0][:2] != (pid, key):
                    raise Rejected("The Hoppie callsign no longer identifies this booking uniquely. You can explicitly select Native PAC ACARS.", 409)
                recipient = callsign
            elif reply and booking_index(con).get(recipient):
                raise Rejected("This external reply address now matches a PAC booking. Review the flight association first.", 409)
            elif not isinstance(recipient, str) or not hoppie.valid_callsign(recipient.strip().upper()):
                raise Rejected("Enter a callsign with 1–8 letters or digits.")
            else:
                recipient = recipient.strip().upper()
                if not reply and booking_index(con).get(recipient):
                    raise Rejected("This callsign matches a current booking. Select the flight to review its destination.", 409)
        flight = communications.context(booking) if booking else {}
        flight.pop("contract_id", None)
        flight.pop("asset_id", None)
        return booking, dict(transport=transport, station=station, recipient=recipient, pilot_id=pid, booking_at=key, **flight)

    def confirm_route(con, body):
        booking, route = resolve_route(con, body)
        if body.get("route") != route:
            raise Rejected("The destination changed. Review the transmission again.", 409)
        return booking, route

    @bp.get("/flights")
    def flights():
        with closing(db()) as con:
            index = booking_index(con)
            associations = {match[:2]: (callsign, len(matches) == 1)
                            for callsign, matches in index.items() for match in matches}
            output = []
            rows = con.execute("SELECT pilot_id,requested_at FROM bookings ORDER BY requested_at DESC")
            if "pilot_id" in request.args or "booking_at" in request.args:
                from occ_flight_context import booking_ref
                pid, key = booking_ref()
                rows = con.execute("SELECT pilot_id,requested_at FROM bookings WHERE pilot_id=? AND requested_at=?", (pid, key))
            for row in rows:
                pid, key = row["pilot_id"], row["requested_at"]
                try:
                    booking = communications.destination(con, tracking, pid, key)
                except Rejected:
                    continue
                callsign, unique = associations.get((pid, key), ("", False))
                m = booking.get("mission") or {}
                output.append(dict(pilot_id=pid, booking_at=key, flight_number=booking.get("flight_number"),
                                   registration=booking.get("airframe"), callsign=callsign, hoppie_associated=unique,
                                   effective_preference=communications.effective(booking),
                                   preference_override=booking.get(communications.OVERRIDE), native_tracking=tracking(pid, key),
                                   dep=(m.get("origin") or {}).get("icao"), arr=(m.get("destination") or {}).get("icao")))
                if len(output) == 250:
                    break
        return jsonify(flights=output)

    @bp.get("/conversations")
    def conversations():
        if len(request.query_string) > 512:
            raise Rejected("Conversation filters are too long.", 413)
        args = request.args
        with closing(db()) as con, con:
            con.execute("BEGIN")
            result = conversation_page(con, tracking, int(args.get("list_page", "1")), int(args.get("page", "1")),
                                       args.get("pilot_id", ""), args.get("booking_at", ""), code=hoppie.logon(data))
        if result["history"] and not auth.is_staff():
            for row in result["history"]["rows"]:
                row.pop("contract_id", None)
        return jsonify(result)

    @bp.post("/preview")
    def preview():
        body = payload()
        with closing(db()) as con:
            _, route = resolve_route(con, body)
        return jsonify(route=route)

    @bp.get("/audit")
    def audit():
        if len(request.query_string) > 2048:
            raise Rejected("Filters are too long.", 413)
        args = request.args
        filters = {name: args.get(name, "").strip() for name in ("station", "direction", "kind", "pilot_id", "after", "through", "booking_at", "attention",
                                                                                "transport", "origin", "review_state")}
        try:
            with closing(db()) as con:
                native_access = auth.is_staff() or company.may_path(con, auth.current_id(), "/api/staff/hoppie/flights", "GET")
                result = audit_page(con, args.get("source", "inbox"), args.get("status", ""), args.get("callsign", "").strip().upper(),
                                    int(args.get("page", "1")), int(args.get("size", "25")), code=hoppie.logon(data),
                                    native_access=native_access, **filters)
        except (ValueError, OverflowError):
            raise Rejected("The journal filters or page are invalid.") from None
        if not auth.is_staff():
            for row in result["rows"]:
                row.pop("contract_id", None)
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

        body = payload()
        if "route" not in body:
            return jsonify(send_manual(db, data, booking_index, actor, body, can_relay))
        route = body["route"]
        if not isinstance(route, dict) or route.get("transport") not in communications.TRANSPORTS:
            raise Rejected("Review the destination before sending.")
        if route["transport"] == communications.NATIVE:
            return jsonify(communications.send_native(db, actor, body, can_relay, confirm_route,
                                                      code=hoppie.logon(data), important=important))
        body["recipient"] = route.get("recipient")
        body["station"] = route.get("station")
        if isinstance(body.get("reply_ref"), str) and re.fullmatch(r"inbox:[0-9]{1,19}", body["reply_ref"]):
            body["reply_to"] = int(body["reply_ref"].split(":")[1])
        else:
            body.pop("reply_to", None)
        return jsonify(send_manual(db, data, booking_index, actor, body, can_relay, confirm_route))

    @bp.get("/templates")
    def templates():
        with closing(db()) as con:
            return jsonify(templates=communications.templates(con))

    @bp.post("/templates")
    def save_template():
        body = payload()
        code = hoppie.logon(data)
        if code and any(code.lower() in str(body.get(key, "")).lower() for key in ("name", "body")):
            raise Rejected("The template contains protected text.")
        with closing(db()) as con, con:
            con.execute("BEGIN IMMEDIATE")
            return jsonify(template=communications.save_template(con, auth.current_id(), body))

    @bp.post("/review")
    def review():
        body = payload()
        source, ref, note = body.get("source"), body.get("ref"), body.get("note", "")
        tables = {"inbox": ("hoppie_inbox", "id", ("review",)), "outbox": ("hoppie_outbound", "id", ("unconfirmed", "failed")),
                  "ops": ("hoppie_oooi", "uplink_id", ("unconfirmed", "failed")),
                  "native": ("native_communications", "id", ("review", "processed", "available"))}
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
            needs_attempt_time = source in ("outbox", "ops")
            extra = ",updated_at" if needs_attempt_time else ",attention" if source == "native" else ""
            row = con.execute(f"SELECT status{extra} FROM {table} WHERE {key}=?", (ref,)).fetchone()
            if not row or row["status"] not in allowed or (source == "native" and row["attention"] == 0):
                raise Rejected("This message does not have an unresolved outcome.", 409)
            if needs_attempt_time and row["status"] == "unconfirmed" and time.time() - row["updated_at"] < 60:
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
