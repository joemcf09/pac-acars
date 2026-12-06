"""Regression coverage for volume-driven live missions and chargeable freight settlement."""
import random
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import app as A
import economics
import missiongen
import va
import volume

ON = {"volumetric_loading": True}
OFF = {"volumetric_loading": False}
LIGHT = "Cross-border e-commerce parcels"
DENSE = "Industrial machinery"


@pytest.fixture
def scenario(monkeypatch):
    monkeypatch.setitem(va.C, "settings", lambda: ON)
    return {"key": "test_vol", "category": "Express", "priority": "High", "types": ["B77F"],
            "cargo": [LIGHT], "load": (0.2, 0.2), "titles": ["Test cargo"], "briefs": ["Load {cargo}."]}


def generate(scenario, seed=41, **changes):
    return va._scenario_mission(random.Random(seed), dict(scenario, **changes), None, "KCVG", set(),
                                origin="KCVG", dest="KMIA")


def test_same_volume_different_weights(scenario):
    light = generate(scenario)
    dense = generate(scenario, cargo=[DENSE])
    varied = dict(scenario, load=(0.35, 0.9), cargo=[LIGHT, DENSE])
    seeded = generate(varied, seed=501)
    assert seeded == generate(varied, seed=501)
    assert seeded["volume_plan"]["target_volume_factor"] != generate(varied, seed=502)["volume_plan"]["target_volume_factor"]
    assert light["aircraft"] == dense["aircraft"] == ["B77F"]
    for mission in (light, dense):
        plan = mission["volume_plan"]
        assert plan["target_volume_factor"] == 0.2
        assert plan["volume_factor"] == pytest.approx(0.2, abs=0.003)
        assert plan["volume_m3"] == pytest.approx(mission["payload_lbs"] / volume.LB_PER_KG / plan["density_kg_m3"])
    assert light["payload_lbs"] < dense["payload_lbs"]
    assert light["volume_plan"]["weight_factor"] < dense["volume_plan"]["weight_factor"]


def test_structural_and_scenario_limits(scenario):
    dense = generate(scenario, cargo=[DENSE], load=(0.95, 0.95))
    assert dense["payload_lbs"] <= A.FLEET["B77F"]["max_payload_lbs"]
    assert dense["volume_plan"]["limited_by"] == "weight"
    assert dense["volume_plan"]["weight_factor"] == pytest.approx(1, abs=0.003)
    capped = generate(scenario, cargo=[DENSE], load=(0.95, 0.95), max_lbs=21_850)
    assert 0 < capped["payload_lbs"] <= 21_850
    assert capped["volume_plan"]["limited_by"] == "consignment"


def test_recommendations_can_load_the_mission(scenario, monkeypatch):
    fleet = {**A.FLEET, "B763F": dict(A.FLEET["B763F"], cargo_volume_ft3=2_000)}
    monkeypatch.setitem(va.C, "FLEET", fleet)
    mission = generate(scenario, size="heavy", types=["B77F", "B763F"], load=(0.55, 0.55))
    assert mission["payload_lbs"] < fleet["B763F"]["max_payload_lbs"]
    assert mission["aircraft"] == ["B77F"]
    assert volume.booking_mission(mission, "B77F", fleet, ON) is mission


def test_generation_fallbacks_preserve_seeded_output(scenario, monkeypatch):
    fixed = [dict(scenario, ferry=True, category="Ferry"), dict(scenario, training=True, category="Checkride")]
    fixed += [s for s in missiongen.SCENARIOS if s["key"] in ("isotopes", "satellite", "racehorses", "lobster")]
    enabled = [generate(s) for s in fixed]
    monkeypatch.setitem(va.C, "settings", lambda: OFF)
    previous = generate(scenario)
    assert previous["payload_lbs"] == round(A.FLEET["B77F"]["max_payload_lbs"] * 0.2 / 500) * 500
    assert all(m and "volume_plan" not in m for m in enabled)
    assert enabled == [generate(s) for s in fixed]
    monkeypatch.setitem(va.C, "settings", lambda: ON)
    fleet = {**A.FLEET, "B77F": dict(A.FLEET["B77F"], cargo_volume_ft3=None)}
    monkeypatch.setitem(va.C, "FLEET", fleet)
    assert generate(scenario) == previous


def test_chargeable_weight_and_tariff(scenario):
    light = generate(scenario)
    dense = generate(scenario, cargo=[DENSE])
    assert volume.chargeable_kg(100, 1) == 166.67
    assert volume.chargeable_kg(200, 1) == 200
    for mission in (light, dense):
        estimate = economics.estimate(mission, "B77F", A.FLEET, ON, 1000)
        kg = mission["payload_lbs"] / volume.LB_PER_KG
        chargeable = max(kg, mission["volume_plan"]["volume_m3"] * 166.67)
        assert estimate["chargeable_weight_kg"] == round(chargeable, 1)
        assert estimate["revenue"] == round(chargeable * estimate["freight_rate"])
        assert estimate["costs"]["handling"] == round(kg * 0.12)


def test_mixed_awb_quote_settlement_and_recovery(scenario):
    code = "B77F"
    mission = dict(generate(scenario), payload_lbs=6000)
    awbs = [
        {"weight_lbs": 3000, "awb_doc": {"vol_m3": 18}},
        {"weight_lbs": 3000, "awb_doc": {"vol_m3": 2}},
    ]
    recovery = {"transfer": True, "shipment_id": "RECOVERY", "weight_lbs": 1000,
                "recovery_prepaid_lbs": 1000, "awb_doc": {"vol_m3": 20}}
    rate = economics.freight_rate(mission, A.FLEET[code], ON, 1000)
    booking = {"mission": mission, "aircraft": code, "freight_rate": rate}
    booking["dispatch"] = {"shipments": awbs + [recovery], "totals": {"weight_lbs": 7000}}
    estimate = economics.estimate(mission, code, A.FLEET, ON, 1000, block_min=120, trip_fuel_lbs=9000, booking=booking)
    flight = {"payload_lbs": 7000, "block_min": 120, "fuel_used_lbs": 9000, "status": "Delivered"}
    actual = economics.flight_economics(flight, booking, A.FLEET, ON, 1000)
    expected = (18 * 166.67 + 3000 / volume.LB_PER_KG) * rate
    assert estimate["revenue"] == actual["revenue"] == round(expected)
    assert actual["costs"] == estimate["costs"]
    assert actual["costs"]["handling"] == round(7000 / volume.LB_PER_KG * 0.12)
    assert actual == economics.flight_economics(flight, booking, A.FLEET, OFF, 1000)
    assert economics.flight_economics(dict(flight, payload_lbs=1000), booking, A.FLEET, ON, 1000)["revenue"] == 0
    released = dict(booking, cargo_released_ids=["RECOVERY"])
    assert economics.manifested_payload_lbs(released, 7000) == 6000
    assert economics.flight_economics(dict(flight, payload_lbs=6000), released, A.FLEET, ON, 1000)["revenue"] == round(expected)
    for status, multiplier in (("Delivered late", 0.85), ("Diverted", 0.6), ("Failed", 0)):
        settled = economics.flight_economics(dict(flight, status=status), booking, A.FLEET, ON, 1000)
        assert settled["revenue"] == round(expected * multiplier)
    late_urgent = dict(booking, mission=dict(mission, urgent=True))
    settled = economics.flight_economics(dict(flight, urgent_on_time=False), late_urgent, A.FLEET, ON, 1000)
    assert settled["revenue"] == round(expected * 0.5)


def test_existing_bookings_and_excluded_contracts(scenario):
    code = "B77F"
    m = generate(scenario)
    previous = {"mission": m, "aircraft": code}
    p = {"payload_lbs": m["payload_lbs"], "status": "Delivered", "block_min": 120}
    for rules in (ON, OFF):
        actual = economics.flight_economics(p, previous, A.FLEET, rules, 1000)
        estimate = economics.estimate(m, code, A.FLEET, rules, 1000, booking=previous)
        assert "freight_rate" not in actual
        assert actual["revenue"] == estimate["revenue"] == economics._legacy_contract(m, A.FLEET, rules, 1000)[0]
    assert economics.freight_rate(m, {"max_payload_lbs": 10_000}, ON, 1000) is None
    assert economics.freight_rate(m, A.FLEET[code], ON, 1000, wet_lease=True) is None
    for changes in ({"category": "Ferry"}, {"training": True}, {"contract": True}):
        assert economics.freight_rate(dict(m, **changes), A.FLEET[code], ON, 1000) is None
    crew = dict(previous, mission=dict(m, contract=True, operator={"name": "Partner"}))
    assert economics.flight_economics(p, crew, A.FLEET, ON, 1000)["revenue"] == economics.crew_fee(code, A.FLEET[code], 120)


def test_draft_quote_matches_booked_manifest_and_pirep():
    from analysis import runways
    from flightgen import fly
    from tracker import FlightRecorder

    route = A.ROUTES["PAC2020"]
    client = A.app.test_client()
    client.post("/api/auth/setup", json={"password": "Freight-Test-1"})
    settings = client.post("/api/settings", json={**ON, "enforce_pilot_location": False, "enforce_airframes": False,
                                                  "require_release_signature": False, "cargo_orders_enabled": False})
    assert settings.status_code == 200
    plan = {"mission_id": route["id"], "aircraft": "B752F"}
    sheet = client.post("/api/plan/loadsheet", json=plan).get_json()
    plan.update(manifest_seed=sheet["seed"], offload_units=[sheet["positions"][0]["key"]])
    response = client.post("/api/economics/estimate", json=plan)
    assert response.status_code == 200, response.get_json()
    draft = response.get_json()
    response = client.post("/api/booking", json=dict(plan, zone_ack=True))
    assert response.status_code == 200, response.get_json()
    booking = response.get_json()
    assert booking["freight_rate"] == draft["freight_rate"]
    assert draft["payload_lbs"] == booking["dispatch"]["totals"]["weight_lbs"]
    locked = client.post("/api/economics/estimate", json=plan).get_json()
    assert draft["revenue"] == locked["revenue"]

    origin, destination = route["origin"]["icao"], route["destination"]["icao"]
    rw = runways(A.DATA)
    client.post("/api/acars/app/start", json={"source": "MSFS", "requested_at": booking["requested_at"]})
    rec = FlightRecorder(booking)
    for sample in fly(origin, rw[origin][0][0], destination, rw[destination][0][0], td_fpm=-150):
        rec.update(sample)
    client.post("/api/acars/app/complete", json={"record": rec.export(), "requested_at": booking["requested_at"], "source": "MSFS"})
    result = client.post("/api/pirep", json={"remarks": "volume tariff"})
    assert result.status_code == 200, result.get_json()
    with A.db() as con:
        row = con.execute("SELECT payload_lbs, revenue FROM pireps WHERE mission_id=? ORDER BY id DESC", (route["id"],)).fetchone()
    assert row["payload_lbs"] == draft["payload_lbs"]
    assert row["revenue"] == draft["revenue"]
