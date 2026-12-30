"""Staff editing and pilot fuel displays in local Chromium with synthetic market data."""
from staff_navigation import open_staff_page


import os
import shutil
import sys
import tempfile
from datetime import timedelta
from pathlib import Path
from threading import Thread
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import WSGIRequestHandler, make_server

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


class Quiet(WSGIRequestHandler):
    def log_request(self, code="-", size="-"):
        pass


def exercise(A, base):
    from test_fuel_economy import policy

    import fuel_market

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        ctx = browser.new_context(base_url=base, viewport={"width": 1440, "height": 1100})
        ctx.route("**/*", lambda route: route.continue_() if route.request.url.startswith(base) else route.abort())
        assert ctx.request.post("/api/auth/setup", data={"password": "Fuel-Test-Staff-123"}).ok
        page = ctx.new_page()
        page.set_default_timeout(15000)
        page.goto("/#staff")
        page.locator("#consentOk").click()
        open_staff_page(page, "site")
        page.locator("#ec_fuel").fill("2.92")
        with page.expect_response(lambda r: r.url.endswith("/api/settings") and r.request.method == "POST") as saved:
            page.locator("#ecSave").click()
        assert saved.value.ok, saved.value.json()
        assert saved.value.json()["fuel_price_gal"] == 2.92
        expect(page.get_by_text("Economics saved.", exact=True)).to_be_visible()
        open_staff_page(page, "fuel")
        desk = page.locator("#fuelDesk")
        mode = desk.locator("#fuelMode")
        expect(mode).to_have_value("manual")
        expect(desk.locator("#fuelManual")).to_have_value("2.92")
        expect(desk.locator("#fuelRefresh")).to_be_disabled()
        evidence = os.environ.get("PAC_FUEL_EVIDENCE")

        def shot(name):
            if evidence:
                Path(evidence).mkdir(parents=True, exist_ok=True)
                desk.screenshot(
                    path=Path(evidence) / (name + ".png"),
                    animations="disabled",
                    style="#toast, #pac-test-banner { visibility:hidden }",
                )

        def submit(selector):
            with page.expect_response(
                lambda r: r.url.endswith("/api/staff/fuel") and r.request.method == "POST" and r.ok
            ):
                desk.locator(selector).click()
            expect(desk.get_by_role("status")).to_contain_text("Settings saved")

        toggle = desk.locator("#fuelInventoryAccounting")
        expect(toggle).not_to_be_checked()
        toggle.check()
        submit("#fuelPolicy button")
        expect(toggle).to_be_checked()
        assert A.settings()["fuel_inventory_accounting_enabled"] is True
        toggle.uncheck()
        submit("#fuelPolicy button")
        assert A.settings()["fuel_inventory_accounting_enabled"] is False

        shot("manual")
        mode.select_option("manual_regional")
        expect(desk.locator("#fuelOffline")).to_be_visible()
        expect(desk.locator("#fuelRefresh")).to_be_disabled()
        submit("#fuelPolicy button")
        expect(desk.locator("#fuelOffline")).to_contain_text("Not Required")
        expect(desk.locator("#fuelExternal")).to_be_hidden()
        open_staff_page(page, "site")
        open_staff_page(page, "fuel")
        expect(mode).to_have_value("manual_regional")
        desk.locator("#fuelCode").fill("KJFK")
        desk.locator("#fuelLookup button").click()
        expect(desk.locator("#fuelResult")).to_contain_text("Manual Regional")
        expect(desk.locator("#fuelResult")).to_contain_text("Staff configured")
        mode.select_option("market_indexed")
        desk.locator("#fuelWorld").fill("0.15")
        submit("#fuelPolicy button")
        observed = (fuel_market.today() - timedelta(days=3)).isoformat()
        with patch.object(fuel_market, "fetch", return_value=((observed, 3), None)):
            desk.locator("#fuelRefresh").click()
            expect(desk.get_by_role("status")).to_have_text("Refresh complete.")
        expect(desk).to_contain_text("$3.000")
        expect(desk.locator(".tag")).to_have_text("fresh")
        mode.select_option("regional_market_indexed")
        for area, values in policy()["regions"].items():
            for key, value in values.items():
                desk.get_by_label(area + " " + key).fill(str(value))
        submit("#fuelPolicy button")
        for code, entry in policy()["airports"].items():
            desk.locator("#fuelAirport").fill(code)
            desk.locator("#fuelKind").select_option(next(iter(entry)))
            desk.locator("#fuelAmount").fill(str(next(iter(entry.values()))))
            submit("#airportRule button")
            expect(desk.locator('[data-edit="' + code + '"]')).to_be_visible()
        desk.locator("#fuelCode").fill("egll")
        desk.locator("#fuelLookup button").click()
        expect(desk.locator("#fuelResult")).to_contain_text("$3.800/US gal")
        assert "synthetic-only" not in page.content()
        assert "synthetic-only" not in ctx.request.get("/api/staff/fuel").text()
        shot("regional")
        page.set_viewport_size({"width": 390, "height": 844})
        assert desk.evaluate("e => e.scrollWidth <= e.clientWidth + 1")
        shot("regional-mobile")
        desk.locator('[data-edit="EGLL"]').click()
        desk.locator("#fuelAmount").fill("-0.1")
        submit("#airportRule button")
        expect(desk).to_contain_text("$3.550 effective")
        submit('[data-remove="EGLL"]')
        expect(desk.locator('[data-edit="EGLL"]')).to_have_count(0)
        # Use the site's actual planning renderer with the real authenticated estimate.
        estimate = ctx.request.get("/api/economics/estimate?mission_id=PAC1022&aircraft=B733F")
        assert estimate.ok
        text = page.evaluate(
            """e => {
            const box = document.createElement("div");
            box.innerHTML = econBox(e);
            return box.textContent;
        }""",
            estimate.json(),
        )
        assert "Estimated fuel" in text and "KCVG" in text and "$3.100/US gal" in text
        assert page.evaluate("e => econBox(e, 'History', '', true).includes('Settled fuel')", estimate.json())
        # The CPX example changes only draft bounds. Previewing never writes the policy.
        persistent = desk.locator("#fuel-persistent")
        temporary = desk.locator("#fuel-temporary")
        expect(persistent).not_to_be_checked()
        expect(temporary).not_to_be_checked()
        expect(desk.locator("#fuel-persistent-min")).to_have_value("-10")
        expect(desk.locator("#fuel-persistent-max")).to_have_value("20")
        desk.locator("#fuelCPX").click()
        expect(desk.locator("#fuel-persistent-min")).to_have_value("-25")
        expect(desk.locator("#fuel-persistent-max")).to_have_value("62.5")
        expect(persistent).not_to_be_checked()
        persistent.check()
        temporary.check()
        desk.locator("#fuelDays").fill("14")
        desk.locator("#fuelPreview").click()
        distribution = desk.locator("#fuelDistribution")
        expect(distribution).to_contain_text("Std. dev.")
        expect(distribution).to_contain_text("UTC period")
        assert not A.settings()["fuel_variability"]["persistent"]
        assert desk.evaluate("e => e.scrollWidth <= e.clientWidth + 1")
        shot("variability-mobile")
        page.set_viewport_size({"width": 1440, "height": 1100})
        desk.locator("#fuel-persistent-min").fill("-10")
        desk.locator("#fuel-persistent-max").fill("20")
        desk.locator("#fuelDays").fill("7")
        submit("#fuelOptions button[type=submit]")
        expect(persistent).to_be_checked()
        expect(temporary).to_be_checked()
        desk.locator("#fuelPreview").click()
        expect(distribution).to_contain_text("Median")
        desk.locator("#fuelCode").fill("KLAX")
        desk.locator("#fuelLookup button").click()
        expect(desk.locator("#fuelResult")).to_contain_text("Persistent")
        shot("variability")
        desk.locator("#fuelRegenerate").click()
        seed = desk.locator("#fuelSeed").input_value()
        assert seed != "PAC"
        page.once("dialog", lambda dialog: dialog.dismiss())
        desk.locator("#fuelPolicy button").click()
        assert A.settings()["fuel_variability"]["seed"] == "PAC"
        page.once("dialog", lambda dialog: dialog.accept())
        submit("#fuelPolicy button")
        assert A.settings()["fuel_variability"]["seed"] == seed
        mode.select_option("manual")
        submit("#fuelPolicy button")
        expect(desk.locator("#fuelRefresh")).to_be_disabled()
        browser.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="pac-fuel-ui-") as data:
        os.environ.update(PAC_DATA_DIR=data, PAC_STAGING="1", EIA_API_KEY="synthetic-only")
        shutil.copy2(ROOT / "data" / "runways.json", data)
        import app

        server = make_server("127.0.0.1", 0, app.app, threaded=True, request_handler=Quiet)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with patch("fuel_market.HTTPSConnection") as http:
                exercise(app, f"http://127.0.0.1:{server.server_port}")
                http.assert_not_called()
            print("ok  Staff and pilot fuel information on desktop and mobile")
        finally:
            server.shutdown()
            thread.join()
