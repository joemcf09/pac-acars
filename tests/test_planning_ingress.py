"""Check the real public WSGI ingress and the Planning API transport boundary."""
from contextlib import closing
from http.client import HTTPConnection
import json
import sys
from unittest.mock import patch

import pytest

from planning_test_ingress import public_backend
from test_planning_credentials import ADMIN, CONNECTIVITY, PASSWORD

# The same deliberately invalid value is used on every transport. A secure
# request reaches authentication (401); an insecure one stops at HTTPS (403).
AUTH = {"Authorization": "Bearer synthetic-invalid-transport-probe"}


@pytest.fixture
def public_app(monkeypatch):
    pytest.importorskip("waitress")
    monkeypatch.setenv("PAC_PUBLIC", "1")
    monkeypatch.delenv("PAC_PLANNING_ALLOW_LOCAL_HTTP", raising=False)
    import app
    return app


@pytest.mark.skipif(sys.platform != "linux", reason="Uses an alternate Linux loopback source address")
def test_waitress_accepts_forwarding_only_from_the_protected_ingress(public_app):
    app = public_app
    observed = []
    original = app.app.wsgi_app

    def observe(environ, start_response):
        observed.append((environ["wsgi.url_scheme"], environ["REMOTE_ADDR"], environ["HTTP_HOST"]))
        return original(environ, start_response)

    def request(port, peer, headers):
        client = HTTPConnection("127.0.0.1", port, timeout=5, source_address=(peer, 0))
        with closing(client):
            client.request("GET", CONNECTIVITY, headers={"Host": "pac.example.test", **AUTH, **headers})
            response = client.getresponse()
            return response.status, json.loads(response.read())["error"]["code"]

    # A separate loopback source address stands in for an untrusted socket peer.
    with patch.object(app.app, "wsgi_app", observe), public_backend(app) as port:
        assert request(port, "127.0.0.1", {}) == (403, "insufficient_scope")
        forwarded = {"X-Forwarded-Proto": "https", "X-Forwarded-For": "192.0.2.17, 198.51.100.23",
                     "X-Forwarded-Host": "different.example.test"}
        assert request(port, "127.0.0.2", forwarded) == (403, "insufficient_scope")
        assert observed[-1] == ("http", "127.0.0.2", "pac.example.test")
        assert request(port, "127.0.0.1", forwarded) == (401, "invalid_token")
        assert observed[-1] == ("https", "198.51.100.23", "pac.example.test")
        assert request(port, "127.0.0.1", {**forwarded, "X-Forwarded-Proto": "http"}) == (403, "insufficient_scope")
        assert request(port, "127.0.0.1", {"Forwarded": "proto=https"}) == (403, "insufficient_scope")


def test_https_roles_same_origin_and_local_exception(public_app, monkeypatch):
    app = public_app
    import auth
    import company

    https, http = "https://pac.example.test", "http://pac.example.test"
    founder = app.app.test_client()
    assert founder.post("/api/auth/setup", base_url=https, json={"password": PASSWORD}).status_code == 200
    accounts = [("PAC0002", 1, None, 200), ("PAC0003", 0, "ceo", 200),
                ("PAC0004", 0, "scheduler", 403), ("PAC0005", 0, "staff_observer", 403),
                ("PAC0006", 0, None, 403)]
    with closing(app.db()) as con, con:
        for pilot, staff, role, _ in accounts:
            con.execute("INSERT INTO pilots(id,name,staff,status) VALUES (?,?,?,'Active')", (pilot, pilot, staff))
            if role:
                company.assign(con, pilot, role)
    for pilot, _, _, expected in accounts:
        auth._set_password(pilot, PASSWORD)
        client = app.app.test_client()
        login = client.post("/api/auth/login", base_url=https, json={"pilot_id": pilot, "password": PASSWORD})
        assert login.status_code == 200 and "Secure" in login.headers["Set-Cookie"]
        assert client.get(ADMIN, base_url=https).status_code == expected
        assert client.patch(ADMIN + "/config", base_url=https, json={"enabled": True},
                            headers={"Origin": "https://different.example.test"}).status_code == 403

    guest = app.app.test_client()
    assert guest.get(ADMIN, base_url=https).status_code == 401
    assert guest.get(CONNECTIVITY, base_url=https, headers=AUTH).status_code == 401
    assert guest.get(CONNECTIVITY, base_url=http, headers={**AUTH, "X-Forwarded-Proto": "https"}).status_code == 403
    monkeypatch.setenv("PAC_PLANNING_ALLOW_LOCAL_HTTP", "1")
    assert guest.get(CONNECTIVITY, headers=AUTH).status_code == 403
    monkeypatch.setitem(app.app.config, "SESSION_COOKIE_SECURE", False)
    assert guest.get(CONNECTIVITY, headers=AUTH).status_code == 401
    assert guest.get(CONNECTIVITY, headers=AUTH, environ_overrides={"REMOTE_ADDR": "192.0.2.11"}).status_code == 403
    assert guest.get(CONNECTIVITY, base_url=http, headers=AUTH).status_code == 403
