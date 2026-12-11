"""Exercise real dashboard aggregates, authorization and failure isolation on disposable SQLite files."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile
from threading import Event
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import network_dashboard as nmd

NOW = 2_000_000_000
START = NOW // nmd.DAY * nmd.DAY - 6 * nmd.DAY
ENDPOINT = "/api/staff/network-dashboard"

SCHEMA = """
CREATE TABLE pireps (id INTEGER PRIMARY KEY, filed_at REAL, demo INTEGER, review_status TEXT,
    status TEXT, pilot_id TEXT, dep TEXT, arr TEXT, block_min REAL, payload_lbs REAL,
    category TEXT, mission_id TEXT);
CREATE INDEX idx_pireps_feed ON pireps(demo,review_status,filed_at);
CREATE TABLE cargo_shipments (id TEXT PRIMARY KEY, current_station TEXT, status TEXT, updated_at REAL,
    gross_weight_lbs REAL, reserved_booking_key TEXT);
CREATE TABLE cargo_movements (shipment_id TEXT, event_time REAL);
CREATE TABLE airframes (reg TEXT PRIMARY KEY, location TEXT, status TEXT);
CREATE TABLE aog_cases (reg TEXT, status TEXT);
CREATE TABLE system_flights (pilot_id TEXT, filed_at REAL, payload_lbs REAL);
"""


class AnalyticsTests(unittest.TestCase):
    def setUp(self):
        resources = ExitStack()
        self.addCleanup(resources.close)
        tmp = resources.enter_context(tempfile.TemporaryDirectory())
        self.path = Path(tmp) / "analytics.sqlite"
        self.conn = resources.enter_context(closing(sqlite3.connect(self.path)))
        self.conn.executescript(SCHEMA)
        resources.enter_context(patch.object(nmd, "time", SimpleNamespace(time=lambda: NOW, monotonic=time.monotonic)))

    def test_human_eligibility_boundaries_and_ledger_accounting(self):
        rows = [
            (START, 0, "Accepted", "Delivered", "P1", "KCVG", "KMIA", 60, 1200),
            (NOW - 1, 0, "Accepted", "Manual", "P2", "KMIA", "KJFK", 60, 1200),
            (NOW - 1, 0, "Accepted", "Failed", "P1", "KCVG", "KMIA", 60, 1200),
            (NOW - 1, 0, "Accepted", "Delivered late", "P1", "KCVG", "KMIA", 30, 0),
            (START - 1, 0, "Accepted", "Delivered", "P3", "KCVG", "KMIA", 20, 500),
            (NOW, 0, "Accepted", "Delivered", "P3", "KCVG", "KMIA", 20, 500),
            (NOW - 1, 0, "Rejected", "Delivered", "P3", "KCVG", "KMIA", 20, 500),
            (NOW - 1, 0, "Pending", "Delivered", "P3", "KCVG", "KMIA", 20, 500),
            (NOW - 1, 1, "Accepted", "Delivered", "P3", "KCVG", "KMIA", 20, 500),
            (NOW - 1, 0, None, "Delivered", "P3", "KCVG", "KMIA", 20, 500),
        ]
        with self.conn:
            self.conn.executemany("INSERT INTO pireps VALUES (NULL,?,?,?,?,?,?,?,?,?,?,?)",
                                  [row + (None, None) for row in rows] + [
                (NOW - 1, 0, "Accepted", "Delivered", "P1", "KCVG", "KMIA", 60, 38000, "Checkride", "PAC001"),
                (NOW - 1, 0, "Accepted", "Delivered", "P1", "KCVG", "KMIA", 60, 10000, None, "TR-example"),
                (NOW - 1, 0, "Accepted", "Delivered", "P1", "KCVG", "KMIA", 60, 2000, "Ferry", None),
            ])
            self.conn.execute("INSERT INTO system_flights VALUES ('AUTO',?,123456)", (NOW - 1,))
            self.conn.executemany("INSERT INTO cargo_shipments VALUES (?,?,?,?,?,?)", [
                ("connected", "KJFK", "DELIVERED", START, 1200, None),
                ("late", "KCVG", "DELIVERED_LATE", NOW - 1, 200, None),
                ("outside", "KCVG", "DELIVERED", NOW, 200, None),
                ("old", "KCVG", "DELIVERED", START - 1, 200, None),
                ("reserved", "KMIA", "BOOKED", NOW, 400, "booking"),
                ("reserved-held", "KMIA", "HELD_AT_STATION", NOW, 300, "booking"),
                ("held", "KMIA", "HELD_AT_STATION", NOW, 1, None),
            ])
            self.conn.executemany("INSERT INTO cargo_movements VALUES ('connected',?)", [(START - 1,), (START,)])
            self.conn.executemany("INSERT INTO cargo_shipments VALUES (?,?,?,?,?,NULL)", [
                (str(i), f"X{i:03}", "AT_STATION", NOW, 100) for i in range(24)
            ])
        before = self.path.read_bytes()
        data = nmd.collect(self.path, 7)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(data["since"], START)
        self.assertEqual(data["history"], {"accepted_reports": 7, "pilots": 2, "flights": 6, "freight_lbs": 2400,
                                          "missing_block": 0, "missing_payload": 0, "block_hours": 6.5})
        self.assertEqual([bucket["flights"] for bucket in data["activity"]], [1, 0, 0, 0, 0, 0, 5])
        self.assertEqual(data["lanes"][0], {"dep": "KCVG", "arr": "KMIA", "flights": 1, "lbs": 1200})
        self.assertEqual(data["cargo"], {"delivered": 2, "on_time_pct": 50, "waiting_shipments": 25, "waiting_lbs": 2401})
        self.assertEqual(len(data["stations"]), 20)
        self.assertEqual(sum(row["waiting_lbs"] for row in data["stations"]), 2000)
        self.assertEqual(len(nmd.collect(self.path, 30)["activity"]), 30)
        with patch.object(nmd, "MATERIALIZED", ""):
            self.assertEqual(nmd.collect(self.path, 7), data)
        weekly = nmd.collect(self.path, 90)["activity"]
        self.assertEqual((len(weekly), sum(bucket["days"] for bucket in weekly)), (13, 90))

    def test_empty_missing_and_fleet_reconciliation(self):
        empty = nmd.collect(self.path, 7)
        self.assertEqual(empty["history"]["flights"], 0)
        self.assertEqual(empty["cargo"]["waiting_lbs"], 0)
        self.assertIsNone(empty["cargo"]["on_time_pct"])
        self.assertEqual(empty["stations"], [])
        with self.conn:
            self.conn.executemany("INSERT INTO airframes VALUES (?, 'KCVG', ?)", [
                ("one", "Available"), ("two", "Booked"), ("three", "Heavy check due"),
                ("four", "Maintenance"), ("five", "Stored"), ("six", "Retired"), ("seven", None),
            ])
            self.conn.executemany("INSERT INTO aog_cases VALUES (?,?)", [
                ("four", "repairing"), ("four", "awaiting_parts"), ("six", "repairing"), ("one", "resolved"),
            ])
            self.conn.execute("INSERT INTO pireps VALUES (NULL,?,0,'Accepted','Delivered','P1','KCVG','KMIA',NULL,NULL,NULL,NULL)",
                              (NOW - 1,))
        data = nmd.collect(self.path, 7)
        self.assertEqual(data["fleet"], {"total": 6, "available": 1, "assigned": 1, "maintenance": 1, "aog": 1, "other": 2})
        self.assertEqual(data["stations"][0]["aircraft"], 6)
        self.assertIsNone(data["history"]["freight_lbs"])
        self.assertIsNone(data["history"]["block_hours"])
        self.assertEqual(data["history"]["missing_payload"], 1)
        with self.conn:
            self.conn.executescript("DROP TABLE aog_cases; DROP TABLE cargo_shipments; DROP TABLE pireps;")
        partial = nmd.collect(self.path, 7)
        self.assertIsNone(partial["fleet"]["aog"])
        self.assertIsNone(partial["cargo"])
        self.assertIsNone(partial["history"])
        self.assertIsNone(partial["stations"][0]["arrivals"])
        self.assertIsNone(partial["stations"][0]["waiting_lbs"])

    def test_read_only_deadline_and_database_lock(self):
        def try_write(con, *_):
            con.execute("UPDATE pireps SET filed_at=0")

        with patch.object(nmd, "history_and_stations", try_write), self.assertRaisesRegex(sqlite3.OperationalError, "readonly"):
            nmd.collect(self.path, 7)

        def expensive_query(con, *_):
            con.execute("""WITH RECURSIVE counter(n) AS
                (SELECT 1 UNION ALL SELECT n+1 FROM counter WHERE n<100000000)
                SELECT SUM(n) FROM counter""").fetchone()
        began = time.monotonic()
        with patch.object(nmd, "history_and_stations", expensive_query), patch.object(nmd, "BUDGET", .03):
            with self.assertRaisesRegex(sqlite3.OperationalError, "interrupted"):
                nmd.collect(self.path, 7)
        self.assertLess(time.monotonic() - began, .5)
        self.conn.execute("BEGIN EXCLUSIVE")
        began = time.monotonic()
        with self.assertRaisesRegex(sqlite3.OperationalError, "locked"):
            nmd.collect(self.path, 7)
        self.assertLess(time.monotonic() - began, .5)


    def test_yields_read_transaction_to_pending_writer(self):
        started, wrote = Event(), Event()

        def reader(con, *_):
            started.set()
            con.execute("""WITH RECURSIVE counter(n) AS
                (SELECT 1 UNION ALL SELECT n+1 FROM counter WHERE n<100000000)
                SELECT SUM(n) FROM counter""").fetchone()

        def writer():
            with closing(sqlite3.connect(self.path, timeout=.3)) as con, con:
                con.execute("INSERT INTO airframes VALUES ('tail','KCVG','Booked')")
            wrote.set()

        with ThreadPoolExecutor() as pool, patch.object(nmd, "history_and_stations", reader):
            reading = pool.submit(nmd.collect, self.path, 7)
            self.assertTrue(started.wait(2))
            writing = pool.submit(writer)
            with self.assertRaisesRegex(sqlite3.OperationalError, "interrupted"):
                reading.result(timeout=2)
            writing.result(timeout=2)
        self.assertTrue(wrote.is_set())


class CacheTests(unittest.TestCase):
    def setUp(self):
        self.clock = 100
        clock = patch.object(nmd, "time", SimpleNamespace(monotonic=lambda: self.clock))
        self.addCleanup(clock.stop)
        clock.start()
        self.load = Mock(side_effect=lambda days: {"days": days})
        self.cache = nmd.SnapshotCache(self.load, Mock())

    def test_ttl_and_failure_cooldown(self):
        self.assertEqual(self.load.call_count, 0)
        self.assertEqual(nmd.TTL, 1800)
        self.assertEqual(self.cache.get(30), ({"days": 30}, "fresh"))
        self.clock += 1799
        self.assertEqual(self.cache.get(30), ({"days": 30}, "fresh"))
        self.assertEqual(self.load.call_count, 1)
        self.clock += 1
        self.load.side_effect = OSError("suppressed diagnostic")
        self.assertEqual(self.cache.get(30), ({"days": 30}, "retry"))
        self.assertEqual(self.cache.get(7), (None, "retry"))
        self.assertEqual(self.load.call_count, 2)
        self.cache.logger.warning.assert_called_once_with("Network dashboard refresh failed (%s)", "OSError")
        self.clock += nmd.RETRY
        self.load.side_effect = lambda days: {"days": days, "new": True}
        self.assertEqual(self.cache.get(30), ({"days": 30, "new": True}, "fresh"))
        initial_failure = nmd.SnapshotCache(Mock(side_effect=OSError), Mock())
        self.assertEqual(initial_failure.get(30), (None, "retry"))

    def test_single_flight_across_periods_returns_stale_or_unavailable(self):
        self.cache.get(30)
        self.clock += nmd.TTL
        started, resume = Event(), Event()

        def blocked_loader(days):
            started.set()
            if not resume.wait(3):
                raise TimeoutError
            return {"days": days, "new": True}

        self.load.side_effect = blocked_loader
        with ThreadPoolExecutor() as pool:
            worker = pool.submit(self.cache.get, 30)
            try:
                self.assertTrue(started.wait(3))
                stale = pool.submit(self.cache.get, 30)
                other = pool.submit(self.cache.get, 90)
                self.assertEqual(stale.result(timeout=.5), ({"days": 30}, "refreshing"))
                self.assertEqual(other.result(timeout=.5), (None, "refreshing"))
                self.assertEqual(self.load.call_count, 2)
            finally:
                resume.set()
            self.assertEqual(worker.result(), ({"days": 30, "new": True}, "fresh"))


class AccessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        resources = ExitStack()
        cls.addClassCleanup(resources.close)
        tmp = resources.enter_context(tempfile.TemporaryDirectory())
        resources.enter_context(patch.dict(os.environ, {"PAC_DATA_DIR": tmp, "PAC_STAGING": "1"}))
        os.environ.pop("PAC_HOPPIE_LOGON", None)
        shutil.copy(ROOT / "data/runways.json", tmp)
        import app
        import company
        cls.app = app.app
        with app.db() as con:
            for pid, staff in (("P2", 0), ("P3", 0), ("P4", 1)):
                con.execute("INSERT INTO pilots (id,name,staff,password_hash,status) VALUES (?,?,?,?, 'Active')",
                            (pid, pid, staff, "unused"))
            con.execute("UPDATE pilots SET password_hash='unused' WHERE id='PAC0001'")
            company.migrate(con)
            company.assign(con, "P3", "dir_ops", "fixture")

    def client(self, pid=None):
        client = self.app.test_client()
        if pid:
            with client.session_transaction() as session:
                session["pid"] = pid
        return client

    def test_authorization_and_shared_cache(self):
        with patch.object(nmd, "collect", wraps=nmd.collect) as collect:
            for pid, status in ((None, 401), ("P2", 403), ("P3", 403)):
                denied = self.client(pid).get(ENDPOINT)
                self.assertEqual(denied.status_code, status)
                self.assertEqual(denied.headers["Cache-Control"], "private, no-store")
            staff = self.client("PAC0001")
            for suffix in ("?days=31", "?days=30&days=7", "?days=", "?days=%2B7"):
                self.assertEqual(staff.get(ENDPOINT + suffix).status_code, 400)
            self.assertEqual(collect.call_count, 0)
            default = staff.get(ENDPOINT)
            self.assertEqual(default.status_code, 200)
            self.assertEqual(default.json["days"], 30)
            self.assertFalse(default.json["stale"])
            self.assertEqual(default.headers["Cache-Control"], "private, no-store")
            other = self.client("P4")
            self.assertEqual(other.get(ENDPOINT + "?days=30&refresh=1").json, default.json)
            self.assertEqual(collect.call_count, 1)
            self.assertEqual(other.get(ENDPOINT + "?days=7").json["days"], 7)
            self.assertEqual(other.get(ENDPOINT + "?days=90").json["days"], 90)
            self.assertEqual(collect.call_count, 3)
            self.assertEqual(self.client("P2").get(ENDPOINT).status_code, 403)
            public = self.client().get("/api/public/network")
            self.assertEqual(public.status_code, 200)
            self.assertIn("flights", public.json)
            self.assertEqual(collect.call_count, 3)

    def test_registration_does_not_query_and_cold_failure_is_private(self):
        from flask import Flask
        import auth

        test_app = Flask(__name__)
        with patch.object(nmd, "collect", side_effect=sqlite3.OperationalError("database path secret")) as load:
            nmd.register(test_app, {"DB_PATH": "unused"})
            test_app.test_client().get("/unrelated")
            load.assert_not_called()
            with patch.object(auth, "is_staff", return_value=True):
                response = test_app.test_client().get(ENDPOINT)
                self.assertEqual(response.status_code, 503)
                self.assertEqual(response.json["state"], "retry")
                self.assertNotIn("secret", response.get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
