"""Single-logbook lock probes using disposable fixtures and real Flask requests."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager, nullcontext
import json
from importlib.util import module_from_spec, spec_from_file_location
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event
from time import perf_counter
from unittest.mock import patch


CHECKPOINT = "/api/acars/app/checkpoint"
BOOKING = "/api/booking"


def assert_good(response, expected=200):
    assert response.status_code == expected, (response.status_code, response.get_json())
    return response.get_json()


def run(checkout, data, journal, timeout_ms, trace_path, stock_probe):
    sys.path[:0] = [str(checkout), str(checkout / "tests")]
    os.environ.update(PAC_DATA_DIR=str(data), PAC_STAGING="1", PAC_PUBLIC="0", PAC_OTTO_EXECUTION="queued")
    shutil.copy2(checkout / "data/runways.json", data)
    import app
    import cargo_orders
    from test_otto_loadsheet import enable_unified_cargo
    from test_soc_operations import setup
    trace_spec = spec_from_file_location("focused_sqlite_trace", trace_path)
    trace_module = module_from_spec(trace_spec)
    trace_spec.loader.exec_module(trace_module)
    Recorder, actor = trace_module.Recorder, trace_module.actor

    staff, acars, human, _, tails = setup(app)
    db_path = Path(app.DB_PATH)
    connect_real = sqlite3.connect
    with closing(connect_real(db_path)) as con:
        assert con.execute(f"PRAGMA journal_mode={journal}").fetchone()[0] == journal.lower()
        con.execute("CREATE TABLE targeted_lock_probe (id INTEGER PRIMARY KEY)")
    acars_booking_body = dict(mission_id="PAC1022", aircraft="B733F", airframe=tails[0], cargo_transfer_ids=[])
    human_booking_body = dict(acars_booking_body, airframe=tails[1])
    legacy = assert_good(acars.post(BOOKING, json=acars_booking_body))
    at = legacy["requested_at"]
    checkpoint = dict(requested_at=at, source="Synthetic lock probe", record={"phase": "PREFLIGHT", "probe": 0})
    assert_good(acars.post(CHECKPOINT, json=checkpoint))
    observations = []
    trace = Recorder(transaction_limit=600)

    def app_connect(*args, **kwargs):
        con = trace.connect(*args, **kwargs)
        if timeout_ms is not None:
            con.execute(f"PRAGMA busy_timeout={timeout_ms}")
        return con

    def snapshot():
        with closing(connect_real(db_path)) as con:
            return {
                "bookings": con.execute("SELECT * FROM bookings ORDER BY pilot_id").fetchall(),
                "checkpoints": con.execute("SELECT * FROM acars_checkpoints ORDER BY pilot_id").fetchall(),
                "tails": con.execute("SELECT reg,status FROM airframes WHERE reg IN (?, ?) ORDER BY reg", tails[:2]).fetchall(),
                "reserved_awbs": con.execute("""SELECT id, status, reserved_booking_key FROM cargo_shipments
                    WHERE reserved_booking_key IS NOT NULL ORDER BY id""").fetchall(),
            }

    @contextmanager
    def blocked(phase):
        with closing(trace.connect(db_path)) as con, actor("blocker." + phase):
            con.execute("BEGIN IMMEDIATE" if phase == "writer" else "BEGIN")
            con.execute("SELECT id FROM targeted_lock_probe").fetchall()
            yield
            con.rollback()

    def request(label, call, phase, expect_busy=True, screen=blocked):
        before = snapshot()
        correlation = f"{label}.{phase}"
        with patch.object(sqlite3, "connect", app_connect):
            with screen(phase), actor(label, correlation):
                started = perf_counter()
                response = call()
                elapsed = (perf_counter() - started) * 1000
            failures = [event for event in trace.result()["timeline"]
                        if event.get("correlation") == correlation and event["error"]]
        after = snapshot()
        status = response.status_code
        if expect_busy:
            assert status in (500, 503), (label, status, response.get_json())
            assert before == after, (label, phase, "persistent state drift")
            assert [event["error"] for event in failures] == ["SQLITE_BUSY"], (label, failures)
        else:
            assert_good(response)
            assert not failures, failures
        observations.append(dict(request=label, blocker=phase, status=status,
                                 state=(response.get_json() or {}).get("state"),
                                 retry_after=response.headers.get("Retry-After"),
                                 wall_ms=round(elapsed, 2), state_unchanged=before == after,
                                 sqlite=[dict(phase=e["phase"], site=e["site"], error=e["error"], ms=e["ms"])
                                         for e in failures]))

    def save(marker):
        return acars.post(CHECKPOINT, json=dict(checkpoint, record=dict(phase="PREFLIGHT", probe=marker)))

    def saved(marker):
        result = assert_good(acars.get(CHECKPOINT))
        assert result["record"]["probe"] == marker, result

    request("checkpoint_legacy", lambda: save(1), "writer")
    saved(0)
    assert_good(save(1))
    saved(1)
    if timeout_ms is not None:
        request("checkpoint_legacy", lambda: save(2), "reader", expect_busy=journal == "DELETE")
        if journal == "DELETE":
            saved(1)
            assert_good(save(2))
        saved(2)
        request("booking_create", lambda: human.post(BOOKING, json=human_booking_body), "writer")
        if journal == "DELETE":
            request("booking_create", lambda: human.post(BOOKING, json=human_booking_body), "reader")
            created = assert_good(human.post(BOOKING, json=human_booking_body))
        else:
            request("booking_create", lambda: human.post(BOOKING, json=human_booking_body), "reader", expect_busy=False)
            created = app.load_booking("PAC0003")
        present = snapshot()["bookings"]
        assert sum(row[0] == "PAC0003" for row in present) == 1, present

        def cancel():
            return human.delete(BOOKING, json={"requested_at": created["requested_at"]})

        request("booking_cancel", cancel, "writer")
        request("booking_cancel", cancel, "reader", expect_busy=journal == "DELETE")
        if journal == "DELETE":
            assert_good(cancel())
        assert app.load_booking("PAC0003") is None
        assert app.load_booking("PAC0002") is not None
        assert not snapshot()["reserved_awbs"]
        saved(2)
    stock_result = None
    if stock_probe:
        assert journal == "WAL" and timeout_ms is not None
        enable_unified_cargo(staff)
        owns_writer = Event()
        resume_stock = Event()
        tick = cargo_orders.tick

        def pause_before_tick(con, *args, **kwargs):
            assert con.in_transaction
            owns_writer.set()
            assert resume_stock.wait(30), "checkpoint control never finished"
            return tick(con, *args, **kwargs)

        def stock_window():
            with actor("single_route_stock", "stock.actual_writer"):
                return app.stock_cargo_orders(background=True, force=True, release_reservations=False)

        with (patch.object(cargo_orders, "tick", pause_before_tick),
              patch.object(app, "ROUTES", {"PAC1022": app.ROUTES["PAC1022"]}),
              patch.object(sqlite3, "connect", app_connect),
              patch.dict(os.environ, {"PAC_CARGO_WORKER": "integrated", "PAC_CARGO_ADMISSION": "compatibility"}),
              ThreadPoolExecutor(max_workers=1) as worker):
            future = worker.submit(stock_window)
            try:
                assert owns_writer.wait(30), "stocking did not acquire the writer"
                request("checkpoint_legacy", lambda: save(3), "stock_writer", screen=nullcontext)
                request("booking_create", lambda: human.post(BOOKING, json=human_booking_body),
                        "stock_writer", screen=nullcontext)
                saved(2)
            finally:
                resume_stock.set()
            stock_result = future.result(timeout=30)
        assert stock_result is not None and app.stock_attempt(local=True)["result"] == "success", stock_result
        assert_good(save(3))
        saved(3)
        booked_after_stock = assert_good(human.post(BOOKING, json=human_booking_body))
        assert_good(human.delete(BOOKING, json={"requested_at": booked_after_stock["requested_at"]}))
        stock_transactions = [row for row in trace.result()["transactions"]
                              if row["owner"] == "single_route_stock" and row["kind"] == "write"]
        assert stock_transactions and stock_transactions[-1]["outcome"] == "commit", stock_transactions
        stock_result = {"outcome": stock_result, "writer": stock_transactions[-1]}
    return dict(revision=subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=checkout, text=True).strip(),
                journal=journal, test_busy_timeout_ms=timeout_ms, observations=observations, stock=stock_result)


if __name__ == "__main__":
    cli = ArgumentParser()
    cli.add_argument("--checkout", type=Path, required=True)
    cli.add_argument("--journal", choices=("WAL", "DELETE"), required=True)
    cli.add_argument("--timeout-ms", type=int)
    cli.add_argument("--tracer", type=Path, required=True, help="Use the same transaction recorder for both revisions.")
    cli.add_argument("--stock-probe", action="store_true", help="Hold the real single-route stock writer for two requests.")
    cli.add_argument("--output", type=Path, required=True)
    args = cli.parse_args()
    with TemporaryDirectory(dir=args.output.parent, prefix="disposable-") as directory:
        outcome = run(args.checkout, Path(directory), args.journal, args.timeout_ms, args.tracer, args.stock_probe)
    args.output.write_text(json.dumps(outcome, indent=2) + "\n")
