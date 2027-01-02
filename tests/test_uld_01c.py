"""Matched compatibility, packing and retained warehouse evidence cases."""
from contextlib import closing
from copy import deepcopy

import pytest

import cargo_integrity_api
import dispatch
import shipments
import uld_compatibility as policy
import uld_load
from tools.rjaa_uld_comparison import consignment, store_fixture
from tools.uld_packing_comparison import FLEET


def freight(index, codes=("CRT",), *, weight=2690, cube=6.24, pieces=20, **fields):
    item = consignment(index, "Controlled freight", weight, cube, shc=codes, pieces=pieces, origin="RCTP", **fields)
    item["current_station"] = "RCTP"
    instructions = [shipments.HANDLING[c] for c in codes if c in shipments.HANDLING]
    item["handling"] = instructions
    item["data"]["handling"] = instructions
    return item


def record(item, **kwargs):
    definition = dict(version=policy.VERSION, source="pac_reviewed_evidence")
    item["data"][policy.EVIDENCE] = definition | kwargs
    return item


def thermal(item, name="room", bands=(15, 25), **kwargs):
    return record(item, **(dict(temperature_profile=name, required_c=bands, packaging=policy.TEMPERATURE[name][1],
                               active=False, refrigerant="none") | kwargs))


def build(items, code="B744F", *, allocation=None, room=None):
    mission = dict(id="PAC7002", title="Controlled fixture", origin={"icao": "RCTP"},
                   destination={"icao": "PANC"}, payload_lbs=0, target_block_min=485, unified_persistent_cargo=True)
    booking = dict(mission=mission, aircraft=code, flight_number=mission["id"], manifest_seed="ULD01C",
                   requested_at=1798512000, cargo_room_lbs=room or FLEET[code]["max_payload_lbs"])
    sheet = dispatch.generate(booking, FLEET, {"id": "FIXTURE", "name": "ULD-01C"})
    dispatch.attach_transfers(sheet, items, booking, allocation=allocation)
    return sheet


def positions(sheet):
    return [set(line["awb"] for line in unit["allocations"]) for unit in sheet["positions"]]


def test_rctp_semiconductor_instructions_are_not_unknown_codes():
    protected = freight(1)
    protected["data"]["electronics_classification"] = dict(variant="semiconductors", battery="none")
    assert uld_load.shipment_codes(protected) == {"CRT"}
    assert uld_load.consolidation_status(protected)["reason_codes"] == ["temperature"]
    ready = thermal(deepcopy(protected))
    compatible = thermal(freight(2), bands=(17, 24))
    ordinary = freight(3, ("GEN",))
    built = build([ready, compatible, ordinary])
    assert positions(built) == [{ready["awb"], compatible["awb"]}, {ordinary["awb"]}]
    unit = built["positions"][0]
    assert unit["loaded_weight_lbs"] == 5380 + unit["tare_lbs"]
    assert "Controlled room temperature" in unit["compatibility_group"]
    assert uld_load.consolidation_status(ready)["eligible"]
    assert positions(build([protected, compatible, ordinary])) == [
        {protected["awb"]}, {compatible["awb"]}, {ordinary["awb"]}]


@pytest.mark.parametrize(("change", "reason"), [
    (lambda i: i["data"][policy.EVIDENCE].update(required_c=[21, 26]), "temperature"),
    (lambda i: i["data"][policy.EVIDENCE].update(active=True), "temperature"),
    (lambda i: i["data"][policy.EVIDENCE].update(refrigerant="dry_ice"), "temperature"),
    (lambda i: i["data"][policy.EVIDENCE].update(packaging="unverified"), "temperature"),
    (lambda i: i["data"]["unit_details"][0].update(shc=["DGR"]), "unverified_handling"),
    (lambda i: i["data"]["unit_details"][0].update(handling=[shipments.HANDLING["ICE"]]), "unverified_handling"),
    (lambda i: i["data"]["unit_details"][0].update(electronics_classification={"battery": "unknown"}), "unverified_handling"),
    (lambda i: i["data"]["unit_details"][0].update(electronics_classification={"battery": "none", "security": "controlled"}), "security"),
    (lambda i: i["data"].update(handling=[shipments.HANDLING["ICE"]]), "unverified_handling"),
    (lambda i: i["data"]["unit_details"][0].update(shc=["HUM"]), "controlled_handling"),
    (lambda i: i["data"]["unit_details"][0].update(shc=["RLI"]), "dangerous_goods"),
    (lambda i: i["data"]["unit_details"][0].update(indivisible=True), "indivisible"),
    (lambda i: i["data"]["unit_details"][0].update(packaging_state="sealed"), "sealed"),
    (lambda i: i.update(booking_key="INTERLINE:fixture"), "external_custody"),
    (lambda i: i.update(reserved_booking_key="FIXTURE"), "temperature"),
])
def test_independent_restrictions_survive_a_qualified_profile(change, reason):
    item = thermal(freight(1))
    change(item)
    classification = uld_load.consolidation_status(item)
    assert reason in classification["reason_codes"]
    assert not classification["eligible"]


def test_common_unload_and_food_separation():
    direct = thermal(freight(1))
    handoff = thermal(freight(2, destination="KORD"))
    handoff.update(onward_partner="PARTNER", routing=dict(unload_station="PANC", route_compatible=True))
    onward = thermal(freight(3))
    onward["routing"] = dict(unload_station="KJFK")
    chilled = thermal(freight(4, ("COL", "PIL")), "chilled", (2, 8))
    food = thermal(freight(5, ("COL", "PER", "EAT")), "chilled", (2, 8), food="closed_food_only")
    chilled2 = thermal(freight(6, ("COL",)), "chilled", (1, 8))
    assert positions(build([direct, handoff, onward, chilled, food, chilled2])) == [
        {direct["awb"], handoff["awb"]}, {onward["awb"]}, {chilled["awb"], chilled2["awb"]}, {food["awb"]}]


def test_security_equipment_and_physical_rows():
    secured = [record(freight(n, ("VAL",), weight=500, cube=.75), security="shared_monitored_container",
                      security_control="same_escort_and_seal_protocol")
               for n in (1, 2)]
    ordinary = freight(3, ("GEN",), weight=500, cube=.75)
    sheet = build([*secured, ordinary])
    assert positions(sheet) == [{item["awb"] for item in secured}, {ordinary["awb"]}]
    assert sheet["positions"][0]["uld"] in policy.ENCLOSED
    dimensioned = [record(freight(n, ("HEA", "FRA"), weight=700, cube=.5, pieces=1, verified=[[110, 80, 55]]),
                          physical="upright_uniform_distributed", restraint="independent") for n in (4, 5, 6)]
    sheet = build(dimensioned)
    assert positions(sheet) == [{dimensioned[0]["awb"], dimensioned[1]["awb"]}, {dimensioned[2]["awb"]}]
    assert 0 <= sheet["positions"][0]["floor_run_left_cm"] < 110
    assert all(unit["loaded_weight_lbs"] <= unit["gross_limit_lbs"] for unit in sheet["positions"])


def test_qualified_chilled_flower_packages_also_need_verified_no_stack_footprint():
    unpacked = thermal(freight(1, ("PEF", "PER")), "flowers", (1, 4))
    assert not uld_load.consolidation_status(unpacked)["eligible"]
    flowers = [thermal(freight(n, ("PEF", "PER"), pieces=1, verified=[[100, 60, 70]]), "flowers", (1, 4),
                       physical="upright_uniform_distributed", restraint="independent") for n in (2, 3)]
    assert positions(build(flowers)) == [{item["awb"] for item in flowers}]


def test_active_equipment_and_unknown_policy_are_conservative():
    active = thermal(freight(1, ("PIL",)), "chilled", (2, 8), active=True)
    active["data"]["required_uld"] = "RKN"
    assert "required_equipment" in uld_load.consolidation_status(active)["reason_codes"]
    with pytest.raises(dispatch.PackingError, match="declared equipment"):
        build([active])
    unknown = record(freight(2, ("GEN",)), version="unknown")
    assert uld_load.consolidation_status(unknown)["reason_codes"] == ["compatibility_review"]


@pytest.mark.parametrize("code", sorted(FLEET))
def test_incremental_previews_equal_checked_manifests_for_all_aircraft(code):
    items = [thermal(freight(n, weight=400 + n * 11, cube=.62, pieces=3)) for n in range(1, 6)]
    items += [freight(7, ("GEN",), weight=700, cube=1.2)]
    original = deepcopy(items)
    incremental = uld_load.AllocationTrials()
    for count in range(1, len(items) + 1):
        expected = build(items[:count], code)
        incremental.begin()
        assert build(items[:count], code, allocation=incremental) == expected
        incremental.accept(items[count - 1])
    assert items == original


def test_generation_records_only_modelled_cartons_and_inventory_is_read_only(tmp_path, monkeypatch):
    import app

    monkeypatch.setattr(app, "DB_PATH", tmp_path / "historical.sqlite")
    item = freight(1)
    original = item["data"]
    original.update(commodity_id="semis", electronics_classification=dict(variant="semiconductors", battery="none"))
    original["awb_doc"]["packaging"] = "Antistatic sealed cartons"
    evidence = policy.catalogue_evidence(original, original["unit_details"])
    assert evidence["required_c"] == [15, 25]
    unknown = dict(original, awb_doc=dict(original["awb_doc"], packaging="Shock-isolated FOUP crates"))
    assert policy.catalogue_evidence(unknown, original["unit_details"]) is None
    with closing(app.db()) as con, con:
        store_fixture(con, [item])
        con.execute("UPDATE cargo_shipments SET current_station='RCTP' WHERE id=?", (item["id"],))
        before = con.execute("SELECT data,handling FROM cargo_shipments WHERE id=?", (item["id"],)).fetchone()
        con.execute("PRAGMA query_only=ON")
        row, = cargo_integrity_api.classification_rows(con)
        assert row["station"] == "RCTP" and row["correction_candidate"]
        assert row["manual_review"] and row["reason_codes"] == ("temperature",)
        assert before == con.execute("SELECT data,handling FROM cargo_shipments WHERE id=?", (item["id"],)).fetchone()
