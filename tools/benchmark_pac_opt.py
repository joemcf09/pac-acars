"""Run isolated, deterministic PAC-OPT-01 HTTP, SQLite and recovery measurements."""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import hashlib
from importlib.metadata import version
from inspect import signature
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
from threading import Barrier, BoundedSemaphore, Event, local
import time
from types import SimpleNamespace
from unittest.mock import patch
from zipfile import ZIP_DEFLATED, ZipFile

from flask import got_request_exception

from pac_db_inventory import DATABASES, inspect, readonly
from pac_opt_fixture import EPOCH, SCENARIOS, SEED, seed
from pac_sqlite_trace import Recorder, actor

ROOT = Path(__file__).resolve().parents[1]
DB_CONNECT = sqlite3.connect
PASSWORD = "PAC isolated benchmark password 243"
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
    "fin_overview": "/api/staff/finance/overview?period=quarter&compare=none",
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


def inventory_during_settlement(app, otto, inventory, arrival, flights):
    """Overlap the first station SQL statement with a bounded Otto completion poll."""
    reading = Event()
    reads = Counter()
    times = {}

    def trace(sql):
        keyword = sql.lstrip().split(None, 1)[0].upper()
        reads[keyword] += 1
        reading.set()

    def settle():
        if not reading.wait(timeout=10):
            raise TimeoutError("Inventory never issued its first database read")
        times["settlement_start"] = time.monotonic()
        result = otto.advance(app.db, app.app.logger, clock=lambda: arrival, limit=2*flights)
        times["settlement_end"] = time.monotonic()
        return result

    with ThreadPoolExecutor(1) as pool:
        worker = pool.submit(settle)
        times["inventory_start"] = time.monotonic()
        cpu = time.thread_time()
        rows = inventory(trace=trace)
        cpu_ms = (time.thread_time()-cpu)*1000
        times["inventory_end"] = time.monotonic()
        moved, failed = worker.result()
    overlap = min(times["inventory_end"], times["settlement_end"]) - max(
        times["inventory_start"], times["settlement_start"])
    return {"rows": len(rows), "reads": reads["SELECT"]+reads["WITH"],
            "elapsed_ms": round((times["inventory_end"]-times["inventory_start"])*1000, 3),
            "cpu_ms": round(cpu_ms, 3), "rss_kib": proc_values("/proc/self/status").get("VmRSS"),
            "overlap_ms": round(max(0, overlap)*1000, 3),
            "settlement_ms": round((times["settlement_end"]-times["settlement_start"])*1000, 3),
            "transitions": moved, "failures": failed,
            "digest": inventory_fingerprint(rows), "quantities": quantities_fingerprint(rows)}


def logged_in(app, pilot="PAC0001"):
    client = app.app.test_client()
    with client.session_transaction() as session:
        session["pid"] = pilot
    return client


def fingerprint(items):
    return hashlib.sha256(json.dumps(items, sort_keys=True, default=str).encode()).hexdigest()


def inventory_fingerprint(rows):
    return fingerprint([(row["id"], row["awb"], row["customer_deadline"], row["routing"]) for row in rows])


def quantities_fingerprint(rows):
    return fingerprint([(row["id"], row["gross_weight_lbs"], row["pieces"]) for row in rows])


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


def mixed(app, users, seconds, paths, now, *, operations=None, trace=None, fault_busy_seconds=0, recovery_polls=0):
    """A fixed ramp followed by paced in-process requests. Each client has its own session."""
    import otto
    import schedules

    endurance = operations is not None
    ready = Barrier(users + 2 + int(endurance))
    io_before = proc_values("/proc/self/io")
    cpu_before = time.process_time()
    start = time.monotonic()
    deadline = start + seconds
    rss, writer_ms, wal_bytes = [], [], []
    request_state = local()
    busy = 0
    faults = []
    commits = defaultdict(list)

    def committed(flight_id, from_status, model_due, failed, began, finished):
        commits[flight_id].append({"phase": from_status, "model_due": model_due, "retry_recorded": failed,
                                   "completed_at_s": round(finished-start, 3),
                                   "transaction_ms": round((finished-began)*1000, 3)})

    observer = {"on_commit": committed} if "on_commit" in signature(otto.advance).parameters else {}

    def worker(index):
        client = logged_in(app)
        results = []
        ready.wait(timeout=15)
        next_at = time.monotonic() + index/users
        time.sleep(index/users)
        while not results or time.monotonic() < deadline:
            name, path = paths[(index + len(results)) % len(paths)]
            request_state.failure = None
            with actor(name):
                started = time.monotonic()
                response, ms = timed(lambda: client.get(path))
                if trace:
                    trace.mark("http", started, status=response.status_code)
            failure = request_state.failure
            if not failure and response.status_code >= 400:
                payload = response.get_json(silent=True) or {}
                error = payload.get("error", "")
                if (payload.get("state") == "database_busy" or payload.get("code") == "database_busy"
                        or "OperationalError: database is locked" in error):
                    failure = "sqlite_busy"
                elif name.startswith("network_") and response.status_code == 503:
                    failure = "dashboard_" + (payload.get("state") or "access_unavailable")
                elif name in ("fin_ledger", "fin_overview") and response.status_code == 429:
                    failure = "finance_slot" if payload.get("code") == "report_running" or error.startswith("Finance is busy") else "finance_rate"
                elif name in ("fin_ledger", "fin_overview") and response.status_code == 503:
                    failure = "finance_read_unavailable"
                elif name == "soc" and response.status_code == 409 and error == "The timetable is busy. Retry this operation.":
                    failure = "soc_read_busy"
                elif response.status_code == 429:
                    failure = "rate_limited"
                else:
                    failure = "http_" + str(response.status_code)
            quality = None
            if name.startswith("network_") and response.status_code == 200:
                payload = response.get_json(silent=True) or {}
                quality = "incomplete" if not payload.get("history") or payload.get("unavailable") else \
                    "stale" if payload.get("stale") else "complete"
            results.append((name, response.status_code, ms, len(response.data), failure, quality))
            next_at += 1
            time.sleep(min(max(0, deadline-time.monotonic()), max(0, next_at-time.monotonic())))
        return results

    def step(label, task, reconciliations, latencies):
        started = time.monotonic()
        try:
            with actor(label):
                return task()
        except sqlite3.OperationalError as exc:
            if (getattr(exc, "sqlite_errorcode", 0) & 255) not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                raise
            reconciliations[label + "_busy"] += 1
            return None
        finally:
            latencies[label].append((time.monotonic()-started)*1000)

    def maintenance_cycle():
        reconciliations, latencies = Counter(), defaultdict(list)

        def run(label, call):
            return step(label, call, reconciliations, latencies)

        reconciliations["timetable_pass"] = int(bool(run("timetable", lambda:
            schedules.maintain_timetable(app.db, logger=app.app.logger))))
        run("booking_cleanup", app.maintain_dated_bookings)
        force = not endurance or operations["force_stock"]
        stock = run("stock", lambda: app.stock_cargo_orders(background=True, force=force))
        reconciliations.update(cargo_created=(stock or {}).get("created", 0), cargo_errors=int(stock is None))
        run("campaign", lambda: app.cargo_programs.maintain(
            app.db, app.va.add_tx, app.app.logger, now=time.time()))
        return reconciliations, latencies

    def periodic_progression(*, colocated):
        reconciliations, latencies = Counter(), defaultdict(list)
        due_ages, scheduled_polls, polls = [], [], []
        next_maintenance = start
        next_at = time.monotonic()
        arrival = operations["arrival"] if endurance else now + 900 + 86400

        def record(label, task):
            return step(label, task, reconciliations, latencies)

        def oldest_due(sim_clock):
            with closing(readonly(app.DB_PATH)) as con:
                return con.execute("""SELECT MIN(next_at) FROM otto_flights
                    WHERE status IN ('Committed','Enroute','Settling') AND next_at<=?""",
                                   (sim_clock,)).fetchone()[0]

        while time.monotonic() < deadline:
            tick = time.monotonic()
            scheduled_polls.append(round((tick-next_at)*1000))
            sim_clock = now + 900 if tick < start + seconds/2 else arrival
            if hasattr(schedules, "otto_watcher"):
                metrics = {}
                moved, failed = record("otto", lambda: otto.advance(
                    app.db, app.app.logger, clock=lambda: sim_clock, metrics=metrics, **observer)) or (0, 0)
                due_ages.append(metrics.get("oldest_due_seconds"))
                if metrics.get("interruption"):
                    reconciliations["otto_" + metrics["interruption"]] += 1
                if metrics.get("busy_phase"):
                    reconciliations["otto_busy_" + metrics["busy_phase"]] += 1
                if metrics:
                    latencies["otto_writer_wait"].append(metrics["writer_wait_ms"])
                    latencies["otto_max_transition"].append(metrics["max_transition_ms"])
            else:
                oldest = record("due_probe", lambda: oldest_due(sim_clock))
                due_ages.append(round(sim_clock-oldest, 1) if oldest else None)
                moved, failed = record("otto", lambda: otto.advance(
                    app.db, app.app.logger, clock=lambda: sim_clock)) or (0, 0)
            reconciliations.update(otto_transitions=moved, otto_retry_failures=failed)
            polls.append({"at_s": round(tick-start, 3), "model_time": sim_clock, "committed": moved,
                          "failures": failed, "elapsed_ms": round(latencies["otto"][-1], 3)})
            if colocated and tick >= next_maintenance:
                events, durations = maintenance_cycle()
                reconciliations.update(events)
                for key, values in durations.items():
                    latencies[key].extend(values)
                next_maintenance = tick + 60 if endurance else float("inf")
            next_at = tick + schedules.OTTO_INTERVAL_S if endurance and not colocated else next_at+schedules.OTTO_INTERVAL_S
            time.sleep(min(max(0, deadline-time.monotonic()), max(0, next_at-time.monotonic())))
        return reconciliations, latencies, due_ages, scheduled_polls, polls

    def run_workers():
        ready.wait(timeout=15)
        # Replay the original shared scheduler in the direct comparison. In the
        # endurance run mirror each revision's production placement of the Otto poll.
        split = endurance and hasattr(schedules, "otto_watcher")
        if split:
            with ThreadPoolExecutor(1) as background:
                progression = background.submit(periodic_progression, colocated=False)
                maintenance = []
                while time.monotonic() < deadline:
                    tick = time.monotonic()
                    maintenance.append(maintenance_cycle())
                    time.sleep(max(0, min(tick+60, deadline)-time.monotonic()))
                reconciliations, latencies, due_ages, scheduled_polls, polls = progression.result()
            for events, durations in maintenance:
                reconciliations.update(events)
                for key, values in durations.items():
                    latencies[key].extend(values)
        else:
            reconciliations, latencies, due_ages, scheduled_polls, polls = periodic_progression(colocated=True)
        return {"events": reconciliations, "due_age_s_at_poll": due_ages, "poll_delay_ms": distribution(scheduled_polls),
                "polls": polls,
                "durations": {key: distribution(values) for key, values in latencies.items()}}

    def exercise_operations():
        from pac_opt_operations import file_human, partner_sync

        ready.wait(timeout=15)
        actions = []
        owner = logged_in(app)
        for index, (client, frame, native) in enumerate(operations["human"]):
            tick = start + 10 + index*60
            if tick >= deadline:
                break
            time.sleep(max(0, tick-time.monotonic()))
            if time.monotonic() >= deadline:
                break
            record = {"cycle": index+1}
            try:
                with actor("human_flight"):
                    record["human"] = file_human(app, client, owner, frame, native=native)
            except (ValueError, AssertionError, sqlite3.Error) as exc:
                record["human_error"] = str(exc) if isinstance(exc, ValueError) else type(exc).__name__
            try:
                with actor("interline"):
                    record["interline"] = partner_sync(index+1)
            except sqlite3.OperationalError as exc:
                if (getattr(exc, "sqlite_errorcode", 0) & 255) not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                    raise
                record["interline"] = {"ok": False, "reason": "database contention"}
            actions.append(record)
        return actions

    def request_error(sender, exception, **extra):
        code = (getattr(exception, "sqlite_errorcode", 0) or 0) & 255
        if code in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            request_state.failure = "sqlite_busy"
        else:
            request_state.failure = type(exception).__name__

    def inject_writer():
        """Hold a real cross-process writer across the intended eligibility boundary."""
        time.sleep(max(0, start + seconds/2 - 2 - time.monotonic()))
        command = """import sqlite3, sys, time
from contextlib import closing
with closing(sqlite3.connect(sys.argv[1], timeout=.25)) as con:
    deadline = time.monotonic() + 20
    while True:
        try:
            con.execute('BEGIN IMMEDIATE')
        except sqlite3.OperationalError as exc:
            if (exc.sqlite_errorcode & 255) != sqlite3.SQLITE_BUSY or time.monotonic() >= deadline:
                print('unavailable', flush=True)
                break
            time.sleep(.05)
        else:
            print('held', flush=True)
            time.sleep(float(sys.argv[2]))
            con.rollback()
            break
"""
        with subprocess.Popen([sys.executable, "-c", command, str(app.DB_PATH), str(fault_busy_seconds)],
                              stdout=subprocess.PIPE, text=True) as child:
            if child.stdout.readline().strip() != "held":
                faults.append({"acquired": False, "finished_at_s": round(time.monotonic()-start, 3)})
                return
            held_at = time.monotonic()-start
            if child.wait(timeout=fault_busy_seconds+10):
                raise RuntimeError("The synthetic competing process failed")
        faults.append({"acquired": True, "held_at_s": round(held_at, 3),
                       "released_at_s": round(time.monotonic()-start, 3)})

    body_observations = defaultdict(list)
    original_transition = otto.transition

    def observed_transition(con, row, now):
        tick = time.monotonic()
        item = {"at_s": round(tick-start, 3), "model_due": row["next_at"], "phase": row["status"]}
        try:
            result = original_transition(con, row, now)
            item["body_returned"] = True
            return result
        finally:
            item["body_ms"] = round((time.monotonic()-tick)*1000, 3)
            body_observations[row["id"]].append(item)

    with got_request_exception.connected_to(request_error, app.app), patch.object(otto, "transition", observed_transition), \
            ThreadPoolExecutor(users + 1 + int(endurance) + int(bool(fault_busy_seconds))) as pool:
        futures = [pool.submit(worker, index) for index in range(users)]
        workers = pool.submit(run_workers)
        activity = pool.submit(exercise_operations) if endurance else None
        fault = pool.submit(inject_writer) if fault_busy_seconds else None
        ready.wait(timeout=15)
        while time.monotonic() < deadline:
            rss.append(proc_values("/proc/self/status").get("VmRSS"))
            try:
                wal_bytes.append(Path(str(app.DB_PATH) + "-wal").stat().st_size)
            except FileNotFoundError:
                wal_bytes.append(0)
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
        actions = activity.result() if activity else []
        if fault:
            fault.result()
    elapsed = time.monotonic()-start
    cpu_s = time.process_time()-cpu_before
    # Only the harness progression task advances Otto. After it stops, drain in-flight
    # HTTP and maintenance work before reading final states to avoid losing the run
    # to a benchmark inspection competing with a still-pending write.
    cutoff = operations["arrival"] if endurance else now + 900 + 86400
    with closing(readonly(app.DB_PATH)) as con:
        remaining = con.execute("""SELECT status,next_at,attempts,issue FROM otto_flights
            WHERE status IN ('Committed','Enroute','Settling')""").fetchall()
    worker_stats["events"]["final_otto_active"] = len(remaining)
    worker_stats["remaining"] = dict(Counter(row["status"] for row in remaining))
    worker_stats["remaining_due"] = sum(row["next_at"] is not None and row["next_at"] <= cutoff for row in remaining)
    worker_stats["remaining_with_issue"] = sum(bool(row["issue"]) for row in remaining)
    per_path = defaultdict(list)
    statuses = Counter()
    failure_by_path = defaultdict(Counter)
    dashboard_quality = defaultdict(Counter)
    for name, status, ms, size, failure, quality in results:
        per_path[name].append(ms)
        statuses[str(status)] += 1
        if failure:
            failure_by_path[name][failure] += 1
        if quality:
            dashboard_quality[name][quality] += 1
    io_after = proc_values("/proc/self/io")
    flights = []
    if endurance:
        with closing(readonly(app.DB_PATH)) as con:
            for flight_id in operations["flight_ids"]:
                row = con.execute("""SELECT id,status,in_at,arrived_at,completed_at,next_at,attempts,revenue,cost,detail
                    FROM otto_flights WHERE id=?""", (flight_id,)).fetchone()
                final = dict(row)
                booking = json.loads(final.pop("detail")).get("booking", {})
                final["audit"] = dict(con.execute("SELECT event,COUNT(*) FROM otto_audit WHERE flight_id=? GROUP BY event",
                                                  (flight_id,)).fetchall())
                final["maintenance_movements"] = con.execute(
                    "SELECT COUNT(*) FROM mx_movements WHERE source='system' AND flight_id=?", (flight_id,)).fetchone()[0]
                final["cargo_arrivals"] = con.execute(
                    "SELECT COUNT(*) FROM cargo_movements WHERE event_type='FLIGHT_ARRIVAL' AND event_key LIKE ?",
                    ("OTTO:" + flight_id + "%",)).fetchone()[0]
                final["frozen_booking_present"] = bool(booking)
                final["transition_observations"] = body_observations[flight_id]
                final["commits"] = commits[flight_id]
                flights.append(final)
    after_load = []
    pending = worker_stats["remaining_due"]
    for _ in range(recovery_polls):
        if not pending:
            break
        tick = time.monotonic()
        with actor("otto_after_load"):
            moved, failed = otto.advance(app.db, app.app.logger, clock=lambda: cutoff)
        with closing(readonly(app.DB_PATH)) as con:
            pending = con.execute("""SELECT COUNT(*) FROM otto_flights
                WHERE status IN ('Committed','Enroute','Settling') AND next_at<=?""", (cutoff,)).fetchone()[0]
        after_load.append({"started_after_drain_s": round(tick-start-elapsed, 3), "committed": moved,
                           "retry_failures": failed, "due_remaining": pending})
        if pending:
            time.sleep(max(0, tick + schedules.OTTO_INTERVAL_S - time.monotonic()))
    return {"wall_s": round(elapsed, 3), "cpu_s": round(cpu_s, 3),
            "users": users, "statuses": statuses, "rss_kib": rss, "workers": worker_stats,
            "wal_peak_bytes": max(wal_bytes, default=0), "flights": flights,
            "competing_writer": faults, "recovery_after_load": after_load,
            "writer_probe": distribution(writer_ms) | {"busy": busy},
            "io_bytes": {key: io_after.get(key, 0)-io_before.get(key, 0) for key in ("read_bytes", "write_bytes")},
            "requests_per_s": round(len(results)/elapsed, 2),
            "latency": distribution([sample[2] for sample in results]),
            "paths": {name: distribution(samples) for name, samples in sorted(per_path.items())},
            "failures": dict(failure_by_path), "dashboard_quality": dict(dashboard_quality),
            "operational_actions": actions,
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


def dashboard_recovery(app, path):
    client = logged_in(app)
    attempts = []
    for _ in range(3):
        response, ms = timed(lambda: client.get(path + "&refresh=1"))
        payload = response.get_json(silent=True) or {}
        fresh = response.status_code == 200 and bool(payload.get("history")) and not (
            payload.get("stale") or payload.get("unavailable"))
        attempts.append({"status": response.status_code, "elapsed_ms": ms, "fresh": fresh,
                         "state": payload.get("state"), "unavailable": payload.get("unavailable")})
        if fresh:
            break
        time.sleep(min(3, int(payload.get("retry_after") or 1)))
    return attempts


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
    assert client.post("/api/auth/setup", json={"password": PASSWORD}).status_code == 200
    if args.wal:
        subprocess.run([sys.executable, str(ROOT / "deploy/recovery.py"), "journal", str(app.DB_PATH), "wal",
                        "--writers-stopped"], check=True, capture_output=True, text=True)
    count, awbs, active, users = SCENARIOS[args.scenario]
    _, seed_ms = timed(lambda: seed(app, count, awbs))
    now = int(time.time())
    frames = stock(app, active, now=now)
    confirmation = policy(client, True, active)
    departure = datetime.fromtimestamp(now+900, timezone.utc).isoformat()
    flight_ids = [submit(client, confirmation, dispatch_body("PAC7001", frame, departure=departure))[0] for frame in frames]
    assert otto.advance(app.db, app.app.logger, clock=lambda: now+900) == (active, 0)
    operations = None
    if args.endurance:
        import auth
        from pac_opt_operations import check, prepare_commercial

        check(client.post("/api/settings", json={"enforce_ranks": False, "enforce_pilot_location": False,
              "require_type_ratings": False, "require_release_signature": False}))
        prepare_commercial(app, client, now)
        frames = stock(app, 3, now=now, origin="KCVG", destination="KCLT", aircraft="B738F")
        human = []
        for index, frame in enumerate(frames):
            pilot_id = "PAC" + str(1000+index)
            auth._set_password(pilot_id, PASSWORD)
            pilot = app.app.test_client()
            credentials = {"pilot_id": pilot_id, "password": PASSWORD}
            check(pilot.post("/api/auth/login", json=credentials))
            native = None
            if args.bearer_start:
                desktop = app.app.test_client(use_cookies=False)
                token = check(desktop.post("/api/auth/token", json=credentials))["token"]
                native = desktop, {"Authorization": "Bearer " + token}
            human.append((pilot, frame, native))
        with closing(app.db()) as con:
            arrival = con.execute("SELECT MAX(in_at) FROM otto_flights WHERE status='Enroute'").fetchone()[0]
        operations = {"human": human, "arrival": arrival+120, "force_stock": args.force_stock, "flight_ids": flight_ids}

    if args.server_slots:
        original_wsgi = app.app.wsgi_app
        slots = BoundedSemaphore(args.server_slots)

        def admitted(environ, start_response):
            with slots:
                return original_wsgi(environ, start_response)
        app.app.wsgi_app = admitted

    def inventory(trace=None):
        with closing(app.db()) as con:
            if trace:
                con.set_trace_callback(trace)
            return otto_cargo.shipments(con, "KCVG", "KCLT", app.ROUTES.values(), EPOCH,
                                        otto_cargo.ROUTE_COMPATIBLE)

    if args.settlement_inventory:
        with closing(app.db()) as con:
            arrival = con.execute("SELECT MAX(in_at) FROM otto_flights WHERE status='Enroute'").fetchone()[0]
        return {"scenario": args.scenario, "checkout": str(args.checkout),
                "concurrent_inventory": inventory_during_settlement(app, otto, inventory, arrival+120, active)}

    scope = {"time": lambda: EPOCH, "monotonic": time.monotonic}
    import finance_api

    class FinanceClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls.fromtimestamp(EPOCH, tz)

    with patch.object(network_dashboard, "time", SimpleNamespace(**scope)), \
            patch.object(finance_api, "datetime", FinanceClock if args.finance_overview else datetime):
        metrics = {}
        paths = PATHS if not args.focus else {
            key: PATHS[key] for key in ("home", "network_7d", "network_90d", "personnel", "cargo_stock")}
        if args.workload_only:
            paths = {}
        for name, path in paths.items():
            call = lambda: client.get(path)
            result, samples = measurements(call, args.repeats)
            traced, sql, _ = sql_reads(call)
            metrics[name] = samples | {"status": result.status_code, "bytes": len(result.data),
                                       "warm_reads": sql["SELECT"] + sql["WITH"], "trace_status": traced.status_code}
        cargo_samples = {}
        if not args.workload_only:
            first_rss = proc_values("/proc/self/status").get("VmRSS")
            cpu_at = time.thread_time()
            rows, cargo_samples = measurements(inventory, args.repeats)
            cargo_samples["lookup_cpu_mean_ms"] = round((time.thread_time()-cpu_at)*1000/(args.repeats+1), 3)
            cargo_samples["lookup_rss_before_kib"] = first_rss
            cargo_samples["lookup_rss_after_kib"] = proc_values("/proc/self/status").get("VmRSS")
            _, sql, queries = sql_reads(inventory)
            cargo_samples.update(rows=len(rows), reads=sql["SELECT"]+sql["WITH"],
                                 digest=inventory_fingerprint(rows), quantities=quantities_fingerprint(rows))
            if args.serialize:
                with closing(app.db()) as con:
                    def encode_inventory():
                        options = otto_cargo.cargo_rows(con, rows, "KCVG", "KCLT")
                        return json.dumps(options, separators=(",", ":"), sort_keys=True).encode()
                    cpu_at = time.process_time()
                    encoded, elapsed = timed(encode_inventory)
                    cargo_samples["response"] = {"bytes": len(encoded), "ms": round(elapsed, 3),
                                                 "cpu_ms": round((time.process_time()-cpu_at)*1000, 3),
                                                 "digest": hashlib.sha256(encoded).hexdigest()}
            del rows
            with closing(readonly(app.DB_PATH)) as con:
                cargo_samples["plans"] = [[row[3] for row in con.execute("EXPLAIN QUERY PLAN " + query)] for query in queries]
        dashboard = "network_90d" if args.long_dashboard_window else "network_7d"
        mix = ("home", "map", "pilot", "acars", dashboard, "personnel", "maintenance", "acmi")
        if args.endurance:
            mix += ("fin_ledger", "soc", "otto_history", "cargo_stock", "campaigns")
        if args.finance_overview:
            mix = ("fin_overview", *mix)
        before_bytes = app.DB_PATH.stat().st_size
        trace = Recorder() if args.trace else None
        if trace:
            with patch.object(sqlite3, "connect", trace.connect):
                workload = mixed(app, users, args.seconds, [(name, PATHS[name]) for name in mix], now,
                                 operations=operations, trace=trace, fault_busy_seconds=args.fault_busy_seconds,
                                 recovery_polls=args.recovery_polls)
            args.trace.write_text(json.dumps(trace.result(), indent=2, sort_keys=True)+"\n")
        else:
            workload = mixed(app, users, args.seconds, [(name, PATHS[name]) for name in mix], now,
                             operations=operations, fault_busy_seconds=args.fault_busy_seconds,
                             recovery_polls=args.recovery_polls)
        workload["logbook_before_bytes"] = before_bytes
        workload["logbook_after_bytes"] = app.DB_PATH.stat().st_size
        workload["server_slots"] = args.server_slots or None
        if args.dashboard_recovery:
            workload["dashboard_recovery"] = dashboard_recovery(app, PATHS[dashboard])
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
        "backup": None if args.skip_recovery else recover(data, directory / "recovery"),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenario", choices=SCENARIOS)
    parser.add_argument("output", type=Path)
    parser.add_argument("--checkout", type=Path, default=ROOT)
    parser.add_argument("--seconds", type=float, default=15)
    parser.add_argument("--repeats", type=int, default=9)
    parser.add_argument("--focus", action="store_true", help="Measure only the targeted HTTP read paths")
    parser.add_argument("--serialize", action="store_true", help="Measure full inventory JSON projection as a separate step")
    parser.add_argument("--endurance", action="store_true", help="Include recurring maintenance and more operational reads")
    parser.add_argument("--force-stock", action="store_true", help="Force each accelerated endurance stock pass to generate orders")
    parser.add_argument("--bearer-start", action="store_true", help="Start and complete human flights through a separate synthetic ACARS token")
    parser.add_argument("--long-dashboard-window", action="store_true", help="Use 90 instead of 7 days for each mixed-workload dashboard request")
    parser.add_argument("--dashboard-recovery", action="store_true", help="Check whether the report becomes fresh after the request queue drains")
    parser.add_argument("--wal", action="store_true", help="Enable WAL only on the fresh benchmark logbook")
    parser.add_argument("--finance-overview", action="store_true", help="Include current-quarter Finance with no comparison at the fixture cutoff")
    parser.add_argument("--workload-only", action="store_true", help="Run the mixed workload without separate quiet probes")
    parser.add_argument("--server-slots", type=int, default=0, help="Model this many Waitress handler slots including request queue time")
    parser.add_argument("--trace", type=Path, help="Write an opt-in SQLite contention timeline for the isolated fixture")
    parser.add_argument("--fault-busy-seconds", type=float, default=0, help="Hold a second process's writer around modeled arrival")
    parser.add_argument("--recovery-polls", type=int, default=0, help="Observe bounded Otto recovery after request drain")
    parser.add_argument("--settlement-inventory", action="store_true", help="Run one station read alongside eligible Otto settlement")
    parser.add_argument("--skip-recovery", action="store_true", help="Skip the separate offline recovery timing")
    args = parser.parse_args()
    args.checkout = args.checkout.resolve()
    if args.seconds < 0 or args.repeats < 1 or args.server_slots < 0 or args.fault_busy_seconds < 0 or args.recovery_polls < 0:
        parser.error("seconds, server slots, recovery polls and fault length must be non-negative and repeats must be positive")
    with TemporaryDirectory(prefix="pac-opt-01-") as work:
        results = run(args, Path(work))
    args.output.write_text(json.dumps(results, indent=2, sort_keys=True)+"\n")


if __name__ == "__main__":
    main()
