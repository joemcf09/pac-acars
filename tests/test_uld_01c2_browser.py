"""Show freshly generated handling profiles in the Human and Otto loadsheets."""

from contextlib import closing
import os
from pathlib import Path
from threading import Thread

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from otto_fixtures import policy
from test_directional_board import QuietRequests
from test_otto_loadsheet import enable_unified_cargo
from test_soc_operations import setup
from test_staff_schedules import PASSWORD
from tools.audit_native_cargo import NOW, catalogue, fixture_route, tender


PRODUCT = "Semiconductor devices without batteries"
FRAME = "OT-NATIVE1"


def seed(app):
    staff, *_ = setup(app, enforce_airframes=True, volumetric_loading=True, cargo_orders_enabled=False)
    enable_unified_cargo(staff)
    policy(staff, True, 6)
    case = next(case for case in catalogue() if case.identifier == "profile:semis")
    route = fixture_route("RCTP", "PANC")
    with closing(app.db()) as con, con:
        con.execute("INSERT INTO airframes(reg,type,location,status) VALUES (?,'B748F','RCTP','Available')", (FRAME,))
        for seed in (113, 279):
            data, receipt = tender(case, app.FLEET, route=route, weight=1800, seed=seed, channel="manual")
            app.cargo_orders.receive_order(con, "RCTP", data, receipt, NOW)


def inspect(cargo, inspector):
    expect(cargo.get_by_text(PRODUCT, exact=True).first).to_be_visible()
    cargo.get_by_text("Instructions", exact=True).first.click()
    expect(cargo.get_by_text("Battery-free", exact=True).first).to_be_visible()
    expect(cargo.get_by_text("PAC simulated catalogue", exact=True).first).to_be_visible()
    if inspector:
        expect(inspector.get_by_text("Controlled room temperature", exact=False).first).to_be_visible()


def human(context, folder):
    page = context.new_page()
    page.goto("/#missions")
    page.get_by_role("tab", name="Schedule Network").click()
    page.locator("#boardSearch").fill("PAC7002")
    page.locator('#manifest [data-id="PAC7002"]').click()
    dossier = page.locator("#dossier")
    dossier.locator('input[name="ac"][value="B748F"]').locator("..").click()
    dossier.get_by_role("tab", name="Load sheet", exact=False).click()
    dossier.get_by_role("button", name="Fill to maximum available capacity").click()
    units = dossier.locator(".ls-cell:not(.empty)")
    expect(units).to_have_count(1)
    units.first.click()
    inspect(dossier.locator(".ls-transfer-list"), dossier.locator("#lsUnit"))
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
    if folder:
        dossier.screenshot(path=folder / "human-native-loadsheet.png", animations="disabled")
    page.close()


def otto(context, folder):
    page = context.new_page()
    page.goto("/#staff/otto")
    page.get_by_role("button", name="Dispatch Flight").click()
    page.get_by_role("combobox", name="Origin airport").fill("RCTP")
    page.get_by_role("option").filter(has_text="RCTP —").click()
    page.get_by_role("row").filter(has_text="PAC7002").get_by_role("button", name="Plan Flight").click()
    page.get_by_label("Aircraft", exact=True).select_option(FRAME)
    inspect(page.get_by_role("row").filter(has_text=PRODUCT).first, None)
    if folder:
        page.screenshot(path=folder / "otto-native-warehouse.png", full_page=True, animations="disabled")
    with page.expect_response(lambda res: res.url.endswith("/loadsheet") and res.request.post_data_json["cargo_ids"] is None) as res:
        page.get_by_role("button", name="Allocate automatically").click()
    sheet = res.value.json()["loadsheet"]
    assert len(sheet["shipments"]) == 2 and len(sheet["positions"]) == 1
    page.get_by_role("tab", name="Load & Limits").click()
    pane = page.locator("[data-load-limits]")
    pane.locator(".ls-cell:not(.empty)").click()
    expect(pane.get_by_text("Controlled room temperature", exact=False).first).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
    if folder:
        pane.screenshot(path=folder / "otto-native-loadsheet.png", animations="disabled")
    page.close()


def run(app):
    seed(app)
    screenshots = os.environ.get("PAC_ULD01C2_SCREENSHOTS")
    folder = Path(screenshots) if screenshots else None
    if folder:
        folder.mkdir(parents=True, exist_ok=True)
    server = make_server("127.0.0.1", 0, app.app, threaded=True, request_handler=QuietRequests)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    origin = f"http://127.0.0.1:{server.server_port}"
    try:
        with sync_playwright() as playwright, playwright.chromium.launch() as browser:
            with browser.new_context(base_url=origin, viewport={"width": 1440, "height": 1040}) as context:
                context.add_init_script("localStorage.setItem('pac-consent','1')")
                context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(origin) else route.abort())
                assert context.request.post("/api/auth/login", data=dict(pilot_id="PAC0001", password=PASSWORD)).ok
                human(context, folder)
                otto(context, folder)
    finally:
        server.shutdown()
        thread.join()


if __name__ == "__main__":
    import app

    run(app)
    print("ok fresh catalogue evidence in Human and Otto loadsheets")
