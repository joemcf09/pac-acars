"""Exercise read-only evidence and conservative, revalidated custody recovery."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import time

from test_dc03b_manifest import pieces, warehouse
from test_soc_operations import setup


ENDPOINT = "/api/staff/cargo-demand/integrity"
OWNER = "PAC0002:100"
UNITS = pieces([20_000.5, 21_298.5])


def add_movement(con, sid, event, at, key, details=None):
    con.execute("""INSERT INTO cargo_movements(shipment_id,event_key,event_type,event_time,to_station,status,details)
        VALUES (?,?,?,?,'KDFW','BOOKED',?)""", (sid, key, event, at, json.dumps(details or {})))


def cancelled_transfer(con, sid, awb, owner=OWNER):
    warehouse(con, sid, awb, UNITS, status="BOOKED")
    con.execute("UPDATE cargo_shipments SET reserved_booking_key=?,reserved_previous_status='AT_STATION' WHERE id=?",
                (owner, sid))
    add_movement(con, sid, "TRANSFER_BOOKED", 10, f"transfer-booking:{owner}:{sid}")
    add_movement(con, sid, "TRANSFER_CANCELLED", 11, f"fixture-cancel:{sid}", {"action": "cancelled", "booking_key": owner})


def preview(staff, headers, *awbs):
    result = staff.post(ENDPOINT + "/repair", headers=headers, json={"awbs": list(awbs)})
    assert result.status_code == 200, result.get_json()
    return result.get_json()


def approval(plan):
    return {"apply": True, "operation": plan["operation"], "preview": plan["preview"], "approved": plan["comparison"],
            "confirmed": True, "reason": "Verified against synthetic archived custody evidence"}


def balances(con):
    queries = ("SELECT id,awb,pieces,gross_weight_lbs FROM cargo_shipments ORDER BY id",
               "SELECT * FROM cargo_commercial_terms", "SELECT * FROM cargo_commercial_effects", "SELECT * FROM wallet")
    return [[tuple(row) for row in con.execute(query)] for query in queries]


def test_recovery_requires_custody_evidence_and_signed_approval(tmp_path, monkeypatch):
    import app as A
    import cargo_reconciliation as R
    import finance_reporting

    monkeypatch.setattr(A, "DB_PATH", tmp_path / "legacy.sqlite")
    staff, pilot, _, observer, _ = setup(A)
    claim, transfer, temporary, unknown, partner = [f"901-8300000{i}" for i in range(5)]
    with closing(A.db()) as con, con:
        assert con.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
        warehouse(con, "claim", claim, UNITS)
        con.execute("UPDATE cargo_shipments SET claimed_by='PAC0002',claimed_until=2 WHERE id='claim'")
        cancelled_transfer(con, "transfer", transfer)
        warehouse(con, "temporary", temporary, UNITS, status="BOOKED", source=OWNER)
        con.execute("DELETE FROM cargo_movements WHERE shipment_id='temporary'")
        add_movement(con, "temporary", "BOOKED", 10, f"booking:{OWNER}:source")
        add_movement(con, "temporary", "BOOKING_CANCELLED", 11, "temporary-cancel", {"action": "cancelled", "booking_key": OWNER})
        warehouse(con, "unknown", unknown, UNITS, status="BOOKED", source="PAC0003:50")
        con.execute("UPDATE cargo_shipments SET data=json_set(data,'$.connection','invalid') WHERE id='unknown'")
        warehouse(con, "partner", partner, UNITS, source="INTERLINE:fixture")
        con.execute("UPDATE cargo_shipments SET claimed_by='PAC0002',claimed_until=2 WHERE id='partner'")
        before = balances(con)
        snapshot = list(con.iterdump())
        inspection = R.inspect(con, time.time())
        assert list(con.iterdump()) == snapshot
        rows = {row["awb"]: row for row in inspection["rows"]}
        assert "booked_without_owning_booking" in rows[unknown]["findings"]
        assert "invalid_routing_reference" in rows[unknown]["findings"]
        assert rows[partner]["classification"] == "Protected"

    headers = {"X-Cargo-Confirmation": staff.get(ENDPOINT).get_json()["confirmation"]}
    for client in (pilot, observer):
        assert client.get(ENDPOINT + "/history").status_code == 403
        assert client.post(ENDPOINT + "/repair", headers=headers, json={"awbs": [claim]}).status_code == 403
    for awb in (unknown, partner):
        assert preview(staff, headers, awb)["preview"] is None
    plan = preview(staff, headers, claim, transfer, temporary)
    assert [row["recovery"] for row in plan["comparison"]] == [
        "release_expired_claim", "release_cancelled_transfer", "withdraw_cancelled_provisional"]
    request = approval(plan)
    for bad in (request | {"confirmed": False}, request | {"reason": " "}, request | {"preview": "forged"}):
        assert staff.post(ENDPOINT + "/repair", headers=headers, json=bad).status_code == 409
    with closing(A.db()) as con, con:
        con.execute("""CREATE TRIGGER fixture_abort BEFORE UPDATE OF status ON cargo_shipments
                       WHEN NEW.id='temporary' BEGIN SELECT RAISE(ABORT,'fixture failure'); END""")
    assert staff.post(ENDPOINT + "/repair", headers=headers, json=request).status_code == 409
    with closing(A.db()) as con, con:
        assert con.execute("SELECT claimed_by FROM cargo_shipments WHERE id='claim'").fetchone()[0] == "PAC0002"
        assert con.execute("SELECT status FROM cargo_shipments WHERE id='transfer'").fetchone()[0] == "BOOKED"
        assert con.execute("SELECT COUNT(*) FROM cargo_manifest_repairs").fetchone()[0] == 0
        con.execute("DROP TRIGGER fixture_abort")
    with finance_reporting.snapshot(A.DB_PATH) as (reader, _):
        result = staff.post(ENDPOINT + "/repair", headers=headers, json=request)
        assert reader.execute("SELECT COUNT(*) FROM cargo_manifest_repairs").fetchone()[0] == 0
    assert result.status_code == 200, result.get_json()
    assert staff.post(ENDPOINT + "/repair", headers=headers, json=request).get_json() == result.get_json()
    assert staff.post(ENDPOINT + "/repair", headers=headers, json=request | {"reason":"Changed approval"}).status_code == 409
    history = staff.get(ENDPOINT + "/history").get_json()["history"]
    assert [entry["reason"] for entry in history] == [request["reason"]]
    assert len(history[0]["changes"]) == 3
    assert staff.post(ENDPOINT + "/repair", headers=headers, json={"reverse":plan["operation"]}).status_code == 409
    with closing(A.db()) as con:
        assert balances(con) == before
        assert dict(con.execute("SELECT id,status FROM cargo_shipments")) == {
            "claim": "AT_STATION", "transfer": "AT_STATION", "temporary": "WITHDRAWN",
            "unknown": "BOOKED", "partner": "AT_STATION"}


def test_repair_revalidates_concurrent_booking_and_retained_manifests(tmp_path, monkeypatch):
    import app as A

    monkeypatch.setattr(A, "DB_PATH", tmp_path / "concurrent.sqlite")
    staff, *_ = setup(A)
    awb = "901-83100000"
    with closing(A.db()) as con, con:
        cancelled_transfer(con, "shipment", awb)
    headers = {"X-Cargo-Confirmation": staff.get(ENDPOINT).get_json()["confirmation"]}
    request = approval(preview(staff, headers, awb))
    with ThreadPoolExecutor(max_workers=1) as executor:
        with closing(A.db()) as con, con:
            con.execute("BEGIN IMMEDIATE")
            con.execute("INSERT INTO bookings(pilot_id,requested_at,data) VALUES ('PAC0002',100,?)",
                        (json.dumps({"requested_at":100, "dispatch":{"shipments":[{"awb":awb, "shipment_id":"shipment"}]},
                                     "release_start":{"at":101,"requested_at":100}}),))
            pending = executor.submit(staff.post, ENDPOINT + "/repair", headers=headers, json=request)
        assert pending.result(timeout=10).status_code == 409
    assert preview(staff, headers, awb)["preview"] is None
    with closing(A.db()) as con, con:
        assert con.execute("SELECT reserved_booking_key FROM cargo_shipments WHERE id='shipment'").fetchone()[0] == OWNER
        con.execute("DELETE FROM bookings WHERE pilot_id='PAC0002'")
        con.execute("INSERT INTO pireps(filed_at,status,detail) VALUES (1,'Delivered',?)",
                    (json.dumps({"dispatch":{"shipments":["malformed", {"awb":awb}]}}),))
    assert preview(staff, headers, awb)["comparison"][0]["classification"] == "Protected"


def test_interrupted_active_and_technical_stop_custody():
    import cargo_legacy as legacy

    index = legacy.CustodyIndex(
        owners={legacy.owner_identity(OWNER): {"fixture"}},
        otto={"OTTO:enroute": "Enroute", "OTTO:settling": "Settling", "OTTO:completed": "Completed",
              "OTTO:cancelled": "Cancelled"},
        rotations={"ROT:active": "active", "ROT:review": "review"},
        pending_reports={legacy.owner_identity("PAC0003:200")},
        reports={legacy.owner_identity("PAC0003:200"), legacy.owner_identity("PAC0003:100")})
    base = {"id":"fixture", "awb":"901-83000000", "status":"BOOKED", "booking_key":"ORDER:fixture",
            "reserved_previous_status":"AT_STATION", "current_station":"KDFW","origin":"KDFW","destination":"PANC"}
    for key, aboard, category, code in [
        (OWNER, False, "booked", None), ("OTTO:enroute", False, "airborne", None),
        ("OTTO:settling", False, "settling", "pending_arrival_settlement"),
        ("OTTO:completed", False, "unresolved", "booked_after_completed_operation"),
        ("OTTO:cancelled", False, "unresolved", "cancelled_otto_reservation_requires_review"),
        ("ROT:active", True, "retained_aboard", "retained_rotation_custody"),
        ("ROT:review", True, "retained_aboard", "retained_rotation_custody"),
        ("PAC0003:100", False, "booked", "booked_after_completed_operation"),
        ("PAC0003:200", False, "settling", "pending_arrival_settlement"),
    ]:
        found, custody = legacy.assess(dict(base, reserved_booking_key=key), {}, [], index, (set(), set()), 1000, onboard=aboard)
        assert custody["category"] == category
        assert not custody["recovery"]
        if code:
            assert code in found
