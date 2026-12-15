"""Lock the public PAC shell and its two existing Flask entry points."""
import json
import os
from pathlib import Path
import re
import shutil
import tempfile


ROOT = Path(__file__).resolve().parents[1]
SHELL = (ROOT / "static/index.html").read_bytes()
ENTRIES = ("/", "/static/index.html")


def test_pac_slots():
    html = SHELL.decode()
    assert re.findall(r"<title>(.*?)</title>", html) == [
        "Pagani Air Cargo · Virtual Cargo Airline for MSFS &amp; X-Plane"]
    assert re.findall(r'<meta property="og:site_name" content="([^"]*)">', html) == ["Pagani Air Cargo"]
    organization, = re.findall(r'<script type="application/ld\+json">(.*?)</script>', html)
    assert json.loads(organization)["@type"] == "Organization"
    assert json.loads(organization)["name"] == "Pagani Air Cargo"
    assert html.count('<a class="brand"') == 1
    assert html.count('href="#home" aria-label="Pagani Air Cargo home"') == 1
    assert html.count('<img src="/static/pac-wordmark-white.png" alt="Pagani Air Cargo">') == 1


def check_entries(client, expected):
    for path in ENTRIES:
        page = client.get(path)
        assert page.status_code == 200 and page.data == expected
        assert page.headers["Content-Type"] == "text/html; charset=utf-8"
        assert page.headers["Cache-Control"] == "no-cache"
        assert "Set-Cookie" not in page.headers
        head = client.head(path)
        assert head.status_code == 200 and not head.data and head.content_length == len(expected)
        assert head.headers["ETag"] == page.headers["ETag"]
        cached = client.get(path, headers={"If-None-Match": page.headers["ETag"]})
        assert cached.status_code == 304 and not cached.data
        if expected == SHELL:
            modified = page.headers["Last-Modified"]
            assert client.get(path, headers={"If-Modified-Since": modified}).status_code == 304
    versioned = client.get("/static/index.html?v=123")
    assert versioned.data == expected
    assert versioned.headers["Cache-Control"] == "public, max-age=31536000, immutable"


def test_pac_delivery(monkeypatch):
    # The PAC runner starts a fresh interpreter per file. Also isolate direct pytest runs.
    with tempfile.TemporaryDirectory() as data:
        monkeypatch.setenv("PAC_DATA_DIR", data)
        shutil.copy2(ROOT / "data/runways.json", data)
        import app

        client = app.app.test_client()
        monkeypatch.setattr(app, "STAGING", False)
        check_entries(client, SHELL)
        for name in ("pac-logo.png", "pac-wordmark-white.png", "pac-wordmark-red.png",
                     "pac-share.jpg", "pac-signature.png", "favicon.png"):
            assert client.get("/static/" + name).data == (ROOT / "static" / name).read_bytes()
        assert client.get("/api/bootstrap").json["guest"]
        assert client.get("/api/staff/overview").status_code == 401
        monkeypatch.setattr(app, "STAGING", True)
        for path in ENTRIES:
            marked = client.get(path)
            assert marked.headers["X-Robots-Tag"] == "noindex, nofollow"
            assert marked.data.count(b'<div id="pac-test-banner"') == 1
            assert b"<title>[TEST] Pagani Air Cargo" in marked.data


def manifest(**changes):
    return json.dumps({"schemaVersion": 1, "presentationApi": 1, "revision": 7, "id": "fixture-one",
                       "displayName": 'Fixture "Élan" & Partners', "metaTitle": "A & B's flights · 試験",
                       **changes}).encode()


def test_manifest_validation(tmp_path, caplog):
    from display_identity import Identity, resolve

    path = tmp_path / "display_identity.json"
    static = ROOT / "static"
    assert resolve(tmp_path, static) is None and not list(tmp_path.iterdir())
    path.write_bytes(manifest())
    assert resolve(tmp_path, static) == Identity(7, 'Fixture "Élan" & Partners', "A & B's flights · 試験")
    invalid = [b"{}", b"null", b"[]", b"\xff", b"{", b"[" * 2000 + b"]" * 2000,
               manifest() + b" " * 32768, b'{"id":"other",' + manifest()[1:]]
    for field in json.loads(manifest()):
        partial = json.loads(manifest())
        del partial[field]
        invalid.append(json.dumps(partial).encode())
    for field, cases in {
        "id": ["../x", "pac", "pac-default", "X", "1", "a" * 33, None],
        "revision": [False, 0, 1.0, 2147483648, float("nan"), float("inf")],
        "schemaVersion": [True, 2], "presentationApi": [0, 2, "1"],
        "metaTitle": ["", "x" * 111, "pac-test-banner", "\ud800", "x\n", "javascript:alert(1)"],
        "displayName": [" leading", " ", "x" * 65, None, [], "<svg>", "A\u202eB", "x\0y", "https://example.org"],
        "asset": ["//remote.invalid/a"], "css": ["body{}"], "staff": [True], "settings": ["private-fixture"],
    }.items():
        invalid.extend(manifest(**{field: value}) for value in cases)
    for raw in invalid:
        path.write_bytes(raw)
        assert resolve(tmp_path, static) is None
        assert path.read_bytes() == raw
    assert "private-fixture" not in caplog.text


def test_unavailable_resources(tmp_path):
    from display_identity import resolve

    path = tmp_path / "display_identity.json"
    path.write_bytes(manifest())
    assert resolve(tmp_path, tmp_path) is None
    path.rename(tmp_path / "original")
    if os.name != "nt":
        path.symlink_to(tmp_path / "original")
        assert resolve(tmp_path, ROOT / "static") is None
        path.unlink()
    path.mkdir()
    assert resolve(tmp_path, ROOT / "static") is None
