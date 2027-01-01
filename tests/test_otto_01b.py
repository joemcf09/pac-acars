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
    estimated = json_ok(client.post(DISPATCH, headers=headers, json=ordinary))
    assert estimated["planning_method"] == "estimated"
    assert any(point[2].startswith("PAC") and point[2][3:].isdigit() for point in estimated["plan"]["points"])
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
    onward = f"/api/staff/otto/options?network=legacy&source_id=PAC7008&registration={normal[0]}"
    with patch.object(otto.time, "time", return_value=review["planned_in"]+60):
        policy(client, True, 20)
        assert "ground turnaround" in json_ok(client.get(onward), 409)["error"]
        ready = json_ok(client.get(f"/api/staff/otto/{normal_id}"))["turnaround"]["ready_at"]
    with patch.object(otto.time, "time", return_value=ready):
        inventory = json_ok(client.get(onward))
        assert inventory["onboard_fuel_lbs"] == review["fuel"]["block"] - review["fuel_used_lbs"]
        assert inventory["uplift_lbs"] == inventory["fuel"]["block"] - inventory["onboard_fuel_lbs"]
        with closing(A.db()) as con, con:
            con.execute("UPDATE airframes SET fuel_onboard_lbs=0,fuel_value_usd=0 WHERE reg=?", (normal[0],))
        inventory = json_ok(client.get(onward))
        assert inventory["onboard_fuel_lbs"] == 0 and inventory["uplift_lbs"] == inventory["fuel"]["block"]


def test_otto_administration_and_delegation():
    import app as A
    import otto
    from otto_fixtures import otto_accounts

    founder = A.app.test_client()
    if founder.post("/api/auth/login", json={"pilot_id": "PAC0001", "password": PASSWORD}).status_code != 200:
        json_ok(founder.post("/api/auth/setup", json={"password": PASSWORD}))
    policy(founder, True, 20)
    accounts = otto_accounts(A, PASSWORD)
    settings = "/api/staff/otto-policy"
    operations = "/api/staff/otto"
    options = operations + "/options?network=legacy&source_id=PAC1001"
    reason = "Synthetic authorization check"
    confirmed = {"confirmed": True, "reason": reason}
    origin = {"Origin": "http://localhost", "Sec-Fetch-Site": "same-origin"}

    # Exercise the reported overlap independently of the CEO-only and delegated grants.
    for name, can_admin, can_dispatch, can_expedite in (
        ("site_observer", True, True, True),
        ("site", True, True, True),
        ("ceo", True, True, True),
        ("dispatcher", False, True, False),
        ("observer_dispatcher", False, True, False),
        ("expeditor", False, False, True),
        ("observer", False, False, False),
        ("pilot", False, False, False),
    ):
        client = A.app.test_client()
        json_ok(client.post("/api/auth/login", json={"pilot_id": accounts[name], "password": PASSWORD}))
        with client.session_transaction() as session:
            token = session["hoppie_csrf_scope"]
        headers = origin | {"X-Otto-Confirmation": token}
        fixture = stock(A, 1, now=time.time(), origin="KCVG", destination="KLAX", aircraft="B763F")[0]
        body = dispatch_body("PAC1001", fixture)
        flight, _, _ = submit(founder, json_ok(founder.get(operations))["confirmation"], body)
        with closing(A.db()) as con:
            now = con.execute("SELECT out_at FROM otto_flights WHERE id=?", (flight,)).fetchone()[0]
        otto.advance(A.db, A.app.logger, clock=lambda: now)
        endpoint = f"{operations}/{flight}"

        current = json_ok(client.get(settings, headers=origin), 200 if can_admin else 403)
        if can_admin:
            assert current["confirmation"] == token and "allow_expedite" not in current
        browsable = name != "pilot"
        listing = json_ok(client.get(operations, headers=origin), 200 if browsable else 403)
        record = json_ok(client.get(endpoint, headers=origin), 200 if browsable else 403)
        if browsable:
            assert listing["can_dispatch"] is can_dispatch, name
            assert listing["confirmation"] == (token if can_dispatch or can_expedite else None), name
            assert record["can_expedite"] is can_expedite, name
        for path in (options, operations + "/schedules"):
            json_ok(client.get(path, headers=origin), 200 if can_dispatch else 403)

        update = dict(confirmed, enabled=True, maximum=19 if current.get("maximum") == 20 else 20,
                      revision=current.get("revision"))
        saved = json_ok(client.post(settings, json=update, headers=headers), 200 if can_admin else 403)
        if can_admin:
            assert saved["enabled"] and saved["maximum"] == update["maximum"]
        if can_dispatch:
            spare = stock(A, 1, now=time.time(), origin="KCVG", destination="KLAX", aircraft="B763F")[0]
            departure = datetime.fromtimestamp(time.time() + 1800, timezone.utc).isoformat()
            ready = dispatch_body("PAC1001", spare, departure=departure)
            generated = json_ok(client.post(PLAN, json=dict(ready, action="generate"), headers=headers))
            assert generated["params"]["reg"] == spare[0]
            future, _, _ = submit(client, token, ready)
            json_ok(client.post(f"{operations}/{future}/recovery", json=dict(confirmed, action="cancel"),
                                headers=headers))
            assert json_ok(client.get(f"{operations}/{future}"))["status"] == "Cancelled"
        else:
            json_ok(client.post(PLAN, json=dict(body, action="generate"), headers=headers), 403)
            for action in ("preview", "commit"):
                json_ok(client.post(DISPATCH, json=dict(body, action=action), headers=headers), 403)
            json_ok(client.post(endpoint + "/recovery", json=dict(confirmed, action="retry"), headers=headers), 403)

        expedited = endpoint + "/expedite"
        if can_expedite:
            assert client.post(expedited, json=confirmed, headers=origin).status_code == 403
            cross_origin = headers | {"Origin": "https://elsewhere.test", "Sec-Fetch-Site": "cross-site"}
            assert client.post(expedited, json=confirmed, headers=cross_origin).status_code == 403
            assert client.get(endpoint, headers=cross_origin).status_code == 403
        json_ok(client.post(expedited, json=confirmed, headers=headers), 202 if can_expedite else 403)
        if can_admin:
            assert client.post(settings, json=update, headers=origin).status_code == 403
            assert client.post(settings, json=update, headers=headers | {"Origin": "https://elsewhere.test"}).status_code == 403
        if name == "ceo":
            route = "/api/staff/features"
            features = json_ok(client.get(route))
            assert {item["id"] for item in features["features"]} == {A.cargo_orders.SETTING, "cargo_intermediate_rollover_enabled"}
            assert client.post(route, headers={"X-Staff-Feature-Confirmation": features["confirmation"]},
                               json={"id": "auto_ferry_enabled", "enabled": True, "revision": "[]",
                                     "reason": reason, "confirmed": True}).status_code == 403
            assert client.get("/api/staff/backup/download").status_code == 403
        with closing(A.db()) as con:
            actual = con.execute("SELECT expedited_by FROM otto_flights WHERE id=?", (flight,)).fetchone()[0]
            assert actual == (accounts[name] if can_expedite else None)
            if can_admin:
                event = con.execute("SELECT actor FROM otto_audit WHERE event='policy' ORDER BY id DESC").fetchone()[0]
                assert event == accounts[name]


def test_otto_requires_a_current_website_session():
    import hashlib
    import app as A

    client = A.app.test_client()
    if client.post("/api/auth/login", json={"pilot_id": "PAC0001", "password": PASSWORD}).status_code != 200:
        json_ok(client.post("/api/auth/setup", json={"password": PASSWORD}))
    endpoint = "/api/staff/otto-policy"
    assert client.get(endpoint).status_code == 200
    with client.session_transaction() as session:
        session["pilot_subject"] = "outdated-subject"
    assert client.get(endpoint).status_code == 401

    bearer = "synthetic-acars-key"
    with closing(A.db()) as con, con:
        con.execute("""INSERT INTO api_keys(key_hash,pilot_id,label,created,last_used)
                       VALUES (?,'PAC0001','Synthetic ACARS',0,0)""", (hashlib.sha256(bearer.encode()).hexdigest(),))
    assert A.app.test_client().get(endpoint, headers={"Authorization": "Bearer " + bearer}).status_code == 403
