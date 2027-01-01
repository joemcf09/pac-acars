"""Integration and concurrent settlement evidence for post-Otto aircraft readiness."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timezone
import json
import subprocess
import sys
import time
from unittest.mock import patch

from otto_fixtures import dispatch_body, otto_accounts, policy, stock, submit
from test_staff_schedules import PASSWORD, json_ok

API = "/api/staff/otto"


def utc(at):
    return datetime.fromtimestamp(at, timezone.utc).isoformat()


def test_turnaround_and_financial_reconciliation():
    import app as A
    import aircraft_turnaround as turn
    import otto
    import otto_rotations
    import va

    owner = A.app.test_client()
    json_ok(owner.post("/api/auth/setup", json={"password": PASSWORD}))
    json_ok(owner.post("/api/settings", json={"enforce_ranks": False, "enforce_pilot_location": False,
                                             "require_type_ratings": False, "cargo_orders_enabled": False}))
    accounts = otto_accounts(A, PASSWORD)

    def session(name):
        client = A.app.test_client()
        json_ok(client.post("/api/auth/login", json={"pilot_id": accounts[name], "password": PASSWORD}))
        return client

    dispatch = session("dispatcher")
    expeditor = session("expeditor")
    ceo = session("ceo")
    pilot = session("pilot")
    nonce = policy(owner, True, 25)
    headers = {"X-Otto-Confirmation": nonce}
    now = int(time.time())
    commercial = stock(A, 20, now=now, aircraft="B748F")
    md_cargo, md_empty = stock(A, 2, now=now, aircraft="MD11F", origin="KLAX", destination="PHNL")
    out = now + 1200
    with patch.object(A.time, "time", return_value=now):
        released = [submit(owner, nonce, dispatch_body("PAC7001", item, departure=utc(out)))
                    for item in commercial]
        md_id, _, _ = submit(owner, nonce, dispatch_body("PAC1053", md_cargo, departure=utc(out)))
        plan = json_ok(owner.post(API + "/plan", headers=headers, json=dict(action="route", network="positioning",
            registration=md_empty[0], destination="PHNL", departure=utc(out), planning_method="estimated")))
        empty_id, _, _ = submit(owner, nonce, dict(network="positioning", route_token=plan["token"], confirm_empty=True,
                                                    planning_method="estimated"))
    first, replay, _ = released[0]
    assert otto.advance(A.db, A.app.logger, lambda: out, limit=100) == (22, 0)
    with closing(A.db()) as con:
        arrivals = {row["id"]: row["in_at"] for row in con.execute("SELECT id,in_at FROM otto_flights")}
        assert otto.commitment_count(con) == 22
    early = out + 300
    with patch.object(A.time, "time", return_value=early):
        json_ok(owner.post(f"{API}/{first}/expedite", headers=headers,
                           json={"confirmed": True, "reason": "Synthetic expedited arrival"}), 202)
        assert otto.advance(A.db, A.app.logger, lambda: early) == (2, 0)
        ready_at = early + 60 * 60
        detail = json_ok(owner.get(f"{API}/{first}"))
        assert detail["status"] == "Completed" and detail["timing"]["arrived_at"] == early
        assert detail["timing"]["block_min"] == released[0][2]["block_min"]
        assert detail["turnaround"]["ready_at"] == ready_at < arrivals[first]
        assert json_ok(owner.get(API + "?tab=active"))["count"] == 21
        assert first in {row["id"] for row in json_ok(owner.get(API + "?tab=history"))["flights"]}
        snapshot = json_ok(pilot.get("/api/va/fleet-locations?type=B748F"))
        row = next(item for item in snapshot["aircraft"] if item["reg"] == commercial[0][0])
        assert (row["availability"], row["location"], row["ready_at"], row["time_zone"]) == (
            "turnaround", "PANC", ready_at, "America/Anchorage")
        assert "turnaround_flight" not in row
        assert commercial[0][0] not in json.dumps(json_ok(pilot.get("/api/live")))
        empty = dict(source_id="PAC7014", network="legacy", registration=commercial[0][0],
                     action="preview", loading_mode="positioning", confirm_empty=True)
        response = owner.post(API + "/dispatch", headers=headers, json=empty)
        assert response.status_code == 409 and "ground turnaround" in response.json["error"]
        human = pilot.post("/api/booking", json=dict(mission_id="PAC7014", aircraft="B748F", airframe=commercial[0][0]))
        assert human.status_code in (400, 409) and "ground turnaround" in human.json["error"]
        with closing(A.db()) as con, con:
            assert not va.claim_airframe(con, commercial[0][0], "B748F", "PANC", now=early)
            try:
                A.shop.reposition_terms(con, commercial[0][0], accounts["pilot"], early, "KLAX")
            except ValueError as exc:
                assert "ground turnaround" in str(exc)
            else:
                raise AssertionError("Automated ferry accepted an aircraft in turnaround")
        future = dict(empty, departure=utc(ready_at))
        confirmation, reviewed = submit(owner, nonce, future, commit=False)
        assert reviewed["planned_out"] == ready_at
        with ThreadPoolExecutor(2) as pool:
            clients = (owner, dispatch)
            tokens = [json_ok(client.get(API))["confirmation"] for client in clients]
            attempts = list(pool.map(lambda pair: pair[0].post(API + "/dispatch",
                headers={"X-Otto-Confirmation": pair[1]}, json=confirmation), zip(clients, tokens)))
        assert sorted(response.status_code for response in attempts) == [200, 409]
        future_id = next(response.json["id"] for response in attempts if response.status_code == 200)
        json_ok(owner.post(f"{API}/{future_id}/recovery", headers=headers, json={"action": "cancel", "reason": "Test complete"}))
        assert json_ok(owner.post(API + "/dispatch", headers=headers, json=replay))["id"] == first
        assert otto.advance(A.db, A.app.logger, lambda: early) == (0, 0)
        for client in (dispatch, expeditor, pilot):
            token = client.get(API).json.get("confirmation") or nonce
            assert client.post(f"{API}/{first}/turnaround", headers={"X-Otto-Confirmation": token},
                               json={"confirmed": True, "reason": "Synthetic override"}).status_code == 403
        config = json_ok(owner.get("/api/staff/otto-policy"))["turnaround"]
        changed = {**config, "profiles": {**config["profiles"], "B748F": {"commercial": 0, "positioning": 0}}}
        bad = {**changed, "technical": -1}
        opts = dict(section="turnaround", confirmed=True, revision=config["revision"])
        assert owner.post("/api/staff/otto-policy", headers=headers, json=dict(opts, policy=bad)).status_code == 409
        updated = json_ok(owner.post("/api/staff/otto-policy", headers=headers, json=dict(opts, policy=changed)))
        assert json_ok(owner.get(f"{API}/{first}"))["turnaround"]["ready_at"] == ready_at
        json_ok(owner.post("/api/staff/otto-policy", headers=headers,
                           json=dict(opts, revision=updated["turnaround"]["revision"], restore=True)))

    restart = subprocess.run([sys.executable, "-c", """import app, sys
from aircraft_turnaround import open_turnaround
with app.db() as con:
    f = con.execute('SELECT asset_id FROM otto_flights WHERE id=?', (sys.argv[1],)).fetchone()
    assert open_turnaround(con, f[0], float(sys.argv[2]))['ready_at'] == float(sys.argv[3])
""", first, str(early), str(ready_at)], check=True, capture_output=True, text=True)
    assert restart.returncode == 0

    at = max(arrivals.values())
    metrics = {}
    started = time.perf_counter()
    assert otto.advance(A.db, A.app.logger, lambda: at, limit=100, metrics=metrics) == (42, 0)
    elapsed = time.perf_counter() - started
    assert elapsed < 20
    with patch.object(A.time, "time", return_value=at):
        assert all(item["status"] == "ARRIVED" for item in json_ok(pilot.get("/api/va/board"))["arrivals"])
    with closing(A.db()) as con:
        results = {r["flight_id"]: dict(r) for r in con.execute("SELECT * FROM aircraft_turnarounds")}
        assert results[first]["ready_at"] == ready_at
        assert results[md_id]["minutes"] == 45 and results[empty_id]["minutes"] == 25
        assert all(results[flight]["minutes"] == 60 for flight, _, _ in released)
        assert len(turn.active_times(con, at)) == 19
        assert otto.commitment_count(con) == 0
        assert con.execute("SELECT COUNT(*) FROM flight_operations WHERE source='otto'").fetchone()[0] == 22
        assert con.execute("SELECT COUNT(*) FROM otto_audit WHERE event='completed'").fetchone()[0] == 22
        assert con.execute("SELECT COUNT(*) FROM wallet").fetchone()[0] == 0
        assert con.execute("SELECT COUNT(*) FROM pireps").fetchone()[0] == 0
        asset = results[released[1][0]]["asset_id"]
        before = con.total_changes
        assert turn.open_turnaround(con, asset, at)
        assert turn.open_turnaround(con, asset, results[released[1][0]]["ready_at"]) is None
        assert con.total_changes == before
        print(f"Turnaround benchmark: 22 released, 21 arrivals settled in {elapsed:.3f}s, 19 overlapping, {metrics}")

    target = released[1][0]
    registration = commercial[1][0]
    with closing(A.db()) as con, con:
        con.execute("UPDATE airframes SET status='Maintenance' WHERE reg=?", (registration,))
    with patch.object(A.time, "time", return_value=at):
        ceo_headers = {"X-Otto-Confirmation": json_ok(ceo.get(API))["confirmation"]}
        assert ceo.post(f"{API}/{target}/turnaround", headers=ceo_headers, json={"confirmed": True}).status_code == 409
        json_ok(ceo.post(f"{API}/{target}/turnaround", headers=ceo_headers,
                         json={"confirmed": True, "reason": "Handling release confirmed"}))
        assert not json_ok(ceo.get(f"{API}/{target}"))["can_complete_turnaround"]
        assert not any(event["event"] == "turnaround_completed_now"
                       for event in json_ok(dispatch.get(f"{API}/{target}"))["events"])
    with closing(A.db()) as con:
        event = con.execute("SELECT actor,detail FROM otto_audit WHERE flight_id=? AND event='turnaround_completed_now'",
                            (target,)).fetchone()
        assert event["actor"] == accounts["ceo"]
        assert json.loads(event["detail"]) == dict(registration=registration, station="PANC", reason="Handling release confirmed",
                                                  original_ready_at=results[target]["ready_at"], revised_ready_at=at)
        assert con.execute("SELECT status FROM airframes WHERE reg=?", (registration,)).fetchone()[0] == "Maintenance"
        assert not va.claim_airframe(con, registration, "B748F", "PANC", now=at + 3600)
    assert otto_rotations.next_departure(dict(turn=20, dep=3600), 0, 2700) == 3600
    assert otto_rotations.next_departure(dict(turn=20, dep=1200), 0, 2700) == 2700
    assert otto_rotations.next_departure(dict(turn=20, dep=3600), 1500, 4200) == 4200

    # Completing maintenance during a separate turnaround leaves the time restriction in force.
    active = released[2][0]
    other_reg = commercial[2][0]
    with closing(A.db()) as con, con:
        con.execute("UPDATE airframes SET status='Maintenance' WHERE reg=?", (other_reg,))
        con.execute("UPDATE airframes SET status='Available' WHERE reg=?", (other_reg,))
        assert not va.claim_airframe(con, other_reg, "B748F", "PANC", now=at)
        assert turn.open_turnaround(con, results[active]["asset_id"], at)

    # Verify both revenue-bearing unscheduled positioning and the disabled policy on real arrivals.
    cargo_tail, disabled_tail = stock(A, 2, now=at, aircraft="MD11F", origin="KLAX", destination="PHNL")

    def positioning(frame, cargo):
        body = dict(network="positioning", registration=frame[0], destination="PHNL",
                    planning_method="estimated", loading_mode="commercial" if cargo else "positioning",
                    cargo_ids=[frame[1]] if cargo else [])
        plan = json_ok(owner.post(API + "/plan", headers=headers, json=dict(body, action="route")))
        return submit(owner, nonce, dict(body, route_token=plan["token"], confirm_empty=not cargo))

    with patch.object(A.time, "time", return_value=at):
        cargo_flight, _, quote = positioning(cargo_tail, True)
        assert quote["revenue"] > 0 and quote["payload_lbs"] > 0
    assert otto.advance(A.db, A.app.logger, lambda: quote["planned_in"], limit=10) == (3, 0)
    with closing(A.db()) as con:
        recorded = con.execute("SELECT profile,minutes FROM aircraft_turnarounds WHERE flight_id=?", (cargo_flight,))
        assert tuple(recorded.fetchone()) == ("commercial", 45)

    with patch.object(A.time, "time", return_value=quote["planned_in"]):
        settings = json_ok(owner.get("/api/staff/otto-policy"))["turnaround"]
        json_ok(owner.post("/api/staff/otto-policy", headers=headers, json={
            "section": "turnaround", "confirmed": True, "revision": settings["revision"],
            "policy": {**settings, "enabled": False},
        }))
        no_turn_flight, _, no_turn_quote = positioning(disabled_tail, False)
        assert json_ok(owner.get(f"{API}/{cargo_flight}"))["turnaround"]["minutes"] == 45
    assert otto.advance(A.db, A.app.logger, lambda: no_turn_quote["planned_in"], limit=10) == (3, 0)
    with patch.object(A.time, "time", return_value=no_turn_quote["planned_in"]):
        assert json_ok(owner.get(f"{API}/{no_turn_flight}"))["turnaround"] is None
