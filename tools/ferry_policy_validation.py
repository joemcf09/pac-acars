"""Offline Shop workloads. Run from the revision to measure, using the same script for both builds."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, redirect_stdout
import csv
from math import ceil
import os
from pathlib import Path
import shutil
from statistics import median
import sys
import tempfile
from threading import Barrier
from time import perf_counter
from unittest.mock import patch

ROOT = Path.cwd()
TAIL = "N738PC"
SHOP = "/api/shop/reposition"
ROUTES = "RJAA-KCVG VHHH-KCVG RKSI-KCVG VOPB-KIAD LIMC-KCVG EGLL-KCVG YSSY-KLAX EGLL-FAOR KCVG-KMIA"


def reset(origin="KCVG", aircraft="B738F"):
    with closing(app.db()) as con, con:
        con.execute("""UPDATE airframes SET location=?,type=?,status='Available',hours_since_check=0,
                       hours_since_heavy=0 WHERE reg=?""", (origin, aircraft, TAIL))


def configure(classes=None, restricted=False, **changes):
    rules = dict(base, conflict_zones_enabled=restricted)
    if "technical_stop_policy" in base:
        policy = dict(base["technical_stop_policy"], **changes)
        if classes is not None:
            policy["airports"] = classes
        rules["technical_stop_policy"] = policy
    app.save_json(app.SETTINGS_PATH, rules)


def request(client, destination="KSFO", token=None):
    start = perf_counter()
    if token:
        response = client.post(SHOP, json={"reg": TAIL, "quote": token})
    else:
        response = client.post(SHOP + "/quote", json={"reg": TAIL, "destination": destination})
    elapsed = (perf_counter() - start) * 1000
    assert response.status_code in (200, 400), response.status_code
    return elapsed, response.json


def matrix():
    out = csv.writer(sys.stdout, lineterminator="\n")
    out.writerow("sector type policy route legs nm block_min cost_usd classes reference delta_nm_pct delta_cost_pct ms error".split())
    for group, changes in [("A", {"enabled": False}), ("B", {"padk": "standard"}), ("C", {}),
                           ("D", {"padk": "prohibited"}), ("E", {"allow_last_resort": False})]:
        catalogue = dict(base["technical_stop_policy"]["airports"], PADK=changes.pop("padk", "last_resort"))
        configure(catalogue, **changes)
        for sector in ROUTES.split():
            dep, arr = sector.split("-")
            for aircraft in ("B738F", "B752F", "B763F", "B744F"):
                reset(dep, aircraft)
                ms, q = request(client, arr)
                row = [sector, aircraft, group]
                if "error" in q:
                    out.writerow(row + [""] * 9 + [round(ms, 2), q["error"]])
                    continue
                legs = q.get("legs", [q])
                route = [dep, *(leg["to"] for leg in legs)]
                assert len(set(route)) == len(route) and route[-1] == arr and len(legs) <= 4
                assert all(leg["from"] == a for a, leg in zip(route, legs))
                estimate = q["estimate"]
                assert sum(leg["estimate"]["cost"] for leg in legs) == estimate["cost"]
                profile = app.FLEET[aircraft]
                for leg in legs:
                    target = app.airport_obj(leg["to"])
                    alternate = va.C["scheduled_alternate_nm"](target["icao"], target["lat"], target["lon"], profile["min_rwy_ft"])
                    assert app.aircraft_performance.estimated_payload(aircraft, profile, leg["estimate"]["distance_nm"], alternate) is not None
                policy = q["technical_stop_policy"]
                ref = policy.get("reference", estimate)
                stops = route[1:-1]
                kinds = [catalogue.get(code, "standard") for code in stops] if policy["enabled"] else []
                assert kinds == [stop["classification"] for stop in policy["stops"]]
                assert "prohibited" not in kinds and (group != "E" or "last_resort" not in kinds)
                dn = (estimate["distance_nm"] / ref["distance_nm"] - 1) * 100
                dc = (estimate["cost"] / ref["cost"] - 1) * 100
                assert dn <= 10.000001 and dc <= 15.000001
                out.writerow(row + ["-".join(route), len(legs), round(estimate["distance_nm"], 2),
                                    round(estimate["block_min"], 2), estimate["cost"], " ".join(kinds),
                                    "-".join(ref.get("itinerary", route)), round(dn, 3), round(dc, 3), round(ms, 2), ""])


def report(name, samples):
    if samples:
        print(name, len(samples), round(median(samples), 2), round(sorted(samples)[ceil(.95 * len(samples))-1], 2),
              flush=True)


def benchmark(n):
    import ferry_routes
    import va

    def run(name, dest="KSFO", count=None, confirm=False):
        samples = []
        for i in range((count or n) + 1):
            ms, q = request(client, dest)
            if confirm:
                ms, q = request(client, token=q["token"])
                reset()
            if i:
                samples.append(ms)
        outcome = q.get("error") or "-".join(leg["to"] for leg in q.get("legs", [q]))
        report(name + " (" + outcome + ")", samples)

    reset()
    configure()
    run("Direct", "KMIA")
    profile = app.FLEET["B738F"]
    def tank_for(nm):
        return app.planning_fuel(profile, nm / app.economics.PLANNED_ROUTE_FACTOR, 150)["block"]

    for cap in (1220, 800, 600):
        with patch.dict(profile, usable_fuel_lbs=tank_for(cap)):
            run(f"Fuel capacity {tank_for(cap):,} lb")
    with patch.dict(profile, usable_fuel_lbs=tank_for(1220)):
        run("Confirm", confirm=True)
        for name, changes in [("Preferred", {}), ("Corridor", {"corridor_nm": 1}),
                              ("Economics", {"max_extra_cost_pct": 0})]:
            configure({"KABQ": "preferred"}, **changes)
            run(name)
        with patch.dict(va.C, AIRPORTS={"KDEN": app.AIRPORTS["KDEN"]}):
            for kind in ("last_resort", "prohibited"):
                configure({"KDEN": kind})
                run(kind)
    reset("RJAA")
    configure(restricted=True)
    run("Restricted", "KCVG", count=max(5, n // 2))
    reset("LIMC")
    configure()
    with patch.object(ferry_routes, "MAX_EXPANSIONS", 1):
        run("Exhaustion", "KCVG")
    barrier = Barrier(6, timeout=20)

    def concurrent(_):
        browser = app.app.test_client()
        with browser.session_transaction() as session:
            session["pid"] = "PAC0001"
        barrier.wait()
        return request(browser, "KCVG")

    success, busy = [], []
    with ThreadPoolExecutor(6) as pool:
        for _ in range(max(3, n // 2)):
            for ms, q in pool.map(concurrent, range(6)):
                if "error" in q:
                    assert "busy" in q["error"]
                    busy.append(ms)
                else:
                    success.append(ms)
    report("Concurrent quotes", success)
    report("Concurrent busy", busy)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--matrix", action="store_true")
    parser.add_argument("--samples", type=int, default=24)
    args = parser.parse_args()
    sys.path.insert(0, str(ROOT))
    with tempfile.TemporaryDirectory(prefix="pac-ferry-validation-") as data:
        os.environ.update(PAC_DATA_DIR=data, PAC_STAGING="1")
        shutil.copy2(ROOT / "data" / "runways.json", data)
        with redirect_stdout(sys.stderr):
            import app
            import va

        client = app.app.test_client()
        assert client.post("/api/auth/setup", json={"password": "Local-Matrix-Fixture-123"}).status_code == 200
        va.add_tx("PAC0001", "adjustment", 500_000, "Fixture funds")
        base = app.settings()
        if args.matrix:
            matrix()
        else:
            benchmark(args.samples)
