"""Independently audit the final DC-06 replay snapshots and publish 30-day trajectories."""
from argparse import ArgumentParser
from collections import Counter, defaultdict
from contextlib import closing
from datetime import datetime, timedelta, timezone
import gzip
import json
from pathlib import Path
import sqlite3
from statistics import mean, median

from audit_dc06_replay_db import SOURCE, Period, audit
from replay_dc06_validation import CURRENT_RUNTIME, DAY, FIXTURE, MIXED_FIXTURE, ORIGINAL_RUNTIME, inventory_age
from summarize_dc06_replay import compact, fleet_sensitivity, flight_metrics, quantiles


def integrity(database):
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as con:
        result = {}
        queries = {
            "duplicate_final_deliveries": """SELECT COUNT(*) FROM (SELECT shipment_id FROM cargo_movements
                WHERE event_type='FLIGHT_ARRIVAL' AND status IN ('DELIVERED','DELIVERED_LATE')
                GROUP BY shipment_id HAVING COUNT(*)>1)""",
            "duplicate_flight_movements": """SELECT COUNT(*) FROM (SELECT shipment_id,
                COALESCE('pirep:'||pirep_id,'otto:'||json_extract(details,'$.otto_id'),event_key) operation
                FROM cargo_movements WHERE event_type='FLIGHT_ARRIVAL' GROUP BY shipment_id,operation HAVING COUNT(*)>1)""",
            "overlapping_settlement_coverage": """SELECT COUNT(*) FROM (SELECT shipment_id,lower_bound,
                MAX(upper_bound) OVER (PARTITION BY shipment_id ORDER BY lower_bound,id
                    ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING) prior_upper
                FROM cargo_commercial_effects WHERE voided_at IS NULL) WHERE lower_bound<prior_upper""",
            "settled_above_frozen_awb_limit": """SELECT COUNT(*) FROM (SELECT e.shipment_id
                FROM cargo_commercial_effects e JOIN cargo_commercial_terms t ON t.shipment_id=e.shipment_id
                WHERE e.voided_at IS NULL GROUP BY e.shipment_id HAVING SUM(e.amount_cents)>MAX(t.maximum_cents))""",
            "finished_awbs_with_open_reservation": """SELECT COUNT(*) FROM cargo_shipments
                WHERE status IN ('DELIVERED','DELIVERED_LATE','EXPIRED','WITHDRAWN') AND reserved_booking_key IS NOT NULL""",
        }
        for key, sql in queries.items():
            result[key] = con.execute(sql).fetchone()[0]
        if con.execute("SELECT 1 FROM sqlite_master WHERE name='cargo_departure_opportunities'").fetchone():
            result["inconsistent_departure_awards"] = con.execute("""WITH awards AS (
                SELECT json_extract(data,'$.departure_cargo') opportunity, COUNT(*) awbs,SUM(gross_weight_lbs) pounds
                FROM cargo_shipments WHERE json_extract(data,'$.departure_cargo') IS NOT NULL GROUP BY opportunity)
                SELECT COUNT(*) FROM cargo_departure_opportunities o LEFT JOIN awards a USING(opportunity)
                WHERE COALESCE(a.awbs,0)<>o.awbs OR ABS(COALESCE(a.pounds,0)-o.pounds)>.01""").fetchone()[0]
        else:
            result["inconsistent_departure_awards"] = 0
    return result


def costs(flights):
    by_category = Counter()
    for flight in flights:
        by_category.update(flight["costs"])
    return dict(by_category)


def planned_outcomes(run, begin, end):
    identity = lambda row: (row["route"], row["tail"], row["rotation"], row["time"])
    planned = [row for row in run["timetable"] if begin <= row["time"] < end]
    completed = {identity(row) for row in run["flights"]}
    missed = {identity(row): row for row in run["missed_departures"]}
    output = {}
    for group, rows in (("commercial", [r for r in planned if r["activity"] != "positioning"]),
                        ("positioning", [r for r in planned if r["activity"] == "positioning"])):
        match = [missed[identity(r)] for r in rows if identity(r) in missed]
        output[group] = dict(planned=len(rows), observed_complete=sum(identity(r) in completed for r in rows),
                             holds=sum(r.get("maintenance", False) for r in match),
                             misses=dict(Counter(r["reason"] for r in match)))
    return output


def inventory(daily):
    occupancy = [item["occupancy"] for day in daily for item in day["stations"].values()]
    return dict(mean_on_hand_awbs=round(mean(r["waiting_awbs"] for r in daily), 2),
                end_on_hand_awbs=daily[-1]["waiting_awbs"], end_on_hand_lbs=daily[-1]["waiting_lbs"],
                end_overdue_awbs=daily[-1]["overdue_awbs"],
                median_daily_inventory_age_hours=median(r["inventory_age_hours"] or 0 for r in daily),
                end_inventory_age_hours=daily[-1]["inventory_age_hours"],
                mean_daily_occupancy_sum_pct=100*sum(occupancy)/len(daily),
                peak_station_occupancy_pct=round(100*max(occupancy, default=0), 3),
                mean_daily_turnover_pct=round(mean(100*r["delivered"]/max(1,r["waiting_awbs"]+r["delivered"]) for r in daily), 3))


def warehouse_dwell(database, begin, end):
    """Measure stays that ended on a flight, with admission and transfer clocks preserved."""
    def summary(hours):
        return dict(observed_stays=len(hours), mean_hours=round(mean(hours), 3) if hours else None,
                    distribution_hours=quantiles(hours))

    sources = defaultdict(list)
    invalid = 0
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as con:
        durations = con.execute(f"""WITH events AS (
            SELECT {SOURCE} source,m.event_type,m.event_time,m.from_station,m.to_station,m.pirep_id,m.details,
                LAG(m.event_time) OVER history AS entered,
                LAG(m.to_station) OVER history AS entry_station,
                LAG(COALESCE(json_extract(m.details,'$.retained_aboard'),0)
                    OR COALESCE(json_extract(m.details,'$.otto_routing.technical_stop'),0))
                    OVER history AS continued_aboard
            FROM cargo_movements m JOIN cargo_shipments s ON s.id=m.shipment_id
            WHERE m.event_type IN ('ORDER_RECEIVED','INTERLINE_RECEIVED','FLIGHT_ARRIVAL') AND m.event_time<?
                AND NOT COALESCE(json_extract(s.data,'$.non_commercial'),0)
            WINDOW history AS (PARTITION BY m.shipment_id ORDER BY m.event_time,m.id)
        )
        SELECT e.source,COALESCE(f.out_at,e.event_time-p.block_min*60)-e.entered
        FROM events e LEFT JOIN pireps p ON p.id=e.pirep_id
        LEFT JOIN otto_flights f ON f.id=json_extract(e.details,'$.otto_id')
        WHERE e.event_type='FLIGHT_ARRIVAL' AND COALESCE(f.out_at,e.event_time-p.block_min*60)>=?
            AND COALESCE(f.out_at,e.event_time-p.block_min*60)<?
            AND e.from_station=e.entry_station AND NOT e.continued_aboard""", (end + DAY, begin, end))
        for source, seconds in durations:
            if seconds >= 0:
                sources[source].append(seconds/3600)
            else:
                invalid += 1
    return summary([hours for values in sources.values() for hours in values]) | {
        "by_source": {key: summary(values) for key, values in sorted(sources.items())},
        "inconsistent_event_times": invalid,
    }


def loading(flights):
    factors = [100*sum(s["gross_lbs"] for s in r["shipments"] if s["kind"] != "equipment")/r["room_lbs"]
               for r in flights if r["room_lbs"]]
    volume_capacity = sum(r["volume_room"] or 0 for r in flights)
    cube = sum(r["cube"] for r in flights if r["volume_room"])
    positions = sum(r["buildup"]["available_positions"] for r in flights)
    occupied = sum(r["buildup"]["positions"] for r in flights)
    return dict(mean_net_load_factor_pct=round(mean(factors), 3) if factors else None,
                volume_pct=round(100*cube/volume_capacity, 3) if volume_capacity else None,
                uld_position_pct=round(100*occupied/positions, 3) if positions else None)


def round_trip_directions(commercial):
    trips = defaultdict(list)
    for row in commercial:
        trips[row["rotation"]].append(row)
    outbound, returning = [], []
    for rows in trips.values():
        if len(rows) != 2:
            continue
        first, last = sorted(rows, key=lambda row: row["time"])
        if first["origin"] == last["destination"] and first["destination"] == last["origin"]:
            outbound.append(first)
            returning.append(last)
    return {"outbound": flight_metrics(outbound), "return": flight_metrics(returning)}


def period_result(run, database, first, days):
    daily = run["stock"]["daily"][first:first+days]
    start = datetime.fromtimestamp(daily[0]["start"], timezone.utc)
    end = start + timedelta(days=days)
    begin_stamp, end_stamp = start.timestamp(), end.timestamp()
    rows = [row for row in run["flights"] if begin_stamp <= row["arrived_at"] < end_stamp]
    commercial = [row for row in rows if row["activity"] != "positioning"]
    ledger = audit(database, Period(start, end, end, "DC-06 audited replay"))
    ledger["delivered_net_lbs"] = sum(row["net_freight_lbs"] for row in ledger["delivered_markets"])
    finance = ledger["income"]
    hours = sum(row["block_min"] for row in commercial) / 60
    finance["per_commercial_sector"] = round(finance["operating_result"]/len(commercial), 2) if commercial else None
    finance["per_commercial_block_hour"] = round(finance["operating_result"]/hours, 2) if hours else None
    stock = inventory(daily) | {"observed_station_dwell": warehouse_dwell(database, begin_stamp, end_stamp)}
    loading_sectors = [row for row in commercial if row["activity"] != "technical_continue"]
    selected = [row["available_lbs"] for row in loading_sectors]
    return dict(start=start.isoformat(), end=end.isoformat(), days=days, flights=flight_metrics(commercial),
                loading=loading(commercial), positioning=flight_metrics([row for row in rows if row["activity"] == "positioning"]),
                warehouse_loading_sectors=flight_metrics(loading_sectors),
                closed_two_sector_duties=round_trip_directions(commercial),
                median_eligible_lbs=median(selected) if selected else None,
                planned=planned_outcomes(run, begin_stamp, end_stamp), warehouse=stock, ledger=ledger,
                recorded_sector_costs=costs(rows))


def summarize(paths, *, days=90, dated_heavy=False, original=False):
    cohorts = {}
    fleet = {}
    station_universe = defaultdict(set)
    for path in paths:
        with gzip.open(path, "rt") as source:
            run = json.load(source)
        key = run["roster_scope"], run["seed"]
        station_universe[key].update(*(day["stations"] for day in run["stock"]["daily"]))
        arm = run["arm"]
        database = path.with_suffix("").with_suffix(".db")
        # The shared replay refreshes its final warehouse row after settling the
        # last pending arrivals. Read the age at that exact close from the snapshot.
        last = run["stock"]["daily"][-1]
        with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as con:
            last.update(inventory_age(con, last["start"] + DAY))
        context = {name: run["validation"][name] for name in ("starting_fleet", "starting_inventory", "omitted_pilot_duties", "fixture")}
        if run["warmup_days"] != 14 or run["measured_days"] != days or not run["validation"]["maintenance_enabled"]:
            raise ValueError(f"{path} has a mismatched measurement or maintenance configuration.")
        expected_commit = (ORIGINAL_RUNTIME if original else CURRENT_RUNTIME)[arm]
        expected_target = 45 if arm == "B" else None
        expected_fixture = MIXED_FIXTURE if run["roster_scope"] == "catalogue" and not dated_heavy else FIXTURE
        if (run["runtime_commit"], run["departure_target"], run["control"], run["scenario"],
                run["dc06_road_radius_nm"], context["fixture"]) != (expected_commit, expected_target, "D", "balanced", 0, expected_fixture):
            raise ValueError(f"{path} differs from the frozen demand, control, or runtime inputs.")
        config = run["configuration"]
        shared_config = config | {"fields": {name: value for name, value in config["fields"].items()
                                              if name != "departure_target_pct"}}
        paired_inputs = context, run["timetable"], shared_config
        if key in fleet and fleet[key] != paired_inputs:
            raise ValueError(f"The paired starting state, intended work, or shared configuration differs for {key}.")
        fleet[key] = paired_inputs
        cases = cohorts.setdefault(key, {})
        if arm in cases:
            raise ValueError(f"Duplicate arm for {key}: {arm}")
        results = [period_result(run, database, first, min(days-first, 30)) for first in range(0, days, 30)]
        full = period_result(run, database, 0, days)
        groups = compact(run, database)
        if expected_fixture == MIXED_FIXTURE and set(groups["by_availability"]) != {"on_demand_basic", "dated_advanced"}:
            raise ValueError(f"{path} did not complete both Basic and dated commercial sectors.")
        for period in (full, *results):
            if period["ledger"]["treasury"]["bridge_difference"]:
                raise ValueError(f"Treasury bridge difference in {path} at {period['end']}.")
        cases[arm] = dict(runtime_commit=run["runtime_commit"], configuration=run["configuration"],
                          periods=results, full=full, integrity=integrity(database),
                          working_fleet=fleet_sensitivity(run), rotation_summary=run["rotation_summary"],
                          full_rotation_detail=run["rotations"], flight_groups=groups,
                          operating_context=context, maintenance=run["validation"], spot_awards=run.get("departure_market_awards"))
    results = []
    for (roster, seed), arms in sorted(cohorts.items()):
        stations = sorted(station_universe[(roster, seed)])
        for arm in arms.values():
            for period in (arm["full"], *arm["periods"]):
                warehouse = period["warehouse"]
                occupancy_sum = warehouse.pop("mean_daily_occupancy_sum_pct")
                warehouse["mean_station_occupancy_pct"] = round(occupancy_sum/len(stations), 3) if stations else None
        results.append(dict(roster=roster, seed=seed, warehouse_station_universe=stations, arms=arms))
    return results


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("replay", type=Path, nargs="+")
    parser.add_argument("--days", type=int, default=90)
    parser.add_argument("--dated-heavy", action="store_true")
    parser.add_argument("--original-comparison", action="store_true")
    args = parser.parse_args()
    print(json.dumps(summarize(args.replay, days=args.days, dated_heavy=args.dated_heavy,
                               original=args.original_comparison), indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
