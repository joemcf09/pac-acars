"""Staff rotation controls in the existing Schedule Operations Center."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import os
import tempfile
from threading import Thread

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from staff_navigation import open_staff_page
from test_soc_operations import PASSWORD, setup
from test_soc_rotations import definitions, isolated, services


def exercise(app, url):
    owner, *_ = setup(app)
    day = datetime.now(timezone.utc).date() + timedelta(days=1)
    refs, headers = services(app, owner, day, "mixed")
    definitions(owner, refs, headers, day)
    target = os.environ.get("PAC_ROTATION_SCREENSHOTS")
    executable = os.environ.get("PAC_CHROMIUM_EXECUTABLE")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=executable)
        context = browser.new_context(base_url=url, viewport={"width": 1440, "height": 1020})
        context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url) else route.abort())
        assert context.request.post("/api/auth/login", data=dict(pilot_id="PAC0001", password=PASSWORD)).ok
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto("/#staff")
        page.locator("#consentOk").click()
        open_staff_page(page, "schedules")
        page.get_by_role("button", name="Rotations", exact=True).click()
        row = page.get_by_role("row").filter(has_text="Hong Kong through Anchorage to KLAX")
        expect(row.get_by_text("Published")).to_be_visible()
        if target:
            page.screenshot(path=str(Path(target) / "staff-rotations.png"), full_page=True)
        row.get_by_role("button", name="Inspect plan").click()
        editor = page.get_by_role("region", name="Rotation plan")
        expect(editor.get_by_role("combobox", name="Arrival stop").first).to_have_value("technical")
        editor.get_by_role("button", name="Validate rotation").click()
        expect(editor.get_by_text("Mixed · timed with Basic sectors", exact=False)).to_be_visible()
        expect(editor.get_by_text("VHHH–KLAX", exact=False)).to_be_visible()
        if target:
            editor.screenshot(path=str(Path(target) / "staff-rotation-preview.png"))
        editor.get_by_role("button", name="Duplicate", exact=True).click()
        copy = page.get_by_role("row").filter(has_text="KLAX (copy)")
        expect(copy.get_by_text("Draft", exact=True)).to_be_visible()
        row.filter(has_not_text="(copy)").get_by_role("button", name="Inspect plan").click()
        expect(editor.get_by_role("button", name="Deactivate", exact=True)).to_be_visible()
        assert not errors, errors
        browser.close()
    print("ok Staff rotation listing, preview, stop editor, and duplication")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="pac-soc-rot-browser-") as folder:
        app = isolated(Path(folder))
        server = make_server("127.0.0.1", 0, app.app, threaded=True)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            exercise(app, f"http://127.0.0.1:{server.server_port}")
        finally:
            server.shutdown()
            thread.join()
