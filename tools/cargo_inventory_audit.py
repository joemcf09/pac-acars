"""Reconcile warehouse states in an authorized, offline PAC database copy."""
from argparse import ArgumentParser
from collections import Counter, defaultdict
from contextlib import closing
from datetime import datetime
import json
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import cargo_legacy
import cargo_management
import cargo_network
import cargo_orders
import cargo_reconciliation
import warehouses

STATIONS = ("LIMC", "HAAB", "KONT", "KSJC", "EGKK", "YBBN", "EDDP")


def reconcile(con, stations, now, *, settings):
    diagnostic = cargo_reconciliation.diagnostic_evidence(con, cargo_reconciliation.tables_in(con))
    config, _, _ = cargo_management.current(con, settings, cargo_orders.policy(settings))
    unified = cargo_orders.enabled(settings)
    published = warehouses.station_inventory(con, config, now=now, unified=unified, stations=stations)
    aboard = warehouses.onboard_cargo(con)
    manifest_ids, manifest_awbs = cargo_network.current_manifest_refs(con)
    custody = cargo_legacy.evidence_index(con, cargo_reconciliation.tables_in(con))
    categories = defaultdict(lambda: defaultdict(Counter))
    ongoing_rotations = {"ROT:" + row[0] for row in con.execute(
        "SELECT id FROM soc_rotation_instance WHERE status IN ('active','review')")}
    unexplained = defaultdict(Counter)
    for row in con.execute("""SELECT s.id,s.awb,s.origin,s.current_station,s.status,s.booking_key,s.reserved_booking_key,
        s.gross_weight_lbs,s.claimed_by,s.claimed_until,s.data,f.status AS flight_state,f.arr
        FROM cargo_shipments s LEFT JOIN otto_flights f ON s.reserved_booking_key='OTTO:' || f.id
        WHERE s.current_station IN (SELECT value FROM json_each(?)) OR f.arr IN (SELECT value FROM json_each(?))""",
        (json.dumps(stations), json.dumps(stations))):
        status, flight = row["status"], row["flight_state"]
        station = row["arr"] if flight in ("Enroute", "Settling") else row["current_station"]
        if station not in stations:
            continue
        if status in ("WITHDRAWN", "DELIVERED", "DELIVERED_LATE", "HANDED_TO_PARTNER", "EXCEPTION"):
            kind = status.lower()
        elif flight == "Enroute":
            kind = "airborne_inbound"
        elif row["id"] in aboard:
            kind = "aboard_at_ground_stop"
        elif flight == "Settling" or (status == "BOOKED" and cargo_legacy.owner_identity(
                row["reserved_booking_key"] or row["booking_key"]) in custody.pending_reports):
            kind = "arrival_pending_settlement"
        elif status == "AWAITING_PARTNER":
            kind = "waiting_for_interline_partner"
        elif row["id"] in manifest_ids or row["awb"] in manifest_awbs or flight == "Committed":
            kind = "active_manifest"
        elif row["reserved_booking_key"] in ongoing_rotations:
            kind = "active_rotation_reservation"
        elif status == "BOOKED" or row["reserved_booking_key"]:
            kind = "reservation_without_matched_active_manifest" if row["reserved_booking_key"] else "booked_without_transfer_reservation"
            unexplained[station][kind] += row["gross_weight_lbs"] or 0
        else:
            data = cargo_network.shipment_data(row["data"])
            if cargo_network.external_custody(row["booking_key"], data) or data.get("contract") or data.get("contract_id"):
                kind = "waiting_interline_or_contract"
            elif row["claimed_by"] and (not cargo_network.valid_deadline(row["claimed_until"])
                                        or row["claimed_until"] >= now):
                kind = "waiting_claimed_by_pilot"
            elif not data.get("unified_persistent_cargo"):
                kind = "waiting_legacy"
            else:
                kind = "waiting_native" if row["origin"] == station else "waiting_transfer"
        entry = categories[station][kind]
        entry["awbs"] += 1
        entry["lbs"] += row["gross_weight_lbs"] or 0
    rollover = defaultdict(Counter)
    for row, _, _, disposition in cargo_orders.rollover_candidates(con, now):
        if row["current_station"] in stations:
            rollover[row["current_station"]][disposition] += row["gross_weight_lbs"]
    activity = defaultdict(dict)
    for row in con.execute("""SELECT COALESCE(to_station,from_station) AS station,event_type,COUNT(*) AS events,
        MAX(event_time) AS last FROM cargo_movements WHERE event_time BETWEEN ? AND ?
        AND event_type IN ('ORDER_RECEIVED','ORDER_WITHDRAWN','TRANSFER_RELEASED') GROUP BY station,event_type""",
        (now-86400, now)):
        if row["station"] in stations:
            activity[row["station"]][row["event_type"]] = dict(events=row["events"], last=row["last"])
    result = {}
    for station in stations:
        inventory = published[station]
        available = inventory["available_lbs"]
        result[station] = dict(inventory=inventory, exclusive_custody_states=categories[station],
            physical_minus_available_lbs=inventory["physical_lbs"] - available,
            physical_breakdown_difference_lbs=round(inventory["physical_lbs"] - inventory["waiting_lbs"]
                - inventory["reserved_lbs"] - inventory["settling_lbs"] - inventory["awaiting_partner_lbs"], 2),
            unmatched_booked_lbs=unexplained[station], rollover_candidates_lbs=rollover[station],
            activity_last_24h=activity[station])
    return dict(as_of=now, unified=unified, last_stock_cycle=cargo_orders.last_stock_result(con),
                stock_due=cargo_orders.due(con, now, unified=unified),
                intermediate_rollover=settings.get("cargo_intermediate_rollover_enabled", True),
                worker_heartbeat="Process-local heartbeat is only available from the running Staff endpoint.",
                stations=result, **diagnostic)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("--as-of", type=datetime.fromisoformat, required=True)
    parser.add_argument("--settings", type=Path, help="Optional corresponding isolated settings file. Only aggregate output is printed.")
    parser.add_argument("--station", action="append")
    args = parser.parse_args()
    if args.as_of.tzinfo is None:
        parser.error("Provide a timezone for the snapshot timestamp.")
    settings = json.loads(args.settings.read_text()) if args.settings else {}
    with closing(sqlite3.connect(args.database.resolve().as_uri() + "?mode=ro", uri=True)) as con:
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA query_only=ON")
        con.execute("PRAGMA trusted_schema=OFF")
        con.execute("BEGIN")
        try:
            result = reconcile(con, args.station or STATIONS, args.as_of.timestamp(), settings=settings)
        except ValueError as error:
            parser.exit(2, f"{error}\n")
        result["inherited_policy_defaults"] = not args.settings
        print(json.dumps(result, indent=2, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
