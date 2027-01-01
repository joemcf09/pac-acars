"""Unscheduled releases use the normal Otto worker, reservations and settlement."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timezone
import json
import random
import subprocess
import sys
import time
from unittest.mock import patch

from otto_fixtures import bring_home_offer, otto_accounts, policy, simbrief_document
from test_ferry_bring_home import insert_job
from test_staff_schedules import PASSWORD, json_ok

API = "/api/staff/otto"


def test_positioning_outside_the_scheduled_network(monkeypatch):
    import app as A
    import acmi_fleet
    import fleet_economics
    import staff_roles
    import otto
    import va

    # Keep the technical-stop scenario constrained by usable fuel, which is a release limit.
    monkeypatch.setitem(A.FLEET["MD11F"], "usable_fuel_lbs", 150_000)
    owner = A.app.test_client()
    json_ok(owner.post("/api/auth/setup", json={"password": PASSWORD}))
    accounts = otto_accounts(A, PASSWORD)
    with closing(A.db()) as con, con:
        for tail, station in (("POS-MD11", "YBBN"), ("POS-DIRECT", "YPAD"), ("POS-PARITY", "YPAD"),
                              ("POS-OFP", "YBBN"), ("POS-MULTI-OFP", "YBBN"), ("POS-MX", "YBBN")):
            con.execute("INSERT INTO airframes(reg,type,location,status) VALUES (?,'MD11F',?,'Available')", (tail, station))
        con.execute("UPDATE airframes SET hours_since_check=? WHERE reg='POS-MX'", (va.A_CHECK_HOURS,))
        con.execute("UPDATE airframes SET ownership='owned' WHERE reg='POS-MD11'")
        rates = fleet_economics.amend(con, fleet_economics.initial(), {"action":"reference"}, A.FLEET)
        staff_roles.audit(con, "PAC0001", fleet_economics.ACTION, fleet_economics.ROLE, None,
                          {"configuration":rates, "reason":"Isolated itinerary review"})
        original = {table: con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                    for table in ("pireps", "wallet", "cargo_shipments", "soc_sector", "soc_revision")}

    headers = {"X-Otto-Confirmation": policy(owner, True, 10)}

    def plan(tail, destination, *, departure=None, method="estimated", client=owner, auth=headers, status=200):
        return json_ok(client.post(API + "/plan", headers=auth, json=dict(
            action="route", network="positioning", registration=tail, destination=destination,
            departure=departure, planning_method=method)), status)

    def packet(route, **extra):
        return dict(network="positioning", route_token=route["token"], confirm_empty=True, **extra)

    def preview(body, *, client=owner, auth=headers, status=200):
        return json_ok(client.post(API + "/dispatch", headers=auth, json=dict(body, action="preview")), status)

    def commit(body, review, key, *, client=owner, auth=headers, status=200):
        return json_ok(client.post(API + "/dispatch", headers=auth,
                                   json=dict(body, action="commit", review=review, request_key=key)), status)

    for query in ("YBBN", "ybbn", "BNE", "Brisbane", "Brisbane Airport", "YBB"):
        result = json_ok(owner.get(API, query_string={"airport_search": query}))["airports"]
        assert result[0]["icao"] == "YBBN", (query, result)
        assert result[0]["iata"] == "BNE"
        assert result[0]["time_zone"] == "Australia/Brisbane"
    assert json_ok(owner.get(API, query_string={"airport_search": "not-an-airport"}))["airports"] == []
    visitor = A.app.test_client()
    assert visitor.get(API, query_string={"airport_search": "YBBN"}).status_code == 401
    observer = A.app.test_client()
    json_ok(observer.post("/api/auth/login", json={"pilot_id": accounts["observer"], "password": PASSWORD}))
    assert observer.post(API + "/plan", headers=headers, json={"action": "route", "network": "positioning"}).status_code == 403
    assert "maintenance" in plan("POS-MX", "YSSY", status=409)["error"].lower()
    with patch.object(acmi_fleet, "committed", return_value=True):
        assert "protected assignment" in plan("POS-MD11", "VHHH", status=409)["error"]
    assert plan("POS-MD11", "not-an-airport", status=409)["error"]
    assert "runway" in plan("POS-MD11", "YBAS", status=409)["error"]
    with patch.object(A, "settings", return_value={**A.settings(), "auto_ferry_max_legs": 1}):
        assert "No eligible" in plan("POS-MD11", "VHHH", status=409)["error"]

    # Brisbane has scheduled services in the packaged data, with no eligible MD-11F departure.
    assert not any(r["origin"]["icao"] == "YBBN" and "MD11F" in r["aircraft"] for r in A.ROUTES.values())
    # Brisbane to Hong Kong needs a technical stop under the configured MD-11F performance.
    out = int(time.time()) + 1200
    route = plan("POS-MD11", "VHHH", departure=datetime.fromtimestamp(out, timezone.utc).isoformat())
    schedule = route["route"]["sectors"]
    assert all(5800 <= int(sector["filing_number"]) <= 5899 and sector["flight_number"]=="PAC"+sector["filing_number"] for sector in schedule)
    refreshed = plan("POS-MD11","VHHH",departure=datetime.fromtimestamp(out,timezone.utc).isoformat())
    assert refreshed["route"]["id"] == route["route"]["id"]
    assert [s["flight_number"] for s in refreshed["route"]["sectors"]] == [s["flight_number"] for s in schedule]
    assert len(schedule) >= 2 and schedule[0]["origin"] == "YBBN" and schedule[-1]["destination"] == "VHHH"
    stop = schedule[0]["destination"]
    settings = A.settings()
    revised = dict(settings, technical_stop_policy={**settings["technical_stop_policy"], "airports":
                   {**settings["technical_stop_policy"]["airports"], stop: "prohibited"}})
    with patch.object(A, "settings", return_value=revised):
        assert "not permitted" in preview(packet(route), status=409)["error"].lower()
    assert preview(packet(route, cargo_ids=["synthetic"]), status=409)["error"]
    body = packet(route)
    review = preview(body)
    assert review["positioning"]["cost"] > review["cost"] > 0 and review["revenue"] == 0
    itinerary = review["positioning"]
    previewed = json_ok(owner.post(API + "/loadsheet", headers=headers, json=body))
    assert len(previewed["sectors"]) == len(itinerary["sectors"])
    for preliminary, final in zip(previewed["sectors"], itinerary["sectors"]):
        assert final["loadsheet"] == preliminary["loadsheet"]
        assert final["loadsheet"]["deck"]["main"] and not final["loadsheet"]["positions"]
    assert itinerary["block_min"] == sum(sector["block_min"] for sector in itinerary["sectors"])
    assert itinerary["finance"]["aircraft_allocation"] == sum(round(750*sector["block_min"]/60) for sector in itinerary["sectors"])
    assert itinerary["finance"]["fully_allocated_expenses"] == itinerary["cost"] + itinerary["finance"]["aircraft_allocation"]
    assert itinerary["finance"]["fully_allocated_contribution"] == -itinerary["finance"]["fully_allocated_expenses"]
    assert route["route"]["finance"]["fully_allocated_expenses"] > 0
    duplicate = A.app.test_client()
    json_ok(duplicate.post("/api/auth/login", json={"pilot_id": "PAC0001", "password": PASSWORD}))
    duplicate_headers = {"X-Otto-Confirmation": json_ok(duplicate.get(API))["confirmation"]}

    def competing_release(client, auth, key):
        response = client.post(API + "/dispatch", headers=auth, json=dict(
            body, action="commit", review=review["review"], request_key=key))
        return response.status_code, key, response.json

    with ThreadPoolExecutor(2) as pool:
        results = [work.result() for work in (pool.submit(competing_release, owner, headers, "multi"),
                                               pool.submit(competing_release, duplicate, duplicate_headers, "competing"))]
    assert sorted(status for status, _, _ in results) == [200, 409], results
    _, key, committed = next(r for r in results if r[0] == 200)
    first = committed["id"]
    assert commit(body, review["review"], key)["id"] == first
    assert commit(body, review["review"], "multi-again", status=409)["error"]
    assert plan("POS-MD11", "NZCH", status=409)["error"]
    assert any(p["status"] == "SCHEDULED" and p["remark"] == "FERRY" and p["flight"] == review["flight_number"]
               for p in json_ok(visitor.get("/api/va/board"))["departures"])

    # A separate delegated release can position the aircraft between two off-network airports.
    dispatcher = A.app.test_client()
    json_ok(dispatcher.post("/api/auth/login", json={"pilot_id": accounts["dispatcher"], "password": PASSWORD}))
    delegated = {"X-Otto-Confirmation": json_ok(dispatcher.get(API))["confirmation"]}
    preferred = json_ok(owner.post(API + "/routings",headers=headers,json=dict(action="save",origin="YPAD",
        destination="YSCB",name="Authorized fixture reposition route",aircraft=["MD11F"],default=True,
        source="Staff-authored",source_ref="Synthetic PAC test coordinates",permission_confirmed=True,fixes=[[-35.2,143.2,"PACTR"]])))
    direct = plan("POS-DIRECT", "YSCB", method="preferred",client=dispatcher, auth=delegated)
    network = {r[k]["icao"] for r in A.ROUTES.values() for k in ("origin", "destination")}
    assert not {"YPAD", "YSCB"} & network and len(direct["route"]["sectors"]) == 1
    assert any(row["id"]==preferred["id"] and row["default"] for row in direct["route"]["sectors"][0]["preferred"])
    direct_body = packet(direct,planning_method="preferred",sector_methods={"0":"preferred"},
                         sector_routings={"0":preferred["id"]})
    direct_review = preview(direct_body, client=dispatcher, auth=delegated)
    assert direct_review["positioning"]["sectors"][0]["planning_method"]=="preferred"
    direct_id = commit(direct_body, direct_review["review"], "direct", client=dispatcher, auth=delegated)["id"]
    parity_body = packet(plan("POS-PARITY", "YSCB", method="preferred"), planning_method="preferred",
                         sector_methods={"0":"preferred"}, sector_routings={"0":preferred["id"]})
    parity_review = preview(parity_body)
    parity_id = commit(parity_body, parity_review["review"], "parity")["id"]

    # Validate a direct SimBrief release with the existing OFP checks and public waypoint batch.
    route_ofp = plan("POS-OFP", "NZCH", method="simbrief")
    sector = route_ofp["route"]["sectors"][0]
    plan_input = packet(route_ofp, sector=0, planning_method="simbrief")
    generated = json_ok(owner.post(API + "/plan", headers=headers, json=dict(plan_input, action="generate")))
    assert generated["params"]["fltnum"] == sector["filing_number"]
    simbrief = simbrief_document(A, sector["filing_number"], "POS-OFP", "MD11F", 0, int(time.time()),
                                 mission={k: A.airport_obj(sector[k]) for k in ("origin", "destination")})
    imported = json_ok(owner.post(API + "/plan", headers=headers,
                                  json=dict(plan_input, action="import", raw=json.dumps(simbrief))))
    reuse = dict(action="ofp_seed",plan_token=imported["plan_token"],permission_confirmed=True,
                 rights_reference="Synthetic fixture authorized by its author")
    assert dispatcher.post(API+"/routings",headers=delegated,json=reuse).status_code==409
    copied = json_ok(owner.post(API+"/routings",headers=headers,json=reuse))
    assert copied["seed"]["ofp_id"]==imported["plan"]["identity"]
    assert not ({"fuel","payload_lbs","tow_lbs"} & copied["seed"].keys())
    source = dict(ofp_reference=copied["ofp_reference"],use_ofp_geometry=True,origin=sector["origin"],
                  destination=sector["destination"],name="Authorized test OFP",aircraft=["MD11F"])
    check = json_ok(owner.post(API+"/routings",headers=headers,json=dict(source,action="preview")))
    saved = json_ok(owner.post(API+"/routings",headers=headers,json=dict(source,action="save",validation=check["validation"])))
    assert json_ok(owner.get(API+"/routings?id="+saved["id"]))["routing"]["data"]["source"]=="SimBrief OFP"
    ofp_body = packet(route_ofp, planning_method="simbrief", plan_tokens={"0": imported["plan_token"]})
    ofp_review = preview(ofp_body)
    ofp_id = commit(ofp_body, ofp_review["review"], "ofp")["id"]
    history = {**reuse,"flight_id":ofp_id}
    assert dispatcher.post(API+"/routings",headers=delegated,json=history).status_code==409
    json_ok(owner.post(API+"/routings",headers=headers,json=history))

    multi_ofp = plan("POS-MULTI-OFP", "VHHH", method="simbrief")
    multi_tokens = {}
    for i, leg in enumerate(multi_ofp["route"]["sectors"]):
        document = simbrief_document(A, leg["filing_number"], "POS-MULTI-OFP", "MD11F", 0, int(time.time()),
                                     departure=leg["planned_out"],
                                     mission={k: A.airport_obj(leg[k]) for k in ("origin", "destination")})
        accepted = json_ok(owner.post(API + "/plan", headers=headers,
                                      json=packet(multi_ofp, action="import", sector=i, raw=json.dumps(document))))
        multi_tokens[str(i)] = accepted["plan_token"]
    multi_body = packet(multi_ofp, planning_method="simbrief", plan_tokens=multi_tokens)
    assert len(preview(multi_body)["positioning"]["sectors"]) == len(multi_tokens) >= 2
    swapped = dict(multi_body, plan_tokens={**multi_tokens, "1": multi_tokens["0"]})
    assert "inputs changed" in preview(swapped, status=409)["error"]

    # Reuse an authorized geometry for the final sector while keeping the earlier
    # sectors on their separately validated SimBrief plans.
    last = str(len(multi_tokens)-1)
    final_sector = multi_ofp["route"]["sectors"][-1]
    seed = json_ok(owner.post(API+"/routings",headers=headers,json=dict(reuse,plan_token=multi_tokens[last])))
    source = dict(ofp_reference=seed["ofp_reference"],use_ofp_geometry=True,origin=final_sector["origin"],
                  destination=final_sector["destination"],name="Mixed itinerary fixture",aircraft=["MD11F"])
    validation = json_ok(owner.post(API+"/routings",headers=headers,json=dict(source,action="preview")))["validation"]
    preferred_leg = json_ok(owner.post(API+"/routings",headers=headers,json=dict(source,action="save",validation=validation)))
    mixed = dict(multi_body,sector_methods={last:"preferred"},sector_routings={last:preferred_leg["id"]},
                 plan_tokens={key:token for key,token in multi_tokens.items() if key!=last})
    legs = preview(mixed)["positioning"]["sectors"]
    assert [leg["planning_method"] for leg in legs] == ["simbrief"]*(len(legs)-1) + ["preferred"]
    assert [leg["flight_number"] for leg in legs] == [leg["flight_number"] for leg in multi_ofp["route"]["sectors"]]
    mixed_load = json_ok(owner.post(API + "/loadsheet", headers=headers, json=mixed))["sectors"]
    assert [sector["loadsheet"] for sector in mixed_load] == [sector["loadsheet"] for sector in legs]
    assert not any(sector["estimated_ofp_fuel"] for sector in mixed_load)
    awaiting_ofp = dict(mixed, plan_tokens={key:token for key,token in mixed["plan_tokens"].items() if key!="0"})
    pending_load = json_ok(owner.post(API + "/loadsheet", headers=headers, json=awaiting_ofp))["sectors"]
    assert [sector["estimated_ofp_fuel"] for sector in pending_load] == [True] + [False]*(len(legs)-1)
    assert preview(awaiting_ofp, status=409)["error"]

    policy(owner, False, 10)
    assert plan("POS-OFP", "YSSY", status=409)["error"]
    assert otto.advance(A.db, A.app.logger, lambda: out) == (4, 0)
    with closing(A.db()) as con:
        descriptors = otto.live_descriptors(con, A.AIRPORTS, False)
        assert {row["id"] for row in descriptors if row["positioning"]} == {ofp_id, first, direct_id, parity_id}
        assert all("reg" not in row for row in descriptors)
        assert otto.live_plans(con, [ofp_id])[ofp_id]["points"][1][2] == "FIX0"

    early = out + 300
    with patch.object(A.time, "time", return_value=early):
        for flight in (first, parity_id):
            json_ok(owner.post(f"{API}/{flight}/expedite", headers=headers,
                               json={"confirmed": True, "reason": "Synthetic expedited positioning"}), 202)
    assert otto.advance(A.db, A.app.logger, lambda: early + 1) == (4, 0)
    with closing(A.db()) as con, con:
        remaining = con.execute("SELECT * FROM otto_flights WHERE status='Committed' AND registration='POS-MD11'").fetchone()
        assert remaining["dep"] == stop and remaining["out_at"] == review["positioning"]["sectors"][1]["planned_out"]
        turn = con.execute("SELECT profile, minutes, started_at FROM aircraft_turnarounds WHERE flight_id=?",
                           (first,)).fetchone()
        assert tuple(turn) == ("technical", 30, early)
        assert con.execute("SELECT location,status FROM airframes WHERE reg='POS-MD11'").fetchone()[:] == (stop, "Booked")
        assert not va.claim_airframe(con, "POS-MD11", "MD11F", stop)
    with patch.object(A.time, "time", return_value=early + 1):
        active_sector = json_ok(owner.get(API + "/" + remaining["id"]))["release"]
    assert active_sector["positioning"]["sequence"] == 2
    assert len(active_sector["positioning"]["sectors"]) == len(itinerary["sectors"])
    assert active_sector["loadsheet"] == itinerary["sectors"][1]["loadsheet"]

    # Exercise restart recovery through the ordinary worker with the master switch disabled.
    finished = max(review["positioning"]["sectors"][-1]["planned_in"], direct_review["planned_in"],
                   ofp_review["planned_in"]) + 10
    completed = subprocess.run([sys.executable, "-c", "import app, otto, sys; "
                                "assert otto.advance(app.db, app.app.logger, lambda: float(sys.argv[1]))[1] == 0",
                                str(finished)], cwd=A.BASE, capture_output=True, text=True, timeout=60)
    assert completed.returncode == 0, completed.stderr
    assert otto.advance(A.db, A.app.logger, lambda: finished + 60) == (0, 0)
    with closing(A.db()) as con:
        assert all(con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == count
                   for table, count in original.items())
        rows = con.execute("SELECT dep,arr,revenue,cost,category FROM flight_operations WHERE source='otto'").fetchall()
        assert len(rows) == len(schedule) + 3 and all(r["revenue"] == 0 < r["cost"] for r in rows)
        assert {r["category"] for r in rows} == {"Otto positioning"}
        tail = con.execute("""SELECT location, cycles, fuel_onboard_lbs, hours_since_check, fuel_observation_otto_id
                              FROM airframes WHERE reg='POS-MD11'""").fetchone()
        assert tail["location"] == "VHHH" and tail["cycles"] == len(schedule) and tail["fuel_onboard_lbs"] > 0
        assert tail["hours_since_check"] > 0 and tail["fuel_observation_otto_id"] == remaining["id"]
        assert con.execute("SELECT json_extract(settlement,'$.modeled_arrival_fuel_lbs') FROM otto_flights WHERE id=?",
                           (remaining["id"],)).fetchone()[0] == tail["fuel_onboard_lbs"]
        expedited = con.execute("SELECT arrived_at, revenue,cost FROM otto_flights WHERE id=?", (first,)).fetchone()
        assert expedited["arrived_at"] == early and expedited["revenue"] == 0
        assert expedited["cost"] == review["positioning"]["sectors"][0]["cost"]
        settled = [con.execute("SELECT revenue,cost,block_min,flight_min,fuel_used_lbs FROM otto_flights WHERE id=?",
                               (flight,)).fetchone()[:] for flight in (direct_id, parity_id)]
        assert settled[0] == settled[1]
    assert any(p["status"] == "ARRIVED" and p["remark"] == "FERRY" for p in json_ok(visitor.get("/api/va/board"))["arrivals"])

    json_ok(owner.post("/api/auth/login", json={"pilot_id": "PAC0001", "password": PASSWORD}))
    headers["X-Otto-Confirmation"] = policy(owner, True, 10)
    tail = "N112PC"
    with closing(A.db()) as con, con:
        con.execute("UPDATE airframes SET location='YBBN' WHERE reg=?", (tail,))
    before_offer = packet(plan(tail, "YSSY"))
    with closing(A.db()) as con, con:
        offer = bring_home_offer(A, con, tail)
        insert_job(va, con, offer)
    assert "ferry offer changed" in preview(before_offer, status=409)["error"]
    assert any(frame["reg"] == tail for frame in json_ok(
        owner.get(API + "/options?network=positioning"))["aircraft"])
    with_offer = packet(plan(tail, "YSSY"))
    reviewed = preview(with_offer)
    assert reviewed["positioning"]["ferry_offer"]["id"] == offer["id"]
    assert reviewed["positioning"]["ferry_offer"]["kind"] == "bring_home"
    assert "Confirm withdrawal" in commit(with_offer, reviewed["review"], "recovery-offer", status=409)["error"]
    approved = dict(with_offer, withdraw_mission=offer["id"])
    with closing(A.db()) as con, con:
        con.execute("UPDATE jobs SET data=? WHERE id=?", (json.dumps(dict(offer, bring_home_instance="reissued")), offer["id"]))
    assert "ferry offer changed" in commit(approved, reviewed["review"], "recovery-offer", status=409)["error"]
    with closing(A.db()) as con, con:
        con.execute("UPDATE jobs SET data=? WHERE id=?", (json.dumps(offer), offer["id"]))
    pilot = A.app.test_client()
    json_ok(pilot.post("/api/auth/login", json={"pilot_id": accounts["pilot"], "password": PASSWORD}))
    booking_rules = dict(A.settings(), enforce_ranks=False, require_type_ratings=False, enforce_pilot_location=False)
    with patch.object(A, "settings", return_value=booking_rules):
        json_ok(pilot.post("/api/booking", json=dict(mission_id=offer["id"], airframe=tail, aircraft="MD11F",
                                                    bring_home_instance=offer["bring_home_instance"])))
    assert "available company aircraft" in commit(approved, reviewed["review"], "recovery-offer", status=409)["error"]
    with closing(A.db()) as con, con:
        assert con.execute("SELECT status,pilot_id FROM jobs WHERE id=?", (offer["id"],)).fetchone()[:] == (
            "booked", accounts["pilot"])
    json_ok(pilot.delete("/api/booking"))
    offer, status = va.job_by_id(offer["id"])
    assert status == "open"
    assert "ferry offer changed" in commit(approved, reviewed["review"], "recovery-offer", status=409)["error"]
    approved = packet(plan(tail, "YSSY"), withdraw_mission=offer["id"])
    reviewed = preview(approved)
    with patch.object(otto, "save_sector", side_effect=ValueError("Synthetic write failure")):
        assert commit(approved, reviewed["review"], "recovery-offer", status=409)["error"] == "Synthetic write failure"
    assert va.job_by_id(offer["id"]) == (offer, "open")
    with closing(A.db()) as con:
        assert con.execute("SELECT status FROM airframes WHERE reg=?", (tail,)).fetchone()[0] == "Available"
    release = commit(approved, reviewed["review"], "recovery-offer")
    assert commit(approved, reviewed["review"], "recovery-offer") == release
    assert va.job_by_id(offer["id"]) == (offer, "expired")
    rejected = pilot.post("/api/booking", json=dict(mission_id=offer["id"], airframe=tail, aircraft="MD11F",
                                                    bring_home_instance=offer["bring_home_instance"]))
    assert rejected.status_code in (400, 404, 409), rejected.get_json()
    events = json_ok(owner.get(f"{API}/{release['id']}"))["events"]
    assert [event["detail"]["id"] for event in events if event["event"] == "ferry_offer_withdrawn"] == [offer["id"]]

    regular_tail = "N110PC"
    with closing(A.db()) as con, con:
        frame = dict(con.execute("SELECT * FROM airframes WHERE reg=?", (regular_tail,)).fetchone())
        with patch.object(va, "LIVE_HUBS", ["KJFK"]):
            regular = va._ferry_job(random.Random(1), frame, set(), con)
        assert regular and regular["ferry_offer"] == "regular"
        insert_job(va, con, dict(regular, training=True))
    assert "protected aircraft assignment" in plan(regular_tail, "KJFK", status=409)["error"]
    with closing(A.db()) as con, con:
        insert_job(va, con, regular)
    regular_body = packet(plan(regular_tail, "KJFK"))
    regular_review = preview(regular_body)
    assert regular_review["positioning"]["ferry_offer"]["kind"] == "regular"
    regular_release = commit(dict(regular_body, withdraw_mission=regular["id"]), regular_review["review"], "regular-offer")
    assert va.job_by_id(regular["id"]) == (regular, "expired")
    otto.advance(A.db, A.app.logger, lambda: time.time() + 24 * 3600)
    with closing(A.db()) as con:
        rows = con.execute("SELECT registration,status,issue FROM otto_flights WHERE id IN (?,?)",
                           (release["id"], regular_release["id"])).fetchall()
        assert len(rows) == 2 and all(row["status"] == "Completed" for row in rows), [dict(row) for row in rows]
