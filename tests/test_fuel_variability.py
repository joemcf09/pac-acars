"""Synthetic airport catalogue and independent exhaustive ferry comparison."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date, timedelta
from itertools import pairwise, permutations
from math import asin, atan2, cos, radians, sin
from pathlib import Path
from unittest.mock import patch
from test_multi_leg_ferry import ferry_tank_limit


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import economics
import fuel_admin
import fuel_market
import fuel_pricing as fuel
import system_flights

MONDAY = date(2026, 12, 14)
MARKET = {
    "benchmark": 3.0,
    "provider": "EIA",
    "observation_date": "2026-12-11",
    "freshness": "fresh",
    "status": "updated",
}


def policy(**options):
    result = fuel.defaults()
    result["mode"] = fuel.REGIONAL
    result["variability"].update(persistent=True, temporary=True)
    result["variability"].update(options)
    return result


def prices(airports, rules=None, market=MARKET, day=MONDAY):
    return fuel.Pricing({"fuel_economy": rules or policy()}, airports, market, day=day)


def worker():
    # Independent interpreter with a different hash seed, using the actual PAC catalogue.
    source = json.loads((ROOT / "data/airports.json").read_text())
    airports = {row[0]: dict(zip(source["fields"], row)) for row in source["rows"]}
    pr = prices(airports)
    return [pr.at(code) for code in ("KJFK", "KLAX", "EGLL", "RJAA")]


def catalogue(airports):
    pr = prices(airports)
    started = time.perf_counter()
    results = [pr.at(code) for code in airports]
    elapsed = time.perf_counter() - started
    assert len(results) == len(airports) > 6000 and all(r["price"] > 0 for r in results)
    assert all(
        -10 <= r["persistent_pct"] <= 20 and -5 <= r["temporary_pct"] <= 5
        for r in results
        if r["region"] != fuel.UNKNOWN
    )
    assert all(r["price"] == 3 and "algorithm" not in r for r in results if r["region"] == fuel.UNKNOWN)
    stats = fuel_admin.distribution(pr)
    assert stats["minimum"] == min(r["price"] for r in results) >= pr.minimum() == 2.55
    assert stats["maximum"] == max(r["price"] for r in results) <= 3.75
    assert stats["count"] == sum(r["count"] for r in stats["regions"]) == len(airports)
    print(f"Catalogue {len(results)} airports in {elapsed * 1000:.1f} ms")
    print(json.dumps(stats, sort_keys=True))
    previous = prices(airports, policy(persistent_min=-15, persistent_max=35))
    assert previous.at("KJFK")["price"] == 2.79113373 and previous.at("KLAX")["price"] == 3.87806196
    assert pr.at("KJFK")["price"] == 2.86063467
    assert pr.at("KLAX")["price"] == 3.48149049
    assert pr.at("ZZZZ")["price"] == 3
    assert pr.at("KJFK")["algorithm"] == "pac-airport-v1"

    next_week = prices(airports, day=MONDAY + timedelta(days=7))
    higher = prices(airports, market=dict(MARKET, benchmark=4))
    for code in [
        "KJFK",
        "KLAX",
        "PANC",
        "CYYZ",
        "MMMX",
        "SBGR",
        "EGLL",
        "EDDF",
        "OMDB",
        "OTHH",
        "FAOR",
        "HKJK",
        "VHHH",
        "RJAA",
        "PHNL",
        "YSSY",
    ]:
        now, later, moved = pr.at(code), next_week.at(code), higher.at(code)
        assert now == prices(airports, day=MONDAY + timedelta(days=6)).at(code)
        assert now["persistent_pct"] == later["persistent_pct"] == moved["persistent_pct"]
        assert now["temporary_pct"] == moved["temporary_pct"] != later["temporary_pct"]
        assert moved["price"] != now["price"] != later["price"]
        print(code, now["region"], now["price"], later["price"], moved["price"])

    with patch.object(fuel_market, "today", side_effect=[MONDAY - timedelta(days=1), MONDAY]) as today:
        before = fuel.Pricing({"fuel_economy": policy()}, airports, MARKET)
        assert before.at("KJFK")["period_start"] == before.at("RJAA")["period_start"] == "2026-12-07"
        before.minimum()
        after = fuel.Pricing({"fuel_economy": policy()}, airports, MARKET)
        assert after.at("KJFK")["period_start"] == "2026-12-14" and today.call_count == 2

    def other_process(seed):
        data = subprocess.check_output(
            [sys.executable, __file__, "--worker"], env=dict(os.environ, PYTHONHASHSEED=str(seed))
        )
        return json.loads(data)

    with ThreadPoolExecutor(2) as pool:
        assert list(pool.map(other_process, [1, 999])) == [worker(), worker()]
    print("ok  Independent processes and one UTC period per context")


def precedence(airports):
    for kind in (fuel.MANUAL, fuel.MARKET, fuel.REGIONAL):
        old = dict(fuel.defaults(), mode=kind, worldwide=0.25)
        del old["variability"]
        new = dict(old, variability=fuel.variability_defaults())
        assert prices(airports, old).at("KJFK") == prices(airports, new).at("KJFK")
        if kind != fuel.REGIONAL:
            assert prices(airports, old).at("KJFK") == prices(airports, dict(policy(), mode=kind, worldwide=0.25)).at(
                "KJFK"
            )
    persistent = prices(airports, policy(temporary=False)).at("KJFK")
    assert persistent["temporary_pct"] == 0 and persistent["period_start"] is None
    assert persistent == prices(airports, policy(temporary=False, days=1), day=date(2027, 1, 1)).at("KJFK")
    assert prices(airports, policy(persistent=False)).at("KJFK")["persistent_pct"] == 0
    rules = policy(persistent_min=-10, persistent_max=-10, temporary_min=5, temporary_max=5)
    rules["regions"][fuel.EUROPE] = {"multiplier": 1.1, "premium": 0.35}
    rules["airports"] = {"EGLL": {"adjustment": 0.15}, "PANC": {"adjustment": -2.5}, "KCVG": {"fixed": 1.1}}
    pr = prices(airports, rules)
    assert pr.at("EGLL")["price"] == 3.6175  # (3 * 1.1 + .35) * .95 + .15
    assert pr.minimum() == pr.at("PANC")["price"] == 0.35
    for market in (MARKET, {}, dict(MARKET, benchmark=4), dict(MARKET, freshness="critically stale")):
        ctx = prices(airports, rules, market)
        assert ctx.at("KCVG")["price"] == 1.1 and "algorithm" not in ctx.at("KCVG")
        assert ctx.minimum() <= min(ctx.at(code)["price"] for code in airports)
    assert prices(airports, rules, {}).at("EGLL")["price"] == 2.85
    assert prices(airports, rules, dict(MARKET, freshness="stale")).at("EGLL")["fallback"] == "last known"
    invalid = prices(airports, rules, dict(MARKET, benchmark=2))
    assert invalid.at("PANC")["price"] == 2.85 and invalid.at("PANC")["fallback"] == "invalid adjustment"
    expensive = policy(persistent_min=20, temporary_min=0)
    assert prices(airports, expensive).minimum() == 3  # Unassigned geography.
    expensive["airports"] = {"PANC": {"adjustment": -5}}
    fallback = prices(airports, expensive)
    assert fallback.minimum() == fallback.at("PANC")["price"] == 2.85
    assert prices(airports, expensive, {}).minimum() == 2.85
    for changes in (
        {"days": 0},
        {"days": 2.5},
        {"days": True},
        {"days": 366},
        {"seed": " "},
        {"seed": "x" * 65},
        {"persistent": 1},
        {"temporary": "yes"},
        {"persistent_min": 36},
        {"temporary_min": float("nan")},
        {"temporary_max": float("inf")},
        {"persistent_min": -95},
        {"unknown": 0},
    ):
        try:
            fuel.validate(policy(**changes), airports, MARKET)
        except ValueError:
            continue
        raise AssertionError(changes)
    print("ok  Modes, stale and missing data, fixed rates, nonpositive results, validation and minimum")


def corridor_nm(a, b, point, distance):
    """Independent cross-track calculation from great-circle bearings."""

    def bearing(p, q):
        lat, end = radians(p["lat"]), radians(q["lat"])
        lon = radians(q["lon"] - p["lon"])
        return atan2(sin(lon) * cos(end), cos(lat) * sin(end) - sin(lat) * cos(end) * cos(lon))

    radius = 3440.065
    angle = distance(a, point) / radius
    delta = bearing(a, point) - bearing(a, b)
    along = radius * atan2(sin(angle) * cos(delta), cos(angle))
    if 0 <= along <= distance(a, b):
        return abs(radius * asin(sin(angle) * sin(delta)))
    return min(distance(a, point), distance(b, point))


def exhaustive(A, airports, destination, settings, max_legs, market):
    """Enumerate all simple paths without planner helpers, search budgets or cost pruning.
    The fixtures have ample maintenance time, unrestricted airspace and no eligible direct flight.
    """
    ac = A.FLEET["B738F"]
    rules = settings["technical_stop_policy"]
    classes = rules["airports"] if rules["enabled"] else {}
    eligible = [
        code
        for code, airport in airports.items()
        if code not in ("KCVG", destination)
        and airport["rwy_ft"] >= ac["min_rwy_ft"]
        and airport.get("fuel_available") is not False
        and classes.get(code) != "prohibited"
        and (rules["allow_last_resort"] or classes.get(code) != "last_resort")
    ]
    pricing = fuel.Pricing(settings, airports, market, day=MONDAY)
    assert pricing.minimum() <= min(pricing.at(code)["price"] for code in airports)

    def distance(a, b):
        return A.gc_distance_nm(a["lat"], a["lon"], b["lat"], b["lon"])

    feasible = {}
    for n in range(max_legs):
        for stops in permutations(eligible, n):
            path = ("KCVG", *stops, destination)
            cost = block = 0
            distances = []
            for start, end in pairwise(path):
                leg_nm = distance(airports[start], airports[end])
                if A.planning_fuel(ac, leg_nm, A.aircraft_performance.MIN_ALTERNATE_NM)["block"] > ac["usable_fuel_lbs"]:
                    break
                est = system_flights.estimate_reposition("B738F", ac, leg_nm, settings, fuel=pricing.at(start))
                cost += est["cost"]
                distances.append(leg_nm)
                block += est["block_min"]
            else:
                fallback = any(classes.get(code) == "last_resort" for code in stops)
                feasible[path] = (fallback, cost, len(path), block, path, sum(distances))
    ref = min(feasible.values())
    path = ref[4]
    alternatives = []
    if not any(classes.get(code) == "preferred" for code in path[1:-1]):
        for candidate, route in feasible.items():
            if len(candidate) != len(path):
                continue
            changes = [i for i, code in enumerate(candidate) if code != path[i]]
            if len(changes) != 1:
                continue
            i = changes[0]
            if classes.get(candidate[i]) != "preferred":
                continue
            near = min(
                corridor_nm(airports[path[j]], airports[path[j + 1]], airports[candidate[i]], distance)
                for j in (i - 1, i)
            )
            if (
                near <= rules["corridor_nm"] + 1e-4
                and route[1] <= ref[1] + ref[1] * rules["max_extra_cost_pct"] / 100
                and route[5] <= ref[5] + ref[5] * rules["max_extra_distance_pct"] / 100
            ):
                alternatives.append(route)
    chosen = min(alternatives, default=ref)
    return ref, chosen, len(feasible)


def scenarios(codes, defaults):
    # Retain the v1.1 unconstrained comparisons, then exercise the enabled stop catalogue.
    standard = dict(defaults, airports={})
    for seed in (None, "PAC", "west", "east", "custom", "CPX"):
        p = policy(seed=seed or "PAC", persistent=bool(seed), temporary=bool(seed))
        if seed == "custom":
            p["airports"] = {codes[0]: {"fixed": 1.25}, codes[1]: {"adjustment": -1.2}}
            p["regions"][fuel.NA] = {"multiplier": 1.1, "premium": 0.4}
        if seed == "CPX":
            p["variability"].update(persistent_min=-25, persistent_max=62.5)
        yield seed or "neutral", p, standard, MARKET
        yield f"catalogue-{seed or 'neutral'}", p, defaults, MARKET
    choices = {
        "KABQ": "preferred",
        "KLBF": "prohibited",
        "KSLC": "last_resort",
        "CYQX": "preferred",
        "EGFD": "prohibited",
        "CYYT": "last_resort",
        "KDEN": "standard",
    }
    preferred = dict(defaults, airports=choices)
    yield "offline", dict(policy(), mode=fuel.MANUAL_REGIONAL), preferred, {}
    yield "manual", fuel.defaults(), preferred, {}
    yield "worldwide", dict(policy(), mode=fuel.MARKET, worldwide=0.5), preferred, MARKET
    yield "persistent", policy(temporary=False), preferred, MARKET
    yield "temporary", policy(persistent=False), preferred, MARKET
    yield "missing", policy(), preferred, {}
    yield "stale", policy(), preferred, dict(MARKET, freshness="stale", status="failed")
    yield "positive", dict(policy(), airports={codes[0]: {"adjustment": 2.5}}), preferred, MARKET
    yield "disabled", policy(), dict(preferred, enabled=False), MARKET
    yield "strict-cost", policy(), dict(preferred, max_extra_cost_pct=0), MARKET
    yield "strict-distance", policy(), dict(preferred, max_extra_distance_pct=0), MARKET
    yield "narrow", policy(), dict(preferred, corridor_nm=1), MARKET
    yield "no-fallback", policy(), dict(preferred, allow_last_resort=False), MARKET
    fallback = {code: "last_resort" for code in codes}
    fallback[codes[0]] = "prohibited"
    yield "last-resort", policy(), dict(defaults, airports=fallback), MARKET


def human_filing(A, staff):
    from flightgen import fly

    import analysis
    from tracker import FlightRecorder

    booking = {
        "mission": A.ROUTES["PAC1022"],
        "aircraft": "B733F",
        "ofp": None,
        "flight_number": "PAC1022",
        "requested_at": time.time(),
        "airframe": None,
    }
    A.save_booking(booking, "PAC0001")
    recorder = FlightRecorder(booking)
    runways = analysis.runways(ROOT / "data")
    for sample in fly("KCVG", runways["KCVG"][0][0], "KCLT", runways["KCLT"][0][0]):
        recorder.update(sample)
    recorder.fuel.update(out=10000, **{"in": 3300})
    A.SESSIONS["PAC0001"] = dict(A.SESSION_BLANK, recorder=recorder)
    lookup = "/api/staff/fuel?icao=KCVG"
    booking_rate = staff.get(lookup).json
    with patch.object(fuel_market, "today", return_value=MONDAY + timedelta(days=7)):
        rate = staff.get(lookup).json
        filed = staff.post("/api/pirep", json={})
    assert filed.status_code == 200, filed.json
    assert rate["period_start"] == "2026-12-21" and rate["price"] != booking_rate["price"]
    result = filed.json["economics"]
    assert result["fuel_pricing"] == rate
    assert result["costs"]["fuel"] == round(1000 * rate["price"])
    print("ok  Human PIREP at filing", booking_rate["price"], rate["price"], result["costs"]["fuel"])
    return result


def offline(A, staff, headers):
    url = "/api/staff/fuel"
    p = dict(policy(), mode=fuel.MANUAL_REGIONAL)
    for region, multiplier in zip(fuel.REGIONS, (1, 1.05, 1.03, 0.89, 1.05, 0.97, 0.97)):
        p["regions"][region]["multiplier"] = multiplier
    request = {"manual": 3, "policy": p}
    with patch.object(fuel_market, "fetch", side_effect=AssertionError("External request")):
        assert staff.post(url, json=request, headers=headers).status_code == 200
        assert fuel_market.claim(A.db, A.settings) is None
        assert staff.post(url + "/refresh", json={}, headers=headers).status_code == 400
        assert staff.get(url + "?icao=KJFK").json["provider"] == "staff"
        stale = dict(MARKET, benchmark=8, freshness="critically stale")
        settings = A.settings()
        a = fuel.Pricing(settings, A.AIRPORTS, stale, day=MONDAY)
        b = prices(A.AIRPORTS, dict(p, mode=fuel.REGIONAL))
        future = fuel.Pricing(settings, A.AIRPORTS, {}, day=MONDAY + timedelta(days=7))
        higher = fuel.Pricing(dict(settings, fuel_price_gal=4), A.AIRPORTS, {}, day=MONDAY)
        low = float("inf")
        for code in A.AIRPORTS:
            now, later, moved = a.at(code), future.at(code), higher.at(code)
            assert now["price"] == b.at(code)["price"]
            assert now.get("persistent_pct") == later.get("persistent_pct") == moved.get("persistent_pct")
            assert now.get("temporary_pct") == moved.get("temporary_pct")
            low = min(low, now["price"])
        assert a.minimum() <= low
        assert a.at("ZZZZ")["price"] == 3
        assert a.at("KJFK")["price"] != a.at("KLAX")["price"]
        assert a.at("KJFK")["price"] != future.at("KJFK")["price"]
        stats = staff.post(url + "/preview", json=request, headers=headers).json
        assert stats == json.loads(json.dumps(fuel_admin.distribution(a)))
        print("ok  Offline catalogue matches the synthetic market benchmark")
        p["airports"] = {"KJFK": {"fixed": 2.8}, "KLAX": {"adjustment": 0.25}}
        assert staff.post(url, json=request, headers=headers).status_code == 200
        assert staff.get(url + "?icao=KJFK").json["price"] == 2.8
        assert staff.get(url + "?icao=KLAX").json["price"] == round(a.at("KLAX")["price"] + 0.25, 8)
        p["airports"]["KLAX"]["adjustment"] = -5
        assert staff.post(url, json=request, headers=headers).status_code == 400


def routes(A):
    import va

    staff = A.app.test_client()
    assert staff.post("/api/auth/setup", json={"password": "Synthetic-Fuel-Variance-1"}).status_code == 200
    va.add_tx("PAC0001", "adjustment", 30000, "Synthetic funds")
    with closing(A.db()) as con, con:
        con.execute(
            "UPDATE airframes SET status='Available',location='KCVG',hours_since_check=10,hours_since_heavy=20 WHERE reg='N738PC'"
        )
    url = "/api/staff/fuel"
    headers = {"X-Fuel-CSRF": staff.get(url).json["csrf"]}
    offline(A, staff, headers)
    request = {"manual": 2.85, "policy": policy()}
    assert staff.post(url + "/preview", json=request).status_code == 403
    assert staff.post(url, json=request, headers=headers).status_code == 200
    with patch.object(fuel_market, "fetch", return_value=(("2026-12-11", 3.0), None)):
        fuel_market.refresh(A.db, A.settings, fuel_market.claim(A.db, A.settings))
    proposed = dict(request, policy=policy(seed="other"))
    assert staff.post(url, json=proposed, headers=headers).status_code == 409
    assert staff.post(url + "/preview", json=proposed, headers=headers).json["count"] == len(A.AIRPORTS)
    assert A.settings()["fuel_variability"]["seed"] == "PAC"
    assert "fuel_variability" not in A.public_settings()
    assert "variability" not in A.settings()["fuel_economy"]
    assert staff.post("/api/settings", json={"fuel_variability": {}}).status_code == 403
    filed = human_filing(A, staff)
    networks = [
        ("KSFO", 1300, 3, "KDEN KOMA KICT KABQ KSLC KLAS KLBF KCOS KOKC KPHX"),
        ("EGLL", 2000, 4, "CYQX CYYR CYDF CYYT EINN EGFD EIDW EGPH EGPO BIKF"),
    ]
    defaults = A.DEFAULT_SETTINGS["technical_stop_policy"]
    stop_key = "technical_stop_policy"
    assert stop_key not in A.public_settings()
    assert set(fuel.variability_defaults().items()) == {
        ("persistent", False),
        ("temporary", False),
        ("persistent_min", -10),
        ("persistent_max", 20),
        ("temporary_min", -5),
        ("temporary_max", 5),
        ("seed", "PAC"),
        ("days", 7),
    }

    def stop_settings(stops):
        rows = [{"icao": k, "classification": v} for k, v in stops["airports"].items()]
        before = staff.get(url).json["policy"]
        response = staff.post("/api/settings", json={stop_key: dict(stops, airports=rows)})
        assert response.status_code == 200, response.json
        assert staff.get(url).json["policy"] == before

    def save_fuel(p):
        before = A.settings()[stop_key]
        saved = staff.post(
            url, json=dict(request, policy=p, confirmed_seed=A.settings()["fuel_variability"]["seed"]), headers=headers
        )
        assert saved.status_code == 200, saved.json
        assert A.settings()[stop_key] == before

    paths = set()
    substitutions = comparisons = count_total = 0
    for destination, distance, max_legs, codes in networks:
        airports = {c: dict(A.AIRPORTS[c]) for c in ["KCVG", destination, *codes.split()]}
        airports[codes.split()[-1]]["fuel_available"] = False
        airports[codes.split()[-2]]["rwy_ft"] = 2000
        A.save_json(A.SETTINGS_PATH, dict(A.settings(), auto_ferry_max_legs=max_legs, conflict_zones_enabled=False))
        with patch.dict(va.C, AIRPORTS=airports), ferry_tank_limit(A, distance):
            for label, p, stops, market in scenarios(codes.split(), defaults):
                stop_settings(stops)
                save_fuel(p)
                settings = A.settings()
                ref, chosen, count = exhaustive(A, airports, destination, settings, max_legs, market)
                with patch.object(fuel_market, "read", return_value=market) as read:
                    q = staff.post("/api/shop/reposition/quote", json={"reg": "N738PC", "destination": destination})
                    assert read.call_count == int(fuel.uses_market_benchmark(p["mode"]))
                assert q.status_code == 200, q.json.get("error")
                data = q.json
                actual = (data["from"], *(leg["to"] for leg in data["legs"]))
                assert (data["estimate"]["cost"], actual) == (chosen[1], chosen[4]), (label, actual, chosen)
                snapshot = data[stop_key]
                if stops["enabled"] and stops["airports"]:
                    assert snapshot["reference"] == {
                        "itinerary": list(ref[4]),
                        "cost": ref[1],
                        "distance_nm": ref[5],
                    }, (label, snapshot["reference"], ref)
                    assert [s["classification"] for s in snapshot["stops"]] == [
                        stops["airports"].get(code, "standard") for code in actual[1:-1]
                    ]
                pricing = fuel.Pricing(settings, airports, market, day=MONDAY)
                assert all(leg["estimate"]["inputs"]["fuel_pricing"] == pricing.at(leg["from"]) for leg in data["legs"])
                print(
                    "route",
                    label,
                    count,
                    "-".join(ref[4]),
                    ref[1],
                    "-".join(actual),
                    chosen[1],
                    data["estimate"]["costs"]["fuel"],
                )
                substitutions += int(actual != ref[4])
                comparisons += 1
                count_total += count
                if label in ("neutral", "PAC", "west", "east"):
                    paths.add(actual)
                if label == "catalogue-PAC":
                    signed = data
    assert len(paths) > len(networks) and substitutions > 0
    print("Matched", comparisons, "cases,", count_total, "feasible paths,", substitutions, "preferred substitutions")

    def balances():
        import company

        with closing(A.db()) as con:
            # The API rounds the balance to whole dollars. An odd expense on a
            # half-dollar balance can move that display by one extra dollar.
            finance = staff.get("/api/finance").json
            payroll = con.execute(
                "SELECT COALESCE(SUM(amount),0) FROM wallet WHERE kind IN ('profit_share','base_pay','role_stipend')"
            ).fetchone()[0]
            cash = finance["starting_capital"] + finance["totals"]["profit"] - payroll + company.ledger_total(con)
            assert round(cash) == finance["cash"]
            return (
                va.balance("PAC0001", con),
                cash,
                con.execute("SELECT count(*) FROM system_flights").fetchone()[0],
                con.execute("SELECT count(*) FROM system_flight_operations").fetchone()[0],
                con.execute("SELECT count(*) FROM wallet").fetchone()[0],
            )

    def pay(token=signed["token"], **extra):
        return staff.post("/api/shop/reposition", json={"reg": "N738PC", "quote": token, **extra})

    before = balances()
    assert pay().status_code == 400  # Last scenario changed the candidate catalogue.
    stop_settings(defaults)
    save_fuel(policy(seed="regenerated", days=2))
    with closing(A.db()) as con, con:
        con.execute("UPDATE fuel_market SET benchmark=4")
    assert pay(signed["token"] + "x").status_code == 400
    assert pay(reference={}, fuel={}).status_code == 400
    import shop

    with patch.object(shop, "REPOSITION_QUOTE_SECONDS", 0):
        assert pay().status_code == 400
    with closing(A.db()) as con, con:
        con.execute("UPDATE airframes SET hours_since_check=11 WHERE reg='N738PC'")
    assert pay().status_code == 400
    with closing(A.db()) as con, con:
        con.execute("UPDATE airframes SET hours_since_check=10 WHERE reg='N738PC'")
    assert balances() == before
    with (
        patch.object(fuel_market, "today", return_value=MONDAY + timedelta(days=7)),
        patch.object(fuel_market, "read", side_effect=AssertionError("Confirmation must not refresh the signed costs")),
    ):
        receipt = pay()
    assert receipt.status_code == 200, receipt.json.get("error")
    assert receipt.json["estimate"] == signed["estimate"]
    assert receipt.json[stop_key] == signed[stop_key]
    assert [r["estimate"] for r in receipt.json["legs"]] == [r["estimate"] for r in signed["legs"]]
    after = balances()
    assert after == (
        before[0] - signed["cost"],
        before[1] - signed["estimate"]["cost"],
        len(signed["legs"]),
        1,
        before[4] + 1,
    ), (before, after, signed["cost"], signed["estimate"]["cost"])
    print("Settled", signed["estimate"]["cost"], "company,", signed["cost"], "wallet")

    def history():
        with closing(A.db()) as con:
            return [tuple(r) for r in con.execute("SELECT detail,cost FROM system_flights ORDER BY leg_sequence")]

    original = history()
    assert len(original) == len(signed["legs"])
    for (detail, cost), leg in zip(original, signed["legs"]):
        snapshot = json.loads(detail)["assumptions"]["fuel_pricing"]
        assert snapshot == leg["estimate"]["inputs"]["fuel_pricing"]
        assert snapshot["period_start"] == "2026-12-14" and snapshot["algorithm"] == fuel.ALGORITHM
    assert staff.post(url, json=dict(request, confirmed_seed="regenerated"), headers=headers).status_code == 200
    assert pay().json == receipt.json and history() == original and balances() == after
    with closing(A.db()) as con:
        row = con.execute("SELECT detail FROM pireps WHERE pilot_id='PAC0001'").fetchone()
        assert json.loads(row[0])["economics"] == filed
    print("ok  Exhaustive routing, signed quote, period and seed changes, historical replay")


if __name__ == "__main__":
    if "--worker" in sys.argv:
        print(json.dumps(worker()))
    else:
        with tempfile.TemporaryDirectory(prefix="pac-variance-") as data:
            os.environ.update(PAC_DATA_DIR=data, PAC_STAGING="1", EIA_API_KEY="")
            shutil.copy2(ROOT / "data" / "runways.json", data)
            import app

            with (
                patch.object(fuel_market, "HTTPSConnection") as http,
                patch.object(fuel_market, "today", return_value=MONDAY),
            ):
                catalogue(app.AIRPORTS)
                precedence(app.AIRPORTS)
                routes(app)
                http.assert_not_called()
