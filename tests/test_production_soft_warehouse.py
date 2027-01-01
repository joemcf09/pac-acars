"""The production feature and isolated experiments share the validated warehouse model."""

from contextlib import closing
from unittest.mock import patch

import pytest

from otto_fixtures import dispatch_body, policy as otto_policy, stock, submit
from test_daily_cargo import switch
from test_soc_operations import setup
from test_soft_warehouse import BASE, START, save
from test_staff_schedules import json_ok


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    import app

    monkeypatch.setattr(app, "DATA", tmp_path)
    monkeypatch.setattr(app, "DB_PATH", tmp_path / "logbook.db")
    monkeypatch.setattr(app, "SETTINGS_PATH", tmp_path / "settings.json")
    monkeypatch.delenv("PAC_STAGING", raising=False)
    monkeypatch.delenv("PAC_WAREHOUSE_EXPERIMENT", raising=False)
    return app


def test_production_setting_and_saved_experiment(workspace, monkeypatch):
    import warehouse_pressure as warehouse

    app = workspace
    staff, pilot, *_ = setup(app)
    endpoint = "/api/staff/features"
    airport = BASE + "/airport/PANC"

    def entry():
        return next(item for item in json_ok(staff.get(endpoint))["features"] if item["id"] == warehouse.SETTING)

    def management():
        return json_ok(staff.get(BASE + "/management"))

    experiment = {warehouse.KEY: {"mode": "soft", "curve": [[0, 1], [70, 1], [120, .4], [200, 0]]}}
    with monkeypatch.context() as isolated:
        isolated.setenv("PAC_STAGING", "1")
        isolated.setenv("PAC_WAREHOUSE_EXPERIMENT", "1")
        json_ok(save(staff, experiment))
        assert management()["warehouse_experiment"]["available"]
    assert warehouse.SETTING not in app.settings()
    assert entry()["default"] is entry()["configured"] is entry()["effective"] is False
    assert entry()["page"] == "cargostock"
    assert not management()["warehouse_mode"]["active"]
    assert save(staff, experiment).status_code == 400
    assert staff.post("/api/settings", json={warehouse.SETTING: True}).status_code == 403
    snapshot = json_ok(staff.get(endpoint))
    headers = {"X-Staff-Feature-Confirmation": snapshot["confirmation"]}
    body = dict(id=warehouse.SETTING, enabled=True, confirmed=True, revision=entry()["revision"], reason="Test")
    assert staff.post(endpoint, json=body).status_code == 403
    assert pilot.post(endpoint, json=body, headers=headers).status_code == 403
    assert staff.post(endpoint, json=body, headers=headers).status_code == 409

    switch(staff, app.cargo_orders.SETTING, True)
    pending = switch(staff, warehouse.SETTING, True)["feature"]
    assert pending["configured"] is True and pending["effective"] is False
    assert pending["restart"] is False
    assert management()["warehouse_mode"] == {"configured": True, "active": False, "experimental": False}
    assert "soft_admission_lbs" not in json_ok(staff.get(airport))
    assert not any(app.settings()[key] for key in (app.cargo_daily.SETTING, app.cargo_departures.SETTING,
                                                  app.cargo_retention.SETTING))
    switch(staff, warehouse.SETTING, False)
    assert not entry()["configured"]
    switch(staff, warehouse.SETTING, True)
    switch(staff, app.cargo_daily.SETTING, True)

    assert entry()["effective"] and management()["warehouse_mode"]["active"]
    row = json_ok(staff.get(airport))
    assert row["soft_admission_pct"] == 250
    assert row["soft_admission_lbs"] == 2.5 * row["capacity_lbs"]
    assert row["warehouse_pressure_factor"] == 1
    with closing(app.db()) as con:
        rules = app.settings()
        config, _, _ = app.cargo_management.runtime(con, rules, app.cargo_orders.policy(rules))
        assert warehouse.active_curve(config) == warehouse.DEFAULT_CURVE
        assert any(row[0] == warehouse.SETTING for row in con.execute(
            "SELECT role_id FROM staff_role_audit WHERE action='staff_feature_setting'"))
    assert warehouse.EFFECTIVE_CURVE not in management()["configuration"]

    switch(staff, warehouse.SETTING, False)
    assert app.settings()[app.cargo_daily.SETTING] and app.settings()[app.cargo_orders.SETTING]
    assert not management()["warehouse_mode"]["active"]
    assert "soft_admission_lbs" not in json_ok(staff.get(airport))
    monkeypatch.setenv("PAC_STAGING", "1")
    monkeypatch.setenv("PAC_WAREHOUSE_EXPERIMENT", "1")
    assert not management()["warehouse_experiment"]["available"]
    assert not management()["warehouse_mode"]["active"]


@pytest.mark.parametrize("percentage", [0, 70, 84, 85, 100, 125, 175, 249.5, 250, 260])
def test_effective_warehouse_curve(workspace, percentage):
    from warehouses import station_capacity
    import warehouse_pressure as warehouse

    settings = {warehouse.SETTING: True, "unified_persistent_cargo": True, "simplified_daily_cargo": True}
    profile = dict(fields={"admission_pct": 85}, overrides={"PANC": {"capacity_lbs": 20_000}})
    loaded = 200 * percentage
    resolved = warehouse.effective_config(profile, settings)
    row = station_capacity("PANC", resolved, loaded, loaded, unified=True)
    assert row["warehouse_pressure_factor"] == pytest.approx(warehouse.multiplier(percentage))
    assert row["soft_admission_lbs"] == 50_000
    assert row["soft_admission_headroom_lbs"] == max(0, 50_000 - loaded)
    assert row["admission_lbs"] == 17_000


@patch("time.time", return_value=START)
def test_disable_after_planned_batch_with_operational_writes(_clock, workspace, monkeypatch):
    import cargo_admission
    import warehouse_pressure as warehouse

    app = workspace
    staff, pilot, *_ = setup(app)
    nonce = otto_policy(staff, True, 10)
    monkeypatch.setenv("PAC_CARGO_ADMISSION", "planned")
    monkeypatch.setenv("PAC_OTTO_EXECUTION", "queued")
    monkeypatch.setattr(cargo_admission, "BATCH_MARKETS", 1)
    routes = {route: app.ROUTES[route] for route in ("PAC1022", "PAC7001", "PAC7003")}
    monkeypatch.setattr(app, "ROUTES", routes)
    switch(staff, app.cargo_orders.SETTING, True)
    switch(staff, app.cargo_daily.SETTING, True)
    switch(staff, warehouse.SETTING, True)
    json_ok(save(staff, {"overrides": {"VHHH": {"capacity_lbs": 20_000}}}))
    frame = stock(app, 1, now=START-600, origin="VHHH", destination="PANC", weight_lbs=4000)[0]
    _, held, _ = stock(app, 1, now=START-600, origin="VHHH", destination="RKSI", weight_lbs=17_000)[0]

    with patch.object(app.time, "time", return_value=START):
        release, _ = submit(staff, nonce, dispatch_body("PAC7001", frame), commit=False)
        stages = []
        retained = []
        occupancy = []

        def change(stage, _):
            stages.append(stage)
            if stage != "batch_committed" or retained:
                return
            with closing(app.db()) as con:
                retained.extend(tuple(row) for row in con.execute("SELECT id,awb FROM cargo_shipments ORDER BY id"))
                occupancy.append(app.warehouses.admission_inventory(con, "VHHH")["VHHH"][1])
            json_ok(pilot.post("/api/booking", json={"mission_id": "PAC1022", "aircraft": "B733F"}))
            response = staff.post("/api/staff/otto/dispatch", json=release, headers={"X-Otto-Confirmation": nonce})
            assert response.status_code == 202, response.json
            switch(staff, warehouse.SETTING, False)

        result = app.stock_cargo_orders(background=True, progress=change)
        assert retained and result["discarded_plans"] >= 1
        assert stages.count("planning") >= 2 and result["committed_batches"] >= 2
        with closing(app.db()) as con:
            persisted = {tuple(row) for row in con.execute("SELECT id,awb FROM cargo_shipments")}
            assert persisted.issuperset(retained)
            assert len(persisted) == con.execute("SELECT count(DISTINCT awb) FROM cargo_shipments").fetchone()[0]
            assert app.warehouses.admission_inventory(con, "VHHH")["VHHH"][1] == occupancy[0] >= 21_000
            assert con.execute("SELECT status FROM cargo_shipments WHERE id=?", (held,)).fetchone()[0] == "AT_STATION"
            assert con.execute("SELECT state FROM otto_dispatch_queue").fetchone()[0] == "queued"
        switch(staff, warehouse.SETTING, True)
        assert app.stock_cargo_orders(background=True) == {"created": 0, "withdrawn": 0}
