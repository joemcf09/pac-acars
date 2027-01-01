"""Controlled SimBrief and ACARS checks based on PDG17's screenshots."""
import copy
import json
import time
from types import SimpleNamespace
from xml.etree import ElementTree as ET

import pytest

import app
from sim_sources import KG_TO_LB, MSFSSource, XPlaneSource
from test_soc_operations import setup
from test_staff_schedules import json_ok
from tracker import FlightRecorder


def document(units="KGS", destination="MPTO", payload=6304):
    # Values visible in the external OFP. Taxi is derived from its ZFW, TOW and block fuel.
    weights = dict(oew=38782, dow=38782, cargo=payload, payload=payload, est_zfw=38782 + payload,
                   est_ramp=38782 + payload + 8000, est_tow=38782 + payload + 7773,
                   est_ldw=38782 + payload + 3522, max_zfw=62732, max_tow=79016, max_ldw=66361)
    fuel = dict(plan_ramp=8000, enroute_burn=4251, reserve=1129, taxi=227)
    k = KG_TO_LB if units == "LBS" else 1.0
    def source(fields):
        return {key: str(round(value * k)) for key, value in fields.items()}
    return dict(params=dict(units=units, request_id="SB01", time_generated=int(time.time())),
                aircraft=dict(icaocode="B738", internal_id="123456_1234567890", reg="N739PC"),
                origin=dict(icao_code="TNCC"), destination=dict(icao_code=destination),
                alternate=dict(icao_code="MPSM"), general=dict(route_distance=685 if destination == "MPTO" else 1060,
                                                               initial_altitude=40000),
                weights=source(weights), fuel=source(fuel), navlog=dict(fix=[
                    dict(pos_lat=0, pos_long=-72, ident="TEST", fuel_plan_onboard=str(round(5500 * k)))]))


def xml(document):
    root = ET.Element("OFP")
    def add(parent, data):
        for key, value in data.items():
            for item in value if isinstance(value, list) else [value]:
                child = ET.SubElement(parent, key)
                if isinstance(item, dict):
                    add(child, item)
                else:
                    child.text = str(item)
    add(root, document)
    return ET.tostring(root, encoding="unicode")


def test_weight_units_and_notes():
    kilograms = app.parse_ofp(document())
    pounds = app.parse_ofp(document("LBS"))
    fields = ("cargo_lbs", "payload_lbs", "oew_lbs", "dow_lbs", "ramp_weight_lbs", "zfw_lbs", "tow_lbs",
              "ldw_lbs", "max_zfw_lbs", "max_tow_lbs", "max_ldw_lbs", "block_fuel_lbs", "trip_fuel_lbs",
              "taxi_fuel_lbs", "reserve_fuel_lbs")
    assert {key: kilograms[key] for key in fields} == {key: pounds[key] for key in fields}
    assert kilograms["zfw_lbs"] == 99398 and kilograms["tow_lbs"] == 116534
    assert kilograms["fuel_plan"] == pounds["fuel_plan"] == [[0, -72, 12125]]
    assert (kilograms["source_units"], kilograms["units"], kilograms["briefing"]["units"]) == ("kgs", "lbs", "KGS")
    for bad in (None, "KGS/LBS", "kg-ish", ["lbs", "kgs"]):
        raw = document()
        raw["params"]["units"] = bad
        with pytest.raises(ValueError, match="declare LBS or KGS"):
            app.parse_ofp(raw)
    raw = document()
    raw["fuel"]["units"] = "lbs"
    with pytest.raises(ValueError, match="conflicting weight units"):
        app.parse_ofp(raw)


def test_loaded_payload_precision():
    freight = 13870
    dispatch = {"totals": {"weight_lbs": freight, "uld_tare_lbs": 0}, "weights": {"payload_lbs": freight}}
    for wrong in (6304, 6250):
        result = app.payload_comparison(app.parse_ofp(document(payload=wrong)), dispatch)
        assert not result["matches"]
        assert all(word in app.payload_mismatch(result) for word in ("Net freight", "ULD tare", "required loaded", "kg", "zero passengers"))
    assert app.payload_comparison(app.parse_ofp(document(payload=round(freight / KG_TO_LB))), dispatch)["matches"]
    dispatch["totals"]["uld_tare_lbs"] = 265
    dispatch["weights"]["payload_lbs"] = freight + 265
    assert not app.payload_comparison(app.parse_ofp(document(payload=round(freight / KG_TO_LB))), dispatch)["matches"]
    assert app.payload_comparison(app.parse_ofp(document(payload=round((freight + 265) / KG_TO_LB))), dispatch)["matches"]
    doc = document(payload=6304)
    doc["weights"]["payload"] = "6304.00"
    dispatch["weights"]["payload_lbs"] = 6304 * KG_TO_LB + 1.8
    assert app.payload_comparison(app.parse_ofp(document()), dispatch)["matches"]
    assert not app.payload_comparison(app.parse_ofp(doc), dispatch)["matches"]


def test_import_sources_preserve_reviewed_offloads_and_booking(monkeypatch):
    _, pilot, *_ = setup(app)
    mission = dict(id="PAC9183", title="SB01 cargo", category="Express", priority="High", cargo="Regional freight",
                   aircraft=["B738F", "B732F"], origin=app.airport_obj("TNCC"), destination=app.airport_obj("KMIA"),
                   payload_lbs=13870, target_block_min=120)
    monkeypatch.setitem(app.MISSIONS, mission["id"], mission)
    context = dict(mission_id=mission["id"], aircraft="B738F", cargo_transfer_ids=[])
    seed = "PRE|SB01|reviewed"
    initial = json_ok(pilot.post("/api/plan/loadsheet", json=dict(context, seed=seed)))
    assert len(initial["positions"]) > 1
    context["offload_units"] = [initial["positions"][0]["key"]]
    sheet = json_ok(pilot.post("/api/plan/loadsheet", json=dict(context, seed=seed)))
    context.update(manifest_seed=seed, load_revision=sheet["load_revision"])
    shown = sheet["loadsheet"]["payload"]
    assert 0 < shown < 13870
    normalized = []
    for units in ("LBS", "KGS"):
        doc = document(units, "KMIA", round(shown / KG_TO_LB))
        if units == "LBS":
            doc["weights"]["payload"] = doc["weights"]["cargo"] = str(shown)
        monkeypatch.setattr(app, "fetch_simbrief", lambda settings: copy.deepcopy(doc))
        monkeypatch.setattr(app, "fetch_simbrief_ofp_id", lambda plan: app.xml_to_obj(ET.fromstring(xml(doc))))
        imports = [json_ok(pilot.post("/api/ofp/import", json=dict(context, **source)))
                   for source in ({}, {"ofp_id": "generated"}, {"raw": json.dumps(doc)}, {"raw": xml(doc)})]
        assert all(not result["errors"] for result in imports), imports[0]["errors"]
        assert all(result["ofp"]["payload_comparison"]["matches"] for result in imports)
        assert all(abs(result["ofp"]["payload_lbs"] - shown) <= 1 for result in imports)
        normalized.append(imports[0]["ofp"])
    assert abs(normalized[0]["zfw_lbs"] - normalized[1]["zfw_lbs"]) <= 1
    stale = pilot.post("/api/ofp/import", json=dict(context, offload_units=[], raw=xml(doc)))
    assert stale.status_code == 409 and "load sheet changed" in stale.json["error"]
    wrong = pilot.post("/api/ofp/import", json=dict(context, raw=json.dumps(document(destination="KMIA"))))
    assert wrong.status_code == 409 and "required loaded payload" in wrong.json["error"]
    wrong_aircraft = copy.deepcopy(doc)
    wrong_aircraft["aircraft"]["icaocode"] = "B732"
    result = json_ok(pilot.post("/api/ofp/import", json=dict(context, raw=xml(wrong_aircraft))))
    assert result["aircraft"] == "B738F" and any("plan is for a B732" in error for error in result["errors"])
    booking = json_ok(pilot.post("/api/booking", json=dict(context, ofp=normalized[1], zone_ack=True)))
    assert booking["dispatch"]["weights"]["zfw_lbs"] == normalized[1]["zfw_lbs"]
    assert booking["dispatch"]["weights"]["payload_lbs"] == shown
    assert booking["dispatch"]["offloaded"] == sheet["offloaded"]
    assert [p["awb"] for p in booking["dispatch"]["positions"]] == [p["awb"] for p in sheet["positions"]]
    hello = json_ok(pilot.get("/api/acars/app/hello"))
    revised = copy.deepcopy(doc)
    revised["params"]["request_id"] = "amendment"
    request = dict(raw=xml(revised), requested_at=booking["requested_at"], release_revision=hello["release_revision"])
    json_ok(pilot.post("/api/acars/app/ofp", json=request))
    assert pilot.post("/api/acars/app/ofp", json=request).status_code == 409
    current = json_ok(pilot.get("/api/acars/app/hello"))["booking"]
    assert current["ofp"]["request_id"] == "amendment"
    assert current["dispatch"]["positions"] == booking["dispatch"]["positions"]


def test_simulator_sources_and_screenshot_advisory(monkeypatch):
    xp = XPlaneSource()
    monkeypatch.setattr(xp, "_pump", lambda: None)
    xp.last_rx = time.time()
    xp.values.update(lat=12, lon=-69, fuel_kg=6096 / KG_TO_LB, weight_kg=(99437 + 6096) / KG_TO_LB)
    sample = xp.read()
    assert sample.weights_available
    assert sample.fuel_lbs == pytest.approx(6096)
    assert sample.weight_lbs - sample.fuel_lbs == pytest.approx(99437)
    xp.values.pop("fuel_kg")
    assert not xp.read().weights_available
    assert MSFSSource.VARS["weight"] == ("TOTAL WEIGHT", "pounds")
    assert MSFSSource.VARS["fuel"] == ("FUEL TOTAL QUANTITY WEIGHT", "pounds")
    msfs = MSFSSource()
    msfs._title_t = time.time()
    msfs.req = {key: SimpleNamespace(value=0) for key in msfs.CORE}
    msfs.req.update(weight=SimpleNamespace(value=105533), fuel=SimpleNamespace(value=6096))
    msfs_sample = msfs.read()
    assert msfs_sample.weights_available
    assert msfs_sample.weight_lbs == 105533 and msfs_sample.fuel_lbs == 6096
    msfs.req["fuel"].value = None
    cached = msfs.read()
    assert not cached.weights_available and cached.fuel_lbs == 6096

    release = dict(mission=dict(origin=app.airport_obj("TNCC"), destination=app.airport_obj("MPTO")),
                   aircraft_info=dict(icao="B732", simbrief_type="B732"),
                   ofp=dict(zfw_lbs=79158, request_id="old", aircraft_icao="B732", aircraft_name="PAC B737-200F XP", oew_lbs=65288),
                   dispatch=dict(ofp_id="old", weights=dict(zfw_lbs=79158)))
    def alarm(booking, telemetry=sample):
        rec = FlightRecorder(booking)
        for t in (100, 131):
            rec._weight_check(telemetry, t, "PREFLIGHT")
        return rec.weight_alarm
    mismatch = alarm(release)
    assert mismatch["kind"] == "plan" and mismatch["over"] == 20279
    assert alarm(release, msfs_sample) == mismatch
    assert "99,437 lb" in mismatch["text"] and "79,158 lb" in mismatch["text"]
    assert "PAC B737-200F XP" in mismatch["text"] and "65,288 lb" in mismatch["text"]
    assert "loaded twice" not in mismatch["text"] and "Clear" not in mismatch["text"]
    release["aircraft_info"] = dict(icao="B738", simbrief_type="B738")
    assert alarm(release)["kind"] == "profile"
    release["ofp"] = app.parse_ofp(document())
    assert alarm(release)["kind"] == "release"
    release["dispatch"] = dict(ofp_id="SB01", weights=dict(zfw_lbs=99398),
                               totals=dict(uld_tare_lbs=265, loaded_payload_lbs=13898))
    assert alarm(release) is None
    missing = SimpleNamespace(weight_lbs=99397 - 265 + 6096, fuel_lbs=6096)
    assert alarm(release, missing)["kind"] == "uld_tare"
