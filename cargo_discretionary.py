"""Discretionary release evidence. Cargo movements remain the custody record."""

from itsdangerous import BadSignature, URLSafeTimedSerializer

SETTING = "cargo_discretionary_enabled"
HUMAN = "cargo_discretionary_human"
STAFF = "cargo_discretionary_staff_otto"
RECOVERY = "cargo_discretionary_recommendations"
VERSION = 1
DEFAULTS = {
    SETTING: False, HUMAN: False, STAFF: False, RECOVERY: False,
    "cargo_discretionary_repeat_count": 2,
    "cargo_discretionary_aging_hours": 48,
    "cargo_discretionary_deadline_hours": 24,
}
ACKNOWLEDGEMENT = (
    "I understand that this freight may require an unscheduled onward flight. "
    "Moving it does not extend the customer delivery deadline."
)


def enabled(settings, channel=None):
    return (settings.get("unified_persistent_cargo") is True and settings.get(SETTING) is True
            and (channel is None or settings.get(channel) is True))


def eligible_mission(mission):
    return not (mission.get("training") or mission.get("contract") or mission.get("contract_id")
                or mission.get("legacy_partner") or mission.get("interline") or mission.get("wet_lease")
                or mission.get("direct_cargo") or (mission.get("charter") or {}).get("customer_id")
                or mission.get("category") in ("Ferry", "Checkride"))


def controlled_warehouse(settings, data):
    """Keep the established legacy consolidation scope for legacy AWBs."""
    return (settings is not None and settings.get("unified_persistent_cargo") is True
            and (settings.get(SETTING) is True or settings.get(STAFF) is True
                 or data.get("unified_persistent_cargo") is True))


def classification(*, origin, unload, final, compatible, truck, partner, services, data, detour, restriction=None,
                   discretionary=False):
    evidence = [{"kind": "scheduled", "origin": unload, "destination": final}] if services else []
    if partner:
        evidence.append({"kind": "partner", "origin": unload, "destination": final, "partner": partner})
    if truck:
        evidence.append({"kind": "ground", "origin": unload, "destination": final})
    path = data.get("organic_export_path") or data.get("strategic_export_path") or []
    if compatible and isinstance(path, list) and unload in path and not evidence and unload != final:
        evidence.append({"kind": "planned_route", "stations": path[path.index(unload):]})
    if restriction:
        kind, reason = "prohibited", restriction
    elif compatible:
        if unload == final:
            kind, reason = "direct", "Commercial unloading at the final destination."
        elif truck:
            kind, reason = "ground", "The route supports onward trucking."
        elif partner:
            kind, reason = "partner", "A published Interline gateway serves the final destination."
        elif services:
            kind, reason = "scheduled", "A published route serves the final destination."
        else:
            kind, reason = "inferred", "An established commercial routing supports onward movement."
    elif detour:
        kind, reason = "discretionary_detour", "The transfer exceeds the commercial detour policy."
    elif services:
        kind, reason = "discretionary_transfer", "A published onward route exists, but this transfer differs from the shipment's commercial routing."
    else:
        kind, reason = "discretionary_transfer", "No confirmed onward routing from the commercial unloading point."
    advisory = kind.startswith("discretionary_")
    return dict(classification=kind, reason=reason, automatic_allowed=compatible and not restriction,
                manual_allowed=not restriction and (compatible or discretionary),
                acknowledgement_required=advisory and discretionary, staff_authorization_required=False,
                discretionary=advisory, commercial_unload=unload, origin=origin, onward=evidence)


def reviewed(items):
    return {
        item["id"]: dict(awb=item["awb"], final_destination=item["destination"],
                         pieces=item["pieces"], net_lbs=float(item["gross_weight_lbs"]),
                         volume_m3=(item["data"].get("awb_doc") or {}).get("vol_m3"),
                         customer_deadline=item["customer_deadline"], updated_at=item["updated_at"],
                         routing=item["routing"], policy_version=VERSION)
        for item in items if item.get("routing", {}).get("discretionary")
    }


def review_inputs(booking, actor):
    mission = booking["mission"]
    return dict(actor=actor, mission=mission["id"], aircraft=booking["aircraft"],
                airframe=booking.get("airframe"), offload=sorted(booking.get("offload_units") or []),
                rotation=mission.get("soc_rotation"), charter=mission.get("charter"),
                selected=booking["cargo_transfer_ids"], discretionary=booking["discretionary_cargo"])


def signed_review(secret, booking, actor, token=None, *, verify=False):
    signer = URLSafeTimedSerializer(secret, salt="pac-discretionary-cargo-v1")
    expected = review_inputs(booking, actor)
    if not verify:
        return signer.dumps(expected)
    try:
        actual = signer.loads(token or "", max_age=3600)
    except (BadSignature, TypeError):
        actual = None
    if actual != expected:
        raise ValueError("Review the current load and acknowledge its discretionary freight before release.")


def migrate(con):
    con.execute("""CREATE TABLE IF NOT EXISTS cargo_discretionary_movements (
        id INTEGER PRIMARY KEY, shipment_id TEXT NOT NULL, booking_key TEXT NOT NULL,
        flight_number TEXT, actor TEXT NOT NULL, channel TEXT NOT NULL, origin TEXT NOT NULL,
        unloading TEXT NOT NULL, destination TEXT NOT NULL, classification TEXT NOT NULL,
        reason TEXT NOT NULL, acknowledged_at REAL NOT NULL, deadline REAL, policy_version INTEGER NOT NULL,
        state TEXT NOT NULL, continuation TEXT, arrival_id INTEGER, completed_at REAL,
        UNIQUE (shipment_id,booking_key)
    )""")
    con.execute("""CREATE INDEX IF NOT EXISTS idx_discretionary_open
        ON cargo_discretionary_movements(shipment_id,continuation) WHERE state='released'""")
    con.execute("""CREATE INDEX IF NOT EXISTS idx_discretionary_completed
        ON cargo_discretionary_movements(shipment_id,completed_at)
        WHERE state IN ('completed','diverted')""")
    con.execute("""CREATE INDEX IF NOT EXISTS idx_discretionary_arrival
        ON cargo_discretionary_movements(arrival_id) WHERE arrival_id IS NOT NULL""")


def commit(con, booking, key, sid, now):
    record = (booking.get("discretionary_cargo") or {}).get(sid)
    if not record or not booking.get("discretionary_ack"):
        return
    ack = booking["discretionary_ack"]
    routing = record["routing"]
    con.execute("""INSERT INTO cargo_discretionary_movements
        (shipment_id,booking_key,flight_number,actor,channel,origin,unloading,destination,classification,
         reason,acknowledged_at,deadline,policy_version,state,continuation)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,'released',?)
        ON CONFLICT(shipment_id,booking_key) DO NOTHING""",
        (sid, key, booking["flight_number"], ack["actor"], ack["channel"], routing["origin"],
         routing["commercial_unload"], record["final_destination"], routing["classification"], routing["reason"],
         ack.get("at", now), record["customer_deadline"], record["policy_version"], continuation(booking)))


def continuation(booking):
    rotation = (booking.get("mission") or {}).get("soc_rotation")
    return "ROT:" + rotation["id"] if rotation else booking.get("discretionary_itinerary")


def arrival(con, booking, key, sid, event_key, actual, *, retained, pending, now):
    if retained:
        return
    con.execute("""UPDATE cargo_discretionary_movements
        SET state=CASE WHEN ? THEN 'pending_review' WHEN unloading=? THEN 'completed' ELSE 'diverted' END, completed_at=?,
            arrival_id=(SELECT id FROM cargo_movements WHERE event_key=?)
        WHERE shipment_id=? AND state='released' AND (booking_key=? OR continuation=?)""",
        (pending, actual, now, event_key, sid, key, continuation(booking)))


def cancel(con, key, sid, *, itinerary=None):
    con.execute("""UPDATE cargo_discretionary_movements SET state='cancelled'
        WHERE shipment_id=? AND state='released' AND (booking_key=? OR continuation=?)""", (sid, key, itinerary))


def outcome(con, arrival_id, accepted, keep_cargo):
    con.execute("""UPDATE cargo_discretionary_movements
        SET state=CASE WHEN ? THEN (
                SELECT CASE WHEN unloading=m.to_station THEN 'completed' ELSE 'diverted' END
                FROM cargo_movements m WHERE m.id=arrival_id)
            ELSE 'rejected' END WHERE arrival_id=?""", (accepted or keep_cargo, arrival_id))
