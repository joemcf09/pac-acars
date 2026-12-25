"""The public homepage board projects human and Otto operations from their existing records."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
import time
from unittest.mock import patch

from otto_fixtures import dispatch_body, policy, stock, submit
from test_soc_operations import publish, switch
from test_staff_schedules import PASSWORD, json_ok


BOARD = "/api/va/board"


def utc(stamp):
    return datetime.fromtimestamp(stamp, timezone.utc)


def test_public_otto_home_board():
    import app as A
    import otto
    import speedup

    visitor = A.app.test_client()
    staff = A.app.test_client()
    json_ok(staff.post("/api/auth/setup", json={"password": PASSWORD}))
    nonce = policy(staff, True, 10)
    now = int(time.time())

    def board(at=now):
        speedup._store.clear()
        with patch.object(A.time, "time", return_value=at):
            return json_ok(visitor.get(BOARD))

    with patch.object(A.va, "featured_routes", return_value=[]):
        assert board() == {"arrivals": [], "departures": [], "utc": utc(now).strftime("%H%M")}
    assert visitor.get("/api/live").status_code == 401

    normal, expedited, future, cancelled = stock(
        A, 4, now=now, origin="KCVG", destination="KLAX", aircraft="B763F")
    out = now + 8 * 3600
    confirmation = {"X-Otto-Confirmation": nonce}
    with patch.object(A.time, "time", return_value=now):
        _, _, planned = submit(staff, nonce, dispatch_body("PAC1001", normal))
        expedited_id, _, _ = submit(staff, nonce, dispatch_body("PAC1001", expedited))
        for frame in (future, cancelled):
            flight_id, _, _ = submit(staff, nonce, dispatch_body("PAC1001", frame, departure=utc(out).isoformat()))
        json_ok(staff.post(f"/api/staff/otto/{flight_id}/recovery", headers=confirmation,
                           json={"action": "cancel", "reason": "Synthetic board test"}))
    policy(staff, False, 10)

    advance = lambda at, **kwargs: otto.advance(A.db, A.app.logger, lambda: at, **kwargs)
    assert advance(now) == (2, 0)
    snapshot = board(now + 1)
    departure = next(row for row in snapshot["departures"] if row["status"] == "OTTO · SCHEDULED")
    assert departure == {"time": utc(out).strftime("%H%M"), "flight": "PAC1001", "from": "KCVG", "to": "KLAX",
                         "type": A.FLEET["B763F"]["icao"], "tail": "", "pilot": "", "status": "OTTO · SCHEDULED",
                         "remark": ""}
    assert sum(row["status"] == "OTTO · SCHEDULED" for row in snapshot["departures"]) == 1
    eta = planned["planned_in"]
    assert snapshot["arrivals"] == [dict(departure, time=utc(eta).strftime("%H%M"), status="OTTO · ENROUTE")] * 2
    public_json = json.dumps(snapshot)
    assert not any(private in public_json for frame in (normal, expedited, future, cancelled) for private in frame)
    assert expedited_id not in public_json and "PAC0001" not in public_json

    early = now + 300
    with patch.object(A.time, "time", return_value=early):
        json_ok(staff.post(f"/api/staff/otto/{expedited_id}/expedite", headers=confirmation,
                           json={"confirmed": True, "reason": "Synthetic early arrival"}), 202)
    assert advance(early, limit=1) == (1, 0)
    pending = next(row for row in board(early)["arrivals"] if row["status"] == "OTTO · ARRIVAL PENDING")
    assert pending["time"] == utc(early).strftime("%H%M")
    assert advance(early + 120) == (1, 0)
    assert board(early + 120)["arrivals"][1] == dict(pending, status="OTTO · ARRIVED")
    assert advance(eta + 10) == (2, 0)
    assert [(row["status"], row["time"]) for row in board(eta + 10)["arrivals"]] == [
        ("OTTO · ARRIVED", utc(eta).strftime("%H%M")),
        ("OTTO · ARRIVED", utc(early).strftime("%H%M")),
    ]

    with closing(A.db()) as con, con:
        assert con.execute("SELECT COUNT(*) FROM pireps").fetchone()[0] == 0
        assert con.execute("SELECT COUNT(*) FROM wallet").fetchone()[0] == 0
        con.execute("INSERT INTO pilots(id,name) VALUES ('PAC0033','Synthetic Pilot')")
        con.execute("INSERT INTO bookings(pilot_id,data,requested_at) VALUES (?,?,?)",
                    ("PAC0033", json.dumps({"flight_number": "PAC4321", "aircraft": "B763F",
                                          "mission": A.ROUTES["PAC1001"]}), eta))
        # These human arrivals fall between the two Otto completions.
        con.executemany("""INSERT INTO pireps(filed_at,flight_number,aircraft,dep,arr,status,demo,pilot_id,review_status,detail)
                           VALUES (?,?,'B763F','KCVG','KLAX','Delivered',0,'PAC0033','Accepted','{}')""",
                        [(eta - 60 - i * 60, f"PAC{6000 + i}") for i in range(9)])
    A.SESSIONS["PAC0033"] = {
        "remote": {"flight": "PAC4321"}, "remote_seen": eta + 10,
        "remote_status": {"phase": "CRUISE", "live": {"lat": 38, "lon": -95, "alt_ft": 36000, "gs": 450}}}
    mixed = board(eta + 10)["arrivals"]
    assert len(mixed) == 10
    assert [row["status"] for row in mixed[:3]] == ["EN ROUTE", "OTTO · ARRIVED", "ARRIVED"]
    assert [row["flight"] for row in mixed[2:]] == [f"PAC{6000 + i}" for i in range(8)]

    # The expedited request refreshed the session on its simulated clock.
    staff = A.app.test_client()
    json_ok(staff.post("/api/auth/login", json={"pilot_id": "PAC0001", "password": PASSWORD}))
    day = utc(now).date() + timedelta(days=1)
    service, _ = publish(staff, day)
    soc_out = int(datetime.combine(day, datetime.min.time(), timezone.utc).timestamp()) + 12 * 3600
    with patch.object(A.time, "time", return_value=soc_out - 60):
        assert A.schedules.maintain_timetable(A.db, lambda: soc_out - 60)
        switch(staff, "soc", source=("PAC1022",))
        advertised = sum(row["flight"] == "SOC1702" and row["from"] == "KCVG"
                         for row in board(soc_out - 30)["departures"])
        assert advertised > 1
        with closing(A.db()) as con:
            sector = con.execute("SELECT id FROM soc_sector WHERE service=? AND dep=?", (service, soc_out)).fetchone()[0]
        soc_frame = stock(A, 1, now=soc_out - 60, origin="KCVG", destination="KCLT", aircraft="B733F")[0]
        token = policy(staff, True, 10)
        submit(staff, token, dispatch_body(sector, soc_frame, network="soc"))
        policy(staff, False, 10)

    # A repeated flight number on another service date remains published.
    dated = [row for row in board(soc_out - 30)["departures"]
             if row["flight"] == "SOC1702" and row["from"] == "KCVG"]
    assert [row["status"] for row in dated].count("OTTO · SCHEDULED") == 1
    assert [row["status"] for row in dated].count("SCHEDULED") == advertised - 1
    assert all(row["time"] == "1200" for row in dated)
    with patch.object(A.time, "time", return_value=soc_out - 30):
        switch(staff, "legacy")
    assert any(row["flight"] == "SOC1702" and row["status"] == "OTTO · SCHEDULED"
               for row in board(soc_out - 30)["departures"])
    assert advance(soc_out, limit=30)[1] == 0
    assert any(row["flight"] == "SOC1702" and row["status"] == "OTTO · ENROUTE"
               for row in board(soc_out + 1)["arrivals"])
