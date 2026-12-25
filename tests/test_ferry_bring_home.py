"""Exercise recovery-job replacement through the actual Shop and booking endpoints."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import os
from pathlib import Path
import random
import shutil
import subprocess
import sys
import tempfile
from threading import Event
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
TAIL = "N738PC"


def recovery_job(app, va, con):
    # Make KJFK the only scheduled B738F departure in this fixture.
    route = {"origin": app.airport_obj("KJFK"), "destination": app.airport_obj("KCVG"), "aircraft": ["B738F"]}
    with patch.dict(va.C, scheduled_connectivity=lambda _con: [route]):
        return next(j for j in va._bring_home_jobs(con, set()) if j["fixed_airframe"] == TAIL)


def regular_job(app, va, con):
    frame = dict(con.execute("SELECT * FROM airframes WHERE reg=?", (TAIL,)).fetchone())
    with patch.object(va, "LIVE_HUBS", ["KJFK"]):
        job = va._ferry_job(random.Random(1), frame, set(), con)
    assert job and job["ferry_offer"] == "regular" and job["ferry_instance"]
    job["briefing"] = "Position the aircraft for scheduled maintenance. No cargo."
    return job


def insert_job(va, con, job, *, kind="ferry", status="open", pilot=None):
    con.execute("INSERT OR REPLACE INTO jobs(id,day,kind,data,status,pilot_id,created) VALUES (?,?,?,?,?,?,?)",
                (job["id"], va._day(), kind, json.dumps(job), status, pilot, time.time()))


def exercise(A, regular=False):
    import va
    import heavy_check
    import shop

    with closing(A.db()) as con, con:
        con.execute("UPDATE airframes SET location='KCVG', status='Available' WHERE reg=?", (TAIL,))
        for pid, location in (("PAC0002", "KMIA"), ("PAC0003", "KCVG")):
            con.execute("""INSERT INTO pilots(id,name,status,password_hash,location)
                           VALUES (?,?,'Active','fixture',?)""", (pid, pid, location))
        generate = regular_job if regular else recovery_job
        instance = "ferry_instance" if regular else "bring_home_instance"
        job = generate(A, va, con)
        # Explicit flag and job type identify the generated mission regardless of the display title.
        job["title"] = "Recovery fixture"
        insert_job(va, con, job)
    va.add_tx("PAC0002", "adjustment", 10_000, "Fixture credit")

    def sign_in(pid):
        client = A.app.test_client()
        with client.session_transaction() as session:
            session["pid"] = pid
        return client

    buyer, pilot = sign_in("PAC0002"), sign_in("PAC0003")

    def quote(**extra):
        return buyer.post("/api/shop/reposition/quote", json={"reg": TAIL, **extra})

    def buy(q, **extra):
        return buyer.post("/api/shop/reposition", json={"reg": TAIL, "quote": q["token"], **extra})

    def fresh_quote():
        response = quote()
        assert response.status_code == 200, response.json
        return response.json

    booking = {"mission_id": job["id"], "airframe": TAIL, "aircraft": "B738F",
               instance: job[instance]}

    assert quote(destination="KJFK").status_code == 403
    q = fresh_quote()
    withdrawal = q["withdrawn_mission"]
    assert withdrawal["kind"] == ("regular" if regular else "bring_home")
    assert (withdrawal["id"], withdrawal["from"], withdrawal["to"], q["to"]) == (job["id"], "KCVG", "KJFK", "KMIA")
    assert va.job_by_id(job["id"]) == (job, "open")
    assert job["id"] in {m["id"] for m in pilot.get("/api/jobs").json}
    assert buy(q).status_code == 400 and buy(q, withdraw_mission="PAC9999").status_code == 400
    assert va.job_by_id(job["id"]) == (job, "open")

    # A different job using the same board number invalidates the quote even if
    # its remaining mission data and creation timestamp are identical.
    with A.db() as con:
        con.execute("UPDATE jobs SET data=? WHERE id=?",
                    (json.dumps(dict(job, **{instance: "replacement"})), job["id"]))
    assert "Request a new quote" in buy(q, withdraw_mission=job["id"]).json["error"]
    with A.db() as con:
        con.execute("UPDATE jobs SET data=? WHERE id=?", (json.dumps(dict(job, briefing="Changed")), job["id"]))
    assert "Request a new quote" in buy(q, withdraw_mission=job["id"]).json["error"]
    with A.db() as con:
        legacy = {key: value for key, value in job.items() if key not in (instance, "ferry_offer")}
        insert_job(va, con, legacy)
    assert fresh_quote()["withdrawn_mission"]["id"] == job["id"]
    with A.db() as con:
        insert_job(va, con, job, status="booked")
    assert "booked ferry mission" in quote().json["error"] and job["id"] in quote().json["error"]

    # Other fixed-aircraft assignments still block, including when a recovery
    # mission is also open for the same tail.
    with A.db() as con:
        insert_job(va, con, job)
        other = dict(job, id="PAC9999")
        insert_job(va, con, other)
    assert "multiple aircraft assignments" in quote().json["error"]
    with A.db() as con:
        frame = con.execute("SELECT * FROM airframes WHERE reg=?", (TAIL,)).fetchone()
        mx = heavy_check.ferry_job(frame, A.airport_obj, A.gc_distance_nm, A.FLEET, other["id"],
                                   job["expires"], va.FERRY_BONUS)
        insert_job(va, con, dict(mx, bring_home=True))
    assert "required maintenance ferry" in quote().json["error"]
    with A.db() as con:
        insert_job(va, con, dict(other, bring_home=True, contract=True))
    assert "contract commitment" in quote().json["error"]
    for protected in ("soc", "training", "tour", "rotation", "aog"):
        with A.db() as con:
            insert_job(va, con, dict(other, **{protected: True}))
        assert "protected aircraft assignment" in quote().json["error"]
    with A.db() as con:
        con.execute("DELETE FROM jobs WHERE id=?", (other["id"],))
        insert_job(va, con, job, pilot="PAC0003")
    assert "booked ferry mission" in quote().json["error"]
    with A.db() as con:
        insert_job(va, con, job)
        con.execute("INSERT INTO bookings(pilot_id,data,requested_at) VALUES (?,?,?)",
                    ("PAC0003", json.dumps({"mission": job}), time.time()))
    assert "booked ferry mission" in quote().json["error"]
    with A.db() as con:
        con.execute("DELETE FROM bookings WHERE pilot_id='PAC0003'")
        con.execute("INSERT INTO bookings(pilot_id,data,requested_at) VALUES (?,?,?)",
                    ("PAC0003", json.dumps({"airframe": TAIL, "mission": {
                        "id": "PAC0123", "origin": job["origin"], "destination": job["destination"]}}), time.time()))
    error = quote().json["error"]
    assert "active aircraft booking PAC0123 (KCVG to KJFK)" in error and "PAC0003" not in error
    with A.db() as con:
        dated = {"id": "SOC-internal-sector-id", "origin": job["origin"], "destination": job["destination"],
                 "soc": {"number": "PAC0456", "contract_id": "internal-contract-id"}}
        con.execute("UPDATE bookings SET data=? WHERE pilot_id='PAC0003'", (json.dumps({"airframe": TAIL, "mission": dated}),))
    error = quote().json["error"]
    assert "contract commitment PAC0456 (KCVG to KJFK)" in error and "internal-" not in error
    with A.db() as con:
        con.execute("DELETE FROM bookings WHERE pilot_id='PAC0003'")
        con.execute("INSERT INTO aog_cases(reg,status) VALUES (?,'awaiting_parts')", (TAIL,))
    assert "open AOG case" in quote().json["error"]
    with A.db() as con:
        con.execute("DELETE FROM aog_cases WHERE reg=?", (TAIL,))
        con.execute("INSERT INTO maint(reg,asset_id,severity,status) SELECT reg,asset_id,'grounding','open' FROM airframes WHERE reg=?", (TAIL,))
    assert "grounding or overdue maintenance" in quote().json["error"]
    with A.db() as con:
        con.execute("DELETE FROM maint WHERE reg=?", (TAIL,))
        con.execute("INSERT INTO roles(pilot_id,role) VALUES ('PAC0002','fleet_mgr')")
    assert quote(destination="KJFK").status_code == 403
    with A.db() as con:
        con.execute("INSERT INTO roles(pilot_id,role) VALUES ('PAC0002','staff_observer')")
    assert quote(destination="KJFK").status_code == 403
    with A.db() as con:
        con.execute("UPDATE pilots SET staff=1 WHERE id='PAC0002'")
    assert quote(destination="KJFK").status_code == 200
    with A.db() as con:
        con.execute("UPDATE pilots SET staff=0 WHERE id='PAC0002'")

    q = fresh_quote()
    if regular:
        assert pilot.post("/api/booking", json={k: v for k, v in booking.items() if k != instance}).status_code == 409
    claim = pilot.post("/api/booking", json=booking)
    assert claim.status_code == 200, claim.json
    assert va.job_by_id(job["id"])[1] == "booked"
    assert quote().status_code == 400
    assert "Request a new quote" in buy(q, withdraw_mission=job["id"]).json["error"]
    assert pilot.delete("/api/booking").status_code == 200
    error = buy(q, withdraw_mission=job["id"]).json["error"]
    assert "Request a new quote" in error and job["id"] in error and "assignment" in error
    reopened, status = va.job_by_id(job["id"])
    assert status == "open" and reopened[instance] != job[instance]
    job = reopened
    booking[instance] = job[instance]

    q = fresh_quote()
    if not regular:
        # Simulate a signed quote issued by PR #181 before withdrawal types
        # were added. Its transaction and historical receipt remain compatible.
        original = shop._reposition_mission

        def old_withdrawal(*args):
            result = original(*args)
            del result["kind"]
            return result

        with patch.object(shop, "_reposition_mission", side_effect=old_withdrawal):
            q = fresh_quote()
        with A.app.app_context():
            signer = shop._quote_signer()
            signed = signer.loads(q["token"])
            del signed["withdrawal"]
            q["token"] = signer.dumps(signed)
    balance = va.balance("PAC0002")

    def fail_movement(con, *_args, **_kwargs):
        assert con.execute("SELECT status FROM jobs WHERE id=?", (job["id"],)).fetchone()[0] == "expired"
        raise ValueError("Injected movement failure")

    with patch.object(va, "apply_airframe_movement", side_effect=fail_movement):
        assert buy(q, withdraw_mission=job["id"]).status_code == 400
    assert va.job_by_id(job["id"]) == (job, "open") and va.balance("PAC0002") == balance
    with A.db() as con:
        assert not con.execute("SELECT 1 FROM system_flight_operations").fetchone()
        assert not con.execute("SELECT 1 FROM system_flights").fetchone()

    # Pause a real booking after planning. Allow an unassigned tail in this
    # request so the transactional board check is the one that rejects it.
    waiting, moved = Event(), Event()
    commit = A.commit_booking

    def delayed_commit(data, frame, rules, offer):
        waiting.set()
        assert moved.wait(12)
        return commit(data, frame, rules, offer)

    with A.db() as con:
        con.execute("UPDATE pilots SET staff=1 WHERE id='PAC0003'")
    assert pilot.post("/api/settings", json={"enforce_airframes": False}).status_code == 200
    with patch.object(A, "commit_booking", delayed_commit), ThreadPoolExecutor(1) as pool:
        stale = pool.submit(pilot.post, "/api/booking", json=dict(booking, airframe=None))
        try:
            assert waiting.wait(12)
            paid = buy(q, withdraw_mission=job["id"])
            assert paid.status_code == 200, paid.json
        finally:
            moved.set()
        assert stale.result().status_code == 409
        assert "assignment changed" in stale.result().json["error"]

    assert va.job_by_id(job["id"]) == (job, "expired")
    assert job["id"] not in {m["id"] for m in pilot.get("/api/jobs").json}
    assert pilot.post("/api/booking", json=booking).status_code == 400
    assert buy(q).json == paid.json  # completed receipts replay even without a second acknowledgment
    assert paid.json["withdrawn_mission"] == q["withdrawn_mission"] and va.balance("PAC0002") == balance - q["cost"]
    with A.db() as con:
        op, = con.execute("SELECT * FROM system_flight_operations").fetchall()
        assert json.loads(op["quote_snapshot"])["withdrawn_mission"] == q["withdrawn_mission"]
        assert json.loads(op["receipt"]) == paid.json
        assert con.execute("SELECT COUNT(*) FROM system_flights").fetchone()[0] == 1
        assert not con.execute("SELECT 1 FROM bookings").fetchone()
        assert not con.execute("SELECT 1 FROM pireps").fetchone()
        next_job = generate(A, va, con)
        assert next_job["id"] != job["id"]
        assert next_job["origin"]["icao"] == "KMIA"
        # Simulate number reuse after the old offer window.
        insert_job(va, con, dict(next_job, id=job["id"]))
    assert pilot.post("/api/booking", json=booking).status_code == 409

    if regular:
        # An already-published legacy regular offer can actually be purchased,
        # without backfilling or regenerating its row at quote time.
        legacy = {key: value for key, value in next_job.items() if key not in (instance, "ferry_offer")}
        legacy["id"] = job["id"]
        with A.db() as con:
            insert_job(va, con, legacy)
            con.execute("UPDATE pilots SET staff=1 WHERE id='PAC0002'")
        q = quote(destination="KCVG").json
        assert q["withdrawn_mission"]["kind"] == "regular"
        assert va.job_by_id(legacy["id"]) == (legacy, "open")
        paid = buy(q, withdraw_mission=legacy["id"])
        assert paid.status_code == 200, paid.json
        assert va.job_by_id(legacy["id"]) == (legacy, "expired")


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
    if "--isolated-ferry" in sys.argv:
        import app

        exercise(app, regular="--regular" in sys.argv)
        print("Ferry mission eligibility, stale quotes and bookings, atomic withdrawal, and replay passed.")
    else:
        for args in ([], ["--regular"]):
            # Let the child release SQLite handles before cleaning up on Windows.
            with tempfile.TemporaryDirectory(prefix="pac-ferry-recovery-") as data:
                shutil.copy2(ROOT / "data" / "runways.json", data)
                subprocess.run([sys.executable, __file__, "--isolated-ferry", *args], check=True,
                               env=dict(os.environ, PAC_DATA_DIR=data, PAC_STAGING="1"))
