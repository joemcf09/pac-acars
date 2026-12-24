"""Bounded FIN-02 timing on disposable data using the actual Flask application."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import resource
import shutil
import sqlite3
import statistics
import sys
import tempfile
from threading import Event
from time import perf_counter, process_time, sleep
import tracemalloc
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "tests" / "fixtures")]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--flights", type=int, choices=(5000, 25000), default=5000)
parser.add_argument("--pilot-only", action="store_true")
args = parser.parse_args()
PASSWORD = "Synthetic-Finance-Benchmark-2026"
PATH = "/api/staff/finance/publications"
PUBLIC = "/investor-relations/"


def summary(values):
    ordered = sorted(values)
    return {key: round(value * 1000, 3) for key, value in
            (("p50_ms", statistics.median(ordered)), ("p95_ms", ordered[int(.95 * (len(ordered) - 1))]),
             ("max_ms", ordered[-1]))}


def timed(action, count):
    wall, cpu = [], []
    for _ in range(count):
        start, work = perf_counter(), process_time()
        result = action()
        wall.append(perf_counter() - start)
        cpu.append(process_time() - work)
    return summary(wall) | {"cpu_p50_ms": summary(cpu)["p50_ms"], "bytes": len(result.data)}


def run(tmp):
    os.environ.update(PAC_DATA_DIR=tmp, PAC_STAGING="0")
    shutil.copy2(ROOT / "data" / "runways.json", tmp)
    import app as app_module
    import auth
    from fin02_data import flight, seed, timestamp

    owner = app_module.app.test_client()
    assert owner.post("/api/auth/setup", json={"password": PASSWORD}).status_code == 200
    with app_module.db() as con:
        seed(con)
        start = datetime(2023, 1, 1)
        for index in range(args.flights):
            when = start + timedelta(hours=30_000 * index / args.flights)
            flight(con, when.isoformat(), revenue=15_000 + index % 1000, cost=8500, profit=6500 + index % 1000)
        sample_rows = [(timestamp("2025-01-05") + index * 530, -50 if index % 9 else 180)
                       for index in range(args.flights // 2)]
        con.executemany("INSERT INTO company_ledger(time,kind,amount) VALUES(?,'lease',?)", sample_rows)
        con.executemany("INSERT INTO wallet(time,amount,kind,pilot_id) VALUES(?,?,'base_pay','PAC0002')", sample_rows)
    auth._set_password("PAC0002", PASSWORD)
    pilot = app_module.app.test_client()
    assert pilot.post("/api/auth/login", json={"pilot_id": "PAC0002", "password": PASSWORD}).status_code == 200
    database_open = sqlite3.connect
    statements = []

    def traced(*values, **options):
        con = database_open(*values, **options)
        con.set_trace_callback(statements.append)
        return con

    def measured(path, client, count=24, **options):
        def request():
            result = client.get(path, **options)
            assert result.status_code in (200, 304), (path, result.status_code)
            return result
        return timed(request, count)

    def heap(path, client):
        tracemalloc.start()
        response = client.get(path)
        _, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        assert response.status_code == 200
        return peak

    result = {"sample_flights": args.flights}
    for endpoint in ("/api/bootstrap", "/api/finance"):
        with patch("sqlite3.connect", traced):
            assert pilot.get(endpoint).status_code == 200
        row = measured(endpoint, pilot, 12) if endpoint.endswith("finance") else {}
        row.update(statements=len(statements),
                   reporting_statements=sum("SELECT BUCKET,COUNT(*) RECORDS" in s.upper() for s in statements))
        if endpoint.endswith("finance"):
            row["python_heap_peak_bytes"] = heap(endpoint, pilot)
        result[endpoint] = row
        statements.clear()
    if args.pilot_only:
        return result

    import earnings_reports
    from investor_store import Store
    auth_report = {"X-PAC-Publication": owner.get(PATH).json["csrf"]}
    result["generation"] = {}
    for key in ("2024", "2024-Q4", "2025-Q1", "2025-Q2", "2025"):
        start = perf_counter()
        draft = owner.post(f"{PATH}/{key}", json={"action": "generate", "token": None}, headers=auth_report)
        assert draft.status_code == 200, (key, draft.json)
        result["generation"][key] = round((perf_counter() - start) * 1000, 3)
        published = owner.post(f"{PATH}/{key}", json={"action": "publish", "token": draft.json["draft"]["token"],
                               "confirm": key, "revision": 1}, headers=auth_report)
        assert published.status_code == 200, published.json
    store = Store(Path(tmp) / "investor_relations")
    result["artifact_bytes"] = [file.stat().st_size for file in (store.root / "artifacts").glob("*.json")]
    result["journal_mode"] = database_open(app_module.DB_PATH).execute("PRAGMA journal_mode").fetchone()[0]
    guest = app_module.app.test_client()

    def unexpected(*_a, **_kw):
        raise AssertionError("Public request invoked operational SQLite or earnings generation.")

    def writer(stop, latencies, errors):
        with database_open(app_module.DB_PATH, timeout=0.5) as con:
            while not stop.is_set():
                start = perf_counter()
                try:
                    with con:
                        con.execute("UPDATE pilots SET hub='KCVG' WHERE id='PAC0002'")
                except sqlite3.Error:
                    errors.append(1)
                latencies.append(perf_counter() - start)
                stop.wait(0.003)

    def visit():
        client = app_module.app.test_client()
        return measured(PUBLIC + "2025", client, 12)

    @contextmanager
    def writes():
        stop, latencies, errors = Event(), [], []
        with ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(writer, stop, latencies, errors)
            try:
                yield latencies, errors
            finally:
                stop.set()
            pending.result()

    with writes() as (idle, idle_errors):
        sleep(0.35)
    with patch("sqlite3.connect", unexpected), patch.object(earnings_reports, "calculate", unexpected):
        result["landing_first"] = measured(PUBLIC, guest, 1)
        result["landing_warm"] = measured(PUBLIC, guest)
        result["quarter"] = measured(PUBLIC + "2025-Q1", guest)
        result["archived_year"] = measured(PUBLIC + "2024", guest)
        result["authenticated"] = measured(PUBLIC, pilot)
        entity = guest.get(PUBLIC)
        result["conditional"] = measured(PUBLIC, guest, headers={"If-None-Match": entity.headers["ETag"]})
        assert result["conditional"]["bytes"] == 0
        result["public_heap_peak_bytes"] = heap(PUBLIC, guest)
        with writes() as (busy, busy_errors):
            with ThreadPoolExecutor(max_workers=4) as pool:
                result["four_visitors_highest_p95_ms"] = max(job["p95_ms"] for job in pool.map(lambda _i: visit(), range(4)))
            sleep(0.25)
    result["writer_alone"] = summary(idle) | {"commits": len(idle), "errors": len(idle_errors)}
    result["writer_with_visitors"] = summary(busy) | {"commits": len(busy), "errors": len(busy_errors)}
    result["public_database_connections"] = result["public_reporting_calls"] = 0
    result["peak_process_rss_kib"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return result


with tempfile.TemporaryDirectory(prefix="pac-fin02-benchmark-") as tmp:
    print(json.dumps(run(tmp), indent=2))
