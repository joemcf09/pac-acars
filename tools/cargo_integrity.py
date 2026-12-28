#!/usr/bin/env python3
"""Read-only cargo integrity checks for an approved SQLite backup."""

import argparse
from collections import Counter, defaultdict
from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import cargo_legacy
import cargo_network
import cargo_reconciliation
import cargo_orders


CONFIRMED = "confirmed_issue"
REVIEW = "operator_review"
PROTECT = "protect_commitment"
EXTERNAL = "external_coordination"
HISTORICAL = "historical_or_financial"
TERMINAL = {"DELIVERED", "DELIVERED_LATE", "WITHDRAWN"}


def timestamp(value):
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise argparse.ArgumentTypeError("Use an ISO-8601 capture time with a UTC offset.") from None
    if result.tzinfo is None:
        raise argparse.ArgumentTypeError("Include the UTC offset of the backup capture time.")
    return result.timestamp()


def booking_index(con, tables):
    """Keep the capacity replay's original booking keys and return shape."""
    index = cargo_legacy.evidence_index(con, tables, key_for=str)
    return index.owners, index.references, index.started, index.reports


def inspect(con, snapshot_at):
    tables = cargo_reconciliation.tables_in(con)
    diagnostic = cargo_reconciliation.diagnostic_evidence(con, tables)
    index = cargo_legacy.evidence_index(con, tables)
    held = cargo_reconciliation.held_manifests(con, tables)
    from warehouses import onboard_cargo

    onboard = onboard_cargo(con) if {"airframes", "otto_flights", "otto_audit"} <= tables else {}
    counts, summary = Counter(), Counter()
    issues = []
    known_awbs = {r[0] for r in con.execute("SELECT awb FROM cargo_shipments")}
    custody = defaultdict(list)
    if "bridge_inbound" in tables:
        for r in con.execute("SELECT shipment_id,status FROM bridge_inbound"):
            custody[r["shipment_id"]].append(r["status"])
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
        if status == "BOOKED" and cargo_legacy.owner_identity(key) in index.started:
            add(PROTECT, "tracking_start_or_recovery_checkpoint")
        findings, evidence = cargo_legacy.assess(dict(r), data, cargo_reconciliation.movements(con, sid),
            index, held, snapshot_at, onboard=sid in onboard, protected=external)
        for issue in findings:
            classification = (CONFIRMED if evidence["recovery"] and issue in (
                "expired_claim_marker", "booked_after_verified_dated_cancellation", "cancelled_reservation")
                else PROTECT if evidence["active"] else HISTORICAL if status in TERMINAL else REVIEW)
            add(classification, issue)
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
            "live_activity_coverage": False, **diagnostic}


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
    except ValueError as error:
        parser.exit(2, f"{error}\n")
    except (OSError, TypeError, sqlite3.Error):
        parser.exit(2, "Cannot read that snapshot or create the requested new output file.\n")
    print(f'Cargo snapshot {report["snapshot_at"]} · {sum(report["status_counts"].values()):,} AWBs')
    for key, count in sorted(report["finding_counts"].items()):
        print(f"{key.replace('_', ' ').title()} — {count:,} findings")
    print("Findings can overlap. Active telemetry and external acknowledgements require operator confirmation.")


if __name__ == "__main__":
    main()
