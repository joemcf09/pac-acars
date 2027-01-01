"""Exercise the actual deployment archives with a synthetic laptop-sized logbook."""

from argparse import ArgumentParser
from contextlib import closing
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tarfile
from tempfile import mkdtemp
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path[:0] = [str(HERE.parent / "db-01"), str(REPO)]

from rehearse import LocalPAC, package, run_command
import pirep_documents as documents
from tools.benchmark_pirep_storage import document


def report_at(service, pid):
    status, body = service.request(f"/api/logbook/{pid}")
    assert status == 200, (status, body[:300])
    return json.loads(body)


def personnel_audit(service, pid):
    status, body = service.request("/api/staff/personnel/directory")
    assert status == 200, status
    personnel = json.loads(body)["pilots"]
    subject = next(pilot["subject"] for pilot in personnel if pilot["id"] == "PAC0001")
    status, body = service.request(f"/api/staff/personnel/record/{subject}/flights/{pid}")
    assert status == 200, status
    return json.loads(body)


def seed(service):
    original = document(13)
    with closing(sqlite3.connect(service.data / "logbook.db")) as con, con:
        pid = con.execute("""INSERT INTO pireps(detail,pilot_id,flight_number,dep,arr,score,review_status,status,demo)
            VALUES(?, 'PAC0001', 'PAC7839','KCVG','KSEA',98,'Accepted','Delivered',0)""",
                          (json.dumps(original, separators=(",", ":")),)).lastrowid
    return pid, original


def local_cli(service, action, backup=None):
    release = service.current.resolve()
    command = [str(release / ".venv/bin/python"), str(release / "tools/migrate_pirep_telemetry.py"),
               str(service.data / "logbook.db"), "--documents", "--action", action]
    if action in ("enable", "migrate", "disable", "restore-inline"):
        command.extend(("--actor", "PAC0001", "--confirm"))
    if backup is not None:
        command.extend(("--backup", str(backup)))
    result = subprocess.run(command, env=service.env, capture_output=True, text=True, timeout=90, check=True)
    return json.loads(result.stdout)


def reject_rollback(service):
    current = service.current.resolve()
    command = ["bash", str(current / "deploy/rollback.sh")]
    reply = subprocess.run(command, env=service.env, capture_output=True, text=True, timeout=30)
    assert reply.returncode and "PIREP document downgrade blocked" in reply.stderr, reply.stderr
    assert service.current.resolve() == current
    assert service.request("/up")[0] == 200


def nightly_backup(service, report_count):
    logger = service.root / "backup.log"
    run_command(["bash", str(service.current / "deploy/backup.sh")], service.env, logger)
    nightlies = sorted(path for path in service.archive_dir.glob("pac-*.tar.gz") if "pre-upgrade" not in path.name)
    archive = nightlies[-1]
    restored = service.root / "nightly-restored.sqlite"
    with tarfile.open(archive) as capture:
        member = next(name for name in capture.getnames() if name.endswith(".db"))
        with capture.extractfile(member) as source, restored.open("xb") as output:
            shutil.copyfileobj(source, output)
    with closing(sqlite3.connect(restored)) as con:
        con.row_factory = sqlite3.Row
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert documents.verify(con) == report_count
    return {"archive_bytes": archive.stat().st_size, "verified_reports": report_count}


def run(baseline, work):
    before, after = work / "baseline.zip", work / "adm-03b.zip"
    result = {"baseline_archive": package(baseline, before), "candidate_archive": package(REPO, after)}
    with ZipFile(after) as archive:
        for file in ("pirep_documents.py", "pirep_telemetry.py", "tools/migrate_pirep_telemetry.py",
                     "database_provider.py", "static/app/09-pirep-storage.js", "deploy/lib.sh", "deploy/rollback.sh"):
            assert "pac-acars/" + file in archive.namelist()
    fresh = LocalPAC(work / "fresh", REPO, workers=True)
    try:
        result["fresh"] = fresh.upgrade(after)
        fresh.authenticate(signup=True)
        result["fresh"]["http"] = fresh.check()
        result["fresh"]["workers"] = fresh.worker_heartbeats()
        assert local_cli(fresh, "status") == {"state": "not started", "enabled": False, "components": []}
        result["fresh"]["restart_seconds"] = fresh.restart()
        assert local_cli(fresh, "status")["state"] == "not started"
    finally:
        fresh.stop()

    existing = LocalPAC(work / "upgrade", REPO)
    try:
        result["baseline_install"] = existing.upgrade(before)
        previous = existing.current.resolve()
        existing.authenticate(signup=True)
        pid, original = seed(existing)
        # Let the existing release reconcile the fixture's unpaid flight before
        # recording the operational baseline that the upgrade must preserve.
        existing.restart()
        original_response = report_at(existing, pid)
        original_audit = personnel_audit(existing, pid)
        assert original_response["detail"] == original
        assert any(transaction["kind"] == "flight_pay" for transaction in original_audit["compensation"])
        result["upgrade"] = existing.upgrade(after)
        result["upgrade"]["http"] = existing.check()
        assert local_cli(existing, "status") == {"state": "not started", "enabled": False, "components": []}
        assert report_at(existing, pid) == original_response
        result["default_off_rollback"] = existing.rollback()
        assert existing.current.resolve() == previous
        assert report_at(existing, pid) == original_response
        existing.upgrade(after)
        assert local_cli(existing, "status")["state"] == "not started"

        # Separate, explicitly confirmed synthetic operator actions after release
        # installation and upgrade gates. All paths are below this temp root.
        result["isolated_enable"] = local_cli(existing, "enable", work / "enable.sqlite")["enabled"]
        reject_rollback(existing)
        assert local_cli(existing, "migrate", work / "before-conversion.sqlite")["moved"] == 1
        result["compressed_restart_seconds"] = existing.restart()
        assert report_at(existing, pid) == original_response
        assert personnel_audit(existing, pid) == original_audit
        result["personnel_audit"] = "identical before compression and after packaged restart"
        result["nightly"] = nightly_backup(existing, 1)
        assert not local_cli(existing, "disable")["enabled"]
        reject_rollback(existing)
        assert local_cli(existing, "restore-inline", work / "before-reinline.sqlite")["state"] == "restored"
        assert local_cli(existing, "verify") == {"verified_pireps": 0}
        result["reinline_rollback"] = existing.rollback()
        assert existing.current.resolve() == previous
        result["reinline_rollback"]["http"] = existing.check()
        assert report_at(existing, pid) == original_response
        result["compressed_downgrade_guard"] = "blocked with new writes enabled and with payloads after disable"
    finally:
        existing.stop()
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--workspace", type=Path, required=True)
    options = parser.parse_args()
    temporary = Path(mkdtemp(prefix="adm03b-release-", dir=options.workspace.resolve()))
    try:
        run(options.baseline.resolve(), temporary)
    except Exception:
        print(f"Rehearsal logs retained at {temporary}", file=sys.stderr)
        raise
    else:
        shutil.rmtree(temporary)
