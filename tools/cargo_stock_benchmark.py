"""Exercise the existing SQLite stock and reporting paths with retained inventory."""
from argparse import ArgumentParser
from contextlib import ExitStack, closing, redirect_stdout
import json
import os
from pathlib import Path
import resource
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event, Thread
import time

from cargo_sustainability import INPUT, REUSABLE, ROOT, cargo_demand_study as study, patch_replay
from tools.cargo_calibrate import PILOT
import cargo_management
import cargo_orders
import cargo_supply
import commodity_reporting
import warehouses

NOW = 1794355200


def seed(con, graph, count):
    sectors = [(dep, arr) for dep, edges in sorted(graph.edges.items()) for arr, ref in edges if not ref]
    def orders():
        for n in range(count):
            dep, arr = sectors[n % len(sectors)]
            status = "AT_STATION" if n % 11 == 0 else "DELIVERED"
            station = dep if status == "AT_STATION" else arr
            sid, awb = f"{n+1:032x}", f"901-{27000000+n:08d}"
            cargo = {"awb":awb, "shipment_id":sid, "weight_lbs":float(1000+n%3000), "pieces":12,
                     "contents":"General freight","service":"GENERAL","destination":{"icao":arr},
                     "origin":{"icao":dep},"unit_details":[],"shc":["GEN"],"deadline":NOW+2*86400,
                     "order":True,"unified_persistent_cargo":True,"awb_doc":{"vol_m3":5,"chg_kg":500}}
            yield (sid,awb,"ORDER:"+sid,awb,dep,arr,station,status,cargo["weight_lbs"],json.dumps(cargo),NOW-3600,NOW-3600)
    con.executemany("""INSERT INTO cargo_shipments (id,awb,booking_key,source_awb,origin,destination,current_station,
        status,gross_weight_lbs,pieces,shipper,consignee,commodity,chargeable_weight_kg,handling,data,created_at,updated_at)
        VALUES (?,?,?,?,?,?,?,?,?,12,'Synthetic','Synthetic','General freight',500,'[]',?,?,?)""", orders())


def verify_restart(now):
    worker = """
from contextlib import closing, redirect_stdout
import sys
with redirect_stdout(sys.stderr):
    import app
    import cargo_orders
    from tools.cargo_calibrate import PILOT
    settings = dict(app.DEFAULT_SETTINGS, unified_persistent_cargo=True, volumetric_loading=True)
    with closing(app.db()) as con, con:
        result = cargo_orders.tick(con, list(app.ROUTES.values()), app.FLEET, PILOT, settings,
                                   now=int(sys.argv[1]), published={})
        assert result['created'] == 0 and result.get('stations_visited', 0) == 0
"""
    subprocess.run([sys.executable,"-c",worker,str(now)],cwd=ROOT,check=True,stdout=sys.stderr,timeout=120)


def run(app, count, model_name, stress=False):
    from collections import Counter
    from unittest.mock import patch
    settings = dict(app.DEFAULT_SETTINGS, unified_persistent_cargo=True, volumetric_loading=True)
    cfg, _ = cargo_management.inherited(settings,cargo_orders.policy(settings))
    if stress:
        inputs = json.loads(INPUT.read_text())
        overrides = {"SCEL": {"capacity_lbs": 55_000}, "NZAA": {"capacity_lbs": 55_000},
                     "EBLG": {"capacity_lbs": 65_000}}
        cfg = cargo_management.proposed(cfg, {
            "fields": {"global_pct": 125, "station_pct": 200, "admission_pct": 72},
            "overrides": inputs["overrides"] | overrides,
        }, app.AIRPORTS)
    routes = list(app.ROUTES.values())
    start_graph = time.perf_counter()
    graph = cargo_supply.network(routes)
    graph_ms = (time.perf_counter()-start_graph)*1000
    published = {(origin, dest, None): 3/7 for origin, dest in study.TRACE_LANES
                 if stress and (dest, None) in graph.edges.get(origin, {})}
    with closing(app.db()) as con, con:
        seed(con,graph,count)
        initial = warehouses.admission_inventory(con) if stress else {}
    start, stop, probes = Event(), Event(), []
    def writer():
        start.wait()
        while not stop.is_set():
            started = time.perf_counter()
            try:
                with closing(sqlite3.connect(app.DB_PATH,timeout=.5)) as con, con:
                    con.execute("INSERT OR REPLACE INTO bridge_meta VALUES ('benchmark','{}')")
                outcome = "ok"
            except sqlite3.OperationalError as error:
                if "locked" not in str(error):
                    raise
                outcome = "busy"
            probes.append(dict(ms=(time.perf_counter()-started)*1000,outcome=outcome))
            stop.wait(.015)
    thread = Thread(target=writer,daemon=True)
    thread.start()
    timings = []
    offsets = (*range(12), 11) if stress else (0,1,2,2,3)
    repeat_index = 12 if stress else 3
    telemetry = Counter()
    with ExitStack() as stack:
        patch_replay(app,routes,231,stack)
        if model_name != "A":
            reusable = frozenset((r["origin"]["icao"], r["destination"]["icao"], None)
                                 for r in routes if r["id"] in REUSABLE)
            choices = study.alternative_choices(cargo_supply.tender_choices,model_name,
                                                 study.SELECTED_PARAMETERS[model_name],reusable,telemetry)
            stack.enter_context(patch.object(cargo_supply,"tender_choices",choices))
        start.set()
        try:
            for offset in offsets:
                # Reopened SQLite connections share the durable stock clock.
                began, cpu = time.perf_counter(), time.process_time()
                with closing(app.db()) as con, con:
                    result = cargo_orders.tick(con,routes,app.FLEET,PILOT,settings,now=NOW+offset*cargo_orders.TICK_S,
                                               config=cfg,published=published)
                    before_commit = time.perf_counter()
                timings.append(dict(tick=offset,including_commit_ms=(time.perf_counter()-began)*1000,
                                    before_commit_ms=(before_commit-began)*1000,
                                    cpu_ms=(time.process_time()-cpu)*1000,**result))
        finally:
            stop.set()
            thread.join()
    repeated = timings[repeat_index]
    assert repeated["created"] == 0 and repeated.get("stations_visited",0) == 0
    verify_restart(NOW+max(offsets)*cargo_orders.TICK_S)
    with closing(app.db()) as con:
        began = time.perf_counter()
        commodity_reporting.report(con,NOW-86400,NOW+86400,money=True)
        staff_ms = (time.perf_counter()-began)*1000
        retained = con.execute("SELECT COUNT(*) FROM cargo_shipments").fetchone()[0]
        final = warehouses.admission_inventory(con) if stress else {}
    assert retained-count == sum(row["created"] for row in timings)
    stress_result = {}
    if stress:
        ceilings = {station: warehouses.capacity(station,cfg)*warehouses.admission_fraction(station,cfg)
                    for station in set(initial) | set(final)}
        increased = {station for station, (_, lbs) in final.items() if lbs>initial.get(station,(0,0))[1]}
        newly_over_ceiling = sorted(station for station in increased if final[station][1]>=ceilings[station])
        assert not newly_over_ceiling, newly_over_ceiling
        stress_result = dict(configuration=cfg,accepted_stations=len(increased),
                             already_at_or_above_ceiling=sum(initial.get(station,(0,0))[1]>=ceiling
                                                             for station,ceiling in ceilings.items()),
                             admission_violations=len(newly_over_ceiling),
                             published_departures_per_week={f"{a}>{b}": f*7 for (a,b,_),f in published.items()},
                             telemetry=dict(telemetry))
    return dict(model=model_name,seeded=count,retained=retained,repeated_tick_idempotent=True,
                restarted_worker_idempotent=True,network_build_ms=graph_ms,origins=len(graph.edges),staff_report_ms=staff_ms,
                ticks=timings,writer_probes=probes,**stress_result,
                peak_rss_mib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--awbs",type=int,choices=(1000,10000,50000),default=50000)
    parser.add_argument("--model",choices=study.SELECTED_PARAMETERS,required=True)
    parser.add_argument("--stress",action="store_true",help="Increase demand and tighten warehouse admission.")
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    with TemporaryDirectory(prefix="cargo-stock-bench-",dir=args.output.resolve().parent) as directory:
        os.environ.update(PAC_DATA_DIR=directory,PAC_STAGING="1")
        with redirect_stdout(sys.stderr):
            import app
            result=run(app,args.awbs,args.model,args.stress)
    with args.output.open("x",encoding="utf-8") as file:
        json.dump(result,file,indent=2,allow_nan=False)
        file.write("\n")


if __name__ == "__main__":
    main()
