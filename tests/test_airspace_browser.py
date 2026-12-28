"""Exercise Staff Airspace Management in Chromium without a navigation database."""

import os
from pathlib import Path
import re
import tempfile
from threading import Thread

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from test_soc_operations import PASSWORD, setup
from test_soc_rotations import isolated


def exercise(url):
    expect.set_options(timeout=45000)
    target = os.environ.get("PAC_AIRSPACE_SCREENSHOTS")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=os.environ.get("PAC_CHROMIUM_EXECUTABLE"))
        context = browser.new_context(base_url=url, viewport={"width": 1440, "height": 1000})
        context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url) else route.abort())
        assert context.request.post("/api/auth/login", data=dict(pilot_id="PAC0001", password=PASSWORD)).ok
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on("dialog", lambda dialog: dialog.accept())
        page.goto("/#staff/airspace")
        page.locator("#consentOk").click()
        expect(page.get_by_role("heading", name="Airspace Management")).to_be_visible()
        page.get_by_role("button", name="New restriction").click()
        page.get_by_label("Name", exact=True).fill("Habana FIR · isolated A0060/26")
        page.get_by_label("Find boundary").fill("MUFH")
        page.get_by_role("button", name="Search", exact=True).click()
        expect(page.get_by_role("combobox", name="Boundary search results")).to_contain_text("MUFH")
        page.get_by_role("button", name="Add boundary").click()
        expect(page.get_by_role("button", name="Habana FIR (Havana) ×")).to_be_visible()
        expect(page.locator(".leaflet-overlay-pane path")).to_be_attached()
        page.get_by_role("button", name="Save draft").click()
        page.get_by_role("button", name="Habana FIR · isolated A0060/26").click()
        page.get_by_role("button", name="Preview impact").click()
        expect(page.get_by_role("button", name="Publish reviewed draft")).to_be_enabled()
        if target:
            directory = Path(target)
            directory.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=directory/"desktop.png", full_page=True)
        page.set_viewport_size({"width":390,"height":844})
        expect(page.get_by_role("button", name="Preview impact")).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 2")
        if target:
            page.screenshot(path=Path(target)/"mobile.png", full_page=True)
        page.get_by_role("button", name="Boundary library").click()
        page.get_by_label("Search boundaries").fill("MUFH")
        page.get_by_role("button", name=re.compile(r"^MUFH")).click()
        expect(page.get_by_text("VATSIM VATSpy Data Project contributors", exact=False)).to_be_visible()
        assert not errors, errors
        browser.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="pac-airspace-browser-") as folder:
        site = isolated(Path(folder))
        setup(site)
        server = make_server("127.0.0.1", 0, site.app, threaded=True)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            exercise(f"http://127.0.0.1:{server.server_port}")
        finally:
            server.shutdown()
            thread.join()
