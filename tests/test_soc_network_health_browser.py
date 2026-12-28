"""Exercise the Staff Network Health panel in Chromium at desktop and phone widths."""

import os
from pathlib import Path
import shutil
import tempfile
from datetime import timedelta
from threading import Thread

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from test_soc_network_health import AUDIT, basic, network_fixture, publish
from test_soc_operations import PASSWORD, setup
from test_staff_fleet_soc_browser import connect

ROOT = Path(__file__).resolve().parents[1]


def exercise(app, origin, images):
    owner, *_ = setup(app)
    _, _, write, first = network_fixture(app, owner)
    extras = [("KPHX", "KSAN"), ("KSMF", "KSLC"), ("KSTL", "KTUS"), ("KSFO", "KRNO"), ("KLAX", "KLAS")]
    publish(write, [basic(88100 + index, origin, destination)
                    for index, (origin, destination) in enumerate(extras)], (first - timedelta(days=1)).isoformat())
    write("/drafts", dict(terms=basic(88200, "KMIA", "KCVG")), 201)

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        for touch in (False, True):
            context, page = connect(browser, origin, touch=touch)
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto("/#staff/schedules")
            action = page.get_by_role("button", name="Network Health", exact=True)
            action.click()
            pane = page.get_by_role("region", name="Network Health", exact=True)
            metrics = pane.locator(".soc-network-metrics")
            table = pane.get_by_role("region", name="Connectivity exceptions")
            expect(pane.get_by_label("Network", exact=True)).to_have_value("published")
            expect(pane.get_by_label("Days", exact=True)).to_have_value("7")
            expect(metrics.locator("div").filter(has_text="Airports served")).to_contain_text("17")
            expect(table.get_by_role("row").filter(has_text="KORD")).to_contain_text("B744F")
            expect(table.get_by_role("row").filter(has_text="KMIA")).to_contain_text("No scheduled path back")
            help_button = pane.get_by_role("button", name="Help for Network Health", exact=True)
            if touch:
                help_button.tap()
            else:
                help_button.focus()
            expect(page.locator(".staff-help-popover:popover-open")).to_contain_text("anchor service date")
            if touch:
                help_button.tap()
            else:
                help_button.press("Escape")
            expect(page.locator(".staff-help-popover:popover-open")).to_have_count(0)
            if images:
                pane.screenshot(path=images / ("network-health-mobile.jpg" if touch else "network-health-desktop.jpg"),
                                type="jpeg", quality=89, animations="disabled")
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")
            assert table.evaluate("node => node.scrollWidth <= node.clientWidth + 2")
            pane.get_by_role("button", name="Next exceptions").click()
            expect(pane.locator("[data-network-count]")).to_have_text("16–17 of 17 airports")
            pane.get_by_role("button", name="Previous exceptions").click()

            pane.get_by_label("Network", exact=True).select_option("proposed")
            pane.get_by_label("Scheduling model", exact=True).select_option("basic")
            pane.get_by_label("Aircraft type", exact=True).select_option("B738F")
            pane.get_by_label("Fleet division", exact=True).select_option("PAC Feeder")
            pane.get_by_label("Analysis start", exact=True).fill(first.isoformat())
            pane.get_by_label("Days", exact=True).fill("1")
            pane.get_by_role("button", name="Run audit", exact=True).click()
            expect(pane.get_by_role("status")).to_contain_text("Proposed network")
            expect(metrics.locator("div").filter(has_text="Directed connections")).to_contain_text("10")
            table.get_by_role("button", name="Filter schedules to KMIA", exact=True).click()
            expect(pane).to_have_count(0)
            expect(page.get_by_label("Airport ICAO", exact=True)).to_have_value("KMIA")
            expect(page.get_by_role("row").filter(has_text="KMIA – KCVG")).to_be_visible()
            expect(page.get_by_role("row").filter(has_text="KPDX – KSEA")).to_have_count(0)
            assert not errors, errors
            context.close()

        observer = browser.new_context(base_url=origin)
        assert observer.request.post("/api/auth/login", data={"pilot_id": "PAC0004", "password": PASSWORD}).ok
        assert observer.request.get(AUDIT).status == 403
        observer.close()
        browser.close()
    print("ok Network Health toolbar, help, paging, filters, airport drill-down, mobile layout and Staff permission")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="pac-soc-network-browser-") as folder:
        os.environ["PAC_DATA_DIR"] = folder
        shutil.copy2(ROOT / "data/runways.json", folder)
        import app

        screenshots = os.environ.get("PAC_NETWORK_HEALTH_SCREENSHOTS")
        images = Path(screenshots) if screenshots else None
        if images:
            images.mkdir(parents=True, exist_ok=True)
        server = make_server("127.0.0.1", 0, app.app, threaded=True)
        Thread(target=server.serve_forever, daemon=True).start()
        try:
            exercise(app, f"http://127.0.0.1:{server.server_port}", images)
        finally:
            server.shutdown()
