"""Specialist jobs on the mission board (AOG, satellite, racehorses, F1 freight...) are whole-aircraft charters. With
volumetric loading on they are sold per chargeable kilo like everything else, but never below their cost-plus charter
price, so a light AOG engine on a big freighter doesn't fly at a loss."""
import app as A
import economics
import missiongen

ON = {"volumetric_loading": True}


def _mission(key, payload, aircraft):
    scen = next(s for s in missiongen.SCENARIOS if s["key"] == key)
    return {"title": "t", "category": scen["category"], "priority": scen["priority"], "cargo": scen["cargo"][0],
            "payload_lbs": payload, "aircraft": aircraft, "scenario": key, "origin": {}, "destination": {}}


def test_every_fixed_consignment_scenario_is_specialist():
    keys = [s["key"] for s in missiongen.SCENARIOS if s.get("fixed_consignment")]
    assert "aog_engine" in keys and "racehorses" in keys and "satellite" in keys
    assert all(economics.specialist({"scenario": k}) for k in keys)
    assert not economics.specialist({"scenario": "ecommerce"}) and not economics.specialist({})


def test_light_aog_engine_on_a_widebody_pays_its_way():
    wide = [c for c in ("B744F", "B77F", "B748F") if c in A.FLEET][:1]
    m = _mission("aog_engine", 12000, wide)
    code, dist = wide[0], 3000
    terms = economics.freight_terms(m, code, A.FLEET, ON, dist)
    assert terms["reservation_basis"] == "specialist"
    legacy, _ = economics._legacy_contract(m, A.FLEET, ON, dist)
    assert terms["reservation_floor_usd"] == round(legacy)
    est = economics.estimate(m, code, A.FLEET, ON, dist, booking=terms)
    assert est["revenue"] >= terms["reservation_floor_usd"] and est["profit"] > 0, est
    assert any("Specialist charter minimum" in n for n in est["notes"])
    price, _ = economics.contract(m, A.FLEET, ON, dist)
    assert price >= terms["reservation_floor_usd"], "the mission card shows the charter price too"


def test_ordinary_freight_keeps_the_per_kilo_price():
    code = next(c for c in ("B763F", "B752F") if c in A.FLEET)
    m = dict(_mission("aog_engine", 30000, [code]), scenario="ecommerce", category="Express")
    assert "reservation_floor_usd" not in economics.freight_terms(m, code, A.FLEET, ON, 2000)
    assert not economics.freight_terms(_mission("aog_engine", 12000, [code]), code, A.FLEET, {}, 2000), "switch off: old pricing"


def test_job_board_urgent_and_short_hop_jobs_are_charters_too():
    code = next(c for c in ("B738F", "B38M") if c in A.FLEET)
    dolphins = {"title": "Dolphin transfer to Colombo", "category": "Special cargo", "priority": "High", "job_type": "Dolphins",
                "cargo": "Dolphins in water tanks", "payload_lbs": 26500, "aircraft": [code], "origin": {}, "destination": {}}
    assert economics.specialist(dolphins)
    terms = economics.freight_terms(dolphins, code, A.FLEET, ON, 1773)
    est = economics.estimate(dolphins, code, A.FLEET, ON, 1773, booking=terms)
    assert terms.get("reservation_basis") == "specialist" and est["profit"] > 0, est
    assert economics.specialist({"urgent_kind": "AOG"})
    assert not economics.specialist({"category": "Scheduled", "cargo": "General cargo"})
