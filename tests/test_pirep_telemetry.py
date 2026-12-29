from contextlib import closing
import json
import sqlite3

import pytest

import pirep_telemetry as telemetry
from tools.migrate_pirep_telemetry import begin, step, verified_backup
from tools.pirep_storage import inspect


# More significant figures than a binary float round trip can represent.
ORIGINAL = '{"v": 2, "events": [{"t": 0.123456789123456789123456789}], "track": [[40, -85, 36000]], "economics": {"aircraft_allocation": 200}}'


def test_migration_preserves_document_values_across_resume_and_rollback(tmp_path, monkeypatch):
    import app

    db = tmp_path / "upgrade.sqlite"
    monkeypatch.setattr(app, "DB_PATH", db)
    with closing(app.db()) as con, con:
        # Simulate a pre-FIN-03 schema using the real PAC preparation path.
        con.execute("DROP TRIGGER pirep_telemetry_cleanup")
        con.execute("DROP TABLE pirep_telemetry")
        con.execute("DROP TABLE pirep_telemetry_migration")
        con.executemany("INSERT INTO pireps(detail,score) VALUES(?,97)",
                        [(ORIGINAL,), (ORIGINAL,), ('{"v":2,"track":[NaN]}',)])
    with closing(app.db()) as con:
        app.prepare_database(con)
        assert con.execute("SELECT detail FROM pireps WHERE id=1").fetchone()[0] == ORIGINAL
        assert telemetry.status(con)["separated"] == 0
        backup = tmp_path / "before.sqlite"
        verified_backup(con, db, backup, db.stat().st_size)
        with closing(sqlite3.connect(backup)) as copy:
            assert copy.execute("SELECT detail FROM pireps WHERE id=1").fetchone()[0] == ORIGINAL
        begin(con, False)
        assert step(con, 1)
    with closing(app.db()) as con, closing(sqlite3.connect(db)) as writer, writer:
        # The running site can insert and settle flights between batches.
        doc = json.loads(ORIGINAL)
        payload = telemetry.split_filing(doc)
        new_id = writer.execute("INSERT INTO pireps(detail,score) VALUES(?,99)", (json.dumps(doc),)).lastrowid
        telemetry.store(writer, new_id, payload)
    client = app.app.test_client()
    assert client.post("/api/auth/setup", json={"password": "FixtureTelemetry2026"}).status_code == 200
    with closing(app.db()) as con:
        begin(con, False)
        assert telemetry.status(con)["last_id"] == 1
        while step(con, 1):
            pass
        state = telemetry.status(con)
        assert (state["state"], state["moved"], state["skipped"], state["separated"]) == ("complete", 2, 1, 3)
        core = json.loads(con.execute("SELECT detail FROM pireps WHERE id=1").fetchone()[0])
        assert "track" not in core and core["economics"]["aircraft_allocation"] == 200
        row = con.execute(f"SELECT p.detail,{telemetry.COLUMNS} FROM pireps p {telemetry.JOIN} WHERE p.id=1").fetchone()
        assert telemetry.full_detail(row) == json.loads(ORIGINAL)
        assert "0.123456789123456789123456789" in telemetry.unpack(row)
        assert inspect(con)["track_bytes"] == 3 * len("[[40, -85, 36000]]") - len("  ")
        assert client.get("/api/logbook/1").json["detail"] == json.loads(ORIGINAL)
        portable = tmp_path / "restored-backup.sqlite"
        app.portable_logbook_snapshot(portable)
        with closing(sqlite3.connect(portable)) as copy:
            copy.row_factory = sqlite3.Row
            saved = copy.execute(f"SELECT p.detail,{telemetry.COLUMNS} FROM pireps p {telemetry.JOIN} WHERE p.id=1").fetchone()
            assert telemetry.unpack(saved) == telemetry.unpack(row)
            assert telemetry.full_detail(saved) == json.loads(ORIGINAL)
        received = []

        def approach(profile, landing, distance):
            received.append((profile, landing))
            return {"points": profile} if profile else None

        import analysis
        monkeypatch.setattr(analysis, "approach_profile", approach)
        profile_doc = {"v": 2, "profile": [[40, -85, 1000, 7]], "landing_analysis": {"runway": "18"}}
        profile_payload = telemetry.split_filing(profile_doc)
        with con:
            profile_id = con.execute("INSERT INTO pireps(detail) VALUES(?)", (json.dumps(profile_doc),)).lastrowid
            telemetry.store(con, profile_id, profile_payload)
        assert client.get(f"/api/pireps/{profile_id}/approach").json["approach"]["points"] == [[40, -85, 1000, 7]]
        assert received == [([[40, -85, 1000, 7]], {"runway": "18"})]
        begin(con, True)
        assert step(con, 1, restore=True)
    with closing(app.db()) as con:
        begin(con, True)
        while step(con, 2, restore=True):
            pass
        assert telemetry.status(con)["separated"] == 0
        for key in (1, 2):
            detail, score = con.execute("SELECT detail,score FROM pireps WHERE id=?", (key,)).fetchone()
            assert telemetry.members(detail) == telemetry.members(ORIGINAL) and score == 97
        assert "NaN" in con.execute("SELECT detail FROM pireps WHERE id=3").fetchone()[0]

        with con:
            doc = {"track": [[1, 2, 3]]}
            payload = telemetry.split_filing(doc)
            record = con.execute("INSERT INTO pireps(detail) VALUES('{}')").lastrowid
            telemetry.store(con, record, payload)
            con.execute("DELETE FROM pireps WHERE id=?", (record,))
        assert telemetry.status(con)["separated"] == 0


def test_integrity_checks_and_unusual_new_data_stays_inline():
    encoded = telemetry.encode('{"track":[[40,-85,36000]]}')
    assert telemetry.decode(*encoded) == '{"track":[[40,-85,36000]]}'
    with pytest.raises(ValueError, match="integrity|Unreadable"):
        telemetry.decode(*encoded[:-1], encoded[-1] + b"extra")
    with pytest.raises(ValueError, match="Malformed"):
        telemetry.members('{1:2,"track":[[1,2,3]]}')
    data = {"track": [float("nan")]}
    assert telemetry.split_filing(data) is None and "track" in data
