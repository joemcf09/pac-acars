"""Run the frozen DC-06 concurrency workload against the daily worker or upstream."""
from argparse import ArgumentParser
from contextlib import closing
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


def run(args):
    runtime = args.checkout.resolve()
    reference = args.dc06_checkout.resolve()
    revision = lambda folder: subprocess.check_output(["git", "rev-parse", "HEAD"], text=True, cwd=folder).strip()
    runtime_rev = revision(runtime)
    if revision(reference) != DC06 or (args.arm == "A" and runtime_rev != BASELINE):
        raise ValueError("Use the pinned DC-06 harness and the pinned upstream runtime for arm A.")
    if args.samples < 1 or not 0 <= args.terminal <= 100000 or args.output.exists():
        raise ValueError("Choose positive samples, a valid terminal count and a fresh output path.")
    sys.path[:0] = [str(runtime), str(runtime / "tests"), str(reference / "tools")]
    import benchmark_departure_cargo as workload

    with TemporaryDirectory(dir=args.output.parent, prefix="dc07a-benchmark-") as data:
        os.environ.update(PAC_DATA_DIR=data, PAC_STAGING="1")
        import app

        save, warehouse, open_db, worker = app.save_json, workload.warehouse, app.db, app.stock_cargo_orders
        trace, samples = threading.local(), []

        def save_settings(path, value, *pos, **kw):
            if args.arm == "C" and path == app.SETTINGS_PATH and value.get("unified_persistent_cargo"):
                value = value | {"simplified_daily_cargo": True, "unused_native_cargo_retention": bool(args.terminal)}
            return save(path, value, *pos, **kw)

        def stock_fixture(*pos):
            with closing(open_db()) as con:
                assert con.execute(f"PRAGMA journal_mode={args.journal}").fetchone()[0] == args.journal
            route, frame = warehouse(*pos)
            if args.terminal:
                with closing(open_db()) as con, con:
                    seed_terminal(con, args.terminal, time.time())
            return route, frame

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
            if getattr(trace, "enabled", False):
                con.set_trace_callback(statement)
            return con

        def stock(**kw):
            trace.enabled, trace.begin = True, None
            try:
                return worker(**kw)
            finally:
                trace.enabled = False

        args.active, args.enabled, args.aircraft = 100000, False, "B752F"
        args.operational_mix, args.fixed_load = True, True
        args.ablation_arm, args.trace, args.otto_first = None, False, False
        with patch.object(app, "save_json", save_settings), patch.object(workload, "warehouse", stock_fixture), \
                patch.object(app, "db", connect), patch.object(app, "stock_cargo_orders", stock):
            report = workload.run(app, args)
        wal = Path(data) / "logbook.db-wal"
        report.update(arm=args.arm, runtime_commit=runtime_rev, fixture_commit=DC06,
                      terminal_awbs=args.terminal, journal=args.journal,
                      stock_writer_samples=samples, wal_final_bytes=wal.stat().st_size if wal.exists() else 0)
    with args.output.open("x") as out:
        json.dump(report, out, indent=2)
        out.write("\n")


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--arm", choices=("A", "C"), required=True)
    parser.add_argument("--checkout", type=Path, default=ROOT)
    parser.add_argument("--dc06-checkout", type=Path, required=True)
    parser.add_argument("--samples", type=int, default=100)
    parser.add_argument("--terminal", type=int, default=50000)
    parser.add_argument("--journal", choices=("delete", "wal"), required=True)
    parser.add_argument("--output", type=Path, required=True)
    run(parser.parse_args())
