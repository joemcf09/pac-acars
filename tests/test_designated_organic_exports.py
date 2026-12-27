from contextlib import closing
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
    settings = {"organic_export_enabled": True, "organic_export_lbs_day": 30_000, "reason": "Pacific export trial"}
    origin = "VHHH"
    config = cargo_management.proposed(config, {"overrides": {origin: settings | {"origin_pct": 175}}}, app.AIRPORTS)
    target = cargo_supply.export_target(config, origin, cargo_orders.HUBS)
    assert target == 30_000

    def choices(current, ordinary=()):
        return cargo_supply.export_choices(graph, model, origin, {}, {}, current, app.FLEET,
                                           target, ordinary, lambda leg: True)

    exports = choices(config)
    by_final = {market.final: (market, demand, weight, rate) for market, demand, weight, rate in exports}
    regional = by_final["KMIA"][0]
    assert regional.path == ("PANC", "KCVG", "KMIA")
    assert len(by_final) == len(exports)
    assert 0 < sum(row[3] for row in exports) <= target
    assert not choices(config, [(market, demand, weight, target) for market, demand, weight, _ in exports])
    blocked = cargo_management.proposed(config, {"overrides": {origin: settings, "KMIA": {"dest_pct": 0}}}, app.AIRPORTS)
    assert "KMIA" not in {market.final for market, _, _, _ in choices(blocked)}
    paused = cargo_management.proposed(config, {"overrides": {origin: settings | {"origin_pct": 0}}}, app.AIRPORTS)
    assert cargo_supply.export_target(paused, origin, cargo_orders.HUBS) == 0
    assert not graph.export_markets("ZHCC")

    data = {"unified_persistent_cargo": True, "origin": {"icao": origin}, "connection": "PANC",
            "organic_export_path": list(regional.path)}
    assert cargo_network.eligible_sector(routes, origin, "PANC", "KMIA", data) == (True, False)
    assert cargo_network.eligible_sector(routes, origin, "KCVG", "KMIA", data) == (True, False)
    assert cargo_network.eligible_sector(routes, "KCVG", "KMIA", "KMIA", data) == (True, False)
    assert cargo_network.eligible_sector(routes, origin, "KLAX", "KMIA", data) == (False, False)


def test_unattended_export_ceiling_and_restart():
    import app
    import cargo_management
    import cargo_orders

    settings = dict(app.DEFAULT_SETTINGS, unified_persistent_cargo=True, volumetric_loading=True)
    config, _ = cargo_management.inherited(settings, cargo_orders.policy(settings))
    origins = {"VHHH": {"organic_export_enabled": True, "organic_export_lbs_day": 12_000, "reason": "Pacific trial"},
               "ZHCC": {"organic_export_enabled": True, "organic_export_lbs_day": 12_000, "reason": "Connectivity check"}}
    with pytest.raises(ValueError):
        cargo_management.proposed(config, {"overrides": {"VHHH": origins["VHHH"] | {"reason": ""}}}, app.AIRPORTS)
    with pytest.raises(ValueError):
        cargo_management.proposed(config, {"overrides": {"VHHH": origins["VHHH"] | {"organic_export_lbs_day": True}}}, app.AIRPORTS)
    enabled = cargo_management.proposed(config, {"overrides": origins}, app.AIRPORTS)
    routes = [app.ROUTES[key] for key in ("PAC7001", "PAC7008", "PAC1024")]
    pilot = {"id": cargo_orders.ORDER_PILOT, "name": "PAC Operations"}
    start = int(datetime(2026, 11, 10, tzinfo=timezone.utc).timestamp())

    def tick(con, profile, now):
        return cargo_orders.tick(con, routes, app.FLEET, pilot, settings, now=now,
                                 config=profile, published={}, payload_limit=app.stock_payload_limit)

    def unrelated(con):
        return [tuple(r) for r in con.execute("""SELECT origin,destination,gross_weight_lbs,pieces,commodity
            FROM cargo_shipments WHERE origin NOT IN ('VHHH','ZHCC') ORDER BY created_at,origin,destination,id""")]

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
        assert len(stock) == 1 and stock[0]["origin"] == "VHHH"
        assert stock[0]["n"] >= 1 and 0 < stock[0]["lbs"] <= 12_000
        assert con.execute("SELECT COUNT(*) FROM pireps").fetchone()[0] == 0
        assert con.execute("SELECT COUNT(*) FROM otto_flights").fetchone()[0] == 0
        con.commit()
    with closing(app.db()) as con, con:
        assert tick(con, enabled, start+cargo_orders.TICK_S*47) == {"created": 0, "withdrawn": 0}
