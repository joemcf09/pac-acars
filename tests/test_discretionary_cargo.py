"""DC-05 acceptance through pilot booking, Otto release and accepted movement entry points."""

from contextlib import closing
from datetime import datetime, timezone
import json
import time

import pytest

from otto_fixtures import policy, stock, submit
from test_soc_operations import setup
from test_staff_schedules import json_ok


def enable(client, *keys):
    for key in keys:
        features = json_ok(client.get("/api/staff/features"))
        item = next(f for f in features["features"] if f["id"] == key)
        json_ok(client.post("/api/staff/features", headers={"X-Staff-Feature-Confirmation": features["confirmation"]},
            json=dict(id=key, enabled=True, reason="DC-05 isolated verification", confirmed=True, revision=item["revision"])))


def matching_stock(app, now):
    count = [14_034] * 13 + [14_033] * 6
    records = [stock(app, 1, now=now, origin="KCVG", destination="VHHH", aircraft="MD11F", weight_lbs=lbs)[0]
               for lbs in count]
    # Match the reported total independently of the weights assigned to each individual fixture.
    with closing(app.db()) as con, con:
        reg, sid, awb = records[-1]
        line = con.execute("SELECT gross_weight_lbs,data FROM cargo_shipments WHERE id=?", (sid,)).fetchone()
        data = json.loads(line["data"])
        lbs = data["weight_lbs"] + 266_640 - sum(count)
        data["weight_lbs"] = data["unit_details"][0]["weight_lbs"] = lbs
        con.execute("UPDATE cargo_shipments SET gross_weight_lbs=?,data=? WHERE id=?", (lbs, json.dumps(data), sid))
    normal = stock(app, 1, now=now, origin="KCVG", destination="KCLE", aircraft="MD11F", weight_lbs=625)[0]
    return records, normal


@pytest.fixture(scope="module")
def scenario():
    import app
    import cargo_orders

    staff, pilot, second, observer, _ = setup(app)
    enable(staff, cargo_orders.SETTING)
    route = dict(app.ROUTES["PAC1022"], id="PAC1022", destination=app.airport_obj("KCLE"),
                 aircraft=["MD11F"], distance_nm=190)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(app, "ROUTES", {route["id"]: route})
        yield app, staff, pilot, second, observer


def test_reported_md11_and_human_custody(scenario):
    import cargo_discretionary as dc
    import cargo_supply

    app, staff, pilot, second, _ = scenario
    now = time.time()
    records, normal = matching_stock(app, now)
    charter = dict(origin="KCVG", destination="KCLE", aircraft="MD11F", warehouse_recovery=True,
                   flight_number="PAC8400")
    base = dict(charter=charter, aircraft="MD11F", show_discretionary=True)
    sid = records[0][1]
    disabled = json_ok(pilot.post("/api/plan/loadsheet", json=base))
    assert [item["awb"] for item in disabled["transfer_options"]] == [normal[2]]
    assert pilot.post("/api/booking", json=dict(base, cargo_transfer_ids=[sid])).status_code == 409

    enable(staff, dc.SETTING, dc.HUMAN)
    for flag in (cargo_supply.ALLOCATION_SETTING, app.cargo_network.DISPATCH_SETTING):
        enable(staff, flag)
        sheet = json_ok(pilot.post("/api/plan/loadsheet", json=base))
        discretionary = [item for item in sheet["transfer_options"] if item["routing"]["discretionary"]]
        assert len(discretionary) == 19 and sum(item["gross_weight_lbs"] for item in discretionary) == 266_640
        assert sheet["cargo_transfer_ids"] == []
    hidden = json_ok(pilot.post("/api/plan/loadsheet", json=dict(base, show_discretionary=False)))
    assert len(hidden["transfer_options"]) == 1
    assert pilot.post("/api/plan/loadsheet", json=dict(base, cargo_transfer_ids=[r[1] for r in records])).status_code == 409
    assert pilot.post("/api/booking", json=dict(base, cargo_transfer_ids=[sid], cargo_discretionary_ack=True)).status_code == 409

    request = dict(base, cargo_transfer_ids=[sid])
    review = json_ok(pilot.post("/api/plan/loadsheet", json=request))
    with closing(app.db()) as con:
        assert con.execute("SELECT COUNT(*) FROM cargo_discretionary_movements").fetchone()[0] == 0
    request.update(cargo_discretionary_review=review["discretionary_review"], cargo_discretionary_ack=True)
    assert second.post("/api/booking", json=request).status_code == 409
    booking = json_ok(pilot.post("/api/booking", json=request))
    assert booking["dispatch"]["shipments"][0]["awb"] == records[0][2]
    assert second.post("/api/plan/loadsheet", json=dict(base, cargo_transfer_ids=[sid])).status_code == 409
    feature = json_ok(staff.get("/api/staff/features"))
    item = next(f for f in feature["features"] if f["id"] == dc.SETTING)
    json_ok(staff.post("/api/staff/features", headers={"X-Staff-Feature-Confirmation": feature["confirmation"]},
        json=dict(id=dc.SETTING, enabled=False, reason="Disable during release", confirmed=True, revision=item["revision"])))
    assert json_ok(pilot.get("/api/acars/app/hello"))["booking"]["dispatch"]["shipments"][0]["awb"] == records[0][2]
    report = dict(arr="KCLE", status="Delivered", review_status="Accepted")
    with closing(app.db()) as con, con:
        key = app.cargo_network.booking_cargo_key(booking, "PAC0002")
        con.execute("DELETE FROM bookings WHERE pilot_id='PAC0002'")
        app.cargo_network.record_arrival(con, booking, booking["dispatch"]["shipments"], report, key, "dc05-human", now+100,
                                         pilot_id="PAC0002")
        entry = con.execute("SELECT * FROM cargo_discretionary_movements").fetchone()
        assert (entry["state"], entry["channel"], entry["actor"], entry["unloading"]) == ("completed","human","PAC0002","KCLE")
        row = con.execute("SELECT * FROM cargo_shipments WHERE id=?", (sid,)).fetchone()
        assert (row["awb"], row["destination"], row["current_station"], row["status"]) == (records[0][2],"VHHH","KCLE","AT_STATION")
        assert entry["deadline"] == app.cargo_network.customer_deadline(con, sid, True, json.loads(row["data"]))
    listing = json_ok(second.get("/api/cargo/shipments?view=opportunities&station=KCLE&category=recovery&station_counts=1"))
    assert listing["total"] == listing["recovery_summary"]["awbs"] == 1
    assert listing["shipments"][0]["recovery"]["classification"] == "awaiting"
    assert "actor" not in listing["shipments"][0]["recovery"]
    report = json_ok(staff.get("/api/staff/cargo-demand/recovery?station=KCLE"))
    assert report["summary"]["on_hand"] == 1


def test_staff_otto_and_abort(scenario):
    import cargo_discretionary as dc

    app, staff, _, _, observer = scenario
    now = time.time()
    reg, sid, _ = stock(app, 1, now=now, origin="KCVG", destination="VHHH", aircraft="MD11F")[0]
    enable(staff, dc.SETTING, dc.STAFF)
    confirm = policy(staff, True, 10)
    headers = {"X-Otto-Confirmation": confirm}
    endpoint = "/api/staff/otto/dispatch"
    request = dict(network="legacy", source_id="PAC1022", registration=reg,
                   cargo_ids=[sid], cargo_scope="all_available",
                   departure=datetime.fromtimestamp(now+300, timezone.utc).isoformat())
    assert staff.post(endpoint, json=dict(request, action="preview"), headers=headers).status_code == 409
    assert observer.post(endpoint, json=dict(request, action="preview", cargo_discretionary_ack=True),
                         headers=headers).status_code == 403
    operation, _, _ = submit(staff, confirm, dict(request, cargo_discretionary_ack=True))
    with closing(app.db()) as con:
        result = con.execute("SELECT actor,channel,state FROM cargo_discretionary_movements WHERE shipment_id=?", (sid,)).fetchone()
        assert tuple(result) == ("PAC0001","staff_otto","released")
    json_ok(staff.post(f"/api/staff/otto/{operation}/recovery", headers=headers, json={"reason":"DC-05 cancellation","action":"cancel"}))
    with closing(app.db()) as con:
        assert con.execute("SELECT state FROM cargo_discretionary_movements WHERE shipment_id=?", (sid,)).fetchone()[0] == "cancelled"
        assert con.execute("SELECT status FROM cargo_shipments WHERE id=?", (sid,)).fetchone()[0] == "AT_STATION"


def test_competing_human_and_otto_claim_is_atomic(scenario):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    app, staff, pilot, _, _ = scenario
    now = time.time()
    reg, sid, _ = stock(app, 1, now=now, origin="KCVG", destination="KSEA", aircraft="MD11F")[0]
    charter = dict(origin="KCVG", destination="KCLE", aircraft="MD11F", warehouse_recovery=True, flight_number="PAC8499")
    human = dict(charter=charter, aircraft="MD11F", show_discretionary=True, cargo_transfer_ids=[sid])
    reviewed = json_ok(pilot.post("/api/plan/loadsheet", json=human))
    human.update(cargo_discretionary_review=reviewed["discretionary_review"], cargo_discretionary_ack=True)

    confirmation = policy(staff, True, 10)
    headers = {"X-Otto-Confirmation": confirmation}
    request, _ = submit(staff, confirmation, dict(network="legacy", source_id="PAC1022", registration=reg,
        cargo_ids=[sid], cargo_scope="all_available", cargo_discretionary_ack=True,
        departure=datetime.fromtimestamp(now+300, timezone.utc).isoformat()), commit=False)
    start = Barrier(2)

    def release(client, endpoint, body, headers=None):
        start.wait()
        return client.post(endpoint, json=body, headers=headers)

    with ThreadPoolExecutor(max_workers=2) as pool:
        manual = pool.submit(release, pilot, "/api/booking", human)
        automated = pool.submit(release, staff, "/api/staff/otto/dispatch", request, headers)
        answers = [manual.result(), automated.result()]
    assert sorted(r.status_code for r in answers) == [200,409], [r.json for r in answers]
    with closing(app.db()) as con:
        assert con.execute("SELECT COUNT(*) FROM cargo_discretionary_movements WHERE shipment_id=?",
                           (sid,)).fetchone()[0] == 1
        assert con.execute("SELECT status FROM cargo_shipments WHERE id=?", (sid,)).fetchone()[0] == "BOOKED"
