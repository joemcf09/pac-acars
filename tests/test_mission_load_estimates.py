"""Display-only cargo estimates use the offer and the same packing and hold data as PAC planning."""
from io import BytesIO
from pathlib import Path
import sys

import pytest
from PIL import Image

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


@pytest.fixture(scope="module")
def client():
    client = A.app.test_client()
    assert client.post("/api/auth/setup", json={"password": "Mission-Estimate-Test-8"}).status_code == 200
    return client


def test_board_bootstrap_pairs_estimate_with_fleet_capacities(client, monkeypatch):
    offer = dict(A.ROUTES["PAC2020"], id="PAC9001", aircraft=["B752F", "B77F"], cargo_density={"kg_m3": 140})
    monkeypatch.setattr(va, "mission_board", lambda: [offer])
    monkeypatch.setattr(va, "jobs_today", lambda: [offer, dict(offer, id="FERRY", ferry=True, payload_lbs=0)])
    missing = dict(A.FLEET["B77F"])
    missing.pop("cargo_volume_ft3")
    monkeypatch.setitem(A.FLEET, "B77F", missing)
    data = client.get("/api/bootstrap").get_json()
    first = data["missions"][0]
    assert first["payload_lbs"] == offer["payload_lbs"]
    assert first["estimated_cargo_m3"] == pytest.approx(offer["payload_lbs"] / volume.LB_PER_KG / 140)
    job, ferry = client.get("/api/jobs").get_json()
    assert job["estimated_cargo_m3"] == first["estimated_cargo_m3"]
    assert "estimated_cargo_m3" not in ferry
    assert data["fleet"]["B752F"]["usable_cargo_m3"] == volume.effective_capacity_m3(A.FLEET["B752F"])
    assert data["fleet"]["B77F"]["usable_cargo_m3"] is None
    assert data["fleet"]["B77F"]["max_payload_lbs"] == missing["max_payload_lbs"]
    assert next(m for m in data["routes"] if m["id"] == "PAC2020")["estimated_cargo_m3"] > 0
    assert "estimated_cargo_m3" not in offer and "usable_cargo_m3" not in missing

    guest = A.app.test_client().get("/api/bootstrap").get_json()
    assert guest["guest"]
    for fleet in (guest["fleet"], client.get("/api/fleet").get_json()["fleet"]):
        assert fleet == data["fleet"]


@pytest.mark.parametrize("invalid", [0, -1, "unknown", "inf"])
def test_invalid_volume_is_unavailable(client, monkeypatch, invalid):
    monkeypatch.setitem(A.FLEET["B752F"], "cargo_volume_ft3", invalid)
    ac = client.get("/api/fleet").get_json()["fleet"]["B752F"]
    assert ac["usable_cargo_m3"] is None
    assert ac["max_payload_lbs"] == A.FLEET["B752F"]["max_payload_lbs"]


def test_fleet_updates_return_current_capacity_without_persisting_it(client, monkeypatch, tmp_path):
    monkeypatch.setattr(A, "FLEET_CUSTOM_PATH", tmp_path / "fleet_custom.json")
    monkeypatch.setattr(A, "FLEET_PHOTO_DIR", tmp_path / "photos")
    code = "B752F"
    monkeypatch.setitem(A.FLEET, code, dict(A.FLEET[code]))
    url = "/api/fleet/" + code
    expected = volume.effective_capacity_m3(A.FLEET[code])
    edited = client.post(url, json={"description": "Test freighter"}).get_json()
    assert edited["description"] == "Test freighter"
    assert edited["usable_cargo_m3"] == expected
    photo = BytesIO()
    Image.new("RGB", (2, 2)).save(photo, "PNG")
    photo.seek(0)
    uploaded = client.post(url + "/photo", data={"photo": (photo, "test.png")}).get_json()
    assert uploaded["photo"].startswith(url + "/photo?")
    assert uploaded["usable_cargo_m3"] == expected
    reset = client.delete(url + "/photo").get_json()
    assert reset["photo"] != uploaded["photo"]
    assert reset["usable_cargo_m3"] == expected

    changed = client.post("/api/staff/fleet-types", json={"code": code, "cargo_volume_ft3": 10000}).get_json()["type"]
    assert changed["usable_cargo_m3"] == volume.effective_capacity_m3(changed) != expected
    types = client.get("/api/staff/fleet-types").get_json()["types"]
    assert next(t for t in types if t["code"] == code)["usable_cargo_m3"] == changed["usable_cargo_m3"]
    assert "usable_cargo_m3" not in A.FLEET[code]
    assert "usable_cargo_m3" not in A.FLEET_CUSTOM_PATH.read_text(encoding="utf-8")
