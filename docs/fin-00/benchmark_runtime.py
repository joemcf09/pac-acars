"""Benchmark authenticated Finance API requests on a disposable PAC database.

Uses the Flask application, production database preparation and real SQLite
connections. The dataset is synthetic. No existing database path is accepted.
"""
from argparse import ArgumentParser
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import resource
import sqlite3
import statistics
import sys
import tempfile
from threading import Event, Thread
from time import perf_counter, process_time, sleep

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def percentile(values, fraction):
    data = sorted(values)
    return round(data[max(0, (len(data) * fraction).__ceil__() - 1)], 2)


def samples(values):
    return {"p50_ms": round(statistics.median(values), 2), "p95_ms": percentile(values, .95),
            "max_ms": round(max(values), 2)}


def populate(app, count, track_bytes):
    base = datetime.now(timezone.utc).timestamp() - 730 * 86400
    span = 730 * 86400 / count
    detail = json.dumps({"economics": {"operating_terms": {"ownership": "owned",
        "aircraft": {"max_payload_lbs": 110000}}, "costs": {"fuel": 8200, "crew": 3500, "maintenance": 2300,
        "ownership": 800, "landing_fees": 900, "navigation": 500, "handling": 1800}},
        "track": ["x" * track_bytes]})
    with closing(app.db()) as con, con:
        con.execute("""INSERT OR REPLACE INTO pilots(id,name,status,staff,password_hash) VALUES
            ('PAC0001','Synthetic Admin','Active',1,'fixture'),
            ('PAC0002','Synthetic Pilot','Active',0,'fixture')""")
        con.executemany("""INSERT INTO pireps(filed_at,pilot_id,review_status,demo,aircraft,asset_id,
            airframe,dep,arr,category,mission_id,status,block_min,distance_nm,payload_lbs,fuel_used_lbs,revenue,cost,profit,score,detail)
            VALUES (?,?,?,?,?,?,?, ?,?,'Scheduled',?,'Delivered',?,?,?,?,25000,18000,7000,98,?)""",
            ((base + i * span, f"PAC{2+i%240:04}", "Pending" if i % 17 == 0 else "Accepted", int(i % 29 == 0),
              f"T{i % 8}", f"asset-{i % 65}", f"TEST{i % 65}", f"K{i % 61:03}",
              f"K{(i // 13) % 61:03}", f"synthetic-{i}", 60 + i % 200, 250 + i % 3000,
              18000 + i % 45000, 11000 + i % 2000, detail) for i in range(count)))
        con.executemany("INSERT INTO wallet(time,kind,amount,pilot_id) VALUES(?,?,14,'PAC0002')",
            ((base + i * span / 1.2, ("profit_share", "base_pay", "flight_pay", "role_stipend")[i % 4])
             for i in range(int(1.2 * count))))
        con.executemany("INSERT INTO company_ledger(time,kind,amount) VALUES(?,'lease',-450)",
                        ((base + i * span * 50,) for i in range(count // 50)))
        con.executemany("""INSERT INTO system_flights(id,flight_number,operation_type,request_key,asset_id,registration,
            aircraft,operator,requester,dep,arr,distance_nm,modeled_nm,block_min,flight_min,fuel_used_lbs,cycles,
            payload_lbs,revenue,cost,wallet_fee,wallet_discount,requested_at,completed_at,execution_mode,status,method_version,detail)
            VALUES(?,?,'reposition',?,?,'SYN',?,'system','PAC0002','KCVG','KSEA',400,400,90,80,850,1,0,0,400,
            0,0,?,?,'instant','Completed',1,'{"costs":{"fuel":200,"ownership":200}}')""",
            ((f"ferry-{i}", f"AF-{i}", f"req-{i}", f"asset-{i % 65}", f"T{i % 8}", base + i * span * 25,
              base + i * span * 25) for i in range(count // 25)))


def close_db_size(path):
    return round(path.stat().st_size / (1024 * 1024), 1)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=25000, choices=(5000, 25000, 100000))
    parser.add_argument("--repetitions", type=int, default=7)
    parser.add_argument("--track-bytes", type=int, default=3500)
    parser.add_argument("--report", action="append", help="Limit a rerun to the named report (repeatable).")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="pac-finance-bench-") as temp:
        os.environ["PAC_DATA_DIR"] = temp
        run(args)


def run(args):
    startup = perf_counter()
    import app
    import finance_reporting as finance
    import finance_periods as periods
    from finance_api import Admission
    bootstrap_import = (perf_counter() - startup) * 1000
    populate(app, args.rows, args.track_bytes)
    client = app.app.test_client()
    pid = "PAC0001"
    with client.session_transaction() as session:
        session["pid"] = pid
    # Admission is separately covered by functional tests. Exclude per-account
    # throttling from repeated microbenchmark requests.
    Admission.accept = lambda self, pilot_id: True
    trace = []
    timing = []
    original = finance.snapshot
    plans = {}
    trace_enabled = True

    @contextmanager
    def observed(path):
        with original(path) as (con, objects):
            started = perf_counter()
            if trace_enabled:
                con.set_trace_callback(lambda sql: trace.append(sql) if not sql.startswith("--") else None)
            try:
                yield con, objects
            finally:
                timing.append((perf_counter() - started) * 1000)

    finance.snapshot = observed
    current = datetime.now(timezone.utc)
    start = periods.quarter_start(current)
    prior = periods.shift_month(start, -3)
    history = f"?quarter={prior.year}-Q{(prior.month + 2) // 3}"
    prefix = "/api/staff/finance/"
    paths = {
        "current_overview": "overview", "historical_overview": "overview" + history,
        "historical_statements": "statements" + history, "historical_fleet": "fleet" + history,
        "historical_network": "network" + history, "historical_costs": "costs" + history,
        "historical_ledger": "ledger" + history, "eight_quarters_summary": "trends",
        "two_quarters_costs": "trends?cost_trend=1", "two_quarters_cargo": "trends?cargo_trend=1",
        "historical_statement_cost_detail": "statements" + history + "&detail=costs",
    }
    pilot = app.app.test_client()
    with pilot.session_transaction() as session:
        session["pid"] = "PAC0002"
    routine = {}
    for path in ("/api/bootstrap", "/api/profile", "/api/finance"):
        trace.clear()
        timing.clear()
        started = perf_counter()
        response = pilot.get(path)
        routine[path] = {"status": response.status_code, "ms": round((perf_counter() - started) * 1000, 2),
                         "reporting_snapshots": len(timing)}
    print(json.dumps({"rows": args.rows, "fixture_mib": close_db_size(app.DB_PATH),
                      "sqlite": sqlite3.sqlite_version, "cpu_affinity": sorted(os.sched_getaffinity(0)),
                      "journal": sqlite3.connect(app.DB_PATH).execute("PRAGMA journal_mode").fetchone()[0],
                      "import_ms": round(bootstrap_import, 2), "routine": routine}), flush=True)
    for name, path in paths.items():
        if args.report and name not in args.report:
            continue
        timings, cpu, states, query_counts, snapshot_times = [], [], [], [], []
        for _ in range(args.repetitions):
            trace.clear()
            timing.clear()
            started, cpu_start = perf_counter(), process_time()
            response = client.get(prefix + path)
            timings.append((perf_counter() - started) * 1000)
            cpu.append((process_time() - cpu_start) * 1000)
            states.append(response.status_code)
            query_counts.append(len(trace) + 1)  # schema check runs before the trace is installed
            snapshot_times.extend(timing)
        if name in ("historical_overview", "historical_network", "historical_ledger"):
            with original(app.DB_PATH) as (con, _):
                plans[name] = []
                for sql in trace:
                    if not sql.lstrip().upper().startswith(("WITH ", "SELECT KIND,", "SELECT 'HUMAN' SOURCE")):
                        continue
                    plan = [r[3] for r in con.execute("EXPLAIN QUERY PLAN " + sql)]
                    start_sql = perf_counter()
                    rows = con.execute(sql).fetchall()
                    plans[name].append({"plan": plan, "rows": len(rows), "sql_ms": round((perf_counter() - start_sql) * 1000, 2)})
        print(json.dumps({"report": name, "statuses": sorted(set(states)), "queries": max(query_counts),
                          "wall": samples(timings), "cpu": samples(cpu), "snapshot": samples(snapshot_times),
                          "peak_rss_mib": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)}), flush=True)
    trace_enabled = False
    writer_loads = () if args.report else (("idle", 5), ("overlapping", 5), ("short-timeout diagnostic", .08))
    for load, timeout in writer_loads:
        start_writes, stop_writes = Event(), Event()
        timings, failures = [], []

        def writer():
            with closing(sqlite3.connect(app.DB_PATH, timeout=timeout)) as con:
                start_writes.set()
                while not stop_writes.is_set():
                    started = perf_counter()
                    try:
                        with con:
                            # Representative small write to existing indexed flight and wallet tables.
                            con.execute("UPDATE pireps SET score=98 WHERE id=1")
                            con.execute("UPDATE wallet SET amount=14 WHERE id=1")
                    except sqlite3.OperationalError:
                        failures.append(1)
                    timings.append((perf_counter() - started) * 1000)
                    sleep(.02)

        thread = Thread(target=writer)
        thread.start()
        start_writes.wait()
        started = perf_counter()
        statuses = []
        if load != "idle":
            for _ in range(5):
                statuses.append(client.get(prefix + "overview" + history).status_code)
                sleep(.08)
        sleep(max(0, 1.5 - (perf_counter() - started)))
        stop_writes.set()
        thread.join()
        print(json.dumps({"writer": load, "busy_timeout_seconds": timeout, "report_statuses": statuses, "writes_attempted": len(timings),
                          "busy_writes": len(failures), "wall": samples(timings)}), flush=True)
    print(json.dumps({"query_plans": plans}), flush=True)


if __name__ == "__main__":
    main()
