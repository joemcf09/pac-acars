"""Ordinary session and ACARS authentication use their own startup responses."""
import os
from pathlib import Path
import shutil
import sys
import tempfile
from contextlib import closing
from unittest.mock import patch

from flask import Flask, jsonify

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
PASSWORD = "Cache-Test-Session-42"
BOOTSTRAP = "/api/bootstrap"


def check_startup():
    import app
    import auth
    import company

    staff = app.app.test_client()
    assert staff.post("/api/auth/setup", json={"password": PASSWORD}).status_code == 200
    with closing(app.db()) as con, con:
        con.execute("INSERT INTO pilots (id,name,status,hub) VALUES ('PAC9901','Cache Test Pilot','Active','KCVG')")
        company.assign(con, "PAC9901", "creative", "PAC0001")
    auth._set_password("PAC9901", PASSWORD)
    member = app.app.test_client()
    credentials = {"pilot_id": "PAC9901", "password": PASSWORD}
    assert member.post("/api/auth/login", json=credentials).status_code == 200
    native = app.app.test_client()
    key = native.post("/api/auth/token", json=credentials).json["token"]
    guest = app.app.test_client()

    for browser, pid in ((staff, "PAC0001"), (member, "PAC9901")):
        first = browser.get(BOOTSTRAP)
        second = browser.get(BOOTSTRAP)
        assert first.headers.get("X-PAC-Cache") == "miss"
        assert second.headers.get("X-PAC-Cache") == "hit"
        for response in (first, second):
            assert response.json["profile"]["pilot_id"] == pid
            assert response.cache_control.private and response.cache_control.no_store
    assert guest.get(BOOTSTRAP).json["guest"] is True

    response = native.get(BOOTSTRAP, headers={"Authorization": f"Bearer {key}"})
    assert response.json["profile"]["pilot_id"] == "PAC9901"
    assert "X-PAC-Cache" not in response.headers
    assert response.cache_control.private and response.cache_control.no_store
    assert member.get("/api/staff/news").status_code == 200
    assert member.get("/api/staff/overview").status_code == 403
    with closing(app.db()) as con, con:
        con.execute("UPDATE pilots SET status='Suspended' WHERE id='PAC9901'")
    assert member.get(BOOTSTRAP).json["guest"] is True
    assert member.get("/api/staff/news").status_code == 401
    assert staff.get(BOOTSTRAP).json["profile"]["pilot_id"] == "PAC0001"
    assert guest.get(BOOTSTRAP).json["guest"] is True


def check_cache_disabled():
    import speedup

    web = Flask(__name__)
    web.add_url_rule(BOOTSTRAP, view_func=lambda: jsonify(guest=True))
    with patch.dict(os.environ, {"PAC_SPEEDUP": "0"}):
        speedup.init(web)
    response = web.test_client().get(BOOTSTRAP)
    assert response.json == {"guest": True}
    assert "X-PAC-Cache" not in response.headers
    assert response.cache_control.private and response.cache_control.no_store


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="pac-cache-auth-") as directory:
        with patch.dict(os.environ, {"PAC_DATA_DIR": directory, "PAC_STAGING": "1", "PAC_SPEEDUP": "1"}):
            shutil.copy2(Path(__file__).resolve().parents[1] / "data" / "runways.json", directory)
            check_startup()
            check_cache_disabled()
    print("Cache authentication checks passed.")
