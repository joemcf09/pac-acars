"""Isolated provider, pricing, upgrade, settlement and real signed-quote checks."""

import json
import os
import shutil
import sqlite3
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch
from test_multi_leg_ferry import ferry_tank_limit


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import economics
import fuel_market as market
import fuel_pricing as fuel


def observation(value="3.00", age=3, **changes):
    result = {
        "value": value,
        "period": (market.today() - timedelta(days=age)).isoformat(),
        "series": market.SERIES,
        "units": "$/GAL",
    }
    result.update(changes)
    return result


def payload(*rows):
    return {"response": {"frequency": "daily", "data": list(rows)}}


def provider():
    for value in (None, False, True, [], {}, "", "NaN", "inf", "-Infinity", "no", -1, 0, 1e100):
        assert market.latest(payload(observation(value))) is None
    for changes in (
        {"currency": "CAD"},
        {"units": "$/BBL"},
        {"units": None},
        {"series": "wrong"},
        {"period": "2026-02-30"},
        {"period": "20260101"},
        {"age": -1},
    ):
        assert market.latest(payload(observation(**changes))) is None
    for bad in (
        None,
        [],
        {},
        payload(),
        payload({}),
        payload(None),
        {"response": {"data": "oops"}},
        dict(payload(observation()), error="bad key"),
    ):
        assert market.latest(bad) is None
    with patch.object(market, "today", return_value=date(2026, 12, 28)):
        assert market.latest(
            payload(observation(2, 7), observation(age=4), observation(None, 0), observation(1, 6))
        ) == ("2026-12-24", 3.0)
    with patch.dict(os.environ, EIA_API_KEY="synthetic-only"), patch.object(market, "HTTPSConnection") as http:
        conn = http.return_value
        response = conn.getresponse.return_value
        response.status = 200
        response.read.return_value = json.dumps(payload(observation())).encode()
        assert market.fetch() == ((observation()["period"], 3), None)
        http.assert_called_with("api.eia.gov", timeout=8)
        assert market.SERIES in conn.request.call_args.args[1]
        for body in (b"", b"{", b"null", b'{"error":"synthetic-only"}', b" " * 65537):
            response.read.return_value = body
            assert market.fetch()[0] is None
        for code, expected in (
            (301, "unavailable"),
            (401, "credential"),
            (403, "credential"),
            (429, "rate limit"),
            (503, "unavailable"),
        ):
            response.status = code
            assert expected in market.fetch()[1]
        for exc in (TimeoutError("synthetic-only"), OSError("synthetic-only")):
            conn.request.side_effect = exc
            result, error = market.fetch()
            assert not result and "synthetic-only" not in error
    print("ok  EIA validation, holiday gaps, errors, bounds and credential handling")


def policy():
    result = fuel.defaults()
    result.update(
        mode=fuel.REGIONAL,
        worldwide=0.15,
        airports={
            "PANC": {"adjustment": 0.20},
            "PHNL": {"adjustment": 0.45},
            "EGLL": {"adjustment": 0.15},
            "KCVG": {"fixed": 3.10},
        },
    )
    for name, multiplier, premium in zip(
        fuel.REGIONS, (1, 1.1, 1.1, 0.95, 1.25, 1.05, 1.20), (0.25, 0.30, 0.35, 0.20, 0.40, 0.30, 0.35)
    ):
        result["regions"][name] = {"multiplier": multiplier, "premium": premium}
    return result


def exercise(A):
    from flightgen import fly

    import analysis
    import va
    from tracker import FlightRecorder

    url = "/api/staff/fuel"
    staff = A.app.test_client()
    assert staff.get(url).status_code == 401
    assert staff.post("/api/auth/setup", json={"password": "Synthetic-Fuel-Staff-1"}).status_code == 200
    initial = staff.get(url).json
    assert initial["policy"] == fuel.defaults() and not initial["configured"]
    headers = {"X-Fuel-CSRF": initial["csrf"]}

    def save(p, status=200, manual=2.85):
        r = staff.post(url, json={"manual": manual, "policy": p}, headers=headers)
        assert r.status_code == status, r.json
        return r.json

    with closing(A.db()) as con, con:
        for pid in ("PAC0091", "PAC0092"):
            con.execute(
                "INSERT INTO pilots(id,name,status,password_hash,staff) VALUES (?,?,'Active','test',0)", (pid, pid)
            )
        con.execute("INSERT INTO roles(pilot_id,role) VALUES ('PAC0092','dispatcher')")
    for pid in ("PAC0091", "PAC0092"):
        other = A.app.test_client()
        with other.session_transaction() as session:
            session["pid"] = pid
        assert other.get(url).status_code == 403
        assert other.post(url, headers=headers, json={}).status_code == 403
        assert other.post(url + "/refresh", headers=headers, json={}).status_code == 403
    assert staff.post(url, json={}).status_code == 403
    assert staff.post(url + "/refresh", json={}, headers={**headers, "Sec-Fetch-Site": "cross-site"}).status_code == 403
    assert staff.post(url + "/refresh", headers=headers, json={}).status_code == 400
    assert staff.post("/api/settings", json={"fuel_economy": policy()}).status_code == 403
    for bad in (True, -1, "1", None, 1e100):
        save(policy(), 400, bad)
        assert staff.post("/api/settings", json={"fuel_price_gal": bad}).status_code == 400
    for bad in (
        {"mode": "oops"},
        {"worldwide": -2},
        {"regions": {}},
        {"airports": {"ZZZZ": {"fixed": 1}}},
        {"airports": {"EGLL": {"fixed": 0}}},
        {"airports": {"EGLL": {"fixed": 1, "adjustment": 2}}},
        {"airports": {"';--": {"adjustment": 1}}},
        {"endpoint": "other"},
    ):
        save(dict(policy(), **bad), 400)
    for k, v in (("multiplier", 0), ("multiplier", "3"), ("premium", -1), ("premium", True), ("premium", float("nan"))):
        bad = policy()
        bad["regions"][fuel.NA][k] = v
        save(bad, 400)
    print("ok  Staff scope, CSRF, invalid settings and client tampering")

    for name, codes in zip(
        fuel.REGIONS,
        ("KJFK KLAX PANC CYYZ", "MMMX SBGR", "EGLL EDDF", "OMDB OTHH", "FAOR HKJK", "VHHH WSSS RJAA", "PHNL YSSY NZAA"),
    ):
        for code in codes.split():
            assert fuel.region(A.AIRPORTS[code]) == name, code
    assert fuel.region({}) == fuel.UNKNOWN
    assert market.claim(A.db, A.settings) is None
    assert staff.get(url + "?icao=ZZZZ").status_code == 400

    def lookup(code):
        return staff.get(url + "?icao=" + code).json

    def estimate():
        r = staff.post(
            "/api/economics/estimate",
            json={
                "mission_id": "PAC1022",
                "aircraft": "B733F",
                "ofp": {"trip_fuel_lbs": 6700},
                "fuel_price": 100,
                "fuel_pricing": {"price": 99},
            },
        )
        assert r.status_code == 200, r.json
        e = r.json
        print("estimate", e["fuel_pricing"]["mode"], e["fuel_pricing"]["price"], e["costs"]["fuel"])
        return e["costs"]["fuel"]

    assert estimate() == 2850
    # Upgrade a populated DB without a cache. This transaction only touches the temporary test database.
    with closing(A.db()) as con, con:
        con.execute("DROP TABLE fuel_market")
        con.execute("INSERT INTO pireps(pilot_id,booking_key,detail,cost,profit) VALUES ('PAC0091','old','{}',11,12)")
    A._MIGRATED.clear()
    with closing(A.db()) as con:
        A.prepare_database(con)
        assert tuple(con.execute("SELECT detail,cost,profit FROM pireps WHERE booking_key='old'").fetchone()) == (
            "{}",
            11,
            12,
        )
        assert con.execute("SELECT count(*) FROM fuel_market").fetchone()[0] == 1
    print("ok  Fresh install, populated upgrade, manual startup and airport classifications")

    def refresh(value, age=3):
        with closing(A.db()) as con, con:
            con.execute("UPDATE fuel_market SET attempted_at=NULL")
        attempt = market.claim(A.db, A.settings)
        assert attempt
        result = market.latest(payload(observation(value, age)))
        with patch.object(market, "fetch", return_value=(result, None if result else "EIA unavailable.")):
            market.refresh(A.db, A.settings, attempt)
        with closing(A.db()) as con:
            return market.read(con)

    indexed = dict(policy(), mode=fuel.MARKET)
    save(indexed)
    with ThreadPoolExecutor(max_workers=6) as pool:
        claims = list(pool.map(lambda _: market.claim(A.db, A.settings, manual=True), range(6)))
    assert sum(bool(x) for x in claims) == 1
    market.refresh(A.db, A.settings, next(x for x in claims if x))
    assert staff.post(url + "/refresh", json={}, headers=headers).status_code == 429
    assert lookup("KCVG")["fallback"] == "no benchmark" and estimate() == 2850
    assert refresh(3, 31)["freshness"] == "critically stale"
    assert lookup("KCVG")["fallback"] == "last known"
    assert refresh(3, 8)["freshness"] == "stale"
    assert refresh(3, 7)["freshness"] == "fresh"
    assert refresh(3)["status"] == "updated"
    assert refresh(3)["status"] == "unchanged"
    assert refresh(5, 5)["status"] == "failed"
    assert lookup("KCVG")["price"] == 3.15 and estimate() == 3150
    assert market.claim(A.db, A.settings) is None
    # Simulate the next due watcher tick without sleeping or making network requests.
    now = time.time()
    with (
        patch.object(market.time, "time", return_value=now + market.INTERVAL),
        patch.object(market, "fetch", return_value=((observation()["period"], 3), None)) as fetch,
        patch.object(market.time, "sleep", side_effect=StopIteration),
    ):
        try:
            market.watcher(A.db, A.settings)
        except StopIteration:
            pass
        fetch.assert_called_once_with()
        assert market.claim(A.db, A.settings) is None
    assert not A.public_settings().get("fuel_economy")
    save(dict(policy(), airports={"EGLL": {"adjustment": -5}}), 400)
    save(dict(policy(), airports={"EGLL": {"adjustment": -0.3}}))
    assert lookup("egll")["price"] == 3.35
    save(policy())
    assert estimate() == 3100
    assert (
        fuel.resolve("EGLL", fuel.EUROPE, dict(policy(), airports={"EGLL": {"adjustment": -5}}), refresh(3), 2.85)[
            "price"
        ]
        == 2.85
    )
    pricing = fuel.context(A.settings(), A.AIRPORTS, A.db)
    assert pricing.at("ZZZZ")["price"] == 3.15
    assert pricing.minimum() == 3.05
    for code, expected in {
        "EGLL": 3.8,
        "PANC": 3.45,
        "PHNL": 4.4,
        "KCVG": 3.1,
        "KLAX": 3.25,
        "RJAA": 3.45,
        "FAOR": 4.15,
        "MMMX": 3.6,
        "OMDB": 3.05,
    }.items():
        value = pricing.at(code)
        assert value["price"] == expected
        print(code, value["price"], round(economics.cost_lines("", {}, 0, 60, 6700, 0, expected)["fuel"]))
    assert round(economics.cost_lines("", {}, 0, 60, 10, 0, 3.8)["fuel"]) == 6
    crew = dict(A.ROUTES["PAC1022"], contract=True, operator={"name": "Fixture"})
    rules = A.economic_rules(A.settings())
    assert not economics.estimate(crew, "B733F", A.FLEET, rules, 1000)["costs"]
    assert not economics.flight_economics(
        {"fuel_used_lbs": 6700}, {"mission": crew, "aircraft": "B733F"}, A.FLEET, rules, 1000
    )["costs"]
    print("ok  Freshness, concurrency, offline fallback, overrides, accounting and crew contracts")

    # Book without any fuel commitment, then settle at the departure price on filing.
    booking = {
        "mission": A.ROUTES["PAC1022"],
        "aircraft": "B733F",
        "ofp": None,
        "flight_number": "PAC1022",
        "requested_at": time.time(),
        "airframe": None,
    }
    A.save_booking(booking, "PAC0001")
    # Simulate a change during this in-progress flight. A booking did not lock the expense.
    save(indexed)
    rec = FlightRecorder(booking)
    runways = analysis.runways(ROOT / "data")
    for sample in fly("KCVG", runways["KCVG"][0][0], "KCLT", runways["KCLT"][0][0]):
        rec.update(sample)
    rec.fuel.update(out=10000, **{"in": 3300})
    A.SESSIONS["PAC0001"] = dict(A.SESSION_BLANK, recorder=rec)
    with patch.object(va, "finish_pirep", side_effect=RuntimeError("interrupted")):
        try:
            with A.app.test_request_context("/api/pirep", method="POST", json={"fuel_price": 0.01}):
                A.file_pirep()
        except RuntimeError as exc:
            assert str(exc) == "interrupted"
        else:
            raise AssertionError("Expected an interruption after commit")
    save(policy())
    filed = staff.post("/api/pirep", json={"fuel_price": 0.01})
    assert filed.status_code == 200, filed.json
    assert filed.json["economics"]["costs"]["fuel"] == 3150
    assert staff.post("/api/pirep", json={}).status_code == 400

    def historical():
        with closing(A.db()) as con:
            rows = con.execute("SELECT detail,cost,profit FROM pireps WHERE pilot_id='PAC0001'").fetchall()
            assert len(rows) == 1
            return json.loads(rows[0]["detail"])["economics"], rows[0]["cost"], rows[0]["profit"]

    settled = historical()
    assert settled[0]["costs"]["fuel"] == 3150 and settled[0]["fuel_pricing"]["airport"] == "KCVG"
    print("PIREP fuel, total, profit", settled[0]["costs"]["fuel"], *settled[1:])

    va.add_tx("PAC0001", "adjustment", 30000, "Synthetic funds")
    with closing(A.db()) as con, con:
        con.execute(
            "UPDATE airframes SET status='Available',location='KCVG',hours_since_check=10,hours_since_heavy=20 WHERE reg='N738PC'"
        )

    def quote():
        response = staff.post(
            "/api/shop/reposition/quote", json={"reg": "N738PC", "destination": "EGLL", "fuel_price": 0.1}
        )
        assert response.status_code == 200, response.json
        q = response.json
        print("ferry", q["estimate"]["costs"]["fuel"], q["estimate"]["cost"], q["cost"])
        for leg in q["legs"]:
            e = leg["estimate"]
            v = e["inputs"]["fuel_pricing"]
            assert v == lookup(leg["from"])
            assert e["costs"]["fuel"] == round(e["fuel_used_lbs"] / 6.7 * v["price"])
            print(leg["from"], leg["to"], v["price"], e["costs"]["fuel"])
        return q

    with ferry_tank_limit(A, 2000):
        old = quote()
        assert len({leg["estimate"]["inputs"]["fuel_pricing"]["region"] for leg in old["legs"]}) >= 2
        assert refresh(4)["status"] == "corrected"
        new = quote()
        assert new["estimate"]["costs"]["fuel"] > old["estimate"]["costs"]["fuel"]
        last = refresh(None)
        assert last["benchmark"] == 4 and last["status"] == "failed" and lookup("EGLL")["price"] == 4.9
        save(fuel.defaults())
        assert estimate() == 2850

        def pay(token):
            return staff.post("/api/shop/reposition", json={"reg": "N738PC", "quote": token, "fuel_price": 0.01})

        assert pay(old["token"] + "tampered").status_code == 400
        receipt = pay(old["token"])
        assert receipt.status_code == 200, receipt.json
        assert receipt.json["estimate"] == old["estimate"]
        assert pay(old["token"]).json == receipt.json
        assert historical() == settled
        with closing(A.db()) as con:
            assert con.execute("SELECT count(*) FROM system_flights").fetchone()[0] == len(old["legs"])
            assert con.execute("SELECT sum(cost) FROM system_flights").fetchone()[0] == old["estimate"]["cost"]
    backup = A.backup_data("fuel")
    with closing(sqlite3.connect(backup / "logbook.db")) as con:
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert con.execute("SELECT benchmark FROM fuel_market").fetchone()[0] == 4
    A._MIGRATED.clear()
    assert staff.get(url).json["market"]["benchmark"] == 4
    print("ok  PIREP, signed multileg price lock, idempotent receipts, backup and restart")


if __name__ == "__main__":
    provider()
    with tempfile.TemporaryDirectory(prefix="pac-fuel-") as data:
        os.environ.update(PAC_DATA_DIR=data, PAC_STAGING="1", EIA_API_KEY="")
        shutil.copy2(ROOT / "data" / "runways.json", data)
        import app

        with patch.object(market, "HTTPSConnection") as http:
            exercise(app)
            http.assert_not_called()
