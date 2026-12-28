"""Prospective, revisioned native demand settings through the real Staff API."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from math import isclose
import subprocess
import sys
from threading import Barrier
from unittest.mock import patch

from test_staff_schedules import json_ok, PASSWORD


BASE = "/api/staff/cargo-demand"
MANAGE = BASE + "/management"


def test_staff_configuration_and_preview():
    import app as A
    import auth
    import cargo_management as M
    import company
    from otto_fixtures import stock

    admin = A.app.test_client()
    json_ok(admin.post("/api/auth/setup", json={"password": PASSWORD}))
    A.save_json(A.SETTINGS_PATH, {"cargo_orders_hub_target": 9, "cargo_orders_station_target": 1})
    with closing(A.db()) as con, con:
        for pid in ("PAC0002", "PAC0003", "PAC0004", "PAC0005"):
            con.execute("INSERT INTO pilots(id,name,status,location) VALUES(?,?,'Active','KCVG')", (pid, pid))
        company.assign(con, "PAC0002", "staff_observer")
        company.assign(con, "PAC0004", "ceo")
        company.assign(con, "PAC0005", "commercial")
        con.execute("INSERT INTO staff_role_permissions VALUES('commercial','cargo.demand.manage')")
    for pid in ("PAC0002", "PAC0003", "PAC0004", "PAC0005"):
        auth._set_password(pid, PASSWORD)

    def login(pid):
        client = A.app.test_client()
        json_ok(client.post("/api/auth/login", json={"pilot_id": pid, "password": PASSWORD}))
        return client

    observer, pilot, ceo, delegate = map(login, ("PAC0002", "PAC0003", "PAC0004", "PAC0005"))

    def state(client=admin):
        return json_ok(client.get(MANAGE))

    def save(client=admin, *, snapshot=None, **command):
        current = snapshot or state(client)
        return client.post(MANAGE, json=dict(command, revision=current["revision"]),
                           headers={"X-Cargo-Confirmation": current["confirmation"]})

    def preview(origin, destination, **edits):
        return json_ok(admin.post(BASE+"/preview", json=dict(origin=origin, destination=destination,
                                                             date="2026-11-10", edits=edits)))

    config = state()
    assert config["configuration"]["profile"] == "custom"
    assert config["configuration"]["fields"]["hub_pct"] == 150
    assert config["configuration"]["fields"]["station_pct"] == 50
    assert (config["legacy"]["hub_target"], config["legacy"]["station_target"]) == (9, 1)
    assert state(ceo)["can_edit"] and state(ceo)["can_manage_features"]
    assert state(delegate)["can_edit"] and not state(delegate)["can_manage_features"]
    assert not state(observer)["can_edit"]
    assert pilot.get(MANAGE).status_code == 403
    assert observer.post(MANAGE, json={"action":"preset"}).status_code == 403
    assert admin.post(MANAGE, json={"action":"preset", "confirmed":True}).status_code == 403
    assert admin.post("/api/settings", json={M.KEY:{}}).status_code == 403
    assert admin.post("/api/settings", json={"cargo_intermediate_rollover_enabled":False}).status_code == 403
    distribution = dict.fromkeys(("NA", "EU", "ME", "AS", "AF", "SA", "OC"), 0) | {"NA": 100}
    export = {"VHHH": {"organic_export_enabled": True, "organic_export_lbs_day": 30_000,
                       "organic_export_distribution": distribution, "reason": "Pacific export trial"}}
    assert save(delegate, action="save", edits={"overrides": export}).status_code == 403
    assert save(action="save", edits={"overrides": {"VHHH": export["VHHH"] | {"reason": ""}}}).status_code == 400

    feature = json_ok(ceo.get("/api/staff/features"))
    assert {r["id"] for r in feature["features"]} == {
        "unified_persistent_cargo", "cargo_intermediate_rollover_enabled",
    }
    modes = config["modes"]
    assert save(action="preset", preset="balanced").status_code == 400
    json_ok(save(ceo, action="preset", preset="balanced", confirmed=True))
    assert state()["modes"] == modes and state()["legacy"] == config["legacy"]
    assert admin.post("/api/settings", json={"cargo_orders_hub_target":8}).status_code == 403
    json_ok(save(ceo, action="legacy", edits={"hub_target":8, "station_target":2, "stations":12}))
    assert state()["legacy"]["hub_target"] == 8 and state()["configuration"]["fields"]["hub_pct"] == 100

    # A connection receives only the commercial endpoint multipliers.
    draft = {"PANC": {"origin_pct":0, "dest_pct":0, "admission_pct":60},
             "VHHH": {"origin_pct":50}, "KCVG": {"dest_pct":150}}
    result = preview("VHHH", "KCVG", overrides=draft)
    assert result["proposed"]["routes"][0]["path"] == ["VHHH","PANC","KCVG"]
    assert isclose(result["proposed"]["tender_lbs_day"], result["current"]["tender_lbs_day"]*.75)
    assert preview("VHHH","PANC",overrides=draft)["proposed"]["tender_lbs_day"] == 0
    assert preview("PANC","KCVG",overrides=draft)["proposed"]["tender_lbs_day"] == 0
    assert preview("VHHH","KCVG",participation={**config["configuration"]["participation"],"AS":0},
                   overrides=draft)["proposed"]["tender_lbs_day"] == 0
    assert preview("VHHH","KCVG",fields={"global_pct":0})["proposed"]["tender_lbs_day"] == 0
    doubled = preview("VHHH","KCVG",fields={"profile":0})["proposed"]
    assert doubled["routes"][0]["profiled_lbs_day"] == 0 and doubled["routes"][0]["baseline_lbs_day"] > 0

    stock(A, 1, now=A.time.time(), origin="PANC", destination="KCVG", weight_lbs=35000)

    def fingerprint():
        with closing(A.db()) as con:
            return {table: [tuple(row) for row in con.execute(f"SELECT * FROM {table} ORDER BY rowid")]
                    for table in ("cargo_shipments","cargo_movements","bookings","cargo_orders_state")
                    if A.cargo_orders._table(con,table)}

    before = fingerprint()
    with patch.object(A.cargo_orders, "tick", side_effect=AssertionError("save ran stocking")):
        json_ok(save(delegate, action="save", edits={"overrides":draft}))
        assert state()["configuration"]["profile"] == "balanced"
        json_ok(save(action="preset", preset="conservative", confirmed=True))
        assert state()["configuration"]["overrides"]["PANC"]["admission_pct"] == 60
        json_ok(save(action="save", edits={"fields":{"global_pct":111}}))
        assert state()["configuration"]["profile"] == "custom"
        assert save(action="save", edits={"overrides":{}}).status_code == 400
        for edits in ({"fields":{"global_pct":True}}, {"fields":{"history_days":14.5}},
                      {"fields":{"admission_pct":86}}, {"fields":{"profile":float("nan")}},
                      {"fields":{"unrecognized":2}}, {"overrides":{"anc":{}}},
                      {"overrides":{"PANC":{"dest_pct":301}}}):
            assert save(action="save", edits=edits).status_code == 400
        first, second = login("PAC0001"), login("PAC0001")
        barrier = Barrier(2)

        def write(client, percentage):
            snap = state(client)
            barrier.wait()
            return save(client, snapshot=snap, action="save", edits={"fields":{"global_pct":percentage}}).status_code

        with ThreadPoolExecutor(2) as pool:
            writes = [pool.submit(write, client, percent) for client,percent in [(first,112),(second,113)]]
            assert sorted(job.result() for job in writes) == [200,409]
        old_revision = state()["revision"]
        json_ok(save(action="reset_regions", confirmed=True))
        assert state()["revision"] == old_revision  # A neutral reset is an exact no-op.
    assert fingerprint() == before
    stock(A, 1, now=A.time.time(), origin="PANC", destination="KCVG", weight_lbs=365_000)
    active = json_ok(ceo.get("/api/staff/features"))
    control = next(row for row in active["features"] if row["id"] == A.cargo_orders.SETTING)
    json_ok(ceo.post("/api/staff/features", headers={"X-Staff-Feature-Confirmation":active["confirmation"]},
        json=dict(id=control["id"], enabled=True, revision=control["revision"], confirmed=True, reason="Isolated threshold check")))
    assert save(ceo, action="legacy", edits={"hub_target":9, "station_target":1, "stations":12}).status_code == 409
    occupied = fingerprint()["cargo_shipments"]
    with patch.object(A, "ROUTES", {"PAC7008":A.ROUTES["PAC7008"]}):
        stocked = A.stock_cargo_orders(background=True)
    assert stocked["created"] == 0 and "PANC" in stocked["embargoed"]
    assert fingerprint()["cargo_shipments"] == occupied
    assert state(login("PAC0001"))["configuration"]["fields"]["global_pct"] in (112,113)
    report = json_ok(observer.get(BASE + "/performance?days=30"))
    assert report["utilization_covered"] == 0
    assert any(row["icao"] == "PANC" and row["admission_pct"] == 60 for row in report["inventory"])
    with closing(A.db()) as con:
        updates = con.execute("SELECT actor_pilot_id,after_state FROM staff_role_audit WHERE action=?", (M.ACTION,)).fetchall()
        assert any(row["actor_pilot_id"] == "PAC0005" for row in updates)
    latest = fingerprint()
    json_ok(save(action="reset_overrides", confirmed=True))
    assert state()["configuration"]["overrides"] == {}
    assert fingerprint() == latest
    final = state()
    # Import and serve PAC again in a fresh interpreter against the same
    # isolated data directory. The test runner owns and later removes it.
    subprocess.run([sys.executable, "-c", """
import sys
import app

client = app.app.test_client()
assert client.post("/api/auth/login", json={"pilot_id":"PAC0001","password":sys.argv[1]}).status_code == 200
saved = client.get("/api/staff/cargo-demand/management").get_json()
assert saved["revision"] == sys.argv[2]
assert saved["modes"]["unified"]
assert saved["legacy"]["hub_target"] == 8
assert saved["last_stocked"] == float(sys.argv[3])
""", PASSWORD, final["revision"], str(final["last_stocked"])], check=True)
