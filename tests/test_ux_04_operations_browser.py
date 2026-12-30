"""Verify Otto's bounded operations table and shared local progress in Chromium."""
import json
import os
from pathlib import Path
import re
import sys
from threading import Thread
import time

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from otto_fixtures import stock
from ux_04_fixtures import OTTO, PASSWORD, client_for, fixtures, nonce, plan

BASELINE = os.environ.get("PAC_UX04_BASELINE")
EVIDENCE = os.environ.get("PAC_UX04_OPERATIONS_EVIDENCE")


def seed_operations(app):
    accounts = fixtures(app)
    dispatcher = client_for(app, accounts["dispatcher"])
    owner = client_for(app, "PAC0001")
    assert owner.post("/api/settings", json={"cargo_orders_enabled": False}).status_code == 200
    stock(app, 1, now=time.time(), origin="KCVG", destination="KLAX", aircraft="B763F")
    body = plan(dispatcher, "UX-RACE")
    assert dispatcher.post(OTTO + "/dispatch", headers=nonce(dispatcher), json=body).status_code == 200
    now = time.time()
    with app.db() as con:
        source = dict(con.execute("SELECT * FROM otto_flights").fetchone())
        con.execute("""UPDATE otto_flights SET status='Enroute',out_at=?,departed_at=?,in_at=? WHERE id=?""",
                    (now - 900, now - 900, now + 1800, source["id"]))
        for number in range(1, 18):
            early = now + 1200 + number * 60
            status = {15:"Settling", 16:"Completed", 17:"Cancelled"}.get(number, "Committed")
            flight = dict(source, id=f"ux04-fixture-{number}", request_key=f"ux04-flight-{number}",
                          flight_number=f"PAC{8230 + number}", registration=f"UX-OPS-{number:02}",
                          asset_id=f"ux04-asset-{number}", status=status, out_at=now + 60,
                          in_at=early if number < 15 else now - 200,
                          issue="Synthetic delayed position update" if number == 14 else None,
                          arrived_at=now - 200 if 15 <= number <= 16 else None,
                          departed_at=now - 3600 if 15 <= number <= 16 else None,
                          completed_at=now - 100 if number >= 16 else None, next_at=None)
            release = json.loads(source["detail"])
            release["booking"]["flight_number"] = flight["flight_number"]
            release["booking"]["airframe"] = flight["registration"]
            flight["detail"] = json.dumps(release)
            con.execute(f"INSERT INTO otto_flights ({','.join(flight)}) VALUES ({','.join('?' for _ in flight)})",
                        tuple(flight.values()))
    return accounts, source["id"]


def inspect_operations(page, flight_id, base):
    folder = Path(EVIDENCE) if EVIDENCE else None
    if folder:
        folder.mkdir(parents=True, exist_ok=True)
    samples = {}
    traffic = []
    page.on("request", lambda request: traffic.append(request.url.removeprefix(base)) if request.url.startswith(base + OTTO) else None)
    if not BASELINE:
        page.clock.install()

    def capture(name):
        if folder:
            page.evaluate("document.fonts.ready")
            page.screenshot(path=folder / (name + ".jpg"), type="jpeg", quality=82, animations="disabled")

    def measured(name, operation):
        request_count = len(traffic)
        started = time.perf_counter()
        operation()
        samples[name] = [round((time.perf_counter() - started) * 1000, 1), len(traffic) - request_count]

    rows = page.locator(".otto-operation-table tbody tr[data-flight-id]")

    def active():
        page.goto("/#staff/otto")
        expect(rows).to_have_count(16)

    measured("active_navigation", active)
    capture("active")
    if not BASELINE:
        expect(page.locator("[data-filters]")).to_have_count(0)
        expect(page.get_by_role("columnheader", name="Arrival UTC")).to_have_attribute("aria-sort", "ascending")
        expect(rows.first).to_contain_text("Recovery required")
        expect(page.get_by_text("Page 1 of 1 · 16 results")).to_be_visible()
        assert page.locator(".otto-operation-scroll").evaluate("(el) => el.scrollHeight <= el.clientHeight + 1")
        page.evaluate("scrollTo(0, 560)")
        toggle = page.get_by_role("button", name="Staff navigation")
        navigation = page.locator("#staffNav")
        assert toggle.bounding_box()["y"] + toggle.bounding_box()["height"] <= navigation.bounding_box()["y"] + 1
        size = page.get_by_label("Results per page")
        size.select_option("10")
        expect(rows).to_have_count(10)
        page.get_by_role("button", name="Next", exact=True).click()
        expect(rows).to_have_count(6)
        size.select_option("25")
        expect(rows).to_have_count(16)
        page.get_by_role("button", name="Board view").click()
        expect(page.locator(".otto-operation-table")).to_have_class(re.compile(r"\botto-board\b"))
        page.get_by_role("button", name="List view").click()
    trigger = page.locator(f'[data-flight-id="{flight_id}"]').get_by_role("button", name="Details", exact=False)
    dialog = page.locator("[data-details-dialog]")

    def open_active():
        trigger.click()
        expect(dialog).to_be_visible()

    measured("open_active_detail", open_active)
    capture("active-detail")
    if not BASELINE:
        progress = dialog.get_by_role("progressbar", name="Modeled flight progress")
        expect(progress).to_be_visible()
        initial = progress.evaluate("(el) => el.value")

        def tabs():
            for tab in ("Load & Fuel", "Routing", "Finance", "History", "Overview"):
                dialog.get_by_role("tab", name=tab, exact=True).click()
                expect(progress).to_be_visible()
                if tab == "Load & Fuel":
                    capture("load-and-fuel")
        measured("switch_five_detail_tabs", tabs)

        def watch_progress():
            page.clock.run_for(6000)
            assert progress.evaluate("(el) => el.value") > initial
        measured("progress_six_seconds", watch_progress)
        assert samples["switch_five_detail_tabs"][1] == samples["progress_six_seconds"][1] == 0
        for width, height in ((1280,720), (1440,900), (1920,1080), (2560,1440), (3840,1080), (768,1024), (390,844)):
            page.set_viewport_size({"width":width, "height":height})
            page.evaluate("(dark) => document.documentElement.dataset.theme = dark ? 'dark' : 'light'", width in (1280,3840,390))
            expect(progress).to_be_in_viewport()
            expect(dialog.get_by_role("button", name="Close", exact=True)).to_be_in_viewport()
            assert dialog.evaluate("(el) => el.scrollWidth <= el.clientWidth + 1")
            if folder:
                capture(f"modal-{width}x{height}")
        page.set_viewport_size({"width":1440, "height":900})
        page.evaluate("document.documentElement.dataset.theme = 'light'")
    page.keyboard.press("Escape")
    expect(dialog).not_to_be_visible()
    if not BASELINE:
        expect(trigger).to_be_focused()
        for callsign, stage in (("PAC8244", "Recovery required"), ("PAC8245", "Settlement pending")):
            rows.filter(has_text=callsign).get_by_role("button", name="Details", exact=False).click()
            dialog.get_by_role("tab", name="History", exact=True).click()
            expect(dialog.get_by_role("tabpanel", name="History").get_by_text(stage, exact=True)).to_be_visible()
            page.keyboard.press("Escape")
    page.get_by_role("button", name="Flight History").click()
    expect(rows).to_have_count(2)

    def open_history():
        rows.filter(has_text="PAC8246").get_by_role("button", name="Details", exact=False).click()
        expect(dialog).to_be_visible()

    measured("open_completed_detail", open_history)
    if not BASELINE:
        expect(dialog.get_by_role("progressbar", name="Modeled flight progress")).to_have_attribute("value", "100")
        dialog.get_by_role("tab", name="Finance").click()
        expect(dialog.get_by_role("heading", name="Settlement")).to_be_visible()
    capture("completed-detail")
    page.keyboard.press("Escape")
    if not BASELINE:
        rows.filter(has_text="PAC8247").get_by_role("button", name="Details", exact=False).click()
        expect(dialog.get_by_text("Cancelled", exact=True).first).to_be_visible()
        expect(dialog.get_by_role("progressbar", name="Modeled flight progress")).to_have_count(0)
        page.keyboard.press("Escape")
    page.get_by_role("button", name="Dispatch Flight").click()
    origin = page.get_by_role("combobox", name="Origin airport", exact=True)
    expect(origin).to_be_visible()
    capture("dispatch")
    origin.fill("KCVG")
    option = page.get_by_role("option", name=re.compile(r"^KCVG —"))
    expect(option).to_be_visible()
    capture("origins")

    def fetch_schedules():
        option.click()
        if BASELINE:
            page.get_by_role("button", name="Find scheduled flights").click()
        expect(page.get_by_role("row").filter(has_text="PAC1001")).to_be_visible()

    measured("selected_origin", fetch_schedules)
    capture("scheduled-results")
    page.get_by_role("button", name="Settings", exact=True).click()
    if not BASELINE:
        expect(page.get_by_role("heading", name="Otto configuration")).to_be_visible()
        expect(page.locator("[data-navigation-settings]")).not_to_be_empty()
    capture("settings")
    toggle = page.get_by_role("button", name="Staff navigation")
    navigation = page.locator("#staffNav")

    def collapse_expand():
        for expanded in ("false", "true"):
            toggle.click()
            expect(toggle).to_have_attribute("aria-expanded", expanded)
            if expanded == "true":
                assert toggle.bounding_box()["y"] + toggle.bounding_box()["height"] <= navigation.bounding_box()["y"] + 1
    measured("staff_navigation_collapse_expand", collapse_expand)
    capture("staff-navigation")
    for route, landmark, name in (("programmes", "Tours & Rotations", "programmes"),
                                  ("airspace", "Airspace Management", "airspace"),
                                  ("features", "Feature Management", "administration")):
        page.goto("/#staff/" + route)
        expect(page.get_by_role("heading", name=landmark, exact=True).first).to_be_visible()
        capture(name)
    if folder:
        (folder / "browser-metrics.json").write_text(json.dumps(samples, indent=2) + "\n")


def test_otto_operations_and_modal():
    if BASELINE:
        sys.path.insert(0, BASELINE)
    import app as A

    accounts, flight_id = seed_operations(A)
    server = make_server("127.0.0.1", 0, A.app, threaded=True)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        with sync_playwright() as playwright, playwright.chromium.launch() as browser:
            with browser.new_context(base_url=base, viewport={"width":1440,"height":900}) as context:
                context.add_init_script("localStorage.setItem('pac-consent','1');localStorage.setItem('pac-theme','light')")
                context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(base) else route.abort())
                assert context.request.post("/api/auth/login", data={"pilot_id":accounts["site"],"password":PASSWORD}).ok
                inspect_operations(context.new_page(), flight_id, base)
                if not BASELINE:
                    expeditor = client_for(A, accounts["expeditor"])
                    restricted = expeditor.get(OTTO + "/" + flight_id)
                    assert restricted.status_code == 200
                    assert not restricted.json["can_view_finance"]
                    assert {"costs", "finance", "break_even", "cargo_revenue"}.isdisjoint(restricted.json["release"])
                    assert expeditor.get(OTTO + "?tab=history&format=csv").status_code == 403
                    observer = client_for(A, accounts["observer"])
                    assert observer.get(OTTO + "/" + flight_id).json["can_view_finance"]
    finally:
        server.shutdown()
        thread.join()
