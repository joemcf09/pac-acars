"""Directional market policy, frozen scheduled offers, staff rules and worker publication."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import random
import shutil
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def exercise(A, root):
    import auth
    import cargo_demand as D
    import economics
    import missiongen
    import mission_worker
    import shipments
    import speedup
    import va
    import volume

    config = json.loads(D.CONFIG_PATH.read_text())
    policy = D.parse_policy(config)
    neutral = D.parse_policy(dict(config, multipliers={}))
    rules = {"volumetric_loading": True, "directional_cargo_demand": True}
    assert D.adjustment(policy, "VHHH", "PANC", .8)["adjusted_target_volume_factor"] == 1
    assert abs(D.adjustment(policy, "PANC", "VHHH", .8)["adjusted_target_volume_factor"] - .36) < 1e-8
    assert D.adjustment(policy, "VHHH", "ZSPD", .8)["multiplier"] == 1
    assert D.adjustment(policy, "PANC", "KCVG", .8)["multiplier"] == 1
    assert D.adjustment(neutral, "VHHH", "PANC", .7)["multiplier"] == 1
    assert D.adjustment(policy, "INVALID", "VHHH", .7)["fallback"] == "unknown_region"
    assert shipments.region("INVALID") == "NA" and D.market_region("INVALID") is None
    assert D.market_region("OMDW") == D.market_region("LTFM") == "ME"
    bad = root / "invalid.json"
    for value in (-1, float("inf"), float("nan"), "0.95", True):
        bad.write_text(json.dumps(dict(config, multipliers={"NA": {"AS": value}})))
        assert D.load_policy(bad) is None
    bad.write_text('{"version":"one","version":"two","multipliers":{}}')
    assert D.load_policy(bad) is None
    assert D.load_policy(root / "missing.json") is None
    print("ok regional asymmetry, exemptions, unknowns and invalid configuration")

    market = next(s for s in missiongen.SCENARIOS if s["key"] == "dg_batteries")
    assert sum(bool(s.get("market_driven")) for s in missiongen.SCENARIOS) == 16
    args = (market, None, "VHHH", set(), "VHHH", "PANC")
    a = va._scenario_mission(random.Random(4), *args, demand_context=(rules, None))
    b = va._scenario_mission(random.Random(4), *args, demand_context=(rules, neutral))
    c = va._scenario_mission(random.Random(4), *args, demand_context=(rules, policy))
    assert a and b and c
    assert b["volume_plan"].pop("directional_demand")["multiplier"] == 1 and a == b
    assert a["cargo_density"] == c["cargo_density"]
    assert c["volume_plan"]["directional_demand"]["multiplier"] == 1.25
    assert c["payload_lbs"] >= a["payload_lbs"]
    for key in ("hurricane", "semiconductor", "ferry_paint", "phone_launch", "isotopes"):
        scen = next(s for s in missiongen.SCENARIOS if s["key"] == key)
        assert D.live_adjustment(scen, policy, "VHHH", "PANC", .8) is None
    assert D.live_adjustment(dict(market, fixed_consignment=True), policy, "VHHH", "PANC", .8) is None
    assert not D.market_freight({"category": "Checkride", "id": "PAC001"})
    assert not D.market_freight({"charter": {"dedicated_aircraft": True}})
    assert not D.market_freight({"urgent_kind": "AOG"})
    print("ok live commodity draw parity and specialist, relief, training and ferry exclusions")

    founder = A.app.test_client()
    assert founder.post("/api/auth/setup", json={"password": "Demand-Staff-123"}).status_code == 200
    with A.db() as con:
        con.execute("INSERT INTO pilots (id,name,email,hub,location,joined,status,checkride,staff) VALUES "
                    "('PAC0002','Demand Pilot','demand@example.com','KCVG','KCVG',1790000000,'Active','Passed',0)")
    auth._set_password("PAC0002", "Demand-Pilot-123")
    pilot = A.app.test_client()
    assert pilot.post("/api/auth/login", json={"pilot_id": "PAC0002", "password": "Demand-Pilot-123"}).status_code == 200
    assert pilot.post("/api/settings", json=rules).status_code == 403
    assert founder.post("/api/settings", json={"directional_cargo_demand": "false"}).status_code == 400
    assert not A.settings()["directional_cargo_demand"]
    assert A.scheduled_context({"directional_cargo_demand": True}) is None
    mid = "PAC1022"
    route = A.ROUTES[mid]
    open_path = "/api/plan/scheduled-demand"
    assert founder.post(open_path, json={"mission_id": mid}).json["mission"]["payload_lbs"] == route["payload_lbs"]

    def call(client, url, body):
        response = client.post(url, json=body)
        assert response.status_code == 200, (url, response.status_code, response.get_json())
        return response.get_json()

    def board(client):
        speedup._store.clear()
        return next(r for r in client.get("/api/bootstrap").json["routes"] if r["id"] == mid)

    call(founder, "/api/settings", dict(rules, cargo_orders_enabled=False, enforce_ranks=False,
                                        enforce_airframes=False, enforce_pilot_location=False))
    with patch.object(D, "operating_day", return_value="2026-12-09"):
        with ThreadPoolExecutor(max_workers=2) as pool:
            offers = list(pool.map(lambda client: call(client, open_path, {"mission_id": mid}), (founder, pilot)))
        signed, another = offers
        assert signed["mission"] == another["mission"] and signed["demand_plan"] != another["demand_plan"]
        mission, token = signed["mission"], signed["demand_plan"]
        shown = board(founder)
        assert shown["payload_lbs"] == mission["payload_lbs"]
        assert shown["scheduled_demand"]["id"] == mission["scheduled_demand"]["id"]
        assert A.ROUTES[mid] == route and "scheduled_demand" not in route
        with patch.object(D, "scheduled_offer", wraps=D.scheduled_offer) as build:
            assert board(founder)["scheduled_demand"]["id"] == shown["scheduled_demand"]["id"]
            assert build.call_count == 0
        for code in ("B738F", "B752F"):
            body = {"mission_id": mid, "aircraft": code, "demand_plan": token}
            ls = call(founder, "/api/plan/loadsheet", dict(body, payload_lbs=900_000, seed="PRE|tampered"))
            assert ls["seed"] != "PRE|tampered"
            assert ls["payload_requested"] <= mission["payload_lbs"]
            econ = call(founder, "/api/economics/estimate", body)
            assert ls["totals"]["weight_lbs"] == econ["payload_lbs"]
            assert ls["usable_cube"]["ok"]
    print("ok staff permission, simultaneous offers, route cache and aircraft reselection")

    request = {"mission_id": mid, "aircraft": "B738F", "demand_plan": token}
    assert pilot.post("/api/plan/loadsheet", json=request).status_code == 400
    envelope, signature = token.rsplit(".", 1)
    changed = ("A" if signature[0] != "A" else "B") + signature[1:]
    assert founder.post(open_path, json=dict(request, demand_plan=f"{envelope}.{changed}")).status_code == 409
    assert founder.post(open_path, json=dict(request, mission_id="PAC1001")).status_code == 409
    with patch.object(D, "PLAN_MAX_AGE", -1):
        assert founder.post(open_path, json=request).status_code == 409
    with patch.object(D, "operating_day", return_value="2026-12-10"), patch.object(D, "load_policy", return_value=neutral):
        A._DAILY_OFFERS.clear()    # equivalent to a process restart for the in-memory offer cache
        fresh = founder.get("/api/bootstrap").json
        assert next(r for r in fresh["routes"] if r["id"] == mid)["scheduled_demand"]["operating_date"] == "2026-12-10"
        assert call(founder, open_path, {"mission_id": mid, "offer_id": shown["scheduled_demand"]["id"]})["updated"]
        assert call(founder, open_path, request)["mission"] == mission
        preview = call(founder, "/api/plan/loadsheet", request)
        assert preview["payload_requested"] == mission["payload_lbs"]
        full_ofp = {"origin": mission["origin"], "destination": mission["destination"],
                    "payload_lbs": preview["totals"]["weight_lbs"], "aircraft_icao": "B738"}
        with patch.object(A, "parse_ofp", return_value=full_ofp):
            imported = call(founder, "/api/ofp/import", dict(request, raw="{}", loadsheet_lbs=full_ofp["payload_lbs"]))
        assert not imported["errors"] and imported["ofp"]["payload_lbs"] == full_ofp["payload_lbs"]
        test_ofp = {"origin": mission["origin"], "destination": mission["destination"], "payload_lbs": 900}
        stale = founder.post("/api/booking", json={"mission_id": mid, "aircraft": "B738F", "ofp": test_ofp, "zone_ack": True})
        assert stale.status_code == 409 and "current scheduled load" in stale.json["error"], stale.json
        booking = call(founder, "/api/booking", dict(request, zone_ack=True))
        assert booking["mission"]["scheduled_demand"] == mission["scheduled_demand"]
        assert booking["mission"]["cargo_density"] == mission["cargo_density"]
        assert booking["manifest_seed"] == preview["seed"]
        assert booking["dispatch"]["totals"]["weight_lbs"] == preview["totals"]["weight_lbs"]
        call(founder, "/api/settings", {"volumetric_loading": False})
        assert founder.get("/api/acars/status").json["booking"]["mission"]["scheduled_demand"] == mission["scheduled_demand"]
        costs = economics.estimate(booking["mission"], booking["aircraft"], A.FLEET, rules, route["distance_nm"], booking=booking)
        pirep = {"payload_lbs": costs["payload_lbs"], "block_min": costs["block_min"], "fuel_used_lbs": costs["fuel_lbs"], "status": "Delivered"}
        settled = economics.flight_economics(pirep, booking, A.FLEET, rules, route["distance_nm"])
        assert costs["revenue"] == settled["revenue"] and booking["freight_rate"] == costs["freight_rate"]
    print("ok tampering, expiry, shared cache loss, rollover and old booking economics")

    vhh = A.ROUTES["PAC6003"]
    long_offer = D.scheduled_offer(vhh, policy, "2026-12-09", A.FLEET, A.AIRPORTS, A.scheduled_payload_limit)
    cap = long_offer["scheduled_demand"]["operational_cap_lbs"]
    assert 0 < long_offer["payload_lbs"] <= cap
    fallback = D.scheduled_offer(vhh, policy, "2026-12-09", A.FLEET, A.AIRPORTS, lambda route, code: 0)
    assert fallback["demand_fallback"] == "no_operational_payload"
    assert D.scheduled_offer(A.ROUTES["PAC2097"], policy, "2026-12-09", A.FLEET, A.AIRPORTS, A.scheduled_payload_limit) is A.ROUTES["PAC2097"]
    zero = D.parse_policy(dict(config, multipliers={"NA": {"AS": 0}}))
    no_cargo = D.scheduled_offer(A.ROUTES["PAC7014"], zero, "2026-12-09", A.FLEET, A.AIRPORTS, A.scheduled_payload_limit)
    assert no_cargo["payload_lbs"] == 0 and no_cargo["category"] == "Scheduled"
    assert economics.estimate(no_cargo, "B77F", A.FLEET, rules, no_cargo["distance_nm"])["revenue"] == 0
    offered = D.scheduled_offer(A.ROUTES["PAC6007"], policy, "2026-12-09", A.FLEET, A.AIRPORTS, A.scheduled_payload_limit)
    ref = offered["scheduled_demand"]["reference_aircraft"]
    assert ref != offered["aircraft"][0] and offered["payload_lbs"] <= A.FLEET[ref]["max_payload_lbs"]
    assert offered["payload_lbs"] / volume.LB_PER_KG / offered["cargo_density"]["kg_m3"] <= volume.effective_capacity_m3(A.FLEET[ref])
    no_volume = {code: dict(A.FLEET[code], cargo_volume_ft3=None) for code in route["aircraft"]}
    assert D.scheduled_offer(route, policy, "2026-12-09", no_volume, A.AIRPORTS,
                             A.scheduled_payload_limit)["demand_fallback"] == "missing_volume"
    print("ok reference aircraft, operational caps and scheduled exceptions")

    backhaul = D.scheduled_offer(A.ROUTES["PAC7014"], policy, "2026-12-09", A.FLEET, A.AIRPORTS, A.scheduled_payload_limit)
    craft = backhaul["scheduled_demand"]["reference_aircraft"]
    with A.app.test_request_context():
        fake = {"mission": backhaul, "aircraft": craft, "flight_number": backhaul["id"], "manifest_seed": "PRE|transfer-test"}
        transfer = {"id": "a" * 32, "awb": "321-00000000", "destination": "VHHH", "gross_weight_lbs": 500,
                    "data": {"contents": "Mail bags", "weight_lbs": 500, "pieces": 4, "service": "MAIL", "shc": ["GEN"], "awb_doc": {"vol_m3": 2},
                             "shipper": {"name": "Fixture shipper"}, "consignee": {"name": "Fixture receiver"}, "unit_details": [
                        {"weight_lbs": 500, "pieces": 4, "contents": "Mail bags"}], "recovery_prepaid_lbs": 500}}
        manifest = A.build_dispatch_with_transfers(fake, [transfer])
        assert manifest["usable_cube"]["ok"] and any(s.get("transfer") for s in manifest["shipments"])
        terms = economics.freight_terms(backhaul, craft, A.FLEET, rules, backhaul["distance_nm"])
        actual = {**fake, **terms, "dispatch": manifest}
        own = [s for s in manifest["shipments"] if not s.get("transfer")]
        own_only = {**actual, "dispatch": dict(manifest, shipments=own)}
        l = manifest["totals"]["weight_lbs"]
        rate = terms["freight_rate"]
        assert economics._freight_revenue(backhaul, actual, l, rate) == economics._freight_revenue(backhaul, own_only, l - 500, rate)
        transfer["data"]["awb_doc"]["vol_m3"] = 1000
        try:
            A.build_dispatch_with_transfers(fake, [transfer])
        except ValueError as error:
            assert "usable cargo volume" in str(error)
        else:
            raise AssertionError("A transfer cannot occupy more cube than the aircraft carries")
    print("ok backhaul spare capacity, joint cargo cube and prepaid recovery billing")

    # Exercise the actual worker snapshot and compare its published JSON with that generated on the snapshot.
    call(founder, "/api/settings", rules)
    with patch.object(va, "LIVE_HERE_MIN", 0), patch.object(va, "CLASSIC_SHARE", 0), patch.object(missiongen, "SCENARIOS", [market]):
        with patch.object(va, "refresh_jobs_today", lambda **kw: None), patch.object(va, "refresh_urgent_missions", lambda **kw: None):
            assert mission_worker._run_once()
    with A.db() as con:
        posted = [json.loads(r[0]) for r in con.execute("SELECT data FROM live_missions")]
        before = {table: mission_worker.rows(con, table) for table in mission_worker.INPUTS}
    with A.db() as con:
        con.execute("UPDATE pilots SET location='KMIA' WHERE id='PAC0002'")
    with A.db() as con:
        assert not mission_worker.publish(con, before, before)
    assert posted and any(m["volume_plan"]["directional_demand"]["calibration_version"] == policy.version for m in posted)
    print("ok worker snapshot reads rules and atomically publishes the demand decision")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="pac-directional-regression-") as data:
        os.environ.update(PAC_DATA_DIR=data, PAC_STAGING="1")
        shutil.copy(ROOT / "data" / "runways.json", data)
        import app
        exercise(app, Path(data))
