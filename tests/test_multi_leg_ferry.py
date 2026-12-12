"""Real routes and atomic multi-leg accounting through the Shop API."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import os
import shutil
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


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

    def search(blocked):
        def project(state, dest, candidate):
            return {"status":"A-check due" if dest["icao"] == blocked else "Available",
                    "hours_since_heavy":state["hours_since_heavy"] + candidate["estimate"]["block_min"]}

        return ferry_routes.find(origin, destination, airports, 6, 2, distance, leg, project,
                                 {"hours_since_heavy":0}, lambda _: 0)

    assert [r["to"] for r in search(None)] == ["C", "D"]  # longer, lower company cost
    assert [r["to"] for r in search("C")] == ["B", "D"]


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
                  ("system_flights", "system_flight_operations", "pireps", "maint", "company_ledger")))

    def quote():
        return client.post("/api/shop/reposition/quote", json={"reg":tail, "destination":"KSFO"})

    def confirm(browser, q):
        return browser.post("/api/shop/reposition", json={"reg":tail, "quote":q["token"]})

    assert client.post("/api/settings", json={"auto_ferry_max_legs":True}).status_code == 400
    assert client.post("/api/settings", json={"auto_ferry_max_legs":7}).status_code == 400
    before = state()
    with patch.dict(A.FLEET["B738F"], range_nm=800):
        assert quote().json["leg_count"] == 3
    with patch.dict(A.FLEET["B738F"], range_nm=1220):
        assert client.post("/api/settings", json={"auto_ferry_max_legs":1}).status_code == 200
        assert "single-leg" in quote().json["error"]
        assert client.post("/api/settings", json={"auto_ferry_max_legs":2}).status_code == 200
        response = quote()
        assert response.status_code == 200, response.json
        q = response.json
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

    after = state()
    assert after[0][:2] == ("KSFO", 10)
    assert abs(after[0][2] - before[0][2] - q["estimate"]["flight_min"] / 60) < 1e-9
    assert after[1] == before[1] - q["cost"] and after[2] == (0,)
    assert after[3:] == (before[3]+2, before[4]+1, *before[5:])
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


if __name__ == "__main__":
    exercise_search()
    with tempfile.TemporaryDirectory(prefix="pac-multi-ferry-") as data:
        os.environ.update(PAC_DATA_DIR=data, PAC_STAGING="1")
        shutil.copy2(ROOT / "data" / "runways.json", data)
        import app

        exercise(app)
    print("Multi-leg quote, signed itinerary, atomic execution and grouped accounting passed.")
