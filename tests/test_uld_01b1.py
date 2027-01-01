"""Narita classification, custody and aircraft model regressions."""

from contextlib import closing

import pytest

import commodity_catalog
import dispatch
import shipments
import uld_load
from tools.rjaa_uld_comparison import AIRCRAFT, NOW, ROUTE, SCENARIOS, consignment, fixture_warehouse, reference_matrix, replay
from tools.uld_packing_comparison import FLEET, manifest


@pytest.mark.parametrize(("origin", "destination", "code"), [
    ("VHHH", "PANC", "B748F"), ("ZSPD", "PANC", "B744F"), ("RKSI", "PANC", "MD11F"),
    ("PANC", "KCVG", "B77F"), ("KCVG", "KLAX", "B752F"), ("KLAX", "KCVG", "B738F"),
])
def test_prospective_tenders_consolidate_without_loosening_protection(origin, destination, code):
    mission = dict(id="FIXTURE", title="Station regression", category="Scheduled", origin={"icao": origin}, destination={"icao": destination},
                   unified_persistent_cargo=True)
    offers = [("Automotive components", {}, ("GEN",), None),
              ("E-commerce parcels", {}, ("ECC",), None),
              ("Wet lead-acid batteries", {}, ("GEN", "RCM"), "UN2794"),
              ("Power banks", {}, ("DGR", "VAL"), None),
              ("E-commerce parcels", {"job_type": "Peak"}, ("ECC",), None)]
    items = []
    for index, (cargo, extra, codes, un) in enumerate(offers):
        document = dispatch.warehouse_tender(dict(mission, cargo=cargo, **extra), code, FLEET[code], 600,
                                             f"fixture-Narita-{index}", NOW)
        tender, = document["shipments"]
        if extra:
            assert tender["contents"] == "E-commerce parcels in containers"
        assert set(tender["shc"]) == set(codes)
        assert [entry["un"] for entry in document["dg"]] == ([un] if un else [])
        # Keep all measured shipment quantities and source evidence when admitting to the warehouse.
        shipments.enrich(document)
        unit, = document["positions"]
        tender.update(order=True, packaging_state="repackable",
                      unit_details=[dict(unit, dg_entry=next(iter(document["dg"]), None))])
        items.append(dict(id=tender["awb"], awb=tender["awb"], origin=origin, destination=destination,
                          security_status="SPX", pieces=tender["pieces"], gross_weight_lbs=tender["weight_lbs"],
                          booking_key="ORDER:" + tender["awb"], data=tender))
    booking = dict(mission=mission, aircraft=code, flight_number="FIXTURE", requested_at=NOW)
    sheet = dispatch.generate(booking, FLEET, {"id": "FIXTURE", "name": "Fixture"})
    dispatch.attach_transfers(sheet, items, booking)
    awb_positions = {item["awb"]: [p for p in sheet["positions"] if item["awb"] in {a["awb"] for a in p["allocations"]}]
                     for item in items}
    ordinary = {item["awb"] for i, item in enumerate(items) if i in (0, 1, 4)}
    assert any({row["awb"] for row in p["allocations"]} == ordinary for p in sheet["positions"])
    for item, restriction in zip(items[2:4], ("dangerous_goods", "unverified_handling"), strict=True):
        position, = awb_positions[item["awb"]]
        assert position["consolidation_restriction"] == restriction and len(position["allocations"]) == 1
    assert [entry["un"] for entry in sheet["dg"]] == ["UN2794"]
    assert sum(item["gross_weight_lbs"] for item in items) == sheet["totals"]["weight_lbs"]
    remarks = uld_load.loading_brief(sheet)["remarks"]
    assert any(r["code"] == "dg_classification" for r in remarks)


def test_narita_four_case_release():
    import app

    results = []
    with closing(app.db()) as con:
        room = app.stock_payload_limit(app.ROUTES[ROUTE], AIRCRAFT, con=con)
        routes = app.scheduled_connectivity(con)
        for case in SCENARIOS:
            with fixture_warehouse(con, case) as items:
                report = replay(app, con, routes, room, items)
            results.append(report)
            assert report["station_awbs"] == report["available_awbs"] + len(report["unavailable"])
            assert report["available_awbs"] == report["eligible_awbs"] + len(report["excluded"])
            assert report["eligible_awbs"] == len(report["accepted"]) + len(report["rejected"])
            assert {record["category"] for record in report["excluded"]} == {"route", "custody"}
            assert report["preliminary_matches_final"] and report["ok"]
    a, b, c, d = results
    assert [len(r["accepted"]) for r in results] == [40, 41, 41, 41]
    assert [r["lower"] for r in results] == [10, 7, 4, 4]
    assert [r["net_lb"] for r in results] == [103470, 107120, 107120, 107120]
    assert [r["tare_lb"] for r in results] == [9805, 9010, 8215, 8215]
    assert set(a["accepted"]) < set(b["accepted"]) == set(c["accepted"]) == set(d["accepted"])
    assert {k: v for k, v in c.items() if k != "packing_ms"} == {k: v for k, v in d.items() if k != "packing_ms"}


def test_automotive_batteries_need_chemistry_evidence():
    assert dispatch.pool_for("Automotive batteries", "Scheduled") == [
        ("Automotive batteries requiring classification", ["DGR"], None)]
    assert ("Wet acid-filled batteries", ["GEN"], "acid") in dispatch.pool_for(
        "Automotive components and UN2794 wet lead-acid batteries", "Scheduled")


def test_b77f_lower_deck_weight_and_piece_dimension_are_separate_constraints():
    positions = uld_load.snapshot(AIRCRAFT)
    lower = [p for pos, p in positions.items() if pos.startswith("L")]
    assert len(lower) == 10
    assert {equipment["gross_lbs"] for p in lower for equipment in p["equipment"].values()} == {3500}
    assert uld_load.compartment_limits(AIRCRAFT, positions)["forward_hold"]["gross_lbs"] == 17500
    small = consignment(201, "Verified machine part", 3175, 4, verified=[[125, 100, 95]])
    heavy = consignment(202, "Heavy machine part", 3360, 4, verified=[[125, 100, 95]])
    high = consignment(203, "Tall machine part", 3175, 4, verified=[[125, 100, 185]])
    main = [consignment(n + 100, "Large machine part", 1400, 18.2) for n in range(27)]
    sheet = manifest([*main, small], code=AIRCRAFT)
    fitted, = [p for p in sheet["positions"] if p["awb"] == small["awb"]]
    assert fitted["pos"].startswith("L") and fitted["consolidation_restriction"] == "dimensions"
    for item in (heavy, high):
        with pytest.raises(dispatch.PackingError, match="position envelopes") as rejected:
            manifest([*main, item], code=AIRCRAFT)
        assert rejected.value.awb == item["awb"]


def test_narita_equipment_matrix_includes_scheduled_profiles_and_744_comparator():
    import app

    matrix = reference_matrix(app.ROUTES.values())
    assert len(matrix["aircraft"]) == 12
    assert not matrix["aircraft"]["B744F"]["scheduled"]
    assert all(matrix["aircraft"][code]["scheduled"] for code in ("B77F", "B748F", "MD11F"))
    assert all(t in matrix["equipment"] for t in ("PMC", "PAG", "AKE", "AMP", "ALF", "AKC"))
    assert commodity_catalog.PROFILES["empty_uld"]["packaging"] == "Dedicated empty equipment lot"


def test_empty_repositioning_does_not_assume_nesting():
    mission = dict(id="FIXTURE", title="Empty ULD fixture", cargo="Empty ULD repositioning", category="Scheduled",
                   origin={"icao": "RJAA"}, destination={"icao": "KLAX"}, payload_lbs=420,
                   commodity_profile="empty_uld", commodity_catalogue_version=commodity_catalog.VERSION)
    booking = dict(aircraft=AIRCRAFT, flight_number="FIXTURE", requested_at=NOW)
    for flag, pieces in (("empty_uld_stack", 2), ("empty_uld_reposition", 1)):
        sheet = dispatch.generate(dict(booking, mission=dict(mission, **{flag: True})), FLEET,
                                  {"id": "FIXTURE", "name": "Fixture"})
        position, = sheet["positions"]
        item, = sheet["shipments"]
        assert position["weight_lbs"] == 420 and position["pieces"] == pieces
        assert item["non_commercial"]
