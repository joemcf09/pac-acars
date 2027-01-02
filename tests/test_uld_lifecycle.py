"""Matched MD-11F cargo, aircraft loading, and financial lifecycle evidence."""

from contextlib import closing
from copy import deepcopy
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from otto_fixtures import dispatch_body, policy, simbrief_document, stock, submit
from test_otto_loadsheet import enable_unified_cargo
from test_soc_operations import setup
from test_staff_schedules import URL, json_ok
from tools.uld_packing_comparison import fixture, packing


FREIGHT = 83_220
TARE = 3_180
LOADED = FREIGHT + TARE
AIRCRAFT = "MD11F"
ROUTE = "PAC7003"


def station_stock(app, now, final="PANC", equipment=False, controlled=False):
    items = fixture()
    if equipment:
        items = items[:1]
    for item in items:
        item["destination"] = final
        item["data"]["destination"] = {"icao": final}
        if final != "PANC":
            item["data"]["organic_export_path"] = ["PANC", final]
        if controlled:
            import shipments
            import uld_compatibility as compatibility

            data = item["data"]
            data.update(shc=["CRT"], handling=[shipments.HANDLING["CRT"]], **{compatibility.EVIDENCE: dict(
                version=compatibility.VERSION, source="pac_reviewed_evidence", temperature_profile="room",
                required_c=[15, 25], packaging="validated_room_carton", active=False, refrigerant="none")})
            for unit in data["unit_details"]:
                unit["shc"] = ["CRT"]
    return stock_items(app, now, items, AIRCRAFT, equipment=equipment)


def stock_items(app, now, items, aircraft, *, equipment=False):
    import cargo_revenue
    import cargo_tariffs

    records = [stock(app, 1, now=now, origin=item["origin"], destination=item["destination"], aircraft=aircraft)[0]
               for item in items]
    total_cents = 0
    kilograms = []
    with closing(app.db()) as con, con:
        for index, (item, (_, sid, awb)) in enumerate(zip(items, records, strict=True)):
            origin, final = item["origin"], item["destination"]
            data = deepcopy(item["data"])
            data.update(awb=awb, shipment_id=sid, destination={"icao": final}, order=True, deadline=now + 14 * 86400 + index)
            for source in data["unit_details"]:
                source["awb"] = awb
            if equipment:
                data.update(non_commercial=True, packaging_state="equipment")
                cargo_tariffs.freeze(con, data, origin, final, revised=False)
            else:
                kg = cargo_revenue.chargeable_kg(data, {})
                distance = app._airport_nm(origin, final)
                rate = cargo_revenue.service_tariff(data["service"], distance)
                cents = round(kg * rate * 100)
                terms = cargo_revenue.frozen_terms(sid, sid, "tariff", origin, final, distance, rate, kg,
                                                    data["weight_lbs"], cents, "native_order")
                cargo_revenue.remember(con, terms)
                data["awb_doc"].update(chg_kg=kg, rate=rate, freight=cents / 100, total=cents / 100)
                total_cents += cents
                kilograms.append(kg)
            con.execute("""UPDATE cargo_shipments SET data=?,pieces=?,gross_weight_lbs=?,chargeable_weight_kg=?
                WHERE id=?""", (json.dumps(data), data["pieces"], data["weight_lbs"], data["awb_doc"]["chg_kg"], sid))
            con.execute("UPDATE cargo_movements SET details=? WHERE shipment_id=?",
                        (json.dumps({"deadline": data["deadline"]}), sid))
    return records, total_cents, sum(kilograms)


def ofp(app, frame, payload, now, *, kilograms=False):
    from sim_sources import KG_TO_LB, gc_interpolate

    mission = app.ROUTES[ROUTE]
    dep, arr = mission["origin"], mission["destination"]
    fix = gc_interpolate(dep["lat"], dep["lon"], arr["lat"], arr["lon"], .5)
    doc = simbrief_document(app, ROUTE, frame, AIRCRAFT, payload, now, points=[fix])
    if kilograms:
        doc["params"]["units"] = "kgs"
        for section in ("weights", "fuel"):
            doc[section] = {key: f"{value / KG_TO_LB:.6f}" for key, value in doc[section].items()}
    return doc


def verify_awbs(con, records, operation, total_cents, *, final="PANC"):
    import cargo_revenue

    recognized = 0
    kilograms = 0
    for _, sid, awb in records:
        entry = cargo_revenue.diagnostic(con, sid)
        assert (entry["awb"], entry["station"], entry["status"]) == (awb, final, "DELIVERED")
        assert entry["remaining_cents"] == 0
        assert entry["recognized_cents"] == entry["terms"]["maximum_cents"]
        assert [effect["operation"] for effect in entry["effects"]] == [operation]
        recognized += entry["recognized_cents"]
        kilograms += entry["terms"]["chargeable_kg"]
    assert recognized == total_cents
    return kilograms


def human(app, staff, pilot, records, mode, now, total_cents, kilograms):
    import analysis
    import va
    from flightgen import fly
    from tracker import FlightRecorder

    frame = records[0][0]
    body = dict(mission_id=ROUTE, aircraft=AIRCRAFT, airframe=frame, cargo_transfer_ids=[r[1] for r in records])
    expected = LOADED if mode == "combined" else FREIGHT
    sheet = json_ok(pilot.post("/api/plan/loadsheet", json=body))
    assert sheet["totals"]["weight_lbs"] == FREIGHT
    assert sheet["loadsheet"]["payload"] == expected
    parsed = app.parse_ofp(ofp(app, frame, expected, now, kilograms=mode == "combined"))
    if mode == "combined":
        assert len(sheet["positions"]) == 12
        assert all("Controlled room temperature" in unit["compatibility_group"] for unit in sheet["positions"])
        net_only = app.parse_ofp(ofp(app, frame, FREIGHT, now))
        refusal = pilot.post("/api/booking", json=dict(body, ofp=net_only))
        assert refusal.status_code == 409 and "ULD equipment" in refusal.json["error"]
    booking = json_ok(pilot.post("/api/booking", json=dict(body, ofp=parsed)))
    assert booking["dispatch"]["weights"]["payload_lbs"] == booking["ofp"]["payload_lbs"] == expected
    acars = None
    for platform in ("", "?platform=linux-x86_64"):
        acars = json_ok(pilot.get("/api/acars/app/hello" + platform))["booking"]
        assert acars["mission"]["payload_lbs"] == expected
        assert sum(u["weight_lbs"] for u in acars["dispatch"]["positions"]) == expected
        assert acars["dispatch"]["totals"]["weight_lbs"] == FREIGHT
        if mode == "combined":
            assert sum(u["net_weight_lbs"] for u in acars["dispatch"]["positions"]) == FREIGHT
            assert acars["cargo_weights"] == dict(net_freight_lbs=FREIGHT, uld_tare_lbs=TARE,
                                                  loaded_payload_lbs=LOADED, chargeable_kg=pytest.approx(kilograms))
        else:
            assert "cargo_weights" not in acars
    recorder = FlightRecorder(acars)
    if mode == "combined":
        check = FlightRecorder(acars)
        no_tare = SimpleNamespace(weight_lbs=parsed["tow_lbs"] - TARE, fuel_lbs=parsed["tow_lbs"] - parsed["zfw_lbs"])
        for offset in (0, 31):
            check._weight_check(no_tare, now + offset, "PREFLIGHT")
        assert check.weight_alarm["kind"] == "uld_tare"
        test_loaded = SimpleNamespace(weight_lbs=parsed["tow_lbs"], fuel_lbs=parsed["tow_lbs"] - parsed["zfw_lbs"])
        check._weight_check(test_loaded, now + 32, "PREFLIGHT")
        assert check.weight_alarm is None
        assert check.messages[-1]["text"] == "PAC LOAD CONTROL  Weight check passed"
    json_ok(pilot.post("/api/acars/app/start", json=dict(source="MSFS", requested_at=booking["requested_at"])))
    runways = analysis.runways(app.DATA)
    for sample in fly("RKSI", runways["RKSI"][0][0], "PANC", runways["PANC"][0][0], t0=now,
                      zfw=parsed["zfw_lbs"], fuel0=parsed["block_fuel_lbs"], burn_pph=12_000):
        recorder.update(sample)
    result = json_ok(pilot.post("/api/acars/app/complete", json=dict(source="MSFS", record=recorder.export(),
                                                                   requested_at=booking["requested_at"])))
    assert result["draft"]["loaded_lbs"] == expected
    assert result["draft"]["landing_weight_lbs"] == round(recorder.weights["landing"])
    if mode == "combined":
        assert result["draft"]["cargo_weights"] == acars["cargo_weights"]
        assert result["draft"]["load_factors"]["payload_lbs"] == LOADED
        assert result["draft"]["load_factors"]["net_freight_lbs"] == FREIGHT
    filed = json_ok(pilot.post("/api/pirep", json={}))
    if filed["review_status"] == "Pending":
        json_ok(staff.post(f"/api/staff/reviews/{filed['id']}", json=dict(action="accept")))
    assert filed["payload_lbs"] == FREIGHT
    with closing(app.db()) as con:
        row = con.execute("SELECT * FROM pireps WHERE id=?", (filed["id"],)).fetchone()
        assert row["review_status"] == "Accepted" and row["payload_lbs"] == FREIGHT
        assert verify_awbs(con, records, f"PIREP:{filed['id']}", total_cents) == pytest.approx(kilograms)
        detail = json.loads(row["detail"])
        assert detail["loaded_lbs"] == expected
        ledger = {entry["kind"]: entry["amount"] for entry in con.execute(
            "SELECT kind, SUM(amount) amount FROM wallet WHERE pirep_id=? GROUP BY kind", (filed["id"],))}
        basis = app.economics.profit_share_basis(detail["economics"], row["profit"])
        pay = va.flight_pay(row["block_min"], detail["pilot_rank"], basis)
        assert pay["profit_share"] > 0
        assert ledger["flight_pay"] == pay["flight_pay"]
        assert ledger["profit_share"] == pay["profit_share"] == detail["pay"]["profit_share"]
        assert sum(ledger.values()) == pytest.approx(detail["pay"]["total"])
        assert row["revenue"] == round(total_cents/100)
        evidence = dict(revenue=row["revenue"], recognized_awb_cents=total_cents,
                        costs=detail["economics"]["costs"], contribution=row["profit"],
                        freight_lbs=row["payload_lbs"], chargeable_kg=kilograms, pay=ledger, pay_total=detail["pay"]["total"])
    assert va.pay_pirep(filed["id"]) is None
    return evidence


def otto_flight(app, staff, records, mode, clock, headers, total_cents, kilograms, *, equipment=False):
    import otto

    now = clock.return_value
    frame = records[0][0]
    gross = LOADED if mode == "combined" else FREIGHT
    body = dict(dispatch_body(ROUTE, records[0]), cargo_ids=[r[1] for r in records])
    if equipment:
        preview = json_ok(staff.post("/api/staff/otto/loadsheet", json=body, headers=headers))
        gross = preview["loadsheet"]["totals"]["loaded_payload_lbs"]
    else:
        generated = json_ok(staff.post("/api/staff/otto/plan", headers=headers, json=dict(body, action="generate")))
        assert float(generated["params"]["cargo"]) * 1000 == gross
        if mode == "combined":
            reject = staff.post("/api/staff/otto/plan", headers=headers, json=dict(body, action="import",
                raw=json.dumps(ofp(app, frame, FREIGHT, now))))
            assert reject.status_code == 409 and "payload" in reject.json["error"].lower()
        imported = json_ok(staff.post("/api/staff/otto/plan", headers=headers, json=dict(body, action="import",
            raw=json.dumps(ofp(app, frame, gross, now, kilograms=mode == "combined")))))
        body.update(planning_method="simbrief", plan_token=imported["plan_token"])
    flight, _, review = submit(staff, headers["X-Otto-Confirmation"], body)
    assert review["loadsheet"]["figures"]["payload"] == gross
    if mode == "combined":
        weights = review["loadsheet"]["cargo_weights"]
        assert weights["loaded_payload_lbs"] == gross
        assert weights["chargeable_kg"] == pytest.approx(kilograms)
    clock.return_value = review["planned_out"] + 1
    otto.advance(app.db, app.app.logger, clock=clock)
    clock.return_value = review["planned_in"] + 1
    otto.advance(app.db, app.app.logger, clock=clock)
    assert otto.advance(app.db, app.app.logger, clock=clock) == (0, 0)
    with closing(app.db()) as con:
        row = con.execute("SELECT * FROM otto_flights WHERE id=?", (flight,)).fetchone()
        assert row["status"] == "Completed"
        charged = verify_awbs(con, records, f"OTTO:{flight}", total_cents)
        if not equipment:
            assert row["payload_lbs"] == FREIGHT and charged == pytest.approx(kilograms)
        assert row["revenue"] == round(total_cents/100)
        assert not con.execute("SELECT * FROM wallet WHERE pirep_id IS NULL").fetchall()
        settlement = json.loads(row["settlement"])
        return dict(revenue=row["revenue"], recognized_awb_cents=total_cents,
                    costs=settlement["costs"], contribution=row["revenue"]-row["cost"],
                    freight_lbs=row["payload_lbs"], chargeable_kg=kilograms)


def publish_through_rotation(app, staff, day):
    import schedules

    date = day.isoformat()
    headers = {"X-Schedule-CSRF": json_ok(staff.get(URL + "/workspace"))["csrf"]}
    services = []
    for index, route in enumerate((ROUTE, "PAC7008")):
        source = app.ROUTES[route]
        legs = [dict(route=route, origin=source["origin"]["icao"], destination=source["destination"]["icao"],
                     block=source["target_block_min"], types=[AIRCRAFT])]
        terms = dict(name=source["title"], namespace="SOC", basis="utc", start=date,
                     scheduling_model="basic", aircraft_assignment="restricted", legs=legs, numbers={"basic":5900+index})
        services.append(json_ok(staff.post(URL + "/drafts", json=dict(terms=terms), headers=headers), 201))
    draft = dict(selection=services, effective=date)
    preview = json_ok(staff.post(URL + "/publication-preview", json=draft, headers=headers))
    json_ok(staff.post(URL + "/publish", json=dict(draft, token=preview["token"]), headers=headers))
    with closing(app.db()) as con, con:
        con.execute("UPDATE soc_operating_mode SET mode='soc',changed_at=?", (schedules.today(app.time.time()).toordinal(),))
    terms = dict(name="MD-11F fixture via Anchorage", start=date, end=date, weekdays=[day.weekday()], aircraft=AIRCRAFT, tail="",
                 legs=[dict(service=services[0]["id"], leg=1, offset=0, turn=0, stop="technical"),
                       dict(service=services[1]["id"], leg=1, offset=0, turn=90, stop="commercial")])
    endpoint = URL + "/rotation"
    saved = json_ok(staff.post(endpoint, headers=headers, json=dict(action="save", operational=True, terms=terms)))
    published = json_ok(staff.post(endpoint, headers=headers, json=dict(action="publish", terms=terms,
                                                                         id=saved["id"], version=saved["version"])))
    return f"{published['id']}:{day}"


def through(app, staff, records, rotation, clock, headers, cents, kilograms):
    import cargo_revenue
    import otto

    body = dict(rotation=rotation, registration=records[0][0], planning_method="auto", confirmed=True, request_key="md11-uld")
    path = "/api/staff/otto/rotations"
    review = json_ok(staff.post(path, headers=headers, json=dict(body, action="review")))
    sheet = review["release"]["loadsheet"]
    assert sheet["totals"]["loaded_payload_lbs"] == LOADED
    assert sheet["commercial_unload"] == "KCVG"
    assert all("Controlled room temperature" in unit["compatibility_group"] for unit in sheet["positions"])
    json_ok(staff.post(path, headers=headers, json=dict(body, action="dispatch", review=review["review"])))
    otto.advance(app.db, app.app.logger, clock=clock, context=vars(app))

    def flight():
        with closing(app.db()) as con:
            return dict(con.execute("""SELECT f.* FROM otto_rotation_dispatch r JOIN otto_flights f ON r.flight=f.id
                WHERE r.instance=?""", (rotation,)).fetchone())

    first = flight()
    clock.return_value = first["in_at"] + 1
    otto.advance(app.db, app.app.logger, clock=clock, context=vars(app))
    with closing(app.db()) as con:
        next_at = con.execute("SELECT next_at FROM otto_rotation_dispatch WHERE instance=?", (rotation,)).fetchone()[0]
        assert all(cargo_revenue.diagnostic(con, sid)["recognized_cents"] == 0 for _, sid, _ in records)
    clock.return_value = next_at
    otto.advance(app.db, app.app.logger, clock=clock, context=vars(app))
    onward = flight()
    assert onward["id"] != first["id"]
    prior, later = [json.loads(row["detail"])["booking"]["dispatch"] for row in (first, onward)]
    assert later["retained_buildup"] and prior["positions"] == later["positions"]
    assert onward["payload_lbs"] == first["payload_lbs"] == FREIGHT
    assert prior["weights"]["payload_lbs"] == later["weights"]["payload_lbs"] == LOADED
    clock.return_value = onward["in_at"] + 1
    otto.advance(app.db, app.app.logger, clock=clock, context=vars(app))
    assert otto.advance(app.db, app.app.logger, clock=clock, context=vars(app)) == (0, 0)
    with closing(app.db()) as con:
        assert verify_awbs(con, records, f"OTTO:{onward['id']}", cents, final="KCVG") == pytest.approx(kilograms)
        rows = [con.execute("SELECT status,revenue,cost FROM otto_flights WHERE id=?", (item["id"],)).fetchone()
                for item in (first, onward)]
        assert [row["status"] for row in rows] == ["Completed", "Completed"]
        assert [row["revenue"] for row in rows] == [0, round(cents/100)]
        return [dict(row, recognized_awb_cents=recognized, freight_lbs=FREIGHT, loaded_payload_lbs=LOADED)
                for row, recognized in zip(rows, (0, cents), strict=True)]


def test_legacy_and_consolidated_md11_lifecycle():
    import app
    import finance_reporting
    from finance_periods import Period

    now = int(datetime.now(timezone.utc).timestamp())
    with patch.object(app.time, "time", return_value=now) as clock:
        staff, pilot, *_ = setup(app, enforce_airframes=True, volumetric_loading=True)
        enable_unified_cargo(staff)
        headers = {"X-Otto-Confirmation": policy(staff, True, 20)}
        results = {}
        for mode in ("baseline", "combined"):
            with packing(mode):
                records, cents, kg = station_stock(app, clock.return_value, controlled=mode == "combined")
                human_result = human(app, staff, pilot, records, mode, clock.return_value, cents, kg)
                clock.return_value += 2
                records, cents, kg = station_stock(app, clock.return_value, controlled=mode == "combined")
                otto_result = otto_flight(app, staff, records, mode, clock, headers, cents, kg)
                results[mode] = dict(human=human_result, otto=otto_result)
                clock.return_value += 2
        assert results["baseline"] == results["combined"]
        with packing("combined"):
            records, cents, kg = station_stock(app, clock.return_value, equipment=True)
            equipment = otto_flight(app, staff, records, "combined", clock, headers, cents, kg, equipment=True)
            assert equipment["revenue"] == 0
            clock.return_value += 2
            day = datetime.fromtimestamp(clock.return_value, timezone.utc).date()
            rotation = publish_through_rotation(app, staff, day)
            records, cents, kg = station_stock(app, clock.return_value, final="KCVG", controlled=True)
            sectors = through(app, staff, records, rotation, clock, headers, cents, kg)

        end = clock.return_value + 100
        start_at = datetime.fromtimestamp(now - 60, timezone.utc)
        end_at = datetime.fromtimestamp(end, timezone.utc)
        period = Period(start_at, end_at, end_at, "ULD fixture")
        with closing(app.db()) as con:
            finance = finance_reporting.summary(con, period, None, 100_000_000, end)
            treasury = finance["treasury"]
            assert treasury["bridge_difference"] == 0
            assert treasury["period_movement"] == pytest.approx(
                2 * (results["combined"]["human"]["contribution"] - results["combined"]["human"]["pay"]["profit_share"]
                     + results["combined"]["otto"]["contribution"]) + equipment["contribution"]
                     + sum(row["revenue"]-row["cost"] for row in sectors))
            freight = finance_reporting.grouped(con, period, {}, group="route", cargo=True)
            ledger = [row for row in freight["rows"] if row["key"] == "RKSI/PANC"][0]
            assert ledger["cargo_lbs"] == 5 * FREIGHT + equipment["freight_lbs"]
            net = con.execute("SELECT SUM(payload_lbs) FROM pireps WHERE review_status='Accepted'").fetchone()[0]
            assert net == 2 * FREIGHT
        career = app.va.stats("PAC0002")
        assert career["totals"]["cargo_lbs"] == 2 * FREIGHT
        assert career["records"]["heaviest_load"]["value"] == FREIGHT
        if output := os.environ.get("PAC_ULD_LIFECYCLE_REPORT"):
            Path(output).write_text(json.dumps(dict(freight_lbs=FREIGHT, uld_tare_lbs=TARE, loaded_lbs=LOADED,
                results=results, equipment=equipment, technical_sectors=sectors, treasury=treasury),
                indent=2, sort_keys=True) + "\n")
