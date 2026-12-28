"""Offline VHHH corridor sensitivity using the existing DC-04H flight replay."""
from argparse import ArgumentParser
from collections import Counter, defaultdict
from contextlib import closing, redirect_stdout
from dataclasses import replace
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import cargo_demand
import cargo_management
import cargo_network
import economics
import finance_reporting
from finance_periods import Period
from tools import cargo_network_replay as base
from tools import cargo_sustainability as replay

TARGETS = (15_000, 50_000, 100_000, 150_000, 200_000, 300_000)
MODES = ("daily-otto", "concurrent-unload", "daily-otto-human", "concurrent-through")
CORRIDOR = {"VHHH", "PANC", "KCVG", "KLAX"}
HORIZON = 14


def operation(row):
    return f"PIREP:{row['pirep_id']}" if row["pirep_id"] else row.get(
        "database_operation", f"OTTO:{row['tail']}-{row['time']}")


def ratio(numerator, denominator):
    return round(numerator / denominator, 5) if denominator else None


def revenue_needed(fixed, variable, paid_lbs, revenue):
    margin = revenue - variable
    if fixed <= 0:
        return 0
    return round(fixed * paid_lbs / margin) if paid_lbs and margin > 0 else None


def financial(rows, deliveries):
    result = {name: sum(r[name] or 0 for r in rows) for name in (
        "revenue", "cost", "payload_lbs", "room_lbs", "cube", "volume_room", "known_awb_cents", "unresolved_awbs")}
    result["departures"] = len(rows)
    result["weight_use"] = ratio(result["payload_lbs"], result["room_lbs"])
    result["volume_use"] = ratio(result["cube"], result["volume_room"])
    result["handling"] = sum(r["costs"].get("handling", 0) for r in rows)
    result["fixed_cost"] = result["cost"] - result["handling"]
    result["allocation"] = sum((r["allocated_economics"] or {}).get("aircraft_allocation") or 0 for r in rows)
    result["contribution"] = result["revenue"] - result["cost"]
    result["allocated_contribution"] = result["contribution"] - result["allocation"]
    result["direct_delivered_lbs"] = sum(deliveries.get(operation(r), 0) for r in rows)
    result["empty_legs"] = sum(r["payload_lbs"] == 0 for r in rows)
    result["compatible_offered_lbs"] = sum(r["available_lbs"] for r in rows if r["activity"] != "technical_continue")
    result["fully_allocated_break_even_lb_per_leg"] = revenue_needed(
        result["fixed_cost"] + result["allocation"], result["handling"],
        result["payload_lbs"] / len(rows) if rows else 0, result["revenue"]) if not result["unresolved_awbs"] else None
    if result["payload_lbs"] and result["cube"]:
        result["mix_capacity_lb_per_leg"] = round(min(result["room_lbs"], result["volume_room"]
            * result["payload_lbs"] / result["cube"]) / len(rows))
    else:
        result["mix_capacity_lb_per_leg"] = None
    return result


def reconcile(con, flights, dedicated, start, end):
    operations = [operation(r) for r in flights]
    assert len(operations) == len(set(operations))
    overlaps = con.execute("""SELECT COUNT(*) FROM cargo_commercial_effects a
        JOIN cargo_commercial_effects b ON a.shipment_id=b.shipment_id AND a.id<b.id
        AND a.voided_at IS NULL AND b.voided_at IS NULL
        AND a.lower_bound<b.upper_bound AND b.lower_bound<a.upper_bound""").fetchone()[0]
    assert not overlaps
    assert sum(r["known_awb_cents"] for r in flights) == con.execute("""
        SELECT COALESCE(SUM(amount_cents),0) FROM cargo_commercial_effects
        WHERE voided_at IS NULL AND recorded_at>=? AND recorded_at<?""", (start, end)).fetchone()[0]
    cost_lines = Counter()
    unresolved = []
    for row in dedicated:
        cost_lines.update(row["costs"])
        for awb in row["shipments"]:
            if awb["entitlement"] in replay.UNRESOLVED:
                unresolved.append(dict(operation=operation(row), route=row["route"], awb=awb["awb"],
                    gross_lbs=awb["gross_lbs"], entitlement=awb["entitlement"],
                    document_quote_usd=awb["document_quote_usd"]))
    first, last = (datetime.fromtimestamp(timestamp, timezone.utc) for timestamp in (start, end))
    accounts = finance_reporting.summary(con, Period(first, last, last, "DC-04H corridor"), None,
                                         economics.DEFAULT_START_CAPITAL, end)
    assert len(unresolved) == sum(row["unresolved_awbs"] for row in dedicated)
    return dict(cost_lines=cost_lines, unresolved=unresolved, overlapping_awb_intervals=overlaps,
                network_treasury=accounts["treasury"], network_company_ledger=accounts["company_ledger"])


def rotation_finance(rows, deliveries):
    result = financial(rows, deliveries)
    first = next((r for r in rows if r["origin"] == "VHHH" and r["destination"] == "PANC"), None)
    if first is None:
        result["launch_break_even_na_lbs"] = result["launch_mix_capacity_na_lbs"] = None
        return result
    cohort = {a["awb"] for a in first["shipments"] if a["origin"] == "VHHH"
              and cargo_demand.market_region(a["destination"]) == "NA"}
    result["launch_na_lbs"] = sum(a["gross_lbs"] for a in first["shipments"] if a["awb"] in cohort)
    result["launch_na_recognized_cents"] = sum((a["recognized_cents"] or 0)
            for r in rows for a in r["shipments"] if a["awb"] in cohort)
    attributable_handling = 0
    capacities = []
    for row in rows:
        weight = sum(a["gross_lbs"] for a in row["shipments"] if a["awb"] in cohort)
        cube = sum(a["cube_m3"] or 0 for a in row["shipments"] if a["awb"] in cohort)
        if weight and row["payload_lbs"]:
            attributable_handling += row["costs"].get("handling", 0) * weight / row["payload_lbs"]
            capacity = row["room_lbs"] - row["payload_lbs"] + weight
            if cube and row["volume_room"]:
                capacity = min(capacity, (row["volume_room"] - row["cube"] + cube)*weight/cube)
            capacities.append(max(0, capacity))
    cohort_revenue = result["launch_na_recognized_cents"]/100
    fixed = result["cost"] + result["allocation"] - attributable_handling - (result["revenue"] - cohort_revenue)
    result["launch_break_even_na_lbs"] = revenue_needed(
        fixed, attributable_handling, result["launch_na_lbs"], cohort_revenue) if not result["unresolved_awbs"] else None
    result["launch_mix_capacity_na_lbs"] = round(min(capacities)) if capacities else None
    return result


def panc_connections(con, flights, start, cutoff):
    """Classify direct KCVG/KLAX carriage windows after an actual warehouse unload."""
    onward = defaultdict(list)
    for r in flights:
        # A technical continuation has a frozen aboard manifest and offers no warehouse space.
        if r["origin"] == "PANC" and r["activity"] != "technical_continue":
            onward[r["destination"]].append(r)
    result = defaultdict(Counter)
    for row in con.execute("""SELECT s.id,s.awb,s.destination,s.data,s.status,s.gross_weight_lbs,
            MIN(m.event_time) unloaded
        FROM cargo_shipments s JOIN cargo_movements m ON m.shipment_id=s.id
        WHERE s.origin='VHHH' AND s.created_at>=? AND s.created_at<?
        AND s.destination IN ('KCVG','KLAX') AND s.booking_key LIKE 'ORDER:%'
        AND m.to_station='PANC' AND m.event_type='FLIGHT_ARRIVAL'
        AND json_extract(m.details,'$.native_intermediate_arrival')=1
        AND COALESCE(json_extract(m.details,'$.otto_routing.technical_stop'),0)=0
        GROUP BY s.id""", (start,cutoff)):
        stats = result[row["destination"]]
        weight = row["gross_weight_lbs"]
        stats["warehouse_arrival_lbs"] += weight
        deadline = cargo_network.customer_deadline(con,row["id"],True,json.loads(row["data"]))
        candidates = [r for r in onward[row["destination"]] if r["time"] >= row["unloaded"]]
        actual = next((r for r in candidates if any(a["awb"]==row["awb"] for a in r["shipments"])),None)
        if actual:
            status = "boarded_late_direct_lbs" if deadline and actual["arrived_at"]>deadline else "boarded_direct_lbs"
        elif row["status"].startswith("DELIVERED"):
            status = "delivered_via_other_path_lbs"
        elif not deadline:
            status = "unknown_deadline_lbs"
        elif any(r["arrived_at"]<=deadline for r in candidates):
            status = "timed_direct_window_without_boarding_lbs"
        else:
            status = "no_timely_direct_window_lbs"
        stats[status] += weight
    return result


class Trial(base.NetworkTrial):
    def __init__(self, data, mode, routes, fleet, missing, reference):
        super().__init__(data, "concurrent-through" if mode == "concurrent-unload" else mode,
                         routes, fleet, missing)
        self.profile = mode
        self.reference = reference

    def operational(self, schedule, start, seed):
        if self.reference:
            return super().operational(schedule, start, seed)
        # Admit 14 daily launch banks, then settle their return movements.
        # No new dedicated rotations start during the two-day runout.
        self.data["days"] = HORIZON + 2
        try:
            duties = super().operational(schedule, start, seed)
        finally:
            self.data["days"] = HORIZON
        retained = {}
        for when, items in duties.items():
            retained[when] = []
            for item in items:
                if item.tail.startswith("H") and int(item.rotation.rsplit("/", 1)[1]) >= HORIZON:
                    continue
                if self.profile == "concurrent-unload" and item.tail.startswith("HTH"):
                    item = replace(item, activity="commercial")
                retained[when].append(item)
        return retained

    def network_result(self, con, app, config, by_route, schedule, flights, start, end, daily, missed):
        # Mirror the retained $11.97M scope separately from the closed dedicated cohorts.
        focal = {f["rotation"] for f in flights if f["origin"] == "VHHH"}
        broad = [f for f in flights if f["rotation"] in focal or
                 (f["origin"],f["destination"]) in (("PANC","KCVG"),("PANC","KLAX"),("KCVG","PANC"),("KLAX","PANC"))]
        dedicated = [f for f in flights if f["tail"].startswith("H")]
        operations = {operation(row): row for row in dedicated}
        deliveries = Counter()
        for row in con.execute("""SELECT m.pirep_id,json_extract(m.details,'$.otto_id') otto_id,s.gross_weight_lbs
            FROM cargo_movements m JOIN cargo_shipments s ON s.id=m.shipment_id
            WHERE m.event_type='FLIGHT_ARRIVAL' AND m.status LIKE 'DELIVERED%' AND m.event_time>=? AND m.event_time<?""",
            (start,end)):
            key = f"OTTO:{row['otto_id']}" if row["otto_id"] else f"PIREP:{row['pirep_id']}"
            deliveries[key] += row["gross_weight_lbs"]
        planned = defaultdict(list)
        for items in schedule.values():
            for item in items:
                if item.tail.startswith("H"):
                    planned[item.rotation].append(item)
        duty = defaultdict(list)
        sectors = defaultdict(list)
        for row in dedicated:
            duty[row["rotation"]].append(row)
            sectors[row["route"], row["code"], row["operator"]].append(row)
        rotations = []
        for key, items in sorted(planned.items()):
            rows = sorted(duty[key], key=lambda r: r["time"])
            closed = bool(rows and len(rows) == len(items) and rows[0]["origin"] == rows[-1]["destination"]
                          and all(a["destination"] == b["origin"] for a,b in zip(rows,rows[1:])))
            rotations.append(dict(rotation=key, plan=[i.route for i in items], closed=closed,
                                  **rotation_finance(rows,deliveries)))

        cutoff = start + HORIZON*base.DAY
        boarded = {a["awb"] for r in dedicated if r["origin"] == "VHHH"
                   for a in r["shipments"] if a["origin"] == "VHHH"}
        via_panc = {a["awb"] for r in dedicated if r["origin"] == "VHHH" and r["destination"] == "PANC"
                    for a in r["shipments"] if a["origin"] == "VHHH"}
        flow = Counter()
        endpoints = defaultdict(Counter)
        for row in con.execute("""SELECT s.awb,s.destination,s.status,s.current_station,s.gross_weight_lbs,
            json_type(s.data,'$.organic_export_path')='array' supplemental,
            MIN(CASE WHEN m.event_type='FLIGHT_ARRIVAL' AND m.status LIKE 'DELIVERED%' THEN m.event_time END) delivered,
            MAX(CASE WHEN m.event_type='FLIGHT_ARRIVAL' AND m.status LIKE 'DELIVERED%' THEN
                COALESCE('OTTO:'||json_extract(m.details,'$.otto_id'),'PIREP:'||m.pirep_id) END) delivered_operation
            FROM cargo_shipments s LEFT JOIN cargo_movements m ON m.shipment_id=s.id
            WHERE s.origin='VHHH' AND s.booking_key LIKE 'ORDER:%' AND s.created_at>=? AND s.created_at<?
            AND COALESCE(json_extract(s.data,'$.non_commercial'),0)=0 GROUP BY s.id""",(start,cutoff)):
            if cargo_demand.market_region(row["destination"]) != "NA":
                continue
            pounds = row["gross_weight_lbs"]
            for counter in (flow, endpoints[row["destination"]]):
                counter["admitted_lbs"] += pounds
                if row["supplemental"]:
                    counter["supplemental_lbs"] += pounds
                if row["awb"] in boarded:
                    counter["boarded_dedicated_lbs"] += pounds
                if row["awb"] in via_panc:
                    counter["lifted_to_panc_lbs"] += pounds
                if row["delivered"] is not None:
                    counter["delivered_lbs"] += pounds
                    if row["delivered_operation"] in operations:
                        counter["delivered_by_dedicated_lbs"] += pounds
                    if row["awb"] in boarded:
                        counter["delivered_after_dedicated_boarding_lbs"] += pounds
                elif row["status"] == "WITHDRAWN":
                    counter["expired_lbs"] += pounds
                    if row["awb"] in via_panc:
                        counter["expired_after_panc_lift_lbs"] += pounds
                else:
                    counter["open_lbs"] += pounds
                    if row["awb"] in via_panc:
                        counter["open_after_panc_lift_lbs"] += pounds
                    if row["awb"] in via_panc and row["current_station"] == "PANC":
                        counter["open_at_panc_lbs"] += pounds
        flow["tender_candidate_lbs"] = sum(c["generated_lbs"] for (day,region),c in self.tenders.items()
                                            if region == "NA" and day < cutoff)
        assert flow["admitted_lbs"] == flow["delivered_lbs"] + flow["expired_lbs"] + flow["open_lbs"]
        assert all(r["known_awb_cents"] == con.execute("""SELECT COALESCE(SUM(amount_cents),0)
            FROM cargo_commercial_effects WHERE operation=? AND voided_at IS NULL""",(operation(r),)).fetchone()[0]
            for r in dedicated)
        dedicated_total = financial(dedicated,deliveries)
        broad_total = financial(broad,deliveries)
        types = {i.tail:i.code for items in planned.values() for i in items}
        return dict(mode=self.profile, reference=self.reference, days=HORIZON,
            target_na_lbs_day=self.data["export_target_lbs_day"]*self.data["distribution"]["NA"]/100,
            flow=flow, endpoints=endpoints, dedicated=dedicated_total, broad_corridor=broad_total,
            broad_other_contribution=broad_total["contribution"]-dedicated_total["contribution"],
            sector=[dict(route=key[0],type=key[1],operator=key[2],**financial(rows,deliveries))
                    for key, rows in sorted(sectors.items())],
            rotations=rotations, panc_connections=panc_connections(con,flights,start,cutoff), planned_tails=dict(Counter(types.values())),
            catalog_tails=self.existing_fleet, requalified_routes=self.missing,
            reconciliation=reconcile(con, flights, dedicated, start, end),
            missed=[m for m in missed if m["tail"].startswith("H")],
            covered_through_legs=sum(r["activity"]=="technical_continue" and bool(r["shipments"]) for r in dedicated),
            posted_lease_rent_usd=con.execute("""SELECT COALESCE(-SUM(amount),0) FROM company_ledger
                WHERE kind='lease' AND time>=? AND time<?""",(start,end)).fetchone()[0],
            day14_warehouse_lbs={code:daily[HORIZON-1]["stations"].get(code, {}).get("lbs",0)
                                 for code in sorted(CORRIDOR)})


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=MODES, required=True)
    parser.add_argument("--target", type=int, choices=TARGETS, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--reference", action="store_true",
                        help="Repeat the published case with an 80 percent North American allocation and original cutoff")
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Choose a fresh result path.")
    if args.reference and (args.mode, args.target) != ("concurrent-through",150_000):
        parser.error("The published reference is the 150,000 lb airport floor with 80% in North America.")
    data = json.loads(base.INPUT.read_text())
    if not args.reference:
        data["export_target_lbs_day"] = args.target
        data["distribution"] = dict.fromkeys(data["distribution"],0) | {"NA":100}
    with TemporaryDirectory(prefix="dc04h-corridor-") as directory, redirect_stdout(sys.stderr):
        os.environ.update(PAC_DATA_DIR=directory,PAC_STAGING="1")
        import app
        with closing(app.db()) as con:
            fleet = dict(con.execute("SELECT type,COUNT(*) FROM airframes WHERE status='Available' GROUP BY type"))
            when = int(datetime.fromisoformat(data["measured_start_utc"]).replace(tzinfo=timezone.utc).timestamp())
            ready = {r["id"]:r["aircraft"] for r in app.commercial_connectivity(con,when)}
        missing = sorted({key for path in base.THROUGH for key in path if "B748F" not in ready[key]})
        edits = {key:dict(app.ROUTES[key],aircraft=[*app.ROUTES[key]["aircraft"],"B748F"]) for key in missing
                 if args.mode.startswith("concurrent-")}
        with patch.dict(app.ROUTES,edits), patch.object(cargo_management,"MAX_ORGANIC_EXPORT_LBS_DAY",
                                                        max(TARGETS)):
            trial = Trial(data,args.mode,app.ROUTES,fleet,sorted(edits),args.reference)
            inputs = json.loads(replay.INPUT.read_text()) | {"measured_start_utc":data["measured_start_utc"]}
            result = replay.simulate(app,inputs,"balanced","D",data["seed"],0,HORIZON if args.reference else HORIZON+2,0,
                                     roster_scope="catalogue",export_trial=trial)
    args.output.write_text(json.dumps(result["network_capacity"],indent=2,sort_keys=True)+"\n")


if __name__ == "__main__":
    main()
