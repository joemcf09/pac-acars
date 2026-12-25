"""OTTO-01B authorized OFP preparation, route assessment, durable operation and delegation."""
from contextlib import closing
from copy import deepcopy
from datetime import datetime, timezone
import json
import time
from unittest.mock import patch

from otto_fixtures import dispatch_body, policy, simbrief_document, stock, submit
from test_staff_schedules import PASSWORD, json_ok


PLAN = "/api/staff/otto/plan"
DISPATCH = "/api/staff/otto/dispatch"
PACIFIC = [[33,142],[42.5,164],[48,179],[54,-165]]
RUSSIA = [[43,138],[50,153],[56,166]]


def test_otto_ofp_release_and_map():
    import app as A
    import otto

    now = int(time.time())
    client = A.app.test_client()
    json_ok(client.post("/api/auth/setup", json={"password": PASSWORD}))
    json_ok(client.post("/api/settings", json={"conflict_zones_enabled": True, "volumetric_loading": False}))
    nonce = policy(client, True, 20)
    headers = {"X-Otto-Confirmation": nonce}
    cargo, normal, empty = stock(A, 3, now=now)
    future = now + 900
    departure = datetime.fromtimestamp(future, timezone.utc).isoformat()
    base = dispatch_body("PAC7001", cargo, departure=departure)
    ordinary = dict(base, action="preview")
    warning = json_ok(client.post(DISPATCH, headers=headers, json=ordinary), 409)
    assert warning["zone"]["restricted_crossing"]
    options = json_ok(client.get("/api/staff/otto/options?network=legacy&source_id=PAC7001"))
    assert options["zone"]["restricted_crossing"] and cargo[0] in {a["reg"] for a in options["aircraft"]}
    generated = json_ok(client.post(PLAN, headers=headers, json=dict(base, action="generate")))["params"]
    assert generated["reg"] == cargo[0] and generated["fltnum"] == "7001"
    assert (generated["orig"], generated["dest"], generated["cargo"], generated["pax"]) == ("VHHH","PANC","4.000","0")
    assert generated["deph"] == f"{datetime.fromtimestamp(future, timezone.utc).hour:02d}"
    assert client.post(PLAN, json=dict(base, action="generate")).status_code == 403
    with patch.object(A, "simbrief_api_key", return_value="synthetic-key"):
        signed = [json_ok(client.post(PLAN, headers=headers, json=dict(base, action="generate"))) for _ in range(2)]
        assert signed[0]["signed"] and signed[0]["timestamp"] < signed[1]["timestamp"]
        assert signed[0]["params"]["static_id"] != signed[1]["params"]["static_id"]
    empty_input = dict(dispatch_body("PAC7001", empty, departure=departure), cargo_ids=[],
                       loading_mode="positioning", confirm_empty=True)
    assert json_ok(client.post(PLAN, headers=headers, json=dict(empty_input, action="generate")))["params"]["cargo"] == "0.000"

    doc = simbrief_document(A, "PAC7001", cargo[0], "B77F", 4000, now, future, PACIFIC)

    def upload(payload, ofp, code=200):
        result = json_ok(client.post(PLAN, headers=headers, json=dict(payload, action="import", raw=json.dumps(ofp))), code)
        return result

    for path, value in (
        (("aircraft","reg"), "N0000"), (("aircraft","icaocode"), "B738"),
        (("weights","payload"), 400), (("fuel","plan_ramp"), 400000),
        (("weights","est_ldw"), 599000), (("times","sched_out"), future+86400),
        (("times","est_time_enroute"), 999999), (("params","time_generated"), now-172800),
    ):
        invalid = deepcopy(doc)
        invalid[path[0]][path[1]] = value
        assert upload(base, invalid, 409)["error"]
    restricted = simbrief_document(A, "PAC7001", cargo[0], "B77F", 4000, now, future, RUSSIA)
    assert upload(base, restricted, 409)["zone"]["restricted_crossing"]
    json_ok(client.post("/api/staff/conflict-zones", json={
        "enabled":True, "zones":{"north_korea":{"level":"caution"},"russia":{"level":"caution"}}
    }))
    caution = json_ok(client.post(DISPATCH, headers=headers, json=ordinary), 409)
    assert caution["zone"]["level"] == "caution" and caution["zone_confirmation"]
    acknowledged = dict(ordinary, zone_ack=caution["zone_confirmation"])
    assert json_ok(client.post(DISPATCH, headers=headers, json=acknowledged))["zone_ack"]["by"] == "PAC0001"
    assert client.post(DISPATCH, headers=headers, json=dict(acknowledged, cargo_ids=[normal[1]])).status_code == 409
    json_ok(client.post("/api/staff/conflict-zones", json={"enabled":True,"zones":{}}))
    with patch.object(A, "fetch_simbrief_ofp_id", return_value=doc) as remote:
        imported = json_ok(client.post(PLAN, headers=headers, json=dict(base, action="import", ofp_id="1234567890_ABCDEFGHIJ")))
        assert imported["plan_token"]
        remote.assert_called_once_with("1234567890_ABCDEFGHIJ")
    with patch.object(A, "fetch_simbrief", return_value=doc) as remote:
        json_ok(client.post(PLAN, headers=headers, json=dict(base, action="import")))
        assert remote.call_count == 1
    packet = dict(base, planning_method="simbrief", plan_token=imported["plan_token"])
    assert client.post(DISPATCH, headers=headers, json=dict(packet, action="preview", registration=normal[0])).status_code == 409
    assert client.post(DISPATCH, headers=headers, json=dict(packet, action="preview", cargo_ids=[normal[1]])).status_code == 409
    assert client.post(DISPATCH, headers=headers, json=dict(packet, action="preview", plan_token="bogus")).status_code == 409

    cargo_id, commit, review = submit(client, nonce, packet)
    assert review["planning_method"] == "simbrief"
    assert review["planned_in"] == future + doc["times"]["est_block"]
    assert review["fuel_used_lbs"] == doc["fuel"]["enroute_burn"] + doc["fuel"]["taxi"]
    assert review["fuel"]["block"] > review["fuel_used_lbs"]

    def independent(frame, load, payload):
        fresh = simbrief_document(A, "PAC7001", frame[0], "B77F", payload, now, future, PACIFIC)
        accepted = upload(load, fresh)
        return submit(client, nonce, dict(load, planning_method="simbrief", plan_token=accepted["plan_token"]))[0]

    normal_id = independent(normal, dispatch_body("PAC7001", normal, departure=departure), 4000)
    empty_id = independent(empty, empty_input, 0)
    assert json_ok(client.post(DISPATCH, headers=headers, json=commit))["id"] == cargo_id
    policy(client, False, 20)
    assert otto.advance(A.db, A.app.logger, lambda: future) == (3,0)
    markers = json_ok(client.get("/api/live"))["automated"]
    assert len(markers) == 3 and all(r["planning_method"] == "simbrief" and "points" not in r for r in markers)
    query = "/api/live?otto_plans=" + ",".join((cargo_id, normal_id, empty_id))
    routes = json_ok(client.get(query))
    assert set(routes[cargo_id]) == {"points","taxi_out","airborne_seconds"}
    assert routes[cargo_id]["points"][1][2:4] == ["FIX0", doc["navlog"]["fix"][0]["time_total"]]
    assert A.app.test_client().get(query).status_code == 401

    with patch.object(otto.time, "time", return_value=future+120):
        for flight_id in (cargo_id, empty_id):
            json_ok(client.post(f"/api/staff/otto/{flight_id}/expedite", headers=headers,
                               json={"reason":"Shorten synthetic acceptance run","confirmed":True}), 202)
    assert otto.advance(A.db, A.app.logger, lambda: future+121) == (4,0)
    assert otto.advance(A.db, A.app.logger, lambda: review["planned_in"]+1) == (2,0)
    with closing(A.db()) as con:
        rows = {r["id"]:r for r in con.execute("SELECT * FROM otto_flights")}
        assert rows[cargo_id]["cost"] == rows[normal_id]["cost"]
        assert rows[cargo_id]["fuel_used_lbs"] == rows[normal_id]["fuel_used_lbs"]
        assert rows[cargo_id]["block_min"] == rows[normal_id]["block_min"]
        assert rows[empty_id]["revenue"] == 0
        cargo_detail = json.loads(rows[cargo_id]["detail"])
        assert cargo_detail["ofp"]["identity"] == doc["params"]["request_id"]
        assert con.execute("SELECT COUNT(*) FROM pireps").fetchone()[0] == 0
        assert otto.live_plans(con, [cargo_id, normal_id, empty_id]) == {}
    with patch.object(otto.time, "time", return_value=review["planned_in"]+60):
        policy(client, True, 20)
        onward = f"/api/staff/otto/options?network=legacy&source_id=PAC7008&registration={normal[0]}"
        inventory = json_ok(client.get(onward))
        assert inventory["onboard_fuel_lbs"] == review["fuel"]["block"] - review["fuel_used_lbs"]
        assert inventory["uplift_lbs"] == inventory["fuel"]["block"] - inventory["onboard_fuel_lbs"]
        with closing(A.db()) as con, con:
            con.execute("UPDATE airframes SET fuel_onboard_lbs=0,fuel_value_usd=0 WHERE reg=?", (normal[0],))
        inventory = json_ok(client.get(onward))
        assert inventory["onboard_fuel_lbs"] == 0 and inventory["uplift_lbs"] == inventory["fuel"]["block"]


def test_otto_administration_and_delegation():
    import app as A
    import auth
    import company
    import otto

    admin = A.app.test_client()
    if admin.post("/api/auth/login", json={"pilot_id":"PAC0001","password":PASSWORD}).status_code != 200:
        json_ok(admin.post("/api/auth/setup", json={"password":PASSWORD}))
    policy(admin, True, 20)
    with closing(A.db()) as con, con:
        con.execute("""INSERT INTO staff_role_definitions VALUES
            ('otto_dispatch_test','Dispatch test','','','',0,0,0,'active',1,0,0,0)""")
        for grant in ("operations.otto.view","operations.otto.dispatch"):
            con.execute("INSERT INTO staff_role_permissions VALUES ('otto_dispatch_test',?)", (grant,))
        for pid, bits in (("PAC0201",1),("PAC0202",0),("PAC0203",0)):
            con.execute("INSERT INTO pilots(id,name,status,staff) VALUES (?,?,'Active',?)", (pid,pid,bits))
        con.execute("INSERT INTO roles VALUES ('PAC0202','otto_dispatch_test','Test',0)")
        company.assign(con, "PAC0203", "staff_observer")
    for pid in ("PAC0201","PAC0202","PAC0203"):
        auth._set_password(pid, PASSWORD)

    def as_pilot(pid):
        session = A.app.test_client()
        json_ok(session.post("/api/auth/login", json={"pilot_id":pid,"password":PASSWORD}))
        return session

    site, dispatcher, observer = [as_pilot(pid) for pid in ("PAC0201","PAC0202","PAC0203")]
    for browser, can_dispatch in [(site,True),(dispatcher,True),(observer,False)]:
        assert json_ok(browser.get("/api/staff/otto"))["can_dispatch"] is can_dispatch
    assert "allow_expedite" not in json_ok(site.get("/api/staff/otto-policy"))
    assert dispatcher.get("/api/staff/otto-policy").status_code == 403
    assert observer.get("/api/staff/otto/options").status_code == 403
    for caller in (dispatcher, observer):
        assert caller.post("/api/staff/otto/invalid/expedite", json={}).status_code == 403
    with closing(A.db()) as con:
        assert not company.grants_of(con, "PAC0201")
    token = json_ok(site.get("/api/staff/otto"))["confirmation"]
    assert site.post("/api/staff/otto/invalid/expedite", headers={"X-Otto-Confirmation":token},
                     json={"confirmed":True,"reason":"Synthetic authorization"}).status_code == 404

    fixture = stock(A, 1, now=time.time(), origin="KCVG", destination="KLAX", aircraft="B763F")[0]
    flight, _, _ = submit(site, token, dispatch_body("PAC1001", fixture))
    assert otto.advance(A.db, A.app.logger) == (1,0)
    endpoint = f"/api/staff/otto/{flight}/expedite"
    json_ok(site.post(endpoint, headers={"X-Otto-Confirmation":token},
                      json={"confirmed":True,"reason":"Synthetic Site Administrator arrival"}), 202)
    assert otto.advance(A.db, A.app.logger) == (2,0)
