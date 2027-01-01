"""Presentation fixtures for the Otto acceptance follow-up and its before/after captures."""
from contextlib import closing
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sys
from threading import Thread
import time

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from otto_fixtures import dispatch_body, stock, submit
from ux_04_fixtures import OTTO, PASSWORD, client_for, fixtures, nonce

BASELINE = os.environ.get("PAC_OTTO_PRESENTATION_BASELINE")
EVIDENCE = os.environ.get("PAC_OTTO_PRESENTATION_EVIDENCE")
ROUTE = (
    "HAGOL DCT VHP J80 IOW J16 FOD J82 OBH J10 ONL J94 RAP J136 MLS J90 BIL "
    "J136 MLP J54 EPH J90 SEA J523 YYJ DCT TOU DCT 48N130W 51N140W "
    "54N150W 55N160W 55N170W 54N180E/N0460F350 51N170E 47N160E "
    "43N150E DCT AKASU Y808 OATIS Y303 LALID Y28 GULKI DCT KAIHO"
)
INSTRUCTIONS = (
    "Keep hatching eggs upright in ventilated trays. Maintain 16–18 °C through the warehouse, ramp and aircraft "
    "handover. Do not stack or place heavy freight above the trays. Load in the assigned temperature-controlled "
    "position, keep ventilation clear, and offload first to the designated temperature-controlled vehicle. "
    "Handling reference EGGS-KCVG-VENTILATED-TRAYS-TEMPERATURE-CONTROLLED-FIRST-OFFLOAD."
)
AWB_TEMP = "16–18 °C"


def seed(A):
    accounts = fixtures(A)
    owner = client_for(A, "PAC0001")
    assert owner.post("/api/settings", json={"volumetric_loading": True}).status_code == 200
    scheduled = stock(A, 1, now=time.time(), origin="KCVG", destination="KLAX", aircraft="B763F")[0]
    dispatcher = client_for(A, accounts["dispatcher"])
    flight_id, _, _ = submit(dispatcher, nonce(dispatcher)["X-Otto-Confirmation"], dispatch_body("PAC1001", scheduled))
    cargo = stock(A, 48, now=time.time(), origin="KCVG", destination="KLAX", aircraft="B763F", weight_lbs=500)
    eggs = cargo[0]
    with closing(A.db()) as con, con:
        row = con.execute("SELECT detail FROM otto_flights WHERE id=?", (flight_id,)).fetchone()
        release = json.loads(row["detail"])
        # A display-only reproduction of the reported flight, with a representative synthetic filed route.
        dep = datetime(2026, 12, 30, 3, 15, tzinfo=timezone.utc).timestamp()
        arr = datetime(2026, 12, 30, 16, 30, tzinfo=timezone.utc).timestamp()
        release["booking"]["flight_number"] = "PAC5885"
        release["report"].update(dep="KCVG", arr="RJAA", block_min=795, flight_min=770)
        release["schedule"].update(out=dep, **{"in": arr})
        release["nav_plan"] = dict(method="preferred", route=ROUTE, provenance="PAC acceptance fixture")
        release["estimates"]["revenue"] = 125_000
        release["distance_nm"] = 5800
        con.execute("""UPDATE otto_flights SET status='Enroute', detail=?,flight_number='PAC5885',dep='KCVG',
                    arr='RJAA',out_at=?,departed_at=?,in_at=?,next_at=NULL WHERE id=?""",
                    (json.dumps(release), dep, dep, arr, flight_id))
        con.execute("UPDATE cargo_shipments SET commodity='Ordinary freight fixture' WHERE id IN (%s)" %
                    ",".join("?" for _ in cargo), [item[1] for item in cargo])
        data = json.loads(con.execute("SELECT data FROM cargo_shipments WHERE id=?", (eggs[1],)).fetchone()[0])
        data.update(contents="Hatching eggs in ventilated trays", shc=["HEG", "PER"], handling=[INSTRUCTIONS])
        data["awb_doc"].update(temp=AWB_TEMP, handling_info=INSTRUCTIONS)
        con.execute("UPDATE cargo_shipments SET commodity=?,handling=?,data=? WHERE id=?",
                    (data["contents"], json.dumps(["HEG", "PER"]), json.dumps(data), eggs[1]))
    return accounts, flight_id, eggs, cargo[1]


def capture(page, name, locator=None):
    if not EVIDENCE:
        return
    folder = Path(EVIDENCE)
    folder.mkdir(parents=True, exist_ok=True)
    page.evaluate("document.fonts.ready")
    (locator or page).screenshot(path=folder / (name + ".jpg"), type="jpeg", quality=86, animations="disabled")


def assert_width(page):
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")


def inspect_modal(page, flight_id):
    traffic = []
    page.on("request", lambda request: traffic.append(request.url) if OTTO in request.url else None)
    page.goto("/#staff/otto")
    trigger = page.locator(f'[data-flight-id="{flight_id}"]').get_by_role("button", name="Details")
    with page.expect_response(lambda response: response.url.endswith("/" + flight_id)) as opened:
        trigger.click()
    record = opened.value.json()
    modal = page.locator("[data-details-dialog]")
    expect(modal).to_be_visible()
    progress = modal.get_by_role("progressbar", name="Modeled flight progress")
    initial = modal.bounding_box()
    for tab in ("Overview", "Load & Fuel", "Routing", "Finance", "History"):
        modal.get_by_role("tab", name=tab, exact=True).click()
        panel = modal.get_by_role("tabpanel", name=tab, exact=True)
        expect(panel).to_be_visible()
        capture(page, "modal-" + tab.lower().replace(" & ", "-and-"), modal)
        if BASELINE:
            continue
        current = modal.bounding_box()
        assert all(abs(current[key] - initial[key]) <= 1 for key in ("width", "height", "y"))
        expect(progress).to_be_in_viewport()
        expect(modal.get_by_role("button", name="Close", exact=True)).to_be_in_viewport()
        if tab == "Routing":
            assert panel.locator("[data-filed-route]").text_content() == ROUTE
        if tab == "History":
            expect(panel.get_by_role("heading", name="Flight lifecycle")).to_be_visible()
            expect(panel.get_by_text("Committed", exact=True).first).to_be_visible()
        if tab == "Finance":
            value = record["release"]["finance"]["direct_expenses"]
            expect(panel.locator(".otto-finance-primary").get_by_text(f"${value:,.0f}", exact=True)).to_be_visible()
    if not BASELINE:
        assert sum(url.endswith("/" + flight_id) for url in traffic) == 1
        times = modal.locator(".otto-flight-heading .otto-time-facts dd")
        expect(times.nth(0)).to_have_text("30 Dec 2026 0315Z")
        expect(times.nth(1)).to_have_text("22:15 EST (−1)")
        expect(times.nth(2)).to_have_text("30 Dec 2026 1630Z")
        expect(times.nth(3)).to_have_text(re.compile(r"^01:30 (?:JST|UTC\+09:00) \(\+1\)$"))
        for width, height in ((1280, 720), (768, 1024), (390, 844), (2560, 1080)):
            page.set_viewport_size({"width":width, "height":height})
            page.evaluate("(dark) => document.documentElement.dataset.theme = dark ? 'dark' : 'light'", width in (390, 1280))
            modal.get_by_role("tab", name="Routing", exact=True).click()
            expect(progress).to_be_in_viewport()
            expect(modal.get_by_role("button", name="Close", exact=True)).to_be_in_viewport()
            assert modal.evaluate("el => el.scrollWidth <= el.clientWidth + 1")
        page.set_viewport_size({"width":1440, "height":1000})
        page.evaluate("document.documentElement.dataset.theme = 'light'")
    page.keyboard.press("Escape")
    expect(modal).to_be_hidden()
    expect(trigger).to_be_focused()


def inspect_dispatch(page, eggs, ordinary):
    page.get_by_role("button", name="Dispatch Flight").click()
    origin = page.get_by_role("combobox", name="Origin airport")
    origin.fill("KCVG")
    origin.press("ArrowDown")
    origin.press("Enter")
    page.get_by_role("row").filter(has_text="PAC1001").get_by_role("button", name="Plan Flight").click()
    form = page.locator(".otto-release")
    aircraft = form.get_by_label("Aircraft", exact=True)
    expect(aircraft).to_have_value("")
    form.locator(".staff-page-bar").first.scroll_into_view_if_needed()
    capture(page, "dispatch-configuration")
    if not BASELINE:
        expect(form.get_by_role("region", name="Load summary")).to_have_attribute("data-load-state", "awaiting")
        expect(form.get_by_role("button", name="Review release")).to_be_disabled()
    aircraft.select_option(ordinary[0])
    expect(form.get_by_text("Maximum allowable payload", exact=True).last).to_be_visible()
    filter_cargo = form.get_by_label("Filter cargo")
    filter_cargo.fill("ordinary freight")
    table = form.locator(".otto-cargo-table")
    expect(table.get_by_role("row")).to_have_count(41)
    page.evaluate("(element) => element.scrollIntoView({block:'start'})", form.locator(".otto-loading").element_handle())
    capture(page, "dispatch-cargo")
    first_five = table.locator("tbody tr").evaluate_all(
        "rows => rows[4].getBoundingClientRect().bottom - rows[0].getBoundingClientRect().top")
    if EVIDENCE:
        (Path(EVIDENCE) / "measurements.json").write_text(json.dumps({"firstFiveOrdinaryRowsPx": round(first_five, 1)}) + "\n")
    if not BASELINE:
        assert first_five <= 380, first_five
        form.get_by_role("button", name="Next cargo page").click()
        expect(form.locator("[data-cargo-pages]")).to_contain_text("Cargo page 2 of 2 · 47 shipments")
    filter_cargo.fill("hatching eggs")
    row = table.get_by_role("row").filter(has_text=eggs[2])
    expect(row).to_be_visible()
    if not BASELINE:
        instructions = row.locator("details.cargo-handling-details")
        expect(row.get_by_text(INSTRUCTIONS, exact=True)).to_be_hidden()
        instructions.locator("summary").click()
        expect(row.get_by_text(INSTRUCTIONS, exact=True)).to_be_visible()
        expect(row.get_by_text(AWB_TEMP, exact=True)).to_be_visible()
        for code in ("HEG", "PER"):
            expect(row.locator(".otto-handling-codes").get_by_text(code, exact=True)).to_be_visible()
    capture(page, "dispatch-handling")
    form.get_by_role("checkbox", name=eggs[2], exact=False).check()
    filter_cargo.fill(ordinary[2])
    form.get_by_role("checkbox", name=ordinary[2], exact=False).check()
    form.get_by_role("tab", name="Load & Limits").click()
    expect(form.get_by_text("Maximum allowable payload", exact=True).last).to_be_visible()
    page.evaluate("(element) => element.scrollIntoView({block:'start'})", form.locator(".otto-loading").element_handle())
    capture(page, "dispatch-load-and-limits")
    form.get_by_role("tab", name="Cargo Manifest").click()
    manifest = form.get_by_role("tabpanel", name="Cargo Manifest")
    expect(manifest.get_by_text(eggs[2], exact=True)).to_be_visible()
    if not BASELINE:
        expect(manifest.get_by_text(INSTRUCTIONS, exact=True)).to_be_visible()
    capture(page, "dispatch-manifest")
    form.get_by_role("tab", name="Cargo Selection").click()
    filter_cargo.fill("hatching eggs")
    expect(form.get_by_role("checkbox", name=eggs[2], exact=False)).to_be_checked()
    form.get_by_role("button", name="Review release").click()
    review = form.locator("[data-review]")
    expect(review.get_by_role("heading", name="Review release")).to_be_visible()
    page.evaluate("(element) => element.scrollIntoView({block:'start'})", review.element_handle())
    capture(page, "dispatch-review")
    if BASELINE:
        return
    form.get_by_role("tab", name="Cargo Selection").click()
    for width, height in ((1280, 720), (768, 1024), (390, 844), (3440, 1080)):
        page.set_viewport_size({"width":width, "height":height})
        page.evaluate("(dark) => document.documentElement.dataset.theme = dark ? 'dark' : 'light'", width in (390,1280))
        assert_width(page)
        cargo_region = form.get_by_role("region", name="Cargo Transfer inventory")
        assert cargo_region.evaluate("el => el.scrollHeight <= el.clientHeight + 1")
    toggle = page.get_by_role("button", name="Staff navigation")
    if toggle.is_visible():
        toggle.click()
        assert_width(page)
        toggle.click()
        assert_width(page)


def test_otto_presentation():
    if BASELINE:
        sys.path.insert(0, BASELINE)
    import app as A

    accounts, flight_id, eggs, ordinary = seed(A)
    server = make_server("127.0.0.1", 0, A.app, threaded=True)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        with sync_playwright() as playwright, playwright.chromium.launch() as browser, browser.new_context(
            base_url=base, viewport={"width":1440,"height":1000}, reduced_motion="reduce"
        ) as context:
            context.add_init_script("localStorage.setItem('pac-consent','1');localStorage.setItem('pac-theme','light')")
            context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(base) else route.abort())
            assert context.request.post("/api/auth/login", data={"pilot_id":accounts["site"],"password":PASSWORD}).ok
            page = context.new_page()
            inspect_modal(page, flight_id)
            inspect_dispatch(page, eggs, ordinary)
    finally:
        server.shutdown()
        thread.join()
