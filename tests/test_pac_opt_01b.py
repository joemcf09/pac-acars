"""Cross-process contention, safe overload responses and offline WAL recovery."""
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import io
import sqlite3
import subprocess
import sys
import time

import pytest

PASSWORD = "Synthetic database concurrency 01B"


def administrator(app):
    owner = app.app.test_client()
    credentials = {"pilot_id": "PAC0001", "password": PASSWORD}
    if owner.get("/api/auth/me").get_json()["setup_needed"]:
        assert owner.post("/api/auth/setup", json=credentials).status_code == 200
    else:
        assert owner.post("/api/auth/login", json=credentials).status_code == 200
    return owner


@contextmanager
def separate_lock(path, begin):
    code = """import sqlite3, sys
with sqlite3.connect(sys.argv[1]) as con:
    con.execute(sys.argv[2])
    con.execute('SELECT COUNT(*) FROM pilots').fetchone()
    print('ready', flush=True)
    sys.stdin.readline()
    con.rollback()
"""
    with subprocess.Popen([sys.executable, "-c", code, str(path), begin],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as child:
        try:
            assert child.stdout.readline().strip() == "ready"
            yield
        finally:
            child.communicate("\n", timeout=8)
            assert child.returncode == 0


def test_delete_commit_contention_rolls_back_and_otto_retries_cleanly():
    import app
    import otto
    from otto_fixtures import dispatch_body, policy, stock, submit

    owner = administrator(app)
    now = int(time.time())
    frame = stock(app, 1, now=now)[0]
    confirmation = policy(owner, True, 5)
    departure = datetime.fromtimestamp(now+900, timezone.utc).isoformat()
    flight, _, _ = submit(owner, confirmation, dispatch_body("PAC7001", frame, departure=departure))
    assert otto.advance(app.db, app.app.logger, clock=lambda: now+900) == (1, 0)
    with closing(app.db()) as con:
        due = con.execute("SELECT in_at FROM otto_flights WHERE id=?", (flight,)).fetchone()[0]

    with separate_lock(app.DB_PATH, "BEGIN"):
        metrics = {}
        assert otto.advance(app.db, app.app.logger, clock=lambda: due+120, metrics=metrics) == (0, 0)
        assert metrics["busy_phase"] == "commit"
        assert metrics["commit_ms"] >= 400
        with closing(app.db()) as con:
            record = con.execute("SELECT status,attempts,issue FROM otto_flights WHERE id=?", (flight,)).fetchone()
            assert tuple(record) == ("Enroute", 0, None)
            assert con.execute("SELECT COUNT(*) FROM otto_audit WHERE flight_id=? AND event='completed'", (flight,)).fetchone()[0] == 0
            assert con.execute("SELECT reserved_booking_key FROM cargo_shipments WHERE id=?", (frame[1],)).fetchone()[0] == "OTTO:" + flight

    assert otto.advance(app.db, app.app.logger, clock=lambda: due+120) == (2, 0)
    assert otto.advance(app.db, app.app.logger, clock=lambda: due+120) == (0, 0)
    with closing(app.db()) as con:
        assert con.execute("SELECT COUNT(*) FROM otto_audit WHERE flight_id=? AND event='completed'", (flight,)).fetchone()[0] == 1
        assert con.execute("SELECT COUNT(*) FROM mx_movements WHERE flight_id=?", (flight,)).fetchone()[0] == 1
        assert con.execute("SELECT reserved_booking_key FROM cargo_shipments WHERE id=?", (frame[1],)).fetchone()[0] is None


def test_idle_maintenance_checks_do_not_require_the_writer():
    import app
    import cargo_programs

    app.db().close()
    with separate_lock(app.DB_PATH, "BEGIN IMMEDIATE"):
        assert app.maintain_dated_bookings()
        assert cargo_programs.maintain(app.db, app.va.add_tx, app.app.logger)


def test_read_contention_is_reported_without_claiming_write_success():
    import app

    error = sqlite3.OperationalError("database is locked")
    error.sqlite_errorcode = sqlite3.SQLITE_BUSY
    with app.app.test_request_context("/api/pilot/dashboard", method="GET"):
        body, status, headers = app.api_error(error)
        assert status == 503 and headers["Retry-After"] == "1"
        assert body.get_json()["state"] == "database_busy"
    with app.app.test_request_context("/api/pirep", method="POST"):
        _, status = app.api_error(error)
        assert status == 500


def test_wal_restore_guard_and_self_contained_capture(tmp_path):
    import app
    from deploy import recovery

    owner = administrator(app)
    # Only one SQLite writer uses this disposable fixture. The operator command
    # requires a patched runtime for enabling WAL on a shared logbook.
    with closing(app.db()) as con:
        assert con.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
    try:
        response = owner.post("/api/staff/backup/restore", data={"backup": (io.BytesIO(b"synthetic"), "backup.zip")})
        assert response.status_code == 409 and "offline" in response.get_json()["error"]
        archive = tmp_path / "recovery.zip"
        recovery.capture(app.DATA, archive)
        restored = tmp_path / "restored"
        recovery.restore(archive, restored)
        with closing(sqlite3.connect(restored / "logbook.db")) as con:
            assert con.execute("PRAGMA journal_mode").fetchone()[0] == "delete"
            assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert recovery.database_evidence(restored / "logbook.db") == recovery.database_evidence(app.DB_PATH)
    finally:
        with closing(app.db()) as con:
            assert con.execute("PRAGMA journal_mode=DELETE").fetchone()[0] == "delete"


def test_recovery_includes_committed_wal_pages_after_process_exit(tmp_path):
    from deploy import recovery

    source = tmp_path / "source"
    source.mkdir()
    database = source / "logbook.db"
    code = """import os, sqlite3, sys
con = sqlite3.connect(sys.argv[1])
assert con.execute('PRAGMA journal_mode=WAL').fetchone()[0] == 'wal'
con.execute('PRAGMA wal_autocheckpoint=0')
con.execute('CREATE TABLE retained(id INTEGER PRIMARY KEY)')
con.execute('INSERT INTO retained VALUES (19)')
con.commit()
os._exit(0)
"""
    subprocess.run([sys.executable, "-c", code, str(database)], check=True)
    assert (source / "logbook.db-wal").stat().st_size > 0
    archive = tmp_path / "verified.zip"
    recovery.capture(source, archive)
    restored = tmp_path / "restored"
    recovery.restore(archive, restored)
    with closing(sqlite3.connect(restored / "logbook.db")) as con:
        assert con.execute("PRAGMA journal_mode").fetchone()[0] == "delete"
        assert con.execute("SELECT id FROM retained").fetchall() == [(19,)]
    assert not (restored / "logbook.db-wal").exists()


def test_wal_cli_requires_fixed_runtime(tmp_path, monkeypatch):
    from deploy import recovery

    path = tmp_path / "logbook.db"
    with closing(sqlite3.connect(path)) as con, con:
        con.execute("CREATE TABLE retained(id)")
    assert recovery.wal_runtime_supported((3, 51, 3))
    assert recovery.wal_runtime_supported((3, 50, 7))
    assert recovery.wal_runtime_supported((3, 44, 6))
    monkeypatch.setattr(sqlite3, "sqlite_version_info", (3, 51, 2))
    with pytest.raises(ValueError, match="WAL reset fix"):
        recovery.set_logbook_journal(path, "wal")
    with closing(sqlite3.connect(path)) as con:
        assert con.execute("PRAGMA journal_mode").fetchone()[0] == "delete"
