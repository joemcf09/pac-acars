"""Exercise durable departure freight through the human and Otto planning APIs."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timezone
import json
from threading import Barrier
import time

from otto_fixtures import policy, stock
from test_soc_operations import setup, switch
from test_staff_schedules import PASSWORD, URL, json_ok


def test_departure_planning_and_rollback():
    import app as A
    import cargo_departures as D
    import cargo_orders
    import cargo_tariffs
    import commodity_catalog

    staff, pilot, other, _, _ = setup(A)
    route_id = "PAC1094"
    origin, destination = "KCVG", "KSFO"
    with closing(A.db()) as con, con:
        frames = {}
        for code in ("B752F", "B763F"):
            frame = con.execute("SELECT reg FROM airframes WHERE type=? LIMIT 1", (code,)).fetchone()
            frames[code] = frame["reg"]
            con.execute("UPDATE airframes SET location=?,status='Available' WHERE reg=?", (origin, frame["reg"]))
    plan = dict(mission_id=route_id, aircraft="B752F", airframe=frames["B752F"])
    otto_plan = dict(network="legacy", source_id=route_id, registration=frames["B752F"], cargo_ids=None)
    confirmation = policy(staff, True, 10)

    def feature(key, active):
        state = json_ok(staff.get("/api/staff/features"))
        entry = next(row for row in state["features"] if row["id"] == key)
        return json_ok(staff.post("/api/staff/features", json=dict(
            id=key, enabled=active, confirmed=True, reason="DC-06 isolated acceptance", revision=entry["revision"]),
            headers={"X-Staff-Feature-Confirmation": state["confirmation"]}))["feature"]

    def batches():
        with closing(A.db()) as con:
            return [dict(row) for row in con.execute("SELECT * FROM cargo_departure_opportunities")]

    def loads(client=pilot, values=plan):
        return json_ok(client.post("/api/plan/loadsheet", json=values))

    feature(cargo_orders.SETTING, True)
    feature(commodity_catalog.SETTING, True)
    feature(cargo_tariffs.SETTING, True)
    assert feature(D.SETTING, True)["default"] is False
    json_ok(other.get("/api/scheduled-network"))
    assert not batches()
    assert loads(values=plan | {"cargo_transfer_ids": []})["cargo_transfer_ids"] == []
    assert not batches()

    # Existing direct and explicitly routed road freight have first access.
    now = time.time()
    _, existing, _ = stock(A, 1, now=now, origin=origin, destination=destination, aircraft="B752F", weight_lbs=2500)[0]
    _, feeder, _ = stock(A, 1, now=now, origin=origin, destination="KLAX", aircraft="B752F", weight_lbs=2500)[0]
    with closing(A.db()) as con, con:
        row = con.execute("SELECT data FROM cargo_shipments WHERE id=?", (feeder,)).fetchone()
        con.execute("UPDATE cargo_shipments SET data=? WHERE id=?", (
            json.dumps(json.loads(row["data"]) | {cargo_orders.SETTING: True, "truck_from": destination}), feeder))
    preview_api = "/api/staff/cargo-demand/preview"
    preview_request = dict(origin=origin, destination=destination, date="2026-12-30", mission_id=route_id, aircraft="B752F")
    preview = json_ok(staff.post(preview_api, json=preview_request))
    feature(D.SETTING, False)
    disabled = json_ok(staff.post(preview_api, json=preview_request))
    assert preview["current"]["tender_lbs_day"] == disabled["current"]["tender_lbs_day"]
    assert preview["current"]["strategic_export"] == disabled["current"]["strategic_export"]
    feature(D.SETTING, True)
    assert preview["departure"]["eligible_awbs"] == 2
    assert preview["departure"]["saved"]["supplemental_lbs"] > 0
    assert not batches()

    go = Barrier(3)

    def human(client):
        go.wait(timeout=8)
        return loads(client)

    def otto():
        go.wait(timeout=8)
        return json_ok(staff.post("/api/staff/otto/loadsheet", json=otto_plan,
                                  headers={"X-Otto-Confirmation": confirmation}))

    with ThreadPoolExecutor(max_workers=3) as pool:
        requests = (pool.submit(human, pilot), pool.submit(human, other), pool.submit(otto))
        human_result, other_result, otto_result = (request.result() for request in requests)
    batch, = batches()
    assert batch["awbs"] > 0
    assert batch["destination"] == destination
    assert {existing, feeder} <= set(human_result["cargo_transfer_ids"])
    assert otto_result["cargo_ids"]
    assert set(other_result["cargo_transfer_ids"]) == set(human_result["cargo_transfer_ids"])
    assert loads()["cargo_transfer_ids"] == human_result["cargo_transfer_ids"]
    assert A.load_booking("PAC0002") is None
    assert A.load_booking("PAC0003") is None

    # A new login has no state from the abandoned preliminary loadsheet.
    resumed = A.app.test_client()
    json_ok(resumed.post("/api/auth/login", json={"pilot_id": "PAC0002", "password": PASSWORD}))
    assert loads(resumed)["cargo_transfer_ids"] == human_result["cargo_transfer_ids"]
    with closing(A.db()) as con:
        generated = list(con.execute("SELECT * FROM cargo_shipments WHERE json_extract(data,'$.departure_cargo')=?",
                                     (batch["opportunity"],)))
        assert len(generated) == batch["awbs"]
        assert sum(row["gross_weight_lbs"] for row in generated) == batch["pounds"]
        awards = con.execute("SELECT destination,pounds FROM cargo_departure_market_awards WHERE opportunity=?",
                             (batch["opportunity"],)).fetchall()
        assert [tuple(row) for row in awards] == [(destination, batch["pounds"])]
        assert batch["offered_lbs"] >= batch["pounds"]
        assert batch["awbs"] <= batch["attempts"] <= D.MAX_TENDERS
        assert all(row["booking_key"].startswith("ORDER:") and row["status"] == "AT_STATION"
                   and row["reserved_booking_key"] is None for row in generated)
        assert con.execute("SELECT COUNT(*) FROM cargo_commercial_effects").fetchone()[0] == 0
        assert con.execute("SELECT COUNT(*) FROM cargo_movements WHERE event_type='ORDER_RECEIVED'").fetchone()[0] == len(generated) + 2
    assert loads(other, plan | dict(aircraft="B763F", airframe=frames["B763F"]))["cargo_transfer_ids"]
    book = plan | dict(cargo_transfer_ids=human_result["cargo_transfer_ids"], manifest_seed=human_result["seed"])
    booking = json_ok(pilot.post("/api/booking", json=book))
    manifest = booking["dispatch"]
    assert manifest["weights"]["payload_lbs"] == human_result["loadsheet"]["payload"]
    assert manifest["weights"]["payload_lbs"] > manifest["totals"]["weight_lbs"]
    assert feature(D.SETTING, False)["effective"] is False
    assert json_ok(pilot.get("/api/dispatch"))["weights"]["payload_lbs"] == manifest["weights"]["payload_lbs"]
    json_ok(pilot.delete("/api/booking"))
    assert loads()["cargo_transfer_ids"]
    feature(D.SETTING, True)
    recreated = json_ok(pilot.post("/api/booking", json=book))
    json_ok(pilot.delete("/api/booking", json=dict(requested_at=recreated["requested_at"])))
    assert batches() == [batch]

    # Migrating this service into SOC Basic carries daily access without
    # creating a second opportunity or inventing a dated departure.
    headers = {"X-Schedule-CSRF": json_ok(staff.get(URL + "/workspace"))["csrf"]}
    day = datetime.fromtimestamp(now, timezone.utc).date().isoformat()
    terms = dict(scheduling_model="basic", name="KSFO fixture", namespace="PAC",
                 category="Mainline", numbers={"basic": 1094}, aircraft_assignment="restricted",
                 legs=[dict(origin=origin, destination=destination, block=282, types=["B752F", "B763F"], route=route_id)])
    draft = json_ok(staff.post(URL + "/drafts", headers=headers, json={"terms": terms}), 201)
    publish = dict(selection=[draft], effective=day)
    review = json_ok(staff.post(URL + "/publication-preview", headers=headers, json=publish))
    json_ok(staff.post(URL + "/publish", headers=headers, json=publish | {"token": review["token"]}))
    switch(staff, "soc", source=(route_id,))
    basic = plan | {"mission_id": "BSC-" + draft["id"]}
    assert loads(values=basic)["cargo_transfer_ids"]
    with closing(A.db()) as con:
        assert con.execute("SELECT COUNT(*) FROM soc_sector").fetchone()[0] == 0
    assert batches() == [batch]


def test_stable_opportunity_key_and_technical_stops():
    import cargo_departures as D

    now = 1800000000
    route = dict(id="fixture", category="Scheduled", cargo="General freight",
                 origin={"icao": "VHHH"}, destination={"icao": "PANC"})
    rotation = dict(route, soc_rotation={"unload": "KCVG", "technical_origin": False})
    assert D.opportunity(rotation, now).startswith("VHHH:KCVG:")
    assert D.opportunity(dict(rotation, aircraft=["B748F"]), now + 1) == D.opportunity(rotation, now)
    assert D.opportunity(dict(rotation, soc_rotation={"unload": "KCVG", "technical_origin": True}), now) is None
    assert D.opportunity(dict(route, soc={"dep": now + D.PLANNING_HORIZON + 1}), now) is None
    assert D.opportunity(dict(route, category="Ferry"), now) is None
