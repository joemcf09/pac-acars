"""Exercise the same Taipei stock in Human and Otto loadsheets."""
from contextlib import closing
import json
import os
from pathlib import Path
from threading import Thread
import time

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from otto_fixtures import policy, stock
from test_directional_board import QuietRequests
from test_otto_loadsheet import enable_unified_cargo
from test_soc_operations import setup
from test_staff_schedules import PASSWORD


def seed(app):
    from shipments import HANDLING

    staff, *_ = setup(app, enforce_airframes=True, volumetric_loading=True, cargo_orders_enabled=False)
    enable_unified_cargo(staff)
    policy(staff, True, 6)
    freight = stock(app, 2, now=int(time.time()), origin="RCTP", aircraft="B748F", weight_lbs=2690)
    classification = dict(variant="semiconductors", battery="none", product="Semiconductor devices without batteries")
    evidence = dict(version="uld-01c-v1", source="pac_reviewed_evidence", temperature_profile="room",
                    required_c=[15, 25], packaging="validated_room_carton", active=False, refrigerant="none")
    with closing(app.db()) as con, con:
        for _, sid, _ in freight:
            stored = con.execute("SELECT data FROM cargo_shipments WHERE id=?", (sid,)).fetchone()[0]
            data = json.loads(stored)
            data.update(unified_persistent_cargo=True, packaging_state="repackable", shc=["CRT"],
                        handling=[HANDLING["CRT"]], electronics_classification=classification,
                        contents="Semiconductor devices without batteries", uld_compatibility=evidence)
            data["awb_doc"]["vol_m3"] = 6.24
            data["unit_details"][0].update(shc=["CRT"], electronics_classification=classification)
            con.execute("""UPDATE cargo_shipments SET data=?, handling=?, commodity=? WHERE id=?""",
                        (json.dumps(data), json.dumps(data["handling"]), data["contents"], sid))
    return freight


def inspect(pane, inspector, count, compatible, folder, label):
    loaded = pane.locator(".ls-cell:not(.empty)")
    expect(loaded).to_have_count(count)
    loaded.first.click()
    expect(inspector.get_by_text("Remaining weight capacity", exact=True)).to_be_visible()
    if compatible:
        expect(inspector.get_by_text("Compatibility group", exact=True)).to_be_visible()
        expect(inspector.get_by_text("Controlled room temperature", exact=False).first).to_be_visible()
        for entry in ("Required equipment", "Remaining physical weight", "Remaining physical volume",
                      "Usable weight for consolidation", "Usable volume for consolidation"):
            expect(inspector.get_by_text(entry, exact=True)).to_be_visible()
        expect(inspector.get_by_text("Matching handling required", exact=True)).to_be_visible()
    if folder:
        inspector.screenshot(path=folder / (label + ".png"), animations="disabled")


def human(context, count, compatible, folder):
    page = context.new_page()
    page.goto("/#missions")
    page.get_by_role("tab", name="Schedule Network").click()
    page.locator("#boardSearch").fill("PAC7002")
    page.locator('#manifest [data-id="PAC7002"]').click()
    dossier = page.locator("#dossier")
    dossier.locator('input[name="ac"][value="B748F"]').locator("..").click()
    dossier.get_by_role("tab", name="Load sheet", exact=False).click()
    dossier.get_by_role("button", name="Fill to maximum available capacity").click()
    inspect(dossier, dossier.locator("#lsUnit"), count, compatible, folder, "human-rctp")
    page.close()


def otto(context, frame, count, compatible, folder, width):
    page = context.new_page()
    page.goto("/#staff/otto")
    page.get_by_role("button", name="Dispatch Flight").click()
    page.get_by_role("combobox", name="Origin airport").fill("RCTP")
    page.get_by_role("option").filter(has_text="RCTP —").click()
    page.get_by_role("row").filter(has_text="PAC7002").get_by_role("button", name="Plan Flight").click()
    page.get_by_label("Aircraft", exact=True).select_option(frame)
    with page.expect_response(lambda res: res.url.endswith("/loadsheet") and res.request.post_data_json["cargo_ids"] is None) as request:
        page.get_by_role("button", name="Allocate automatically").click()
    sheet = request.value.json()["loadsheet"]
    assert len(sheet["shipments"]) == 2 and len(sheet["positions"]) == count
    requests = []
    page.on("request", lambda req: requests.append(req.url) if req.url.endswith("/loadsheet") else None)
    page.get_by_role("tab", name="Load & Limits").click()
    deck = page.locator("[data-load-limits]")
    inspector = deck.locator("[data-load-inspector]")
    inspect(deck, inspector, count, compatible, folder, f"otto-rctp-{width}")
    inspector.scroll_into_view_if_needed()
    assert not requests
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
    page.close()


def exercise(app, *, compatible=True):
    freight = seed(app)
    count = 1 if compatible else 2
    screenshots = os.environ.get("PAC_ULD01C_SCREENSHOTS")
    folder = Path(screenshots) if screenshots else None
    if folder:
        folder.mkdir(parents=True, exist_ok=True)
    server = make_server("127.0.0.1", 0, app.app, threaded=True, request_handler=QuietRequests)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    origin = f"http://127.0.0.1:{server.server_port}"
    try:
        with sync_playwright() as playwright, playwright.chromium.launch() as browser:
            for width in (1440, 820, 390):
                with browser.new_context(base_url=origin, viewport={"width": width, "height": 1000}) as context:
                    context.add_init_script("localStorage.setItem('pac-consent','1')")
                    context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(origin) else route.abort())
                    assert context.request.post("/api/auth/login", data=dict(pilot_id="PAC0001", password=PASSWORD)).ok
                    if width == 1440:
                        human(context, count, compatible, folder)
                    otto(context, freight[0][0], count, compatible, folder, width)
    finally:
        server.shutdown()
        thread.join()


if __name__ == "__main__":
    import app

    exercise(app)
    print("ok Human and Otto Taipei loadsheets on desktop, tablet and mobile")
