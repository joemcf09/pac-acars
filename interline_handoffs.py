"""Durable gateway handoffs tied to the original AWB and physical arrival."""

import json

import group

AWAITING = "AWAITING_PARTNER"
HANDED = "HANDED_TO_PARTNER"
STATES = {"claimed": HANDED, "delivered": "DELIVERED", "waiting": AWAITING, "released": AWAITING}


def migrate(con):
    con.execute("""CREATE TABLE IF NOT EXISTS bridge_handoffs(
        shipment_id TEXT PRIMARY KEY, ref TEXT NOT NULL UNIQUE, arrival_key TEXT NOT NULL UNIQUE,
        pirep_id INTEGER, otto_id TEXT, partner TEXT NOT NULL, piece TEXT NOT NULL,
        arrived_at REAL NOT NULL, state TEXT NOT NULL DEFAULT 'pending', last_error TEXT,
        CHECK((pirep_id IS NULL) != (otto_id IS NULL)))""")
    con.execute("CREATE INDEX IF NOT EXISTS idx_bridge_handoffs_pending ON bridge_handoffs(state, arrived_at)")


def external(booking_key, data):
    return booking_key.startswith("INTERLINE:") or bool(data.get("interline"))


def partner_for(gateway, destination):
    if destination in (group.GATEWAYS.get(gateway) or {}).get("strips", {}):
        return "PRA"
    return next((partner["code"] for partner in group.partners_at(gateway) if destination in partner["dests"]), None)


def enqueue(con, row, shipment, gateway, partner, flight, arrival_key, now, pirep_id, otto_id):
    sid = shipment["shipment_id"]
    data = json.loads(row["data"])
    ref = f"AWB-{row['awb']}"
    piece = {"ref": ref, "gateway": gateway, "dest": row["destination"],
             "dest_name": (data.get("destination") or {}).get("city") or group.strip_name(row["destination"]),
             "description": row["commodity"] or "Transfer freight", "lb": row["gross_weight_lbs"], "pcs": row["pieces"],
             "shc": data.get("shc") or [], "shipper": row["shipper"], "consignee": row["consignee"],
             "note": row["awb"], "arrived_flight": flight or ""}
    con.execute("""INSERT INTO bridge_handoffs(shipment_id,ref,arrival_key,pirep_id,otto_id,partner,piece,arrived_at)
        VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(shipment_id) DO UPDATE SET
        arrival_key=excluded.arrival_key,pirep_id=excluded.pirep_id,otto_id=excluded.otto_id,partner=excluded.partner,
        piece=excluded.piece,arrived_at=excluded.arrived_at,last_error=NULL WHERE bridge_handoffs.state='pending'""",
        (sid, ref, arrival_key, pirep_id, otto_id, partner, json.dumps(piece), now))


def pending(con, limit=100):
    return con.execute("""SELECT h.* FROM bridge_handoffs h
        JOIN cargo_shipments s ON s.id=h.shipment_id
        JOIN cargo_movements m ON m.event_key=h.arrival_key AND m.shipment_id=s.id
        LEFT JOIN pireps p ON p.id=h.pirep_id
        LEFT JOIN otto_flights o ON o.id=h.otto_id
        WHERE h.state IN ('pending','sending') AND s.status='AWAITING_PARTNER' AND s.reserved_booking_key IS NULL
          AND s.current_station=m.to_station AND m.status='AWAITING_PARTNER' AND m.event_type='FLIGHT_ARRIVAL'
          AND (h.state='sending' OR (p.review_status='Accepted' AND p.demo=0) OR o.status='Completed')
        ORDER BY h.arrived_at LIMIT ?""", (limit,)).fetchall()


def apply_partner_status(con, bridge_id, status, flight, now):
    next_state = STATES.get(status)
    if not next_state:
        return
    row = con.execute("""SELECT h.shipment_id,s.status,s.current_station,s.destination FROM bridge_handoffs h
        JOIN cargo_shipments s ON s.id=h.shipment_id WHERE 'PAC-'||h.ref=? AND h.state='published'""", (bridge_id,)).fetchone()
    if not row or row["status"] == next_state or row["status"] == "DELIVERED":
        return
    at = row["destination"] if next_state == "DELIVERED" else row["current_station"]
    con.execute("UPDATE cargo_shipments SET status=?,current_station=?,updated_at=? WHERE id=?",
                (next_state, at, now, row["shipment_id"]))
    event = {"DELIVERED": "INTERLINE_PARTNER_DELIVERED", HANDED: "INTERLINE_PARTNER_ACCEPTED",
             AWAITING: "INTERLINE_PARTNER_RELEASED"}[next_state]
    revision = con.execute("SELECT MAX(id) FROM cargo_movements WHERE shipment_id=?", (row["shipment_id"],)).fetchone()[0]
    con.execute("""INSERT INTO cargo_movements
        (shipment_id,event_key,event_type,event_time,from_station,to_station,flight_number,status,details)
        VALUES (?,?,?,?,?,?,?,?,?)""",
        (row["shipment_id"], f"{bridge_id}:{event}:{revision}", event, now, row["current_station"], at, flight,
         next_state, json.dumps({"bridge_id": bridge_id})))
