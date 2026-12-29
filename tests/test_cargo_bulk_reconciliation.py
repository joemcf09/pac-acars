"""Bulk approval preserves per-AWB proof through retries, custody changes and cancellation."""

from contextlib import closing
import json
import time

from test_cargo_legacy_reconciliation import OWNER, UNITS, add_movement, balances, cancelled_transfer
from test_dc03b_manifest import warehouse
from test_soc_operations import setup

INTEGRITY = "/api/staff/cargo-demand/integrity"
BULK = INTEGRITY + "/bulk"


def provisional(con, i):
    sid, awb = f"{i:032x}", f"901-{80000000+i}"
    owner = f"PAC0002:{100+i}"
    warehouse(con, sid, awb, UNITS, status="BOOKED", source=owner)
    con.execute("DELETE FROM cargo_movements WHERE shipment_id=?", (sid,))
    add_movement(con, sid, "BOOKED", 10, f"booking:{owner}:{sid}")
    add_movement(con, sid, "BOOKING_CANCELLED", 11, f"cancel:{sid}", {"action": "cancelled", "booking_key": owner})
    return sid, awb


def test_bulk_preview_retry_partial_cancel_and_preservation(tmp_path, monkeypatch):
    import app as A

    monkeypatch.setattr(A, "DB_PATH", tmp_path / "bulk.sqlite")
    monkeypatch.setattr(A, "SETTINGS_PATH", tmp_path / "bulk-settings.json")
    staff, pilot, _, observer, _ = setup(A)
    with closing(A.db()) as con, con:
        candidates = [provisional(con, i) for i in range(29)]
        cancelled_transfer(con, "transfer", "901-83000001", owner="PAC0004:50")
        warehouse(con, "unknown", "901-83000002", UNITS, status="BOOKED", source="PAC0999:55")
        warehouse(con, "partner", "901-83000003", UNITS, status="BOOKED", source="INTERLINE:fixture")
        add_movement(con, "partner", "BOOKING_CANCELLED", 11, "partner-cancel",
                     {"action": "cancelled", "booking_key": "INTERLINE:fixture"})
        warehouse(con, "completed", "901-83000004", UNITS, status="BOOKED", source="PAC0003:101")
        con.execute("INSERT INTO pireps(pilot_id,filed_at,booking_key,review_status,detail) VALUES ('PAC0003',102,'101','Accepted','{}')")
        history_count = con.execute("SELECT COUNT(*) FROM cargo_movements").fetchone()[0]
        protected = balances(con)
        ledger = [tuple(row) for row in con.execute("SELECT * FROM company_ledger ORDER BY id")]

    headers = {"X-Cargo-Confirmation": staff.get(INTEGRITY).get_json()["confirmation"]}
    for client in (pilot, observer):
        assert client.get(BULK).status_code == 403
        assert client.post(BULK + "/verify", json={"mode":"orphans"}, headers=headers).status_code == 403
    assert staff.post(BULK + "/verify", json={"mode":"orphans"}, headers=headers | {"Origin":"https://example.invalid"}).status_code == 403
    assert staff.post(BULK + "/verify", json={"mode":"orphans"}).status_code == 403

    def post(path, body, expected=200):
        response = staff.post(BULK + path, headers=headers, json=body)
        assert response.status_code == expected, response.get_json()
        return response.get_json()

    def detail(oid, **query):
        response = staff.get(BULK + "/" + oid, query_string=query)
        assert response.status_code == 200, response.get_json()
        return response.get_json()

    def start(body):
        return post("/verify", body)["operation"]

    assert staff.post(INTEGRITY + "/scan", headers=headers).status_code == 200
    filtered = start(dict(mode="filtered", filters=dict(station="KDFW", finding="booked_without_owning_booking", min_weight=40_000)))
    data = detail(filtered)
    assert data["outcomes"]["A"] == {"count":29, "weight_lbs":29 * 41299}
    assert data["outcomes"]["B"]["count"] == 1
    assert data["outcomes"]["F"]["count"] == 1
    assert data["pages"] == 2
    shortlist = [data["records"][0]["shipment_id"], detail(filtered, page=2)["records"][0]["shipment_id"]]
    crossed = start(dict(mode="selected", ids=shortlist))
    assert detail(crossed)["outcomes"]["A"]["count"] == 2

    mixed = start(dict(mode="filtered", filters=dict(station="KDFW")))
    assert detail(mixed)["outcomes"]["E"]["count"] >= 2
    post("/" + mixed + "/preview", dict(outcome="A", ordinals=[row["ordinal"] for row in detail(mixed, outcome="E")["records"]]), 409)

    def approve(oid, **selection):
        path = "/" + oid
        post(path + "/preview", dict(outcome="A", **selection))
        review = detail(oid)["preview"]
        approved = dict(token=review["token"], confirmed=True, reason="Verified synthetic cancellation evidence")
        return review, approved

    other = start(dict(mode="orphans"))
    review, approved = approve(filtered, stations=["KDFW"])
    assert review["count"] == 29
    row = review["stations"][0]
    assert row["before"]["physical_lbs"] - row["after"]["physical_lbs"] == 29 * 41299
    assert row["before"]["available_lbs"] == row["after"]["available_lbs"]
    post("/" + filtered + "/approve", approved | {"token":"forged"}, 409)
    with closing(A.db()) as con, con:
        con.execute("UPDATE cargo_bulk_operations SET expires_at=? WHERE id=?", (time.time() - 1, filtered))
    post("/" + filtered + "/approve", approved, 409)
    _, approved = approve(filtered)
    with closing(A.db()) as con, con:
        con.execute("UPDATE pilots SET staff=1 WHERE id='PAC0002'")
    site_headers = {"X-Cargo-Confirmation":pilot.get(INTEGRITY).get_json()["confirmation"]}
    assert pilot.get(BULK + "/" + filtered).get_json()["may_modify"] is False
    assert pilot.post(BULK + "/" + filtered + "/approve", headers=site_headers, json=approved).status_code == 403
    post("/" + filtered + "/approve", approved)
    post("/" + filtered + "/approve", approved)
    _, overlap = approve(other)
    post("/" + other + "/approve", overlap, 409)

    # A human booking and new flight evidence appear before execution. Neither revised AWB may be repaired.
    with closing(A.db()) as con, con:
        con.execute("INSERT INTO bookings(pilot_id,requested_at,data) VALUES ('PAC0002',100,?)",
                    (json.dumps({"requested_at":100, "dispatch":{"shipments":[{"shipment_id":candidates[0][0]}]}}),))
        con.execute("INSERT INTO pireps(filed_at,status,detail) VALUES (2,'Delivered',?)",
                    (json.dumps({"dispatch":{"shipments":[{"awb":candidates[1][1]}]}}),))
        con.execute("""INSERT INTO otto_flights(id,actor,request_key,network,source_id,flight_number,asset_id,
            registration,aircraft,dep,arr,committed_at,out_at,in_at,block_min,flight_min,distance_nm,payload_lbs,
            fuel_used_lbs,status,detail)
            VALUES ('bulk-fixture','PAC0001','bulk-fixture','legacy','PAC7001','PAC7001','fixture',
            'N000TEST','B77F','KDFW','PANC',1,3,4,400,375,2500,41299,40000,'Settling',?)""",
            (json.dumps({"booking":{"dispatch":{"shipments":[{"shipment_id":candidates[3][0]}]}}}),))
        con.execute("UPDATE cargo_shipments SET reserved_booking_key='OTTO:bulk-fixture' WHERE id=?", (candidates[3][0],))
        con.execute("""CREATE TRIGGER fixture_abort BEFORE UPDATE OF status ON cargo_shipments
                       WHEN NEW.id = '00000000000000000000000000000002'
                       BEGIN SELECT RAISE(ABORT,'fixture failure'); END""")
    active = start(dict(mode="selected", ids=[candidates[0][0], candidates[3][0]]))
    assert detail(active)["outcomes"] == {"E":{"count":2, "weight_lbs":82598}}
    post("/" + filtered + "/step", dict(processed=0), 409)
    assert detail(filtered)["processed"] == 0
    with closing(A.db()) as con, con:
        con.execute("DROP TRIGGER fixture_abort")
    assert post("/" + filtered + "/step", dict(processed=0))["processed"] == 25
    assert post("/" + filtered + "/step", dict(processed=0))["processed"] == 25
    partial = detail(filtered)
    assert partial["counts"]["applied"] == 22
    assert partial["counts"]["skipped"] == 3
    assert partial["counts"]["queued"] == 4
    assert partial["actual_changes"]["KDFW"]["physical_lbs"] == -22 * 41299

    # Opening the same operation after interruption retains progress. Cancelling leaves committed batches intact.
    post("/" + filtered + "/cancel", {})
    assert post("/" + filtered + "/step", dict(processed=25))["state"] == "cancelled"
    assert detail(filtered)["counts"]["cancelled"] == 4
    assert any(row["id"] == filtered for row in staff.get(BULK).get_json()["history"])
    report = staff.get(BULK + "/" + filtered + "?format=csv")
    assert report.status_code == 200 and "Identity, custody or evidence changed" in report.get_data(as_text=True)

    # Recovery B has its own preview and approval.
    path = "/" + mixed
    post(path + "/preview", dict(outcome="B"))
    recovery = detail(mixed)["preview"]
    assert recovery["count"] == 1 and recovery["stations"][0]["after"]["available_lbs"] == 41299
    post(path + "/approve", dict(token=recovery["token"], confirmed=True, reason="Archived transfer cancellation"))
    assert post(path + "/step", dict(processed=0))["state"] == "complete"
    assert detail(mixed)["actual_changes"]["KDFW"]["available_lbs"] == 41299
    with closing(A.db()) as con, con:
        assert balances(con) == protected
        assert [tuple(row) for row in con.execute("SELECT * FROM company_ledger ORDER BY id")] == ledger
        assert con.execute("SELECT COUNT(*) FROM cargo_movements").fetchone()[0] == history_count + 23
        assert con.execute("SELECT COUNT(*) FROM pireps").fetchone()[0] == 2
        assert con.execute("SELECT status FROM otto_flights WHERE id='bulk-fixture'").fetchone()[0] == "Settling"
        assert dict(con.execute("SELECT status,COUNT(*) FROM cargo_shipments GROUP BY status")) == {
            "AT_STATION":1, "BOOKED":10, "WITHDRAWN":22}


def test_unlisted_cargo_preserves_booking_and_blocks_arrival(tmp_path, monkeypatch):
    import pytest
    import app as A
    import cargo_network

    monkeypatch.setattr(A, "DB_PATH", tmp_path / "booking-guard.sqlite")
    monkeypatch.setattr(A, "SETTINGS_PATH", tmp_path / "booking-guard-settings.json")
    setup(A)
    with closing(A.db()) as con, con:
        sid, _ = provisional(con, 0)
        other, _ = provisional(con, 1)
        con.execute("UPDATE cargo_shipments SET booking_key=? WHERE id=?", (OWNER, other))
        booking = {"requested_at":100, "dispatch":{"origin":{"icao":"KDFW"}, "shipments":[{"shipment_id":sid}]}}
        con.execute("INSERT INTO bookings(pilot_id,requested_at,data) VALUES ('PAC0002',100,?)", (json.dumps(booking),))
        # A conflicting manifest prevents one release. A worker cancellation rolls back the other release, too.
        con.execute("INSERT INTO bookings(pilot_id,requested_at,data) VALUES ('PAC0003',110,?)",
                    (json.dumps({"requested_at":110,"dispatch":{"shipments":[{"shipment_id":other}]}}),))
        assert not A.expire_booking(con, "PAC0002", booking)
        assert con.execute("SELECT COUNT(*) FROM bookings").fetchone()[0] == 2
        assert con.execute("SELECT COUNT(*) FROM cargo_shipments WHERE status='BOOKED'").fetchone()[0] == 2
        with pytest.raises(ValueError, match="missing from this arrival manifest"):
            cargo_network.record_arrival(con, booking, booking["dispatch"]["shipments"],
                                         {"arr":"PANC", "status":"Delivered"}, OWNER, "human", 200)
        con.execute("UPDATE cargo_shipments SET reserved_booking_key='OTTO:fixture'")
        with pytest.raises(ValueError, match="missing from this arrival manifest"):
            cargo_network.record_arrival(con, booking, booking["dispatch"]["shipments"],
                                         {"arr":"PANC", "status":"Delivered"}, "OTTO:fixture", "otto", 200)
        assert con.execute("SELECT COUNT(*) FROM cargo_movements WHERE event_type='FLIGHT_ARRIVAL'").fetchone()[0] == 0


def legacy_provisional(con, i):
    sid, awb = provisional(con, i)
    con.execute("DELETE FROM cargo_movements WHERE shipment_id=? AND event_type='BOOKING_CANCELLED'", (sid,))
    return sid, awb


def test_administrative_legacy_withdrawal_requires_signed_cohort_and_rechecks_custody(tmp_path, monkeypatch):
    import app as A
    import cargo_reconciliation as repair

    monkeypatch.setattr(A, "DB_PATH", tmp_path / "administrative.sqlite")
    monkeypatch.setattr(A, "SETTINGS_PATH", tmp_path / "administrative-settings.json")
    staff, pilot, _, _, _ = setup(A)
    with closing(A.db()) as con, con:
        eligible = [legacy_provisional(con, i) for i in range(28)]
        active, pending, moved, partner, recognized, deck, incomplete, late = [
            legacy_provisional(con, i)[0] for i in range(100, 108)]
        # Retaining an archived booking (with no transport) does not bar eligibility.
        con.execute("""INSERT INTO manual_pirep_booking_snapshots
            (pilot_id,booking_key,flight,dep,arr,aircraft,booked_at) VALUES ('PAC0002','101','PAC7001','KDFW','PANC','B77F',101)""")
        con.execute("INSERT INTO bookings(pilot_id,requested_at,data) VALUES ('PAC0002',200,?)",
                    (json.dumps({"requested_at":200, "dispatch":{"shipments":[{"shipment_id":active}]}}),))
        con.execute("INSERT INTO pireps(filed_at,review_status,detail) VALUES (100,'Pending',?)",
                    (json.dumps({"cargo_settlement":{"plan":{"lines":[{"id":pending}]}}}),))
        add_movement(con, moved, "FLIGHT_ARRIVAL", 30, "fixture-arrival")
        con.execute("UPDATE cargo_shipments SET data=json_set(data,'$.interline',1) WHERE id=?", (partner,))
        con.execute("INSERT INTO cargo_commercial_operations(operation,state,result) VALUES ('fixture','settled',?)",
                    (json.dumps({"items":[{"shipment_id":recognized,"amount_cents":2000}]}),))
        con.execute("UPDATE bookings SET data=json_set(data,'$.rotation_aboard',json(?))", (json.dumps({deck:[0]}),))
        con.execute("DELETE FROM cargo_movements WHERE shipment_id=?", (incomplete,))
        con.execute("DELETE FROM cargo_movements WHERE shipment_id=?", (late,))
        financial = [list(map(tuple, con.execute("SELECT * FROM " + table))) for table in
                     ("cargo_commercial_operations", "cargo_commercial_effects", "wallet", "company_ledger")]
    headers = {"X-Cargo-Confirmation":staff.get(INTEGRITY).get_json()["confirmation"]}
    assert pilot.post(BULK + "/verify", headers=headers, json={"mode":"legacy"}).status_code == 403

    def post(path, body, code=200):
        response = staff.post(path, headers=headers, json=body)
        assert response.status_code == code, response.get_json()
        return response.get_json()

    operation = post(BULK + "/verify", {"mode":"legacy"})["operation"]
    path = BULK + "/" + operation
    data = staff.get(path).get_json()
    assert data["outcomes"]["G"] == {"count":28, "weight_lbs":28 * 41299}
    assert data["outcomes"]["E"]["count"] == 6
    assert data["outcomes"]["F"]["count"] == 2
    assert data["pages"] == 2
    post(path + "/preview", {"outcome":"G"})
    preview = staff.get(path).get_json()["preview"]
    assert preview["count"] == 28
    station = preview["stations"][0]
    assert station["before"]["physical_lbs"] - station["after"]["physical_lbs"] == 28 * 41299
    assert station["before"]["available_lbs"] == station["after"]["available_lbs"]
    reason = "Owner-approved legacy withdrawal fixture"
    approval = {"token":preview["token"], "reason":reason, "confirmed":True, "acknowledged":True}
    post(path + "/approve", approval | {"acknowledged":False}, 409)
    post(path + "/approve", approval | {"token":"wrong signature"}, 409)
    with closing(A.db()) as con, con:
        con.execute("UPDATE cargo_bulk_operations SET preview=json_set(preview,'$.token','forged') WHERE id=?", (operation,))
    assert "signature" in post(path + "/approve", approval | {"token":"forged"}, 409)["error"]
    post(path + "/preview", {"outcome":"G"})
    preview = staff.get(path).get_json()["preview"]
    approval["token"] = preview["token"]
    with closing(A.db()) as con, con:
        con.execute("""UPDATE cargo_bulk_records SET evidence=json_set(evidence,'$.review','changed')
            WHERE operation=? AND ordinal=1""", (operation,))
    assert "cohort" in post(path + "/approve", approval, 409)["error"]
    post(path + "/preview", {"outcome":"G"})
    approval["token"] = staff.get(path).get_json()["preview"]["token"]
    post(path + "/approve", approval)

    with closing(A.db()) as con, con:
        con.execute("""INSERT INTO pireps(filed_at,review_status,detail) VALUES (200,'Pending',?)""",
                    (json.dumps({"cargo_settlement":{"plan":{"lines":[{"id":eligible[0][0]}]}}}),))
        con.execute("CREATE TABLE diagnostic_snapshot (profile TEXT, projection_version INTEGER)")
    assert "read-only" in post(path + "/step", {"processed":0}, 409)["error"]
    with closing(A.db()) as con, con:
        con.execute("DROP TABLE diagnostic_snapshot")
    assert post(path + "/step", {"processed":0})["processed"] == 25
    assert post(path + "/step", {"processed":0})["processed"] == 25
    assert post(path + "/step", {"processed":25}) == dict(operation=operation,state="complete",processed=28)
    assert post(path + "/step", {"processed":28})["processed"] == 28
    result = staff.get(path).get_json()
    assert result["applied_outcomes"] == {"G":27}
    assert result["counts"]["skipped"] == 1
    assert result["actual_changes"]["KDFW"]["physical_lbs"] == -27 * 41299
    sid, awb = eligible[1]
    shipment_path = "/api/cargo/shipments/" + sid
    limited_event = pilot.get(shipment_path).get_json()["movements"][-1]
    admin_event = staff.get(shipment_path).get_json()["movements"][-1]
    assert limited_event["details"] == {} and limited_event["pilot_id"] is None
    assert admin_event["details"]["reason"] == reason
    with closing(A.db()) as con:
        tracking = A.cargo_track.lookup(con, awb)
        assert tracking["status_text"] == "Administratively withdrawn by PAC"
        assert reason not in json.dumps(tracking)
        events = con.execute("SELECT * FROM cargo_movements WHERE event_type=?", (repair.ADMIN_LEGACY_EVENT,)).fetchall()
        assert len(events) == 27
        assert all(row["pilot_id"] == "PAC0001" for row in events)
        for row in events:
            evidence = json.loads(row["details"])
            assert (evidence["operation"], evidence["reason"]) == (operation, reason)
            assert evidence["eligibility"]["historical_cancellation_retained"] is False
            assert evidence["eligibility"]["booking_movements"]
        assert [list(map(tuple, con.execute("SELECT * FROM " + table))) for table in
                ("cargo_commercial_operations", "cargo_commercial_effects", "wallet", "company_ledger")] == financial
        assert all(con.execute("SELECT status FROM cargo_shipments WHERE id=?", (sid,)).fetchone()[0] == "BOOKED"
                   for sid in [active, pending, moved, partner, recognized, deck, incomplete, late, eligible[0][0]])
