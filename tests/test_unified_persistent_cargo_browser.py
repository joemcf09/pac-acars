"""Chromium acceptance for inventory allocation and exact SimBrief payloads."""
import os
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import time
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from otto_fixtures import stock
from staff_navigation import open_staff_page
from test_directional_board import QuietRequests


def exercise(app, url):
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context(base_url=url, viewport={"width": 1366, "height": 900})
        context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url) else route.abort())
        assert context.request.post("/api/auth/setup", data={"password": "Synthetic-stage-browser-123"}).ok
        assert context.request.post("/api/settings", data={
            "enforce_ranks": False, "enforce_airframes": False, "enforce_pilot_location": False,
            "require_release_signature": False, "cargo_orders_enabled": False,
        }).ok
        _, shipment_id, _ = stock(app, 1, now=time.time(), origin="KCVG", destination="KCLT",
                                  aircraft="B738F", weight_lbs=4137)[0]
        _, forward_id, _ = stock(app, 1, now=time.time(), origin="KCVG", destination="KCAE",
                                 aircraft="B738F", weight_lbs=1000)[0]
        _, backward_id, _ = stock(app, 1, now=time.time(), origin="KCVG", destination="KLEX",
                                  aircraft="B738F", weight_lbs=1000)[0]
        for final in ("VHHH", "RKSI"):
            stock(app, 1, now=time.time(), origin="KCVG", destination=final, aircraft="B738F", weight_lbs=2000)
        page = context.new_page()
        page.set_default_timeout(15000)
        page.goto("/#staff")
        page.locator("#consentOk").click()
        open_staff_page(page, "features")
        page.get_by_role("button", name="Enable Unified Persistent Cargo").click()
        dialog = page.get_by_role("dialog", name="Enable Unified Persistent Cargo?")
        dialog.get_by_label("Reason").fill("Isolated staging browser acceptance")
        dialog.get_by_role("button", name="Confirm change").click()
        expect(page.get_by_role("button", name="Disable Unified Persistent Cargo")).to_be_visible()

        page.goto("/#missions")
        page.wait_for_function("() => S.routes.some(r => r.id === 'PAC1022' && r.unified_persistent_cargo)")
        page.get_by_role("tab", name="Schedule Network").click()
        page.locator("#boardSearch").fill("PAC1022")
        card = page.locator('#manifest [data-id="PAC1022"]')
        expect(card).to_be_visible()
        expect(card.get_by_text("Cargo load")).to_have_count(0)
        card.click()
        dossier = page.locator("#dossier")
        aircraft = dossier.locator('input[name="ac"][value="B738F"]')
        expect(aircraft).to_be_enabled()
        aircraft.check()
        expect(dossier.get_by_text("Range advisory", exact=True)).to_be_visible()
        dossier.get_by_role("tab", name="Load sheet", exact=False).click()
        expect(dossier.get_by_text("Range advisory (B738F)", exact=False)).to_be_visible()
        exclusions = dossier.locator("[data-excluded-freight]").filter(has_text="2 excluded AWBs · 4,000 lb")
        expect(exclusions).to_have_count(1)
        expect(exclusions).not_to_have_attribute("open", "")
        exclusions.locator("summary").click()
        expect(exclusions.get_by_role("cell", name="VHHH", exact=True)).to_be_visible()
        expect(exclusions.get_by_role("cell", name="RKSI", exact=True)).to_be_visible()
        expect(exclusions.get_by_text("Manifest record needs review", exact=False)).to_have_count(0)
        transfer = dossier.locator(f'[data-transfer-id="{shipment_id}"]')
        forward = dossier.locator(f'[data-transfer-id="{forward_id}"]')
        backward = dossier.locator(f'[data-transfer-id="{backward_id}"]')
        expect(transfer).to_be_checked()
        expect(forward).to_be_checked()
        expect(backward).not_to_be_checked()
        backward.check()
        expect(backward).to_be_checked()
        backward.uncheck()
        transfer.uncheck()
        forward.uncheck()
        summary = dossier.get_by_role("region", name="Load summary")
        expect(summary.locator("[data-load-figure=awbs]")).to_have_text("0")
        expect(summary.locator("[data-load-figure=net]")).to_have_text("0 lb")
        dossier.get_by_role("button", name="Fill to maximum available capacity").click()
        expect(transfer).to_be_checked()
        expect(forward).to_be_checked()
        expect(backward).not_to_be_checked()

        if folder := os.environ.get("PAC_DC07A_SCREENSHOTS"):
            target = Path(folder)
            target.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=target / "pilot-loadsheet-desktop.png")
            page.set_viewport_size({"width": 390, "height": 844})
            page.screenshot(path=target / "pilot-loadsheet-mobile.png")
            page.set_viewport_size({"width": 1366, "height": 900})

        dossier.get_by_role("tab", name="SimBrief & request", exact=False).click()
        href = dossier.locator("#sbPlan").get_attribute("href")
        assert parse_qs(urlparse(href).query)["cargo"] == ["6.137"], href
        page.once("dialog", lambda dialog: dialog.accept())
        dossier.get_by_role("button", name="Request without OFP").click()
        expect(page.locator("#view-acars")).to_be_visible()
        booking = context.request.get("/api/acars/app/hello").json()["booking"]
        totals = booking["dispatch"]["totals"]
        assert totals["weight_lbs"] == 5137
        assert totals["uld_tare_lbs"] == 1000
        assert booking["mission"]["payload_lbs"] == totals["loaded_payload_lbs"] == 6137
        assert {shipment["shipment_id"] for shipment in booking["dispatch"]["shipments"]} == {shipment_id, forward_id}
        print("ok · Unified cargo activation, recommendation, manual unload, SimBrief and ACARS")
        browser.close()


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root))
    with TemporaryDirectory(prefix="pac-dc03-browser-") as data:
        os.environ.update(PAC_DATA_DIR=data, PAC_STAGING="1")
        shutil.copyfile(root / "data/runways.json", Path(data) / "runways.json")
        import app
        import relief

        server = make_server("127.0.0.1", 0, app.app, threaded=True, request_handler=QuietRequests)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with patch.object(relief, "fetch_gdacs", return_value=[]), patch.object(app.weather, "metars", return_value={}), \
                    patch.dict(app.FLEET["B738F"], range_nm=100):
                exercise(app, f"http://127.0.0.1:{server.server_port}")
        finally:
            server.shutdown()
            thread.join()
