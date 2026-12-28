"""Adversarial regression cases for the booking and automatic ferry integration."""
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile
import time
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


def migration_and_restore(A):
    other = A.DATA / "interrupted.db"
    real_migration = A.system_flights.migrate

    def interrupt(con):
        real_migration(con)
        raise sqlite3.OperationalError("simulated interruption")

    with patch.object(A, "DB_PATH", other):
        with patch.object(A.system_flights, "migrate", interrupt):
            try:
                A.db()
                raise AssertionError("The migration should have failed")
            except sqlite3.OperationalError:
                pass
        with sqlite3.connect(other) as con:
            assert not con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='airframes'").fetchone()
        with A.db() as con:
            assert con.execute("SELECT COUNT(*) FROM airframes WHERE asset_id IS NULL").fetchone()[0] == 0

    backup = A.full_backup_zip(A.DATA / "premerge-restore.zip")
    identity = A.database_identity(A.DB_PATH)
    with patch.object(A.system_flights, "migrate", interrupt), backup.open("rb") as part:
        response = client(A).post("/api/staff/backup/restore", data={"backup": (part, "backup.zip")})
    assert response.status_code == 400, response.json
    assert A.database_identity(A.DB_PATH) == identity


def client(A, pid="PAC0001"):
    c = A.app.test_client()
    with c.session_transaction() as session:
        session["pid"] = pid
    return c


def booking_revisions(A):
    from va import heal_booked

    now = time.time()
    booking = {"flight_number": "FIXT1", "aircraft": "B738F", "airframe": "N738PC",
               "requested_at": now, "mission": {"origin": {"icao": "KCVG"}, "destination": {"icao": "KMIA"}}}
    with A.db() as con:
        con.execute("UPDATE airframes SET status='Booked',updated=? WHERE reg='N738PC'", (now - 2000,))
        # Representative pre-migration booking with its timestamp only in the database column.
        legacy = {k: v for k, v in booking.items() if k != "requested_at"}
        con.execute("INSERT INTO bookings VALUES ('PAC0001',?,?)", (json.dumps(legacy), now))
        assert not heal_booked(con)
    older = A.load_booking("PAC0001")
    current = A.load_booking("PAC0001")
    assert older["requested_at"] == now
    assert A.all_bookings()[0][1]["requested_at"] == now
    current["test"] = "newer change"
    A.update_booking(current, "PAC0001", notify=False)
    with A.db() as con:
        old_report = {"pilot_id": "PAC0001", "dep": "KCVG", "arr": "KMIA", "flight_number": "FIXT1",
                      "aircraft": "B738F", "registration": "N738PC", "filed_at": now - 1}
        assert not A.manual_pireps.complete(con, old_report)["booking_closed"]
    older["test"] = "older change"
    try:
        A.update_booking(older, "PAC0001", notify=False)
        raise AssertionError("A prior snapshot should not overwrite the same booking")
    except A.BookingConflict:
        pass
    assert A.load_booking("PAC0001")["test"] == "newer change"
    c = client(A)
    assert c.delete("/api/booking", json={"requested_at": now - 1}).status_code == 409
    assert c.post("/api/staff/booking/release", json={"reg": "N738PC", "requested_at": None}).status_code == 409
    previous = SimpleNamespace(booking={"requested_at": now - 1}, last=object())
    A.SESSIONS["PAC0001"] = dict(A.SESSION_BLANK, recorder=previous)
    assert c.post("/api/pirep", json={}).status_code == 409
    with A.db() as con:
        con.execute("INSERT INTO pireps(pilot_id,booking_key) VALUES ('PAC0001',?)", (str(now),))
    assert c.delete("/api/booking", json={"requested_at": now}).status_code == 409
    assert A.SESSIONS["PAC0001"]["recorder"] is previous
    with A.db() as con:
        con.execute("DELETE FROM pireps WHERE booking_key=?", (str(now),))
    assert c.delete("/api/booking", json={"requested_at": now}).status_code == 200
    with A.db() as con:
        assert con.execute("SELECT status FROM airframes WHERE reg='N738PC'").fetchone()[0] == "Available"

    route = next(r for r in A.ROUTES.values() if r["origin"]["icao"] == "KCVG" and r["destination"]["icao"] == "KMIA"
                 and "B738F" in r["aircraft"])
    live = dict(route, id="PAC6998", live=True, expires=now + 3600)
    with A.db() as con:
        con.execute("INSERT INTO live_missions VALUES (?,?,?,?,?,'open',NULL)",
                    (live["id"], json.dumps(live), "review-fixture", now, live["expires"]))
    commit = A.commit_booking

    def replace_offer(*args):
        with A.db() as con:
            con.execute("UPDATE live_missions SET data=? WHERE id=?", (json.dumps(dict(live, title="Reissued offer")), live["id"]))
        return commit(*args)

    with patch.object(A, "commit_booking", replace_offer):
        response = c.post("/api/booking", json={"mission_id": live["id"], "aircraft": "B738F", "airframe": "N738PC", "zone_ack": True})
    assert response.status_code == 409, response.json
    assert A.load_booking("PAC0001") is None


def dispatch_retirement_and_reporting(A):
    import company
    import shop
    import va

    c = client(A)
    tail = "N738PC"
    va.set_location("PAC0001", "KMIA")
    va.add_tx("PAC0001", "adjustment", 15_000, "Review fixture")
    with A.db() as con:
        con.execute("UPDATE airframes SET location='KCVG',status='Available',hours_since_check=499,hours_since_heavy=5 WHERE reg=?", (tail,))
    before = A.full_backup_zip(A.DATA / "before-quote-restore.zip")
    q = c.post("/api/shop/reposition/quote", json={"reg": tail}).json
    balance = va.balance("PAC0001")
    with patch.object(shop.conflict_zones, "assess", return_value={"level": "restricted", "text": "Restriction changed"}):
        assert c.post("/api/shop/reposition", json={"reg": tail, "quote": q["token"]}).status_code == 400
    assert va.balance("PAC0001") == balance
    with before.open("rb") as part:
        assert c.post("/api/staff/backup/restore", data={"backup": (part, "backup.zip")}).status_code == 200
    assert c.post("/api/shop/reposition", json={"reg": tail, "quote": q["token"]}).status_code == 400
    q = c.post("/api/shop/reposition/quote", json={"reg": tail}).json
    ferry = c.post("/api/shop/reposition", json={"reg": tail, "quote": q["token"]}).json
    flight_id = ferry["flight_id"]
    with A.db() as con:
        asset = con.execute("SELECT asset_id FROM airframes WHERE reg=?", (tail,)).fetchone()[0]
        checks = con.execute("SELECT id,asset_id FROM maint WHERE system_flight_id=?", (flight_id,)).fetchone()
        assert checks["asset_id"] == asset
        company.assign(con, "PAC0002", "fleet_mgr", "Review fixture")
        now = time.time()
        for status, profit in (("Accepted", 1200), ("Pending", 2000), ("Rejected", 3000)):
            con.execute("""INSERT INTO pireps(filed_at,flight_number,airframe,asset_id,review_status,demo,aircraft,dep,arr,
                revenue,cost,profit) VALUES (?, ?, ?, ?, ?, 0,'B738F','KCVG','KMIA',?,100,?)""",
                        (now, status, tail, asset, status, profit + 100, profit))
    result = c.get(f"/api/airframes/{tail}").json
    assert result["totals"]["operations"] == 4 and result["totals"]["pending"] == result["totals"]["rejected"] == 1
    assert result["profit"] == c.get("/api/finance").json["totals"]["profit"] == 1200 - q["estimate"]["cost"]
    assert all(row["profit"] is None for row in result["flights"] if row["review_status"] in ("Pending", "Rejected"))

    delegated = client(A, "PAC0002").get(f"/api/system-flights/{flight_id}")
    assert delegated.json["requester"] == "PAC0001"
    assert "wallet_fee" not in delegated.json and "receipt" not in delegated.json["detail"]
    assert delegated.headers["Cache-Control"] == "private, no-store"
    assert c.delete(f"/api/staff/airframes/{tail}").status_code == 200
    assert c.post("/api/staff/airframes", json={"reg": tail, "type": "B738F", "location": "KCVG", "ownership": "owned"}).status_code == 200
    assert c.get(f"/api/airframes/{tail}").json["totals"]["operations"] == 0
    assert c.get("/api/maintenance", query_string={"reg": tail, "all": 1}).json["items"] == []
    with A.db() as con:
        con.execute("UPDATE airframes SET hours_since_check=70 WHERE reg=?", (tail,))
    assert c.post(f"/api/staff/maintenance/{checks['id']}", json={"note": "Archived work"}).status_code == 200
    with A.db() as con:
        assert con.execute("SELECT hours_since_check FROM airframes WHERE reg=?", (tail,)).fetchone()[0] == 70
    assert c.get(f"/api/system-flights/{flight_id}").json["asset_id"] == asset


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
    with tempfile.TemporaryDirectory(prefix="pac-ferry-premerge-") as data:
        os.environ.update(PAC_DATA_DIR=data, PAC_STAGING="1")
        shutil.copy2(ROOT / "data" / "runways.json", data)
        import app

        admin = app.app.test_client()
        assert admin.post("/api/auth/setup", json={"password": "Ferry-Audit-Staff-123"}).status_code == 200
        with app.db() as con:
            con.execute("INSERT INTO pilots (id,name,status,password_hash) VALUES ('PAC0002','Fleet Manager','Active','fixture')")
        migration_and_restore(app)
        booking_revisions(app)
        dispatch_retirement_and_reporting(app)
        print("Interrupted migration, stale booking update, refreshed eligibility, scoped privacy and aircraft reuse passed.")
