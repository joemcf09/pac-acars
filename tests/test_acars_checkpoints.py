"""Phase 0A checkpoint regression with two signed bookings and the real desktop resume path."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import io
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
if len(sys.argv) == 1:
    with tempfile.TemporaryDirectory(prefix="pac-checkpoints-") as directory:
        data = Path(directory)
        shutil.copyfile(ROOT / "data" / "runways.json", data / "runways.json")
        sys.exit(subprocess.run([sys.executable, __file__, "--isolated"], cwd=ROOT, env={
            **os.environ, "PAC_DATA_DIR": directory, "PAC_STAGING": "1", "PAC_PUBLIC": "0",
        }).returncode)

sys.path.insert(0, str(ROOT))
import analysis
import app as A
import auth
from flightgen import fly
from tracker import FlightRecorder

PASSWORD = "Synthetic-checkpoint-2026"
CHECKPOINT = "/api/acars/app/checkpoint"
HELLO = "/api/acars/app/hello"
START = "/api/acars/app/start"


def ok(response):
    assert response.status_code == 200, (response.status_code, response.json)
    return response.json


class Pilot:
    def __init__(self, pid):
        self.pid = pid
        self.web = A.app.test_client()
        self.desktop = A.app.test_client()
        login = {"pilot_id": pid, "password": PASSWORD}
        ok(self.web.post("/api/auth/login", json=login))
        token = ok(self.desktop.post("/api/auth/token", json=login))["token"]
        self.headers = {"Authorization": "Bearer " + token}

    def request(self, method, path, body=None, **kwargs):
        return self.desktop.open(path, method=method, json=body, headers=self.headers, **kwargs)

    def book_and_start(self, tail, *, start=True):
        booking = ok(self.web.post("/api/booking", json={
            "mission_id": "PAC1022", "aircraft": "B733F", "airframe": tail, "zone_ack": True,
        }))
        self.at = booking["requested_at"]
        ok(self.web.post("/api/dispatch/sign", json={"requested_at": self.at, "reviewed": True,
            "revision": A.releases.revision(booking), "notoc": True}))
        if start:
            self.start()
        return booking

    def start(self):
        ok(self.request("POST", START, {"requested_at": self.at, "source": "X-Plane"}))

    def save(self, record, **overrides):
        return self.request("POST", CHECKPOINT, {
            "record": record, "requested_at": self.at, "source": "X-Plane", **overrides,
        })

    def check(self, expected):
        response = self.request("GET", CHECKPOINT)
        meta = ok(self.request("GET", HELLO))["checkpoint"]
        if expected is None:
            assert response.status_code == 404 and meta is None
            return
        saved = ok(response)
        assert saved["record"] == expected
        assert meta == {k: saved[k] for k in ("flight", "phase", "saved_at", "source")}
        return saved


def records(booking, cruise_ft):
    recorder = FlightRecorder(booking)
    runways = analysis.runways(A.DATA)
    dep, arr = (booking["mission"][end]["icao"] for end in ("origin", "destination"))
    stages = iter((1600, 4400, 7200, 10000))
    target = next(stages)
    checkpoints = []
    for sample in fly(dep, runways[dep][0][0], arr, runways[arr][0][0], cruise_ft=cruise_ft):
        recorder.update(sample)
        if target and not sample.on_ground and sample.alt_ft > target:
            checkpoints.append(json.loads(json.dumps(recorder.export())))
            target = next(stages, None)
    assert len(checkpoints) == 4 and recorder.complete
    return checkpoints, recorder.export()


def verify_start_contention(pilot):
    db = A.db
    body = {"requested_at": pilot.at, "source": "X-Plane"}

    def short_wait_for_fixture():
        con = db()
        con.execute("PRAGMA busy_timeout=60")
        return con

    with closing(db()) as blocker, patch.object(A, "db", short_wait_for_fixture):
        for kind in ("BEGIN IMMEDIATE", "BEGIN"):
            blocker.execute(kind)
            blocker.execute("SELECT count(*) FROM bookings").fetchone()
            try:
                response = pilot.request("POST", START, body)
                assert response.status_code == 503 and response.json["state"] == "database_busy", response.json
                assert response.headers["Retry-After"] == "1"
            finally:
                blocker.rollback()
            assert not A.releases.started(A.load_booking(pilot.pid))
            assert not (A.SESSIONS.get(pilot.pid) or {}).get("remote")
    with patch.object(A, "hoppie_auto_send") as printer:
        # Ignore the first success as a client would after a dropped response.
        pilot.start()
        marker = A.load_booking(pilot.pid)["release_start"]
        remote = A.SESSIONS[pilot.pid]["remote"]
        pilot.start()
        assert A.load_booking(pilot.pid)["release_start"] == marker
        assert A.SESSIONS[pilot.pid]["remote"] is remote
        printer.assert_called_once()
        assert pilot.request("POST", START, body | {"requested_at": pilot.at - 1}).status_code == 409
    print("ok  real SQLite acquire and commit contention roll back; replay reuses the committed start")


def verify_checkpoint_contention(pilot, saved, update):
    db = A.db

    def short_wait_for_fixture():
        con = db()
        con.execute("PRAGMA busy_timeout=60")
        return con

    with closing(db()) as blocker, patch.object(A, "db", short_wait_for_fixture):
        for transaction in ("BEGIN IMMEDIATE", "BEGIN"):
            blocker.execute(transaction)
            blocker.execute("SELECT count(*) FROM acars_checkpoints").fetchone()
            try:
                response = pilot.save(update)
                assert response.status_code == 503 and response.json["state"] == "database_busy", response.json
                assert response.headers["Retry-After"] == "1"
                pilot.check(saved)
            finally:
                blocker.rollback()

    crashed = subprocess.run([sys.executable, __file__, "--interrupted-save"], text=True, capture_output=True,
                             input=json.dumps({"pilot": pilot.pid, "record": update}), timeout=35)
    assert crashed.returncode == 77, crashed.stderr
    pilot.check(saved)
    ok(pilot.save(update))
    pilot.check(update)
    print("ok  checkpoint contention and process exit preserve the last saved record and allow another save")


def interrupt_checkpoint_save():
    case = json.load(sys.stdin)
    pilot = Pilot(case["pilot"])
    pilot.at = A.load_booking(pilot.pid)["requested_at"]
    save = A.acars_checkpoints.save

    def exit_before_commit(*args, **kwargs):
        assert save(*args, **kwargs)
        os._exit(77)

    with patch.object(A.acars_checkpoints, "save", exit_before_commit):
        pilot.save(case["record"])
    raise AssertionError("The checkpoint never reached its write transaction.")


def verify_restart_and_web_resume(expected):
    # This fresh interpreter has no in-memory website session or local client save.
    import acars_client.client as client
    for pid, record in expected.items():
        pilot = Pilot(pid)
        saved = pilot.check(record)
        pilot.at = saved["requested_at"]
        ok(pilot.request("POST", "/api/acars/app/live", {"requested_at": pilot.at, "status": {"phase": saved["phase"]}}))
        assert ok(pilot.request("GET", HELLO))["remote"]["source"] == "X-Plane"

        def call_website(method, path, body=None, timeout=10):
            return ok(pilot.request(method, path, body))

        local_state = A.DATA / "fresh-desktop.pkl"
        with (patch.dict(client.state, {}, clear=True), patch.object(client, "STATE_PATH", local_state),
              patch.object(client, "server", call_website), patch.object(client, "reminder_release"),
              patch.object(client, "XPlaneSource"), patch.object(client, "TrackerThread") as tracker,
              patch.object(client, "load_config", return_value={}), patch.object(client, "save_config")):
            offered, status = client.start_tracking({"source": "X-Plane"})
            assert status == 409 and offered["saved"]["where"] == "PAC website"
            resumed, status = client.start_tracking({"source": "X-Plane", "resume": True})
            assert status == 200 and resumed["resumed"]
            tracker.return_value.start.assert_called_once()
            actual = client.state["rec"]
            assert actual.booking["requested_at"] == pilot.at
            assert actual.track == record["track"] and actual.start_t == record["start_t"]
            assert actual.messages[-1]["text"] == "ACARS RESUMED  SOURCE X-PLANE"
    print("ok  both checkpoints survive restart and resume through the existing desktop client")


def restore(admin, archive):
    with archive.open("rb") as f:
        ok(admin.post("/api/staff/backup/restore", data={"backup": (io.BytesIO(f.read()), archive.name)}))


def make_old_backup(new_backup, archive, legacy_payload, *, ambiguous=False):
    old_db = A.DATA / "old-db"
    with zipfile.ZipFile(new_backup) as current:
        old_db.write_bytes(current.read("logbook.db"))
    with closing(sqlite3.connect(old_db)) as con, con:
        for (name,) in con.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND name LIKE 'acars_checkpoint_%'").fetchall():
            con.execute(f"DROP TRIGGER {name}")
        con.execute("DROP TABLE acars_checkpoints")
        if ambiguous:
            con.execute("UPDATE bookings SET requested_at=?", (legacy_payload["requested_at"],))
        elif legacy_payload:
            # Attaching a new OFP can change the displayed flight number on the same booking.
            con.execute("UPDATE bookings SET data=json_set(data,'$.flight_number','PAC9999') WHERE requested_at=?",
                        (legacy_payload["requested_at"],))
    with zipfile.ZipFile(archive, "w") as backup:
        backup.write(old_db, "logbook.db")
        backup.writestr(A.BACKUP_MARK, "{}")
        if legacy_payload:
            backup.writestr("flight_checkpoint.json", json.dumps(legacy_payload))


def main():
    admin = A.app.test_client()
    ok(admin.post("/api/auth/setup", json={"password": PASSWORD}))
    with closing(A.db()) as con, con:
        for pid, tail in (("PAC0002", "N210PC"), ("PAC0003", "N310PC")):
            con.execute("""INSERT INTO pilots (id,name,hub,location,status,checkride,rank_override)
                VALUES (?,?,'KCVG','KCVG','Active','Waived','Senior Captain')""", (pid, pid))
            con.execute("INSERT INTO airframes (reg,type,location,status) VALUES (?,'B733F','KCVG','Available')", (tail,))
    for pid in ("PAC0002", "PAC0003"):
        auth._set_password(pid, PASSWORD)
    a, b = Pilot("PAC0002"), Pilot("PAC0003")
    ab, bb = a.book_and_start("N210PC"), b.book_and_start("N310PC", start=False)
    verify_start_contention(b)
    ar, completed = records(ab, 34000)
    br, _ = records(bb, 35000)
    a.check(None)
    ok(a.save({"complete": True}))
    a.check(None)
    ok(a.save(ar[0]))
    a.start()
    a.check(ar[0])
    b.check(None)
    assert A.app.test_client().get(CHECKPOINT).status_code == 401
    assert b.save(br[0], requested_at=a.at).status_code == 409
    ok(b.save(br[0], pilot_id=a.pid))
    b.check(br[0])
    a.check(ar[0])
    privacy = a.request("GET", CHECKPOINT).cache_control
    assert privacy.private and privacy.no_store
    print("ok  sequential saves and reads are scoped to the authenticated pilot and current booking")
    verify_checkpoint_contention(a, ar[0], ar[1])

    for index in range(1, 4):
        gate = threading.Barrier(2)

        def simultaneous(pilot, record):
            gate.wait(timeout=5)
            ok(pilot.save(record))

        with ThreadPoolExecutor(max_workers=2) as pool:
            writes = [pool.submit(simultaneous, a, ar[index]), pool.submit(simultaneous, b, br[index])]
            for write in writes:
                write.result()
        a.check(ar[index])
        b.check(br[index])
    print("ok  both records survive three concurrent saves")

    subprocess.run([sys.executable, __file__, "--restarted"], check=True, text=True,
                   input=json.dumps({a.pid: ar[-1], b.pid: br[-1]}), timeout=35)
    listed = {row["pilot_id"]: row["checkpoint"] for row in ok(admin.get("/api/staff/flight-ops"))["flights"]}
    assert listed[a.pid]["phase"] == ar[-1]["phase"] and listed[b.pid]["phase"] == br[-1]["phase"]
    assert set(listed[a.pid]) == {"phase", "saved_at", "source"}
    assert ok(admin.get(f"/api/staff/pilot-support/{b.pid}"))["acars"]["checkpoint"] == listed[b.pid]

    modern = A.DATA / "modern.zip"
    A.full_backup_zip(modern)
    snapshot = A.backup_data("checkpoint-test") / "logbook.db"
    with closing(sqlite3.connect(snapshot)) as con:
        assert con.execute("SELECT COUNT(*) FROM acars_checkpoints WHERE data IS NOT NULL").fetchone()[0] == 2

    for stop_path in ("/api/acars/app/abort", "/api/acars/stop"):
        ok(a.request("POST", stop_path, {}))
        a.check(None)
        b.check(br[-1])
        assert a.save(ar[-1]).status_code == 409
        a.start()
        ok(a.save(ar[-1]))
    handoff = ok(a.request("POST", "/api/acars/app/complete", {"record": completed, "requested_at": a.at}))
    assert handoff["draft"]
    a.check(None)
    b.check(br[-1])
    assert a.save(ar[-1]).status_code == 409

    old_at = a.at
    blocked = a.web.delete("/api/booking", json={"requested_at": a.at})
    assert blocked.status_code == 409 and "active or recoverable" in blocked.json["error"]
    ok(a.request("POST", "/api/acars/app/abort", {"requested_at": a.at}))
    ok(a.web.delete("/api/booking", json={"requested_at": a.at}))
    a.check(None)
    b.check(br[-1])
    a.book_and_start("N210PC")
    assert a.at != old_at and a.save(ar[-1], requested_at=old_at).status_code == 409
    a.check(None)
    ok(a.save(ar[0]))
    blocked = admin.post("/api/staff/booking/release", json={"pilot": a.pid, "requested_at": a.at})
    assert blocked.status_code == 409 and "active or recoverable" in blocked.json["error"]
    a.check(ar[0])
    ok(a.request("POST", "/api/acars/app/abort", {"requested_at": a.at}))
    ok(admin.post("/api/staff/booking/release", json={"pilot": a.pid, "requested_at": a.at}))
    a.check(None)
    b.check(br[-1])
    print("ok  cleanup and replacement booking leave the other pilot's checkpoint intact")

    restore(admin, modern)
    legacy = a.check(ar[-1])
    b.check(br[-1])
    old = A.DATA / "legacy.zip"
    make_old_backup(modern, old, legacy)
    restore(admin, old)
    a.at = legacy["requested_at"]
    a.check(ar[-1])
    b.check(None)
    original = (A.DATA / "flight_checkpoint.json").read_bytes()
    assert json.loads(original) == legacy
    ok(a.request("POST", "/api/acars/app/abort", {}))
    with closing(A.db()) as con:
        A.prepare_database(con, legacy_checkpoint=A.DATA / "flight_checkpoint.json")
    a.check(None)
    assert (A.DATA / "flight_checkpoint.json").read_bytes() == original

    without_file = A.DATA / "missing-legacy.zip"
    make_old_backup(modern, without_file, None)
    restore(admin, without_file)
    a.check(None)
    b.check(None)
    ambiguous = A.DATA / "ambiguous-legacy.zip"
    make_old_backup(modern, ambiguous, legacy, ambiguous=True)
    restore(admin, ambiguous)
    a.check(None)
    b.check(None)
    assert json.loads((A.DATA / "flight_checkpoint.json").read_bytes()) == legacy
    print("ok  both backup forms preserve data, import only an unambiguous legacy checkpoint and never reuse a stray file")

    restore(admin, modern)
    ok(admin.delete(f"/api/staff/pilots/{a.pid}", json={"confirm": a.pid}))
    with closing(A.db()) as con, con:
        assert A.acars_checkpoints.load(con, a.pid, a.at) is None
        assert not A.acars_checkpoints.save(con, a.pid, legacy)
    b.check(br[-1])
    print("ok  deleting the pilot also removes the checkpoint and blocks an in-flight save")


if sys.argv[-1] == "--restarted":
    verify_restart_and_web_resume(json.load(sys.stdin))
elif sys.argv[-1] == "--interrupted-save":
    interrupt_checkpoint_save()
else:
    main()
