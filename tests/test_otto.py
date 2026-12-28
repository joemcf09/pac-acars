"""Test ordinary API entry points, human resource protection and elapsed-UTC catch-up."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
import subprocess
import sys
import time
from unittest.mock import patch

from otto_fixtures import dispatch_body, policy, stock, submit
from test_staff_schedules import PASSWORD, URL, json_ok
from test_soc_operations import switch


def test_otto_commercial_lifecycle():
    import app as A
    import aircraft_fuel
    import economics
    import otto
    import schedule_operations
    import va

    now = int(time.time())
    client = A.app.test_client()
    json_ok(client.post("/api/auth/setup", json={"password": PASSWORD}))
    json_ok(client.post("/api/settings", json={"enforce_ranks": False, "enforce_airframes": True,
                                             "enforce_pilot_location": False, "require_type_ratings": False,
                                             "cargo_orders_enabled": False}))
    public_metrics = ("flights", "hours", "cargo", "distance")
    def public_totals():
        totals = json_ok(client.get("/api/va/home"))["totals"]
        return tuple(totals[key] for key in public_metrics)
    baseline = public_totals()
    assert json_ok(client.get("/api/staff/otto"))["config"] == dict(enabled=0, maximum=10, revision=0)
    assert A.app.test_client().get("/api/staff/otto").status_code in (401, 403)
    fleet = stock(A, 24, now=now)
    mixed = stock(A, 1, now=now, destination="KCVG")[0]
    first = dispatch_body("PAC7001", fleet[0])
    header = {"X-Otto-Confirmation": json_ok(client.get("/api/staff/otto"))["confirmation"]}
    assert client.post("/api/staff/otto/dispatch", headers=header, json=dict(first, action="preview")).status_code == 409
    nonce = policy(client, True, 20)
    header = {"X-Otto-Confirmation": nonce}
    endpoint = "/api/staff/otto/dispatch"
    assert client.post(endpoint, json=dict(first, action="preview")).status_code == 403

    # A real human request can take the resources after a nonbinding preview.
    human_release, _ = submit(client, nonce, first, commit=False)
    human = json_ok(client.post("/api/booking", json={"mission_id":"PAC7001", "aircraft":"B77F",
                                                      "airframe":fleet[0][0], "cargo_transfer_ids":[fleet[0][1]]}))
    assert client.post(endpoint, json=human_release, headers=header).status_code == 409
    assert not json_ok(client.get("/api/staff/otto/schedules?flight=PAC7001"))["schedules"]
    json_ok(client.delete("/api/booking", json={"requested_at":human["requested_at"]}))

    # Two reviewed requests cannot take the same cargo. A pre-departure cancellation
    # restores inventory and the airframe without a flight or settlement.
    departure = datetime.fromtimestamp(now + 1800, timezone.utc).isoformat()
    contender = dict(dispatch_body("PAC7001", fleet[21], departure=departure), cargo_ids=[fleet[20][1]])
    contested, _ = submit(client, nonce, contender, commit=False)
    cancelled, _, _ = submit(client, nonce, dispatch_body("PAC7001", fleet[20], departure=departure))
    assert client.post(endpoint, json=contested, headers=header).status_code == 409
    json_ok(client.post(f"/api/staff/otto/{cancelled}/recovery", headers=header,
                        json={"action":"cancel", "reason":"Synthetic due-time protection"}))
    with closing(A.db()) as con:
        assert con.execute("SELECT status FROM otto_flights WHERE id=?", (cancelled,)).fetchone()[0] == "Cancelled"
        assert tuple(con.execute("SELECT status,reserved_booking_key FROM cargo_shipments WHERE id=?",
                                 (fleet[20][1],)).fetchone()) == ("AT_STATION", None)

    # Release 20 instances of the same reusable route with independent assets and AWBs.
    committed = [submit(client, nonce, dispatch_body("PAC7001", frame, departure=departure))
                 for frame in [mixed, *fleet[1:20]]]
    flight_id, replay, reviewed = committed[0]
    assert json_ok(client.post(endpoint, json=replay, headers=header))["id"] == flight_id
    filtered = json_ok(client.get(f"/api/staff/otto?status=Committed&dep=VHHH&aircraft={mixed[0]}"))
    assert [row["id"] for row in filtered["flights"]] == [flight_id]
    over_cap, _ = submit(client, nonce, dispatch_body("PAC7001", fleet[20], departure=departure), commit=False)
    assert "limit" in json_ok(client.post(endpoint, json=over_cap, headers=header),409)["error"]
    with closing(A.db()) as con, con:
        assert con.execute("SELECT COUNT(DISTINCT asset_id) FROM otto_flights WHERE status='Committed'").fetchone()[0] == 20
        assert con.execute("SELECT COUNT(*) FROM cargo_shipments WHERE reserved_booking_key LIKE 'OTTO:%'").fetchone()[0] == 20
        assert not set(va.heal_booked(con, now + 3*3600)) & {frame[0] for frame in fleet}
        assert con.execute("SELECT COUNT(*) FROM bookings").fetchone()[0] == 0
    policy(client, False, 20)
    restarted = subprocess.run(
        [sys.executable, "-c", """import sys
import app
import otto
result = otto.advance(app.db, app.app.logger, lambda: int(sys.argv[1]), limit=40)
assert result == (20, 0), result
""", str(now + 1800)],
        cwd=A.BASE, check=False, capture_output=True, text=True, timeout=60,
    )
    assert restarted.returncode == 0, restarted.stdout + restarted.stderr

    # Resume from persisted Enroute records after the fresh application process exits.
    # Inject failure after cargo writes; other due flights continue independently.
    after = now + 3 * 86400
    original = va.apply_airframe_movement
    fail_asset = mixed[0]

    def fail_one(con, row, *args, **kwargs):
        if row["reg"] == fail_asset:
            raise RuntimeError("synthetic retry")
        return original(con, row, *args, **kwargs)

    with closing(A.db()) as competing_writer:
        competing_writer.execute("BEGIN IMMEDIATE")
        metrics = {}
        assert otto.advance(A.db, A.app.logger, lambda: after, metrics=metrics) == (0, 0)
        assert metrics["interruption"] == "busy" and metrics["oldest_due_seconds"] > 0
    with closing(A.db()) as con:
        assert con.execute("SELECT COUNT(*) FROM otto_flights WHERE status='Enroute' AND attempts=0").fetchone()[0] == 20

    with patch.object(va, "apply_airframe_movement", fail_one):
        first = otto.advance(A.db, A.app.logger, lambda: after)
        second = otto.advance(A.db, A.app.logger, lambda: after)
        assert tuple(a+b for a,b in zip(first, second)) == (39, 1)
    with closing(A.db()) as con:
        pending = con.execute("SELECT * FROM otto_flights WHERE id=?", (flight_id,)).fetchone()
        assert pending["status"] == "Settling" and pending["attempts"] == 1 and pending["issue"]
        reserved = con.execute("SELECT status,current_station,reserved_booking_key FROM cargo_shipments WHERE id=?",
                               (mixed[1],)).fetchone()
        assert tuple(reserved) == ("BOOKED", "VHHH", "OTTO:" + flight_id)
        stocked = A.warehouses.station_inventory(con, None, now=after, stations=("PANC",))["PANC"]
        assert stocked["settling_lbs"] == 4000
        assert stocked["physical_lbs"] >= stocked["settling_lbs"]
        assert mixed[1] not in {r["id"] for r in A.cargo_network.waiting_transfers(con, "PANC", after)}
        assert con.execute("SELECT COUNT(*) FROM flight_operations WHERE source='otto'").fetchone()[0] == 19
    with ThreadPoolExecutor(2) as pool:
        retries = list(pool.map(lambda _: otto.advance(A.db, A.app.logger, lambda: after + 120), range(2)))
    assert sorted(retries) == [(0, 0), (1, 0)]
    assert otto.advance(A.db, A.app.logger, lambda: after + 120) == (0, 0)

    with closing(A.db()) as con:
        row = con.execute("SELECT * FROM otto_flights WHERE id=?", (flight_id,)).fetchone()
        detail = json.loads(row["detail"])
        comparator = economics.flight_economics(detail["report"], detail["booking"], A.FLEET,
                                                 A.economic_rules(A.settings()), row["distance_nm"])
        assert row["revenue"] == comparator["revenue"] == reviewed["revenue"] > 0
        assert row["cost"] == comparator["total_cost"]
        assert row["departed_at"] == now + 1800 and row["arrived_at"] == row["in_at"]
        assert tuple(con.execute("SELECT awb,status,current_station FROM cargo_shipments WHERE id=?",
                                 (mixed[1],)).fetchone()) == (mixed[2], "AT_STATION", "PANC")
        assert tuple(con.execute("SELECT location,cycles,fuel_observation_otto_id FROM airframes WHERE reg=?",
                                 (mixed[0],)).fetchone()) == ("PANC", 1, flight_id)
        tail = con.execute("SELECT * FROM airframes WHERE reg=?", (mixed[0],)).fetchone()
        fuel, reason = aircraft_fuel.retained_inventory(con, tail, "PANC", detail["capacity"], row["in_at"] + 1)
        assert fuel == detail["fuel"]["block"] - row["fuel_used_lbs"] and reason is None
        assert con.execute("SELECT COUNT(*) FROM otto_audit WHERE event='completed'").fetchone()[0] == 20
        assert con.execute("""SELECT COUNT(*) FROM otto_flights f
            JOIN airframes a ON a.asset_id=f.asset_id AND a.location=f.arr
            JOIN mx_movements m ON m.source='system' AND m.flight_id=f.id AND m.asset_id=a.asset_id
            WHERE f.status='Completed' AND json_valid(f.settlement) AND f.next_at IS NULL""").fetchone()[0] == 20
        assert con.execute("""SELECT COUNT(DISTINCT s.id) FROM cargo_shipments s JOIN cargo_movements m ON m.shipment_id=s.id
            WHERE m.event_type='FLIGHT_ARRIVAL' AND m.event_key LIKE 'OTTO:%' AND s.reserved_booking_key IS NULL""").fetchone()[0] == 20
        assert con.execute("SELECT COUNT(*) FROM pireps").fetchone()[0] == 0
        assert con.execute("SELECT COUNT(*) FROM wallet WHERE kind IN ('base_pay','profit_share')").fetchone()[0] == 0
    assert public_totals() == baseline

    # Independently publish and release the onward leg. Switching mode while it is held
    # leaves the signed instance and cargo intact. A duplicate SOC claim is rejected.
    nonce = policy(client, True, 20)
    future = datetime.fromtimestamp(after + 7200, timezone.utc).date()
    day = datetime.combine(future, datetime.min.time(), timezone.utc).timestamp()
    route = A.ROUTES["PAC7008"]
    onward_tail = stock(A, 1, now=now, origin="PANC", destination="KCVG", aircraft="B763F")[0][0]
    onward = (onward_tail, mixed[1], mixed[2])
    json_ok(client.post("/api/settings", json={"volumetric_loading": True}))
    _, legacy_comparator = submit(client, nonce, dispatch_body("PAC7008", onward), commit=False)
    block = A.plan_estimate(route, "B763F")["fuel"]["est_block_min"]
    payload = dict(name="Otto Onward Fixture", namespace="SOC", basis="utc", start=future.isoformat(),
                   end=None, validity="indefinite", numbers={str(i): 1720 for i in range(7)},
                   legs=[dict(origin="PANC", destination="KCVG", departure="12:00", block=block,
                              types=["B763F"], route="PAC7008")])
    headers = {"X-Schedule-CSRF": json_ok(client.get(URL+"/workspace"))["csrf"]}
    draft = json_ok(client.post(URL+"/drafts", json=dict(terms=payload), headers=headers),201)
    change = dict(selection=[draft], effective=future.isoformat())
    preview = json_ok(client.post(URL+"/publication-preview", json=change, headers=headers))
    json_ok(client.post(URL+"/publish", json=dict(change, token=preview["token"]), headers=headers))
    out_at = day + 12 * 3600
    assert A.schedules.maintain_timetable(A.db, lambda: out_at - 60)
    campaign = json_ok(client.post("/api/staff/cargo-campaigns", json={
        "title":"Human scheduled onward lift", "start_date":future.isoformat(), "end_date":(future + timedelta(days=1)).isoformat(),
        "target_lbs":1, "destinations":["KCVG"], "rules":{"origins":["PANC"], "aircraft":["B763F"],
            "operations":["Scheduled"], "min_cargo_lbs":1, "min_distance_nm":100}
    }),201)["id"]
    campaign_url = f"/api/staff/cargo-campaigns/{campaign}"
    json_ok(client.post(campaign_url,json={"action":"publish"}))
    with patch.object(otto.time, "time", return_value=out_at - 60):
        switch(client, "soc", source=("PAC7008",))
        with closing(A.db()) as con:
            sector = con.execute("SELECT id FROM soc_sector WHERE service=? AND dep=?", (draft["id"], out_at)).fetchone()[0]
        advertised = json_ok(client.get(f"/api/staff/otto/schedules?flight=SOC1720&dep=PANC&arr=KCVG&type=B763F&date={future}"))
        assert advertised["network"] == "soc" and advertised["total"] == 1
        assert advertised["schedules"][0]["id"] == sector and advertised["schedules"][0]["out"] == out_at
        body = dispatch_body(sector, onward, network="soc")
        second, _, soc_reviewed = submit(client, nonce, body)
        assert client.post(endpoint, json=dict(body, action="preview"), headers=header).status_code == 409
        switch(client, "legacy")
    assert otto.advance(A.db, A.app.logger, lambda: out_at + 86400) == (3, 0)
    assert otto.advance(A.db, A.app.logger, lambda: out_at + 86400) == (0, 0)
    campaign_client = A.app.test_client()
    with campaign_client.session_transaction() as session:
        session["pid"] = "PAC0001"
    stats = json_ok(campaign_client.get(campaign_url+"/analytics"))
    assert stats["summary"]["flights"] == stats["summary"]["cargo_lbs"] == stats["summary"]["eligible_count"] == 0
    assert not stats["contributors"] and not stats["aircraft"]
    with closing(A.db()) as con:
        row = con.execute("SELECT * FROM otto_flights WHERE id=?", (second,)).fetchone()
        assert row["source_id"] == sector and row["network"] == "soc" and row["revenue"] == soc_reviewed["revenue"]
        assert tuple(con.execute("SELECT awb,status,current_station FROM cargo_shipments WHERE id=?",
                                 (mixed[1],)).fetchone()) == (mixed[2], "DELIVERED", "KCVG")
        assert con.execute("SELECT cycles FROM airframes WHERE reg=?", (onward_tail,)).fetchone()[0] == 1
        assert row["revenue"] == legacy_comparator["revenue"] == 0
        assert row["cost"] == legacy_comparator["cost"]
        assert company_profit(con) == con.execute("SELECT SUM(revenue-cost) FROM otto_flights").fetchone()[0]
        assert schedule_operations.find(con, sector, out_at-10, schedule_operations.policy({})) is None

    # A fresh native AWB on the next published sector recognizes revenue.
    # The previous sector still verifies the prepaid onward settlement.
    fresh = stock(A, 1, now=now, origin="PANC", destination="KCVG", aircraft="B763F")[0]
    next_out = out_at + 86400
    assert A.schedules.maintain_timetable(A.db, lambda: next_out - 60)
    with patch.object(otto.time, "time", return_value=next_out - 60):
        releasing_staff = A.app.test_client()
        json_ok(releasing_staff.post("/api/auth/login", json={"pilot_id":"PAC0001", "password":PASSWORD}))
        switch(releasing_staff, "soc", source=("PAC7008",))
        nonce = policy(releasing_staff, True, 20)
        with closing(A.db()) as con:
            next_sector = con.execute("SELECT id FROM soc_sector WHERE service=? AND dep=?",
                                      (draft["id"],next_out)).fetchone()[0]
        fresh_flight, _, commercial = submit(releasing_staff,nonce,dispatch_body(next_sector,fresh,network="soc"))
    assert commercial["revenue"] > 0
    assert otto.advance(A.db, A.app.logger, lambda: next_out + 86400) == (3, 0)
    assert otto.advance(A.db, A.app.logger, lambda: next_out + 86400) == (0, 0)
    with closing(A.db()) as con:
        assert tuple(con.execute("SELECT status,revenue,actor FROM otto_flights WHERE id=?",
                                 (fresh_flight,)).fetchone()) == ("Completed",commercial["revenue"],"PAC0001")
        assert con.execute("SELECT status FROM cargo_shipments WHERE id=?", (fresh[1],)).fetchone()[0] == "DELIVERED"
    assert json_ok(campaign_client.get(campaign_url+"/analytics"))["summary"]["flights"] == 0


def company_profit(con):
    import company
    return company.operating_profit(con)
