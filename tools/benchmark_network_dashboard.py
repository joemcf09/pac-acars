"""Benchmark the dashboard and overlapping pilot requests using disposable PAC databases."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import argparse
import importlib.util
import json
import os
from pathlib import Path
import random
import shutil
import sqlite3
import statistics
import sys
import tempfile
from threading import Event
import time
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import network_dashboard as nmd
from flask import Flask

ENDPOINT = "/api/staff/network-dashboard"
MIB = 1024 * 1024


def stats(samples):
    ordered = sorted(samples)
    return {"n": len(ordered), "median_ms": round(statistics.median(ordered) * 1000, 2),
            "p95_ms": round(ordered[(95 * len(ordered) + 99) // 100 - 1] * 1000, 2)}


def timed(samples, fn):
    start = time.perf_counter()
    result = fn()
    samples.append(time.perf_counter() - start)
    return result


def footprint(obj, visited=None):
    visited = set() if visited is None else visited
    if id(obj) in visited:
        return 0
    visited.add(id(obj))
    size = sys.getsizeof(obj)
    if isinstance(obj, dict):
        size += sum(footprint(k, visited) + footprint(v, visited) for k, v in obj.items())
    elif isinstance(obj, (tuple, list)):
        size += sum(footprint(x, visited) for x in obj)
    return size


def seed(app, count, mixed):
    routes = sorted({(r["origin"]["icao"], r["destination"]["icao"]) for r in app.ROUTES.values()})
    rng = random.Random(158)
    now = time.time()
    detail = json.dumps({"track": [[17.347, -110.015, 37000, 414]] * 75})
    pilots = [f"PAC{i + 1000}" for i in range(64)]

    def reports():
        for i in range(count):
            age = (count - i) * 180 * nmd.DAY / count
            dep, arr = rng.choice(routes)
            yield (now - age, f"PGI{i}", pilots[i % len(pilots)], dep, arr, i % 137 == 0,
                   "Pending" if i % 33 == 0 else "Rejected" if i % 87 == 0 else "Accepted",
                   "Failed" if i % 217 == 0 else "Delivered", rng.randrange(75, 600),
                   rng.randrange(1000, 190000), rng.randrange(300, 3200), detail)

    def shipments():
        for i in range(count + 160):
            dep, arr = rng.choice(routes)
            waiting = i < max(160, count // 10)
            stamp = now - (count + 160 - i) * 180 * nmd.DAY / (count + 160)
            yield (str(i), f"901-{i + 10000000}", f"fixture-{i}", str(i), dep, arr, dep if waiting else arr,
                   "AT_STATION" if waiting else "DELIVERED_LATE" if i % 7 == 0 else "DELIVERED",
                   rng.randrange(500, 45000), stamp - 86400, stamp)

    with closing(app.db()) as con, con:
        con.execute("DELETE FROM pireps")
        con.execute("DELETE FROM cargo_shipments")
        con.execute("DELETE FROM cargo_movements")
        con.execute("DELETE FROM otto_flights")
        con.executemany("""INSERT OR IGNORE INTO pilots (id,name,status) VALUES (?,?,'Active')""", [(p,p) for p in pilots])
        con.executemany("""INSERT INTO pireps (filed_at,flight_number,pilot_id,dep,arr,demo,review_status,
            status,block_min,payload_lbs,distance_nm,detail,aircraft) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,'B738F')""", reports())
        con.executemany("""INSERT INTO cargo_shipments (id,awb,booking_key,source_awb,origin,destination,
            current_station,status,gross_weight_lbs,created_at,updated_at,shipper,consignee,commodity,pieces,handling,data)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,'Fixture','Fixture','Packaged freight',10,'[]','{}')""", shipments())
        con.execute("""INSERT INTO cargo_movements
            (shipment_id,event_key,event_type,event_time,from_station,to_station,status,details)
            SELECT id,'synthetic-arrival:'||id,'FLIGHT_ARRIVAL',updated_at,origin,destination,status,'{}'
            FROM cargo_shipments WHERE status IN ('DELIVERED','DELIVERED_LATE')""")
        con.execute("""UPDATE pireps SET revenue=payload_lbs/5,cost=block_min*35
            WHERE demo=0 AND review_status='Accepted'""")
        if mixed:
            con.executemany("""INSERT INTO otto_flights
                (id,actor,request_key,network,source_id,flight_number,asset_id,registration,aircraft,dep,arr,
                committed_at,out_at,in_at,block_min,flight_min,distance_nm,payload_lbs,fuel_used_lbs,
                status,completed_at,loading_mode,revenue,cost,detail,settlement)
                VALUES (?,'PAC0001',?,'legacy',?,?,'synthetic_asset','TST738','B738F',?,?,?,?,?,180,155,1100,28000,5000,
                        'Completed',?,'commercial',14000,8500,'{}','{}')""",
                ((str(i), str(i), f"move-{i}", f"OTTO{i}", *rng.choice(routes),
                  stamp-14400, stamp-10800, stamp, stamp)
                 for i in range(count // 2)
                 for stamp in [now - (count // 2 - i) * 180 * nmd.DAY / (count // 2)]))
        con.executemany("UPDATE airframes SET status=?,location=? WHERE reg=?",
                        [("Maintenance", "KCVG", "N738PC"), ("Available", app.ROUTES["PAC1022"]["origin"]["icao"], "N010PC")])


def connect_observing(trace):
    def open_db(*args, **kwargs):
        con = sqlite3.connect(*args, **kwargs)
        con.set_trace_callback(trace)
        return con

    return SimpleNamespace(connect=open_db, Row=sqlite3.Row, Error=sqlite3.Error, OperationalError=sqlite3.OperationalError)


def measure_snapshots(app, module, baseline=False):
    import auth

    test_app = Flask("benchmark-dashboard")
    test_app.secret_key = "isolated synthetic dashboard benchmark"
    test_app.before_request(auth.gatekeeper)
    backend = []

    def load(key):
        if baseline:
            call = lambda: module.collect(app.DB_PATH, key)
        else:
            period, source, sections, *_ = key
            call = lambda: module.collect(app.DB_PATH, period, source, sections, settings=app.settings())
        return timed(backend, call)

    cache = module.SnapshotCache(load, app.app.logger)
    with patch.object(module, "SnapshotCache", return_value=cache):
        module.register(test_app, vars(app))
    client = test_app.test_client()
    with client.session_transaction() as session:
        session["pid"] = "PAC0001"

    results = {}
    periods = ("7", "30", "90") if baseline else ("7", "30", "90", "qtd")
    for period in periods:
        print(f"{'Before' if baseline else 'After'} · {period}", flush=True)
        path = f"{ENDPOINT}?days={period}"
        cold, warm, sql, backend = [], [], [], []
        failures, incomplete, queries, probes = 0, 0, [], 0
        with patch.object(module, "sqlite3", connect_observing(sql.append)):
            for _ in range(7):
                cache.snapshots.clear()
                cache.retry_at = 0 if baseline else {}
                sql.clear()
                response = timed(cold, lambda: client.get(path))
                if response.status_code == 503:
                    failures += 1
                else:
                    assert response.status_code == 200, response.json
                    incomplete += int(bool(response.json.get("unavailable")))
                    queries = [statement for statement in sql if statement.lstrip().startswith(("SELECT", "WITH"))]
                    probes = sql.count("PRAGMA schema_version")
            if not cache.snapshots:
                results[period] = {"cold": stats(cold), "cold_unavailable": failures}
                continue
            sql.clear()
            for _ in range(25):
                response = timed(warm, lambda: client.get(path))
                assert response.status_code == 200
        with closing(app.db()) as con:
            plans = [[row[3] for row in con.execute("EXPLAIN QUERY PLAN " + statement)] for statement in queries]
        results[period] = {"cold": stats(cold), "backend": stats(backend), "cold_unavailable": failures,
                           "cold_incomplete": incomplete,
                           "warm": stats(warm), "bytes": len(response.data),
                           "cold_analytics_queries": len(queries), "warm_analytics_queries": len(sql),
                           "cold_read_lock_probes": probes, "plans": plans}
    if not baseline:
        with client.session_transaction() as session:
            session["pid"] = "BENCH_OBSERVER"
        observer = client.get(ENDPOINT)
        with client.session_transaction() as session:
            session["pid"] = "BENCH_DENIED"
        denied = client.get(ENDPOINT)
        results["roles"] = {"observer": observer.status_code, "observer_bytes": len(observer.data),
                            "ordinary_pilot": denied.status_code, "ordinary_pilot_bytes": len(denied.data)}
    return {"periods": results, "snapshot_cache_bytes": footprint(cache.snapshots)}


def measure_failover(app):
    entered, proceed = Event(), Event()
    state = {"count": 0}

    def load(days):
        state["count"] += 1
        entered.set()
        if not proceed.wait(3):
            raise TimeoutError
        return nmd.collect(app.DB_PATH, days)

    cache = nmd.SnapshotCache(load, app.app.logger)
    cache.snapshots[30] = (time.monotonic() - 1, {"days": 30})
    times = []
    with ThreadPoolExecutor() as pool:
        winning = pool.submit(cache.get, 30)
        try:
            assert entered.wait(3)
            stale = timed(times, lambda: cache.get(30))[1]
            missing = timed(times, lambda: cache.get(7))[1]
        finally:
            proceed.set()
        assert winning.result()[1] == "fresh"
    locked_samples = []
    with closing(sqlite3.connect(app.DB_PATH)) as con:
        con.execute("BEGIN EXCLUSIVE")
        cache = nmd.SnapshotCache(lambda days: nmd.collect(app.DB_PATH, days), app.app.logger)
        locked_result = timed(locked_samples, lambda: cache.get(90))[1]
        retry_result = timed(locked_samples, lambda: cache.get(90))[1]
    return {"parallel_refreshes": state["count"], "stale_request": stale, "missing_request": missing,
            "stale_and_missing_ms": [round(t * 1000, 3) for t in times],
            "locked_request": locked_result, "cooldown_request": retry_result,
            "locked_and_cooldown_ms": [round(t * 1000, 3) for t in locked_samples]}


def measure_pilot_traffic(app, staff):
    import speedup

    def pilot_client(pid):
        client = app.app.test_client()
        with client.session_transaction() as session:
            session["pid"] = pid
        return client

    pilot, inbound = pilot_client("FIXTURE"), pilot_client("AIRBORNE")
    assert staff.post("/api/settings", json={"enforce_pilot_location": False, "enforce_ranks": False,
        "require_type_ratings": False}).status_code == 200
    with closing(app.db()) as con, con:
        con.executemany("""INSERT INTO pilots (id,name,status,checkride,password_hash,location)
            VALUES (?,?,'Active','Waived','fixture','KMEM')""", [(name,name) for name in ("FIXTURE", "AIRBORNE")])
    booking = {"mission_id": "PAC1022", "aircraft": "B733F", "airframe": "N010PC", "zone_ack": True}
    # A second pilot is already tracking an active app flight. Keep its session independent of the book/cancel loop.
    seed_booking = {"mission": app.ROUTES["PAC1022"], "aircraft": "B733F", "flight_number": "PGI9900",
                    "requested_at": time.time(), "ofp": None, "uplinks": []}
    with closing(app.db()) as con, con:
        con.execute("INSERT INTO bookings (pilot_id,data,requested_at) VALUES ('AIRBORNE',?,?)",
                    (json.dumps(seed_booking), seed_booking["requested_at"]))
    app.SESSIONS["AIRBORNE"] = {"remote": {"source": "MSFS", "requested_at": seed_booking["requested_at"]}}
    requests = {
        "homepage_data": lambda: pilot.get("/api/va/home"),
        "mission_board_bootstrap": lambda: pilot.get("/api/bootstrap"),
        "acars_telemetry": lambda: inbound.post("/api/acars/app/live", json={"status": {"phase": "Cruise", "altitude_ft": 33000},
            "requested_at": seed_booking["requested_at"]}),
        "create_booking": lambda: pilot.post("/api/booking", json=booking),
    }

    with ThreadPoolExecutor() as pool:
        results = {}
        for name, send in requests.items():
            assert send().status_code == 200  # Initialize unrelated application caches before sampling.
            if name == "create_booking":
                assert pilot.delete("/api/booking").status_code == 200
            samples = {"without_dashboard": [], "overlapping_cold_refresh": []}
            refresh_samples, interrupted = [], 0
            for i in range(20):
                speedup._store.clear()  # Compare existing cache misses in both arms.
                started = Event()

                def refresh():
                    began = time.perf_counter()
                    try:
                        with patch.object(nmd, "sqlite3", connect_observing(lambda _: started.set())):
                            nmd.collect(app.DB_PATH, 90)
                        return True
                    except TimeoutError:
                        return False
                    except sqlite3.OperationalError as error:
                        if not isinstance(error, nmd.SnapshotInterrupted) and str(error) not in ("interrupted", "database is locked"):
                            raise
                        return False
                    finally:
                        refresh_samples.append(time.perf_counter() - began)

                use_dashboard = i % 2 == 1
                future = pool.submit(refresh) if use_dashboard else None
                if future:
                    assert started.wait(2)
                response = timed(samples["overlapping_cold_refresh" if future else "without_dashboard"], send)
                assert response.status_code == 200, (name, response.status_code, response.json)
                if future and not future.result():
                    interrupted += 1
                if name == "create_booking":
                    assert pilot.delete("/api/booking").status_code == 200
            results[name] = {group: stats(values) for group, values in samples.items()}
            results[name]["dashboard_refresh"] = stats(refresh_samples) | {"interrupted": interrupted}
    return results


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("output", nargs="?", type=Path)
    parser.add_argument("--baseline", type=Path, help="Path to the baseline worktree's network_dashboard.py")
    arguments = parser.parse_args()
    baseline = None
    if arguments.baseline:
        spec = importlib.util.spec_from_file_location("dashboard_baseline", arguments.baseline)
        baseline = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(baseline)
    with tempfile.TemporaryDirectory(prefix="pac-nmd-benchmark-") as data:
        os.environ.update(PAC_DATA_DIR=data, PAC_STAGING="1", PAC_SPEEDUP="1")
        os.environ.pop("PAC_HOPPIE_LOGON", None)
        shutil.copy2(ROOT / "data/runways.json", data)
        import app

        staff = app.app.test_client()
        assert staff.post("/api/auth/setup", json={"password": "Isolated-Benchmark-Staff-123"}).status_code == 200
        import company
        with closing(app.db()) as con, con:
            con.executemany("""INSERT INTO pilots(id,name,status,password_hash) VALUES (?,?,'Active','fixture')""",
                            ((pid,pid) for pid in ("BENCH_OBSERVER", "BENCH_DENIED")))
            company.assign(con, "BENCH_OBSERVER", "staff_observer", "fixture")
        sizes = {}
        for count, mixed in ((1000, False), (10000, True), (100000, True)):
            seed(app, count, mixed)
            print(f"Seeded {count:,} PIREPs, {count // 2 if mixed else 0:,} Otto sectors, "
                  f"{max(160, count // 10):,} waiting shipments", flush=True)
            sizes[count] = {"after": measure_snapshots(app, nmd)}
            if baseline:
                sizes[count]["before"] = measure_snapshots(app, baseline, baseline=True)
            for version, metrics in sizes[count].items():
                print(version, {period: v.get("cold") for period, v in metrics["periods"].items()}, flush=True)
        with closing(app.db()) as con:
            journal = con.execute("PRAGMA journal_mode").fetchone()[0]
        result = {"synthetic_sizes": sizes, "journal_mode": journal, "largest_db_mib": round(Path(app.DB_PATH).stat().st_size / MIB, 2),
                  "failover": measure_failover(app), "pilot_requests_100k": measure_pilot_traffic(app, staff)}
        encoded = json.dumps(result, indent=2) + "\n"
        if arguments.output:
            arguments.output.write_text(encoded)
        else:
            print(encoded, end="")


if __name__ == "__main__":
    main()
