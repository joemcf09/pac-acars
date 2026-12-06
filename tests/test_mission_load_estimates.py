"""Display-only cargo estimates use the offer and the same packing and hold data as PAC planning."""
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import app as A
import va
import volume


def test_estimate_uses_published_payload_and_density_without_changing_offer():
    offer = {"payload_lbs": 40000, "cargo": "Bottled drinking water", "category": "Express"}
    legacy = volume.with_mission_load_estimate(offer, {})
    packaged = volume.with_mission_load_estimate(offer, {"volumetric_loading": True})
    assert legacy["estimated_cargo_m3"] == pytest.approx(40000 / volume.LB_PER_KG / volume.mission_density(offer))
    assert packaged["estimated_cargo_m3"] == pytest.approx(40000 / volume.LB_PER_KG / volume.density_plan(offer)["kg_m3"])
    assert packaged["estimated_cargo_m3"] < legacy["estimated_cargo_m3"]
    frozen = dict(offer, cargo_density={"kg_m3": 210.5})
    assert volume.with_mission_load_estimate(frozen, {"volumetric_loading": True})["estimated_cargo_m3"] == pytest.approx(
        40000 / volume.LB_PER_KG / 210.5)
    assert "estimated_cargo_m3" not in offer and "estimated_cargo_m3" not in frozen
    assert "estimated_cargo_m3" not in volume.with_mission_load_estimate(dict(offer, ferry=True), {})


def test_board_bootstrap_pairs_estimate_with_fleet_capacities(monkeypatch):
    offer = dict(A.ROUTES["PAC2020"], id="PAC9001", aircraft=["B752F", "B77F"], cargo_density={"kg_m3": 140})
    monkeypatch.setattr(va, "mission_board", lambda: [offer])
    missing = dict(A.FLEET["B77F"])
    missing.pop("cargo_volume_ft3")
    monkeypatch.setitem(A.FLEET, "B77F", missing)
    client = A.app.test_client()
    assert client.post("/api/auth/setup", json={"password": "Mission-Estimate-Test-8"}).status_code == 200
    data = client.get("/api/bootstrap").get_json()
    first = data["missions"][0]
    assert first["payload_lbs"] == offer["payload_lbs"]
    assert first["estimated_cargo_m3"] == pytest.approx(offer["payload_lbs"] / volume.LB_PER_KG / 140)
    assert data["fleet"]["B752F"]["usable_cargo_m3"] == volume.effective_capacity_m3(A.FLEET["B752F"])
    assert data["fleet"]["B77F"]["usable_cargo_m3"] is None
    assert data["fleet"]["B77F"]["max_payload_lbs"] == missing["max_payload_lbs"]
    assert next(m for m in data["routes"] if m["id"] == "PAC2020")["estimated_cargo_m3"] > 0
    assert "estimated_cargo_m3" not in offer and "usable_cargo_m3" not in missing
