"""ADM-01 authority, denial, recovery, transactional audit and backup regression."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import io
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from unittest.mock import patch
import zipfile

from itsdangerous import TimestampSigner, URLSafeTimedSerializer
from werkzeug.middleware.proxy_fix import ProxyFix

ROOT = Path(__file__).resolve().parents[1]
if len(sys.argv) == 1:
    with tempfile.TemporaryDirectory(prefix="pac-site-authority-") as temp:
        data = Path(temp)
        shutil.copy2(ROOT / "data/runways.json", data)
        sys.exit(subprocess.run([sys.executable, __file__, "--isolated"], cwd=ROOT,
                                env=dict(os.environ, PAC_DATA_DIR=str(data))).returncode)
sys.path.insert(0, str(ROOT))

import app as A
import auth
import company
import staff_roles

ROLES = "/api/staff/roles"
AUTHORITY = ROLES + "/authority"
PASSWORD = "Synthetic-Account-Authority-2026"
OWNER, DELEGATE, LEGACY, OBSERVER, PILOT, CEO_ONLY, SUSPENDED, REMOVED, UNACTIVATED = (
    f"PAC{i:04}" for i in range(1, 10)
)
owner = A.app.test_client()
assert owner.post("/api/auth/setup", json={"password": PASSWORD}).status_code == 200
with closing(A.db()) as con, con:
    for pid in (DELEGATE, LEGACY, OBSERVER, PILOT, CEO_ONLY, SUSPENDED, REMOVED, UNACTIVATED):
        status = {SUSPENDED: "Suspended", REMOVED: "Removed"}.get(pid, "Active")
        con.execute("INSERT INTO pilots(id,name,staff,status) VALUES (?,?,?,?)",
                    (pid, "Synthetic " + pid, int(pid == LEGACY), status))
    company.assign(con, DELEGATE, "fleet_mgr")
    company.assign(con, DELEGATE, "staff_observer")
    company.assign(con, OBSERVER, "staff_observer")
    company.assign(con, CEO_ONLY, "ceo")
for pid in (DELEGATE, LEGACY, OBSERVER, PILOT, CEO_ONLY, SUSPENDED, REMOVED):
    auth._set_password(pid, PASSWORD)


def signin(pid):
    c = A.app.test_client()
    assert c.post("/api/auth/login", json={"pilot_id": pid, "password": PASSWORD}).status_code == 200
    return c


def request(c, method, url, status=200, **kwargs):
    response = c.open(url, method=method, **kwargs)
    assert response.status_code == status, (method, url, status, response.status_code, response.json)
    return response


def access(c, pid):
    return request(c, "GET", ROLES + "/access/" + pid).json


def token(c):
    return request(c, "GET", ROLES).json["csrf_token"]


def proposal(c, pid, staff):
    return {"pilot_id": pid, "staff": staff, "revision": access(c, pid)["authority_revision"],
            "reason": "Synthetic operational handoff", "confirmed": True}


def change(c, body, status=200, **headers):
    return request(c, "POST", AUTHORITY, status, json=body, headers=headers)


def state():
    with closing(A.db()) as con:
        return {
            table: [tuple(r) for r in con.execute("SELECT * FROM " + table)]
            for table in ("pilots", "roles", "staff_role_definitions", "staff_role_permissions",
                          "staff_role_rates", "staff_role_audit", "role_pay_runs", "invites")
        }


delegate, existing, observer, pilot, ceo_only = map(signin, (DELEGATE, LEGACY, OBSERVER, PILOT, CEO_ONLY))
guest = A.app.test_client()
request(existing, "GET", "/api/staff/overview")
assert request(owner, "GET", "/api/auth/me").json["pilot"]["staff_ceo"]
hdr = {"X-Role-CSRF": token(owner)}
assert request(owner, "GET", AUTHORITY + "?q=pac0002").json["pilots"] == [
    {"id": DELEGATE, "name": "Synthetic " + DELEGATE, "status": "Active"}
]
assert request(owner, "GET", AUTHORITY + "?q=%25").json["pilots"] == []
assert request(owner, "GET", AUTHORITY + "?q=synthetic").cache_control.no_store
before = state()
body = proposal(owner, DELEGATE, True)
bearer = request(guest, "POST", "/api/auth/token", json={"pilot_id": OWNER, "password": PASSWORD}).json["token"]
bearer_headers = {"Authorization": "Bearer " + bearer}
request(guest, "GET", "/api/staff/overview", headers=bearer_headers)
request(guest, "POST", "/api/auth/badge/issue", 401, headers=bearer_headers)
request(guest, "GET", AUTHORITY + "?q=synthetic", 403, headers=bearer_headers)
request(guest, "POST", AUTHORITY, 403, headers={**bearer_headers, **hdr}, json=body)
for account, status in ((guest, 401), (existing, 403), (delegate, 403), (observer, 403), (pilot, 403), (ceo_only, 403)):
    request(account, "GET", AUTHORITY + "?q=synthetic", status)
    change(account, body, status, **hdr)
change(owner, body, 403)
change(owner, body, 403, **{"X-Role-CSRF": "invalid"})
with owner.session_transaction() as session:
    scope = [OWNER, session["hoppie_csrf_scope"]]
with patch.object(TimestampSigner, "get_timestamp", return_value=1):
    expired = URLSafeTimedSerializer(A.app.secret_key, salt="pac-staff-role-csrf-v1").dumps(scope)
change(owner, body, 403, **{"X-Role-CSRF": expired})
other = signin(OWNER)
other_token = token(other)
change(other, body, 403, **hdr)
change(other, body, 409, **{"X-Role-CSRF": other_token})
change(owner, body, 403, **hdr, Origin="https://other.invalid")
change(owner, body, 403, **hdr, **{"Sec-Fetch-Site": "same-site"})
for fields in ({"staff": 1}, {"staff": "true"}, {"confirmed": 1}, {"confirmed": False},
               {"reason": "   "}, {"reason": "x" * 501}, {"ceo": True}):
    change(owner, {**body, **fields}, 400, **hdr)
change(owner, {**body, "pilot_id": "PAC9876"}, 404, **hdr)
for pid in (SUSPENDED, REMOVED, UNACTIVATED):
    change(owner, proposal(owner, pid, True), 400, **hdr)
change(owner, proposal(owner, OWNER, False), 409, **hdr)
request(owner, "POST", ROLES, 400, json={"pilot_id": OWNER, "role": "ceo", "remove": True}, headers=hdr)
request(existing, "DELETE", "/api/staff/pilots/" + OWNER, 400, json={"confirm": OWNER})
request(existing, "POST", "/api/staff/roster/" + OWNER, 400, json={"status": "Suspended", "transfer_hours": 200})
assert before == state()

request(pilot, "POST", "/api/profile", json={"name": "Synthetic Pilot", "staff": True, "full_staff": True, "ceo": True})
assert not request(pilot, "GET", "/api/auth/me").json["pilot"]["staff"]
request(owner, "POST", ROLES, 400, json={"pilot_id": PILOT, "role": "fleet_mgr", "staff": True}, headers=hdr)
request(existing, "GET", "/api/staff/backup/download", 403)
request(existing, "POST", "/api/staff/backup/restore", 403)
request(owner, "POST", "/api/staff/backup/restore", 403, headers={"Sec-Fetch-Site": "same-site"})
for pid in (OWNER, LEGACY, CEO_ONLY):
    request(existing, "POST", f"/api/staff/pilots/{pid}/signin-link", 403)
    request(existing, "GET", f"/api/staff/letter/reminder/{pid}", 403)
request(owner, "GET", f"/api/staff/letter/reminder/{OWNER}", 403, headers={"Sec-Fetch-Site": "cross-site"})
request(existing, "POST", "/api/staff/site", json={"public_url": "https://recruitment.example.invalid"})
request(existing, "POST", f"/api/staff/pilots/{DELEGATE}/signin-link")
old_link = request(existing, "GET", f"/api/staff/letter/reminder/{DELEGATE}").json["link"]
old_token = old_link.split("set-password=")[1]
with patch.object(staff_roles, "audit", side_effect=RuntimeError("synthetic rollback")):
    with patch.object(A.app.logger, "error"):
        change(owner, body, 500, **hdr)
assert not access(owner, DELEGATE)["full_staff"]
assert request(guest, "GET", "/api/auth/invite/" + old_token).json["purpose"] == "reset"

other_body = proposal(other, DELEGATE, True)
with ThreadPoolExecutor(2) as pool:
    results = list(pool.map(lambda args: args[0].post(AUTHORITY, json=args[1], headers=args[2]).status_code,
                            [(owner, body, hdr), (other, other_body, {"X-Role-CSRF": other_token})]))
assert sorted(results) == [200, 409]
after = access(owner, DELEGATE)
assert after["full_staff"] and not after["ceo"] and after["observer_assigned"]
assert {r["role"] for r in after["assignments"]} == {"fleet_mgr", "staff_observer"}
assert request(delegate, "GET", "/api/auth/me").json["pilot"]["staff"]
request(delegate, "GET", "/api/staff/overview")
request(delegate, "GET", AUTHORITY, 403)
request(existing, "GET", "/api/staff/market", 403)
request(delegate, "POST", "/api/staff/market/order", 403, json={})
request(delegate, "GET", "/api/staff/backup/download", 403)
request(guest, "GET", "/api/auth/invite/" + old_token, 410)
request(guest, "POST", "/api/auth/accept", 410, json={"token": old_token, "password": PASSWORD})
protected_link = request(owner, "POST", f"/api/staff/pilots/{DELEGATE}/signin-link").json
assert protected_link["purpose"] == "reset" and protected_link["link"].startswith("http://localhost/")
protected_token = protected_link["link"].split("set-password=")[1]
recovery = A.app.test_client()
request(recovery, "POST", "/api/auth/accept", json={"token": protected_token, "password": PASSWORD})
request(recovery, "GET", "/api/auth/invite/" + protected_token, 410)

# Cover the production-shaped Host preservation with a WSGI proxy and a secure cookie.
proxy = ProxyFix(A.app.wsgi_app, x_for=1, x_proto=1, x_host=1)
with patch.object(A.app, "wsgi_app", proxy), patch.dict(A.app.config, {"SESSION_COOKIE_SECURE": True}):
    https = {**hdr, "Origin": "https://localhost", "Sec-Fetch-Site": "same-origin", "X-Forwarded-Proto": "https"}
    change(owner, proposal(owner, PILOT, True), **https)
    change(owner, proposal(owner, PILOT, False), **https)
    change(owner, proposal(owner, PILOT, True), 403,
           **{**https, "Origin": "https://unknown.invalid", "X-Forwarded-Host": "unknown.invalid"})

request(owner, "POST", ROLES, json={"pilot_id": DELEGATE, "role": "ceo"}, headers=hdr)
delegate_token = token(delegate)
delegate_review = proposal(delegate, PILOT, True)
backup = request(owner, "GET", "/api/staff/backup/download")
assert backup.data.startswith(b"PK")
assert request(owner, "GET", ROLES + "/audit").json["entries"]
change(owner, proposal(owner, DELEGATE, False), **hdr)
assert not request(delegate, "GET", "/api/auth/me").json["pilot"]["staff"]
assert request(delegate, "GET", "/api/auth/me").json["pilot"]["staff_ceo"]
request(delegate, "GET", "/api/staff/fleet-types")
request(delegate, "POST", "/api/staff/market/order", 403, json={})
change(delegate, delegate_review, 403, **{"X-Role-CSRF": delegate_token})
request(delegate, "POST", ROLES + "/catalogue", 403, json={}, headers={"X-Role-CSRF": delegate_token})
assert {r["role"] for r in access(owner, DELEGATE)["assignments"]} == {"fleet_mgr", "staff_observer", "ceo"}
change(owner, body, 409, **hdr)
entries = [r for r in request(owner, "GET", ROLES + "/audit").json["entries"]
           if r["role_id"] == staff_roles.SITE_AUTHORITY and r["pilot_id"] == DELEGATE]
assert [r["action"] for r in entries] == ["revoke_site_administrator", "grant_site_administrator"]
assert entries[0]["before_state"] == {"staff": True} and entries[0]["after_state"] == {"staff": False, "reason": body["reason"]}
assert all(r["actor_pilot_id"] == OWNER and r["pilot_id"] == DELEGATE and r["timestamp"] for r in entries)

locked_backup = A.DATA / "locked-backup.sqlite"
with closing(A.db()) as live, closing(sqlite3.connect(locked_backup)) as archived, archived:
    live.backup(archived)
    archived.execute("UPDATE pilots SET staff=0")
locked_archive = io.BytesIO()
with zipfile.ZipFile(locked_archive, "w") as archive:
    archive.write(locked_backup, "logbook.db")
    archive.writestr(A.BACKUP_MARK, "{}")
locked_archive.seek(0)
request(owner, "POST", "/api/staff/backup/restore", 400, data={"backup": (locked_archive, "locked.zip")})
assert access(owner, OWNER)["role_admin"]
request(owner, "POST", "/api/staff/backup/restore", data={"backup": (io.BytesIO(backup.data), "synthetic.zip")})
assert access(owner, DELEGATE)["full_staff"]
assert any(r["action"] == "grant_site_administrator" for r in request(owner, "GET", ROLES + "/audit").json["entries"])
print("  ok  browser-session authority, concurrency, CEO isolation, active-session revocation, audit and backup")
