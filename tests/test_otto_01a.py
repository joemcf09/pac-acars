"""Verify time compression through ordinary Otto arrival, including authorization and recovery."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timezone
import json
import sqlite3
import time
from unittest.mock import patch

from otto_fixtures import dispatch_body, policy, stock, submit
from test_staff_schedules import PASSWORD, json_ok


def verify_upgrade(app, flight_id):
    import otto
    import system_flights

    with closing(app.db()) as source, closing(sqlite3.connect(":memory:")) as snapshot, snapshot:
        snapshot.row_factory = sqlite3.Row
        source.backup(snapshot)
        snapshot.execute("DROP VIEW flight_operations")
        snapshot.execute("DROP TABLE otto_expedite_policy")
        for field in ("loading_mode", "expedited_at", "expedited_by", "expedite_reason"):
            snapshot.execute(f"ALTER TABLE otto_flights DROP COLUMN {field}")
        snapshot.execute("""UPDATE otto_flights SET detail=json_remove(detail,'$.loading_mode','$.volume_m3',
            '$.available_volume_m3','$.onboard_fuel_lbs','$.uplift_lbs')""")
        query = "SELECT * FROM otto_flights WHERE id=?"
        original = dict(snapshot.execute(query, (flight_id,)).fetchone())
        system_flights.migrate(snapshot)
        system_flights.migrate(snapshot)
        upgraded = dict(snapshot.execute(query, (flight_id,)).fetchone())
        assert {key: upgraded[key] for key in original} == original
        assert upgraded["loading_mode"] == "commercial" and upgraded["status"] == "Enroute"
        assert otto.projection(json.loads(upgraded["detail"]))["loading_mode"] == "commercial"
        assert otto.policy(snapshot)["allow_expedite"] == 0


def test_expedited_cargo_and_positioning():
    import app as A
    import aircraft_fuel
    import otto
    import schedule_operations
    import va

    now = int(time.time())
    client = A.app.test_client()
    json_ok(client.post("/api/auth/setup", json={"password": PASSWORD}))
    json_ok(client.post("/api/settings", json={"volumetric_loading": True, "cargo_orders_enabled": False}))
    fuel = json_ok(client.get("/api/staff/fuel"))
    json_ok(client.post("/api/staff/fuel", headers={"X-Fuel-CSRF": fuel["csrf"]}, json={
        "policy": fuel["policy"], "manual": fuel["manual"], aircraft_fuel.ACCOUNTING_SETTING: True
    }))
    nonce = policy(client, True, 20)
    header = {"X-Otto-Confirmation": nonce}
    delivery, position, normal, transfer = [
        stock(A, 1, now=now, destination=dest)[0] for dest in ("PANC", "PANC", "PANC", "KCVG")
    ]

    schedules = json_ok(client.get("/api/staff/otto/schedules?size=25"))
    last = json_ok(client.get("/api/staff/otto/schedules?size=25&page=1000"))
    assert schedules["total"] > 60 and len(schedules["schedules"]) == 25 and last["page"] > 1
    assert not {r["id"] for r in schedules["schedules"]} & {r["id"] for r in last["schedules"]}
    routes = json_ok(client.get("/api/staff/otto/schedules?flight=PAC7001&dep=VHHH&arr=PANC&type=B77F&ready=1&freight=1"))
    assert routes["total"] == 1 and routes["schedules"][0]["aircraft_count"] >= 4
    assert routes["schedules"][0]["freight_lbs"] == 16000
    plan = json_ok(client.get(f"/api/staff/otto/options?network=legacy&source_id=PAC7001&registration={position[0]}"))
    assert plan["location"] == "VHHH" and plan["room_lbs"] > 4000 and plan["volume_m3"] > 0

    departure = datetime.fromtimestamp(now + 600, timezone.utc).isoformat()
    empty = dict(dispatch_body("PAC7001", position, departure=departure), cargo_ids=[], loading_mode="positioning")
    for body in (empty, dict(empty, loading_mode="commercial"), dict(empty, cargo_ids=[position[1]], confirm_empty=True)):
        resp = client.post("/api/staff/otto/dispatch", json=dict(body, action="preview"), headers=header)
        assert resp.status_code == 409, resp.get_json()
    _, tariff = submit(client, nonce, dispatch_body("PAC7001", delivery, departure=departure), commit=False)
    assert tariff["pricing"] == "Tariff" and tariff["revenue"] == 0 and tariff["zero_reason"]
    json_ok(client.post("/api/settings", json={"volumetric_loading": False}))
    jobs = {label: submit(client, nonce, body) for label, body in (
        ("cargo", dispatch_body("PAC7001", delivery, departure=departure)),
        ("position", dict(empty, confirm_empty=True)),
        ("normal", dispatch_body("PAC7001", normal, departure=departure)),
        ("transfer", dispatch_body("PAC7001", transfer, departure=departure)),
    )}
    cargo_id, positioning_id, normal_id, transfer_id = [jobs[key][0] for key in jobs]
    planned = jobs["cargo"][2]["planned_in"]
    assert jobs["position"][2]["revenue"] == 0 < jobs["position"][2]["cost"]
    assert jobs["position"][2]["shipments"] == []
    assert json_ok(client.get("/api/live"))["automated"] == []
    assert otto.advance(A.db, A.app.logger, lambda: now+600) == (4, 0)
    verify_upgrade(A, cargo_id)

    def finish(flight_id, token=nonce, **fields):
        return client.post(f"/api/staff/otto/{flight_id}/expedite", headers={"X-Otto-Confirmation": token},
                           json=dict({"reason": "Staging time compression", "confirmed": True}, **fields))

    with patch.object(otto.time, "time", return_value=now+660):
        assert finish(cargo_id).status_code == 403  # Administrator and dispatcher, without the separate grant.
    with closing(A.db()) as con, con:
        con.execute("""INSERT INTO staff_role_definitions VALUES
            ('otto_test_admin','Otto Test Admin','','','',0,0,0,'active',1,0,0,0)""")
        con.execute("INSERT INTO staff_role_permissions VALUES (?,?)", ("otto_test_admin", otto.EXPEDITE))
        con.execute("INSERT INTO roles VALUES ('PAC0001','otto_test_admin','Test',0)")
    with patch.object(otto.time, "time", return_value=now+660):
        assert finish(cargo_id).status_code == 409  # Explicit grant, default-disabled setting.
        assert not json_ok(client.get(f"/api/staff/otto/{cargo_id}"))["can_expedite"]
        current = json_ok(client.get("/api/staff/otto-policy"))
        json_ok(client.post("/api/staff/otto-policy", headers=header, json=dict(
            enabled=False, maximum=20, confirmed=True, reason="Exercise independent expedite switch",
            allow_expedite=True, revision=current["revision"])))
        assert json_ok(client.get(f"/api/staff/otto/{cargo_id}"))["can_expedite"]
        assert finish(cargo_id, token="invalid").status_code == 403
        assert finish(cargo_id, confirmed=False).status_code == 409
        assert finish(cargo_id, reason=" ").status_code == 409
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(lambda _: finish(cargo_id).status_code, range(2)))
        assert sorted(results) == [202, 409]
        assert finish(positioning_id).status_code == finish(transfer_id).status_code == 202
        member_response = client.get("/api/live")
        assert member_response.cache_control.private and member_response.cache_control.no_store
        member_map = json_ok(member_response)["automated"]
        assert len(member_map) == 4 and all("reg" in r and "pilot_id" not in r for r in member_map)
        assert A.app.test_client().get("/api/live").status_code == 401
        json_ok(client.post("/api/settings", json={"live_map_public": True}))
        public = json_ok(A.app.test_client().get("/api/live"))["automated"]
        assert not {"reg", "payload_lbs", "actor", "cost", "awb"} & public[0].keys()

    advance = lambda instant: otto.advance(A.db, A.app.logger, lambda: instant)
    move = va.apply_airframe_movement

    def fail_selected(con, row, *args, **kwargs):
        if row["reg"] == delivery[0]:
            raise RuntimeError("Synthetic failure after cargo movement")
        return move(con, row, *args, **kwargs)

    with patch.object(va, "apply_airframe_movement", fail_selected):
        assert advance(now+670) == (5, 1)
    with closing(A.db()) as con:
        failed = con.execute("SELECT * FROM otto_flights WHERE id=?", (cargo_id,)).fetchone()
        assert failed["issue"] and failed["status"] == "Settling" and failed["arrived_at"] == now+660
        assert con.execute("SELECT status FROM airframes WHERE reg=?", (delivery[0],)).fetchone()[0] == "Booked"
        assert con.execute("SELECT reserved_booking_key FROM cargo_shipments WHERE id=?", (delivery[1],)).fetchone()[0] == "OTTO:" + cargo_id
    assert {r["id"] for r in json_ok(client.get("/api/live"))["automated"]} == {cargo_id, normal_id}
    with ThreadPoolExecutor(2) as pool:
        outcomes = list(pool.map(lambda _: advance(planned+60), range(2)))
    assert sum(processed for processed, _ in outcomes) == 3 and not any(error for _, error in outcomes)
    assert not json_ok(client.get("/api/live"))["automated"]
    with patch.object(otto.time, "time", return_value=now+660):
        assert finish(cargo_id).status_code == 409

    with closing(A.db()) as con:
        rows = {r["id"]: r for r in con.execute("SELECT * FROM otto_flights")}
        expedited, ordinary = rows[cargo_id], rows[normal_id]
        assert expedited["revenue"] == ordinary["revenue"] > 0
        assert expedited["cost"] == ordinary["cost"] and expedited["block_min"] == ordinary["block_min"]
        assert expedited["out_at"] == ordinary["out_at"] and expedited["in_at"] == ordinary["in_at"] == planned
        assert expedited["expedited_at"] == now+660 < expedited["completed_at"]
        assert expedited["expedited_by"] == "PAC0001" and expedited["expedite_reason"] == "Staging time compression"
        assert rows[positioning_id]["status"] == "Completed" and rows[positioning_id]["revenue"] == 0
        assert con.execute("SELECT COUNT(*) FROM cargo_shipments").fetchone()[0] == 4
        for flight, frame in [(cargo_id, delivery), (positioning_id, position), (normal_id, normal), (transfer_id, transfer)]:
            record = rows[flight]
            tail = con.execute("SELECT * FROM airframes WHERE reg=?", (frame[0],)).fetchone()
            assert (tail["location"], tail["status"], tail["cycles"], tail["fuel_observation_otto_id"]) == ("PANC", "Available", 1, flight)
            assert abs(tail["hours_since_heavy"] - record["flight_min"]/60) < .01
            after = json.loads(record["detail"])["fuel"]["block"] - record["fuel_used_lbs"]
            assert tail["fuel_onboard_lbs"] == after
        states = dict(con.execute("SELECT id,status FROM cargo_shipments"))
        assert states == {delivery[1]: "DELIVERED", normal[1]: "DELIVERED", position[1]: "AT_STATION", transfer[1]: "AT_STATION"}
        assert con.execute("SELECT current_station FROM cargo_shipments WHERE id=?", (transfer[1],)).fetchone()[0] == "PANC"
        assert con.execute("SELECT COUNT(*) FROM otto_audit WHERE event='completed'").fetchone()[0] == 4
        assert con.execute("SELECT COUNT(*) FROM pireps").fetchone()[0] == 0
        assert set(r[0] for r in con.execute("SELECT category FROM flight_operations WHERE source='otto'")) == {"Otto cargo","Otto positioning"}
    with patch.object(otto.time, "time", return_value=now+660):
        history = json_ok(client.get("/api/staff/otto?tab=history&sort=flight_number&dir=asc"))
        record = json_ok(client.get(f"/api/staff/otto/{cargo_id}"))
    assert len(history["flights"]) == history["total"] == 4
    assert record["timing"]["expedited_at"] == now+660
    assert sum(event["event"] == "expedited_arrival_requested" for event in record["events"]) == 1
    assert not record["can_expedite"]
    with closing(A.db()) as con:
        assert schedule_operations.mode(con)["mode"] == "legacy"
