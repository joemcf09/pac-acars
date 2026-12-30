"""Chromium verification of the existing pilot and Staff recovery views."""

import os
from pathlib import Path
from threading import Thread
import time
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from otto_fixtures import stock
from staff_navigation import open_staff_page
from test_directional_board import QuietRequests


def test_recovery_views():
    import app
    import cargo_discretionary as dc
    import relief

    server = make_server("127.0.0.1", 0, app.app, threaded=True, request_handler=QuietRequests)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with (sync_playwright() as playwright, patch.object(relief, "fetch_gdacs", return_value=[]),
              patch.object(app.weather, "metars", return_value={})):
            browser = playwright.chromium.launch()
            url = f"http://127.0.0.1:{server.server_port}"
            context = browser.new_context(base_url=url, viewport={"width": 1366, "height": 900})
            context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url) else route.abort())
            assert context.request.post("/api/auth/setup", data={"password": "Synthetic-recovery-browser-123"}).ok
            assert context.request.post("/api/settings", data={"enforce_ranks": False, "enforce_airframes": False,
                "enforce_pilot_location": False, "require_release_signature": False, "cargo_orders_enabled": False}).ok
            now = time.time()
            _, sid, awb = stock(app, 1, now=now-60*3600, origin="KCVG", destination="VHHH", aircraft="B738F")[0]
            with app.db() as con:
                con.execute("""UPDATE cargo_movements SET details=json_set(details,'$.deadline',?) WHERE shipment_id=?""",
                            (now-60, sid))

            def feature(key):
                endpoint = "/api/staff/features"
                state = context.request.get(endpoint).json()
                item = next(row for row in state["features"] if row["id"] == key)
                response = context.request.post(endpoint, headers={"X-Staff-Feature-Confirmation": state["confirmation"]},
                    data=dict(id=key, enabled=True, revision=item["revision"], confirmed=True, reason="Isolated browser fixture"))
                assert response.ok, response.text()

            feature("unified_persistent_cargo")
            page = context.new_page()
            page.set_default_timeout(15000)
            page.goto("/#staff")
            page.locator("#consentOk").click()

            def capture(name):
                if folder := os.environ.get("PAC_DC05_SCREENSHOTS"):
                    path = Path(folder)
                    path.mkdir(parents=True, exist_ok=True)
                    page.screenshot(path=path / f"{name}.png")

            def open_loadsheet():
                page.goto("/#missions")
                page.wait_for_function("() => S.routes?.some(r => r.id === 'PAC1022' && r.unified_persistent_cargo)")
                page.get_by_role("tab", name="Schedule Network").click()
                page.locator("#boardSearch").fill("PAC1022")
                page.locator('#manifest [data-id="PAC1022"]').click()
                panel = page.locator("#dossier")
                panel.locator('input[name="ac"][value="B738F"]').check()
                panel.get_by_role("tab", name="Load sheet", exact=False).click()
                return panel

            panel = open_loadsheet()
            expect(panel.get_by_text("1 AWB not eligible for this route", exact=False)).to_be_visible()
            capture("loadsheet-before")
            feature(dc.SETTING)
            feature(dc.HUMAN)
            page.evaluate("async () => { S.lsCache = {}; await loadLoadsheet(S.selected); }")
            toggle = panel.get_by_label("Show freight without confirmed onward routing")
            expect(toggle).not_to_be_checked()
            expect(panel.locator(f'[data-transfer-id="{sid}"]')).to_have_count(0)
            toggle.check()
            item = panel.locator(f'[data-transfer-id="{sid}"]')
            expect(item).to_be_visible()
            item.check()
            ack = panel.get_by_label(dc.ACKNOWLEDGEMENT, exact=True)
            expect(ack).not_to_be_checked()
            ack.check()
            capture("loadsheet-discretionary")
            item.uncheck()
            expect(ack).to_have_count(0)

            page.goto("/#cargo?category=overdue")
            expect(page.get_by_label("Freight category")).to_have_value("overdue")
            row = page.locator(f'tr[data-cargo-id="{sid}"]')
            expect(row).to_contain_text(awb)
            expect(row).to_contain_text("Overdue")
            expect(page.get_by_text("Urgent recovery AWBs")).to_be_visible()
            capture("freight-opportunities-recovery")
            page.goto("/#staff")
            open_staff_page(page, "cargostock")
            page.get_by_role("button", name="Discretionary Transfer and Recovery").click()
            expect(page.get_by_text("Discretionary AWBs on hand")).to_be_visible()
            capture("staff-recovery")
            browser.close()
    finally:
        server.shutdown()
        thread.join()
