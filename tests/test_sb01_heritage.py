"""Verify OFP, ACARS and actual tail settlement for each configured Heritage substitution."""
from contextlib import closing
import json
import time
from types import SimpleNamespace
from xml.etree import ElementTree as ET

import pytest

import app
from flightgen import fly
from otto_fixtures import stock
from sb01_heritage_fixtures import configure_heritage, heritage_ofps
from test_sb01_weights import xml
from test_soc_operations import setup
from test_staff_schedules import json_ok
from tracker import FlightRecorder


def airframe(reg):
    with closing(app.db()) as con:
        return dict(con.execute("SELECT * FROM airframes WHERE reg=?", (reg,)).fetchone())


def test_heritage_operating_aircraft_and_assigned_tail(monkeypatch):
    staff, pilot, other, *_ = setup(app, enforce_airframes=True, volumetric_loading=True)
    mission, cases = configure_heritage(app, staff, monkeypatch)
    classic, modern, reg = cases[0]
    json_ok(staff.post("/api/settings", json={"require_type_ratings": True}))
    restricted = other.post("/api/booking", json=dict(mission_id=mission["id"], aircraft=classic, airframe=reg))
    assert restricted.status_code == 400 and app.va.rating_family(modern) in restricted.json["error"]
    assert airframe(reg)["status"] == "Available"
    json_ok(staff.post("/api/settings", json={"require_type_ratings": False}))
    dep, arr = mission["origin"]["icao"], mission["destination"]["icao"]
    runways = app.analysis.runways(app.RESOURCE_DATA)
    for classic, modern, reg in cases:
        context = dict(mission_id=mission["id"], aircraft=classic, airframe=reg, cargo_transfer_ids=[])
        ac = app.FLEET[classic]
        before = airframe(reg)
        assert app.wet_lease_airframe(classic, reg) == (modern == "B744F")
        sheet = json_ok(pilot.post("/api/plan/loadsheet", json=context))
        assert sheet["aircraft"] == classic and sheet["tail"] == reg
        deck = app.dispatch.deck_layout(classic, ac["max_payload_lbs"])
        assert sheet["deck"] == {key: deck[key] for key in ("main", "lower", "uld", "luld", "cap", "lcap")}
        assert sheet["limits"]["mtow"] == ac["mtow_lbs"]
        assert sheet["position_limits"] == (app.wb.position_limits_lbs(classic) or {})
        assert all(p["weight_lbs"] <= app.dispatch.sim_cap(
            classic, p["pos"], deck["lcap"] if p["pos"] in deck["lower"] else deck["cap"]) for p in sheet["positions"])
        payload = sheet["loadsheet"]["payload"]
        lbs, kg = heritage_ofps(app, mission, classic, reg, payload)
        reviewed = dict(context, manifest_seed=sheet["seed"], load_revision=sheet["load_revision"])
        monkeypatch.setattr(app, "fetch_simbrief_ofp_id", lambda _: app.xml_to_obj(ET.fromstring(xml(lbs))))
        monkeypatch.setattr(app, "fetch_simbrief", lambda _: kg)
        generated = json_ok(pilot.post("/api/ofp/import", json=dict(reviewed, ofp_id="generated")))
        fetched = json_ok(pilot.post("/api/ofp/import", json=reviewed))
        assert generated["aircraft"] == fetched["aircraft"] == classic
        assert not generated["errors"] and not fetched["errors"], (classic, modern, generated["errors"], fetched["errors"])
        planned, imported = generated["ofp"], fetched["ofp"]
        assert (planned["source_units"], imported["source_units"], planned["units"], imported["units"]) == (
            "lbs", "kgs", "lbs", "lbs")
        for key in ("payload_lbs", "zfw_lbs", "tow_lbs", "ldw_lbs", "block_fuel_lbs", "trip_fuel_lbs"):
            assert abs(planned[key] - imported[key]) <= 1, (classic, modern, key)

        wrong, _ = heritage_ofps(app, mission, modern, reg, payload)
        monkeypatch.setattr(app, "fetch_simbrief", lambda _: wrong)
        for selection in (context, reviewed):
            refusal = json_ok(pilot.post("/api/ofp/import", json=selection))
            assert refusal["aircraft"] == classic and "you selected" in refusal["errors"][0]
        # Booking also rejects a modern profile declared in an incomplete plan.
        saved = pilot.post("/api/booking", json=dict(reviewed, ofp=dict(aircraft_icao=wrong["aircraft"]["icaocode"])))
        assert saved.status_code == 400 and "you selected" in saved.json["error"]
        assert airframe(reg)["status"] == "Available"

        booking = json_ok(pilot.post("/api/booking", json=dict(reviewed, ofp=imported, zone_ack=True)))
        assert booking["aircraft"] == classic and booking["heritage"]["tail_type"] == modern
        assert booking["airframe"] == reg and airframe(reg)["status"] == "Booked"
        assert (booking["operating_terms"]["ownership"] == "wet_lease") == (modern == "B744F")
        blocked = other.post("/api/booking", json=dict(mission_id=mission["id"], aircraft=modern, airframe=reg))
        assert blocked.status_code in (400, 409) and "booked" in blocked.json["error"].lower()
        assert booking["dispatch"]["aircraft"] == classic and booking["dispatch"]["deck"] == sheet["deck"]
        assert booking["dispatch"]["weights"]["mtow_lbs"] == ac["mtow_lbs"]
        assert booking["dispatch"]["weights"]["payload_lbs"] == payload
        hello = json_ok(pilot.get("/api/acars/app/hello"))
        info, current = hello["aircraft"], hello["booking"]
        assert info["icao"] == ac["icao"] and info["simbrief_type"] == ac["simbrief_type"]
        assert info["mtow_lbs"] == ac["mtow_lbs"]
        assert info["mzfw_lbs"] == (app.dispatch.LIMITS.get(classic) or (None,))[0]
        assert current["airframe"] == reg and current["dispatch"]["weights"]["zfw_lbs"] == imported["zfw_lbs"]
        amendment = pilot.post("/api/acars/app/ofp", json=dict(raw=xml(wrong), requested_at=booking["requested_at"]))
        assert amendment.status_code == 400 and "you selected" in amendment.json["error"]
        assert json_ok(pilot.get("/api/acars/app/hello"))["release_revision"] == hello["release_revision"]

        rec = FlightRecorder(dict(current, aircraft_info=info))
        zfw = imported["zfw_lbs"]
        for t in (100, 131):
            rec._weight_check(SimpleNamespace(weight_lbs=zfw + 12000, fuel_lbs=12000), t, "PREFLIGHT")
        assert rec.weight_alarm is None, (classic, modern, rec.weight_alarm)
        heavy = FlightRecorder(dict(current, aircraft_info=info))
        gross = ac["mtow_lbs"] + 2000
        for t in (100, 131):
            heavy._weight_check(SimpleNamespace(weight_lbs=gross, fuel_lbs=gross - zfw), t, "PREFLIGHT")
        assert heavy.weight_alarm["kind"] == "mtow" and heavy.weight_alarm["limit"] == ac["mtow_lbs"]

        source = "X-Plane" if "X-Plane" in ac.get("sim", "") else "MSFS"
        json_ok(pilot.post("/api/acars/app/start", json=dict(source=source, requested_at=booking["requested_at"],
                                                           release_revision=hello["release_revision"])))
        for sample in fly(dep, runways[dep][0][0], arr, runways[arr][0][0],
                          zfw=zfw, fuel0=imported["block_fuel_lbs"], t0=time.time()):
            rec.update(sample)
        draft = json_ok(pilot.post("/api/acars/app/complete", json=dict(
            source=source, requested_at=booking["requested_at"], record=rec.export())))["draft"]
        assert draft["aircraft"] == classic and rec.weights["landing"] > zfw
        if classic in app.dispatch.LIMITS:
            assert draft["landing_weight_lbs"] == round(rec.weights["landing"])
        else:
            assert draft["mlw_lbs"] is None
        filed = json_ok(pilot.post("/api/pirep", json={}))
        with closing(app.db()) as con:
            logged = con.execute("SELECT * FROM pireps WHERE id=?", (filed["id"],)).fetchone()
            movement = con.execute("SELECT * FROM mx_movements WHERE source='pirep' AND flight_id=?",
                                   (str(filed["id"]),)).fetchone()
        assert (logged["aircraft"], logged["registration"], logged["asset_id"]) == (classic, reg, before["asset_id"])
        assert json.loads(logged["detail"])["heritage"]["tail_type"] == modern
        after = airframe(reg)
        assert after["type"] == modern and after["location"] == arr
        assert after["cycles"] == (before["cycles"] or 0) + 1
        assert movement["asset_id"] == before["asset_id"] and movement["hours"] > 0
        for key in ("hours", "hours_since_check", "hours_since_heavy"):
            assert after[key] - (before[key] or 0) == pytest.approx(movement["hours"])

    _, shipment_id, _ = stock(app, 1, now=time.time(), origin=dep, destination=arr, weight_lbs=4000)[0]
    with closing(app.db()) as con, con:
        con.execute("""UPDATE cargo_shipments SET data=json_set(data,'$.unified_persistent_cargo',json('true'),
                       '$.packaging_state','repackable','$.awb_doc.vol_m3',5) WHERE id=?""", (shipment_id,))
    warehouse_mission = dict(mission, unified_persistent_cargo=True, payload_lbs=0)
    with monkeypatch.context() as warehouse:
        warehouse.setitem(app.MISSIONS, mission["id"], warehouse_mission)
        for classic, modern, reg in cases:
            layout = app.uld_load.profile(classic)
            if not layout:
                continue  # Staff-created R722F has only the generic deck layout.
            sheet = json_ok(pilot.post("/api/plan/loadsheet", json=dict(
                mission_id=mission["id"], aircraft=classic, airframe=reg, cargo_transfer_ids=[shipment_id])))
            assert sheet["totals"]["weight_lbs"] == 4000 and sheet["totals"]["uld_tare_lbs"] > 0
            assert sheet["uld_catalogue_version"] == app.uld_load.VERSION
            for position in sheet["positions"]:
                gross, tare, _ = app.uld_load.group_limits(layout[position["pos"]], position["uld"])
                assert position["gross_limit_lbs"] == gross and position["tare_lbs"] == tare
                assert position["loaded_weight_lbs"] <= gross, (classic, modern, position)

    r722 = cases[-1][-1]
    assert cases[-1][0] == "R722F"
    monkeypatch.delitem(app.FLEET["R722F"], "usable_fuel_lbs")
    incomplete_profile = json_ok(pilot.post("/api/plan/loadsheet", json=dict(
        mission_id=mission["id"], aircraft="R722F", airframe=r722, cargo_transfer_ids=[])))
    assert "verified usable fuel capacity" in incomplete_profile["performance_problem"]
