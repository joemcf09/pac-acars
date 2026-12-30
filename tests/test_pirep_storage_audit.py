from contextlib import closing
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from threading import Event

import pytest

import pirep_storage_audit as storage
import pirep_telemetry as telemetry
from database_maintenance_api import BASE
from test_database_maintenance import confirm, wait_for
from test_diagnostic_backups import clients


PRIVATE = "private aircraft movement café"
PRECISION = "0.123456789123456789123456789"
NESTED = {"manifest": {"handling": PRIVATE * 410, "positions": ["A", "B"]}}


def fixture(path):
    with closing(sqlite3.connect(path)) as con, con:
        con.execute("""CREATE TABLE pireps(id INTEGER PRIMARY KEY, detail TEXT, filed_at REAL, status TEXT, demo INTEGER,
            review_status TEXT, block_min REAL, aircraft TEXT, source TEXT)""")
        telemetry.migrate(con)
        original = json.dumps({"dispatch": NESTED | {"duplicate": NESTED["manifest"]}, "unknown_field": None, "amount": 0, "note": PRIVATE}).replace(
            '"amount": 0', '"amount": ' + PRECISION)
        con.executemany("INSERT INTO pireps VALUES(?, ?, ?, 'Delivered', 0, 'Accepted', 120, 'B763F', 'MSFS')",
                        [(5, original, 100), (9, original, 200), (15, '{"malformed":NaN}', 300),
                         (21, sqlite3.Binary(b"not json"), 400), (24, '{"ofp":{}}', 500)])
        telemetry.store(con, 5, telemetry.encode('{"track":[[1,2,3]],"events":[{"t":'+PRECISION+'}]}'))
        telemetry.store(con, 24, telemetry.encode('{"timeline":["OUT"]}'))
        con.execute("UPDATE pirep_telemetry SET digest=zeroblob(32) WHERE pirep_id=24")
    return original


def test_audit_preserves_source_and_reports_raw_tokens_and_coverage(tmp_path):
    path = tmp_path / "isolated.db"
    original = fixture(path)
    digest = sha256(path.read_bytes()).digest()
    result = storage.audit(path, cuts={"FIN-03A": 150})
    totals = result["totals"]
    assert result["complete"] and result["total"] == 5
    assert totals["separated"] == 2 and totals["decoded_bytes"] > 0
    assert result["errors"] == {"malformed_inline":1, "non_text_detail":1, "unreadable_recorder":1}
    assert result["columns"]["detail"] == totals["inline_bytes"]
    assert result["cohorts"]["Completed flights"]["hours"] == 10
    assert result["cohorts"]["Before FIN-03A with separated recorder"]["count"] == 1
    assert result["cohorts"]["Since FIN-03A"]["count"] == 4
    assert result["duplicate_estimate"]["inline_document_occurrences"] == 1
    assert result["duplicate_estimate"]["field_occurrences"] >= 1
    assert any(set(pair["fields"]) == {"dispatch.manifest", "dispatch.duplicate"}
               for pair in result["duplicate_estimate"]["within_record_paths"])
    assert max(item["overflow_bytes"] for item in result["objects"]) > 0
    assert result["pages"]["active_pages"] + result["pages"]["reusable_pages"] == result["pages"]["page_count"]
    rows = {row["field"]: row for row in result["top"]}
    assert rows["amount"]["bytes"] == 2 * len(PRECISION)
    assert rows["unknown_field"]["median"] == 4
    assert rows["dispatch"]["p95"] == len(telemetry.members(original)["dispatch"].encode())
    assert any(row["field"] == "dispatch.manifest.handling" for row in result["nested"])
    assert result["largest"][0]["reference"] in (1, 2)
    assert PRIVATE not in json.dumps(result)
    partial = storage.audit(path, max_rows=1, private_ids=True)
    assert not partial["complete"] and partial["largest"][0]["reference"] == 5
    assert sha256(path.read_bytes()).digest() == digest


def test_exact_whitespace_compaction_preserves_nested_evidence_and_writer_values():
    original = '{ "precise": ' + PRECISION + ', "quoted": "abc  \\"two\\"", "nested": {"n":1, "n":2}, "null":null, "empty":[] }'
    compact = storage.compact_tokens(original)
    assert compact == '{"precise":'+PRECISION+',"quoted":"abc  \\"two\\"","nested":{"n":1,"n":2},"null":null,"empty":[]}'
    parsed = json.loads(original)
    assert json.loads(telemetry.serialize_detail(parsed)) == parsed
    assert telemetry.serialize_detail(parsed) == json.dumps(parsed, separators=(",", ":"))


def test_cli_exports_and_rejects_adm02_projection(tmp_path):
    path = tmp_path / "logbook.db"
    fixture(path)
    tool = Path(__file__).resolve().parents[1] / "tools" / "audit_pirep_storage.py"
    args = [sys.executable, str(tool), str(path)]
    result = subprocess.run([*args, "--format", "csv"], text=True, capture_output=True, check=True)
    assert "scope,field,count,bytes,average,median,p95,max" in result.stdout and "nested,dispatch.manifest" in result.stdout
    with closing(sqlite3.connect(path)) as con, con:
        con.execute("CREATE TABLE diagnostic_snapshot(marker TEXT)")
    refused = subprocess.run(args, text=True, capture_output=True)
    assert refused.returncode == 1
    assert "omit or rewrite" in refused.stderr


def test_website_runs_on_private_snapshot_and_retains_result(tmp_path, monkeypatch):
    import app as A
    import database_maintenance_api as api

    _, admin, ceo, _, _, observer = clients(A, tmp_path, monkeypatch)
    with closing(A.db()) as con, con:
        con.execute("INSERT INTO pireps(detail, pilot_id, filed_at) VALUES(?, 'PAC0001', 150)",
                    (json.dumps({"dispatch": NESTED}),))
    entered, release = Event(), Event()
    original_audit = api.storage_audit.audit

    def paused(path, **kw):
        assert path != A.DB_PATH and path.exists()
        entered.set()
        assert release.wait(10)
        return original_audit(path, **kw)

    monkeypatch.setattr(api.storage_audit, "audit", paused)
    assert observer.get(BASE).status_code == 403
    assert confirm(ceo, "pirep_audit", fin03a="2026-02-31").status_code == 400
    assert confirm(ceo, "pirep_audit", fin03a="2026-12-01").status_code == 202
    try:
        assert entered.wait(10)
        assert confirm(admin, "backup").status_code == 409
        with closing(A.db()) as con, con:
            con.execute("INSERT INTO pireps(detail, pilot_id) VALUES('{}', 'PAC0001')")
    finally:
        release.set()
    result = wait_for(admin, "pirep_audit", "complete")["pirep_analysis"]
    assert result["total"] == 1
    assert result["cohorts"]["Before FIN-03A"]["count"] == 1
    assert PRIVATE not in json.dumps(result)
    assert not list(A.DB_PATH.parent.glob(".maintenance-*/pirep-audit-*"))
    assert admin.get(BASE).json["pirep_analysis"] == result


def test_backup_comparison_requires_matching_configuration(tmp_path):
    import time

    from backup_inventory import compare_application_backups

    for index, label in enumerate(("same", "different", "same"), 1):
        copy = tmp_path / f"20261230-12000{index}-startup"
        copy.mkdir()
        (copy / "logbook.db").write_bytes(b"synthetic independent logbook")
        (copy / "settings.json").write_text(label)
        (copy / "backup-complete.json").write_text(json.dumps({"completed_at": index}))
    result = compare_application_backups(tmp_path, time.monotonic() + 2)
    assert result["compared"] == 3 and result["identical_copies"] == 1
    assert result["identical_bytes"] == len(b"synthetic independent logbooksame")


def test_full_backup_restores_compact_detail_and_existing_recorder(tmp_path, monkeypatch):
    import app as A

    owner, admin, ceo, *_ = clients(A, tmp_path, monkeypatch)
    detail = {"ofp":{"route_points":[[36.571, -82.931, "TEST"]]}, "economics":{"costs":{"fuel":14.25}},
              "dispatch": NESTED, "track":[[36.571, -82.931, 38000]], "profile":[[36000, 100]],
              "unknown":None, "empty":[]}
    core = dict(detail)
    encoded = telemetry.split_filing(core)
    with closing(A.db()) as con, con:
        key = con.execute("INSERT INTO pireps(detail, score, pilot_id) VALUES(?, 98, 'PAC0001')",
                          (telemetry.serialize_detail(core),)).lastrowid
        telemetry.store(con, key, encoded)
    for client in (ceo, admin):
        assert client.get("/api/staff/backup/download").status_code == 403
    response = owner.get("/api/staff/backup/download", buffered=True)
    assert response.status_code == 200
    with closing(A.db()) as con, con:
        con.execute("DELETE FROM pireps WHERE id=?", (key,))
    restored = owner.post("/api/staff/backup/restore", data={"backup": (BytesIO(response.data), "recovery.zip")})
    assert restored.status_code == 200, restored.json
    with closing(A.db()) as con:
        row = con.execute(f"SELECT p.detail,p.score,{telemetry.COLUMNS} FROM pireps p {telemetry.JOIN} WHERE p.id=?",
                          (key,)).fetchone()
        assert row["score"] == 98 and telemetry.full_detail(row) == detail
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert con.execute("SELECT COUNT(*) FROM pragma_foreign_key_check").fetchone()[0] == 0


def test_oversized_rows_count_toward_inline_storage(tmp_path, monkeypatch):
    path = tmp_path / "oversized.db"
    fixture(path)
    monkeypatch.setattr(telemetry, "MAX_BYTES", 4096)
    result = storage.audit(path)
    assert result["errors"]["oversized_inline"] == 2
    assert result["totals"]["inline_bytes"] == result["columns"]["detail"]
    assert result["totals"]["unclassified_bytes"] > 4096
