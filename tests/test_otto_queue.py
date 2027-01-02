"""Queue admission, crash fencing and custody use the real Staff and release entry points."""

from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import subprocess
import sys
import threading
import time
from unittest.mock import patch

from otto_fixtures import dispatch_body, policy, stock, submit
from test_soc_operations import setup
from test_soc_rotations import definitions, services
from test_staff_schedules import PASSWORD, json_ok


QUEUE = "/api/staff/otto/queue"
DISPATCH = "/api/staff/otto/dispatch"
ROTATIONS = "/api/staff/otto/rotations"
ROOT = Path(__file__).resolve().parents[1]


def find(app, identity):
    with closing(app.db()) as con:
        return dict(con.execute("SELECT * FROM otto_dispatch_queue WHERE id=?", (identity,)).fetchone())


def run_one(app, at):
    import otto_worker

    with closing(app.db()) as con:
        row = otto_worker.claim(con, at)
        assert row, "No dispatch was ready for the worker"
        otto_worker.process(con, row, app, lambda: at, threading.Semaphore(1), threading.Semaphore(1), threading.Event())


def crash(at, phase):
    child = """
import os
import sys
import time
from contextlib import closing
import threading
from unittest.mock import patch
import app, otto_worker as w
at, phase = float(sys.argv[1]), sys.argv[2]
stop = threading.Event()
semaphore = threading.Semaphore(1)
def kill(*args, **kwargs):
    os._exit(77)
if phase == "planning":
    w.prepare = kill
elif phase == "before":
    w.authoritative = kill
elif phase == "writer":
    real = w.authoritative
    def kill_after_writes(*args, **kwargs):
        real(*args, **kwargs)
        kill()
    w.authoritative = kill_after_writes
with patch.object(time, "time", return_value=at), closing(app.db()) as con:
    row = w.claim(con, at)
    assert row
    w.process(con, row, app, lambda: at, semaphore, semaphore, stop)
kill()
"""
    result = subprocess.run([sys.executable, "-c", child, str(at), phase], cwd=ROOT,
                            capture_output=True, text=True, timeout=35)
    assert result.returncode == 77, (phase, result.stdout, result.stderr)


def test_queue(monkeypatch):
    import app as A
    import otto_worker
    from test_otto import company_profit

    monkeypatch.setenv("PAC_OTTO_EXECUTION", "queued")
    day = datetime.now(timezone.utc).date()
    initial = datetime.combine(day, datetime.min.time(), timezone.utc).timestamp() + 60
    with patch.object(time, "time", return_value=initial) as clock:
        staff, pilot, _, observer, _ = setup(A)
        nonce = policy(staff, True, 2)
        headers = {"X-Otto-Confirmation": nonce}
        frames = stock(A, 5, now=initial)
        reviewed = [submit(staff, nonce, dispatch_body("PAC7001", frame), commit=False)[0] for frame in frames]
        assert observer.get(QUEUE).status_code == 403
        assert staff.post(DISPATCH, json=reviewed[0]).status_code == 403
        add = lambda body: json_ok(staff.post(DISPATCH, headers=headers, json=body), 202)["queue_id"]
        first = add(reviewed[0])
        assert add(reviewed[0]) == first
        assert add(dict(reviewed[0], request_key="second-browser-click")) == first
        second = add(reviewed[1])
        assert "limit" in json_ok(staff.post(DISPATCH, headers=headers, json=reviewed[2]), 409)["error"]
        snapshot = json_ok(staff.get(QUEUE))
        assert snapshot["counts"] == {"queued": 2} and not snapshot["available"] and snapshot["active"] == 0
        policy(staff, False, 2)
        with closing(A.db()) as con:
            assert otto_worker.claim(con, initial) is None
            assert not con.execute("SELECT 1 FROM otto_flights").fetchone()
        policy(staff, True, 2)
        cancelled = dict(action="cancel", id=second, reason="Duplicate operator intent")
        assert staff.post(QUEUE, json=cancelled).status_code == 403
        json_ok(staff.post(QUEUE, headers=headers, json=cancelled))
        assert find(A, second)["state"] == "cancelled"

        # Each fault is a real process exit. Partial flight/AWB changes must roll
        # back, while a release committed before exit must not be repeated.
        for phase, state in (("planning", "planning"), ("before", "committing"), ("writer", "committing"),
                             ("after", "released")):
            crash(initial, phase)
            assert find(A, first)["state"] == state
            with closing(A.db()) as con:
                owner = con.execute("SELECT reserved_booking_key FROM cargo_shipments WHERE id=?",
                                    (frames[0][1],)).fetchone()[0]
                assert bool(owner) == (phase == "after")
                otto_worker.recover(con, initial)
            assert A.app.test_client().get("/up").status_code == 200
        assert add(reviewed[0]) == first
        released = find(A, first)["result"]
        assert staff.post(QUEUE, headers=headers, json=dict(cancelled, id=first)).status_code == 409

        # A competing Human flight can take an accepted but uncommitted release.
        booking = json_ok(pilot.post("/api/booking", json=dict(mission_id="PAC7001", aircraft="B77F",
                              airframe=frames[2][0], cargo_transfer_ids=[frames[2][1]])))
        json_ok(pilot.delete("/api/booking", json={"requested_at": booking["requested_at"]}))
        third = add(reviewed[2])
        booking = json_ok(pilot.post("/api/booking", json=dict(mission_id="PAC7001", aircraft="B77F",
                              airframe=frames[2][0], cargo_transfer_ids=[frames[2][1]])))
        run_one(A, initial)
        assert find(A, third)["state"] == "failed"
        with closing(A.db()) as con:
            assert con.execute("SELECT COUNT(*) FROM otto_flights").fetchone()[0] == 1
            assert con.execute("SELECT reserved_booking_key FROM cargo_shipments WHERE id=?",
                               (frames[2][1],)).fetchone()[0] != "OTTO:" + released
        json_ok(pilot.delete("/api/booking", json={"requested_at": booking["requested_at"]}))

        # Unrelated writes are allowed. A change to a read AWB after planning
        # invalidates the plan and the worker must retry before writing a flight.
        fourth = add(reviewed[3])
        ready = otto_worker.move
        def change_manifest(con, row, state, now, **kwargs):
            moved = ready(con, row, state, now, **kwargs)
            if state == "ready":
                with closing(A.db()) as writer, writer:
                    writer.execute("UPDATE cargo_shipments SET updated_at=? WHERE id=?",
                                   (initial + 1, frames[3][1]))
            return moved

        with patch.object(otto_worker, "move", change_manifest):
            run_one(A, initial)
        assert find(A, fourth)["state"] == "retry"
        clock.return_value = initial + 3
        run_one(A, clock.return_value)
        assert find(A, fourth)["state"] == "failed"

        with closing(A.db()) as con, con:
            assert con.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
            con.execute("CREATE TABLE queue_test_unrelated(event TEXT)")

        def unrelated_write(con, row, state, now, **kwargs):
            moved = ready(con, row, state, now, **kwargs)
            if moved and state == "ready":
                with closing(A.db()) as writer, writer:
                    writer.execute("INSERT INTO queue_test_unrelated VALUES ('checkpoint')")
            return moved

        # An unrelated commit forces a readback. A relevant change made
        # during that snapshot must still be seen under the writer lock.
        fifth = add(reviewed[4])
        current = otto_worker.ObservedReads.current
        checks = []

        def change_after_readback(reads, deadline):
            valid = current(reads, deadline)
            checks.append(valid)
            if len(checks) == 1:
                with closing(A.db()) as writer, writer:
                    writer.execute("UPDATE cargo_shipments SET updated_at=? WHERE id=?",
                                   (initial + 2, frames[4][1]))
            return valid

        with (
            patch.object(otto_worker, "move", unrelated_write),
            patch.object(otto_worker.ObservedReads, "current", change_after_readback),
        ):
            run_one(A, clock.return_value)
        assert checks == [True, False]
        assert find(A, fifth)["state"] == "retry"
        json_ok(staff.post(QUEUE, headers=headers, json=dict(cancelled, id=fifth)))
        with closing(A.db()) as con:
            assert con.execute("SELECT reserved_booking_key FROM cargo_shipments WHERE id=?",
                               (frames[4][1],)).fetchone()[0] is None

        # The active progression path stays available while dispatch admission
        # is disabled. Actual OUT must reflect when a queued flight left.
        policy(staff, False, 2)
        clock.return_value += 120
        assert A.otto.advance(A.db, A.app.logger, clock=clock) == (1, 0)
        with closing(A.db()) as con:
            departed, arrival = con.execute("SELECT departed_at,in_at FROM otto_flights WHERE id=?",
                                            (released,)).fetchone()
            assert departed == clock.return_value
        clock.return_value = arrival + 1
        assert A.otto.advance(A.db, A.app.logger, clock=clock) == (2, 0)
        with closing(A.db()) as con:
            assert con.execute("SELECT count(*) FROM flight_operations WHERE source='otto'").fetchone()[0] == 1
            assert company_profit(con) == con.execute("SELECT sum(revenue-cost) FROM otto_flights").fetchone()[0]

        clock.return_value = initial
        staff = A.app.test_client()
        json_ok(staff.post("/api/auth/login", json=dict(pilot_id="PAC0001", password=PASSWORD)))
        headers = {"X-Otto-Confirmation": policy(staff, True, 2)}
        features = json_ok(staff.get("/api/staff/features"))
        enabled = next(item for item in features["features"] if item["id"] == "unified_persistent_cargo")
        json_ok(staff.post("/api/staff/features", headers={"X-Staff-Feature-Confirmation": features["confirmation"]},
                           json=dict(id=enabled["id"], revision=enabled["revision"], enabled=True, confirmed=True,
                                     reason="Isolated queue rotation lifecycle")))
        refs, schedule_headers = services(A, staff, day, "basic")
        (rotation, _), _ = definitions(staff, refs, schedule_headers, day)
        occurrence = f"{rotation['id']}:{day}"
        (tail, sid, awb), = stock(A, 1, now=initial, destination="KCVG")
        with closing(A.db()) as con, con:
            con.execute("""UPDATE cargo_shipments SET data=json_set(data,'$.unified_persistent_cargo',json('true'),
                '$.organic_export_path',json('["PANC","KCVG"]')) WHERE id=?""", (sid,))
        body = dict(rotation=occurrence, registration=tail, planning_method="auto", confirmed=True, request_key="soc-rotate")
        quote = json_ok(staff.post(ROTATIONS, headers=headers, json=dict(body, action="review")))
        queued = json_ok(staff.post(ROTATIONS, headers=headers,
                         json=dict(body, action="dispatch", review=quote["review"])), 202)["queue_id"]
        with patch.object(otto_worker, "move", unrelated_write):
            run_one(A, initial)
        first_sector = find(A, queued)
        assert first_sector["state"] == "released", first_sector
        from test_daily_cargo import switch
        from warehouse_pressure import SETTING as SOFT_WAREHOUSE

        switch(staff, A.cargo_daily.SETTING, True)
        assert switch(staff, SOFT_WAREHOUSE, True)["feature"]["effective"]
        assert A.otto.advance(A.db, A.app.logger, clock=clock) == (1, 0)
        with closing(A.db()) as con:
            flight = con.execute("""SELECT f.id,f.in_at FROM otto_rotation_dispatch j JOIN otto_flights f ON f.id=j.flight
                WHERE j.instance=?""", (occurrence,)).fetchone()
        clock.return_value = flight["in_at"] + 1
        assert A.otto.advance(A.db, A.app.logger, clock=clock) == (2, 0)
        with closing(A.db()) as con:
            assert con.execute("SELECT reserved_booking_key FROM cargo_shipments WHERE id=?",
                               (sid,)).fetchone()[0] == "ROT:" + occurrence
            clock.return_value = con.execute("SELECT next_at FROM otto_rotation_dispatch WHERE instance=?",
                                             (occurrence,)).fetchone()[0]
        assert A.otto.advance(A.db, A.app.logger, clock=clock) == (1, 0)
        assert A.otto.advance(A.db, A.app.logger, clock=clock) == (0, 0)
        continuation = next(row for row in json_ok(staff.get(QUEUE))["rows"] if row["kind"] == "continuation")
        assert not switch(staff, SOFT_WAREHOUSE, False)["feature"]["effective"]
        json_ok(staff.post(QUEUE, headers=headers, json=dict(cancelled, id=continuation["id"])))
        with closing(A.db()) as con:
            assert con.execute("SELECT reserved_booking_key FROM cargo_shipments WHERE id=?",
                               (sid,)).fetchone()[0] == "ROT:" + occurrence
        json_ok(staff.post(ROTATIONS, headers=headers, json=dict(rotation=occurrence, action="retry",
                         reason="Resume through cargo", confirmed=True)))
        run_one(A, clock.return_value)
        following = find(A, continuation["id"])
        assert following["state"] == "released", following
        assert A.otto.advance(A.db, A.app.logger, clock=clock) == (1, 0)
        with closing(A.db()) as con:
            clock.return_value = con.execute("SELECT in_at FROM otto_flights WHERE id=?",
                                             (following["result"],)).fetchone()[0] + 1
        assert A.otto.advance(A.db, A.app.logger, clock=clock) == (2, 0)
        with closing(A.db()) as con:
            assert tuple(con.execute("SELECT awb,status,current_station,reserved_booking_key FROM cargo_shipments WHERE id=?",
                                      (sid,)).fetchone()) == (awb, "DELIVERED", "KCVG", None)
            assert con.execute("SELECT COUNT(DISTINCT id) FROM otto_flights WHERE status='Completed'").fetchone()[0] == 3
            assert con.execute("SELECT count(*) FROM flight_operations WHERE source='otto'").fetchone()[0] == 3
            assert company_profit(con) == con.execute("SELECT sum(revenue-cost) FROM otto_flights").fetchone()[0]
