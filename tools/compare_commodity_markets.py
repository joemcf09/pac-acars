#!/usr/bin/env python3
"""Seeded isolated warehouse replay and matched-load PAC financial scenarios."""
import argparse
from collections import Counter, defaultdict
from contextlib import closing, redirect_stdout
from datetime import date, datetime, time, timezone
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import cargo_demand
import cargo_orders
import cargo_revenue
import cargo_supply
import cargo_tariffs
import commodity_catalog
import economics
import shipments
import volume


def stock_replay(initial, routes, fleet, start, days, *, mix, tariff, limit):
    graph = cargo_supply.network(routes)
    # One reproducible service per day on each supported sector. This measures
    # the stock worker against the public network, independent of private logs.
    frequencies = {(dep, arr, ref): 1 for dep, edges in graph.edges.items() for arr, ref in edges}
    pilot = {"id": cargo_orders.ORDER_PILOT, "name": "PAC Operations", "rank": "Dispatch"}
    settings = {cargo_orders.SETTING: True, commodity_catalog.SETTING: mix, cargo_tariffs.SETTING: tariff}
    daily = []
    with closing(sqlite3.connect(":memory:")) as con:
        con.row_factory = sqlite3.Row
        initial.backup(con)
        for day in range(days):
            created = expired = 0
            for tick in range(86400//cargo_orders.TICK_S):
                now = start + day*86400 + tick*cargo_orders.TICK_S
                with con:
                    result = cargo_orders.tick(con, routes, fleet, pilot, settings, now=now, force=True,
                                               payload_limit=limit, published=frequencies)
                created += result["created"]
                expired += result["withdrawn"]
            inventory = con.execute("""SELECT COUNT(*) awbs, COALESCE(SUM(gross_weight_lbs),0) lbs
                    FROM cargo_shipments WHERE status='AT_STATION'""").fetchone()
            daily.append(dict(created=created, expired=expired, on_hand=inventory["awbs"],
                              on_hand_lbs=inventory["lbs"]))

        def metrics():
            return dict(awbs=0, gross_lbs=0, cube_m3=0, chargeable_kg=0, declared_usd=0,
                        valued_awbs=0, projected_full_od_usd=0, equipment_kg=0)

        totals = metrics()
        commodity, services, markets = Counter(), Counter(), defaultdict(metrics)
        lanes = set()
        for row in con.execute("""SELECT s.origin,s.destination,s.data,t.maximum_cents
                FROM cargo_shipments s LEFT JOIN cargo_commercial_terms t ON t.shipment_id=s.id
                WHERE s.booking_key LIKE 'ORDER:%'"""):
            data = json.loads(row["data"])
            key = data.get("commodity_id") or commodity_catalog.classify(data["contents"]) or "unclassified"
            commodity[key] += 1
            services[data["service"]] += 1
            doc = data["awb_doc"]
            kg = cargo_revenue.chargeable_kg(data, {})
            origin, dest = row["origin"], row["destination"]
            lanes.add((origin,dest))
            rate = cargo_revenue.service_tariff(data["service"], cargo_tariffs.distance_nm(origin, dest) or 0)
            projected = (row["maximum_cents"]/100 if row["maximum_cents"] is not None else
                         round(rate*kg, 2))
            market = f"{cargo_demand.market_region(origin)}:{cargo_demand.market_region(dest)}"
            for result in (totals, markets[market]):
                result["awbs"] += 1
                result["gross_lbs"] += data["weight_lbs"]
                result["cube_m3"] += doc["vol_m3"]
                result["chargeable_kg"] += kg
                result["declared_usd"] += doc.get("value") or 0
                result["valued_awbs"] += doc.get("value") is not None
                result["projected_full_od_usd"] += projected
                result["equipment_kg"] += data["weight_lbs"]/volume.LB_PER_KG if data.get("non_commercial") else 0
    return dict(totals=totals, distinct_lanes=len(lanes), served_regions=sorted(markets), daily=daily,
                commodities=dict(commodity.most_common()), services=dict(services.most_common()), markets=dict(markets))


def model_flight(route, code, aircraft, fleet, payload_limit, *, proxy=False):
    import va

    dep, arr = route["origin"]["icao"], route["destination"]["icao"]
    distance = route["distance_nm"]
    limit = min(payload_limit(route, code), aircraft["max_payload_lbs"])
    if limit <= 0 or not distance:
        return None
    block = route.get("target_block_min") or round(economics.planned_block(aircraft,distance))
    fuel = economics.planned_fuel(aircraft, block)
    sector = shipments.sector_for(route.get("cargo"))
    service = shipments.service_for(sector,route.get("priority"))
    density = volume.mission_density(route)
    physical_kg = min(limit*.55, route.get("payload_lbs") or limit*.55) / volume.LB_PER_KG
    if room := volume.effective_capacity_m3(aircraft):
        physical_kg = min(physical_kg, room*.8*density)
    kg = volume.chargeable_kg(physical_kg,physical_kg/density)
    if not kg:
        return None
    base = cargo_revenue.service_tariff(service,distance)
    calibrated, market = cargo_tariffs.quote(service,dep,arr,distance)
    results = {}
    for name, rate in (("baseline",base), ("calibrated",calibrated)):
        # Matched commercial traffic and fuel/funding assumptions. Preserve a
        # fixed illustrative Interline receivable when the optional case is run.
        weights = [(.9,"tariff",rate),(.1,"agreed",2.0)] if proxy else [(1,"tariff",rate)]
        lines = []
        for number,(share, model, price) in enumerate(weights):
            sid = f"scenario-{number}"
            terms = cargo_revenue.frozen_terms(sid,sid,model,dep,arr,distance,price,kg*share,
                    physical_kg*share*volume.LB_PER_KG,round(price*kg*share*100),
                    "interline_agreed:illustrative" if model=="agreed" else "native_order")
            lines.append(dict(id=sid, awb=sid, weight_lbs=terms["weight_lbs"], kind=model, terms=terms,
                              lower=0, upper=cargo_revenue.SCALE, coverage=[], prepaid_lbs=0))
        booking = dict(mission=dict(route,unified_persistent_cargo=True),aircraft=code,freight_rate=base,
                       cargo_commercial=dict(lines=lines, tariff=base))
        delivered = dict(dep=dep,arr=arr,status="Delivered",block_min=block,fuel_used_lbs=fuel,
                         payload_lbs=physical_kg*volume.LB_PER_KG)
        econ = economics.flight_economics(delivered,booking,fleet,{"fuel_price_gal":3.25},distance)
        pilot = va.flight_pay(block,"Captain",econ["profit"])
        results[name] = dict(revenue=econ["revenue"], cost=econ["total_cost"], otto_contribution=econ["profit"],
                             human_pilot_pay=pilot["total"], human_contribution=econ["profit"]-pilot["total"],
                             margin_pct=econ["margin"], revenue_per_chargeable_kg=round(econ["revenue"]/kg,4),
                             revenue_per_tonne_km=round(econ["revenue"]/(physical_kg/1000*distance*1.852),4),
                             interline_revenue=econ["cargo_revenue"].get("interline_revenue_cents",0)/100)
    commodity = commodity_catalog.classify(route.get("cargo"))
    group = commodity_catalog.PROFILES[commodity]["group"] if commodity else "unclassified"
    return dict(route=route["id"], origin=dep, destination=arr,
                direction=f"{cargo_demand.market_region(dep)}:{cargo_demand.market_region(arr)}",
                aircraft=code, service=service, commodity_group=group, market=market,
                chargeable_kg=kg, tonne_km=physical_kg/1000*distance*1.852, **results)


def aggregate(rows):
    results = {}
    for name in ("baseline","calibrated"):
        sums = Counter()
        for row in rows:
            sums.update(row[name])
        n = len(rows)
        results[name] = dict(average_flight_revenue=round(sums["revenue"]/n,2),
                             total_margin_pct=round(100*sums["otto_contribution"]/sums["revenue"],2),
                             revenue_per_chargeable_kg=round(sums["revenue"]/sum(r["chargeable_kg"] for r in rows),4),
                             revenue_per_tonne_km=round(sums["revenue"]/sum(r["tonne_km"] for r in rows),4),
                             average_pilot_pay=round(sums["human_pilot_pay"]/n,2),
                             loss_making_otto=sum(r[name]["otto_contribution"]<0 for r in rows),
                             loss_making_human=sum(r[name]["human_contribution"]<0 for r in rows),
                             total_otto_contribution=round(sums["otto_contribution"],2),
                             total_human_contribution=round(sums["human_contribution"],2))
    return dict(flights=len(rows),**results)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start",default=date(2026,11,9),type=date.fromisoformat)
    parser.add_argument("--days",default=3,type=int,choices=range(2,15))
    parser.add_argument("--scratch",type=Path,default=ROOT,help="Parent of temporary, isolated PAC data")
    args=parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="dc04-replay-",dir=args.scratch) as directory:
        os.environ["PAC_DATA_DIR"] = directory
        shutil.copyfile(ROOT/"data"/"runways.json",Path(directory)/"runways.json")
        with redirect_stdout(sys.stderr):
            import app as A

        routes = list(A.ROUTES.values())
        eligible = [route for route in routes if route["category"] == "Scheduled" and cargo_demand.market_freight(route)]
        start = datetime.combine(args.start,time(),timezone.utc).timestamp()
        graph = cargo_supply.network(routes)
        lift_limits = {}

        def limit(route, code):
            key = route["id"], code
            if key not in lift_limits:
                lift_limits[key] = A.stock_payload_limit(route, code)
            return lift_limits[key]

        with closing(A.db()) as initial:
            warehouse = {}
            for name, mix, tariff in (("baseline", False, False), ("mix_only", True, False), ("both", True, True)):
                warehouse[name] = stock_replay(initial, routes, A.FLEET, start, args.days,
                                               mix=mix, tariff=tariff, limit=limit)
                print(f"Completed {name} warehouse replay", file=sys.stderr)
        flights = [result for r in eligible for code in r["aircraft"]
                   if code in A.FLEET and not A.FLEET[code].get("retired")
                   and (result:=model_flight(r,code,A.FLEET[code],A.FLEET,limit))]
        directions, aircraft, groups = defaultdict(list), defaultdict(list), defaultdict(list)
        for row in flights:
            directions[row["direction"]].append(row)
            aircraft[row["aircraft"]].append(row)
            groups[row["commodity_group"]].append(row)
        interline = next((case for r in eligible if r["origin"]["icao"] == "VHHH" and "B77F" in r["aircraft"]
                          and cargo_tariffs.market_for_route(r["origin"]["icao"], r["destination"]["icao"])
                          and (case := model_flight(r, "B77F", A.FLEET["B77F"], A.FLEET, limit, proxy=True))), None)
        result = dict(start=str(args.start),days=args.days,network=dict(routes=len(routes), stations=len(graph.edges),
            service_edges=sum(len(edges) for edges in graph.edges.values())),warehouse=warehouse,
            financial=dict(network=aggregate(flights),directions={k:aggregate(v) for k,v in sorted(directions.items())},
                           aircraft={k:aggregate(v) for k,v in sorted(aircraft.items())},
                           commodity_groups={k:aggregate(v) for k,v in sorted(groups.items())},
                           flights=flights,interline=interline))
        print(json.dumps(result,indent=2))


if __name__=="__main__":
    main()
