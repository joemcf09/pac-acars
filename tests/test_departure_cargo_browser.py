"""Verify Staff preview, automatic pilot planning and gross SimBrief cargo in Chromium."""
from pathlib import Path
import re
import os
from threading import Thread
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from test_directional_board import QuietRequests
from test_soc_operations import setup
from test_staff_schedules import PASSWORD


def test_departure_cargo_browser():
    import app as A
    import cargo_departures
    import cargo_orders
    import relief

    setup(A)
    A.save_json(A.SETTINGS_PATH, A.settings() | {cargo_orders.SETTING: True, cargo_departures.SETTING: True})
    server = make_server("127.0.0.1", 0, A.app, threaded=True, request_handler=QuietRequests)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    output = os.environ.get("PAC_DEPARTURE_SCREENSHOTS")
    radio_load = re.compile(r"^[1-9][0-9,]* lb selected")

    def capture(page, name):
        if output:
            page.screenshot(path=Path(output) / f"{name}.png", animations="disabled")

    try:
        with (patch.object(relief, "fetch_gdacs", return_value=[]), patch.object(A.weather, "metars", return_value={}),
              patch.object(A, "ROUTES", {"PAC1094": A.ROUTES["PAC1094"]}),
              sync_playwright() as playwright, playwright.chromium.launch() as browser):
            url = f"http://127.0.0.1:{server.server_port}"
            context = browser.new_context(base_url=url, viewport={"width": 1440, "height": 1000})
            context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url) else route.abort())
            assert context.request.post("/api/auth/login", data={"pilot_id": "PAC0001", "password": PASSWORD}).ok
            page = context.new_page()
            page.add_init_script("localStorage.setItem('pac-consent','1')")
            page.goto("/#staff/cargostock")
            page.get_by_role("button", name="General demand").click()
            expect(page.get_by_role("spinbutton", name="Target freight load factor", exact=False)).to_have_value("45")
            capture(page, "staff-target")
            page.get_by_role("button", name="Demand Explorer").click()
            page.get_by_label("Origin ICAO").fill("KCVG")
            page.get_by_label("Final destination ICAO").fill("KSFO")
            page.get_by_label("Scheduled departure ID").fill("PAC1094")
            page.get_by_label("Aircraft type", exact=True).fill("B752F")
            with page.expect_response(lambda response: response.url.endswith("/cargo-demand/preview")) as preview:
                page.get_by_role("button", name="Compare demand").click()
            assert preview.value.ok, preview.value.json()
            expect(page.get_by_role("heading", name="Departure-backed demand")).to_be_visible()
            expect(page.get_by_text("0 eligible warehouse AWBs")).to_be_visible()
            capture(page, "staff-explorer")

            page.goto("/#missions")
            page.get_by_role("tab", name="Schedule Network").click()
            page.locator("#boardSearch").fill("PAC1094")
            page.locator('#manifest [data-id="PAC1094"]').click()
            dossier = page.locator("#dossier")
            dossier.get_by_role("tab", name="Mission & aircraft", exact=False).click()
            aircraft = dossier.locator('.bk-type:has(input[name="ac"][value="B752F"])')
            expect(aircraft).to_be_visible()
            aircraft.click()
            expect(aircraft.locator("input")).to_be_checked()
            dossier.get_by_role("tab", name="Load sheet", exact=False).click()
            expect(dossier.locator(".ls-transfer-breakdown")).to_have_text(radio_load, timeout=15000)
            capture(page, "pilot-loadsheet")
            dossier.get_by_role("tab", name="SimBrief & request", exact=False).click()
            link = dossier.locator("#sbPlan")
            expect(link).to_have_attribute("href", re.compile(r"cargo=[1-9]"))
            href = link.get_attribute("href")
            plan = {"mission_id": "PAC1094", "aircraft": "B752F"}
            loaded = context.request.post("/api/plan/loadsheet", data=plan).json()
            assert loaded["totals"]["weight_lbs"] > 0
            assert loaded["loadsheet"]["payload"] > loaded["totals"]["weight_lbs"]
            assert float(parse_qs(urlparse(href).query)["cargo"][0]) == round(loaded["loadsheet"]["payload"] / 1000, 3)
            page.reload()
            expect(dossier.get_by_text("Draft restored on this device", exact=False)).to_be_visible(timeout=15000)
            dossier.get_by_role("tab", name="Load sheet", exact=False).click()
            expect(dossier.locator(".ls-transfer-breakdown")).to_have_text(radio_load, timeout=15000)
            refreshed = context.request.post("/api/plan/loadsheet", data=plan).json()
            assert refreshed["cargo_transfer_ids"] == loaded["cargo_transfer_ids"]
            assert refreshed["loadsheet"]["payload"] == loaded["loadsheet"]["payload"]
    finally:
        server.shutdown()
        thread.join(timeout=5)
