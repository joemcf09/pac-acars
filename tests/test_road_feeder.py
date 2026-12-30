"""KCVG–KSFO road feeder acceptance through PAC's shared custody and release paths."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timezone
import json
from threading import Barrier
import time

import pytest

from otto_fixtures import policy, stock, submit
from test_discretionary_cargo import enable
from test_soc_operations import setup
from test_staff_schedules import json_ok


def test_mainland_road_feeder_release_and_settlement(monkeypatch):
    import app as A
    import cargo_orders
    import cargo_supply
    import cargo_track

    staff, pilot, second, *_ = setup(A, enforce_airframes=False, volumetric_loading=True)
    enable(staff, cargo_orders.SETTING)
    now = time.time()
    template = A.ROUTES["PAC1022"]

    def route(code, final):
        return dict(template, id=code, origin=A.airport_obj("KCVG"), destination=A.airport_obj(final),
                    aircraft=["MD11F"], distance_nm=A._airport_nm("KCVG", final), target_block_min=300)
    sfo, lax, san = [route(code, final) for code, final in
                     (("PAC1022", "KSFO"), ("PAC1023", "KLAX"), ("PAC1024", "KSAN"))]
    routes = [sfo, lax, san]
    monkeypatch.setattr(A, "ROUTES", {r["id"]: r for r in routes})
    monkeypatch.setattr(A, "scheduled_connectivity", lambda con=None: routes)

    endpoint = "/api/staff/cargo-demand/management"

    def setting(**edits):
        state = json_ok(staff.get(endpoint))
        return staff.post(endpoint, headers={"X-Cargo-Confirmation": state["confirmation"]},
                          json={"action":"save", "revision": state["revision"], "edits": {"fields": edits}})

    assert json_ok(staff.get(endpoint))["configuration"]["fields"]["road_max_nm"] == 300
    assert setting(road_max_nm=501).status_code == 400
    assert setting(road_max_nm=-1).status_code == 400
    reg, opportunistic, awb = stock(A, 1, now=now, destination="KLAX", origin="KCVG", aircraft="MD11F")[0]
    _, longer, _ = stock(A, 1, now=now, destination="KSAN", origin="KCVG", aircraft="MD11F")[0]
    _, island, _ = stock(A, 1, now=now, destination="KAVX", origin="KCVG", aircraft="MD11F")[0]
    _, protected, _ = stock(A, 1, now=now, destination="KLAX", origin="KCVG", aircraft="MD11F")[0]
    _, too_late, _ = stock(A, 1, now=now, destination="KLAX", origin="KCVG", aircraft="MD11F")[0]
    _, legacy, _ = stock(A, 1, now=now, destination="KAVX", origin="KCVG", aircraft="MD11F")[0]
    with closing(A.db()) as con, con:
        for sid in (opportunistic, longer, island, protected, too_late):
            con.execute("UPDATE cargo_shipments SET data=json_set(data,'$.unified_persistent_cargo',json('true')) WHERE id=?", (sid,))
        con.execute("UPDATE cargo_shipments SET handling='[\"AVI\"]' WHERE id=?", (protected,))
        con.execute("UPDATE cargo_movements SET details=json_set(details,'$.deadline',?) WHERE shipment_id=?", (now+6*3600, too_late))
        con.execute("UPDATE cargo_shipments SET data=json_set(data,'$.truck_from','KSFO') WHERE id=?", (legacy,))

    body = dict(mission_id=sfo["id"], aircraft="MD11F")

    def load(**edits):
        return json_ok(pilot.post("/api/plan/loadsheet", json=body | edits))

    def offered():
        return {row["id"]: row for row in load()["transfer_options"]}

    json_ok(setting(road_max_nm=0))
    assert set(offered()) == {legacy}
    json_ok(setting(road_max_nm=280))
    assert set(offered()) == {legacy}
    json_ok(setting(road_max_nm=300))
    options = offered()
    assert set(options) == {opportunistic, legacy}
    assert options[opportunistic]["road_feeder"] == {
        "destination":"KLAX", "via":"KSFO", "distance_nm":round(A._airport_nm("KSFO", "KLAX")),
        "transit_min":720, "authorized":False}
    assert 280 < A._airport_nm("KSFO", "KLAX") <= 300
    assert opportunistic in load()["cargo_transfer_ids"]
    json_ok(setting(road_max_nm=400, road_pct=25))
    assert set(offered()) == {opportunistic, longer, legacy}
    graph = cargo_supply.network(routes)
    assert graph is not cargo_supply.network(routes, road_max_nm=0)
    assert not cargo_supply.network(routes, road_max_nm=0).road
    assert "KSAN" not in graph.road["KSFO"] and "KSAN" in cargo_supply.network(routes, road_max_nm=400).road["KSFO"]
    cfg = json_ok(staff.get(endpoint))["configuration"]["fields"]
    assert (cfg["road_max_nm"], cfg["road_pct"]) == (400, 25)
    listing = json_ok(second.get("/api/cargo/shipments?view=opportunities&station=KCVG"))
    item = next(x for x in listing["shipments"] if x["id"] == opportunistic)
    assert item["sectors"][sfo["destination"]["icao"]] == "Road feeder"
    assert item["sectors"]["KLAX"] == "Direct"
    assert json_ok(pilot.post("/api/booking", json=body | {"cargo_transfer_ids": []}), 409)["needs_empty_cargo_confirmation"]

    # A dated, available service with room protects direct delivery. A later
    # operation, or a published service without usable lift, leaves the feeder available.
    with monkeypatch.context() as dated:
        departure = dict(out=now+1800, scheduled_in=now+4*3600, arr="KLAX", mission=lax)
        dated.setattr(A.dated, "mode", lambda con: {"mode":"soc"})
        dated.setattr(A.otto, "schedule_candidates", lambda *args, origins, **kwargs:
                      [departure] if origins == {"KCVG"} else [])
        dated.setattr(A.scheduled_aircraft, "operating_problem", lambda *args, **kwargs: None)
        dated.setattr(A, "stock_payload_limit", lambda *args, **kwargs: 8000)
        with closing(A.db()) as con:
            ready = A.road_planning_policy(con, "KCVG", now)
            data = {"origin":{"icao":"KCVG"}, "unit_details":[{"shc":["GEN"]}]}
            assert not ready.plan("KCVG", "KSFO", "KLAX", data, arrival=now+5*3600, weight=4000)
            assert ready.plan("KCVG", "KSFO", "KLAX", data, arrival=now+5*3600, weight=9000)
            departure["out"] += 24*3600
            departure["scheduled_in"] += 24*3600
            later = A.road_planning_policy(con, "KCVG", now)
            assert later.plan("KCVG", "KSFO", "KLAX", data, arrival=now+5*3600, weight=4000)

    confirmation = policy(staff, True, 10)
    request = dict(network="legacy", source_id=sfo["id"], registration=reg, cargo_ids=[opportunistic],
                   departure=datetime.fromtimestamp(now+300, timezone.utc).isoformat())
    otto_release, preview = submit(staff, confirmation, request, commit=False)
    assert preview["shipments"][0]["routing"]["road_feeder"]["destination"] == "KLAX"
    gate = Barrier(2)

    def book(client, path, payload, headers=None):
        gate.wait()
        return client.post(path, json=payload, headers=headers)

    with ThreadPoolExecutor(max_workers=2) as executor:
        human = executor.submit(book, pilot, "/api/booking", body | {"cargo_transfer_ids":[opportunistic]})
        auto = executor.submit(book, staff, "/api/staff/otto/dispatch", otto_release,
                               {"X-Otto-Confirmation":confirmation})
        human, auto = human.result(), auto.result()
    assert sorted([human.status_code, auto.status_code]) == [200,409], [human.json, auto.json]
    json_ok(setting(road_max_nm=0))
    with closing(A.db()) as con, con:
        row = con.execute("SELECT * FROM cargo_shipments WHERE id=?", (opportunistic,)).fetchone()
        key = row["reserved_booking_key"]
        if human.status_code == 200:
            booking = human.json
            identity = {"pirep_id":"road-feeder-human", "pilot_id":"PAC0002"}
        else:
            op = con.execute("SELECT * FROM otto_flights WHERE id=?", (auto.json["id"],)).fetchone()
            booking = json.loads(op["detail"])["booking"]
            identity = {"otto_id":op["id"]}
        assert booking["cargo_road_feeders"][opportunistic]["destination"] == "KLAX"
        report = dict(arr="KSFO", status="Delivered", review_status="Accepted")
        args = con, booking, booking["dispatch"]["shipments"], report, key, "road-fixture", now+5*3600
        A.cargo_network.record_arrival(*args, **identity)
        with pytest.raises(ValueError, match="no longer belongs"):
            A.cargo_network.record_arrival(*args, **identity)
        final = con.execute("SELECT origin,destination,current_station,status,awb FROM cargo_shipments WHERE id=?",
                            (opportunistic,)).fetchone()
        assert tuple(final) == ("KCVG", "KLAX", "KLAX", "DELIVERED", awb)
        events = con.execute("SELECT details FROM cargo_movements WHERE shipment_id=? AND event_type='FLIGHT_ARRIVAL'",
                             (opportunistic,)).fetchall()
        assert len(events) == 1
        details = json.loads(events[0][0])
        assert details["road_feeder"]["estimated_delivery_at"] == now+17*3600
        assert cargo_track.lookup(con, awb)["destination"] == "KLAX"


def test_available_direct_lift_and_geographic_limits():
    import app as A
    import cargo_road

    now = time.time()
    def alternatives(station, final, customer, weight, available_at, delivery):
        return (station, final) == ("KCVG", "KLAX") and weight <= 5000 and available_at < now+1800 < delivery
    data = dict(origin={"icao":"KCVG"}, unit_details=[{"shc":["GEN"]}])
    road = cargo_road.Policy(300, A._airport_nm, A.AIRPORTS, alternatives, now=now)
    assert not road.plan("KCVG", "KSFO", "KLAX", data, arrival=now+3600, weight=4000)
    assert road.plan("KCVG", "KSFO", "KLAX", data, arrival=now+3600, weight=6000)
    assert not road.corridor("KBOS", "KACK")
    assert not road.corridor("KDTW", "CYQG")
    assert not road.corridor("KLAX", "KAVX")
    assert not road.progress("KLAX", "KSFO", "KSAN", 1.45)
