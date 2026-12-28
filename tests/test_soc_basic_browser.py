"""Chromium acceptance for the SOC Basic editor, publication and pilot planner."""
from pathlib import Path
from threading import Thread
import os
import shutil
import tempfile
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from staff_navigation import open_staff_page
from test_soc_operations import PASSWORD, change_policy, setup, switch


def exercise(app, url, staff):
    from otto_fixtures import stock
    import time

    alternative, = stock(app, 1, now=time.time(), origin="KCVG", destination="KCLT", aircraft="MD11F")
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        ctx = browser.new_context(base_url=url, viewport={"width": 1366, "height": 950})
        ctx.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url) else route.abort())
        assert ctx.request.post("/api/auth/login", data=dict(pilot_id="PAC0001", password=PASSWORD)).ok
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto("/#staff")
        page.locator("#consentOk").click()
        open_staff_page(page, "schedules")
        page.get_by_role("button", name="New schedule", exact=True).click()
        editor = page.get_by_role("region", name="New Basic service")
        expect(editor.get_by_label("Scheduling model", exact=True)).to_have_value("basic")
        expect(editor.get_by_label("Aircraft assignment", exact=True)).to_have_value("flexible")
        expect(editor.get_by_text("Operating pattern")).to_have_count(0)
        editor.get_by_text("Advanced settings", exact=True).click()
        editor.get_by_label("Custom service name", exact=True).fill("Flexible Chromium Cargo")
        editor.get_by_label("Flight number").fill("901")
        editor.get_by_label("Departure airport").fill("KCVG")
        editor.get_by_label("Arrival airport").fill("KCLT")
        editor.get_by_label("Estimated block", exact=True).fill("01:35")
        editor.get_by_role("checkbox", name="B733F", exact=False).first.check()
        editor.get_by_role("button", name="Preview publication").click()
        editor.get_by_role("button", name="Preview changes").click()
        expect(editor.get_by_text("0 projected sectors", exact=False)).to_be_visible()
        editor.get_by_role("button", name="Publish service", exact=True).click()
        expect(editor).to_have_count(0)
        row = page.get_by_role("row").filter(has_text="Flexible Chromium Cargo")
        expect(row.get_by_text("published", exact=True)).to_be_visible()
        assert switch(staff, "soc", source=())["mode"] == "soc"
        page.goto("/#missions")
        page.get_by_role("tab", name="Schedule Network", exact=True).click()
        card = page.get_by_role("button", name="Flexible Chromium Cargo", exact=False)
        expect(card).to_contain_text("Basic · Flexible departure")
        card.click()
        expect(page.get_by_text("Basic · Flexible departure", exact=True).last).to_be_visible()
        types = page.get_by_role("radiogroup", name="Aircraft", exact=True)
        expect(types.get_by_role("radio").first).to_have_attribute("value", "B733F")
        md11 = page.locator('input[name="ac"][value="MD11F"]')
        types.locator("label").filter(has=md11).click()
        expect(md11).to_be_checked()
        tail = page.get_by_role("radiogroup", name="Airframe", exact=True).locator(f'[value="{alternative[0]}"]')
        expect(tail).to_be_enabled()
        tail.check()
        expect(tail).to_be_checked()
        assert not errors, errors
        browser.close()
    print("ok Chromium Basic authoring, publication and pilot planner")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="pac-soc-basic-browser-") as folder:
        os.environ["PAC_DATA_DIR"] = folder
        shutil.copy2(Path(__file__).resolve().parents[1] / "data/runways.json", folder)
        import app
        staff, *_ = setup(app)
        change_policy(staff, default_scheduling_model="basic", allow_new_advanced=True)
        server = make_server("127.0.0.1", 0, app.app, threaded=True)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            exercise(app, f"http://127.0.0.1:{server.server_port}", staff)
        finally:
            server.shutdown()
            thread.join()
