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


FULL_POSITIONS = "All positions occupied — compatible space may remain."


def check_position(inspector, remaining, weight):
    for label in ("Net cargo weight", "ULD tare", "Gross loaded weight", "Gross weight limit",
                  "Occupied cargo volume", "Usable volume limit", "Weight utilization", "Volume utilization",
                  "Remaining weight capacity", "Commercial unloading point"):
        expect(inspector.get_by_text(label, exact=True)).to_be_visible()
    expect(inspector.get_by_text("Commercial unloading point", exact=False).first.locator("..")).to_contain_text("PANC")
    expect(inspector.get_by_text("Estimated remaining volume", exact=True).locator("..")).to_contain_text(remaining)
    expect(inspector.get_by_text("Gross loaded weight", exact=True).locator("..")).to_contain_text(f"{weight:,} lb")
    expect(inspector.get_by_text("ULD tare", exact=True).locator("..")).to_contain_text("265 lb")
    expect(inspector.get_by_text("Gross weight limit", exact=True).locator("..")).to_contain_text("15,000 lb")
    expect(inspector.get_by_text("Remaining weight capacity", exact=True).locator("..")).to_contain_text(f"{15000-weight:,} lb")
    expect(inspector.get_by_text("Usable volume limit", exact=True).locator("..")).to_contain_text("18.7 m³")


def human(context, catalogue, folder, full=False):
    page = context.new_page()
    page.goto("/#missions")
    page.get_by_role("tab", name="Schedule Network").click()
    page.locator("#boardSearch").fill("PAC7001")
    page.locator('#manifest [data-id="PAC7001"]').click()
    dossier = page.locator("#dossier")
    dossier.locator('input[name="ac"][value="B744F"]').locator("..").click()
    dossier.get_by_role("tab", name="Load sheet", exact=False).click()
    expect(dossier.get_by_role("button", name="Fill to maximum available capacity")).to_be_visible()
    if full:
        expect(dossier.get_by_text(FULL_POSITIONS, exact=True)).to_be_visible()
        dossier.locator("button.ls-cell:not(.empty)").click()
        inspector = dossier.locator("#lsUnit")
        check_position(inspector, "3.7 m³", 6265)
        selected = dossier.locator("[data-transfer-id]:checked").first
        award = selected.get_attribute("data-transfer-id")
        selected.uncheck()
        check_position(inspector, "8.7 m³", 4265)
        dossier.locator(f'[data-transfer-id="{award}"]').check()
        check_position(inspector, "3.7 m³", 6265)
        dossier.locator("[data-transfer-id]:not(:checked)").check()
        expect(dossier.get_by_text("does not fit the remaining ULD position envelopes", exact=False)).to_be_visible()
        summary = dossier.get_by_role("region", name="Load summary")
        expect(summary).to_have_attribute("data-load-state", "invalid")
        expect(summary.locator("[data-load-figure=gross]")).to_have_text("—")
        dossier.locator(f'[data-transfer-id="{award}"]').uncheck()
        expect(summary).to_have_attribute("data-load-state", "valid")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
        page.close()
        return
    if folder and catalogue == "calibrated":
        dossier.locator(".ls-transfer-list").screenshot(path=folder / "human-selection.png", animations="disabled")
        dossier.locator("button.ls-cell:not(.empty)").first.click()
        dossier.locator("#lsUnit").screenshot(path=folder / "human-inspector.png", animations="disabled")
    dossier.get_by_role("tab", name="Cargo manifest", exact=False).click()
    manifest = dossier.locator(".ls-man")
    expect(manifest.locator("tbody > tr")).to_have_count(2 if catalogue == "calibrated" else 4)
    if catalogue == "calibrated":
        allocation = manifest.locator("details").first
        allocation.locator("summary").click()
        expect(allocation.locator("li")).to_have_count(3)
        expect(manifest).to_contain_text("tare")
    if folder:
        manifest.screenshot(path=folder / f"human-{catalogue}.png", animations="disabled")
    page.close()


def otto(context, frame, catalogue, folder, full=False):
    page = context.new_page()
    page.goto("/#staff/otto")
    page.get_by_role("button", name="Dispatch Flight").click()
    page.get_by_role("combobox", name="Origin airport").fill("VHHH")
    page.get_by_role("option").filter(has_text="VHHH —").click()
    page.get_by_role("row").filter(has_text="PAC7001").get_by_role("button", name="Plan Flight").click()
    page.get_by_label("Aircraft", exact=True).select_option(frame)
    with page.expect_response(lambda r: r.url.endswith("/loadsheet") and r.request.post_data_json["cargo_ids"] is None) as response:
        page.get_by_role("button", name="Allocate automatically").click()
    sheet = response.value.json()["loadsheet"]
    assert len(sheet["shipments"]) == (3 if full else 4)
    page.get_by_role("tab", name="Load & Limits").click()
    deck = page.locator("[data-load-limits]")
    loaded = deck.locator(".ls-cell:not(.empty)")
    expect(loaded).to_have_count(1 if full else 2 if catalogue == "calibrated" else 4)
    loaded.first.click()
    inspector = deck.locator("[data-load-inspector]")
    if full:
        summary = page.get_by_role("region", name="Load summary")
        expect(summary).to_contain_text(FULL_POSITIONS)
        expect(summary.get_by_text("Limiting constraint", exact=True)).to_have_count(0)
        check_position(inspector, "3.7 m³", 6265)
        inspector.get_by_role("button", name="Remove AWB", exact=False).first.click()
        check_position(inspector, "8.7 m³", 4265)
        expect(loaded).to_have_count(1)
        page.get_by_role("tab", name="Cargo Selection").click()
        choices = page.locator(".otto-cargo-table input[name=cargo]:not(:checked)")
        choices.first.check()
        expect(page.locator("[data-load-status]")).to_contain_text("Preliminary loadsheet valid")
        choices.check()
        expect(summary.get_by_text("Limiting constraint", exact=True).locator("..")).to_contain_text(
            "does not fit the remaining ULD position envelopes")
        sticky = page.get_by_role("region", name="Load summary")
        expect(sticky).to_have_attribute("data-load-state", "invalid")
        expect(sticky.locator("[data-load-figure=gross]")).to_have_text("—")
        page.locator(".otto-cargo-table input[name=cargo]:checked").last.uncheck()
        expect(sticky).to_have_attribute("data-load-state", "valid")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
        page.close()
        return
    if catalogue == "calibrated":
        inspector.locator("summary").click()
        expect(inspector.locator("li")).to_have_count(3)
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
            profile = uld_load.profile
            one_position = {"M02": profile("B744F")["M02"]}
            # Keep the real position envelope and exercise the normal loading APIs.
            def small_deck(code, configuration=None):
                return one_position if code == "B744F" else profile(code, configuration)

            with patch.object(uld_load, "profile", small_deck):
                for width, height in ((1440, 1040), (390, 844)):
                    with browser.new_context(base_url=origin, viewport=dict(width=width, height=height)) as context:
                        context.add_init_script("localStorage.setItem('pac-consent','1')")
                        context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(origin) else route.abort())
                        assert context.request.post("/api/auth/login", data=dict(pilot_id="PAC0001", password=PASSWORD)).ok
                        human(context, "calibrated", None, full=True)
                        otto(context, freight[0][0], "calibrated", None, full=True)
            with closing(app.db()) as con, con:
                con.execute("""UPDATE cargo_shipments SET handling='["ECC","RMD"]',
                    data=json_set(data,'$.shc',json('["ECC","RMD"]'),'$.handling',json('["ECC","RMD"]'),
                    '$.unit_details[0].shc',json('["ECC","RMD"]')) WHERE id=?""", (freight[-1][1],))
                con.execute("""UPDATE cargo_shipments SET commodity='Consumer electronics',handling='["DGR"]',
                    data=json_set(data,'$.shc',json('["DGR"]'),'$.handling',json('[]'),
                    '$.electronics_classification',json('{"variant":"handsets","battery":"unknown"}'),
                    '$.unit_details[0].shc',json('["DGR"]')) WHERE id=?""", (freight[-2][1],))
            with browser.new_context(base_url=origin, viewport=dict(width=1440, height=1040)) as context:
                context.add_init_script("localStorage.setItem('pac-consent','1')")
                context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(origin) else route.abort())
                assert context.request.post("/api/auth/login", data=dict(pilot_id="PAC0001", password=PASSWORD)).ok
                page = context.new_page()
                page.goto("/#staff/otto")
                page.get_by_role("button", name="Dispatch Flight").click()
                page.get_by_role("combobox", name="Origin airport").fill("VHHH")
                page.get_by_role("option").filter(has_text="VHHH —").click()
                page.get_by_role("row").filter(has_text="PAC7001").get_by_role("button", name="Plan Flight").click()
                page.get_by_label("Aircraft", exact=True).select_option(freight[0][0])
                choices = page.locator(".otto-cargo-table")
                review = choices.get_by_role("row").filter(has_text=freight[-2][2])
                expect(review.locator(".otto-handling-codes abbr")).to_have_text(["DGR"])
                review.get_by_text("Classification review required", exact=True).click()
                expect(review.get_by_text("handling classification needs verification", exact=False)).to_be_visible()
                review.locator("details.cargo-handling-details summary").click()
                expect(review.get_by_text("Handsets with battery details pending", exact=True)).to_be_visible()
                protected = choices.get_by_role("row").filter(has_text=freight[-1][2])
                expect(protected.locator(".otto-handling-codes abbr")).to_have_text(["ECC", "RMD"])
                protected.get_by_text("Separate position required", exact=True).click()
                expect(protected.get_by_text("Separate position required")).to_be_visible()
                expect(protected.get_by_text("Dangerous goods require separate handling", exact=False)).to_be_visible()
                choices.get_by_label(f"Select AWB {freight[0][2]}").check()
                protected.get_by_role("checkbox").check()
                expect(page.locator("[data-load-status]")).to_contain_text("Preliminary loadsheet valid")
                summary = page.get_by_role("region", name="Load summary")
                expect(summary.get_by_text("Compatible occupied space", exact=False)).to_be_visible()
                page.get_by_text("Flight Planning Details", exact=True).click()
                expect(page.locator("[data-flight-planning]").get_by_text("Main deck", exact=True)).to_be_visible()
                page.get_by_role("tab", name="Load & Limits").click()
                deck = page.locator("[data-load-limits]")
                deck.locator(".ls-cell:not(.empty)").nth(1).click()
                inspector = deck.locator("[data-load-inspector]")
                expect(inspector).to_contain_text("Dangerous goods require separate handling")
                expect(inspector).to_contain_text("Why this position opened")
                expect(inspector.get_by_text("Usable volume for consolidation").locator("..")).to_contain_text("0 m³")
                deck.locator(".ls-cell:not(.empty)").first.click()
                expect(inspector).to_contain_text("Permitted for compatible cargo")
    finally:
        server.shutdown()
        thread.join()
    print("ok matching Human and Otto ULD allocation on desktop and mobile")
