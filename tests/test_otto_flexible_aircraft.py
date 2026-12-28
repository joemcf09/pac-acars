"""Exercise alternative aircraft through scheduled discovery, release and settlement."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
import time
from unittest.mock import patch

from otto_fixtures import dispatch_body, otto_accounts, policy, simbrief_document, stock, submit
from test_soc_operations import setup, switch
from test_staff_schedules import PASSWORD, URL, json_ok


API = "/api/staff/otto"


def test_flexible_scheduled_assignment():
    import acmi_fleet
    import app as A
    import otto
    import va

    staff, human, _, observer, _ = setup(A, enforce_airframes=True, volumetric_loading=True)
    accounts = otto_accounts(A, PASSWORD)
    nonce = policy(staff, True, 20)
    auth = {"X-Otto-Confirmation": nonce}
    now = int(time.time())
    base = stock(A, 1, now=now, origin="KCVG", destination="KLAX", aircraft="B763F")[0]
    alternate = stock(A, 1, now=now, origin="KCVG", destination="KLAX", aircraft="MD11F")[0]
    pacific = stock(A, 1, now=now, origin="VHHH", destination="PANC", aircraft="MD11F")[0]
    gravel = stock(A, 1, now=now, origin="CYFB", destination="CYRB", aircraft="MD11F")[0]

    def choices(source, network="legacy", client=staff, **args):
        return client.get(API + "/options", query_string=dict(network=network, source_id=source, **args))

    candidates = json_ok(choices("PAC1001"))["aircraft"]
    preferred = [frame["scheduled_type"] for frame in candidates]
    assert preferred == sorted(preferred, reverse=True)
    flags = {frame["reg"]: frame["scheduled_type"] for frame in candidates}
    assert flags[base[0]] and not flags[alternate[0]]
    advertised = json_ok(staff.get(API + "/schedules?flight=PAC1001&type=MD11F&ready=1"))["schedules"]
    assert len(advertised) == 1 and advertised[0]["aircraft_count"] >= 1
    assert "MD11F" not in advertised[0]["types"]
    assert choices("PAC1001", client=observer).status_code == 403
    warning = json_ok(choices("PAC7001", registration=pacific[0]))["range_advisory"]
    assert warning["distance_nm"] > warning["nominal_nm"] == A.FLEET["MD11F"]["range_nm"]
    assert "gravel" in json_ok(choices("PAC2114", registration=gravel[0]), 409)["error"]
    short_runway = dict(A.ROUTES["PAC1001"], destination=A.airport_obj("KLEX"))
    with patch.dict(A.ROUTES, PAC1001=short_runway):
        assert "runway" in json_ok(choices("PAC1001", registration=alternate[0]), 409)["error"]
    with patch.dict(A.FLEET, MD11F=dict(A.FLEET["MD11F"], retired=True)):
        assert "retired" in json_ok(choices("PAC1001", registration=alternate[0]), 409)["error"]
    with patch.dict(A.FLEET, MD11F=dict(A.FLEET["MD11F"], usable_fuel_lbs=1_000)):
        assert "tank capacity" in json_ok(choices("PAC1001", registration=alternate[0]), 409)["error"]
    with closing(A.db()) as con, con:
        con.execute("UPDATE airframes SET status='Maintenance' WHERE reg=?", (alternate[0],))
    assert choices("PAC1001", registration=alternate[0]).status_code == 409
    with closing(A.db()) as con, con:
        con.execute("UPDATE airframes SET status='Available', hours_since_check=? WHERE reg=?",
                    (va.A_CHECK_HOURS, alternate[0]))
    assert "maintenance" in json_ok(choices("PAC1001", registration=alternate[0]), 409)["error"]
    with closing(A.db()) as con, con:
        con.execute("UPDATE airframes SET hours_since_check=0 WHERE reg=?", (alternate[0],))
    with patch.object(acmi_fleet, "committed", return_value=True):
        blocked = json_ok(choices("PAC1001"))
        assert not blocked["aircraft"] and acmi_fleet.RESTRICTED in blocked["aircraft_issue"]

    legacy = dispatch_body("PAC1001", alternate)
    request, reviewed = submit(staff, nonce, legacy, commit=False)
    comparison = json_ok(choices("PAC1001", registration=base[0]))
    assert reviewed["aircraft"] == "MD11F" and reviewed["payload_lbs"] == 4000 and reviewed["revenue"] > 0
    assert reviewed["fuel"] == A.plan_estimate(A.ROUTES["PAC1001"], "MD11F")["fuel"]
    assert reviewed["fuel"]["block"] != comparison["fuel"]["block"] and reviewed["room_lbs"] > comparison["room_lbs"]
    assert reviewed["available_volume_m3"] > comparison["volume_m3"]
    booked = json_ok(human.post("/api/booking", json=dict(mission_id="PAC1001", aircraft="MD11F", airframe=alternate[0])))
    assert staff.post(API + "/dispatch", headers=auth, json=request).status_code == 409
    json_ok(human.delete("/api/booking", json={"requested_at": booked["requested_at"]}))

    dispatcher = A.app.test_client()
    json_ok(dispatcher.post("/api/auth/login", json=dict(pilot_id=accounts["dispatcher"], password=PASSWORD)))
    delegated = json_ok(dispatcher.get(API))["confirmation"]
    first, _ = submit(staff, nonce, legacy, commit=False)
    second, _ = submit(dispatcher, delegated, legacy, commit=False)
    with ThreadPoolExecutor(2) as pool:
        results = [pending.result() for pending in (
            pool.submit(staff.post, API + "/dispatch", headers=auth, json=first),
            pool.submit(dispatcher.post, API + "/dispatch", headers={"X-Otto-Confirmation": delegated}, json=second),
        )]
    assert sorted(response.status_code for response in results) == [200, 409]
    legacy_id = next(response.json["id"] for response in results if response.status_code == 200)
    assert otto.advance(A.db, A.app.logger, lambda: now + 21600) == (3, 0)
    audit = json_ok(staff.get(f"{API}/{legacy_id}"))["events"]
    assert any(event["event"] == "committed" and event["detail"]["aircraft"] == "MD11F" for event in audit)

    day = datetime.now(timezone.utc).date()
    tomorrow = day + timedelta(days=1)
    change = {"X-Schedule-CSRF": json_ok(staff.get(URL + "/workspace"))["csrf"]}

    def publish(terms, *, previous_format=False):
        draft = json_ok(staff.post(URL + "/drafts", headers=change, json={"terms": terms}), 201)
        if previous_format:
            # Stage an old-format draft before publication, leaving revision history immutable.
            with closing(A.db()) as con, con:
                con.execute("UPDATE soc_service SET draft=json_remove(draft,'$.aircraft_assignment') WHERE id=?",
                            (draft["id"],))
        request = dict(selection=[draft], effective=terms.get("start", day.isoformat()))
        preview = json_ok(staff.post(URL + "/publication-preview", headers=change, json=request))
        json_ok(staff.post(URL + "/publish", headers=change, json=dict(request, token=preview["token"])))
        return draft["id"]

    leg = dict(origin="KCVG", destination="KCLT", types=["B733F"], block=95)
    basic = publish(dict(scheduling_model="basic", name="Flexible Basic fixture", namespace="SOC",
                         numbers={"basic": 412}, legs=[leg]))
    heavy_basic = publish(dict(scheduling_model="basic", name="Heavy division fixture", namespace="SOC",
                               numbers={"basic": 414}, legs=[dict(leg, types=["MD11F"], divisions=["PAC Heavy"])]))
    sized = dict(leg, departure="12:00", block=180, types=["B763F"], divisions=["PAC Mainline"])
    advanced = publish(dict(name="Flexible dated fixture", namespace="SOC", basis="utc", start=tomorrow.isoformat(),
                            validity="indefinite", numbers={str(i): 1702 for i in range(7)}, legs=[sized]))
    strict_terms = dict(name="Designated equipment", namespace="SOC", basis="utc", start=tomorrow.isoformat(),
                        validity="indefinite", numbers={str(i): 1703 for i in range(7)},
                        aircraft_assignment="restricted", legs=[sized])
    restricted = publish(strict_terms)
    preserved = publish(dict(strict_terms, name="Pre-existing strict revision", numbers={str(i): 1704 for i in range(7)}),
                        previous_format=True)
    assert json_ok(staff.get(URL+"/service/"+basic))["revisions"][0]["terms"]["aircraft_assignment"] == "flexible"
    assert json_ok(staff.get(URL+"/service/"+advanced))["revisions"][0]["terms"]["aircraft_assignment"] == "flexible"
    switch(staff, "soc", source=())
    basic_id = "BSC-" + basic
    sector_tail, basic_tail = stock(A, 2, now=now, origin="KCVG", destination="KCLT", aircraft="MD11F")
    mainline = stock(A, 1, now=now, origin="KCVG", destination="KCLT", aircraft="B763F")[0]
    assert dict(reg=mainline[0], type="B763F", scheduled_type=False) in json_ok(choices("BSC-" + heavy_basic, "soc"))["aircraft"]
    priority = json_ok(staff.get(API+"/priorities?dep=KCVG&arr=KCLT&mode=basic&outcome=all&type=MD11F"))
    assert any(row["schedule"]["id"]==basic_id and row["aircraft"]=="MD11F" for row in priority["rows"]), priority
    basic_request = dict(mission_id=basic_id, soc_revision=1, aircraft="MD11F", airframe=basic_tail[0])
    rules = A.settings()
    json_ok(staff.post("/api/settings", json={"require_type_ratings": True}))
    assert "type rating" in json_ok(human.post("/api/booking", json=basic_request), 400)["error"]
    json_ok(staff.post("/api/settings", json={"require_type_ratings": rules["require_type_ratings"]}))
    with patch.dict(A.FLEET, MD11F=dict(A.FLEET["MD11F"], retired=True)):
        assert "retired" in json_ok(human.post("/api/booking", json=basic_request), 400)["error"]
    with patch.dict(A.FLEET, MD11F=dict(A.FLEET["MD11F"], range_nm=10)):
        beyond = json_ok(human.post("/api/booking", json=basic_request))
        assert "Range advisory" in beyond["performance_plan"]["range_advisory"]
        json_ok(human.delete("/api/booking", json={"requested_at": beyond["requested_at"]}))
        assert json_ok(choices(basic_id, "soc", registration=basic_tail[0]))["range_advisory"]["nominal_nm"] == 10
    with patch.dict(A.FLEET, MD11F=dict(A.FLEET["MD11F"], min_rwy_ft=50000)):
        assert "runway" in json_ok(human.post("/api/booking", json=basic_request), 400)["error"]
    with patch.object(acmi_fleet, "committed", return_value=True):
        denied = human.post("/api/booking", json=basic_request)
        assert denied.status_code in (400, 409) and acmi_fleet.RESTRICTED in denied.json["error"]
    human_basic = json_ok(human.post("/api/booking", json=basic_request))
    assert human_basic["aircraft"] == "MD11F" and human_basic["airframe"] == basic_tail[0]
    assert human_basic["mission"]["aircraft"][0] == "B733F"
    assert json_ok(human.get("/api/acars/app/hello"))["booking"]["aircraft"] == "MD11F"
    assert choices(basic_id, "soc", registration=basic_tail[0]).status_code == 409
    json_ok(human.delete("/api/booking", json={"requested_at": human_basic["requested_at"]}))
    assert dict(reg=basic_tail[0], type="MD11F", scheduled_type=False) in json_ok(choices(basic_id, "soc"))["aircraft"]
    basic_flight, _, basic_review = submit(staff, nonce, dispatch_body(basic_id, basic_tail, network="soc"))
    assert otto.advance(A.db, A.app.logger, lambda: now + 120) == (1, 0)
    with patch.object(otto.time, "time", return_value=now + 150):
        json_ok(staff.post(f"{API}/{basic_flight}/expedite", headers=auth,
                           json=dict(confirmed=True, reason="Synthetic alternative aircraft acceptance")), 202)
    assert otto.advance(A.db, A.app.logger, lambda: now + 151) == (2, 0)

    out = datetime.combine(tomorrow, datetime.min.time(), timezone.utc).timestamp() + 43200
    assert A.schedules.maintain_timetable(A.db, lambda: out - 3600)
    with closing(A.db()) as con:
        sector_id, published_in, published_types = con.execute(
            "SELECT id,arr,types FROM soc_sector WHERE service=? AND dep=?", (advanced, out)).fetchone()
        regional_id = con.execute("SELECT id FROM soc_sector WHERE service=? AND dep=?", (restricted, out)).fetchone()[0]
        old_id = con.execute("SELECT id FROM soc_sector WHERE service=? AND dep=?", (preserved, out)).fetchone()[0]
    with patch.object(otto.time, "time", return_value=out - 600):
        releasing = A.app.test_client()
        json_ok(releasing.post("/api/auth/login", json=dict(pilot_id="PAC0001", password=PASSWORD)))
        header = {"X-Otto-Confirmation": json_ok(releasing.get(API))["confirmation"]}
        priority = json_ok(releasing.get(API+"/priorities?dep=KCVG&arr=KCLT&mode=advanced&outcome=all&type=MD11F"))
        assert any(row["schedule"]["id"]==sector_id and row["schedule"]["out"]==out for row in priority["rows"]), priority
        assert all(row["schedule"]["id"] not in (regional_id,old_id) for row in priority["rows"]), priority
        assert "equipment" in json_ok(choices(regional_id, "soc", releasing, registration=sector_tail[0]), 409)["error"]
        pilot = A.app.test_client()
        json_ok(pilot.post("/api/auth/login", json=dict(pilot_id="PAC0002", password=PASSWORD)))
        booking_body = dict(mission_id="SOC:" + regional_id, soc_revision=1, aircraft="MD11F", airframe=sector_tail[0])
        assert "equipment" in json_ok(pilot.post("/api/booking", json=booking_body), 400)["error"]
        assert "equipment" in json_ok(pilot.post("/api/booking", json=dict(booking_body, mission_id="SOC:" + old_id)),
                                      400)["error"]
        available = json_ok(pilot.get("/api/scheduled-network", query_string={
            "date": tomorrow.isoformat(), "aircraft": "MD11F", "sort": "suggested"}))
        assert "SOC:" + sector_id in {row["id"] for row in available["flights"]}
        assert "SOC:" + regional_id not in {row["id"] for row in available["flights"]}
        assert "SOC:" + old_id not in {row["id"] for row in available["flights"]}
        human_dated = json_ok(pilot.post("/api/booking", json=dict(booking_body, mission_id="SOC:" + sector_id)))
        assert human_dated["aircraft"] == "MD11F" and human_dated["airframe"] == sector_tail[0]
        assert human_dated["mission"]["soc"]["arr"] == published_in
        json_ok(pilot.delete("/api/booking", json={"requested_at": human_dated["requested_at"]}))
        sector = dispatch_body(sector_id, sector_tail, network="soc")
        _, estimated = submit(releasing, header["X-Otto-Confirmation"], sector, commit=False)
        assert estimated["planned_in"] == out + estimated["block_min"] * 60 < published_in
        assert estimated["schedule"]["published_in"] == published_in
        plan = json_ok(releasing.post(API + "/plan", headers=header, json=dict(sector, action="generate")))
        assert plan["params"]["reg"] == sector_tail[0]
        assert plan["params"]["type"] in {A.FLEET["MD11F"]["simbrief_type"], A.FLEET["MD11F"]["simbrief_airframe"]}
        mission = {"origin": A.airport_obj("KCVG"), "destination": A.airport_obj("KCLT")}
        ofp = simbrief_document(A, "SOC1702", sector_tail[0], "MD11F", 4000, out - 600, out, mission=mission)
        wrong = {**ofp, "aircraft": {**ofp["aircraft"], "icaocode": "B733"}}
        assert releasing.post(API + "/plan", headers=header, json=dict(sector, action="import", raw=json.dumps(wrong))).status_code == 409
        no_reserve = {**ofp, "fuel": {**ofp["fuel"], "reserve": 0}}
        no_reserve_result = releasing.post(API + "/plan", headers=header,
                                            json=dict(sector, action="import", raw=json.dumps(no_reserve)))
        assert "reserve fuel" in json_ok(no_reserve_result, 409)["error"]
        accepted = json_ok(releasing.post(API + "/plan", headers=header, json=dict(sector, action="import", raw=json.dumps(ofp))))
        advanced_flight, _, adv_review = submit(releasing, header["X-Otto-Confirmation"],
                                                dict(sector, planning_method="simbrief", plan_token=accepted["plan_token"]))
    assert adv_review["aircraft"] == "MD11F" and adv_review["planned_in"] == out + ofp["times"]["est_block"]
    assert otto.advance(A.db, A.app.logger, lambda: published_in + 10) == (3, 0)
    with closing(A.db()) as con:
        assert json.loads(published_types)[0] == "B763F" and "MD11F" in json.loads(published_types)
        assert con.execute("SELECT types,arr FROM soc_sector WHERE id=?", (sector_id,)).fetchone()[:] == (published_types, published_in)
        assert con.execute("SELECT COUNT(*) FROM pireps").fetchone()[0] == 0
        assert con.execute("SELECT COUNT(*) FROM wallet WHERE kind IN ('base_pay','profit_share')").fetchone()[0] == 0
        for flight, review, frame, airport in ((legacy_id, reviewed, alternate, "KLAX"),
                                               (basic_flight, basic_review, basic_tail, "KCLT"),
                                               (advanced_flight, adv_review, sector_tail, "KCLT")):
            record = con.execute("SELECT * FROM otto_flights WHERE id=?", (flight,)).fetchone()
            assert record["status"] == "Completed" and record["aircraft"] == "MD11F"
            assert record["cost"] > 0 and record["revenue"] == review["revenue"] > 0
            assert round(record["in_at"] - record["out_at"]) == round(review["block_min"] * 60)
            assert bool(record["expedited_at"]) == (flight == basic_flight)
            assert con.execute("SELECT location,cycles FROM airframes WHERE reg=?", (frame[0],)).fetchone()[:] == (airport, 1)
    assert "MD11F" not in A.ROUTES["PAC1001"]["aircraft"]
