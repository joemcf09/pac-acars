"""Generation, historical evidence and release regressions for electronics."""

from contextlib import closing
from copy import deepcopy
import json
import random

import pytest

import cargo_network
import commodity_catalog
import dispatch
import electronics_classification as electronics
import uld_load
from tools.audit_station_uld import electronics_review
from tools.rjaa_uld_comparison import store_fixture
from tools.verify_electronics_uld import AIRCRAFT, CAPTAIN, NOW, ROUTES, fixture, flight, load, replay


@pytest.mark.parametrize(("description", "variant", "codes"), [
    ("Mains-powered televisions and monitors", "mains_displays", {"GEN"}),
    ("Cables and adapters", "wired_accessories", {"GEN"}),
    ("Desktop computers", "desktop_computers", {"GEN"}),
    ("Smartphones", "handsets", {"DGR"}),
    ("Tablets", "portable_computers", {"DGR"}),
    ("Game consoles", "gaming_devices", {"DGR"}),
    ("Cameras and optical equipment", "cameras", {"DGR"}),
    ("Consumer appliances", "mains_appliances", {"GEN"}),
    ("Consumer electronics with unknown batteries", "assorted_devices", {"DGR"}),
    ("Battery-powered devices", "installed_battery_review", {"DGR"}),
    ("Electronic components with batteries included", "installed_battery_review", {"DGR"}),
    ("Printed circuit boards", "bare_components", {"GEN"}),
    ("Telecommunications equipment", "wired_networking", {"GEN"}),
    ("Servers and storage arrays", "rack_equipment", {"GEN"}),
    ("Semiconductor wafers", "semiconductors", {"CRT"}),
    ("Power banks", "standalone_battery_review", {"DGR"}),
    ("Replacement batteries", "standalone_battery_review", {"DGR"}),
    ("Lithium ion batteries packed with equipment", "packed_battery_review", {"DGR"}),
    ("UN3480 standalone lithium ion batteries", "standalone_declared", {"RLI"}),
])
def test_tender_records_only_supported_handling(description, variant, codes):
    from tools.uld_packing_comparison import FLEET

    mission = dict(id="FIXTURE", title="Electronics fixture", origin={"icao": "VHHH"}, destination={"icao": "PANC"},
                   category="Scheduled", cargo=description)
    document = dispatch.warehouse_tender(mission, AIRCRAFT, FLEET[AIRCRAFT], 1500, "electronic tender 4", NOW)
    source, = document["positions"]
    awb, = document["shipments"]
    assert set(source["shc"]) == set(awb["shc"]) == codes
    assert source["electronics_classification"] == awb["electronics_classification"]
    assert awb["electronics_classification"]["variant"] == variant
    assert [entry["un"] for entry in document["dg"]] == (["UN3480"] if codes == {"RLI"} else [])
    # An abbreviated/shorn SHC list cannot make an unverified device share.
    if codes == {"DGR"}:
        source.update(shc=[])
        awb.update(order=True, shc=[], packaging_state="repackable", awb_doc={"vol_m3": 1})
        assert uld_load.restriction(dict(booking_key="ORDER:test", security_status="SPX", data=awb), source) == "unverified_handling"


def test_commodity_market_selection_is_still_family_weighted():
    samples = [commodity_catalog.choose("General cargo", "VHHH", "KCVG", ("PANC", "KCVG"), 12, i)
               for i in range(100)]
    assert all(key in commodity_catalog.weights("VHHH", "KCVG", ("PANC", "KCVG"), 12) for key, _ in samples)
    assert samples == [commodity_catalog.choose("General cargo", "VHHH", "KCVG", ("PANC", "KCVG"), 12, i)
                       for i in range(100)]
    assert any(key == "electronics" for key, _ in samples)
    assert commodity_catalog.PROFILES["electronics"]["service"] == "HIGH VALUE"


def test_review_required_laptop_lot_uses_existing_dedicated_envelope():
    from shipments import _goods
    from tools.uld_packing_comparison import FLEET

    mission = dict(id="FIXTURE", title="Laptop warehouse tender", origin={"icao": "ZUCK"},
                   destination={"icao": "ZSPD"}, category="Scheduled", cargo="Laptops")
    code = "B752F"
    limit = dispatch.warehouse_dedicated_lbs(code, _goods("Laptops")[3])
    tender = dispatch.warehouse_tender(mission, code, FLEET[code], limit + 500, "laptop sizing", NOW)
    unit, = tender["positions"]
    awb, = tender["shipments"]
    assert unit["weight_lbs"] == awb["weight_lbs"] == limit
    assert awb["shc"] == ["DGR"] and not tender["dg"]
    assert awb["electronics_classification"]["battery"] == "unknown"
    awb.update(order=True, packaging_state="repackable", awb_doc={"vol_m3": 5})
    assert uld_load.restriction(dict(booking_key="ORDER:test", security_status="SPX", data=awb),
                                unit) == "unverified_handling"


def test_declared_security_service_keeps_valuable_handling():
    evidence, codes = electronics.generated("Consumer electronics",
                                           "Mains-powered monitors, electronics under security escort",
                                           "controlled", ["GEN"], None)
    assert evidence["battery"] == "none" and evidence["security"] == "controlled"
    assert codes == ["VAL"]
    ordinary, codes = electronics.generated("Consumer electronics", "High value mains-powered monitors",
                                           "standard", ["GEN"], None)
    assert ordinary["security"] == "standard" and codes == ["GEN"]


@pytest.mark.parametrize("origin,route", [("VHHH", "PAC7001"), ("ZSPD", "PAC7005")])
def test_full_and_individual_generation_or_stock_uses_same_policy(tmp_path, monkeypatch, origin, route):
    import app
    import cargo_orders

    monkeypatch.setattr(app, "DB_PATH", tmp_path / "electronics-generated.sqlite")
    authored = dict(app.ROUTES[route], aircraft=[AIRCRAFT], cargo="Mains-powered televisions and monitors")
    for individual in (False, True):
        for calibrated in (False, True):
            with closing(app.db()) as con, con:
                ids = cargo_orders.make_order(con, authored, app.FLEET, CAPTAIN, random.Random(732), NOW,
                                              admission=lambda *_: True, target_weight=2200, maximum_lbs=20_000,
                                              commodity_mix=calibrated, individual=individual)
                assert ids
                for awb in ids:
                    row = con.execute("SELECT data FROM cargo_shipments WHERE awb=?", (awb,)).fetchone()
                    stored = json.loads(row["data"])
                    assert stored["shc"] == ["GEN"]
                    assert stored["electronics_classification"]["variant"] == "mains_displays"
                    assert all(unit.get("dg_entry") is None for unit in stored["unit_details"])


@pytest.mark.parametrize("route", ROUTES)
def test_aircraft_release_reconciles_mixed_electronics(route, tmp_path, monkeypatch):
    import app

    monkeypatch.setattr(app, "DB_PATH", tmp_path / "comparison.sqlite")
    with closing(app.db()) as con:
        result = replay(app, con, route)
    assert result["candidate_awbs"] == 82 and result["candidate_lb"] > 700_000
    assert result["accepted_awbs"] > 20 and result["gross_lb"] <= ROUTES[route]
    assert result["multi_awb"] > 10 and result["restrictions"]["unverified_handling"]
    assert set(result["dg_entries"]) == {"UN2794"}
    assert result["dedicated"] > 0 and result["preliminary_matches_final"]
    assert sum(result["rejected"].values()) + result["accepted_awbs"] == 82


def test_owner_diagnostic_does_not_promote_legacy_signature():
    flags = {"external": False}
    result = electronics_review("Consumer electronics", {"commodity_id": "electronics"}, [],
                                {"ELI", "RLI", "VAL"}, [{"un": "UN3481"}], flags)
    assert result == dict(finding="legacy_broad_template_signature", provenance=None,
                          candidate=None, owner_review_required=True)
    result = electronics_review("Consumer electronics", {}, [], {"RLI", "VAL"},
                                [{"un": "UN3481", "section": "I", "packing_instruction": "967", "net": "4 kg"}],
                                {"external": True})
    assert result["candidate"] is None and result["owner_review_required"]


def test_ot_to_human_electronics_parity(tmp_path, monkeypatch):
    import app
    import otto_cargo

    monkeypatch.setattr(app, "DB_PATH", tmp_path / "electronics-parity.sqlite")
    booking = flight(app, "PAC7001")
    mission = booking["mission"]
    with closing(app.db()) as con, con:
        stock = list(fixture("VHHH", 30))
        store_fixture(con, stock)
        routes = app.scheduled_connectivity(con)
        items = cargo_network.transfer_options(con, "VHHH", "PANC", routes, now=NOW,
                                               mission=mission, release_fields=True)
        auto = app.automatic_cargo(con, mission, AIRCRAFT, room=ROUTES["PAC7001"], now=NOW, eligible=items)
        initial = auto[:2]
        fill = app.automatic_cargo(con, mission, AIRCRAFT, room=ROUTES["PAC7001"], now=NOW, eligible=items,
                                   initial=initial)
        assert fill[:2] == initial
        ids = [item["id"] for item in auto]
        human = cargo_network.selected_transfers(con, ids, "VHHH", "PANC", routes, mission=mission)
        otto = otto_cargo.shipments(con, "VHHH", "PANC", routes, NOW, otto_cargo.ROUTE_COMPATIBLE,
                                   mission=mission, shipment_ids=ids)
        assert load(app, booking, human)["positions"] == load(app, booking, otto, preliminary=True)["positions"]
        removed = load(app, booking, human[:-1], preliminary=True)
        assert {item["awb"] for item in removed["shipments"]} == {item["awb"] for item in human[:-1]}
        committed = deepcopy(booking)
        committed["dispatch"] = load(app, booking, human)
        committed["cargo_transfer_ids"] = ids
        cargo_network.register_booking(con, committed, "PAC0001", now=NOW)
        with pytest.raises(ValueError):
            cargo_network.selected_transfers(con, ids, "VHHH", "PANC", routes, pilot_id="PAC0002", mission=mission)
