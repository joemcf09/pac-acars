"""Summarize DC-06 scenario dumps without substituting modeled expenses into the ledger."""
from argparse import ArgumentParser
from collections import Counter, defaultdict
import json
from math import ceil
from pathlib import Path
from statistics import median

FLEET_REFERENCE = Path(__file__).resolve().parents[1] / "data" / "fleet_economics.json"
OWNED_REFERENCE_HOURS_YEAR = 3_000
LEASE_REFERENCE_HOURS_MONTH = 190


def quantiles(values):
    ordered = sorted(values)
    if not ordered:
        return None
    return dict(p10=ordered[ceil(.10 * len(ordered)) - 1], median=median(values),
                p90=ordered[ceil(.90 * len(ordered)) - 1], p95=ordered[ceil(.95 * len(ordered)) - 1])


def flight_metrics(rows):
    pounds = sum(sum(item["gross_lbs"] for item in row["shipments"] if item["kind"] != "equipment") for row in rows)
    gross = sum(row["buildup"]["loaded_lbs"] for row in rows)
    gross_room = sum(row["room_lbs"] for row in rows)
    contribution = sum(row["contribution"] for row in rows)
    hours = sum(row["block_min"] for row in rows) / 60
    return dict(sectors=len(rows), empty=sum(not row["payload_lbs"] for row in rows),
                net_freight_lbs=pounds, gross_payload_lbs=gross, gross_room_lbs=gross_room,
                net_freight_pct_of_gross_room=round(pounds/gross_room*100, 3) if gross_room else None,
                gross_pct=round(gross/gross_room*100, 3) if gross_room else None,
                net_segment_distribution_pct=quantiles([
                    round(100 * sum(line["gross_lbs"] for line in row["shipments"] if line["kind"] != "equipment")
                          / row["room_lbs"], 3) for row in rows if row["room_lbs"]]),
                physical_contribution=contribution, contribution_per_block_hour=round(contribution / hours, 2) if hours else None)


def fleet_sensitivity(report):
    """Hold the exogenous roster's fleet on calendar cost across the measured window."""
    rates = json.loads(FLEET_REFERENCE.read_text())["profiles"]
    fleet = {}
    for planned in sorted(report["timetable"], key=lambda row: row["time"]):
        fleet.setdefault(planned["tail"], planned["code"])
    missing = sorted(set(fleet.values()) - rates.keys())
    recorded = report["totals"]
    embedded_ownership = sum(row["costs"].get("ownership", 0) for row in report["flights"])
    direct = recorded["total_cost"] - embedded_ownership
    result = dict(tails=dict(sorted(fleet.items())), direct_operating_cost=round(direct, 2),
                  direct_contribution=round(recorded["recorded_revenue"]-direct, 2),
                  embedded_hourly_ownership_removed=round(embedded_ownership, 2),
                  missing_rates=missing, operating_result_after_owned_calendar_capital=None,
                  operating_result_after_dry_lease_calendar_rent=None)
    if not missing and fleet:
        days = report["measured_days"]
        owned = sum(rates[code]["owned"] for code in fleet.values()) * OWNED_REFERENCE_HOURS_YEAR * days / 365
        leased = sum(rates[code]["leased"] for code in fleet.values()) * LEASE_REFERENCE_HOURS_MONTH * days / (365/12)
        result.update(modeled_owned_calendar_capital=round(owned, 2),
                      modeled_dry_lease_calendar_rent=round(leased, 2),
                      operating_result_after_owned_calendar_capital=round(recorded["recorded_revenue"]-direct-owned, 2),
                      operating_result_after_dry_lease_calendar_rent=round(recorded["recorded_revenue"]-direct-leased, 2))
    return result



def compact(report):
    totals, stock = report["totals"], report["stock"]
    commercial = [row for row in report["flights"] if row["activity"] != "positioning"]
    domestic = [row for row in commercial if row["origin"].startswith(("K", "PA", "PH"))
                and row["destination"].startswith(("K", "PA", "PH"))]
    groups = {field: defaultdict(list) for field in ("operator", "code", "region", "sector")}
    for row in commercial:
        for field, table in groups.items():
            table[row[field]].append(row)
    road = report.get("dc06_road")
    return dict(
        seed=report["seed"], measured_days=report["measured_days"], warmup_days=report["warmup_days"],
        roster_scope=report["roster_scope"], target_pct=report.get("departure_target"),
        commercial=flight_metrics(commercial), domestic=flight_metrics(domestic),
        sectors_total=totals["flights"], recognized_freight_usd=totals["known_freight_usd"],
        recorded_revenue=totals["recorded_revenue"], expense=totals["total_cost"],
        contribution=totals["known_contribution"], road_sensitivity=road, fleet_sensitivity=fleet_sensitivity(report),
        contribution_after_modeled_road_cost=(totals["known_contribution"] - road["modeled_cost_usd"] if road else None),
        positioning_expense=totals["empty_positioning_cost"],
        maintenance_holds=sum("maint" in row["reason"].lower() for row in report["missed_departures"]),
        missed_departures=dict(Counter(row["reason"] for row in report["missed_departures"])),
        volume_utilization_pct=totals["volume_utilization_pct"], packing=totals["packing"],
        stock={key: stock[key] for key in ("delivered", "expired", "peak_shed", "average_daily_waiting_awbs", "daily_turnover_pct")},
        median_daily_delivery_hours=median(values) if (values := [day["median_delivery_hours"] for day in stock["daily"]
                                                                 if day["median_delivery_hours"] is not None]) else None,
        intake_by_source=report.get("intake_by_source"), market_awards=report.get("departure_market_awards"),
        duration={mode: quantiles(values) for mode in ("stock_seconds", "planning_seconds")
                  if (values := report["timing"].get(mode))},
        groups={field: {group: flight_metrics(rows) for group, rows in sorted(table.items())}
                for field, table in groups.items()}, rotation_summary=report["rotation_summary"])


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("files", type=Path, nargs="+")
    args = parser.parse_args()
    report = {file.stem: compact(json.loads(file.read_text())) for file in args.files}
    print(json.dumps(report, allow_nan=False, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
