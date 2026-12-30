"""Exercise the pilot marketplace against synthetic custody and Bridge records."""
import json
import os
from pathlib import Path
import sys
from threading import Thread
import time
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from test_ux_04_interline_marketplace import seed_marketplace
from ux_04_fixtures import PASSWORD, fixtures


def test_interline_marketplace_browser():
    baseline = os.environ.get("PAC_UX04_INTERLINE_BASELINE")
    if baseline:
        sys.path.insert(0, baseline)
    import app as A
    import bridge

    accounts = fixtures(A)
    seed_marketplace(A, accounts)
    evidence = os.environ.get("PAC_UX04_INTERLINE_EVIDENCE")
    folder = Path(evidence) if evidence else None
    if folder:
        folder.mkdir(parents=True, exist_ok=True)
    server = make_server("127.0.0.1", 0, A.app, threaded=True)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        with patch.object(bridge, "_call", side_effect=AssertionError("The pilot marketplace must not call the Bridge")) as api, \
                sync_playwright() as playwright, playwright.chromium.launch() as browser:
            with browser.new_context(base_url=base, viewport={"width":1440,"height":900}) as context:
                context.add_init_script("localStorage.setItem('pac-consent','1');localStorage.setItem('pac-theme','light')")
                context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(base) else route.abort())
                assert context.request.post("/api/auth/login", data={"pilot_id":accounts["pilot"], "password":PASSWORD}).ok
                page = context.new_page()
                errors, requests = [], []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.on("request", lambda request: requests.append(request.url) if "/api/interline" in request.url else None)

                def capture(name):
                    if folder:
                        page.evaluate("document.fonts.ready")
                        page.screenshot(path=folder / (name + ".jpg"), type="jpeg", quality=82, animations="disabled")

                page.goto("/#dashboard")
                expect(page.locator("#view-dashboard")).to_be_visible()
                started = time.perf_counter()
                with page.expect_response(lambda response: "/api/interline" in response.url) as loaded:
                    page.goto("/#interline")
                    first_row = page.locator("#interlineRoot tbody tr").first
                    expect(first_row).to_be_visible()
                load_ms = round((time.perf_counter() - started) * 1000, 1)
                capture("available")
                if folder:
                    (folder / "page-measurement.json").write_text(json.dumps(dict(
                        first_results_ms=load_ms, response_bytes=len(loaded.value.body()),
                        pac_interline_requests=len(requests), external_bridge_requests=api.call_count), indent=2) + "\n")
                if baseline:
                    return
                market = page.locator("#il-content")
                roster = page.get_by_role("tab", name="Available Freight")
                expect(roster).to_have_attribute("aria-selected", "true")
                expect(page.get_by_label("Interline totals")).to_contain_text("30")
                expect(page.get_by_text("30 records", exact=True)).to_be_visible()
                expect(market.locator("tbody tr")).to_have_count(25)
                assert len(requests) == 1 and "tab=available" in requests[0]
                assert not any("tab=history" in url for url in requests)
                origin = market.get_by_label("Origin station", exact=True)
                expect(origin).to_have_value("")
                expect(origin.locator("option")).to_have_text(["All stations", "KCVG · 27", "KSEA · 1", "PANC · 2"])
                expect(page.locator(".il-scroll")).to_have_js_property("scrollTop", 0)
                assert market.locator(".il-scroll").evaluate("(el) => el.scrollHeight <= el.clientHeight + 1")
                market.get_by_role("button", name="Next", exact=True).click()
                expect(market.locator("tbody tr")).to_have_count(5)
                page.get_by_role("button", name="At My Current Airport").click()
                expect(origin).to_have_value("KCVG")
                expect(page.get_by_text("27 records")).to_be_visible()
                page.get_by_label("Partner airline").select_option("ARC")
                expect(page.get_by_text("27 records")).to_be_visible()
                market.get_by_label("Sort by").select_option("weight")
                expect(first_row).to_contain_text("Fixture shipment 026")
                page.get_by_label("Search freight").fill("shipment 012")
                expect(page.get_by_text("1 record", exact=True)).to_be_visible()
                expect(market.get_by_role("button", name="Next", exact=True)).to_have_count(0)
                awb = first_row.locator("[data-il-inspect]").text_content()
                first_row.get_by_role("button", name=awb).click()
                dialog = page.get_by_role("dialog", name=awb)
                expect(dialog.get_by_role("heading", name="Recorded journey")).to_be_visible()
                expect(dialog.get_by_text("Accepted into PAC custody")).to_be_visible()
                expect(dialog.get_by_text("Suggested PAC flight", exact=True)).to_be_visible()
                capture("shipment-details")
                dialog.get_by_role("button", name="Reserve · 24 h hold").click()
                expect(dialog.get_by_role("button", name="Release hold")).to_be_visible()
                page.keyboard.press("Escape")
                expect(page.get_by_label("Search freight")).to_have_value("shipment 012")
                page.get_by_role("tab", name="My Reservations").click()
                expect(first_row).to_contain_text(awb)
                capture("reservations")
                first_row.get_by_role("button", name="Release hold").click()
                expect(page.get_by_text("You have no active Interline reservations.")).to_be_visible()
                page.get_by_role("tab", name="History").click()
                expect(page.get_by_text("2 records", exact=True)).to_be_visible()
                expect(market.get_by_role("table").get_by_text("Recorded flight movement", exact=True)).to_be_visible()
                expect(market.get_by_role("table").get_by_text("Delivered", exact=True)).to_be_visible()
                assert any("tab=history" in url for url in requests)
                capture("history")
                for width in (3840,768,390):
                    page.set_viewport_size({"width":width,"height":844})
                    page.evaluate("document.documentElement.dataset.theme = 'dark'")
                    roster.click()
                    expect(first_row).to_be_visible()
                    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                    if width == 390:
                        capture("available-mobile")
                        first_row.evaluate("row => row.scrollIntoView({block:'center'})")
                        capture("available-mobile-results")
                    else:
                        capture("available-" + str(width))
                    page.get_by_role("tab", name="History").click()
                expect(page.get_by_text("How Interline Works")).to_be_visible()
                page.get_by_text("How Interline Works").click()
                expect(page.get_by_role("heading", name="Partner gateways")).to_be_visible()
                assert api.call_count == 0 and errors == []
                page.reload()
                expect(page.get_by_role("tab", name="Available Freight")).to_have_attribute("aria-selected", "true")
    finally:
        server.shutdown()
        thread.join()
