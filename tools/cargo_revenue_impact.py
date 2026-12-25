"""Read an authorized PAC logbook snapshot. Never opens the operational app."""
from __future__ import annotations

import argparse
from collections import Counter
from contextlib import closing
from datetime import date, datetime, time, timezone
import json
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import volume


def inspect(con, start, end):
    counts = Counter()
    rows = []
    for p in con.execute("""SELECT id,dep,arr,filed_at,status,detail,payload_lbs,revenue,cost
        FROM pireps WHERE review_status='Accepted' AND COALESCE(demo,0)=0
        AND filed_at>=? AND filed_at<? ORDER BY filed_at,id""", (start, end)):
        try:
            detail = json.loads(p["detail"] or "{}")
            if not isinstance(detail, dict):
                raise ValueError("detail is not an object")
        except (ValueError, TypeError):
            counts["invalid_flight_detail"] += 1
            continue
        if detail.get("cargo_settlement"):
            continue
        economy = detail.get("economics") or {}
        manifest = (detail.get("dispatch") or {}).get("shipments") or []
        if not manifest:
            counts["manifest_unavailable"] += 1
            continue
        tariff = economy.get("freight_rate")
        prepaid = sum(s.get("recovery_prepaid_lbs") or 0 for s in manifest if s.get("transfer"))
        record = dict(pirep_id=p["id"], dep=p["dep"], arr=p["arr"], recorded_revenue=p["revenue"], native=[],
                      prepaid_lbs=prepaid, omitted_tariff_lbs=0, candidate_direct_tariff_cents=0)
        evidence = {
            r["shipment_id"]: r for r in con.execute("""SELECT s.id shipment_id,s.origin,s.destination,s.booking_key,
                m.status,m.from_station,m.to_station,
                EXISTS(SELECT 1 FROM cargo_movements o WHERE o.shipment_id=s.id AND o.event_type='ORDER_RECEIVED') issued,
                EXISTS(SELECT 1 FROM cargo_movements e WHERE e.shipment_id=s.id AND e.event_type='FLIGHT_ARRIVAL'
                               AND e.id<m.id) earlier
                FROM cargo_movements m JOIN cargo_shipments s ON s.id=m.shipment_id
                WHERE m.pirep_id=? AND m.event_type='FLIGHT_ARRIVAL'""", (p["id"],))
        }
        for s in manifest:
            if not s.get("transfer"):
                continue
            row = evidence.get(s.get("shipment_id"))
            if not row:
                counts["missing_transfer_evidence"] += 1
                continue
            if not row["booking_key"].startswith("ORDER:"):
                continue
            weight = s.get("weight_lbs") or 0
            first = not row["earlier"] and row["issued"] and row["from_station"] == row["origin"]
            bucket = "first_pickup" if first else "intermediate_or_unresolved"
            counts[bucket] += 1
            candidate = dict(awb=s.get("awb"), evidence=bucket, weight_lbs=weight,
                             custody=row["status"], candidate_cents=None)
            record["native"].append(candidate)
            if not isinstance(tariff, (float, int)) or tariff <= 0:
                counts["native_without_frozen_tariff"] += 1
                continue
            counts["tariff_transfer_exclusion"] += 1
            record["omitted_tariff_lbs"] += weight
            cube = (s.get("awb_doc") or {}).get("vol_m3")
            if not (first and row["to_station"] == row["destination"] and row["status"] == "DELIVERED"
                    and p["status"] == "Delivered" and isinstance(cube, (int, float)) and cube > 0
                    and weight > 0 and not economy.get("reservation_floor_usd")
                    and p["payload_lbs"] == sum(item.get("weight_lbs") or 0 for item in manifest)):
                counts["unquantified_tariff_awb"] += 1
                continue
            kg = volume.chargeable_kg(weight / volume.LB_PER_KG, cube)
            candidate["candidate_cents"] = round(kg * tariff * 100)
            record["candidate_direct_tariff_cents"] += candidate["candidate_cents"]
        if not record["native"] and not prepaid:
            continue
        # Historic draft estimates were not persisted. Detect the exposure,
        # never assert what an individual pilot was shown.
        record["recovery_estimate_exposure"] = bool(prepaid and tariff is None)
        if record["recovery_estimate_exposure"]:
            counts["recovery_estimate_exposure"] += 1
        own_lbs = sum(s.get("weight_lbs") or 0 for s in manifest if not s.get("transfer"))
        mission_lbs = detail.get("mission_payload_lbs")
        record["manifest_generic_lbs"] = own_lbs
        record["possible_displaced_lbs"] = (min(record["omitted_tariff_lbs"], max(0, mission_lbs - own_lbs))
                                            if isinstance(mission_lbs, (int, float)) else None)
        gap = record["candidate_direct_tariff_cents"]
        record["candidate_share_cents"] = None
        if gap and p["revenue"] is not None and p["cost"] is not None:
            profit = p["revenue"] - p["cost"]
            # Existing PAC positive-profit share. Report the estimate without
            # accessing or posting to the pilot wallet.
            record["candidate_share_cents"] = round(0.05 * (max(0, profit * 100 + gap) - max(0, profit * 100)))
        rows.append(record)
    return dict(classifications=dict(counts),
                candidate_direct_tariff_cents=sum(r["candidate_direct_tariff_cents"] for r in rows),
                candidate_share_cents=sum(r["candidate_share_cents"] or 0 for r in rows),
                flight_count=len(rows), flights=rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("--from", dest="begin", required=True, type=date.fromisoformat)
    parser.add_argument("--until", required=True, type=date.fromisoformat, help="Exclusive UTC date")
    args = parser.parse_args()
    if args.begin >= args.until:
        parser.error("The end date must follow the start date.")
    bounds = [datetime.combine(day, time(), timezone.utc).timestamp() for day in (args.begin, args.until)]
    uri = args.snapshot.resolve(strict=True).as_uri()
    with closing(sqlite3.connect(uri + "?mode=ro", uri=True)) as con:
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA query_only=ON")
        con.execute("BEGIN")
        print(json.dumps(inspect(con, *bounds), indent=2))


if __name__ == "__main__":
    main()
