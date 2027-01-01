"""OPS-01 uses real SQLite, booking/cargo release, authentication and ACARS requests."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path
from threading import Barrier
import time
from unittest.mock import patch

import pytest


@pytest.fixture
def site(tmp_path, monkeypatch):
    monkeypatch.setenv("PAC_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("PAC_STAGING", "1")
    import app
    monkeypatch.setattr(app, "DB_PATH", tmp_path / "logbook.db")
    monkeypatch.setattr(app, "DATA", tmp_path)
    monkeypatch.setattr(app, "BACKUP_DIR", tmp_path / "backups")
    app.SESSIONS.clear()
    with closing(app.db()) as con, con:
        con.execute("UPDATE pilots SET staff=1, password_hash='fixture' WHERE id='PAC0001'")
        con.executemany("""INSERT INTO pilots(id,name,status,password_hash,location)
                           VALUES (?,?,'Active','fixture','KCVG')""",
                        [(pid, pid) for pid in ("PAC0011", "PAC0012", "PAC0013", "OTTO0001")])
    return app


def client(site, pid="PAC0001"):
    browser = site.app.test_client()
    with browser.session_transaction() as sess:
        sess["pid"] = pid
    return browser


def book(site, pid="PAC0011", hours_ago=50, reg="N738PC", **fields):
    at = time.time() - hours_ago * 3600
    mission = dict(id="ops01-fixture", category="Scheduled", origin={"icao": "KCVG"}, destination={"icao": "KMIA"})
    with closing(site.db()) as con, con:
        con.execute("UPDATE airframes SET status='Booked',location='KCVG' WHERE reg=?", (reg,))
    booking = dict(requested_at=at, mission=mission, aircraft="B738F", airframe=reg, flight_number="PAC4321")
    booking.update(fields)
    site.save_booking(booking, pid)
    return booking


def settings(site, **updates):
    import booking_expiration as expiry
    with closing(site.db()) as con, con:
        con.execute("UPDATE booking_expiry_policy SET config=? WHERE id=1", (json.dumps(expiry.DEFAULTS | updates),))


def rows(site, sql, values=()):
    with closing(site.db()) as con:
        return [tuple(r) for r in con.execute(sql, values)]


def evaluate(site, pid="PAC0011"):
    import booking_expiration as expiry
    with closing(site.db()) as con:
        booking = con.execute(expiry.SELECT + " WHERE b.pilot_id=?", (pid,)).fetchone()
        return expiry.evaluate(con, booking, expiry.policy(con)[0], vars(site), time.time())


def work(site, **kwargs):
    import booking_expiration as expiry
    return expiry.run(vars(site), **kwargs)


def test_policy_grace_prospective_and_extend(site):
    staff = client(site)
    pilot = client(site, "PAC0011")
    booking = book(site)
    assert pilot.get("/api/staff/booking-expiration").status_code == 403
    assert pilot.get("/api/booking/lifecycle").json["enabled"] is False
    assert work(site).state == "idle"
    assert site.load_booking("PAC0011") is not None
    path = "/api/staff/booking-expiration"
    config = staff.get(path).json
    headers = {"X-Booking-Expiration-Confirmation": config["confirmation"]}
    body = dict(config={"enabled": True, "grace_hours": 12}, revision=0)
    assert staff.post(path, json={**body, "action": "preview"}).status_code == 403
    assert staff.post(path, headers=headers, json={**body, "action": "save", "confirm": True}).status_code == 409
    assert staff.post(path, headers=headers, json={"action":"preview", "revision":0,
                       "config":{"validity_hours":24}}).status_code == 400
    before = rows(site, "SELECT * FROM bookings")
    preview = staff.post(path, headers=headers, json={**body, "action": "preview"}).json
    assert preview["counts"] == {"eligible": 1}
    assert rows(site, "SELECT * FROM bookings") == before
    assert not rows(site, "SELECT * FROM messages WHERE recipient='PAC0011'")
    activated = staff.post(path, headers=headers, json={**body, "action": "save", "confirm": True, "preview": preview["token"]})
    assert activated.status_code == 200, activated.json
    granted = evaluate(site)["deadline"]
    assert 11.99 < (granted - time.time()) / 3600 < 12.01
    assert rows(site, "SELECT subject FROM messages WHERE recipient='PAC0011'") == [("Booking expiration policy begins",)]
    extension = "/api/staff/flight-ops/PAC0011/extend"
    intent = dict(booking_key=booking["requested_at"], previous_deadline=granted, hours=24,
                  reason="Pilot approved for a later slot")
    assert pilot.post(extension, json=intent).status_code == 403
    reviewed = staff.post(extension, headers=headers, json=intent).json
    assert reviewed["deadline"] == granted + 24*3600
    saved = staff.post(extension, headers=headers, json={**intent, "deadline": reviewed["deadline"], "confirm": True})
    assert saved.status_code == 200, saved.json
    assert staff.post(extension, headers=headers, json={**intent, "deadline": reviewed["deadline"], "confirm": True}).status_code == 409
    result = staff.post(path, headers=headers, json=dict(action="save", revision=1, config={"validity_hours": 36}))
    assert result.status_code == 200, result.json
    current = site.load_booking("PAC0011")
    current["revision_probe"] = True
    site.update_booking(current, "PAC0011")
    assert evaluate(site)["deadline"] == granted + 24*3600
    later = book(site, "PAC0012", hours_ago=0, reg="N739PC")
    assert evaluate(site, "PAC0012")["deadline"] == later["requested_at"] + 36*3600
    backup = site.backup_data("manual")
    import sqlite3
    with closing(sqlite3.connect(backup / "logbook.db")) as copied:
        assert copied.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert json.loads(copied.execute("SELECT config FROM booking_expiry_policy").fetchone()[0])["validity_hours"] == 36


def cargo(site, booking, *, sid="real-awb", owner="ORDER:import", station="KCVG"):
    import cargo_network
    key = cargo_network.booking_cargo_key(booking, "PAC0011")
    with closing(site.db()) as con, con:
        con.execute("""INSERT INTO cargo_shipments
          (id,awb,booking_key,source_awb,origin,destination,current_station,status,shipper,consignee,commodity,pieces,
           gross_weight_lbs,handling,reserved_booking_key,reserved_previous_status,data,created_at,updated_at)
          VALUES (?,?,?,?,?,?,?,'BOOKED','Sender','Receiver','Parts',2,1000,'[]',?,'AT_STATION',?,10,10)""",
                    (sid, "088-" + sid, owner, sid, "KJFK", "KMIA", station, key,
                     json.dumps({"deadline": 4100000000, "tariff": 1.23})))


def test_release_integrity_and_retry(site):
    booking = book(site)
    cargo(site, booking)
    settings(site, enabled=True)
    finance_tables = [name for (name,) in rows(site, """SELECT name FROM sqlite_master WHERE type='table'
        AND (name LIKE '%ledger%' OR name LIKE '%pirep%' OR name LIKE '%wallet%')""")]
    finance = {name: rows(site, f"SELECT * FROM {name}") for name in finance_tables if name != "manual_pirep_booking_snapshots"}
    with closing(site.db()) as con, con:
        con.execute("UPDATE airframes SET status='Maintenance' WHERE reg='N738PC'")
    work(site)
    assert not site.load_booking("PAC0011")
    assert rows(site, "SELECT status,location,hours,cycles FROM airframes WHERE reg='N738PC'") == [("Maintenance", "KCVG", 0, 0)]
    assert rows(site, """SELECT id,awb,booking_key,status,current_station,gross_weight_lbs,pieces,reserved_booking_key,
                         json_extract(data,'$.deadline'),json_extract(data,'$.tariff') FROM cargo_shipments""") == [
                             ("real-awb", "088-real-awb", "ORDER:import", "AT_STATION", "KCVG", 1000, 2, None, 4100000000, 1.23)]
    assert rows(site, "SELECT event_type,from_station,to_station FROM cargo_movements") == [
        ("TRANSFER_CANCELLED", "KCVG", "KCVG")]
    assert finance == {name: rows(site, f"SELECT * FROM {name}") for name in finance}
    work(site)
    assert rows(site, "SELECT action,actor FROM flight_interventions") == [("automatically_expired", "SYSTEM")]
    assert rows(site, "SELECT subject FROM messages WHERE recipient='PAC0011'") == [("Booking automatically released",)]
    rejected = client(site, "PAC0011").post("/api/acars/app/start", json={"requested_at": booking["requested_at"], "source": "Demo"})
    assert rejected.status_code == 409 and rejected.json["booking_expired"] is True


def test_reminders_and_restart_protection(site):
    booking = book(site, hours_ago=25)
    settings(site, enabled=True)
    work(site)
    work(site)
    assert rows(site, "SELECT subject FROM messages WHERE recipient='PAC0011'") == [("Booking expiration reminder",)]
    deadline = evaluate(site)["deadline"]
    work(site, clock=lambda: deadline - 3600)
    work(site, clock=lambda: deadline - 3600)
    assert len(rows(site, "SELECT * FROM messages WHERE recipient='PAC0011'")) == 2
    live = client(site, "PAC0011")
    with patch.object(site, "signature_required", return_value=False):
        response = live.post("/api/acars/app/start", json={"requested_at": booking["requested_at"], "source": "Demo"})
    assert response.status_code == 200, response.json
    assert evaluate(site)["state"] == "preflight"
    site.SESSIONS.clear()  # server has lost all volatile state
    work(site, clock=lambda: deadline + 72 * 3600)
    assert evaluate(site)["state"] == "recovery"
    assert site.load_booking("PAC0011") is not None
    assert not rows(site, "SELECT * FROM flight_interventions")
    assert live.post("/api/acars/app/live", json={"requested_at": booking["requested_at"],
                    "status": {"phase":"CRUISE","oooi":{}}}).status_code == 200
    assert evaluate(site)["state"] == "active"


@pytest.mark.parametrize(("draft", "age", "verdict"), [
    ({"phase":"PREFLIGHT","oooi":{"out":None,"off":None,"on":None,"in":None}}, 30, "preflight"),
    ({"phase":"PREFLIGHT","oooi":{"out":None,"off":None,"on":None,"in":None}}, 1200, "eligible"),
    ({"phase":"PREFLIGHT"}, 1200, "deferred"),
    ({"phase":"CRUISE","oooi":{"off":1}}, 1200, "recovery"),
    ({"phase":"TAXI_IN","complete":True}, 1200, "pirep"),
])
def test_checkpoint_disposition(site, draft, age, verdict):
    booking = book(site)
    settings(site, enabled=True)
    with closing(site.db()) as con, con:
        assert site.acars_checkpoints.save(con, "PAC0011", dict(requested_at=booking["requested_at"],
            saved_at=time.time()-age, record=draft, phase=draft["phase"]))
    assert evaluate(site)["state"] == verdict
    work(site)
    assert bool(site.load_booking("PAC0011")) == (verdict != "eligible")


def test_partner_deferral_and_reconciliation(site):
    booking = book(site)
    cargo(site, booking, owner="INTERLINE:box")
    settings(site, enabled=True)
    assert evaluate(site)["state"] == "deferred"
    work(site)
    assert site.load_booking("PAC0011")
    assert rows(site, "SELECT status FROM cargo_shipments") == [("BOOKED",)]
    assert not rows(site, "SELECT * FROM cargo_movements")
    with closing(site.db()) as con, con:
        con.execute("""INSERT INTO bridge_inbound(bridge_id,shipment_id,awb,status,gateway,taken_at)
                       VALUES('box','real-awb','088-real-awb','taken','KCVG',?)""", (time.time(),))
        con.execute("UPDATE booking_expiry SET expiry_next=0")
    assert evaluate(site)["state"] == "eligible"
    work(site)
    assert rows(site, "SELECT bridge_id,shipment_id,status FROM bridge_inbound") == [("box","real-awb","taken")]
    assert not site.load_booking("PAC0011")
    assert rows(site, "SELECT booking_key,status FROM cargo_shipments") == [("INTERLINE:box", "AT_STATION")]


@pytest.mark.parametrize("opponent", ["start", "worker", "staff", "pilot"])
def test_booking_writer_race(site, opponent):
    booking = book(site)
    settings(site, enabled=True)
    barrier = Barrier(2, timeout=15)
    who = client(site, "PAC0011")
    staff = client(site)

    def expire():
        barrier.wait()
        work(site)

    def contend():
        barrier.wait()
        key = booking["requested_at"]
        if opponent == "start":
            return who.post("/api/acars/app/start", json={"requested_at": key, "source": "Demo"}).status_code
        if opponent == "worker":
            work(site)
            return None
        if opponent == "pilot":
            return who.delete("/api/booking", json={"requested_at": key}).status_code
        return staff.post("/api/staff/flight-ops/PAC0011/intervene",
                          json={"booking_key": key, "reason":"Pilot asked to release this booking",
                                "action":"release_booking"}).status_code

    with patch.object(site, "signature_required", return_value=False), ThreadPoolExecutor(2) as pool:
        release = pool.submit(expire)
        status = pool.submit(contend).result()
        release.result()
    held = site.load_booking("PAC0011")
    if opponent == "start" and status == 200:
        assert site.releases.started(held)
        assert not rows(site, "SELECT * FROM flight_interventions")
    else:
        assert status in (None, 200, 409)
        assert not held
        assert len(rows(site, "SELECT * FROM flight_interventions")) <= 1
        assert len(rows(site, "SELECT * FROM messages WHERE recipient='PAC0011'")) <= 1
        assert rows(site, "SELECT location,status FROM airframes WHERE reg='N738PC'") == [("KCVG", "Available")]


def test_unknown_booking_and_otto_stay_out_of_queue(site):
    with closing(site.db()) as con, con:
        con.execute("INSERT INTO bookings VALUES('PAC0013','{}',?)", (time.time() - 100*3600,))
    other = book(site, "OTTO0001", reg="N739PC")
    settings(site, enabled=True)
    assert evaluate(site, "PAC0013")["state"] == "deferred"
    assert evaluate(site, "OTTO0001")["state"] == "excluded"
    work(site)
    assert rows(site, "SELECT pilot_id FROM bookings ORDER BY pilot_id") == [("OTTO0001",), ("PAC0013",)]
    assert site.load_booking("OTTO0001")["requested_at"] == other["requested_at"]


def test_advanced_departure_floor_and_basic_release(site):
    departed = time.time() + 48*3600
    ordinary = dict(id="soc:fixture", origin={"icao":"KCVG"}, destination={"icao":"KMIA"},
                    soc=dict(id="fixture", number="4321", dep=departed))
    b = book(site, hours_ago=60, mission=ordinary)
    assert evaluate(site)["deadline"] >= departed
    assert evaluate(site)["deadline"] > b["requested_at"] + 48*3600
    basic_m = dict(id="soc-basic:fixture", origin={"icao":"KCVG"}, destination={"icao":"KMIA"},
                   soc_basic=dict(service="fixture", service_day="2026-12-31", rev=1))
    # Use an actual Basic mission from the booking projection shape, without publishing a timetable.
    basic_m["soc_basic"].update(id="basic:fixture", number="4321", leg=1, legacy_route=None)
    with patch.object(site.manual_pireps, "remember_booking"):
        book(site, "PAC0012", hours_ago=60, reg="N739PC", mission=basic_m)
        settings(site, enabled=True)
        assert evaluate(site, "PAC0012")["state"] == "eligible"
        work(site)
    assert not site.load_booking("PAC0012")
    assert site.load_booking("PAC0011") is not None


def test_pending_manual_pirep_protects_booking(site):
    booking = book(site)
    settings(site, enabled=True)
    with closing(site.db()) as con, con:
        con.execute("""INSERT INTO pireps(pilot_id,source,review_status,detail) VALUES
                       ('PAC0011','Manual','Pending',?)""",
                    (json.dumps({"manual":{"booking_at": booking["requested_at"]}}),))
    assert evaluate(site)["state"] == "pirep"
    work(site)
    assert site.load_booking("PAC0011") is not None



def test_pending_legacy_report_without_booking_key(site):
    book(site)
    settings(site, enabled=True)
    with closing(site.db()) as con, con:
        con.execute("""INSERT INTO pireps
            (pilot_id,source,review_status,detail,demo,filed_at,flight_number,dep,arr,aircraft,airframe)
            VALUES ('PAC0011','Manual','Pending','{}',0,?,'PAC4321','KCVG','KMIA','B738F','N738PC')""",
            (time.time(),))
    assert evaluate(site)["state"] == "pirep"
    work(site)
    assert site.load_booking("PAC0011") is not None

def test_extension_and_worker_race(site):
    booking = book(site)
    settings(site, enabled=True)
    staff = client(site)
    path = "/api/staff/flight-ops/PAC0011/extend"
    config = staff.get("/api/staff/booking-expiration").json
    path_headers = {"X-Booking-Expiration-Confirmation": config["confirmation"]}
    prior = evaluate(site)["deadline"]
    req = dict(booking_key=booking["requested_at"], previous_deadline=prior,
               deadline=time.time()+12*3600, reason="Previously agreed extra booking time", confirm=True)
    gate = Barrier(2, timeout=15)

    def expire():
        gate.wait()
        work(site)

    with ThreadPoolExecutor(2) as pool:
        expiration = pool.submit(expire)
        gate.wait()
        saved = staff.post(path, headers=path_headers, json=req)
        expiration.result()
    if saved.status_code == 200:
        assert evaluate(site)["deadline"] == req["deadline"]
        assert rows(site, "SELECT action FROM flight_interventions") == [("booking_extended",)]
    else:
        assert saved.status_code == 409 and not site.load_booking("PAC0011")
        assert rows(site, "SELECT action FROM flight_interventions") == [("automatically_expired",)]

def test_pirep_submission_and_release_race(site):
    booking = book(site)
    settings(site, enabled=True)
    who = client(site, "PAC0011")
    departed = datetime.fromtimestamp(booking["requested_at"] + 7200, timezone.utc).isoformat(timespec="seconds")
    gate = Barrier(2, timeout=15)

    def expire():
        gate.wait()
        work(site)

    with ThreadPoolExecutor(2) as pool:
        expiration = pool.submit(expire)
        gate.wait()
        filed = who.post("/api/manual-pireps", json={
            "flight": "PAC4321", "dep": "KCVG", "arr": "KMIA", "aircraft": "B738F", "tail": "N738PC",
            "departed": departed, "minutes": 60, "reason": "Flight recorder stopped during this operation."
        })
        expiration.result()
    if filed.status_code == 201:
        assert site.load_booking("PAC0011") is not None
        assert not rows(site, "SELECT * FROM flight_interventions")
        assert rows(site, "SELECT review_status FROM pireps") == [("Pending",)]
    else:
        assert filed.status_code == 409 and "expired booking" in filed.json["error"]
        assert not site.load_booking("PAC0011")
        assert not rows(site, "SELECT * FROM pireps")


def test_cargo_write_rolls_back_and_retries(site):
    booking = book(site)
    cargo(site, booking)
    settings(site, enabled=True)
    remove = site.cargo_network.release_booking

    def interrupted(*args, **kwargs):
        remove(*args, **kwargs)
        raise RuntimeError("Synthetic interruption after the cargo writer")

    with patch.object(site.cargo_network, "release_booking", interrupted):
        assert work(site).state == "retry"
    assert site.load_booking("PAC0011") is not None
    assert rows(site, "SELECT status FROM cargo_shipments") == [("BOOKED",)]
    assert not rows(site, "SELECT * FROM cargo_movements")
    assert not rows(site, "SELECT * FROM messages WHERE recipient='PAC0011'")
    with closing(site.db()) as con, con:
        con.execute("UPDATE booking_expiry SET expiry_next=0")
    work(site)
    assert site.load_booking("PAC0011") is None
    assert rows(site, "SELECT event_type FROM cargo_movements") == [("TRANSFER_CANCELLED",)]


def test_private_discord_claim_uses_bot_auth_and_delivers_once(site):
    import booking_expiration as expiry
    import botlink

    book(site)
    settings(site, enabled=True, discord=True)
    with closing(site.db()) as con, con:
        con.execute("UPDATE pilots SET discord_id='123456789' WHERE id='PAC0011'")
    with patch.object(expiry.site_mode, "staging", return_value=False):
        work(site)
    event, = rows(site, "SELECT id FROM bot_events WHERE kind='booking_expiry_dm'")
    path = "/api/bot/booking-expiry-dm"
    body = {"id": event[0]}
    bot = site.app.test_client()
    with patch.object(botlink, "secret", return_value="fixture-bot-secret"):
        assert bot.post(path, json=body).status_code == 404
        headers = {"X-PAC-Bot": "fixture-bot-secret"}
        assert bot.post(path, headers={**headers, "X-Forwarded-For": "192.0.2.1"}, json=body).status_code == 404
        first = bot.post(path, headers=headers, json=body)
        assert first.status_code == 200 and first.json["send"] is True
        assert first.json["discord_id"] == "123456789"
        assert bot.post(path, headers=headers, json=body).json == {"send": False}
