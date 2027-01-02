"""Production pressure profiles share the existing warehouse stock boundary."""
from contextlib import closing
from unittest.mock import patch

import pytest

import warehouse_pressure as pressure
from otto_fixtures import stock
from test_cargo_intelligence import state
from test_daily_cargo import switch
from test_planned_admission import NOW, ledger, stock_fixture
from test_production_soft_warehouse import workspace
from test_soc_operations import setup
from test_soft_warehouse import BASE, save
from test_staff_schedules import json_ok


@pytest.mark.parametrize(("preset", "expected"), (
    ("legacy", (100, 100, 100, 100, 90, 75, 55, 35, 20, 10, 5, 0)),
    ("balanced_hub", (100, 100, 100, 100, 90, 75, 30, 12, 4.8, 1.92, .77, 0)),
    ("controlled_outstation", (100, 100, 100, 95, 75, 50, 20, 8, 3, 1, .25, 0)),
))
def test_breakpoints_and_each_side(preset, expected):
    curve = pressure.PRESETS[preset]["curve"]
    occupancies = (0, 50, 60, 70, 85, 100, 125, 150, 175, 200, 225, 250)
    for occupancy, factor in zip(occupancies, expected):
        assert pressure.multiplier(occupancy, curve) * 100 == pytest.approx(factor)
        assert pressure.multiplier(occupancy - .0001, curve) >= pressure.multiplier(occupancy, curve)
        assert pressure.multiplier(occupancy + .0001, curve) <= pressure.multiplier(occupancy, curve)
    for (low, a), (high, b) in zip(curve, curve[1:]):
        assert pressure.multiplier((low+high)/2, curve) == pytest.approx((a+b)/2)
    assert pressure.multiplier(275, curve) == 0
    if preset == "legacy":
        assert curve == ((0, 1), (50, 1), (70, 1), (85, .9), (100, .75), (125, .55),
                         (150, .35), (175, .2), (200, .1), (250, 0))


@pytest.mark.parametrize("curve", (
    [[0, 1], [250, 0]],
    [[0, 1], *[[n, 1] for n in range(1, 20)], [250, 0]],
    [[1, 1], [50, .7], [200, 0]],
    [[0, .9], [50, .7], [200, 0]],
    [[0, 1], [50, .7], [200, .1]],
    [[0, 1], [50, 0], [200, 0]],
    [[0, 1], [50, .7], [100, 0]],
    [[0, 1], [60, .4], [250.01, 0]],
    [[0, 1], [60, .5], [60, .4], [250, 0]],
    [[0, 1], [60, .5], [65, .6], [250, 0]],
    [[0, 1], [60, 1.1], [200, 0]],
    [[0, 1], [60, -.1], [200, 0]],
    [[0, 1], [60, True], [200, 0]],
    [[0, 1], [float("inf"), .4], [200, 0]],
    [[0, 1], [60, float("nan")], [200, 0]],
    [[0, 1], [10**1000, .4], [200, 0]],
))
def test_invalid_custom_breakpoints(curve):
    with pytest.raises(ValueError):
        pressure.clean_profiles(pressure.empty_profiles() | {
            "custom": {"custom-1": {"name": "Review", "curve": curve}}}, {})


def test_staff_profile_save_inheritance_preview_and_rollback(workspace, monkeypatch):
    import hubs

    app = workspace
    staff, pilot, *_ = setup(app)
    for feature in (app.cargo_orders.SETTING, app.cargo_daily.SETTING, pressure.SETTING):
        switch(staff, feature, True)
    monkeypatch.setattr(app, "ROUTES", {n: app.ROUTES[n] for n in ("PAC7001", "PAC7003", "PAC1022")})
    json_ok(save(staff, {"overrides": {"VHHH": {"capacity_lbs": 20_000}}}))
    stock(app, 1, now=app.time.time()-600, origin="VHHH", destination="RKSI", weight_lbs=35_000)
    with closing(app.db()) as con, con:
        hubs.migrate(con)
        con.execute("INSERT INTO hubs_opened(icao,city) VALUES('RKSI','Seoul')")
    baseline = state(app)
    management = BASE + "/management"
    preview_endpoint = BASE + "/warehouse-pressure/preview"
    snapshot = json_ok(staff.get(management))
    assert pressure.PROFILES not in snapshot["configuration"]
    profiles = {"default": "balanced_hub", "groups": {"hub": "controlled_outstation"},
                "airports": {"VHHH": "custom-clip"},
                "custom": {"custom-clip": {"name": "Clip at 150", "curve": [[0, 1], [75, .9], [150, 0]]}}}
    payload = dict(revision=snapshot["revision"], profiles=profiles, airport="VHHH")
    with patch.object(app, "stock_cargo_orders",
            side_effect=AssertionError("A preview or configuration write attempted to stock")):
        preview = json_ok(staff.post(preview_endpoint, json=payload))
        row, = preview["rows"]
        assert preview["active_production"] and row["affected"] and row["icao"] == "VHHH"
        assert row["current"]["factor"] == pytest.approx(.20)
        assert row["proposed"]["factor"] == 0 and row["proposed"]["ceiling_lbs"] == 30_000
        assert row["current"]["ceiling_lbs"] == 50_000 and row["proposed"]["headroom_lbs"] == 0
        assert row["current"]["overflow_lbs"] == 30_000 and row["proposed"]["overflow_lbs"] == 10_000
        assert row["change_lbs"] is None  # No today's ledger until a worker visits the market.
        assert state(app) == baseline
        assert pilot.post(preview_endpoint, json=payload).status_code == 403
        assert staff.post(preview_endpoint, json=payload, headers={"Origin": "https://unrelated.example"}).status_code == 403
        assert save(staff, {pressure.PROFILES: profiles | {"airports": {"BAD": "legacy"}}}).status_code == 400
        assert save(staff, {pressure.PROFILES: profiles | {"default": "unknown"}}).status_code == 400
        assert save(staff, {pressure.PROFILES: profiles | {"groups": {"EU": "legacy"}}}).status_code == 400
        assert json_ok(staff.get(management))["revision"] == snapshot["revision"]
        saved = json_ok(save(staff, {pressure.PROFILES: profiles}))
        assert saved["configuration"]["overrides"] == snapshot["configuration"]["overrides"]
        assert saved["configuration"][pressure.PROFILES] == profiles
        assert staff.post(preview_endpoint, json=payload).status_code == 409
        assert staff.post(management, json={"revision": saved["revision"], "action": "save",
                                          "edits": {pressure.PROFILES: pressure.empty_profiles()}}).status_code == 403

        def effective(code):
            return json_ok(staff.get(BASE + "/airport/" + code))["pressure_profile"]

        assert effective("VHHH") == {"id": "custom-clip", "source": "airport", "name": "Clip at 150"}
        assert effective("PANC")["source"] == "hub" and effective("RKSI")["source"] == "hub"
        assert effective("RJAA")["source"] == "default"
        explorer = json_ok(staff.get(BASE+"/preview", query_string={
            "origin": "VHHH", "destination": "PANC", "date": "2026-11-30"}))["daily"]
        assert explorer["warehouse"]["pressure_profile"]["id"] == "custom-clip"
        assert explorer["warehouse"]["physical_lbs"] == 35_000
        assert explorer["warehouse"]["projected_pct"] == 175
        assert explorer["allowance"]["admissible_lbs"] == 0
        assert explorer["market"]["target_lbs"] > 0
        json_ok(save(staff, {pressure.PROFILES: profiles | {"airports": {}}}))
        assert effective("VHHH")["source"] == "hub"
        switch(staff, pressure.SETTING, False)
        assert "pressure_profile" not in json_ok(staff.get(BASE + "/airport/VHHH"))
        assert pressure.PROFILES in json_ok(staff.get(management))["configuration"]
        monkeypatch.setenv("PAC_STAGING", "1")
        monkeypatch.setenv("PAC_WAREHOUSE_EXPERIMENT", "1")
        assert not json_ok(staff.get(management))["warehouse_experiment"]["active"]
        switch(staff, pressure.SETTING, True)
        assert effective("VHHH")["id"] == "controlled_outstation"
        json_ok(save(staff, {pressure.PROFILES: pressure.empty_profiles()}))
        assert effective("VHHH")["source"] == "fallback"
        assert state(app)["cargo_shipments"] == baseline["cargo_shipments"]
        assert state(app).get("cargo_orders_state") == baseline.get("cargo_orders_state")


def test_profile_does_not_change_transfer_or_departure_pressure():
    from cargo_supply import pressure as shed_pressure, transfer_pressure

    rules = {pressure.SETTING: True, "unified_persistent_cargo": True, "simplified_daily_cargo": True}
    config = dict(fields={"admission_pct": 85}, overrides={"PANC": {"capacity_lbs": 20_000,
        "intermediate_pressure_pct": 40}}, **{pressure.PROFILES: pressure.empty_profiles() | {"default": "controlled_outstation"}})
    live = pressure.effective_config(config, rules)
    assert shed_pressure("PANC", 25_000, live, native=True) == .20
    assert shed_pressure("PANC", 25_000, live) == .55
    assert transfer_pressure("PANC", {"PANC": (1, 25_000)}, live) == pytest.approx((.55, 40, .82))


def test_profile_ceiling_keeps_proportional_ordinary_and_strategic_admission(stock_fixture):
    import cargo_admission

    app = stock_fixture
    app.save_json(app.SETTINGS_PATH, app.settings() | {pressure.SETTING: True})
    stock(app, 1, now=NOW-100, origin="VHHH", destination="RKSI", weight_lbs=23_000)
    with closing(app.db()) as con, con:
        settings = app.settings()
        prior = app.cargo_management.current(con, settings, app.cargo_orders.policy(settings))[0]
        assignments = pressure.empty_profiles() | {"airports": {"VHHH": "custom-room"},
            "custom": {"custom-room": {"name": "110 total", "curve": [[0, 1], [100, .75], [110, 0]]}}}
        proposed = app.cargo_management.proposed(prior, {pressure.PROFILES: assignments}, app.AIRPORTS)
        app.cargo_management.persist(con, "PAC0001", prior, proposed, "save", "Shared ceiling fixture")
    with patch.object(app.time, "time", return_value=NOW):
        outcome = cargo_admission.stock(app)
    report = outcome["proportional_allowances"]["VHHH"]
    ordinary, strategic = report["ordinary_requirement_lbs"], report["strategic_requirement_lbs"]
    assert ordinary > 0 and strategic > 0
    room = report["capacity_lbs"]
    assert room == 2_300 and ordinary+strategic > room
    assert (report["ordinary_initial_lbs"], report["strategic_initial_lbs"]) == cargo_admission.proportional(
        ordinary, strategic, room)
    assert report["ordinary_admitted_lbs"] + report["strategic_admitted_lbs"] <= room
    with closing(app.db()) as con:
        assert 23_000 <= app.warehouses.admission_inventory(con, "VHHH")["VHHH"][1] <= 25_300


def test_lower_ceiling_revalidates_interrupted_worker_and_preserves_admissions(stock_fixture, monkeypatch):
    import cargo_admission

    app = stock_fixture
    app.save_json(app.SETTINGS_PATH, app.settings() | {pressure.SETTING: True})
    monkeypatch.setattr(cargo_admission, "BATCH_MARKETS", 1)
    _, protected, _ = stock(app, 1, now=NOW-100, origin="VHHH", destination="RKSI", weight_lbs=35_000)[0]
    with closing(app.db()) as con, con:
        con.execute("UPDATE cargo_shipments SET claimed_by='PAC0012',claimed_until=? WHERE id=?",
                    (NOW+1000, protected))
    committed = []

    def interrupt(stage, _):
        if stage == "batch_committed" and not committed:
            committed.extend(ledger(app))
            raise RuntimeError("Interrupted after a committed batch")

    with patch.object(app.time, "time", return_value=NOW):
        with pytest.raises(RuntimeError, match="Interrupted after"):
            cargo_admission.stock(app, interrupt)
        assert committed
        with closing(app.db()) as con, con:
            assert con.execute("SELECT COUNT(*) FROM cargo_stock_batches").fetchone()[0] == 1
            before = app.warehouses.admission_inventory(con, "VHHH")["VHHH"][1]
            rules = app.settings()
            prior = app.cargo_management.current(con, rules, app.cargo_orders.policy(rules))[0]
            changed = app.cargo_management.proposed(prior, {pressure.PROFILES: pressure.empty_profiles() |
                {"airports": {"VHHH": "custom-1"}, "custom": {"custom-1": {"name": "150 total",
                "curve": [[0, 1], [100, .5], [150, 0]]}}}}, app.AIRPORTS)
            app.cargo_management.persist(con, "PAC0001", prior, changed, "save", "Isolated ceiling reduction")
        result = cargo_admission.stock(app)
        assert result["cycle"] == NOW and set(committed) <= set(ledger(app))
        with closing(app.db()) as con:
            assert app.warehouses.admission_inventory(con, "VHHH")["VHHH"][1] == before >= 35_000
            assert con.execute("SELECT claimed_by FROM cargo_shipments WHERE id=?", (protected,)).fetchone()[0] == "PAC0012"
            assert con.execute("SELECT COUNT(*) FROM cargo_stock_batches").fetchone()[0] == 0
            count, distinct = con.execute("SELECT COUNT(*),COUNT(DISTINCT awb) FROM cargo_shipments").fetchone()
            assert count == distinct
            assert con.execute("SELECT COUNT(*) FROM cargo_daily_markets WHERE generated_lbs>allowance_lbs").fetchone()[0] == 0
