"""Commercial journeys use one service uplift, preserve deadlines and reconcile custody."""
from contextlib import closing
from datetime import date
from unittest.mock import patch

import cargo_management
import cargo_markets
import cargo_network
import cargo_orders
import cargo_supply
import otto_cargo
import warehouses
from otto_fixtures import stock
from tools.cargo_inventory_audit import reconcile


def test_through_load_is_shared_and_transit_includes_the_ground_stop():
    import app

    legs = [dict(app.ROUTES[key], aircraft=["B748F"], target_block_min=minutes, ground_before_min=ground)
            for key, minutes, ground in (("PAC7001", 612, 0), ("PAC7008", 392, 90))]
    through = dict(legs[0], id="ROT-LANE:VHHH:KCVG:", destination=legs[-1]["destination"], rotation_path=legs)
    feeder = app.ROUTES["PAC1001"]
    routes = [through, feeder]
    graph = cargo_supply.network(routes, revised_allocation=True)
    gate = lambda route, aircraft: 100_000
    cfg, _ = cargo_management.inherited(app.DEFAULT_SETTINGS, cargo_orders.policy(app.DEFAULT_SETTINGS))
    model = cargo_markets.DemandModel(cfg["participation"], date(2026, 11, 10))
    reps = {lane: {"service_flights": 14} for lane in (("VHHH", "KCVG"), ("KCVG", "KLAX"))}
    args = (graph, model, "VHHH", reps, {}, 1_794_288_000, app.FLEET, {}, {}, cfg, cargo_orders.HUBS)
    full = cargo_supply.tender_choices(cargo_supply.network(routes), *args[1:], queue_load=lambda route: 100_000)
    shared = cargo_supply.tender_choices(*args, queue_load=lambda route: 100_000)
    assert {market.final for market, _, _, _ in shared} == {"KCVG", "KLAX"}
    assert sum(rate for _, _, _, rate in full) > 100_000
    assert 100_000 < sum(rate for _, _, _, rate in shared) < 105_000
    assert cargo_orders.order_transit_minutes(through, "B748F", app.FLEET, None, None, False, gate) == 1094
    assert cargo_orders.order_transit_minutes(through, "B748F", app.FLEET, feeder, None, False, gate) > 1094 + 720
    available = dict(claimed_by_me=False, destination="KCVG", awb="901-00000001", customer_deadline=100)
    impossible = dict(available, awb="901-00000002", customer_deadline=40)
    assert cargo_network.release_priority(available, "KCVG", 99) < cargo_network.release_priority(impossible, "KCVG", 99)
    assert cargo_network.release_priority(impossible, "KCVG", None) < cargo_network.release_priority(available, "KCVG", None)


def test_pac1002_route_parity_and_custody():
    import app

    now = 1_794_288_000
    mission = app.ROUTES["PAC1002"]
    origin, unload, final = "KCVG", "KONT", "KAFW"
    (reg, sid, awb), = stock(app, 1, now=now, origin=origin, destination=final, weight_lbs=11_326)
    onward = dict(mission, origin=app.AIRPORTS[unload], destination=app.AIRPORTS[final])
    data = {cargo_orders.SETTING: True, "origin": {"icao": origin}, "connection": "KJFK"}
    distances = {(origin, final): 700, (unload, final): 1050, (origin, unload): 1600}
    assert cargo_network.eligible_sector([onward], origin, unload, final, data) == (True, False)
    with patch.dict(cargo_network._ctx, dispatch_policy=lambda: True), closing(app.db()) as con, con:
        con.execute("UPDATE cargo_shipments SET data=json_patch(data,?) WHERE id=?", (app.json.dumps(data), sid))
        blocked = []
        assert not cargo_network.transfer_options(con, origin, unload, [onward], now=now, mission=mission, blocked=blocked)
        assert not otto_cargo.shipments(con, origin, unload, [onward], now, otto_cargo.ROUTE_COMPATIBLE, mission=mission)
        assert blocked == [dict(awb=awb, origin=origin, destination=final, commodity="Synthetic station freight",
                               gross_weight_lbs=11326.0, kind="route", category="detour",
                               reason="This sector would move the freight away from its destination or exceed the allowed routing detour.")]
        retained = con.execute("SELECT data FROM cargo_shipments WHERE id=?", (sid,)).fetchone()[0]
        distances.update({(origin, final): 1500, (unload, final): 400, (origin, unload): 1200})
        with patch.dict(cargo_network._ctx, near=lambda a, b: distances.get((a, b)), partner=None):
            human = cargo_network.transfer_options(con, origin, unload, [onward], now=now, mission=mission)
            otto = otto_cargo.shipments(con, origin, unload, [onward], now, otto_cargo.ROUTE_COMPATIBLE, mission=mission)
        assert [row["id"] for row in human] == [row["id"] for row in otto] == [sid]
        assert con.execute("SELECT data FROM cargo_shipments WHERE id=?", (sid,)).fetchone()[0] == retained


def test_awaiting_partner_occupies_shed_until_accepted():
    import app

    now = 1_794_288_000
    (_, sid, _), = stock(app, 1, now=now, origin="LIMC", destination="KONT", weight_lbs=4_000)
    with closing(app.db()) as con, con:
        con.execute("UPDATE cargo_shipments SET status='AWAITING_PARTNER' WHERE id=?", (sid,))
        data = reconcile(con, ["LIMC"], now, settings={**app.DEFAULT_SETTINGS, cargo_orders.SETTING: True})
        station = data["stations"]["LIMC"]
        assert station["inventory"]["waiting_lbs"] == 0
        assert station["inventory"]["reserved_lbs"] == 0
        assert station["inventory"]["admission_used_lbs"] == station["inventory"]["physical_lbs"] == 4000
        assert station["exclusive_custody_states"]["waiting_for_interline_partner"]["lbs"] == 4000
        con.execute("UPDATE cargo_shipments SET status='HANDED_TO_PARTNER' WHERE id=?", (sid,))
        assert "LIMC" not in warehouses.admission_inventory(con)
