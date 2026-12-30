"""Reconcile the daily Pacific 747 duty and fleet-size sensitivities."""
from argparse import ArgumentParser
from collections import Counter, defaultdict
from datetime import datetime, timezone
import gzip
import json
from pathlib import Path
from statistics import mean

from audit_dc06_replay_db import Period, audit
from summarize_dc06_replay import FLEET_REFERENCE, LEASE_REFERENCE_HOURS_MONTH, OWNED_REFERENCE_HOURS_YEAR
from summarize_dc06_validation import integrity


def summarize(path):
    with gzip.open(path, "rt") as source:
        raw = json.load(source)
    start, end = raw["start"], raw["end"]
    period = Period(datetime.fromtimestamp(start, timezone.utc), datetime.fromtimestamp(end, timezone.utc),
                    datetime.fromtimestamp(end, timezone.utc), "Measured Pacific 747 ledger")
    db = path.with_suffix("").with_suffix(".db")
    ledger = audit(db, period)
    if ledger["treasury"]["bridge_difference"]:
        raise ValueError(f"Nonzero treasury bridge in {path}.")
    measured = [duty for duty in raw["duties"] if start <= duty["departure"] < end]
    fails = [miss for miss in raw["misses"] if start <= miss["departure"] < end]
    sectors = [leg for duty in measured for leg in duty["legs"] if leg["status"] == "Completed"]
    closed = [d for d in measured if d["state"] == "completed" and len(d["legs"]) == 4
              and all(leg["status"] == "Completed" for leg in d["legs"])]
    closed_contribution = [sum(leg["revenue"] - leg["cost"] for leg in duty["legs"]) for duty in closed]
    by_sector = defaultdict(Counter)
    for leg in sectors:
        by_sector[f"{leg['dep']}>{leg['arr']}"].update(dict(sectors=1, net_lbs=leg["payload_lbs"],
            gross_lbs=leg["gross_lbs"], allowance_lbs=leg["allowance_lbs"], revenue=leg["revenue"],
            cost=leg["cost"], block_min=leg["block_min"]))
    upkeep = [order for order in raw["validation"]["work_orders"] if start <= (order["inducted"] or 0) < end]
    registry = json.loads(FLEET_REFERENCE.read_text())["profiles"]["B748F"]
    days = raw["measured_days"]
    tails = raw["nominal_fleet"]
    cost_breakdown = Counter()
    for leg in sectors:
        cost_breakdown.update(leg["costs"])
    embedded = cost_breakdown.get("ownership", 0)
    operating_result = sum(leg["revenue"] - leg["cost"] for leg in sectors)
    owned_per_tail = registry["owned"] * OWNED_REFERENCE_HOURS_YEAR * days / 365
    leased_per_tail = registry["leased"] * LEASE_REFERENCE_HOURS_MONTH * days / (365/12)
    days_on_hand = [row["inventory"] for row in raw["warehouse_daily"] if start <= row["at"] < end]
    inventory = {station: dict(mean_pounds=round(mean(day.get(station, [0, 0])[1] for day in days_on_hand), 2),
                              peak_pounds=max(day.get(station, [0, 0])[1] for day in days_on_hand),
                              last_sample_pounds=days_on_hand[-1].get(station, [0, 0])[1])
                 for station in ("VHHH", "PANC", "KCVG", "KLAX")}
    for segment in by_sector.values():
        segment["net_utilization_pct"] = round(100 * segment["net_lbs"] / segment["allowance_lbs"], 3)
    return dict(runtime_commit=raw["runtime_commit"], arm=raw["arm"], reserve=raw["reserve"],
                planned=days, dispatched=len(measured), successful_round_trips=len(closed), completed_sectors=len(sectors),
                closed_round_trips_profitable=sum(result > 0 for result in closed_contribution),
                closed_round_trip_contribution=round(sum(closed_contribution), 2),
                missed_departures=fails, recoveries=[event for event in raw["recovery"] if start <= event["at"] < end],
                maintenance_visits=len(upkeep), downtime_hours=round(sum((o["completed"]-o["inducted"])/3600 for o in upkeep if o["completed"]), 2),
                tails=dict(Counter(duty["tail"] for duty in measured)), by_sector=by_sector,
                total_measured_duty_revenue=sum(leg["revenue"] for leg in sectors), total_measured_duty_cost=sum(leg["cost"] for leg in sectors),
                duty_cost_breakdown=cost_breakdown, measured_duty_contribution=round(operating_result, 2),
                owned_calendar_result=round(operating_result+embedded-owned_per_tail*len(tails), 2),
                dry_lease_calendar_result=round(operating_result+embedded-leased_per_tail*len(tails), 2),
                modeled_owned_cost_per_tail=round(owned_per_tail, 2), modeled_dry_lease_cost_per_tail=round(leased_per_tail, 2),
                recorded_sector_maintenance_expense=cost_breakdown.get("maintenance", 0), inventory_by_station=inventory,
                ledger=ledger, integrity=integrity(db))


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("replay", type=Path, nargs="+")
    args = parser.parse_args()
    print(json.dumps([summarize(path) for path in args.replay], indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
