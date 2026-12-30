"""Isolated concurrent human loadsheets, Otto release work, and ACARS hello."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
import statistics
import sys
from tempfile import TemporaryDirectory
from threading import Barrier, local
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
from otto_fixtures import policy, stock, submit
from test_discretionary_cargo import enable
from test_soc_operations import setup
from test_staff_schedules import json_ok


def benchmark(app, maximum, samples=20):
    staff, first, second, observer, _ = setup(app, volumetric_loading=True)
    enable(staff, app.cargo_orders.SETTING)
    try:
        from tools.replay_discretionary_cargo import leg
        routes = [dict(leg(app, "KCVG", final), id=number)
                  for final, number in (("KSFO","PAC1022"), ("KLAX","PAC1023"), ("KSAN","PAC1024"))]
        with patch.object(app, "ROUTES", {route["id"]:route for route in routes}),                 patch.object(app, "scheduled_connectivity", return_value=routes):
            return measure(app, maximum, samples, staff, first, second, observer)
    finally:
        app.app.testing = False


def measure(app, maximum, samples, staff, first, second, observer):
    now = time.time()
    path = "/api/staff/cargo-demand/management"
    state = json_ok(staff.get(path))
    json_ok(staff.post(path, headers={"X-Cargo-Confirmation":state["confirmation"]},
                      json=dict(action="save", revision=state["revision"], edits={"fields":{"road_max_nm":maximum}})))
    for dest, n in (("KLAX",35), ("KSAN",15), ("KSFO",8)):
        stock(app, n, now=now, origin="KCVG", destination=dest, aircraft="MD11F", weight_lbs=4000)
    reg, sid, _ = stock(app, 1, now=now, origin="KCVG", destination="KSFO", aircraft="MD11F")[0]
    confirmation = policy(staff, True, 10)
    release, _ = submit(staff, confirmation, dict(network="legacy", source_id="PAC1022", registration=reg,
                        cargo_ids=[sid], departure=datetime.fromtimestamp(now+300, timezone.utc).isoformat()), commit=False)
    body = dict(mission_id="PAC1022", aircraft="MD11F")
    json_ok(first.post("/api/plan/loadsheet", json=body))

    traces = local()
    connect = sqlite3.connect

    def instrument(*args, **kwargs):
        con = connect(*args, **kwargs)
        def trace(statement):
            if hasattr(traces, "sql"):
                traces.sql += 1
                traces.writer += statement.upper().startswith("BEGIN IMMEDIATE")
                traces.schedule += "S.DEP<=" in statement.upper()
        con.set_trace_callback(trace)
        return con

    worker_metrics = []

    def worker(i):
        result = {}
        outcome = app.otto.advance(app.db, app.app.logger,
            lambda: now + (240 if i == 0 else 360 if i < samples//2 else 24*3600), metrics=result)
        worker_metrics.append(result)
        return outcome

    work = {
        "human_1":lambda i: first.post("/api/plan/loadsheet", json=body).status_code,
        "human_2":lambda i: second.post("/api/plan/loadsheet", json=body).status_code,
        "acars_hello":lambda i: observer.get("/api/acars/app/hello").status_code,
        "otto_dispatch":lambda i: (staff.post("/api/staff/otto/dispatch", json=release,
            headers={"X-Otto-Confirmation":confirmation}) if i == 0 else
            staff.get("/api/staff/otto/options?network=legacy&source_id=PAC1023")).status_code,
        "otto_worker":worker,
    }
    ready = Barrier(len(work))

    def task(kind, run):
        ready.wait()
        out = []
        for i in range(samples):
            traces.sql = traces.writer = traces.schedule = 0
            wall, cpu = time.perf_counter(), time.thread_time()
            result = run(i)
            out.append((1000*(time.perf_counter()-wall), 1000*(time.thread_time()-cpu),
                        traces.sql, traces.writer, traces.schedule, result))
        return kind, out

    with patch.object(sqlite3, "connect", instrument), ThreadPoolExecutor(len(work)) as pool:
        futures = [pool.submit(task, kind, run) for kind, run in work.items()]
        results = dict(future.result() for future in futures)
    fields = {}
    for kind, rows in results.items():
        walls, cpu, sql, writers, schedule, statuses = zip(*rows)
        fields[kind] = dict(
            wall_median_ms=round(statistics.median(walls),3), wall_p95_ms=round(statistics.quantiles(walls,n=20)[18],3),
            thread_cpu_median_ms=round(statistics.median(cpu),3), sql_median=statistics.median(sql),
            dated_reads=sum(schedule), write_transactions=sum(writers), status_counts={str(x):statuses.count(x) for x in set(statuses)},
            busy_responses=statuses.count(503))
    fields["otto_worker"].update(
        writer_wait_peak_ms=max(m["writer_wait_ms"] for m in worker_metrics),
        busy_interruptions=sum(m["interruption"] == "busy" for m in worker_metrics),
        transition_peak_ms=max(m["max_transition_ms"] for m in worker_metrics),
    )
    return dict(max_nm=maximum, samples_per_worker=samples, **fields)


if __name__ == "__main__":
    from subprocess import run
    if len(sys.argv) == 1:
        for radius in ("0", "300"):
            run([sys.executable, __file__, radius], check=True)
    else:
        with TemporaryDirectory() as folder:
            os.environ.update(PAC_DATA_DIR=folder, PAC_STAGING="1")
            with redirect_stdout(sys.stderr):
                import app
                result = benchmark(app, int(sys.argv[1]))
            print(json.dumps(result), flush=True)
