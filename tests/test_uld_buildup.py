"""Regression coverage for offline equipment profiles and whole-AWB buildup."""
from copy import deepcopy
from decimal import Decimal

import pytest

import cargo_manifest
import dispatch
import load_planner
import shipments
from tools.uld_packing_comparison import FLEET, analyze, awb_item, manifest
import uld_load


def test_reference_covers_supported_aircraft_and_preserves_simulator_caps():
    assert set(uld_load.REFERENCE["aircraft"]) == set(FLEET)
    for code, aircraft in uld_load.REFERENCE["aircraft"].items():
        assert all(key in uld_load.REFERENCE["sources"] for key in aircraft["sources"])
        for name, layout in uld_load.profile(code).items():
            assert layout["usable_m3"] > 0 and layout["height_in"] > 0
            for equipment in layout["equipment"]:
                gross, tare, cube = uld_load.group_limits(layout, equipment)
                assert 0 <= tare < gross <= layout["gross_limit_lbs"], (code, name, equipment)
                assert 0 < cube <= layout["usable_m3"] + .001
    b738 = uld_load.profile("B738F")
    assert len(b738) == 13 and b738["M12"]["equipment"] == ("COMPACT",)
    assert b738["FWD BULK"]["gross_limit_lbs"] == 4156
    assert b738["AFT BULK"]["gross_limit_lbs"] == 5189
    assert dispatch.main_deck_budget("B738F") == 34960
    b748 = uld_load.profile("B748F")
    assert len(b748) == 48
    assert b748["M01"]["usable_m3"] < b748["M34"]["usable_m3"]
    assert b748["L13"]["equipment"] == ("AKC",)


def test_frozen_weight_cube_pieces_and_chargeable_weight():
    result = analyze(1)["results"]
    assert {r["mode"]: r["position_count"] for r in result} == {
        "baseline": 36, "calibrated": 36, "intra": 10, "consolidated": 7, "combined": 12,
    }
    assert {r["net_lbs"] for r in result} == {83_220}
    assert {r["pieces"] for r in result} == {144}
    assert len({r["cargo_m3"] for r in result}) == 1
    assert result[-1]["loaded_lbs"] == result[-1]["net_lbs"] + result[-1]["tare_lbs"]


def test_multi_awb_retained_in_exact_uld_and_continues_from_frozen_evidence():
    first = awb_item(1, [2000, 1200], 3.814437, destination="KCVG")
    second = awb_item(2, [870.125], 2.173529, destination="KORD")
    source = deepcopy([first, second])
    d = manifest([first, second], destination="PANC", rotation={"stop": "technical", "id": "X"})
    assert [first, second] == source
    assert len(d["positions"]) == 1
    u = d["positions"][0]
    assert u["loaded_weight_lbs"] == 4070.125 + u["tare_lbs"]
    assert u["volume_m3"] == 5.987966
    assert [a["awb"] for a in u["allocations"]] == [first["awb"], second["awb"]]
    for item in (first, second):
        item.update(uld_load.retained_units(d, item["awb"]))
    e = manifest([first, second], destination="KCVG", rotation={"stop": "commercial", "id": "X", "technical_origin": True})
    assert e["positions"] == d["positions"]
    assert e["totals"] == d["totals"]
    first_timeline, continued_timeline = shipments.timeline(d, None), shipments.timeline(e, None)
    assert "THROUGH CARGO RETAINED ABOARD" in {event["what"] for event in first_timeline["arr"]}
    assert "OFFLOAD STARTS" not in {event["what"] for event in first_timeline["arr"]}
    assert "THROUGH CARGO CUSTODY CHECK" in {event["what"] for event in continued_timeline["dep"]}
    assert "BUILD-UP COMPLETE" not in {event["what"] for event in continued_timeline["dep"]}
    assert "OFFLOAD STARTS" in {event["what"] for event in continued_timeline["arr"]}
    for item, shipment in zip([first, second], e["shipments"], strict=True):
        assert cargo_manifest.problem(dict(item, data=shipment)) is None
        assert shipment["awb_doc"]["chg_kg"] == item["data"]["awb_doc"]["chg_kg"]
    broken = deepcopy(second)
    broken.pop("uld_buildup")
    with pytest.raises(ValueError, match="incomplete ULD custody"):
        manifest([first, broken], rotation={"stop": "commercial", "technical_origin": True})


def test_genuine_position_volume_limit_and_indivisible_weight():
    bulky = awb_item(3, [3000], 28)
    assert len(manifest([bulky], mode="baseline")["positions"]) == 1
    assert len(manifest([bulky])["positions"]) > 1
    bulky["data"]["unit_details"][0]["indivisible"] = True
    with pytest.raises(dispatch.PackingError, match="position envelopes"):
        manifest([bulky])
    heavy = awb_item(4, [13_000], 6)
    heavy["data"]["unit_details"][0]["indivisible"] = True
    with pytest.raises(dispatch.PackingError, match="position envelopes"):
        manifest([heavy])
    assert uld_load.group_limits(uld_load.profile("MD11F")["M03"], "PMC")[0] == 13_000


def test_partner_claimed_and_dedicated_shipment_separation():
    items = [awb_item(i, [600], 1) for i in range(6)]
    items[2]["data"]["interline"] = {"shipment": "partner-reference"}
    items[3]["claimed_by_me"] = True
    items[4]["data"]["unit_details"][0]["shc"] = ["PIL"]
    items[5]["data"]["packaging_state"] = "sealed"
    sealed_id = items[5]["data"]["unit_details"][0]["unit"]
    d = manifest(items)
    assert len(d["positions"]) == 5
    assert len(d["positions"][0]["allocations"]) == 2
    assert any(p["unit"] == sealed_id and p["protected_equipment"] for p in d["positions"])
    for p in d["positions"]:
        assert p["loaded_weight_lbs"] == cargo_manifest.total((p["tare_lbs"], p["weight_lbs"]))
        assert p["loaded_weight_lbs"] <= p["gross_limit_lbs"]


def test_precision_and_repositioning_validate_original_contour():
    assert sum(uld_load.shares(1.1234567, [Decimal(2), Decimal(3), Decimal(9)])) == Decimal("1.1234567")
    item = awb_item(7, [4050], 15.9)
    d = manifest([item])
    assert d["positions"][0]["pos"] == "M03"
    with pytest.raises(ValueError, match="frozen ULD contour"):
        load_planner.rearrange(dict(aircraft="MD11F", dispatch=d), {"M03": "M01"})
    updated = load_planner.rearrange(dict(aircraft="MD11F", dispatch=d), {"M03": "M04"})
    assert updated["shipments"][0]["units"] == ["M04"]
    assert updated["shipments"][0]["unit_details"][0]["pos"] == "M04"
    assert d["positions"][0]["pos"] == "M03"


def test_alternate_layouts_replace_positions_and_compartment_remark_uses_awb_evidence():
    active = uld_load.profile("MD11F")
    alternate = uld_load.profile("MD11F", "lower_ld3")
    assert len(active) == 36 and len(alternate) == 58
    assert alternate["L19"]["compartment"] == "centre_hold"
    assert active["L1"]["equipment"][0] == "PMC"
    assert alternate["L1"]["equipment"] == ("AKE",)
    items = [awb_item(1, [1300], 2, shc=("RLI",)), awb_item(2, [800], 1, shc=("AVI",))]
    items[0]["data"]["unit_details"][0].update(dg="RLI", dg_entry={"un": "UN3481"})
    d = manifest(items)
    brief = uld_load.loading_brief(d)
    main = brief["compartments"][0]
    assert main["weight"] == d["totals"]["loaded_payload_lbs"]
    assert main["cargo_volume"] == 3
    assert main["occupied"] == 2
    assert {note["code"] for note in brief["remarks"]} == {"notoc", "live_animals", "avi_dg"}
    assert len(d["dg"]) == 1
    assert d["dg"][0]["un"] == "UN3481"


def test_full_deck_can_still_share_and_bounds_only_impossible_awbs():
    item = awb_item(12, [600, 600], 3)
    key = uld_load.shared_key(item, item["data"]["unit_details"][0], across_awbs=True)
    packing = {"positions": 0, "across_awbs": True,
               "open_uld_space": {key: [(Decimal("900"), Decimal("2"))]}}
    assert uld_load.open_space_allows(item, packing)
    item["data"]["awb_doc"]["vol_m3"] = 5
    assert not uld_load.open_space_allows(item, packing)
    assert uld_load.open_space_allows(item, {"positions": 1, "open_uld_space": None})
    item["data"]["awb_doc"]["vol_m3"] = 3
    item["data"]["unit_details"][0]["verified_piece_dimensions_cm"] = [[300, 220, 230]]
    assert not uld_load.open_space_allows(item, packing)


def test_exhausted_deck_can_accept_pieces_across_competing_layouts():
    item = awb_item(14, [1200], 4)
    key = uld_load.shared_key(item, item["data"]["unit_details"][0], across_awbs=True)
    packing = dict(positions=0, across_awbs=True, can_repack=True, space_alternatives=[
        {key: [(Decimal(600), Decimal(1)), (Decimal(600), Decimal(1))]},
        {key: [(Decimal(700), Decimal(2)), (Decimal(600), Decimal(2))]},
    ])
    assert uld_load.open_space_allows(item, packing)
    packing["space_alternatives"].pop()
    assert not uld_load.open_space_allows(item, packing)


@pytest.mark.parametrize("code", sorted(FLEET))
def test_packing_uses_each_supported_aircraft_layout(code):
    items = [awb_item(8, [650], 1.75), awb_item(9, [675], 1.25)]
    d = manifest(items, code=code)
    assert d["uld_catalogue_version"] == uld_load.VERSION
    assert d["totals"]["weight_lbs"] == 1325
    assert d["totals"]["pieces"] == 8
    assert len(d["positions"]) == 1
    unit = d["positions"][0]
    assert unit["loaded_weight_lbs"] <= unit["gross_limit_lbs"]
    assert unit["volume_m3"] <= unit["volume_limit_m3"]
    assert unit["uld"] in d["uld_position_limits"][unit["pos"]]["equipment"]
    assert d["weights"]["payload_lbs"] == 1325 + unit["tare_lbs"]
    assert sum(hold["weight"] for hold in uld_load.loading_brief(d)["compartments"]) == d["weights"]["payload_lbs"]


def test_verified_oversized_piece_is_never_split_into_multiple_positions():
    item = awb_item(11, [500], 1.2)
    item["data"]["unit_details"][0].update(indivisible=True, verified_piece_dimensions_cm=[[325, 100, 80]])
    with pytest.raises(dispatch.PackingError, match="position envelopes"):
        manifest([item], code="B748F")


def test_destination_preference_does_not_open_an_extra_position():
    items = [awb_item(i, [600], cubic, destination=destination)
             for i, (cubic, destination) in enumerate(((9.36, "PANC"), (7.92, "KCVG"), (2.88, "KCVG"), (5.76, "PANC")))]
    token = uld_load.destination_preference.set(False)
    try:
        first_fit = manifest(items, code="B763F")
    finally:
        uld_load.destination_preference.reset(token)
    candidate = manifest(items, code="B763F")
    assert len(candidate["positions"]) == 2
    assert candidate["positions"] == first_fit["positions"]
