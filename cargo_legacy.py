"""Evidence for legacy custody. An unmatched reference alone authorizes no repair."""
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

import cargo_network as cargo

CLOSED = {"DELIVERED", "DELIVERED_LATE", "WITHDRAWN", "HANDED_TO_PARTNER"}
BOOKING_EVIDENCE = {"bookings", "acars_checkpoints", "pireps", "otto_flights", "soc_rotation_instance",
                    "bridge_inbound", "bridge_handoffs", "cargo_commercial_terms", "cargo_commercial_effects",
                    "cargo_commercial_reviews", "cargo_commercial_review_decisions"}


def owner_identity(key):
    pilot, sep, at = str(key or "").partition(":")
    if sep and pilot.startswith("PAC"):
        try:
            number = Decimal(at)
            if number.is_finite() and number > 0:
                return pilot, number
        except InvalidOperation:
            pass
    return key


def entries(con):
    for row in con.execute("SELECT pilot_id,requested_at,data FROM bookings"):
        data = cargo.shipment_data(row["data"])
        data.setdefault("requested_at", row["requested_at"])
        key = cargo.booking_cargo_key(data, row["pilot_id"])
        if key is None:
            continue
        yield key, data, cargo.held_booking_lines(data)


@dataclass
class CustodyIndex:
    owners: dict = field(default_factory=dict)
    references: dict = field(default_factory=lambda: defaultdict(set))
    started: set = field(default_factory=set)
    reports: set = field(default_factory=set)
    pending_reports: set = field(default_factory=set)
    otto: dict = field(default_factory=dict)
    rotations: dict = field(default_factory=dict)
    cancellations: set = field(default_factory=set)
    missing: set = field(default_factory=set)


def evidence_index(con, tables, *, key_for=owner_identity):
    index = CustodyIndex(missing=BOOKING_EVIDENCE - tables)
    if "bookings" in tables:
        for key, data, lines in entries(con):
            owner = key_for(key)
            index.owners[owner] = {value for line in lines for name in ("shipment_id", "awb")
                                   if isinstance(value := line.get(name), str) and value}
            for reference in index.owners[owner]:
                index.references[reference].add(owner)
            release = data.get("release_start")
            if data.get("soc_started_at") or (isinstance(release, dict) and release.get("at")
                                               and release.get("requested_at") == data["requested_at"]):
                index.started.add(owner)
    if "acars_checkpoints" in tables:
        index.started.update(key_for(f"{pilot}:{at}") for pilot, at in con.execute(
            "SELECT pilot_id,booking_at FROM acars_checkpoints WHERE data IS NOT NULL"))
    if "pireps" in tables:
        columns = {row["name"] for row in con.execute("PRAGMA table_info(pireps)")}
        review = "review_status" if "review_status" in columns else "NULL"
        for pilot, key, status in con.execute(f"SELECT pilot_id,booking_key,{review} FROM pireps WHERE booking_key IS NOT NULL"):
            owner = key_for(f"{pilot}:{key}")
            index.reports.add(owner)
            if status == "Pending":
                index.pending_reports.add(owner)
    if "otto_flights" in tables:
        index.otto = {"OTTO:" + row["id"]: row["status"] for row in con.execute("SELECT id,status FROM otto_flights")}
    if "soc_rotation_instance" in tables:
        index.rotations = {"ROT:" + row["id"]: row["status"] for row in con.execute("SELECT id,status FROM soc_rotation_instance")}
    history_columns = {row["name"] for row in con.execute("PRAGMA table_info(manual_pirep_booking_snapshots)")}
    if "soc_cancellation" in tables and {"pilot_id", "booking_key", "soc"} <= history_columns:
        index.cancellations = {key_for(f"{pilot}:{key}") for pilot, key in con.execute("""
            SELECT h.pilot_id,h.booking_key FROM manual_pirep_booking_snapshots h JOIN soc_cancellation c
            ON CASE WHEN json_valid(h.soc) THEN json_extract(h.soc,'$.id') END=c.id AND h.pilot_id=c.pilot_id""")}
    return index


def custody_owner(index, key):
    owner = owner_identity(key)
    return (owner in index.owners or owner in index.started or owner in index.reports
            or index.otto.get(key) in ("Committed", "Enroute", "Settling")
            or index.rotations.get(key) in ("active", "review"))


def assess(row, data, history, index, held, now, *, onboard=False, protected=False, airports=None):
    """Return visible evidence and, for proven and unprotected cases, one bounded recovery action."""
    found = {}
    key = row.get("reserved_booking_key") or row["booking_key"]
    owner = owner_identity(key)
    sid, awb, status = row["id"], row["awb"], row["status"]
    manifest = index.owners.get(owner)
    linked = set() if manifest is None else manifest & {sid, awb}
    held_awb = sid in held[0] or awb in held[1]
    references = index.references.get(sid, set()) | index.references.get(awb, set())
    active = custody_owner(index, key) or custody_owner(index, row["booking_key"])
    position = "warehouse" if status in cargo.WAITING_STATES else "unresolved"
    action = None
    if onboard:
        position = "retained_aboard"
    elif index.otto.get(key) == "Enroute" and status == "BOOKED":
        position = "airborne"
    elif (index.otto.get(key) == "Settling" and status == "BOOKED") or (owner in index.pending_reports and status == "BOOKED"):
        position = "settling"
    elif status in CLOSED:
        position = "historical"
    elif status == "AWAITING_PARTNER" or protected and cargo.external_custody(row["booking_key"], data):
        position = "partner"
    elif status == "BOOKED" and active:
        position = "booked"
    if position == "settling":
        found["pending_arrival_settlement"] = {"state": index.otto.get(key) or "Human review pending"}
    if onboard and index.rotations.get(key) in ("review", "active"):
        found["retained_rotation_custody"] = True
    if manifest is not None and not linked and row.get("reserved_booking_key"):
        found["reserved_by_booking_but_absent_from_manifest"] = True
    if references - {owner}:
        found["conflicting_manifest_owners"] = True
    if row.get("reserved_booking_key") and status != "BOOKED":
        found["reservation_on_non_booked_awb"] = True
    if status == "BOOKED" and position not in ("airborne", "retained_aboard", "settling"):
        if (owner in index.reports and manifest is None or index.otto.get(key) == "Completed"):
            found["booked_after_completed_operation"] = True
        elif not (active or held_awb or onboard):
            found["booked_without_owning_booking"] = True
            if not row.get("reserved_booking_key"):
                found["provisional_booking_origin_record"] = True
    if held_awb and status in CLOSED:
        found["terminal_awb_on_current_manifest"] = True
    claim = row.get("claimed_until")
    valid_claim_expiry = cargo.valid_deadline(claim)
    expired = row.get("claimed_by") and valid_claim_expiry and claim < now
    if expired:
        found["expired_claim_marker"] = {"until": claim}
    elif row.get("claimed_by") and not valid_claim_expiry:
        found["claim_without_valid_expiry"] = True
    routing = [data[k] for k in ("connection", "truck_from") if data.get(k) is not None]
    routing.extend(row[col] for col in ("current_station", "origin", "destination"))
    if any(not cargo.station_code(stop) or airports is not None and stop not in airports for stop in routing):
        found["invalid_routing_reference"] = True
    path = data.get("organic_export_path", data.get("strategic_export_path"))
    if path is not None and (not isinstance(path, list) or not path or path[-1] != row["destination"]
            or any(not cargo.station_code(stop) or airports is not None and stop not in airports for stop in path)
            or len(set(path)) != len(path)):
        found["invalid_routing_reference"] = True
    if status == "EXCEPTION":
        found["unresolved_custody_state"] = True
    # Compare the last custody movement. An earlier cancellation cannot release a later reservation.
    events = [m for m in history if m["event_type"] in {"BOOKED", "BOOKING_CANCELLED", "BOOKING_REINSTATED",
        "TRANSFER_BOOKED", "TRANSFER_CANCELLED", "TRANSFER_RELEASED", "FLIGHT_ARRIVAL", "FLIGHT_REJECTED",
        "FLIGHT_REINSTATED", "FLIGHT_NOT_CREDITED", "ORDER_WITHDRAWN", "ORDER_ADMIN_WITHDRAWN", "ROTATION_OFFLOADED"}]
    last = events[-1] if events else None
    details = cargo.shipment_data(last["details"]) if last else {}
    explicit_cancel = bool(last and last["event_type"] in ("TRANSFER_CANCELLED", "BOOKING_CANCELLED")
                           and details.get("booking_key") == key and details.get("action") in ("cancelled", "expired")
                           and last["to_station"] == row["current_station"])
    cancelled = explicit_cancel or (owner in index.cancellations and last is not None and last["event_type"] == "TRANSFER_BOOKED"
        and last["event_key"].startswith(f"transfer-booking:{key}:"))
    if status == "BOOKED" and cancelled:
        found["booked_after_verified_dated_cancellation" if owner in index.cancellations else "cancelled_reservation"] = True
    if index.otto.get(key) == "Cancelled" and status == "BOOKED":
        found["cancelled_otto_reservation_requires_review"] = True
    if position == "warehouse" and row.get("claimed_by") and not expired:
        position = "claimed"
    blocked = (protected or active or held_awb or onboard or index.missing or status in CLOSED
               or not isinstance(key, str) or key.startswith(("ROT:", "OTTO:")))
    if not blocked:
        if expired and status in cargo.WAITING_STATES and not row.get("reserved_booking_key") and not row.get("reserved_previous_status"):
            action = "release_expired_claim"
        elif status == "BOOKED" and cancelled and not expired and not row.get("claimed_by") and cargo.station_code(row["current_station"]):
            if (row.get("reserved_booking_key") == key and row.get("reserved_previous_status") in cargo.WAITING_STATES
                    and any(m["event_type"] == "TRANSFER_BOOKED"
                            and m["event_key"] == f"transfer-booking:{key}:{sid}" for m in history)
                    and (not explicit_cancel or last["event_type"] == "TRANSFER_CANCELLED")):
                action = "release_cancelled_transfer"
            elif (explicit_cancel and last["event_type"] == "BOOKING_CANCELLED" and not row.get("reserved_booking_key")
                  and owner != key and row["origin"] == row["current_station"]
                  and all(m["event_type"] in ("BOOKED", "BOOKING_CANCELLED") for m in history)
                  and any(m["event_type"] == "BOOKED" and m["event_key"].startswith(f"booking:{key}:") for m in history)):
                action = "withdraw_cancelled_provisional"
    return found, dict(category=position, recovery=action, movement_id=last["id"] if last else None,
                       owner=key, active=bool(active or held_awb or onboard), evidence_complete=not index.missing)
