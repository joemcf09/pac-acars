"""Matched regional DC-05 replay using PAC order, load, custody and financial services.

The roster and external demand attempts are fixed per seed. Operators have
different planned discretionary behavior by scenario. This is an isolated
corridor exercise and does not use current production inventory or providers.
"""
from argparse import ArgumentParser
from collections import Counter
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
BASELINE_ROOT = os.environ.get("PAC_DC05_BASELINE_ROOT")
if BASELINE_ROOT:
    sys.path.insert(0, str(Path(BASELINE_ROOT).resolve()))
import cargo_discretionary as dc
import cargo_network
import cargo_orders
import cargo_recovery
import finance_reporting
import otto
import va
import warehouses
from tools import cargo_sustainability as pac

DAY = 86400
START = 1_798_761_600
CODE = "MD11F"
FACTORS = {
    "upstream-baseline": (False, False, 0, "both", False),
    "enabled-no-selections": (False, False, 0, "both", False),
    "reliable-human": (True, False, 1, "human", False),
    "abandoned-human": (True, False, 0.45, "human", False),
    "limited-recovery-fleet": (True, False, 0.15, "otto", False),
    "mixed-human-staff": (True, True, 0.75, "both", False),
    "repeated-transfers": (True, True, 0.10, "both", False),
    "constrained-sheds": (True, False, 0.30, "both", True),
    "otto-only": (True, False, 0.75, "otto", False),
    "human-only": (True, False, 0.75, "human", False),
    "competing-claims": (True, True, 0.75, "both", False),
    "ordinary-freight": (False, False, 0.75, "both", False),
}


def leg(app, dep, arr):
    a, b = app.airport_obj(dep), app.airport_obj(arr)
    nm = app._airport_nm(dep, arr)
    return dict(id=f"CAL-{dep}-{arr}", origin=a, destination=b, aircraft=[CODE], category="Scheduled",
                priority="Standard", payload_lbs=24_000, cargo="General cargo", distance_nm=nm,
                target_block_min=round(35 + nm/445*60), title=f"{dep} to {arr}")


def inventory_summary(con, now):
    sql, params = cargo_recovery.cte(con, [], {}, now, discretionary_only=True)
    return [dict(row) for row in con.execute(sql + """SELECT current_station,COUNT(*) AS awbs,
        SUM(gross_weight_lbs) AS lbs,AVG((?-since)/3600) AS mean_age_h,SUM(transfers>1) AS repeated
        FROM recovery_rows WHERE status IN ('AT_STATION','HELD_AT_STATION') GROUP BY current_station""",
        (*params, now))]


def simulation(app, template, scenario, seed, days):
    human, staff, recovery, operator, constrained = FACTORS[scenario]
    settings = dict(app.settings(), unified_persistent_cargo=True, cargo_revised_dispatch_enabled=True,
                    cargo_revised_allocation_enabled=True, volumetric_loading=True,
                    cargo_discretionary_enabled=scenario != "upstream-baseline",
                    cargo_discretionary_human=human, cargo_discretionary_staff_otto=staff,
                    cargo_discretionary_recommendations=True)
    routes = {pair: leg(app, *pair) for pair in (
        ("KCVG","KSEA"), ("KCVG","KCLE"), ("KCLE","KSEA"), ("KCLT","KSEA"),
        ("KCLE","KCLT"), ("KCLT","KCLE"))}
    scheduled = [routes["KCVG","KSEA"], routes["KCVG","KCLE"]]
    performance = {k: pac.plan_limits(app, m, CODE) for k, m in routes.items()}
    stock_seconds, status = [], Counter()
    occupancy = Counter()
    now = START
    with closing(sqlite3.connect(":memory:")) as con, patch.object(app.time, "time", lambda: now), \
            patch.object(app, "settings", return_value=settings), \
            patch.object(app, "scheduled_connectivity", return_value=scheduled):
        con.row_factory = sqlite3.Row
        template.backup(con)
        config, _ = app.cargo_management.inherited(settings, cargo_orders.policy(settings))
        if constrained:
            config = app.cargo_management.proposed(config, {"overrides":{"KCLE":{"capacity_lbs":55_000},
                                                                       "KCVG":{"capacity_lbs":100_000}}}, app.AIRPORTS)
        con.execute("INSERT INTO pilots(id,name,status,location) VALUES ('CAL','Replay crew','Active','KCVG')")
        con.executemany("INSERT INTO airframes(reg,type,location,status,ownership) VALUES (?,? ,?,'Available','owned')",
            [(f"CAL-{station}", CODE, station) for station in ("KCVG","KCLE","KCLT","KSEA")])
        con.commit()
        payments = 0
        flights, pay_queue = [], []

        def dispatch(pair, kind, *, discretion=False, recover=False, contest=False):
            nonlocal now
            src, dst = pair
            route = routes[pair]
            runway_room, fuel = performance[pair]
            room = min(runway_room, 55_000)
            origin_tails = con.execute("""SELECT * FROM airframes WHERE reg LIKE 'CAL-%' AND location=?
                AND status='Available' ORDER BY reg""", (src,)).fetchall()
            if not origin_tails or not room:
                status["tail_or_payload_blocks"] += 1
                return
            frame = origin_tails[0]
            mission = cargo_orders.empty_offer(route)
            routing_options = {"discretionary_review":True, "include_discretionary":True} if discretion else {}
            eligible = cargo_network.transfer_options(con, src, dst, scheduled, now=now,
                release_fields=True, mission=mission, **routing_options)
            normal = [item for item in eligible if not item.get("routing", {}).get("discretionary")]
            selected = app.automatic_cargo(con, mission, CODE, room=room, now=now, eligible=normal, max_shipments=12)
            if discretion:
                for item in eligible:
                    if not item["routing"]["discretionary"] or len(selected) >= 12:
                        continue
                    if sum(s["gross_weight_lbs"] for s in selected) + item["gross_weight_lbs"] > room:
                        continue
                    try:
                        phase = pac.Departure(now, route["id"], CODE, None, frame["reg"], str(now), kind)
                        pac.release(con, app, phase, route, frame, room, fuel, [*selected, item], settings)
                    except ValueError:
                        continue
                    selected.append(item)
            if not selected:
                return
            if recover and scenario != "ordinary-freight":
                prefix, values = cargo_recovery.cte(con, scheduled, settings, now, selected=[item["id"] for item in selected])
                if not con.execute(prefix + """SELECT 1 FROM recovery_rows
                    WHERE selectable AND (transfers>0 OR recovery_class<>'standard') LIMIT 1""", values).fetchone():
                    return
            departure = pac.Departure(now, route["id"], CODE, None, frame["reg"], str(now), kind)
            detail = pac.release(con, app, departure, route, frame, room, fuel, selected, settings)
            booking = detail["booking"]
            if booking.get("discretionary_cargo"):
                booking["discretionary_ack"] = dict(actor="CAL", channel="human" if kind == "human" else "staff_otto", at=now)
            if not BASELINE_ROOT:
                cargo_recovery.tag_release(con, booking, scheduled, settings, now)
            owner = f"CAL:{now}-{len(flights)}"
            con.execute("UPDATE airframes SET status='Booked' WHERE reg=?", (frame["reg"],))
            if kind == "otto":
                detail["schedule"]["in_at"] = detail["schedule"]["in"]
                detail["zone_ack"] = None
                otto.save_sector(con, detail, owner, owner, "CAL", now)
                pac.calibration.step_otto(con, owner, now, "Committed")
            else:
                cargo_network.register_booking(con, booking, "CAL", owner_key=owner, now=now)
            if contest:
                status["contests"] += 1
                collision = con.execute("SELECT reserved_booking_key FROM cargo_shipments WHERE id=?", (selected[0]["id"],)).fetchone()[0]
                assert collision == (f"OTTO:{owner}" if kind == "otto" else owner)
                assert not cargo_network.waiting_transfers(con, src, now, shipment_ids=[selected[0]["id"]])
                status["competing_load_exclusions"] += 1
            now = detail["schedule"]["in"]
            identity, flight = pac.finish(con, app, (departure, owner, detail, sum(s["gross_weight_lbs"] for s in eligible)))
            if identity:
                pay_queue.append(identity)
            flights.append({**flight, "recovery_flight": recover})


        def published_tail(dep):
            # Each day's common positioning comes from the fixed roster.
            # Only tails already positioned at this base can recover its same-day freight.
            reg = "CAL-" + dep
            con.execute("UPDATE airframes SET location=? WHERE reg=? AND status='Available'", (dep,reg))

        for day in range(days):
            now = START + day*DAY
            rng = Random(f"dc05/demand/{seed}/{day}")
            operators = Random(f"dc05/behavior/{seed}/{day}")
            began = time.perf_counter()
            with con:
                for pair in (("KCVG","KSEA"), ("KCVG","KCLE"), ("KCLT","KSEA")):
                    route = routes[pair]
                    for _ in range(rng.randint(1, 3)):
                        size = rng.choice((1500, 2800, 5200, 9500))
                        def admit(item, _units, _onward):
                            status["tendered_awbs"] += 1
                            status["tendered_lbs"] += item["weight_lbs"]
                            physical = warehouses.admission_inventory(con).get(pair[0], (0,0))[1]
                            return physical + item["weight_lbs"] <= warehouses.capacity(pair[0], config)*.90
                        # An independent stream for each tender keeps the underlying demand matched.
                        cargo_orders.make_order(con, route, app.FLEET, pac.calibration.PILOT, Random(rng.getrandbits(64)),
                            now, admission=admit, target_weight=size, config=config, revised_allocation=True)
                cargo_orders.withdraw_stale(con, now)
            stock_seconds.append(1000*(time.perf_counter()-began))
            with con:
                published_tail("KCVG")
                if day % (7 if constrained else 4) == 0:
                    dispatch(("KCVG","KSEA"), "otto")
                published_tail("KCVG")
                kind = "otto" if staff and day % 2 else "human"
                dispatch(("KCVG","KCLE"), kind, discretion=staff if kind == "otto" else human,
                         contest=scenario == "competing-claims")
                if scenario == "repeated-transfers":
                    for pair in (("KCLE","KCLT"), ("KCLT","KCLE")):
                        dispatch(pair, kind, discretion=True)
                if operators.random() < recovery:
                    kind = ("human" if day % 2 else "otto") if operator == "both" else operator
                    dispatch(("KCLE","KSEA"), kind, recover=True, contest=scenario == "competing-claims")
                    if scenario in ("repeated-transfers","ordinary-freight") or day % 3 == 0:
                        published_tail("KCLT")
                        dispatch(("KCLT","KSEA"), kind, recover=True, contest=scenario == "competing-claims")
                for station, (_, lbs) in warehouses.admission_inventory(con).items():
                    occupancy[station] = max(occupancy[station], lbs/warehouses.capacity(station, config))
            with patch.dict(va.C, db=lambda: con):
                for identity in pay_queue:
                    if pay := va._pay_pirep(identity):
                        payments += pay["total"]
            pay_queue.clear()
        result = pac.rollup(flights)
        costs = sum(f["cost"] for f in flights)
        revenue = sum(f["revenue"] for f in flights)
        # Match flight totals to the same ledger source used by Finance reporting.
        source = finance_reporting.TRANSACTIONS.format(human_index="")
        ledger = con.execute(f"""SELECT COALESCE(SUM(revenue),0),COALESCE(SUM(cost),0),COALESCE(SUM(amount),0)
            FROM ({source}) WHERE source IN ('human','otto')""", dict(start=START,end=now+DAY,memo=False)).fetchone()
        delivered = con.execute("""SELECT COUNT(*) AS unique_awbs,COALESCE(SUM(gross_weight_lbs),0) AS final_lbs,
            COUNT(*) FILTER(WHERE status='DELIVERED') AS on_time FROM cargo_shipments
            WHERE status IN ('DELIVERED','DELIVERED_LATE')""").fetchone()
        assert abs(ledger[0]-revenue) < .01 and abs(ledger[1]-costs) < .01
        assert not con.execute("""SELECT 1 FROM cargo_commercial_effects e JOIN cargo_commercial_terms t ON t.shipment_id=e.shipment_id
            WHERE e.voided_at IS NULL GROUP BY e.shipment_id HAVING SUM(e.amount_cents)>MAX(t.maximum_cents)""").fetchone()
        recovery_flights = [f for f in flights if f["recovery_flight"]]
        history = inventory_summary(con, now) if not BASELINE_ROOT else []
        realized = dict(con.execute("""SELECT COUNT(*) AS generated_awbs,SUM(gross_weight_lbs) AS generated_lbs,
            COUNT(*) FILTER(WHERE status='WITHDRAWN') AS expired FROM cargo_shipments""").fetchone())
        discretionary_metrics = {} if BASELINE_ROOT else dict(
            mean_recovery_hours=con.execute("""SELECT AVG((m.event_time-d.completed_at)/3600)
              FROM cargo_discretionary_movements d JOIN cargo_movements m ON m.shipment_id=d.shipment_id
              WHERE d.state='completed' AND m.event_type='FLIGHT_ARRIVAL' AND m.status IN ('DELIVERED','DELIVERED_LATE')
              AND m.event_time>d.completed_at""").fetchone()[0],
            repeated_transfers=con.execute("""SELECT COUNT(*) FROM (SELECT shipment_id FROM cargo_discretionary_movements
              WHERE state='completed' GROUP BY shipment_id HAVING COUNT(*)>1)""").fetchone()[0])
        return dict(scenario=scenario, days=days, seed=seed, **status, **realized, **dict(delivered),
            on_time_rate=delivered["on_time"]/max(1,delivered["unique_awbs"]),
            transported_lbs=result["payload_lbs"], revenue=revenue, costs=costs,
            direct_contribution=round(revenue-costs,2), flights=len(flights),
            recovery_flights=len(recovery_flights), recovery_cost=sum(f["cost"] for f in recovery_flights),
            human_recovery_flights=sum(f["operator"]=="human" for f in recovery_flights),
            otto_recovery_flights=sum(f["operator"]=="otto" for f in recovery_flights),
            discretionary_awbs_remaining=sum(r["awbs"] for r in history), discretionary_by_station=history,
            peak_shed_occupancy=occupancy, payload_utilization=result["utilization_pct"],
            volume_utilization=result["volume_utilization_pct"], worker_median_ms=statistics.median(stock_seconds),
            worker_peak_ms=max(stock_seconds), pilot_pay=payments, flight_ledger_delta=round(ledger[2]-(revenue-costs),2),
            **discretionary_metrics)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--days", nargs="+", type=int, default=[30,90])
    parser.add_argument("--seeds", nargs="+", type=int, default=[17,41,83])
    parser.add_argument("--scenarios", nargs="+", choices=FACTORS, default=list(FACTORS))
    args = parser.parse_args()
    if BASELINE_ROOT and args.scenarios != ["upstream-baseline"]:
        parser.error("The upstream checkout can only run the upstream-baseline scenario.")
    with TemporaryDirectory() as folder:
        os.environ.update(PAC_DATA_DIR=folder, PAC_STAGING="1")
        with redirect_stdout(sys.stderr):
            import app
        with closing(app.db()) as template:
            for days in args.days:
                for seed in args.seeds:
                    for scenario in args.scenarios:
                        print(json.dumps(simulation(app, template, scenario, seed, days)), flush=True)
