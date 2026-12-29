"""Benchmark authenticated Finance API requests on a disposable PAC database.

Uses the Flask application, production database preparation and real SQLite
connections. The dataset is synthetic. No existing database path is accepted.
"""
from argparse import ArgumentParser
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
import hashlib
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


def percentile(values, fraction):
    data = sorted(values)
    return round(data[max(0, (len(data) * fraction).__ceil__() - 1)], 2)


def samples(values):
    return {"p50_ms": round(statistics.median(values), 2), "p95_ms": percentile(values, .95),
            "max_ms": round(max(values), 2)}


def fingerprint(value):
    """Compare JSON values, including SQLite numbers emitted as 1 or 1.0."""
    def normalize(item):
        if isinstance(item, dict):
            return {key: normalize(nested) for key, nested in item.items()}
        if isinstance(item, list):
            return [normalize(nested) for nested in item]
        if isinstance(item, float) and item.is_integer():
            return int(item)
        return item

    return hashlib.sha256(json.dumps(normalize(value), sort_keys=True).encode()).hexdigest()


def populate(app, count, track_bytes, as_of, operational):
    base = as_of.timestamp() - 730 * 86400
    span = 730 * 86400 / count
    detail = json.dumps({"economics": {"operating_terms": {"ownership": "owned",
        "aircraft": {"max_payload_lbs": 110000}}, "costs": {"fuel": 8200, "crew": 3500, "maintenance": 2300,
        "ownership": 800, "landing_fees": 900, "navigation": 500, "handling": 1800}},
        "track": ["x" * track_bytes]})
    with closing(app.db()) as con, con:
        if operational:
            con.execute("UPDATE wallet SET time=?", (base - 1,))
            con.execute("UPDATE company_ledger SET time=?", (base - 1,))
            con.execute("UPDATE airframes SET asset_id='fixture-'||reg, updated=?", (base - 1,))
            con.execute("UPDATE soc_operating_mode SET lifecycle_since=?", (int(base),))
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
        if operational:
            con.executemany("""INSERT INTO otto_flights(id,actor,request_key,network,source_id,flight_number,
                asset_id,registration,aircraft,dep,arr,committed_at,out_at,in_at,block_min,flight_min,
                distance_nm,payload_lbs,fuel_used_lbs,status,completed_at,revenue,cost,detail,settlement,loading_mode)
                VALUES(:id,'PAC0001',:key,'legacy','benchmark','SYN1',:asset,'SYN','B763F','KCVG','KSEA',
                :at,:at,:at,90,75,400,52000,8000,'Completed',:at,23000,15800,'{}',
                '{"aircraft_allocation":1800,"costs":{"fuel":8200,"maintenance":2300},"cargo_revenue":{"revenue_cents":2300000}}',
                'commercial')""",
                (dict(id=f"otto-{i}", key=f"req-{i}", asset=f"asset-{i % 65}", at=base + i * span * 4)
                 for i in range(count // 4)))
            con.executemany("""INSERT INTO cargo_shipments(id,awb,booking_key,source_awb,origin,destination,current_station,
                status,shipper,consignee,commodity,pieces,gross_weight_lbs,handling,data,created_at,updated_at)
                VALUES(?,?,'fixture',?,'KCVG','KSEA','KSEA','DELIVERED','A','B','General',1,400,'[]','{}',0,0)""",
                ((f"cargo-{i}", f"AWB-{i}", f"AWB-{i}") for i in range(count * 2)))
            con.executemany("""INSERT INTO cargo_movements(shipment_id,event_key,event_type,event_time,pirep_id,status,details)
                VALUES(?,?,'FLIGHT_ARRIVAL',?,?,'DELIVERED','{}')""",
                ((f"cargo-{i}", f"arrival-{i}", base + (i // 2) * span, i // 2 + 1)
                 for i in range(count * 2)))


def close_db_size(path):
    return round(path.stat().st_size / (1024 * 1024), 1)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=25000, choices=(5000, 25000, 100000))
    parser.add_argument("--repetitions", type=int, default=7)
    parser.add_argument("--track-bytes", type=int, default=3500)
    parser.add_argument("--report", action="append", help="Limit a rerun to the named report (repeatable).")
    parser.add_argument("--checkout", type=Path, default=ROOT, help="Run against a local PAC checkout.")
    parser.add_argument("--operational-data", action="store_true", help="Add synthetic Otto and cargo history and measure every tab and period.")
    parser.add_argument("--wal", action="store_true", help="Use WAL on the disposable benchmark logbook.")
    parser.add_argument("--cold-file", action="store_true", help="Advise Linux to drop fixture file pages before each first request.")
    args = parser.parse_args()
    sys.path.insert(0, str(args.checkout.resolve()))
    with tempfile.TemporaryDirectory(prefix="pac-finance-bench-") as temp:
        os.environ["PAC_DATA_DIR"] = temp
        run(args)


def run(args):
    startup = perf_counter()
    import app
    import finance_reporting as finance
    import finance_periods as periods
    from finance_api import Admission
    import finance_api
    from unittest.mock import patch
    bootstrap_import = (perf_counter() - startup) * 1000
    current = (datetime(2026, 12, 15, 12, tzinfo=timezone.utc) if args.operational_data else datetime.now(timezone.utc))
    populate(app, args.rows, args.track_bytes, current, args.operational_data)
    if args.wal:
        with closing(sqlite3.connect(app.DB_PATH)) as con:
            assert con.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
    if args.operational_data:
        app.save_json(app.SETTINGS_PATH, {**app.settings(), "acmi_enabled": True})
        with closing(app.db()) as con, con:
            con.execute("INSERT INTO acmi_customers(id,code,name) VALUES('fixture','TEST','Synthetic Customer')")
            begin = int(current.timestamp() - 730 * 86400)
            end = int(current.timestamp() + 60 * 86400)
            con.execute("""INSERT INTO acmi_contracts(id,customer_id,name,starts_at,ends_at,base)
                VALUES('deal','fixture','Fixture agreement',?,?,'KCVG')""", (begin, end))
            con.execute("""INSERT INTO acmi_contract_terms(contract_id,version,effective_at,eligible_types,cost_policy)
                VALUES('deal',1,?,'["B763F"]','{}')""", (begin,))
            con.execute("INSERT INTO acmi_tiers VALUES ('deal',1,1,'Base',600,900000)")
            con.execute("INSERT INTO acmi_routes VALUES ('deal','east','KCVG','KSEA','EX1',90,NULL)")
            con.execute("INSERT INTO acmi_tier_routes VALUES ('deal',1,1,'east',1,31,0,1440)")
            con.execute("UPDATE acmi_contracts SET status='awarded',current_version=1,current_tier=1 WHERE id='deal'")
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
    def observed(path, **kwargs):
        with original(path, **kwargs) as (con, objects):
            started = perf_counter()
            if trace_enabled:
                con.set_trace_callback(lambda sql: trace.append(sql) if not sql.startswith("--") else None)
            try:
                yield con, objects
            finally:
                timing.append((perf_counter() - started) * 1000)

    finance.snapshot = observed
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
    if args.operational_data:
        windows = {"current": "?compare=none", "previous": history + "&compare=none",
                   "compare": "?compare=qoq", "annual": f"?period=year&year={current.year - 1}&compare=none",
                   "historical": f"?quarter={current.year - 1}-Q2&compare=none"}
        for days in (7, 30):
            day = current.date()
            windows[str(days) + "d"] = f"?period=custom&start={day - timedelta(days=days - 1)}&end={day}&compare=none"
        paths = {f"{report}_{window}": report + query
                 for report in ("overview", "statements", "fleet", "network", "commercial", "costs", "trends", "ledger", "scenario")
                 for window, query in windows.items()}
        paths.update({name: report + windows["current"] + "&" + query for name, report, query in (
            ("trend_cost_detail", "trends", "cost_trend=1"), ("trend_cargo_detail", "trends", "cargo_trend=1"),
            ("statement_cost_detail", "statements", "detail=costs"), ("statement_activity_detail", "statements", "detail=activity"))})

    class ReportClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return current

    def request(path):
        with patch.object(finance_api, "datetime", ReportClock):
            if path.startswith("scenario?"):
                return client.post(prefix + path, json={"fuel_pct": 5},
                                   headers={"Origin": "http://localhost", "X-PAC-Finance": "scenario"})
            return client.get(prefix + path)
    pilot = app.app.test_client()
    with pilot.session_transaction() as session:
        session["pid"] = "PAC0002"
    routine = {}
    for path in (() if args.operational_data else ("/api/bootstrap", "/api/profile", "/api/finance")):
        trace.clear()
        timing.clear()
        started = perf_counter()
        response = pilot.get(path)
        routine[path] = {"status": response.status_code, "ms": round((perf_counter() - started) * 1000, 2),
                         "reporting_snapshots": len(timing)}
    with closing(sqlite3.connect(app.DB_PATH)) as con:
        counts = {table: con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in
                  ("pireps", "otto_flights", "system_flights", "wallet", "company_ledger", "cargo_shipments", "cargo_movements")}
        storage = dict(con.execute("""SELECT name,SUM(pgsize) FROM dbstat WHERE name IN (
            SELECT name FROM sqlite_schema WHERE tbl_name IN ('pireps','otto_flights','system_flights','wallet',
            'company_ledger','cargo_shipments','cargo_movements','cargo_commercial_effects')) GROUP BY name"""))
        journal = con.execute("PRAGMA journal_mode").fetchone()[0]
    print(json.dumps({"rows": args.rows, "fixture_mib": close_db_size(app.DB_PATH), "counts": counts, "storage_bytes": storage,
                      "wal_bytes": sum(p.stat().st_size for p in app.DB_PATH.parent.glob(app.DB_PATH.name + "-wal")),
                      "sqlite": sqlite3.sqlite_version, "cpu_affinity": sorted(os.sched_getaffinity(0)),
                      "journal": journal,
                      "import_ms": round(bootstrap_import, 2), "routine": routine}), flush=True)
    for name, path in paths.items():
        if args.report and name not in args.report:
            continue
        timings, cpu, states, query_counts, snapshot_times, outcomes = [], [], [], [], [], []
        for attempt in range(args.repetitions):
            trace.clear()
            timing.clear()
            if args.cold_file and attempt == 0:
                for path_to_drop in (app.DB_PATH, Path(str(app.DB_PATH) + "-wal")):
                    if path_to_drop.exists():
                        with path_to_drop.open("rb") as fixture:
                            os.posix_fadvise(fixture.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
            started, cpu_start = perf_counter(), process_time()
            response = request(path)
            timings.append((perf_counter() - started) * 1000)
            cpu.append((process_time() - cpu_start) * 1000)
            states.append(response.status_code)
            payload = response.get_json(silent=True) or {}
            outcomes.append(fingerprint(payload) if response.status_code == 200
                            else payload.get("code", str(response.status_code)))
            query_counts.append(len(trace) + 1)  # schema check runs before the trace is installed
            snapshot_times.extend(timing)
        if name in ("historical_overview", "historical_network", "historical_ledger", "overview_current",
                    "network_current", "costs_current", "ledger_current", "trends_current"):
            with closing(sqlite3.connect(app.DB_PATH.as_uri() + "?mode=ro", uri=True)) as con:
                plans[name] = []
                for sql in trace:
                    if not sql.lstrip().upper().startswith(("WITH ", "SELECT KIND,", "SELECT 'HUMAN' SOURCE")):
                        continue
                    plan = [r[3] for r in con.execute("EXPLAIN QUERY PLAN " + sql)]
                    start_sql = perf_counter()
                    rows = con.execute(sql).fetchall()
                    plans[name].append({"plan": plan, "rows": len(rows), "sql_ms": round((perf_counter() - start_sql) * 1000, 2)})
        print(json.dumps({"report": name, "statuses": sorted(set(states)), "queries": max(query_counts),
                          "wall": samples(timings), "first_request_ms": round(timings[0], 2),
                          "cpu": samples(cpu), "snapshot": samples(snapshot_times) if snapshot_times else None,
                          "outcomes": sorted(set(outcomes)),
                          "peak_rss_mib": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)}), flush=True)
    trace_enabled = False
    if args.operational_data and not args.report and journal == "delete":
        contention = []
        for hold in (0.04, 0.11, 0.25):
            for _ in range(3):
                acquired = Event()

                def hold_exclusive():
                    with closing(sqlite3.connect(app.DB_PATH, timeout=1)) as con:
                        con.execute("BEGIN EXCLUSIVE")
                        acquired.set()
                        sleep(hold)
                        con.rollback()

                thread = Thread(target=hold_exclusive)
                thread.start()
                assert acquired.wait(1)
                started = perf_counter()
                result = request("overview?compare=none")
                contention.append({"writer_hold_ms": round(hold * 1000), "status": result.status_code,
                                   "request_ms": round((perf_counter() - started) * 1000, 2)})
                thread.join()
        print(json.dumps({"rollback_lock_probe": contention}), flush=True)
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
                statuses.append(request("overview?compare=none" if args.operational_data else "overview" + history).status_code)
                sleep(.08)
        sleep(max(0, 1.5 - (perf_counter() - started)))
        stop_writes.set()
        thread.join()
        wal = Path(str(app.DB_PATH) + "-wal")
        print(json.dumps({"writer": load, "busy_timeout_seconds": timeout, "report_statuses": statuses, "writes_attempted": len(timings),
                          "wal_bytes_after_writes": wal.stat().st_size if wal.exists() else 0,
                          "busy_writes": len(failures), "wall": samples(timings)}), flush=True)
    print(json.dumps({"query_plans": plans}), flush=True)


if __name__ == "__main__":
    main()
