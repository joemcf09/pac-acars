"""The daily stocker reconciles strategic receipts and protects concurrent releases."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Barrier
from unittest.mock import patch


def test_two_pilots_cannot_book_the_same_reviewed_awb():
    import app
    import cargo_orders
    from otto_fixtures import stock
    from test_daily_cargo import switch
    from test_soc_operations import setup

    now = 1796040000
    with patch.object(app.time, "time", return_value=now):
        staff, first, second, _, _ = setup(app)
        switch(staff, cargo_orders.SETTING, True)
        frame, shipment, _ = stock(app, 1, now=now, origin="KCVG", destination="KCLT", aircraft="B733F")[0]
        spare, _, _ = stock(app, 1, now=now, origin="KCVG", destination="KCLT", aircraft="B733F")[0]
        assert cargo_orders.enabled(app.settings())
        requests = [(first, frame), (second, spare)]
        gate = Barrier(len(requests))

        def book(client, registration):
            gate.wait(timeout=8)
            return client.post("/api/booking", json=dict(mission_id="PAC1022", aircraft="B733F",
                airframe=registration, cargo_transfer_ids=[shipment], zone_ack=True))

        with ThreadPoolExecutor(max_workers=len(requests)) as pool:
            responses = [pool.submit(book, *item) for item in requests]
            results = [entry.result() for entry in responses]
        assert sorted(r.status_code for r in results) == [200, 409], [r.get_json() for r in results]
        with closing(app.db()) as con:
            stored = con.execute("SELECT status,reserved_booking_key FROM cargo_shipments WHERE id=?", (shipment,)).fetchone()
            assert stored["status"] == "BOOKED" and stored["reserved_booking_key"]
            assert con.execute("SELECT COUNT(*) FROM bookings").fetchone()[0] == 1


def test_later_strategic_source_uses_already_admitted_connecting_queue(tmp_path, monkeypatch):
    import app
    import cargo_daily
    import cargo_management
    import cargo_orders
    import cargo_supply
    from collections import defaultdict
    from types import SimpleNamespace

    monkeypatch.setattr(app, "DB_PATH", tmp_path/"strategic-queue.sqlite")
    route = app.ROUTES["PAC1022"]
    origin, gateway = (route[key]["icao"] for key in ("origin", "destination"))
    second = "KSFO"
    graph = SimpleNamespace(edges={origin: {}, second: {}}, export_gateways=lambda _: ())
    market = SimpleNamespace(customer_ref=None, first=route, legs=(route,), final=gateway)
    demand = SimpleNamespace(destination=SimpleNamespace(region="NA"))
    seen = {}

    def plan(graph, model, airport, occupied, waiting, config, fleet, target, ordinary, reference, feasible, **kwargs):
        seen[airport] = waiting.get((origin, gateway), 0)
        choices = [(market, demand, 500, 50_000)] if airport == origin else []
        return cargo_supply.StrategicPlan(choices, {"NA": 8_000},
            {"distribution": {"NA": {"expected_supplemental_lbs_day": 8_000}}})

    def tender(con, market, demand, target, network, fleet, pilot, rng, now, customer, admit, **kwargs):
        return (["admitted"] if admit({"weight_lbs": 500}, [], None) else []), False

    monkeypatch.setattr(cargo_supply, "strategic_plan", plan)
    monkeypatch.setattr(cargo_orders, "stock_tender", tender)
    monkeypatch.setattr(cargo_orders, "can_load_order", lambda *a, **kw: True)
    monkeypatch.setattr(cargo_daily, "queue_reference", lambda _: lambda route: 24000)
    now = 1796040000
    rules = {cargo_orders.SETTING: True, cargo_daily.SETTING: True}
    with closing(app.db()) as con, con:
        config, _ = cargo_management.inherited(rules, cargo_orders.policy(rules))
        config["overrides"] = defaultdict(dict, {code: dict(organic_export_enabled=True, organic_export_lbs_day=8_000,
                                                           organic_export_distribution={"NA": 100})
                                                 for code in (origin, second)})
        result = cargo_orders.unified_stock(con, [], app.FLEET, {}, config, {}, None, now, None, {},
            settings=rules, daily_network=graph)
    admitted = result["organic_export_lbs"][origin]
    assert admitted > 0
    assert seen == {origin: 0, second: admitted}
    regional = result["strategic_allowances"][origin]["outcomes"]["NA"]
    assert regional["admitted_lbs"] == admitted == regional["accepted_awbs"] * 500
