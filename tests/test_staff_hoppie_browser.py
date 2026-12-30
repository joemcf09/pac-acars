"""Real Staff navigation and two-way TELEX in Chromium. All relay traffic is mocked."""
from staff_navigation import open_staff_group, open_staff_page

from contextlib import closing
import json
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
        # The auth response can reveal the menu before boot renders the requested page.
        # Wait for that render so startup cannot reopen the journal and reset pagination.
        expect(p.locator(f"#view-{view}")).to_be_visible(timeout=60000)
        return ctx, p

    def context_for(browser, viewport, dark=False):
        ctx, p = sign_in(browser, viewport, dark)
        open_staff_group(p, "Flight Operations")
        open_staff_page(p, "hoppie")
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
        expect(page.locator("#hccOpenConversation")).to_have_count(0)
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
        open_staff_group(page, "Company")
        open_staff_page(page, "roles")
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
        expect(desk.locator("#staffBody #hccCenter")).to_be_visible()
        expect(desk.locator("#staffNav [data-st=site], #staffNav [data-st=features]")).to_have_count(0)
        expect(desk.locator("#view-hoppie #hccCenter")).to_have_count(0)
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
        # A repeated flight number has separate active and retained conversations.
        import communications

        origin = dict(app.AIRPORTS["KCVG"], icao="KCVG")
        dest = dict(app.AIRPORTS["KCLT"], icao="KCLT")
        mission = next(m for m in app.MISSIONS.values() if "B738F" in m["aircraft"]) | {
            "origin": origin, "destination": dest,
        }
        old_plan = {"origin": dest, "destination": origin, "route": "OLDXX DCT", "callsign": "PGI863",
                    "route_points": [[dest["lat"], dest["lon"], "KCLT"], [36, -83, "OLDXX"], [origin["lat"], origin["lon"], "KCVG"]]}
        plan = {"origin": origin, "destination": dest, "alternate": {"icao": "KATL"},
                "route": "RAMPX DCT TESTY", "callsign": "PGI863", "cruise_tas_kt": 446, "cruise_ft": 33000,
                "cost_index": 35, "est_enroute_min": 62, "est_block_min": 90, "generated": str(int(time.time())),
                "route_points": [[origin["lat"], origin["lon"], "KCVG"], [37.8, -83.8, "RAMPX"],
                                 [36.2, -82.1, "TESTY"], [dest["lat"], dest["lon"], "KCLT"]]}
        old = {"flight_number": "PAC863", "aircraft": "B738F", "requested_at": time.time() - 86400,
               "mission": mission | {"origin": dest, "destination": origin}, "ofp": old_plan}
        booking = {"flight_number": "PAC863", "aircraft": "B738F", "requested_at": time.time(),
                   "mission": mission | {"title": "Staging cargo flight"}, "ofp": plan | {"registration": "N863PX"}}
        with app.app.test_request_context():
            booking["dispatch"] = app.build_dispatch_with_transfers(booking, [])
            old["dispatch"] = app.build_dispatch_with_transfers(old, [])
        app.save_booking(old, "PAC0001", notify=False)
        pilot_ref = uuid4().hex
        with closing(app.db()) as con, con:
            con.execute("UPDATE pilots SET name='Staging Pilot' WHERE id='PAC0001'")
            for flight, ref, text, origin_type, sent_at in (
                (old, uuid4().hex, "PRIOR FLIGHT ONLY", "pilot", old["requested_at"] + 60),
                (booking, pilot_ref, "REQUEST ARRIVAL PARKING", "pilot", time.time() - 60),
                (booking, uuid4().hex, "STAND ASSIGNED BY OCC", "automated", time.time() - 45),
            ):
                entry = {"id": ref, "at": sent_at, "from": "PAC OCC", "kind": "text", "text": text}
                communications.insert(con, flight, "PAC0001", entry, direction="in" if origin_type == "pilot" else "out",
                                      origin=origin_type, status="processed", callsign="PGI863")
        with closing(app.db()) as con, con:
            pirep_id = con.execute("""INSERT INTO pireps(pilot_id,booking_key,demo,flight_number,aircraft,dep,arr,status,detail)
                VALUES(?,?,0,'PAC863','B738F','KCLT','KCVG','Delivered',?)""",
                        ("PAC0001", str(old["requested_at"]), json.dumps({"ofp": old_plan, "dispatch": old["dispatch"],
                          "track": [[35.3, -80.9], [37.6, -82.5], [39.05, -84.66]]}))).lastrowid
            # This fixture represents an archived flight with its effects already applied.
            app.cargo_network.record_flight(con, old, {"arr": "KCVG", "status": "Delivered"}, pirep_id, "PAC0001")
            con.execute("INSERT INTO pirep_effects (pirep_id,applied) VALUES (?,?)", (pirep_id, time.time()))
        app.save_booking(booking, "PAC0001", notify=False)
        with app.app.test_request_context():
            signed_booking = app.load_booking("PAC0001")
            error, _ = app.releases.sign(signed_booking, {"requested_at": signed_booking["requested_at"],
                "revision": app.releases.revision(signed_booking), "reviewed": True, "notoc": True}, app.dispatch_pilot())
            assert not error
            signed_booking["dispatch"]["signed_snapshot"]["paper"] = app.dispatch.paperwork(
                signed_booking["dispatch"], app.FLEET, signed_booking, app.va.active_notams(),
                app.va.career("PAC0001")["rank"], app.AIRPORTS)
            with closing(app.db()) as con, con:
                app._save_booking_activity(con, "PAC0001", signed_booking)
            assert app.releases.valid_signature(app.load_booking("PAC0001"))

        app._hoppie_store_batch([("PGI863", "telex", "HOPPIE RAMP UPDATE")], time.time(),
                               {"PGI863": [("PAC0001", booking["requested_at"], True)]}, "FAKELOGON")

        desktop, native = sign_in(browser, {"width": 1440, "height": 960}, view="hoppie")
        errors = []
        native.on("pageerror", lambda error: errors.append(error.stack or str(error)))
        native.get_by_role("button", name="Compose message").click()
        native.locator('#hccDraft select[name="flight"]').select_option(label="PAC863 · KCVG–KCLT · PAC0001")
        expect(native.locator("#hccFlightContext")).to_contain_text("Flight preference: Native PAC ACARS")
        expect(native.locator("#hccFlightContext")).to_contain_text("tracking: offline or unknown")
        long_body = ("RAMP CREW WILL MEET YOU ON ARRIVAL. <img src=x onerror=window.hccInjected=1> "
                     "THE HANDLING TEAM WILL ADVISE WHEN THE CARGO DOOR IS CLEAR. END OF MESSAGE.")
        native.get_by_label("Message", exact=True).fill(long_body)
        native.get_by_label("Priority", exact=True).select_option("urgent")
        native.get_by_label("Request a pilot response").check()
        native.get_by_label("Template name").fill("Ramp coordination")
        native.get_by_role("button", name="Save template", exact=True).click()
        expect(native.locator("#hccResult")).to_have_text("Template saved.")
        expect(native.get_by_label("Message template").locator("option:checked")).to_have_text("Ramp coordination")
        native.get_by_role("button", name="Review transmission").click()
        expect(native.locator("#hccConfirmRoute")).to_contain_text("Native PAC ACARS")
        expect(native.locator("#hccConfirmRoute")).to_contain_text("PAC0001")
        expect(native.locator("#hccConfirmOptions")).to_have_text("Urgent priority · Response requested")
        native.get_by_role("button", name="Confirm & send").click()
        expect(native.locator("#hccResult")).to_contain_text("Available to native client")
        native.get_by_role("button", name="Close", exact=True).click()

        def message_row(page):
            return page.locator("#hccRows tr").filter(has_text="RAMP CREW WILL MEET YOU")

        expect(message_row(native).locator("[data-hcc-preview]")).to_have_text(long_body[:96].rstrip() + "…")
        expect(native.locator("#hccRows .hcc-transport[data-transport=native]").first).to_have_css("background-color", "rgb(226, 238, 255)")
        expect(native.locator("#hccRows .hcc-transport[data-transport=hoppie]").first).to_have_css("background-color", "rgb(241, 230, 255)")
        assert native.locator("#hccRows img").count() == 0 and not native.evaluate("window.hccInjected")
        if images:
            native.screenshot(path=str(Path(images) / "occ-ux-desktop-journal.png"), animations="disabled")

        direction = native.locator('#hccFilters select[name="direction"]')
        direction.select_option("out")
        with native.expect_request(lambda req: "source=all" in req.url and "direction=out" in req.url):
            native.locator("#hccFilters").get_by_role("button", name="Apply").click()
        for tab, source in (("Incoming", "inbox"), ("Outgoing", "outbox")):
            with native.expect_request(lambda req: f"source={source}" in req.url) as request:
                native.get_by_role("button", name=tab, exact=True).click()
            assert "direction=" not in request.value.url and "page=1" in request.value.url
            expect(native.get_by_role("button", name=tab, exact=True)).to_have_attribute("aria-pressed", "true")
            expect(direction).to_be_hidden()
            expect(direction).to_be_disabled()
            expect(native.locator("#hccPage")).to_have_text("Page 1")
        with native.expect_request(lambda req: "source=all" in req.url and "direction=out" in req.url):
            native.get_by_role("button", name="All traffic", exact=True).click()
        expect(direction).to_have_value("out")
        message_row(native).get_by_role("button").click()
        expect(native.locator("#hccDetail pre")).to_have_text(long_body)
        native.get_by_role("button", name="Open flight conversation").click()

        timeline = native.locator("#hccTimeline li")
        expect(timeline).to_have_count(4)
        assert timeline.locator("pre").all_text_contents() == [
            "REQUEST ARRIVAL PARKING", "STAND ASSIGNED BY OCC", "HOPPIE RAMP UPDATE", long_body]
        expect(timeline.nth(0)).to_contain_text("Pilot · PAC0001")
        expect(timeline.nth(1)).to_contain_text("Automated · PAC OCC")
        expect(timeline.nth(2)).to_contain_text("Hoppie sender · PGI863")
        expect(timeline.nth(3)).to_contain_text("Staff · PAC0001")
        expect(timeline.nth(3)).to_contain_text("Available to native client")
        assert all(stamp.endswith("Z") for stamp in timeline.locator("time").all_text_contents())
        context = native.locator("#hccFlightInfo")
        expect(context.locator("[data-occ-route]")).to_have_text("RAMPX DCT TESTY")
        expect(context).to_contain_text("33,000 ft")
        expect(context).to_contain_text("Signed")
        expect(context.get_by_role("link", name="Open in SkyVector")).to_have_attribute(
            "href", "https://skyvector.com/?fpl=N0446F330%20KCVG%20RAMPX%20DCT%20TESTY%20KCLT")
        if images:
            context.screenshot(path=str(Path(images) / "occ-01b-flight-context.png"), animations="disabled")
        with desktop.expect_page() as release_page:
            context.get_by_role("link", name="View dispatch release").click()
        release = release_page.value
        release.on("pageerror", lambda error: errors.append(error.stack or str(error)))
        expect(release.locator("#barTitle")).to_contain_text("Dispatch release (read only)")
        expect(release.locator("#signedTag")).to_contain_text("Signed")
        expect(release.locator("#signBtn, #reissueBtn, #hoppieBtn")).to_have_count(0)
        expect(release.locator("section.page").first).to_be_visible()
        release.close()
        picker = native.locator("#hccConversation")
        expect(picker.locator("option:checked")).to_contain_text("PAC863 · KCVG → KCLT")
        retained = picker.locator("option").filter(has_text="PAC863 · KCLT → KCVG")
        expect(retained).to_contain_text("Historical")
        picker.select_option(value=retained.get_attribute("value"))
        expect(timeline.locator("pre")).to_have_text("PRIOR FLIGHT ONLY")
        expect(context.locator("[data-occ-route]")).to_have_text("OLDXX DCT")
        with desktop.expect_page() as archived_page:
            context.get_by_role("link", name="View dispatch release").click()
        expect(archived_page.value.locator("#barTitle")).to_contain_text("KCLT–KCVG")
        archived_page.value.close()
        context.get_by_role("button", name="View flight map").click()
        expect(native.locator("#detailTitle")).to_contain_text("Historical flight map")
        expect(native.locator("#detailMap path.occ-planned")).to_have_count(1)
        expect(native.locator("#detailMap path.occ-actual")).to_have_count(1)
        screenshot(native, "occ-01b-historical-map.png")
        native.evaluate("""async () => {
            await loadWorld();
            let renderer;
            detailMap.eachLayer(layer => {
                if (layer instanceof L.Canvas && layer.options.pane === "world") renderer = layer;
            });
            if (!renderer) throw new Error("Historical map has no offline canvas");
            // Queue a redraw, redraw synchronously, and close before the queued frame can run.
            L.polyline([[38, -84], [39, -83]], {renderer}).addTo(detailMap);
            detailMap.fire("moveend");
            closeDetail();
            await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
        }""")
        expect(native.locator("#hccPage")).to_have_text("Page 1")
        picker.select_option(value=picker.locator("option").filter(has_text="PAC863 · KCVG → KCLT").get_attribute("value"))
        expect(timeline).to_have_count(4)
        native.get_by_role("button", name="Compose message").click()
        expect(native.locator('#hccDraft select[name="flight"] option:checked')).to_contain_text("PAC863 · KCVG–KCLT")
        expect(native.locator('#hccDraft select[name="transport"]')).to_have_value("auto")
        native.get_by_role("button", name="Close", exact=True).click()
        timeline.nth(2).get_by_role("button").click()
        native.get_by_role("button", name="Reply", exact=True).click()
        native.get_by_label("Message", exact=True).fill("COPY RAMP UPDATE")
        native.get_by_role("button", name="Review transmission").click()
        expect(native.locator("#hccConfirmRoute")).to_contain_text("Hoppie ACARS")
        native.get_by_role("button", name="Close", exact=True).click()
        timeline.nth(0).get_by_role("button").click()
        native.get_by_role("button", name="Mark reviewed").click()
        native.get_by_role("button", name="Save review").click()
        expect(timeline.nth(0)).to_contain_text("Reviewed")
        expect(timeline.nth(0)).to_contain_text("Processed locally")
        assert not errors, f"Unexpected browser errors: {errors!r}"
        assert len(sent) == 3, f"Expected three mock relay sends, got {len(sent)}"
        twin = dict(booking, requested_at=time.time(), ofp=dict(plan, route="TWINX DCT"), dispatch=None, signed=None)
        app.save_booking(twin, "PAC0002", notify=False)
        for pid, bk, lat, lon in (("PAC0001", booking, 37.8, -83.8), ("PAC0002", twin, 48.5, -122.1)):
            app.session(pid).update(remote={"requested_at": bk["requested_at"]}, remote_seen=time.time(),
                                    remote_status={"phase_label": "Cruise", "connected": True,
                                                   "live": {"lat": lat, "lon": lon, "hdg": 135, "alt_ft": 33000},
                                                   "track": [[lat + 1, lon - 1.7], [lat + .8, lon - .25], [lat, lon]]})
        held_live = []
        live_url = "**/api/live?dispatch=1"
        native.route(live_url, lambda request: held_live.append(request))
        with native.expect_request(live_url):
            context.get_by_role("button", name="View flight map").click()
        expect(native.locator("#occLiveDetails")).to_contain_text("PAC0001")
        expect(native.locator("#occLivePosition")).to_contain_text("Looking for the current aircraft position")
        held_live.pop(0).fulfill(response=desktop.request.get("/api/live?dispatch=1"))
        native.unroute(live_url)
        expect(native.locator("#liveList .live-item.sel")).to_have_count(1)
        native.wait_for_function("""Math.abs(S.live.base.map.getCenter().lat - 37.8) < 0.1 &&
                                    Math.abs(S.live.base.map.getCenter().lng + 83.8) < 0.1""")
        expect(native.locator("#liveMap path.occ-planned")).to_have_attribute("stroke-dasharray", "7 6")
        expect(native.locator("#liveMap path.occ-actual")).to_have_attribute("stroke", "#d4111e")
        native.locator('#occLiveDetails [data-occ-layer="actual"]').uncheck()
        expect(native.locator("#liveMap path.occ-actual")).to_have_count(0)
        native.locator('#occLiveDetails [data-occ-layer="actual"]').check()
        native.locator('#occLiveDetails [data-occ-layer="planned"]').uncheck()
        expect(native.locator("#liveMap path.occ-planned")).to_have_count(0)
        native.locator('#occLiveDetails [data-occ-layer="planned"]').check()
        native.locator('#occLiveDetails [data-occ-layer="labels"]').uncheck()
        expect(native.locator("#liveMap .occ-waypoint")).to_have_count(0)
        native.locator('#occLiveDetails [data-occ-layer="labels"]').check()
        if images:
            native.locator("#liveRoot .live-wrap").screenshot(
                path=str(Path(images) / "occ-01b-live-map.png"), animations="disabled")
        native.get_by_role("button", name="Open flight conversation").click()
        expect(native.locator("#hccFlightInfo")).to_contain_text("RAMPX DCT TESTY")
        native.locator("#hccFlightInfo").get_by_role("button", name="View flight map").click()
        native.get_by_role("button", name="Send company message").click()
        expect(native.locator("#hccFlightInfo")).to_contain_text("RAMPX DCT TESTY")
        expect(native.locator('#hccDraft select[name="flight"] option:checked')).to_contain_text("PAC0001")
        expect(native.locator('#hccDraft select[name="flight"]')).to_be_disabled()
        native.get_by_label("Message", exact=True).fill("MAP WORKFLOW PREVIEW")
        native.get_by_role("button", name="Review transmission").click()
        expect(native.locator("#hccConfirmRoute")).to_contain_text("PAC0001")
        native.get_by_role("button", name="Close", exact=True).click()
        assert not errors, f"Unexpected browser errors: {errors!r}"
        assert len(sent) == 3, f"Expected three mock relay sends, got {len(sent)}"
        desktop.close()

        compact, native_phone = sign_in(browser, {"width": 390, "height": 844}, dark=True, view="hoppie")
        native_phone.on("pageerror", lambda error: errors.append(error.stack or str(error)))
        native_phone.locator('#hccFilters select[name="transport"]').select_option("native")
        native_phone.locator("#hccFilters").get_by_role("button", name="Apply").click()
        preview = message_row(native_phone).locator("[data-hcc-preview]")
        expect(preview).to_be_visible()
        assert preview.evaluate("el => el.clientHeight <= 2 * parseFloat(getComputedStyle(el).lineHeight) + 1")
        message_row(native_phone).get_by_role("button").click()
        expect(native_phone.locator("#hccDetail pre")).to_have_text(long_body)
        native_phone.get_by_role("button", name="Open flight conversation").click()
        expect(native_phone.locator("#hccFlightInfo")).to_contain_text("RAMPX DCT TESTY")
        assert native_phone.evaluate("occPath([[53,179],[53,-179]], -179)[0].map(p=>p[1]).join(',')") == "-181,-179"
        mobile_timeline = native_phone.locator("#hccTimeline")
        expect(mobile_timeline.locator('[data-transport="native"]').first).to_have_css("background-color", "rgb(24, 52, 85)")
        expect(mobile_timeline.locator('[data-transport="hoppie"]')).to_have_css("background-color", "rgb(57, 35, 78)")
        assert native_phone.locator("#hccCenter").evaluate("node => node.scrollWidth <= node.clientWidth + 2")
        if images:
            native_phone.set_viewport_size({"width": 390, "height": 1000})
            native_phone.locator("#hccFlightInfo").screenshot(
                path=str(Path(images) / "occ-01b-mobile-context.png"), animations="disabled")
            native_phone.set_viewport_size({"width": 390, "height": 1800})
            screenshot(native_phone, "occ-ux-mobile-conversation.png")
        assert not errors, f"Unexpected mobile browser errors: {errors!r}"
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
