"""Scenario B's commercial markets, freight receipts, and completed same-tail service."""
from contextlib import closing
from datetime import datetime, timezone
import json
import random
from unittest.mock import patch


def test_scenario_b_commercial_cargo():
    import app
    import cargo_management
    import cargo_markets
    import cargo_network
    import cargo_orders
    import cargo_revenue
    import cargo_supply
    import lanes
    from tools.otto_corridor_replay import B748, DAY, Corridor, replay

    inputs = json.loads(replay.INPUT.read_text())
    start = int(datetime.fromisoformat(inputs["measured_start_utc"]).replace(tzinfo=timezone.utc).timestamp())
    settings = dict(app.DEFAULT_SETTINGS, unified_persistent_cargo=True, volumetric_loading=True,
                    fuel_price_gal=inputs["fuel_usd_per_gallon"], **{cargo_supply.AVAILABILITY_SETTING: True})
    trial = Corridor(app, "B", 1, 150000, 100, 231)
    config, _ = cargo_management.inherited(settings, cargo_orders.policy(settings))
    config = cargo_management.proposed(config, {"fields": inputs["demand"]["balanced"],
                    "overrides": trial.overrides(inputs["overrides"])}, app.AIRPORTS)
    with closing(app.db()) as con, patch.object(app, "settings", return_value=settings), \
            patch.object(app.time, "time", return_value=start-60) as clock:
        with con:
            con.execute("UPDATE soc_operating_mode SET mode='soc'")
            trial.publish(con, start, start+DAY)
            con.executemany("INSERT INTO airframes(reg,type,location,status) VALUES(?,?,?,'Available')",
                            ((tail, code, station) for tail, (code, station) in trial.tails.items()))
        (plan, _), = trial.launches[start]
        shared = plan["sectors"][0]["service"]
        published = app.commercial_connectivity(con, start)
        assert "PANC" not in {m.final for m in cargo_supply.network(published).markets("VHHH")}
        with con:
            con.execute("""INSERT INTO soc_service (id,version,draft,updated_at,updated_by)
                SELECT 'independent-anc',version,draft,updated_at,updated_by FROM soc_service WHERE id=?""", (shared,))
            con.execute("""INSERT INTO soc_revision SELECT 'independent-anc',rev,effective,end_day,state,
                json_set(terms,'$.numbers.basic',89001),release,actor,at,reason
                FROM soc_revision WHERE service=?""", (shared,))

        routes = app.commercial_connectivity(con, start)
        graph = cargo_supply.network(routes)
        markets = {market.final:market for market in graph.markets("VHHH")}
        assert set(markets) == {"KCVG", "PANC"}
        assert [leg["destination"]["icao"] for leg in markets["KCVG"].first["rotation_path"]] == ["PANC", "KCVG"]
        assert markets["PANC"].first["soc_ref"][0] == "independent-anc"

        def limit(route, code):
            return app.stock_payload_limit(route, code, con=con)

        def fit(route):
            return cargo_orders.order_capacity(route, B748, app.FLEET, limit) > 0

        through = markets["KCVG"].first
        legs = through["rotation_path"]
        assert 0 < limit(through, B748) == min(limit(leg, B748) for leg in legs)
        assert cargo_orders.payload_ceiling(dict(through, rotation_path=None, rotation_paths=None),
                                            B748, app.FLEET[B748]) == 0
        recurring = frozenset({("VHHH", "PANC", None), ("PANC", "KCVG", None)})
        with_transfer = cargo_supply.network([*routes, legs[1]], recurring=recurring)
        ordinary = {market.final: market for market in with_transfer.markets("VHHH", feasible=fit)}
        strategic = {market.final: market for market in with_transfer.export_markets(
            "VHHH", preferred=("PANC",), regions={"NA"}, feasible=fit)}
        assert ordinary["KCVG"].path == strategic["KCVG"].path == ("KCVG",)
        fallback = {market.final: market for market in with_transfer.markets(
            "VHHH", feasible=lambda route: not route.get("rotation_path"))}
        assert fallback["KCVG"].path == ("PANC", "KCVG")
        plan_day = datetime.fromtimestamp(start, timezone.utc).date()
        model = cargo_markets.DemandModel(config["participation"], plan_day)
        choices = cargo_supply.tender_choices(graph, model, "VHHH", {}, {}, start, app.FLEET, {}, {}, config,
                                             cargo_orders.HUBS, feasible=fit)
        assert {row[0].final for row in choices} == {"KCVG", "PANC"}
        blocked = cargo_supply.tender_choices(graph, model, "VHHH", {}, {}, start, app.FLEET, {}, {}, config,
                                              cargo_orders.HUBS, feasible=lambda route: not route.get("rotation_path"))
        assert {row[0].final for row in blocked} == {"PANC"}
        credit = cargo_supply.ordinary_export_credit(choices, [1, 1], {}, visit_days=1, visit_limit=10,
            shed=1, remaining=1, feasible=lambda route: not route.get("rotation_path"))
        assert set(credit) == {"PANC"}

        operator = {"id": cargo_orders.ORDER_PILOT, "name": "PAC Operations", "rank": "Dispatch"}
        rng = random.Random(231)
        issued = {}
        with con:
            for market, demand, size, _ in choices:
                for _ in range(30):
                    awbs, _ = cargo_orders.stock_tender(con, market, demand, size, graph, app.FLEET, operator,
                        rng, start-60, None,
                        lambda shipment, units, _: all(cargo_orders.can_load_order(
                            leg, app.FLEET, operator, start-60, shipment, units, limit) for leg in market.legs),
                        settings=settings, payload_limit=limit)
                    if awbs:
                        issued[market.final] = awbs[0]
                        break
        assert set(issued) == {"PANC", "KCVG"}, issued
        assert con.execute("SELECT COUNT(DISTINCT awb) FROM cargo_shipments").fetchone()[0] == 2
        local_options = cargo_network.transfer_options(con, "VHHH", "PANC", app.scheduled_connectivity(con), now=start)
        assert issued["PANC"] in {row["awb"] for row in local_options}
        assert issued["KCVG"] not in {row["awb"] for row in local_options}
        trial.advance(con, lambda now: setattr(clock, "return_value", now), start+13*3600)
        assert not trial.missed, trial.missed
        recent = lanes.compute(con, start+13*3600, include_otto=True)
        assert ("VHHH", "PANC") not in recent and ("PANC", "KCVG") not in recent
        sid = con.execute("SELECT id FROM cargo_shipments WHERE awb=?", (issued["KCVG"],)).fetchone()[0]
        held = cargo_revenue.diagnostic(con, sid)
        assert held["station"] == "PANC" and held["recognized_cents"] == 0
        trial.advance(con, lambda now: setattr(clock, "return_value", now), start+21*3600)
        settled = cargo_revenue.diagnostic(con, sid)
        assert settled["station"] == "KCVG" and len(settled["effects"]) == 1
        assert settled["remaining_cents"] == 0
        assert con.execute("SELECT status FROM cargo_shipments WHERE awb=?", (issued["PANC"],)).fetchone()[0] == "AT_STATION"
        recent = lanes.compute(con, start+21*3600, include_otto=True)
        assert recent["VHHH", "KCVG"]["service_flights"] == 1
        assert ("VHHH", "PANC") not in recent and ("PANC", "KCVG") not in recent
        assert con.execute("SELECT COUNT(*) FROM otto_flights WHERE status='Completed'").fetchone()[0] == 2
        with con:
            con.execute("""INSERT INTO pireps(filed_at,dep,arr,category,status,review_status,demo)
                VALUES (?,'VHHH','PANC','Scheduled','Delivered','Accepted',0)""", (start+21*3600,))
            con.execute("UPDATE soc_operating_mode SET mode='legacy'")
        recent = lanes.compute(con, start+21*3600, include_otto=True)
        assert recent["VHHH", "PANC"]["service_flights"] == 1
        assert recent["VHHH", "KCVG"]["service_flights"] == 1
