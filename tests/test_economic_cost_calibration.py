"""Prospective fleet defaults, agreed prices and duplicate incident accounting."""
import csv
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]


def check():
    import aog
    import app
    import company
    import economics
    import paperwork_release
    import system_flights
    import shop
    import va

    fleet = app.FLEET
    with (ROOT / "docs" / "economic-cost-calibration.csv").open() as stream:
        rows = {row["aircraft"]: row for row in csv.DictReader(stream)}
    assert set(rows) == set(app._BASE_FLEET) == set(economics.REPRESENTATIVE)
    for code, row in rows.items():
        for field in economics.TYPE_COST_FIELDS:
            assert fleet[code][field] == int(row[field]), (code, field)
        for field in ("max_payload_lbs", "usable_fuel_lbs", "mtow_lbs"):
            assert fleet[code][field] == app._BASE_FLEET[code][field], (code, field)
        assert economics.legacy_cost_basis(fleet[code])["ownership_per_bh"] == int(row["previous_ownership_per_bh"])

    code = "B763F"
    ac = fleet[code]
    dep, arr = app.AIRPORTS["RJAA"], app.AIRPORTS["PANC"]
    nm = app.gc_distance_nm(dep["lat"], dep["lon"], arr["lat"], arr["lon"])
    rules = {"fuel_price_gal": 3.49, "volumetric_loading": True}
    rate = 3.6304
    price = 78499
    kg = 4874 / 0.12
    billable = price / rate
    p = {"dep": "RJAA", "status": "Delivered", "block_min": 6.50661 * 60,
         "fuel_used_lbs": 40022 * 6.7 / 3.49, "payload_lbs": kg * 2.20462}
    m = {"category": "Scheduled", "origin": dep, "destination": arr, "aircraft": [code],
         "payload_lbs": kg * 2.20462 / 0.81}
    booking = {"mission": m, "aircraft": code, "freight_rate": rate, "dispatch": {"shipments": [
        {"weight_lbs": billable * 2.20462, "awb_doc": {"vol_m3": billable / 200}},
        {"weight_lbs": (kg - billable) * 2.20462, "transfer": True},
    ]}}
    baseline = economics.flight_economics(p, booking, app._BASE_FLEET, rules, nm)
    assert (baseline["revenue"], baseline["total_cost"], baseline["profit"]) == (78499, 109834, -31335)
    results = {}
    for tenure in ("owned", "leased", "wet_lease"):
        terms = economics.operating_terms(ac, tenure)
        booked = {**booking, "operating_terms": terms}
        r = economics.flight_economics(p, booked, fleet, rules, nm)
        assert r["revenue"] == price and r["costs"]["fuel"] == 40022
        assert r["operating_terms"] == terms
        results[tenure] = r
    assert results["owned"]["total_cost"] == 84393 and results["owned"]["profit"] == -5894
    assert results["leased"]["total_cost"] == 75284
    assert results["wet_lease"]["total_cost"] == 50884
    assert results["leased"]["costs"]["maintenance"] == results["owned"]["costs"]["maintenance"]
    assert "ownership" not in results["leased"]["costs"]
    assert not {"ownership", "crew", "maintenance"} & results["wet_lease"]["costs"].keys()
    partner = economics.flight_economics(p, {**booking, "mission": {**m, "contract": True, "operator": {"name": "Fixture"}}},
                                        fleet, rules, nm)
    assert partner["revenue"] == round(1400 * 6.50661) and partner["costs"] == {}
    assert economics._legacy_contract(m, fleet, rules, nm) == economics._legacy_contract(m, app._BASE_FLEET, rules, nm)
    # New policies are covered by the release revision while old releases retain their inputs.
    assert paperwork_release.revision(booking) != paperwork_release.revision(
        {**booking, "operating_terms": economics.operating_terms(ac)})
    for code, distance in (("B752F", 550), ("B763F", nm)):
        ac = fleet[code]
        owned = system_flights.estimate_reposition(code, ac, distance, rules, ownership="owned")
        dry = system_flights.estimate_reposition(code, ac, distance, rules, ownership="leased")
        assert owned["cost"] - dry["cost"] == owned["costs"]["ownership"]
        ferr = {**m, "aircraft": [code], "category": "Ferry"}
        actual = economics.flight_economics({"dep": "RJAA", "block_min": dry["block_min"],
                                            "fuel_used_lbs": dry["fuel_used_lbs"]},
                                           {"mission": ferr, "aircraft": code, "operating_terms": economics.operating_terms(ac, "leased")},
                                           fleet, rules, distance)
        assert actual["total_cost"] == dry["cost"] and actual["revenue"] == 0
        before = system_flights.estimate_reposition(code, app._BASE_FLEET[code], distance, rules)
        print(f"{code} modeled ferry: old {before['cost']}, owned {owned['cost']}, dry {dry['cost']}")

    # An old override survives, and subsequent edits do not change the old quote cost basis.
    overrides = {"B763F": {"ownership_per_bh": 1875, "fuel_burn_pph": 11500}}
    app.FLEET_CUSTOM_PATH.write_text(json.dumps(overrides))
    assert json.loads(app.FLEET_CUSTOM_PATH.read_text()) == overrides
    restarted = app._fleet_with_overrides()
    assert restarted["B763F"]["ownership_per_bh"] == 1875
    assert restarted["B763F"]["fuel_burn_pph"] == 11500
    assert restarted["B763F"]["crew_per_bh"] == 1250
    fleet.update(restarted)
    app.save_fleet_custom("B763F", {"ownership_per_bh": 1775})
    assert app._fleet_with_overrides()["B763F"]["ownership_per_bh"] == 1775
    assert economics.legacy_cost_basis(app._fleet_with_overrides()["B763F"])["ownership_per_bh"] == 1875

    now = time.time()
    with app.db() as con:
        original = json.dumps({"economics": {"costs": {"hard_landing_inspection": 60000, "tail_strike_repairs": 10000}}})
        con.execute("""INSERT INTO pireps (id, filed_at, review_status, demo, revenue, cost, profit, detail)
                       VALUES (901,?,'Accepted',0,0,70000,-70000,?)""", (now, original))
        con.execute("""INSERT INTO aog_cases (id,kind,kit,cause_pirep)
                       VALUES (902,'hard_landing','{"financial_policy":1}',901)""")
        case = {"id": 902, "reg": "N765PC", "station": "PANC", "cost_usd": 176000,
                "cause_pirep": 901, "contractor": 1, "kit": '{"financial_policy":1}'}
        assert aog._charge(con, case, now) == 66000
        assert aog._charge(con, case, now) == 0
        assert company.operating_profit(con) + company.ledger_total(con) == -186000
        con.execute("UPDATE pireps SET review_status='Rejected' WHERE id=901")
        aog.reconcile_incident(con, 901, now)
        assert company.ledger_total(con) == -176000
        con.execute("UPDATE pireps SET review_status='Accepted' WHERE id=901")
        aog.reconcile_incident(con, 901, now)
        assert company.ledger_total(con) == -116000
        assert con.execute("SELECT detail FROM pireps WHERE id=901").fetchone()[0] == original
        assert company.statements(con)[0]["net"] == -186000
    client = app.app.test_client()
    assert client.post("/api/auth/setup", json={"password": "Economics-Fixture-1"}).status_code == 200
    pilot, tail = "PAC0001", "N738PC"
    va.set_location(pilot, "KMIA")
    va.add_tx(pilot, "adjustment", 10000, "Fixture funds")
    now = time.time()
    with app.app.app_context(), app.db() as con:
        con.execute("UPDATE airframes SET location='KCVG', status='Available', hours_since_check=0, hours_since_heavy=0 WHERE reg=?", (tail,))
        old, frame, policy, legs = shop.reposition_terms(con, tail, pilot, now, "KMIA", legacy_costing=True)
        token = shop._quote_signer().dumps({
            "key": uuid4().hex, "reg": tail, "requester": pilot, "subject": shop.store.subject(con, pilot),
            "issued": now, "cautions": sorted({name for leg in legs for name in leg["cautions"]}),
            "revision": shop._reposition_revision(con, old, frame, policy), "destination": "KMIA",
            "pilot_location": "KMIA", "fuel": {leg["from"]: leg["estimate"]["inputs"]["fuel_pricing"] for leg in legs},
            "reference": old["technical_stop_policy"].get("reference"), "itinerary": None,
        })
    receipt = client.post("/api/shop/reposition", json={"reg": tail, "quote": token})
    assert receipt.status_code == 200 and receipt.json["estimate"] == old["estimate"], receipt.json
    assert client.post("/api/shop/reposition", json={"reg": tail, "quote": token}).json == receipt.json

    print("All 13 defaults, saved overrides, 767 replay, charter basis, lease and incident integrity passed.")


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
    with tempfile.TemporaryDirectory(prefix="pac-economic-cost-") as data:
        os.environ.update(PAC_DATA_DIR=data, PAC_STAGING="1", EIA_API_KEY="")
        shutil.copy2(ROOT / "data" / "runways.json", data)
        check()
