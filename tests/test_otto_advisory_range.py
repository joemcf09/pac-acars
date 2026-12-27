"""Otto long-haul planning, release and settlement beyond nominal fleet range."""

from contextlib import closing
from copy import deepcopy
import json
import time
from unittest.mock import patch

from otto_fixtures import dispatch_body, policy, simbrief_document, stock, submit
from sim_sources import gc_interpolate
from test_soc_operations import setup
from test_staff_schedules import json_ok


def test_advisory_range_preserves_operational_limits():
    import app as A
    import cargo_revenue
    import otto

    staff, *_ = setup(A, enforce_airframes=True, volumetric_loading=True, directional_cargo_demand=False)
    nonce = policy(staff, True, 10)
    auth = {"X-Otto-Confirmation": nonce}
    now = int(time.time())
    estimated, imported, unscheduled, unscheduled_ofp, overweight = [
        stock(A, 1, now=now, aircraft="MD11F", weight_lbs=weight)[0] for weight in (4_000, 4_000, 4_000, 4_000, 200_000)
    ]
    fleet = A.FLEET["MD11F"]
    nominal = fleet["range_nm"]
    mission = A.ROUTES["PAC7001"]
    origin, destination = mission["origin"], mission["destination"]
    path = (origin["lat"], origin["lon"], destination["lat"], destination["lon"])
    midpoint = gc_interpolate(*path, .5)
    distance = A.gc_distance_nm(*path)
    assert distance > nominal

    def post(path, data, status=200):
        return json_ok(staff.post(f"/api/staff/otto/{path}", json=data, headers=auth), status)

    def assert_advisory(response, expected_distance):
        assert response["range_advisory"] == {"distance_nm": expected_distance, "nominal_nm": nominal}

    departures = json_ok(staff.get("/api/staff/otto/schedules?dep=VHHH&arr=PANC&type=MD11F&ready=1&freight=1"))
    assert [row["flight"] for row in departures["schedules"]] == ["PAC7001"]
    options = "/api/staff/otto/options?network=legacy&source_id=PAC7001"
    assert estimated[0] in {tail["reg"] for tail in json_ok(staff.get(options))["aircraft"]}
    assert_advisory(json_ok(staff.get(options + "&registration=" + estimated[0])), distance)

    request, pac_review = submit(staff, nonce, dispatch_body("PAC7001", estimated), commit=False)
    assert_advisory(pac_review, distance)
    assert pac_review["planning_method"] == "estimated"
    with patch.dict(fleet, usable_fuel_lbs=pac_review["fuel"]["block"] - 1):
        assert "exceeds" in post("dispatch", request, 409)["error"]
    with patch.dict(fleet, mtow_lbs=350_000):
        assert "weight limit" in post("dispatch", request, 409)["error"]
    with closing(A.db()) as con:
        assert con.execute("SELECT status FROM airframes WHERE reg=?", (estimated[0],)).fetchone()[0] == "Available"
        assert con.execute("SELECT status FROM cargo_shipments WHERE id=?", (estimated[1],)).fetchone()[0] == "AT_STATION"
    assert "payload limit" in post("dispatch", dict(dispatch_body("PAC7001", overweight), action="preview"), 409)["error"]
    estimated_id = post("dispatch", request)["id"]

    scheduled = dispatch_body("PAC7001", imported)
    generated = post("plan", {**scheduled, "action": "generate"})
    assert generated["params"]["orig"] == "VHHH" and generated["params"]["dest"] == "PANC"
    ofp = simbrief_document(A, "PAC7001", imported[0], "MD11F", 4_000, now, points=[midpoint])
    ofp_distance = ofp["general"]["route_distance"]

    def import_ofp(body, document, status=200):
        return post("plan", {**body, "action": "import", "raw": json.dumps(document)}, status)

    invalid = deepcopy(ofp)
    invalid["fuel"]["plan_ramp"] = fleet["usable_fuel_lbs"] + 1
    assert "tank capacity" in import_ofp(scheduled, invalid, 409)["error"]
    invalid = deepcopy(ofp)
    for key in ("est_zfw", "est_tow", "est_ldw"):
        invalid["weights"][key] += 200_000
    assert "weight limit" in import_ofp(scheduled, invalid, 409)["error"]
    accepted = import_ofp(scheduled, ofp)
    assert_advisory(accepted["plan"], ofp_distance)
    scheduled_id, _, ofp_review = submit(staff, nonce, {
        **scheduled, "planning_method": "simbrief", "plan_token": accepted["plan_token"],
    })
    assert_advisory(ofp_review, ofp_distance)
    assert ofp_review["planned_in"] - ofp_review["planned_out"] == ofp["times"]["est_block"]
    assert ofp_review["fuel"]["block"] == ofp["fuel"]["plan_ramp"] != pac_review["fuel"]["block"]

    load = dict(network="positioning", registration=unscheduled[0], destination="PANC",
                loading_mode="commercial", cargo_ids=[unscheduled[1]])
    choices = staff.get("/api/staff/otto/options", query_string={
        key: load[key] for key in ("network", "registration", "destination")
    })
    assert_advisory(json_ok(choices), distance)
    route = post("plan", {**load, "action": "route", "planning_method": "estimated"})
    assert len(route["route"]["sectors"]) == 1
    assert_advisory(route["route"]["sectors"][0], distance)
    request, review = submit(staff, nonce, {**load, "route_token": route["token"]}, commit=False)
    assert_advisory(review["positioning"]["sectors"][0], distance)
    assert post("dispatch", request)["id"]

    # With less tank capacity the PAC estimate cannot fly directly, but the
    # validated OFP can. Limit the itinerary to one sector to exercise the direct OFP draft.
    load.update(registration=unscheduled_ofp[0], cargo_ids=[unscheduled_ofp[1]])
    with patch.dict(fleet, usable_fuel_lbs=180_000), patch.object(
        A, "settings", return_value={**A.settings(), "auto_ferry_max_legs": 1},
    ):
        assert "No eligible itinerary" in post("plan", {**load, "action": "route", "planning_method": "estimated"}, 409)["error"]
        route = post("plan", {**load, "action": "route", "planning_method": "simbrief"})
        leg, = route["route"]["sectors"]
        assert leg["requires_ofp"] and leg["block_fuel_lbs"] is None
        assert_advisory(leg, distance)
        body = {**load, "route_token": route["token"]}
        assert "Validate a SimBrief OFP" in post("dispatch", {**body, "action": "preview"}, 409)["error"]
        document = simbrief_document(A, leg["filing_number"], unscheduled_ofp[0], "MD11F", 4_000, now,
                                     points=[midpoint], mission=mission)
        token = import_ofp({**body, "sector": 0}, document)["plan_token"]
        _, _, ofp_release = submit(staff, nonce, {**body, "planning_method": "simbrief", "plan_tokens": {"0": token}})
        assert ofp_release["positioning"]["sectors"][0]["ofp_validated"]
        assert ofp_release["fuel"]["block"] == document["fuel"]["plan_ramp"]

    for tail, flight in ((estimated, estimated_id), (imported, scheduled_id)):
        with closing(A.db()) as con:
            assert con.execute("SELECT location,status FROM airframes WHERE reg=?", (tail[0],)).fetchone()[:] == (
                "VHHH", "Booked")
            assert con.execute("SELECT reserved_booking_key FROM cargo_shipments WHERE id=?",
                               (tail[1],)).fetchone()[0] == "OTTO:" + flight
    assert otto.advance(A.db, A.app.logger, lambda: now + 120) == (4, 0)
    with closing(A.db()) as con:
        track = otto.live_plans(con, [scheduled_id])[scheduled_id]
        assert track["points"][1][:2] == list(midpoint) and track["points"][1][2] == "FIX0"
        block, distance_used, fuel = con.execute("""
          SELECT block_min,json_extract(detail,'$.distance_nm'),fuel_used_lbs FROM otto_flights WHERE id=?
        """, (scheduled_id,)).fetchone()
        assert block == ofp["times"]["est_block"] / 60 and distance_used == ofp_distance
        assert fuel == ofp["fuel"]["enroute_burn"] + ofp["fuel"]["taxi"]
    finished = now + 24 * 3600
    assert otto.advance(A.db, A.app.logger, lambda: finished) == (8, 0)
    assert otto.advance(A.db, A.app.logger, lambda: finished + 1) == (0, 0)
    with closing(A.db()) as con:
        for tail in (estimated, imported, unscheduled, unscheduled_ofp):
            shipment = con.execute("SELECT * FROM cargo_shipments WHERE id=?", (tail[1],)).fetchone()
            assert shipment["status"].startswith("DELIVERED") and shipment["reserved_booking_key"] is None
            assert shipment["current_station"] == "PANC"
            assert con.execute("SELECT location,status FROM airframes WHERE reg=?", (tail[0],)).fetchone()[:] == (
                "PANC", "Available")
            assert len(cargo_revenue.diagnostic(con, tail[1])["effects"]) == 1
        count, revenue, cost = con.execute("""SELECT COUNT(*),MIN(revenue),MIN(cost) FROM flight_operations
            WHERE source='otto' AND dep='VHHH' AND arr='PANC'""").fetchone()
        assert count == 4 and revenue > 0 and cost > 0
        assert con.execute("SELECT COUNT(*) FROM pireps").fetchone()[0] == 0
