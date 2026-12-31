"""Run the frozen DC-06 concurrency workload against the daily worker or upstream."""
from argparse import ArgumentParser
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, nullcontext
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import time
from unittest.mock import patch

from replay_dc07a import BASELINE, DC06, ROOT


CURRENT_MAIN = "e8ac39185b377913455a94ee450981a84295836a"
PRIOR_DAILY = "0366cbd8842551484f29c0475620062a2ffb054a"
VALIDATED_DAILY = "b1092e8f8b7d395732081f2056e01935ebe4e3d9"


class Transactions:
    """Record writer ownership and overlap without retaining expanded SQL or credentials."""

    def __init__(self):
        self.started = time.perf_counter()
        self.writers = []
        self.busy = []
        self.queries = Counter()

    def connect(self, opener, operation):
        trace = self

        class Connection(sqlite3.Connection):
            acquired = None
            owner = None

            def execute(self, sql, *args, **kwargs):
                if sql == "BEGIN IMMEDIATE":
                    start = time.perf_counter()
                    owner = operation()
                    try:
                        result = super().execute(sql, *args, **kwargs)
                    except sqlite3.OperationalError as error:
                        if getattr(error, "sqlite_errorcode", 0) & 255 in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                            trace.busy.append(dict(owner=owner, start_ms=trace.ms(start),
                                                   end_ms=trace.ms(time.perf_counter()), type=error.sqlite_errorname))
                        raise
                    self.acquired = dict(owner=owner, start_ms=trace.ms(time.perf_counter()), wait_ms=trace.ms(time.perf_counter(), start),
                                         statements=Counter())
                    return result
                return super().execute(sql, *args, **kwargs)

            def statement(self, sql):
                verb = sql.partition(" ")[0].strip().upper()
                stamp = time.perf_counter()
                if self.acquired and verb in ("COMMIT", "ROLLBACK"):
                    self.acquired.update(end_ms=trace.ms(stamp), outcome=verb)
                    trace.writers.append(self.acquired)
                    self.acquired = None
                elif self.acquired:
                    self.acquired["statements"][verb] += 1
                if self.owner is None:
                    self.owner = operation()
                trace.queries[self.owner, verb] += 1

        def open_db(*args, **kwargs):
            con = opener(*args, **kwargs, factory=Connection)
            con.set_trace_callback(con.statement)
            return con

        return open_db

    def ms(self, stamp, since=None):
        return round(1000 * (stamp - (self.started if since is None else since)), 3)

    def report(self):
        return dict(writers=self.writers, busy=[dict(row, overlapping_writers=[writer for writer in self.writers
            if writer["start_ms"] < row["end_ms"] and writer["end_ms"] > row["start_ms"]]) for row in self.busy],
            queries=[dict(owner=owner, statement=verb, count=count) for (owner, verb), count in self.queries.items()])


def seed_terminal(con, count, now):
    con.execute("""INSERT INTO cargo_shipments (id,awb,booking_key,source_awb,origin,destination,current_station,
        status,shipper,consignee,commodity,pieces,gross_weight_lbs,handling,security_status,data,created_at,updated_at)
        SELECT 'historical-'||id,'997-'||substr(awb,5),'ORDER:historical-'||id,'997-'||substr(awb,5),
        origin,destination,origin,'WITHDRAWN',shipper,consignee,commodity,pieces,gross_weight_lbs,handling,
        security_status,json_set(data,'$.generation_source',CASE WHEN substr(id,-1) IN ('a','b')
            THEN 'daily_scheduled' ELSE NULL END),?,? FROM cargo_shipments ORDER BY id LIMIT ?""",
        (now-12*86400, now-10*86400, count))
    for event, status, station_column, stamp, details in (
        ('ORDER_RECEIVED', 'AT_STATION', 'to_station', now-12*86400, '{}'),
        ('ORDER_WITHDRAWN', 'WITHDRAWN', 'from_station', now-10*86400, '{"disposition":"origin","lost_revenue":500}'),
    ):
        con.execute(f"""INSERT INTO cargo_movements (shipment_id,event_key,event_type,event_time,status,{station_column},details)
            SELECT id,id||?, ?, ?, ?,origin,? FROM cargo_shipments WHERE id LIKE 'historical-%'""",
            (event, event, stamp, status, details))


def prepare_human_reports(app, count):
    import auth
    from flightgen import DATA, fly
    from otto_fixtures import stock
    from test_staff_schedules import PASSWORD, json_ok
    from tracker import FlightRecorder

    route = app.ROUTES["PAC1103"]
    origin, destination = (route[key]["icao"] for key in ("origin", "destination"))
    runways = json.loads((DATA / "runways.json").read_text())
    fixtures = stock(app, count, now=time.time(), origin=origin, destination=destination, aircraft="B733F")
    clients = []
    for index, (tail, shipment, _) in enumerate(fixtures, start=300):
        pilot = f"PAC{index:04d}"
        with closing(app.db()) as con, con:
            con.execute("INSERT INTO pilots(id,name,status,location) VALUES(?,?,'Active',?)", (pilot, pilot, origin))
        auth._set_password(pilot, PASSWORD)
        client = app.app.test_client()
        json_ok(client.post("/api/auth/login", json=dict(pilot_id=pilot,password=PASSWORD)))
        booked = json_ok(client.post("/api/booking", json=dict(mission_id=route["id"], aircraft="B733F",
            airframe=tail, cargo_transfer_ids=[shipment], zone_ack=True)))
        stamp = booked["requested_at"]
        json_ok(client.post("/api/dispatch/sign", json=dict(requested_at=stamp, revision=app.releases.revision(booked),
            reviewed=True, notoc=True)))
        json_ok(client.post("/api/acars/app/start", json=dict(requested_at=stamp, source="MSFS")))
        recording = FlightRecorder(booked)
        for telemetry in fly(origin, runways[origin][0][0], destination, runways[destination][0][0], zfw=101_000):
            recording.update(telemetry)
        json_ok(client.post("/api/acars/app/complete", json=dict(record=recording.export(), requested_at=stamp, source="MSFS")))
        clients.append(client)
    return clients


def configure_export_sources(app, con):
    import cargo_management
    from validate_daily_generation import EXPORTS

    rules = app.settings()
    config, _, _ = cargo_management.current(con, rules, app.cargo_orders.policy(rules))
    for airport in ("VHHH", "ZSPD"):
        capacity, pounds, destination_pct = EXPORTS[airport]
        config["overrides"][airport] = dict(capacity_lbs=capacity, origin_pct=175, dest_pct=destination_pct,
            organic_export_enabled=True, organic_export_lbs_day=pounds, organic_export_additional=False,
            organic_export_distribution={"NA":80,"EU":10,"ME":5,"SA":5,"AS":0,"AF":0,"OC":0})
    cargo_management.persist(con, "PAC0001", config, config, "save", "Isolated export performance fixture")


def run(args):
    runtime = args.checkout.resolve()
    reference = args.dc06_checkout.resolve()
    revision = lambda folder: subprocess.check_output(["git", "rev-parse", "HEAD"], text=True, cwd=folder).strip()
    runtime_rev = revision(runtime)
    pinned = {"A": BASELINE, "U": args.upstream_revision, "P": PRIOR_DAILY, "B": VALIDATED_DAILY}
    if revision(reference) != DC06 or (args.arm in pinned and runtime_rev != pinned[args.arm]):
        raise ValueError("Use the pinned DC-06 harness and the selected baseline checkout.")
    if args.samples < 1 or not 0 <= args.terminal <= 100000 or args.output.exists():
        raise ValueError("Choose positive samples, a valid terminal count and a fresh output path.")
    sys.path[:0] = [str(runtime), str(runtime / "tests"), str(reference / "tools")]
    import benchmark_departure_cargo as workload
    from flask import has_request_context, request

    with TemporaryDirectory(dir=args.output.parent, prefix="dc07a-benchmark-") as data:
        os.environ.update(PAC_DATA_DIR=data, PAC_STAGING="1")
        import app

        save, warehouse, open_db, worker = app.save_json, workload.warehouse, app.db, app.stock_cargo_orders
        trace, samples, stocking = threading.local(), [], []
        tx = Transactions()
        opener = sqlite3.connect
        elapsed_origin = time.monotonic()
        fixture_start = 1796040000  # noon UTC, 30 November 2026, with all ten windows on one UTC day
        human_reports, companion_measurements = [], []
        if args.settlement_mix:
            import bridge
        wal = Path(data) / "logbook.db-wal"

        def save_settings(path, value, *pos, **kw):
            if args.arm in ("B", "C", "P") and path == app.SETTINGS_PATH and value.get("unified_persistent_cargo"):
                value = value | {"simplified_daily_cargo": True, "unused_native_cargo_retention": bool(args.terminal)}
            return save(path, value, *pos, **kw)

        def stock_fixture(*pos):
            with closing(open_db()) as con:
                assert con.execute(f"PRAGMA journal_mode={args.journal}").fetchone()[0] == args.journal
            route, frame = warehouse(*pos)
            if args.terminal:
                with closing(open_db()) as con, con:
                    seed_terminal(con, args.terminal, time.time())
            if args.owner_export_fixture:
                with closing(open_db()) as con, con:
                    configure_export_sources(app, con)
            if args.settlement_mix:
                human_reports.extend(prepare_human_reports(app, (args.samples + 9)//10))
            if args.addendum:
                stack.enter_context(patch.object(sqlite3, "connect", tx.connect(opener, operation)))
            return route, frame

        def operation():
            if has_request_context():
                return f"{request.method} {request.url_rule.rule if request.url_rule else request.path}"
            return getattr(trace, "operation", "background")

        def statement(sql):
            stamp = time.perf_counter()
            if sql == "BEGIN IMMEDIATE":
                trace.begin, trace.acquired = stamp, None
            elif trace.begin is not None:
                if trace.acquired is None:
                    trace.acquired = stamp
                if sql in ("COMMIT", "ROLLBACK"):
                    samples.append(dict(wait_ms=(trace.acquired-trace.begin)*1000,
                        hold_before_finish_ms=(stamp-trace.acquired)*1000, outcome=sql))
                    trace.begin = None

        def connect():
            con = open_db()
            if getattr(trace, "enabled", False) and not args.addendum:
                con.set_trace_callback(statement)
            return con

        def stock(**kw):
            trace.enabled, trace.begin = True, None
            trace.operation = "stock"
            start, cpu = time.perf_counter(), time.thread_time()
            companions = []
            try:
                if args.settlement_mix and len(stocking) % 10 == 0:
                    client = human_reports.pop(0)
                    companions = [pool.submit(measured, "pirep", client),
                                  pool.submit(measured, "interline", len(stocking))]
                result = worker(**kw)
                stocking.append(dict(elapsed_ms=(time.perf_counter()-start)*1000,
                    cpu_ms=(time.thread_time()-cpu)*1000, wal_bytes=wal.stat().st_size if wal.exists() else 0,
                    result=result))
                if args.addendum and result and "stations_visited" in result:
                    print(f"{args.arm} stocking window {len(stocking)} finished with {result['created']} AWBs", flush=True)
                return result
            finally:
                trace.enabled = False
                trace.operation = "background"
                companion_measurements.extend(future.result() for future in companions)

        def measured(kind, fixture):
            start, cpu = time.perf_counter(), time.thread_time()
            trace.operation = kind
            try:
                if kind == "pirep":
                    response = fixture.post("/api/pirep", json={"remarks":"Synthetic concurrent cargo settlement"})
                    payload = response.get_json() or {}
                    result = dict(status=response.status_code, report=payload.get("id"), review=payload.get("review_status"),
                                  error=payload.get("error"))
                else:
                    piece = dict(id=f"LOADING-FIXTURE-{fixture}", gateway="KSFO", dest="KCVG", lb=1000, pcs=10,
                                 from_va="BENCH", description="Synthetic replacement parts")

                    def call(method, path, _body=None):
                        if method == "GET" and path.endswith("/waiting"):
                            return {"shipments":[piece]}
                        if method == "POST" and path.endswith("/claim"):
                            return {"shipment":piece}
                        raise AssertionError((method,path))

                    with patch.object(bridge,"_call",call), closing(open_db()) as con:
                        result = dict(taken=bridge.take_inbound(con))
            except sqlite3.Error as exc:
                result = dict(error=str(exc))
            return dict(operation=kind, elapsed_ms=(time.perf_counter()-start)*1000,
                        cpu_ms=(time.thread_time()-cpu)*1000, **result)

        args.active, args.enabled, args.aircraft = 100000, False, "B752F"
        args.operational_mix, args.fixed_load = True, True
        args.ablation_arm, args.trace, args.otto_first = None, False, False
        from contextlib import ExitStack
        with ExitStack() as stack, (ThreadPoolExecutor(max_workers=2) if args.settlement_mix else nullcontext()) as pool, \
                patch.object(app, "save_json", save_settings), patch.object(workload, "warehouse", stock_fixture), \
                patch.object(app, "db", connect), patch.object(app, "stock_cargo_orders", stock):
            if args.addendum:
                stack.enter_context(patch.object(time, "time", lambda: fixture_start + time.monotonic() - elapsed_origin))
            report = workload.run(app, args)
        with closing(open_db()) as con:
            generation = con.execute("""SELECT COUNT(*) awbs,COALESCE(SUM(gross_weight_lbs),0) pounds
                FROM cargo_shipments WHERE booking_key LIKE 'ORDER:%' AND awb NOT LIKE '997-%' AND awb NOT LIKE '998-%'""").fetchone()
            pages = {key: con.execute(f"PRAGMA {key}").fetchone()[0]
                     for key in ("page_size", "page_count", "freelist_count")}
        report.update(arm=args.arm, runtime_commit=runtime_rev, fixture_commit=DC06,
                      terminal_awbs=args.terminal, journal=args.journal,
                      stock_writer_samples=samples, stock_worker_samples=stocking, warehouse_awbs=dict(generation), pages=pages,
                      companion_operations=companion_measurements, owner_export_fixture=args.owner_export_fixture,
                      wal_final_bytes=wal.stat().st_size if wal.exists() else 0)
        if args.addendum:
            report.update(fixture_start=fixture_start, transactions=tx.report())
    with args.output.open("x") as out:
        json.dump(report, out, indent=2)
        out.write("\n")


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--arm", choices=("A", "U", "P", "B", "C"), required=True)
    parser.add_argument("--checkout", type=Path, default=ROOT)
    parser.add_argument("--dc06-checkout", type=Path, required=True)
    parser.add_argument("--samples", type=int, default=100)
    parser.add_argument("--terminal", type=int, default=50000)
    parser.add_argument("--journal", choices=("delete", "wal"), required=True)
    parser.add_argument("--settlement-mix", action="store_true")
    parser.add_argument("--owner-export-fixture", action="store_true")
    parser.add_argument("--addendum", action="store_true", help="Use fixed UTC and trace all writer ownership and lock failures.")
    parser.add_argument("--upstream-revision", default=CURRENT_MAIN)
    parser.add_argument("--output", type=Path, required=True)
    run(parser.parse_args())
