"""DC-01 synthetic lifecycle, transaction, cutoff, and backup reconciliation."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Barrier, Event
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def order(con, tag, now, *, key=None, state="AT_STATION", station="KCVG", due=None, reserved=None,
          extra=None, accepted=True, weight=500):
    sid, awb = f"{tag:032x}", f"901-{tag:08d}"
    data = {"awb": awb, "shipment_id": sid, "weight_lbs": weight, "pieces": 4, "service": "GENERAL",
            "contents": "Industrial spares", "shipper": {"name": "Synthetic shipper"},
            "destination": {"icao": "KJFK"}, "shc": ["GEN"],
            "unit_details": [{"weight_lbs": weight, "pieces": 4, "contents": "Industrial spares", "shc": ["GEN"]}],
            **(extra or {})}
    if due is not None:
        data["deadline"] = due
    con.execute("""INSERT INTO cargo_shipments (id,awb,booking_key,source_awb,origin,destination,current_station,
        status,shipper,consignee,commodity,pieces,gross_weight_lbs,priority,handling,reserved_booking_key,
        reserved_previous_status,data,created_at,updated_at)
        VALUES (?,?,?,?, 'KCVG','KJFK',?,?,'Fixture','Fixture','Spare parts',4,?,'GENERAL','[]',?,?,?, ?,?)""",
                (sid, awb, key or f"ORDER:{sid}", awb, station, state, weight, reserved,
                 "AT_STATION" if reserved else None, json.dumps(data), now - 6 * 86400, now))
    if accepted:
        con.execute("""INSERT INTO cargo_movements(shipment_id,event_key,event_type,event_time,from_station,to_station,status,details)
            VALUES (?,?,'ORDER_RECEIVED',?,NULL,'KCVG','AT_STATION',?)""",
                    (sid, f"order:{sid}", now - 6 * 86400, json.dumps({"deadline": due})))
    return sid


def report_count(con, kind, sid):
    return con.execute("SELECT COUNT(*) FROM cargo_movements WHERE shipment_id=? AND event_type=?", (sid, kind)).fetchone()[0]


def exercise(A, folder):
    now = time.time()
    net, orders = A.cargo_network, A.cargo_orders
    home, arrival = "KCVG", "KMIA"
    with closing(A.db()) as con, con:
        for pid in ("PAC0001", "PAC0002"):
            con.execute("""INSERT INTO pilots(id,name,status,password_hash,location) VALUES (?,?,'Active','fixture',?)
                ON CONFLICT(id) DO UPDATE SET password_hash='fixture',location=excluded.location""", (pid, pid, home))
        selected = order(con, 1, now, due=now + 86400)
        other = order(con, 2, now, state="BOOKED", reserved="PAC0002:100", due=now + 86400)
    def client(pid="PAC0001"):
        c = A.app.test_client()
        with c.session_transaction() as session:
            session["pid"] = pid
        return c

    owner = client()
    opts = {"cargo_orders_enabled": False, "enforce_ranks": False, "enforce_type_ratings": False,
            "enforce_airframes": False, "enforce_pilot_location": False, "require_release_signature": False}
    assert owner.post("/api/settings", json=opts).status_code == 200
    assert owner.post("/api/settings", json={"cargo_intermediate_rollover_enabled": True}).status_code == 403
    assert client("PAC0002").post("/api/settings", json={"cargo_intermediate_rollover_enabled": False}).status_code == 403
    assert A.app.test_client().get("/api/staff/cargo-stock").status_code in (401, 403)
    route = next(r for r in A.ROUTES.values() if r["origin"]["icao"] == home
                 and r["destination"]["icao"] == arrival and "B738F" in r["aircraft"])
    params = {"mission_id": route["id"], "aircraft": "B738F", "zone_ack": True}

    def book(transfers=()):
        repl = owner.post("/api/booking", json=dict(params, cargo_transfer_ids=list(transfers)))
        assert repl.status_code == 200, repl.json
        return repl.json

    def cargo(sid):
        with closing(A.db()) as con:
            return dict(con.execute("SELECT * FROM cargo_shipments WHERE id=?", (sid,)).fetchone())

    b = book([selected])
    own_ids = [s["shipment_id"] for s in b["dispatch"]["shipments"] if not s.get("transfer")]
    assert own_ids and cargo(selected)["status"] == "BOOKED"
    held = cargo(selected)
    with closing(A.db()) as con, con:
        con.execute("""CREATE TRIGGER fixture_abort_release BEFORE DELETE ON bookings
            WHEN OLD.pilot_id='PAC0001' BEGIN SELECT RAISE(ABORT,'fixture failure'); END""")
    try:
        A.cancel_saved_booking("PAC0001", expected=b["requested_at"])
        raise AssertionError("injected failure did not abort")
    except sqlite3.IntegrityError:
        pass
    assert A.load_booking("PAC0001") and cargo(selected) == held
    assert all(cargo(sid)["status"] == "BOOKED" for sid in own_ids)
    with closing(A.db()) as con, con:
        con.execute("DROP TRIGGER fixture_abort_release")
        assert report_count(con, "TRANSFER_CANCELLED", selected) == 0
        assert not con.execute("SELECT 1 FROM wallet WHERE pirep_id IS NOT NULL").fetchone()

    # ACARS start racing cancellation. Exactly one writer wins the bid and manifest transition.
    def start_and_cancel(path):
        gate.wait(timeout=8)
        c = client()
        return (c.post(path, json={"requested_at": b["requested_at"]}) if path.endswith("start")
                else c.delete(path, json={"requested_at": b["requested_at"]})).status_code

    gate = Barrier(2)
    with patch.object(A, "hoppie_auto_send"), ThreadPoolExecutor(2) as pool:
        started, cancelled = list(pool.map(start_and_cancel, ("/api/acars/app/start", "/api/booking")))
    assert (started, cancelled) in {(200, 409), (400, 200), (409, 200)}, (started, cancelled)
    if started == 200:
        with closing(A.db()) as con:
            assert net.booking_cargo_key(A.load_booking("PAC0001"), "PAC0001") == cargo(selected)["reserved_booking_key"]
        # The marker protects the flight even when in-memory tracking is unavailable after a restart.
        with patch.dict(A.SESSIONS, {}, clear=True):
            assert owner.delete("/api/booking", json={"requested_at": b["requested_at"]}).status_code == 409
        assert owner.post("/api/acars/app/abort", json={"requested_at": b["requested_at"]}).status_code == 200
        assert owner.delete("/api/booking", json={"requested_at": b["requested_at"]}).status_code == 200
    assert owner.delete("/api/booking", json={"requested_at": b["requested_at"]}).status_code == 409
    for sid in own_ids:
        assert cargo(sid)["status"] == "WITHDRAWN"
    released = cargo(selected)
    assert released["status"] == "AT_STATION" and not released["reserved_booking_key"]
    assert all(released[k] == held[k] for k in ("current_station", "gross_weight_lbs", "pieces", "awb", "data"))
    assert cargo(other)["reserved_booking_key"] == "PAC0002:100"
    with closing(A.db()) as con:
        assert report_count(con, "TRANSFER_CANCELLED", selected) == 1
        assert report_count(con, "BOOKING_CANCELLED", own_ids[0]) == 1

    with closing(A.db()) as con, con:
        external_manifest = {"requested_at": 101, "dispatch": {"shipments": [{"shipment_id": other}]}}
        con.execute("INSERT INTO bookings VALUES ('PAC0003',?,101)", (json.dumps(external_manifest),))
        assert not net.release_booking(con, {"requested_at": 100}, "PAC0002")
        assert cargo(other)["reserved_booking_key"] == "PAC0002:100"
        con.execute("DELETE FROM bookings WHERE pilot_id='PAC0003'")

    # A competing claim arriving after the cancellation's uncommitted updates sees the final release.
    b = book([selected])
    entered, attempted = Event(), Event()
    def uncommitted_release():
        with closing(A.db()) as con, con:
            con.execute("BEGIN IMMEDIATE")
            row = con.execute("SELECT data,requested_at FROM bookings WHERE pilot_id='PAC0001'").fetchone()
            A.remove_booking(con, "PAC0001", A.BookingSnapshot(row), canceled=True)
            entered.set()
            assert attempted.wait(6)
    def claim_after_writer():
        assert entered.wait(6)
        attempted.set()
        with closing(A.db()) as con, con:
            con.execute("BEGIN IMMEDIATE")
            return net.claim(con, selected, "PAC0002")["awb"]
    with ThreadPoolExecutor(2) as pool:
        f1, f2 = pool.submit(uncommitted_release), pool.submit(claim_after_writer)
        f1.result()
        assert f2.result() == cargo(selected)["awb"]
    assert cargo(selected)["claimed_by"] == "PAC0002"
    with closing(A.db()) as con, con:
        net.release_claim(con, selected, "PAC0002")

    # A report without its effect marker wins over cancellation. Settled effects are never repeated by cleanup.
    b = book([selected])
    writing, cancelling = Event(), Event()
    def file_marker():
        with closing(A.db()) as con, con:
            con.execute("BEGIN IMMEDIATE")
            pirep = con.execute("INSERT INTO pireps (pilot_id,booking_key,review_status,demo,source) VALUES (?,?,?,?,?)",
                               ("PAC0001", str(b["requested_at"]), "Accepted", 0, "ACARS")).lastrowid
            writing.set()
            assert cancelling.wait(6)
        return pirep

    def cancel_while_filing():
        assert writing.wait(6)
        cancelling.set()
        return client().delete("/api/booking", json={"requested_at": b["requested_at"]}).status_code

    with ThreadPoolExecutor(2) as pool:
        filed, attempted_cancel = pool.submit(file_marker), pool.submit(cancel_while_filing)
        id_ = filed.result()
        assert attempted_cancel.result() == 409
    assert cargo(selected)["status"] == "BOOKED"
    with closing(A.db()) as con, con:
        net.record_flight(con, b, {"arr": arrival, "status": "Delivered", "demo": 0}, id_, "PAC0001")
        con.execute("INSERT INTO pirep_effects VALUES (?,?)", (id_, now))
        assert report_count(con, "FLIGHT_ARRIVAL", selected) == 1
    before_cleanup = cargo(selected)
    assert A.clear_booking("PAC0001", expected=b["requested_at"])
    assert cargo(selected) == before_cleanup

    with closing(A.db()) as con, con:
        cutoff = now - 2 * 86400
        origin_due = order(con, 10, now, due=cutoff)
        historical = order(con, 11, now, station=arrival, due=cutoff)
        malformed = order(con, 12, now, due="invalid")
        booked = order(con, 13, now, station=arrival, state="BOOKED", due=cutoff, reserved="PAC0002:100")
        interline = order(con, 14, now, station=arrival, due=cutoff, key="INTERLINE:fixture", extra={"interline": {"bridge_id": "fixture"}})
        external_booked = order(con, 15, now, key="INTERLINE:reserved", state="BOOKED",
                                reserved="PAC0002:100", extra={"interline": {"bridge_id": "reserved"}})
        con.execute("INSERT INTO bridge_inbound(bridge_id,shipment_id,status) VALUES ('reserved',?,'taken')", (external_booked,))
        ambiguous_external = order(con, 16, now, key="INTERLINE:ambiguous", state="BOOKED", reserved="PAC0002:100")
        net.release_booking(con, {"requested_at": 100, "mission": {"origin": {"icao": home}}},
                            "PAC0002", actor="PAC0001")
        assert con.execute("SELECT status FROM bridge_inbound WHERE bridge_id='reserved'").fetchone()[0] == "taken"
        fresh = order(con, 17, now, due=cutoff)
        proof_pirep = con.execute("INSERT INTO pireps (pilot_id,review_status,demo) VALUES ('PAC0001','Accepted',0)").lastrowid
        d = json.loads(con.execute("SELECT data FROM cargo_shipments WHERE id=?", (fresh,)).fetchone()[0])
        synthetic = {"requested_at": 123.5, "cargo_transfer_ids": [fresh],
                     "dispatch": {"origin": {"icao": home}, "destination": {"icao": arrival},
                                  "flight": route["id"], "shipments": [dict(d, transfer=True)]}}
        net.record_flight(con, synthetic, {"arr": arrival, "status": "Delivered"}, proof_pirep, "PAC0001")
        assert report_count(con, "FLIGHT_ARRIVAL", fresh) == 1
        # Advisory claim protects the newly eligible intermediate order against rollover.
        net.claim(con, fresh, "PAC0002", now)
        assert orders.withdraw_stale(con, now + 1) == 1
        assert report_count(con, "ORDER_WITHDRAWN", origin_due) == 1
        assert report_count(con, "ORDER_WITHDRAWN", fresh) == 0
        net.release_claim(con, fresh, "PAC0002")
        assert orders.withdraw_stale(con, now + 2, intermediate_enabled=False) == 0
        summary = orders.intermediate_rollover_report(con, now + 2)
        assert summary["historical_intermediate"]["shipments"] == 1 and summary["intermediate"]["shipments"] == 1
        assert orders.withdraw_stale(con, now + 2) == 1
        assert orders.withdraw_stale(con, now + 3) == 0
        net.record_flight(con, synthetic, {"arr": arrival, "status": "Delivered"}, proof_pirep, "PAC0001")
        assert report_count(con, "FLIGHT_ARRIVAL", fresh) == report_count(con, "ORDER_WITHDRAWN", fresh) == 1
        history = con.execute("SELECT details,to_station,pirep_id FROM cargo_movements WHERE event_key=?",
                              (f"withdrawn:{fresh}",)).fetchone()
        assert history["to_station"] is None and history["pirep_id"] is None
        assert json.loads(history["details"])["pieces"] == 4
    assert cargo(fresh)["status"] == "WITHDRAWN" and json.loads(cargo(fresh)["data"])["deadline"] == cutoff
    assert cargo(external_booked)["status"] == "AT_STATION" and cargo(ambiguous_external)["status"] == "BOOKED"
    assert cargo(booked)["status"] == "BOOKED" and cargo(interline)["status"] == "AT_STATION"
    assert cargo(historical)["status"] == cargo(malformed)["status"] == "AT_STATION"

    # The advisory report and full-population counters work across the 300-row display limit.
    active = book()
    with patch.object(A, "hoppie_auto_send"):
        assert owner.post("/api/acars/app/start", json={"requested_at": active["requested_at"]}).status_code == 200
    with closing(A.db()) as con, con:
        for tag in range(1000, 1301):
            order(con, tag, now, accepted=False)
        con.execute("UPDATE cargo_shipments SET data='not-json' WHERE id=?", (malformed,))
        for index in ("idx_cargo_reservation", "idx_cargo_booked_origin", "idx_cargo_status_updated"):
            con.execute(f"DROP INDEX {index}")
        before_upgrade = {r["id"]: tuple(r) for r in con.execute("SELECT * FROM cargo_shipments")}
        bid_before = con.execute("SELECT data FROM bookings WHERE pilot_id='PAC0001'").fetchone()[0]
    with closing(A.db()) as con:
        A.prepare_database(con)
        assert before_upgrade == {r["id"]: tuple(r) for r in con.execute("SELECT * FROM cargo_shipments")}
        assert bid_before == con.execute("SELECT data FROM bookings WHERE pilot_id='PAC0001'").fetchone()[0]
    overview = owner.get("/api/cargo/overview").json
    assert overview["counts"]["dwell_over_72h"] >= 301 and overview["counts"]["deadline_overdue"] >= 1
    assert overview["counts"]["missing_deadline"] >= 302 and overview["counts"]["unknown_dwell"] >= 1
    listing = owner.get("/api/cargo/shipments?view=waiting").json
    assert listing["truncated"] and len(listing["shipments"]) == 300 < listing["total"]
    assert listing["total_weight_lbs"] > sum(row["gross_weight_lbs"] for row in listing["shipments"])
    disposition = owner.get("/api/cargo/shipments?view=external").json
    assert disposition["total"] == 2 and {row["id"] for row in disposition["shipments"]} == {fresh, origin_due}

    snapshot, output = folder / "cargo-with-spaces ?.db", folder / "report.json"
    with closing(A.db()) as source, closing(sqlite3.connect(snapshot)) as destination:
        source.backup(destination)
    before = hashlib.sha256(snapshot.read_bytes()).digest()
    subprocess.run([sys.executable, ROOT / "tools/cargo_integrity.py", snapshot, "--snapshot-at",
                    datetime.fromtimestamp(now + 5, timezone.utc).isoformat(), "--json", output], check=True)
    info = json.loads(output.read_text())
    assert hashlib.sha256(snapshot.read_bytes()).digest() == before
    assert {"historical_intermediate", "booked_without_owning_booking", "partner_mirror_and_local_custody_need_review",
            "tracking_start_or_recovery_checkpoint"} <= {
        row["issue"] for row in info["findings"]}
    assert "Synthetic shipper" not in output.read_text() and info["live_activity_coverage"] is False


if __name__ == "__main__":
    with TemporaryDirectory(prefix="pac-dc01-test-") as path:
        folder = Path(path)
        os.environ["PAC_DATA_DIR"] = path
        shutil.copy2(ROOT / "data/runways.json", folder)
        import app
        exercise(app, folder)
    print("ok DC-01 release, rollover, transaction rollback, and read-only reconciliation")
