from contextlib import closing
from dataclasses import replace
from datetime import datetime, timezone

import pytest


def test_export_portfolio_and_verified_distribution():
    import app
    import cargo_management
    import cargo_markets
    import cargo_network
    import cargo_orders
    import cargo_supply

    routes = [app.ROUTES[key] for key in ("PAC7001", "PAC7008", "PAC1024")]
    graph = cargo_supply.network(routes)
    model = cargo_markets.DemandModel(cargo_markets.NEUTRAL, datetime(2026, 11, 10).date())
    config, _ = cargo_management.inherited(app.DEFAULT_SETTINGS, cargo_orders.policy(app.DEFAULT_SETTINGS))
    distribution = dict.fromkeys(cargo_markets.REGION_NAMES, 0) | {"NA": 85, "EU": 10, "ME": 5}
    settings = {"organic_export_enabled": True, "organic_export_lbs_day": 30_000, "reason": "Pacific export trial",
                "organic_export_distribution": distribution, "organic_export_gateways": ["PANC"]}
    origin = "VHHH"
    config = cargo_management.proposed(config, {"overrides": {origin: settings | {"origin_pct": 175}}}, app.AIRPORTS)
    target = cargo_supply.export_target(config, origin, cargo_orders.HUBS)
    assert target == 30_000

    def plan(current, ordinary=()):
        return cargo_supply.strategic_plan(graph, model, origin, {}, {}, current, app.FLEET,
                                           target, ordinary, ordinary, lambda leg: True)

    strategic = plan(config)
    exports = strategic.choices
    assert strategic.report["distribution"]["EU"]["uncaptured_lbs_day"] == 3000
    assert strategic.report["distribution"]["ME"]["uncaptured_lbs_day"] == 1500
    assert strategic.report["distribution"]["AS"]["supplemental_lbs_day"] == 0
    assert strategic.report["feasible_gateways"] == ["KCVG", "PANC"]
    by_final = {market.final: (market, demand, weight, rate) for market, demand, weight, rate in exports}
    regional = by_final["KMIA"][0]
    assert regional.path == ("PANC", "KCVG", "KMIA")
    assert len(by_final) == len(exports)
    assert 0 < sum(row[3] for row in exports) <= target
    stronger = [(market, demand, weight, target) for market, demand, weight, _ in exports]
    assert not plan(config, stronger).choices
    reassigned = cargo_management.proposed(config, {"overrides": {
        origin: settings | {"organic_export_redistribute": True}
    }}, app.AIRPORTS)
    assert plan(reassigned).report["distribution"]["NA"]["allocated_lbs_day"] == target
    boosted = cargo_management.proposed(config, {"overrides": {origin: settings, "KCVG": {"dest_pct": 300}}}, app.AIRPORTS)
    north_america = plan(boosted).report["distribution"]["NA"]
    assert north_america["supplemental_lbs_day"] <= north_america["allocated_lbs_day"]
    assert not graph.export_markets(origin, preferred=["PANC"], feasible=lambda leg: leg["destination"]["icao"] != "PANC")
    blocked = cargo_management.proposed(config, {"overrides": {origin: settings, "KMIA": {"dest_pct": 0}}}, app.AIRPORTS)
    assert "KMIA" not in {market.final for market, _, _, _ in plan(blocked).choices}
    paused = cargo_management.proposed(config, {"overrides": {origin: settings | {"origin_pct": 0}}}, app.AIRPORTS)
    assert cargo_supply.export_target(paused, origin, cargo_orders.HUBS) == 0
    assert not graph.export_markets("ZHCC")

    data = {"unified_persistent_cargo": True, "origin": {"icao": origin}, "connection": "PANC",
            "organic_export_path": list(regional.path)}
    assert cargo_network.eligible_sector(routes, origin, "PANC", "KMIA", data) == (True, False)
    assert cargo_network.eligible_sector(routes, origin, "KCVG", "KMIA", data) == (True, False)
    assert cargo_network.eligible_sector(routes, "KCVG", "KMIA", "KMIA", data) == (True, False)
    assert cargo_network.eligible_sector(routes, origin, "KLAX", "KMIA", data) == (False, False)


def test_standard_distribution_excludes_zero_share_without_reallocating_customer_freight():
    import app
    import cargo_markets
    import cargo_supply

    routes = [app.ROUTES[key] for key in ("PAC7001", "PAC6001")]
    graph = cargo_supply.network(routes)
    model = cargo_markets.DemandModel(cargo_markets.NEUTRAL, datetime(2026, 11, 10).date())
    by_final = {market.final: market for market in graph.export_markets("VHHH")}
    north, middle_east = by_final["PANC"], by_final["OMDW"]
    customer = replace(middle_east, customer_ref="charter:customer")
    choices = [(market, cargo_supply.score(model, market), 1_000, 500) for market in (north, middle_east, customer)]
    original = cargo_supply.shared_frequencies(choices)
    distribution = dict.fromkeys(cargo_markets.REGION_NAMES, 0) | {"NA": 100}
    strategy = {"organic_export_distribution": distribution, "organic_export_apply_standard": True}
    frequencies, _, eligible = cargo_supply.standard_export_rates(graph, choices, choices, strategy, lambda leg: True)
    assert frequencies[0] * choices[0][2] == eligible
    assert frequencies[1] == 0
    assert frequencies[2] == original[2]


def test_export_forecast_uses_queue_after_ordinary_admissions(monkeypatch):
    from random import Random

    import app
    import cargo_management
    import cargo_markets
    import cargo_orders
    import cargo_supply

    route = {**app.ROUTES["PAC7001"], cargo_supply.AVAILABILITY_SETTING: True}
    origin, final = "VHHH", "PANC"
    config, _ = cargo_management.inherited(app.DEFAULT_SETTINGS, cargo_orders.policy(app.DEFAULT_SETTINGS))
    config = cargo_management.proposed(config, {"overrides": {origin: {
        "organic_export_enabled": True, "organic_export_lbs_day": 100_000,
        "organic_export_distribution": dict.fromkeys(cargo_markets.REGION_NAMES, 0) | {"NA": 100},
        "reason": "Queue forecast test",
    }}}, app.AIRPORTS)
    initial_queue = cargo_supply.nominal_weight(route, app.FLEET)
    snapshots = iter(({(origin, final): initial_queue}, {(origin, final): 2 * initial_queue}))
    monkeypatch.setattr(cargo_supply, "waiting_by_sector", lambda con: next(snapshots))
    before = []
    forecast = []

    def ordinary_tender(con, market, demand, target, graph, fleet, pilot, rng, now, customer, admit, **options):
        if not options["organic_export"]:
            before.append(market.final)
        return [], False

    estimate = cargo_supply.ordinary_export_credit

    def capture(choices, rates, actual, **options):
        result = estimate(choices, rates, actual, **options)
        forecast.append(result[final])
        return result

    monkeypatch.setattr(cargo_orders, "stock_tender", ordinary_tender)
    monkeypatch.setattr(cargo_supply, "ordinary_export_credit", capture)
    at = datetime(2026, 11, 10, 2, 30, tzinfo=timezone.utc)
    now = int(at.timestamp())
    published = {(origin, final, None): 1}
    fields = config["fields"]
    graph = cargo_supply.network([route], recurring=cargo_supply.recurring_legs({}, published, now, fields))
    model = cargo_markets.DemandModel(config["participation"], at.date(), season_factor=1 + fields["season_pct"] / 100)
    unpressured = cargo_supply.tender_choices(graph, model, origin, {}, {}, now, app.FLEET,
                                              published, {}, config, cargo_orders.HUBS)[0][3]
    with closing(app.db()) as con:
        cargo_orders.unified_stock(con, [route], app.FLEET, {}, config, {}, Random(31), now,
                                   lambda leg, code: 100_000, published)
    assert before
    assert forecast == pytest.approx([unpressured * (1 - 2.5 / 24) / 4])


def test_unattended_export_ceiling_and_restart():
    import app
    import cargo_management
    import cargo_management_api
    import cargo_markets
    import cargo_orders

    settings = dict(app.DEFAULT_SETTINGS, unified_persistent_cargo=True, volumetric_loading=True)
    config, _ = cargo_management.inherited(settings, cargo_orders.policy(settings))
    distribution = dict.fromkeys(cargo_markets.REGION_NAMES, 0) | {"NA": 100}
    source = dict(organic_export_enabled=True, organic_export_lbs_day=12_000, organic_export_distribution=distribution)
    origins = {"VHHH": source | {"reason": "Pacific trial"}, "RKSI": source | {"reason": "Korea trial"},
               "ZHCC": source | {"reason": "Connectivity check"}}
    for invalid in ({}, distribution | {"NA": 99.99}, distribution | {"NA": 99.999, "EU": .001},
                    distribution | {"NA": -1}, distribution | {"NA": "100"}, distribution | {"NA": True}):
        with pytest.raises(ValueError):
            cargo_management.proposed(config, {"overrides": {
                "VHHH": origins["VHHH"] | {"organic_export_distribution": invalid}
            }}, app.AIRPORTS)
    with pytest.raises(ValueError):
        cargo_management.proposed(config, {"overrides": {"VHHH": origins["VHHH"] | {"reason": ""}}}, app.AIRPORTS)
    with pytest.raises(ValueError):
        cargo_management.proposed(config, {"overrides": {"VHHH": origins["VHHH"] | {"organic_export_lbs_day": True}}}, app.AIRPORTS)
    enabled = cargo_management.proposed(config, {"overrides": origins}, app.AIRPORTS)
    routes = [app.ROUTES[key] for key in ("PAC7001", "PAC7003", "PAC7008", "PAC1024")]
    pilot = {"id": cargo_orders.ORDER_PILOT, "name": "PAC Operations"}
    start = int(datetime(2026, 11, 10, tzinfo=timezone.utc).timestamp())

    def tick(con, profile, now):
        return cargo_orders.tick(con, routes, app.FLEET, pilot, settings, now=now,
                                 config=profile, published={}, payload_limit=app.stock_payload_limit)

    def unrelated(con):
        return [tuple(r) for r in con.execute("""SELECT origin,destination,gross_weight_lbs,pieces,commodity
            FROM cargo_shipments WHERE origin NOT IN ('VHHH','RKSI','ZHCC') ORDER BY created_at,origin,destination,id""")]

    with closing(app.db()) as con:
        for tick_index in range(48):
            tick(con, config, start+cargo_orders.TICK_S*tick_index)
        ordinary = sorted(unrelated(con))
        con.rollback()
        for tick_index in range(48):
            tick(con, enabled, start+cargo_orders.TICK_S*tick_index)
        assert sorted(unrelated(con)) == ordinary
        stock = con.execute("""SELECT origin, COUNT(*) n, SUM(gross_weight_lbs) lbs FROM cargo_shipments
             WHERE json_type(data,'$.organic_export_path')='array' GROUP BY origin""").fetchall()
        assert {row["origin"] for row in stock} == {"VHHH", "RKSI"}
        assert all(row["n"] >= 1 and 0 < row["lbs"] <= 12_000 for row in stock)
        report = cargo_management_api.strategic_export_performance(con, enabled, start, start+86400)
        origin = next(row for row in report if row["source"] == "VHHH")
        north_america = next(row for row in origin["regions"] if row["region"] == "NA")
        hong_kong_lbs = next(row["lbs"] for row in stock if row["origin"] == "VHHH")
        assert north_america["generated_lbs"] == north_america["outstanding_lbs"] == hong_kong_lbs
        assert north_america["realized_pct"] == 100
        assert north_america["transported_lbs"] == north_america["delivered_lbs"] == 0
        assert con.execute("SELECT COUNT(*) FROM pireps").fetchone()[0] == 0
        assert con.execute("SELECT COUNT(*) FROM otto_flights").fetchone()[0] == 0
        con.commit()
    with closing(app.db()) as con, con:
        assert tick(con, enabled, start+cargo_orders.TICK_S*47) == {"created": 0, "withdrawn": 0}


def test_strategic_replay_uses_the_integrated_stock_worker(tmp_path):
    import json
    from pathlib import Path
    import subprocess
    import sys

    root = Path(__file__).resolve().parents[1]
    result_path = tmp_path/"strategic-smoke.json"
    replay = subprocess.run([sys.executable, "tools/cargo_sustainability.py", "--control", "D",
        "--roster", "representative", "--strategic-export", "moderate", "--seed", "231",
        "--warmup-days", "1", "--measured-days", "2", "--scratch", str(tmp_path), "--output", str(result_path)],
        cwd=root, capture_output=True, text=True, timeout=180)
    assert replay.returncode == 0, replay.stderr
    result = json.loads(result_path.read_text())
    assert result["strategic_export"]["band"] == "moderate"
    assert result["timing"]["measured_ticks"] > 0
    assert result["totals"]["flights"] > 0
    assert sum(region["supplemental_lbs"] for markets in result["strategic_export"]["sources"].values()
               for region in markets.values()) > 0
