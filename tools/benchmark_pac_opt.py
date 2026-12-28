"""Run isolated, deterministic PAC-OPT-01 HTTP, SQLite and recovery measurements."""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import hashlib
from importlib.metadata import version
import json
import math
import os
from pathlib import Path
import platform
import re
import resource
import shutil
import socket
import sqlite3
from statistics import median
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Barrier
import time
from types import SimpleNamespace
from unittest.mock import patch
from zipfile import ZIP_DEFLATED, ZipFile

from pac_db_inventory import DATABASES, inspect, readonly
from pac_opt_fixture import EPOCH, SCENARIOS, SEED, seed

ROOT = Path(__file__).resolve().parents[1]
DB_CONNECT = sqlite3.connect
PATHS = {
    "home": "/api/va/home", "bootstrap": "/api/bootstrap", "map": "/api/live",
    "pilot": "/api/pilot/dashboard", "acars": "/api/acars/app/hello",
    "network_7d": "/api/staff/network-dashboard?period=7",
    "network_90d": "/api/staff/network-dashboard?period=90",
    "personnel": "/api/staff/personnel/directory", "maintenance": "/api/staff/mx",
    "cargo_stock": "/api/staff/cargo-stock", "cargo_demand": "/api/staff/cargo-demand",
    "acmi": "/api/staff/acmi", "otto": "/api/staff/otto?tab=active",
    "otto_history": "/api/staff/otto?tab=history&period=all",
    "fin_ledger": "/api/staff/finance/ledger", "relief": "/api/staff/relief",
    "fleet": "/api/staff/fleet-types", "soc": "/api/staff/schedules/network-health",
    "campaigns": "/api/staff/cargo-campaigns", "ir": "/api/staff/finance/publications",
    "otto_options": "/api/staff/otto/options?network=legacy&source_id=PAC7001",

}


def distribution(samples):
    ordered = sorted(samples)
    if not ordered:
        return {"samples": 0}
    return {
        "samples": len(ordered), "median_ms": round(median(ordered), 3),
        "p95_ms": round(ordered[math.ceil(len(ordered)*.95)-1], 3),
        "p99_ms": round(ordered[math.ceil(len(ordered)*.99)-1], 3),
        "max_ms": round(ordered[-1], 3),
    }


def timed(call):
    started = time.perf_counter()
    result = call()
    return result, (time.perf_counter() - started)*1000


def logged_in(app, pilot="PAC0001"):
    client = app.app.test_client()
    with client.session_transaction() as session:
        session["pid"] = pilot
    return client


def fingerprint(items):
    return hashlib.sha256(json.dumps(items, sort_keys=True, default=str).encode()).hexdigest()


def measurements(call, repeats):
    result, cold = timed(call)
    samples = [timed(call)[1] for _ in range(repeats)]
    return result, {"first_ms": round(cold, 3), **distribution(samples)}


def sql_reads(call):
    counts = Counter()
    queries = {}

    def connect(*args, **kwargs):
        con = DB_CONNECT(*args, **kwargs)

        def trace(sql):
            keyword = sql.lstrip().split(None, 1)[0].upper()
            counts[keyword] += 1
            if keyword in {"SELECT", "WITH"}:
                # Group by statement shape, retaining one synthetic example per shape.
                pattern = re.sub(r"'(?:[^']|'')*'|\b\d+(?:\.\d+)?\b", "?", sql)
                queries.setdefault(pattern, sql)
        con.set_trace_callback(trace)
        return con

    with patch.object(sqlite3, "connect", connect):
        result = call()
    return result, counts, queries.values()


def recover(source, target):
    target.mkdir()
    backup_dir = target / "snapshots"
    backup_dir.mkdir()
    restored = target / "restored"
    restored.mkdir()

    def copy():
        for name in DATABASES:
            if (source / name).is_file():
                with closing(readonly(source / name)) as con, closing(DB_CONNECT(backup_dir / name)) as out:
                    con.backup(out)

    _, backup = timed(copy)
    archive = target / "sqlite-backup.zip"

    def compress():
        with ZipFile(archive, "w", ZIP_DEFLATED) as zip_file:
            for path in sorted(backup_dir.iterdir()):
                zip_file.write(path, path.name)

    _, compression = timed(compress)

    def extract():
        with ZipFile(archive) as zip_file:
            for name in DATABASES:
                if (backup_dir / name).is_file():
                    with zip_file.open(name) as src, (restored / name).open("xb") as dest:
                        shutil.copyfileobj(src, dest)

    _, extraction = timed(extract)

    def verify():
        evidence = {}
        for snapshot in sorted(backup_dir.iterdir()):
            path = restored / snapshot.name
            with snapshot.open("rb") as a, path.open("rb") as b:
                assert hashlib.file_digest(a, "sha256").digest() == hashlib.file_digest(b, "sha256").digest()
            with closing(readonly(path)) as con:
                integrity = [row[0] for row in con.execute("PRAGMA integrity_check")]
                foreign_key_violations = sum(1 for _ in con.execute("PRAGMA foreign_key_check"))
                assert integrity == ["ok"] and foreign_key_violations == 0, (integrity, foreign_key_violations)
                evidence[path.name] = {"integrity": integrity[0], "foreign_key_violations": foreign_key_violations,
                                       "hash_matches_snapshot": True}
        with closing(readonly(restored / "logbook.db")) as con:
            evidence["record_checks"] = dict(con.execute("""SELECT
                (SELECT COUNT(*) FROM pireps WHERE review_status='Accepted') AS accepted_pireps,
                (SELECT SUM(revenue-cost) FROM pireps WHERE review_status='Accepted') AS human_net,
                (SELECT COUNT(*) FROM otto_flights WHERE status='Completed') AS completed_otto,
                (SELECT SUM(revenue-cost) FROM otto_flights WHERE status='Completed') AS otto_net,
                (SELECT COUNT(*) FROM cargo_movements m LEFT JOIN cargo_shipments s ON s.id=m.shipment_id
                    WHERE s.id IS NULL) AS orphan_movements,
                (SELECT COUNT(*) FROM cargo_movements m LEFT JOIN pireps p ON p.id=m.pirep_id
                    WHERE m.pirep_id IS NOT NULL AND p.id IS NULL) AS orphan_movement_pireps
            """).fetchone())
            assert evidence["record_checks"]["orphan_movements"] == 0
            assert evidence["record_checks"]["orphan_movement_pireps"] == 0
        return evidence

    evidence, verification = timed(verify)
    return {"snapshot_bytes": sum(p.stat().st_size for p in backup_dir.iterdir()),
            "zip_bytes": archive.stat().st_size, "snapshot_ms": round(backup, 2),
            "compression_ms": round(compression, 2), "extraction_ms": round(extraction, 2),
            "verification_ms": round(verification, 2), "evidence": evidence}


def mixed(app, users, seconds, paths, now):
    """A fixed ramp followed by paced in-process requests. Each client has its own session."""
    import otto
    import schedules

    ready = Barrier(users + 2)
    io_before = proc_values("/proc/self/io")
    cpu_before = time.process_time()
    start = time.monotonic()
    deadline = start + seconds
    rss, writer_ms = [], []
    busy = 0

    def worker(index):
        client = logged_in(app)
        results = []
        ready.wait(timeout=15)
        next_at = time.monotonic() + index/users
        time.sleep(index/users)
        while not results or time.monotonic() < deadline:
            name, path = paths[(index + len(results)) % len(paths)]
            response, ms = timed(lambda: client.get(path))
            results.append((name, response.status_code, ms, len(response.data)))
            next_at += 1
            time.sleep(min(max(0, deadline-time.monotonic()), max(0, next_at-time.monotonic())))
        return results

    def run_workers():
        reconciliations = Counter()
        latencies = defaultdict(list)
        due_ages = []
        first_cycle = True
        next_at = time.monotonic()

        def worker_step(label, task):
            started = time.monotonic()
            try:
                return task()
            except sqlite3.OperationalError as exc:
                if (getattr(exc, "sqlite_errorcode", 0) & 255) not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                    raise
                reconciliations[label + "_busy"] += 1
                return None
            finally:
                latencies[label].append((time.monotonic()-started)*1000)

        ready.wait(timeout=15)
        while time.monotonic() < deadline:
            tick = time.monotonic()
            sim_clock = now + 900 if tick < start + seconds/2 else now + 900 + 86400
            def oldest_due():
                with closing(readonly(app.DB_PATH)) as con:
                    return con.execute("""SELECT MIN(next_at) FROM otto_flights
                        WHERE status IN ('Committed','Enroute','Settling') AND next_at<=?""",
                                       (sim_clock,)).fetchone()[0]
            oldest = worker_step("due_probe", oldest_due)
            due_ages.append(round(sim_clock-oldest, 1) if oldest else None)
            moved, failed = worker_step("otto", lambda: otto.advance(
                app.db, app.app.logger, clock=lambda: sim_clock)) or (0, 0)
            reconciliations.update(otto_transitions=moved, otto_retry_failures=failed)
            if first_cycle:
                reconciliations["timetable_pass"] = int(bool(worker_step("timetable", lambda:
                    schedules.maintain_timetable(app.db, logger=app.app.logger))))
                worker_step("booking_cleanup", app.maintain_dated_bookings)
                stock = worker_step("stock", lambda: app.stock_cargo_orders(background=True, force=True))
                reconciliations.update(cargo_created=(stock or {}).get("created", 0), cargo_errors=int(stock is None))
                worker_step("campaign", lambda: app.cargo_programs.maintain(
                    app.db, app.va.add_tx, app.app.logger, now=time.time()))
                first_cycle = False
            next_at += schedules.OTTO_INTERVAL_S
            time.sleep(min(max(0, deadline-time.monotonic()), max(0, next_at-time.monotonic())))
        with closing(readonly(app.DB_PATH)) as con:
            reconciliations["final_otto_active"] = con.execute("""SELECT COUNT(*) FROM otto_flights
                WHERE status IN ('Committed','Enroute','Settling')""").fetchone()[0]
        return {"events": reconciliations, "due_age_s_at_poll": due_ages,
                "durations": {key: distribution(values) for key, values in latencies.items()}}

    with ThreadPoolExecutor(users + 1) as pool:
        futures = [pool.submit(worker, index) for index in range(users)]
        workers = pool.submit(run_workers)
        ready.wait(timeout=15)
        while time.monotonic() < deadline:
            rss.append(proc_values("/proc/self/status").get("VmRSS"))
            tick = time.monotonic()
            with closing(DB_CONNECT(app.DB_PATH, timeout=.05)) as con:
                try:
                    con.execute("BEGIN IMMEDIATE")
                    con.rollback()
                except sqlite3.OperationalError as exc:
                    if (getattr(exc, "sqlite_errorcode", 0) & 255) not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                        raise
                    busy += 1
            writer_ms.append((time.monotonic() - tick)*1000)
            time.sleep(min(1, max(0, deadline - time.monotonic())))
        results = [sample for future in futures for sample in future.result()]
        worker_stats = workers.result()
    elapsed = time.monotonic()-start
    per_path = defaultdict(list)
    statuses = Counter()
    for name, status, ms, size in results:
        per_path[name].append(ms)
        statuses[str(status)] += 1
    io_after = proc_values("/proc/self/io")
    return {"wall_s": round(elapsed, 3), "cpu_s": round(time.process_time()-cpu_before, 3),
            "users": users, "statuses": statuses, "rss_kib": rss, "workers": worker_stats,
            "writer_probe": distribution(writer_ms) | {"busy": busy},
            "io_bytes": {key: io_after.get(key, 0)-io_before.get(key, 0) for key in ("read_bytes", "write_bytes")},
            "requests_per_s": round(len(results)/elapsed, 2),
            "paths": {name: distribution(samples) for name, samples in sorted(per_path.items())},
            "error_count": sum(count for code, count in statuses.items() if int(code) >= 400)}


def proc_values(path):
    try:
        contents = Path(path).read_text()
    except OSError:
        return {}
    result = {}
    for line in contents.splitlines():
        key, _, value = line.partition(":")
        parts = value.split()
        if parts and parts[0].isdigit():
            result[key] = int(parts[0])
    return result


def no_network(*args, **kwargs):
    raise OSError("External network disabled for PAC-OPT-01")


def run(args, directory):
    from datetime import datetime, timezone

    sys.path[:0] = [str(args.checkout), str(args.checkout / "tests")]
    for key in list(os.environ):
        if key.startswith("PAC_"):
            del os.environ[key]
    data = directory / "data"
    data.mkdir()
    shutil.copyfile(args.checkout / "data/runways.json", data / "runways.json")
    (data / "settings.json").write_text(json.dumps({"acmi_enabled": True}))
    os.environ.update(PAC_DATA_DIR=str(data), PAC_STAGING="1", PAC_SPEEDUP="1")
    socket.socket.connect = no_network
    socket.socket.connect_ex = no_network
    started = time.perf_counter()
    import app
    import network_dashboard
    import otto
    import otto_cargo
    from otto_fixtures import dispatch_body, policy, stock, submit

    startup = (time.perf_counter()-started)*1000
    client = app.app.test_client()
    assert client.post("/api/auth/setup", json={"password": "PAC isolated benchmark password 243"}).status_code == 200
    count, awbs, active, users = SCENARIOS[args.scenario]
    _, seed_ms = timed(lambda: seed(app, count, awbs))
    now = int(time.time())
    frames = stock(app, active, now=now)
    confirmation = policy(client, True, active)
    departure = datetime.fromtimestamp(now+900, timezone.utc).isoformat()
    for frame in frames:
        submit(client, confirmation, dispatch_body("PAC7001", frame, departure=departure))
    assert otto.advance(app.db, app.app.logger, clock=lambda: now+900) == (active, 0)

    def inventory():
        with closing(app.db()) as con:
            return otto_cargo.shipments(con, "KCVG", "KCLT", app.ROUTES.values(), EPOCH,
                                        otto_cargo.ROUTE_COMPATIBLE)

    scope = {"time": lambda: EPOCH, "monotonic": time.monotonic}
    with patch.object(network_dashboard, "time", SimpleNamespace(**scope)):
        metrics = {}
        for name, path in PATHS.items():
            call = lambda: client.get(path)
            result, samples = measurements(call, args.repeats)
            traced, sql, _ = sql_reads(call)
            metrics[name] = samples | {"status": result.status_code, "bytes": len(result.data),
                                       "warm_reads": sql["SELECT"] + sql["WITH"], "trace_status": traced.status_code}
        rows, cargo_samples = measurements(inventory, args.repeats)
        _, sql, queries = sql_reads(inventory)
        cargo_samples.update(rows=len(rows), reads=sql["SELECT"]+sql["WITH"],
                             digest=fingerprint([(row["id"], row["awb"], row["customer_deadline"], row["routing"])
                                                 for row in rows]))
        with closing(readonly(app.DB_PATH)) as con:
            cargo_samples["plans"] = [[row[3] for row in con.execute("EXPLAIN QUERY PLAN " + query)] for query in queries]
        workload = mixed(app, users, args.seconds, [(name, PATHS[name]) for name in
                        ("home", "map", "pilot", "acars", "network_7d", "personnel", "maintenance", "acmi")], now)
    return {
        "revision": subprocess.check_output(["git", "-C", str(args.checkout), "rev-parse", "HEAD"], text=True).strip(),
        "working_tree_tracked_changes": bool(subprocess.check_output(
            ["git", "-C", str(args.checkout), "status", "--porcelain", "--untracked-files=no"], text=True).strip()),
        "scenario": args.scenario, "seed": SEED, "reporting_epoch": EPOCH, "seed_ms": round(seed_ms, 2),
        "environment": {"python": platform.python_version(), "sqlite": sqlite3.sqlite_version,
                        "flask": version("flask"), "cpu_affinity": sorted(os.sched_getaffinity(0)),
                        "linux": platform.release()},
        "cold_import_ms": round(startup, 2), "http": metrics, "otto_inventory": cargo_samples,
        "mixed": workload, "peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        "databases": {name: inspect(data / name) for name in DATABASES if (data / name).is_file()},
        "backup": recover(data, directory / "recovery"),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenario", choices=SCENARIOS)
    parser.add_argument("output", type=Path)
    parser.add_argument("--checkout", type=Path, default=ROOT)
    parser.add_argument("--seconds", type=float, default=15)
    parser.add_argument("--repeats", type=int, default=9)
    args = parser.parse_args()
    args.checkout = args.checkout.resolve()
    if args.seconds < 0 or args.repeats < 1:
        parser.error("seconds must be non-negative and repeats must be positive")
    with TemporaryDirectory(prefix="pac-opt-01-") as work:
        results = run(args, Path(work))
    args.output.write_text(json.dumps(results, indent=2, sort_keys=True)+"\n")


if __name__ == "__main__":
    main()
