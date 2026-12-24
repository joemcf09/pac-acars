#!/usr/bin/env python3
"""Read-only DC-01 inventory reconciliation for an approved SQLite backup."""

import argparse
from collections import Counter, defaultdict
from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import cargo_network
import cargo_orders


CONFIRMED = "confirmed_issue"
REVIEW = "operator_review"
PROTECT = "protect_commitment"
EXTERNAL = "external_coordination"
HISTORICAL = "historical_or_financial"
TERMINAL = {"DELIVERED", "DELIVERED_LATE", "WITHDRAWN"}
TABLES = {"bookings", "acars_checkpoints", "pireps", "pirep_effects", "wallet", "bridge_inbound", "soc_cancellation"}


def timestamp(value):
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise argparse.ArgumentTypeError("Use an ISO-8601 capture time with a UTC offset.") from None
    if result.tzinfo is None:
        raise argparse.ArgumentTypeError("Include the UTC offset of the backup capture time.")
    return result.timestamp()


def booking_index(con, tables):
    current, referenced, active, reports = {}, defaultdict(set), set(), set()
    if "bookings" in tables:
        for row in con.execute("SELECT pilot_id,requested_at,data FROM bookings"):
            bid = cargo_network.shipment_data(row["data"])
            bid.setdefault("requested_at", row["requested_at"])
            key = cargo_network.booking_cargo_key(bid, row["pilot_id"])
            if key is None:
                continue
            released = set(bid.get("cargo_released_ids") or [])
            listed = {s["shipment_id"] for s in (bid.get("dispatch") or {}).get("shipments") or []
                      if s.get("shipment_id") and s["shipment_id"] not in released}
            current[key] = listed
            for sid in listed:
                referenced[sid].add(key)
            start = bid.get("release_start") or {}
            if (start.get("at") and start.get("requested_at") == bid["requested_at"]) or bid.get("soc_started_at"):
                active.add(key)
    if "acars_checkpoints" in tables:
        active.update(f'{r["pilot_id"]}:{r["booking_at"]}' for r in con.execute(
            "SELECT pilot_id,booking_at FROM acars_checkpoints WHERE data IS NOT NULL"))
    if "pireps" in tables:
        reports.update(f'{r["pilot_id"]}:{r["booking_key"]}' for r in con.execute(
            "SELECT pilot_id,booking_key FROM pireps WHERE booking_key IS NOT NULL"))
    return current, referenced, active, reports


def inspect(con, snapshot_at):
    tables = {r["name"] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")} & TABLES
    current, referenced, active, reports = booking_index(con, tables)
    counts, summary = Counter(), Counter()
    issues = []
    known_awbs = {r[0] for r in con.execute("SELECT awb FROM cargo_shipments")}
    custody = defaultdict(list)
    if "bridge_inbound" in tables:
        for r in con.execute("SELECT shipment_id,status FROM bridge_inbound"):
            custody[r["shipment_id"]].append(r["status"])
    cancellations = set()
    if "soc_cancellation" in tables and "bookings" in tables:
        # A sector cancellation does not identify an old cargo owner without its booking snapshot.
        snapshot_columns = {r["name"] for r in con.execute("PRAGMA table_info(manual_pirep_booking_snapshots)")}
        if {"soc", "pilot_id", "booking_key"} <= snapshot_columns:
            cancellations = {f'{r["pilot_id"]}:{r["booking_key"]}' for r in con.execute("""
                SELECT h.pilot_id,h.booking_key FROM manual_pirep_booking_snapshots h
                JOIN soc_cancellation c ON CASE WHEN json_valid(h.soc) THEN json_extract(h.soc,'$.id') END=c.id
                WHERE h.pilot_id=c.pilot_id""")}
    rollover = {r["id"]: kind for r, _, _, kind in cargo_orders.rollover_candidates(con, snapshot_at, intermediate_only=True)}
    for r in con.execute("""SELECT s.*,
            (SELECT m.event_type FROM cargo_movements m WHERE m.shipment_id=s.id
                AND m.event_type IN ('FLIGHT_ARRIVAL','FLIGHT_REJECTED','FLIGHT_REINSTATED',
                    'FLIGHT_NOT_CREDITED','ORDER_WITHDRAWN','BOOKING_CANCELLED',
                    'BOOKING_REINSTATED','SPLIT_LOAD_REVOKED','SPLIT_LOAD_RESTORED','TRANSFER_BOOKED')
                ORDER BY m.event_time DESC,m.id DESC LIMIT 1) AS last_custody_event,
            (SELECT COUNT(*) FROM cargo_movements m WHERE m.shipment_id=s.id
                AND m.event_type='ORDER_WITHDRAWN') AS withdrawals
            FROM cargo_shipments s ORDER BY s.awb"""):
        sid, status = r["id"], r["status"]
        counts[status if status in TERMINAL | {"BOOKED", "AT_STATION", "HELD_AT_STATION", "EXCEPTION"}
               else "unknown"] += 1

        def add(classification, issue):
            summary[classification] += 1
            issues.append({"classification": classification, "issue": issue, "awb": r["awb"],
                           "station": r["current_station"] if cargo_network.station_code(r["current_station"]) else None})

        data = cargo_network.shipment_data(r["data"])
        key = r["reserved_booking_key"] or r["booking_key"]
        external = bool(custody[sid] or data.get("interline") or r["booking_key"].startswith("INTERLINE:"))
        if status == "BOOKED":
            linked = current.get(key)
            if key in active:
                add(PROTECT, "tracking_start_or_recovery_checkpoint")
            if linked is None:
                if "bookings" not in tables:
                    add(REVIEW, "booking_table_unavailable")
                elif key in cancellations:
                    add(CONFIRMED, "booked_after_verified_dated_cancellation")
                elif key in reports:
                    add(HISTORICAL, "booked_with_filed_report_and_no_current_booking")
                else:
                    add(REVIEW, "booked_without_owning_booking")
            elif sid not in linked:
                add(REVIEW, "reserved_by_booking_but_absent_from_manifest")
        if status != "BOOKED" and r["reserved_booking_key"]:
            add(REVIEW, "reservation_on_non_booked_awb")
        owners = referenced.get(sid, set())
        if len(owners) > 1 or (owners and owners != {key}):
            add(REVIEW, "conflicting_manifest_owners")
        if owners and status in TERMINAL:
            add(REVIEW, "terminal_awb_on_current_manifest")
        if any(not cargo_network.station_code(r[col]) for col in ("current_station", "origin", "destination")):
            add(REVIEW, "invalid_station")
        if r["booking_key"].startswith("ORDER:") and not cargo_network.customer_deadline(con, sid, True, data):
            add(REVIEW, "missing_or_invalid_customer_deadline")
        if sid in rollover:
            kind = rollover[sid]
            add(REVIEW if kind != "historical_intermediate" else HISTORICAL, kind)
        if r["booking_key"].startswith("RECOVERY:"):
            units = data.get("unit_details") or []
            parents = data.get("recovery_source_awbs") or []
            source_ref = data.get("recovery_source_ref") or ""
            if not source_ref.startswith("OFFLOAD:"):
                add(HISTORICAL, "legacy_recovery_original_piece_count_unverified")
            if any(p not in known_awbs for p in parents):
                add(REVIEW, "missing_recovery_parent_awb")
            if (not units or sum(p.get("weight_lbs") or 0 for p in units) != r["gross_weight_lbs"]
                    or sum(p.get("pieces") or 0 for p in units) != r["pieces"]):
                add(REVIEW, "recovery_unit_quantity_mismatch")
        if r["withdrawals"] > 1 or (r["withdrawals"] and status != "WITHDRAWN"):
            add(HISTORICAL, "competing_carrier_event_conflicts_with_status")
        if r["last_custody_event"] in {"BOOKING_CANCELLED", "SPLIT_LOAD_REVOKED"} and status != "WITHDRAWN":
            add(REVIEW, "terminal_event_conflicts_with_status")
        if external and (custody[sid] not in (["taken"], ["delivered"], ["released"])
                         or (custody[sid] == ["released"] and status != "WITHDRAWN")
                         or (custody[sid] == ["delivered"] and status not in {"DELIVERED", "DELIVERED_LATE"})):
            add(EXTERNAL, "partner_mirror_and_local_custody_need_review")
    duplicates = 0
    if "wallet" in tables:
        duplicates = con.execute("""SELECT COUNT(*) FROM (
            SELECT pirep_id,pilot_id FROM wallet WHERE pirep_id IS NOT NULL AND kind='flight_pay'
            GROUP BY pirep_id,pilot_id HAVING COUNT(*)>1)""").fetchone()[0]
    return {"snapshot_at": datetime.fromtimestamp(snapshot_at, timezone.utc).isoformat(),
            "optional_tables": sorted(tables), "status_counts": dict(counts), "finding_counts": dict(summary),
            "findings": issues, "potential_duplicate_flight_pay_groups": duplicates,
            "live_activity_coverage": False}


def analyze(snapshot, snapshot_at):
    with closing(sqlite3.connect(snapshot.resolve(strict=True).as_uri() + "?mode=ro", uri=True, timeout=2)) as con:
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA query_only=ON")
        con.execute("PRAGMA trusted_schema=OFF")
        con.execute("BEGIN")
        return inspect(con, snapshot_at)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("--snapshot-at", type=timestamp, required=True, help="Backup capture time with UTC offset")
    parser.add_argument("--json", type=Path, help="Create a new private report containing flagged AWBs")
    args = parser.parse_args()
    try:
        report = analyze(args.snapshot, args.snapshot_at)
        if args.json:
            with args.json.open("x", encoding="utf-8") as output:
                json.dump(report, output, sort_keys=True, indent=2)
                output.write("\n")
    except (OSError, ValueError, TypeError, sqlite3.Error):
        parser.exit(2, "Cannot read that snapshot or create the requested new output file.\n")
    print(f'DC-01 snapshot {report["snapshot_at"]} · {sum(report["status_counts"].values()):,} AWBs')
    for key, count in sorted(report["finding_counts"].items()):
        print(f"{key.replace('_', ' ').title()} — {count:,} findings")
    print("Findings can overlap. Active telemetry and external acknowledgements require operator confirmation.")


if __name__ == "__main__":
    main()
