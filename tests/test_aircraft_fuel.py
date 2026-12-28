"""File two ACARS sectors on one airframe and exercise shadow inventory safeguards."""
import io
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import time
import zipfile
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

ROOT = Path(os.getenv("PAC_INVENTORY_FIXTURE_ROOT", Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(ROOT))

TAIL = "NTESTPC"


def run(settle=False, aircraft=None):
    import analysis
    import app as A
    import va
    from flightgen import fly
    from tracker import FlightRecorder

    baseline = os.getenv("PAC_INVENTORY_BASELINE") == "1"
    compare_only = os.getenv("PAC_SETTLEMENT_COMPARE_ONLY") == "1"
    code = aircraft or ("B738F" if settle else "B733F")
    if not baseline:
        import aircraft_fuel as fuel

        with closing(sqlite3.connect(":memory:")) as old:
            old.execute("CREATE TABLE airframes(asset_id TEXT)")
            old.execute("INSERT INTO airframes VALUES ('legacy')")
            for _ in range(2):
                fuel.migrate(old)
            assert old.execute("SELECT fuel_onboard_lbs, fuel_value_usd FROM airframes").fetchone() == (None, None)
        for invalid in (-1, float("inf"), float("nan"), True, "0", 100001):
            assert fuel._quantity(invalid, 100000) is None
        assert fuel.reconcile(3000, 600, 2000, 1000, 6.7)[0] == 200
        assert fuel.reconcile(None, None, 0, 0, None)[0] == 0
        for previous, value, out, arrival, price in [(None, None, None, 20, 3), (None, None, 10, 20, 3),
                                                     (20, None, 50, 8, 3), (None, None, 50, 8, None)]:
            assert fuel.reconcile(previous, value, out, arrival, price)[0] is None

    staff = A.app.test_client()
    password = "Synthetic-Fuel-Inventory-123"
    assert staff.post("/api/auth/setup", json={"password": password}).status_code == 200
    pilot = A.app.test_client()
    url = "/api/staff/fuel"

    def set_accounting(on):
        saved = staff.get(url).json
        response = staff.post(url, json={"policy": saved["policy"], "manual": saved["manual"],
                                         "fuel_inventory_accounting_enabled": on},
                              headers={"X-Fuel-CSRF": saved["csrf"]})
        assert response.status_code == 200 and response.json["fuel_inventory_accounting_enabled"] is on
        return response.json

    if settle and not baseline:
        assert staff.get(url).json["fuel_inventory_accounting_enabled"] is False
        if not compare_only:
            set_accounting(True)

    with closing(A.db()) as con, con:
        con.execute("INSERT INTO pilots(id,name,status,password_hash) VALUES ('PAC0091','Fixture Pilot','Active','fixture')")
        con.execute("INSERT INTO airframes(reg,type,location,status) VALUES (?, ?,'KCVG','Available')", (TAIL, code))
    with pilot.session_transaction() as session:
        session["pid"] = "PAC0091"

    def airframe(reg=TAIL):
        with closing(A.db()) as con:
            return dict(con.execute("SELECT * FROM airframes WHERE reg=?", (reg,)).fetchone())

    front = airframe()
    if not baseline:
        assert front["fuel_onboard_lbs"] is None
    runways = analysis.runways(ROOT / "data")
    vehicle = front["asset_id"]
    t0 = time.time() - 72000
    finances = []

    def flight(client, who, origin, destination, price, departure, arrival, *, sector, planned=None, demo=False, retry=False):
        assert staff.post("/api/settings", json={"fuel_price_gal": price}).status_code == 200
        mission = dict(A.ROUTES["PAC1022"], origin=A.airport_obj(origin), destination=A.airport_obj(planned or destination))
        booking = dict(mission=mission, aircraft=code, ofp=None, flight_number=f"PACF{sector}",
                       airframe=TAIL, asset_id=vehicle, requested_at=time.time())
        A.save_booking(booking, who, notify=False)
        rec = FlightRecorder(booking)
        for sample in fly(origin, runways[origin][0][0], destination, runways[destination][0][0], t0=t0 + sector * 7200):
            rec.update(sample)
        rec.fuel.update(out=departure, **{"in": arrival})
        rec = FlightRecorder.from_export(booking, rec.export())
        A.SESSIONS[who] = dict(A.SESSION_BLANK, recorder=rec, source_name="Demo" if demo else "Fixture")
        if retry:
            before = airframe()
            with patch.object(va, "finish_pirep", side_effect=RuntimeError("fixture interruption")):
                try:
                    interrupted = client.post("/api/pirep", json={})
                except RuntimeError as exc:
                    assert str(exc) == "fixture interruption"
                else:
                    assert interrupted.status_code == 500 and "fixture interruption" in interrupted.json["error"]
            committed = airframe()
            assert committed["cycles"] == before["cycles"] + 1
            if sector == 2 and not baseline and not compare_only:
                assert committed["fuel_value_usd"] == 1500
                set_accounting(False)
                assert staff.post("/api/settings", json={"fuel_price_gal": 4}).status_code == 200
        result = client.post("/api/pirep", json={})
        assert result.status_code == 200, result.json
        after = airframe()
        if retry:
            assert after["cycles"] == committed["cycles"]
            if not baseline:
                assert all(committed[k] == after[k] for k in fuel.COLUMNS)
        if sector <= 2:
            with closing(A.db()) as con:
                wallet = [list(row) for row in con.execute("SELECT kind,amount FROM wallet WHERE pilot_id=? ORDER BY id", (who,))]
                pilot_location = con.execute("SELECT location FROM pilots WHERE id=?", (who,)).fetchone()[0]
            finances.append(dict(economics=result.json["economics"], wallet=wallet, pilot_location=pilot_location,
                                 airframe={k: after[k] for k in ("location", "cycles", "hours", "hours_since_check", "status")}))
        return after

    first = flight(staff, "PAC0001", "KCVG", "KCLT", 3.35, 10000, 4000, sector=1, retry=True)
    if settle and not baseline and not compare_only:
        verify_planning(A, staff, pilot, password, code, first)
    second = flight(pilot, "PAC0091", "KCLT", "KATL", 6.7, 8000, 2000, sector=2,
                    retry=settle and not baseline and not compare_only)
    assert first["location"] == "KCLT" and second["location"] == "KATL"
    assert second["last_pilot"] == "PAC0091"
    print("ECONOMICS", json.dumps(finances, sort_keys=True))
    if baseline or compare_only:
        return
    if settle:
        a, b = [record["economics"] for record in finances]
        assert a["fuel_settlement"]["method"] == "departure_price"
        assert b["fuel_settlement"]["method"] == "weighted_average"
        assert b["fuel_settlement"]["policy_enabled"] is True
        assert b["fuel_settlement"]["blended_usd_per_lb"] == .75
        assert b["fuel_settlement"]["uplift_value_usd"] == 4000
        assert b["costs"]["fuel"] == 4500 and b["fuel_pricing"]["price"] == 6.7
        with closing(A.db()) as con:
            row = con.execute("SELECT detail,cost,profit FROM pireps WHERE pilot_id='PAC0091'").fetchone()
            stored = json.loads(row["detail"])
            assert stored["economics"] == b and row["cost"] == b["total_cost"] and row["profit"] == b["profit"]
        assert ["profit_share", round(b["profit"] * va.PROFIT_SHARE, 2)] in finances[1]["wallet"]
        print(f"ok  {code} settled at $0.75/lb and posted $4,500 fuel expense. Retry preserved policy and price.")
        return
    assert first["fuel_onboard_lbs"] == 4000 and first["fuel_value_usd"] == 2000, {k: first[k] for k in fuel.COLUMNS}
    assert second["fuel_onboard_lbs"] == 2000 and second["fuel_value_usd"] == 1500, {k: second[k] for k in fuel.COLUMNS}
    print("ok  PAC0001 at KCLT with 4,000 lb and $2,000. PAC0091 at KATL with 2,000 lb and $1,500.")
    assert pilot.get("/api/staff/airframes").status_code == 403
    assert all("fuel_onboard_lbs" not in row for row in pilot.get("/api/airframes").json)
    assert next(row for row in staff.get("/api/staff/airframes").json["airframes"] if row["reg"] == TAIL)["fuel_value_usd"] == 1500

    downloaded = staff.get("/api/staff/backup/download")
    assert downloaded.status_code == 200
    with zipfile.ZipFile(io.BytesIO(downloaded.data)) as backup:
        backed_up = backup.extract("logbook.db", Path(A.DATA) / "restore-check")
    with closing(sqlite3.connect(backed_up)) as restarted:
        assert restarted.execute("SELECT fuel_onboard_lbs,fuel_value_usd FROM airframes WHERE asset_id=?",
                                 (vehicle,)).fetchone() == (2000, 1500)

    evidence = os.getenv("PAC_AIRCRAFT_FUEL_SCREENSHOT")
    if evidence:
        screenshot(A, password, evidence)

    demo = flight(staff, "PAC0001", "KATL", "KCLT", 3.35, 9000, 1, sector=3, demo=True)
    assert all(second[k] == demo[k] for k in fuel.COLUMNS)
    with closing(A.db()) as con, con:
        import fleet_market
        fleet_market.migrate(con)
        con.execute("UPDATE airframes SET ownership='wet_lease' WHERE reg=?", (TAIL,))
    partner = flight(pilot, "PAC0091", "KATL", "KCVG", 3.35, 9000, 1, sector=4)
    assert all(demo[k] == partner[k] for k in fuel.COLUMNS if k != "fuel_continuity")
    assert partner["fuel_continuity"] == 0
    with closing(A.db()) as con, con:
        con.execute("UPDATE airframes SET ownership='owned' WHERE reg=?", (TAIL,))
    renamed = staff.post(f"/api/staff/airframes/{TAIL}/rename", json={"to": "NRENPC"})
    assert renamed.status_code == 200, renamed.json
    current = airframe("NRENPC")
    assert current["asset_id"] == vehicle and current["fuel_value_usd"] == 1500
    with closing(A.db()) as con, con:
        old = con.execute("SELECT * FROM airframes WHERE asset_id=?", (vehicle,)).fetchone()
        now = time.time()
        fuel.invalidate(con, vehicle, second["fuel_updated_at"] - 1, "Older operation")
        assert con.execute("SELECT fuel_value_usd FROM airframes WHERE asset_id=?", (vehicle,)).fetchone()[0] == 1500
        va.apply_airframe_movement(con, old, "KMIA", 50, "Ferry fixture", now - 60, system_flight_id="fixture")
    assert airframe("NRENPC")["fuel_onboard_lbs"] is None
    diverted = flight_for_renamed_fixture(A, fuel, airframe("NRENPC"))
    assert diverted["location"] == "KATL" and diverted["fuel_onboard_lbs"] == 200
    # A staff edit of type or location clears an observation and ordinary staff saves cannot set FOB.
    assert staff.post("/api/staff/airframes", json=dict(reg="NRENPC", location="KLAX", type="B733F",
                                                       fuel_onboard_lbs=999)).status_code == 200
    assert airframe("NRENPC")["fuel_onboard_lbs"] is None
    assert staff.delete("/api/staff/airframes/NRENPC").status_code == 200
    assert staff.post("/api/staff/airframes", json=dict(reg="NRENPC", location="KCVG", type="B733F", ownership="owned")).status_code == 200
    assert airframe("NRENPC")["asset_id"] != vehicle and airframe("NRENPC")["fuel_onboard_lbs"] is None
    print("ok  duplicate, fixture upgrade, invalid/missing/zero, demo, wet lease, diversion, rename, ferry, authorization and backup")


def verify_planning(A, staff, pilot, password, code, first):
    from types import SimpleNamespace
    import aircraft_fuel as fuel

    assert pilot.post("/api/staff/fuel", json={}).status_code == 403
    assert staff.post("/api/settings", json={fuel.ACCOUNTING_SETTING: True}).status_code == 403
    mission = dict(A.ROUTES["PAC1022"], origin=A.airport_obj("KCLT"), destination=A.airport_obj("KATL"),
                   aircraft=[code])
    body = dict(mission_id=mission["id"], aircraft=code, airframe=TAIL, ofp_block_fuel_lbs=9000)
    with patch.object(A, "resolve_mission", return_value=mission):
        response = staff.post("/api/plan/loadsheet", json=body)
    assert response.status_code == 200, response.json
    planned = response.json
    assert planned["fuel_order"]["planned_block_lbs"] == planned["fuel"]["block"]
    order = planned["ofp_fuel_order"]
    assert order["planned_block_lbs"] == 9000 and order["required_uplift_lbs"] == 5000
    assert order["existing_fob_lbs"] == 4000 and order["retained_value_usd"] == 2000
    assert order["uplift_value_usd"] == 2500
    surplus = A.planning_fuel_order(mission, code, TAIL, 3000)
    assert surplus["required_uplift_lbs"] == 0 and surplus["surplus_lbs"] == 1000
    capacity = A.FLEET[code]["usable_fuel_lbs"]
    assert A.planning_fuel_order(mission, code, TAIL, capacity)["required_uplift_lbs"] == capacity - 4000
    assert A.planning_fuel_order(mission, code, TAIL, capacity + 1).get("required_uplift_lbs") is None
    assert A.planning_fuel_order(mission, "B733F", TAIL, 9000)["existing_fob_lbs"] is None

    now = time.time()
    report = {"dep": "KCLT", "fuel_used_lbs": 1000, "economics": {"fuel_pricing": {"price": 6.7}, "costs": {"fuel": 1000}}}
    booking = {"mission": mission, "asset_id": first["asset_id"], "airframe": TAIL}
    rec = SimpleNamespace(booking=booking, oooi={"in": now-1, "out": now-10}, fuel={"out": 3000, "in": 2000})
    with closing(A.db()) as con:
        assert fuel.settlement(con, first, booking, report, rec, capacity, True, now)["recognized_expense_usd"] == 500
        for altered, test_limit in [(dict(first, fuel_value_usd=-1), capacity),
                                    (dict(first, fuel_continuity=0), capacity),
                                    (dict(first, fuel_onboard_lbs=capacity + 1), capacity),
                                    (dict(first, fuel_updated_at=now-5), capacity), (first, None)]:
            assert fuel.settlement(con, altered, booking, report, rec, test_limit, True, now)["method"] == "departure_price"
        db_row = con.execute("SELECT * FROM airframes WHERE asset_id=?", (first["asset_id"],)).fetchone()
        assert db_row["fuel_value_usd"] == first["fuel_value_usd"]
        # A failed observation write cannot arm an earlier observation after movement.
        con.execute("SAVEPOINT simulate_movement")
        con.execute("UPDATE airframes SET cycles=cycles+1 WHERE asset_id=?", (first["asset_id"],))
        con.execute("""CREATE TEMP TRIGGER block_shadow_update BEFORE UPDATE OF fuel_onboard_lbs ON airframes
                       BEGIN SELECT RAISE(FAIL, 'inventory write unavailable'); END""")
        with patch.object(fuel.LOG, "exception"):
            fuel._store(con, first["asset_id"], now, 1000, 500, first["fuel_observation_pirep_id"], "Failure fixture")
        stale = con.execute("SELECT * FROM airframes WHERE asset_id=?", (first["asset_id"],)).fetchone()
        assert stale["fuel_onboard_lbs"] == 4000 and stale["fuel_continuity"] == 0
        assert fuel.retained_inventory(con, stale, "KCLT", capacity, now+1)[0] is None
        con.execute("ROLLBACK TO simulate_movement")
        con.execute("RELEASE simulate_movement")
    print("ok  Preliminary and OFP orders, surplus, defueling, capacity fallback, and failed-write continuity guard")
    if os.getenv("PAC_FUEL_ORDER_SCREENSHOT"):
        fuel_order_screenshot(A, password, planned)


def fuel_order_screenshot(A, password, planned):
    from threading import Thread
    from playwright.sync_api import sync_playwright
    from werkzeug.serving import make_server

    server = make_server("127.0.0.1", 0, A.app, threaded=True)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            url = f"http://127.0.0.1:{server.server_port}"
            context = browser.new_context(base_url=url, viewport={"width": 1280, "height": 900})
            context.route("**/*", lambda r: r.continue_() if r.request.url.startswith(url) else r.abort())
            context.add_init_script("localStorage.setItem('pac-consent','1')")
            assert context.request.post("/api/auth/login", data={"pilot_id": "PAC0001", "password": password}).ok
            page = context.new_page()
            page.goto("/")
            page.wait_for_function("typeof fuelOrderHTML === 'function'", timeout=40000)
            page.evaluate("""order => {
                const panel = document.createElement('main');
                panel.id = 'fuel-order-evidence';
                panel.innerHTML = fuelOrderHTML(order);
                document.body.replaceChildren(panel);
            }""", planned["ofp_fuel_order"])
            panel = page.locator("#fuel-order-evidence")
            assert "5,000 lb" in panel.inner_text() and "9,000 lb" in panel.inner_text()
            page.set_viewport_size({"width": 390, "height": 780})
            assert panel.evaluate("panel => panel.scrollWidth <= panel.clientWidth")
            page.set_viewport_size({"width": 900, "height": 780})
            panel.screenshot(path=os.environ["PAC_FUEL_ORDER_SCREENSHOT"])
    finally:
        server.shutdown()
        thread.join()


def flight_for_renamed_fixture(A, fuel, frame):
    """A filed diversion ties the observation to the actual physical movement."""
    from types import SimpleNamespace

    import va

    now = time.time() - 20
    rec = SimpleNamespace(booking={"airframe": frame["reg"], "asset_id": frame["asset_id"]},
                          oooi={"out": now - 3600, "in": now}, fuel={"out": 500, "in": 200})
    # The ferry cleared this tail's prior fuel at KMIA. Read the same tail within the movement transaction.
    with closing(A.db()) as con, con:
        row = con.execute("SELECT * FROM airframes WHERE asset_id=?", (frame["asset_id"],)).fetchone()
        va.apply_airframe_movement(con, row, "KATL", 50, "Diverted fixture", now + 1,
                                   fuel_observation=({"dep": "KMIA", "economics": {"fuel_pricing": {"price": 3.35}}}, rec))
        result = dict(con.execute("SELECT * FROM airframes WHERE asset_id=?", (frame["asset_id"],)).fetchone())
        rec.booking["asset_id"] = "different-asset"
        fuel.observe(con, result, {"dep": "KATL"}, rec, None, now + 2, "KATL", 100000)
        assert con.execute("SELECT fuel_onboard_lbs FROM airframes WHERE asset_id=?",
                           (frame["asset_id"],)).fetchone()[0] is None
        # Put the observed value back so the following Staff location edit tests invalidation.
        fuel._store(con, frame["asset_id"], now + 3, 200, 100, None, "Fixture observation")
        con.execute("""CREATE TEMP TRIGGER reject_inventory BEFORE UPDATE OF fuel_value_usd ON airframes
                       BEGIN SELECT RAISE(FAIL, 'fixture inventory write failure'); END""")
        fuel.invalidate(con, frame["asset_id"], now + 4, "Failure fixture")
        assert con.execute("SELECT fuel_value_usd FROM airframes WHERE asset_id=?",
                           (frame["asset_id"],)).fetchone()[0] == 100
    return result


def screenshot(A, password, evidence):
    from threading import Thread

    from playwright.sync_api import sync_playwright
    from werkzeug.serving import make_server

    server = make_server("127.0.0.1", 0, A.app, threaded=True)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            url = f"http://127.0.0.1:{server.server_port}"
            context = browser.new_context(base_url=url, viewport={"width": 1700, "height": 1050})
            context.route("**/*", lambda r: r.continue_() if r.request.url.startswith(url) else r.abort())
            context.add_init_script("localStorage.setItem('pac-consent','1')")
            assert context.request.post("/api/auth/login", data={"pilot_id": "PAC0001", "password": password}).ok
            page = context.new_page()
            page.goto("/#staff")
            from staff_navigation import open_staff_group, open_staff_page
            open_staff_group(page, "Fleet & Maintenance")
            open_staff_page(page, "airframes")
            row = page.locator(f'[data-reg="{TAIL}"]')
            assert "2,000 lb observed" in row.inner_text()
            assert "$1,500.00 estimated" in row.inner_text()
            page.locator("#staffRoot").screenshot(path=evidence)
    finally:
        server.shutdown()
        thread.join()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as data:
        os.environ.update(PAC_DATA_DIR=data, PAC_STAGING="1", EIA_API_KEY="")
        shutil.copy(ROOT / "data/runways.json", data)
        run()
