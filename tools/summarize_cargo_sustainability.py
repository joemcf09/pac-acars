"""Summarize raw runs without averaging rates or silently treating gaps as zero."""
from argparse import ArgumentParser
from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path
from statistics import median

from cargo_sustainability import DAY, INPUT, cargo_orders, expense_case, rollup


def percent(count, total):
    return 100 * count / total if total else None


def fingerprint(value):
    return sha256(json.dumps(value,sort_keys=True,separators=(",",":")).encode()).hexdigest()


def combined(flights):
    known = sum(row["revenue"] for row in flights)
    cost = sum(row["cost"] for row in flights)
    return dict(flights=len(flights), recorded_usd=known, cost_usd=cost, contribution_usd=known-cost)


def anchorage_trips(flights):
    tails = defaultdict(list)
    for row in flights:
        if row["code"]=="B77F":
            tails[row["tail"]].append(row)
    trips = []
    for tail, rows in sorted(tails.items()):
        ordered = sorted(rows, key=lambda row:row["time"])
        for outbound, returning in zip(ordered,ordered[1:]):
            if (outbound["sector"],returning["sector"])!=("PANC>VHHH","VHHH>PANC"):
                continue
            if (outbound["activity"],returning["activity"])!=("commercial","commercial"):
                continue
            trips.append(dict(tail=tail,start_at=outbound["time"],**combined((outbound,returning))))
    return sorted(trips,key=lambda row:row["start_at"])[:5]


def checkpoints(result):
    rows = []
    for probe in result.get("probes",()):
        sectors = probe["sectors"]
        by_station = defaultdict(list)
        for row in sectors:
            by_station[row["origin"]].append(row)
        rows.append(dict(day=probe["day"],
            compatible_station_pct=percent(sum(any(r["feasible_lbs"] for r in items) for items in by_station.values()),
                                           len(by_station)),
            compatible_sector_pct=percent(sum(r["feasible_lbs"]>0 for r in sectors),len(sectors)),
            meaningful_sector_pct=percent(sum(r["meaningful"] for r in sectors),len(sectors)),
            profitable_human_opportunities=sum(r["candidate_profit"] for r in sectors),
            profitable_ready_otto_opportunities=sum(r["candidate_profit"] and r["ready_tails"]>0 for r in sectors),
            gateway_30_pct={origin:sum(r["meaningful"] for r in items) for origin,items in sorted(by_station.items())},
            stations=len(by_station),sectors=len(sectors)))
    return rows


def first_observed_loads(result):
    lanes = {}
    for probe in result.get("probes",()):
        for row in probe["sectors"]:
            lane = f"{row['origin']}>{row['destination']}"
            if lane not in lanes or lanes[lane] is None and row["meaningful"]:
                lanes[lane] = probe["day"] if row["meaningful"] else None
    return lanes


def mixed_phases(result):
    if result["experiment"].get("environment")!="mixed":
        return {}
    flights, daily = result["flights"], result["stock"]["daily"]
    start = daily[0]["start"]
    output = {}
    for name, first, stop in (("regular",0,8),("reduced",8,20),("recovery",20,len(daily))):
        if first>=len(daily):
            continue
        subset = [r for r in flights if start+first*DAY<=r["arrived_at"]<start+stop*DAY]
        output[name] = dict(first_day=first+1,last_day=min(stop,len(daily)),**rollup(subset),
                            delivered=sum(row["delivered"] for row in daily[first:stop]),
                            expired=sum(row["expired"] for row in daily[first:stop]))
    return output


def summary(result, source, expense_assumptions):
    stock = result["stock"]
    flights = result["flights"]
    totals = rollup(flights)
    operator = result["groups"]["operator"]
    included_rotations = result["rotation_summary"]
    round_trips = anchorage_trips(flights)
    stock_rows = stock["daily"]
    timing = result.get("timing",{})
    admissions = timing.get("admitted",{})
    experiment={"model":None,"parameter":1,"environment":"recurring","telemetry":{}} | result["experiment"]
    origin_coverage = [dict(day=day, stock_origins=row["origins_with_unreserved_commercial_stock"],
                            eligible_origins=row["eligible_stock_origins"],
                            stock_origins_pct=percent(row["origins_with_unreserved_commercial_stock"],
                                                     row["eligible_stock_origins"]))
                       for day,row in enumerate(stock_rows,1)
                       if day in (1,3,7,14,30) and "eligible_stock_origins" in row]
    return dict(scenario=result["scenario"], control=result["control"], seed=result["seed"],
                experiment=experiment, source=source.name, sha256=sha256(source.read_bytes()).hexdigest(),
                warmup_days=result["warmup_days"], measured_days=result["measured_days"],
                roster_scope=result.get("roster_scope","broad"),totals=totals,
                timetable_sha256=fingerprint(result["timetable"]),
                demand_configuration_sha256=fingerprint(result["configuration"]),
                carried_manifest_sha256=fingerprint([
                    (r["time"],r["sector"],r["tail"],r["payload_lbs"],
                     [(s["awb"],s["gross_lbs"],s["pieces"],s["origin"],s["destination"]) for s in r["shipments"]])
                    for r in flights]),
                missed_departures=len(result["missed_departures"]), operators=operator,
                outstation_pct=result["groups"]["hub_origin"].get("False",{}).get("utilization_pct"),
                established_pct=result["groups"]["service_density"].get("established",{}).get("utilization_pct"),
                profitable_commercial_otto_pct=percent(operator.get("otto",{}).get("profitable_commercial_complete",0),
                                                       operator.get("otto",{}).get("complete_commercial",0)),
                profitable_rotations_pct=percent(included_rotations["profitable_closed"],
                                                 included_rotations["complete_finance"]),
                rotations=included_rotations, recorded_average_flight_revenue=(
                    totals["recorded_revenue"]/totals["flights"] if totals["flights"] else None),
                known_after_treasury_share_usd=totals["known_contribution"]-totals["human_profit_share"],
                stock=dict(delivered=stock["delivered"],expired=stock["expired"],
                    expired_onward=sum(row["expired_onward"] for row in stock_rows)
                    if all("expired_onward" in row for row in stock_rows) else None,
                    admitted=admissions.get("created"),pending_frozen_awbs=stock["pending_frozen_awbs"],
                    pending_frozen_usd=stock["pending_frozen_usd"],verified_technical_awb_legs=stock["verified_technical_awb_legs"],
                    pending_document_estimates_awbs=stock.get("pending_document_estimates_awbs"),
                    pending_document_estimates_usd=stock.get("pending_document_estimates_usd"),
                    physical={field:sum(row[field] for row in stock_rows) for field in
                              ("admitted_lbs","admitted_pieces","admitted_kg","admitted_cube","delivered_lbs")
                              if field in stock_rows[0]},
                    candidate_awbs=admissions.get("candidate_awbs"),candidate_lbs=admissions.get("candidate_lbs"),
                    waiting_awbs=sum(r["waiting_awbs"] for r in stock_rows)/len(stock_rows),
                    end_waiting_awbs=stock_rows[-1]["waiting_awbs"],end_waiting_lbs=stock_rows[-1]["waiting_lbs"],
                    end_waiting_onward_awbs=stock_rows[-1].get("waiting_onward"),
                    commercial_stock_origin_coverage=origin_coverage,
                    median_of_daily_dwell_hours=median(r["median_delivery_hours"] for r in stock_rows
                                                       if r["median_delivery_hours"] is not None)
                    if stock["delivered"] else None,
                    daily_turnover_pct=stock["daily_turnover_pct"],peak_occupancy_fraction=stock["peak_shed"]),
                costs={name:expense_case(flights,factors) for name,factors in expense_assumptions.items()},
                availability=checkpoints(result),first_meaningful_by_probe_lane=first_observed_loads(result),
                mixed_phases=mixed_phases(result),
                timing=dict(median_stock_ms=(median(timing["stock_seconds"])*1000 if timing.get("stock_seconds") else None),
                            retained_awbs=timing.get("retained_awbs")),
                by_aircraft=result["groups"]["code"], by_direction=result["groups"]["region"],
                by_freight_kind=result["cargo_groups"]["kind"],
                case_studies=dict(panc_vhhh_first_five=round_trips, milan_shanghai=combined([
                    row for row in flights if (row["origin"],row["destination"],row["code"])==("LIMC","ZSPD","B77F")])))


def comparisons(runs):
    grouped = defaultdict(dict)
    for row in runs:
        if row["source"].startswith("primary-") and not row["experiment"]["model"]:
            key = (row["scenario"],row["seed"],row["warmup_days"],row["measured_days"],row["roster_scope"],
                   row["timetable_sha256"],row["demand_configuration_sha256"])
            grouped[key][row["control"]] = row
    metrics = ("recorded_revenue","known_freight_usd","total_cost","known_contribution",
               "known_margin_pct","payload_lbs","utilization_pct","volume_utilization_pct",
               "usd_per_recognized_chargeable_kg","freight_usd_per_tonne_km","human_pay")
    output = []
    for (scenario,seed,warmup,measure,roster_scope,_,_), controls in sorted(grouped.items()):
        for first, second in (("A","B"),("A","C"),("B","D"),("C","D"),("A","D")):
            if first not in controls or second not in controls:
                continue
            baseline, revised = [controls[name]["totals"] for name in (first,second)]
            delta = {metric:revised[metric]-baseline[metric] for metric in metrics
                     if baseline[metric] is not None and revised[metric] is not None}
            output.append(dict(scenario=scenario,seed=seed,warmup=warmup,measure=measure,roster_scope=roster_scope,
                               comparison=first+"→"+second,
                               same_carried_manifest=(controls[first]["carried_manifest_sha256"]==
                                                      controls[second]["carried_manifest_sha256"]),
                               same_operating_cost=abs(delta["total_cost"])<.005,delta=delta))
    return output


def preceding(source):
    measured = json.loads(source.read_text(encoding="utf-8"))
    operations=measured["finances"]["operations"]
    outstations=[row for sector,row in measured["finances"]["groups"]["sector"].items()
                 if sector.split(">")[0] not in cargo_orders.HUBS]
    return {field:measured[field] for field in ("seed","start","days","warmup_days","configuration","generated",
            "delivered","withdrawn","delivered_lbs","network","finances","directions")} | dict(
                payload_pct=percent(operations["pounds"],operations["payload_limit_lbs"]),
                outstation_payload_pct=percent(sum(row["pounds"] for row in outstations),
                                               sum(row["payload_limit_lbs"] for row in outstations)),
                otto_by_flight=measured.get("otto_by_flight"))


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("results",type=Path)
    parser.add_argument("--input",type=Path,default=INPUT)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    expense_assumptions=json.loads(args.input.read_text(encoding="utf-8"))["expense_sensitivity"]
    paths = sorted(path for pattern in ("primary-*.json","organic-*.json","sensitivity-*.json")
                   for path in args.results.glob(pattern) if "smoke" not in path.stem)
    runs = [summary(json.loads(path.read_text(encoding="utf-8")),path,expense_assumptions) for path in paths]
    report = dict(runs=runs,matched_flag_deltas=comparisons(runs),
                  prior={path.stem:preceding(path) for path in sorted(args.results.glob("prior-*.json"))},
                  benchmarks={path.stem:json.loads(path.read_text(encoding="utf-8"))
                              for path in sorted(args.results.glob("stock-*.json"))},
                  diagnostics=json.loads((args.results/"demand-diagnostics.json").read_text(encoding="utf-8")))
    with args.output.open("x",encoding="utf-8") as file:
        json.dump(report,file,indent=2,allow_nan=False)
        file.write("\n")


if __name__ == "__main__":
    main()
