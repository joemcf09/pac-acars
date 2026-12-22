"""Booking-bound company messaging and the durable native ACARS journal."""
from contextlib import closing
import json
import re
import time
import unicodedata
from uuid import NAMESPACE_URL, uuid4, uuid5

NATIVE = "native"
HOPPIE = "hoppie"
TRANSPORTS = (NATIVE, HOPPIE)
PREFERENCE = "communications_transport"
OVERRIDE = "communications_override"
TRANSPORT_LABELS = {NATIVE: "Native PAC ACARS", HOPPIE: "Hoppie ACARS"}
HISTORY_SECONDS = 30 * 86400


class Rejected(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def preferred(prefs):
    value = prefs.get(PREFERENCE)
    return value if value in TRANSPORTS else NATIVE


def effective(booking):
    value = booking.get(OVERRIDE)
    return value if value in TRANSPORTS else preferred(booking)


def capture_preference(con, pilot, booking):
    row = con.execute("SELECT prefs FROM pilots WHERE id=?", (pilot,)).fetchone()
    try:
        prefs = json.loads(row[0] or "{}") if row else {}
    except ValueError:
        prefs = {}
    booking[PREFERENCE] = preferred(prefs if isinstance(prefs, dict) else {})
    booking.pop(OVERRIDE, None)


def migrate(con):
    con.execute("""CREATE TABLE IF NOT EXISTS native_communications (
        id TEXT PRIMARY KEY, at REAL NOT NULL, direction TEXT NOT NULL, origin TEXT NOT NULL,
        station TEXT NOT NULL, callsign TEXT, kind TEXT NOT NULL, body TEXT NOT NULL,
        status TEXT NOT NULL, pilot_id TEXT NOT NULL, booking_at REAL NOT NULL,
        actor TEXT, request_key TEXT UNIQUE, reply_to TEXT, flight_number TEXT,
        registration TEXT, asset_id TEXT, sector_id TEXT, contract_id TEXT
    )""")
    con.execute("CREATE INDEX IF NOT EXISTS native_comms_time ON native_communications(at DESC,id DESC)")
    con.execute("CREATE INDEX IF NOT EXISTS native_comms_flight ON native_communications(pilot_id,booking_at,at DESC)")
    con.execute("CREATE INDEX IF NOT EXISTS native_comms_actor ON native_communications(actor,at DESC)")


def clean_body(value, limit):
    if not isinstance(value, str):
        return ""
    return "".join(ch if ch == "\n" or not unicodedata.category(ch).startswith("C") else " "
                   for ch in value[:limit].replace("\r\n", "\n").replace("\r", "\n")).strip()


def booking_identity(con, pid, key):
    if (not isinstance(pid, str) or not re.fullmatch(r"[A-Z0-9_-]{1,24}", pid)
            or type(key) not in (int, float) or not 0 < key < 2**53):
        raise Rejected("Choose a current booking.")
    row = con.execute("""SELECT b.data FROM bookings b JOIN pilots p ON p.id=b.pilot_id
        WHERE b.pilot_id=? AND b.requested_at=? AND p.status NOT IN ('Suspended','Removed')
        AND (p.joined IS NULL OR p.joined<=b.requested_at)""", (pid, key)).fetchone()
    if not row or con.execute("SELECT 1 FROM pireps WHERE pilot_id=? AND booking_key IN (?,?)",
                              (pid, str(key), str(float(key)))).fetchone():
        raise Rejected("That booking is no longer current. Select the flight again.", 409)
    booking = json.loads(row["data"])
    booking["requested_at"] = key
    return booking


def destination(con, tracking, pid, key):
    booking = booking_identity(con, pid, key)
    checkpoint = con.execute("SELECT data FROM acars_checkpoints WHERE pilot_id=? AND booking_at=?",
                             (pid, key)).fetchone()
    if (checkpoint and checkpoint[0] is None and booking.get("release_start")) or tracking(pid, key) == "complete":
        raise Rejected("That flight is complete. Select a current flight.", 409)
    return booking


def context(booking):
    mission = booking.get("mission") or {}
    return {
        "flight_number": booking.get("flight_number"), "registration": booking.get("airframe"),
        "asset_id": booking.get("asset_id"), "sector_id": booking.get("sector_id") or mission.get("sector_id") or (mission.get("soc") or {}).get("id"),
        "contract_id": booking.get("acmi_contract_id") or mission.get("acmi_contract_id"),
    }


def append_uplink(booking, entry):
    ups = booking.setdefault("uplinks", [])
    ups.append(entry)
    del ups[:-40]


def insert(con, booking, pid, entry, *, direction, origin, status, callsign=None,
           actor=None, request_key=None, reply_to=None):
    flight = context(booking)
    con.execute("""INSERT INTO native_communications
        (id,at,direction,origin,station,callsign,kind,body,status,pilot_id,booking_at,actor,request_key,reply_to,
         flight_number,registration,asset_id,sector_id,contract_id)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO NOTHING""",
                (entry["id"], entry["at"], direction, origin, entry["from"], callsign, entry["kind"], entry["text"],
                 status, pid, booking["requested_at"], actor, request_key, reply_to, *flight.values()))


def prune(con, now):
    con.execute("DELETE FROM native_communications WHERE at<?", (now - HISTORY_SECONDS,))
    con.execute("""DELETE FROM hoppie_review WHERE source='native' AND NOT EXISTS
                   (SELECT 1 FROM native_communications n WHERE n.id=hoppie_review.ref)""")


def request_key(actor, body):
    key = body.get("request_id")
    if not isinstance(key, str) or not re.fullmatch(r"[a-f0-9]{32}", key) or body.get("confirmed") is not True:
        raise Rejected("Confirm the transmission before sending.")
    return f"manual:{actor}:{key}"


def send_native(db, actor, body, can_send, resolve, *, code="", important):
    text = clean_body(body.get("message"), 1001)
    if not text or len(text) > 1000 or text != body["message"]:
        raise Rejected("Enter 1–1,000 printable characters or line breaks.")
    if code and code.lower() in text.lower():
        raise Rejected("The message contains protected text.")
    key = request_key(actor, body)
    pid, booked = body.get("pilot_id"), body.get("booking_at")
    reply = body.get("reply_ref")
    with closing(db()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        previous = con.execute("SELECT * FROM native_communications WHERE request_key=?", (key,)).fetchone()
        if previous:
            if (previous["pilot_id"], previous["booking_at"], previous["body"], previous["reply_to"]) != (pid, booked, text, reply):
                raise Rejected("That request ID was already used for another message.", 409)
            return dict(id=previous["id"], status=previous["status"], duplicate=True)
        if con.execute("SELECT 1 FROM hoppie_outbound WHERE request_key=?", (key,)).fetchone():
            raise Rejected("That request ID already has a Hoppie outcome.", 409)
        booking, route = resolve(con, body)
        if route["transport"] != NATIVE:
            raise Rejected("The selected transport changed. Review the destination again.", 409)
        if not can_send(con):
            raise Rejected("Communications Center access was revoked.", 403)
        now = time.time()
        if con.execute("SELECT 1 FROM native_communications WHERE actor=? AND at>? LIMIT 1 OFFSET 5",
                       (actor, now - 60)).fetchone():
            raise Rejected("Too many messages in the last minute. Try again shortly.", 429)
        entry = dict(id=uuid4().hex, at=now, kind="company", title="COMPANY MESSAGE", text=text,
                     important=important(text), hoppie=None)
        entry["from"] = "PAC OCC"
        insert(con, booking, pid, entry, direction="out", origin="staff", status="available",
               callsign=route["recipient"], actor=actor, request_key=key, reply_to=reply)
        append_uplink(booking, entry)
        con.execute("UPDATE bookings SET data=? WHERE pilot_id=? AND requested_at=?", (json.dumps(booking), pid, booked))
        prune(con, now)
    return dict(id=entry["id"], status="available", duplicate=False)


def recorder_batch(messages, *, legacy=False):
    """Normalize the bounded event payload. Legacy telemetry has no reliable cursor."""
    if not isinstance(messages, list):
        return []
    output, counts = [], {}
    now = time.time()
    for message in messages[-120 if legacy else -256:]:
        if not isinstance(message, dict):
            continue
        kind = message.get("kind")
        if kind not in ("ul", "dl", "wx"):
            continue
        text = clean_body(message.get("text"), 2000)
        if not text or text.startswith("SAYINTENTIONS "):
            continue
        category = message.get("category")
        if not isinstance(category, str) or not re.fullmatch(r"[a-z_]{1,24}", category):
            category = {"ul": "advisory", "dl": "downlink", "wx": "weather"}[kind]
        at = message.get("t" if legacy else "at")
        if type(at) not in (int, float) or not 0 < at < 2**53:
            continue
        wire_id = message.get("id")
        if legacy:
            # Include the occurrence within this snapshot. Legacy clients can still lose repeated messages
            # when events sharing a timestamp roll out of the status window.
            identity = (at, kind, text)
            count = counts[identity] = counts.get(identity, 0) + 1
            wire_id = uuid5(NAMESPACE_URL, json.dumps([at, kind, text, count])).hex
        if not isinstance(wire_id, str) or not re.fullmatch(r"[a-f0-9]{32}", wire_id):
            continue
        reply = message.get("reply_to")
        if not isinstance(reply, str) or not re.fullmatch(r"[a-f0-9]{32}", reply):
            reply = None
        output.append((wire_id, min(at, now), kind, category, text, reply))
    return output


def sync_recorder(db, pid, key, batch, callsign_for, redact):
    """Acknowledge only a committed batch. Recorder sync never invokes any flight action."""
    if not pid or not batch or key is None:
        return []

    def scoped(wire_id):
        return uuid5(NAMESPACE_URL, f"pac-native:{pid}:{float(key)}:{wire_id}").hex

    with closing(db()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        booking = booking_identity(con, pid, key)
        now = time.time()
        callsign = callsign_for(booking, {})
        for wire_id, at, kind, category, text, reply in batch:
            if at < now - HISTORY_SECONDS:
                continue
            incoming = kind == "dl"
            text = re.sub(r"^PAC OCC\s+", "", text) if kind == "ul" else text
            entry = dict(id=scoped(wire_id), at=at, kind=category, text=redact(text))
            entry["from"] = "WX" if kind == "wx" else "PAC OCC"
            insert(con, booking, pid, entry, direction="in" if incoming else "out",
                   origin="pilot" if incoming else "automated", status="processed",
                   callsign=callsign, reply_to=f"native:{scoped(reply)}" if reply else None)
        con.execute("""DELETE FROM native_communications WHERE id IN (
            SELECT id FROM native_communications WHERE pilot_id=? AND booking_at=? AND request_key IS NULL
            AND kind NOT IN ('loadsheet','off','in') ORDER BY at DESC,id DESC LIMIT -1 OFFSET 1024)""", (pid, key))
        prune(con, now)
    return [entry[0] for entry in batch]
