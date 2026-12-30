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
NATIVE_TEXT_LIMIT = 500
PRIORITIES = ("normal", "urgent")
QUICK_REPLIES = {"ack": "ACKNOWLEDGED", "wilco": "WILCO", "unable": "UNABLE", "standby": "STANDBY"}
AVAILABLE_TELEX = ("direction='out' AND status='available' AND ((origin='staff' AND kind='company') "
                   "OR (origin='automated' AND reply_to LIKE 'native:%'))")
REQUEST_LABELS = {
    "position": "POSITION REPORT", "revised_eta": "REVISED ETA", "loadsheet": "REQUEST LOADSHEET",
    "release": "REQUEST DISPATCH RELEASE", "departure_stand": "REQUEST DEPARTURE STAND",
    "arrival_stand": "REQUEST ARRIVAL STAND", "reroute": "REQUEST REROUTE ASSISTANCE",
    "dispatch": "REQUEST DISPATCH ASSISTANCE", "ground_handling": "REQUEST GROUND HANDLING",
    "crew": "REQUEST CREW SERVICES", "fuel_uplift": "REQUEST FUEL UPLIFT",
    "cargo_discrepancy": "REPORT CARGO DISCREPANCY", "notams": "REQUEST COMPANY NOTAMS",
    "text": "MSG", "reply": "REPLY",
}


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
    columns = {row[1] for row in con.execute("PRAGMA table_info(native_communications)")}
    for name, spec in {"priority": "TEXT NOT NULL DEFAULT 'normal'", "response_requested": "INTEGER NOT NULL DEFAULT 0",
                       "received_at": "REAL", "read_at": "REAL", "attention": "INTEGER", "request_data": "TEXT"}.items():
        if name not in columns:
            con.execute(f"ALTER TABLE native_communications ADD COLUMN {name} {spec}")
    con.execute("""CREATE TABLE IF NOT EXISTS company_message_templates (
        id TEXT PRIMARY KEY, name TEXT NOT NULL, body TEXT NOT NULL, priority TEXT NOT NULL,
        response_requested INTEGER NOT NULL, updated_at REAL NOT NULL, updated_by TEXT NOT NULL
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


def merge_uplinks(*groups):
    entries = {entry["id"]: entry for group in groups for entry in group if entry.get("id")}
    return sorted(entries.values(), key=lambda entry: entry.get("at") or 0)[-40:]


def printer_uplinks(con, booking, pilot, important):
    """The journal is the delivery source even if an older booking snapshot omitted a concurrent message."""
    queued = booking.get("uplinks") or []
    entries = {}
    for row in con.execute(f"""SELECT id,at,station,kind,body,priority,response_requested,received_at,read_at
            FROM native_communications WHERE pilot_id=? AND booking_at=? AND {AVAILABLE_TELEX}
            ORDER BY at DESC,id DESC LIMIT 40""", (pilot, booking["requested_at"])):
        entries[row["id"]] = dict(id=row["id"], at=row["at"], kind="company", text=row["body"],
                                 title=REQUEST_LABELS.get(row["kind"], "COMPANY MESSAGE"), hoppie=None,
                                 important=bool(row["priority"] == "urgent" or row["response_requested"] or important(row["body"])),
                                 priority=row["priority"], response_requested=bool(row["response_requested"]),
                                 received_at=row["received_at"], read_at=row["read_at"], **{"from": row["station"]})
    return merge_uplinks(queued, reversed(tuple(entries.values())))


def insert(con, booking, pid, entry, *, direction, origin, status, callsign=None,
           actor=None, request_key=None, reply_to=None, attention=None, request_data=None):
    flight = context(booking)
    con.execute("""INSERT INTO native_communications
        (id,at,direction,origin,station,callsign,kind,body,status,pilot_id,booking_at,actor,request_key,reply_to,
         flight_number,registration,asset_id,sector_id,contract_id,priority,response_requested,attention,request_data)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO NOTHING""",
                (entry["id"], entry["at"], direction, origin, entry["from"], callsign, entry["kind"], entry["text"],
                 status, pid, booking["requested_at"], actor, request_key, reply_to, *flight.values(),
                 entry.get("priority", "normal"), int(entry.get("response_requested", False)), attention, request_data))


def prune(con, now):
    con.execute("DELETE FROM native_communications WHERE at<?", (now - HISTORY_SECONDS,))
    con.execute("""DELETE FROM hoppie_review WHERE source='native' AND NOT EXISTS
                   (SELECT 1 FROM native_communications n WHERE n.id=hoppie_review.ref)""")


def request_key(actor, body):
    key = body.get("request_id")
    if not isinstance(key, str) or not re.fullmatch(r"[a-f0-9]{32}", key) or body.get("confirmed") is not True:
        raise Rejected("Confirm the transmission before sending.")
    return f"manual:{actor}:{key}"


def message_options(body):
    priority, response = body.get("priority", "normal"), body.get("response_requested", False)
    if priority not in PRIORITIES or type(response) is not bool:
        raise Rejected("Choose a valid company message priority and response option.")
    return priority, response


def send_native(db, actor, body, can_send, resolve, *, code="", important):
    text = clean_body(body.get("message"), 1001)
    if not text or len(text) > 1000 or text != body["message"]:
        raise Rejected("Enter 1–1,000 printable characters or line breaks.")
    if code and code.lower() in text.lower():
        raise Rejected("The message contains protected text.")
    key = request_key(actor, body)
    pid, booked = body.get("pilot_id"), body.get("booking_at")
    reply = body.get("reply_ref")
    priority, response = message_options(body)
    with closing(db()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        previous = con.execute("SELECT * FROM native_communications WHERE request_key=?", (key,)).fetchone()
        if previous:
            previous_content = (previous["pilot_id"], previous["booking_at"], previous["body"], previous["reply_to"],
                                previous["priority"], bool(previous["response_requested"]))
            if previous_content != (pid, booked, text, reply, priority, response):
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
                     important=priority == "urgent" or response or important(text), hoppie=None,
                     priority=priority, response_requested=response)
        entry["from"] = "PAC OCC"
        insert(con, booking, pid, entry, direction="out", origin="staff", status="available",
               callsign=route["recipient"], actor=actor, request_key=key, reply_to=reply)
        append_uplink(booking, entry)
        con.execute("UPDATE bookings SET data=? WHERE pilot_id=? AND requested_at=?", (json.dumps(booking), pid, booked))
        prune(con, now)
    return dict(id=entry["id"], status="available", duplicate=False)


def native_text(value, limit=NATIVE_TEXT_LIMIT, *, required=True):
    if value in (None, "") and not required:
        return ""
    value = value.replace("\r\n", "\n").strip() if isinstance(value, str) else ""
    if len(value) > limit or value != clean_body(value, limit) or (required and not value):
        raise Rejected(f"Enter {'1–' if required else 'up to '}{limit} printable characters or line breaks.")
    return value


def uuid_text(value):
    return isinstance(value, str) and re.fullmatch(r"[a-f0-9]{32}", value) is not None


def observed_at(stamp, now):
    return min(stamp, now) if type(stamp) in (int, float) and now - HISTORY_SECONDS < stamp <= now + 300 else now


def pilot_request(body):
    """Validate the cockpit fields independently of the booking and any simulator."""
    kind = body.get("type")
    if not isinstance(kind, str) or kind not in REQUEST_LABELS:
        raise Rejected("Choose a company message type.")
    fields = {"type": kind}
    if kind == "reply":
        ref = body.get("reply_to")
        quick = body.get("quick") or ""
        if not uuid_text(ref) or not isinstance(quick, str) or (quick and quick not in QUICK_REPLIES):
            raise Rejected("Choose a received company message and a valid reply.")
        fields.update(reply_to=ref, quick=quick, text=native_text(body.get("text"), required=not quick))
    elif kind == "position":
        values = body.get("position")
        limits = {"lat": (-90, 90), "lon": (-180, 180), "alt_ft": (-2000, 70000)}
        if not isinstance(values, dict) or any(type(values.get(key)) not in (int, float) or not lo <= values[key] <= hi
                                                for key, (lo, hi) in limits.items()):
            raise Rejected("A valid simulator position is required. Start tracking to send a position report.")
        fields["position"] = {key: round(values[key], 4 if key != "alt_ft" else 0) for key in limits}
    elif kind == "revised_eta":
        eta = body.get("eta")
        if not isinstance(eta, str) or not re.fullmatch(r"(?:[01][0-9]|2[0-3])[0-5][0-9]", eta):
            raise Rejected("Enter the revised ETA as four UTC digits, such as 2130.")
        fields["eta"] = eta
    elif kind == "fuel_uplift":
        lbs = body.get("pounds")
        if isinstance(lbs, str) and re.fullmatch(r"[0-9]{1,7}", lbs):
            lbs = int(lbs)
        if type(lbs) is not int or not 1 <= lbs <= 1_000_000:
            raise Rejected("Enter the requested fuel uplift in whole pounds.")
        fields.update(pounds=lbs, text=native_text(body.get("text"), required=False))
    elif kind in ("ground_handling", "crew"):
        options = ("ramp", "equipment", "loading", "other") if kind == "ground_handling" else ("transport", "accommodation", "both")
        service = body.get("service")
        if service not in options:
            raise Rejected("Choose the service needed.")
        fields.update(service=service, text=native_text(body.get("text"), required=False))
    elif kind == "reroute":
        fields.update(route=native_text(body.get("route"), 160, required=False), text=native_text(body.get("text")))
    elif kind == "cargo_discrepancy":
        issue = body.get("issue") or "other"
        if issue not in ("missing", "damaged", "weight", "documentation", "other"):
            raise Rejected("Choose a valid cargo discrepancy.")
        reference = native_text(body.get("reference"), 30, required=False)
        if reference and not re.fullmatch(r"[A-Za-z0-9 -]{1,30}", reference):
            raise Rejected("Enter a valid AWB or ULD reference.")
        fields.update(issue=issue, reference=reference, text=native_text(body.get("text")))
    elif kind in ("dispatch", "text"):
        fields["text"] = native_text(body.get("text"))
    return fields


def pilot_message_body(fields):
    kind = fields["type"]
    if kind == "position":
        point = fields["position"]
        detail = f"{point['lat']:+.4f} {point['lon']:+.4f} ALT {point['alt_ft']:,.0f} FT"
    elif kind == "revised_eta":
        detail = fields["eta"] + "Z"
    elif kind == "reply":
        detail = " ".join(part for part in (QUICK_REPLIES.get(fields["quick"], ""), fields["text"]) if part)
    elif kind == "reroute" and fields["route"]:
        detail = f"PROPOSED ROUTE {fields['route']} · {fields['text']}"
    elif kind == "cargo_discrepancy":
        detail = " · ".join(part for part in (fields["issue"].upper(), fields["reference"], fields["text"]) if part)
    else:
        detail = " ".join(part for part in (fields.get("service", "").upper(),
                          f"{fields['pounds']:,} LB" if "pounds" in fields else "", fields.get("text", "")) if part)
    return f"{REQUEST_LABELS[kind]}  {detail}".rstrip()


def send_pilot(db, pid, body, callsign_for, resolve_response, *, code=""):
    key, wire_id = body.get("booking_at"), body.get("request_id")
    if not uuid_text(wire_id):
        raise Rejected("A company message needs a request ID.")
    fields = pilot_request(body)
    text = pilot_message_body(fields)
    if code and code.lower() in text.lower():
        raise Rejected("The message contains protected text.")
    request_data = json.dumps(fields, sort_keys=True)
    request_id = f"pilot:{pid}:{wire_id}"
    with closing(db()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        previous = con.execute("SELECT id,booking_at,status,request_data FROM native_communications WHERE request_key=?", (request_id,)).fetchone()
        if previous:
            if (previous["booking_at"], previous["request_data"]) != (key, request_data):
                raise Rejected("That request ID was already used for another message.", 409)
            return dict(id=previous["id"], status=previous["status"], duplicate=True)
        booking = booking_identity(con, pid, key)
        kind, original = fields["type"], fields.get("reply_to")
        if original and not con.execute(f"""SELECT 1 FROM native_communications WHERE id=? AND pilot_id=? AND booking_at=?
                                                    AND {AVAILABLE_TELEX}""", (original, pid, key)).fetchone():
            raise Rejected("That received message does not belong to the current booking.", 409)
        now = time.time()
        at = observed_at(body.get("sent_at"), now)
        answer = resolve_response(con, booking, fields)
        status = "processed" if answer else "review"
        callsign = callsign_for(booking, {})
        entry = dict(id=uuid4().hex, at=at, kind=kind, text=text, **{"from": "PAC OCC"})
        insert(con, booking, pid, entry, direction="in", origin="pilot", status=status, callsign=callsign,
               request_key=request_id, reply_to=f"native:{original}" if original else None,
               attention=not answer, request_data=request_data)
        if answer:
            reply = dict(id=uuid4().hex, at=now, kind="company", title=REQUEST_LABELS[kind], text=answer,
                         important=False, hoppie=None, **{"from": "PAC OCC"})
            insert(con, booking, pid, reply, direction="out", origin="automated", status="available", callsign=callsign,
                   reply_to=f"native:{entry['id']}")
            append_uplink(booking, reply)
            con.execute("UPDATE bookings SET data=? WHERE pilot_id=? AND requested_at=?", (json.dumps(booking), pid, key))
        prune(con, now)
    return dict(id=entry["id"], status=status, duplicate=False)


def acknowledge(db, pid, body):
    key, ids, event = body.get("booking_at"), body.get("ids"), body.get("event")
    if event not in ("received", "read") or not isinstance(ids, list) or not 1 <= len(ids) <= 40 or not all(map(uuid_text, ids)):
        raise Rejected("Select valid company messages to acknowledge.")
    with closing(db()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        booking_identity(con, pid, key)
        at = observed_at(body.get("at"), time.time())
        valid = {row[0]: max(at, row[1]) for row in con.execute(f"""SELECT id,at FROM native_communications WHERE pilot_id=? AND booking_at=?
            AND {AVAILABLE_TELEX} AND id IN ({','.join('?' for _ in ids)})""", (pid, key, *ids))}
        if set(valid) != set(ids):
            raise Rejected("These messages do not belong to the current booking.", 409)
        if event == "read":
            con.executemany("""UPDATE native_communications SET received_at=MIN(COALESCE(received_at,?),?),
                                   read_at=MIN(COALESCE(read_at,?),?) WHERE id=?""", [(stamp, stamp, stamp, stamp, ref) for ref, stamp in valid.items()])
        else:
            con.executemany("UPDATE native_communications SET received_at=MIN(COALESCE(received_at,?),?) WHERE id=?",
                            [(stamp, stamp, ref) for ref, stamp in valid.items()])
    return dict(ids=list(valid))


def templates(con):
    rows = con.execute("SELECT * FROM company_message_templates ORDER BY name COLLATE NOCASE,id")
    return [dict(row) | {"response_requested": bool(row["response_requested"])} for row in rows]


def save_template(con, actor, body):
    ref = body.get("id")
    name, text = native_text(body.get("name"), 60), native_text(body.get("body"), 1000)
    if "\n" in name:
        raise Rejected("Enter a single-line template name.")
    priority, response = message_options(body)
    now = time.time()
    if ref is None:
        if con.execute("SELECT COUNT(*) FROM company_message_templates").fetchone()[0] >= 100:
            raise Rejected("The shared template list is full.", 409)
        ref = uuid4().hex
        con.execute("INSERT INTO company_message_templates VALUES (?,?,?,?,?,?,?)", (ref, name, text, priority, response, now, actor))
    elif not uuid_text(ref) or not con.execute("""UPDATE company_message_templates SET name=?,body=?,priority=?,response_requested=?,
                updated_at=?,updated_by=? WHERE id=? AND updated_at=?""",
                (name, text, priority, response, now, actor, ref, body.get("updated_at"))).rowcount:
        raise Rejected("The template changed. Reload it before saving.", 409)
    return dict(id=ref, name=name, body=text, priority=priority, response_requested=response, updated_at=now, updated_by=actor)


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


def sync_recorder(db, pid, key, batch, callsign_for, redact, *, legacy=False):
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
                   callsign=callsign, reply_to=f"native:{scoped(reply)}" if reply else None,
                   attention=category not in ("eta", "fuel") if incoming and not legacy else None)
        con.execute("""DELETE FROM native_communications WHERE id IN (
            SELECT id FROM native_communications WHERE pilot_id=? AND booking_at=? AND request_key IS NULL
            AND kind NOT IN ('loadsheet','off','in') ORDER BY at DESC,id DESC LIMIT -1 OFFSET 1024)""", (pid, key))
        prune(con, now)
    return [entry[0] for entry in batch]
