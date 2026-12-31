"""Shared packing, read-only previews and retained Otto flight loads."""

from contextlib import closing
import json
import time
from unittest.mock import patch

import pytest

from otto_fixtures import dispatch_body, policy, simbrief_document, stock, submit
from test_soc_operations import setup
from test_staff_schedules import json_ok


def dense_fixture(app, now):
    import volume

    usable = volume.effective_capacity_m3(app.FLEET["B744F"])
    supply = stock(app, 19, now=now, aircraft="B744F", weight_lbs=10_000)
    supply += stock(app, 1, now=now, aircraft="B744F", weight_lbs=9_835)
    supply.reverse()
    excess = stock(app, 1, now=now, aircraft="B744F", weight_lbs=2_000)[0]
    with closing(app.db()) as con, con:
        for index, (_, sid, _) in enumerate(supply + [excess]):
            data = json.loads(con.execute("SELECT data FROM cargo_shipments WHERE id=?", (sid,)).fetchone()[0])
            data["awb_doc"]["vol_m3"] = usable * .99 / len(supply) if index < len(supply) else 50
            # Place the excess AWB at the end of allocation order on all seeds.
            # The 99% aggregate-cube case exercises unverified legacy freight.
            # Its uniform source groups do not model calibrated equipment.
            con.execute("UPDATE cargo_shipments SET data=?,security_status=NULL WHERE id=?", (json.dumps(data), sid))
            con.execute("UPDATE cargo_movements SET details=? WHERE shipment_id=?",
                        (json.dumps({"deadline": now + (10 + index) * 86400}), sid))
    return supply[0], [sid for _, sid, _ in supply], excess


def enable_unified_cargo(staff):
    features = json_ok(staff.get("/api/staff/features"))
    flag = next(item for item in features["features"] if item["id"] == "unified_persistent_cargo")
    json_ok(staff.post("/api/staff/features", headers={"X-Staff-Feature-Confirmation":features["confirmation"]},
                       json=dict(id=flag["id"], revision=flag["revision"], enabled=True, confirmed=True,
                                 reason="Otto loadsheet fixture")))


@pytest.fixture(scope="module")
def dispatcher():
    import app

    staff, *_ = setup(app, enforce_airframes=True, volumetric_loading=True, cargo_orders_enabled=True)
    enable_unified_cargo(staff)
    return staff, {"X-Otto-Confirmation": policy(staff, True, 20)}


def test_cargo_previews_and_stored_release(dispatcher):
    import app
    import otto

    now = int(time.time())
    staff, headers = dispatcher
    path = "/api/staff/otto/loadsheet"
    frame, cargo, excess = dense_fixture(app, now)
    packet = dict(dispatch_body("PAC7001", frame), cargo_ids=cargo, planning_method="estimated")

    def preview(body, code=200):
        return json_ok(staff.post(path, json=body, headers=headers), code)

    assert app.app.test_client().post(path, json=packet).status_code in (401, 403)
    learned = app.learned_dow

    def fixture_dow(code, *args, **kwargs):
        return {"dow": 357_400, "flights": 1} if code == "B744F" else learned(code, *args, **kwargs)

    with patch.object(app, "learned_dow", fixture_dow):
        result = preview(packet)
        sheet = result["loadsheet"]
        assert result["cargo_ids"] == cargo
        assert sheet["room_lbs"] == 236_400
        assert sheet["totals"]["weight_lbs"] == 199_835
        assert sheet["room_lbs"] - sheet["totals"]["weight_lbs"] == 36_565
        assert sheet["volume_m3"] / sheet["available_volume_m3"] == pytest.approx(.99)
        assert len(sheet["deck"]["main"]) == 30 and len(sheet["deck"]["lower"]) == 9
        assert all(p["weight_lbs"] <= sheet["position_profiles"][p["pos"]]["cap_lbs"] for p in sheet["positions"])
        rejected = preview(dict(packet, cargo_ids=[*cargo, excess[1]]), 409)
        assert rejected["loading"] == {"reason": "volume", "awbs": [excess[2]]}
        with closing(app.db()) as con:
            assert con.execute("SELECT COUNT(*) FROM otto_flights").fetchone()[0] == 0
            assert con.execute("SELECT COUNT(*) FROM cargo_shipments WHERE reserved_booking_key IS NOT NULL").fetchone()[0] == 0

        automatic = preview(dict(packet, cargo_ids=None))
        assert automatic["cargo_ids"] == cargo
        assert automatic["loadsheet"] == sheet
        _, reviewed = submit(staff, headers["X-Otto-Confirmation"], dict(packet, cargo_ids=automatic["cargo_ids"]), commit=False)
        assert reviewed["loadsheet"] == sheet
        human = json_ok(staff.post("/api/plan/loadsheet", json=dict(mission_id="PAC7001", aircraft="B744F",
                        airframe=frame[0], cargo_transfer_ids=cargo)))
        assignment = lambda units: [(p["pos"], p["uld"], p["awb"], p["pieces"], p["weight_lbs"]) for p in units]
        assert assignment(human["positions"]) == assignment(sheet["positions"])

        flight, _, _ = submit(staff, headers["X-Otto-Confirmation"], packet)
    # Read-only and committed views agree even when the live aircraft data changes.
    with patch.dict(app.FLEET["B744F"], max_payload_lbs=120_000, cargo_volume_ft3=100):
        assert json_ok(staff.get(f"/api/staff/otto/{flight}"))["release"]["loadsheet"] == sheet
    assert otto.advance(app.db, app.app.logger, lambda: now + 20 * 3600) == (3, 0)
    history = json_ok(staff.get(f"/api/staff/otto/{flight}"))
    assert history["status"] == "Completed"
    assert history["release"]["loadsheet"] == sheet
    with closing(app.db()) as con, con:
        detail = json.loads(con.execute("SELECT detail FROM otto_flights WHERE id=?", (flight,)).fetchone()[0])
        del detail["loadsheet_figures"]
        con.execute("UPDATE otto_flights SET detail=? WHERE id=?", (json.dumps(detail), flight))
    historical = json_ok(staff.get(f"/api/staff/otto/{flight}"))["release"]["loadsheet"]
    assert historical["positions"] == sheet["positions"] and "position_profiles" not in historical


def test_dispatch_revalidates_a_reservation_after_read_only_preparation(dispatcher):
    import app
    import otto

    staff, headers = dispatcher
    with closing(app.db()) as con:
        assert con.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
    frame = stock(app, 1, now=int(time.time()), weight_lbs=1500)[0]
    shipment = frame[1]
    packet, preview = submit(staff, headers["X-Otto-Confirmation"], dispatch_body("PAC7001", frame), commit=False)
    original = otto.prepare
    preparations = []

    def competing_reservation(*args):
        preparations.append(True)
        detail = original(*args)
        if len(preparations) == 1:
            with closing(app.db()) as con, con:
                con.execute("UPDATE cargo_shipments SET reserved_booking_key='TEST-COMPETITOR' WHERE id=?", (shipment,))
        return detail

    try:
        with patch.object(otto, "prepare", competing_reservation):
            result = staff.post("/api/staff/otto/dispatch", headers=headers,
                                json=dict(packet, action="commit", review=preview["review"]))
        assert result.status_code == 409, result.get_json()
        assert len(preparations) == 2
        with closing(app.db()) as con:
            assert con.execute("SELECT reserved_booking_key FROM cargo_shipments WHERE id=?", (shipment,)).fetchone()[0] == "TEST-COMPETITOR"
    finally:
        with closing(app.db()) as con, con:
            con.execute("UPDATE cargo_shipments SET reserved_booking_key=NULL WHERE id=? AND reserved_booking_key='TEST-COMPETITOR'",
                        (shipment,))


def test_compact_and_widebody_profiles():
    import app
    import dispatch
    import otto_load

    origin, destination = app.airport_obj("VHHH"), app.airport_obj("PANC")
    expected = {"B744F": (30, 9), "B748F": (34, 10), "B738F": (11, 2), "B763F": (24, 8)}
    now = time.time()
    for code, (main, lower) in expected.items():
        mission = dict(app.ROUTES["PAC7001"], origin=origin, destination=destination, aircraft=[code],
                       payload_lbs=0, category="Ferry")
        booking = dict(mission=mission, aircraft=code, flight_number="PAC7001", requested_at=now)
        manifest, _, _ = otto_load.pack(vars(app), booking, [], 0, 40_000, app.FLEET[code], app.settings())
        assert (len(manifest["deck"]["main"]), len(manifest["deck"]["lower"])) == (main, lower)
        assert not manifest["positions"] and manifest["totals"]["weight_lbs"] == 0
        if code == "B738F":
            profiles = {pos: cap for pos, _, cap in dispatch.position_profiles(manifest)}
            assert profiles["FWD BULK"] < manifest["deck"]["lcap"]
            assert profiles["M01"] <= manifest["deck"]["cap"]
            sid = stock(app, 1, now=now, aircraft=code, weight_lbs=15_000)[0][1]
            with closing(app.db()) as con:
                item = dict(con.execute("SELECT * FROM cargo_shipments WHERE id=?", (sid,)).fetchone())
            item["data"] = json.loads(item["data"])
            item["data"]["unit_details"][0]["indivisible"] = True
            with pytest.raises(dispatch.PackingError, match="cannot be split") as rejection:
                otto_load.pack(vars(app), booking, [item], 15_000, 40_000, app.FLEET[code], app.settings())
            assert rejection.value.awb == item["awb"] and rejection.value.reason == "position_weight"


def test_simbrief_smaller_load_reports_selected_awb(dispatcher):
    import app
    from sim_sources import gc_interpolate

    staff, headers = dispatcher
    now = int(time.time())
    frame = stock(app, 1, now=now)[0]
    mission = app.ROUTES["PAC7001"]
    dep, arr = mission["origin"], mission["destination"]
    point = gc_interpolate(dep["lat"], dep["lon"], arr["lat"], arr["lon"], .5)
    ofp = simbrief_document(app, "PAC7001", frame[0], "B77F", 3_000, now, points=[point])
    result = json_ok(staff.post("/api/staff/otto/plan", headers=headers, json=dict(
        dispatch_body("PAC7001", frame), action="import", planning_method="simbrief", raw=json.dumps(ofp))), 409)
    assert result["loading"] == {"reason": "ofp_payload", "awbs": [frame[2]], "filed_payload_lbs": 3000}
    preliminary = json_ok(staff.post("/api/staff/otto/loadsheet", headers=headers, json=dispatch_body("PAC7001", frame)))
    gross = preliminary["loadsheet"]["totals"]["loaded_payload_lbs"]
    heavier_fuel = simbrief_document(app, "PAC7001", frame[0], "B77F", gross, now, points=[point])
    heavier_fuel["weights"]["max_tow"] = heavier_fuel["weights"]["est_tow"] - (gross - 3_000)
    result = json_ok(staff.post("/api/staff/otto/plan", headers=headers, json=dict(
        dispatch_body("PAC7001", frame), action="import", planning_method="simbrief", raw=json.dumps(heavier_fuel))), 409)
    assert result["loading"] == {"reason": "payload", "awbs": [frame[2]], "room_lbs": 3000}
    assert "take-off weight limit" in result["error"]
