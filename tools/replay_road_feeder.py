"""Matched CVG–West Coast replay through PAC stocking, allocation and settlement."""
from argparse import ArgumentParser
from contextlib import closing, redirect_stdout
import json
import os
from pathlib import Path
from random import Random
import sqlite3
import statistics
import sys
from tempfile import TemporaryDirectory
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
BASELINE = os.environ.get("PAC_ROAD_BASELINE_ROOT")
if BASELINE:
    sys.path.insert(0, BASELINE)

import cargo_network
import cargo_orders
import finance_reporting
import otto
import staff_roles
from tools import cargo_sustainability as pac
from tools.replay_discretionary_cargo import CODE, DAY, START, leg


FACTORS = {"A": (300, 12), "B": (300, 12), "C": (300, 25), "D": (400, 12)}


def replay(app, template, scenario, seed, days):
    maximum, road_pct = FACTORS[scenario]
    settings = dict(app.settings(), unified_persistent_cargo=True, volumetric_loading=True,
                    cargo_revised_dispatch_enabled=True,
                    cargo_revised_allocation_enabled=True)
    routes = {dest: leg(app, "KCVG", dest) for dest in ("KLAX", "KSAN", "KSFO", "KOAK")}
    network = list(routes.values())
    limits = {destination: pac.plan_limits(app, route, CODE) for destination, route in routes.items()}
    flights, dispatch_ms, stocking_ms = [], [], []
    now = START
    with closing(sqlite3.connect(":memory:")) as con, patch.object(app.time, "time", lambda: now),             patch.object(app, "settings", return_value=settings),             patch.object(app, "scheduled_connectivity", return_value=network):
        con.row_factory = sqlite3.Row
        template.backup(con)
        config, _, _ = app.cargo_management.current(con, settings, cargo_orders.policy(settings))
        fields = {"road_pct":road_pct}
        if not BASELINE:
            fields["road_max_nm"] = maximum
        config = app.cargo_management.proposed(config, {"fields":fields}, app.AIRPORTS)
        if not BASELINE:
            staff_roles.audit(con, "CAL", "cargo_demand_configuration", "cargo_demand_management",
                              None, {"configuration":config})
        con.execute("INSERT INTO pilots(id,name,status,location) VALUES ('CAL','Replay crew','Active','KCVG')")
        con.executemany("""INSERT INTO airframes(reg,type,location,status,ownership)
            VALUES (?,?,'KCVG','Available','owned')""", [(f"CAL-CVG-{tail}", CODE) for tail in range(8)])
        con.commit()

        def demand(route, nonce, size, truck_final=None):
            cargo_orders.make_order(con, route, app.FLEET, pac.calibration.PILOT, Random(nonce), now,
                                    admission=lambda *_: True, target_weight=size, config=config,
                                    truck_final=truck_final, revised_allocation=True)

        def flight(destination, operator):
            began = time.perf_counter()
            route = routes[destination]
            room, fuel = limits[destination]
            tail = f"CAL-CVG-{int((now-START)//DAY)%8}"
            con.execute("UPDATE airframes SET location='KCVG',status='Available' WHERE reg=?", (tail,))
            frame = con.execute("SELECT * FROM airframes WHERE reg=?", (tail,)).fetchone()
            mission = cargo_orders.empty_offer(route)
            options = cargo_network.transfer_options(con, "KCVG", destination, network, now=now,
                                                     release_fields=True, mission=mission)
            if operator == "otto":
                selected, _ = otto.allocate_cargo(con, vars(app), mission, CODE, room, settings, now,
                                                  arrival_at=now+route["target_block_min"]*60)
            else:
                selected = app.automatic_cargo(con, mission, CODE, room=room, now=now, eligible=options)
            departure = pac.Departure(now, route["id"], CODE, None, frame["reg"], str(now), operator)
            detail = pac.release(con, app, departure, route, frame, room, fuel, selected, settings)
            owner = f"CAL:{now}:{destination}"
            con.execute("UPDATE airframes SET status='Booked' WHERE reg=?", (frame["reg"],))
            if operator == "otto":
                detail["schedule"]["in_at"] = detail["schedule"]["in"]
                otto.save_sector(con, detail, owner, owner, "CAL", now)
                pac.calibration.step_otto(con, owner, now, "Committed")
            else:
                cargo_network.register_booking(con, detail["booking"], "CAL", owner_key=owner, now=now)
            dispatch_ms.append(1000*(time.perf_counter()-began))
            _, result = pac.finish(con, app, (departure, owner, detail, sum(s["gross_weight_lbs"] for s in options)))
            flights.append(result)

        for day in range(days):
            now = START + day*DAY
            rng = Random(f"road-feeder/{seed}/{day}")
            began = time.perf_counter()
            with con:
                for destination in ("KLAX", "KSAN", "KSFO"):
                    for _ in range(rng.randint(1, 3) if destination != "KSFO" else rng.randrange(2)):
                        demand(routes[destination], rng.getrandbits(64), rng.choice((2500, 4000, 8000, 14_000)))
                for _ in range(6):
                    # Matched, nested potential road tenders. The chance of each
                    # already-authorized tender uses the road-demand field.
                    draw, nonce = rng.random(), rng.getrandbits(64)
                    if draw < road_pct/100:
                        demand(routes["KSFO"], nonce, 4000, "KOAK")
                cargo_orders.withdraw_stale(con, now)
            stocking_ms.append(1000*(time.perf_counter()-began))
            with con:
                if day % 4 == 0:
                    flight("KLAX", "otto")
                if day % 6 == 2:
                    now += 6*3600
                    flight("KSAN", "human")
                now = START + day*DAY + 12*3600
                flight("KSFO", "human" if day % 2 else "otto")
        totals = pac.rollup(flights)
        counts = dict(con.execute("""SELECT COUNT(*) AS generated,COUNT(*) FILTER(WHERE status='WITHDRAWN') AS expired,
            COUNT(*) FILTER(WHERE status LIKE 'DELIVERED%') AS delivered,
            COUNT(*) FILTER(WHERE status='DELIVERED_LATE') AS late
            FROM cargo_shipments""").fetchone())
        arrival = dict(con.execute("""SELECT
            COUNT(*) FILTER(WHERE status LIKE 'DELIVERED%' AND json_extract(details,'$.trucked_from') IS NULL) AS direct_deliveries,
            COUNT(*) FILTER(WHERE status LIKE 'DELIVERED%' AND
                json_extract(details,'$.trucked_from') IS NOT NULL) AS road_deliveries,
            COUNT(*) FILTER(WHERE status='AT_STATION') AS air_transfers
            FROM cargo_movements WHERE event_type='FLIGHT_ARRIVAL'""").fetchone())
        source = finance_reporting.TRANSACTIONS.format(human_index="")
        ledger = con.execute(f"""SELECT COALESCE(SUM(revenue),0),COALESCE(SUM(cost),0),COALESCE(SUM(amount),0)
            FROM ({source}) WHERE source IN ('human','otto')""", dict(start=START, end=now+DAY, memo=False)).fetchone()
        assert abs(ledger[0]-totals["recorded_revenue"]) < .01 and abs(ledger[1]-totals["total_cost"]) < .01
        duplicate = con.execute("""SELECT 1 FROM cargo_commercial_effects e
            JOIN cargo_commercial_terms t ON t.shipment_id=e.shipment_id WHERE e.voided_at IS NULL
            GROUP BY e.shipment_id HAVING SUM(e.amount_cents)>MAX(t.maximum_cents)""").fetchone()
        assert not duplicate
        return dict(scenario=scenario, seed=seed, days=days, max_nm=maximum, road_demand_pct=road_pct, **counts, **arrival,
            commercial_departures=len(flights), empty_departures=totals["zero_cargo_flights"],
            weight_load_pct=totals["utilization_pct"], volume_load_pct=totals["volume_utilization_pct"],
            revenue=round(totals["recorded_revenue"], 2), cost=round(totals["total_cost"], 2),
            operating_contribution=round(totals["known_contribution"], 2),
            modeled_ground_cost=None, treasury_delta=round(ledger[2]-totals["known_contribution"], 2),
            dispatch_median_ms=statistics.median(dispatch_ms), dispatch_p95_ms=statistics.quantiles(dispatch_ms,n=20)[18],
            stocking_median_ms=statistics.median(stocking_ms), packing=totals["packing"])


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--days", nargs="+", type=int, default=[30, 90])
    parser.add_argument("--seeds", nargs="+", type=int, default=[17, 41, 83])
    parser.add_argument("--scenarios", nargs="+", choices=FACTORS, default=["B", "C", "D"])
    args = parser.parse_args()
    if bool(BASELINE) != (args.scenarios == ["A"]):
        parser.error("Use PAC_ROAD_BASELINE_ROOT with scenario A only.")
    with TemporaryDirectory() as folder:
        os.environ.update(PAC_DATA_DIR=folder, PAC_STAGING="1")
        with redirect_stdout(sys.stderr):
            import app
        with closing(app.db()) as template:
            for days in args.days:
                for seed in args.seeds:
                    for scenario in args.scenarios:
                        print(json.dumps(replay(app, template, scenario, seed, days)), flush=True)
