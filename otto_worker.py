"""Isolated Otto release planning and commitment using PAC's SQLite and domain services."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager, redirect_stdout
import json
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import sys
import threading
import time
from uuid import uuid4

import cargo_worker
import group
import maintenance_lock
import otto_queue as queue

HEALTH_FILE = "otto-worker-health.json"
BUSY_MS = 150
READBACK_SECONDS = .10
COMMIT_SECONDS = 2
STALE_SECONDS = 10


class StalePlan(Exception):
    pass


class Paused(Exception):
    pass


class ObservedReads:
    """Remember the SQL results used by read-only planning so a concurrent unrelated write is safe."""

    def __init__(self, con):
        self.con = con
        self.reads = []

    def execute(self, sql, args=()):
        cursor = self.con.execute(sql, args)
        reads = []
        self.reads.append((sql, dict(args) if isinstance(args, dict) else tuple(args), reads))

        class Cursor:
            def fetchone(self):
                row = cursor.fetchone()
                reads.append(("one", row))
                return row

            def fetchall(self):
                rows = cursor.fetchall()
                reads.append(("all", rows))
                return rows

            def __iter__(self):
                while (row := self.fetchone()) is not None:
                    yield row

        return Cursor()

    def current(self, deadline):
        for sql, args, reads in self.reads:
            if time.monotonic() >= deadline:
                return False
            cursor = self.con.execute(sql, args)
            for method, result in reads:
                seen = cursor.fetchone() if method == "one" else cursor.fetchall()
                if seen != result:
                    return False
        return True


@contextmanager
def budget(con, seconds):
    deadline = time.monotonic() + seconds
    con.set_progress_handler(lambda: int(time.monotonic() >= deadline), 1000)
    try:
        yield deadline
        if time.monotonic() >= deadline:
            raise StalePlan("The bounded SQLite validation budget was used.")
    except sqlite3.OperationalError as error:
        if getattr(error, "sqlite_errorcode", None) == sqlite3.SQLITE_INTERRUPT:
            raise StalePlan("The bounded SQLite validation budget was used.") from error
        raise
    finally:
        con.set_progress_handler(None, 0)


def health(context):
    try:
        return cargo_worker.read_health(context["DATA"], context["database_identity"](context["DB_PATH"]),
                                        filename=HEALTH_FILE)
    except OSError:
        return {}


def publish(runtime):
    cargo_worker.save_health(runtime, dict(pid=os.getpid(), heartbeat=time.time(),
                             database=runtime.database_identity(runtime.DB_PATH)), filename=HEALTH_FILE)


def recover(con, now):
    """An exclusive process lock is held. A dead owner can no longer resume a transaction."""
    with con:
        con.execute("BEGIN IMMEDIATE")
        rows = con.execute("""SELECT id FROM otto_dispatch_queue
            WHERE state IN ('planning','ready','committing')""").fetchall()
        con.execute("""UPDATE otto_dispatch_queue SET state='retry',owner=NULL,available_at=?,updated_at=?,
            issue='Worker interrupted. The release will be checked again.'
            WHERE state IN ('planning','ready','committing')""", (now, now))
        for row in rows:
            queue.event(con, row["id"], None, "recovered", now)


def claim(con, now):
    # The idle side does not acquire the SQLite writer.
    if not con.execute("""SELECT 1 FROM otto_dispatch_queue WHERE state IN ('queued','retry')
                          AND available_at<=? LIMIT 1""", (now,)).fetchone():
        return None
    with con:
        con.execute("BEGIN IMMEDIATE")
        if not con.execute("SELECT enabled FROM otto_policy WHERE id=1").fetchone()[0]:
            return None
        row = con.execute("""SELECT * FROM otto_dispatch_queue WHERE state IN ('queued','retry')
            AND available_at<=? ORDER BY available_at,enqueued_at,id LIMIT 1""", (now,)).fetchone()
        if row is None:
            return None
        token = uuid4().hex
        con.execute("""UPDATE otto_dispatch_queue SET state='planning', owner=?, updated_at=?,
            first_planned_at=COALESCE(first_planned_at,?) WHERE id=?""", (token, now, now, row["id"]))
        return dict(row, owner=token)


def move(con, row, state, now, *, planning_ms=0):
    with con:
        return con.execute("""UPDATE otto_dispatch_queue SET state=?,updated_at=?,planning_ms=planning_ms+?
            WHERE id=? AND owner=?""", (state, now, planning_ms, row["id"], row["owner"])).rowcount


def job_for(con, packet):
    row = con.execute("""SELECT * FROM otto_rotation_dispatch
        WHERE instance=? AND sector=? AND status='ground'""", (packet["rotation"], packet["sector"])).fetchone()
    if not row:
        raise ValueError("The rotation has already advanced or requires Staff recovery.")
    return row


def prepare(con, row, body, context, now):
    import otto
    import otto_rotations

    if row["kind"] == "continuation":
        job = job_for(con, body)
        return otto_rotations.continuation_plan(con, job, context, now)
    if row["kind"] == "rotation":
        return otto_rotations.review(con, context, body, row["actor"], now)
    return otto.prepare(con, body, context, now, row["actor"])


def authoritative(con, row, body, context, now, plan):
    import auth
    import company
    import otto
    import otto_rotations
    import staff_roles
    from staff_capabilities import OTTO_DISPATCH

    config = otto.policy(con)
    if not config["enabled"]:
        raise Paused("Otto is disabled in Feature Management.")
    actor = row["actor"]
    kind = row["kind"]
    meta = {key: row[key] for key in ("requested_at", "scheduled_at", "enqueued_at")}
    meta["id"] = row["id"]
    if kind != "continuation":
        pilot = auth.pilot_row(actor, con)
        if not auth.active_pilot(pilot) or not (pilot["staff"] or staff_roles.has_ceo(con, actor)
                                                 or OTTO_DISPATCH in company.grants_of(con, actor)):
            raise ValueError("The requesting Staff account no longer has permission to release Otto flights.")
    rules = context["settings"]()
    if kind == "rotation":
        # Opening resolves the current occurrence and timed window without packing.
        otto_rotations.opening(con, context, body, now)
        check_timing(plan[2], now)
        check_aircraft(con, plan[2], context, rules, now)
        return otto_rotations.dispatch(con, context, body, actor, now, prepared=plan, queued=meta)
    if kind == "continuation":
        job = job_for(con, body)
        if con.execute(f"SELECT COUNT(*) FROM otto_flights WHERE {otto.ACTIVE}").fetchone()[0] >= config["maximum"]:
            raise StalePlan("A rotation continuation is waiting for an active aircraft slot.")
        rotation, detail = plan
        sector = rotation["sectors"][job["sector"]]
        if sector["dep"] is not None and now >= sector["dep"] + otto.dated.policy(rules).late_hours*3600:
            raise ValueError("This departure missed the timed SOC operating window.")
        check_timing(detail, now)
        check_aircraft(con, detail, context, rules, now)
        detail["queue"] = meta
        return otto_rotations.release_continuation(con, job, rotation, detail, now)
    if body.get("network") == otto.positioning.MODE:
        otto.positioning.route_for(con, body.get("route_token"), actor, context, now)
    else:
        otto.source(con, body, context, now, rules)
        check_aircraft(con, plan, context, rules, now)
    for detail in (plan, *plan.get("remaining", ())):
        check_timing(detail, now)
    return otto.commit(con, body, actor, context, now, prepared=plan, queued=meta)


def check_aircraft(con, detail, context, rules, now):
    import otto

    booking = detail["booking"]
    frame = otto.aircraft(con, booking["mission"], booking["airframe"], context, rules, now,
                          departure=detail["schedule"]["out"])
    if frame["asset_id"] != booking["asset_id"]:
        raise ValueError("The aircraft identity changed. Review the release again.")


def check_timing(detail, now):
    import otto_planning

    ofp = detail.get("ofp")
    if ofp:
        otto_planning.check_timing(ofp["generated"], ofp["scheduled_departure"], detail["schedule"]["out"], now)


def finish_failure(con, row, body, now, issue, *, retry=False, paused=False, caution=None, commit_ms=0):
    import otto_rotations

    with con:
        con.execute("BEGIN IMMEDIATE")
        live = con.execute("SELECT attempts FROM otto_dispatch_queue WHERE id=? AND owner=?",
                           (row["id"], row["owner"])).fetchone()
        if not live:
            return
        attempt = live["attempts"] + int(not paused)
        waiting = paused or (retry and attempt < queue.MAX_ATTEMPTS)
        delay = 2 if paused else min(30, .5 * 2**attempt) + int(row["id"][-2:], 16) / 256
        outcome = "retry" if waiting else "failed"
        con.execute("""UPDATE otto_dispatch_queue SET state=?, owner=NULL, attempts=?, issue=?, updated_at=?,
            available_at=?, finished_at=?,commit_ms=commit_ms+? WHERE id=?""",
            (outcome, attempt, issue, now, now + delay if waiting else now, None if waiting else now,
             commit_ms, row["id"]))
        if row["kind"] == "continuation" and not waiting:
            job = con.execute("SELECT * FROM otto_rotation_dispatch WHERE instance=? AND sector=?",
                              (body["rotation"], body["sector"])).fetchone()
            if job:
                otto_rotations.hold_continuation(con, job, issue, caution, now)
        queue.event(con, row["id"], None, outcome, now, issue=issue, attempt=attempt)


def process(con, row, runtime, clock, planning, committing, stop):
    import dispatch
    import otto_load

    context = vars(runtime)
    body = json.loads(row["packet"])
    plan = problem = None
    commit_started = None
    try:
        with planning:
            if stop.is_set():
                return
            started = time.monotonic()
            version = con.execute("PRAGMA data_version").fetchone()[0]
            identity = runtime.database_identity(runtime.DB_PATH)
            settings, fleet_stamp = runtime.settings(), runtime._fleet_file_stamp()
            reads = ObservedReads(con)
            con.execute("PRAGMA query_only=ON")
            con.execute("BEGIN")
            try:
                # The model and SQL reads share one snapshot. External fleet overrides and settings
                # are checked before promotion. Fuel pricing reads through this same connection.
                planning_context = context | {
                    "otto_requested_at": row["requested_at"],
                    "economic_rules": lambda rules: runtime.economic_rules(rules, con=reads),
                }
                partners = runtime.bridge.network_snapshot(reads).get("members") or []
                with runtime.app.app_context(), group.partner_snapshot(partners):
                    plan = prepare(reads, row, body, planning_context, clock())
            except (ValueError, otto_load.LoadError, dispatch.PackingError) as error:
                problem = error
            finally:
                con.rollback()
                con.execute("PRAGMA query_only=OFF")
            if not move(con, row, "ready", clock(), planning_ms=(time.monotonic() - started)*1000):
                return
        with committing:
            if stop.is_set() or not move(con, row, "committing", clock()):
                return
            checked_version = con.execute("PRAGMA data_version").fetchone()[0]
            if checked_version != version:
                con.execute("BEGIN")
                try:
                    with budget(con, READBACK_SECONDS) as deadline:
                        if not reads.current(deadline):
                            raise StalePlan("Operational inputs changed during planning. The request will be checked again.")
                finally:
                    con.rollback()
            commit_started = time.monotonic()
            with con, runtime.app.app_context():
                con.execute("BEGIN IMMEDIATE")
                current = con.execute("SELECT 1 FROM otto_dispatch_queue WHERE id=? AND owner=? AND state='committing'",
                                      (row["id"], row["owner"])).fetchone()
                if not current:
                    return
                if (runtime.database_identity(runtime.DB_PATH) != identity or runtime.settings() != settings
                        or runtime._fleet_file_stamp() != fleet_stamp or time.monotonic() - started > STALE_SECONDS):
                    raise StalePlan("Planning inputs changed. The request will be prepared again.")
                # A writer between the read snapshot and our lock can have changed
                # a dependency. Check the same scoped reads under that lock.
                if con.execute("PRAGMA data_version").fetchone()[0] != checked_version:
                    with budget(con, READBACK_SECONDS) as deadline:
                        if not reads.current(deadline):
                            raise StalePlan("Operational inputs changed during planning. The request will be checked again.")
                if problem:
                    raise problem
                now = clock()
                with budget(con, COMMIT_SECONDS), group.partner_snapshot(partners):
                    result = authoritative(con, row, body, planning_context, now, plan)
                    finished = clock()
                    con.execute("""UPDATE otto_dispatch_queue SET state='released',owner=NULL,result=?,issue=NULL,
                        updated_at=?,finished_at=?,commit_ms=commit_ms+? WHERE id=?""",
                        (result, finished, finished, (time.monotonic()-commit_started)*1000, row["id"]))
                    queue.event(con, row["id"], None, "released", finished, result=result)
    except (StalePlan, Paused, ValueError, otto_load.LoadError, dispatch.PackingError, sqlite3.Error) as error:
        if isinstance(error, sqlite3.Error) and not queue.busy(error) and not isinstance(error, sqlite3.IntegrityError):
            runtime.app.logger.exception("Otto queue database operation failed")
        retry = isinstance(error, StalePlan) or queue.busy(error)
        if queue.busy(error):
            issue = "SQLite writer deferred the release. It will be checked again."
        elif isinstance(error, sqlite3.IntegrityError):
            issue = "Another operation claimed an aircraft, scheduled sector or shipment."
        elif isinstance(error, sqlite3.Error):
            issue = "Database release failed. Review server logs."
        else:
            issue = str(error)
        record_failure(con, row, body, clock, stop, issue, retry=retry, paused=isinstance(error, Paused),
                       caution=getattr(error, "assessment", None),
                       commit_ms=(time.monotonic()-commit_started)*1000 if commit_started else 0)
    except Exception:
        runtime.app.logger.exception("Otto queue planning or release failed")
        record_failure(con, row, body, clock, stop, "Release failed. Review server logs.")


def record_failure(con, row, body, clock, stop, issue, **options):
    for attempt in range(queue.MAX_ATTEMPTS):
        if stop.is_set():
            return
        try:
            finish_failure(con, row, body, clock(), issue, **options)
            return
        except sqlite3.OperationalError as error:
            if not queue.busy(error) or attempt + 1 >= queue.MAX_ATTEMPTS:
                raise
            stop.wait(queue.POLL_SECONDS)


def worker_loop(runtime, stop, planning, committing, clock):
    while not stop.is_set():
        if runtime._fleet_file_stamp() != runtime._local_fleet_stamp:
            stop.set()
            return
        try:
            # Give the existing cargo writer its admitted window. Planning may overlap only
            # within the configured CPU slots and at a lower Linux scheduling priority.
            stock = runtime.stock_attempt()
            if stock.get("stage") == "admission" and time.time() - stock["heartbeat"] < 10:
                stop.wait(queue.POLL_SECONDS)
                continue
            with closing(runtime.db()) as con:
                con.execute(f"PRAGMA busy_timeout={BUSY_MS}")
                row = claim(con, clock())
                if row:
                    process(con, row, runtime, clock, planning, committing, stop)
                    continue
        except sqlite3.OperationalError as error:
            if not queue.busy(error):
                raise
        stop.wait(queue.POLL_SECONDS)


def serve(runtime, stop, *, clock=time.time):
    settings = queue.limits()
    database = str(Path(runtime.DB_PATH).resolve()) + ".otto-release"
    with maintenance_lock.hold(database):
        with closing(runtime.db()) as con:
            recover(con, clock())
        planning = threading.BoundedSemaphore(settings["planning"])
        committing = threading.BoundedSemaphore(settings["commits"])
        with ThreadPoolExecutor(max_workers=max(settings["planning"], settings["commits"])) as pool:
            workers = [pool.submit(worker_loop, runtime, stop, planning, committing, clock)
                       for _ in range(max(settings["planning"], settings["commits"]))]
            try:
                while not stop.is_set():
                    for worker in workers:
                        if worker.done():
                            worker.result()
                    publish(runtime)
                    stop.wait(2)
            finally:
                stop.set()
                (runtime.DATA / HEALTH_FILE).unlink(missing_ok=True)


def supervise(runtime, stop):
    """Keep release computation outside the web and stock processes."""
    while not stop.is_set():
        process = None
        try:
            process = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "--supervised"],
                                       stdin=subprocess.PIPE)
            while process.poll() is None and not stop.wait(1):
                pass
            if not stop.is_set():
                runtime.app.logger.warning("Otto release worker exited (%s). Restarting.", process.returncode)
        except OSError:
            runtime.app.logger.exception("Could not start the Otto release worker")
        finally:
            if process is not None:
                process.stdin.close()
                if stop.is_set() and process.poll() is None:
                    process.terminate()
        stop.wait(5)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--supervised", action="store_true")
    control = parser.add_mutually_exclusive_group()
    control.add_argument("--seal", action="store_true", help="Durably close admission for rollback")
    control.add_argument("--unseal", action="store_true", help="Resume admission after an aborted rollback")
    args = parser.parse_args()
    if not queue.enabled() and not (args.seal or args.unseal):
        parser.error("Choose PAC_OTTO_EXECUTION=queued or drain.")
    if hasattr(os, "nice") and not (args.seal or args.unseal):
        os.nice(7)
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    import app

    if args.seal or args.unseal:
        with closing(app.db()) as con, con:
            con.execute("BEGIN IMMEDIATE")
            con.execute("UPDATE otto_queue_control SET sealed=? WHERE id=1", (int(args.seal),))
            print(f"{queue.pending(con)} pending Otto releases")
        return 0
    if args.supervised:
        def until_parent_exits():
            sys.stdin.buffer.read(1)
            stop.set()

        threading.Thread(target=until_parent_exits, daemon=True).start()
    try:
        with redirect_stdout(sys.stderr):
            serve(app, stop)
    except maintenance_lock.Busy:
        print("An Otto release worker already owns this database.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
