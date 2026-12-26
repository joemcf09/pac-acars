"""ACARS release authorization, audit, build naming and pilot compatibility."""
from contextlib import closing
import io
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
from unittest.mock import patch
import zipfile

from itsdangerous import TimestampSigner
from werkzeug.middleware.proxy_fix import ProxyFix

ROOT = Path(__file__).resolve().parents[1]
if len(sys.argv) == 1:
    with tempfile.TemporaryDirectory(prefix="pac-acars-release-") as isolated:
        shutil.copy2(ROOT / "data/runways.json", isolated)
        sys.exit(subprocess.run([sys.executable, __file__, "--isolated"], cwd=ROOT,
                                env=dict(os.environ, PAC_DATA_DIR=isolated)).returncode)
sys.path.insert(0, str(ROOT))

import app as A
import auth
import company
import staff_roles

URL = "/api/staff/acars/build"
PUBLIC = "/api/acars/app/download"
HEADER = "X-ACARS-Release-CSRF"
PASSWORD = "Synthetic ACARS release password"
EXE, ZIP = b"MZ" + b"installer fixture", b"PK\x03\x04" + b"portable fixture"
OLD_BUILD = "PAC-ACARS-Setup-1.0.0.exe"
NEW_BUILD = "PAC-ACARS-Setup-1.2.3.exe"
PORTABLE = "PAC-ACARS-1.2.3-portable.zip"

for given, head, want in (
    ("PAC-ACARS-Setup-1.0.0.exe", EXE, OLD_BUILD),
    ("PAC-ACARS-1.0.0-portable.zip", ZIP, "PAC-ACARS-1.0.0-portable.zip"),
    ("PAC-ACARS-Setup-1.0.0 (1).exe", EXE, OLD_BUILD),
    ("PAC-ACARS-1.0.0-portable (2).zip", ZIP, "PAC-ACARS-1.0.0-portable.zip"),
    ("pac-acars-1.0.0-portable - Copy.zip", ZIP, "PAC-ACARS-1.0.0-portable.zip"),
    ("PAC ACARS Setup 1.2.3.exe", EXE, NEW_BUILD),
):
    assert A.acars_build_name(given, head) == (want, None), given
for given, head in (("PAC ACARS.exe", EXE), ("setup.exe", EXE), (OLD_BUILD, ZIP),
                    ("PAC-ACARS-1.0.0-portable.zip", b"hello"), ("PAC-ACARS-1.0.0-portable.rar", ZIP)):
    name, reason = A.acars_build_name(given, head)
    assert name is None and reason, given

A.app.static_folder = str(A.DATA / "static")
packaged = Path(A.app.static_folder) / "downloads"
packaged.mkdir(parents=True)
(packaged / OLD_BUILD).write_bytes(EXE)

OWNER, ADMIN, SCOPED, OBSERVER, PILOT, CEO_ONLY = (f"PAC{i:04}" for i in range(1, 7))
owner = A.app.test_client()
assert owner.post("/api/auth/setup", json={"password": PASSWORD}).status_code == 200
with closing(A.db()) as con, con:
    for pid in (ADMIN, SCOPED, OBSERVER, PILOT, CEO_ONLY):
        con.execute("INSERT INTO pilots(id,name,staff,status) VALUES (?,?,?,'Active')", (pid, pid, pid == ADMIN))
    company.assign(con, SCOPED, "livery_mgr")
    company.assign(con, OBSERVER, "staff_observer")
    company.assign(con, CEO_ONLY, "ceo")
for pid in (ADMIN, SCOPED, OBSERVER, PILOT, CEO_ONLY):
    auth._set_password(pid, PASSWORD)


def request(c, method, url, status=200, **kwargs):
    response = c.open(url, method=method, **kwargs)
    assert response.status_code == status, (method, url, status, response.status_code, response.get_json(silent=True))
    return response


def sign_in(pid):
    session = A.app.test_client()
    request(session, "POST", "/api/auth/login", json={"pilot_id": pid, "password": PASSWORD})
    return session


def upload(c, name, contents, *, headers=None, status=200, proof=None):
    data = {"file": (io.BytesIO(contents), name)}
    if proof is not None:
        data["proof"] = (io.BytesIO(proof), "build-proof")
    return request(c, "POST", URL, status, headers=headers, data=data)


def audit():
    with closing(A.db()) as con:
        return [r for r in staff_roles.history(con, 2**63 - 1)["entries"] if r["role_id"] == A.ACARS_RELEASE_AUDIT]


def state():
    return ({p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in A.ACARS_BUILD_DIR.glob("*") if p.is_file()},
            request(guest, "GET", PUBLIC).json, audit())


admin, scoped, observer, pilot, ceo_only = map(sign_in, (ADMIN, SCOPED, OBSERVER, PILOT, CEO_ONLY))
guest = A.app.test_client()
bearer = request(guest, "POST", "/api/auth/token", json={"pilot_id": OWNER, "password": PASSWORD}).json["token"]
bearer_headers = {"Authorization": "Bearer " + bearer}
session_response = request(owner, "GET", URL)
assert session_response.cache_control.no_store and session_response.cache_control.private
good = {HEADER: session_response.json["csrf_token"]}
assert request(guest, "GET", PUBLIC).json["version"] == "1.0.0"
assert request(pilot, "GET", "/api/downloads").json["acars"]["installer"]["file"] == OLD_BUILD

upload(owner, "PAC ACARS Setup 1.2.3.exe", EXE, headers=good)
upload(owner, "PAC-ACARS-1.2.3-portable (1).zip", ZIP, headers=good)
assert request(pilot, "GET", "/api/downloads").json["acars"]["portable"]["file"] == PORTABLE
download = request(pilot, "GET", "/api/acars/build/" + NEW_BUILD)
assert download.data == EXE
download.close()
assert request(guest, "GET", "/api/acars/app/hello", headers=bearer_headers).json["latest_installer"]["file"] == NEW_BUILD
assert request(guest, "GET", "/api/acars/build/" + NEW_BUILD, headers=bearer_headers).data == EXE
before = state()

for c, status, authorization in ((guest, 401, {}), (admin, 403, {}), (scoped, 403, {}), (observer, 403, {}),
                                 (pilot, 403, {}), (ceo_only, 403, {}), (guest, 403, bearer_headers)):
    request(c, "GET", URL, status, headers=authorization)
    headers = {**good, **authorization}
    upload(c, "PAC-ACARS-Setup-20.0.0.exe", EXE, headers=headers, status=status)
    upload(c, NEW_BUILD, EXE + b"replacement", headers=headers, status=status)
    request(c, "DELETE", f"{URL}/{NEW_BUILD}", status, headers=headers)
    assert state() == before

other = sign_in(OWNER)
with owner.session_transaction() as session:
    scope = session["hoppie_csrf_scope"]
with patch.object(TimestampSigner, "get_timestamp", return_value=1):
    expired = A.acars_release_signer().dumps([OWNER, scope])
invalid_headers = (
    {}, {HEADER: "invalid"}, {HEADER: expired}, {HEADER: request(other, "GET", URL).json["csrf_token"]},
    {**good, "Origin": "https://other.invalid"}, {**good, "Sec-Fetch-Site": "same-site"},
    {**good, "Sec-Fetch-Site": "cross-site"}, {**good, "Origin": "null"},
)
for headers in invalid_headers:
    upload(owner, NEW_BUILD, EXE + b"replacement", headers=headers, status=403)
    request(owner, "DELETE", f"{URL}/{NEW_BUILD}", 403, headers=headers)
assert state() == before
print("  ok  rejected principals and tokens cannot alter releases, active selection or audit records")

proxied = ProxyFix(A.app.wsgi_app, x_for=1, x_proto=1, x_host=1)
with patch.object(A.app, "wsgi_app", proxied), patch.dict(A.app.config, {"SESSION_COOKIE_SECURE": True}):
    https = {**good, "Origin": "https://localhost", "Sec-Fetch-Site": "same-origin", "X-Forwarded-Proto": "https"}
    upload(owner, NEW_BUILD, EXE + b"replacement", headers=https)
    upload(owner, NEW_BUILD, EXE, headers={**https, "Origin": "https://other.invalid",
           "X-Forwarded-Host": "other.invalid"}, status=403)
with patch.object(staff_roles, "audit", side_effect=RuntimeError("synthetic audit failure")):
    failed = state()
    upload(owner, NEW_BUILD, EXE, headers=good, status=500)
    request(owner, "DELETE", f"{URL}/{NEW_BUILD}", 500, headers=good)
    assert state() == failed
bad = upload(owner, "PAC ACARS.exe", EXE, headers=good, status=400)
assert "dist folder" in bad.json["error"]

with closing(A.db()) as con, con:
    con.execute("UPDATE pilots SET staff=0 WHERE id=?", (OWNER,))
# A prior token remains insufficient after revocation in the same browser session.
upload(owner, NEW_BUILD, EXE, headers=good, status=403)
with closing(A.db()) as con, con:
    con.execute("UPDATE pilots SET staff=1 WHERE id=?", (OWNER,))

archive = A.DATA / "synthetic-release.zip"
A.full_backup_zip(archive)
backup_bytes = archive.read_bytes()
for c, headers in ((owner, {}), (guest, bearer_headers), (admin, good)):
    request(c, "POST", "/api/staff/backup/restore", 403,
            data={"backup": (io.BytesIO(backup_bytes), "release.zip")}, headers=headers)
assert state() == failed
host_only = io.BytesIO()
with zipfile.ZipFile(io.BytesIO(backup_bytes)) as source, zipfile.ZipFile(host_only, "w") as backup:
    backup.writestr(A.BACKUP_MARK, "{}")
    backup.writestr("logbook.db", source.read("logbook.db"))
    backup.writestr("site.json", json.dumps({"download_host": "https://updates.example.invalid"}))
request(owner, "POST", "/api/staff/backup/restore", 403,
        data={"backup": (io.BytesIO(host_only.getvalue()), "host-only.zip")})
request(admin, "POST", "/api/staff/site", json={"download_host": "https://updates.example.invalid"})
assert request(guest, "GET", "/api/acars/app/hello", headers=bearer_headers).json["latest_installer"]["url"] == "/api/acars/build/" + NEW_BUILD
assert state() == failed
request(owner, "DELETE", f"{URL}/{NEW_BUILD}", headers=good)
request(owner, "DELETE", f"{URL}/{PORTABLE}", headers=good)
assert request(guest, "GET", PUBLIC).json["installer"]["file"] == OLD_BUILD
actions = audit()
assert [a["action"] for a in actions] == ["remove_acars_build", "remove_acars_build", "replace_acars_build",
                                        "publish_acars_build", "publish_acars_build"]
assert all(a["actor_pilot_id"] == OWNER and a["timestamp"] for a in actions)
assert actions[0]["after_state"]["active"]["version"] == "1.0.0"
assert actions[2]["before_state"]["file"] == NEW_BUILD and actions[2]["after_state"]["bytes"] > len(EXE)

request(owner, "POST", "/api/staff/backup/restore", data={"backup": (io.BytesIO(backup_bytes), "release.zip")}, headers=good)
assert request(guest, "GET", PUBLIC).json["installer"]["file"] == NEW_BUILD
assert (A.ACARS_BUILD_DIR / NEW_BUILD).read_bytes() == EXE + b"replacement"
assert audit()[0]["action"] == "restore_acars_release"
assert not list(A.DATA.glob(".release-*"))
print("  ok  publication, replacement, removal, restore, audit rollback, update checks and downloads")


def linux_fixture(version, *, incomplete=False):
    prefix = f"PAC-ACARS-{version}-linux-x86_64"
    name = prefix + ".tar.gz"
    files = {"release.json": json.dumps({
        "version": version, "platform": "linux", "arch": "x86_64",
        "revision": "a" * 40, "release_date": "2026-12-01",
    }).encode()}
    if not incomplete:
        files.update({file: b"synthetic" for file in ("install.sh", "launch.sh", "requirements.txt", "acars_client/client.py")})
    archive = io.BytesIO()
    with tarfile.open(fileobj=archive, mode="w:gz") as tar:
        for file, contents in files.items():
            entry = tarfile.TarInfo(f"{prefix}/{file}")
            entry.size = len(contents)
            tar.addfile(entry, io.BytesIO(contents))
    blob = archive.getvalue()
    checksum = hashlib.sha256(blob).hexdigest()
    return name, blob, f"{checksum}  {name}\n".encode()


# A full restore rotates the browser session's release token.
good = {HEADER: request(owner, "GET", URL).json["csrf_token"]}
linux, blob, proof = linux_fixture("1.0.0")
upload(admin, linux, blob, proof=proof, headers=good, status=403)
upload(owner, linux, blob, headers=good, status=400)
upload(owner, linux, blob, proof=proof, headers=good)
info = request(guest, "GET", PUBLIC).json
assert info["version"] == "1.2.3" and info["linux"]["version"] == "1.0.0"
assert info["linux"]["release_date"] == "2026-12-01" and info["linux"]["revision"] == "a" * 40
assert info["linux"]["sha256"] == hashlib.sha256(blob).hexdigest() and info["linux"]["size_bytes"] == len(blob)
assert request(pilot, "GET", info["linux"]["url"]).data == blob
assert request(guest, "GET", info["linux"]["url"], 401)
linux_hello = request(guest, "GET", "/api/acars/app/hello?platform=linux-x86_64", headers=bearer_headers).json
assert linux_hello["latest_linux"] == "1.0.0" and linux_hello["latest_installer"] is None and linux_hello["latest_app"] is None
assert request(guest, "GET", "/api/acars/app/hello", headers=bearer_headers).json["latest_installer"]["version"] == "1.2.3"

previous = state()
latest, new_blob, new_proof = linux_fixture("2.0.0")
upload(owner, latest, new_blob, proof=b"0" * 64 + b"  " + latest.encode(), headers=good, status=400)
bad, incomplete, valid_checksum = linux_fixture("3.0.0", incomplete=True)
upload(owner, bad, incomplete, proof=valid_checksum, headers=good, status=400)
assert previous == state()
with patch.object(staff_roles, "audit", side_effect=RuntimeError("synthetic Linux audit failure")):
    upload(owner, latest, new_blob, proof=new_proof, headers=good, status=500)
assert previous == state()
upload(owner, latest, new_blob, proof=new_proof, headers=good)
assert request(guest, "GET", PUBLIC).json["linux"]["version"] == "2.0.0"
request(owner, "DELETE", f"{URL}/{latest}", headers=good)
assert request(guest, "GET", PUBLIC).json["linux"]["file"] == linux
(A.ACARS_BUILD_DIR / linux).write_bytes(blob + b"corruption")
assert request(guest, "GET", PUBLIC).json.get("linux") is None
assert request(pilot, "GET", info["linux"]["url"], 404)
print("  ok  Linux package integrity, source evidence, failed builds, retention and platform-specific updates")
