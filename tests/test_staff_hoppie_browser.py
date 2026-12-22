"""Real Staff navigation and two-way TELEX in Chromium. All relay traffic is mocked."""
from contextlib import closing
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
from threading import Thread
import time
from unittest.mock import patch
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright
from werkzeug.security import generate_password_hash
from werkzeug.serving import make_server

ROOT = Path(__file__).resolve().parents[1]
PASSWORD = "Offline-Center-Staff-2026"


def fixture(app):
    from hoppie_retention import REVIEW_WARNING
    from staff_hoppie import finish_outbound, start_outbound
    staff = app.app.test_client()
    assert staff.post("/api/auth/setup", json={"password": PASSWORD}).status_code == 200
    now = time.time()
    app._hoppie_store_batch([(f"PGI42{i:02}", "telex", "ARRIVAL UPDATE") for i in range(REVIEW_WARNING)], now - 500, {}, "FAKELOGON")
    app._hoppie_store_batch([("PGI404", "telex", '<img src=x onerror="window.hccInjected=1">')], now - 100, {}, "FAKELOGON", "PACOPS")
    app._hoppie_store_batch([("PGI402", "telex", "AT THE GATE KCVG. REQUEST RAMP CONTACT.\nSTANDING BY ON COMPANY ACARS.")],
                           now, {"PGI402": [("PAC0001", now - 3600, True)]}, "FAKELOGON", "PACOPS")
    with closing(app.db()) as con, con:
        con.execute("INSERT INTO pilots(id,name,status,password_hash) VALUES ('PAC0002','Dispatch Test','Active',?)",
                    (generate_password_hash(PASSWORD),))
        documented = uuid4().hex
        start_outbound(con, documented, "PACOPS", "PGI815", "telex", "PLANNING ADVISED. CHECK YOUR RELEASE BEFORE DEPARTURE.", "FAKELOGON", actor="PAC0001")
        finish_outbound(con, documented, None)
        failed = uuid4().hex
        start_outbound(con, failed, "PACLD", "PGI731", "telex", "CONTACT DISPATCH", "FAKELOGON")
        finish_outbound(con, failed, "Hoppie refused the request.")
        start_outbound(con, uuid4().hex, "PACLD", "PGI730", "loadsheet", "LOADSHEET FINAL 1920Z\nEDNO 1", "FAKELOGON")
        con.execute("UPDATE hoppie_outbound SET updated_at=? WHERE status='unconfirmed'", (now - 120,))
        con.execute("UPDATE hoppie_station_policy SET last_attempt=?,last_success=? WHERE station='PACLD'", (now - 29, now - 27))
        con.execute("UPDATE hoppie_station SET next_poll_at=? WHERE station='PACLD'", (now + 16,))


def exercise(app, url, sent, poll_count):
    images = os.environ.get("PAC_HOPPIE_SCREENSHOTS")
    if images:
        Path(images).mkdir(parents=True, exist_ok=True)

    def screenshot(page, name):
        if images:
            page.screenshot(path=str(Path(images) / name), full_page=True, animations="disabled")

    def age_manual_sends(station):
        # Move fixture rows past the three-second send window without changing Flask's cookie clock.
        with closing(app.db()) as con, con:
            con.execute("""UPDATE hoppie_outbound SET created_at=MIN(created_at,?)
                           WHERE station=? AND actor IS NOT NULL""", (time.time() - 4, station))

    def sign_in(browser, viewport, dark=False, pilot_id="PAC0001", view="staff"):
        ctx = browser.new_context(base_url=url, viewport=viewport, color_scheme="dark" if dark else "light")
        ctx.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url) else route.abort())
        assert ctx.request.post("/api/auth/login", data={"pilot_id": pilot_id, "password": PASSWORD}).ok
        p = ctx.new_page()
        p.set_default_timeout(8000)
        p.goto("/#" + view)
        consent = p.locator("#consentOk")
        if consent.is_visible():
            consent.click()
        return ctx, p

    def context_for(browser, viewport, dark=False):
        ctx, p = sign_in(browser, viewport, dark)
        p.locator('[data-sg="Operations"]').click()
        p.locator('[data-st="hoppie"]').click()
        expect(p.locator("#hccTitle")).to_have_text("Communications Center")
        return ctx, p

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        ctx, page = context_for(browser, {"width": 1440, "height": 960})
        expect(page.locator("#hccPage")).to_have_text("Page 1")
        page.get_by_role("button", name="Next", exact=True).click()
        expect(page.locator("#hccPage")).to_have_text("Page 2")
        page.get_by_role("button", name="Previous", exact=True).click()
        expect(page.locator("#hccPage")).to_have_text("Page 1")
        screenshot(page, "audit-panel.png")
        page.get_by_role("button", name="Incoming", exact=True).click()
        filters = page.locator("#hccFilters")
        filters.get_by_label("Station").select_option("PACOPS")
        filters.get_by_label("Callsign").fill("PGI404")
        filters.get_by_role("button", name="Apply").click()
        page.get_by_role("button", name="PGI404 → PACOPS").click()
        expect(page.locator("#hccDetail pre")).to_contain_text("<img src=x")
        assert not page.evaluate("window.hccInjected || document.querySelector('#hccDetail img')")
        filters.get_by_label("Callsign").fill("ZZZ000")
        filters.get_by_role("button", name="Apply").click()
        expect(page.locator("#hccNotice")).to_have_text("No matching journal entries.")
        filters.get_by_label("Callsign").fill("PGI402")
        filters.get_by_role("button", name="Apply").click()
        page.get_by_role("button", name="PGI402 → PACOPS").click()
        expect(page.locator("#hccDetail pre")).to_contain_text("RAMP CONTACT")
        screenshot(page, "incoming.png")
        page.get_by_role("button", name="Outgoing", exact=True).click()
        page.get_by_role("button", name="PACOPS → PGI815").click()
        expect(page.locator("#hccDetail")).to_contain_text("Relay accepted")
        screenshot(page, "outgoing.png")
        for callsign, outcome in (("PGI730", "Delivery unconfirmed"), ("PGI731", "Transmission failed")):
            page.get_by_role("button", name=f"PACLD → {callsign}").click()
            page.get_by_role("button", name="Mark reviewed").click()
            page.get_by_label("Resolution note").fill("Synthetic fixture reconciled with dispatch.")
            if callsign == "PGI730":
                screenshot(page, "review.png")
            page.get_by_role("button", name="Save review").click()
            expect(page.locator("#hccDetail")).to_contain_text("reconciled with dispatch")
            expect(page.locator("#hccRows .hcc-selected td:last-child")).to_have_text(outcome + " Reviewed")
            expect(page.locator("#hccDetail .tag.grey")).to_have_text("Reviewed")
            expect(page.locator("#hccDetail")).to_contain_text(outcome)
            expect(page.locator("#hccDetail")).not_to_contain_text("Relay accepted")
        assert not sent
        page.get_by_role("button", name="Stations", exact=True).click()
        expect(page.locator("#hccStations")).to_contain_text("Last successful poll")
        pacld = page.locator("#hccStations article").filter(has_text="PACLD")
        expect(pacld).to_contain_text("High backlog")
        expect(pacld.locator("dt").filter(has_text="Next eligible poll").locator("xpath=following-sibling::dd[1]")).to_have_text(re.compile(r"Z$"))
        screenshot(page, "stations.png")
        page.once("dialog", lambda message: message.accept())
        page.get_by_role("button", name="Enable polling and Staff TELEX", exact=True).click()
        expect(page.locator("[data-hcc-station='PACOPS']")).to_have_text("Disable polling and Staff TELEX")
        screenshot(page, "full-staff-station-administration.png")
        page.get_by_role("button", name="Compose message").click()
        page.get_by_label("Sending station").select_option("PACOPS")
        page.get_by_label("Aircraft callsign").fill("PGI401")
        page.get_by_label("Message", exact=True).fill("CONTACT DISPATCH ON ARRIVAL.")
        page.get_by_role("button", name="Review transmission").click()
        expect(page.locator("#hccPreview")).to_have_text("CONTACT DISPATCH ON ARRIVAL.")
        screenshot(page, "compose.png")
        assert not sent
        age_manual_sends("PACOPS")
        page.get_by_role("button", name="Confirm & send").click()
        expect(page.locator("#hccResult")).to_contain_text("Aircraft receipt is unknown")
        expect(page.get_by_role("button", name="Confirm & send")).to_be_disabled()
        page.get_by_role("button", name="Close", exact=True).click()
        page.get_by_role("button", name="Incoming", exact=True).click()
        expect(filters.get_by_label("Callsign")).to_have_value("PGI402")
        page.get_by_role("button", name="PGI402 → PACOPS").click()
        page.get_by_role("button", name="Reply", exact=True).click()
        expect(page.get_by_label("Sending station")).to_have_value("PACOPS")
        expect(page.get_by_label("Aircraft callsign")).to_have_value("PGI402")
        expect(page.get_by_label("Message", exact=True)).to_have_value("")
        page.get_by_label("Message", exact=True).fill("COPY. RAMP LEAD IS ON THE WAY.")
        page.get_by_role("button", name="Review transmission").click()
        age_manual_sends("PACOPS")
        page.get_by_role("button", name="Confirm & send").click()
        expect(page.locator("#hccResult")).to_contain_text("Relay accepted")
        page.get_by_role("button", name="Close", exact=True).click()
        assert sent == [("PACOPS", "PGI401", "CONTACT DISPATCH ON ARRIVAL."), ("PACOPS", "PGI402", "COPY. RAMP LEAD IS ON THE WAY.")]
        with page.expect_request(lambda r: "/api/staff/hoppie/audit?" in r.url, timeout=15000):
            page.get_by_label("Auto-refresh").check()
        assert poll_count == []
        page.evaluate("show('home')")
        expect(page.locator("#hccDetail")).to_have_count(0)

        page.locator("#mgmtDisclosure").click()
        page.locator('#mainNav [data-view="staff"]').click()
        page.locator('[data-sg="Company"]').click()
        page.locator('[data-st="roles"]').click()
        page.get_by_role("button", name="Assignments", exact=True).click()
        assignment = page.locator("#roleAssign")
        assignment.get_by_label("Pilot ID", exact=True).fill("PAC0002")
        assignment.locator('select[name="role"]').select_option("dispatcher")
        assignment.get_by_role("button", name="Review assignment").click()
        with page.expect_request(lambda req: req.method == "POST" and req.url.endswith("/api/staff/roles")) as mutation:
            page.get_by_role("dialog", name="Effective access preview").get_by_role("button", name="Assign role").click()
        assert mutation.value.headers.get("x-role-csrf")
        revoke = page.locator('[data-revoke-pilot="PAC0002"][data-revoke-role="dispatcher"]')
        expect(revoke).to_be_visible()
        screenshot(page, "dispatcher-role-assignment.png")

        dispatch, desk = sign_in(browser, {"width": 1440, "height": 960}, pilot_id="PAC0002", view="dashboard")
        requests = []
        desk.on("request", lambda req: requests.append(req.url))
        menu = desk.get_by_role("button", name="Communications Center", exact=True)
        expect(menu).to_be_visible()
        expect(desk.locator('#mainNav [data-view="staff"]')).to_be_hidden()
        screenshot(desk, "dispatcher-management-navigation.png")
        menu.click()
        expect(desk.locator("#hccPage")).to_have_text("Page 1")
        desk.get_by_role("button", name="Next", exact=True).click()
        expect(desk.locator("#hccPage")).to_have_text("Page 2")
        desk.get_by_role("button", name="Previous", exact=True).click()
        expect(desk.locator("#hccPage")).to_have_text("Page 1")
        desk.get_by_role("button", name="Incoming", exact=True).click()
        desk.locator("#hccFilters").get_by_label("Callsign").fill("PGI402")
        desk.locator("#hccFilters").get_by_role("button", name="Apply").click()
        desk.get_by_role("button", name="PGI402 → PACOPS").click()
        expect(desk.locator("#hccDetail pre")).to_contain_text("RAMP CONTACT")
        screenshot(desk, "dispatcher-communications-center.png")
        desk.get_by_role("button", name="Mark reviewed").click()
        desk.get_by_label("Resolution note").fill("Dispatcher coordinated the synthetic ramp request.")
        desk.get_by_role("button", name="Save review").click()
        expect(desk.locator("#hccDetail")).to_contain_text("PAC0002")
        expect(desk.locator("#hccRows .hcc-selected td:last-child")).to_have_text("Reviewed")
        expect(desk.locator("#hccDetail .tag.grey")).to_have_text("Reviewed")
        expect(desk.locator("#hccDetail")).not_to_contain_text("Requires review")
        expect(desk.locator("#hccReview")).to_have_count(0)
        journal = desk.locator("#hccFilters")
        journal.get_by_label("Status").select_option("review")
        journal.get_by_role("button", name="Apply").click()
        expect(desk.locator("#hccRows tr")).to_have_count(0)
        journal.get_by_label("Status").select_option("reviewed")
        journal.get_by_role("button", name="Apply").click()
        desk.get_by_role("button", name="PGI402 → PACOPS").click()
        desk.get_by_role("button", name="Reply", exact=True).click()
        expect(desk.get_by_label("Sending station")).to_have_value("PACOPS")
        expect(desk.get_by_label("Aircraft callsign")).to_have_value("PGI402")
        desk.get_by_label("Message", exact=True).fill("RAMP CONTACT CONFIRMED.")
        desk.get_by_role("button", name="Review transmission").click()
        screenshot(desk, "dispatcher-reply.png")
        age_manual_sends("PACOPS")
        desk.get_by_role("button", name="Confirm & send").click()
        expect(desk.locator("#hccResult")).to_contain_text("Relay accepted")
        desk.get_by_role("button", name="Close", exact=True).click()

        dispatch_mobile, small = sign_in(browser, {"width": 390, "height": 844}, dark=True, pilot_id="PAC0002", view="dashboard")
        expect(small.locator("#view-dashboard")).to_be_visible()
        small.locator("#navToggle").click()
        small.get_by_role("button", name="Communications Center", exact=True).click()
        expect(small.locator("#hccTitle")).to_be_visible()
        small.get_by_role("button", name="Stations", exact=True).click()
        expect(small.locator("#hccStations")).to_contain_text("Last successful poll")
        expect(small.locator("[data-hcc-station]")).to_have_count(0)
        assert small.locator("#hccCenter").evaluate("node => node.scrollWidth <= node.clientWidth + 2")
        screenshot(small, "dispatcher-read-only-stations.png")
        small.get_by_role("button", name="Compose message").click()
        expect(small.get_by_role("dialog")).to_be_visible()
        # Review while signed in, then submit after the browser session ends.
        small.get_by_label("Aircraft callsign").fill("PGI410")
        small.get_by_label("Message", exact=True).fill("SESSION HAS ENDED.")
        small.get_by_role("button", name="Review transmission").click()
        expect(small.locator("#hccPreview")).to_have_text("SESSION HAS ENDED.")
        dispatch_mobile.request.post("/api/auth/logout")
        small.get_by_role("button", name="Confirm & send").click()
        expect(small.locator("#hccCenter")).to_have_count(0)
        expect(small.locator("#signinDlg")).to_be_visible()
        dispatch_mobile.close()

        desk.evaluate("show('staff')")
        expect(desk.locator("#view-home")).to_be_visible()
        expect(desk.locator("#hccCenter")).to_have_count(0)
        menu.click()
        expect(desk.locator("#hccCenter")).to_have_count(1)
        desk.get_by_label("Auto-refresh").check()
        desk.get_by_role("button", name="Compose message").click()
        expect(desk.get_by_role("dialog")).to_be_visible()
        revoke.click()
        with page.expect_request(lambda req: req.method == "POST" and req.url.endswith("/api/staff/roles")) as mutation:
            page.get_by_role("dialog", name="Effective access preview").get_by_role("button", name="Revoke role").click()
        assert mutation.value.headers.get("x-role-csrf")
        expect(revoke).to_have_count(0)
        desk.bring_to_front()
        expect(desk.locator("#hccCenter")).to_have_count(0, timeout=15000)
        expect(desk.locator("#view-dashboard")).to_be_visible()
        expect(menu).to_be_hidden()
        assert not any("/api/staff/overview" in path for path in requests)
        assert sent[2:] == [("PACOPS", "PGI402", "RAMP CONTACT CONFIRMED.")] and poll_count == []
        dispatch.close()
        ctx.close()

        mobile, phone = context_for(browser, {"width": 390, "height": 844}, dark=True)
        # Reset the prior viewport's saved filters before opening the fixture row.
        phone.get_by_role("button", name="Incoming", exact=True).click()
        phone.locator("#hccFilters").get_by_label("Callsign").fill("PGI402")
        phone.locator("#hccFilters").get_by_role("button", name="Apply").click()
        phone.get_by_role("button", name="PGI402 → PACOPS").click()
        expect(phone.locator("#hccDetail pre")).to_contain_text("RAMP CONTACT")
        assert phone.locator("#hccCenter").evaluate("node => node.scrollWidth <= node.clientWidth + 2")
        screenshot(phone, "mobile-dark.png")
        mobile.request.post("/api/auth/logout")
        phone.get_by_role("button", name="Refresh", exact=True).click()
        expect(phone.locator("#hccDetail")).to_have_count(0)
        assert "STANDING BY ON COMPANY ACARS" not in phone.locator("body").inner_text()
        mobile.close()
        # Native dispatch and mixed traffic use the same center on desktop and mobile.
        booking = {"flight_number": "PAC863", "aircraft": "B738F", "requested_at": time.time(),
                   "mission": {"origin": {"icao": "KCVG"}, "destination": {"icao": "KCLT"}}}
        app.save_booking(booking, "PAC0001", notify=False)
        desktop, native = sign_in(browser, {"width": 1440, "height": 960}, view="hoppie")
        errors = []
        native.on("pageerror", lambda error: errors.append(str(error)))
        native.get_by_role("button", name="Compose message").click()
        native.locator('#hccDraft select[name="flight"]').select_option(label="PAC863 · KCVG–KCLT · PAC0001")
        expect(native.locator("#hccFlightContext")).to_contain_text("Flight preference: Native PAC ACARS")
        expect(native.locator("#hccFlightContext")).to_contain_text("tracking: offline or unknown")
        native.get_by_label("Message", exact=True).fill("RAMP CREW WILL MEET YOU ON ARRIVAL.")
        native.get_by_role("button", name="Review transmission").click()
        expect(native.locator("#hccConfirmRoute")).to_contain_text("Native PAC ACARS")
        expect(native.locator("#hccConfirmRoute")).to_contain_text("PAC0001")
        screenshot(native, "occ-flight-preview.png")
        native.get_by_role("button", name="Confirm & send").click()
        expect(native.locator("#hccResult")).to_contain_text("Available to native client")
        native.get_by_role("button", name="Close", exact=True).click()
        native.get_by_role("button", name="All traffic", exact=True).click()
        expect(native.get_by_role("button", name="PAC OCC → PGI863")).to_be_visible()
        assert not errors and len(sent) == 3
        desktop.close()

        compact, native_phone = sign_in(browser, {"width": 390, "height": 844}, dark=True, view="hoppie")
        native_phone.on("pageerror", lambda error: errors.append(str(error)))
        native_phone.locator('#hccFilters select[name="transport"]').select_option("native")
        native_phone.locator("#hccFilters").get_by_role("button", name="Apply").click()
        native_phone.get_by_role("button", name="PAC OCC → PGI863").click()
        expect(native_phone.locator("#hccDetail pre")).to_have_text("RAMP CREW WILL MEET YOU ON ARRIVAL.")
        assert native_phone.locator("#hccCenter").evaluate("node => node.scrollWidth <= node.clientWidth + 2")
        screenshot(native_phone, "occ-native-mobile.png")
        assert not errors
        compact.close()
        browser.close()


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
    with tempfile.TemporaryDirectory(prefix="pac-hcc-browser-") as data:
        os.environ.update(PAC_DATA_DIR=data, PAC_STAGING="1")
        shutil.copy2(ROOT / "data" / "runways.json", data)
        import app
        import hoppie
        sent, polls = [], []

        def send(_code, recipient, text, **opts):
            sent.append((opts["station"], recipient, text))
            return None

        with patch("site_mode.staging", return_value=False), patch.object(hoppie, "logon", return_value="FAKELOGON"), \
                patch.object(hoppie, "send", side_effect=send), patch.object(hoppie, "poll", side_effect=lambda *a, **k: polls.append(k) or []):
            fixture(app)
            server = make_server("127.0.0.1", 0, app.app, threaded=True)
            worker = Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                exercise(app, f"http://127.0.0.1:{server.server_port}", sent, polls)
            finally:
                server.shutdown()
                worker.join()
    print("Staff Hoppie browser passed on desktop and mobile with mocked transport.")
