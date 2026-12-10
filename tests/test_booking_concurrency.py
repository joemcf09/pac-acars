"""Real booking and Shop endpoints contending for one tail in an isolated logbook."""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import shutil
import sys
import tempfile
from threading import Barrier, Event
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


def exercise(A):
    import va

    tail = "N738PC"
    home = "KCVG"
    destination = "KMIA"
    with A.db() as con:
        con.execute("UPDATE airframes SET location=?, status='Available' WHERE reg=?", (home, tail))
        for pid in ("PAC0001", "PAC0002"):
            con.execute("""INSERT INTO pilots (id,name,status,password_hash,location) VALUES (?,?,'Active','fixture',?)
                           ON CONFLICT(id) DO UPDATE SET password_hash='fixture',location=excluded.location""",
                        (pid, pid, home))
    va.add_tx("PAC0002", "adjustment", 10_000, "Fixture credit")

    def client(pid):
        c = A.app.test_client()
        with c.session_transaction() as session:
            session["pid"] = pid
        return c

    route = next(r for r in A.ROUTES.values() if r["origin"]["icao"] == home and "B738F" in r["aircraft"]
                 and r["destination"]["icao"] == destination)
    body = {"mission_id": route["id"], "aircraft": "B738F", "airframe": tail, "zone_ack": True}

    def book(pid):
        return client(pid).post("/api/booking", json=body)

    def snapshot():
        with A.db() as con:
            return (tuple(con.execute("SELECT location,status FROM airframes WHERE reg=?", (tail,)).fetchone()),
                    [r[0] for r in con.execute("SELECT pilot_id FROM bookings ORDER BY pilot_id")])

    commit = A.commit_booking
    ready = Barrier(2, timeout=12)

    def concurrent_commit(*args):
        ready.wait()
        return commit(*args)

    with patch.object(A, "commit_booking", concurrent_commit), ThreadPoolExecutor(2) as pool:
        replies = list(pool.map(book, ("PAC0001", "PAC0002")))
    assert sorted(r.status_code for r in replies) == [200, 409], [r.get_json() for r in replies]
    (where, status), holders = snapshot()
    assert (where, status) == (home, "Booked") and len(holders) == 1
    assert client(holders[0]).delete("/api/booking").status_code == 200
    assert snapshot() == ((home, "Available"), [])

    va.set_location("PAC0002", destination)
    buyer = client("PAC0002")

    def quote():
        r = buyer.post("/api/shop/reposition/quote", json={"reg": tail})
        assert r.status_code == 200, r.get_json()
        return r.get_json()

    def buy(q):
        return buyer.post("/api/shop/reposition", json={"reg": tail, "quote": q})

    q = quote()
    balance = va.balance("PAC0002")
    waiting, moved = Event(), Event()

    def delayed_commit(*args):
        waiting.set()
        assert moved.wait(timeout=12)
        return commit(*args)

    with patch.object(A, "commit_booking", delayed_commit), ThreadPoolExecutor(1) as pool:
        response = pool.submit(book, "PAC0001")
        assert waiting.wait(timeout=12)
        try:
            assert buy(q).status_code == 200
        finally:
            moved.set()
        assert response.result().status_code == 409
    assert snapshot() == ((destination, "Available"), [])
    assert va.balance("PAC0002") == balance - q["cost"]

    with A.db() as con:
        con.execute("UPDATE airframes SET location=? WHERE reg=?", (home, tail))
    q = quote()
    assert book("PAC0001").status_code == 200
    balance = va.balance("PAC0002")
    assert buy(q).status_code == 400
    assert va.balance("PAC0002") == balance
    assert snapshot() == ((home, "Booked"), ["PAC0001"])
    staff = client("PAC0001")
    r = staff.post("/api/staff/booking/release", json={"reg": tail})
    assert r.status_code == 200 and r.json["had_booking"], r.json
    assert snapshot() == ((home, "Available"), [])

    with patch.object(A, "persist_booking", side_effect=ValueError("Injected booking failure")):
        r = book("PAC0001")
    assert r.status_code == 409 and "Injected booking failure" in r.json["error"], r.json
    assert snapshot() == ((home, "Available"), [])


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
    with tempfile.TemporaryDirectory(prefix="pac-booking-race-") as data:
        os.environ.update(PAC_DATA_DIR=data, PAC_STAGING="1")
        shutil.copy2(ROOT / "data" / "runways.json", data)
        import app

        exercise(app)
        print("Concurrent bookings, relocation races, atomic cancellation and rollback passed.")
