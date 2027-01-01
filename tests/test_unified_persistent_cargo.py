"""Staging acceptance for the existing scheduler, booking, Otto and PIREP entry points."""
from contextlib import closing
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import json
from math import ceil
import time
from unittest.mock import patch

from otto_fixtures import policy, stock, submit
from test_soc_operations import setup, switch
from test_staff_schedules import URL, json_ok


def test_automatic_cargo_respects_retained_routing(monkeypatch):
    import cargo_network

    # The next stop on a planned route may be farther from the final destination.
    distances = {("ORIG", "DEST"): 400, ("HUB1", "DEST"): 600, ("HUB2", "DEST"): 800}
    monkeypatch.setattr(cargo_network, "station_distance", lambda a, b: distances.get((a, b)))
    item = {"origin": "ORIG", "destination": "DEST", "data": {"unified_persistent_cargo": True}}
    assert not cargo_network.automatic_progress(item, "ORIG", "HUB1")
    for field in ("organic_export_path", "strategic_export_path"):
        routed = dict(item, data={**item["data"], field: ["HUB1", "HUB2", "DEST"]})
        assert cargo_network.automatic_progress(routed, "ORIG", "HUB1")
        assert cargo_network.automatic_progress(routed, "HUB1", "HUB2")
        assert not cargo_network.automatic_progress(routed, "HUB2", "ORIG")


def test_unified_persistent_cargo():
    import analysis
    import app as A
    import cargo_orders
    import cargo_revenue
    import cargo_management
    import company
    import otto
    import warehouses
    from flightgen import fly
    from tracker import FlightRecorder

    staff, pilot, ceo, observer, narrow_tails = setup(A)
    with closing(A.db()) as con, con:
        company.assign(con, "PAC0003", "ceo")
    feature = "/api/staff/features"
    key = cargo_orders.SETTING
    assert observer.get(feature).status_code == 403
    assert pilot.post("/api/settings", json={key: True}).status_code == 403

    def setting(client, enabled):
        data = json_ok(client.get(feature))
        control = next(entry for entry in data["features"] if entry["id"] == key)
        assert control["default"] is False
        response = client.post(feature, headers={"X-Staff-Feature-Confirmation": data["confirmation"]},
                               json={"id": key, "enabled": enabled, "confirmed": True,
                                     "revision": control["revision"], "reason": "Isolated staging acceptance"})
        assert json_ok(response)["feature"]["effective"] is enabled

    def count():
        with closing(A.db()) as con:
            return con.execute("SELECT COUNT(*) FROM cargo_shipments").fetchone()[0]

    route, onward = "PAC7001", "PAC7008"
    code = "B77F"
    base = {"mission_id": route, "aircraft": code}
    previous = json_ok(pilot.post("/api/booking", json=base))
    assert previous["dispatch"]["totals"]["weight_lbs"] > 0
    setting(ceo, True)
    assert json_ok(pilot.get("/api/bootstrap"))["booking"]["requested_at"] == previous["requested_at"]
    assert json_ok(pilot.get("/api/dispatch"))["totals"]["weight_lbs"] == previous["dispatch"]["totals"]["weight_lbs"]
    json_ok(pilot.delete("/api/booking"))
    initial = count()
    routes = json_ok(pilot.get("/api/bootstrap"))["routes"]
    assert next(r for r in routes if r["id"] == route)["payload_lbs"] == 0
    for _ in range(2):
        plan = json_ok(pilot.post("/api/plan/loadsheet", json=base))
        assert plan["totals"]["weight_lbs"] == 0
    assert count() == initial
    empty = json_ok(pilot.post("/api/booking", json={**base, "cargo_transfer_ids": []}))
    assert not empty["dispatch"]["shipments"] and empty["dispatch"]["totals"]["weight_lbs"] == 0
    json_ok(pilot.delete("/api/booking"))

    now = time.time()
    # Include every network origin in this small fixture. The worker owns the stock transaction.
    with (patch.object(A, "ROUTES", {r: A.ROUTES[r] for r in (route, onward)}),
          patch.dict(cargo_management.FIELDS, baseline=replace(cargo_management.FIELDS["baseline"], default=4_000_000))):
        for hours in range(12):
            with patch.object(A.time, "time", return_value=now + hours * 3600):
                result = A.stock_cargo_orders(background=True)
                assert result is not None
                assert A.stock_cargo_orders(background=True)["created"] == 0
            with closing(A.db()) as con:
                rows = [dict(row) for row in con.execute("""SELECT * FROM cargo_shipments
                    WHERE status='AT_STATION' AND json_extract(data,'$.unified_persistent_cargo')=1""")]
            connect = next((r for r in rows if (r["origin"], r["destination"]) == ("VHHH", "KCVG")), None)
            direct = next((r for r in rows if (r["origin"], r["destination"]) == ("PANC", "KCVG")), None)
            if connect and direct:
                break
    assert connect and direct and connect["id"] != direct["id"], [(r["origin"], r["destination"]) for r in rows]
    assert count() > initial
    selected = json_ok(pilot.post("/api/plan/loadsheet", json={**base, "cargo_transfer_ids": [connect["id"]]}))
    assert 0 < selected["totals"]["weight_lbs"] == connect["gross_weight_lbs"] < selected["cargo_room_lbs"]
    assert selected["shipments"][0]["awb"] == connect["awb"]
    # The stocking tick may generate other eligible AWBs that fill this flight first.
    # Hold the connecting shipment so the automatic plan must consider it first.
    claim = f"/api/cargo/shipments/{connect['id']}/claim"
    json_ok(pilot.post(claim))
    assert connect["id"] in json_ok(pilot.post("/api/plan/loadsheet", json=base))["cargo_transfer_ids"]
    json_ok(pilot.delete(claim))
    assert pilot.post("/api/booking", json={**base, "cargo_transfer_ids": [connect["id"]],
                                           "ofp": {"payload_lbs": 0}}).status_code == 409
    tail = stock(A, 1, now=now, origin="PANC", destination="KCVG")[0][0]
    booked = json_ok(pilot.post("/api/booking", json={**base, "cargo_transfer_ids": [connect["id"]],
                                                    "ofp": {"payload_lbs": selected["loadsheet"]["payload"]}}))
    assert staff.post("/api/booking", json={**base, "cargo_transfer_ids": [connect["id"]]}).status_code == 409
    # Rollback while reserved keeps the manifest. Re-activation also preserves the existing booking.
    setting(staff, False)
    assert json_ok(pilot.get("/api/dispatch"))["totals"]["weight_lbs"] == connect["gross_weight_lbs"]
    hello = json_ok(pilot.get("/api/acars/app/hello"))
    acars = hello["booking"]
    assert acars["dispatch"]["totals"]["weight_lbs"] == acars["cargo_weights"]["net_freight_lbs"] == connect["gross_weight_lbs"]
    assert acars["mission"]["payload_lbs"] == acars["cargo_weights"]["loaded_payload_lbs"] == selected["loadsheet"]["payload"]
    assert acars["cargo_weights"]["loaded_payload_lbs"] > connect["gross_weight_lbs"]
    setting(staff, True)
    json_ok(pilot.delete("/api/booking"))
    with closing(A.db()) as con:
        assert con.execute("SELECT status FROM cargo_shipments WHERE id=?", (connect["id"],)).fetchone()[0] == "AT_STATION"
    booked = json_ok(pilot.post("/api/booking", json={**base, "cargo_transfer_ids": [connect["id"]]}))
    json_ok(pilot.post("/api/acars/app/start", json={"source": "MSFS", "requested_at": booked["requested_at"]}))
    recorder = FlightRecorder(booked)
    runways = analysis.runways(A.DATA)
    for sample in fly("VHHH", runways["VHHH"][0][0], "PANC", runways["PANC"][0][0],
                      zfw=round(A.FLEET[code]["mtow_lbs"] * .55), fuel0=120_000):
        recorder.update(sample)
    json_ok(pilot.post("/api/acars/app/complete", json={"source": "MSFS", "record": recorder.export(),
                                                        "requested_at": booked["requested_at"]}))
    report = json_ok(pilot.post("/api/pirep", json={}))
    if report["review_status"] == "Pending":
        json_ok(staff.post(f"/api/staff/reviews/{report['id']}", json={"action": "accept"}))
    assert report["payload_lbs"] == connect["gross_weight_lbs"]
    with closing(A.db()) as con:
        first = cargo_revenue.diagnostic(con, connect["id"])
        assert (first["status"], first["station"], first["awb"]) == ("AT_STATION", "PANC", connect["awb"])
        assert 0 < first["recognized_cents"] < first["terms"]["maximum_cents"]

    confirmation = policy(staff, True, 10)
    operation, _, review = submit(staff, confirmation, dict(network="legacy", source_id=onward,
        registration=tail, cargo_ids=[connect["id"], direct["id"]]))
    assert review["payload_lbs"] == connect["gross_weight_lbs"] + direct["gross_weight_lbs"]
    assert otto.advance(A.db, A.app.logger) == (1, 0)
    headers = {"X-Otto-Confirmation": confirmation}
    json_ok(staff.post(f"/api/staff/otto/{operation}/expedite", headers=headers,
                       json={"reason": "Isolated staging acceptance", "confirmed": True}), 202)
    assert otto.advance(A.db, A.app.logger, limit=1) == (1, 0)
    with closing(A.db()) as con:
        occupancy = warehouses.admission_inventory(con)
        assert occupancy["KCVG"][1] >= review["payload_lbs"]
    assert otto.advance(A.db, A.app.logger) == (1, 0)
    assert otto.advance(A.db, A.app.logger) == (0, 0)
    with closing(A.db()) as con:
        service = A.lane_rep.compute(con, include_otto=True)
        assert service["PANC", "KCVG"]["service_flights"] == 1
        assert service["VHHH", "PANC"]["service_flights"] == 1
        for item, sectors in ((connect, 2), (direct, 1)):
            final = cargo_revenue.diagnostic(con, item["id"])
            assert (final["status"], final["station"], final["awb"]) == ("DELIVERED", "KCVG", item["awb"])
            assert final["remaining_cents"] == 0 and len(final["effects"]) == sectors
            row = con.execute("SELECT data,pieces,gross_weight_lbs FROM cargo_shipments WHERE id=?", (item["id"],)).fetchone()
            assert (row["pieces"], row["gross_weight_lbs"], row["data"]) == (
                item["pieces"], item["gross_weight_lbs"], item["data"])

    # Explicit empty Otto commercial releases keep their scheduled identity.
    with closing(A.db()) as con, con:
        con.execute("UPDATE airframes SET location='PANC' WHERE reg=?", (tail,))
        ready_at = con.execute("SELECT ready_at FROM aircraft_turnarounds WHERE flight_id=?", (operation,)).fetchone()[0]
    # Round up so ISO 8601 serialization never puts the departure before readiness.
    departure = datetime.fromtimestamp(ceil(ready_at), timezone.utc).isoformat()
    empty_id, _, review = submit(staff, confirmation, dict(network="legacy", source_id=onward,
                                                          registration=tail, cargo_ids=[], departure=departure))
    assert review["planned_out"] >= ready_at
    assert review["payload_lbs"] == 0 and review["revenue"] == 0 and review["loading_mode"] == "commercial"
    with closing(A.db()) as con:
        detail = json.loads(con.execute("SELECT detail FROM otto_flights WHERE id=?", (empty_id,)).fetchone()[0])
        assert detail["booking"]["mission"]["category"] == "Scheduled"

    # Fit an aircraft all the way to its planned weight limit and leave an extra AWB in stock.
    full_plan = dict(mission_id=onward, aircraft=code, cargo_transfer_ids=[])
    room = json_ok(pilot.post("/api/plan/loadsheet", json=full_plan))["cargo_room_lbs"]
    positions, tare = 20, 265
    share, balance = divmod(room - positions * tare, positions)
    load = stock(A, positions, now=now, origin="PANC", destination="KCVG", weight_lbs=share)
    with closing(A.db()) as con, con:
        # Single-piece groups each use one PMC, so they can target the exact gross allowance.
        con.executemany("""UPDATE cargo_shipments SET pieces=1,
            data=json_set(data,'$.pieces',1,'$.unit_details[0].pieces',1) WHERE id=?""",
                        [(record[1],) for record in load])
        sid = load[-1][1]
        con.execute("""UPDATE cargo_shipments SET gross_weight_lbs=gross_weight_lbs+?,
            data=json_set(data,'$.weight_lbs',gross_weight_lbs+?,
                                 '$.unit_details[0].weight_lbs',gross_weight_lbs+?) WHERE id=?""",
            (balance, balance, balance, sid))
    full_plan["cargo_transfer_ids"] = [item[1] for item in load]
    overflow = stock(A, 1, now=now, origin="PANC", destination="KCVG", weight_lbs=1000)[0][1]
    assert pilot.post("/api/plan/loadsheet", json={**full_plan,
        "cargo_transfer_ids": [*full_plan["cargo_transfer_ids"], overflow]}).status_code == 409
    full = json_ok(pilot.post("/api/booking", json=full_plan))
    assert full["dispatch"]["totals"]["loaded_payload_lbs"] == room
    assert full["dispatch"]["totals"]["uld_tare_lbs"] == positions * tare
    with closing(A.db()) as con:
        assert con.execute("SELECT status FROM cargo_shipments WHERE id=?", (overflow,)).fetchone()[0] == "AT_STATION"
    json_ok(pilot.delete("/api/booking"))

    # A reserved-on-hand load fills the shed even though it is unavailable in the picker.
    blocker = stock(A, 1, now=now, origin="KCVG", destination="KCLT", aircraft="B738F", weight_lbs=764_900)[0]
    with closing(A.db()) as con, con:
        con.execute("UPDATE cargo_shipments SET status='BOOKED', reserved_booking_key='synthetic' WHERE id=?", (blocker[1],))
    previous_total = count()
    with patch.object(A, "ROUTES", {"PAC1022": A.ROUTES["PAC1022"]}), patch.object(A.time, "time", return_value=now + 2*86400):
        result = A.stock_cargo_orders(background=True)
        assert result["created"] == 0, result
    assert count() == previous_total

    # Both SOC projections read the warehouse mode and publication issues no AWBs.
    current = datetime.now(timezone.utc)
    day = current.date()
    departure = (current + timedelta(hours=2)).replace(minute=0, second=0, microsecond=0)
    schedule_headers = {"X-Schedule-CSRF": json_ok(staff.get(URL + "/workspace"))["csrf"]}
    advanced_terms = dict(name="Scheduled warehouse cargo", namespace="SOC", basis="utc",
                          start=departure.date().isoformat(), validity="once", aircraft_assignment="restricted",
                          numbers={str(departure.weekday()): 1702}, legs=[dict(origin="KCVG",destination="KCLT",
                          departure=departure.strftime("%H:%M"),block=90,types=["B733F"],route="PAC1022")])
    issued = json_ok(staff.post(URL + "/drafts",headers=schedule_headers,json={"terms":advanced_terms}),201)
    issue = dict(selection=[issued],effective=departure.date().isoformat())
    review = json_ok(staff.post(URL + "/publication-preview",headers=schedule_headers,json=issue))
    assert review["token"], review.get("errors")
    json_ok(staff.post(URL + "/publish",headers=schedule_headers,json=dict(issue,token=review["token"])))
    basic = dict(scheduling_model="basic", name="Dedicated catalogue customer", namespace="SOC",
                 customer_ref="charter:dhl", category="Mainline", numbers={"basic": 412},
                 legs=[dict(origin="KCVG", destination="KCLT", block=95, types=["B733F"])])
    draft = json_ok(staff.post(URL + "/drafts", headers=schedule_headers, json={"terms": basic}), 201)
    payload = dict(selection=[draft], effective=day.isoformat())
    preview = json_ok(staff.post(URL + "/publication-preview", headers=schedule_headers, json=payload))
    json_ok(staff.post(URL + "/publish", headers=schedule_headers, json=dict(payload, token=preview["token"])))
    assert count() == previous_total
    switch(staff, "soc", source=["PAC1022"])
    basic_flight = next(f for f in json_ok(pilot.get("/api/scheduled-network?scheduling_model=basic"))["flights"]
                        if f.get("soc_basic"))
    flights = json_ok(pilot.get("/api/scheduled-network",query_string={"scheduling_model":"advanced",
                                                                       "date":departure.date().isoformat()}))["flights"]
    assert basic_flight[key] and basic_flight["payload_lbs"] == 0
    assert any(f.get("soc") and f.get(key) and f["payload_lbs"] == 0 for f in flights)
    with closing(A.db()) as con, con:
        customer_lanes = [r for r in A.commercial_connectivity(con, time.time()) if r.get("customer_ref") == "charter:dhl"]
        assert customer_lanes
        con.execute("UPDATE cargo_orders_state SET last=0")
        con.execute("UPDATE cargo_shipments SET status='WITHDRAWN',reserved_booking_key=NULL WHERE id=?", (blocker[1],))
    with (patch.object(A, "commercial_connectivity", return_value=customer_lanes),
          patch.dict(cargo_management.FIELDS, baseline=replace(cargo_management.FIELDS["baseline"], default=4_000_000))):
        assert A.stock_cargo_orders(background=True)["created"] > 0
    basic_input = dict(mission_id=basic_flight["id"], soc_revision=basic_flight["soc_basic"]["rev"],
                       aircraft="B733F", airframe=narrow_tails[0])
    dedicated = json_ok(pilot.post("/api/plan/loadsheet", json=basic_input))
    assert dedicated["shipments"] and all(s["customer_ref"] == "charter:dhl" for s in dedicated["shipments"])
    unrelated = stock(A, 1, now=now, origin="KCVG", destination="KCLT", aircraft="B733F")[0][1]
    assert pilot.post("/api/booking", json={**basic_input, "cargo_transfer_ids": [unrelated]}).status_code == 409
    sid = dedicated["shipments"][0]["shipment_id"]
    booking = json_ok(pilot.post("/api/booking", json={**basic_input, "cargo_transfer_ids": [sid]}))
    assert booking["dispatch"]["shipments"][0]["shipment_id"] == sid
    json_ok(pilot.delete("/api/booking"))
    advanced = next(f for f in flights if f["origin"]["icao"] == "KCVG" and f["bookable"])
    flight, _, review = submit(staff, confirmation, dict(network="soc", source_id=advanced["soc"]["id"],
                                                          registration=narrow_tails[1], cargo_ids=[sid]))
    assert review["shipments"][0]["shipment_id"] == sid and review["payload_lbs"] > 0
    setting(staff, False)
    with closing(A.db()) as con:
        row = con.execute("SELECT status,reserved_booking_key FROM cargo_shipments WHERE id=?", (sid,)).fetchone()
        assert tuple(row) == ("BOOKED", "OTTO:" + flight)
