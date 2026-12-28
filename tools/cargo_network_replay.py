"""Run the matched DC-04H scenario through the integrated PAC replay."""
from argparse import ArgumentParser
from collections import Counter, defaultdict
from contextlib import closing, nullcontext, redirect_stdout
from datetime import datetime, timezone
import importlib.util
import json
import math
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import cargo_demand
import cargo_supply
import economics
import finance_reporting
from finance_periods import Period
import commodity_catalog
from tools import cargo_export_study, cargo_sustainability as replay

INPUT = ROOT / "docs/dc-04/network-replay-inputs.json"
DAY = 86400
TRUNK = ("PAC7001", "PAC7014")
THROUGH = (("PAC7001", "PAC7008", "PAC1469", "PAC7014"),
           ("PAC7001", "PAC7009", "PAC1470", "PAC7014"))


class NetworkTrial(cargo_export_study.Trial):
    def __init__(self, data, mode, routes, existing_fleet, missing, diagnostic_original=False):
        super().__init__("moderate", "diversified", 1, "reference", True)
        self.data = data
        self.mode = mode
        self.trunks = TRUNK
        self.routes = routes
        self.existing_fleet = existing_fleet
        self.missing = missing
        self.diagnostic_original = diagnostic_original
        self.tenders = defaultdict(Counter)

    def overrides(self, original):
        settings = dict(capacity_lbs=self.data["capacity_lbs"], admission_pct=self.data["admission_pct"],
                        organic_export_enabled=True, organic_export_lbs_day=self.data["export_target_lbs_day"],
                        organic_export_distribution=self.data["distribution"],
                        organic_export_gateways=self.data["preferred_gateways"],
                        organic_export_justification="Isolated DC-04H scenario")
        return original | {"VHHH": original.get("VHHH", {}) | settings}

    def rotations(self, app, con, existing, at):
        return existing

    def operational(self, schedule, start, seed):
        end = start + self.data["days"] * DAY
        table = defaultdict(list)
        for when, departures in schedule.items():
            for item in departures:
                if self.mode == "activity-proxy" or (item.route not in TRUNK and item.tail != "CALTECH"):
                    table[when].append(item)
        if self.mode == "activity-proxy":
            return dict(sorted(table.items()))

        def add_rotation(day, label, code, sequence, offset, operator, continuous):
            out = start + day * DAY + offset * 60
            slots = [math.ceil((self.routes[key]["target_block_min"] + self.data["ground_minutes"])/30)*1800
                     for key in sequence]
            # Two tails cover overlapping consecutive daily duties when the
            # turnaround-adjusted rotation exceeds one UTC day.
            repeat = math.ceil(sum(slots)/DAY)
            tail = f"H{label}{day % repeat}"
            rotation = f"{tail}/{day}"
            for index, route in enumerate(sequence):
                activity = ("technical_start", "technical_continue")[index] if continuous and index < 2 else "commercial"
                if out < end:
                    table[out].append(replay.Departure(out, route, code, None, tail, rotation, operator, activity))
                out += slots[index]

        for day in range(self.data["days"]):
            if self.mode == "concurrent-through":
                for index, sequence in enumerate(THROUGH):
                    add_rotation(day, f"TH{index}", "B748F", sequence, index*30, "otto", True)
            else:
                add_rotation(day, "747", "B748F", TRUNK, 0, "otto", False)
            if self.mode == "daily-otto-human" and day % 7 in (0, 2, 4):
                add_rotation(day, "H77", "B77F", TRUNK, 540, "human", False)
                add_rotation(day, "LAX", "MD11F", ("PAC7009", "PAC1470"), 840, "human", False)
        return dict(sorted(table.items()))

    def observe(self, route, shipment, accepted):
        if route["origin"]["icao"] != "VHHH":
            return
        day = int(replay.time.time()) // DAY * DAY
        end = (shipment.get("destination") or {})["icao"]
        region = cargo_demand.market_region(end) or "unknown"
        for group in ("all", region):
            row = self.tenders[day, group]
            row["generated_awbs"] += 1
            row["generated_lbs"] += shipment["weight_lbs"]
            if accepted:
                row["admitted_awbs"] += 1
                row["admitted_lbs"] += shipment["weight_lbs"]

    def result(self, con, flights, start, end):
        # The DC-04F report is for its four export hubs. This trial reports
        # VHHH commercial cohorts against the full physical network below.
        return {"fin03_revision": self.fin03[0]}

    def network_result(self, con, app, config, by_route, schedule, flights, start, end, daily, missed):
        focus = ("VHHH", "PANC", "KCVG", "KLAX", "OMDW", "LIMC")
        windows = {}
        opening = dict.fromkeys(focus, 0)
        for snapshot in daily:
            when = snapshot["start"]
            closing_lbs = {code: snapshot["stations"].get(code, {}).get("lbs", 0) for code in focus}
            windows[when] = dict(date=datetime.fromtimestamp(when, timezone.utc).date().isoformat(),
                                  opening_lbs=opening, closing_lbs=closing_lbs,
                                  tenders={key: dict(self.tenders[when, key]) for key in ("all", *self.data["distribution"])},
                                  commercial=defaultdict(Counter), transport=defaultdict(Counter))
            opening = closing_lbs
        destinations, commodities = defaultdict(Counter), defaultdict(Counter)
        rows = con.execute("""SELECT s.id,s.destination,s.gross_weight_lbs,s.created_at,s.data,s.status,
            MIN(CASE WHEN m.event_type='FLIGHT_ARRIVAL' AND m.from_station='VHHH' THEN m.event_time END) collected,
            MIN(CASE WHEN m.event_type='FLIGHT_ARRIVAL' AND m.status LIKE 'DELIVERED%' THEN m.event_time END) delivered,
            MIN(CASE WHEN m.event_type='ORDER_WITHDRAWN' THEN m.event_time END) expired
            FROM cargo_shipments s LEFT JOIN cargo_movements m ON m.shipment_id=s.id AND m.event_time<?
            WHERE s.origin='VHHH' AND s.booking_key LIKE 'ORDER:%' AND s.created_at>=? AND s.created_at<?
            AND COALESCE(json_extract(s.data,'$.non_commercial'),0)=0 GROUP BY s.id""", (end,start,end))
        for awb in rows:
            final = awb["destination"]
            region = cargo_demand.market_region(final) or "unknown"
            shipment = json.loads(awb["data"])
            commodity = shipment.get("commodity_id") or commodity_catalog.classify(shipment.get("contents") or "") or "unclassified"
            weight = awb["gross_weight_lbs"]
            for event, timestamp in (("admitted", awb["created_at"]), ("collected", awb["collected"]),
                                     ("delivered", awb["delivered"]), ("expired", awb["expired"])):
                if timestamp is not None:
                    day = int(timestamp)//DAY*DAY
                    for counter in (windows[day]["commercial"][region], destinations[final], commodities[commodity]):
                        counter[event+"_lbs"] += weight
                        counter[event+"_awbs"] += 1
            if not (awb["delivered"] or awb["expired"]):
                destinations[final]["outstanding_lbs"] += weight
        focal_rotations = {f["rotation"] for f in flights if f["origin"] == "VHHH"}
        focal = [f for f in flights if f["rotation"] in focal_rotations or (
            (f["origin"], f["destination"]) in (("PANC","KCVG"), ("PANC","KLAX"), ("KCVG","PANC"), ("KLAX","PANC")))]
        for flight in flights:
            day = int(flight["time"])//DAY*DAY
            if day not in windows:
                continue
            for scope in ("network", "VHHH" if flight["origin"] == "VHHH" else ""):
                if not scope:
                    continue
                row = windows[day]["transport"][scope]
                row["departures"] += 1
                row[flight["operator"]+"_departures"] += 1
                row[flight["code"]+"_departures"] += 1
                for key in ("room_lbs","payload_lbs","volume_room","cube","revenue","cost","contribution"):
                    row[key] += flight[key] or 0
        def summarize(rows):
            keys = ("room_lbs", "payload_lbs", "volume_room", "cube", "revenue", "cost", "contribution")
            data = {key: round(sum(row[key] or 0 for row in rows), 2) for key in keys}
            data["weight_utilization"] = data["payload_lbs"]/max(1, data["room_lbs"])
            data["volume_utilization"] = data["cube"]/max(1, data["volume_room"])
            data["margin"] = data["contribution"] / data["revenue"] if data["revenue"] else None
            data["departures_by_type"] = Counter(row["code"] for row in rows)
            data["departures_by_operator"] = Counter(row["operator"] for row in rows)
            return data

        departures = [d for items in schedule.values() for d in items]
        tail_duty = defaultdict(list)
        for d in departures:
            r = by_route[d.route,d.customer]
            if d.tail.startswith("H") or d.rotation in focal_rotations:
                tail_duty[d.tail].append((d.time, r["target_block_min"], d.code, d.route))
        ground = {tail: dict(type=legs[0][2], physical_departures=len(legs),
                   minimum_ground_minutes=min((b[0]-a[0])//60-a[1]
                       for a,b in zip(legs,legs[1:])) if len(legs)>1 else None)
                   for tail, legs in tail_duty.items()}
        region_outcomes = defaultdict(Counter)
        for final, outcome in destinations.items():
            region_outcomes[cargo_demand.market_region(final) or "unknown"].update(outcome)
        opportunity = {key: self.data["export_target_lbs_day"]*share*self.data["days"]/100
                       for key, share in self.data["distribution"].items() if share}
        capacities = {}
        for key, code in (("PAC7001","B748F"), ("PAC7008","B748F"), ("PAC7009","B748F"),
                          ("PAC7009","MD11F"), ("PAC6001","B77F"), ("PAC6003","B77F")):
            route = by_route.get((key,None))
            if route and code in route["aircraft"]:
                capacities[key+":"+code] = round(app.stock_payload_limit(route,code,con=con))
        first, last = (datetime.fromtimestamp(ts, timezone.utc) for ts in (start, end))
        accounts = finance_reporting.summary(con, Period(first,last,last,"DC-04H replay"), None,
                                             economics.DEFAULT_START_CAPITAL,end)
        costs = Counter()
        retained_flights = []
        for row in flights:
            costs.update(row["costs"])
            operation = (f"PIREP:{row['pirep_id']}" if row["pirep_id"] else
                         row.get("database_operation", f"OTTO:{row['tail']}-{row['time']}"))
            retained_flights.append(dict(operation=operation, tail=row["tail"], at=row["time"], route=row["route"],
                operator=row["operator"], revenue=row["revenue"], cost=row["cost"], recognized_awb_cents=row["known_awb_cents"],
                handling=row["costs"].get("handling",0), payload_lbs=row["payload_lbs"], room_lbs=row["room_lbs"],
                loaded_m3=row["cube"], room_m3=row["volume_room"], total_awbs=len(row["shipments"]),
                unresolved_awbs=row["unresolved_awbs"], deferred_awbs=row["deferred_awbs"]))
        effects = defaultdict(Counter)
        for row in con.execute("""SELECT s.status,s.origin,s.destination,s.chargeable_weight_kg gross_kg,
            COUNT(*) effects,SUM(e.amount_cents) cents,SUM(e.upper_bound-e.lower_bound) coverage,
            COALESCE(json_extract(s.data,'$.commodity_group'),'unclassified') commodity
            FROM cargo_commercial_effects e JOIN cargo_shipments s ON s.id=e.shipment_id
            WHERE e.recorded_at>=? AND e.recorded_at<? AND e.voided_at IS NULL GROUP BY s.id""",(start,end)):
            for group, key in (("status",row["status"]), ("commodity",row["commodity"]),
                               ("destination_region",cargo_demand.market_region(row["destination"]) or "unknown")):
                totals = effects[group+"="+key]
                totals.update(awbs=1, effects=row["effects"], recognized_cents=row["cents"], normalized_coverage=row["coverage"])
        recorded_cents = sum(row["recognized_awb_cents"] for row in retained_flights)
        assert recorded_cents == sum(row["recognized_cents"] for key,row in effects.items() if key.startswith("status="))
        overlap = con.execute("""SELECT COUNT(*) FROM cargo_commercial_effects a JOIN cargo_commercial_effects b
            ON a.shipment_id=b.shipment_id AND a.id<b.id AND a.voided_at IS NULL AND b.voided_at IS NULL
            AND a.lower_bound<b.upper_bound AND b.lower_bound<a.upper_bound""").fetchone()[0]
        assert overlap == 0
        pending = con.execute("""SELECT COUNT(*) n,COALESCE(SUM(t.maximum_cents-COALESCE((
            SELECT SUM(amount_cents) FROM cargo_commercial_effects e WHERE e.shipment_id=t.shipment_id
            AND e.voided_at IS NULL),0)),0) cents FROM cargo_commercial_terms t JOIN cargo_shipments s ON s.id=t.shipment_id
            WHERE s.created_at>=? AND s.created_at<? AND s.status IN ('AT_STATION','HELD_AT_STATION','BOOKED')""",
            (start,end)).fetchone()
        custody = [dict(row) for row in con.execute("""WITH carried AS (
            SELECT DISTINCT m.shipment_id FROM cargo_movements m JOIN cargo_shipments s ON s.id=m.shipment_id
            WHERE m.event_type='FLIGHT_ARRIVAL' AND m.event_time>=? AND m.event_time<? AND s.origin='VHHH'
            AND json_extract(m.details,'$.otto_routing.technical_stop')=1)
            SELECT s.destination,s.current_station,s.status,COUNT(*) awbs,SUM(s.gross_weight_lbs) lbs
            FROM carried JOIN cargo_shipments s ON s.id=carried.shipment_id
            GROUP BY s.destination,s.current_station,s.status ORDER BY 1,2,3""",(start,end))]
        audit = dict(company_ledger=accounts["company_ledger"],treasury=accounts["treasury"],
            flights=retained_flights, costs=costs, awb_effects=effects, recognized_cents=recorded_cents,
            overlapping_awb_intervals=overlap, wallet=accounts["wallet"],
            open_frozen_terms=dict(pending), technical_custody=custody,
            closed_deliveries_lbs=sum(row["delivered_lbs"] for row in daily),
            network_expiries_awbs=sum(row["expired"] for row in daily),
            network_admitted_lbs=sum(row["admitted_lbs"] for row in daily),
            warehouse_opening_lbs=0, warehouse_closing_lbs=daily[-1]["waiting_lbs"])

        return dict(mode=self.mode, catalogue_routes=len(by_route), opportunity_lb=opportunity,
                    regions=region_outcomes, destinations=destinations, commodities=commodities,
                    daily=list(windows.values()), network=summarize(flights), vhhh=summarize([f for f in flights
                    if f["origin"]=="VHHH"]), corridor=summarize(focal), starter_available=self.existing_fleet,
                    planned_tails=ground, eligible_payload_lbs=capacities, catalogue_exclusions=self.missing,
                    missed=[m for m in missed if m["tail"] in ground], reconciliation=audit,
                    verified_technical_awb_sectors=con.execute("""SELECT COUNT(*) FROM cargo_movements m JOIN cargo_shipments s
                    ON s.id=m.shipment_id WHERE m.event_type='FLIGHT_ARRIVAL' AND m.event_time>=? AND m.event_time<?
                    AND s.origin='VHHH' AND json_extract(m.details,'$.otto_routing.technical_stop')=1""",
                    (start,end)).fetchone()[0])


def old_engine(path):
    specification = importlib.util.spec_from_file_location("dc04g_supply_baseline", path)
    module = importlib.util.module_from_spec(specification)
    sys.modules[specification.name] = module
    specification.loader.exec_module(module)
    return {key: getattr(module,key) for key in ("network", "recurring_legs", "tender_choices", "strategic_plan")}


def preliminary_engine():
    """Reproduce the rejected flexible-frequency uplift on the scenario's settings."""
    network = cargo_supply.network
    tender_choices = cargo_supply.tender_choices

    def projected(routes, *, recurring=frozenset()):
        graph = network(routes, recurring=recurring)
        graph.recurring = recurring | graph.daily
        graph.schedule_independent = False
        return graph

    def boosted(graph, model, origin, reputations, occupied, now, fleet, published, waiting, config, hubs, **kwargs):
        conversion = .20 / (config["fields"]["published_pct"] / 100)
        evidence = published | {lane: max(published.get(lane, 0), conversion) for lane in graph.daily}
        return tender_choices(graph, model, origin, reputations, occupied, now, fleet, evidence, waiting, config, hubs, **kwargs)

    return patch.multiple(cargo_supply, network=projected, tender_choices=boosted)

def bounded_starter():
    """Test a proportional thin-market allowance without changing established demand."""
    tender_rate = cargo_supply.tender_rate

    def test_rate(model, market, reputations, occupied, now, scale, fleet, published, waiting=0,
                  config=None, *, explain=False, daily=frozenset()):
        dep = market.first["origin"]["icao"]
        has_flexible_sector = False
        for arr in market.path[:1] if market.truck else market.path:
            lane = dep, arr, market.customer_ref
            opportunity = cargo_supply.service_frequency(reputations.get((dep,arr), {}),
                published.get(lane,0),now,config["fields"] if config else None)
            if not opportunity and lane not in daily:
                break
            has_flexible_sector |= not opportunity and lane in daily
            dep = arr
        else:
            if has_flexible_sector and config:
                fields = config["fields"]
                config = config | {"fields": fields | {"baseline": fields["baseline"] * 1.20}}
        return tender_rate(model,market,reputations,occupied,now,scale,fleet,published,waiting,config,
                           explain=explain,daily=daily)

    return patch.object(cargo_supply,"tender_rate",test_rate)

def financial_comparison(baseline, candidate):
    before, after = (run["reconciliation"] for run in (baseline, candidate))
    fields = ("revenue", "cost", "recognized_awb_cents", "handling", "payload_lbs")
    key = lambda f: (f["at"],f["route"],f["tail"],f["operator"])
    prior = {key(f): f for f in before["flights"]}
    proposed = {key(f): f for f in after["flights"]}
    assert len(prior) == len(before["flights"]) and len(proposed) == len(after["flights"])
    overlap = prior.keys() & proposed.keys()
    route_totals = defaultdict(Counter)
    for flight in sorted(overlap):
        row = route_totals[flight[1]]
        row.update({field: proposed[flight][field]-prior[flight][field] for field in fields})
        row["matched_flights"] += 1
    lines = sorted(before["costs"].keys() | after["costs"].keys())
    return dict(mode=candidate["mode"], candidate=candidate["engine"], schedule_model=candidate.get("schedule_model","mixed"),
        harness=candidate.get("harness","preliminary"),
        observed_matched_flights=len(overlap), baseline_only_flights=len(prior)-len(overlap),
        candidate_only_flights=len(proposed)-len(overlap), matched_route_deltas=route_totals,
        recorded_revenue_delta_usd=candidate["network"]["revenue"]-baseline["network"]["revenue"],
        recognized_awb_delta_cents=after["recognized_cents"]-before["recognized_cents"],
        cost_line_deltas_usd={k:after["costs"].get(k,0)-before["costs"].get(k,0) for k in lines},
        treasury_delta_usd=round(after["treasury"]["period_movement"]-before["treasury"]["period_movement"],2))

def combine(paths):
    runs = []
    for path in paths:
        run = json.loads(path.read_text())
        daily = run["daily"]
        target = run["opportunity_lb"]
        stats = run["regions"]
        run["unserved_target_lbs"] = {region: max(0, pounds-stats.get(region, {}).get("delivered_lbs", 0))
                                      for region, pounds in target.items()}
        run["totals_vhhh_tenders"] = Counter()
        for day in daily:
            run["totals_vhhh_tenders"].update(day["tenders"]["all"])
            day["departure_utilization"] = {
                scope: {"weight": row["payload_lbs"]/max(1, row["room_lbs"]),
                        "volume": row["cube"]/max(1, row["volume_room"])}
                for scope, row in day["transport"].items()
            }
        run["required_tails_by_type"] = Counter(row["type"] for row in run["planned_tails"].values())
        runs.append(run)
    def roster_key(run):
        return run["mode"], run["seed"], run.get("schedule_model","mixed"), run.get("harness","preliminary")

    baseline = {roster_key(r):r for r in runs if r["engine"]=="baseline" and "reconciliation" in r}
    comparisons = [financial_comparison(baseline[roster_key(r)],r) for r in runs
                   if r["engine"]!="baseline" and "reconciliation" in r and roster_key(r) in baseline]
    return {"runs": runs, "financial_comparisons": comparisons}

def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=INPUT)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--mode")
    action.add_argument("--combine", type=Path, nargs="+")
    parser.add_argument("--output", required=True, type=Path)
    engine = parser.add_mutually_exclusive_group()
    engine.add_argument("--baseline-supply", type=Path)
    engine.add_argument("--preliminary-supply", type=Path)
    engine.add_argument("--preliminary", action="store_true")
    engine.add_argument("--bounded-starter", action="store_true")
    parser.add_argument("--seed", type=int)
    parser.add_argument("--basic-only", action="store_true")
    parser.add_argument("--diagnostic-original", action="store_true",
                        help="Reproduce the obsolete preliminary technical-continuation lookup")
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Choose a fresh output path.")
    if args.combine:
        args.output.write_text(json.dumps(combine(args.combine), separators=(",", ":"), sort_keys=True)+"\n")
        return
    data = json.loads(args.input.read_text())
    if args.mode not in data["modes"] or data["days"] < 14:
        parser.error("Choose a configured mode and at least 14 days.")
    seed = data["seed"] if args.seed is None else args.seed
    with TemporaryDirectory(prefix="dc04h-network-") as directory, redirect_stdout(sys.stderr):
        os.environ.update(PAC_DATA_DIR=directory,PAC_STAGING="1")
        import app
        with closing(app.db()) as con:
            existing_fleet = {row["type"]:row["n"] for row in con.execute(
                "SELECT type,COUNT(*) n FROM airframes WHERE status='Available' GROUP BY type")}
            at = datetime.fromisoformat(data["measured_start_utc"]).replace(tzinfo=timezone.utc).timestamp()
            active = {r["id"]:r for r in app.commercial_connectivity(con, at)}
            missing = [key for key in {key for path in THROUGH for key in path} if "B748F" not in active[key]["aircraft"]]
        edits = {key: dict(app.ROUTES[key], aircraft=[*app.ROUTES[key]["aircraft"], "B748F"])
                 for key in missing} if args.mode == "concurrent-through" else {}
        module = args.baseline_supply or args.preliminary_supply
        engine = ("baseline" if args.baseline_supply else "preliminary" if args.preliminary_supply or args.preliminary
                  else "bounded" if args.bounded_starter else "accessibility")
        model = (patch.multiple(cargo_supply, **old_engine(module)) if module else
                 preliminary_engine() if args.preliminary else
                 bounded_starter() if args.bounded_starter else nullcontext())
        with patch.dict(app.ROUTES, edits), model:
            inputs = json.loads(replay.INPUT.read_text()) | {"measured_start_utc":data["measured_start_utc"]}
            trial = NetworkTrial(data,args.mode,app.ROUTES,existing_fleet,sorted(missing),args.diagnostic_original)
            result = replay.simulate(app,inputs,"balanced","D",seed,0,data["days"],0,
                                     roster_scope="catalogue-basic" if args.basic_only else "catalogue", export_trial=trial)
    summary = result["network_capacity"] | dict(engine=engine,
                 case=data,seed=seed,schedule_model="basic" if args.basic_only else "mixed",
                 harness="preliminary" if args.diagnostic_original else "verified",timings=dict(retained_awbs=result["timing"]["retained_awbs"],
                 stocking_ticks=result["timing"]["measured_ticks"]), fin03=result["strategic_export"])
    args.output.write_text(json.dumps(summary, indent=2, sort_keys=True)+"\n")


if __name__ == "__main__":
    main()
