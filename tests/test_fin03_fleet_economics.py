"""Prospective fleet rates through Staff configuration, releases and financial reporting."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import subprocess
import sys
import time

from otto_fixtures import dispatch_body, policy, stock, submit
from test_staff_schedules import PASSWORD, json_ok

PATH = "/api/staff/fleet-types/economics"
TAIL = "/api/staff/airframes/economics"


def change(client, body, path=PATH):
    preview = json_ok(client.post(path, json=body))
    return json_ok(client.post(path, json={**body, "apply": True, "preview": preview["preview"]}))


def test_profiles_and_accounting():
    import economics
    import fleet_economics
    from aircraft_fuel import blend
    from volume import LB_PER_KG

    base = json.loads((Path(__file__).parents[1] / "data" / "fleet.json").read_text())
    reference = fleet_economics.REFERENCE
    assert set(base) == set(reference["profiles"]) == set(economics.REPRESENTATIVE)
    retained = reference["retained_assumptions"]
    assert retained["fuel_density_lb_per_us_gallon"] == economics.LB_PER_GAL
    assert retained["physical_lb_per_kg"] == LB_PER_KG
    assert retained["cargo_handling_usd_per_physical_kg"] == economics.HANDLING_USD_PER_KG
    state = fleet_economics.amend(None, fleet_economics.initial(), {"action": "reference"}, base)
    for code, data in base.items():
        ac = economics.calibrated_aircraft(code, data, {})
        assert reference["profiles"][code]["modeled_burn_lb_per_hour"] == ac["fuel_burn_pph"]
        previous = economics.operating_terms(ac)
        unversioned = {key:value for key, value in previous.items() if key != "version"}
        assert economics.operation_costs(code, unversioned, 400, 60, 6700, 1000, 3) == (
            economics.operation_costs(code, previous, 400, 60, 6700, 1000, 3))
        for ownership in ("owned", "leased"):
            frame = {"ownership": ownership}
            terms = fleet_economics.terms(state, 10, code, ac, frame)
            assert terms["version"] == 2 and terms["allocation_rate"] == reference["profiles"][code][ownership]
            assert terms["allocation_source"] == "Reference"
            assert economics.aircraft_allocation(terms, 6) == round(terms["allocation_rate"] / 10)
            assert terms["aircraft"]["fuel_burn_pph"] == previous["aircraft"]["fuel_burn_pph"]
            assert all(terms["aircraft"][key] == previous["aircraft"][key] for key in ("max_payload_lbs", "mtow_lbs"))
            for blocks in (60, 360):
                lines = economics.operation_costs(code, terms, 400, blocks, 6700, 2204.62 / LB_PER_KG, 3)
                assert lines["fuel"] == 3000 and round(lines["handling"]) == 120
                assert "ownership" not in lines
                assert round(lines["maintenance"]) == terms["aircraft"]["maint_per_bh"] * blocks / 60
                assert economics.aircraft_allocation(terms, blocks) == terms["allocation_rate"] * blocks / 60
        for ownership in (None, "", "ambiguous", "wet_lease"):
            assert fleet_economics.terms(state, 10, code, ac, {"ownership": ownership}) == economics.operating_terms(ac, ownership)
        terms = fleet_economics.terms(state, 10, code, ac, {"ownership": "leased"})
        partner = economics.flight_economics({"block_min": 120}, {"aircraft": code, "operating_terms": terms,
            "mission": {"contract": True, "operator": {"name": "Partner"}}}, {code: ac}, {}, 900)
        assert partner["costs"] == {} and partner["revenue"] == economics.crew_fee(code, ac, 120)
        assert "aircraft_allocation" not in partner

    ac = economics.calibrated_aircraft("B744F", base["B744F"], {})
    owned = fleet_economics.terms(state, 10, "B744F", ac | {"ownership_per_bh": 6500}, {"ownership": "owned"},
                                 custom={"ownership_per_bh": 6500})
    assert owned["allocation_rate"] == 6500 and owned["allocation_source"] == "Existing type override"
    costs = {"fuel": 4000, "crew": 1000, "handling": 100}
    original = economics.operating_result({"costs": costs, "total_cost": 5100, "profit": 4900, "revenue": 10000,
                                           "non_shipment_revenue": 0}, terms=owned, block_min=60)
    assert original["direct_contribution"] == 4900 and original["fully_allocated_profit"] == -1600
    first = economics.break_even(original, commercial=True)
    assert first["revenue_required"] == 11600 and first["additional_revenue"] == 1600 and first["payload_lbs"] is None
    assert economics.break_even(original, commercial=True, incomplete=True)["additional_revenue"] is None
    lighter = economics.operating_result({"costs": costs, "total_cost": 5100, "profit": 4900, "revenue": 10000,
                                           "non_shipment_revenue": 0}, terms=owned | {"allocation_rate": 0}, block_min=60)
    freight = [{"weight_lbs":4000, "sector_revenue":{"amount_cents":750000}},
               {"weight_lbs":2000, "sector_revenue":{"amount_cents":250000}}]
    assert economics.break_even(lighter, commercial=True, shipments=freight, room=20000)["payload_lbs"] == 4000
    assert economics.break_even(lighter, commercial=True, shipments=freight, room=3000)["payload_lbs"] is None
    fuel = blend(6700, 2000, 13400, 4)
    assert fuel["uplift_lbs"] == 6700 and fuel["uplift_value_usd"] == 4000
    repriced = economics.with_inventory_fuel(original, {"method":"weighted_average", "recognized_expense_usd": 3000})
    assert repriced["direct_contribution"] == 5900 and repriced["fully_allocated_profit"] == -600


def test_prospective_release_rollback_and_ledger():
    import app as A
    import auth
    import cargo_revenue
    import company
    import economics
    import finance_reporting
    from finance_periods import Period
    import fleet_economics
    import fleet_market
    import otto
    import system_flights
    from flightgen import fly
    from tracker import FlightRecorder

    owner = A.app.test_client()
    assert owner.get(PATH).status_code in (401, 403)
    json_ok(owner.post("/api/auth/setup", json={"password": PASSWORD}))
    json_ok(owner.post("/api/settings", json={"enforce_ranks": False, "enforce_airframes": True,
        "enforce_pilot_location": False, "require_type_ratings": False, "cargo_orders_enabled": True}))
    n = int(time.time())
    owned, leased = stock(A, 2, now=n, weight_lbs=6000)
    human_tail, = stock(A, 1, now=n, destination="EDDP", weight_lbs=6000)
    with A.db() as con:
        con.execute("UPDATE airframes SET ownership='owned' WHERE reg=?", (owned[0],))
        con.execute("UPDATE airframes SET ownership='owned' WHERE reg=?", (human_tail[0],))
        con.execute("UPDATE airframes SET ownership='leased',lease_rate=50000,next_payment=? WHERE reg=?", (n, leased[0]))
        cargo_revenue.remember(con, cargo_revenue.frozen_terms(human_tail[1], human_tail[2], "tariff", "VHHH", "EDDP",
            A._airport_nm("VHHH", "EDDP"), 60, 2500, 6000, 15_000_000, "native_order"))
        con.execute("INSERT INTO pilots(id,name,status) VALUES ('PAC0311','Fleet Manager','Active')")
        company.assign(con, "PAC0311", "fleet_mgr")
        company.post(con, "aircraft_purchase", -100000, "Synthetic capitalization", owned[0], None, n)
    auth._set_password("PAC0311", PASSWORD)
    manager = A.app.test_client()
    json_ok(manager.post("/api/auth/login", json={"pilot_id":"PAC0311","password":PASSWORD}))
    assert json_ok(manager.get(PATH))["revision"] == 0
    assert manager.post(PATH, json={"action":"reference", "apply":True, "revision":0}).status_code == 403
    activation = {"revision":0, "action":"reference", "code":"B77F", "reason":"Synthetic acceptance", "accept_coverage":True}
    assert owner.post(PATH, json={**activation, "apply":True, "preview":"stale"}).status_code == 409
    before = json_ok(owner.get(PATH))
    assert before["edition"] is None
    policy_token = policy(owner, True, 10)
    flight_id, _, review = submit(owner, policy_token, dispatch_body("PAC7001", owned))
    assert review["aircraft_allocation"] is None
    activated = change(owner, activation)
    assert len(activated["changes"]) == len(A._BASE_FLEET)
    assert activated["after"]["options"]["leased"]["allocation_rate"] > activated["after"]["options"]["owned"]["allocation_rate"]
    human_body = {"mission_id":"PAC6004", "aircraft":"B77F", "airframe":human_tail[0],
                  "cargo_transfer_ids":[human_tail[1]]}
    booked = json_ok(owner.post("/api/booking", json=human_body))
    assert booked["operating_terms"]["revision"] == activated["revision"]
    human = json_ok(owner.post("/api/economics/estimate", json=human_body))
    assert human["aircraft_allocation"] > 0 and "ownership" not in human["costs"]
    specialist, = stock(A, 1, now=n, origin="KLAX", destination="KCVG", aircraft="A332F", weight_lbs=6000)
    with A.db() as con:
        con.execute("UPDATE airframes SET ownership='owned' WHERE reg=?", (specialist[0],))
        freight_kg = 6000 / economics.volume.LB_PER_KG
        cargo_revenue.remember(con, cargo_revenue.frozen_terms(
            specialist[1], specialist[2], "tariff", "KLAX", "KCVG", A._airport_nm("KLAX", "KCVG"),
            2, freight_kg, 6000, round(200 * freight_kg), "native_order"))
    load = {"network":"positioning", "registration":specialist[0], "destination":"KCVG",
            "loading_mode":"commercial", "cargo_ids":[specialist[1]]}
    itinerary = json_ok(owner.post("/api/staff/otto/plan", json={**load, "action":"route"},
                                  headers={"X-Otto-Confirmation":policy_token}))
    _, special_review = submit(owner, policy_token, {**load, "route_token":itinerary["token"]}, commit=False)
    assert special_review["pricing"] == "Shipment terms"
    assert special_review["break_even"]["fully_allocated_profit"] == special_review["profit"] - special_review["aircraft_allocation"]
    assert special_review["break_even"]["additional_revenue"] > 0 and special_review["break_even"]["payload_lbs"] is None
    tail = next(f for f in json_ok(manager.get("/api/staff/airframes"))["airframes"] if f["reg"] == leased[0])
    override = {"action":"tail", "reg":tail["reg"], "asset_id":tail["asset_id"], "rate":5123,
                "revision":activated["revision"], "reason":"Synthetic dry agreement"}
    assert manager.post(PATH, json=override).status_code == 400
    overridden = change(manager, override, TAIL)
    assert overridden["after"]["options"]["leased"]["allocation_rate"] == 5123
    assert manager.post(TAIL, json=override).status_code == 409
    second, release, reviewed = submit(owner, policy_token, dispatch_body("PAC7001", leased))
    assert reviewed["aircraft_allocation"] > 0
    assert reviewed["break_even"]["revenue_required"] == reviewed["cost"] + reviewed["aircraft_allocation"]
    if reviewed["break_even"]["fully_allocated_profit"] is not None:
        assert reviewed["break_even"]["direct_contribution"] == reviewed["profit"]
        assert reviewed["break_even"]["fully_allocated_profit"] == reviewed["profit"] - reviewed["aircraft_allocation"]

    with A.db() as con:
        detail = json.loads(con.execute("SELECT detail FROM otto_flights WHERE id=?", (second,)).fetchone()[0])
        terms = detail["booking"]["operating_terms"]
        reconstructed = economics.flight_economics(detail["report"], detail["booking"], A.FLEET,
                                                   A.economic_rules(A.settings()), detail["distance_nm"])
        assert reconstructed["costs"] == reviewed["costs"]
        assert reconstructed["direct_contribution"] == reviewed["profit"]
        assert reconstructed["fully_allocated_profit"] == reviewed["profit"] - reviewed["aircraft_allocation"]
        ferry = system_flights.estimate_reposition("B77F", A.FLEET["B77F"], 750, {}, ownership="leased", terms=terms)
        assert ferry["aircraft_allocation"] == economics.aircraft_allocation(terms, ferry["block_min"])
        assert "ownership" not in ferry["costs"]
        fleet_market.tick(con, lambda *_: None, now=n + 1)
        fleet_market.tick(con, lambda *_: None, now=n + 1)
    fresh = subprocess.check_output([sys.executable, "-c",
        "import app,fleet_economics; print(fleet_economics.current(app.db())[0])"], cwd=A.Path(A.__file__).parent, text=True)
    assert int(fresh.splitlines()[-1]) == overridden["revision"]
    change(owner, {"action":"restore", "target":0, "revision":overridden["revision"], "reason":"Synthetic rollback"})
    assert json_ok(owner.get(PATH))["edition"] is None
    assert json_ok(owner.post("/api/economics/estimate", json=human_body))["aircraft_allocation"] == human["aircraft_allocation"]
    assert json_ok(owner.post("/api/staff/otto/dispatch", headers={"X-Otto-Confirmation":policy_token}, json=release))["id"] == second

    with closing(A.db()) as con, con:
        for identity in (flight_id, second):
            for expected in ("Committed","Enroute","Settling"):
                row = con.execute("SELECT * FROM otto_flights WHERE id=?", (identity,)).fetchone()
                assert row["status"] == expected
                otto.transition(con, row, row["next_at"])
        rows = con.execute("SELECT settlement FROM otto_flights WHERE id IN (?,?) ORDER BY id", (flight_id, second)).fetchall()
        amounts = [json.loads(r["settlement"]) for r in rows]
        assert sum("aircraft_allocation" in row for row in amounts) == 1
        assert next(x for x in amounts if "aircraft_allocation" in x)["aircraft_allocation"] == reviewed["aircraft_allocation"]
        assert con.execute("SELECT COUNT(*) FROM company_ledger WHERE kind='lease'").fetchone()[0] == 1
        assert con.execute("SELECT COUNT(*) FROM wallet WHERE kind IN ('flight_pay','profit_share')").fetchone()[0] == 0
        start = datetime.fromtimestamp(n - 100, timezone.utc)
        end = start + timedelta(days=3)
        period = Period(start, end, end, "Isolated FIN-03")
        statement = finance_reporting.summary(con, period, None, 10_000_000, end.timestamp())
        assert statement["treasury"]["bridge_difference"] == 0
        ledger = {row["kind"]: row["amount"] for row in statement["company_ledger"]}
        assert ledger["aircraft_purchase"] == -100000 and ledger["lease"] == -50000
        assert ledger.keys() <= {"aircraft_purchase", "lease", "insurance", "hub_station"}, ledger
        assert statement["treasury"]["period_movement"] == sum(x["profit"] for x in amounts) + sum(ledger.values())
        assert statement["metrics"]["allocation_covered"] == 1
        assert statement["metrics"]["expense_basis"] == "mixed"
        assert statement["metrics"]["fin03_flights"] == statement["metrics"]["legacy_flights"] == 1
        comparison = finance_reporting.changes(statement["metrics"], {**statement["metrics"], "expense_basis":"legacy"})
        assert "operating_margin" not in comparison and "treasury_movement" in comparison
        assert statement["metrics"]["aircraft_allocation"] == reviewed["aircraft_allocation"]
        assert fleet_economics.current(con)[1]["edition"] is None

    # Finish the human flight under the frozen terms after the policy was rolled back.
    dep, arr = (booked["mission"][key]["icao"] for key in ("origin", "destination"))
    runways = json.loads((A.Path(A.__file__).parent / "data" / "runways.json").read_text())
    acars = {"source":"MSFS", "requested_at":booked["requested_at"]}
    paperwork = json_ok(owner.get("/api/dispatch"))
    json_ok(owner.post("/api/dispatch/sign", json={"requested_at":paperwork["requested_at"], "revision":paperwork["revision"],
                                                 "reviewed":True, "notoc":True}))
    json_ok(owner.post("/api/acars/app/start", json=acars))
    recorder = FlightRecorder(booked)
    for sample in fly(dep, runways[dep][0][0], arr, runways[arr][0][0], zfw=round(A.FLEET["B77F"]["mtow_lbs"]*.55)):
        recorder.update(sample)
    json_ok(owner.post("/api/acars/app/complete", json={**acars, "record":recorder.export()}))
    report = json_ok(owner.post("/api/pirep", json={}))
    review_url = f"/api/staff/reviews/{report['id']}"
    for action in ("accept", "reject", "accept", "accept"):
        json_ok(owner.post(review_url, json={"action":action, "keep_cargo":True, "note":"Synthetic FIN-03 review"}))
        with closing(A.db()) as con:
            row = con.execute("SELECT detail,review_status FROM pireps WHERE id=?", (report["id"],)).fetchone()
            settled = json.loads(row["detail"])["economics"]
            assert settled["operating_terms"]["revision"] == activated["revision"]
            share = con.execute("SELECT SUM(amount) FROM wallet WHERE kind='profit_share' AND pirep_id=?", (report["id"],)).fetchone()[0]
            if action == "reject":
                assert row["review_status"] == "Rejected" and not share
            else:
                assert row["review_status"] == "Accepted" and settled["fully_allocated_profit"] > 0
                assert share == A.va.flight_pay(100, "Captain", settled["fully_allocated_profit"])["profit_share"]


def test_reviewed_financial_sensitivities():
    import economics
    b777 = economics.expense_view({"total_cost":136867, "revenue":152932, "aircraft_allocation":32130}, 612)
    assert (b777["direct_contribution"], b777["fully_allocated_expenses"], b777["fully_allocated_contribution"]) == (16065, 168997, -16065)
    sectors = [economics.expense_view({"total_cost":cost, "revenue":0, "aircraft_allocation":allocation}, minute)
               for cost, allocation, minute in ((95633,4850,388), (47917,2425,194))]
    itinerary = economics.combined_expense_view(sectors, 582)
    assert (itinerary["direct_expenses"], itinerary["aircraft_allocation"], itinerary["fully_allocated_expenses"]) == (143550,7275,150825)
    partial = economics.expense_view({"total_cost":1000, "revenue":0, "aircraft_allocation":50}, 60, incomplete=True)
    assert partial["recognized_revenue"] == 0 and partial["fully_allocated_contribution"] is None
    assert economics.combined_expense_view([b777, partial], 672)["fully_allocated_contribution"] is None
