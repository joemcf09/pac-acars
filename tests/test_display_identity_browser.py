"""Check the opt-in shell in real Chromium with only local, synthetic data."""
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
from threading import Thread
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server

from test_display_identity import ENTRIES, ROOT, SHELL, check_entries, manifest
from test_training_board import QuietRequests, register_pilot


def visit(browser, url, path, name, title):
    context = browser.new_context(base_url=url, color_scheme="dark", service_workers="block")
    try:
        context.route("**/*", lambda r: r.continue_() if r.request.url.startswith(url + "/") else r.abort())
        page = context.new_page()
        errors, resources = [], []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on("request", lambda req: resources.append(urlsplit(req.url).path))
        page.add_init_script("""if (self === top) {
          localStorage.setItem('pac-theme', 'auto');
          localStorage.setItem('pac-design', 'classic');
          localStorage.setItem('pac-dispatch-layout', 'fixture');
        }""")
        page.goto(path)
        page.wait_for_selector("#homeRoot > *")
        assert page.title() == title
        assert page.locator('meta[property="og:site_name"]').get_attribute("content") == name
        assert json.loads(page.locator('script[type="application/ld+json"]').text_content())["name"] == name
        assert page.locator("a.brand").get_attribute("aria-label") == name + " home"
        assert page.locator("a.brand img").get_attribute("alt") == name
        assert page.locator("a.brand img").get_attribute("src") == "/static/pac-wordmark-white.png"
        assert page.evaluate("""() => [document.documentElement.dataset.design, document.documentElement.dataset.theme,
            localStorage['pac-design'], localStorage['pac-theme'], localStorage['pac-dispatch-layout']]""") == [
                "classic", "dark", "classic", "auto", "fixture"]
        assert not errors, errors
        assert "/static/app.js" in resources and not any("identity" in r for r in resources)
        return page.evaluate("""() => [...document.querySelectorAll('script[src],link[href]')]
            .map(x => x.getAttribute('src') || x.getAttribute('href'))""")
    finally:
        context.close()


def exercise(data):
    path = data / "display_identity.json"
    path.write_bytes(manifest())
    sys.path.insert(0, str(ROOT))
    import app
    import display_identity

    register_pilot(app)
    client = app.app.test_client()
    assert app._display_page is not None
    check_entries(client, app._display_page.body)
    assert client.get("/api/staff/overview").status_code == 401
    assert b"fixture-one" not in client.get("/api/va/home").data
    app.STAGING = True
    for entry in ENTRIES:
        marked = client.get(entry)
        assert marked.data.count(b'pac-test-banner') == 1
        assert b"<title>[TEST] A &amp; B" in marked.data
    app.STAGING = False

    server = make_server("127.0.0.1", 0, app.app, threaded=True, request_handler=QuietRequests)
    Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}"
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            labels = json.loads(manifest())
            custom = [visit(browser, url, entry, labels["displayName"], labels["metaTitle"]) for entry in ENTRIES]
            path.write_bytes(manifest(css="unsupported"))
            # Simulate a fresh startup snapshot without changing the running server's routes.
            app._display_page = display_identity.load_page(path, ROOT / "static")
            check_entries(client, SHELL)
            pac = visit(browser, url, "/", "Pagani Air Cargo", "Pagani Air Cargo · Virtual Cargo Airline for MSFS & X-Plane")
            assert custom == [pac, pac]
            browser.close()
    finally:
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp:
        os.environ["PAC_DATA_DIR"] = temp
        shutil.copy2(ROOT / "data/runways.json", temp)
        exercise(Path(temp))
    print("ok  PAC and synthetic display identity, both entry URLs and invalid fallback")
