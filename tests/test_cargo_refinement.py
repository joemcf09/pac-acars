"""Pack-specific density snapshots and commercial reservation quotes."""
import random
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import app as A
import dispatch
import economics
import shipments
import va
import volume

ON = {"volumetric_loading": True}
CODE = "B77F"


def test_pack_resolution_uses_measurements_and_existing_classes():
    water = "Bottled drinking water"
    case = shipments.packaged_goods(water, "Bottled drinking water in cases")
    pallet = shipments.packaged_goods(water, "Palletized bottled drinking water")
    assert 565 <= case["kg_m3"] <= 587 and "CASES" in case["packaging"]
    assert 477 <= pallet["kg_m3"] <= 482 and "PALLETS" in pallet["packaging"]
    assert shipments._goods(water) is shipments.GENERAL_GOODS
    assert 150 <= shipments.packaged_goods("Fresh-cut flowers", "Fresh cut roses")["kg_m3"] <= 167
    assert shipments.packaged_goods("Human plasma and blood products, frozen", "")["kg_m3"] == 300
    assert shipments.packaged_goods("Semiconductor production equipment", "")["hs"] == "8486.20"
    assert shipments.packaged_goods("Servers and storage arrays", "GPUs and server racks")["kg_m3"] == 350
    assert shipments.packaged_goods("Valuable cargo, escorted", "Banknotes from the printer")["hs"] == "4907.00"
    assert shipments.packaged_goods("Unspecified science equipment", "", random.Random(2))["kg_m3"] == 167


def test_independent_pack_draw_is_frozen_through_dispatch(monkeypatch):
    monkeypatch.setitem(va.C, "settings", lambda: ON)
    scenario = {"key": "pack_test", "category": "Express", "priority": "Standard", "types": [CODE],
                "cargo": ["Cross-border e-commerce parcels"], "load": (0.65, 0.65),
                "titles": ["Test freight"], "briefs": ["Load {cargo}."]}

    def generate(seed):
        return va._scenario_mission(random.Random(seed), scenario, None, "KCVG", set(), "KCVG", "KMIA")

    first = generate(25)
    assert first == generate(25)
    missions = [generate(seed) for seed in range(30)]
    assert {m["volume_plan"]["target_volume_factor"] for m in missions} == {0.65}
    assert len({m["volume_plan"]["density_kg_m3"] for m in missions}) > 10
    assert len({m["payload_lbs"] for m in missions}) > 10
    frozen = first["cargo_density"]
    assert volume.mission_density(first) == frozen["kg_m3"] == first["volume_plan"]["density_kg_m3"]

    booking = {"mission": dict(first, id="PAC9700"), "aircraft": CODE, "flight_number": "PAC9700",
               "manifest_seed": "pack-test", "requested_at": 1795000000}
    manifest = dispatch.generate(booking, A.FLEET, {"name": "Test"})
    expected = volume.consignment(manifest)
    assert expected[1] == pytest.approx(first["volume_plan"]["volume_m3"])
    # Resolution after sale cannot redraw density or apply a second packing allowance.
    monkeypatch.setattr(shipments, "packaged_goods", lambda *_: pytest.fail("dispatch redrew a booked density"))
    shipments.enrich(manifest)
    assert volume.consignment(manifest) == pytest.approx(expected, abs=0.005)
    for shipment in manifest["shipments"]:
        item = frozen["items"][shipment["contents"]]
        assert shipment["awb_doc"]["density_kg_m3"] == item["kg_m3"]
        assert shipment["awb_doc"]["vol_m3"] == pytest.approx(shipment["weight_lbs"] / volume.LB_PER_KG / item["kg_m3"], abs=0.001)
    assert "cargo_density" not in volume.prepare_mission(first, A.FLEET[CODE], {})
    assert "cargo_density" not in volume.prepare_mission(first, A.FLEET[CODE], ON, wet_lease=True)


def test_dedicated_terms_are_explicit_locked_and_apply_existing_credits():
    m = dict(A.ROUTES["PAC2020"], aircraft=[CODE], payload_lbs=4500, charter={"dedicated_aircraft": True})
    terms = economics.freight_terms(m, CODE, A.FLEET, ON, 1400)
    floor = terms["reservation_floor_usd"]
    # The operating calibration must not reprice a dedicated aircraft reservation.
    ac = A._BASE_FLEET[CODE]
    block = round(economics.planned_block(ac, 1400))
    aircraft_cost = sum(economics.cost_lines(CODE, ac, 1400, block, economics.planned_fuel(ac, block),
                                            0, economics.DEFAULT_FUEL_PRICE).values())
    assert floor == round(0.95 * aircraft_cost)
    assert economics.freight_terms(m, CODE, A.FLEET, dict(ON, charter_reservation_factor=0.5), 1400)["reservation_floor_usd"] == round(0.5 * aircraft_cost)
    assert economics.freight_terms(dict(m, charter={}, fixed_consignment=True), CODE, A.FLEET, ON, 1400)["reservation_basis"] == "specialist"
    assert "reservation_floor_usd" not in economics.freight_terms(dict(m, charter={}), CODE, A.FLEET, ON, 1400)
    assert not economics.freight_terms(m, CODE, A.FLEET, ON, 1400, wet_lease=True)
    assert not economics.freight_terms(m, CODE, A.FLEET, {}, 1400)
    assert not economics.freight_terms(dict(m, category="Ferry"), CODE, A.FLEET, ON, 1400)
    assert not economics.freight_terms(dict(m, contract=True), CODE, A.FLEET, ON, 1400)

    booking = {"mission": m, "aircraft": CODE, **terms}
    flight = {"payload_lbs": 4500, "block_min": 140, "fuel_used_lbs": 11000, "status": "Delivered"}
    assert economics.flight_economics(flight, booking, A.FLEET, {}, 1400)["revenue"] == floor
    assert economics.flight_economics(dict(flight, status="Diverted"), booking, A.FLEET, ON, 1400)["revenue"] == round(0.6 * floor)
    assert economics.flight_economics(dict(flight, status="Failed"), booking, A.FLEET, ON, 1400)["revenue"] == 0
    assert economics.flight_economics(flight, dict(booking, dispatch={"shipments": [
        {"weight_lbs": 4500, "transfer": True, "recovery_prepaid_lbs": 4500}
    ]}), A.FLEET, ON, 1400)["revenue"] == 0
    bulky = dict(booking, dispatch={"shipments": [{"weight_lbs": 4500, "awb_doc": {"vol_m3": 400}}]})
    assert economics.flight_economics(flight, bulky, A.FLEET, ON, 1400)["revenue"] == round(400 * 166.67 * terms["freight_rate"])


def test_charter_form_quote_and_saved_booking_share_reservation():
    client = A.app.test_client()
    client.post("/api/auth/setup", json={"password": "Dedicated-Test-8"})
    response = client.post("/api/settings", json={**ON, "enforce_pilot_location": False, "enforce_airframes": False})
    assert response.status_code == 200
    assert client.post("/api/settings", json={"charter_reservation_factor": -1}).status_code == 400
    spec = {"origin": "KCVG", "destination": "KMIA", "aircraft": "B738F", "flight_number": "PACX934",
            "payload_lbs": 4500, "cargo": "Mail bags", "dedicated_aircraft": True}
    charter = client.post("/api/charter/quote", json=spec).get_json()["mission"]["charter"]
    assert charter["dedicated_aircraft"] is True
    # This seed would put the charter's mail bags on an onward sector from KMIA.
    request = {"charter": charter, "manifest_seed": "PRE|PACX934|B738F|PAC0001|20815"}
    preview = client.post("/api/economics/estimate", json=request).get_json()
    assert preview["reservation_floor_usd"] == preview["revenue"]
    booked = client.post("/api/booking", json=dict(request, zone_ack=True))
    assert booked.status_code == 200, booked.get_json()
    locked = booked.get_json()
    assert locked["charter_reservation_factor"] == 0.95
    assert locked["reservation_floor_usd"] == preview["reservation_floor_usd"]
    assert {line["terms"]["destination"] for line in locked["cargo_commercial"]["lines"]} == {"KMIA"}
    assert client.post("/api/settings", json={"charter_reservation_factor": 0.25}).status_code == 200
    requote = client.post("/api/economics/estimate", json={"charter": charter}).get_json()
    assert requote["revenue"] == preview["revenue"]
    ordinary = client.post("/api/economics/estimate", json={"charter": dict(charter, dedicated_aircraft=False)}).get_json()
    assert "reservation_floor_usd" not in ordinary
    ferry = client.post("/api/charter/quote", json=dict(spec, cargo="Ferry flight (no cargo)")).get_json()["mission"]
    assert "dedicated_aircraft" not in ferry["charter"]
