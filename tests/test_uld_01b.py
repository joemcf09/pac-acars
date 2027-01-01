"""Bounded placement and native warehouse ULD custody regression."""
from contextlib import closing
from copy import deepcopy
from datetime import datetime, timezone

import pytest

import cargo_network
import dispatch
import otto_cargo
import uld_load
from test_uld_01a import check_quantities, parcel, strategy
from test_uld_lifecycle import stock_items
from tools.uld_packing_comparison import FLEET, manifest


def test_lower_deck_retry_reserves_main_envelopes():
    # Measured cube and known ordinary freight in this controlled case. It
    # reproduces the envelope conflict without inventing historical DG evidence.
    small = [parcel(n, 5_000, 10.7, pieces=1, origin="ZSPD") for n in range(9)]
    large = [parcel(20 + n, 3_000, 13.5, pieces=1, origin="ZSPD") for n in range(30)]
    with strategy("first_fit"), pytest.raises(dispatch.PackingError, match="position envelopes"):
        manifest(small + large, code="B744F")
    fixed = manifest(small + large, code="B744F")
    assert len(fixed["positions"]) == 39
    assert {p["awb"] for p in fixed["positions"] if p["pos"].startswith("L")} == {item["awb"] for item in small}
    check_quantities(small + large, fixed)
    assert fixed["positions"] == manifest(small + large, code="B744F")["positions"]


@pytest.mark.parametrize(("codes", "reason"), [
    (("AOG", "COU"), None),
    (("AOG", "HEA"), "special_handling"),
    (("ECC", "RMD"), "dangerous_goods"),
    (("ELI", "ECC"), "unverified_handling"),
    (("GEN", "Other"), "unverified_handling"),
    (("FRA", "WET"), "special_handling"),
    (("PIL", "CRT"), "special_handling"),
])
def test_documented_codes_do_not_relax_other_restrictions(codes, reason):
    item = parcel(1, 500, 2, shc=codes)
    assert uld_load.restriction(item, item["data"]["unit_details"][0]) == reason
    assert uld_load.consolidation_status(item)["eligible"] == (reason is None)
    assert uld_load.consolidation_status(item)["policy_version"] == uld_load.HANDLING_POLICY_VERSION


ROUTE_FIXTURES = [
    ("B732F", "KCVG", "KORD", "KORD"), ("B733F", "KCVG", "KORD", "KORD"),
    ("B738F", "KMIA", "KCVG", "KCVG"), ("B722F", "KCVG", "KSFO", "KSFO"),
    ("B752F", "PANC", "KONT", "KONT"), ("A306F", "KCVG", "KLAX", "KLAX"),
    ("B763F", "SKBO", "KMIA", "KCVG"), ("A332F", "EBLG", "KCVG", "KCVG"),
    ("MD11F", "RKSI", "PANC", "KCVG"), ("B77F", "VHHH", "PANC", "KCVG"),
    ("B742F", "VHHH", "PANC", "KCVG"), ("B744F", "ZSPD", "PANC", "KLAX"),
    ("B748F", "EDDF", "KCVG", "KCVG"),
]


@pytest.mark.parametrize(("aircraft", "origin", "unload", "final"), ROUTE_FIXTURES)
def test_mixed_density_and_common_unload_on_every_aircraft(aircraft, origin, unload, final):
    mission = dict(id="ULD-01B-FIXTURE", origin={"icao": origin}, destination={"icao": unload},
                   payload_lbs=0, unified_persistent_cargo=True, category="Scheduled")
    plan = dict(mission=mission, aircraft=aircraft, requested_at=1798632000, flight_number="ULD-01B-FIXTURE",
                manifest_seed="Regional ULD fixture")
    items = [parcel(n, weight, cube, pieces=pieces, origin=origin, destination=final)
             for n, (weight, cube, pieces) in enumerate(((3250, 1.20, 1), (250, 1.81, 9), (400, 1.68, 11)))]
    items.append(parcel(10, 325, .5, pieces=4, origin=origin, destination=unload))
    special = parcel(11, 410, .72, origin=origin, destination=final, shc=("PIL", "CRT"))
    items.append(special)
    loaded = dispatch.generate(plan, FLEET, {"id": "PAC", "name": "Controlled fleet fixture"})
    dispatch.attach_transfers(loaded, items, plan)
    check_quantities(items, loaded)
    assert any(len(p["allocations"]) > 1 for p in loaded["positions"])
    assert all(p["commercial_unload"] == unload for p in loaded["positions"])
    assert all(len(p["allocations"]) == 1 for p in loaded["positions"] if p["awb"] == special["awb"])


def test_commercial_warehouse_custody_and_breakdown():
    import app

    now = datetime(2026, 12, 30, 12, tzinfo=timezone.utc).timestamp()
    origin, hub, final = "VHHH", "PANC", "KCVG"
    items = [parcel(n, 1_000, 2, origin=origin, destination=final) for n in range(3)]
    for item in items:
        item["data"]["organic_export_path"] = [hub, final]
    records, _, _ = stock_items(app, now, items, "B77F")
    ids = [record[1] for record in records]
    route = dict(app.ROUTES["PAC7001"], unified_persistent_cargo=True)
    onward = dict(app.ROUTES["PAC7008"], unified_persistent_cargo=True)
    route["payload_lbs"] = onward["payload_lbs"] = 0

    def booking(mission, clock, aircraft="B77F"):
        return dict(mission=mission, requested_at=clock, aircraft=aircraft,
                    flight_number=mission["id"], manifest_seed="Commercial ULD test")

    def pack(plan, selected):
        plan["dispatch"] = app.build_dispatch_with_transfers(
            plan, selected, room_lbs=100_000, captain={"id": "PAC0001", "name": "PAC"})
        return plan["dispatch"]

    with closing(app.db()) as con, con:
        routes = app.scheduled_connectivity(con)
        inbound = booking(route, now)
        selected = cargo_network.selected_transfers(con, ids, origin, hub, routes, mission=route)
        inbound_load = pack(inbound, selected)
        assert len(inbound_load["positions"]) == 1
        built = inbound_load["positions"][0]
        assert built["commercial_unload"] == hub
        assert built["warehouse_action"] == "built"
        cargo_network.register_booking(con, inbound, "PAC0001", now=now)
        key = cargo_network.booking_cargo_key(inbound, "PAC0001")
        cargo_network.record_arrival(con, inbound, inbound_load["shipments"], {"arr": hub, "status": "Delivered"},
                                     key, "uld-test-inbound", now + 120)
        assert all(tuple(r) == (hub, "AT_STATION", None) for r in con.execute(
            "SELECT current_station,status,reserved_booking_key FROM cargo_shipments"))
        assert con.execute("SELECT COUNT(*) FROM cargo_movements WHERE event_type='FLIGHT_ARRIVAL'").fetchone()[0] == 3

        human = cargo_network.selected_transfers(con, ids, hub, final, routes, mission=onward)
        otto = otto_cargo.shipments(con, hub, final, routes, now + 121, otto_cargo.ROUTE_COMPATIBLE,
                                    mission=onward, shipment_ids=ids)
        assert all(item.get("commercial_uld") for item in human)
        assert sum(len(item["commercial_uld"]["units"]) for item in human) == 1
        continued = booking(onward, now + 160)
        loaded = pack(continued, human)
        assert loaded["positions"] == pack(booking(onward, now + 160), otto)["positions"]
        assert len(loaded["positions"]) == 1 and loaded["positions"][0]["unit"] == built["unit"]
        assert loaded["positions"][0]["warehouse_action"] == "intact_transfer"
        assert loaded["totals"] == inbound_load["totals"]
        check_quantities(human, loaded)

        subset = pack(booking(onward, now + 160), human[1:])
        assert all(p["unit"] != built["unit"] and p["warehouse_action"] == "rebuilt" for p in subset["positions"])
        unsupported = pack(booking(onward, now + 160, "B738F"), human)
        assert all(p["warehouse_action"] == "rebuilt" for p in unsupported["positions"])
        conflicting = deepcopy(human)
        conflicting[-1]["routing"] = {"unload_station": "KLAX"}
        assert all(p["warehouse_action"] == "rebuilt" for p in pack(booking(onward, now + 160), conflicting)["positions"])

        cargo_network.register_booking(con, continued, "PAC0001", now=now + 160)
        key = cargo_network.booking_cargo_key(continued, "PAC0001")
        cargo_network.record_arrival(con, continued, loaded["shipments"], {"arr": final, "status": "Delivered"},
                                     key, "uld-test-outbound", now + 300)
        assert all(tuple(r) == (final, "DELIVERED", None) for r in con.execute(
            "SELECT current_station,status,reserved_booking_key FROM cargo_shipments"))
        assert con.execute("SELECT COUNT(*) FROM cargo_movements WHERE event_type='FLIGHT_ARRIVAL'").fetchone()[0] == 6
