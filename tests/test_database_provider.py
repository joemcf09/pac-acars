"""DB-01 operational connection behavior and the pilot dashboard's read path."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import os
from pathlib import Path
import sqlite3
import subprocess
import sys

import pytest

import database_provider


def settings(connection):
    return {
        name: connection.execute(f"PRAGMA {name}").fetchone()[0]
        for name in ("busy_timeout", "foreign_keys", "journal_mode", "synchronous", "wal_autocheckpoint")
    }


def test_native_sqlite_defaults_and_transaction_lifecycle(tmp_path):
    assert database_provider.BACKEND == "sqlite"
    path = tmp_path / "connection.db"
    with closing(database_provider.connect(path)) as connection, closing(sqlite3.connect(path)) as native:
        assert type(connection) is sqlite3.Connection
        assert connection.row_factory is sqlite3.Row
        assert settings(connection) == settings(native)
        assert connection.isolation_level == native.isolation_level
        if hasattr(native, "autocommit"):
            assert connection.autocommit == native.autocommit
        connection.execute("CREATE TABLE rows(id INTEGER PRIMARY KEY, value TEXT)")
        value = "Pilot's test ?"
        with connection:
            cursor = connection.execute("INSERT INTO rows(value) VALUES (?)", (value,))
            assert type(cursor) is sqlite3.Cursor
            assert cursor.lastrowid == cursor.rowcount == 1
            assert connection.in_transaction
            assert not native.execute("SELECT * FROM rows").fetchall()
        assert not connection.in_transaction
        row = connection.execute("SELECT id AS ID, value FROM rows WHERE value=:value", {"value": value}).fetchone()
        assert row[0] == row["id"] == 1
        assert dict(row) == {"ID": 1, "value": value}
        with pytest.raises(RuntimeError, match="rollback test"), connection:
            connection.execute("INSERT INTO rows(value) VALUES (?)", ("discarded",))
            raise RuntimeError("rollback test")
        assert native.execute("SELECT value FROM rows").fetchall() == [(value,)]
        with ThreadPoolExecutor(max_workers=1) as pool:
            with pytest.raises(sqlite3.ProgrammingError):
                pool.submit(connection.execute, "SELECT 1").result()
    with pytest.raises(sqlite3.ProgrammingError):
        connection.execute("SELECT 1")


def test_readonly_uri_never_creates_or_mutates(tmp_path):
    path = tmp_path / "pilot # café.db"
    with pytest.raises(sqlite3.OperationalError):
        database_provider.connect_readonly(path, timeout=2)
    assert not path.exists()
    with closing(database_provider.connect(path)) as connection:
        assert connection.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
        with connection:
            connection.execute("CREATE TABLE pilots(name TEXT)")
            connection.execute("INSERT INTO pilots VALUES (?)", ("O'Pilot",))
    with closing(database_provider.connect_readonly(path, timeout=2)) as read:
        assert settings(read)["busy_timeout"] == 2000
        assert settings(read)["journal_mode"] == "wal"
        assert read.execute("SELECT name FROM pilots").fetchone()["name"] == "O'Pilot"
        with pytest.raises(sqlite3.OperationalError) as failure:
            read.execute("DELETE FROM pilots")
        assert failure.value.sqlite_errorcode & 0xFF == sqlite3.SQLITE_READONLY


def test_relative_pac_data_directory_at_app_startup(tmp_path):
    relative = "relative # data"
    (tmp_path / relative).mkdir()
    root = Path(__file__).resolve().parents[1]
    code = """
from contextlib import closing
from pathlib import Path
import app

assert app.DB_PATH == Path('relative # data/logbook.db').resolve()
with closing(app.db()) as connection:
    assert Path(connection.execute('PRAGMA database_list').fetchone()[2]) == app.DB_PATH
    assert connection.execute('SELECT COUNT(*) FROM pilots').fetchone()[0] >= 1
assert app.app.test_client().get('/up').status_code == 200
"""
    result = subprocess.run([sys.executable, "-c", code], cwd=tmp_path, capture_output=True, text=True, timeout=30,
                            env=dict(os.environ, PAC_DATA_DIR=relative, PAC_PUBLIC="0", PAC_STAGING="1",
                                     PYTHONPATH=str(root)))
    assert result.returncode == 0, result.stdout + result.stderr


def test_app_closes_failed_preparation_and_prepares_replacement(tmp_path, monkeypatch):
    import app

    path = tmp_path / "logbook.db"
    monkeypatch.setattr(app, "DB_PATH", path)
    opened = []

    def prepare(connection, *, legacy_checkpoint):
        assert legacy_checkpoint == app.DATA / app.acars_checkpoints.LEGACY_NAME
        opened.append(connection)
        if len(opened) == 1:
            raise sqlite3.OperationalError("synthetic preparation failure")
        connection.execute("CREATE TABLE prepared(value TEXT)")

    monkeypatch.setattr(app, "prepare_database", prepare)
    with pytest.raises(sqlite3.OperationalError, match="synthetic preparation failure"):
        app.db()
    with pytest.raises(sqlite3.ProgrammingError):
        opened[0].execute("SELECT 1")
    assert path not in app._MIGRATED
    with closing(app.db()) as con:
        assert con.execute("SELECT * FROM prepared").fetchall() == []
    with closing(app.db()):
        assert len(opened) == 2
    replacement = tmp_path / "replacement.db"
    with closing(sqlite3.connect(replacement)) as con:
        con.execute("CREATE TABLE replacement(value TEXT)")
    replacement.replace(path)
    with closing(app.db()) as con:
        assert con.execute("SELECT * FROM replacement").fetchall() == []
        assert con.execute("SELECT * FROM prepared").fetchall() == []
    assert len(opened) == 3


def test_dashboard_uses_and_closes_the_auth_scoped_readonly_connection(monkeypatch):
    import app

    browser = app.app.test_client()
    opened = []
    read_original = database_provider.connect_readonly

    def read(path, *, timeout):
        assert path == app.DB_PATH and timeout == 2
        connection = read_original(path, timeout=timeout)
        opened.append(connection)
        return connection

    monkeypatch.setattr(database_provider, "connect_readonly", read)
    assert browser.get("/api/pilot/dashboard?pilot=PAC9999").status_code == 401
    assert not opened
    with closing(app.db()) as writer, writer:
        writer.execute("UPDATE pilots SET password_hash=? WHERE id=?", ("fixture", "PAC0001"))
    with browser.session_transaction() as session:
        session["pid"] = "PAC0001"
    response = browser.get("/api/pilot/dashboard?pilot=PAC9999")
    assert response.status_code == 200
    assert response.get_json()["pilot"]["id"] == "PAC0001"
    assert response.headers["Cache-Control"] == "private, no-store"
    assert len(opened) == 1
    with pytest.raises(sqlite3.ProgrammingError):
        opened[0].execute("SELECT 1")
