"""Verify Staff dashboard navigation and rendered states in Chromium."""
from staff_navigation import open_staff_group, open_staff_page, staff_page_link

from datetime import datetime, timezone
import os
from pathlib import Path
import shutil
import sys
import tempfile
from threading import Thread
import time

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from test_automated_operations_browser import QuietRequests

ROOT = Path(__file__).resolve().parents[1]
API = "/api/staff/network-dashboard"


def seed(app):
    now = time.time()
    lanes = [("KCVG", "KMIA"), ("KMIA", "KJFK"), ("KLAX", "KSEA"),
             ("PANC", "RJAA"), ("KJFK", "EGLL"), ("EDDF", "OMDB")]
    with app.db() as con:
        con.executemany("""INSERT INTO pireps (filed_at,demo,review_status,status,pilot_id,dep,arr,
            block_min,payload_lbs,detail) VALUES (?,0,'Accepted','Delivered','PAC0001',?,?,?,?, '{}')""", [
            (now - (i % 29) * 80000 - 600, *lanes[i % len(lanes)], 65 + i % 130, 15800 + (i % 33) * 2310)
            for i in range(76)
        ])
        con.execute("UPDATE airframes SET location='KCVG', status='Maintenance' WHERE reg='N738PC'")
        con.executemany("""INSERT INTO cargo_shipments (id,awb,booking_key,source_awb,origin,destination,
            current_station,status,shipper,consignee,commodity,pieces,gross_weight_lbs,handling,data,created_at,updated_at)
            VALUES (?,?,?,?,'KCVG','KMIA',?,?, 'Shipper','Consignee','Palletized freight',4,?,'[]','{}',?,?)""", [
            (f"sample-{i}", f"901-{10000000 + i}", "booking", f"source-{i}", lanes[i % len(lanes)][0],
             ("AT_STATION" if i < 7 else "DELIVERED" if i < 19 else "DELIVERED_LATE"),
             3600 + i * 900, now - 1200, now - 600) for i in range(21)
        ])


def exercise(app, url):
    seed(app)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context(base_url=url, viewport={"width": 1366, "height": 1100})
        context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url) else route.abort())
        assert context.request.post("/api/auth/setup", data={"password": "Dashboard-Browser-Staff-123"}).ok
        page = context.new_page()
        page.set_default_timeout(12_000)
        requests, errors = [], []
        page.on("request", lambda req: requests.append(req.url) if API in req.url else None)
        page.on("pageerror", lambda error: errors.append(str(error)))
        with page.expect_response(lambda response: response.url.endswith("/api/bootstrap"), timeout=60000) as startup:
            page.goto("/#home")
            page.locator("#consentOk").click()
        assert startup.value.ok, startup.value.text()
        expect(page.locator('[data-view="home"]')).to_have_attribute("aria-current", "true")
        page.goto("/#staff")
        open_staff_group(page, "Flight Operations")
        assert not requests
        tab = staff_page_link(page, "networkdashboard")
        tab.click()
        pane = page.locator("#staffBody")
        expect(pane.get_by_role("status")).to_have_text("Snapshot ready.")
        expect(pane.get_by_role("heading", name="Network performance")).to_be_visible()
        expect(pane.get_by_role("table", name="Station overview")).to_contain_text("KCVG")
        expect(pane.get_by_role("region", name="Top cargo lanes")).to_be_visible()
        expect(pane.locator(".nmd-activity li")).to_have_count(30)
        snapshot = pane.locator("time")
        stamp = datetime.fromisoformat(snapshot.get_attribute("datetime").replace("Z", "+00:00")).astimezone(timezone.utc)
        expect(snapshot).to_have_text(f"{stamp.day} {stamp:%b %Y %H%M}Z")
        assert len(requests) == 1 and requests[0].endswith("?days=30"), requests

        notice = page.locator("#payNotice").get_by_role("button", name="Dismiss")
        if notice.is_visible():
            notice.click()
        evidence = os.environ.get("PAC_NMD_SCREENSHOTS")
        if evidence:
            dest = Path(evidence)
            dest.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=dest / "network-dashboard-desktop.png", full_page=True, animations="disabled")
        page.set_viewport_size({"width": 390, "height": 844})
        page.evaluate("document.documentElement.dataset.theme = 'dark'")
        assert pane.evaluate("el => el.scrollWidth <= el.clientWidth + 1")
        assert page.locator(".nmd-section").first.evaluate("el => getComputedStyle(el).backgroundColor !== 'rgb(255, 255, 255)'")
        if evidence:
            page.screenshot(path=dest / "network-dashboard-mobile.png", full_page=True, animations="disabled")

        picker = pane.get_by_label("Reporting period")
        picker.select_option("90")
        expect(pane.locator(".nmd-activity li")).to_have_count(13)
        assert len(requests) == 2 and requests[-1].endswith("?days=90")
        original = context.request.get(API + "?days=7").json()

        # Defer the 30-day request, then return a stale 7-day response while its predecessor is outstanding.
        held = []

        def intercept(route):
            if route.request.url.endswith("?days=30"):
                held.append(route)
            else:
                route.fulfill(json=original | {"stale": True, "state": "refreshing"})

        page.route("**" + API + "?*", intercept)
        picker.select_option("30")
        expect(pane.get_by_role("status")).to_have_text("Loading network snapshot…")
        picker.select_option("7")
        expect(pane.get_by_role("status")).to_contain_text("last successful snapshot")
        expect(pane.locator(".nmd-activity li")).to_have_count(7)
        held[0].fulfill(json=original | {"days": 30, "stale": False})
        expect(pane.get_by_role("status")).to_contain_text("last successful snapshot")
        page.unroute("**" + API + "?*", intercept)
        page.route("**" + API + "?*", lambda route: route.fulfill(status=503, json={"state": "retry"}))
        picker.select_option("90")
        expect(pane.get_by_role("status")).to_contain_text("temporarily unavailable")
        page.unroute("**" + API + "?*")
        empty = original | {"days": 30, "stale": False, "lanes": [],
                            "history": original["history"] | {"flights": 0},
                            "cargo": original["cargo"] | {"delivered": 0, "on_time_pct": None}}
        page.route("**" + API + "?*", lambda route: route.fulfill(json=empty))
        picker.select_option("30")
        expect(pane).to_contain_text("No completed flights in this period.")
        expect(pane).to_contain_text("zero recorded deliveries")
        page.unroute("**" + API + "?*")
        page.route("**" + API + "?*", lambda route: route.fulfill(status=403, json={"error": "Forbidden"}))
        picker.select_option("90")
        expect(pane.get_by_role("status")).to_contain_text("Staff access is required")
        expect(pane.get_by_role("table")).to_have_count(0)
        assert len(requests) == 7
        open_staff_page(page, "cargostock")
        expect(pane.get_by_role("heading", name="Network Dashboard")).to_have_count(0)
        assert len(requests) == 7 and not errors, errors
        browser.close()


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
    with tempfile.TemporaryDirectory(prefix="pac-network-browser-") as data:
        os.environ.update(PAC_DATA_DIR=data, PAC_STAGING="1")
        os.environ.pop("PAC_HOPPIE_LOGON", None)
        shutil.copy2(ROOT / "data/runways.json", data)
        import app
        import relief

        # The browser covers local workflows. Keep provider availability out of bootstrap.
        relief.fetch_gdacs = lambda *_: []
        app.weather.metars = lambda *_, **__: {}
        server = make_server("127.0.0.1", 0, app.app, threaded=True, request_handler=QuietRequests)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            exercise(app, f"http://127.0.0.1:{server.server_port}")
            print("Passed Staff navigation, real snapshots, period changes, stale and denied states, and desktop/mobile layouts.")
        finally:
            server.shutdown()
            thread.join()
