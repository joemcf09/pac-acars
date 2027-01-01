"""Route weight checks and the mixed mainland/island resupply scenario."""
import json
from pathlib import Path
import random
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import app as A
import dispatch
import missiongen
import shipments
import va


def test_747_takeoff_limit_is_reported_and_overweight_ofp_is_rejected(monkeypatch):
    code = "B744F"
    # Keep the two near-limit cases at their reference fuel assumptions.
    monkeypatch.setitem(A.FLEET[code], "fuel_burn_pph", 24000)
    client = A.app.test_client()
    assert client.post("/api/auth/setup", json={"password": "Takeoff-Check-Test-8"}).status_code == 200
    settings = {"enforce_pilot_location": False, "enforce_airframes": False, "cargo_orders_enabled": False}
    cases = (("PAC9183", "EHAM", "SYCJ", "Oil-field chemicals (Class 8 corrosives)", 2894),
             ("PAC9194", "KCVG", "EPWA", "Engine control units and wiring harnesses", 587))
    for enabled in (False, True):
        assert client.post("/api/settings", json={**settings, "volumetric_loading": enabled}).status_code == 200
        for identity, origin, destination, cargo, excess in cases:
            mission = {"id": identity, "title": cargo, "category": "Express", "priority": "High", "cargo": cargo,
                       "aircraft": [code], "origin": A.airport_obj(origin), "destination": A.airport_obj(destination),
                       "payload_lbs": 249000, "target_block_min": 600, "live": True}
            now = time.time()
            with A.db() as con:
                con.execute("INSERT OR REPLACE INTO live_missions (id, data, scenario_key, created, expires, status) "
                            "VALUES (?, ?, ?, ?, ?, 'open')", (identity, json.dumps(mission), identity, now, now + 86400))
            request = {"mission_id": identity, "aircraft": code}
            sheet = client.post("/api/plan/loadsheet", json={**request, "seed": f"PRE|PILOT-ACCEPTANCE|{identity}"}).get_json()
            mtow = next(check for check in sheet["checks"] if check["code"] == "MTOW")
            assert 0 < sheet["loadsheet"]["payload"] <= 249000 - excess
            assert mtow["margin"] >= 0 and sheet["ok"]

            raw = {"params": {"units": "lbs"}, "origin": {"icao_code": origin}, "destination": {"icao_code": destination},
                   "aircraft": {"icaocode": "B744"}, "weights": {"payload": 249000, "est_tow": mtow["limit"] + excess, "max_tow": mtow["limit"]}}
            response = client.post("/api/ofp/import", json={**request, "raw": json.dumps(raw)})
            result = response.get_json()
            assert any(f"{excess:,} lb over" in error for error in result["errors"])
            booking = client.post("/api/booking", json={**request, "ofp": result["ofp"], "zone_ack": True})
            assert booking.status_code == 400 and f"{excess:,} lb over" in booking.get_json()["error"]

            raw["weights"]["est_tow"] = mtow["limit"]
            revised = client.post("/api/ofp/import", json={**request, "raw": json.dumps(raw)}).get_json()
            assert revised["errors"] == []

    assert A.ofp_takeoff_weight_error({"tow_lbs": 875001}) is None  # older OFPs may omit the airframe limit


def test_africa_resupply_brief_matches_mainland_destinations(monkeypatch):
    scenario = next(s for s in missiongen.SCENARIOS if s["key"] == "challenge_africa")
    new_description = scenario["cargo"][0]
    old_description = "Island resupply: food, medicine and mail"
    assert new_description == "Regional resupply: food, medicine and mail"
    monkeypatch.setitem(va.C, "settings", lambda: {"volumetric_loading": True})
    for origin, destination in (("HAAB", "FYWH"), ("FAOR", "HAAB")):
        current = dict(scenario, types=["B752F"], cargo=[new_description])
        previous = dict(current, cargo=[old_description])
        new = va._scenario_mission(random.Random(42), current, None, origin, set(), origin, destination)
        old = va._scenario_mission(random.Random(42), previous, None, origin, set(), origin, destination)
        assert new and old
        assert new_description in new["briefing"] and old_description not in new["briefing"]
        assert new["payload_lbs"] == old["payload_lbs"]
        assert new["volume_plan"] == old["volume_plan"]
        assert new["cargo_density"] == old["cargo_density"]
        assert dispatch.pool_for(new["cargo"], new["category"], new) == dispatch.pool_for(old["cargo"], old["category"], old)
        assert shipments.sector_for(new["cargo"]) == shipments.sector_for(old["cargo"])
