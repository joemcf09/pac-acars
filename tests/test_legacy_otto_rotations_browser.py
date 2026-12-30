"""Legacy programme tabs, Otto duty preview and SOC conversion in Chromium."""

from contextlib import closing
from datetime import datetime, timezone
import os
from pathlib import Path
from threading import Thread
import time

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from otto_fixtures import stock
from test_legacy_otto_rotations import enable, soc_services
from test_soc_operations import setup
from test_staff_schedules import PASSWORD


def exercise(app, browser, base, tail, folder):
    with browser.new_context(base_url=base, viewport=dict(width=1440, height=1000)) as context:
        context.add_init_script("localStorage.setItem('pac-consent','1')")
        context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(base) else route.abort())
        assert context.request.post("/api/auth/login", data=dict(pilot_id="PAC0001", password=PASSWORD)).ok
        page = context.new_page()
        page.goto("/#staff/programmes")
        expect(page.get_by_role("heading", name="Tours & Rotations")).to_be_visible()
        expect(page.get_by_role("row").filter(has_text="Around the world")).to_be_visible()
        page.get_by_role("tab", name="Legacy Rotations").click()
        pane = page.locator(".programme-management")
        expect(pane.get_by_text("Page 1 of", exact=False)).to_be_visible()
        expect(pane.get_by_role("row").filter(has_text="Pacific gateway")).to_be_visible()
        if folder:
            pane.screenshot(path=str(folder / "programme-workspace.png"), animations="disabled")
        page.get_by_role("searchbox", name="Search").fill("PAC9001")
        row = page.get_by_role("row").filter(has_text="Pacific gateway")
        row.get_by_role("button", name="Inspect").click()
        dialog = page.locator(".programme-editor")
        expect(dialog.get_by_text("PAC9004", exact=True)).to_be_visible()
        dialog.get_by_text("Revision history", exact=True).click()
        expect(dialog.get_by_text("Revision 1 · published", exact=False)).to_be_visible()
        dialog.get_by_role("button", name="Review operating terms").click()
        for i, (kind, minutes) in enumerate((("technical","90"),("commercial","120"),("technical","75"))):
            dialog.get_by_label("Stop type").nth(i).select_option(kind)
            dialog.get_by_label("Minimum ground minutes").nth(i).fill(minutes)
        dialog.get_by_role("checkbox", name="B77F").check()
        dialog.get_by_role("button", name="Save operating review").click()
        page.get_by_role("searchbox", name="Search").fill("PAC9001")
        expect(row).to_contain_text("Operating terms reviewed")
        row.get_by_role("button", name="Inspect").click()
        dialog.get_by_role("link", name="Otto rotation dispatch").click()

        select = page.get_by_label("Published occurrence")
        expect(select).to_be_visible()
        duty = next(option for option in select.locator("option").all() if "Pacific gateway" in option.text_content())
        select.select_option(duty.get_attribute("value"))
        page.get_by_label("Assigned registration").select_option(tail)
        page.get_by_label("Sector planning").select_option("estimated")
        page.get_by_role("button", name="Review rotation release").click()
        preview = page.locator("[data-rotation-review]")
        expect(preview.get_by_role("heading", name="Review complete legacy duty")).to_be_visible()
        expect(preview.get_by_role("table").locator("tbody tr")).to_have_count(4)
        expect(preview.get_by_role("row").filter(has_text="PAC9001")).to_contain_text("technical")
        expect(preview.get_by_role("row").filter(has_text="PAC9003")).to_contain_text("technical")
        if folder:
            page.locator("[data-rotation-release]").screenshot(path=str(folder / "legacy-otto-duty.png"), animations="disabled")

        page.goto("/#staff/schedules?legacy=R1")
        expect(page.get_by_role("heading", name="Prepare SOC rotation draft")).to_be_visible()
        modal = page.get_by_role("region", name="Prepare SOC rotation draft")
        expect(modal.get_by_label("Published legacy rotation")).to_have_value("R1")
        modal.get_by_role("button", name="Preview service mappings").click()
        mismatch = modal.get_by_label("SOC service for sector 1")
        expect(mismatch.locator("option")).to_have_count(3)
        mismatch.select_option(index=1)
        ready = modal.get_by_role("button", name="Create SOC rotation draft")
        expect(ready).to_be_visible()
        if folder:
            modal.screenshot(path=str(folder / "legacy-soc-conversion.png"), animations="disabled")
        ready.click()
        expect(page.get_by_role("row").filter(has_text="Pacific gateway")).to_contain_text("Draft")

        with closing(app.db()) as con, con:
            con.execute("UPDATE soc_operating_mode SET mode='soc' WHERE id=1")
        page.goto("/#staff/programmes")
        page.reload()
        expect(page.locator("#staffBody").get_by_role("heading", name="Tours & Rotations", exact=True)).to_be_visible()
        expect(page.get_by_role("tab", name="Legacy Rotations")).to_be_visible()
        page.set_viewport_size(dict(width=390, height=844))
        assert pane.evaluate("node => node.scrollWidth <= node.clientWidth + 1")
        page.get_by_role("tab", name="Legacy Rotations").click()
        expect(pane.get_by_role("row").filter(has_text="Pacific gateway")).to_be_visible()
        page.goto("/#staff/schedules")
        expect(page.get_by_role("button", name="Operational Rotations", exact=True)).to_be_visible()


if __name__ == "__main__":
    import app

    staff, *_ = setup(app)
    enable(app, staff)
    day = datetime.now(timezone.utc).date()
    soc_services(app, staff, day, ambiguous=True)
    tail, _, _ = stock(app, 1, now=time.time(), destination="KCVG")[0]
    destination = os.environ.get("PAC_LEGACY_ROTATION_SCREENSHOTS")
    folder = Path(destination) if destination else None
    if folder:
        folder.mkdir(parents=True, exist_ok=True)
    server = make_server("127.0.0.1", 0, app.app, threaded=True)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright, playwright.chromium.launch() as browser:
            exercise(app, browser, f"http://127.0.0.1:{server.server_port}", tail, folder)
    finally:
        server.shutdown()
        thread.join()
    print("ok legacy programme tabs, Pacific gateway review, SOC draft mapping and cutover navigation")
