"""Verify the ACMI settings authority, persistence, audit, and operational isolation."""
from contextlib import closing
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if len(sys.argv) == 1:
    with tempfile.TemporaryDirectory(prefix="pac-acmi-settings-") as data:
        shutil.copy2(ROOT / "data/runways.json", data)
        sys.exit(subprocess.run([sys.executable, __file__, "--isolated"], cwd=ROOT,
                                env=dict(os.environ, PAC_DATA_DIR=data, PAC_STAGING="1")).returncode)
sys.path.insert(0, str(ROOT))

import acmi_settings
import app as A
import auth
import company
import staff_roles
from staff_capabilities import ACMI_MUTATIONS, ACMI_VIEW, SCHEDULE_VIEW

URL = "/api/staff/acmi/settings"
PASSWORD = "Synthetic-ACMI-Settings-Test"
HEADER = "X-ACMI-Settings-CSRF"


def expect(response, status=200):
    assert response.status_code == status, (response.status_code, response.get_data(as_text=True)[:500])
    return response.json


def sign_in(pid):
    client = A.app.test_client()
    expect(client.post("/api/auth/login", json=dict(pilot_id=pid, password=PASSWORD)))
    return client


owner = A.app.test_client()
expect(owner.post("/api/auth/setup", json={"password": PASSWORD}))
with closing(A.db()) as con, con:
    for number in range(2, 9):
        pid = f"PAC{number:04d}"
        con.execute("INSERT INTO pilots(id,name,status,staff) VALUES (?,?,'Active',?)",
                    (pid, "Synthetic " + pid, int(number in (2, 8))))
    for number, role in ((3, "scheduler"), (4, "staff_observer"), (7, "ceo"), (8, "ceo")):
        company.assign(con, f"PAC{number:04d}", role)
for number in range(2, 9):
    auth._set_password(f"PAC{number:04d}", PASSWORD)
role_csrf = {"X-Role-CSRF": expect(owner.get("/api/staff/roles"))["csrf_token"]}
delegated = expect(owner.post("/api/staff/roles/catalogue", headers=role_csrf,
                              json=dict(operation="create", title="Delegated ACMI",
                                        grants=[ACMI_VIEW, SCHEDULE_VIEW, "schedules.policy.manage", *ACMI_MUTATIONS],
                                        stipend_cents=0)))["role_id"]
expect(owner.post("/api/staff/roles", headers=role_csrf, json=dict(pilot_id="PAC0005", role=delegated)))


def read(client):
    response = client.get(URL)
    assert response.cache_control.private and response.cache_control.no_store
    data = expect(response)
    assert data.keys() == {"enabled", "csrf_token"}
    return data


def audit():
    entries = expect(owner.get("/api/staff/roles/audit"))["entries"]
    return [entry for entry in entries if entry["action"] == acmi_settings.AUDIT_ACTION]


def change(client, previous, enabled, status=200, *, headers=None):
    if headers is None:
        headers = {HEADER: read(client)["csrf_token"], "Origin": "http://localhost"}
    return expect(client.post(URL, headers=headers, json=dict(previous=previous, enabled=enabled, confirmed=True)), status)


assert A.DEFAULT_SETTINGS["acmi_enabled"] is False
assert read(owner)["enabled"] is False
expect(owner.get("/api/staff/acmi"), 404)
baseline = {"acmi_min_rate_cents": 920000, "acmi_max_rate_cents": 1070000,
            "unrelated": {"preserve": ["synthetic", 42]}}
A.save_json(A.SETTINGS_PATH, baseline)
assert read(owner)["enabled"] is False
A.save_json(A.SETTINGS_PATH, dict(baseline, acmi_enabled="true"))
assert read(owner)["enabled"] is False
A.save_json(A.SETTINGS_PATH, baseline)

state = read(owner)
headers = {HEADER: state["csrf_token"]}
payload = dict(enabled=True, previous=False, confirmed=True)
anonymous = A.app.test_client()
expect(anonymous.get(URL), 401)
change(anonymous, False, True, 401, headers=headers)
for number in range(3, 8):
    client = sign_in(f"PAC{number:04d}")
    expect(client.get(URL), 403)
    change(client, False, True, 403, headers=headers)
native = A.app.test_client()
native_token = expect(native.post("/api/auth/token", json=dict(pilot_id="PAC0001", password=PASSWORD)))["token"]
expect(native.get(URL, headers={"Authorization": "Bearer " + native_token}), 403)
change(native, False, True, 403, headers={**headers, "Authorization": "Bearer " + native_token})
expect(owner.get(URL, headers={"Origin": "https://synthetic.invalid"}), 403)
for rejected_headers in ({}, {HEADER: "bad"}, {**headers, "Origin": "https://synthetic.invalid"},
                         {**headers, "Origin": "null"}, {**headers, "Sec-Fetch-Site": "cross-site"},
                         {**headers, "Sec-Fetch-Site": "same-site"}):
    change(owner, False, True, 403, headers=rejected_headers)
change(sign_in("PAC0001"), False, True, 403, headers=headers)
for bad_body in ([], {}, dict(payload, enabled=1), dict(payload, enabled="true"),
                 dict(payload, enabled=None), dict(payload, previous=0), dict(payload, confirmed=1),
                 dict(payload, confirmed=False), dict(payload, acmi_min_rate_cents=1)):
    expect(owner.post(URL, headers=headers, json=bad_body), 400)

# The general API still ignores all private ACMI keys.
for client in (owner, sign_in("PAC0002"), sign_in("PAC0006")):
    response = expect(client.post("/api/settings", json={"acmi_enabled": True, "acmi_min_rate_cents": 1,
                                                          "acmi_max_rate_cents": 2}))
    assert response.keys().isdisjoint(A.acmi.DEFAULT_SETTINGS)
assert A.load_json(A.SETTINGS_PATH, None) == baseline
assert audit() == []

now = time.time()
with closing(A.db()) as con, con:
    for pid, flight in (("PAC0003", "PAC1001"), ("PAC0006", "PAC4242")):
        booking = dict(flight_number=flight, aircraft="B738F", airframe="N738PA", mission=A.ROUTES["PAC1001"])
        con.execute("INSERT INTO bookings(pilot_id,data,requested_at) VALUES(?,?,?)",
                    (pid, json.dumps(booking), now))
A.SESSIONS["PAC0006"] = {"remote": {"flight": "PAC4242"}, "remote_seen": now,
                        "remote_status": {"phase": "CRUISE", "live": dict(lat=38, lon=-95, alt_ft=36000,
                                                                          gs=450, on_ground=False)}}


def bookings():
    with closing(A.db()) as con:
        rows = list(map(tuple, con.execute("SELECT * FROM bookings")))
    import speedup
    speedup._store.clear()
    board = expect(anonymous.get("/api/va/board"))
    assert any(row["flight"] == "PAC1001" and row["status"] == "BOOKED" for row in board["departures"])
    assert any(row["flight"] == "PAC4242" and row["status"] == "EN ROUTE" for row in board["arrivals"])
    return rows


before = bookings()
with patch.object(staff_roles, "audit", side_effect=sqlite3.IntegrityError("synthetic audit failure")):
    change(owner, False, True, 500)
with patch.object(A, "save_json", side_effect=OSError("synthetic file failure")):
    change(owner, False, True, 500)
assert A.load_json(A.SETTINGS_PATH, None) == baseline and not audit()

# SQLite rolls the pending audit back if commit fails. Restore the original file before releasing the lock.
record_audit = staff_roles.audit


def fail_commit(con, *args, **kwargs):
    record_audit(con, *args, **kwargs)

    def authorize(action, first, *_):
        return sqlite3.SQLITE_DENY if action == sqlite3.SQLITE_TRANSACTION and first == "COMMIT" else sqlite3.SQLITE_OK

    con.set_authorizer(authorize)


with patch.object(staff_roles, "audit", side_effect=fail_commit):
    change(owner, False, True, 500)
assert A.load_json(A.SETTINGS_PATH, None) == baseline and not audit()

admin = sign_in("PAC0002")
assert not expect(admin.get("/api/auth/me"))["pilot"]["staff_ceo"]
assert change(admin, False, True) == {"enabled": True}
assert A.load_json(A.SETTINGS_PATH, None) == dict(baseline, acmi_enabled=True)
assert read(owner)["enabled"] is True
commercial = expect(owner.get("/api/staff/acmi"))
assert commercial["rate_limits"] == [920000, 1070000]
customer = expect(owner.post("/api/staff/acmi/customers", headers={"X-ACMI-CSRF": commercial["csrf"]},
                             json=dict(code="ACMI", name="Synthetic Customer", active=True)))
change(owner, False, False, 409)
change(owner, True, True)
assert len(audit()) == 1
assert bookings() == before

# A fresh interpreter uses the same settings file and database.
probe = """import app as A, sys
with A.app.test_client() as c:
    assert c.post('/api/auth/login', json=dict(pilot_id='PAC0001', password=sys.argv[1])).status_code == 200
    assert c.get('/api/staff/acmi/settings').json['enabled'] == (sys.argv[2] == 'true')
"""
subprocess.run([sys.executable, "-c", probe, PASSWORD, "true"], cwd=ROOT, check=True)

admin_token = read(admin)["csrf_token"]
revision = expect(owner.get("/api/staff/roles/access/PAC0002"))["authority_revision"]
expect(owner.post("/api/staff/roles/authority", headers=role_csrf,
                  json=dict(pilot_id="PAC0002", staff=False, confirmed=True, revision=revision,
                            reason="Synthetic authority withdrawal")))
change(admin, True, False, 403, headers={HEADER: admin_token})
assert read(owner)["enabled"] is True
assert change(owner, True, False) == {"enabled": False}
assert A.load_json(A.SETTINGS_PATH, None) == dict(baseline, acmi_enabled=False)
expect(owner.get("/api/staff/acmi?availability=1"), 404)
expect(owner.post("/api/staff/acmi/customers", headers={"X-ACMI-CSRF": commercial["csrf"]},
                  json=dict(code="DISABLED", name="Disabled Customer", active=True)), 404)
with closing(A.db()) as con:
    assert con.execute("SELECT name FROM acmi_customers WHERE id=?", (customer["id"],)).fetchone()[0] == "Synthetic Customer"
assert bookings() == before
subprocess.run([sys.executable, "-c", probe, PASSWORD, "false"], cwd=ROOT, check=True)
events = audit()
assert len(events) == 2
assert [(e["actor_pilot_id"], e["before_state"], e["after_state"]) for e in events] == [
    ("PAC0001", {"acmi_enabled": True}, {"acmi_enabled": False}),
    ("PAC0002", {"acmi_enabled": False}, {"acmi_enabled": True}),
]
feature_history = expect(owner.get("/api/staff/features"))["history"]
assert [(e["actor"], e["before"]["effective"], e["after"]["effective"]) for e in feature_history] == [
    ("PAC0001", True, False), ("PAC0002", False, True)]
assert now <= events[1]["timestamp"] <= events[0]["timestamp"] <= time.time()
print("ok  ACMI administration authority, CSRF, confirmation, persistence, audit and booking isolation")
