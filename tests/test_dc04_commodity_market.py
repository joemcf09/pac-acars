"""Check prospective issuance, offline calibration, and frozen settlement evidence."""
from contextlib import closing
from datetime import datetime, timezone
import json
import random
from unittest.mock import patch

import cargo_orders
import cargo_revenue
import cargo_tariffs
import commodity_catalog as catalogue
import commodity_reporting
import dispatch
import shipments
from tools import calibrate_commodities

NOW = datetime(2026, 11, 12, tzinfo=timezone.utc).timestamp()


def test_classification_and_directional_mix():
    cases = {
        "semiconductor production equipment for the fab": "fab_tools",
        "semiconductor wafers": "semis",
        "Aircraft engine in transport stand": "engines",
        "Replacement servers in racks": "servers",
        "Domestic express freight and empty ULDs": "express",
        "Chilled salmon fillets": "seafood",
        "Fresh-cut roses from Ecuador": "flowers",
        "Generic medicines and equipment for clinics": "medicines",
        "Fine art on loan": "art",
        "empty ULD repositioning": "empty_uld",
        "hospitality tentatively allocated": None,
    }
    import app as A
    describe = {r["cargo"] for r in A.ROUTES.values() if r.get("cargo")}
    assert "General cargo and empty ULDs" in describe
    assert {text: catalogue.classify(catalogue.commercial_description(text)
                                    if "and empty ULDs" in text else text) for text in cases} == cases
    assert not catalogue.classify("a cellphone repair toolkit")
    assert catalogue.weights("VHHH", "KCVG", ("PANC", "KCVG"), 11)["electronics"] > 6
    assert "electronics" not in catalogue.weights("KCVG", "VHHH", ("PANC", "VHHH"), 11)
    assert catalogue.weights("PANC", "PABE", ("PABE",), 8)["resupply"] > 10
    assert "resupply" not in catalogue.weights("VHHH", "KCVG", ("PANC", "KCVG"), 8)
    assert catalogue.weights("LIMC", "KCVG", ("KCVG",), 8)["apparel"] > 5
    assert catalogue.weights("SKBO", "KMIA", ("KMIA",), 8)["flowers"] > 5
    assert catalogue.choose("Mixed freight", "VHHH", "KCVG", ("PANC", "KCVG"), 11, 20) == (
        catalogue.choose("Mixed freight", "VHHH", "KCVG", ("PANC", "KCVG"), 11, 20))
    for (origin, destination), expected in {
        ("VHHH", "PANC"): {"electronics"},
        ("PANC", "PABE"): {"resupply"},
        ("SPJC", "KMIA"): {"produce"},
    }.items():
        route = next(r for r in A.ROUTES.values()
                     if (r["origin"]["icao"], r["destination"]["icao"]) == (origin, destination))
        ids = {catalogue.classify(item[0]) for item in dispatch.pool_for(route["cargo"], "Scheduled", route)}
        assert (ids | {catalogue.classify(route["cargo"])}) & expected, (route["cargo"], ids)


def test_trade_measures_keep_distinct_bases(tmp_path):
    data = {}
    for year, country, values in (
        ("2024", "5700", [1_000_000, 10_000, 50_000]),
        ("2025", "5820", [2_000_000, 10_000, 25_000]),
        ("2025", "5880", [24_000_000, 80_000, 240_000]),
        ("2025", "5800", [10_000, 0, 20_000]),
    ):
        data[("import", year, country, "851713")] = values
    values, expenses = calibrate_commodities.calibrate(data, [], "YR")
    assert values["profiles"]["electronics"]["weighted_usd_kg"] == 270
    reported = expenses["profiles"]["electronics"]["reported_import_expenses"]["AS:US"]
    assert reported["weighted_usd_kg"] == 3.15
    assert reported["rejected"] == 1
    assert values["profiles"]["electronics"]["gross_kg"] == 100_000
    assert not calibrate_commodities.summarize(list(data.items())[:1], 0)
    assert "engines" in catalogue.valuations()["manual"]
    assert catalogue.declaration("engines", 7000, random.Random(1), evidence={
        "basis":"per_engine","unit_usd":800_000,"units":2,"source":"fixture invoice"
    }) == (1_600_000, "fixture invoice")
    assert catalogue.declaration("bullion", 10, random.Random(1), evidence={
        "basis":"reference_price","unit_usd":110_000,"fine_kg":15,"source":"fixture metal quote"
    })[0] is None

    snapshot = tmp_path / "import.json"
    snapshot.write_text(json.dumps([
        ["I_COMMODITY", "CTY_CODE", "time", "AIR_VAL_MO", "AIR_WGT_MO", "AIR_CHA_MO"],
        ["851713", "5700", "2025-02", "300000", "5000", "20000"],
    ]))
    measures = {}
    calibrate_commodities.api_snapshots([snapshot], measures, "MO", "import")
    assert measures[("import", "2025-02", "5700", "851713")] == [300000, 5000, 20000]
    assert cargo_tariffs.quote("GENERAL", "EDDF", "ZSPD", 4783)[0] < cargo_tariffs.quote(
        "GENERAL", "ZSPD", "EDDF", 4783)[0]
    for dep, arr in (("KCVG", "KLAX"), ("EDDF", "VIDP"), ("EDDF", "VGHS"), ("RJAA", "KLAX")):
        nm = cargo_tariffs.distance_nm(dep, arr)
        assert cargo_tariffs.quote("PRIORITY", dep, arr, nm) == (
            cargo_revenue.service_tariff("PRIORITY", nm), "native_order")


def test_native_terms_and_equipment_are_prospective():
    import app as A

    route = dict(next(r for r in A.ROUTES.values() if r["origin"]["icao"] == "VHHH"),
                 origin={"icao": "VHHH"}, destination={"icao": "KLAX"},
                 aircraft=["B77F"], payload_lbs=30000, cargo="General cargo")
    pilot = {"id": "PAC-OPS", "name": "PAC Operations"}

    def order(con, draft, **options):
        awbs = cargo_orders.make_order(con, draft, A.FLEET, pilot, random.Random(747), NOW,
                                       admission=lambda *_: True, target_weight=3000, **options)
        assert len(awbs) == 1
        return con.execute("SELECT * FROM cargo_shipments WHERE awb=?", awbs).fetchone()

    with closing(A.db()) as con, con, patch.object(cargo_orders.accounts,"keeps_order",return_value=True):
        original = order(con, route)
        revised = order(con, route, commodity_mix=True, revised_tariff=True)
        repeated = order(con, route, commodity_mix=True, revised_tariff=True)
        equipment = order(con, dict(route, cargo="Empty ULDs"), commodity_mix=True)
        left, right = (json.loads(row["data"]) for row in (revised, repeated))
        assert all(left[key] == right[key] for key in ("contents","commodity_id","weight_lbs","service"))
        assert left["awb_doc"]["value"] == right["awb_doc"]["value"]
        assert left["awb_doc"]["vol_m3"] == right["awb_doc"]["vol_m3"]
        assert left["awb_doc"]["tariff_reference"] == cargo_tariffs.reference()["version"]
        eq = json.loads(equipment["data"])
        assert eq["weight_lbs"] == 420 and eq["pieces"] == 1
        assert eq["packaging_state"] == "equipment"
        assert eq["non_commercial"] and eq["awb_doc"]["value"] is None and eq["awb_doc"]["total"] == 0
        assert eq["awb_doc"]["vol_m3"] > 2
        assert con.execute("SELECT data FROM cargo_shipments WHERE id=?", (original["id"],)).fetchone()[0] == original["data"]
        assert not con.execute("SELECT 1 FROM cargo_commercial_terms WHERE shipment_id=?",(original["id"],)).fetchone()
        mission = dict(route, unified_persistent_cargo=True)
        transfer = [dict(json.loads(row["data"]), transfer=True) for row in (revised, equipment, original)]
        prepared = cargo_revenue.prepare(con, {"mission": mission, "dispatch":{"shipments":transfer}},
                                         cargo_tariffs.distance_nm)
        original_line, equipment_line = prepared["lines"][2], prepared["lines"][1]
        assert original_line["terms"]["provenance"] == "native_order"
        assert equipment_line["terms"]["maximum_cents"] == 0
        assert cargo_revenue.contract_excluded_lbs(equipment_line) == 420
        recognition = cargo_revenue.project(prepared)
        assert recognition["shipments"][0]["amount_cents"] == round(left["awb_doc"]["freight"]*100)
        assert recognition["shipments"][1]["amount_cents"] == 0
        # The existing order snapshot and new terms both survive re-enrichment.
        original_doc = json.loads(original["data"])["awb_doc"]
        shipments.enrich({"shipments": [json.loads(original["data"])]})
        assert con.execute("SELECT data FROM cargo_shipments WHERE id=?", (original["id"],)).fetchone()[0] == original["data"]
        assert original_doc.get("tariff_reference") is None

        ops = commodity_reporting.report(con, NOW-100, NOW+100, station="KLAX")
        assert sum(row["generated"] for row in ops["groups"]) == 4
        assert all("declared_usd" not in row for row in ops["groups"])
        money = commodity_reporting.report(con, NOW-100, NOW+100, station="KLAX", money=True)
        assert money["markets"][0]["published_proxy"]["label"]
        assert next(row for row in money["groups"] if row["key"] == "equipment")["quoted_usd"] == 0
        flight_id = con.execute("""INSERT INTO pireps (filed_at,dep,arr,category,demo,review_status,revenue,cost)
                      VALUES (?,'VHHH','KLAX','Scheduled',0,'Accepted',150,100)""", (NOW,)).lastrowid
        operation = f"PIREP:{flight_id}"
        settled = cargo_revenue.settle(con,operation,prepared)
        report = commodity_reporting.report(con,NOW-100,NOW+100,station="KLAX",money=True)
        assert sum(row["native_recognized_usd"] for row in report["groups"]) == settled["revenue_cents"]/100
        assert sum(row["interline_usd"] for row in report["groups"]) == 0


def test_financial_lanes_distinguish_unknown_from_zero():
    import app as A

    with closing(A.db()) as con, con:
        for evidence, revenue in (({"reason": "zero_sector_charge"}, 0),
                                  ({"reason": "external_unresolved"}, 0),
                                  (None, 150)):
            flight_id = con.execute("""INSERT INTO pireps (filed_at,dep,arr,category,demo,review_status,revenue,cost)
                          VALUES (?,'KCVG','KLAX','Scheduled',0,'Accepted',?,100)""", (NOW, revenue)).lastrowid
            if evidence:
                con.execute("INSERT INTO cargo_commercial_operations VALUES (?,'settled',?)",
                            (f"PIREP:{flight_id}", json.dumps({"shipments": [evidence]})))
        [lane] = commodity_reporting.financial_lanes(
            con, dict(start=NOW-1, end=NOW+1, station="KCVG"), None)
        assert lane == dict(key="KCVG → KLAX", flights=3, complete=1, coverage_missing=1,
                            unresolved=1, complete_contribution=-100, profitable=0)
