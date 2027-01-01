"""Prospective classification, independent restrictions and retained inventory."""
from contextlib import closing
from copy import deepcopy
from unittest.mock import patch

import pytest
from werkzeug.datastructures import MultiDict

import cargo_integrity_api
import dispatch
import otto
import shipments
import uld_load
from tools.rjaa_uld_comparison import consignment, store_fixture
from tools.uld_packing_comparison import manifest


def classify(item, **mission):
    data = item["data"]
    shipments.classify_warehouse_order(data, data["unit_details"], mission, authored=False)
    item["handling"] = list(data["shc"])


@pytest.mark.parametrize(("weight", "pieces", "expected"), [
    (330.69, 1, ["GEN"]), (330.70, 1, ["HEA"]), (4000, 20, ["GEN"]), (4000, 10, ["HEA"]),
])
def test_machinery_uses_modeled_piece_weight(weight, pieces, expected):
    item = consignment(1, "Industrial machinery", weight, 3, shc=("HEA",), pieces=pieces)
    frozen = deepcopy(item["data"]["awb_doc"])
    classify(item)
    assert item["data"]["shc"] == expected
    assert item["data"]["awb_doc"] == frozen
    assert item["data"]["unit_details"][0]["weight_lbs"] == weight


def test_refrigerant_template_only_changes_prospective_records():
    original = consignment(1, "Pharmaceuticals, +2/+8 °C active containers", 560, 2,
                           shc=("COL", "PIL"), dg="ice", pieces=5)
    original["data"]["story"] = "Sender is shipping pharmaceuticals, +2/+8 °C active containers from Milan."
    corrected = deepcopy(original)
    classify(corrected, cargo="Pharmaceuticals")
    assert corrected["data"]["contents"] == "Pharmaceuticals"
    assert corrected["data"]["story"] == "Sender is shipping pharmaceuticals from Milan."
    assert corrected["data"]["temperature_review"]
    assert corrected["data"]["shc"] == ["COL", "DGR", "PIL"]
    assert corrected["data"]["unit_details"][0]["dg_entry"] is None
    assert set(uld_load.consolidation_status(corrected)["reason_codes"]) == {
        "unverified_handling", "temperature", "temperature_review"
    }
    assert original["data"]["unit_details"][0]["dg_entry"]["un"] == "UN1845"
    frozen = deepcopy(original)
    for description in ("Pharmaceuticals with dry ice", "Pharmaceuticals with dry-ice", "Pharmaceuticals with UN 1845"):
        classify(original, cargo=description)
        assert original == frozen


def test_dedicated_equipment_and_independent_reasons_remain_protected():
    item = consignment(1, "Verified heavy secured cargo", 650, 2, shc=("VAL", "HEA", "BIG"), dg="ice",
                       packaging="sealed", verified=[[120, 90, 95]])
    item["booking_key"] = "INTERLINE:fixture"
    item["data"]["unit_details"][0]["indivisible"] = True
    item["claimed_by_me"] = True
    result = uld_load.consolidation_status(item)
    assert not result["eligible"]
    assert set(result["reason_codes"]) == {
        "sealed", "external_custody", "dangerous_goods", "security", "heavy_piece",
        "oversized", "dimensions", "indivisible", "pilot_hold"
    }
    assert uld_load.restriction(item, item["data"]["unit_details"][0]) == "sealed"


def test_packaged_food_requires_evidence_and_a_matching_unload():
    foods = [consignment(index, "Specialty packaged foods", 500, 1, shc=("EAT",)) for index in range(3)]
    for item in foods:
        classify(item, commodity_profile="specialty_food")
    first, second, different_unload = foods
    different_unload["routing"] = {"unload_station": "KCVG"}
    ordinary = consignment(4, "Ordinary freight", 500, 1)
    historical = consignment(5, "Specialty packaged foods", 500, 1, shc=("EAT",))
    sheet = manifest([*foods, ordinary, historical], code="B77F")
    awbs_per_unit = [{allocation["awb"] for allocation in unit["allocations"]} for unit in sheet["positions"]]
    assert {first["awb"], second["awb"]} in awbs_per_unit
    assert all({item["awb"]} in awbs_per_unit for item in (different_unload, ordinary, historical))
    assert not uld_load.consolidation_status(historical)["eligible"]


def test_historical_classification_review_is_read_only():
    import app

    old = consignment(1, "Luxury goods", 550, 3, shc=("VAL",))
    new = consignment(2, "Luxury goods", 550, 3, shc=("VAL",))
    classify(new)
    assert new["data"]["shc"] == ["GEN"]
    with closing(app.db()) as con, con:
        store_fixture(con, [old, new])
        con.execute("PRAGMA query_only=ON")
        rows = cargo_integrity_api.classification_review(con, "RJAA")
        assert len(rows) == 1
        assert rows[0]["awbs"] == 1 and rows[0]["pounds"] == 550
        assert rows[0]["codes"] == ("VAL",)
        assert rows[0]["reason_codes"] == ("security",)
        assert con.execute("SELECT handling FROM cargo_shipments WHERE id=?", (old["id"],)).fetchone()[0] == '["VAL"]'


def test_overweight_trial_skips_rebalancing_but_keeps_manual_release_validation():
    import app

    cargo = [consignment(i, "Ordinary freight", 5000, 3, pieces=20) for i in range(2)]
    mission = dict(id="ULD01B4", title="Synthetic gross-payload boundary", origin=app.airport_obj("RJAA"),
                   destination=app.airport_obj("PANC"), category="Scheduled", payload_lbs=0,
                   unified_persistent_cargo=True)
    booking = dict(mission=mission, aircraft="B77F", flight_number=mission["id"], requested_at=1798800000,
                   manifest_seed="ULD01B4 gross payload")
    with patch.object(dispatch, "_rebalance", wraps=dispatch._rebalance) as balance:
        with pytest.raises(ValueError, match="ULD equipment exceed the planned payload limit"):
            app.build_dispatch_with_transfers(deepcopy(booking), cargo, room_lbs=10000, packing_state={},
                                             captain={"id":"FIXTURE", "name":"Synthetic"})
        balance.assert_not_called()
        with pytest.raises(ValueError, match="ULD equipment exceed the planned payload limit"):
            app.build_dispatch_with_transfers(deepcopy(booking), cargo, room_lbs=10000,
                                             captain={"id":"FIXTURE", "name":"Synthetic"})
        balance.assert_called_once()


@pytest.mark.parametrize("network", ("legacy", "soc"))
def test_opportunity_sort_is_global_and_keeps_unavailable_after_zero(monkeypatch, network):
    rows = [dict(id=f"{network}-{i}", flight=f"PAC{9100+i}", dep="PHNL", arr="KLAX", mission={},
                 out=1798800000 + i, types=["B752F"]) for i in range(31)]
    weights = [0, None, *[1000 * ((index * 11) % 13 + 1) for index in range(29)]]
    freight = dict(zip((row["id"] for row in rows), weights, strict=True))
    monkeypatch.setattr(otto, "schedule_candidates", lambda *args, **kwargs: deepcopy(rows))

    def availability(con, context, candidates, *args, **kwargs):
        for row in candidates:
            row.update(freight_lbs=freight[row["id"]], aircraft_count=1, eligible_types=["B752F"])

    monkeypatch.setattr(otto, "add_availability", availability)
    context = {"schedule_fleet":lambda: {}, "AIRPORTS":{}}

    def search(**params):
        return otto.schedules_for(None, context, network, MultiDict({"dep":"PHNL", "size":10, **params}), 0)

    result = search(opportunities="1")
    ordered = result["opportunities"]
    assert result["total"] == 31 and result["max_freight_lbs"] == 13000
    assert [row["freight_lbs"] for row in ordered[-2:]] == [0, None]
    assert [(row["freight_lbs"], row["flight"]) for row in ordered[:-2]] == sorted(
        [(weight, row["flight"]) for weight, row in zip(weights, rows, strict=True) if weight],
        key=lambda value: (-value[0], value[1]))
    page_two = search(page=2)["schedules"]
    assert [row["id"] for row in page_two] == [row["id"] for row in ordered[10:20]]
    chosen = search(page=2, sort="flight", dir="asc")["schedules"]
    assert [row["id"] for row in chosen] == [row["id"] for row in rows[10:20]]
