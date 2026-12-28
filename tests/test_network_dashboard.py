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
from network_dashboard_fixtures import movement, otto, shipment
from test_acmi_schema import draft as acmi_draft

NOW = 2_000_000_000
START = NOW // nmd.DAY * nmd.DAY - 6 * nmd.DAY
ENDPOINT = "/api/staff/network-dashboard"

def prepared():
    with tempfile.TemporaryDirectory(prefix="pac-dashboard-schema-") as temp:
        with patch.dict(os.environ, {"PAC_DATA_DIR": temp, "PAC_STAGING": "1"}):
            shutil.copy(ROOT / "data/runways.json", temp)
            import app
    return app


class AnalyticsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = prepared()

    def setUp(self):
        resources = ExitStack()
        self.addCleanup(resources.close)
        directory = resources.enter_context(tempfile.TemporaryDirectory())
        self.path = Path(directory) / "analytics.sqlite"
        self.conn = resources.enter_context(closing(sqlite3.connect(self.path)))
        self.conn.row_factory = sqlite3.Row
        self.app.prepare_database(self.conn)
        self.conn.execute("DELETE FROM airframes")
        self.conn.commit()
        resources.enter_context(patch.object(nmd, "time", SimpleNamespace(time=lambda: NOW, monotonic=time.monotonic)))

    def test_human_otto_eligibility_reconciliation_and_finance(self):
        rows = [
            (START, 0, "Accepted", "Delivered", "P1", "KCVG", "KMIA", 60, 1200, None),
            (NOW-1, 0, "Accepted", "Manual", "P2", "KMIA", "KJFK", 60, 1200, None),
            (NOW-1, 0, "Accepted", "Failed", "P3", "KCVG", "KMIA", 60, 1200, None),
            (NOW-1, 0, "Accepted", "Diverted", "P1", "KCVG", "KIND", 30, 0, None),
            (START-1, 0, "Accepted", "Delivered", "P4", "KCVG", "KMIA", 20, 500, None),
            (NOW, 0, "Accepted", "Delivered", "P4", "KCVG", "KMIA", 20, 500, None),
            (NOW-1, 0, "Rejected", "Delivered", "P4", "KCVG", "KMIA", 20, 500, None),
            (NOW-1, 0, "Pending", "Delivered", "P4", "KCVG", "KMIA", 20, 500, None),
            (NOW-1, 1, "Accepted", "Delivered", "P4", "KCVG", "KMIA", 20, 500, None),
            (NOW-1, 0, None, "Delivered", "P4", "KCVG", "KMIA", 20, 500, None),
            (NOW-2, 0, "Accepted", "Delivered", "P1", "KCVG", "KMIA", 60, 2000, "Ferry"),
            (NOW-3, 0, "Accepted", "Delivered", "P1", "KCVG", "KMIA", 60, 4000, "Checkride"),
            (NOW-4, 0, "Accepted", "Delivered", "P1", None, None, None, None, None),
        ]
        with self.conn:
            self.conn.executemany("""INSERT INTO pireps (filed_at,demo,review_status,status,pilot_id,dep,arr,
                block_min,payload_lbs,category,revenue,cost,detail) VALUES (?,?,?,?,?,?,?,?,?,?,100,50,'{}')""", rows)
            otto(self.conn, "expedite", NOW-600, expedited=True)
            otto(self.conn, "empty", NOW-800, mode="positioning", weight=0, block=60, revenue=0, cost=40)
            otto(self.conn, "technical-sector", NOW-950, dep="KMIA", arr="KJFK", weight=4250, block=90)
            for state in ("Committed", "Enroute", "Settling", "Cancelled"):
                otto(self.conn, state, NOW-15, status=state)
            otto(self.conn, "old", START-1)
            self.conn.execute("UPDATE otto_policy SET enabled=0")
        before = self.path.read_bytes()
        data = nmd.collect(self.path, 7)
        self.assertEqual(self.path.read_bytes(), before)
        summary = data["history"]
        self.assertEqual(data["since"], START)
        self.assertEqual(summary["flights"], 9)
        self.assertEqual(summary["pilots"], 3)
        self.assertEqual(summary["missing_block"], 1)
        self.assertEqual(summary["freight_lbs"], 10900)
        self.assertAlmostEqual(summary["block_hours"], 9.85)
        self.assertEqual(summary["positioning_hours"], 2)
        self.assertEqual(sum(bucket["flights"] for bucket in data["activity"]), 9)
        lane = next(r for r in data["lanes"] if (r["dep"], r["arr"]) == ("KCVG", "KMIA"))
        self.assertEqual(lane["sources"], {"human": {"flights": 1, "lbs": 1200}, "otto": {"flights": 1, "lbs": 4250}})
        for source, count in (("human", 6), ("otto", 3)):
            filtered = nmd.collect(self.path, 7, source)
            self.assertEqual(filtered["history"]["flights"], count)
            self.assertEqual(sum(r["flights"] for r in filtered["activity"]), count)
            self.assertEqual(filtered["cargo"], data["cargo"])
        self.assertEqual(nmd.collect(self.path, 7, "otto")["history"]["pilots"], None)
        self.assertEqual(nmd.collect(self.path, "24h")["history"]["flights"], 8)
        self.assertGreaterEqual(nmd.collect(self.path, "qtd")["history"]["flights"], 9)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM pireps WHERE pilot_id='P1'").fetchone()[0], 5)
        money = data["finance"]
        self.assertEqual(money["revenue"], 1700)
        self.assertEqual(money["flight_cost"], 790)
        self.assertEqual(money["contribution"], 910)
        self.assertEqual(money["sources"]["otto"]["contribution"], 560)
        self.assertEqual(nmd.collect(self.path, 7, "otto")["finance"]["contribution"], 560)
        self.assertEqual(nmd.collect(self.path, 7, settings={"fuel_price_per_lb": 42})["finance"], money)
        from datetime import datetime, timezone
        from finance_periods import Period
        import finance_reporting
        start = datetime.fromtimestamp(START, timezone.utc)
        end = datetime.fromtimestamp(NOW, timezone.utc)
        original = finance_reporting.report_metrics(finance_reporting.flight_summary(self.conn, Period(start, end, end, "Test")))
        for key in ("revenue", "flight_cost", "contribution", "flight_margin", "cost_per_bh"):
            self.assertEqual(money[key], original[key])

    def test_waiting_deliveries_and_deadline_coverage(self):
        with self.conn:
            shipment(self.conn, "connected", NOW-200, "DELIVERED", weight=1200, deadline=NOW+500)
            movement(self.conn, "connected", "first", START-3, "AT_STATION")
            movement(self.conn, "connected", "last", START, "DELIVERED")
            shipment(self.conn, "late", NOW-200, "DELIVERED_LATE", weight=200, deadline=NOW-1000, interline=True)
            movement(self.conn, "late", "last-late", NOW-220, "DELIVERED_LATE")
            shipment(self.conn, "no-deadline", NOW-200, "DELIVERED", weight=300)
            movement(self.conn, "no-deadline", "last-no-deadline", NOW-210, "DELIVERED")
            shipment(self.conn, "legacy", NOW-200, "DELIVERED", weight=500)
            shipment(self.conn, "old", NOW-200, "DELIVERED")
            movement(self.conn, "old", "last-old", START-1, "DELIVERED")
            shipment(self.conn, "pending", NOW-200, "AT_STATION", weight=80, deadline=NOW-1)
            movement(self.conn, "pending", "relay", NOW-225, "AT_STATION")
            shipment(self.conn, "reserved", NOW-200, "HELD_AT_STATION", weight=99, reserved="booking")
            shipment(self.conn, "deadline-soon", NOW-200, "AT_STATION", weight=100, deadline=NOW+500)
            for i in range(25):
                shipment(self.conn, str(i), NOW-200, "AT_STATION", weight=100, station=f"X{i:03}")
        data = nmd.collect(self.path, 7)
        cargo = data["cargo"]
        self.assertEqual(cargo["delivered"], 4)
        self.assertEqual(cargo["delivered_lbs"], 2200)
        self.assertEqual(cargo["delivered_pieces"], 8)
        self.assertEqual(cargo["legacy_deliveries"], 1)
        self.assertEqual(cargo["deadline_deliveries"], 2)
        self.assertEqual(cargo["on_time_pct"], 50)
        self.assertEqual(cargo["native_lbs"], 2000)
        self.assertEqual(cargo["interline_lbs"], 200)
        self.assertEqual(cargo["waiting_shipments"], 27)
        self.assertEqual(cargo["waiting_stations"], 26)
        self.assertEqual(cargo["waiting_lbs"], 2680)
        self.assertEqual(cargo["overdue"], 1)
        self.assertEqual(cargo["due"], 1)
        self.assertIsNone(cargo["historical_backlog"])

    def test_fleet_readiness_maintenance_and_utilization(self):
        with self.conn:
            self.conn.executemany("INSERT INTO airframes (reg,type,location,status) VALUES (?,'B738F','KMIA',?)", [
                ("ready", "Available"), ("work", "Available"), ("ground", "Available"), ("ret", "Retired"),
                ("airborne", "Booked"), ("assigned", "Booked"), ("aog", "Available"), ("due", "Available"),
                ("storage", "Stored"), ("soon", "Available"), ("otto-active", "Booked"), ("acmi", "Available"),
            ])
            self.conn.execute("INSERT INTO acmi_customers(id,code,name) VALUES('customer','TSTX','Fixture')")
            acmi_draft(self.conn, "dashboard-contract")
            self.conn.execute("UPDATE acmi_contracts SET status='awarded' WHERE id='dashboard-contract'")
            acmi_asset = self.conn.execute("SELECT asset_id FROM airframes WHERE reg='acmi'").fetchone()[0]
            self.conn.execute("INSERT INTO acmi_aircraft_identities VALUES(?)", (acmi_asset,))
            self.conn.execute("""INSERT INTO acmi_aircraft_commitments(id,contract_id,version,asset_id,registration,
                assigned_at,assigned_by,assignment_reason)
                VALUES('commit','dashboard-contract',1,?,'acmi',?,'PAC0001','Fixture')""", (acmi_asset, NOW-1))
            self.conn.execute("UPDATE mx_control SET enabled=1")
            self.conn.execute("UPDATE mx_baselines SET calendar_start=?", (NOW,))
            self.conn.execute("UPDATE airframes SET hours_since_check=500 WHERE reg='due'")
            self.conn.execute("UPDATE airframes SET hours_since_check=470 WHERE reg='soon'")
            self.conn.execute("INSERT INTO aog_cases(reg,status) VALUES ('aog','repairing')")
            self.conn.execute("INSERT INTO maint(reg,status,severity) VALUES ('ground','open','grounding')")
            self.conn.execute("""INSERT INTO mx_orders (id,asset_id,check_code,facility_id,state,updated,data)
                SELECT 'order',asset_id,'A','facility','awaiting_approval',?,'{}' FROM airframes WHERE reg='work'""", (NOW-1,))
            self.conn.execute("""INSERT INTO pireps (filed_at,demo,review_status,status,pilot_id,dep,arr,asset_id,block_min,payload_lbs)
                SELECT ?,0,'Accepted','Delivered','P1','KCVG','KMIA',asset_id,180,10000 FROM airframes WHERE reg='ready'""", (NOW-10,))
            self.conn.execute("INSERT INTO bookings VALUES ('P1',?,?)", ('{"airframe":"airborne"}', NOW-30))
            asset = self.conn.execute("SELECT asset_id FROM airframes WHERE reg='otto-active'").fetchone()[0]
            otto(self.conn, "active", NOW-5, status="Enroute", asset=asset)
            shipment(self.conn, "stranded", NOW-1, "AT_STATION", station="KCVG", weight=202770)
        sessions = {"P1": {"remote": {"requested_at": NOW-30}, "remote_seen": NOW-1,
                           "remote_status": {"live": {"lat": 38, "on_ground": False}}}}
        data = nmd.collect(self.path, 7, sessions=sessions, live_stale=120)
        fleet = data["fleet"]
        self.assertEqual(fleet["total"], 11)
        keys = ("ready","aog","maintenance","operating","assigned","restricted","acmi_reserved")
        self.assertEqual([fleet[key] for key in keys], [2,1,3,2,1,1,1])
        self.assertEqual(sum(fleet[key] for key in keys), fleet["total"])
        self.assertEqual(fleet["retired"], 1)
        self.assertEqual(fleet["approaching"], 1)
        self.assertEqual(fleet["awaiting_release"], 1)
        self.assertEqual(fleet["used"], 1)
        self.assertEqual(fleet["unused"], 10)
        self.assertEqual(fleet["committed_acmi"], 1)
        self.assertEqual(fleet["human_active"], 1)
        self.assertEqual(fleet["otto_active"], 1)
        self.assertEqual(data["attention"][0]["kind"], "stranded")
        self.assertEqual(nmd.collect(self.path, 7, "otto")["fleet"]["used"], 0)

    def test_empty_unavailable_and_missing_coverage(self):
        empty = nmd.collect(self.path, 7)
        self.assertEqual(empty["history"]["flights"], 0)
        self.assertEqual(empty["cargo"]["waiting_lbs"], 0)
        self.assertIsNone(empty["cargo"]["on_time_pct"])
        self.assertEqual(empty["stations"], [])
        with self.conn:
            self.conn.execute("INSERT INTO pireps(filed_at,demo,review_status,status,dep) VALUES (?,0,'Accepted','Delivered','KCVG')",
                              (NOW-1,))
        partial = nmd.collect(self.path, 7)
        self.assertEqual(partial["history"]["missing_payload"], 1)
        self.assertEqual(partial["history"]["missing_block"], 1)
        with patch.object(nmd.inventory, "deliveries", side_effect=sqlite3.OperationalError("fixture failed")):
            failure = nmd.collect(self.path, 7)
        self.assertEqual(failure["unavailable"], ["cargo_history"])
        self.assertIn("waiting_lbs", failure["cargo"])
        self.assertNotIn("delivered", failure["cargo"])
        self.assertEqual(failure["history"]["flights"], 1)
        self.assertEqual(failure["stations"][0]["waiting_lbs"], 0)

    def test_read_only_deadline_and_database_lock(self):
        def try_write(con, *_):
            con.execute("UPDATE pireps SET filed_at=0")

        with patch.object(nmd, "flight_history", try_write):
            data = nmd.collect(self.path, 7)
        self.assertIn("history", data["unavailable"])

        def expensive_query(con, *_):
            con.execute("""WITH RECURSIVE counter(n) AS
                (SELECT 1 UNION ALL SELECT n+1 FROM counter WHERE n<100000000)
                SELECT SUM(n) FROM counter""").fetchone()
        began = time.monotonic()
        with patch.object(nmd, "flight_history", expensive_query), patch.object(nmd, "BUDGET", .03):
            with self.assertRaisesRegex(sqlite3.OperationalError, "interrupted"):
                nmd.collect(self.path, 7)
        self.assertLess(time.monotonic() - began, .5)
        with patch.object(nmd, "flight_history", expensive_query), patch.object(nmd, "LONG_CPU_BUDGET", .03):
            with self.assertRaises(nmd.SnapshotInterrupted) as limited:
                nmd.collect(self.path, 90)
        self.assertEqual((limited.exception.reason, limited.exception.section), ("read_cpu_budget", "history"))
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
                con.execute("INSERT INTO airframes(reg,location,status) VALUES ('tail','KCVG','Booked')")
            wrote.set()

        with ThreadPoolExecutor() as pool, patch.object(nmd, "flight_history", reader):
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
        self.assertLessEqual(nmd.TTL, 60)
        self.assertEqual(self.cache.get(30), ({"days": 30}, "fresh"))
        self.clock += nmd.TTL - 1
        self.assertEqual(self.cache.get(30), ({"days": 30}, "fresh"))
        self.assertEqual(self.load.call_count, 1)
        self.clock += 1
        self.load.side_effect = OSError("suppressed diagnostic")
        self.assertEqual(self.cache.get(30), ({"days": 30}, "retry"))
        self.assertEqual(self.cache.get(7), (None, "retry"))
        self.assertEqual(self.load.call_count, 3)
        self.cache.logger.warning.assert_called_with("Network dashboard refresh failed (%s)", "OSError")
        self.clock += nmd.RETRY
        self.load.side_effect = lambda days: {"days": days, "new": True}
        self.assertEqual(self.cache.get(30), ({"days": 30, "new": True}, "fresh"))
        initial_failure = nmd.SnapshotCache(Mock(side_effect=OSError), Mock())
        self.assertEqual(initial_failure.get(30), (None, "retry"))

    def test_single_flight_across_periods_serves_stale_and_admits_next_cold_key(self):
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
                self.assertEqual(self.load.call_count, 2)
            finally:
                resume.set()
            self.assertEqual(worker.result(), ({"days": 30, "new": True}, "fresh"))
            self.assertEqual(other.result(timeout=2), ({"days": 90, "new": True}, "fresh"))
        self.assertEqual(self.load.call_count, 3)

    def test_equivalent_cold_requests_join_and_limit_waiters(self):
        started, resume = Event(), Event()

        def blocked_loader(days):
            started.set()
            self.assertTrue(resume.wait(3))
            return {"days": days}

        self.load.side_effect = blocked_loader
        with ThreadPoolExecutor() as pool, patch.object(nmd, "JOIN_LIMIT", 1):
            winner = pool.submit(self.cache.get, 7)
            waiter = None
            try:
                self.assertTrue(started.wait(2))
                waiter = pool.submit(self.cache.get, 7)
                until = time.monotonic() + 1
                while not self.cache.waiters and time.monotonic() < until:
                    time.sleep(.005)
                self.assertEqual(self.cache.waiters, 1)
                self.assertEqual(self.cache.get(7), (None, "refreshing"))
            finally:
                resume.set()
            self.assertEqual(winner.result(), ({"days": 7}, "fresh"))
            self.assertEqual(waiter.result(), ({"days": 7}, "fresh"))
        self.load.assert_called_once_with(7)

    def test_expired_snapshot_cannot_substitute_for_incomplete_refresh(self):
        self.cache.get(7)
        self.load.side_effect = None
        partial = {"days": 7, "unavailable": ["cargo_history"]}
        self.load.return_value = partial
        self.clock += nmd.TTL
        self.assertEqual(self.cache.get(7), ({"days": 7}, "retry"))
        self.clock += nmd.MAX_AGE - nmd.TTL
        self.assertEqual(self.cache.get(7), (partial, "partial"))
        self.assertEqual(self.cache.get(7), (None, "retry"))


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
        cls.database = Path(tmp) / Path(app.DB_PATH).name
        app.DB_PATH = cls.database
        with app.db() as con:
            for pid, staff in (("P2", 0), ("P3", 0), ("P4", 1), ("P5", 0)):
                con.execute("INSERT INTO pilots (id,name,staff,password_hash,status) VALUES (?,?,?,?, 'Active')",
                            (pid, pid, staff, "unused"))
            con.execute("UPDATE pilots SET password_hash='unused' WHERE id='PAC0001'")
            company.migrate(con)
            company.assign(con, "P3", "dir_ops", "fixture")
            company.assign(con, "P5", "staff_observer", "fixture")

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
            self.assertEqual(default.json["period"], "7")
            self.assertIn("finance", default.json)
            self.assertFalse(default.json["stale"])
            self.assertEqual(default.headers["Cache-Control"], "private, no-store")
            observer = self.client("P5")
            self.assertEqual(observer.get(ENDPOINT).status_code, 200)
            other = self.client("P4")
            self.assertEqual(other.get(ENDPOINT).json, default.json)
            refreshed = other.get(ENDPOINT + "?days=7&refresh=1").json
            self.assertGreater(refreshed["snapshot_at"], default.json["snapshot_at"])
            self.assertEqual(other.get(ENDPOINT + "?days=90").json["period"], "90")
            self.assertEqual(self.client("P2").get(ENDPOINT).status_code, 403)
            public = self.client().get("/api/public/network")
            self.assertEqual(public.status_code, 200)
            self.assertIn("flights", public.json)

    def test_finance_denied_before_query_and_cache(self):
        observer = self.client("P5")
        with patch.object(nmd, "can_see_finance", side_effect=(True, False)), \
                patch.object(nmd, "financial_snapshot", wraps=nmd.financial_snapshot) as report:
            path = ENDPOINT + "?period=24h&source=human"
            self.assertIn("finance", observer.get(path).json)
            restricted = observer.get(path)
            self.assertEqual(restricted.status_code, 200)
            self.assertNotIn("finance", restricted.json)
            self.assertNotIn("finance", restricted.json["sections"])
            report.assert_called_once()

    def test_registration_does_not_query_and_cold_failure_is_private(self):
        from flask import Flask
        import auth

        test_app = Flask(__name__)
        with patch.object(nmd, "collect", side_effect=sqlite3.OperationalError("database path secret")) as load:
            nmd.register(test_app, {"DB_PATH": "unused", "settings": dict, "SESSIONS": {}, "LIVE_STALE_S": 120})
            test_app.test_client().get("/unrelated")
            load.assert_not_called()
            with patch.object(auth, "current", return_value={"id": "TEST", "staff": True}):
                response = test_app.test_client().get(ENDPOINT)
                self.assertEqual(response.status_code, 503)
                self.assertEqual(response.json["state"], "retry")
                self.assertNotIn("secret", response.get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
