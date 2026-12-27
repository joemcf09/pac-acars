"""Synthetic routes, policy authority, saved terms, backup and confirmation in isolation."""
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
from unittest.mock import patch
from test_multi_leg_ferry import ferry_tank_limit


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import ferry_routes as planner
from sim_sources import gc_distance_nm
import technical_stops as policy


def point(code, lon, lat=0):
    return {"icao": code, "lat": lat, "lon": lon}


def distance(a, b):
    return gc_distance_nm(a["lat"], a["lon"], b["lat"], b["lon"])


def synthetic():
    # Two required legs across the Date Line. P costs 10% more and adds about 2% distance.
    a, b, p, d = point("A", 170), point("B", 180), point("P", -180, 2), point("D", -170)
    assert 120 < planner._segment_nm(p, a, d, distance) < 121
    assert planner._segment_nm(point("N", 0, 90), point("W", -90, 83), point("E", 90, 83), distance) < .001
    assert planner._segment_nm(point("X", 160), a, d, distance) > 599  # beyond the segment

    def search(airports=(b, p), classes=None, screen=None, blocked=None, limit=630, legs=2, **changes):
        rules = dict(policy.defaults({}), airports={"P": "preferred"} if classes is None else classes, **changes)

        def leg(x, y):
            nm = distance(x, y)
            if nm <= limit:
                return {"to": y["icao"], "estimate": {"distance_nm": nm, "block_min": nm,
                        "cost": 55 if "P" in (x["icao"], y["icao"]) else 50}}

        def project(state, airport, item):
            return {"status": "Due" if airport["icao"] == blocked else "Available",
                    "hours_since_heavy": state["hours_since_heavy"] + item["estimate"]["block_min"] / 60}

        result = planner.find(a, d, airports, limit, legs, distance, leg, project, {"hours_since_heavy": 0},
                              lambda _: 0, screen, rules)
        return "".join(item["to"] for item in result or ())

    assert policy.ceilings(policy.defaults({}), 100, 100) == (110, 115)
    assert search() == search((p, b)) == "PD"
    assert search(max_extra_cost_pct=10) == "PD"
    assert search(max_extra_distance_pct=1) == "BD"
    assert search(max_extra_cost_pct=9) == "BD"
    assert search(corridor_nm=119) == "BD"
    assert search(limit=605) == search(blocked="P") == "BD"
    assert search(screen=lambda x, y: None if x == p else []) == "BD"
    assert search(classes={"B": "prohibited"}) == "PD"
    assert not search((b,), {"B": "prohibited"})
    assert search(classes={"B": "last_resort"}) == "PD"
    assert search(classes={"B": "last_resort", "P": "prohibited"}) == "BD"
    assert not search((b,), {"B": "last_resort"}, allow_last_resort=False)
    assert search(classes={"A": "prohibited", "D": "prohibited"}) == "BD"
    assert search(classes={"B": "prohibited", "P": "preferred"}, enabled=False) == "BD"
    assert search((b, p, point("Q", 175)), {"Q": "preferred", "P": "preferred"}, legs=3) == "PD"
    crowded = [point(f"S{i}", 180, .001 * i) for i in range(planner.MAX_STOPS + 10)]
    assert search([*crowded, p]) == "PD"
    assert search([*crowded, p], enabled=False) != "PD"
    # Neither stop is near the endpoint arc. The relevant path detours north.
    assert search((point("B", 180, 7), point("P", 180, 7.5)), limit=800, corridor_nm=40) == "PD"
    with patch.object(planner, "MAX_EXPANSIONS", 1):
        try:
            search()
        except planner.SearchLimit:
            pass
        else:
            raise AssertionError("A bounded failure must disclose the search limit")
    screened = []
    with patch.object(planner, "MAX_SCREENED_EDGES", 3):
        assert search(screen=lambda x, y: screened.append((x, y)) or []) == "BD"
        assert len(screened) == 3


def exhaustive_reference_check():
    """Independent small-graph oracle. Enumerate every simple two- and three-leg itinerary."""
    from itertools import permutations
    from random import Random

    rng = Random(165)
    cities = [point(code, index) for index, code in enumerate("ABCDEZ")]
    for _ in range(100):
        classes = {code: rng.choice(policy.CLASSES) for code in "BCDE"}
        rules = dict(policy.defaults({}), airports=classes, allow_last_resort=rng.choice([True, False]))
        costs = {(x, y): rng.randrange(10, 20) for x, y in permutations("ABCDEZ", 2)
                 if rng.random() > .2}
        costs.pop(("A", "Z"), None)
        routes = []
        for count in (1, 2):
            for intermediate in permutations("BCDE", count):
                kinds = {classes[code] for code in intermediate}
                fallback = "last_resort" in kinds
                if "prohibited" in kinds or (fallback and not rules["allow_last_resort"]):
                    continue
                path = ("A", *intermediate, "Z")
                edges = list(zip(path, path[1:]))
                if all(edge in costs for edge in edges):
                    routes.append((fallback, sum(costs[e] for e in edges), count, path))

        def leg(x, y):
            cost = costs.get((x["icao"], y["icao"]))
            if cost:
                return {"to": y["icao"], "estimate": {"cost": cost, "block_min": 1, "distance_nm": distance(x, y)}}

        reference = {}
        result = planner.find(cities[0], cities[-1], cities, 500, 3, distance, leg,
                              lambda state, airport, item: state, {"hours_since_heavy": 0, "status": "Available"},
                              lambda _: 0, policy=rules, reference=reference)
        assert bool(result) == bool(routes)
        if routes:
            fallback, cost, _, path = min(routes)
            assert (reference["cost"], reference["itinerary"]) == (cost, path)
            chosen = ("A", *(item["to"] for item in result))
            assert any(route[0] == fallback and route[3] == chosen for route in routes)
            assert len(chosen) == len(path)
            assert sum(item["estimate"]["cost"] for item in result) <= cost * 1.15 + 1e-9


def exercise(app):
    import va

    client = app.app.test_client()
    assert client.post("/api/auth/setup", json={"password": "Local-Tech-Policy-123"}).status_code == 200
    va.add_tx("PAC0001", "adjustment", 20_000, "Fixture funds")
    with app.db() as con:
        con.execute("UPDATE airframes SET location='KCVG',status='Available' WHERE reg='N738PC'")
        for pid in ("PAC0091", "PAC0092"):
            con.execute("INSERT INTO pilots(id,name,status,password_hash) VALUES (?,?,'Active','fixture')", (pid, pid))
        con.execute("INSERT INTO roles(pilot_id,role) VALUES ('PAC0092','fleet_mgr')")
    key = "technical_stop_policy"
    default = app.settings()[key]
    assert len(default["airports"]) == 51 and "UTTT" not in default["airports"]
    assert all(code in app.AIRPORTS for code in default["airports"])
    assert all(default["airports"][code] == "last_resort" for code in policy.LAST_RESORT)
    row = {"icao": "KABQ", "classification": "preferred"}
    valid = dict(default, airports=[row])

    def save(browser=client, **overrides):
        return browser.post("/api/settings", json={key: dict(valid, **overrides)}).status_code

    for pid in ("PAC0091", "PAC0092"):
        browser = app.app.test_client()
        with browser.session_transaction() as session:
            session["pid"] = pid
        assert save(browser) == 403
        assert browser.get("/api/staff/automated-operations").status_code == 403
    for invalid in ({"enabled": 1}, {"allow_last_resort": "false"}, {"corridor_nm": -1}, {"corridor_nm": 1001},
                    {"max_extra_cost_pct": float("nan")}, {"max_extra_distance_pct": float("inf")},
                    {"max_extra_cost_pct": 51}, {"max_extra_distance_pct": True}, {"airports": {}},
                    {"airports": [row, dict(row, icao="kabq")]}, {"airports": [dict(row, icao="ZZZZ")]},
                    {"airports": [dict(row, icao="AB!")]}, {"airports": [dict(row, classification="always")]}):
        assert save(**invalid) == 400
    assert app.settings()[key] == default

    endpoint = "/api/shop/reposition"

    def quote(**extra):
        return client.post(endpoint + "/quote", json={"reg": "N738PC", "destination": "KSFO", **extra})

    def confirm(q, **extra):
        return client.post(endpoint, json={"reg": "N738PC", "quote": q, **extra})

    assert save() == 200
    with patch.object(planner, "find", side_effect=AssertionError("unexpected graph search")):
        assert quote().json[key]["stops"] == []
        assert quote(itinerary=["KCVG", "KABQ", "KSFO"]).status_code == 400
    with ferry_tank_limit(app, 1220):
        q = quote().json
        assert q[key]["stops"][0]["classification"] == "preferred"
        assert q["estimate"]["cost"] > q[key]["reference"]["cost"]
        token = q["token"]
        for change in ({"rwy_ft": 1}, {"fuel_available": False}):
            with patch.dict(app.AIRPORTS["KABQ"], **change):
                assert quote().json["legs"][0]["to"] != "KABQ"
                assert confirm(token).status_code == 400
        with patch.object(planner, "find", side_effect=AssertionError("confirmation must not search")):
            assert confirm(token, itinerary=["KCVG", "KSFO"]).status_code == 400
            assert confirm(dict(q, legs=[{"to": "KSFO"}])).status_code == 400
            for change in ({"enabled": False}, {"corridor_nm": 301}, {"max_extra_distance_pct": 11},
                           {"max_extra_cost_pct": 16}, {"allow_last_resort": False},
                           {"airports": [dict(row, classification="prohibited")]}, {"airports": []}):
                assert save(**change) == 200
                assert confirm(token).status_code == 400
        with patch.dict(va.C, AIRPORTS={"KABQ": app.AIRPORTS["KABQ"]}):
            assert quote().json[key]["stops"][0]["classification"] == "standard"
            assert save(airports=[dict(row, classification="last_resort")]) == 200
            fallback = quote().json
            assert save(allow_last_resort=False, airports=[dict(row, classification="last_resort")]) == 200
            assert confirm(fallback["token"]).status_code == quote().status_code == 400
            assert save(airports=[dict(row, classification="prohibited")]) == 200
            assert quote().status_code == 400
            assert quote(technical_stop_policy={"enabled": False}).status_code == 400
        assert save() == 200
        receipt = confirm(token).json
        assert receipt[key] == q[key]
        backup = app.full_backup_zip(app.DATA / "technical-stops.zip")
        assert save(enabled=False) == 200
        assert confirm(token).json == receipt
        with app.db() as con:
            historical = json.loads(con.execute("SELECT quote_snapshot FROM system_flight_operations").fetchone()[0])
            assert historical[key] == q[key]
        with backup.open("rb") as archive:
            assert client.post("/api/staff/backup/restore", data={"backup": (archive, "backup.zip")}).status_code == 200
        assert app.settings()[key]["airports"] == {"KABQ": "preferred"}
        assert confirm(token).json == receipt


if __name__ == "__main__":
    synthetic()
    exhaustive_reference_check()
    with tempfile.TemporaryDirectory(prefix="pac-technical-stops-") as data:
        os.environ.update(PAC_DATA_DIR=data, PAC_STAGING="1")
        shutil.copy2(ROOT / "data" / "runways.json", data)
        import app

        exercise(app)
    print("ok technical stop selection, Staff validation, signed terms, receipts and restore")
