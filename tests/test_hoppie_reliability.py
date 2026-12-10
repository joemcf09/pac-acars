"""Offline Hoppie reliability regressions. No live network or production DB."""
import ast
import contextlib
import io
import pathlib
import sqlite3
import sys
import tempfile
import time
import unittest
from urllib.error import HTTPError
from urllib.parse import parse_qs
from unittest.mock import patch, MagicMock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import hoppie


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
        with patch("site_mode.staging", return_value=False), patch("urllib.request.urlopen") as transport:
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
        with patch("site_mode.staging", return_value=False), patch("urllib.request.urlopen", return_value=io.BytesIO(packet)):
            with self.assertRaisesRegex(hoppie.PollError, "size limit") as exc:
                hoppie.poll("ABC123")
            self.assertEqual(exc.exception.messages, [("PGI123", "telex", "REQ LS")])
        with patch("site_mode.staging", return_value=True), patch("urllib.request.urlopen") as transport:
            self.assertEqual(hoppie.poll("ABC123"), [])
            self.assertIn("test site", hoppie.send("ABC123", "PGI123", "TEST"))
            transport.assert_not_called()

    def test_transport_failure(self):
        with patch("site_mode.staging", return_value=False), patch("urllib.request.urlopen", side_effect=TimeoutError):
            with self.assertRaises(hoppie.PollError):
                hoppie.poll("ABC123")
            self.assertIn("unconfirmed", hoppie.send("ABC123", "PGI123", "TEST"))


class InboxTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        path = pathlib.Path(self.tmp.name) / "inbox.sqlite"

        @contextlib.contextmanager
        def db():
            con = sqlite3.connect(path)
            con.row_factory = sqlite3.Row
            try:
                with con:
                    yield con
            finally:
                con.close()

        self.db = db
        # Compile only the real application helpers: avoid Flask startup,
        # production data, credentials and background workers.
        tree = ast.parse((ROOT / "app.py").read_text(encoding="utf-8"))
        names = {"_hoppie_inbox_init", "_hoppie_store_batch", "_hoppie_claim",
                 "_hoppie_finish", "_hoppie_process_receipt"}
        tree.body = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in names]
        self.ns = {"db": db, "time": time}
        exec(compile(tree, "app.py", "exec"), self.ns)

    def test_batch_dedup_and_new_request(self):
        packet = ("PGI123", "telex", "REQ LS")
        self.ns["_hoppie_store_batch"]([packet, packet])
        first = self.ns["_hoppie_claim"]()
        self.assertIsNotNone(first)
        self.assertIsNone(self.ns["_hoppie_claim"]())
        self.ns["_hoppie_finish"](first["id"], "done")
        self.ns["_hoppie_store_batch"]([packet])
        self.assertNotEqual(self.ns["_hoppie_claim"]()["id"], first["id"])

    def test_interrupted_claim_not_replayed(self):
        self.ns["_hoppie_store_batch"]([("PGI123", "telex", "REQ LS")])
        receipt = self.ns["_hoppie_claim"]()
        with self.db() as con:
            con.execute("UPDATE hoppie_inbox SET updated_at=? WHERE id=?", (time.time()-301, receipt["id"]))
        self.assertIsNone(self.ns["_hoppie_claim"]())
        with self.db() as con:
            self.assertEqual(con.execute("SELECT status FROM hoppie_inbox").fetchone()[0], "review")

    def test_ambiguous_callsign(self):
        self.ns["_hoppie_booking_matches"] = lambda sender: [("a", {}), ("b", {})]
        self.ns["hoppie_send_loadsheet"] = MagicMock()
        receipt = {"sender": "PGI123", "kind": "telex", "body": "REQ LS", "received_at": time.time()}
        with patch.object(hoppie, "send", return_value=None) as send:
            status, _ = self.ns["_hoppie_process_receipt"]("ABC123", receipt)
        self.assertEqual(status, "review")
        self.assertIn("AMBIGUOUS", send.call_args.args[2])
        self.ns["hoppie_send_loadsheet"].assert_not_called()


if __name__ == "__main__":
    unittest.main()
