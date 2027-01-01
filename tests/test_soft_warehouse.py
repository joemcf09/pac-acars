"""Isolated warehouse experiment using the normal stock worker and Staff controls."""
from contextlib import closing
from datetime import datetime, timezone
from unittest.mock import patch

import pytest

from otto_fixtures import stock
from test_daily_cargo import switch
from test_soc_operations import setup
from test_staff_schedules import json_ok


BASE = "/api/staff/cargo-demand"
START = datetime(2026, 11, 10, tzinfo=timezone.utc).timestamp()


def save(staff, edits):
    state = json_ok(staff.get(BASE+"/management"))
    return staff.post(BASE+"/management", headers={"X-Cargo-Confirmation": state["confirmation"]},
                      json=dict(action="save", revision=state["revision"], edits=edits))


def test_curve_and_permission(monkeypatch):
    import warehouse_pressure as policy

    assert all(policy.multiplier(pct) == pytest.approx(factor) for pct, factor in policy.DEFAULT_CURVE)
    for ((lo, a), (hi, b)) in zip(policy.DEFAULT_CURVE, policy.DEFAULT_CURVE[1:]):
        assert policy.multiplier((lo+hi)/2) == pytest.approx((a+b)/2)
    points = [policy.multiplier(pct/10) for pct in range(-50, 3001)]
    assert points == sorted(points, reverse=True) and points[0] == 1 and points[-1] == 0
    for curve in (((0, 1), (85, .25), (100, 0)), ((0, 1), (60, .8), (81, .9), (230, 0)),
                  ((0, 1), (60, 0), (230, 0)), ((0, 1), (60, .8), (251, 0)), ((0, 1), (60, True), (250, 0))):
        with pytest.raises(ValueError):
            policy.clean({"mode": "soft", "curve": curve})

    import app

    staff, pilot, *_ = setup(app, volumetric_loading=True)
    state = json_ok(staff.get(BASE+"/management"))
    assert not state["warehouse_experiment"]["active"]
    edit = {policy.KEY: {"mode": "soft", "curve": [[0, 1], [65, 1], [120, .4], [230, 0]]}}
    monkeypatch.setenv("PAC_STAGING", "0")
    monkeypatch.setenv("PAC_WAREHOUSE_EXPERIMENT", "1")
    assert save(staff, edit).status_code == 400
    monkeypatch.setenv("PAC_STAGING", "1")
    json_ok(save(staff, edit))
    assert json_ok(staff.get(BASE+"/management"))["warehouse_experiment"]["active"]
    override = edit[policy.KEY]["curve"]
    assert policy.active_curve({policy.KEY: edit[policy.KEY]}) == override
    state = json_ok(staff.get(BASE+"/management"))
    assert pilot.post(BASE+"/management", headers={"X-Cargo-Confirmation": state["confirmation"]},
        json=dict(action="save", revision=state["revision"], edits=edit)).status_code == 403
    monkeypatch.delenv("PAC_WAREHOUSE_EXPERIMENT")
    assert not json_ok(staff.get(BASE+"/management"))["warehouse_experiment"]["active"]


def test_daily_budget_overflow_recovery_and_rollover(tmp_path, monkeypatch):
    import app
    import cargo_daily
    import cargo_management
    import cargo_orders
    import warehouses
    from cargo_supply import transfer_pressure

    monkeypatch.setenv("PAC_STAGING", "1")
    monkeypatch.setenv("PAC_WAREHOUSE_EXPERIMENT", "1")
    monkeypatch.setattr(app, "DB_PATH", tmp_path/"soft-budget.sqlite")
    route = dict(app.ROUTES["PAC1146"], cargo_legacy_available=True)
    settings = app.DEFAULT_SETTINGS | {cargo_orders.SETTING: True, cargo_daily.SETTING: True,
                                       cargo_daily.STRATEGIC: False}
    config, _ = cargo_management.inherited(settings, cargo_orders.policy(settings))
    origin, destination = route["origin"]["icao"], route["destination"]["icao"]
    config = cargo_management.proposed(config, {"warehouse_pressure": {"mode": "soft"},
        "overrides": {origin: {"capacity_lbs": 80_000, "intermediate_pressure_pct": 40}}}, app.AIRPORTS)
    _, shipment, _ = stock(app, 1, now=START-600, origin=origin, destination="KCVG", weight_lbs=80_000)[0]
    _, protected, _ = stock(app, 1, now=START-600, origin=origin, destination=destination, weight_lbs=4_000)[0]
    with closing(app.db()) as con, con:
        con.execute("UPDATE cargo_shipments SET claimed_by='PILOT', claimed_until=? WHERE id=?",
                    (START+2*86400, protected))
    pilot = {"id": cargo_orders.ORDER_PILOT, "name": "PAC Operations"}
    routes = [route]

    def tick(now, configuration=config):
        with closing(app.db()) as con, con:
            markets = cargo_daily.build(con, routes, app.FLEET, configuration, now, app.stock_payload_limit)
            cargo_daily.replenish(con, markets, routes, app.FLEET, pilot, settings, configuration, now)
            return cargo_daily.market_state(con, origin, destination, now)

    congestion, influence, adjusted = transfer_pressure(origin, {origin: (1, 84_000)}, config)
    assert congestion == pytest.approx(.71) and influence == 40 and adjusted == pytest.approx(.884)
    first = tick(START)
    after = first
    for n in range(1, 10):
        after = tick(START+n*1800)
    assert after["target_lbs"] == first["target_lbs"]
    assert after["roll"] == first["roll"] and after["allowance_lbs"] == first["allowance_lbs"]
    assert 0 < first["generated_lbs"] <= after["generated_lbs"] <= .71 * first["allowance_lbs"]
    assert after["diagnostics"]["warehouse_withheld_lbs"] > 0
    with closing(app.db()) as con, con:
        amount = warehouses.admission_inventory(con, origin)[origin][1]
        assert amount > 80_000
        before = [tuple(row) for row in con.execute("SELECT * FROM cargo_shipments ORDER BY id")]
    hard = cargo_management.proposed(config, {"warehouse_pressure": {"mode":"hard"}}, app.AIRPORTS)
    assert tick(START+10*1800, hard)["generated_lbs"] == after["generated_lbs"]
    with closing(app.db()) as con, con:
        assert [tuple(row) for row in con.execute("SELECT * FROM cargo_shipments ORDER BY id")] == before
        assert con.execute("SELECT claimed_by FROM cargo_shipments WHERE id=?", (protected,)).fetchone()[0] == "PILOT"
        con.execute("UPDATE cargo_shipments SET status='DELIVERED' WHERE id=?", (shipment,))
    recovered = tick(START+11*1800)
    assert recovered["generated_lbs"] > after["generated_lbs"]
    assert recovered["generated_lbs"] <= first["allowance_lbs"]
    rolled = tick(START+86400)
    assert rolled["period"] == first["period"]+1
    assert rolled["diagnostics"]["initial_ready_lbs"] > 0


def test_strategic_stops_new_tenders_at_emergency(tmp_path, monkeypatch):
    import app
    import cargo_daily
    import cargo_management
    import cargo_markets
    import cargo_orders

    monkeypatch.setattr(app, "DB_PATH", tmp_path/"soft-strategic.sqlite")
    monkeypatch.setenv("PAC_STAGING", "1")
    monkeypatch.setenv("PAC_WAREHOUSE_EXPERIMENT", "1")
    with patch.object(app.time, "time", return_value=START) as now:
        staff, *_ = setup(app, volumetric_loading=True)
        switch(staff, cargo_orders.SETTING, True)
        switch(staff, cargo_daily.SETTING, True)
        switch(staff, cargo_daily.ORDINARY, False)
        json_ok(save(staff, {"warehouse_pressure": {"mode":"soft"}, "overrides": {"VHHH": {
            "capacity_lbs": 20_000, "organic_export_enabled": True, "organic_export_lbs_day": 12_000,
            "organic_export_distribution": dict.fromkeys(cargo_markets.REGION_NAMES, 0) | {"NA":100},
            "reason": "Isolated minimum export test"}}}))
        stock(app, 1, now=START-600, origin="VHHH", destination="RKSI", weight_lbs=49_000)
        with patch.object(app, "ROUTES", {key: app.ROUTES[key] for key in ("PAC7001", "PAC7003")}):
            app.stock_cargo_orders(background=True)
            with closing(app.db()) as con:
                assert con.execute("SELECT COUNT(*) FROM cargo_shipments").fetchone()[0] == 1
            with closing(app.db()) as con, con:
                con.execute("UPDATE cargo_shipments SET status='DELIVERED'")
            for i in range(1, 12):
                now.return_value = START+i*1800
                app.stock_cargo_orders(background=True)
            with closing(app.db()) as con:
                total = con.execute("""SELECT SUM(gross_weight_lbs) FROM cargo_shipments
                        WHERE json_extract(data,'$.generation_source')='strategic_export'""").fetchone()[0]
                assert 0 < total <= 12_000
