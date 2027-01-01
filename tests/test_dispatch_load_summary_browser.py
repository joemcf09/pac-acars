"""Exercise the common Human and Otto cargo summary with real loadsheet responses."""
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

LONG_HANDLING = (
    "Keep this consignment upright at all times. Confirm the insulated packaging stays sealed "
    "through acceptance, warehouse storage, unit build-up and every transfer. Keep away from "
    "heat sources and leave room for inspection. Notify warehouse control before releasing "
    "the shipment and retain the original handling record."
)


def human(page):
    page.goto("/#missions")
    page.get_by_role("tab", name="Schedule Network").click()
    page.locator("#boardSearch").fill("PAC7001")
    page.locator('#manifest [data-id="PAC7001"]').click()
    dossier = page.locator("#dossier")
    dossier.locator('input[name="ac"][value="B744F"]').locator("..").click()
    dossier.get_by_role("tab", name="Load sheet", exact=False).click()
    expect(dossier.get_by_role("button", name="Fill to maximum available capacity")).to_be_visible()
    return dossier


def otto(page, frame):
    page.goto("/#staff/otto")
    page.get_by_role("button", name="Dispatch Flight").click()
    page.get_by_role("combobox", name="Origin airport").fill("VHHH")
    page.get_by_role("option").filter(has_text="VHHH —").click()
    page.get_by_role("row").filter(has_text="PAC7001").get_by_role("button", name="Plan Flight").click()
    page.get_by_label("Aircraft", exact=True).select_option(frame)
    expect(page.get_by_role("button", name="Allocate automatically")).to_be_enabled()
    return page.locator(".otto-dispatch-body")


def validate_summary(summary, sheet, count, *, human):
    expect(summary).to_have_attribute("data-load-state", "valid")
    expect(summary.locator("[data-summary-flight]")).to_contain_text("B744F")
    expect(summary.locator("[data-summary-flight]")).to_contain_text("VHHH → PANC")
    total = sheet["totals"]
    room = sheet["cargo_room_lbs"] if human else sheet["room_lbs"]
    used = len(sheet["positions"])
    available = len(sheet["deck"]["main"]) + len(sheet["deck"]["lower"]) - used
    loaded = total["loaded_payload_lbs"]
    assert loaded == total["weight_lbs"] + total["uld_tare_lbs"]
    expect(summary.locator("[data-load-figure=awbs]")).to_have_text(str(count))
    expect(summary.locator("[data-load-figure=net]")).to_have_text(f"{total['weight_lbs']:,} lb")
    expect(summary.locator("[data-load-figure=gross]")).to_have_text(f"{loaded:,} lb")
    expect(summary.locator("[data-load-figure=remaining]")).to_have_text(f"{room-loaded:,} lb")
    expect(summary.locator("[data-load-figure=positions]")).to_have_text(f"{used} occupied · {available} available")
    cube, volume = (sheet["usable_cube"]["occupied_m3"], sheet["usable_cube"]["capacity_m3"]) if human else (
        sheet["volume_m3"], sheet["available_volume_m3"])
    for label, pct in (("Payload utilization", loaded / room), ("Volume utilization", cube / volume)):
        expect(summary.get_by_role("progressbar", name=label)).to_have_attribute("aria-valuetext", f"{int(pct*100+.5)}%")


def inspect_handling(rows):
    instructions = rows.locator("details.cargo-handling-details").first
    expect(instructions.get_by_text(LONG_HANDLING, exact=True)).to_be_hidden()
    trigger = instructions.locator("summary")
    trigger.focus()
    trigger.press("Enter")
    expect(instructions.get_by_text(LONG_HANDLING, exact=True)).to_be_visible()
    trigger.press("Enter")
    expect(instructions.get_by_text(LONG_HANDLING, exact=True)).to_be_hidden()


def validate_scroll(page, summary, rows, path):
    calls = []
    page.on("request", lambda request: calls.append(request.url) if "/api/" in request.url else None)
    check = """(summary) => {
      const top = summary.getBoundingClientRect().top;
      const nav = [...document.querySelectorAll('body > header, .staff-toolbar')].filter(
        el => getComputedStyle(el).position === 'sticky' && el.getBoundingClientRect().top <= top + 1);
      return {top, expected:Math.max(0, ...nav.map(el => el.getBoundingClientRect().bottom)),
        height:summary.offsetHeight, width:document.documentElement.scrollWidth, viewport:innerWidth};
    }"""
    for index in (8, 19, 13):
        rows.nth(index).evaluate("row => row.scrollIntoView({block:'center'})")
        result = summary.evaluate(check)
        assert abs(result["top"] - result["expected"]) <= 2, result
        assert result["height"] < page.viewport_size["height"] * .32, result
        assert result["width"] <= result["viewport"] + 1, result
    page.wait_for_timeout(400)
    assert not calls, calls
    if path:
        page.screenshot(path=str(path), animations="disabled")


def exercise(page, work, width_name, folder, *, is_human, awb_by_id):
    summary = work.get_by_role("region", name="Load summary")
    rows = work.locator(".ls-transfer-row" if is_human else ".otto-cargo-table tbody tr")
    inspect_handling(rows)
    endpoint = "/api/plan/loadsheet" if is_human else "/api/staff/otto/loadsheet"
    button = work.get_by_role("button", name="Fill to maximum available capacity" if is_human else "Allocate automatically")

    def matching(response, automatic):
        if not response.url.endswith(endpoint) or response.request.method != "POST":
            return False
        details = response.request.post_data_json
        return bool(details.get("fill_available")) == automatic if is_human else (details.get("cargo_ids") is None) == automatic

    summary.evaluate("""el => {
      el.calculatingSeen = false;
      new MutationObserver(() => {
        if (el.dataset.loadState === 'calculating') el.calculatingSeen = true;
      }).observe(el, {attributes:true, attributeFilter:['data-load-state']});
    }""")
    with page.expect_response(lambda response: matching(response, True)) as fill:
        button.click()
    assert fill.value.ok, fill.value.json()
    data = fill.value.json()
    sheet = data if is_human else data["loadsheet"]
    ids = data["cargo_transfer_ids" if is_human else "cargo_ids"]
    assert len(ids) > len(sheet["positions"]) and sheet["totals"]["uld_tare_lbs"] > 0
    validate_summary(summary, sheet, len(ids), human=is_human)
    assert summary.evaluate("el => el.calculatingSeen")

    picked_id = ids[0]
    if not is_human:
        work.get_by_label("Filter cargo").fill(awb_by_id[picked_id])
    selector = f'[data-transfer-id="{picked_id}"]' if is_human else f'input[value="{picked_id}"]'
    checkbox = work.locator(selector)
    expect(checkbox).to_be_checked()
    for checked, count in ((False, len(ids)-1), (True, len(ids))):
        with page.expect_response(lambda response: matching(response, False)) as repack:
            checkbox.set_checked(checked)
        assert repack.value.ok, repack.value.json()
        body = repack.value.json()
        validate_summary(summary, body if is_human else body["loadsheet"], count, human=is_human)

    if not is_human:
        work.get_by_label("Filter cargo").fill("")
        work.get_by_role("button", name="Next cargo page").click()
        expect(work.locator("[data-cargo-pages]")).to_contain_text("Cargo page 2 of 2")
        work.get_by_role("button", name="Previous cargo page").click()

    prefix = "human" if is_human else "otto"
    validate_scroll(page, summary, rows, folder / f"{prefix}-{width_name}.png" if folder else None)


if __name__ == "__main__":
    import app
    import uld_load

    staff, *_ = setup(app, enforce_airframes=True, volumetric_loading=True, cargo_orders_enabled=False)
    enable_unified_cargo(staff)
    policy(staff, True, 4)
    freight = stock(app, 44, now=int(time.time()), aircraft="B744F", weight_lbs=2000)
    frame = freight[0][0]
    awb_by_id = {sid: awb for _, sid, awb in freight}
    with closing(app.db()) as con, con:
        con.execute("DELETE FROM airframes WHERE reg LIKE 'OT-%' AND reg<>?", (frame,))
        con.executemany("""UPDATE cargo_shipments SET data=json_set(data,'$.unified_persistent_cargo',json('true'),
                            '$.awb_doc.vol_m3',5,'$.packaging_state','repackable',
                            '$.awb_doc.handling_info',?) WHERE id=?""",
                        [(LONG_HANDLING if index % 5 == 0 else "", sid) for index, (_, sid, _) in enumerate(freight)])
    folder = Path(os.environ["PAC_DISPATCH_SUMMARY_SCREENSHOTS"]) if os.environ.get("PAC_DISPATCH_SUMMARY_SCREENSHOTS") else None
    if folder:
        folder.mkdir(parents=True, exist_ok=True)
    server = make_server("127.0.0.1", 0, app.app, threaded=True, request_handler=QuietRequests)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    origin = f"http://127.0.0.1:{server.server_port}"
    try:
        with (patch.object(uld_load, "mode", SimpleNamespace(get=lambda: "combined")),
              sync_playwright() as playwright, playwright.chromium.launch() as browser):
            for width, height, name in ((1440, 1000, "desktop"), (820, 960, "tablet"), (390, 844, "mobile")):
                with browser.new_context(base_url=origin, viewport=dict(width=width, height=height)) as context:
                    context.add_init_script("localStorage.setItem('pac-consent','1')")
                    if name == "tablet":
                        context.add_init_script("localStorage.setItem('pac-theme','dark'); localStorage.setItem('pac-design','classic')")
                    context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(origin) else route.abort())
                    assert context.request.post("/api/auth/login", data=dict(pilot_id="PAC0001", password=PASSWORD)).ok
                    page = context.new_page()
                    exercise(page, human(page), name, folder, is_human=True, awb_by_id=awb_by_id)
                    dispatch_page = context.new_page()
                    exercise(dispatch_page, otto(dispatch_page, frame), name, folder, is_human=False, awb_by_id=awb_by_id)
    finally:
        server.shutdown()
        thread.join()
    print("ok sticky Human and Otto load summaries, packing and responsive cargo selection")
