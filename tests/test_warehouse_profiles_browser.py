"""Configure, preview and roll back warehouse pressure using the Staff workspace."""
from contextlib import closing
import os
from pathlib import Path
from threading import Thread
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from otto_fixtures import stock
from test_cargo_intelligence import setup, state
from test_daily_cargo import switch
from test_soft_warehouse import save
from test_staff_schedules import PASSWORD, json_ok


def test_warehouse_pressure_staff_workflow():
    import app as A
    import auth
    import company
    import warehouse_pressure as pressure

    staff, _ = setup(A)
    switch(staff, A.cargo_daily.SETTING, True)
    switch(staff, pressure.SETTING, True)
    json_ok(save(staff, {"overrides": {"PANC": {"capacity_lbs": 250_000}}}))
    stock(A, 1, now=A.time.time()-60, origin="PANC", destination="KSEA", weight_lbs=340_000)
    with closing(A.db()) as con, con:
        con.execute("INSERT INTO pilots(id,name,status) VALUES('PAC0041','Observer','Active')")
        company.assign(con, "PAC0041", "staff_observer")
    auth._set_password("PAC0041", PASSWORD)
    original = state(A)
    server = make_server("127.0.0.1", 0, A.app, threaded=True)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}"
    screenshots = os.environ.get("DC07D_SCREENSHOTS")

    def open_workspace(browser, pilot_id):
        page = browser.new_page(base_url=url, viewport={"width": 1440, "height": 1050})
        page.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url) else route.abort())
        page.add_init_script("localStorage.setItem('pac-consent','1')")
        page.goto("/up")
        assert page.evaluate("""([pilot_id,password]) => fetch('/api/auth/login',{method:'POST',
            headers:{'Content-Type':'application/json'},body:JSON.stringify({pilot_id,password})}).then(r=>r.ok)""",
            [pilot_id, PASSWORD])
        page.goto("/#staff/cargostock")
        page.get_by_role("button", name="Warehouse Pressure", exact=True).click()
        return page

    try:
        with (patch.object(A, "stock_cargo_orders", side_effect=AssertionError("Staff pressure started stocking")),
              sync_playwright() as playwright, playwright.chromium.launch() as browser):
            page = open_workspace(browser, "PAC0001")
            profile = page.get_by_label("Pressure profile", exact=True)
            profile.select_option("balanced_hub")
            expect(page.get_by_role("img", name="Generation factor by warehouse occupancy")).to_be_visible()
            network = page.get_by_label("Network default")
            network.select_option("controlled_outstation")
            page.get_by_label("PAC hubs", exact=True).select_option("balanced_hub")
            page.get_by_label("Other stations", exact=True).select_option("controlled_outstation")
            page.get_by_role("button", name="Create custom from profile").click()
            page.get_by_label("Custom profile name").fill("Anchorage 145")
            page.get_by_label("Total native admission ceiling (%)").fill("145")
            save_button = page.get_by_role("button", name="Save changes")
            save_button.click()
            expect(page.locator("[data-cargo-status]")).to_contain_text("Warehouse occupancy must increase")
            page.get_by_role("button", name="Discard draft").click()
            expect(network).to_have_value("")
            expect(profile.locator("option")).to_have_count(3)
            page.get_by_label("PAC hubs", exact=True).select_option("balanced_hub")
            page.get_by_label("Other stations", exact=True).select_option("controlled_outstation")
            profile.select_option("controlled_outstation")
            page.get_by_role("button", name="Create custom from profile").click()
            page.get_by_label("Custom profile name").fill("Anchorage test")
            page.get_by_label("Generation breakpoint 5").fill("70")
            page.get_by_role("button", name="Add breakpoint").click()
            page.get_by_role("button", name="Remove breakpoint 12").click()
            page.get_by_label("Airport ICAO", exact=True).fill("PANC")
            page.get_by_label("Airport profile").select_option("custom-1")
            page.get_by_role("button", name="Set airport assignment").click()
            expect(page.get_by_role("button", name="Remove PANC pressure override")).to_be_visible()
            page.get_by_label("Filter preview airports").fill("PANC")
            before_preview = state(A)
            page.get_by_role("button", name="Preview draft").click()
            expect(page.locator("[data-pressure-results]")).to_contain_text("Legacy soft capacity · Legacy fallback")
            expect(page.locator("[data-pressure-results]")).to_contain_text("Anchorage test · Airport override")
            assert state(A) == before_preview
            save_button.click()
            expect(page.locator("[data-cargo-status]")).to_contain_text("Saved")
            page.get_by_role("button", name="Demand Explorer", exact=True).click()
            page.get_by_label("Origin ICAO").fill("PANC")
            page.get_by_label("Final destination ICAO").fill("KCVG")
            page.get_by_role("button", name="Compare demand").click()
            expect(page.locator("#cargoDemandResult")).to_contain_text("Anchorage test · Airport override")
            expect(page.locator("#cargoDemandResult")).to_contain_text("total native ceiling")
            page.get_by_role("button", name="Warehouse Pressure", exact=True).click()
            page.get_by_role("button", name="Remove PANC pressure override").click()
            page.get_by_label("Filter preview airports").fill("PANC")
            page.get_by_role("button", name="Preview draft").click()
            expect(page.locator("[data-pressure-results]")).to_contain_text("Balanced hub · PAC hubs")
            save_button.click()
            expect(page.locator("[data-cargo-status]")).to_contain_text("Saved")
            profile.select_option("balanced_hub")
            page.get_by_label("Filter preview airports").fill("PANC")
            page.get_by_role("button", name="Preview draft").click()
            expect(page.locator("[data-pressure-results]")).to_contain_text("Balanced hub · PAC hubs")
            for name, width in (("desktop", 1440), ("tablet", 800), ("mobile", 390)):
                page.set_viewport_size({"width": width, "height": 1050})
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 2")
                if screenshots:
                    page.locator(".warehouse-pressure").screenshot(path=Path(screenshots)/f"pressure-{name}.png")
            page.get_by_role("button", name="Restore legacy assignments in draft").click()
            save_button.click()
            expect(page.locator("[data-cargo-status]")).to_contain_text("Saved")
            assert state(A)["cargo_shipments"] == original["cargo_shipments"]
            observer = open_workspace(browser, "PAC0041")
            expect(observer.get_by_role("button", name="Save changes")).to_have_count(0)
            expect(observer.get_by_label("Network default")).to_be_disabled()
            expect(observer.get_by_role("button", name="Preview draft")).to_have_count(0)
            expect(observer.get_by_role("button", name="Create custom from profile")).to_have_count(0)
    finally:
        server.shutdown()
        thread.join(timeout=5)
