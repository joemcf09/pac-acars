"""Chromium coverage for Basic numbering and the SOC bulk editor."""
import csv
from pathlib import Path
from threading import Thread
import os
import shutil
import tempfile

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from staff_navigation import open_staff_page
from test_soc_03a import BLOCKS
from test_soc_operations import PASSWORD, change_policy, setup


def exercise(app, url):
    expect.set_options(timeout=15000)
    owner, *_ = setup(app)
    change_policy(owner, default_scheduling_model="basic", allow_new_advanced=True)
    with app.db() as con:
        con.executemany("""INSERT INTO soc_number_block(namespace,first,last,reserved,parity,customer,label)
                           VALUES('PAC',?,?,?,?,?,?)""", BLOCKS)
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        context = browser.new_context(base_url=url, viewport={"width": 1440, "height": 960})
        context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url) else route.abort())
        assert context.request.post("/api/auth/login", data=dict(pilot_id="PAC0001", password=PASSWORD)).ok
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto("/#staff")
        page.locator("#consentOk").click()
        open_staff_page(page, "schedules")
        page.get_by_role("button", name="New schedule", exact=True).click()
        editor = page.get_by_role("region", name="New Basic service")
        editor.get_by_text("Advanced settings", exact=True).click()
        editor.get_by_label("Custom service name", exact=True).fill("SOC Browser Outbound")
        editor.get_by_label("Flight number", exact=True).fill("283")
        block = editor.get_by_label("Number block", exact=True)
        expect(block.locator("option:checked")).to_have_text("Automatic")
        block.select_option(label="US Domestic · 200–499")
        expect(editor.get_by_label("Flight number", exact=True)).to_have_value("283")
        editor.get_by_label("Departure airport").fill("KCVG")
        editor.get_by_label("Arrival airport").fill("KATL")
        editor.get_by_label("Estimated block", exact=True).fill("01:35")
        editor.get_by_label("Schedule group", exact=True).fill("Browser Night Network")
        editor.get_by_role("checkbox", name="B738F", exact=False).first.check()
        editor.get_by_role("button", name="Generate flight number").click()
        expect(editor.get_by_label("Flight number", exact=True)).to_have_value("200")
        editor.get_by_role("button", name="Generate return service").click()
        returned = page.get_by_role("region", name="Basic service editor")
        expect(returned.get_by_label("Flight number", exact=True)).to_have_value("201")
        expect(returned.get_by_label("Schedule group", exact=True)).to_have_value("Browser Night Network")
        returned.get_by_role("button", name="Close", exact=True).click()

        page.get_by_role("button", name="Import and export", exact=True).click()
        page.get_by_role("button", name="Legacy migration", exact=True).click()
        migration = page.get_by_role("region", name="Legacy route migration")
        migration.get_by_role("button", name="Prepare Basic drafts").click()
        expect(migration.get_by_text("1078 Basic drafts prepared.")).to_be_visible()
        migration.get_by_role("button", name="Close", exact=True).click()
        page.get_by_role("button", name="Schedules", exact=True).click()
        page.get_by_text("More filters", exact=True).click()
        page.get_by_label("Legacy migration", exact=True).select_option("migrated")
        page.get_by_role("button", name="Apply filters", exact=True).click()
        expect(page.get_by_role("button", name="Select all 1078 matching services")).to_be_visible()
        page.get_by_label("Select current page").check()
        expect(page.get_by_text("25 selected.", exact=False)).to_be_visible()
        page.get_by_role("button", name="Next page").click()
        expect(page.get_by_text("25 on page 2", exact=False)).to_be_visible()
        page.get_by_label("Select current page").check()
        expect(page.get_by_text("50 selected.", exact=False)).to_be_visible()
        page.get_by_role("button", name="Select all 1078 matching services").click()
        expect(page.get_by_text("1078 selected.", exact=False)).to_be_visible()
        page.get_by_role("button", name="Bulk Edit", exact=True).click()
        bulk = page.get_by_role("region", name="Bulk Edit schedules")
        expect(bulk.get_by_label("Schedule group", exact=True)).to_have_value("keep")
        bulk.get_by_label("Bulk edit reason").fill("Chromium catalogue review")
        bulk.get_by_label("Schedule group", exact=True).select_option("set")
        bulk.get_by_label("Group name").fill("Chromium bulk network")
        bulk.get_by_label("Flight number action").select_option("block")
        bulk.get_by_label("Allocation block", exact=True).select_option(label="US Domestic · PAC200–499 · any")
        bulk.get_by_role("button", name="Check block capacity").click()
        expect(bulk.get_by_text("1078 assignments required", exact=False)).to_be_visible()
        bulk.get_by_label("Flight number action").select_option("keep")
        bulk.get_by_role("button", name="Preview bulk changes").click()
        expect(bulk.get_by_text("1078 changed", exact=False)).to_be_visible()
        expect(bulk.get_by_role("button", name="Next results")).to_be_visible()
        assert bulk.locator("[data-bulk-review] tbody tr").count() == 25
        with page.expect_download() as export:
            bulk.get_by_role("button", name="Export change plan CSV").click()
        with Path(export.value.path()).open(newline="") as saved:
            assert len(list(csv.DictReader(saved))) == 1078
        bulk.get_by_role("button", name="Confirm bulk edits").click()
        expect(bulk.get_by_text("1078 drafts saved", exact=False)).to_be_visible()
        bulk.get_by_role("button", name="Review publication").click()
        publication = page.get_by_role("region", name="Publication preview")
        publication.get_by_role("button", name="Preview changes").click()
        expect(publication.get_by_text("1078 Basic services reviewed", exact=False)).to_be_visible()
        assert publication.locator("tbody tr").count() == 25
        expect(publication.get_by_role("button", name="Publish 1078 schedules")).to_be_visible()
        publication.get_by_role("button", name="Close", exact=True).click()
        page.get_by_role("button", name="Clear selection").click()
        expect(page.get_by_text("0 selected.", exact=False)).to_be_visible()
        assert not errors, errors
        browser.close()
    print("ok Basic number block, return generation, page and full selection, bulk edits, CSV and separate publication")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="pac-soc03c-browser-") as folder:
        os.environ["PAC_DATA_DIR"] = folder
        shutil.copy2(Path(__file__).resolve().parents[1] / "data/runways.json", folder)
        import app

        server = make_server("127.0.0.1", 0, app.app, threaded=True)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            exercise(app, f"http://127.0.0.1:{server.server_port}")
        finally:
            server.shutdown()
            thread.join()
