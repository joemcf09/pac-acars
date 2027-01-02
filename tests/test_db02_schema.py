"""DB-02 readiness, historical SQLite preservation and portable read contract."""
from contextlib import closing
from pathlib import Path
import sqlite3

import pytest

import database_schema
from database_reads import SQLITE_READS, read_projection
from tools.db02 import fixtures, lab


def test_fresh_and_reopened_logbook_with_unknown_history(tmp_path, monkeypatch):
    import app

    path = tmp_path / "fresh.sqlite"
    monkeypatch.setattr(app, "DB_PATH", path)
    client = app.app.test_client()
    assert client.get("/up").status_code == 503
    assert not path.exists()
    with closing(app.db()) as con, con:
        database_schema.require_ready_sqlite(con)
        con.execute("CREATE TABLE earlier_addon(id INTEGER PRIMARY KEY, payload BLOB)")
        con.execute("INSERT INTO earlier_addon VALUES (?,?)", (77, b"\x00\xff"))
        con.execute("INSERT INTO pireps(id,detail) VALUES (?,?)", (88001, '{"v":2,"unknown":{"retain":[1,null]}}'))
    assert client.get("/up").status_code == 200
    monkeypatch.setattr(app, "_MIGRATED", {})
    assert client.get("/up").status_code == 503
    with closing(app.db()) as con:
        assert tuple(con.execute("SELECT * FROM earlier_addon").fetchone()) == (77, b"\x00\xff")
        assert con.execute("SELECT detail FROM pireps WHERE id=88001").fetchone()[0] == '{"v":2,"unknown":{"retain":[1,null]}}'
    assert client.get("/up").status_code == 200


def test_future_sqlite_version_refuses_writes(tmp_path, monkeypatch):
    import app

    path = tmp_path / "too-new.sqlite"
    monkeypatch.setattr(app, "DB_PATH", path)
    with closing(sqlite3.connect(path)) as con, con:
        con.execute("CREATE TABLE soc_schema(version INTEGER PRIMARY KEY)")
        con.execute("INSERT INTO soc_schema VALUES(999)")
    with pytest.raises(sqlite3.DatabaseError, match="Unsupported PAC schema version"):
        app.db()
    with closing(sqlite3.connect(path)) as con:
        assert con.execute("SELECT name FROM sqlite_schema WHERE type='table'").fetchall() == [("soc_schema",)]
    assert app.app.test_client().get("/up").status_code == 503


def test_prepare_failure_rolls_back_and_incomplete_database_is_not_ready(tmp_path, monkeypatch):
    import app

    path = tmp_path / "incomplete.sqlite"
    monkeypatch.setattr(app, "DB_PATH", path)
    original = database_schema.require_ready_sqlite

    def failed(con):
        original(con)
        raise sqlite3.DatabaseError("synthetic validation failure")

    with monkeypatch.context() as local:
        local.setattr(database_schema, "require_ready_sqlite", failed)
        with pytest.raises(sqlite3.DatabaseError, match="synthetic validation failure"):
            app.db()
    with closing(sqlite3.connect(path)) as con:
        assert not con.execute("SELECT name FROM sqlite_schema WHERE type='table'").fetchall()
    assert app.app.test_client().get("/up").status_code == 503
    with closing(app.db()):
        pass
    assert app.app.test_client().get("/up").status_code == 200


def test_sqlite_portable_reads_and_manifest_are_populated(tmp_path):
    path = tmp_path / "read.sqlite"
    fixtures.create_sqlite(path)
    with closing(sqlite3.connect(path)) as con:
        report = {name: read_projection(con, "sqlite", name, fixtures.PARAMETERS) for name in SQLITE_READS}
    assert all(report.values())
    assert report["pilot_dashboard"][0]["flights_filed"] == 2
    assert report["fleet"][0]["committed"] == 1
    assert report["manifest"] == [{"pilot_id": fixtures.PILOT, "net_freight_lbs": 101.125, "uld_tare_lbs": 13.375}]
    assert report["cargo_revenue"][0]["cargo_revenue_cents"] == 12345
    assert report["operations_health"] == [{"missions": 1, "urgent": 1, "jobs": 1}]
    assert [row["sector_id"] for row in report["planning"]] == ["sector-a", "sector-b"]
    assert len(lab.load_plan()["table"]) == 216
    assert (Path(__file__).parents[1] / "tools/db02/mariadb-v1-catalog.json").is_file()
    assert not lab.supported("8.4.0 MySQL")
