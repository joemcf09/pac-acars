"""Rehearse the actual server archives with localhost and synthetic data only."""

import argparse
import hashlib
from http.cookies import SimpleCookie
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import shlex
import shutil
import socket
import subprocess
import sys
import time
from zipfile import ZipFile

from verify import snapshot, state

GATE_SECONDS = 30
PASSWORD = "Synthetic recovery benchmark 01A"


def run_command(args, env, log):
    started = time.monotonic()
    with log.open("ab") as output:
        result = subprocess.run(args, env=env, stdout=output, stderr=subprocess.STDOUT, timeout=240)
    if result.returncode:
        raise RuntimeError(f"{args[0]} failed. See {log}")
    return round(time.monotonic() - started, 3)


def package(source, dest, introduced_file="database_provider.py"):
    env = dict(os.environ, TMPDIR=str(dest.parent), PYTHONDONTWRITEBYTECODE="1")
    run_command([sys.executable, str(source / "tools/deploy.py"), "--dry-run"], env, dest.with_suffix(".log"))
    (dest.parent / "pac-acars-deploy.zip").rename(dest)
    with ZipFile(dest) as archive:
        assert archive.testzip() is None
        names = archive.namelist()
        assert "pac-acars/app.py" in names
        assert "pac-acars/data/logbook.db" not in names
    with dest.open("rb") as packaged:
        archive_digest = hashlib.file_digest(packaged, "sha256").hexdigest()
    return {"bytes": dest.stat().st_size, "sha256": archive_digest,
            "introduced_file_in_archive": "pac-acars/" + introduced_file in names}


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class LocalPAC:
    def __init__(self, root, repo, *, workers=False):
        self.root = root
        self.repo = repo
        self.port = free_port()
        self.data = root / "shared" / "data"
        self.data.mkdir(parents=True)
        self.current = root / "current"
        self.log = root / "release.log"
        self.service = repo / "tests/deploy/svc.sh"
        self.archive_dir = root / "backups"
        boot_stamp = root / "boot-monotonic"
        self.boot_stamp = boot_stamp
        guard = root / "python-guard"
        guard.mkdir()
        (guard / "sitecustomize.py").write_text(
            """from pathlib import Path
import os
import sys
import time

def local_only(event, args):
    if event == "socket.connect":
        addr = args[1]
        if isinstance(addr, tuple) and addr[0] not in ("127.0.0.1", "::1"):
            raise OSError("DB-01 test service only permits loopback")
    if event == "socket.getaddrinfo" and args[0] not in (None, "127.0.0.1", "::1", "localhost"):
        raise OSError("DB-01 test service only permits loopback")

sys.addaudithook(local_only)
if Path(sys.argv[0]).name == "app.py":
    Path(os.environ["DB01_BOOT_STAMP"]).write_text(str(time.monotonic()))
""", encoding="utf-8")
        launcher = root / "local-python"
        launcher.write_text(
            "#!/bin/sh\nexport PYTHONPATH=" + shlex.quote(str(guard)) + "\n"
            + "exec " + shlex.quote(str(self.current / ".venv" / "bin" / "python")) + ' "$@"\n',
            encoding="utf-8")
        launcher.chmod(0o700)
        self.env = {key: val for key, val in os.environ.items() if not key.startswith("PAC_")}
        self.env.update(
            DB01_BOOT_STAMP=str(boot_stamp), PAC_DEPLOY_ROOT=str(root), PAC_SHARED_DATA=str(self.data),
            PAC_DATA_DIR=str(self.data), PAC_BACKUP_DIR=str(self.archive_dir), PAC_PORT=str(self.port),
            PAC_PUBLIC="1", PAC_STAGING="1", PAC_HEALTH_TIMEOUT=str(GATE_SECONDS),
            PAC_HEALTH_URL=f"http://127.0.0.1:{self.port}/up",
            PAC_SVC_RESTART=f"{shlex.quote(str(self.service))} restart",
            PAC_SVC_STOP=f"{shlex.quote(str(self.service))} stop",
            PAC_SVC_ISACTIVE=f"{shlex.quote(str(self.service))} is-active",
            PAC_SVC_DISCORD_RESTART="", PAC_SVC_PYTHON=str(launcher),
            SVC_PIDFILE=str(root / "service.pid"), SVC_LOG=str(root / "app.log"),
            PATH=str(Path(sys.executable).parent) + os.pathsep + os.environ["PATH"],
            TMPDIR=str(root), NO_PROXY="127.0.0.1,localhost", no_proxy="127.0.0.1,localhost",
            PYTHONDONTWRITEBYTECODE="1",
        )
        if workers:
            self.env.update(PAC_CARGO_WORKER="dedicated", PAC_CARGO_ADMISSION="planned",
                            PAC_OTTO_EXECUTION="queued")
        self.cookie = ""

    def request(self, path, *, method="GET", body=None):
        connection = HTTPConnection("127.0.0.1", self.port, timeout=2)
        data = json.dumps(body).encode() if body is not None else None
        headers = {"Content-Type": "application/json"}
        if self.cookie:
            headers["Cookie"] = self.cookie
        try:
            connection.request(method, path, body=data, headers=headers)
            response = connection.getresponse()
            payload = response.read()
            raw_cookie = response.getheader("Set-Cookie")
            if raw_cookie:
                cookies = SimpleCookie(raw_cookie)
                if "pac_session" in cookies:
                    self.cookie = "pac_session=" + cookies["pac_session"].value
            return response.status, payload
        finally:
            connection.close()

    def authenticate(self, signup=False):
        path = "/api/auth/setup" if signup else "/api/auth/login"
        code, _ = self.request(path, method="POST", body={"pilot_id": "PAC0001", "password": PASSWORD})
        assert code == 200 and self.cookie, (path, code)

    def check(self):
        checks = {}
        for path in ("/up", "/api/pilot/dashboard", "/api/staff/operations-health"):
            code, content = self.request(path)
            assert code == 200, (path, code)
            checks[path] = code
            if path == "/api/pilot/dashboard":
                assert json.loads(content)["pilot"]["id"] == "PAC0001"
        return checks

    def upgrade(self, dest):
        script = (self.current if self.current.is_symlink() else self.repo) / "deploy/update.sh"
        total = run_command(["bash", str(script), str(dest)], self.env, self.log)
        # The normal remote deploy wrapper restores executability on archive scripts.
        for path in (self.current / "deploy").glob("*.sh"):
            path.chmod(path.stat().st_mode | 0o100)
        return {"wall_seconds": total, "app_launch_to_up_seconds": self.boot_elapsed()}

    def boot_elapsed(self):
        started = float(self.boot_stamp.read_text())
        elapsed = time.monotonic() - started
        assert 0 < elapsed < GATE_SECONDS, elapsed
        return round(elapsed, 3)

    def restart(self):
        run_command([str(self.service), "restart"], self.env, self.log)
        deadline = time.monotonic() + GATE_SECONDS
        while time.monotonic() < deadline:
            try:
                if self.request("/up")[0] == 200:
                    return self.boot_elapsed()
            except OSError:
                pass
            time.sleep(.1)
        raise AssertionError("Packaged service did not become ready after restart.")

    def rollback(self):
        script = self.current / "deploy/rollback.sh"
        total = run_command(["bash", str(script)], self.env, self.log)
        return {"wall_seconds": total, "app_launch_to_up_seconds": self.boot_elapsed()}

    def stop(self):
        run_command([str(self.service), "stop"], self.env, self.log)

    def worker_heartbeats(self):
        files = [self.data / f"{worker}-worker-health.json" for worker in ("cargo", "otto")]
        deadline = time.monotonic() + GATE_SECONDS
        while time.monotonic() < deadline:
            if all(path.exists() for path in files):
                statuses = [json.loads(path.read_text()) for path in files]
                if all(time.time() - record["heartbeat"] < 12 for record in statuses):
                    assert statuses[0]["pid"] != statuses[1]["pid"]
                    return {path.name: "live" for path in files}
            time.sleep(.1)
        raise AssertionError("Packaged worker processes did not publish fresh heartbeats.")


def run(base, candidate, fixture, work, introduced_file="database_provider.py"):
    old_zip = work / "previous.zip"
    new_zip = work / "candidate.zip"
    artifacts = {old_zip.name: package(base, old_zip, introduced_file), new_zip.name: package(candidate, new_zip, introduced_file)}
    assert artifacts[new_zip.name]["introduced_file_in_archive"] and not artifacts[old_zip.name]["introduced_file_in_archive"]
    evidence = {"health_gate_seconds": GATE_SECONDS, "artifacts": artifacts}
    fresh = LocalPAC(work / "fresh", candidate, workers=True)
    try:
        evidence["fresh"] = fresh.upgrade(new_zip)
        fresh.authenticate(signup=True)
        evidence["fresh"]["http"] = fresh.check()
        evidence["fresh"]["workers"] = fresh.worker_heartbeats()
    finally:
        fresh.stop()

    existing = LocalPAC(work / "existing", candidate)
    shutil.copytree(fixture, existing.data, dirs_exist_ok=True)
    try:
        evidence["previous"] = existing.upgrade(old_zip)
        previous_release = existing.current.resolve()
        existing.authenticate()
        evidence["previous"]["http"] = existing.check()
        before = state(existing.data)
        # Production release stamps have second resolution.
        time.sleep(1.05)
        evidence["upgrade"] = existing.upgrade(new_zip)
        assert existing.current.resolve() != previous_release
        assert (existing.root / "previous").resolve() == previous_release
        assert (existing.current / introduced_file).is_file()
        evidence["upgrade"]["http"] = existing.check()
        evidence["restart_to_up_seconds"] = existing.restart()
        evidence["restart_http"] = existing.check()
        candidate_state = state(existing.data)
        for name in before["databases"]:
            assert before["databases"][name]["schema"] == candidate_state["databases"][name]["schema"], name
        code, payload = existing.request("/api/staff/backups", method="POST", body={})
        assert code == 200 and json.loads(payload)["ok"], code
        archives = sorted(existing.archive_dir.glob("pac-pre-upgrade-*.tar.gz"))
        assert len(archives) == 2
        latest = archives[-1]
        run_command(["gzip", "-t", str(latest)], existing.env, existing.log)
        evidence["verified_pre_upgrade_archive_count"] = len(archives)
        evidence["manual_backup_http"] = code
        evidence["rollback"] = existing.rollback()
        assert existing.current.resolve() == previous_release
        assert not (existing.current / introduced_file).exists()
        evidence["rollback"]["http"] = existing.check()
        rolled = state(existing.data)
        (work / "before.json").write_text(json.dumps(before, indent=2), encoding="utf-8")
        (work / "upgrade.json").write_text(json.dumps(candidate_state, indent=2), encoding="utf-8")
        (work / "rollback.json").write_text(json.dumps(rolled, indent=2), encoding="utf-8")
        assert before == candidate_state == rolled, "Logical database or settings mismatch; see private evidence"
        evidence["logical_state_equal"] = True
    finally:
        existing.stop()

    recovery_tool = candidate / "deploy/recovery.py"
    archive = work / "verified-recovery.zip"
    restore = work / "restored"
    run_command([sys.executable, str(recovery_tool), "capture", str(existing.data), str(archive), "--writers-stopped"],
                existing.env, existing.log)
    run_command([sys.executable, str(recovery_tool), "restore", str(archive), str(restore)], existing.env, existing.log)
    assert state(restore) == rolled
    evidence["verified_offline_restore_equal"] = True
    evidence["restored_integrity"] = snapshot(restore / "logbook.db")["integrity"]
    return evidence


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("fixture", type=Path)
    parser.add_argument("output_dir", type=Path)
    parser.add_argument("--introduced-file", default="database_provider.py")
    args = parser.parse_args()
    work = args.output_dir.resolve()
    work.mkdir(parents=True, exist_ok=False)
    fixture = args.fixture.resolve()
    if not (fixture / ".db01-fixture").is_file():
        parser.error("rehearsal needs a disposable DB-01 synthetic fixture")
    result = run(args.base.resolve(), args.candidate.resolve(), fixture, work, args.introduced_file)
    (work / "summary.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
