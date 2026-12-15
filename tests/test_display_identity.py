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
