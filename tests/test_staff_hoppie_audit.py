"""Communications Center requests against real PAC auth, isolated SQLite and mocked Hoppie."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile
from threading import Event
import time
import unittest
from unittest.mock import patch
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import hoppie
import hoppie_retention
import staff_hoppie


class CenterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        data = cls.enterClassContext(tempfile.TemporaryDirectory())
        shutil.copy2(ROOT / "data" / "runways.json", data)
        cls.enterClassContext(patch.dict(os.environ, {"PAC_DATA_DIR": data, "PAC_STAGING": "1"}))
        import app
        cls.A = app
        cls.template = Path(data) / "template.db"
        with closing(app.db()) as con, closing(sqlite3.connect(cls.template)) as copy:
            con.backup(copy)

    def setUp(self):
        self.data = Path(self.enterContext(tempfile.TemporaryDirectory()))
        db_path = self.data / "logbook.db"
        shutil.copy2(self.template, db_path)
        A = self.A
        self.enterContext(patch.object(A, "DB_PATH", db_path))
        self.enterContext(patch.object(A, "DATA", self.data))
        self.enterContext(patch.object(A, "_MIGRATED", {}))
        self.enterContext(patch.object(hoppie, "logon", return_value="FIXTURECODE"))
        self.send = self.enterContext(patch.object(hoppie, "send", return_value=None))
        self.poll = self.enterContext(patch.object(hoppie, "poll", return_value=[]))
        self.staging = self.enterContext(patch("site_mode.staging", return_value=False))
        with closing(A.db()) as con, con:
            import company
            company.migrate(con)
            con.execute("UPDATE pilots SET staff=1,password_hash='fixture' WHERE id='PAC0001'")
            con.executemany("INSERT INTO pilots(id,name,status,password_hash) VALUES (?,?,'Active','fixture')",
                            [("PAC0002", "Ordinary pilot"), ("PAC0003", "Operations Director"),
                             ("PAC0004", "Dispatch pilot"), ("PAC0005", "Non-CEO Staff")])
            con.execute("UPDATE pilots SET staff=1 WHERE id='PAC0005'")
            company.assign(con, "PAC0003", "dir_ops", "Test scope")
        self.client, self.csrf = self.login()

    def login(self, pid="PAC0001"):
        c = self.A.app.test_client()
        if pid:
            with c.session_transaction() as session:
                session["pid"] = pid
                session["hoppie_csrf_scope"] = uuid4().hex
        r = c.get("/api/staff/hoppie/stations")
        return c, (r.json or {}).get("csrf_token")

    def post(self, route, payload, *, client=None, csrf=None):
        return (client or self.client).post("/api/staff/hoppie/" + route, json=payload,
                                          headers={"X-Hoppie-CSRF": csrf or self.csrf})

    def read(self, **filters):
        r = self.client.get("/api/staff/hoppie/audit", query_string=filters)
        self.assertEqual(r.status_code, 200, r.json)
        self.assertIn("no-store", r.headers["Cache-Control"])
        return r.json

    def rows(self, sql, args=()):
        with closing(self.A.db()) as con:
            return [dict(r) for r in con.execute(sql, args)]

    def update(self, sql, args=()):
        with closing(self.A.db()) as con, con:
            con.execute(sql, args)

    def batch(self, messages, *, station="PACLD", bindings=None):
        self.A._hoppie_store_batch(messages, time.time(), bindings or {}, "FIXTURECODE", station)

    def packet(self, **changes):
        return dict(station="PACLD", recipient="PGI402", message="CONTACT DISPATCH ON ARRIVAL.",
                    request_id=uuid4().hex, confirmed=True) | changes

    def dispatcher(self):
        self.assertEqual(self.role("dispatcher").status_code, 200)
        client, token = self.login("PAC0004")
        self.assertIsNotNone(token)
        return client, token

    def role(self, role, *, pid="PAC0004", remove=False):
        csrf = self.client.get("/api/staff/roles").json["csrf_token"]
        return self.client.post("/api/staff/roles", headers={"X-Role-CSRF": csrf},
                                json={"pilot_id": pid, "role": role, "remove": remove})

    def make_flight(self, pid, flight_number="PAC402", **fields):
        booking = dict(requested_at=time.time(), flight_number=flight_number, **fields)
        with closing(self.A.db()) as con, con:
            con.execute("BEGIN IMMEDIATE")
            self.A.persist_booking(con, booking, pid)
        return booking["requested_at"]

    def preview_flight(self, pilot_id, booking_at, **fields):
        draft = self.packet(pilot_id=pilot_id, booking_at=booking_at, transport="auto") | fields
        result = self.post("preview", draft)
        self.assertEqual(result.status_code, 200, result.json)
        return draft | {"route": result.json["route"]}

    def test_booking_preference_is_captured_and_explicit_override_is_scoped(self):
        pilot, _ = self.login("PAC0002")
        url = "/api/profile/communications"
        self.assertEqual(pilot.get(url).json["preference"], "native")
        first = self.make_flight("PAC0002")
        self.assertEqual(pilot.post(url, json=dict(scope="pilot", transport="hoppie")).status_code, 200)
        self.assertEqual(pilot.get(url).json["flight"]["effective"], "native")
        second = self.make_flight("PAC0002")
        self.assertEqual(pilot.get(url).json["flight"]["effective"], "hoppie")
        self.assertEqual(pilot.post(url, json=dict(scope="flight", booking_at=first, transport="native")).status_code, 409)
        update = pilot.post(url, json=dict(scope="flight", booking_at=second, transport="native"))
        self.assertEqual(update.json["flight"]["effective"], "native")
        self.assertEqual(pilot.post(url, json=dict(scope="flight", booking_at=second, transport=None)).json["flight"]["effective"], "hoppie")
        self.assertEqual(pilot.post(url, json=dict(scope="pilot", transport="invalid")).status_code, 400)
        listing = self.client.get("/api/staff/hoppie/flights").json["flights"]
        self.assertEqual((listing[0]["effective_preference"], listing[0]["native_tracking"]), ("hoppie", "offline"))
        self.assertEqual(pilot.get("/api/staff/hoppie/flights").status_code, 403)
        self.assertEqual(pilot.get("/api/staff/hoppie/audit?source=all").status_code, 403)

    def test_native_is_idempotent_booking_pinned_and_visible_in_legacy_hello(self):
        first = self.make_flight("PAC0002")
        self.make_flight("PAC0003")  # Same public flight number and callsign.
        draft = self.preview_flight("PAC0002", first)
        self.assertEqual(draft["route"]["transport"], "native")
        outcome = self.post("send", draft)
        self.assertEqual(outcome.status_code, 200, outcome.json)
        ref = outcome.json["id"]
        self.assertEqual(self.post("send", draft).json["id"], ref)
        self.assertEqual(self.post("send", draft | {"message": "DIFFERENT"}).status_code, 409)
        pilot, _ = self.login("PAC0002")
        other, _ = self.login("PAC0003")
        self.assertEqual(pilot.get("/api/acars/app/hello").json["booking"]["uplinks"][0]["id"], ref)
        self.assertNotIn("uplinks", other.get("/api/acars/app/hello").json["booking"])
        self.make_flight("PAC0002")
        self.assertNotIn("uplinks", pilot.get("/api/acars/app/hello").json["booking"])
        self.assertEqual(self.post("send", draft | {"request_id": uuid4().hex}).status_code, 409)
        row = self.read(source="all", transport="native")["rows"][0]
        self.assertEqual((row["ref"], row["actor"], row["status"]), (ref, "PAC0001", "available"))
        self.send.assert_not_called()

    def test_structured_pilot_messages_use_booking_data_and_queue_human_assistance(self):
        mission = {"origin": {"icao": "KCVG"}, "destination": {"icao": "KCLT"}}
        key = self.make_flight("PAC0002", mission=mission, dep_stand={"icao": "KCVG", "stand": "P3"},
                               arr_stand={"icao": "KCLT", "stand": "C4"}, release_edition=3,
                               dispatch={"weights": {"payload_lbs": 24500, "zfw_lbs": 112000}},
                               ofp={"block_fuel_lbs": 25500})
        self.update("INSERT INTO news(time,kind,title,body,important,expires) VALUES (?,?,?,?,?,?)",
                    (time.time(), "notam", "KCVG ramp works", "", 0, time.time() + 300))
        self.update("INSERT INTO news(time,kind,title,body,important,expires) VALUES (?,?,?,?,?,?)",
                    (time.time() - 3600, "notam", "EXPIRED FIXTURE", "", 1, time.time() - 60))
        pilot, _ = self.login("PAC0002")
        endpoint = "/api/acars/app/company"
        out = []
        sent = time.time() - 90
        for kind, fields, response in (
            ("position", {"position": {"lat": 39.02, "lon": -84.66, "alt_ft": 21000}}, "POSITION REPORT RECORDED"),
            ("revised_eta", {"eta": "2030"}, "KCLT 2030Z"),
            ("loadsheet", {}, "LOADED PAYLOAD 24,500 LB"),
            ("release", {}, "DISPATCH RELEASE EDNO 3 SIGNATURE REQUIRED"),
            ("departure_stand", {}, "KCVG P3. VERIFY LOCAL AVAILABILITY"),
            ("arrival_stand", {}, "KCLT C4. VERIFY LOCAL AVAILABILITY"),
            ("notams", {}, "KCVG ramp works"),
            ("reroute", {"route": "DCT SHB", "text": "Request reroute around reported weather"}, None),
            ("dispatch", {"text": "Request dispatcher assistance"}, None),
            ("ground_handling", {"service": "equipment"}, None),
            ("crew", {"service": "both"}, None),
            ("fuel_uplift", {"pounds": "12000"}, None),
            ("cargo_discrepancy", {"issue": "documentation", "reference": "PMC12345", "text": "ULD label differs from dispatch"}, None),
            ("text", {"text": "a" * 500}, None),
        ):
            payload = {"type": kind, "booking_at": key, "request_id": uuid4().hex, "sent_at": sent, **fields}
            result = pilot.post(endpoint, json=payload)
            self.assertEqual(result.status_code, 200, result.json)
            self.assertEqual(result.json["status"], "processed" if response else "review")
            self.assertTrue(pilot.post(endpoint, json=payload).json["duplicate"])
            if response:
                out.append(response)
        attention = {row["kind"] for row in self.read(source="inbox", attention="1")["rows"]}
        self.assertEqual(attention, {"reroute", "dispatch", "ground_handling", "crew", "fuel_uplift", "cargo_discrepancy", "text"})
        entries = {row["kind"]: row["body"] for row in self.read(source="inbox", attention="1")["rows"]}
        self.assertIn("PROPOSED ROUTE DCT SHB", entries["reroute"])
        self.assertIn("DOCUMENTATION · PMC12345", entries["cargo_discrepancy"])
        texts = [entry["text"] for entry in self.A.load_booking("PAC0002")["uplinks"]]
        self.assertEqual(len(texts), len(out))
        self.assertTrue(all(fragment in message for fragment, message in zip(out, texts)), texts)
        self.assertNotIn("EXPIRED FIXTURE", texts[-1])
        self.assertEqual(self.rows("SELECT at,body FROM native_communications WHERE kind='text'")[0],
                         {"at": sent, "body": "MSG  " + "a" * 500})
        self.assertEqual(pilot.post(endpoint, json={"type": "text", "booking_at": key, "request_id": uuid4().hex,
                                                  "text": "a" * 501}).status_code, 400)
        self.assertFalse(self.A.session("PAC0002").get("remote"))

    def test_templates_and_native_acknowledgments_are_distinct_and_booking_scoped(self):
        key = self.make_flight("PAC0002")
        other_key = self.make_flight("PAC0003")  # same flight number and callsign
        dispatched, csrf = self.dispatcher()
        options = dict(name="Ramp update", body="Contact OCC before arrival", priority="urgent", response_requested=True)
        template = self.post("templates", options, client=dispatched, csrf=csrf)
        self.assertEqual(template.status_code, 200, template.json)
        saved = template.json["template"]
        self.assertEqual(dispatched.get("/api/staff/hoppie/templates").json["templates"][0], saved)
        self.assertEqual(self.post("templates", {**saved, "body": "New ramp instruction"}, client=dispatched, csrf=csrf).status_code, 200)
        self.assertEqual(self.post("templates", saved, client=dispatched, csrf=csrf).status_code, 409)
        pilot, pilot_csrf = self.login("PAC0002")
        self.assertEqual(self.post("templates", options, client=pilot, csrf=pilot_csrf).status_code, 403)
        draft = self.preview_flight("PAC0002", key, priority="urgent", response_requested=True)
        staff = self.post("send", draft)
        self.assertEqual(staff.status_code, 200, staff.json)
        original = staff.json["id"]
        endpoint = "/api/acars/app/company"
        other, _ = self.login("PAC0003")
        payload = {"type": "reply", "booking_at": key, "request_id": uuid4().hex, "reply_to": original,
                   "quick": "wilco", "text": "Ready shortly."}
        ack = {"booking_at": key, "event": "received", "ids": [original], "at": time.time() - 90}
        self.assertEqual(other.post(endpoint, json={**ack, "booking_at": other_key}).status_code, 409)
        self.assertEqual(other.post(endpoint, json={**payload, "booking_at": other_key}).status_code, 409)
        self.assertEqual(pilot.post(endpoint, json=ack).status_code, 200)
        fields = "SELECT at,received_at,read_at FROM native_communications WHERE id=?"
        received = self.rows(fields, (original,))[0]
        self.assertEqual(received["received_at"], received["at"])
        self.assertIsNone(received["read_at"])
        self.assertEqual(pilot.post(endpoint, json=ack).status_code, 200)
        self.assertEqual(self.rows(fields, (original,))[0], received)
        self.assertEqual(pilot.post(endpoint, json={**ack, "event": "read", "at": time.time()}).status_code, 200)

        def send_as(pid, body):
            peer, _ = self.login(pid)
            return peer.post(endpoint, json=body)

        # The same request sent twice concurrently is journaled once. The other pilot can use the same request ID.
        with ThreadPoolExecutor(max_workers=3) as pool:
            jobs = [pool.submit(send_as, "PAC0002", payload) for _ in range(2)]
            jobs.append(pool.submit(send_as, "PAC0003", {"type": "text", "booking_at": other_key,
                                                         "request_id": payload["request_id"], "text": "Other flight"}))
            results = [job.result() for job in jobs]
        self.assertTrue(all(item.status_code == 200 for item in results), [item.json for item in results])
        self.assertEqual(results[0].json["id"], results[1].json["id"])
        self.assertNotEqual(results[0].json["id"], results[2].json["id"])
        rows = self.read(source="all", transport="native")["rows"]
        message = next(row for row in rows if row["ref"] == original)
        self.assertEqual((message["priority"], message["response_requested"], message["status"]), ("urgent", 1, "available"))
        self.assertTrue(message["read_at"] >= message["received_at"])
        self.assertIsNone(message["reviewed_at"])
        reply = next(row for row in rows if row["kind"] == "reply")
        self.assertEqual((reply["reply_to"], reply["booking_at"], reply["pilot_id"]), (f"native:{original}", key, "PAC0002"))
        self.assertEqual(reply["body"], "REPLY  WILCO Ready shortly.")
        changed = {**payload, "text": "Changed retry"}
        self.assertEqual(pilot.post(endpoint, json=changed).status_code, 409)
        replacement = self.make_flight("PAC0002")
        self.assertEqual(pilot.post(endpoint, json={**changed, "request_id": uuid4().hex}).status_code, 409)
        self.assertEqual(pilot.post(endpoint, json={**changed, "booking_at": replacement, "request_id": uuid4().hex}).status_code, 409)
        self.assertEqual(pilot.post(endpoint, json=ack).status_code, 409)
        self.assertNotIn("uplinks", self.A.load_booking("PAC0002"))

    def test_legacy_loadsheet_remains_a_loadsheet_and_cannot_receive_telex_ack(self):
        import communications

        key = self.make_flight("PAC0002")
        pilot, _ = self.login("PAC0002")
        booking = self.A.load_booking("PAC0002")
        entry = {"id": uuid4().hex, "at": time.time(), "kind": "loadsheet", "text": "LOADSHEET FIXTURE", "from": "PACLD"}
        with closing(self.A.db()) as con, con:
            communications.insert(con, booking, "PAC0002", entry, direction="out", origin="automated", status="available")
            communications.append_uplink(booking, entry)
            con.execute("UPDATE bookings SET data=? WHERE pilot_id=?", (json.dumps(booking), "PAC0002"))
        uplinks = pilot.get("/api/acars/app/hello").json["booking"]["uplinks"]
        self.assertEqual(uplinks, [entry])
        self.assertEqual(pilot.post("/api/acars/app/company", json={"booking_at": key, "event": "read",
                                                                 "ids": [entry["id"]]}).status_code, 409)

    def test_hoppie_auto_routing_requires_unique_current_association_and_review(self):
        pilot, _ = self.login("PAC0002")
        pilot.post("/api/profile/communications", json=dict(scope="pilot", transport="hoppie"))
        first = self.make_flight("PAC0002")
        original = self.preview_flight("PAC0002", first)
        self.assertEqual(original["route"]["transport"], "hoppie")
        self.make_flight("PAC0003")
        self.assertEqual(self.post("send", original).status_code, 409)
        self.send.assert_not_called()
        self.update("DELETE FROM bookings WHERE pilot_id='PAC0003'")
        self.send.return_value = hoppie.UNCONFIRMED
        self.assertEqual(self.post("send", original).json["status"], "unconfirmed")
        self.assertTrue(self.post("send", original).json["duplicate"])
        self.assertNotIn("uplinks", self.A.load_booking("PAC0002"))
        explicit = self.preview_flight("PAC0002", first, transport="native")
        self.assertEqual(self.post("send", explicit | {"request_id": original["request_id"]}).status_code, 409)
        self.assertEqual(self.post("send", explicit).json["status"], "available")
        self.assertEqual(self.send.call_count, 1)
        self.assertEqual({r["transport"] for r in self.read(source="all")["rows"]}, {"native", "hoppie"})

    def test_recorder_sync_replay_and_replies_use_originating_transport(self):
        from contextlib import nullcontext
        import acars_core
        import communications
        from tracker import FlightRecorder

        self.enterContext(patch.object(self.A, "SESSIONS", {}))
        pilot, _ = self.login("PAC0002")
        pilot.post("/api/profile/communications", json=dict(scope="pilot", transport="hoppie"))
        origin, dest = {"icao": "KCVG", "lat": 39, "lon": -84}, {"icao": "KCLT", "lat": 35, "lon": -81}
        key = self.make_flight("PAC0002", mission=dict(origin=origin, destination=dest, soc={"id": "dated-test"}), asset_id="test-asset")
        self.A.session("PAC0002")["remote"] = {"requested_at": key}
        booking = self.A.load_booking("PAC0002")
        rec = FlightRecorder(dict(booking))

        class ImmediateReply:
            def __init__(self, delay, fn):
                self.fn = fn

            def start(self):
                self.fn()

        with patch.object(acars_core.threading, "Timer", ImmediateReply):
            for _ in range(2):
                self.assertIsNone(acars_core.handle_message(rec, nullcontext(), {"type": "text", "text": "Thanks"}, {}))
        rec = FlightRecorder.from_export(booking, json.loads(json.dumps(rec.export())))
        batch = rec.communications_pending
        self.assertEqual(len({m["id"] for m in batch}), 4)
        packet = {"status": {}, "requested_at": key, "communications": batch}
        live = "/api/acars/app/live"
        with patch.object(communications, "sync_recorder", side_effect=sqlite3.OperationalError):
            rejected = pilot.post(live, json=packet)
        self.assertEqual(rejected.status_code, 200)
        self.assertEqual(rejected.json["communications_saved"], [])
        self.assertEqual(len(pilot.post(live, json=packet).json["communications_saved"]), 4)
        self.assertEqual(len(pilot.post(live, json=packet).json["communications_saved"]), 4)
        rows = self.read(source="all", transport="native")["rows"]
        self.assertEqual(len(rows), 4)
        downlinks = {f"native:{r['ref']}" for r in rows if r["direction"] == "in"}
        self.assertEqual({r["reply_to"] for r in rows if r["direction"] == "out"}, downlinks)
        self.assertTrue(all(r["sector_id"] == "dated-test" and r["asset_id"] == "test-asset" for r in rows))
        incoming = next(iter(downlinks))
        native_reply = self.preview_flight("PAC0002", key, reply_ref=incoming)
        self.assertEqual(native_reply["route"]["transport"], "native")
        self.assertEqual(self.post("send", native_reply).json["status"], "available")
        self.assertEqual(self.read(source="outbox", transport="native")["rows"][0]["reply_to"], incoming)
        override = self.preview_flight("PAC0002", key, reply_ref=incoming, transport="hoppie")
        self.assertEqual(self.post("send", override).json["status"], "sent")
        self.assertEqual(self.read(source="outbox", transport="hoppie")["rows"][0]["native_reply_to"], incoming)

        self.post("stations/PACOPS", {"enabled": True})
        self.batch([("PGI402", "telex", "RAMP CHECK")], station="PACOPS", bindings={"PGI402": [("PAC0002", key, True)]})
        inbound = self.read(source="inbox", transport="hoppie")["rows"][0]
        pilot.post("/api/profile/communications", json=dict(scope="flight", booking_at=key, transport="native"))
        reply = self.preview_flight("PAC0002", key, reply_ref=f"inbox:{inbound['ref']}")
        self.assertEqual((reply["route"]["station"], reply["route"]["transport"]), ("PACOPS", "hoppie"))
        self.assertEqual(self.post("send", reply).json["status"], "sent")
        self.make_flight("PAC0002")
        self.assertEqual(pilot.post(live, json={"requested_at": key, "communications": batch}).json["communications_saved"], [])
        self.assertNotIn("uplinks", self.A.load_booking("PAC0002"))

    def test_telemetry_send_and_review_can_commit_concurrently(self):
        self.enterContext(patch.object(self.A, "SESSIONS", {}))
        key = self.make_flight("PAC0002")
        self.A.session("PAC0002")["remote"] = {"requested_at": key}
        pilot, _ = self.login("PAC0002")
        event = dict(id=uuid4().hex, at=time.time(), kind="dl", category="delay", text="DELAY 10 MIN ATC")
        packet = dict(status={}, communications=[event], requested_at=key)
        self.assertEqual(pilot.post("/api/acars/app/live", json=packet).json["communications_saved"], [event["id"]])
        incoming = self.read(source="inbox", transport="native")["rows"][0]
        draft = self.preview_flight("PAC0002", key)
        review = dict(source="native", ref=incoming["ref"], note="Advised the handler.")
        second_operator, token = self.login("PAC0005")

        with ThreadPoolExecutor(max_workers=3) as pool:
            jobs = [pool.submit(pilot.post, "/api/acars/app/live", json=packet),
                    pool.submit(self.post, "send", draft),
                    pool.submit(self.post, "review", review, client=second_operator, csrf=token)]
            for job in jobs:
                response = job.result(timeout=10)
                self.assertEqual(response.status_code, 200, response.json)
        self.assertEqual(len(self.read(source="all", transport="native")["rows"]), 2)
        reviewed = self.read(source="inbox", transport="native", review_state="reviewed")["rows"][0]
        self.assertEqual((reviewed["status"], reviewed["reviewed_by"]), ("processed", "PAC0005"))

    def test_native_journal_is_backed_up_and_observer_cannot_read_native_contents(self):
        key = self.make_flight("PAC0002")
        draft = self.preview_flight("PAC0002", key)
        ref = self.post("send", draft).json["id"]
        self.assertEqual(self.role("staff_observer").status_code, 200)
        client, _ = self.login("PAC0004")
        rows = client.get("/api/staff/hoppie/audit?source=all").json["rows"]
        self.assertNotIn(ref, [row["ref"] for row in rows])
        self.assertEqual(client.get("/api/staff/hoppie/flights").status_code, 403)
        with closing(self.A.db()) as con, closing(sqlite3.connect(":memory:")) as backup:
            con.backup(backup)
            actual = backup.execute("SELECT body FROM native_communications WHERE id=?", (ref,)).fetchone()
            self.assertEqual(actual, (draft["message"],))

    def test_conversations_use_booking_identity_and_keep_retained_routes(self):
        import communications

        endpoint = "/api/staff/hoppie/conversations"
        origin, dest = {"icao": "KCVG"}, {"icao": "KCLT"}
        old = self.make_flight("PAC0002", mission={"origin": origin, "destination": dest, "soc": {"id": "dated-sample"}},
                               aircraft="B738F")
        self.batch([("PGI402", "telex", "WITHOUT ASSOCIATION")])
        with closing(self.A.db()) as con:
            binding = self.A._hoppie_booking_index(con)
        self.batch([("PGI402", "telex", "BOUND TO ORIGINAL BOOKING")], bindings=binding)
        self.assertEqual(self.post("send", self.preview_flight("PAC0002", old)).json["status"], "available")
        with closing(self.A.db()) as con, con:
            booking = self.A.load_booking("PAC0002")
            started = time.time() - 80
            downlink = uuid4().hex
            for offset in reversed(range(27)):
                entry = {"id": downlink if offset == 0 else uuid4().hex, "at": started + offset,
                         "from": "PAC OCC", "kind": "text", "text": f"Recorder event {offset}"}
                communications.insert(con, booking, "PAC0002", entry, direction="in" if offset == 0 else "out",
                                      origin="pilot" if offset == 0 else "automated", status="processed",
                                      callsign="PGI402", reply_to=f"native:{downlink}" if offset else None)
        self.post("review", {"source": "native", "ref": downlink, "note": "Acknowledged"})
        current = self.make_flight("PAC0002", mission={"origin": dest, "destination": origin}, aircraft="B738F")
        other = dict(requested_at=current, flight_number="PAC402")
        with closing(self.A.db()) as con, con:
            self.A.persist_booking(con, other, "PAC0003")
            communications.insert(con, other, "PAC0003", {"id": uuid4().hex, "at": time.time(), "from": "PAC OCC",
                                  "kind": "text", "text": "DIFFERENT PILOT"}, direction="in", origin="pilot", status="processed")
            ambiguous = self.A._hoppie_booking_index(con)
        self.assertEqual(len(ambiguous["PGI402"]), 2)
        self.batch([("PGI402", "telex", "AMBIGUOUS MATCH")], bindings=ambiguous)

        dispatcher, _ = self.dispatcher()
        response = dispatcher.get(endpoint, query_string={"pilot_id": "PAC0002", "booking_at": old})
        self.assertEqual(response.status_code, 200, response.json)
        self.assertIn("no-store", response.headers["Cache-Control"])
        original = response.json["flight"]
        self.assertEqual((original["flight_number"], original["dep"], original["arr"], original["active"]),
                         ("PAC402", "KCVG", "KCLT", False))
        replacement = next(f for f in response.json["flights"] if f["booking_at"] == current)
        self.assertEqual((replacement["flight_number"], replacement["dep"], replacement["arr"], replacement["active"]),
                         ("PAC402", "KCLT", "KCVG", True))
        first_page = response.json["history"]
        self.assertEqual(len(first_page["rows"]), 25)
        self.assertTrue(first_page["has_more"])
        self.assertEqual(first_page["rows"][0]["reviewed_by"], "PAC0001")
        self.assertEqual(first_page["rows"][0]["sector_id"], "dated-sample")
        final_page = dispatcher.get(endpoint, query_string={"pilot_id": "PAC0002", "booking_at": old, "page": 2}).json["history"]
        combined = first_page["rows"] + final_page["rows"]
        self.assertEqual(len(combined), 29)
        self.assertEqual([row["at"] for row in combined], sorted(row["at"] for row in combined))
        self.assertEqual({row["transport"] for row in combined}, {"native", "hoppie"})
        self.assertEqual({row["origin"] for row in combined}, {"pilot", "automated", "staff", "external"})
        self.assertTrue(all(row["booking_at"] == old and row["pilot_id"] == "PAC0002" for row in combined))
        self.assertEqual([row["body"] for row in combined if row["transport"] == "hoppie"], ["BOUND TO ORIGINAL BOOKING"])
        replacement_history = dispatcher.get(endpoint, query_string={"pilot_id": "PAC0002", "booking_at": current}).json["history"]
        self.assertEqual(replacement_history["rows"], [])
        self.assertEqual(dispatcher.get(endpoint, query_string={"pilot_id": "PAC0002", "booking_at": "nan"}).status_code, 400)
        self.assertEqual(dispatcher.get(endpoint, query_string={"pilot_id": "PAC0002"}).status_code, 400)
        ordinary, _ = self.login("PAC0002")
        self.assertEqual(ordinary.get(endpoint).status_code, 403)
        self.assertEqual(self.role("staff_observer", pid="PAC0003").status_code, 200)
        observer, _ = self.login("PAC0003")
        self.assertEqual(observer.get(endpoint).status_code, 403)
        self.assertEqual(self.role("dispatcher", remove=True).status_code, 200)
        self.assertEqual(dispatcher.get(endpoint).status_code, 403)

    def test_conversation_booking_list_is_bounded(self):
        import communications

        endpoint = "/api/staff/hoppie/conversations"
        with closing(self.A.db()) as con, con:
            first = time.time() - 86400
            for offset in range(26):
                booking = {"requested_at": first + offset, "flight_number": "PAC402"}
                entry = {"id": uuid4().hex, "at": first + offset, "from": "PAC OCC", "kind": "text", "text": "Recorded"}
                communications.insert(con, booking, "PAC0002", entry, direction="in", origin="pilot", status="processed")
        focused = self.client.get(endpoint, query_string={"pilot_id": "PAC0002", "booking_at": first}).json
        self.assertEqual(len(focused["flights"]), 25)
        self.assertTrue(focused["more_flights"])
        self.assertEqual(focused["flight"]["booking_at"], first)
        self.assertEqual(len(focused["history"]["rows"]), 1)
        second = self.client.get(endpoint, query_string={"list_page": 2}).json
        self.assertEqual([f["booking_at"] for f in second["flights"]], [first])
        self.assertFalse(second["more_flights"])

    def test_flight_context_is_scoped_and_resolves_bookings_and_pireps_exactly(self):
        from urllib.parse import parse_qs, urlparse

        app = self.A
        self.enterContext(patch.object(app, "SESSIONS", {}))
        mission = next(m for m in app.MISSIONS.values() if m["origin"]["icao"] == "KCVG")
        pilot, other = "PAC0002", "PAC0003"
        dep, arr = mission["origin"]["icao"], mission["destination"]["icao"]
        key = time.time()
        ofp = {"origin": mission["origin"], "destination": mission["destination"], "alternate": {"icao": "KCLT"},
               "route": f"{dep}  52N050W  V4  {arr}", "callsign": "PGI402", "cruise_tas_kt": 450, "cruise_ft": 35000,
               "cost_index": 0, "est_block_min": 240, "est_enroute_min": 211, "generated": "1766400000",
               "route_points": [[5, 179, "FIX01"], [None, -178, "GAP"], [4, -177, "FIX02"]],
               "request_id": "private-fixture-reference", "prefile": {"vatsim": "private-fixture-link"}}
        booking = dict(mission=mission, aircraft=mission["aircraft"][0], flight_number="PAC402", requested_at=key, ofp=ofp)
        app.save_booking(booking, pilot, notify=False)
        app.save_booking(dict(booking, ofp=dict(ofp, route="OTHER"), requested_at=key), other, notify=False)
        app.session(pilot).update(remote={"requested_at": key}, remote_seen=time.time(), remote_status={
            "phase_label": "Cruise", "connected": True, "live": {"lat": 5, "lon": 179}, "track": [[4, 177], [5, 179]]})
        app.session(other).update(remote={"requested_at": key - 20}, remote_seen=time.time(), remote_status={
            "phase_label": "Wrong booking", "connected": True, "live": {"lat": 22, "lon": -25}, "track": [[5, 5], [6, 6]]})
        dispatcher, _ = self.dispatcher()
        query = dict(pilot_id=pilot, booking_at=key)
        path = "/api/staff/hoppie/flight-context"
        release_path = "/api/staff/hoppie/flight-release"
        response = dispatcher.get(path, query_string=query)
        self.assertEqual(response.status_code, 200, response.json)
        self.assertIn("no-store", response.headers["Cache-Control"])
        data = response.json
        self.assertEqual((data["cost_index"], data["altitude"], data["preference"], data["native_tracking"]), (0, 35000, "native", "connected"))
        self.assertEqual((data["block"], data["enroute"], data["route"], data["callsign"]), (240, 211, ofp["route"], "PGI402"))
        self.assertEqual(data["planned"], [[5, 179, "FIX01"], None, [4, -177, "FIX02"]])
        self.assertEqual(data["actual"], [[4, 177], [5, 179]])
        fpl = parse_qs(urlparse(data["skyvector"]["url"]).query)["fpl"][0]
        self.assertEqual(fpl, f"N0450F350 {dep} 52N050W V4 {arr}")
        self.assertNotIn("private-fixture", response.get_data(as_text=True))
        self.assertEqual(dispatcher.get(path, query_string=query | {"pilot_id": other}).json["actual"], [])
        self.assertEqual(dispatcher.get(path, query_string=query | {"booking_at": key + 1}).status_code, 404)
        self.assertEqual({f["pilot_id"] for f in dispatcher.get("/api/live?dispatch=1").json["flights"] if "booking_at" in f}, {pilot})
        member, _ = self.login(pilot)
        for endpoint in (path, release_path):
            self.assertEqual(member.get(endpoint, query_string=query).status_code, 403)
            self.assertEqual(app.app.test_client().get(endpoint, query_string=query).status_code, 401)
        self.assertNotIn("booking_at", member.get("/api/live?dispatch=1").json["flights"][0])
        self.assertNotIn("booking_at", dispatcher.get("/api/live").json["flights"][0])
        self.assertNotIn("route", dispatcher.get("/api/live?dispatch=1").json["flights"][0])
        self.assertEqual(dispatcher.get(release_path, query_string=query).status_code, 404)
        self.assertNotIn("dispatch", app.load_booking(pilot))
        self.assertEqual(dispatcher.post(release_path, query_string=query, json={}).status_code, 403)
        self.assertEqual(dispatcher.post("/api/dispatch/sign", json=query).status_code, 404)
        self.send.assert_not_called()
        self.poll.assert_not_called()

        with closing(app.db()) as con, con:
            con.execute("DELETE FROM bookings WHERE pilot_id=?", (pilot,))
            con.execute("""INSERT INTO pireps (pilot_id,booking_key,demo,flight_number,aircraft,dep,arr,planned_arr,status,detail)
                VALUES (?,?,?,?,?,?,?,?,?,?)""", (pilot, str(key), 0, "PAC402", booking["aircraft"], dep, "KCLT", arr, "Diverted",
                json.dumps({"ofp": ofp, "track": [[2, 2], [3, 3]], "occ_flight": {"preference": "hoppie"}})))
        app.save_booking(dict(booking, requested_at=key + 30, ofp=None), pilot, notify=False)
        historic = dispatcher.get(path, query_string=query).json
        self.assertTrue(historic["historical"])
        self.assertEqual((historic["route"], historic["actual"], historic["preference"], historic["status"]),
                         (ofp["route"], [[2, 2], [3, 3]], "hoppie", "Diverted"))
        replacement = dispatcher.get(path, query_string=query | {"booking_at": key + 30}).json
        self.assertFalse(replacement["ofp_available"])
        self.assertEqual(replacement["actual"], [])
        self.assertFalse(replacement["skyvector"]["imported"])
        self.assertEqual(self.role("staff_observer", pid=other).status_code, 200)
        observer, _ = self.login(other)
        self.assertEqual(observer.get(path, query_string=query).status_code, 403)

    def test_context_reads_ofps_saved_through_both_normal_import_paths(self):
        app = self.A
        self.enterContext(patch.object(app, "SESSIONS", {}))
        self.assertEqual(self.client.post("/api/settings", json={
            "enforce_pilot_location": False, "enforce_airframes": False, "enforce_ranks": False,
            "require_type_ratings": False, "cargo_orders_enabled": False,
        }).status_code, 200)
        mission = app.MISSIONS["PAC266"]
        source, destination = mission["origin"], mission["destination"]
        def airport_record(a):
            return {"icao_code": a["icao"], "pos_lat": str(a["lat"]), "pos_long": str(a["lon"])}
        raw = {"params": {"units": "lbs"}, "origin": airport_record(source), "destination": airport_record(destination),
               "general": {"flight_number": "9911", "route": "WEBXP DCT", "initial_altitude": "31000", "cruise_tas": "445"},
               "navlog": {"fix": [{"ident": "WEBXP", "pos_lat": "40", "pos_long": "-83"},
                                  {"ident": "BADXP", "pos_lat": "39"}]}}
        fields = dict(mission_id=mission["id"], aircraft="B748F", zone_ack=True)
        imported = self.client.post("/api/ofp/import", json=fields | {"raw": json.dumps(raw)})
        self.assertEqual(imported.status_code, 200, imported.json)
        self.assertEqual(imported.json["errors"], [])
        booked = self.client.post("/api/booking", json=fields | {"ofp": imported.json["ofp"]})
        self.assertEqual(booked.status_code, 200, booked.json)
        query = {"pilot_id": "PAC0001", "booking_at": booked.json["requested_at"]}
        path = "/api/staff/hoppie/flight-context"
        self.assertEqual(self.client.get(path, query_string=query).json["route"], "WEBXP DCT")
        raw["weights"] = {"payload": booked.json["dispatch"]["weights"]["payload_lbs"]}
        raw["general"]["route"] = "NATIV DCT"
        raw["navlog"]["fix"][0]["ident"] = "NATIV"
        import auth
        self.update("INSERT INTO api_keys(key_hash,pilot_id) VALUES (?,'PAC0001')", (auth._hash_token("fixture-native"),))
        native = app.app.test_client().post("/api/acars/app/ofp", json={"raw": json.dumps(raw)},
                                             headers={"Authorization": "Bearer fixture-native"})
        self.assertEqual(native.status_code, 200, native.json)
        with patch.object(app, "fetch_simbrief", side_effect=AssertionError("A viewed OFP should come from its booking.")):
            viewed = self.client.get(path, query_string=query).json
        self.assertEqual((viewed["route"], viewed["planned"][0][2]), ("NATIV DCT", "NATIV"))
        self.send.assert_not_called()

    def test_skyvector_links_fall_back_without_rewriting_the_saved_route(self):
        from urllib.parse import parse_qs, urlparse
        from occ_flight_context import skyvector

        def payload(link):
            return parse_qs(urlparse(link["url"]).query)["fpl"][0]
        for route in ("FIX/UNSUPPORTED DCT", "FIX &RMK", "PAC0002 DCT", "DCT " * 500):
            result = skyvector("KCVG", "KCLT", route, None, None, pilot="PAC0002")
            self.assertFalse(result["imported"])
            self.assertEqual(payload(result), "KCVG KCLT")
        result = skyvector("KCVG", "KCLT", "KCVG KCVG\t52N050W   KCLT KCLT", 448, None)
        self.assertEqual(payload(result), "N0448 KCVG 52N050W KCLT")
        self.assertEqual(payload(skyvector("KCVG", "KCLT", None, None, 9000)), "A090 KCVG KCLT")
        self.assertIsNone(skyvector("KCVG", "???", "DCT", 450, 35000))

    def test_routes_require_authorized_browser_session_csrf_and_json(self):
        import auth

        for pid, expected in ((None, 401), ("PAC0002", 403), ("PAC0003", 403)):
            c, token = self.login(pid)
            self.assertIsNone(token)
            for endpoint in ("audit", "stations"):
                self.assertEqual(c.get("/api/staff/hoppie/" + endpoint).status_code, expected)
            for endpoint in ("send", "review", "stations/PACOPS"):
                self.assertEqual(c.post("/api/staff/hoppie/" + endpoint, json={}).status_code, expected)
        self.assertIsNotNone(self.csrf)
        with closing(self.A.db()) as con, con:
            con.execute("INSERT INTO api_keys(key_hash,pilot_id) VALUES (?,'PAC0001')", (auth._hash_token("test-bearer"),))
        bearer = self.A.app.test_client().get("/api/staff/hoppie/audit", headers={"Authorization": "Bearer test-bearer"})
        self.assertEqual(bearer.status_code, 403)
        self.assertEqual(self.client.post("/api/staff/hoppie/send", json=self.packet()).status_code, 403)
        self.assertEqual(self.client.post("/api/staff/hoppie/send", json=self.packet(),
                         headers={"X-Hoppie-CSRF": self.csrf, "Sec-Fetch-Site": "cross-site"}).status_code, 403)
        self.assertEqual(self.post("send", {"message": "A" * 8200}).status_code, 413)
        self.send.assert_not_called()

    def test_dispatcher_role_is_additive_granted_by_ceo_and_revocable(self):
        listing = self.client.get("/api/staff/roles").json
        role = next(r for r in listing["roles"] if r["key"] == "dispatcher")
        self.assertEqual((role["title"], role["pay"]), ("Dispatcher", 0))
        self.assertIn("station health", role["watch"])
        non_ceo, _ = self.login("PAC0005")
        import auth
        with closing(self.A.db()) as con, con:
            con.execute("INSERT INTO api_keys(key_hash,pilot_id) VALUES (?,'PAC0005')",
                        (auth._hash_token("synthetic-non-ceo-key"),))
        response = self.A.app.test_client().post("/api/staff/roles", headers={"Authorization": "Bearer synthetic-non-ceo-key"},
                                                 json={"pilot_id": "PAC0004", "role": "dispatcher"})
        self.assertEqual(response.status_code, 403)
        self.assertIn("requires CEO and Site Administrator", response.json["error"])
        dispatcher, token = self.dispatcher()
        self.assertEqual(self.role("dir_ops").status_code, 200)
        pilot = dispatcher.get("/api/auth/me").json["pilot"]
        self.assertFalse(pilot["staff"])
        self.assertEqual(pilot["staff_caps"], ["hoppie_comms", "notices", "operations"])
        self.assertIn("dispatcher", [p["role"] for p in dispatcher.get("/api/pilot/dashboard").json["staff_playbook"]])
        self.assertEqual(dispatcher.get("/api/staff/events").status_code, 200)
        self.assertEqual(self.role("dispatcher", pid="PAC0005").status_code, 200)
        self.assertTrue(non_ceo.get("/api/staff/hoppie/stations").json["can_configure"])
        self.assertEqual(self.post("stations/PACOPS", {"enabled": True}, client=non_ceo,
                                   csrf=non_ceo.get("/api/staff/hoppie/stations").json["csrf_token"]).status_code, 200)
        self.assertEqual(self.role("dispatcher", remove=True).status_code, 200)
        self.assertEqual(dispatcher.get("/api/auth/me").json["pilot"]["staff_caps"], ["notices", "operations"])
        self.assertEqual(dispatcher.get("/api/staff/events").status_code, 200)
        for endpoint in ("stations", "audit"):
            self.assertEqual(dispatcher.get("/api/staff/hoppie/" + endpoint).status_code, 403)
        for endpoint in ("send", "review"):
            self.assertEqual(self.post(endpoint, self.packet(), client=dispatcher, csrf=token).status_code, 403)
        self.send.assert_not_called()

    def test_dispatcher_allowlist_denies_non_matching_methods_and_paths_and_bearer_access(self):
        import auth

        dispatcher, token = self.dispatcher()
        headers = {"X-Hoppie-CSRF": token}
        status = dispatcher.get("/api/staff/hoppie/stations")
        self.assertFalse(status.json["can_configure"])
        self.assertIn("no-store", status.headers["Cache-Control"])
        self.assertNotIn("FIXTURECODE", status.get_data(as_text=True))
        for method, path in (("GET", "hoppie"), ("POST", "hoppie"), ("POST", "hoppie/stations/PACOPS"),
                             ("GET", "hoppie/stations/PACOPS"), ("GET", "hoppie/experimental"),
                             ("GET", "hoppie/audit/extra"), ("GET", "hoppie/audit/"), ("POST", "hoppie/audit"),
                             ("HEAD", "hoppie/audit"), ("OPTIONS", "hoppie/stations"), ("GET", "hoppie/send"),
                             ("DELETE", "hoppie/review"), ("POST", "roles"), ("GET", "roles"),
                             ("GET", "overview"), ("GET", "statements"), ("GET", "fleet-types"),
                             ("GET", "events"), ("POST", "reviews")):
            with self.subTest(method=method, path=path):
                self.assertEqual(dispatcher.open("/api/staff/" + path, method=method, headers=headers,
                                                 json={"enabled": True}).status_code, 403)
        self.update("INSERT INTO api_keys(key_hash,pilot_id) VALUES (?,'PAC0004')", (auth._hash_token("dispatcher-bearer"),))
        bearer = self.A.app.test_client()
        self.assertEqual(bearer.get("/api/staff/hoppie/audit", headers={"Authorization": "Bearer dispatcher-bearer"}).status_code, 403)
        self.assertEqual(bearer.post("/api/staff/hoppie/send", json=self.packet(),
                                    headers=headers | {"Authorization": "Bearer dispatcher-bearer"}).status_code, 403)
        self.assertEqual(dispatcher.post("/api/staff/hoppie/send", json=self.packet()).status_code, 403)
        self.assertEqual(dispatcher.post("/api/staff/hoppie/send", json=self.packet(),
                                         headers=headers | {"Sec-Fetch-Site": "cross-site"}).status_code, 403)
        self.send.assert_not_called()

    def test_dispatcher_journals_reply_send_and_review_keep_audit_attribution(self):
        dispatcher, token = self.dispatcher()
        self.batch([("PGI402", "telex", "AT THE GATE")], station="PACOPS")
        self.update("INSERT INTO hoppie_oooi VALUES ('PAC0001',50,'off','legacy','sent',NULL,100)")
        printer = {"uplinks": [{"id": "active", "at": 101, "from": "PACLD", "kind": "loadsheet", "text": "DOC"}]}
        self.update("INSERT INTO bookings VALUES (?,?,?)", ("PAC0001", json.dumps(printer), 50))

        def read(source):
            response = dispatcher.get("/api/staff/hoppie/audit", query_string={"source": source})
            self.assertEqual(response.status_code, 200)
            self.assertIn("no-store", response.headers["Cache-Control"])
            return response.json["rows"]

        self.assertEqual(read("ops")[0]["ref"], "legacy")
        self.assertEqual(read("printer")[0]["body"], "DOC")
        ref = read("inbox")[0]["ref"]
        reply = self.packet(station="PACOPS", message="COPY", reply_to=int(ref), actor="PAC0001")
        self.assertEqual(self.post("send", reply, client=dispatcher, csrf=token).status_code, 409)
        self.assertEqual(self.post("stations/PACOPS", {"enabled": True}).status_code, 200)
        self.assertEqual(self.post("send", reply, client=dispatcher, csrf=token).json["status"], "sent")
        self.assertTrue(self.post("send", reply, client=dispatcher, csrf=token).json["duplicate"])
        self.assertEqual(self.post("send", self.packet(station="PACOPS"), client=dispatcher, csrf=token).status_code, 429)
        self.send.side_effect = TimeoutError
        self.assertEqual(self.post("send", self.packet(), client=dispatcher, csrf=token).json["status"], "unconfirmed")
        self.assertEqual(self.post("review", {"source": "inbox", "ref": str(ref), "note": "Resolved"},
                                   client=dispatcher, csrf=token).status_code, 200)
        self.assertEqual((read("inbox")[0]["reviewed_by"], read("inbox")[0]["resolution"]), ("PAC0004", "Resolved"))
        outbox = {row["station"]: row for row in read("outbox")}
        self.assertEqual((outbox["PACOPS"]["actor"], outbox["PACOPS"]["reply_to"]), ("PAC0004", int(ref)))
        self.assertEqual(outbox["PACLD"]["status"], "unconfirmed")
        self.assertEqual(self.send.call_count, 2)
        self.poll.assert_not_called()

    def test_revocation_between_journaling_and_station_ownership_prevents_relay(self):
        dispatcher, token = self.dispatcher()
        waiting, proceed = Event(), Event()
        lock = hoppie.station_lock

        @contextmanager
        def delayed_lock(*args, **kwargs):
            waiting.set()
            self.assertTrue(proceed.wait(10))
            with lock(*args, **kwargs) as owner:
                yield owner

        packet = self.packet()
        with patch.object(hoppie, "station_lock", delayed_lock), ThreadPoolExecutor(1) as pool:
            future = pool.submit(self.post, "send", packet, client=dispatcher, csrf=token)
            try:
                self.assertTrue(waiting.wait(10))
                self.assertEqual(self.rows("SELECT status FROM hoppie_outbound")[0]["status"], "unconfirmed")
                self.assertEqual(self.role("dispatcher", remove=True).status_code, 200)
            finally:
                proceed.set()
            self.assertEqual(future.result().status_code, 403)
        record = self.rows("SELECT status, actor, attempt_at, detail FROM hoppie_outbound")[0]
        self.assertEqual((record["status"], record["actor"], record["attempt_at"]), ("failed", "PAC0004", None))
        self.assertIn("access was revoked", record["detail"])
        self.send.assert_not_called()

    def test_revocation_after_relay_started_preserves_the_actual_outcome(self):
        dispatcher, token = self.dispatcher()
        entered, complete = Event(), Event()

        def relay(*args, **kwargs):
            entered.set()
            self.assertTrue(complete.wait(10))
            return None

        self.send.side_effect = relay
        with ThreadPoolExecutor(1) as pool:
            future = pool.submit(self.post, "send", self.packet(), client=dispatcher, csrf=token)
            try:
                self.assertTrue(entered.wait(10))
                self.assertEqual(self.role("dispatcher", remove=True).status_code, 200)
            finally:
                complete.set()
            self.assertEqual(future.result().json["status"], "sent")
        record = self.rows("SELECT status, actor, attempt_at FROM hoppie_outbound")[0]
        self.assertEqual((record["status"], record["actor"]), ("sent", "PAC0004"))
        self.assertIsNotNone(record["attempt_at"])
        self.send.assert_called_once()

    def test_parallel_refresh_tokens_share_only_the_signed_in_session(self):
        with self.client.session_transaction() as session:
            session["hoppie_csrf_scope"] = "fixture-session-one"
        first = self.client.get("/api/staff/hoppie/stations").json["csrf_token"]
        with patch.object(time, "time", return_value=time.time() + 5):
            second = self.client.get("/api/staff/hoppie/stations").json["csrf_token"]
            self.assertNotEqual(first, second)
            for token in (first, second):
                self.assertEqual(self.post("stations/PACOPS", {"enabled": False}, csrf=token).status_code, 200)
        with self.client.session_transaction() as session:
            session["hoppie_csrf_scope"] = "fixture-session-two"
        self.assertEqual(self.post("stations/PACOPS", {"enabled": False}, csrf=first).status_code, 403)

    def test_local_audit_filters_and_legacy_shapes(self):
        self.batch([("PGI402", "telex", "FIRST"), ("PGI403", "telex", "NEXT")], station="PACOPS",
                   bindings={"PGI402": [("PAC0001", 50, True)]})
        self.batch([("PGI402", "telex", "SECOND"), ("PGI402", "progress", "OUT 1040Z"), ("PGI402", "telex", "")])
        result = self.read(station="PACOPS", callsign="pgi402", status="review", pilot_id="PAC0001", kind="telex", booking_at="50")
        self.assertEqual(result["rows"][0]["body"], "FIRST")
        self.assertEqual(result["rows"][0]["booking_at"], 50)
        self.assertTrue(self.read(callsign="PGI402", size=1)["has_more"])
        self.assertEqual(self.read(callsign="PGI999")["rows"], [])
        self.assertEqual(self.read(direction="out")["rows"], [])
        self.assertEqual(self.read(status="ignored")["rows"][0]["body"], None)
        self.assertEqual(self.read(status="review", station="PACLD")["rows"][0]["body"], "")
        self.update("INSERT INTO hoppie_oooi VALUES ('PAC0001',50,'off','legacy','sent',NULL,100)")
        ops = self.read(source="ops")["rows"][0]
        self.assertIsNone(ops["body"])
        self.assertIsNone(ops["callsign"])
        book = {"uplinks": [0, "bad value", {"id": "active", "at": 101, "from": "PACLD", "kind": "loadsheet",
                                                          "text": "DOC", "hoppie": None}]}
        self.update("INSERT INTO bookings VALUES (?,?,?)", ("PAC0001", json.dumps(book), 50))
        self.assertEqual(self.read(source="printer")["rows"][0]["status"], "printer")
        self.update("DELETE FROM bookings")
        self.assertEqual(self.read(source="printer")["rows"], [])
        self.assertEqual(len(self.read(source="ops")["rows"]), 1)
        self.poll.assert_not_called()

    def test_manual_sent_rejected_unconfirmed_and_idempotent(self):
        for outcome, label in ((None, "sent"), ("Hoppie refused the request.", "failed"),
                               (hoppie.UNCONFIRMED + " (timeout).", "unconfirmed")):
            self.send.return_value = outcome
            packet = self.packet()
            response = self.post("send", packet)
            self.assertEqual(response.status_code, 200, response.json)
            self.assertEqual(response.json["status"], label)
            self.assertNotIn("FIXTURECODE", response.get_data(as_text=True))
            repeat = self.post("send", packet)
            self.assertTrue(repeat.json["duplicate"])
            self.assertEqual(repeat.json["id"], response.json["id"])
            self.assertEqual(self.post("send", packet | {"message": "DIFFERENT"}).status_code, 409)
            self.update("UPDATE hoppie_outbound SET created_at=created_at-10 WHERE id=?", (response.json["id"],))
        result = self.read(source="outbox", callsign="PGI402", station="PACLD")
        self.assertEqual(len(result["rows"]), 3)
        self.assertTrue(all(r["actor"] == "PAC0001" and r["attempt_at"] for r in result["rows"]))
        self.assertEqual(self.send.call_count, 3)

    def test_review_filters_preserve_outbound_outcomes_without_retry(self):
        for outcome, status in (("Hoppie refused the request.", "failed"), (hoppie.UNCONFIRMED, "unconfirmed")):
            self.send.return_value = outcome
            ref = self.post("send", self.packet()).json["id"]
            self.update("UPDATE hoppie_outbound SET created_at=created_at-120, updated_at=updated_at-120 WHERE id=?", (ref,))
            self.assertEqual([r["ref"] for r in self.read(source="outbox", attention="1")["rows"]], [ref])
            self.assertEqual(self.post("review", {"source": "outbox", "ref": ref}).status_code, 200)
            self.assertEqual(self.read(source="outbox", attention="1")["rows"], [])
            row = self.read(source="outbox", status=status)["rows"][0]
            self.assertEqual((row["ref"], row["status"], row["reviewed_by"]), (ref, status, "PAC0001"))
            self.assertIn(row, self.read(source="outbox", status="reviewed")["rows"])
        self.assertEqual(self.send.call_count, 2)

    def test_invalid_disabled_stage_credential_and_pacing(self):
        for changes in ({"station": "PACMX"}, {"recipient": "PGI-4"}, {"message": "{}"}, {"message": "🚀"},
                        {"message": "NO FIXTURECODE"}, {"confirmed": False}, {"message": "A" * 1001}):
            self.assertEqual(self.post("send", self.packet(**changes)).status_code, 400, changes)
        self.assertEqual(self.post("send", self.packet(station="PACOPS")).status_code, 409)
        self.staging.return_value = True
        self.assertEqual(self.post("stations/PACOPS", {"enabled": True}).status_code, 409)
        self.assertEqual(self.post("send", self.packet()).status_code, 409)
        self.send.assert_not_called()
        self.staging.return_value = False
        self.assertEqual(self.post("send", self.packet()).status_code, 200)
        self.assertEqual(self.post("send", self.packet()).status_code, 429)
        self.update("UPDATE hoppie_outbound SET created_at=created_at-10")
        with patch.object(staff_hoppie, "MANUAL_DAY_LIMIT", 1):
            self.assertEqual(self.post("send", self.packet()).status_code, 429)
        self.assertEqual(self.send.call_count, 1)

    def test_concurrent_submission_and_interrupted_record_is_never_relayed_twice(self):
        packet = self.packet()
        entered, done = Event(), Event()

        def relay(*args, **kwargs):
            entered.set()
            self.assertTrue(done.wait(10))
            return None

        self.send.side_effect = relay
        other, token = self.login()
        with ThreadPoolExecutor(1) as pool:
            future = pool.submit(self.post, "send", packet)
            try:
                self.assertTrue(entered.wait(10))
                duplicate = self.post("send", packet, client=other, csrf=token)
                self.assertTrue(duplicate.json["duplicate"])
                self.assertEqual(duplicate.json["status"], "unconfirmed")
            finally:
                done.set()
            self.assertEqual(future.result().json["status"], "sent")
        self.send.assert_called_once()
        interrupted = self.packet()
        with closing(self.A.db()) as con, con:
            staff_hoppie.start_outbound(con, uuid4().hex, "PACLD", "PGI402", "telex", interrupted["message"], "FIXTURECODE",
                                        request_key=f"manual:PAC0001:{interrupted['request_id']}", actor="PAC0001")
        self.assertEqual(self.post("send", interrupted, client=other, csrf=token).json["status"], "unconfirmed")
        self.send.assert_called_once()

    def test_reply_review_and_history_after_booking_removal(self):
        self.assertEqual(self.post("stations/PACOPS", {"enabled": True}).status_code, 200)
        self.batch([("PGI402", "telex", "AT THE GATE"), ("PGI403", "telex", "SECRET FIXTURECODE")], station="PACOPS",
                   bindings={"PGI402": [("PAC0001", 80, True)]})
        source = self.read(station="PACOPS", status="review")["rows"][0]
        ref = int(source["ref"])
        self.assertEqual(self.post("send", self.packet(reply_to=ref)).status_code, 409)
        result = self.post("send", self.packet(station="PACOPS", reply_to=ref, message="COPY"))
        self.assertEqual(result.status_code, 200, result.json)
        self.assertEqual(self.send.call_args.kwargs["station"], "PACOPS")
        self.update("INSERT INTO bookings VALUES ('PAC0001','{}',80)")
        self.update("DELETE FROM bookings")
        saved = self.read(source="outbox")["rows"][0]
        self.assertEqual((saved["reply_to"], saved["pilot_id"], saved["booking_at"]), (ref, "PAC0001", 80))
        self.assertEqual(self.post("review", {"source": "inbox", "ref": str(ref), "note": "Closed FIXTURECODE"}).status_code, 200)
        self.assertEqual(self.read(station="PACOPS", attention="1")["rows"], [])
        self.assertEqual(self.read(station="PACOPS", status="review")["rows"], [])
        row = self.read(callsign="PGI402", station="PACOPS", status="reviewed")["rows"][0]
        self.assertEqual(row["ref"], str(ref))
        self.assertIsNotNone(row["reviewed_at"])
        self.assertEqual(row["status"], "review")
        self.assertEqual((row["reviewed_by"], row["resolution"]), ("PAC0001", "Closed [redacted]"))
        self.assertNotIn("FIXTURECODE", str(self.rows("SELECT body,detail FROM hoppie_inbox")))
        self.send.assert_called_once()

    def test_station_isolation_health_and_partial_poll(self):
        A = self.A
        A._hoppie_poll_cycle("FIXTURECODE", "PACOPS")
        self.poll.assert_not_called()
        self.assertEqual(self.post("stations/PACOPS", {"enabled": True}).status_code, 200)
        self.poll.side_effect = hoppie.PollError("Malformed Hoppie poll response", [("PGI402", "telex", "OPS RECEIVED")])
        with hoppie.station_lock(self.data) as owner:
            self.assertTrue(owner)
            A._hoppie_poll_cycle("FIXTURECODE")
            self.poll.assert_not_called()
            A._hoppie_poll_cycle("FIXTURECODE", "PACOPS")
        self.poll.assert_called_once_with("FIXTURECODE", station="PACOPS")
        self.assertEqual(len(self.read(station="PACOPS")["rows"]), 2)

        status = {s["station"]: s for s in self.client.get("/api/staff/hoppie/stations").json["stations"]}
        self.assertIsNotNone(status["PACOPS"]["last_attempt"])
        self.assertIsNone(status["PACLD"]["last_attempt"])
        self.assertIn("Malformed", status["PACOPS"]["last_error"])
        self.assertFalse(status["PACOPS"]["last_success"])
        self.assertEqual(self.post("stations/PACOPS", {"enabled": False}).status_code, 200)
        self.assertEqual(len(self.read(station="PACOPS")["rows"]), 2)

    def test_reliability_poller_can_write_its_original_gate_after_migration(self):
        self.update("INSERT OR REPLACE INTO hoppie_station VALUES ('PACLD', 1234)")
        status = {row["station"]: row for row in self.client.get("/api/staff/hoppie/stations").json["stations"]}
        self.assertEqual(status["PACLD"]["next_poll_at"], 1234)
        self.assertTrue(status["PACLD"]["enabled"])
        self.assertFalse(status["PACOPS"]["enabled"])

    def test_inbound_backlog_is_advisory_and_review_retention_differs_by_station_and_resolution(self):
        A = self.A
        self.assertEqual(self.post("stations/PACOPS", {"enabled": True}).status_code, 200)
        self.batch([("PGI402", "telex", "GATE READY"), ("PGI403", "telex", "REQUEST RAMP")])
        self.batch([("PGI404", "telex", "IN RANGE")], station="PACOPS")
        reviewed = self.read(callsign="PGI402")["rows"][0]
        self.assertEqual(self.post("review", {"source": "inbox", "ref": reviewed["ref"], "note": "Coordinated"}).status_code, 200)
        self.update("UPDATE hoppie_inbox SET received_at=? WHERE station='PACLD'", (time.time() - 8 * 86400,))
        with patch.object(hoppie_retention, "REVIEW_WARNING", 1):
            health = {row["station"]: row for row in self.client.get("/api/staff/hoppie/stations").json["stations"]}
            self.assertTrue(health["PACLD"]["review_backlog"])
            self.assertTrue(health["PACOPS"]["review_backlog"])
            A._hoppie_poll_cycle("FIXTURECODE", "PACOPS")
            self.poll.assert_called_once_with("FIXTURECODE", station="PACOPS")
            self.assertEqual(self.read(callsign="PGI403")["rows"][0]["status"], "review")
        with closing(A.db()) as con, con:
            A._hoppie_prune(con, time.time(), "PACLD")
        expired = self.read(callsign="PGI403")["rows"][0]
        self.assertEqual(expired["status"], "ignored")
        self.assertIn(hoppie_retention.AGED_OUT, expired["detail"])
        self.assertEqual(self.read(callsign="PGI404")["rows"][0]["status"], "review")
        kept = self.read(callsign="PGI402")["rows"][0]
        self.assertEqual((kept["status"], kept["resolution"]), ("review", "Coordinated"))
        with closing(A.db()) as con, con:
            A._hoppie_prune(con, time.time() + 31 * 86400, "PACLD")
        self.assertEqual(self.read(callsign="PGI402")["rows"], [])
        self.send.assert_not_called()


if __name__ == "__main__":
    unittest.main()
