"""Exercise navigation and map teardown with Chromium and deliberately late responses."""
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
from threading import Thread
import time

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from test_automated_operations_browser import QuietRequests

ROOT = Path(__file__).resolve().parents[1]
expect.set_options(timeout=15_000)


def seed(app):
    # Keep the real map and endpoint code, with only enough routes to exercise it.
    routes = list(app.ROUTES.items())
    app.ROUTES.clear()
    app.ROUTES.update([(key, route) for key, route in routes if route["origin"]["icao"] == "KCVG"][:32])
    now = time.time()
    mission = next(m for m in app.MISSIONS.values() if m["origin"]["icao"] == "KCVG" and m["category"] != "Checkride")
    app.save_booking({"mission": mission, "aircraft": mission["aircraft"][0], "ofp": None,
                      "flight_number": "PAC4321", "requested_at": now}, "PAC0001")
    detail = {"oooi": {}, "timeline": [], "messages": [], "track": [[39.05, -84.66, 0], [38.75, -84.9, 3000],
                                                                       [38.30, -85.72, 2000], [38.17, -85.74, 0]]}
    with app.db() as con:
        return con.execute("""INSERT INTO pireps (filed_at, demo, review_status, status, pilot_id,
            dep, arr, flight_number, aircraft, airframe, source, block_min, score, grade, detail)
            VALUES (?, 0, 'Accepted', 'Delivered', 'PAC0001', 'KCVG', 'KSDF', 'PAC8765',
            'B738F', 'N738PC', 'MSFS', 50, 90, 'A', ?)""", (now, json.dumps(detail))).lastrowid


def go(page, view):
    page.evaluate("(view) => show(view)", view)
    expect(page.locator("#view-" + view)).to_be_visible()


def settle(page):
    page.evaluate("new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")


def wait_for_held(page, held, count):
    deadline = time.monotonic() + 5
    while len(held) < count and time.monotonic() < deadline:
        settle(page)
    assert len(held) == count, f"Expected {count} intercepted requests, got {len(held)}"


def open_preview(page):
    page.evaluate("selectMission(S.booking.mission.id)")
    expect(page.locator("#bkMap")).to_be_visible()


def booking_maps(page):
    go(page, "missions")
    page.locator('[data-board="network"]').click()
    expect(page.locator("#netMap .leaflet-control-zoom")).to_be_visible()
    # Replace and close a preview in the same task, before its initial fit runs.
    page.evaluate("() => { selectMission(S.booking.mission.id); renderDossier(); backToFlights(); }")
    expect(page.locator("#bkMap")).to_have_count(0)
    for _ in range(3):
        open_preview(page)
        page.evaluate("backToFlights()")
        expect(page.locator("#bkMap")).to_have_count(0)
    open_preview(page)
    expect(page.locator("#bkMap .bk-lbl").first).to_be_visible()
    go(page, "acars")
    expect(page.locator("#map .leaflet-control-zoom")).to_be_visible()
    expect(page.locator("#fitRoute")).to_be_visible()
    go(page, "live")
    expect(page.locator("#liveMap .leaflet-control-zoom")).to_be_visible()
    expect(page.locator("#pmFit")).to_be_visible()
    go(page, "missions")
    expect(page.locator("#bkMap .bk-lbl").first).to_be_visible()
    page.evaluate("backToFlights()")
    expect(page.locator("#netMap .leaflet-control-zoom")).to_be_visible()


def close_map_with_pending_canvas_redraw(page):
    page.evaluate("""async () => {
        const host = document.body.appendChild(document.createElement("div"));
        host.style.cssText = "position: fixed; width: 320px; height: 240px";
        const {map} = makeBaseMap(host, {style: "offline"});
        map.setView([39, -84], 4);
        await loadWorld();
        const renderer = Object.values(map._layers).find(layer => layer instanceof L.Canvas);
        const line = L.polyline([[39, -84], [39.5, -84.5]], {renderer}).addTo(map);
        renderer._requestRedraw(line);
        renderer._updatePaths();
        removeMap(map);
        host.remove();
        await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
    }""")


def live_map_parked_render(page):
    go(page, "live")
    page.wait_for_function("S.live?.parkedAt && !S.live.parkedBusy")
    renders = page.evaluate("""async () => {
        const render = pacParkedRender;
        let count = 0;
        pacParkedRender = () => { count++; render(); };
        try {
            await pollLive();
            return count;
        } finally {
            pacParkedRender = render;
        }
    }""")
    assert renders == 1, f"Fresh parked fleet rendered {renders} times per live poll"


def replay_and_history(page, pirep):
    page.evaluate("window.previousFleet = document.querySelector('#fleetRoot h1')")
    go(page, "fleet")
    page.wait_for_function("document.querySelector('#fleetRoot h1') !== previousFleet", timeout=15_000)
    aircraft = page.locator('#fleetRoot [data-af="N738PC"]')
    aircraft.evaluate("el => el.click()")
    dialog = page.locator("#detailDlg")
    expect(dialog.locator("#detailTitle")).to_contain_text("N738PC")
    expect(dialog.locator(".leaflet-control-zoom")).to_be_visible()
    dialog.locator(f'[data-open="{pirep}"]').evaluate("el => el.click()")
    expect(dialog.locator("#detailTitle")).to_contain_text("PAC8765")
    dialog.locator("#replayPlay").evaluate("el => el.click()")
    expect(dialog.locator("#replayPlay")).to_have_text("Pause")
    page.wait_for_function("Number(document.querySelector('#replayRange').value) < 1000")
    # Force the timing window between Leaflet starting and completing a real animated zoom.
    page.evaluate("""() => {
        detailMap.setZoom(detailMap.getZoom() + 1, {animate:true});
        detailMap.once('zoomanim', () => requestAnimationFrame(() => document.querySelector('#detailDlg').close()));
    }""")
    expect(dialog).to_be_hidden()
    page.wait_for_timeout(325)
    aircraft.evaluate("el => el.click()")
    expect(dialog).to_be_visible()
    dialog.locator(f'[data-open="{pirep}"]').evaluate("el => el.click()")
    expect(dialog.locator("#detailTitle")).to_contain_text("PAC8765")
    expect(dialog.locator("#replayPlay")).to_have_text("Play replay")
    dialog.locator("#replayPlay").evaluate("el => el.click()")
    expect(dialog.locator("#replayPlay")).to_have_text("Pause")
    page.evaluate("openAirframe('N738PC')")
    expect(dialog.locator("#detailTitle")).to_contain_text("N738PC")
    expect(dialog.locator("#replayPlay")).to_have_count(0)
    dialog.get_by_role("button", name="Close", exact=True).press("Enter")
    expect(dialog).to_be_hidden()

    path = f"**/api/logbook/{pirep}"
    held = []
    page.route(path, lambda route: held.append(route))
    aircraft.evaluate("el => el.click()")
    expect(dialog).to_be_visible()
    dialog.locator(f'[data-open="{pirep}"]').evaluate("el => el.click()")
    wait_for_held(page, held, 1)
    dialog.get_by_role("button", name="Close", exact=True).press("Enter")
    with page.expect_response(path):
        held.pop().fulfill(response=page.request.get(f"/api/logbook/{pirep}"))
    settle(page)
    expect(dialog).to_be_hidden()
    page.unroute(path)


def station_weather(page):
    path = "**/api/weather?taf=1&ids=KCVG"
    held = []
    page.route(path, lambda route: held.append(route))
    go(page, "stations")
    station = page.locator('[data-st="KCVG"]')
    for result in ({"status": 503, "json": {"error": "Weather offline"}},
                   {"json": {"KCVG": {"metar": {"raw": "STALE"}}}}):
        with page.expect_request(path):
            station.press("Enter")
        wait_for_held(page, held, 1)
        expect(page.locator("#stMap .leaflet-control-zoom")).to_be_visible()
        page.locator("#stBack").press("Enter")
        expect(station).to_be_visible()
        with page.expect_response(path):
            held.pop(0).fulfill(**result)
        settle(page)
    with page.expect_request(path):
        station.press("Enter")
    wait_for_held(page, held, 1)
    held.pop(0).fulfill(json={"KCVG": {"metar": {"raw": "KCVG CURRENT METAR"}}})
    expect(page.locator("#stWx")).to_contain_text("KCVG CURRENT METAR")
    page.unroute(path)


def delayed_revisits(page, context):
    path = "**/api/pilots/PAC0001"
    response = context.request.get("/api/pilots/PAC0001")
    assert response.ok
    profile = response.json()
    held = []
    page.route(path, lambda route: held.append(route))
    with page.expect_request(path):
        page.evaluate("openPilot('PAC0001')")
    wait_for_held(page, held, 1)
    go(page, "fleet")
    with page.expect_request(path):
        page.evaluate("openPilot('PAC0001')")
    wait_for_held(page, held, 2)
    held.pop().fulfill(json=profile)
    expect(page.locator("#pilotMap .leaflet-control-zoom")).to_be_visible()
    with page.expect_response(path):
        held.pop().fulfill(status=503, json={"error": "STALE PILOT"})
    settle(page)
    expect(page.locator("#pilotMap .leaflet-control-zoom")).to_be_visible()
    page.locator("#backRoster").press("Enter")
    expect(page.locator('[data-pilot-open="PAC0001"]')).to_be_visible()
    page.unroute(path)

    path = "**/api/my/simbrief-setup"
    response = context.request.get("/api/my/simbrief-setup")
    assert response.ok
    setup = response.json()
    page.route(path, lambda route: held.append(route))
    tablet = "**/api/profile/tablet-key"
    held_tablet = []
    page.route(tablet, lambda route: held_tablet.append(route))
    with page.expect_request(path):
        go(page, "profile")
    wait_for_held(page, held, 1)
    wait_for_held(page, held_tablet, 1)
    page.locator("#editProfile").press("Enter")
    expect(page.locator("#sbSetup")).to_have_count(0)
    expect(page.locator("#tabletKey")).to_have_count(0)
    with page.expect_response(tablet):
        held_tablet.pop().fulfill(json={"key": None})
    settle(page)
    page.unroute(tablet)
    with page.expect_request(path):
        page.locator("#cancelProfile").press("Enter")
    expect(page.locator("#sbSetup")).to_be_visible()
    wait_for_held(page, held, 2)
    held.pop().fulfill(json=setup | {"simbrief": {"username": "current-user"}})
    expect(page.locator("#sbSetup")).to_contain_text("current-user")
    with page.expect_response(path):
        held.pop().fulfill(json=setup | {"simbrief": {"username": "stale-user"}})
    settle(page)
    expect(page.locator("#sbSetup")).to_contain_text("current-user")
    expect(page.locator("#tkMake")).to_be_visible()
    page.locator("#sbsSettings").press("Enter")
    expect(page.locator("#settingsDlg")).to_be_visible()
    page.locator("#settingsDlg [data-close]").press("Enter")
    page.unroute(path)

    path = re.compile(r"/api/live(?:\?dispatch=1)?$")
    page.route(path, lambda route: held.append(route))
    with page.expect_request(path):
        go(page, "live")
    wait_for_held(page, held, 1)
    go(page, "fleet")
    with page.expect_request(path):
        go(page, "live")
    wait_for_held(page, held, 2)
    held.pop().fulfill(json={"flights": []})
    expect(page.locator("#liveCount")).to_contain_text("Nobody's flying")
    with page.expect_response(path):
        held.pop().fulfill(status=503, json={"error": "STALE LIVE"})
    settle(page)
    expect(page.locator("#liveCount")).to_contain_text("Nobody's flying")
    page.unroute(path)


def delayed_acars_poll(page, context):
    path = "**/api/acars/status"
    response = context.request.get("/api/acars/status")
    assert response.ok
    status = response.json()
    held = []
    page.route(path, lambda route: held.append(route))
    go(page, "acars")
    wait_for_held(page, held, 1)
    go(page, "fleet")
    go(page, "acars")
    wait_for_held(page, held, 2)
    held.pop().fulfill(json=status | {"fixture": "current"})
    page.wait_for_function("S.status?.fixture === 'current'")
    with page.expect_response(path):
        held.pop().fulfill(json=status | {"fixture": "stale"})
    settle(page)
    assert page.evaluate("S.status.fixture") == "current"
    go(page, "fleet")
    page.unroute(path)


def fleet_empty_filters(page, context):
    response = context.request.get("/api/fleet")
    assert response.ok
    data = response.json()
    feeder = data["fleet"]["B738F"] | {"sim": "MSFS", "division": "PAC Feeder"}
    mainline = data["fleet"]["B752F"] | {"sim": "X-Plane", "division": "PAC Mainline"}
    data["fleet"] = {"B738F": feeder, "B752F": mainline}
    page.route("**/api/fleet", lambda route: route.fulfill(json=data))

    root = page.locator("#fleetRoot")
    summary = root.locator(".fleet-sum")
    aircraft_types = summary.locator("div").filter(has_text="Aircraft types").locator("b")
    payload = summary.locator("div").filter(has_text="Heaviest payload").locator("b")
    flight_range = summary.locator("div").filter(has_text="Longest nominal range").locator("b")
    empty = root.get_by_text("No aircraft in that division for this simulator.", exact=True)

    def expect_empty():
        expect(empty).to_be_visible()
        expect(payload).to_have_text("–")
        expect(flight_range).to_have_text("–")
        expect(root.locator(".ac-sheet")).to_have_count(0)

    def expect_aircraft(code, aircraft):
        expect(empty).to_have_count(0)
        expect(root.locator(".ac-sheet")).to_have_count(1)
        expect(root.locator("#ac-" + code)).to_be_visible()
        expect(payload).to_have_text(f"{aircraft['max_payload_lbs'] / 2204.62:.1f} t")
        expect(flight_range).to_have_text(f"{aircraft['range_nm']:,} nm")

    go(page, "fleet")
    expect(aircraft_types).to_have_text("2")
    root.locator('[data-fsim="MSFS"]').click()
    root.locator('[data-fdiv="PAC Mainline"]').click()
    expect_empty()
    root.locator('[data-fsim="X-Plane"]').click()
    expect_aircraft("B752F", mainline)

    root.locator('[data-fdiv="PAC Feeder"]').click()
    expect_empty()
    root.locator('[data-fsim="All"]').click()
    expect_aircraft("B738F", feeder)
    root.locator('[data-fdiv=""]').click()
    expect(root.locator(".ac-sheet")).to_have_count(2)

    go(page, "logbook")
    data["fleet"] = {}
    go(page, "fleet")
    expect(aircraft_types).to_have_text("0")
    expect_empty()
    xp = root.locator('[data-fsim="X-Plane"]')
    division = root.locator('[data-fdiv="PAC Mainline"]')
    xp.click()
    division.click()
    expect(xp).to_have_attribute("aria-pressed", "true")
    expect(division).to_have_attribute("aria-pressed", "true")
    expect_empty()


def exercise(app, url):
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context(base_url=url, viewport={"width": 1366, "height": 1000})
        context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url) else route.abort())
        context.route("**/api/weather?*", lambda route: route.fulfill(json={}))
        context.route("**/api/weather/network", lambda route: route.fulfill(json={"KCVG": "VFR"}))
        context.route("**/api/jobs", lambda route: route.fulfill(json=[]))
        context.route("**/api/urgent", lambda route: route.fulfill(json=[]))
        context.route("**/api/public/group-flight", lambda route: route.fulfill(json={"enabled": False}))
        assert context.request.post("/api/auth/setup", data={"password": "Lifecycle-Browser-Staff-123"}).ok
        pirep = seed(app)
        page = context.new_page()
        page.set_default_timeout(8000)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto("/#fleet")
        page.locator("#consentOk").click()
        expect(page.locator("#fleetRoot h1")).to_have_text("The fleet")
        page.evaluate("""() => {
            window.detachedMapRemovals = [];
            const remove = L.Map.prototype.remove;
            L.Map.prototype.remove = function () {
                if (!this.getContainer().isConnected) detachedMapRemovals.push(this.getContainer().id);
                return remove.call(this);
            };
        }""")
        try:
            close_map_with_pending_canvas_redraw(page)
            booking_maps(page)
            live_map_parked_render(page)
            replay_and_history(page, pirep)
            station_weather(page)
            delayed_revisits(page, context)
            delayed_acars_poll(page, context)
            go(page, "home")
            expect(page.locator("#homeMap .leaflet-control-zoom")).to_be_attached()
            fleet_empty_filters(page, context)
            assert not page.evaluate("detachedMapRemovals")
        finally:
            assert not errors, f"Browser exceptions: {errors}"
        browser.close()


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
    with tempfile.TemporaryDirectory(prefix="pac-lifecycle-browser-") as data:
        os.environ.update(PAC_DATA_DIR=data, PAC_STAGING="1")
        os.environ.pop("PAC_HOPPIE_LOGON", None)
        shutil.copy2(ROOT / "data/runways.json", data)
        import app

        server = make_server("127.0.0.1", 0, app.app, threaded=True, request_handler=QuietRequests)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            exercise(app, f"http://127.0.0.1:{server.server_port}")
            print("Passed map teardown, replay, weather, delayed view revisits, and empty fleet filters with zero browser exceptions.")
        finally:
            server.shutdown()
            thread.join()
