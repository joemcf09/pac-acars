"""Shop settlement, retries, aircraft limits, accounting snapshot and pilot isolation."""
from concurrent.futures import ThreadPoolExecutor
import datetime as dt
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


def exercise(A):
    import shop
    import va
    import economics
    import monthly_report
    import network_stats

    pilot = "PAC0001"
    tail = "N738PC"
    c = A.app.test_client()
    assert c.post("/api/auth/setup", json={"password": "Ferry-Regression-1"}).status_code == 200
    va.set_location(pilot, "KMIA")
    va.add_tx(pilot, "adjustment", 10_000, "Fixture funds")
    with A.db() as con:
        con.execute("""UPDATE airframes SET location='KCVG',status='Available',hours=25,cycles=8,hours_since_check=499,
                       hours_since_heavy=1200,last_flight='PAC-HUMAN',last_pilot='PAC0002',stand='A1' WHERE reg=?""", (tail,))
        con.execute("INSERT INTO shop_owned (pilot_id,item,qty,bought) VALUES (?,'ferry_discount_pass',1,1)", (pilot,))
    balance = va.balance(pilot)

    def quote():
        return c.post("/api/shop/reposition/quote", json={"reg": tail})

    def confirm(client, token):
        return client.post("/api/shop/reposition", json={"reg": tail, "quote": token})

    def isolated_counts():
        with A.db() as con:
            return {table: con.execute("SELECT COUNT(*) FROM " + table).fetchone()[0] for table in
                    ("pireps", "pirep_effects", "type_ratings", "cargo_shipments", "cargo_movements", "company_ledger")}

    assert c.get("/api/airframes").status_code == 200  # settle normal fleet housekeeping before comparing cash
    original = isolated_counts()
    company_cash = c.get("/api/finance").json["cash"]
    market_cash = c.get("/api/staff/market").json["cash"]
    career = va.career(pilot)
    badges = va.badges(pilot)
    leaders = va.leaderboards()
    month = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m")
    with A.db() as con:
        pilot_month = monthly_report.stats(con, pilot, month)
        network = network_stats.stats(con, A.AIRPORTS)["flights"]
    with patch.dict(A.FLEET["B738F"], range_nm=100):
        assert quote().json["range_advisories"]
    with patch.dict(A.FLEET["B738F"], usable_fuel_lbs=100):
        assert "fuel and weight plan" in quote().json["error"]
    va.set_location(pilot, "XXXX")
    assert "Unknown airport" in quote().json["error"]
    va.set_location(pilot, "KCVG")
    assert "already at" in quote().json["error"]
    va.set_location(pilot, "KMIA")
    with A.db() as con:
        con.execute("UPDATE airframes SET status='Damaged' WHERE reg=?", (tail,))
    assert quote().status_code == 400
    with A.db() as con:
        con.execute("UPDATE airframes SET status='Available' WHERE reg=?", (tail,))
    q = quote().json
    estimate = q["estimate"]
    assert q["arrival_status"] == "A-check due" and q["use_pass"]
    expected = economics.cost_lines("B738F", A.FLEET["B738F"], estimate["distance_nm"],
                                     estimate["block_min"], estimate["fuel_used_lbs"], 0, economics.DEFAULT_FUEL_PRICE)
    assert estimate["cost"] == sum(round(v) for v in expected.values()) and not estimate["costs"]["handling"]
    with patch.object(shop, "REPOSITION_QUOTE_SECONDS", 0):
        assert confirm(c, q["token"]).status_code == 400
    with patch.object(va, "apply_airframe_movement", side_effect=ValueError("Fixture failure")):
        assert confirm(c, q["token"]).status_code == 400
    assert va.balance(pilot) == balance and shop.owned(pilot)["ferry_discount_pass"] == 1
    with A.db() as con:
        assert not con.execute("SELECT 1 FROM system_flights").fetchone()

    def submit(_):
        client = A.app.test_client()
        with client.session_transaction() as session:
            session["pid"] = pilot
        return confirm(client, q["token"])

    with ThreadPoolExecutor(2) as pool:
        one, two = pool.map(submit, range(2))
    assert one.status_code == two.status_code == 200 and one.json == two.json
    flight_id = one.json["flight_id"]
    assert va.balance(pilot) == balance - q["cost"] and not shop.owned(pilot).get("ferry_discount_pass")
    with A.db() as con:
        legs = con.execute("SELECT * FROM system_flights").fetchall()
        assert len(legs) == 1 and legs[0]["id"] == flight_id
        ferry = dict(legs[0])
        assert ferry["requester"] == pilot and ferry["cycles"] == 1 and ferry["revenue"] == ferry["payload_lbs"] == 0
        assert ferry["cost"] == estimate["cost"] and ferry["flight_min"] < ferry["block_min"]
        frame = con.execute("SELECT * FROM airframes WHERE reg=?", (tail,)).fetchone()
        assert frame["status"] == "A-check due" and frame["location"] == "KMIA" and frame["stand"] is None
        assert frame["hours"] == 25 + estimate["flight_min"] / 60 and frame["cycles"] == 9
        assert frame["last_flight"] == "PAC-HUMAN" and frame["last_pilot"] == "PAC0002"
        assert con.execute("SELECT pirep_id FROM maint WHERE system_flight_id=?", (flight_id,)).fetchone()[0] is None

    assert va.career(pilot) == career and va.badges(pilot) == badges
    assert c.post("/api/settings", json={"fuel_price_gal": 9}).status_code == 200
    assert confirm(c, q["token"]).json == one.json
    with A.db() as con:
        stored = con.execute("SELECT detail,cost FROM system_flights WHERE id=?", (flight_id,)).fetchone()
        assert json.loads(stored["detail"])["assumptions"]["fuel_usd_per_gal"] == economics.DEFAULT_FUEL_PRICE
        assert stored["cost"] == estimate["cost"]
    assert isolated_counts() == original
    history = c.get(f"/api/airframes/{tail}").json
    assert history["totals"]["automatic"] == 1 and history["totals"]["non_revenue_flights"] == 1
    assert history["flights"][0]["source"] == "system" and history["latest"]["flight_number"] == one.json["flight_number"]
    view = c.get(f"/api/system-flights/{flight_id}").json
    assert view["requester"] == pilot and view["detail"]["route"] and "receipt" not in view["detail"]
    assert c.post(f"/api/staff/airframes/{tail}/rename", json={"to": "N738ZZ"}).status_code == 200
    assert c.get("/api/airframes/N738ZZ").json["flights"][0]["id"] == flight_id
    assert c.get(f"/api/system-flights/{flight_id}").json["registration"] == tail
    finance = c.get("/api/finance").json
    assert finance["cash"] == company_cash - estimate["cost"], (finance["cash"], company_cash, estimate["cost"], finance["company_ledger"])
    assert c.get("/api/staff/market").json["cash"] == market_cash - estimate["cost"]
    assert finance["by_type"][0]["cost"] == estimate["cost"]
    statement = finance["statements"][0]
    assert statement["ferries"] == 1 and statement["ferry_cost"] == estimate["cost"]
    assert statement["operating_profit"] == -estimate["cost"]
    assert finance["ledger"][0]["id"] == flight_id and finance["ledger"][0]["source"] == "system"
    with A.db() as con:
        metrics = A.system_flights.analytics(con, 0)
        assert metrics["cost"] == metrics["average_cost"] == estimate["cost"]
        assert metrics["by_airframe"][0]["label"] == "N738ZZ" and metrics["by_route"][0]["label"] == "KCVG–KMIA"
        assert metrics["operations_pct"] == metrics["operating_expenses_pct"] == 100
        assert monthly_report.stats(con, pilot, month) == pilot_month
        assert network_stats.stats(con, A.AIRPORTS)["flights"] == network
        assert not con.execute("SELECT 1 FROM wallet WHERE kind IN ('flight_pay','profit_share')").fetchone()
    assert va.leaderboards() == leaders

    endpoint = "/api/staff/automated-operations"
    assert A.app.test_client().get(endpoint).status_code == 401
    with A.db() as con:
        con.execute("INSERT INTO pilots(id,name,status,password_hash) VALUES ('PAC0002','Second pilot','Active','fixture')")
    ordinary = A.app.test_client()
    with ordinary.session_transaction() as session:
        session["pid"] = "PAC0002"
    assert ordinary.get(endpoint).status_code == 403
    assert ordinary.post("/api/settings", json={"auto_ferry_enabled": False}).status_code == 403
    sanitized = ordinary.get(f"/api/system-flights/{flight_id}").json
    assert "wallet_fee" not in sanitized and "requester" not in sanitized
    filtered = c.get(endpoint, query_string={"aircraft": "N738ZZ", "requester": pilot, "route_from": "KCVG",
                                             "route_to": "KMIA", "sort": "oldest", "operation": "REPOSITION"}).json
    assert filtered["total"] == 1 and filtered["rows"][0]["id"] == flight_id
    assert c.get(endpoint + "?from_date=2026-12-31&through_date=2026-01-01").status_code == 400
    assert c.get(endpoint + "/analytics").json["ferries"] == 1
    assert c.post("/api/settings", json={"auto_ferry_cost_multiplier": True}).status_code == 400
    assert c.post("/api/settings", json={"auto_ferry_cost_multiplier": 0}).status_code == 400
    assert c.post("/api/settings", json={"auto_ferry_enabled": False, "auto_ferry_cost_multiplier": 1.2}).status_code == 200
    assert quote().status_code == 400 and "disabled" in quote().json["error"]
    assert c.get(endpoint).json["cost_multiplier"] == 1.2
    assert confirm(c, q["token"]).json == one.json
    backup = A.full_backup_zip(A.DATA / "ferry-test-backup.zip")
    assert c.post("/api/settings", json={"auto_ferry_enabled": True, "auto_ferry_cost_multiplier": 1}).status_code == 200
    with backup.open("rb") as archive:
        assert c.post("/api/staff/backup/restore", data={"backup": (archive, "ferry-test-backup.zip")}).status_code == 200
    assert c.get(endpoint).json["enabled"] is False
    assert c.get(endpoint).json["cost_multiplier"] == 1.2
    assert c.get(f"/api/system-flights/{flight_id}").json["cost"] == estimate["cost"]


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
    with tempfile.TemporaryDirectory(prefix="pac-auto-ferry-") as data:
        os.environ.update(PAC_DATA_DIR=data, PAC_STAGING="1")
        shutil.copy2(ROOT / "data" / "runways.json", data)
        import app

        exercise(app)
        print("Automatic ferry estimates, maintenance, rollback, retries and pilot isolation passed.")
