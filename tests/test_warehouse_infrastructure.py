"""Isolated integration checks for prospective infrastructure overrides."""
from contextlib import closing
import json
from math import isclose
import os
import sqlite3
import subprocess
import sys
import time
from unittest.mock import patch

from otto_fixtures import stock, submit, dispatch_body
from test_cargo_intelligence import setup
from test_staff_schedules import PASSWORD, json_ok


BASE = "/api/staff/cargo-demand"
CAPACITIES = {"KCVG":1_500_000, "PANC":1_500_000, "VHHH":1_200_000, "LIMC":1_000_000,
              "OMDW":1_000_000, "KMIA":900_000, "EDDP":750_000, "KLAX":600_000,
              "EBLG":600_000, "PHNL":500_000}
COMBINED = {"PANC":{"capacity_lbs":1_500_000,"intermediate_pressure_pct":25},
            "PHNL":{"capacity_lbs":500_000,"intermediate_pressure_pct":25},
            "VHHH":{"capacity_lbs":1_200_000}}


def test_saved_capacity_and_tender_influence(tmp_path):
    import app as A
    import auth
    import warehouses

    staff, otto_token = setup(A)
    now = time.time()
    stock(A, 1, now=now, origin="PANC", destination="KCVG", weight_lbs=620_000)
    stock(A, 1, now=now, origin="VHHH", destination="PANC", weight_lbs=255_000)
    inbound = stock(A, 1, now=now, origin="VHHH", destination="PANC", weight_lbs=5000)[0]
    flight, _, _ = submit(staff, otto_token, dispatch_body("PAC7001", inbound))

    def state():
        return json_ok(staff.get(BASE+"/management"))

    def save(overrides, *, previous=None, client=staff, **kwargs):
        snap = previous or state()
        return client.post(BASE+"/management", headers={"X-Cargo-Confirmation":snap["confirmation"]},
                           json=dict(action="save", revision=snap["revision"], edits=dict(overrides=overrides), **kwargs))

    def preview(origin, destination, **edits):
        return json_ok(staff.post(BASE+"/preview", json=dict(origin=origin, destination=destination,
                                                             date="2026-11-10", edits=edits)))

    def inventory():
        with closing(A.db()) as con:
            return {table: [tuple(r) for r in con.execute(f"SELECT * FROM {table} ORDER BY rowid")]
                    for table in ("cargo_shipments","cargo_movements","otto_flights","cargo_commercial_operations")}

    with closing(A.db()) as con, con:
        con.execute("INSERT INTO pilots(id,name,status,location) VALUES('PAC0123','Test pilot','Active','KCVG')")
    auth._set_password("PAC0123", PASSWORD)
    pilot = A.app.test_client()
    json_ok(pilot.post("/api/auth/login", json={"pilot_id":"PAC0123","password":PASSWORD}))
    assert save(COMBINED, client=pilot).status_code == 403
    for invalid in (0, -10, 5.5, "10", True, float("inf"), 20_000_001):
        assert save({"PANC":{"capacity_lbs":invalid}}).status_code == 400
    for invalid in (-1, 101, True, float("nan")):
        assert save({"PANC":{"intermediate_pressure_pct":invalid}}).status_code == 400

    baseline = preview("VHHH", "KCVG")
    route = baseline["current"]["routes"][0]
    assert route["path"] == ["VHHH","PANC","KCVG"]
    assert route["original_transfer_shed_factor"] == route["transfer_shed_factor"] == 0
    assert not route["in_worker_portfolio"]
    assert route["baseline_lbs_day"] > 0 and route["profiled_lbs_day"] == 0
    for pct in (100, 75, 50, 25, 0):
        comparison = preview("VHHH", "KCVG", overrides={"PANC":{"intermediate_pressure_pct":pct}})
        current = comparison["current"]
        proposed = comparison["proposed"]
        assert current["routes"][0]["transfer_shed_factor"] == 0
        assert proposed["routes"][0]["transfer_shed_factor"] == 1-pct/100
        assert proposed["routes"][0]["intermediate_inventory"]["capacity_lbs"] == 600_000
        assert current["origin_shed_factor"] == proposed["origin_shed_factor"]
    for origin, destination in (("PANC","KCVG"), ("VHHH","PANC")):
        result = preview(origin, destination, overrides={"PANC":{"intermediate_pressure_pct":0}})
        assert result["current"] == result["proposed"]
    regional = preview("VHHH","KCVG", participation={**state()["configuration"]["participation"],"AS":0},
                       overrides=COMBINED)["proposed"]
    assert regional["tender_lbs_day"] == 0 and "Regional exclusion" in regional["routes"][0]["constraints"]
    proposed = preview("VHHH","KCVG", overrides=COMBINED)["proposed"]
    route = proposed["routes"][0]
    assert isclose(route["original_transfer_shed_factor"], 1-(620_000/1_275_000)**1.6)
    assert isclose(route["transfer_shed_factor"], 1-.25*(1-route["original_transfer_shed_factor"]))
    assert proposed["origin_shed_factor"] > baseline["current"]["origin_shed_factor"]

    before = inventory()
    initial = state()
    with patch.object(A.cargo_orders, "tick", side_effect=AssertionError("configuration must not invoke stocking")):
        broad = {code: {"capacity_lbs":weight} for code, weight in CAPACITIES.items()}
        broad["PANC"].update(COMBINED["PANC"])
        broad["PHNL"].update(COMBINED["PHNL"])
        json_ok(save(broad))
        assert save(COMBINED, previous=initial).status_code == 409
        assert json_ok(staff.get(BASE+"/airport/EBLG"))["capacity_lbs"] == 600_000
        reduced = save({"PANC":{"capacity_lbs":500_000}}, confirmed=True)
        assert reduced.status_code == 409
        warning, = reduced.json["capacity_warnings"]
        assert warning["occupancy_pct"] == 124 and warning["admission_lbs"] == 425_000
        json_ok(save({"PANC":{"capacity_lbs":500_000}}, confirmed=True, confirm_capacity=True))
    assert inventory() == before
    assert json_ok(staff.get(f"/api/staff/otto/{flight}"))["status"] == "Committed"
    recorded = state()
    assert recorded["configuration"]["overrides"]["PANC"]["capacity_lbs"] == 500_000

    with closing(A.db()) as con, closing(sqlite3.connect(tmp_path/"restored.sqlite")) as restored:
        con.backup(restored)
    subprocess.run([sys.executable, "-c", """
import sqlite3, sys
import cargo_management
with sqlite3.connect(sys.argv[1]) as con:
    con.row_factory = sqlite3.Row
    config, revision, invalid = cargo_management.current(con, {}, {})
    assert not invalid and revision == sys.argv[2]
    assert config['overrides']['PANC']['capacity_lbs'] == 500000
""", str(tmp_path/"restored.sqlite"), recorded["revision"]], check=True, env=os.environ.copy())

    def view(client, url):
        return json_ok(client.get(url+("&" if "?" in url else "?")+"q=PANC&page=1"))["stations"][0]
    row = view(staff,"/api/staff/cargo-stock")
    assert row == view(pilot,"/api/cargo/stations?warehouse=1")
    assert row["occupancy_pct"] == 124 and row["admission_headroom_lbs"] == 0 and row["inbound_lbs"] == 5000
    assert next(x for x in json_ok(staff.get(BASE+"/performance"))["inventory"] if x["icao"] == "PANC")["capacity_lbs"] == 500_000
    assert json_ok(staff.get("/api/staff/otto/schedules", query_string={"dep":"PANC"}))["origin"]["capacity_lbs"] == 500_000
    assert json_ok(staff.get("/api/staff/otto/options?network=legacy&source_id=PAC7008"))["warehouses"]["PANC"]["capacity_lbs"] == 500_000
    for mode in (True, False):
        with closing(A.db()) as con:
            warehouse = warehouses.station_inventory(con, recorded["configuration"], unified=mode, now=now)["PANC"]
            assert warehouse["capacity_lbs"] == 500_000 and warehouse["admission_headroom_lbs"] == 0
            assert warehouses.embargoed(con, "PANC", config=recorded["configuration"])

    clear = save({}, confirmed=True)
    # Resetting a smaller override increases available storage.
    json_ok(clear)
    assert json_ok(staff.get(BASE+"/airport/PANC"))["capacity_lbs"] == 600_000
    assert inventory() == before

    with closing(A.db()) as con:
        assert any(json.loads(r["after_state"])["configuration"]["overrides"].get("PANC", {}).get("capacity_lbs") == 500_000
                   for r in con.execute("SELECT after_state FROM staff_role_audit WHERE action=?",(A.cargo_management.ACTION,)))
