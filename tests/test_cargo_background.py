"""Production startup and unattended, simulated-elapsed-time worker acceptance."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
import os
from pathlib import Path
import shutil
import socket
import sqlite3
import subprocess
import sys
from threading import Condition, Thread, current_thread
import time
from threading import Event
from types import SimpleNamespace
from unittest.mock import patch

from otto_fixtures import dispatch_body, stock, submit
from test_cargo_intelligence import setup
from test_staff_schedules import json_ok


class StopSimulation(BaseException):
    pass


class Clock:
    """Run the real watcher loops with virtual sleeps on a shared wall clock."""
    def __init__(self, start):
        self.now = start
        self.wake = {}
        self.failed = []
        self.stopped = False
        self.ready = Condition()

    def time(self):
        return self.now

    monotonic = time

    def __getattr__(self, name):
        return getattr(time, name)

    def sleep(self, seconds):
        with self.ready:
            name = current_thread().name
            target = self.now + seconds
            self.wake[name] = target
            self.ready.notify_all()
            self.ready.wait_for(lambda: self.stopped or self.now >= target)
            del self.wake[name]
            if self.stopped:
                raise StopSimulation()

    def advance(self, targets, end):
        def run(target, args, kwargs):
            try:
                target(*args, **kwargs)
            except StopSimulation:
                return
            except Exception as exc:
                with self.ready:
                    self.failed.append(exc)
                    self.ready.notify_all()

        threads = [Thread(target=run, name=target.__name__, args=(target, args, kwargs), daemon=True)
                   for target, args, kwargs in targets]
        for thread in threads:
            thread.start()
        try:
            with self.ready:
                while True:
                    assert self.ready.wait_for(
                        lambda: self.failed or len(self.wake) == len(threads) and min(self.wake.values()) > self.now,
                        timeout=20), self.wake
                    assert not self.failed, self.failed
                    tick = min(self.wake.values())
                    if tick > end:
                        return
                    self.now = tick
                    self.ready.notify_all()
        finally:
            with self.ready:
                self.stopped = True
                self.ready.notify_all()
            for thread in threads:
                thread.join(timeout=10)
                assert not thread.is_alive()


def test_idle_stock_poll_does_not_need_the_writer(tmp_path, monkeypatch):
    import app as A
    import cargo_orders

    monkeypatch.setattr(A, "DB_PATH", tmp_path / "idle-stock.sqlite")
    now = time.time()
    with closing(A.db()) as con, con:
        cargo_orders._record_stock(con, now, True, {"created": 0, "withdrawn": 0})
    with closing(A.db()) as writer, writer:
        writer.execute("BEGIN IMMEDIATE")
        with patch.object(A, "settings", return_value={cargo_orders.SETTING: True}):
            assert A.stock_cargo_orders(background=True, release_reservations=False) == {
                "created": 0, "withdrawn": 0}


def test_stock_planning_yields_to_human_acars_checkpoint(tmp_path, monkeypatch):
    import app as A
    import acars_checkpoints
    import cargo_orders

    monkeypatch.setattr(A, "DB_PATH", tmp_path / "concurrent-warehouse.sqlite")
    monkeypatch.setattr(A, "SETTINGS_PATH", tmp_path / "concurrent-warehouse-settings.json")
    A.save_json(A.SETTINGS_PATH, {cargo_orders.SETTING: True})
    monkeypatch.setattr(A, "ROUTES", {"PAC1022": A.ROUTES["PAC1022"]})
    monkeypatch.setattr(A, "stock_payload_limit", lambda *args, **kwargs: 40_000)
    now = time.time()
    with closing(A.db()) as con, con:
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("INSERT INTO pilots(id,name,status,joined) VALUES ('PAC0010','Fixture pilot','Active',?)", (now-60,))
        con.execute("INSERT INTO bookings(pilot_id,requested_at,data) VALUES ('PAC0010',?,'{}')", (now,))
    planning, proceed = Event(), Event()
    read_reputation = cargo_orders.lane_reputation

    def pause_planning(*args, **kwargs):
        planning.set()
        assert proceed.wait(10)
        return read_reputation(*args, **kwargs)

    monkeypatch.setattr(cargo_orders, "lane_reputation", pause_planning)
    checkpoint = {"requested_at": now, "record": {"phase": "TAXI_OUT"}}
    with ThreadPoolExecutor(max_workers=1) as worker:
        stocking = worker.submit(A.stock_cargo_orders, background=True, release_reservations=False)
        try:
            assert planning.wait(10)
            with closing(A.db()) as con, con:
                con.execute("PRAGMA busy_timeout=150")
                assert acars_checkpoints.save(con, "PAC0010", checkpoint)
        finally:
            proceed.set()
        assert stocking.result(timeout=15) is not None
    with closing(A.db()) as con:
        assert acars_checkpoints.load(con, "PAC0010", now) == checkpoint
        assert cargo_orders._stock_clock(con)[0] >= now


def test_unattended_workers_recover_and_preserve_commits(tmp_path):
    import app as A
    import bridge
    import cargo_orders
    import cargo_programs
    import otto
    import schedules

    staff, token = setup(A)
    start = int(time.time())
    tail = stock(A, 1, now=start-10, origin="KCVG", destination="KCLT", aircraft="B738F")[0]
    flight_id, _, review = submit(staff, token, dispatch_body("PAC1022", tail))

    assert "python app.py" in Path("deploy/pac.service").read_text()
    pending = []

    def collect(*, target, args=(), kwargs=None, **_):
        return SimpleNamespace(start=lambda: pending.append((target,args,kwargs or {})))

    original_timetable = schedules.maintain_timetable
    original_campaign = cargo_programs.maintain
    original_otto = otto.advance
    original_stock = cargo_orders.unified_stock
    original_cycle = A.stock_cargo_orders
    seen, failures, bridge_reads, claims, committed = {}, {}, [], [], []
    clock = None

    def isolated(name, handler, fail=False):
        def wrapped(*args, **kwargs):
            seen.setdefault(name, []).append(clock.time())
            if fail and len(seen[name]) == 1:
                failures[name] = clock.time()
                raise RuntimeError(f"Synthetic {name} failure")
            return handler(*args, **kwargs)
        return wrapped

    def fail_after_generation(*args, **kwargs):
        result = original_stock(*args, **kwargs)
        if "rolled back" not in failures:
            failures["rolled back"] = clock.time()
            failures["discarded AWBs"] = result["created"]
            raise RuntimeError("Synthetic exception after AWB generation")
        return result

    def successful_clock():
        with closing(A.db()) as con:
            return cargo_orders._stock_clock(con)[0], cargo_orders.last_stock_result(con)

    def cycle(*args, **kwargs):
        prior = successful_clock()[0]
        if prior and clock.time()-prior >= cargo_orders.TICK_S and "contention" not in failures:
            with closing(A.db()) as held:
                held.execute("BEGIN IMMEDIATE")
                # The unrelated Legacy reservation cleanup is outside the stock transaction.
                with patch.object(A, "release_idle_cargo"):
                    assert original_cycle(*args, **kwargs) is None
                held.rollback()
            assert successful_clock()[0] == prior
            failures["contention"] = clock.time()
            return None
        result = original_cycle(*args, **kwargs)
        after, record = successful_clock()
        if result is None:
            assert after == prior
        elif after != prior:
            committed.append((after, record))
        return result

    partner_piece = dict(id="TEST-PARTNER-1",gateway="KCVG",dest="KCLT",from_va="TEST",
                         lb=300,pcs=1,description="Synthetic Partner Cargo",handed_at="2020-01-01")

    def partner(method, route, body=None):
        if route == "/api/v1/shipments/waiting":
            bridge_reads.append(clock.time())
            return {"shipments":[partner_piece]}
        if route.endswith("/claim"):
            claims.append(clock.time())
        return {"shipments":[]}

    def run_segment(begin, end):
        nonlocal clock
        clock = Clock(begin)
        with (patch.object(A, "time", clock), patch.object(schedules, "time", clock),
              patch.object(bridge, "time", clock)):
            clock.advance(workers, end)

    selected = {"PAC1022":A.ROUTES["PAC1022"]}
    with (patch.object(A, "_background_started", False),
          patch.object(A, "threading", SimpleNamespace(Thread=collect)),
          patch.object(A, "ROUTES", selected),
          patch.object(A, "stock_payload_limit", return_value=40_000),
          patch.object(A, "stock_cargo_orders", cycle),
          patch.object(schedules, "maintain_timetable", isolated("timetable", original_timetable, fail=True)),
          patch.object(cargo_programs, "maintain", isolated("campaign", original_campaign, fail=True)),
          patch.object(otto, "advance", isolated("otto", original_otto, fail=True)),
          patch.object(cargo_orders, "unified_stock", fail_after_generation),
          patch.dict(A.cargo_management.FIELDS, baseline=replace(A.cargo_management.FIELDS["baseline"], default=4_000_000)),
          patch.object(bridge, "_cfg", return_value=(True, "https://isolated.invalid", "fixture")),
          patch.object(bridge, "_call", side_effect=partner)):
        A.start_background_workers()
        A.start_background_workers()
        workers = [(target,args,kwargs) for target,args,kwargs in pending
                   if target in (schedules.timetable_watcher, schedules.otto_watcher, bridge.watcher)]
        assert len(workers) == 3
        # Twenty unattended minutes, then restart the service workers using a restored backup.
        run_segment(start, start+1200)
        before_restore = successful_clock()
        restored = tmp_path/"restored.sqlite"
        with closing(A.db()) as current, closing(sqlite3.connect(restored)) as backup:
            current.backup(backup)
        os.replace(restored, A.DB_PATH)
        assert successful_clock() == before_restore
        run_segment(start+1200, max(start+6600, int(review["planned_in"])+240))

    assert failures["discarded AWBs"] > 0
    assert "contention" in failures and len(committed) >= 3
    assert committed[0][0] == start+schedules.MAINTENANCE_RETRY_S
    assert all(b[0]-a[0] >= cargo_orders.TICK_S for a,b in zip(committed, committed[1:]))
    assert all(record["stations_visited"] == 1 for _,record in committed)
    assert seen["timetable"][:3] == [start, start+60, start+360]
    assert seen["campaign"][:3] == [start, start+60, start+360]
    assert seen["otto"][:3] == [start, start+15, start+30]
    assert len(bridge_reads) >= 18 and all(b-a == bridge.SYNC_EVERY_S for a,b in zip(bridge_reads,bridge_reads[1:]))
    assert len(claims) == 1
    with closing(A.db()) as con:
        assert con.execute("SELECT COUNT(*) FROM bridge_inbound").fetchone()[0] == 1
        assert con.execute("SELECT COUNT(*) FROM cargo_movements WHERE event_type='INTERLINE_RECEIVED'").fetchone()[0] == 1
        assert con.execute("SELECT COUNT(*) FROM cargo_shipments WHERE booking_key LIKE 'ORDER:%' AND created_at>=?", (start,)).fetchone()[0] == sum(
            record["created"] for _, record in committed)
        assert con.execute("SELECT status FROM otto_flights WHERE id=?", (flight_id,)).fetchone()[0] == "Completed"
        assert con.execute("SELECT COUNT(*) FROM cargo_commercial_operations WHERE operation=?", ("OTTO:"+flight_id,)).fetchone()[0] == 1

    # Status is inspected only after the unattended window and cannot run the worker.
    with patch.object(A.cargo_management_api, "time", clock), patch.object(A, "stock_cargo_orders", side_effect=AssertionError("status started stocking")):
        data = json_ok(staff.get("/api/staff/cargo-demand/status"))
        assert data["last_stocked"] == committed[-1][0]
        assert data["last_cycle"] == committed[-1][1]
        assert data["last_attempt"]["result"] == "success"
        assert data["worker"]["activity"] == "stopped" and data["interline"]["last_sync"] == bridge_reads[-1]
        assert A.app.test_client().get("/api/staff/cargo-demand/status").status_code in (401,403)
        clock.now += cargo_orders.TICK_S+schedules.TIMETABLE_INTERVAL_S+30
        data = json_ok(staff.get("/api/staff/cargo-demand/status"))
        assert data["state"] == "overdue" and data["worker"]["activity"] == "stopped"


def test_public_service_entry_starts_stocking_without_a_request(tmp_path):
    shutil.copy2("data/runways.json", tmp_path)
    (tmp_path/"settings.json").write_text('{"unified_persistent_cargo":true,"bridge_enabled":false}')
    with socket.socket() as listener:
        listener.bind(("127.0.0.1",0))
        port = listener.getsockname()[1]
    env = dict(os.environ, PAC_PUBLIC="1", PAC_HOST="127.0.0.1", PAC_PORT=str(port), PAC_DATA_DIR=str(tmp_path))
    start = time.time()
    with (tmp_path/"process.log").open("w") as output:
        server = subprocess.Popen([sys.executable,"-u","app.py"], env=env, stdout=output, stderr=output)
        try:
            for _ in range(120):
                if server.poll() is not None:
                    raise AssertionError((tmp_path/"process.log").read_text())
                db = tmp_path/"logbook.db"
                if db.exists():
                    try:
                        with closing(sqlite3.connect(db, timeout=.1)) as con:
                            has_state = con.execute("SELECT 1 FROM sqlite_master WHERE name='cargo_orders_state'").fetchone()
                            if has_state:
                                row = con.execute("SELECT last,last_result FROM cargo_orders_state").fetchone()
                                if row and row[0] >= start and row[1]:
                                    break
                    except sqlite3.OperationalError as error:
                        # The service may still be committing its first writer transaction.
                        if "locked" not in str(error).lower():
                            raise
                time.sleep(.25)
            else:
                raise AssertionError((tmp_path/"process.log").read_text())
        finally:
            server.terminate()
            server.wait(timeout=10)
