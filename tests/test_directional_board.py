"""Chromium verifies the scheduled board, staff switch and overnight planning."""
from staff_navigation import open_staff_page

import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
from threading import Thread
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import WSGIRequestHandler, make_server

ROOT = Path(__file__).resolve().parents[1]


class QuietRequests(WSGIRequestHandler):
    def log_request(self, code="-", size="-"):
        pass


def exercise(app, url, day):
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(base_url=url, viewport={"width": 1366, "height": 900})
        ctx.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url) else route.abort())
        assert ctx.request.post("/api/auth/setup", data={"password": "Demand-Board-123"}).ok
        assert ctx.request.post("/api/settings", data={"volumetric_loading": True, "enforce_ranks": False,
                                                      "enforce_airframes": False, "enforce_pilot_location": False,
                                                      "cargo_orders_enabled": False}).ok
        page = ctx.new_page()
        page.set_default_timeout(12000)
        with page.expect_response(lambda response: response.url.endswith("/api/bootstrap"), timeout=60000) as startup:
            page.goto("/#staff")
        assert startup.value.ok, startup.value.text()
        page.locator("#consentOk").click()
        open_staff_page(page, "features")
        page.get_by_role("button", name="Enable Directional cargo demand").click()
        confirmation = page.get_by_role("dialog", name="Enable Directional cargo demand?")
        confirmation.get_by_label("Reason").fill("Synthetic directional demand acceptance")
        confirmation.get_by_role("button", name="Confirm change").click()
        expect(page.get_by_role("button", name="Disable Directional cargo demand")).to_be_visible()
        page.wait_for_function("() => S.settings.directional_cargo_demand === true")

        page.goto("/#missions")
        page.wait_for_function("() => S.routes?.some(route => route.id === 'PAC1022' && route.scheduled_demand)", timeout=20000)
        page.get_by_role("tab", name="Schedule Network").click()
        search = page.locator("#boardSearch")
        # Core and lane data can arrive as the pilot focuses the search input.
        assert search.evaluate("""input => {
            input.blur();
            input.addEventListener('focus', () => renderMissions(), {once:true});
            input.focus();
            return input.isConnected && document.activeElement === input;
        }"""), "Board refresh replaced the focused search field"
        page.keyboard.insert_text("PAC1022")
        expect(search).to_have_value("PAC1022")
        card = page.locator('#manifest [data-id="PAC1022"]')
        expect(card).to_contain_text("Est. daily cargo", timeout=12000)
        boot = ctx.request.get("/api/bootstrap").json()
        offer = next(row for row in boot["routes"] if row["id"] == "PAC1022")
        payload = offer["payload_lbs"]

        def check_estimate(container, code):
            ac = boot["fleet"][code]
            weight = int(100 * payload / ac["max_payload_lbs"] + 0.5)
            volume = int(100 * offer["estimated_cargo_m3"] / ac["usable_cargo_m3"] + 0.5)
            expect(container.locator("[data-estimated-load]")).to_contain_text(
                f"Weight {weight}% · Usable volume {volume}%")

        check_estimate(card, offer["aircraft"][0])
        page.locator('#mainNav [aria-controls="navGroup0"]').click()
        page.locator('#mainNav [data-view="fleet"]').click()
        expect(page.get_by_role("heading", name="PAC Fleet")).to_be_visible()
        page.locator('#mainNav [data-view="missions"]').click()
        page.get_by_role("tab", name="Schedule Network").click()
        page.locator("#boardSearch").fill("PAC1022")
        check_estimate(card, offer["aircraft"][0])
        page.get_by_role("tab", name="Events & tours").click()
        expect(card).to_contain_text(f"{payload:,} lb")
        page.get_by_role("tab", name="Schedule Network").click()
        card.click()
        dossier = page.locator("#dossier")
        expect(dossier).to_contain_text(f"2026-12-09 UTC · {payload:,} lb offered")
        expect(dossier).not_to_contain_text("on a typical load of")

        page.set_viewport_size({"width": 375, "height": 812})
        expect(dossier).to_be_visible()
        assert dossier.evaluate("(el) => el.scrollWidth <= el.clientWidth + 1")
        dossier.locator('label.bk-type:has(input[name=ac][value=B752F])').click()
        expect(dossier.locator("[data-estimated-load]")).to_contain_text("B752")
        check_estimate(dossier, "B752F")
        expect(dossier).to_contain_text(f"{payload:,} lb offered")
        dossier.get_by_role("tab", name="Load sheet", exact=False).click()
        expect(dossier.get_by_text("Usable cargo volume", exact=True)).to_be_visible()
        expect(dossier).to_contain_text(f"{payload:,} lb")
        dossier.get_by_role("tab", name="SimBrief & request", exact=False).click()
        link = dossier.locator("#sbPlan")
        expect(link).to_have_attribute("href", re.compile(r"[?&]cargo="))
        loaded = dossier.locator("#sbCargo b").filter(has_text="Required loaded payload")
        cargo = re.fullmatch(r"Required loaded payload ([\d,.]+) lb / [\d,.]+ kg", loaded.inner_text())
        assert cargo, loaded.inner_text()
        assert float(parse_qs(urlparse(link.get_attribute("href")).query)["cargo"][0]) == round(float(cargo[1].replace(",", "")) / 1000, 3)

        day[0] = "2026-12-10"
        app._DAILY_OFFERS.clear()
        page.reload()
        expect(dossier).to_contain_text(f"2026-12-09 UTC · {payload:,} lb offered", timeout=25000)
        expect(dossier.get_by_text("Draft restored on this device", exact=False)).to_be_visible()
        expect(dossier.locator("#sbPlan")).to_have_attribute("href", re.compile(r"[?&]cargo="))
        b = page.get_by_role("button", name="Request without OFP")
        page.once("dialog", lambda dialog: dialog.accept())
        b.click()
        expect(page.locator("#view-acars")).to_be_visible()
        booking = ctx.request.get("/api/acars/status").json()["booking"]
        assert booking["mission"]["scheduled_demand"]["operating_date"] == "2026-12-09"
        assert booking["mission"]["payload_lbs"] == payload
        assert booking["aircraft"] == "B752F"
        print("ok staff switch, desktop browsing, 375 px planning, aircraft selection, SimBrief payload and rollover booking")
        browser.close()


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
    with tempfile.TemporaryDirectory(prefix="pac-demand-browser-") as data:
        os.environ.update(PAC_DATA_DIR=data, PAC_STAGING="1")
        shutil.copy(ROOT / "data" / "runways.json", data)
        import app
        import cargo_demand
        import relief

        # The scheduled demand scenario uses local fixtures.
        relief.fetch_gdacs = lambda *_: []
        day = ["2026-12-09"]
        server = make_server("127.0.0.1", 0, app.app, threaded=True, request_handler=QuietRequests)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with patch.object(cargo_demand, "operating_day", lambda: day[0]), patch.object(app.weather, "metars", return_value={}), \
                    patch.object(app.va, "featured_routes", lambda: ["PAC1022"]):
                exercise(app, f"http://127.0.0.1:{server.server_port}", day)
        finally:
            server.shutdown()
            thread.join()
