"""Exercise the credential store and administration independently of the external wire contract."""

from contextlib import closing
from pathlib import Path
import sqlite3
import sys
import time


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

PASSWORD = "Planning-fixture-admin-123"
ADMIN = "/api/staff/planning-api"
CONNECTIVITY = "/api/planning/v1/manifest"
SCOPE = "planning:manifest"


def test_planning_credentials_and_operational_boundary(tmp_path, monkeypatch):
    import app as A
    import auth
    import planning_credentials as keys

    monkeypatch.setenv("PAC_PLANNING_ALLOW_LOCAL_HTTP", "1")
    admin, visitor = A.app.test_client(), A.app.test_client()
    assert admin.post("/api/auth/setup", json={"password": PASSWORD}).status_code == 200
    assert visitor.get(ADMIN).status_code == 401
    assert admin.get(ADMIN, headers={"Origin": "https://external.invalid"}).status_code == 403
    assert admin.get(ADMIN, environ_overrides={"REMOTE_ADDR": "192.0.2.20"}).status_code == 403
    assert admin.patch(ADMIN + "/config", json={"enabled": True}).status_code == 200
    assert admin.post(ADMIN, data=b"x" * 4097, content_type="application/json").status_code == 400
    payload = {"name": "Synthetic APS", "description": "Isolated acceptance", "scopes": [SCOPE],
               "expires_at": None, "enabled": True}
    assert admin.post(ADMIN, json={**payload, "scopes": ["staff:all"]}).status_code == 400
    created = admin.post(ADMIN, json=payload)
    assert created.status_code == 201 and "no-store" in created.headers["Cache-Control"]
    result = created.json
    old, credential = result["token"], result["credential"]
    key_path = ADMIN + "/keys/" + credential["id"]
    assert "verifier" not in credential
    assert admin.post(ADMIN, json={**payload, "description": old}).status_code == 400

    def verify(token, accepted):
        A.planning_api_service.limits._counts.clear()
        response = visitor.get(CONNECTIVITY, headers={"Authorization": "Bearer " + token})
        assert response.status_code == (200 if accepted else 401) and token.encode() not in response.data

    verify(old, True)
    verify("SYNTHETIC-BAD-CREDENTIAL-9", False)
    for route, method in (("/api/staff/fleet", "GET"), ("/api/acars/app/live", "POST"),
                          ("/api/staff/schedules", "POST"), ("/api/fleet", "GET")):
        assert visitor.open(route, method=method, headers={"Authorization": "Bearer " + old}).status_code == 401
    assert admin.get(ADMIN, headers={"Authorization": "Bearer " + old}).status_code == 401
    assert old.encode() not in admin.get(ADMIN).data

    with closing(A.db()) as con, con:
        stored = con.execute("SELECT verifier FROM planning_api_keys WHERE id=?", (credential["id"],)).fetchone()[0]
        assert stored == keys.digest(old) and stored != old
        con.execute("INSERT INTO pilots(id,name,status) VALUES ('PAC0012','Fixture pilot','Active')")
    auth._set_password("PAC0012", PASSWORD)
    pilot = A.app.test_client()
    assert pilot.post("/api/auth/login", json={"pilot_id": "PAC0012", "password": PASSWORD}).status_code == 200
    assert pilot.get(ADMIN).status_code == 403
    assert pilot.post(ADMIN, json=payload).status_code == 403

    disabled = admin.patch(key_path, json={**payload, "enabled": False, "version": credential["version"]}).json["credential"]
    verify(old, False)
    enabled = admin.patch(key_path, json={**payload, "version": disabled["version"]}).json["credential"]
    verify(old, True)
    rotated = admin.post(key_path + "/rotate", json={"version": enabled["version"]}).json
    replacement = rotated["token"]
    verify(old, False)
    verify(replacement, True)
    assert admin.post(key_path + "/rotate", json={"version": enabled["version"]}).status_code == 409
    with closing(A.db()) as con, con:
        con.execute("UPDATE planning_api_keys SET expires_at=? WHERE id=?", (time.time()-5, credential["id"]))
    verify(replacement, False)
    assert admin.get(ADMIN).json["credentials"][0]["status"] == "expired"
    revoked = admin.post(key_path + "/revoke", json={"version": rotated["credential"]["version"]})
    assert revoked.status_code == 200 and revoked.json["credential"]["status"] == "revoked"
    verify(replacement, False)
    report = admin.get(ADMIN)
    assert old.encode() not in report.data and replacement.encode() not in report.data
    assert {event["action"] for event in report.json["audit"]} >= {"create", "edit", "rotate", "revoke", "api_enabled"}
    with closing(A.db()) as con:
        assert con.execute("SELECT verifier FROM planning_api_keys").fetchone()[0] is None
        original_id = con.execute("SELECT installation_id FROM planning_api_config").fetchone()[0]
        staging_db = tmp_path / "logbook.db"
        with closing(sqlite3.connect(staging_db)) as copied:
            con.backup(copied)
    from deploy.scrub_staging_data import scrub
    scrub(tmp_path)
    with closing(sqlite3.connect(staging_db)) as con:
        assert con.execute("SELECT count(*) FROM planning_api_keys").fetchone()[0] == 0
        assert con.execute("SELECT count(*) FROM planning_api_audit").fetchone()[0] == 0
        new_id, enabled = con.execute("SELECT installation_id,enabled FROM planning_api_config").fetchone()
        assert original_id != new_id and enabled == 0
