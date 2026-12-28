"""Feature management authorization, configuration continuity and concurrent writes."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if len(sys.argv) == 1:
    with tempfile.TemporaryDirectory(prefix="pac-feature-management-") as temp:
        data_dir = Path(temp)
        shutil.copy2(ROOT / "data/runways.json", data_dir / "runways.json")
        sys.exit(subprocess.run([sys.executable, __file__, "--isolated"], cwd=ROOT,
                                env=dict(os.environ, PAC_DATA_DIR=temp)).returncode)
sys.path.insert(0, str(ROOT))

import app as A
import auth
import company
import staff_features

PATH = "/api/staff/features"
PASSWORD = "Synthetic-Feature-Directory-2026"
owner = A.app.test_client()
assert owner.post("/api/auth/setup", json={"password": PASSWORD}).status_code == 200


def person(number, role=None):
    pid = f"PAC{number:04}"
    with closing(A.db()) as con, con:
        con.execute("""INSERT INTO pilots(id,name,hub,joined,status,checkride,staff)
                    VALUES (?,?, 'KCVG', 1767225600, 'Active', 'Passed', 0)""",
                    (pid, f"Synthetic {role or number}"))
        if role:
            company.assign(con, pid, role)
    auth._set_password(pid, PASSWORD)
    return login(pid)


def login(pid="PAC0001"):
    client = A.app.test_client()
    assert client.post("/api/auth/login", json={"pilot_id": pid, "password": PASSWORD}).status_code == 200
    return client


def get(client):
    response = client.get(PATH)
    assert response.status_code == 200, response.json
    assert response.headers["Cache-Control"] == "private, no-store"
    return response.json


def entry(snapshot, key):
    return next(row for row in snapshot["features"] if row["id"] == key)


def post(client, snapshot, key, state, **changes):
    headers = changes.pop("headers", {"X-Staff-Feature-Confirmation": snapshot["confirmation"]})
    payload = {"id": key, "enabled": state, "confirmed": True, "reason": "Synthetic acceptance",
               "revision": entry(snapshot, key)["revision"], **changes}
    return client.post(PATH, json=payload, headers=headers)


admin = person(2)
observer = person(3, "staff_observer")
scheduler = person(4, "scheduler")
dispatcher = person(5, "dispatcher")
pilot = person(6)
custom = person(7)
role_headers = {"X-Role-CSRF": owner.get("/api/staff/roles").json["csrf_token"]}
custom_role = owner.post("/api/staff/roles/catalogue", headers=role_headers,
                         json={"operation": "create", "title": "Synthetic programme desk",
                               "grants": ["schedules.flights.view"], "stipend_cents": 0})
assert custom_role.status_code == 200, custom_role.json
assert owner.post("/api/staff/roles", headers=role_headers,
                  json={"pilot_id": "PAC0007", "role": custom_role.json["role_id"]}).status_code == 200


def set_site_authority(staff):
    access = owner.get("/api/staff/roles/access/PAC0002").json
    response = owner.post("/api/staff/roles/authority", headers=role_headers,
                          json={"pilot_id": "PAC0002", "staff": staff, "confirmed": True,
                                "reason": "Synthetic ADM-01 check", "revision": access["authority_revision"]})
    assert response.status_code == 200, response.json


assert admin.get(PATH).status_code == 403
set_site_authority(True)
assert admin.get("/api/auth/me").json["pilot"]["staff"] is True
assert admin.get("/api/staff/backup/download").status_code == 403
assert admin.get("/api/staff/roles/authority").status_code == 403
now = time.time()
with closing(A.db()) as con, con:
    for pid, flight in (("PAC0005", "PAC1001"), ("PAC0006", "PAC4242")):
        booking = {"flight_number": flight, "aircraft": "B738F", "mission": A.ROUTES["PAC1001"]}
        con.execute("INSERT INTO bookings(pilot_id,data,requested_at) VALUES (?,?,?)", (pid, json.dumps(booking), now))
    previous_bookings = list(map(tuple, con.execute("SELECT * FROM bookings ORDER BY pilot_id")))
tracking = {"remote": {"flight": "PAC4242"}, "remote_seen": now, "remote_status": {"phase": "CRUISE"}}
A.SESSIONS["PAC0006"] = tracking.copy()

snapshot = get(owner)
assert all(row["configured"] is row["default"] for row in snapshot["features"])
assert entry(snapshot, "acmi_enabled")["mode"] == "workflow"
assert A.app.test_client().get(PATH).status_code == 401
for scoped in (observer, scheduler, dispatcher, pilot, custom):
    assert scoped.get(PATH).status_code == 403
    assert post(scoped, snapshot, "shop_enabled", False).status_code == 403
assert post(admin, snapshot, "shop_enabled", False).status_code == 403

# Model the older cookie by removing only the token from a normally authenticated session.
previous = get(admin)
with admin.session_transaction() as cookie:
    del cookie["hoppie_csrf_scope"]
    identity = dict(cookie)
assert post(admin, previous, "shop_enabled", False).status_code == 403
assert admin.get(PATH, headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
with admin.session_transaction() as cookie:
    assert dict(cookie) == identity
restored = get(admin)
with admin.session_transaction() as cookie:
    assert {key: value for key, value in cookie.items() if key != "hoppie_csrf_scope"} == identity
assert restored["confirmation"] != previous["confirmation"]
assert post(admin, previous, "shop_enabled", False).status_code == 403
assert post(admin, restored, "shop_enabled", True).status_code == 200
invalid_session = login()
with invalid_session.session_transaction() as cookie:
    cookie["pilot_subject"] = "stale-identity"
response = invalid_session.get(PATH)
assert response.status_code in (401, 403)
assert "sign in" in response.get_data(as_text=True).lower()
assert post(owner, snapshot, "shop_enabled", False, headers={}).status_code == 403
assert post(owner, snapshot, "shop_enabled", False,
            headers={"X-Staff-Feature-Confirmation": snapshot["confirmation"],
                     "Origin": "https://other.example"}).status_code == 403
assert post(owner, snapshot, "shop_enabled", False, id="settings.json").status_code == 400
assert post(owner, snapshot, "shop_enabled", "false").status_code == 400
assert post(owner, snapshot, "shop_enabled", False, extra=True).status_code == 400
assert post(owner, snapshot, "acmi_enabled", True).status_code == 400
assert post(owner, snapshot, "directional_cargo_demand", True).status_code == 409
assert post(owner, snapshot, "volumetric_loading", True).status_code == 200
assert post(owner, get(owner), "directional_cargo_demand", True).status_code == 200
assert post(owner, get(owner), "volumetric_loading", False).status_code == 409
assert post(owner, get(owner), "directional_cargo_demand", False).status_code == 200
assert post(owner, get(owner), "volumetric_loading", False).status_code == 200
assert owner.post("/api/settings", json={"acmi_enabled": True}).status_code == 200
assert entry(get(owner), "acmi_enabled")["effective"] is False

# Two separately signed-in administrators compare against the same revision.
owner2 = login()
snapshot = get(owner2)
admin_snapshot = get(admin)
with ThreadPoolExecutor(2) as pool:
    outcomes = [pool.submit(post, client, base, "shop_enabled", False)
                for client, base in [(owner2, snapshot), (admin, admin_snapshot)]]
    assert sorted(result.result().status_code for result in outcomes) == [200, 409]
assert post(owner2, snapshot, "shop_enabled", False).status_code == 409
assert entry(get(owner), "shop_enabled")["effective"] is False
assert owner.get("/api/staff/shop/products").json["enabled"] is False
assert len([row for row in get(owner)["history"] if row["id"] == "shop_enabled"]) == 1

# A failed atomic publication cannot leave a success audit row.
before = get(owner)
with patch.object(A, "save_json", side_effect=OSError("synthetic write failure")):
    assert post(owner, before, "shop_enabled", True).status_code == 503
assert get(owner)["history"] == before["history"]
assert A.settings()["shop_enabled"] is False
assert owner.post("/api/settings", json={"shop_enabled": True}).status_code == 200
assert get(owner)["history"][0]["after"]["reason"] == "Existing PAC settings workflow"
assert post(owner, before, "shop_enabled", True).status_code == 409

# Daily service evidence is visible before the Site Administrator explicitly
# enables its contribution to new warehouse demand.
available = A.cargo_supply.AVAILABILITY_SETTING
unified = A.cargo_orders.SETTING
assert entry(get(owner), available)["configured"] is False
assert post(owner, get(owner), available, True).status_code == 409
assert owner.post("/api/settings", json={available: True}).status_code == 403
allocation, dispatch = A.cargo_supply.ALLOCATION_SETTING, A.cargo_network.DISPATCH_SETTING
for policy in (allocation, dispatch):
    assert entry(get(owner), policy)["effective"] is False
    assert post(owner, get(owner), policy, True).status_code == 409
    assert owner.post("/api/settings", json={policy: True}).status_code == 403
assert post(owner, get(owner), unified, True).status_code == 200
for policy, other in ((allocation, dispatch), (dispatch, allocation)):
    assert post(admin, get(admin), policy, True).status_code == 200
    assert entry(get(admin), policy)["effective"] is True
    assert entry(get(admin), other)["effective"] is False
    assert post(admin, get(admin), unified, False).status_code == 409
    assert post(admin, get(admin), policy, False).status_code == 200
    assert entry(get(admin), policy)["effective"] is False

def service_evidence():
    response = owner.post("/api/staff/cargo-demand/preview", json={"origin":"VHHH","destination":"KCVG","date":"2026-11-10"})
    assert response.status_code == 200, response.json
    return response.json["current"]

pending = service_evidence()
assert pending["schedule_independent"] is False
assert all(leg["daily_available"] for leg in pending["routes"][0]["evidence"])
assert post(owner, get(owner), available, True).status_code == 200
enabled = service_evidence()
assert enabled["schedule_independent"] is True
assert enabled["tender_lbs_day"] == pending["tender_lbs_day"]
assert enabled["routes"][0]["profiled_lbs_day"] == 0
assert all(leg["daily_available"] and leg["published_per_day"] == leg["completed"] == 0
           for leg in enabled["routes"][0]["evidence"])
assert post(owner, get(owner), unified, False).status_code == 409
assert post(owner, get(owner), available, False).status_code == 200
assert post(owner, get(owner), unified, False).status_code == 200
assert [row["after"]["effective"] for row in get(owner)["history"] if row["id"] == available] == [False, True]

# A newly started process uses the same authoritative values.
assert post(owner, get(owner), "auto_ferry_enabled", False).status_code == 200
subprocess.run([sys.executable, "-c", "import app; assert app.settings()['auto_ferry_enabled'] is False"],
               cwd=ROOT, check=True)
set_site_authority(False)
assert admin.get(PATH).status_code == 403
assert post(admin, admin_snapshot, "shop_enabled", True).status_code == 403
with closing(A.db()) as con:
    assert list(map(tuple, con.execute("SELECT * FROM bookings ORDER BY pilot_id"))) == previous_bookings
assert A.SESSIONS["PAC0006"] == tracking
assert staff_features.DIRECT.keys() <= A.DEFAULT_SETTINGS.keys()
print("ok  Staff feature settings, confirmation, authorization, revision, audit and restart")
