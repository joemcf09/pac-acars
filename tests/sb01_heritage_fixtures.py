"""Reproduce the Heritage substitutions published by PAC on 30 December 2026."""
from contextlib import closing
import time

from otto_fixtures import simbrief_document
from sim_sources import KG_TO_LB
from test_staff_schedules import json_ok


SUBSTITUTIONS = {
    "B722F": ("B738F",),
    "B732F": ("B738F",),
    "B733F": ("B738F",),
    "B742F": ("B744F", "B748F", "MD11F"),
    "R722F": ("B738F",),
}


def configure_heritage(app, staff, monkeypatch):
    json_ok(staff.post("/api/staff/fleet-types", json={"code": "B722F", "sim": "MSFS", "min_rwy_ft": 8000}))
    # The Super 27 is Staff-created. Its fuel capacity is synthetic and is used only for the positive fixture.
    json_ok(staff.post("/api/staff/fleet-types", json={
        "code": "R722F", "name": "Boeing 727-200F Super 27", "icao": "R722", "simbrief_type": "R722",
        "sim": "MSFS", "max_payload_lbs": 63000, "mtow_lbs": 209500, "range_nm": 2000,
        "min_rwy_ft": 7500, "cruise_ktas": 470, "usable_fuel_lbs": 48000, "fuel_burn_pph": 8410,
        "engines": "3 × P&W JT8D",
    }))
    cases = []
    for classic, modern_types in SUBSTITUTIONS.items():
        json_ok(staff.post(f"/api/staff/fleet-types/{classic}/heritage", json={"heritage_for": list(modern_types)}))
        assert app.heritage_types(classic) == list(modern_types)
        for modern in modern_types:
            cases.append((classic, modern, f"NHR{len(cases) + 1:03}"))
    with closing(app.db()) as con, con:
        con.executemany("INSERT INTO airframes(reg,type,location,status) VALUES(?,?,'KCVG','Available')",
                        [(reg, modern) for _, modern, reg in cases])
        con.execute("UPDATE airframes SET ownership='wet_lease' WHERE reg=?",
                    (next(reg for _, modern, reg in cases if modern == "B744F"),))
    mission = dict(app.ROUTES["PAC1014"], id="PAC9199", title="Heritage fixture to O'Hare",
                   aircraft=list(dict.fromkeys(modern for _, modern, _ in cases)),
                   payload_lbs=18000, cargo="Regional freight", reward=120)
    monkeypatch.setitem(app.MISSIONS, mission["id"], mission)
    return mission, cases


def heritage_ofps(app, mission, aircraft, registration, payload):
    lbs = simbrief_document(app, mission["id"], registration, aircraft, payload, int(time.time()), mission=mission)
    lbs["params"]["request_id"] += "-lbs"
    kg = dict(lbs, params=dict(lbs["params"], units="kgs", request_id=lbs["params"]["request_id"].removesuffix("-lbs") + "-kg"))
    for section in ("weights", "fuel"):
        kg[section] = {key: round(value / KG_TO_LB) for key, value in lbs[section].items()}
    return lbs, kg
