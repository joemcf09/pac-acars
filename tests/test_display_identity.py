"""Lock the public PAC shell and its two existing Flask entry points."""
import json
import os
from pathlib import Path
import re
import shutil
import sys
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
        loaded = "display_identity" in sys.modules
        import app

        assert ("display_identity" in sys.modules) == loaded
        assert not app.DISPLAY_IDENTITY_PATH.exists()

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
    assert resolve(path, static) is None and not list(tmp_path.iterdir())
    path.write_bytes(manifest())
    assert resolve(path, static) == Identity(7, 'Fixture "Élan" & Partners', "A & B's flights · 試験")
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
        assert resolve(path, static) is None
        assert path.read_bytes() == raw
    assert "private-fixture" not in caplog.text


def test_unavailable_resources(tmp_path):
    from display_identity import resolve

    path = tmp_path / "display_identity.json"
    path.write_bytes(manifest())
    assert resolve(path, tmp_path) is None
    path.rename(tmp_path / "original")
    if os.name != "nt":
        path.symlink_to(tmp_path / "original")
        assert resolve(path, ROOT / "static") is None
        path.unlink()
    path.mkdir()
    assert resolve(path, ROOT / "static") is None


def test_projection_and_drift(tmp_path):
    from display_identity import load_page

    static = tmp_path / "static"
    static.mkdir()
    for image in ("pac-logo.png", "pac-wordmark-white.png", "pac-wordmark-red.png", "favicon.png", "pac-share.jpg"):
        shutil.copy2(ROOT / "static" / image, static)
    path = tmp_path / "display_identity.json"
    index = static / "index.html"
    index.write_bytes(SHELL)
    path.write_bytes(manifest())
    page = load_page(path, static)
    name = b"Fixture &quot;\xc3\x89lan&quot; &amp; Partners"
    expected = SHELL.replace(b"Pagani Air Cargo \xc2\xb7 Virtual Cargo Airline for MSFS &amp; X-Plane",
                             "A &amp; B&#x27;s flights · 試験".encode())
    for attr in (b'content', b'aria-label', b'alt'):
        old = attr + b'="Pagani Air Cargo' + (b' home' if attr == b'aria-label' else b'') + b'"'
        assert expected.count(old) == 1
        expected = expected.replace(old, old.replace(b"Pagani Air Cargo", name))
    expected = expected.replace(b'"name":"Pagani Air Cargo"', r'"name":"Fixture \"Élan\" \u0026 Partners"'.encode())
    assert page.body == expected
    assert json.loads(re.search(rb'ld\+json">(.*?)</script>', page.body)[1])["name"] == json.loads(manifest())["displayName"]
    assert load_page(path, static) == page
    for change in ({"revision": 8}, {"displayName": "A different fixture"}):
        path.write_bytes(manifest(**change))
        assert load_page(path, static).etag != page.etag
    path.write_bytes(manifest())
    index.write_bytes(SHELL + b"\n")
    assert load_page(path, static).etag != page.etag
    for line in SHELL.splitlines(keepends=True):
        if line.lstrip().startswith((b'<title>', b'<meta property="og:site_name"', b'<script type="application/ld+json"', b'<a class="brand"')):
            for changed in (b"", line * 2, line.replace(b"Pagani Air Cargo", b"unexpected")):
                index.write_bytes(SHELL.replace(line, changed))
                assert load_page(path, static) is None
    index.write_bytes(SHELL)
    (static / "pac-wordmark-white.png").unlink()
    assert load_page(path, static) is None
