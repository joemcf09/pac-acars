"""Use identical station stock to exercise both real planning interfaces."""
from contextlib import closing
import os
from pathlib import Path
from threading import Thread
from types import SimpleNamespace
import time
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from otto_fixtures import policy, stock
from test_directional_board import QuietRequests
from test_otto_loadsheet import enable_unified_cargo
from test_soc_operations import setup
from test_staff_schedules import PASSWORD


def human(context, catalogue, folder):
    page = context.new_page()
    page.goto("/#missions")
    page.get_by_role("tab", name="Schedule Network").click()
    page.locator("#boardSearch").fill("PAC7001")
    page.locator('#manifest [data-id="PAC7001"]').click()
    dossier = page.locator("#dossier")
    dossier.locator('input[name="ac"][value="B744F"]').locator("..").click()
    dossier.get_by_role("tab", name="Load sheet", exact=False).click()
    expect(dossier.get_by_text("Allocate automatically", exact=True)).to_be_visible()
    dossier.get_by_role("tab", name="Cargo manifest", exact=False).click()
    manifest = dossier.locator(".ls-man")
    expect(manifest.locator("tbody > tr")).to_have_count(2 if catalogue == "calibrated" else 4)
    if catalogue == "calibrated":
        allocation = manifest.locator("details").first
        allocation.locator("summary").click()
        expect(allocation.locator("li")).to_have_count(2)
        expect(manifest).to_contain_text("tare")
    if folder:
        manifest.screenshot(path=folder / f"human-{catalogue}.png", animations="disabled")
    page.close()


def otto(context, frame, catalogue, folder):
    page = context.new_page()
    page.goto("/#staff/otto")
    page.get_by_role("button", name="Dispatch Flight").click()
    page.get_by_label("Flight number").fill("PAC7001")
    page.get_by_label("Aircraft type").fill("B744F")
    page.get_by_role("button", name="Find scheduled flights").click()
    page.get_by_role("row").filter(has_text="PAC7001").get_by_role("button", name="Plan Flight").click()
    page.get_by_label("Aircraft", exact=True).select_option(frame)
    with page.expect_response(lambda r: r.url.endswith("/loadsheet") and r.request.post_data_json["cargo_ids"] is None) as response:
        page.get_by_role("button", name="Allocate automatically").click()
    sheet = response.value.json()["loadsheet"]
    assert len(sheet["shipments"]) == 4
    page.get_by_role("tab", name="Load & Limits").click()
    deck = page.locator("[data-load-limits]")
    loaded = deck.locator(".ls-cell:not(.empty)")
    expect(loaded).to_have_count(2 if catalogue == "calibrated" else 4)
    loaded.first.click()
    inspector = deck.locator("[data-load-inspector]")
    if catalogue == "calibrated":
        inspector.locator("summary").click()
        expect(inspector.locator("li")).to_have_count(2)
        expect(inspector).to_contain_text("ULD tare")
        deck.get_by_text("Compartment loading", exact=True).click()
        expect(deck.get_by_role("rowheader", name="Forward lower hold")).to_be_visible()
        expect(deck.get_by_role("rowheader", name="Aft lower hold")).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
        assert sheet["totals"]["loaded_payload_lbs"] > sheet["totals"]["weight_lbs"]
    if folder:
        deck.screenshot(path=folder / f"otto-{catalogue}.png", animations="disabled")
    page.close()


if __name__ == "__main__":
    import app
    import uld_load

    staff, *_ = setup(app, enforce_airframes=True, volumetric_loading=True, cargo_orders_enabled=False)
    enable_unified_cargo(staff)
    policy(staff, True, 6)
    freight = stock(app, 4, now=int(time.time()), aircraft="B744F", weight_lbs=2000)
    with closing(app.db()) as con, con:
        con.executemany("""UPDATE cargo_shipments SET data=json_set(data,'$.unified_persistent_cargo',json('true'),
                            '$.awb_doc.vol_m3',5,'$.packaging_state','repackable') WHERE id=?""",
                        [(sid,) for _, sid, _ in freight])
    screenshots = os.environ.get("PAC_ULD_SCREENSHOTS") or os.environ.get("PAC_EXPORT_SCREENSHOTS")
    directory = Path(screenshots) if screenshots else None
    if directory:
        directory.mkdir(parents=True, exist_ok=True)
    server = make_server("127.0.0.1", 0, app.app, threaded=True, request_handler=QuietRequests)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    origin = f"http://127.0.0.1:{server.server_port}"
    try:
        with sync_playwright() as playwright, playwright.chromium.launch() as browser:
            for name, selected_mode in (("legacy", "baseline"), ("calibrated", "combined")):
                with browser.new_context(base_url=origin, viewport=dict(width=1440, height=1040)) as context:
                    context.add_init_script("localStorage.setItem('pac-consent','1')")
                    context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(origin) else route.abort())
                    assert context.request.post("/api/auth/login", data=dict(pilot_id="PAC0001", password=PASSWORD)).ok
                    with patch.object(uld_load, "mode", SimpleNamespace(get=lambda: selected_mode)):
                        human(context, name, directory)
                        otto(context, freight[0][0], name, directory)
            with browser.new_context(base_url=origin, viewport=dict(width=390, height=844)) as context:
                context.add_init_script("localStorage.setItem('pac-consent','1')")
                context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(origin) else route.abort())
                assert context.request.post("/api/auth/login", data=dict(pilot_id="PAC0001", password=PASSWORD)).ok
                otto(context, freight[0][0], "calibrated", None)
    finally:
        server.shutdown()
        thread.join()
    print("ok matching Human and Otto ULD allocation on desktop and mobile")
