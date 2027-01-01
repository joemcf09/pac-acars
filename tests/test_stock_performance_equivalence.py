"""Stocking optimizations must keep route, receipt and packing decisions equivalent."""
from contextlib import closing
from copy import deepcopy
import random


def test_cached_geometry_keeps_the_verified_alternate_and_live_catalogue(monkeypatch):
    import app
    import aircraft_performance

    for code in ("KCVG", "PANC", "VHHH", "OMDB", "NZAA"):
        destination = app.AIRPORTS[code]
        for length in (5500, 8000, 10000, 14000):
            expected = app.suggest_alternate(destination, length, nearby=app.AIRPORTS.items())
            assert app.suggest_alternate(destination, length) == expected
            assert app.scheduled_alternate_nm(code, destination["lat"], destination["lon"], length) == (
                expected["distance_nm"] if expected else 150)

    model = dict(app.FLEET["B738F"])
    assert aircraft_performance.estimated_payload("B738F", model, 800) > 0
    model["usable_fuel_lbs"] = 1
    assert aircraft_performance.estimated_payload("B738F", model, 800) is None
    origin = app.AIRPORTS["KCVG"]
    monkeypatch.setattr(app, "AIRPORTS", {"KCVG": origin})
    assert app.suggest_alternate(origin, 5500) is None
    assert app.scheduled_alternate_nm("KCVG", origin["lat"], origin["lon"], 5500) == 150


def test_eligibility_index_respects_route_customer_and_contract():
    from cargo_network import eligible_sector, sector_connections

    def sector(destination, final, **extra):
        return dict(origin={"icao": destination}, destination={"icao": final}, category="Scheduled", **extra)

    routes = [sector("PANC", "KCVG"), sector("PANC", "KLAX", customer_ref="one"),
              sector("PANC", "KJFK", contract=True), sector("PANC", "KSEA", contract_id="private")]
    base = dict(unified_persistent_cargo=True, origin={"icao": "ZSPD"}, connection="PANC")
    for policy in (False, True):
        connections = sector_connections(routes, policy)
        for customer in (None, "one", "other"):
            for final in ("KCVG", "KLAX", "KJFK", "KSEA", "ZSPD"):
                data = dict(base, customer_ref=customer, organic_export_path=["PANC", final])
                old_reason, new_reason = [], []
                assert eligible_sector(routes, "ZSPD", "PANC", final, data, dispatch_policy=policy,
                                       exclusion=old_reason) == eligible_sector(
                    routes, "ZSPD", "PANC", final, data, dispatch_policy=policy,
                    exclusion=new_reason, connections=connections)
                assert old_reason == new_reason


def test_empty_transfer_trial_preserves_template_and_actual_packing():
    import app
    import cargo_orders
    import dispatch

    route = next(row for row in app.ROUTES.values() if row["origin"]["icao"] == "KCVG"
                 and "B738F" in row["aircraft"])
    aircraft = "B738F"
    now = 1796040000
    order = dispatch.warehouse_tender(route, aircraft, app.FLEET[aircraft], 1500,
                                      f"stock-{random.Random(53).getrandbits(64)}", now)
    data, = order["shipments"]
    awb = data["awb"]
    units = [row for row in order["positions"] if row["awb"] == awb]
    row = dict(id="isolated-test", awb=awb, destination=route["destination"]["icao"],
               data=dict(data, unit_details=units, packaging_state="repackable"))
    booking = {"mission": cargo_orders.empty_offer(route), "aircraft": aircraft,
               "flight_number": route["id"], "requested_at": now, "manifest_seed": "fixture",
               "cargo_room_lbs": 30000}
    template = dispatch.generate(booking, app.FLEET, {})
    before = deepcopy(template)
    expected = dispatch.attach_transfers(deepcopy(template), [row], booking)
    actual = dispatch.attach_transfers(dispatch.copy_empty_transfer_sheet(template), [row], booking)
    assert actual == expected
    assert template == before


def test_deferred_receipt_keeps_the_same_deadline_and_handling(tmp_path, monkeypatch):
    import app
    from cargo_network import transfer_options
    from otto_fixtures import stock

    monkeypatch.setattr(app, "DB_PATH", tmp_path / "receipt.sqlite")
    now = 1796040000
    _, shipment, _ = stock(app, 1, now=now, origin="KCVG", destination="KSFO", aircraft="B752F")[0]
    with closing(app.db()) as con, con:
        con.execute("UPDATE cargo_movements SET details=json_set(details,'$.deadline',?) WHERE shipment_id=?",
                    (now + 1200.125, shipment))
        direct = transfer_options(con, "KCVG", "KSFO", (), now=now, release_fields=True)
        chosen = transfer_options(con, "KCVG", "KSFO", (), now=now, release_fields=True, selected_ids=[shipment])
    assert direct == chosen
    assert direct[0]["customer_deadline"] == now + 1200.125
