"""Offline Hoppie reliability regressions. No live network or production DB."""
from concurrent.futures import ThreadPoolExecutor
import contextlib
import io
import json
import os
import shutil
import subprocess
from contextlib import closing
import pathlib
import sqlite3
import sys
import tempfile
import time
import unittest
from urllib.error import HTTPError
from urllib.parse import parse_qs
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import hoppie
import hoppie_retention


class ProtocolTests(unittest.TestCase):
    def test_commands(self):
        for command in ("REQ LS", "req loadsheet", " REQUEST\nLOADSHEET ", "LS", "LOADSHEET", "REQ LOAD"):
            self.assertTrue(hoppie.is_request(command), command)
        for command in ("LOADSHEET RECEIVED", "THANKS FOR LOADSHEET", "LOADSHEET FINAL", "NOT A LOADSHEET REQUEST", ""):
            self.assertFalse(hoppie.is_request(command), command)

    def test_poll_responses(self):
        self.assertEqual(hoppie.parse_poll("ok"), [])
        self.assertEqual(hoppie.parse_poll("ok {PGI123 telex {REQ LS}}\n{PGI456 telex {REQ LOADSHEET}}"),
                         [("PGI123", "telex", "REQ LS"), ("PGI456", "telex", "REQ LOADSHEET")])
        for response in ("okay", "error {bad logon ABC123}", "ok {broken", "ok {PGI123 telex {REQ LS}} garbage"):
            with self.assertRaises(hoppie.PollError) as exc:
                hoppie.parse_poll(response)
            self.assertNotIn("ABC123", str(exc.exception))

    def test_partial_poll_keeps_complete_neighbors_and_nested_payload(self):
        with self.assertRaisesRegex(hoppie.PollError, "Malformed") as exc:
            hoppie.parse_poll(" OK\n{PGI123 TELEX {TEXT {braces}\n&+% / KEEP}} {broken} {PGI456 telex {REQ LS}}\n")
        self.assertEqual(exc.exception.messages, [("PGI123", "telex", "TEXT {braces}\n&+% / KEEP"), ("PGI456", "telex", "REQ LS")])
        with self.assertRaises(hoppie.PollError) as exc:
            hoppie.parse_poll("ok {PGI123 telex {TEXT {PGI456 telex {REQ LS}}")
        self.assertEqual(exc.exception.messages, [])
        self.assertEqual(hoppie.parse_poll("ok{PGI123 telex {}}"), [("PGI123", "telex", "")])

    def test_https_post_fields_and_relay_outcomes(self):
        with patch("site_mode.staging", return_value=False), patch.object(hoppie._OPENER, "open") as transport:
            transport.side_effect = lambda *_a, **_kw: io.BytesIO(b"ok")
            self.assertEqual(hoppie.poll("ABC123"), [])
            req = transport.call_args.args[0]
            self.assertEqual(req.full_url, hoppie.URL)
            self.assertEqual(req.get_method(), "POST")
            self.assertEqual(transport.call_args.kwargs["timeout"], 15)
            self.assertEqual(parse_qs(req.data.decode(), keep_blank_values=True),
                             {"logon": ["ABC123"], "from": ["PACLD"], "to": ["SERVER"], "type": ["poll"], "packet": [""]})
            self.assertIsNone(hoppie.send("ABC123", "pgi123", "line 1\n&+% {2}", station="PACOPS"))
            form = parse_qs(transport.call_args.args[0].data.decode())
            self.assertEqual((form["from"], form["to"], form["type"], form["packet"]),
                             (["PACOPS"], ["PGI123"], ["telex"], ["line 1\n&+% {2}"]))
            for response, status in ((b"ok {}", "sent"), (b"ok garbage", "unconfirmed"),
                                     (b"error {logon rejected: ABC123}", "failed")):
                transport.side_effect = lambda *_a, **_kw: io.BytesIO(response)
                reason = hoppie.send("ABC123", "PGI123", "TEST")
                self.assertEqual(hoppie.delivery_status(reason), status)
                self.assertNotIn("ABC123", str(reason))
            transport.side_effect = HTTPError(hoppie.URL, 401, "ABC123", {}, io.BytesIO())
            with self.assertRaisesRegex(hoppie.PollError, "logon rejected") as exc:
                hoppie.poll("ABC123")
            self.assertNotIn("ABC123", str(exc.exception))

    def test_oversize_reply_and_staging(self):
        packet = b"ok {PGI123 telex {REQ LS}} " + b" " * hoppie.MAX_REPLY_BYTES
        with patch("site_mode.staging", return_value=False), patch.object(hoppie._OPENER, "open", return_value=io.BytesIO(packet)):
            with self.assertRaisesRegex(hoppie.PollError, "size limit") as exc:
                hoppie.poll("ABC123")
            self.assertEqual(exc.exception.messages, [("PGI123", "telex", "REQ LS")])
        with patch("site_mode.staging", return_value=True), patch.object(hoppie._OPENER, "open") as transport:
            self.assertEqual(hoppie.poll("ABC123"), [])
            self.assertIn("test site", hoppie.send("ABC123", "PGI123", "TEST"))
            transport.assert_not_called()

    def test_transport_failure(self):
        with patch("site_mode.staging", return_value=False), patch.object(hoppie._OPENER, "open", side_effect=TimeoutError):
            with self.assertRaises(hoppie.PollError):
                hoppie.poll("ABC123")
            self.assertIn("unconfirmed", hoppie.send("ABC123", "PGI123", "TEST"))


class InlineThread:
    def __init__(self, target, **_kwargs):
        self.target = target

    def start(self):
        self.target()


class StationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        data = cls.enterClassContext(tempfile.TemporaryDirectory())
        shutil.copy2(ROOT / "data" / "runways.json", data)
        cls.enterClassContext(patch.dict(os.environ, {"PAC_DATA_DIR": data, "PAC_STAGING": "1"}))
        import app
        cls.app = app
        cls.template = pathlib.Path(data) / "clean.sqlite"
        with closing(app.db()) as source, closing(sqlite3.connect(cls.template)) as template:
            source.backup(template)

    def setUp(self):
        self.data = pathlib.Path(self.enterContext(tempfile.TemporaryDirectory()))
        A = self.app
        self.enterContext(patch.object(A, "DATA", self.data))
        db_path = self.data / "logbook.db"
        shutil.copy2(self.template, db_path)
        self.enterContext(patch.object(A, "DB_PATH", db_path))
        self.enterContext(patch.object(A, "SESSIONS", {}))
        self.enterContext(patch.object(A, "_MIGRATED", {db_path: A.database_identity(db_path)}))
        self.enterContext(patch.object(hoppie, "logon", return_value="LOCALCODE"))
        self.send = self.enterContext(patch.object(hoppie, "send", return_value=None))
        self.poll = self.enterContext(patch.object(hoppie, "poll", return_value=[]))
        self.client = A.app.test_client()
        with self.client.session_transaction() as session:
            session["pid"] = "PAC0001"
        with closing(A.db()) as con, con:
            con.execute("UPDATE pilots SET staff=1,password_hash='fixture' WHERE id='PAC0001'")

    def rows(self, query, args=()):
        with closing(self.app.db()) as con:
            return [dict(row) for row in con.execute(query, args)]

    def write(self, sql, args=()):
        with closing(self.app.db()) as con, con:
            con.execute(sql, args)

    def booking(self, pid="PAC0001", *, number="PAC1022", release=True, **fields):
        A = self.app
        mission = A.ROUTES["PAC1022"]
        b = {"aircraft": "B733F", "flight_number": number, "mission": mission, "ofp": None,
             "requested_at": time.time() - 1000, **fields}
        if release:
            b["dispatch"] = A.dispatch.generate(b, A.FLEET, {"name": "Test pilot"})
        A.save_booking(b, pid, notify=False)
        return b

    def prefs(self, callsign="PGI1022", auto=True, pid="PAC0001"):
        self.write("UPDATE pilots SET prefs=? WHERE id=?", (json.dumps({"hoppie_auto": auto, "hoppie_callsign": callsign}), pid))

    def batch(self, *packets, at=None):
        A = self.app
        with closing(A.db()) as con:
            matches = A._hoppie_booking_index(con)
        A._hoppie_store_batch(packets, at if at is not None else time.time(), matches, "LOCALCODE")

    def drain(self):
        with patch.object(self.app.time, "sleep"):
            self.app._hoppie_drain("LOCALCODE")

    def seed_reviews(self, count, received_at):
        with closing(self.app.db()) as con, con:
            con.executemany("""INSERT INTO hoppie_inbox (received_at,sender,kind,body,status,detail,updated_at)
                VALUES (?,'PGI1022','telex','REQ LS','review','Delivery unknown',?)""",
                [(received_at, time.time())] * count)

    def oooi(self, key=None, times=None):
        A = self.app
        with A.app.test_request_context(), patch.object(A.threading, "Thread", InlineThread), patch.object(A.time, "sleep"):
            A.hoppie_oooi({"oooi": times or {"out": time.time() - 900, "off": time.time() - 800}}, key)

    def statuses(self):
        return [r["status"] for r in self.rows("SELECT status FROM hoppie_inbox ORDER BY id")]

    def event_rows(self):
        return self.rows("SELECT * FROM hoppie_oooi ORDER BY booking_at,event DESC")

    def test_whitelist_dedup_and_later_request(self):
        A = self.app
        self.booking(airframe="N123PC")
        req = ("PGI1022", "telex", "REQ LS")
        self.batch(req, req, ("PGI1022", "telex", "LOADSHEET RECEIVED"), ("PGI1022", "progress", "REQ LS"))
        self.drain()
        self.assertEqual(self.statuses(), ["done", "review", "ignored"])
        self.assertEqual(self.send.call_count, 1)
        message = self.send.call_args.args[2]
        self.assertIn("LOADSHEET FINAL", message)
        self.assertRegex(message, r"PGI1022/[0-9]{2}[A-Z]{3} KCVG KCLT")
        self.assertIn("B733 N123PC", message)
        self.assertTrue(all(len(line) <= 24 for line in message.splitlines()))
        self.assertEqual(A.load_booking("PAC0001")["uplinks"][-1]["hoppie"], "sent")
        self.batch(req)
        self.drain()
        self.assertEqual(self.send.call_count, 2)
        self.assertEqual(A.load_booking("PAC0001")["hoppie_edno"], 2)

    def test_override_and_ambiguity_include_booking_without_release(self):
        self.booking()
        self.prefs(" pgi-333 ")
        self.write("INSERT INTO pilots(id,name,status) VALUES ('PAC0002','Second test pilot','Active')")
        self.booking("PAC0002", number="PAC333", release=False)
        self.batch(("PGI333", "telex", "REQ LS"))
        self.drain()
        self.send.assert_not_called()
        self.assertEqual(self.statuses(), ["ignored"])
        self.prefs("OTHER99", pid="PAC0002")
        self.batch(("PGI333", "telex", "REQ LS"))
        self.drain()
        self.assertEqual(self.send.call_args.args[1], "PGI333")
        self.batch(("PGI333", "telex", "REQ LS"))
        self.prefs("NEW888")
        self.drain()
        self.assertEqual(self.send.call_count, 1)

    def test_unknown_callsign_gets_only_the_generic_advisory(self):
        request = ("PGI9999", "telex", "REQ LS")
        self.batch(request, request)
        self.drain()
        self.assertEqual(self.statuses(), ["done"])
        self.send.assert_called_once()
        self.assertIn("NO PAC FLIGHT FOUND", self.send.call_args.args[2])
        self.assertNotIn("LOADSHEET FINAL", self.send.call_args.args[2])

    def test_overlapping_automatic_loadsheet_jobs_issue_one_startup_edition(self):
        A = self.app
        self.prefs()
        b = self.booking()
        workers = []

        class DeferredThread(InlineThread):
            def start(self):
                workers.append(self.target)

        with patch.object(A.threading, "Thread", DeferredThread):
            A.hoppie_auto_send(b, "PAC0001")
            A.hoppie_auto_send(b, "PAC0001")
        self.assertEqual(len(workers), 2)
        for job in workers:
            job()
        self.send.assert_called_once()
        self.assertEqual(A.load_booking("PAC0001")["hoppie_edno"], 1)
        with patch.object(A.threading, "Thread", InlineThread):
            A.hoppie_auto_send(A.load_booking("PAC0001"), "PAC0001")
        self.assertEqual(self.send.call_count, 2)
        self.assertEqual(A.load_booking("PAC0001")["hoppie_edno"], 2)

    def test_missing_release_later_booking_cancellation_and_replacement(self):
        A = self.app
        req = ("PGI1022", "telex", "REQ LS")
        self.batch(req)
        self.booking(requested_at=time.time() + 1)
        self.drain()
        self.booking(release=False)
        self.batch(req)
        self.booking()
        self.batch(req, at=time.time() - 2000)
        self.batch(req)
        self.assertTrue(A.cancel_saved_booking("PAC0001"))
        self.drain()
        self.booking()
        self.batch(req)
        replacement = self.booking(requested_at=time.time() - 600)
        self.drain()
        self.send.assert_not_called()
        self.assertEqual(self.statuses(), ["ignored"] * 5)
        self.assertEqual(A.load_booking("PAC0001")["requested_at"], replacement["requested_at"])
        self.assertNotIn("uplinks", A.load_booking("PAC0001"))

    def test_cancellation_or_replacement_during_loadsheet_computation(self):
        A = self.app
        original = A.dispatch.paperwork
        for replace in (False, True):
            self.booking()
            self.batch(("PGI1022", "telex", "REQ LS"))

            def change(*args, **kwargs):
                result = original(*args, **kwargs)
                A.cancel_saved_booking("PAC0001")
                if replace:
                    self.booking(requested_at=time.time())
                return result

            with patch.object(A.dispatch, "paperwork", side_effect=change):
                self.drain()
        self.send.assert_not_called()
        self.assertEqual(self.statuses(), ["ignored", "ignored"])

    def test_partial_poll_recovery_and_paced_ownership(self):
        A = self.app
        self.booking()
        self.poll.side_effect = hoppie.PollError("Malformed Hoppie poll response", [("PGI1022", "telex", "REQ LS")])
        with hoppie.station_lock(self.data) as owner:
            self.assertTrue(owner)
            self.assertEqual(subprocess.run([sys.executable, "-c",
                "import hoppie,sys\nwith hoppie.station_lock(sys.argv[1]) as got: sys.exit(int(got))", str(self.data)],
                cwd=ROOT, timeout=10).returncode, 0)
            A._hoppie_poll_cycle("LOCALCODE")
            self.poll.assert_not_called()
        with patch.object(A.time, "sleep"):
            A._hoppie_poll_cycle("LOCALCODE")
            A._hoppie_poll_cycle("LOCALCODE")
        self.assertEqual(self.poll.call_count, 1)
        self.assertEqual(self.send.call_count, 1)
        self.assertEqual(self.statuses(), ["done", "ignored"])

    def test_pending_resume_interrupted_claim_failure_isolation_and_retention(self):
        A = self.app
        self.booking()
        self.batch(("PGI1022", "telex", "REQ LS"))
        claim = A._hoppie_claim()
        self.write("UPDATE hoppie_inbox SET updated_at=? WHERE id=?", (time.time() - 301, claim["id"]))
        self.batch(("PGI1022", "telex", "LS"), ("PGI1022", "telex", "LOADSHEET"), ("PGI1022", "telex", "REQ LOAD"))
        self.send.side_effect = [RuntimeError("LOCALCODE"), None, None]
        with patch.object(A.time, "sleep"):
            A._hoppie_poll_cycle("LOCALCODE")
        self.assertEqual(self.statuses(), ["review", "review", "done", "done"])
        self.assertEqual(self.send.call_count, 3)
        self.assertNotIn("LOCALCODE", str(self.rows("SELECT detail FROM hoppie_inbox")))
        self.write("UPDATE hoppie_inbox SET updated_at=?", (time.time() - 8 * 86400,))
        with closing(A.db()) as con, con:
            A._hoppie_prune(con, time.time())
        self.assertEqual(self.statuses(), ["review", "review"])
        self.assertEqual(self.poll.call_count, 1)

    def test_review_backlog_keeps_polling_and_throttles_warnings_across_restart(self):
        A = self.app
        now = time.time()
        self.booking()
        self.seed_reviews(hoppie_retention.REVIEW_WARNING, now - 10)
        self.poll.return_value = [("PGI1022", "telex", "REQ LS")]
        with patch.object(A.time, "sleep"), patch.object(A.app.logger, "warning") as warning:
            with patch.object(A.time, "time", return_value=now):
                A._hoppie_poll_cycle("LOCALCODE")
            self.poll.assert_called_once()
            self.send.assert_called_once()
            self.assertEqual(self.statuses()[-1], "done")
            warning.assert_called_once_with("Hoppie %s inbox has %d unresolved receipts", "PACLD", 256)
            self.poll.return_value = []
            A.SESSIONS.clear()
            with patch.object(A, "_MIGRATED", {}), patch.object(A.time, "time", return_value=now + 60):
                A._hoppie_poll_cycle("LOCALCODE")
            self.assertEqual(self.poll.call_count, 2)
            self.assertEqual(warning.call_count, 1)
            with patch.object(A.time, "time", return_value=now + hoppie_retention.WARNING_INTERVAL):
                A._hoppie_poll_cycle("LOCALCODE")
            self.assertEqual(self.poll.call_count, 3)
            self.assertEqual(warning.call_count, 2)
        self.send.assert_called_once()

    def test_seven_day_review_expiry_preserves_uncertainty_and_never_relays(self):
        A = self.app
        now = time.time()
        self.seed_reviews(1, now - hoppie_retention.REVIEW_AGE)
        self.seed_reviews(1, now - hoppie_retention.REVIEW_AGE + 1)
        self.write("INSERT INTO hoppie_oooi VALUES ('PAC0001',10,'off','uplink','unconfirmed','Delivery unknown',?)",
                   (now - 60 * 86400,))
        with patch.object(A.time, "time", return_value=now):
            A._hoppie_poll_cycle("LOCALCODE")
        archived, recent = self.rows("SELECT status,detail,updated_at FROM hoppie_inbox ORDER BY id")
        self.assertEqual((archived["status"], archived["updated_at"]), ("ignored", now))
        self.assertIn(hoppie_retention.AGED_OUT, archived["detail"])
        self.assertIn("Delivery unknown", archived["detail"])
        self.assertEqual(recent["status"], "review")
        self.assertEqual(self.rows("SELECT status FROM hoppie_oooi"), [{"status": "unconfirmed"}])
        self.send.assert_not_called()

    def test_inbound_retention_caps_review_and_terminal_rows_under_repeated_load(self):
        A = self.app
        now = time.time()
        with patch.object(A, "HOPPIE_TERMINAL_LIMIT", 10):
            for cycle in range(3):
                self.seed_reviews(hoppie_retention.REVIEW_CAPACITY + 20, now + cycle)
                with closing(A.db()) as con, con:
                    A._hoppie_prune(con, now + cycle)
                resolved = self.rows("SELECT status,COUNT(*) AS n FROM hoppie_inbox GROUP BY status ORDER BY status")
                self.assertEqual(resolved, [{"status": "ignored", "n": 10},
                                            {"status": "review", "n": hoppie_retention.REVIEW_CAPACITY}])
        retained = self.rows("SELECT status,detail,received_at FROM hoppie_inbox ORDER BY id DESC")
        self.assertEqual(retained[0]["received_at"], now + 2)
        self.assertTrue(all(hoppie_retention.CAPACITY_EXCEEDED in r["detail"] for r in retained[-10:]))
        self.send.assert_not_called()

    def test_atomic_insert_failure_closes_db_and_creates_no_replies(self):
        A = self.app
        self.booking()
        self.write("""CREATE TRIGGER fail_inbox BEFORE INSERT ON hoppie_inbox WHEN NEW.body='LS'
                      BEGIN SELECT RAISE(ABORT,'injected'); END""")
        self.poll.return_value = [("PGI1022", "telex", "REQ LS"), ("PGI1022", "telex", "LS")]
        with contextlib.redirect_stdout(io.StringIO()) as log:
            A._hoppie_poll_cycle("LOCALCODE")
        self.assertIn("retrieved batch could not be journaled", log.getvalue().lower())
        self.assertEqual(self.statuses(), [])
        self.send.assert_not_called()
        self.write("DROP TRIGGER fail_inbox")

    def test_atomic_claims_and_conservative_legacy_migration(self):
        A = self.app
        self.booking()
        self.batch(("PGI1022", "telex", "REQ LS"))
        with ThreadPoolExecutor(2) as pool:
            claims = list(pool.map(lambda _: A._hoppie_claim(), range(2)))
        self.assertEqual(sum(c is not None for c in claims), 1)
        with closing(sqlite3.connect(":memory:")) as con, con:
            con.execute("CREATE TABLE hoppie_inbox(id INTEGER PRIMARY KEY, received_at REAL,sender TEXT,kind TEXT,body TEXT,status TEXT,detail TEXT,updated_at REAL)")
            con.execute("INSERT INTO hoppie_inbox VALUES (1,1,'PGI1022','telex','REQ LS','pending',NULL,1)")
            A._hoppie_inbox_init(con)
            A._hoppie_inbox_init(con)
            self.assertEqual(con.execute("SELECT status FROM hoppie_inbox").fetchone()[0], "review")

    def test_oooi_accepted_failed_uncertain_and_restarts(self):
        A = self.app
        self.prefs()
        for reason, state in ((None, "sent"), ("Hoppie refused the request.", "failed"),
                              (hoppie.UNCONFIRMED + " (connection failure).", "unconfirmed")):
            self.send.reset_mock()
            self.send.return_value = reason
            key = self.booking()["requested_at"]
            self.oooi(key)
            self.oooi(key)
            A.SESSIONS.clear()
            self.oooi(key)
            self.assertEqual(self.send.call_count, 1)
            self.assertEqual(self.send.call_args.kwargs, {"station": "PACOPS"})
            row = self.event_rows()[-1]
            booking = A.load_booking("PAC0001")
            self.assertEqual((row["status"], row["detail"]), (state, reason))
            self.assertEqual(booking["uplinks"][-1]["id"], row["uplink_id"])
            self.assertEqual(booking["uplinks"][-1]["hoppie"], reason or "sent")
            self.assertEqual("off" in (booking.get("ops_sent") or {}), state == "sent")

    def test_legacy_and_printer_off_and_in_are_independent(self):
        A = self.app
        self.prefs(auto=False)
        self.booking(ops_sent={"off": time.time()})
        times = {"out": time.time() - 900, "off": time.time() - 800, "on": time.time() - 100, "in": time.time()}
        self.oooi(times=times)
        old = A.load_booking("PAC0001")
        self.assertEqual([item["title"] for item in old["uplinks"]], ["IN REPORT ACK"])
        self.assertIsNone(old["uplinks"][0]["hoppie"])
        self.booking()
        self.oooi(times=times)
        self.assertEqual([item["title"] for item in A.load_booking("PAC0001")["uplinks"]], ["OFF REPORT ACK", "IN REPORT ACK"])
        self.send.assert_not_called()

    def test_oooi_late_result_never_overwrites_replacement(self):
        A = self.app
        self.prefs()
        key = self.booking()["requested_at"]
        replacement_at = time.time()

        def send(*_args, **_kwargs):
            self.booking(requested_at=replacement_at, release_start={"at": replacement_at})
            return None

        self.send.side_effect = send
        self.oooi(key)
        self.oooi(key)   # An old telemetry packet still carries the original key.
        latest = A.load_booking("PAC0001")
        self.assertEqual(latest["requested_at"], replacement_at)
        self.assertNotIn("uplinks", latest)
        self.assertEqual(self.send.call_count, 1)
        self.assertEqual((self.event_rows()[0]["booking_at"], self.event_rows()[0]["status"]), (key, "sent"))

    def test_oooi_concurrent_telemetry_and_metadata_changes(self):
        A = self.app
        self.prefs()
        key = self.booking()["requested_at"]

        def send(*_args, **_kwargs):
            latest = A.load_booking("PAC0001")
            latest["mission"]["title"] = "Newer dispatch revision"
            A.update_booking(latest, "PAC0001", notify=False)
            return None

        self.send.side_effect = send
        times = {"oooi": {"out": time.time() - 720, "off": time.time() - 600}}

        def telemetry(_):
            with A.app.test_request_context():
                A.hoppie_oooi(times, key)

        with ThreadPoolExecutor(2) as pool:
            list(pool.map(telemetry, (1, 2)))
        for _ in range(50):
            if self.event_rows()[0]["status"] == "sent":
                break
            time.sleep(0.02)
        self.assertEqual(self.send.call_count, 1)
        self.assertEqual(A.load_booking("PAC0001")["mission"]["title"], "Newer dispatch revision")
        self.assertEqual(self.event_rows()[0]["status"], "sent")

    def test_oooi_result_write_failure_stays_unconfirmed(self):
        A = self.app
        self.prefs()
        key = self.booking()["requested_at"]
        with patch.object(A, "_hoppie_oooi_result", side_effect=sqlite3.OperationalError("LOCALCODE")), contextlib.redirect_stdout(io.StringIO()) as log:
            self.oooi(key)
        self.oooi(key)
        self.assertNotIn("LOCALCODE", log.getvalue())
        self.assertEqual(self.event_rows()[0]["status"], "unconfirmed")
        self.assertEqual(self.send.call_count, 1)

    def test_oooi_write_failure_does_not_interrupt_legacy_acars_telemetry(self):
        A = self.app
        b = self.booking(release=False)
        A.SESSIONS["PAC0001"] = dict(A.SESSION_BLANK, remote={"source": "MSFS", "requested_at": b["requested_at"]})
        body = {"status": {"oooi": {"off": time.time() - 600}}}
        self.write("CREATE TRIGGER fail_event BEFORE INSERT ON hoppie_oooi BEGIN SELECT RAISE(ABORT,'injected'); END")
        response = self.client.post("/api/acars/app/live", json=body)
        self.assertTrue(response.json["ok"])
        self.assertEqual(self.event_rows(), [])
        self.assertNotIn("ops_issued", A.load_booking("PAC0001"))
        self.write("DROP TRIGGER fail_event")
        self.assertEqual(self.client.post("/api/acars/app/live", json={**body, "requested_at": b["requested_at"] - 5}).status_code, 409)
        self.assertTrue(self.client.post("/api/acars/app/live", json=body).json["ok"])
        self.assertEqual(self.event_rows()[0]["status"], "printer")

    def test_ack_does_not_block_filing_and_late_result_survives(self):
        A = self.app
        from flightgen import fly
        from tracker import FlightRecorder
        b = self.booking(release=False)
        self.prefs()
        rec = FlightRecorder(b)
        runways = A.analysis.runways(ROOT / "data")
        for sample in fly("KCVG", runways["KCVG"][0][0], "KCLT", runways["KCLT"][0][0]):
            rec.update(sample)
        A.SESSIONS["PAC0001"] = dict(A.SESSION_BLANK, recorder=rec)
        original = A.build_pirep
        workers = []

        class DeferredThread(InlineThread):
            def start(self):
                workers.append(self.target)

        def build(*args):
            p = original(*args)
            A.hoppie_oooi({"oooi": {"off": time.time() - 600}}, b["requested_at"])
            return p

        with patch.object(A, "build_pirep", side_effect=build), patch.object(A.threading, "Thread", DeferredThread):
            response = self.client.post("/api/pirep", json={})
        self.assertEqual(response.status_code, 200, response.json)
        event = self.event_rows()[0]
        self.assertEqual(event["status"], "unconfirmed")
        self.assertIsNone(A.load_booking("PAC0001"))
        self.assertEqual(len(workers), 1)
        # Simulate an accepted relay whose result arrived after the filing transaction.
        A._hoppie_oooi_result("PAC0001", b["requested_at"], "off", event["uplink_id"], None)
        self.assertEqual(self.event_rows()[0]["status"], "sent")
        self.assertEqual(self.rows("SELECT status FROM hoppie_outbound WHERE id=?", (event["uplink_id"],))[0]["status"], "sent")
        self.assertIsNone(A.load_booking("PAC0001"))
        self.send.assert_not_called()


if __name__ == "__main__":
    unittest.main()
