"""Measure the live freight stock policy in disposable, simulated PAC datasets."""
from argparse import ArgumentParser
from collections import Counter, defaultdict
from contextlib import closing, ExitStack
from datetime import date, datetime, timezone
from functools import lru_cache
import json
import os
from pathlib import Path
import random
from statistics import mean, median
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import cargo_markets
import cargo_network
import cargo_orders
import cargo_revenue
import cargo_supply
import economics
import warehouses
from tools.cargo_capacity_replay import packing_context
from tools.cargo_capacity_baseline import Inputs

DAY = 86400
START = "2026-11-10"
LIFT = {"normal": [56]*7, "reduced": [22]*7, "idle": [0]*7, "recovery": [0]*4+[92]*3,
        "high": [112]*7, "excluded": [56]*7, "legacy": [56]*7}
BANK = (("VHHH", "PANC"), ("PANC", "VHHH"), ("PANC", "KCVG"), ("KCVG", "PANC"),
        ("EDDP", "KCVG"), ("KCVG", "EDDP"), ("SPJC", "KMIA"), ("KMIA", "SPJC"),
        ("PANC", "PABE"), ("KCVG", "KCLT"))
REPRESENTATIVE = BANK + (("VHHH", "KCVG"), ("KCVG", "VHHH"), ("KMIA", "EDDF"), ("EDDF", "KMIA"))
PILOT = {"id": cargo_orders.ORDER_PILOT, "name": "PAC Operations", "rank": "Dispatch"}


def quantities(rows):
    weights = [r["gross_weight_lbs"] for r in rows]
    return {"awbs": len(weights), "lbs": round(sum(weights)), "m3": round(sum(r["cube"] or 0 for r in rows), 2)}


def market_rows(rows):
    return {**quantities(rows), "commodities": dict(Counter(r["commodity"] for r in rows).most_common(4)),
            "transport": dict(Counter(r["transport"] for r in rows)),
            "priority": dict(Counter(r["priority"] for r in rows).most_common(4)),
            "shipper_profiles": len({r["shipper"] for r in rows})}


def lot(con, app, route, room, now, index):
    """Run the actual allocation, reservation, arrival and commercial settlement services."""
    code, maximum = room
    mission = cargo_orders.empty_offer(route)
    if route.get("customer_ref"):
        mission["soc_basic"] = {"customer_ref": route["customer_ref"]}
    options = cargo_network.transfer_options(con, route["origin"]["icao"], route["destination"]["icao"],
                                             app.scheduled_connectivity(con), now=now, mission=mission)
    offered = sum(item["gross_weight_lbs"] for item in options)
    selected = app.automatic_cargo(con, mission, code, room=maximum, now=now) if options else []
    booking = dict(mission=mission, aircraft=code, flight_number=route["id"], requested_at=now,
                   manifest_seed=f"calibration-{index}", cargo_accounting_version=cargo_revenue.VERSION)
    booking["dispatch"] = app.build_dispatch_with_transfers(booking, selected, room_lbs=maximum, captain=PILOT)
    payload = booking["dispatch"]["totals"]["weight_lbs"]
    dep, arr = route["origin"]["icao"], route["destination"]["icao"]
    booking.update(economics.booking_freight_terms(mission, code, app.FLEET, app.settings(), route["distance_nm"]))
    app.prepare_cargo_commercial(con, booking)
    owner = f"CAL:{index}"
    cargo_network.register_booking(con, booking, None, owner_key=owner, now=now)
    minutes = route.get("target_block_min") or 120
    return now + minutes * 60, owner, booking, dict(dep=dep, arr=arr, status="Delivered", payload_lbs=payload,
                                                  block_min=minutes), maximum, offered


def land(con, app, operation):
    now, owner, booking, report, _, _ = operation
    identity = con.execute("""INSERT INTO pireps (pilot_id,dep,arr,review_status,demo,status,payload_lbs,category,filed_at)
        VALUES ('CAL',?,?,'Accepted',0,'Delivered',?,'Scheduled',?)""", (report["dep"], report["arr"], report["payload_lbs"], now)).lastrowid
    arrival = f"pirep:{identity}"
    cargo_network.record_arrival(con, booking, booking["dispatch"]["shipments"], report, owner,
                                 arrival, now, pirep_id=identity)
    econ = economics.flight_economics(report, booking, app.FLEET, app.settings(),
                                      booking["mission"]["distance_nm"])
    result = cargo_revenue.settle_completion(con, owner, arrival, booking, report, econ, app._airport_nm)
    return result["revenue"]


def received(con, lo, hi):
    return [dict(row) for row in con.execute("""SELECT origin,destination,gross_weight_lbs,commodity,shipper,
        s.priority,json_extract(s.data,'$.customer_ref') AS customer,
        json_extract(s.data,'$.awb_doc.vol_m3') AS cube,
        json_extract(s.data,'$.season') AS season,
        CASE WHEN json_extract(s.data,'$.connection') IS NOT NULL THEN 'air connection'
             WHEN json_extract(s.data,'$.truck_from') IS NOT NULL THEN 'road feeder' ELSE 'direct' END AS transport
        FROM cargo_shipments s WHERE booking_key LIKE 'ORDER:%' AND created_at>=? AND created_at<?""", (lo, hi))]


def report_day(con, cubes, loaded):
    # Committed freight is reported separately from unreserved warehouse stock.
    physical = warehouses.admission_inventory(con)
    inventory = con.execute("""SELECT SUM(CASE WHEN current_station=origin THEN gross_weight_lbs ELSE 0 END),
        SUM(CASE WHEN current_station!=origin THEN gross_weight_lbs ELSE 0 END)
        FROM cargo_shipments WHERE status IN ('AT_STATION','HELD_AT_STATION')""").fetchone()
    return dict(**quantities(cubes), departures=len(loaded), empty=sum(not lb for lb, _ in loaded),
                flown_lbs=sum(lb for lb, _ in loaded),
                utilization=round(sum(lb for lb, _ in loaded)/sum(room for _, room in loaded), 4) if loaded else None,
                local_waiting_lbs=round(inventory[0] or 0), transfer_waiting_lbs=round(inventory[1] or 0),
                max_shed_fraction=round(max((lb/warehouses.capacity(code) for code, (_, lb) in physical.items()), default=0), 4))


def simulate(app, scenario, seed, start, source):
    import heapq

    now = start
    settings = {cargo_orders.SETTING: scenario != "legacy", "cargo_intermediate_rollover_enabled": True}
    if scenario == "excluded":
        settings[cargo_markets.SETTING] = {**cargo_markets.NEUTRAL, "SA": 0}
    rng = random.Random(seed)
    virtual_clock = lambda: now
    with closing(app.db()) as con, patch.object(app.time, "time", virtual_clock), \
            patch.object(app, "settings", return_value=settings), packing_context(source, str(seed)), ExitStack() as stack:
        routes = [r for r in app.commercial_connectivity(con, now) if r["aircraft"]]
        # Use PAC1022's published lane and fleet in a staged customer-service
        # scenario. Its association is the acceptance fixture, not live data.
        routes += [dict(r, id="CAL-PAC1022-DHL", customer_ref="charter:dhl") for r in routes if r["id"] == "PAC1022"]
        net = cargo_supply.network(routes)
        # The catalogue is fixed for this scenario. Reuse the live market
        # graph across all synthetic ticks and hold the service plan independent.
        stack.enter_context(patch.object(cargo_supply, "network", return_value=net))
        flight_pool = {(r["origin"]["icao"], r["destination"]["icao"]): r for r in routes if not r.get("customer_ref")}

        @lru_cache(maxsize=None)
        def room_for(route_id, code):
            return app.stock_payload_limit(by_id[route_id], code)

        by_id = {r["id"]: r for r in routes}

        def payload_limit(route, code):
            return room_for(route["id"], code)

        # Choose from the longest list of routes with eligible equipment. The
        # trunk bank is fixed and the remaining service pattern uses a seed.
        pooled = [r for key, r in sorted(flight_pool.items()) if key not in BANK]
        arrivals, daily, totals = [], [], []
        lane_loads = defaultdict(list)
        revenue, index = 0, 0
        for day, trips in enumerate(LIFT[scenario]):
            begin = start + day*DAY
            scheduled = [flight_pool[key] for key in BANK if key in flight_pool][:min(trips, len(BANK))]
            scheduled.extend(rng.sample(pooled, min(len(pooled), max(0, trips-len(scheduled)))))
            if trips > 22:
                scheduled.append(by_id["CAL-PAC1022-DHL"])
            departures = defaultdict(list)
            for step, route in enumerate(scheduled):
                slot = (step * (DAY // cargo_orders.TICK_S)) // len(scheduled)
                departures[slot].append(route)
            loaded = []
            for slot in range(DAY // cargo_orders.TICK_S):
                now = begin + slot*cargo_orders.TICK_S
                with con:
                    while arrivals and arrivals[0][0] <= now:
                        revenue += land(con, app, heapq.heappop(arrivals))
                    cargo_orders.tick(con, routes, app.FLEET, PILOT, settings, now=now, payload_limit=payload_limit)
                    for route in departures[slot]:
                        preferred = route["aircraft"][0]
                        room = payload_limit(route, preferred)
                        if room <= 0:
                            continue
                        index += 1
                        operation = lot(con, app, route, (preferred, room), now, index)
                        heapq.heappush(arrivals, operation)
                        loaded.append((operation[3]["payload_lbs"], room))
                        dep, arr = operation[3]["dep"], operation[3]["arr"]
                        lane_loads[f"{dep}>{arr}"].append((operation[3]["payload_lbs"], room, operation[5]))
            rows = received(con, begin, begin+DAY)
            totals.extend(rows)
            daily.append(report_day(con, rows, loaded))
        grouped = defaultdict(list)
        directions = defaultdict(list)
        stations = defaultdict(list)
        for row in totals:
            grouped[row["origin"], row["destination"], row["customer"]].append(row)
            stations[row["origin"]].append(row)
            a, b = (net.regions.get(row[k]) or "unknown" for k in ("origin", "destination"))
            directions[f"{a}>{b}"].append(row)
        model = cargo_markets.DemandModel(cargo_markets.configured(settings)[0],
                                        datetime.fromtimestamp(start, timezone.utc).date())
        markets = {}
        for a, b, key in [(*pair, None) for pair in REPRESENTATIVE] + [("KCVG", "KCLT", "charter:dhl")]:
            candidate = next((m for m in net.markets(a) if (m.final, m.customer_ref) == (b, key)), None)
            if candidate:
                demand = cargo_supply.score(model, candidate)
                markets[f"{a}>{b}" + (f" ({key})" if key else "")] = {
                    **market_rows(grouped[a, b, key]), "score": round(demand.weight, 5), "trade": demand.trade_factor,
                    "profile": candidate.profile["cargo"], "path": [a, *candidate.path],
                    "local_factor": cargo_supply.local_factor(a, b), "transport_factor": candidate.transport_factor,
                    "seasonal_awbs": sum(bool(r["season"]) for r in grouped[a, b, key]),
                    "seasons": list(demand.seasons),
                }
        weights = [r["gross_weight_lbs"] for r in totals]
        withdrawals = con.execute("""SELECT COUNT(*),COALESCE(SUM(json_extract(details,'$.lost_revenue')),0)
            FROM cargo_movements WHERE event_type='ORDER_WITHDRAWN'""").fetchone()
        ceiling_error = con.execute("""SELECT COUNT(*) FROM cargo_commercial_terms t WHERE maximum_cents <
            (SELECT SUM(e.amount_cents) FROM cargo_commercial_effects e
             WHERE e.shipment_id=t.shipment_id AND e.voided_at IS NULL)""").fetchone()[0]
        assert ceiling_error == 0
        return {"scenario": scenario, "seed": seed, "start": datetime.fromtimestamp(start, timezone.utc).isoformat(),
                "network": {"sectors": len(flight_pool), "origins": len(net.edges)},
                "generated": market_rows(totals), "average_lb": round(mean(weights)) if weights else 0,
                "median_lb": round(median(weights)) if weights else 0, "withdrawn": withdrawals[0],
                "forfeited_quote_usd": round(withdrawals[1]), "recognized_flight_revenue_usd": round(revenue, 2),
                "delivered": con.execute("SELECT COUNT(*) FROM cargo_shipments WHERE status LIKE 'DELIVERED%'").fetchone()[0],
                "days": daily, "markets": markets, "directions": {lane: quantities(rows) for lane, rows in directions.items()},
                "lift_by_lane": {lane: {"departures": len(values), "airborne_lbs": sum(pounds for pounds, _, _ in values),
                                       "max_lbs": sum(room for _, room, _ in values),
                                       "mean_available_lbs": round(mean(pounds for _, _, pounds in values))}
                                 for lane, values in lane_loads.items()},
                "per_origin_per_day": {code: {k: round(v/7, 2) for k, v in quantities(rows).items()}
                                       for code, rows in sorted(stations.items())}}


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("scenario", choices=LIFT)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--start", type=date.fromisoformat, default=date.fromisoformat(START))
    parser.add_argument("--json", type=Path, required=True)
    args = parser.parse_args()
    if args.json.exists():
        parser.error("Choose a new JSON output path.")
    with TemporaryDirectory(prefix="pac-cargo-calibration-") as directory:
        os.environ.update(PAC_DATA_DIR=directory, PAC_STAGING="1")
        import app

        source = Inputs.load(None, ROOT / "data")
        result = simulate(app, args.scenario, args.seed,
                          datetime.combine(args.start, datetime.min.time(), timezone.utc).timestamp(), source)
    with args.json.open("x", encoding="utf-8") as out:
        json.dump(result, out, indent=2, sort_keys=True)
        out.write("\n")


if __name__ == "__main__":
    main()
