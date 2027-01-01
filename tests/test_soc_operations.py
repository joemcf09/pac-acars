"""Exercise the existing booking, publication and release APIs with dated sectors."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import shutil
from threading import Barrier
import tempfile
import time
from unittest.mock import Mock, patch

from test_staff_schedules import json_ok, PASSWORD, URL


def setup(app, **rules):
    import auth
    import company

    staff = app.app.test_client()
    json_ok(staff.post("/api/auth/setup", json={"password": PASSWORD}))
    defaults = dict(enforce_airframes=False, enforce_pilot_location=False, enforce_ranks=False,
                    require_type_ratings=False, require_release_signature=False, cargo_orders_enabled=False)
    json_ok(staff.post("/api/settings", json=defaults | rules))
    with closing(app.db()) as con, con:
        for pid in ("PAC0002", "PAC0003", "PAC0004"):
            con.execute("INSERT INTO pilots(id,name,status,location) VALUES(?,?,'Active','KCVG')", (pid,pid))
        company.assign(con, "PAC0004", "staff_observer")
        frames = [r[0] for r in con.execute("SELECT reg FROM airframes WHERE type='B733F' ORDER BY reg LIMIT 3")]
        assert len(frames) >= 3
        for reg, airport in zip(frames, ("KCVG","KCVG","KCLT")):
            con.execute("UPDATE airframes SET status='Available',location=? WHERE reg=?", (airport,reg))
    clients = []
    for pid in ("PAC0002", "PAC0003", "PAC0004"):
        auth._set_password(pid, PASSWORD)
        client = app.app.test_client()
        json_ok(client.post("/api/auth/login", json=dict(pilot_id=pid,password=PASSWORD)))
        clients.append(client)
    return staff, *clients, frames


def publish(staff, day, *, aircraft="B733F", numbers=None):
    headers = {"X-Schedule-CSRF":json_ok(staff.get(URL+"/workspace"))["csrf"]}
    terms = dict(name="Through cargo", namespace="SOC", basis="utc", start=day.isoformat(),
                 end=None, validity="indefinite", customer="Test Cargo", aircraft_assignment="restricted",
                 numbers=numbers or {str(i):1702 for i in range(7)},
                 legs=[dict(origin="KCVG",destination="KCLT",departure="12:00",block=90,types=[aircraft],route="PAC1022"),
                       dict(origin="KCLT",destination="KCVG",departure="15:00",block=90,types=[aircraft])])
    draft = json_ok(staff.post(URL+"/drafts",json=dict(terms=terms),headers=headers),201)
    payload = dict(selection=[draft],effective=day.isoformat())
    preview = json_ok(staff.post(URL+"/publication-preview",json=payload,headers=headers))
    assert preview["token"], preview
    json_ok(staff.post(URL+"/publish",json=dict(payload,token=preview["token"]),headers=headers))
    return draft["id"], headers


def switch(staff, mode, status=200, *, source=None):
    if source is not None:
        import app
        # These scenarios test dated operations with a small source catalogue
        # whose actual migration and coverage are tested separately.
        with patch.object(app, "ROUTES", {key: app.ROUTES[key] for key in source}):
            return switch(staff, mode, status)
    endpoint = "/api/staff/scheduled-mode"
    response = json_ok(staff.get(endpoint))
    headers = {"X-Schedule-Mode-Confirmation":response["confirmation"] or ""}
    return json_ok(staff.post(endpoint,json=dict(mode=mode,confirmed=True,reason="Isolated acceptance",expected=response["mode"],
                                                 expected_at=response["changed_at"]),headers=headers),status)


def change_policy(staff, status=200, **body):
    endpoint = "/api/staff/scheduled-mode"
    response = json_ok(staff.get(endpoint))
    headers = {"X-Schedule-Mode-Confirmation":response["confirmation"] or ""}
    return json_ok(staff.post(endpoint,json=body,headers=headers),status)


def exercise(app, data, clock):
    staff, first, second, observer, frames = setup(app)
    assert json_ok(staff.get("/api/staff/scheduled-mode"))["mode"] == "legacy"
    assert json_ok(observer.get("/api/staff/scheduled-mode"))["confirmation"] is None
    assert observer.post("/api/staff/scheduled-mode",json=dict(mode="soc",confirmed=True)).status_code == 403
    switch(staff, "soc", 409)
    assert json_ok(first.get("/api/scheduled-network"))["flights"] == []
    day = datetime.now(timezone.utc).date() + timedelta(days=1)
    service, headers = publish(staff, day)
    departure = datetime.combine(day, datetime.min.time(), timezone.utc).timestamp()+12*3600
    clock.time.return_value = departure-20*3600
    assert json_ok(first.get("/api/bootstrap"))["scheduled_mode"] == "legacy"
    with closing(app.db()) as con:
        previous_sectors = [tuple(r) for r in con.execute("SELECT * FROM soc_sector WHERE service=? ORDER BY id", (service,))]
    migration_endpoint = URL + "/legacy-migration"
    migration = json_ok(staff.post(migration_endpoint, headers=headers, json={"action": "preview"}))
    (linked,) = [row for row in migration["rows"] if row["route"] == "PAC1022"]
    assert linked["status"] == "linked_advanced" and linked["covered"] and linked["services"] == [service]
    json_ok(staff.post(migration_endpoint, headers=headers, json={"action": "apply", "token": migration["token"]}))
    with closing(app.db()) as con:
        assert not con.execute("SELECT 1 FROM soc_legacy_migration WHERE source='PAC1022'").fetchone()
        assert [tuple(r) for r in con.execute("SELECT * FROM soc_sector WHERE service=? ORDER BY id", (service,))] == previous_sectors
    legacy = json_ok(staff.post("/api/booking",json=dict(mission_id="PAC1022",aircraft="B733F",airframe=frames[0])))
    assert switch(staff,"soc", source=("PAC1022",))["mode"] == "soc"
    assert json_ok(staff.get("/api/dispatch"))["flight"] == legacy["flight_number"]
    assert not json_ok(first.get(f"/api/scheduled-network?date={day.isoformat()}&origin=KCVG"))["flights"]
    json_ok(staff.delete("/api/booking",json=dict(requested_at=legacy["requested_at"])))
    assert not any(r["id"] == "PAC1022" for r in json_ok(first.get("/api/bootstrap"))["routes"])
    assert first.post("/api/booking",json=dict(mission_id="PAC1022",aircraft="B733F",airframe=frames[0])).status_code >= 400
    date = day.isoformat()
    network = "/api/scheduled-network"
    flights = json_ok(first.get(f"{network}?date={date}&origin=KCVG"))["flights"]
    assert len(flights) == 1
    mission = flights[0]
    sector = mission["soc"]
    key = sector["id"]
    assert sector["number"] == "SOC1702" and sector["leg_count"] == 2 and mission["bookable"]
    assert sector["customer"] == "Test Cargo" and sector["legacy_route"] == "PAC1022"
    assert not json_ok(first.get(f"{network}?date={date}&aircraft=B738F"))["flights"]
    future = (day+timedelta(days=6)).isoformat()
    assert all(not m["bookable"] for m in json_ok(first.get(f"{network}?date={future}"))["flights"])
    body = dict(mission_id=mission["id"],aircraft="B733F",soc_revision=sector["rev"])
    assert first.post("/api/booking",json=dict(body,soc_revision=999,airframe=frames[0])).status_code == 409
    assert first.post("/api/booking",json=dict(body,airframe=frames[2])).status_code >= 400
    barrier = Barrier(2)

    def book(client, tail):
        barrier.wait()
        return client.post("/api/booking",json=dict(body,airframe=tail))

    with ThreadPoolExecutor(2) as pool:
        attempts = [pool.submit(book, client, tail) for client,tail in zip((first,second),frames)]
        results = [f.result() for f in attempts]
    winner, loser = ((first,second) if results[0].status_code == 200 else (second,first))
    assert sum(r.status_code == 200 for r in results) == 1, [r.get_json() for r in results]
    booking = next(r.get_json() for r in results if r.status_code == 200)
    assert booking["flight_number"] == "SOC1702" and booking["mission"]["soc"] == sector
    assert json_ok(winner.get("/api/dispatch"))["paper"]["soc"]["id"] == key
    assert json_ok(winner.get("/api/acars/app/hello"))["booking"]["mission"]["soc"]["id"] == key
    assert loser.get(f"{network}/sector/{key}").status_code == 404

    current = json_ok(staff.get(URL+"/service/"+service))
    terms = current["revisions"][0]["terms"]
    terms["legs"][0]["departure"] = "11:45"
    edited = json_ok(staff.post(URL+"/edits",json=dict(terms=terms,selection=[dict(id=service,version=current["version"])]),
                               headers=headers))["schedules"][0]
    preview = json_ok(staff.post(URL+"/publication-preview",json=dict(selection=[edited],effective=date),headers=headers))
    assert not preview["token"] and preview["counts"]["protected"] > 0

    switch(staff,"legacy")
    unused = next(reg for reg in frames[:2] if reg != booking["airframe"])
    rejected = loser.post("/api/booking",json=dict(mission_id="PAC1022",aircraft="B733F",airframe=unused))
    assert "dated booking still holds" in rejected.get_json()["error"], rejected.get_json()
    assert json_ok(winner.get("/api/acars/app/hello"))["booking"]["requested_at"] == booking["requested_at"]
    with closing(app.db()) as con, closing(app.sqlite3.connect(data/"soc-backup.db")) as restored:
        con.backup(restored)
        restored.row_factory = app.sqlite3.Row
        app.prepare_database(restored)
        assert app.dated.mode(restored)["mode"] == "legacy"
        assert restored.execute("SELECT 1 FROM soc_sector WHERE id=?", (key,)).fetchone()
        assert restored.execute("SELECT 1 FROM bookings WHERE requested_at=?", (booking["requested_at"],)).fetchone()

    start = dict(requested_at=booking["requested_at"],source="MSFS")
    assert "can start tracking from" in json_ok(winner.post("/api/acars/app/start",json=start),409)["error"]
    clock.time.return_value = sector["dep"]-10*3600
    json_ok(winner.post("/api/acars/app/start",json=start))
    pilot = "PAC0002" if winner is first else "PAC0003"
    checkpoint_url = "/api/acars/app/checkpoint"
    checkpoint = dict(requested_at=booking["requested_at"], record=dict(phase="CRUISE", oooi=dict(out=clock.time())))
    db = app.db
    started = app.load_booking(pilot).get("soc_started_at")

    def short_wait_for_fixture():
        con = db()
        con.execute("PRAGMA busy_timeout=60")
        return con

    with closing(db()) as blocker, patch.object(app, "db", short_wait_for_fixture):
        blocker.execute("BEGIN")
        blocker.execute("SELECT count(*) FROM bookings").fetchone()
        try:
            response = winner.post(checkpoint_url, json=checkpoint)
            assert json_ok(response, 503)["state"] == "database_busy"
            assert winner.get(checkpoint_url).status_code == 404
            assert app.load_booking(pilot).get("soc_started_at") == started
        finally:
            blocker.rollback()
    json_ok(winner.post(checkpoint_url, json=checkpoint))
    assert app.load_booking(pilot)["soc_started_at"] == checkpoint["record"]["oooi"]["out"]
    clock.time.return_value = sector["dep"]+12*3600+5
    app.maintain_dated_bookings()
    assert json_ok(winner.get(checkpoint_url))["record"]["phase"] == "CRUISE"

    assert app.schedules.maintain_timetable(app.db,clock.time)
    switch(staff,"soc", source=("PAC1022",))
    from flightgen import fly
    from tracker import FlightRecorder
    recorder = FlightRecorder(booking)
    runways = app.analysis.runways(app.RESOURCE_DATA)
    for sample in fly("KCVG",runways["KCVG"][0][0],"KCLT",runways["KCLT"][0][0],t0=sector["dep"]-10*3600):
        recorder.update(sample)
    app.SESSIONS[pilot]["recorder"] = FlightRecorder.from_export(booking,recorder.export())
    campaigns = "/api/staff/cargo-campaigns"
    campaign = json_ok(staff.post(campaigns, json=dict(
        title="Human through lift", start_date=day.isoformat(), end_date=(day + timedelta(days=2)).isoformat(),
        target_lbs=1, destinations=["KCLT"],
        rules=dict(origins=["KCVG"], aircraft=["B733F"], operations=["Scheduled"], min_cargo_lbs=1))),201)["id"]
    json_ok(staff.post(f"{campaigns}/{campaign}", json={"action":"publish"}))
    report = json_ok(winner.post("/api/pirep",json={}))
    assert report["soc"]["id"] == key and report["flight_number"] == "SOC1702"
    assert winner.post("/api/pirep",json={}).status_code >= 400
    if report["review_status"] == "Pending":
        assert json_ok(winner.get(f"{network}/continuation/{report['id']}"))["flight"] is None
        json_ok(staff.post(f"/api/staff/reviews/{report['id']}",json=dict(action="accept",note="Verified synthetic flight")))
    stats = json_ok(staff.get(f"{campaigns}/{campaign}/analytics"))
    assert stats["summary"]["flights"] == 1 and stats["summary"]["cargo_lbs"] == report["payload_lbs"] > 0
    assert [row["id"] for row in stats["contributors"]] == [pilot]
    onward = json_ok(winner.get(f"{network}/continuation/{report['id']}"))["flight"]
    assert onward and onward["soc"]["id"] == f"{service}:{date}:2"
    assert json_ok(loser.get(f"{network}/continuation/{report['id']}"))["flight"] is None
    with closing(app.db()) as con:
        filed = con.execute("SELECT mission_id,detail FROM pireps WHERE id=?", (report["id"],)).fetchone()
        assert filed["mission_id"] == mission["id"] and json.loads(filed["detail"])["soc"] == sector
        assert json.loads(filed["detail"])["oooi"]["out"] < sector["dep"]
        assert con.execute("SELECT COUNT(*) FROM pirep_effects WHERE pirep_id=?", (report["id"],)).fetchone()[0] == 1
        assert con.execute("SELECT location FROM airframes WHERE reg=?", (booking["airframe"],)).fetchone()[0] == "KCLT"

    next_day = (day+timedelta(days=1)).isoformat()
    available = json_ok(loser.get(f"{network}?date={next_day}&origin=KCVG"))["flights"][0]
    held = json_ok(loser.post("/api/booking",json=dict(mission_id=available["id"],
                     soc_revision=available["soc"]["rev"],aircraft="B733F",airframe=unused)))
    clock.time.return_value = held["mission"]["soc"]["dep"]+12*3600+5
    app.maintain_dated_bookings()
    assert json_ok(loser.get("/api/acars/app/hello"))["booking"] is None
    with closing(app.db()) as con, con:
        assert con.execute("SELECT status FROM airframes WHERE reg=?", (unused,)).fetchone()[0] == "Available"
        later = sector["dep"] + 45*86400
        con.execute("BEGIN IMMEDIATE")
        assert app.dated.prune(con, later) > 0
        assert app.dated.prune(con, later) == 0
        assert con.execute("SELECT id FROM soc_sector WHERE id=?", (key,)).fetchone()
        assert con.execute("SELECT SUM(sectors) FROM soc_retention").fetchone()[0] > 0
    print("ok discovery, cutover, rollback, concurrent claim, revision protection, checkpoint, PIREP, expiration and bounded cleanup")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="pac-soc-operations-") as home:
        data = Path(home)
        os.environ["PAC_DATA_DIR"] = home
        shutil.copy2(Path(__file__).resolve().parents[1]/"data/runways.json",data)
        import app
        clock = Mock(wraps=time)
        clock.time.return_value = time.time()
        with patch.object(app,"time",clock):
            exercise(app,data,clock)
