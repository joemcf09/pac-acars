"""ADM-03B byte preservation, transaction boundaries and recovery."""

from contextlib import closing
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
from zipfile import ZipFile

import pytest

import pirep_documents as documents
import pirep_storage_audit as audit
import pirep_telemetry as telemetry
from database_maintenance_api import BASE
from maintenance_lock import hold
from test_diagnostic_backups import clients, download, token
from tools import migrate_pirep_telemetry as engine
from tools.benchmark_pirep_storage import document, recorder

LIB = Path(__file__).resolve().parents[1]
PRECISION = "1.2345678901234567890123"
ARCHIVED = "Synthetic signed paperwork and briefing"
PRIVATE = ARCHIVED * 250


def report():
    latest = {"route_points": [[39.05, -84.67, "CVG"]], "revision": "amended", "zfw_lbs": 200000, "payload_lbs": 20000,
              "briefing": {"navlog": PRIVATE}}
    snapshot = {"ofp": latest | {"revision": "signed"}, "paper": {"briefing": {"signed": PRIVATE}, "loadsheet": {"dow": 180000}}}
    return {"dispatch": {"signed_snapshot": snapshot, "edition": 2, "shipments": [], "positions": [], "onward": []},
            "ofp": latest, "checkride": {"passed": True}, "takeoff_analysis": {"rotation": 145}, "economics": {"costs": {"fuel": 128}}}


def save(con, detail, *, pack=False):
    if isinstance(detail, dict):
        raw = telemetry.serialize_detail(detail)
    else:
        raw = detail
    if pack:
        projected, payloads = documents.pack(telemetry.members(raw))
        assert set(payloads) == {"dispatch", "ofp"}
        raw = telemetry.document(projected)
    pid = con.execute("""INSERT INTO pireps(detail,pilot_id,flight_number,aircraft,dep,arr,score,
        review_status,status,filed_at,demo,block_min) VALUES(?, 'PAC0001', 'PAC7003', 'B763F','KCVG','KSEA',98,
        'Accepted','Delivered',1750000000,0,120)""", (raw,)).lastrowid
    if pack:
        documents.store(con, pid, payloads)
    return pid


@pytest.mark.parametrize("damage", ("digest", "oversized", "version", "length", "missing"))
def test_corrupt_or_missing_evidence_fails_closed(tmp_path, monkeypatch, damage):
    import app as A

    owner, *_ = clients(A, tmp_path, monkeypatch)
    with closing(A.db()) as con, con:
        key = save(con, report(), pack=True)
        changes = {"digest": "UPDATE pirep_documents SET digest=zeroblob(32)",
                   "oversized": "UPDATE pirep_documents SET raw_bytes=999999999",
                   "version": "UPDATE pirep_documents SET version=99",
                   "length": "UPDATE pirep_documents SET compressed_bytes=0",
                   "missing": "DELETE FROM pirep_documents"}
        con.execute(changes[damage])
    assert owner.get(f"/api/logbook/{key}").status_code == 503
    assert owner.get(f"/api/dispatch/pirep/{key}").status_code == 503
    assert owner.get(BASE).status_code == 200
    assert audit.audit(A.DB_PATH)["errors"]["unreadable_documents"] == 1


def test_cli_backup_interruption_resume_verify_and_reinline(tmp_path, monkeypatch):
    import app as A

    owner, admin, ceo, _, observer, _ = clients(A, tmp_path, monkeypatch)
    precise = report()
    precise["ofp"]["fuel"] = PRECISION
    raw = json.dumps(precise, ensure_ascii=False).replace(f'"{PRECISION}"', PRECISION)
    track = {"profile": [[48, -122, 10000]], "track": [[48, -122, 10000]]}
    with closing(A.db()) as con, con:
        first = save(con, raw)
        second = save(con, report())
        malformed = save(con, '{"ofp":NaN}')
        untouched = save(con, {"manual": {"review": "retained"}})
        telemetry.store(con, first, telemetry.encode(telemetry.serialize_detail(track)))
        con.execute("INSERT INTO wallet(pilot_id,time,kind,amount,pirep_id) VALUES('PAC0001',1750000000,'flight_pay',145.25,?)", (first,))
        con.execute("""INSERT INTO cargo_campaign_deliveries VALUES
            (19,?,'PAC0001',1750000000,'KCVG','KSEA','B763F',20000)""", (first,))
        con.execute("INSERT INTO awards VALUES('2025-06','PAC0001','{\"rank\":1}',1750000000)")
        assert not documents.enabled(con)
    command = [sys.executable, str(LIB / "tools/migrate_pirep_telemetry.py"), str(A.DB_PATH), "--documents"]

    def cli(action, *args, success=True):
        result = subprocess.run([*command, "--action", action, *args], capture_output=True, text=True)
        assert (result.returncode == 0) == success, result.stderr
        return json.loads(result.stdout) if success else result.stderr

    def operational_history():
        with closing(A.db()) as con:
            return {table: [tuple(row) for row in con.execute(f"SELECT * FROM {table} ORDER BY 1")]
                    for table in ("wallet", "company_ledger", "cargo_campaign_deliveries", "awards", "mx_movements")}

    flags = ("--actor", "PAC0101", "--confirm")
    preview = cli("preview")
    assert preview["eligible"] == 2 and preview["skipped"] == 1
    cli("enable", "--actor", "PAC0103", "--confirm", "--backup", str(tmp_path / "unauthorized.db"), success=False)
    cli("migrate", *flags, success=False)
    with hold(A.DB_PATH):
        assert "Another database maintenance" in cli("migrate", *flags, "--backup", str(tmp_path / "blocked.db"), success=False)
    baseline = tmp_path / "before.db"
    progress = cli("migrate", *flags, "--backup", str(baseline), "--batch", "1", "--batches", "1")
    assert progress["state"] == "migrating" and progress["moved"] == 1
    with closing(audit.readonly(baseline)) as backup:
        assert backup.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert backup.execute("SELECT detail FROM pireps WHERE id=?", (first,)).fetchone()[0] == raw
    assert observer.get(BASE).status_code == 403
    view = admin.get(BASE).json
    assert view["document_storage"]["conversion"]["moved"] == 1 and view["history"][0]["event"] == "paused"
    archived = owner.get(f"/api/logbook/{first}").json["detail"]
    assert archived == json.loads(raw) | track
    capture = owner.get("/api/staff/backup/download", buffered=True)
    assert capture.status_code == 200 and ceo.get("/api/staff/backup/download").status_code == 403
    with closing(A.db()) as con, con:
        con.execute("DELETE FROM pireps WHERE id=?", (first,))
        assert not documents.rows(con, first)
    restored = owner.post("/api/staff/backup/restore", data={"backup": (BytesIO(capture.data), "mixed.zip")})
    assert restored.status_code == 200, restored.json
    assert owner.get(f"/api/logbook/{first}").json["detail"] == archived
    assert owner.get(f"/api/logbook/{second}").json["detail"] == report()
    original_history = operational_history()
    done = cli("migrate", *flags, "--backup", str(tmp_path / "partial.db"))
    assert done["moved"] == 2 and done["skipped"] == 1 and done["state"] == "complete"
    assert cli("verify") == {"verified_pireps": 2}
    measured = audit.audit(A.DB_PATH)
    assert measured["evidence"]["dispatch"]["documents"] == 2 and measured["evidence"]["ofp"]["documents"] == 2
    assert measured["totals"]["logical_inline_bytes"] > measured["totals"]["inline_bytes"]
    assert documents.MARKER not in [item["field"] for item in measured["top"]]
    revert = cli("restore-inline", *flags, "--backup", str(tmp_path / "packed.db"))
    assert revert["state"] == "restored" and not revert["components"]
    assert operational_history() == original_history
    with closing(A.db()) as con:
        restored_tokens = telemetry.members(con.execute("SELECT detail FROM pireps WHERE id=?", (first,)).fetchone()[0])
        original_tokens = telemetry.members(raw)
        assert restored_tokens["ofp"] == original_tokens["ofp"]
        assert telemetry.members(restored_tokens["dispatch"])["signed_snapshot"] == telemetry.members(original_tokens["dispatch"])["signed_snapshot"]
        assert con.execute("SELECT detail FROM pireps WHERE id=?", (malformed,)).fetchone()[0] == '{"ofp":NaN}'
        assert json.loads(con.execute("SELECT detail FROM pireps WHERE id=?", (untouched,)).fetchone()[0]) == {"manual": {"review": "retained"}}
        assert documents.verify(con) == 0


def test_review_during_conversion_retries_without_recalculating_history(tmp_path, monkeypatch):
    import app as A

    owner, *_ = clients(A, tmp_path, monkeypatch)
    with closing(A.db()) as con, con:
        key = save(con, report())
    with closing(A.db()) as con:
        engine.begin(con, False, document_mode=True)
        inspect = engine.inspect_documents

        def concurrent_update(row):
            with closing(A.db()) as writer, writer:
                writer.execute("UPDATE pireps SET detail=json_set(detail,'$.debrief','reviewed') WHERE id=?", (key,))
            return inspect(row)

        monkeypatch.setattr(engine, "inspect_documents", concurrent_update)
        with pytest.raises(ValueError, match="changed during preparation"):
            engine.step(con, 4, document_mode=True)
        assert not documents.rows(con, key)
        assert documents.progress(con)["last_id"] == 0
    with closing(A.db()) as con:
        monkeypatch.setattr(engine, "inspect_documents", inspect)
        assert engine.step(con, 4, document_mode=True)
        assert not engine.step(con, 4, document_mode=True)
    before_payloads = owner.get(f"/api/logbook/{key}").json
    assert before_payloads["detail"] == report() | {"debrief": "reviewed"}
    assert before_payloads["score"] == 98
    assert owner.post(f"/api/staff/reviews/{key}", json={"action": "accept", "note": "Released"}).status_code == 200
    assert owner.get(f"/api/logbook/{key}").json["detail"] == before_payloads["detail"]


def test_diagnostic_export_ignores_document_payloads(tmp_path, monkeypatch):
    import app as A

    owner, *_ = clients(A, tmp_path, monkeypatch)
    with closing(A.db()) as con, con:
        save(con, document(13) | recorder(13), pack=True)
        save(con, report(), pack=True)
    with closing(download(owner, token(owner))) as projected:
        assert projected.status_code == 200
        with ZipFile(BytesIO(projected.data)) as archive:
            for name in archive.namelist():
                contents = archive.read(name)
                assert ARCHIVED.encode() not in contents
                assert b"_pac_document_components" not in contents
                assert b"CREATE TABLE pirep_documents" not in contents


def test_restore_rejects_an_archive_with_invalid_document_digest(tmp_path, monkeypatch):
    import app as A

    owner, *_ = clients(A, tmp_path, monkeypatch)
    with closing(A.db()) as con, con:
        key = save(con, report(), pack=True)
    incoming = tmp_path / "unreadable.sqlite"
    A.portable_logbook_snapshot(incoming)
    with closing(audit.readonly(incoming)) as copy:
        assert documents.verify(copy) == 1
    with closing(A.sqlite3.connect(incoming)) as copy, copy:
        copy.execute("UPDATE pirep_documents SET digest=zeroblob(32)")
    payload = BytesIO()
    with ZipFile(payload, "w") as archive:
        archive.writestr(A.BACKUP_MARK, "{}")
        archive.write(incoming, "logbook.db")
    payload.seek(0)
    assert owner.post("/api/staff/backup/restore", data={"backup": (payload, "backup.zip")}).status_code == 400
    assert owner.get(f"/api/logbook/{key}").json["detail"] == report()
