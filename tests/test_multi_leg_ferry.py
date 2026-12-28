"""Real routes and atomic multi-leg accounting through the Shop API."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
import datetime as dt
from pathlib import Path
import os
import shutil
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

from werkzeug.security import generate_password_hash

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


@contextmanager
def ferry_tank_limit(app, modeled_nm):
    """Give the fixture enough fuel for the selected leg length and a nearby alternate."""
    profile = app.FLEET["B738F"]
    alternate = app.aircraft_performance.MIN_ALTERNATE_NM
    capacity = app.planning_fuel(profile, modeled_nm / app.economics.PLANNED_ROUTE_FACTOR, alternate)["block"]
    with patch.dict(profile, usable_fuel_lbs=capacity), patch.dict(app.va.C, scheduled_alternate_nm=lambda *args: alternate):
        yield


def exercise_search():
    import ferry_routes

    airports = [{"icao": code} for code in ("A", "B", "C", "D")]
    origin, _, _, destination = airports
    distances = {"AB": 4, "AC": 5, "AD": 8, "BC": 4, "BD": 4, "CD": 5}
    costs = {"AB": 6, "AC": 4, "BD": 6, "CD": 4}

    def distance(a, b):
        return 0 if a == b else distances["".join(sorted((a["icao"], b["icao"])))]

    def leg(a, b):
        cost = costs.get(a["icao"] + b["icao"])
        return {"to": b["icao"], "estimate": {"cost":cost, "block_min":distance(a,b)}} if cost else None

    def search(blocked, screen=None):
        def project(state, dest, candidate):
            return {"status":"A-check due" if dest["icao"] == blocked else "Available",
                    "hours_since_heavy":state["hours_since_heavy"] + candidate["estimate"]["block_min"]}

        return ferry_routes.find(origin, destination, airports, 6, 2, distance, leg, project,
                                 {"hours_since_heavy":0}, lambda _: 0, screen)

    assert [r["to"] for r in search(None)] == ["C", "D"]  # longer, lower company cost
    assert [r["to"] for r in search("C")] == ["B", "D"]
    assert [r["to"] for r in search(None, lambda a, b: None if b["icao"] == "C" else [])] == ["B", "D"]
    with patch.object(ferry_routes, "MAX_EXPANSIONS", 1):
        try:
            search(None)
        except ferry_routes.SearchLimit:
            pass
        else:
            raise AssertionError("A capped search must report uncertainty")


def financial_snapshot(client, tail):
    finance = client.get("/api/finance").json
    finance.pop("fuel_price")
    return finance, client.get("/api/staff/market").json["cash"], client.get(f"/api/airframes/{tail}").json["profit"]


def check_expenses(before, after, quote, month):
    old, old_ceo, old_tail = before
    new, new_ceo, new_tail = after
    cost = sum(leg["estimate"]["cost"] for leg in quote["legs"])
    assert cost == quote["estimate"]["cost"]
    assert old["cash"] - new["cash"] == old_ceo - new_ceo == cost
    assert old["company_ledger"] == new["company_ledger"]
    assert new["totals"]["revenue"] == old["totals"]["revenue"]
    assert new["totals"]["cost"] - old["totals"]["cost"] == cost
    old_type = next((row for row in old["by_type"] if row["aircraft"] == quote["type"]), {})
    new_type = next(row for row in new["by_type"] if row["aircraft"] == quote["type"])
    assert new_type["cost"] - old_type.get("cost", 0) == cost
    assert old_type.get("profit", 0) - new_type["profit"] == cost
    assert old_tail - new_tail == cost
    prior = next((row for row in old["statements"] if row["month"] == month), {})
    statement = next(row for row in new["statements"] if row["month"] == month)
    assert statement["ferries"] - prior.get("ferries", 0) == quote["leg_count"]
    assert statement["ferry_cost"] - prior.get("ferry_cost", 0) == cost
    assert sum(statement["operating"].values()) - sum(prior.get("operating", {}).values()) == cost
    assert prior.get("operating_profit", 0) - statement["operating_profit"] == cost


def exercise(A):
    import ferry_routes
    import va

    pilot, tail = "PAC0001", "N738PC"
    client = A.app.test_client()
    assert client.post("/api/auth/setup", json={"password": "Ferry-Multi-Local-2"}).status_code == 200
    va.add_tx(pilot, "adjustment", 30_000, "Fixture funds")
    with closing(A.db()) as con, con:
        con.execute("""UPDATE airframes SET location='KCVG',status='Available',hours_since_check=20,
                       hours_since_heavy=10,cycles=8 WHERE reg=?""", (tail,))
        con.execute("INSERT INTO shop_owned(pilot_id,item,qty,bought) VALUES (?,'ferry_discount_pass',1,1)", (pilot,))
    def state():
        with closing(A.db()) as con:
            frame = tuple(con.execute("SELECT location,cycles,hours,status FROM airframes WHERE reg=?", (tail,)).fetchone())
            return (frame, va.balance(pilot, con), tuple(con.execute(
                "SELECT qty FROM shop_owned WHERE pilot_id=? AND item='ferry_discount_pass'", (pilot,)).fetchone()),
                *(con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in
                  ("system_flights", "system_flight_operations", "pireps", "maint", "company_ledger", "cargo_shipments", "cargo_movements")))

    def quote():
        return client.post("/api/shop/reposition/quote", json={"reg":tail, "destination":"KSFO"})

    def confirm(browser, q):
        return browser.post("/api/shop/reposition", json={"reg":tail, "quote":q["token"]})

    assert client.post("/api/settings", json={"auto_ferry_max_legs":True}).status_code == 400
    assert client.post("/api/settings", json={"auto_ferry_max_legs":7}).status_code == 400
    accounts = financial_snapshot(client, tail)
    month = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m")
    career = {key: value for key, value in va.career(pilot).items() if key != "pilot"}
    pilot_location = va.pilot_location(pilot)
    before = state()
    with ferry_tank_limit(A, 800):
        assert quote().json["leg_count"] == 3
    with ferry_tank_limit(A, 1220):
        assert client.post("/api/settings", json={"auto_ferry_max_legs":1}).status_code == 200
        assert "nonstop fuel and weight" in quote().json["error"]
        assert client.post("/api/settings", json={"auto_ferry_max_legs":2}).status_code == 200
        # Run the full rollback and financial reconciliation on a costlier preferred route.
        policy = dict(A.settings()["technical_stop_policy"], airports=[{"icao": "KABQ", "classification": "preferred"}])
        assert client.post("/api/settings", json={"technical_stop_policy": policy}).status_code == 200
        response = quote()
        assert response.status_code == 200, response.json
        q = response.json
        assert q["estimate"]["cost"] > q["technical_stop_policy"]["reference"]["cost"]
        assert q["leg_count"] == 2 and q["from"] == "KCVG" and q["to"] == "KSFO"
        assert q["legs"][0]["to"] == q["legs"][1]["from"]
        assert quote().json["legs"] == q["legs"]
        assert client.post("/api/shop/reposition", json={"reg":tail, "quote":q["token"] + "x"}).status_code == 400
        assert q["estimate"]["cost"] == sum(leg["estimate"]["cost"] for leg in q["legs"])
        assert all(leg["estimate"]["modeled_nm"] <= 1220 for leg in q["legs"])
        with closing(A.db()) as con, con:
            con.execute("UPDATE airframes SET hours_since_check=499.9 WHERE reg=?", (tail,))
        assert "Maintenance" in quote().json["error"]
        with closing(A.db()) as con, con:
            con.execute("UPDATE airframes SET hours_since_check=20 WHERE reg=?", (tail,))
        assert client.post("/api/settings", json={"auto_ferry_max_legs":3}).status_code == 200
        assert confirm(client, q).status_code == 400
        assert client.post("/api/settings", json={"auto_ferry_max_legs":2}).status_code == 200
        execute = va.apply_airframe_movement

        def fail_second(con, frame, destination, *args, **kwargs):
            if destination == "KSFO":
                raise ValueError("Synthetic second-leg error.")
            return execute(con, frame, destination, *args, **kwargs)

        with patch.object(va, "apply_airframe_movement", side_effect=fail_second), \
                patch.object(ferry_routes, "find", side_effect=AssertionError("confirmation must not search")):
            assert "Synthetic second-leg error" in confirm(client, q).json["error"]
        assert state() == before
        assert financial_snapshot(client, tail) == accounts

        def concurrent(_):
            browser = A.app.test_client()
            with browser.session_transaction() as session:
                session["pid"] = pilot
            return confirm(browser, q)

        with ThreadPoolExecutor(2) as pool:
            a, b = pool.map(concurrent, range(2))
        assert a.status_code == b.status_code == 200 and a.json == b.json, (a.json, b.json)
        receipt = a.json
        assert confirm(client, q).json == receipt

    defaults = A.DEFAULT_SETTINGS["technical_stop_policy"]
    policy = dict(defaults, airports=[{"icao": k, "classification": v} for k, v in defaults["airports"].items()])
    assert client.post("/api/settings", json={"technical_stop_policy": policy}).status_code == 200
    assert confirm(client, q).json == receipt
    after = state()
    assert after[0][:2] == ("KSFO", 10)
    assert abs(after[0][2] - before[0][2] - q["estimate"]["flight_min"] / 60) < 1e-9
    assert after[1] == before[1] - q["cost"] and after[2] == (0,)
    assert after[3:] == (before[3]+2, before[4]+1, *before[5:])
    assert {key: value for key, value in va.career(pilot).items() if key != "pilot"} == career
    assert va.pilot_location(pilot) == pilot_location
    check_expenses(accounts, financial_snapshot(client, tail), q, month)
    with closing(A.db()) as con:
        legs = con.execute("SELECT * FROM system_flights ORDER BY leg_sequence").fetchall()
        assert [x["operation_id"] for x in legs] == [receipt["operation_id"]] * 2
        assert sum(x["cost"] for x in legs) == q["estimate"]["cost"]
        assert sum(x["wallet_fee"] for x in legs) == q["cost"]
    listing = client.get("/api/staff/automated-operations", query_string={
        "route_from": q["legs"][0]["to"], "route_to":"KSFO",
    }).json
    assert listing["total"] == 1 and len(listing["rows"][0]["legs"]) == 2
    metrics = client.get("/api/staff/automated-operations/analytics").json
    assert metrics["repositionings"] == 1 and metrics["ferries"] == 2 and metrics["multi_leg"] == 1
    history = client.get(f"/api/airframes/{tail}").json
    assert [r["leg_sequence"] for r in history["flights"]] == [1, 2]
    assert history["latest"]["arr"] == "KSFO"

    import shop

    # Quote before midnight UTC, execute after. Arrange for an A-check to become
    # due on the last leg while each intermediate station remains dispatchable.
    now = dt.datetime.now(dt.timezone.utc)
    cutoff = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    previous = (cutoff - dt.timedelta(seconds=1)).strftime("%Y-%m")
    with closing(A.db()) as con, con:
        con.execute("UPDATE airframes SET location='KCVG' WHERE reg=?", (tail,))
    assert client.post("/api/settings", json={"auto_ferry_max_legs":3}).status_code == 200
    with ferry_tank_limit(A, 800):
        preliminary = quote().json
        pre_final_hours = sum(leg["estimate"]["flight_min"] for leg in preliminary["legs"][:-1]) / 60
        start_hours = va.A_CHECK_HOURS - pre_final_hours - preliminary["legs"][-1]["estimate"]["flight_min"] / 120
        with closing(A.db()) as con, con:
            con.execute("UPDATE airframes SET hours_since_check=?,hours_since_heavy=100 WHERE reg=?", (start_hours, tail))
            start = con.execute("SELECT hours,cycles FROM airframes WHERE reg=?", (tail,)).fetchone()
            wallet_count = con.execute("SELECT COUNT(*) FROM wallet WHERE pilot_id=? AND kind='shop'", (pilot,)).fetchone()[0]
        before_charge = va.balance(pilot)
        accounts = financial_snapshot(client, tail)
        clock = SimpleNamespace(time=lambda: cutoff.timestamp() - 1)
        with patch.object(shop, "time", clock):
            q = quote().json
            assert q["leg_count"] == 3 and q["arrival_status"] == "A-check due", q
            clock.time = lambda: cutoff.timestamp() + 1
            receipt = confirm(client, q)
            assert receipt.status_code == 200, receipt.json
        after_accounts = financial_snapshot(client, tail)
        check_expenses(accounts, after_accounts, q, month)
        assert [x for x in accounts[0]["statements"] if x["month"] == previous] == [
            x for x in after_accounts[0]["statements"] if x["month"] == previous]
        assert client.post("/api/settings", json={"fuel_price_gal":9, "auto_ferry_enabled":False}).status_code == 200
        assert confirm(client, q).json == receipt.json
        assert financial_snapshot(client, tail) == after_accounts
    assert va.balance(pilot) == before_charge - q["cost"]
    accrued = q["estimate"]["flight_min"] / 60
    with closing(A.db()) as con:
        row = con.execute("SELECT * FROM airframes WHERE reg=?", (tail,)).fetchone()
        assert row["location"] == "KSFO" and row["status"] == "A-check due" and row["cycles"] == start["cycles"] + 3
        for field, initial in (("hours", start["hours"]), ("hours_since_check", start_hours), ("hours_since_heavy", 100)):
            assert abs(row[field] - initial - accrued) < 1e-9
        flight_id = receipt.json["legs"][-1]["flight_id"]
        assert con.execute("SELECT source,pirep_id FROM maint WHERE system_flight_id=?", (flight_id,)).fetchone()[:] == ("system", None)
        assert con.execute("SELECT COUNT(*) FROM wallet WHERE pilot_id=? AND kind='shop'", (pilot,)).fetchone()[0] == wallet_count + 1


def authorization(A):
    import ferry_routes
    import va

    password = "Ferry-Destination-Fixture-1"
    digest = generate_password_hash(password)
    pilot_id, manager_id, staff_id = "PAC0091", "PAC0092", "PAC0093"
    tail = "N738PC"
    with closing(A.db()) as con, con:
        for pid in (pilot_id, manager_id, staff_id):
            con.execute("INSERT INTO pilots(id,name,status,password_hash,location,staff) VALUES (?,?,?,?,?,?)",
                        (pid, pid, "Active", digest, "KSFO", pid == staff_id))
        con.execute("INSERT INTO roles(pilot_id,role) VALUES (?,'fleet_mgr')", (manager_id,))
        con.execute("DELETE FROM maint WHERE reg=?", (tail,))
        con.execute("""UPDATE airframes SET location='KCVG',status='Available',hours_since_check=0,
                     hours_since_heavy=0 WHERE reg=?""", (tail,))

    def sign_in(pid):
        c = A.app.test_client()
        response = c.post("/api/auth/login", json={"pilot_id":pid, "password":password})
        assert response.status_code == 200, response.json
        return c

    pilot, manager, staff = (sign_in(pid) for pid in (pilot_id, manager_id, staff_id))
    assert staff.post("/api/settings", json={"auto_ferry_enabled":True}).status_code == 200
    assert manager.post("/api/settings", json={"auto_ferry_max_legs":1}).status_code == 403
    for pid in (staff_id, pilot_id):
        va.add_tx(pid, "adjustment", 10_000, "Fixture credit")

    def quote(c, **params):
        return c.post("/api/shop/reposition/quote", json={"reg":tail, **params})

    def execute(c, q, **params):
        return c.post("/api/shop/reposition", json={"reg":tail, "quote":q["token"], **params})

    def effects():
        with closing(A.db()) as con:
            return (con.execute("SELECT location,cycles FROM airframes WHERE reg=?", (tail,)).fetchone()[:],
                    con.execute("SELECT COUNT(*) FROM system_flight_operations").fetchone()[0],
                    va.balance(pilot_id, con), va.balance(staff_id, con))

    initial = effects()
    with patch.object(ferry_routes, "find", side_effect=AssertionError("denied requests cannot plan")):
        assert quote(pilot, destination="KLAX", staff=True, pilot_id=staff_id).status_code == 403
        assert quote(manager, destination="KLAX").status_code == 403
        assert quote(A.app.test_client(), destination="KLAX").status_code == 401
    assert effects() == initial
    assert quote(pilot, destination=" ksfo ").json["to"] == "KSFO"
    assert quote(manager).json["to"] == "KSFO"
    remote = quote(staff, destination="KMIA").json
    assert remote["to"] == "KMIA"
    assert execute(pilot, remote).status_code == 400
    with closing(A.db()) as con, con:
        con.execute("UPDATE pilots SET staff=0 WHERE id=?", (staff_id,))
    assert execute(staff, remote).status_code == 403
    with closing(A.db()) as con, con:
        con.execute("UPDATE pilots SET staff=1 WHERE id=?", (staff_id,))
        con.execute("UPDATE airframes SET status='Damaged' WHERE reg=?", (tail,))
    assert quote(staff, destination="KMIA").status_code == 400
    with closing(A.db()) as con, con:
        con.execute("UPDATE airframes SET status='Available' WHERE reg=?", (tail,))

    with ferry_tank_limit(A, 1220):
        q = quote(pilot).json
        assert q["to"] == "KSFO" and q["leg_count"] == 2
        va.set_location(pilot_id, "KSEA")
        assert execute(pilot, q, destination="KSFO", staff=True).status_code == 403
        assert effects() == initial
        va.set_location(pilot_id, "KSFO")
        r = execute(pilot, q, destination="KLAX", staff=True)
        assert r.status_code == 200 and r.json["to"] == "KSFO", r.json
        assert va.pilot_location(pilot_id) == "KSFO"
    va.set_location(pilot_id, "KSEA")
    completed = effects()
    assert execute(pilot, q).json == r.json and effects() == completed
    assert completed[1:] == (initial[1] + 1, initial[2] - q["cost"], initial[3])
    flight = r.json["legs"][0]["flight_id"]
    for c, show_wallet, show_requester in ((pilot, True, True), (staff, True, True), (manager, False, True)):
        result = c.get(f"/api/system-flights/{flight}").json
        assert ("wallet_fee" in result) == show_wallet and ("requester" in result) == show_requester
        assert "receipt" not in result["detail"] and "request_key" not in result


def route_constraints(A):
    import conflict_zones
    import ferry_routes

    staff = A.app.test_client()
    assert staff.post("/api/auth/login", json={"pilot_id":"PAC0093", "password":"Ferry-Destination-Fixture-1"}).status_code == 200
    assert staff.post("/api/settings", json={"auto_ferry_max_legs":4}).status_code == 200
    with closing(A.db()) as con, con:
        con.execute("UPDATE airframes SET location='VHHH' WHERE reg='N738PC'")

    def quote():
        return staff.post("/api/shop/reposition/quote", json={"reg":"N738PC", "destination":"KCVG"})

    open_zones = quote().json
    assert open_zones["leg_count"] >= 3
    assert staff.post("/api/staff/conflict-zones", json={"enabled":True}).status_code == 200
    response = quote()
    assert response.status_code == 200, response.json
    route = response.json["legs"]
    assert response.json["leg_count"] == 4
    for leg in route:
        a, b = (A.AIRPORTS[leg[key]] for key in ("from", "to"))
        assessment = conflict_zones.assess(a, b, None, A.settings(), A.RESOURCE_DATA)
        assert not assessment or assessment["level"] != "restricted"
        alternate = A.va.C["scheduled_alternate_nm"](b["icao"], b["lat"], b["lon"], A.FLEET["B738F"]["min_rwy_ft"])
        fuel = A.planning_fuel(A.FLEET["B738F"], leg["estimate"]["distance_nm"], alternate)
        assert fuel["block"] <= A.FLEET["B738F"]["usable_fuel_lbs"]

    with closing(A.db()) as con, con:
        con.execute("UPDATE airframes SET location='LIMC' WHERE reg='N738PC'")
    route = quote().json["legs"]
    excluded = route[0]["to"]
    with patch.dict(A.AIRPORTS[excluded], fuel_available=False):
        response = quote()
        assert response.status_code == 200, response.json
        assert excluded not in [leg["to"] for leg in response.json["legs"]]
    with patch.dict(A.AIRPORTS[excluded], rwy_ft=1):
        response = quote()
        assert response.status_code == 200, response.json
        assert excluded not in [leg["to"] for leg in response.json["legs"]]
    with patch.object(ferry_routes, "MAX_EXPANSIONS", 1):
        response = quote()
        assert response.status_code == 400 and "other routes may exist" in response.json["error"]
    with ferry_routes.SEARCH_SLOTS, ferry_routes.SEARCH_SLOTS:
        response = quote()
        assert response.status_code == 400 and "busy" in response.json["error"]


if __name__ == "__main__":
    exercise_search()
    with tempfile.TemporaryDirectory(prefix="pac-multi-ferry-") as data:
        os.environ.update(PAC_DATA_DIR=data, PAC_STAGING="1")
        shutil.copy2(ROOT / "data" / "runways.json", data)
        import app

        exercise(app)
        authorization(app)
        with ferry_tank_limit(app, 2000):
            route_constraints(app)
    print("Multi-leg authorization, transaction rollback, financial and maintenance reconciliation passed.")
