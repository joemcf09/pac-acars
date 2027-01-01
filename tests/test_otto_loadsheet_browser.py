"""Verify scheduled Otto loading with the shared packer in desktop and mobile Chromium."""

import json
import os
from pathlib import Path
from threading import Thread
import time
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from otto_fixtures import policy, simbrief_document
from test_otto_loadsheet import dense_fixture, enable_unified_cargo
from test_soc_operations import setup
from test_staff_schedules import PASSWORD


def exercise(app, browser, origin, frame, cargo, excess, viewport, screenshot=None):
    now = int(time.time())
    with browser.new_context(base_url=origin, viewport=viewport) as context:
        context.add_init_script("localStorage.setItem('pac-consent','1')")
        context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(origin) else route.abort())
        assert context.request.post("/api/auth/login", data=dict(pilot_id="PAC0001", password=PASSWORD)).ok
        page = context.new_page()
        page.goto("/#staff/otto")
        page.get_by_role("button", name="Dispatch Flight").click()
        page.get_by_role("combobox", name="Origin airport").fill("VHHH")
        page.get_by_role("option").filter(has_text="VHHH —").click()
        page.get_by_role("row").filter(has_text="PAC7001").get_by_role("button", name="Plan Flight").click()
        page.get_by_label("Aircraft", exact=True).select_option(frame[0])
        status = page.locator("[data-load-status]")
        with page.expect_response(lambda r: r.url.endswith("/loadsheet") and r.request.post_data_json["cargo_ids"] is None) as allocation:
            page.get_by_role("button", name="Allocate automatically").click()
        assert allocation.value.json()["cargo_ids"] == cargo
        expect(status).to_contain_text("Preliminary loadsheet valid")
        summary = page.get_by_role("region", name="Load summary")
        expect(summary).to_contain_text("36,565 lb")
        expect(summary).to_contain_text("99%")
        expect(summary).not_to_contain_text("Usable cargo volume limit reached")
        page.get_by_role("tab", name="Load & Limits").click()
        deck = page.locator("[data-load-limits]")
        expect(deck.locator(".ls-deck-row").nth(0).get_by_role("button")).to_have_count(30)
        expect(deck.locator(".ls-deck-row").nth(1).get_by_role("button")).to_have_count(9)
        deck.locator("button.ls-cell:not(.empty)").first.click()
        inspector = deck.locator("[data-load-inspector]")
        expect(inspector).to_contain_text("Occupied cargo volume")
        expect(inspector).to_contain_text("Final destination")
        expect(inspector).to_contain_text("PANC")
        expect(inspector.get_by_role("button", name="Remove AWB", exact=False)).to_be_enabled()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
        if screenshot:
            page.screenshot(path=str(screenshot), full_page=True, animations="disabled")
        inspector.get_by_role("button", name="Remove AWB", exact=False).click()
        expect(summary.locator("[data-load-figure=awbs]")).to_have_text("19")
        expect(status).to_contain_text("Preliminary loadsheet valid")
        page.get_by_role("tab", name="Cargo Manifest").click()
        expect(page.locator("[data-load-manifest] tbody tr")).to_have_count(19)
        page.get_by_role("tab", name="Cargo Selection").click()
        with page.expect_response(lambda r: r.url.endswith("/loadsheet") and r.request.post_data_json["cargo_ids"] is None):
            page.get_by_role("button", name="Allocate automatically").click()
        expect(summary).to_contain_text("199,835 lb")
        expect(page.locator(".otto-loading progress")).to_have_count(2)
        expect(status).to_contain_text("Preliminary loadsheet valid")
        cargo_requests = []
        page.on("request", lambda request: cargo_requests.append(request.url)
                if "/loadsheet" in request.url or "/api/staff/otto/options" in request.url else None)
        page.locator(".otto-cargo-table tbody tr").last.scroll_into_view_if_needed()
        expect(summary).to_be_in_viewport()
        page.evaluate("window.scrollTo(0, 0)")
        assert not cargo_requests, cargo_requests
        page.get_by_label(f"Select AWB {excess[2]}", exact=True).check()
        expect(status).to_contain_text("usable cargo volume")
        expect(summary.get_by_text("Limiting constraint", exact=True).locator("..")).to_contain_text("usable cargo volume")
        expect(status).to_contain_text("Last valid preview")
        expect(page.get_by_role("button", name="Review release")).to_be_disabled()
        page.get_by_role("button", name=f"Deselect {excess[2]}", exact=True).click()
        expect(status).to_contain_text("Preliminary loadsheet valid")
        if viewport["width"] < 600:
            return

        from sim_sources import gc_interpolate
        mission = app.ROUTES["PAC7001"]
        dep, arr = mission["origin"], mission["destination"]
        point = gc_interpolate(dep["lat"], dep["lon"], arr["lat"], arr["lon"], .5)
        doc = simbrief_document(app, "PAC7001", frame[0], "B744F", 190_000, now, points=[point])
        # Use the same synthetic dry weight as the preliminary example.
        for key in ("est_zfw", "est_tow", "est_ldw"):
            doc["weights"][key] += 357_400 - round(app.FLEET["B744F"]["mtow_lbs"]*.54)
        page.get_by_label("Planning method").select_option("simbrief")
        page.get_by_text("Manual OFP import", exact=True).click()
        page.get_by_label("SimBrief JSON or XML").fill(json.dumps(doc))
        sticky = page.get_by_role("region", name="Load summary")
        sticky.evaluate("""el => {
          el.staleSeen = false;
          new MutationObserver(() => {
            if (el.dataset.loadState === 'stale') el.staleSeen = true;
          }).observe(el, {attributes:true, attributeFilter:['data-load-state']});
        }""")
        page.get_by_role("button", name="Validate imported OFP").click()
        expect(status).to_contain_text("190,000 lb of cargo")
        expect(status).to_contain_text("Last valid preview")
        expect(sticky).to_have_attribute("data-load-state", "invalid")
        assert sticky.evaluate("el => el.staleSeen")
        expect(page.locator(".otto-cargo-table input[name=cargo]:checked")).to_have_count(20)
        page.get_by_label("Planning method").select_option("estimated")
        with page.expect_response(lambda r: r.url.endswith("/dispatch") and r.request.post_data_json["action"] == "preview") as reviewed:
            page.get_by_role("button", name="Review release").click()
        assert reviewed.value.request.post_data_json["cargo_ids"] == cargo
        review = page.locator("[data-review]")
        review.get_by_text("Flight loadsheet and cargo manifest").click()
        expect(review.locator("[data-frozen-load] tbody tr")).to_have_count(20)
        expect(review.locator("[data-frozen-load]").get_by_role("button", name="Remove AWB", exact=False)).to_have_count(0)


if __name__ == "__main__":
    import app

    staff, *_ = setup(app, enforce_airframes=True, volumetric_loading=True)
    enable_unified_cargo(staff)
    policy(staff, True, 4)
    frame, cargo, excess = dense_fixture(app, int(time.time()))
    shots = os.environ.get("PAC_OTTO_LOAD_SCREENSHOTS")
    folder = Path(shots) if shots else None
    if folder:
        folder.mkdir(parents=True, exist_ok=True)
    server = make_server("127.0.0.1", 0, app.app, threaded=True)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    original = app.learned_dow

    def fixture_dow(code, *args, **kwargs):
        return {"dow": 357_400, "flights": 1} if code == "B744F" else original(code, *args, **kwargs)

    try:
        with patch.object(app, "learned_dow", fixture_dow), sync_playwright() as p, p.chromium.launch() as browser:
            for width, height, name in ((1440, 1000, "desktop"), (390, 844, "mobile")):
                exercise(app, browser, f"http://127.0.0.1:{server.server_port}", frame, cargo, excess,
                         dict(width=width, height=height), folder / f"loadsheet-{name}.png" if folder else None)
    finally:
        server.shutdown()
        thread.join()
    print("ok automatic AWB order, 747-400F cube, manual packing errors, smaller OFP, and desktop/mobile loadsheet")
