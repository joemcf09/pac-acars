"""MX-01/MX-02 isolated service and HTTP acceptance."""
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import json
import os
import shutil
import tempfile
import time
from types import SimpleNamespace
from unittest.mock import patch

import pytest

ROOT = "/api/staff/mx"
PASSWORD = "Synthetic-Maintenance-2026"


@pytest.fixture(scope="module")
def app_fixture():
    with tempfile.TemporaryDirectory(prefix="pac-mx-program-") as folder, patch.dict(os.environ, PAC_DATA_DIR=folder, PAC_STAGING="1"):
        shutil.copy2(Path(__file__).resolve().parents[1] / "data/runways.json", folder)
        import app
        import auth
        import company
        client = app.app.test_client()
        assert client.post("/api/auth/setup", json={"password": PASSWORD}).status_code == 200
        with closing(app.db()) as con, con:
            for pid, role in (("PAC0091", "fleet_mgr"), ("PAC0092", "scheduler")):
                con.execute("INSERT INTO pilots(id,name,status,checkride) VALUES (?,?,'Active','Passed')", (pid, role))
                company.assign(con, pid, role)
            con.execute("INSERT INTO staff_role_permissions VALUES ('scheduler','fleet.mx.view')")
        for pid in ("PAC0091", "PAC0092"):
            auth._set_password(pid, PASSWORD)
        yield app, client


def ok(response, code=200):
    assert response.status_code == code, response.json
    return response.json


def post_fixture(client):
    scope = ok(client.get(ROOT))["confirmation"]
    return lambda path, body: client.post(ROOT + path, json=body, headers={"X-Maintenance-Confirmation": scope})


def test_maintenance_acceptance(app_fixture):
    app, client = app_fixture
    import heavy_check
    import maintenance as mx
    import maintenance_planning as planning
    import maintenance_staff
    import va

    now = time.time()
    with closing(app.db()) as con, con:
        con.execute("""INSERT INTO airframes(reg,type,location,status,hours,cycles,hours_since_check,hours_since_heavy)
            VALUES ('MX-C-TEST','B738F','KMIA','Available',9120,450,56,5988),
                   ('MX-B-TEST','B738F','KCVG','Available',10000,200,110,380),
                   ('MX-D-TEST','B738F','KCVG','Available',25000,300,400,2110),
                   ('MX-CAP','B738F','KCVG','Available',700,40,20,20)""")
        # An imported, already timed heavy check retains its elapsed timer.
        con.execute("""INSERT INTO airframes(reg,type,location,status,hours,hours_since_heavy,heavy_until)
            VALUES ('MX-LEGACY','B738F','KCVG',?,10000,6200,?)""", (heavy_check.IN_CHECK, now + 10 * mx.DAY))
        mx.migrate(con, now)
        frame = con.execute("SELECT * FROM airframes WHERE reg='MX-C-TEST'").fetchone()
        asset = frame["asset_id"]
        checks = {check["code"]: check for check in mx.progress(con, frame, now)}
        assert checks["A"]["hours_since"] == 56 and checks["C"]["hours_since"] == 5988
        assert checks["B"]["hours_since"] == checks["D"]["hours_since"] == 0
        assert checks["C"]["last_event"] is None and checks["C"]["basis"] == "simulated initialization"
        heavy_check.tick(con, now + 3600)
        assert con.execute("SELECT heavy_until FROM airframes WHERE reg='MX-LEGACY'").fetchone()[0] == now + 10 * mx.DAY
        assert not mx.enabled(con)

    manager, reader = app.app.test_client(), app.app.test_client()
    ok(manager.post("/api/auth/login", json=dict(pilot_id="PAC0091", password=PASSWORD)))
    ok(reader.post("/api/auth/login", json=dict(pilot_id="PAC0092", password=PASSWORD)))
    assert app.app.test_client().get(ROOT).status_code == 401
    read_post = post_fixture(reader)
    assert read_post("/providers", {}).status_code == 403
    assert read_post("/facilities", {}).status_code == 403
    assert read_post("/programs", {}).status_code == 403
    assert read_post("/orders", {}).status_code == 403
    assert reader.get(ROOT + "/activation").status_code == 403
    mgr_post = post_fixture(manager)
    post = post_fixture(client)
    assert manager.post(ROOT + "/providers", json={}).status_code == 403
    assert manager.post(ROOT + "/providers", json={}, headers={"Origin": "https://example.invalid"}).status_code == 403
    assert mgr_post(f"/aircraft/{asset}/adjust", {}).status_code == 403

    provider = ok(mgr_post("/providers", dict(name="Synthetic MRO", kind="Commercial MRO", relationship="Fixture")))
    facility = dict(provider_id=provider["id"], airport="KCVG", active=True, checks=["LINE", "B", "C", "D"], types=["B738F"],
                    bays=1, sizes=["narrowbody"], hourly_cost=100, cost_multiplier=1.25)
    bay = ok(mgr_post("/facilities", dict(facility, name="Synthetic Bay One")))
    incompatible = ok(mgr_post("/facilities", dict(facility, name="Widebody Only", sizes=["widebody"])))
    options = ok(client.get(ROOT + "/recommend", query_string=dict(asset=asset, check="C")))["recommendations"]
    assert {r["airport"] for r in options if r["eligible"]} >= {"KCVG"}
    assert len([r for r in options if r["eligible"] and r["airport"] == "KCVG"]) == 2
    assert [r for r in options if r["facility_id"] == incompatible["id"]][0]["eligible"] is False
    assert [r for r in options if r["facility_id"] == bay["id"]][0]["estimate_usd"] == 12000

    program = mx.defaults()
    program["selector"] = "B738F"
    next(check for check in program["checks"] if check["code"] == "B")["cycles"] = 10
    next(check for check in program["checks"] if check["code"] == "D")["name"] = "Structural visit"
    saved = ok(mgr_post("/programs", program))
    assert saved["revision"] == 1
    assert mgr_post("/programs", program).status_code == 400

    preview = ok(client.get(ROOT + "/activation"))
    assert preview["enabled"] is False
    assert post("/activation", dict(revision="stale", confirmed=True, enabled=True, reason="fixture")).status_code == 400
    assert ok(post("/activation", dict(revision=preview["revision"], confirmed=True, enabled=True, reason="Reviewed fixture")))["enabled"]

    detail = ok(client.get(ROOT + f"/aircraft/{asset}"))["aircraft"]
    c = next(check for check in detail["checks"] if check["code"] == "C")
    assert c["hours_left"] == 12 and c["status"] == "Approaching due"
    assert c["forecast_basis"] == "Calendar"
    order = ok(mgr_post("/orders", dict(asset_id=asset, check_code="C", facility_id=bay["id"])))
    oid = "/orders/" + order["id"]
    assert mgr_post("/orders", dict(asset_id=asset, check_code="C", facility_id=bay["id"])).status_code == 400
    assert ok(mgr_post(oid + "/plan", dict(action="plan")))["state"] == "planned"
    start = now + 5 * 3600
    assert ok(mgr_post(oid + "/plan", dict(action="reserve", starts=start)))["state"] == "reserved"

    with closing(app.db()) as con, con:
        cap = planning.frame_for(con, con.execute("SELECT asset_id FROM airframes WHERE reg='MX-CAP'").fetchone()[0])
    cap_order = ok(mgr_post("/orders", dict(asset_id=cap["asset_id"], check_code="C", facility_id=bay["id"])))
    cap_path = "/orders/" + cap_order["id"] + "/plan"
    assert "bay" in ok(mgr_post(cap_path, dict(action="reserve", starts=start)), 400)["error"]
    assert ok(mgr_post(cap_path, dict(action="reserve", starts=start + 100 * 3600)))["state"] == "reserved"
    assert ok(mgr_post(cap_path, dict(action="cancel", notes="Synthetic capacity release")))["state"] == "cancelled"
    future = ok(mgr_post("/orders", dict(asset_id=cap["asset_id"], check_code="C", facility_id=bay["id"])))
    future_path = "/orders/" + future["id"] + "/plan"
    ok(mgr_post(future_path, dict(action="reserve", starts=start + 100 * 3600)))

    with patch.object(maintenance_staff, "time", SimpleNamespace(time=lambda: start + 5)):
        assert "not arrived" in ok(mgr_post(oid + "/work", dict(action="induct")), 400)["error"]

    # The existing paid ferry provides actual movement, usage and retry evidence.
    va.set_location("PAC0001", "KCVG")
    va.add_tx("PAC0001", "adjustment", 10000, "Synthetic ferry funds")
    quote = ok(client.post("/api/shop/reposition/quote", json=dict(reg="MX-C-TEST")))
    receipt = ok(client.post("/api/shop/reposition", json=dict(reg="MX-C-TEST", quote=quote["token"])))
    assert ok(client.post("/api/shop/reposition", json=dict(reg="MX-C-TEST", quote=quote["token"]))) == receipt
    with closing(app.db()) as con, con:
        arrived = planning.frame_for(con, asset)
        assert arrived["location"] == "KCVG" and arrived["cycles"] == 451 and arrived["hours"] > 9120
        assert con.execute("SELECT COUNT(*) FROM mx_movements WHERE asset_id=?", (asset,)).fetchone()[0] == 1
        cash_before = con.execute("SELECT COUNT(*),COALESCE(SUM(amount),0) FROM company_ledger").fetchone()
        # A real booking record must prevent induction, leaving the slot intact.
        con.execute("INSERT INTO bookings(pilot_id,data,requested_at) VALUES('PAC0091',?,?)",
                    (json.dumps(dict(airframe=arrived["reg"], mission=dict(category="Scheduled"))), now))
    current = start + 5
    with patch.object(maintenance_staff, "time", SimpleNamespace(time=lambda: current)):
        assert "commitments" in ok(mgr_post(oid + "/work", dict(action="induct")), 400)["error"]
        with closing(app.db()) as con, con:
            con.execute("DELETE FROM bookings WHERE pilot_id='PAC0091'")
        assert ok(mgr_post(oid + "/work", dict(action="induct")))["state"] == "in_maintenance"
        assert client.post("/api/shop/reposition/quote", json=dict(reg="MX-C-TEST")).status_code == 400
        assert client.post("/api/staff/airframes", json=dict(reg="MX-C-TEST", type="B738F", location="KCVG",
                                                               status="Available", reset_check=True)).status_code == 409
        assert mgr_post(oid + "/approve", dict(notes="too soon")).status_code == 400
        current += 100 * 3600
        rows = {row["id"]: row for row in ok(client.get(ROOT + "/planning"))["orders"]}
        assert rows[order["id"]]["overrun"] and rows[future["id"]]["capacity_conflict"]
        ok(mgr_post(future_path, dict(action="cancel", notes="Move the affected synthetic visit")))
        assert ok(mgr_post(oid + "/work", dict(action="record_scope", checks=["C"], notes="C completed. A package omitted.")))["state"] == "awaiting_approval"

        with closing(app.db()) as con, con:
            defect = va.create_item(con, "MX-C-TEST", 28, "Synthetic open fuel defect", "grounding")
            unrelated = va.create_item(con, "MX-C-TEST", 30, "Synthetic separate defect", "deferred")
        ok(client.post(f"/api/staff/maintenance/{unrelated}", json=dict(action="clear")))
        assert ok(mgr_post(oid + "/approve", dict(notes="Verified C completion")))["state"] == "completed"
        with closing(app.db()) as con:
            current_frame = planning.frame_for(con, asset)
            assert current_frame["status"] == "Maintenance"
            assert current_frame["hours_since_heavy"] == 0 and current_frame["hours_since_check"] > 56
            assert current_frame["hours"] == arrived["hours"] and current_frame["cycles"] == arrived["cycles"]
            assert tuple(con.execute("SELECT COUNT(*),COALESCE(SUM(amount),0) FROM company_ledger").fetchone()) == tuple(cash_before)
            assert not mx.occupied(con, asset)
        ok(client.post(f"/api/staff/maintenance/{defect}", json=dict(action="clear")))
        assert ok(client.get(ROOT + f"/aircraft/{asset}"))["aircraft"]["status"] == "Available"
        assert mgr_post(oid + "/approve", dict(notes="duplicate")).status_code == 400

    ok(client.post("/api/staff/airframes/MX-C-TEST/rename", json={"to": "MX-NEW"}))
    history = ok(client.get(ROOT + f"/aircraft/{asset}"))
    assert history["aircraft"]["reg"] == "MX-NEW"
    assert any(event["registration"] == "MX-C-TEST" and event["kind"] == "completed" for event in history["history"])

    for registration, category in (("MX-B-TEST", "B"), ("MX-D-TEST", "D")):
        frame = ok(client.get(ROOT, query_string={"q": registration}))["aircraft"][0]
        aid = frame["asset_id"]
        # Set independent synthetic elapsed limits without altering the lifetime counters.
        assert ok(post(f"/aircraft/{aid}/adjust", dict(check=category, hours=1500 if category == "B" else 23990,
                                                      cycles=10, days=10, reason="Seed independent acceptance counters")))["ok"]
        order = ok(mgr_post("/orders", dict(asset_id=aid, check_code=category, facility_id=bay["id"])))
        oid = "/orders/" + order["id"]
        assert ok(mgr_post(oid + "/plan", dict(action="reserve", starts=time.time() + 3)))["state"] == "reserved"
        with patch.object(maintenance_staff, "time", SimpleNamespace(time=lambda: time.time() + 5)):
            assert ok(mgr_post(oid + "/work", dict(action="induct")))["state"] == "in_maintenance"
            ok(mgr_post(oid + "/work", dict(action="record_scope", checks=[category], notes="Synthetic scope applied")))
            ok(mgr_post(oid + "/approve", dict(notes="Synthetic inspection approved")))
        fresh = ok(client.get(ROOT + f"/aircraft/{aid}"))["aircraft"]
        completed = next(c for c in fresh["checks"] if c["code"] == category)
        a_check = next(c for c in fresh["checks"] if c["code"] == "A")
        assert completed["hours_since"] == completed["cycles_since"] == 0 and completed["last_event"]
        assert a_check["hours_since"] == (110 if category == "B" else 400)

    preview = ok(client.get(ROOT + "/activation"))
    assert not ok(post("/activation", dict(enabled=False, confirmed=True, reason="Rollback exercise",
                                          revision=preview["revision"])))["enabled"]
    assert ok(client.get(ROOT + f"/aircraft/{asset}"))["history"]
    ok(client.delete("/api/staff/airframes/MX-NEW"))
    assert ok(client.get(ROOT + f"/aircraft/{asset}"))["aircraft"] is None
    assert ok(client.get(ROOT + "/history?q=MX-C-TEST"))["aircraft"][0]["asset_id"] == asset


def test_calendar_and_remaining_limits():
    import maintenance as mx
    import maintenance_planning as planning

    ended = mx.calendar_end(datetime(2024, 1, 31, 15, tzinfo=timezone.utc).timestamp(), 1, 0)
    assert datetime.fromtimestamp(ended, timezone.utc) == datetime(2024, 2, 29, 15, tzinfo=timezone.utc)
    assert mx.status((50, 0, 10), (25, 1, 1)) == "Due"
    assert mx.status((50, 2, -1), (25, 1, 1)) == "Overdue"
    assert mx.status((50, 2, 1), (25, 1, 1)) == "Approaching due"
    assert mx.status((None, None, 2), (25, 1, 1)) == "Current"
    check = dict(hours_left=2, cycles_left=2, calendar_due=9000)
    assert not planning.exceeds(check, 2, 2, 9000)
    assert planning.exceeds(check, 3, 1, 8500)
    assert planning.exceeds(check, 1, 3, 8500)
    assert planning.exceeds(check, 1, 1, 9001)
    assert planning.room([(0, 10), (10, 20)], 0, 20, 2)
    assert not planning.room([(0, 10), (8, 20)], 9, 15, 2)
    assert planning.next_slot([(0, 10), (0, 20)], 1, 4, 1) == 20


def test_expanded_policy_human_and_otto_settlement(app_fixture):
    app, client = app_fixture
    import analysis
    import maintenance as mx
    import otto
    import va
    from flightgen import fly
    from tracker import FlightRecorder
    from otto_fixtures import dispatch_body, policy, stock, submit

    post = post_fixture(client)
    preview = ok(client.get(ROOT + "/activation"))
    if not preview["enabled"]:
        ok(post("/activation", dict(enabled=True, confirmed=True, reason="Verify shared settlement pathways",
                                    revision=preview["revision"])))
    ok(client.post("/api/settings", json=dict(enforce_ranks=False, enforce_pilot_location=False,
                                              require_type_ratings=False, cargo_orders_enabled=False,
                                              require_release_signature=False)))
    with closing(app.db()) as con, con:
        con.execute("""INSERT INTO airframes (reg,type,location,status)
            VALUES ('MX-HUMAN','B733F','KCVG','Available')""")
    booking = ok(client.post("/api/booking", json=dict(mission_id="PAC1022", aircraft="B733F", airframe="MX-HUMAN")))
    rec = FlightRecorder(booking)
    runways = analysis.runways(Path(__file__).resolve().parents[1] / "data")
    for sample in fly("KCVG", runways["KCVG"][0][0], "KCLT", runways["KCLT"][0][0]):
        rec.update(sample)
    app.SESSIONS["PAC0001"] = dict(app.SESSION_BLANK, recorder=rec)
    with app.app.test_request_context("/api/pirep", method="POST", json={}):
        app.file_pirep()
    with closing(app.db()) as con, con:
        human = con.execute("SELECT * FROM airframes WHERE reg='MX-HUMAN'").fetchone()
        record = con.execute("SELECT * FROM mx_movements WHERE asset_id=?", (human["asset_id"],)).fetchone()
        assert human["cycles"] == 1 and human["location"] == "KCLT"
        report = con.execute("SELECT id,flight_min,block_min FROM pireps WHERE airframe='MX-HUMAN'").fetchone()
        assert record["source"] == "pirep" and int(record["flight_id"]) == report["id"]
        assert human["hours"] == report["flight_min"] / 60 and report["block_min"] > report["flight_min"]
        va.apply_airframe_movement(con, human, "KCLT", report["flight_min"], "PAC1022", time.time(), pirep_id=report["id"])
        assert con.execute("SELECT hours,cycles FROM airframes WHERE asset_id=?", (human["asset_id"],)).fetchone()[:] == (human["hours"], 1)

    now = time.time()
    nonce = policy(client, True, 5)
    aircraft = stock(app, 1, now=now)[0]
    flight_id, _, _ = submit(client, nonce, dispatch_body("PAC7001", aircraft))
    assert otto.advance(app.db, app.app.logger, lambda: now + 2 * mx.DAY) == (3, 0)
    assert otto.advance(app.db, app.app.logger, lambda: now + 3 * mx.DAY) == (0, 0)
    with closing(app.db()) as con:
        tail = con.execute("SELECT * FROM airframes WHERE reg=?", (aircraft[0],)).fetchone()
        movement = con.execute("SELECT * FROM mx_movements WHERE flight_id=?", (flight_id,)).fetchone()
        assert movement and movement["asset_id"] == tail["asset_id"] and tail["cycles"] == 1
        assert tail["hours"] == movement["hours"] > 0 and tail["location"] == "PANC"
