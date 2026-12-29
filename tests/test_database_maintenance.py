from contextlib import closing
import sqlite3
from threading import Event
import time

import pytest

import database_maintenance as maintenance
from database_maintenance_api import ACTIONS, BASE
import database_compaction as offline
from maintenance_lock import Busy, hold
from test_diagnostic_backups import clients
from test_pirep_telemetry import ORIGINAL


def confirm(client, action, **fields):
    report = client.get(BASE)
    assert report.status_code == 200, report.json
    return client.post(BASE, json={"action": action, "confirm": ACTIONS[action], **fields},
                       headers={"X-Maintenance-Confirmation": report.json["confirmation"]})


def wait_for(client, kind, state):
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        report = client.get(BASE).json
        current = report["jobs"][kind]
        if current and current["state"] == state:
            return report
        if current and current["state"] in ("failed", "interrupted"):
            pytest.fail(str(current))
        time.sleep(.025)
    pytest.fail(f"{kind} did not reach {state}: {current}")


def test_authorization_confirmation_and_existing_restore_policy(tmp_path, monkeypatch):
    import app as A

    owner, admin, ceo, fleet, pilot, observer = clients(A, tmp_path, monkeypatch)
    assert A.app.test_client().get(BASE).status_code == 401
    for client in (fleet, pilot, observer):
        assert client.get(BASE).status_code == 403
    for client in (admin, ceo):
        assert client.get(BASE).status_code == 200
        assert client.post("/api/staff/backup/restore").status_code == 403
        assert client.post(BASE, json={"action": "backup", "confirm": "BACK UP"}).status_code == 403
    token = admin.get(BASE).json["confirmation"]
    assert admin.post(BASE, json={"action": "backup", "confirm": "BACK UP"},
                      headers={"Origin": "https://other.invalid", "X-Maintenance-Confirmation": token}).status_code == 403
    assert ceo.post(BASE, json={"action": "backup", "confirm": "BACK UP"},
                    headers={"X-Maintenance-Confirmation": token}).status_code == 403
    assert confirm(admin, "start").status_code == 409
    assert owner.post("/api/staff/backup/restore").status_code == 400


def test_preview_backup_pause_resume_and_concurrent_writes(tmp_path, monkeypatch):
    import app as A

    owner, admin, ceo, *_ = clients(A, tmp_path, monkeypatch)
    with closing(A.db()) as con, con:
        con.execute("PRAGMA journal_mode=WAL")
        con.executemany("INSERT INTO pireps(detail,score,pilot_id) VALUES(?,97,'PAC0001')",
                        [(ORIGINAL,)] * 9 + [('{"track":[NaN]}',)])
    assert confirm(ceo, "analyze").status_code == 202
    assert wait_for(ceo, "analyze", "complete")["jobs"]["analyze"]["details"]["processed"] == 10
    assert confirm(admin, "preview").status_code == 202
    preview = wait_for(admin, "preview", "complete")
    assert preview["jobs"]["preview"]["details"]["candidates"] == 9
    assert preview["jobs"]["preview"]["details"]["skipped"] == 1
    assert preview["migration"]["separated"] == 0
    assert confirm(admin, "backup").status_code == 202
    assert wait_for(admin, "backup", "complete")["verified_at"]
    entered, release = Event(), Event()
    step = maintenance.engine.step

    def batch(*args, **kwargs):
        result = step(*args, **kwargs)
        entered.set()
        assert release.wait(10)
        return result

    monkeypatch.setattr(maintenance.engine, "step", batch)
    assert confirm(ceo, "start").status_code == 202
    try:
        assert entered.wait(10)
        assert confirm(admin, "backup").status_code == 409
        assert owner.post("/api/staff/backup/restore", data={"backup": (None, "")}).status_code == 409
        started = admin.get(BASE).json["jobs"]["migration"]["started"]
        assert confirm(admin, "pause", started=started).status_code == 202
        with closing(A.db()) as con, con:
            con.execute("INSERT INTO wallet(kind,amount,pilot_id) VALUES('base_pay',14.25,'PAC0001')")
            con.execute("UPDATE pireps SET score=99 WHERE id=1")
    finally:
        release.set()
    paused = wait_for(admin, "migration", "paused")
    assert paused["migration"]["processed"] == 4
    monkeypatch.setattr(maintenance.engine, "step", step)
    assert confirm(admin, "resume").status_code == 202
    result = wait_for(admin, "migration", "complete")
    assert result["migration"]["processed"] == 10
    assert result["migration"]["moved"] == 9
    assert result["skipped"] == [{"pirep_id": 10, "reason": "Malformed or unsupported legacy detail"}]
    assert [item["event"] for item in result["history"]].count("pausing") == 1
    with closing(A.db()) as con:
        assert con.execute("SELECT score FROM pireps WHERE id=1").fetchone()[0] == 99
        assert con.execute("SELECT amount FROM wallet ORDER BY id DESC LIMIT 1").fetchone()[0] == 14.25

def test_offline_compaction_and_recovery(tmp_path, monkeypatch):
    import app as A

    _, admin, *_ = clients(A, tmp_path, monkeypatch)
    db = A.DB_PATH
    with closing(A.db()) as con, con:
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("CREATE TABLE space_fixture (id INTEGER PRIMARY KEY, payload BLOB)")
        con.execute("INSERT INTO space_fixture VALUES(1,randomblob(2000000)),(2,'old')")
        con.execute("DELETE FROM space_fixture WHERE id=1")
    assert confirm(admin, "backup").status_code == 202
    wait_for(admin, "backup", "complete")
    starts = time.time() + 5
    assert confirm(admin, "approve", starts=starts, ends=starts+1200).status_code == 202
    with hold(db, service=True, shared=True), pytest.raises(Busy, match="PAC service"):
        with hold(db, service=True):
            pytest.fail("An active PAC process must block offline maintenance")
    # A real website write after the approved backup must survive rollback.
    with closing(A.db()) as con, con:
        con.execute("UPDATE space_fixture SET payload='new' WHERE id=2")
    monkeypatch.setattr(time, "time", lambda real=time.time: real() + 10)
    with hold(db), closing(maintenance.control(db)) as control, closing(maintenance.connect(db)) as live:
        def fail(_con):
            raise maintenance.Rejected("Injected post-compaction verification failure")

        with monkeypatch.context() as patch:
            patch.setattr(maintenance, "check_integrity", fail)
            with pytest.raises(maintenance.Rejected, match="Injected"):
                offline.compact(control, live, db)
        with pytest.raises(Busy):
            maintenance.require_online(db)
        with closing(sqlite3.connect(db, timeout=.025)) as writer:
            with pytest.raises(sqlite3.OperationalError, match="locked"):
                writer.execute("INSERT INTO space_fixture VALUES(3,'writer')")
    with hold(db), closing(maintenance.control(db)) as control, closing(maintenance.connect(db)) as live:
        offline.recover(control, live, db)
        assert live.execute("SELECT payload FROM space_fixture").fetchone()[0] == "new"
        assert live.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert maintenance.job(control, "compaction")["state"] == "recovered"
    maintenance.require_online(db)
    starts = time.time() + 5
    assert confirm(admin, "approve", starts=starts, ends=starts+1200).status_code == 202
    monkeypatch.setattr(time, "time", lambda real=time.time: real() + 10)
    with hold(db), closing(maintenance.control(db)) as control, closing(maintenance.connect(db)) as live:
        result = offline.compact(control, live, db)
        assert result["after"] < result["before"]
        assert live.execute("SELECT payload FROM space_fixture").fetchone()[0] == "new"
    with closing(maintenance.control(db)) as control:
        assert maintenance.job(control, "compaction")["state"] == "complete"
