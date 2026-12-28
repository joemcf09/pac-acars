"""A Site Administrator with Observer can manage scheduling in Chromium."""
from pathlib import Path
from threading import Thread
import os
import shutil
import tempfile
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from staff_navigation import open_staff_page
from test_soc_03a import BLOCKS
from test_soc_operations import PASSWORD, setup


def exercise(app, url):
    import company

    expect.set_options(timeout=15000)
    setup(app)
    with app.db() as con:
        con.execute("UPDATE pilots SET staff=1 WHERE id='PAC0002'")
        company.assign(con, "PAC0002", "staff_observer")
        con.executemany("""INSERT INTO soc_number_block(namespace,first,last,reserved,parity,customer,label)
                            VALUES('PAC',?,?,?,?,?,?)""", BLOCKS)
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        context = browser.new_context(base_url=url, viewport={"width": 1366, "height": 950})
        context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url) else route.abort())
        assert context.request.post("/api/auth/login", data=dict(pilot_id="PAC0002", password=PASSWORD)).ok
        page = context.new_page()
        page.on("dialog", lambda dialog: dialog.accept())
        page.goto("/#staff")
        page.locator("#consentOk").click()
        open_staff_page(page, "features")
        page.get_by_text("Scheduled flight booking and policy", exact=True).click()
        form = page.locator("[data-model-policy]")
        expect(form.get_by_label("Default scheduling model")).to_be_enabled()
        form.get_by_label("Default scheduling model").select_option("basic")
        form.get_by_label("Allow new Advanced services").uncheck()
        form.get_by_role("button", name="Save scheduling models").click()
        expect(page.get_by_text("Scheduling policy saved.")).to_be_visible()
        expect(form.get_by_label("Default scheduling model")).to_have_value("basic")
        expect(form.get_by_label("Allow new Advanced services")).not_to_be_checked()
        expect(page.get_by_role("button", name="Activate SOC booking")).to_be_disabled()

        open_staff_page(page, "schedules")
        page.get_by_role("button", name="Import and export", exact=True).click()
        page.get_by_role("button", name="Legacy migration", exact=True).click()
        panel = page.get_by_role("region", name="Legacy route migration")
        status = panel.get_by_label("Migration status")
        expect(status).to_be_visible()
        status.select_option("invalid")
        expect(panel.get_by_text("0 routes · Page 1 of 1", exact=True)).to_be_visible()
        status.select_option("grandfathered")
        panel.get_by_label("Search routes", exact=True).fill("PAC3016")
        route = panel.get_by_role("row").filter(has_text="PAC3016")
        expect(route).to_contain_text("Range advisory")
        expect(route).to_contain_text("5,121 NM")
        with page.expect_download() as download:
            panel.get_by_role("button", name="Export migration CSV").click()
        assert download.value.suggested_filename == "pac-legacy-migration-report.csv"
        assert len(Path(download.value.path()).read_text().splitlines()) == 1079
        panel.get_by_role("button", name="Prepare Basic drafts").click()
        expect(panel.get_by_text("1078 Basic drafts prepared.")).to_be_visible()
        panel.get_by_label("Publication reason").fill("Synthetic owner-confirmed migration")
        panel.get_by_role("button", name="Validate migration drafts").click()
        publish = panel.get_by_role("button", name="Publish 1078 validated Basic services")
        expect(publish).to_be_visible()
        publish.click()
        expect(panel.get_by_text("1078 Basic services published.")).to_be_visible()
        expect(panel.get_by_text("· 0 without published SOC coverage", exact=False)).to_be_visible()
        with patch.dict(app.FLEET, {code: dict(app.FLEET[code], retired=True) for code in ("B722F", "B733F")}):
            panel.get_by_text("Retired aircraft remediation", exact=True).click()
            panel.get_by_label("Remediation reason").fill("Synthetic fleet retirement")
            panel.get_by_role("button", name="Preview retired aircraft remediation").click()
            confirm = panel.get_by_role("button", name="Confirm 734 aircraft-only revisions")
            expect(confirm).to_be_visible()
            confirm.click()
            expect(panel.get_by_text("734 aircraft-only revisions published.")).to_be_visible()
            with page.expect_download() as audited:
                panel.get_by_role("button", name="Export migration CSV").click()
            csv = Path(audited.value.path()).read_text()
            assert "Retired aircraft excluded" in csv.splitlines()[0]
            assert '"B722F B733F"' in next(line for line in csv.splitlines() if line.startswith('"PAC1021",'))
        browser.close()
    print("ok Site Administrator plus Observer policy, migration filtering, complete CSV and confirmed bulk publication")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="pac-soc03a-browser-") as folder:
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
