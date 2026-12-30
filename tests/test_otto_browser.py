"""Staff Otto release on both ordinary staging HTTP and a secure browser origin."""
from contextlib import closing
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from threading import Thread
import time
from unittest.mock import patch
from uuid import UUID

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from otto_fixtures import bring_home_offer, dispatch_body, otto_accounts, policy, simbrief_document, stock, submit
from test_ferry_bring_home import insert_job

ROOT = Path(__file__).resolve().parents[1]
expect.set_options(timeout=15000)
PASSWORD = "Synthetic-Otto-Workspace-2026"
DISPATCH = "/api/staff/otto/dispatch"
PACIFIC_ROUTE = (
    "  DCT  DUMEP A461 FISHA DCT 33N142E 4250N16400E 48N179E 54N165W/N0470F390 DCT\n"
    "KATCH R220 NODLE NATES NULUK WANET KALIG NOGAK NERKA NULUK PALAY HURAM DCT "
    "KIPNU J502 KELDO RUMPS GONDO POLAR DCT BESAT MOTLY RUSTS WITTI NOEND GARRS HOBBS DCT  "
)
if len(sys.argv) == 1:
    with tempfile.TemporaryDirectory(prefix="pac-otto-browser-") as temp:
        shutil.copy2(ROOT / "data/runways.json", Path(temp) / "runways.json")
        sys.exit(subprocess.run([sys.executable, __file__, "--isolated"], cwd=ROOT,
                                env=dict(os.environ, PAC_DATA_DIR=temp, PAC_STAGING="1")).returncode)
sys.path.insert(0, str(ROOT))

import app as A
import cargo_revenue
import otto


def sign_in(page, pilot):
    page.goto("/up")
    assert page.evaluate("""async ([pilot_id, password]) => (await fetch('/api/auth/login', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({pilot_id, password})
    })).ok""", [pilot, PASSWORD])


def open_record(page, flight_id, frame):
    with page.expect_response(lambda response: response.url.endswith(f"/api/staff/otto/{flight_id}")) as opened:
        page.get_by_role("row").filter(has_text=frame).get_by_role("button", name="Details").click()
    assert opened.value.ok
    modal = page.locator(".otto-flight-modal")
    expect(modal).to_be_visible()
    return modal, opened.value.json()["release"]


def check_filed_route(modal, filed, *, wraps=False):
    modal.get_by_role("tab", name="Routing", exact=True).click()
    routing = modal.get_by_role("tabpanel", name="Routing")
    route = routing.locator("[data-filed-route]")
    expect(route).to_be_visible()
    assert route.text_content() == filed
    assert route.evaluate("""(element, wraps) => {
      const panel = element.closest('[role=tabpanel]');
      const waypoints = [...element.children];
      const range = document.createRange();
      const wholeTokens = waypoints.every(waypoint => {
        range.selectNodeContents(waypoint);
        return range.getClientRects().length === 1;
      });
      const lines = new Set(waypoints.map(waypoint => Math.round(waypoint.getBoundingClientRect().top)));
      return wholeTokens && element.clientWidth > panel.clientWidth * .9 &&
        element.scrollWidth === element.clientWidth && element.scrollHeight === element.clientHeight &&
        (wraps ? lines.size > 2 : lines.size === 1);
    }""", wraps)
    expect(routing.get_by_text("SimBrief OFP identifier", exact=True)).to_be_visible()
    expect(routing.get_by_text("Generated", exact=True)).to_be_visible()
    expect(routing.get_by_text("Source", exact=True)).to_be_visible()
    expect(routing.get_by_text("Modeled airborne", exact=True)).to_be_visible()
    assert routing.locator("dt").all_text_contents() == [
        "Planning method", "Schedule network", "Modeled airborne", "SimBrief OFP identifier", "Generated", "Source"]
    return routing


def exercise(browser, origin, *, secure, pilot, frame, freight, prior_count):
    aircraft_type = "MD11F" if secure else "B763F"
    context = browser.new_context(base_url=origin, ignore_https_errors=secure)
    try:
        context.add_init_script("localStorage.setItem('pac-consent','1')")
        context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(origin) else route.abort())
        page = context.new_page()
        sign_in(page, pilot)
        assert page.evaluate("isSecureContext") is secure
        assert page.evaluate("typeof crypto.randomUUID") == ("function" if secure else "undefined")
        assert page.evaluate("typeof crypto.getRandomValues") == "function"
        page.goto("/#staff/features")
        expect(page.get_by_role("heading", name="Feature Management")).to_be_visible()
        expect(page.get_by_text("Scheduled flight booking and policy")).to_be_visible()
        if prior_count == 0:
            page.get_by_text("Otto cargo flights", exact=True).click()
            page.get_by_label("Enable Otto dispatch").check()
            page.get_by_label("Maximum committed flights").fill("20")
            page.locator("#staffFeatureOtto").get_by_label("Reason").fill("Synthetic browser verification")
            expect(page.get_by_label("Allow expedited Otto arrivals")).to_have_count(0)
            page.get_by_label("Confirm these policy changes").check()
            page.get_by_role("button", name="Save Otto policy").click()
            expect(page.get_by_text("Otto policy saved.")).to_be_visible()
        else:
            page.get_by_text("Otto cargo flights", exact=True).click()
            expect(page.get_by_role("button", name="Save Otto policy")).to_be_enabled()
        page.goto("/#staff/otto")
        expect(page.get_by_role("button", name="Active Operations")).to_have_attribute("aria-pressed", "true")
        page.get_by_role("button", name="Dispatch Flight").click()
        if secure:
            page.set_viewport_size({"width": 390, "height": 850})
            navigation = page.locator(".staff-menu-toggle")
            expect(navigation).to_be_visible()
            navigation.click()
            expect(page.locator("#staffNav")).to_be_visible()
            assert navigation.bounding_box()["y"] + navigation.bounding_box()["height"] <= page.locator("#staffNav").bounding_box()["y"]
            navigation.click()
        expect(page.get_by_label("Eligible transfer freight")).not_to_be_checked()
        origin_picker = page.get_by_role("combobox", name="Origin airport")
        origin_picker.fill("kcvg")
        expect(origin_picker).to_have_value("KCVG")
        expect(page.get_by_role("option", name=re.compile(r"^KCVG —"))).to_be_visible()
        origin_picker.press("ArrowDown")
        origin_picker.press("Enter")
        page.get_by_role("row").filter(has_text="PAC1001").get_by_role("button", name="Plan Flight").click()
        if secure:
            page.get_by_role("button", name="Back to scheduled flights").click()
            expect(page.get_by_label("Origin airport")).to_have_value("KCVG")
            page.get_by_role("row").filter(has_text="PAC1001").get_by_role("button", name="Plan Flight").click()
        page.locator("select[name=registration]").select_option(frame, timeout=10000)
        registrations = page.locator("select[name=registration] option")
        assert "Scheduled type" in registrations.nth(1).text_content()
        selected = page.locator("select[name=registration] option:checked")
        assert ("Scheduled type" in selected.text_content()) is not secure
        expect(page.get_by_text("Maximum allowable payload")).to_be_visible()
        if not secure:
            expect(page.locator(".otto-cargo-table").get_by_text("overdue", exact=False).first).to_be_visible()
        expect(page.get_by_text("Due in", exact=False).first).to_be_visible()
        for _, _, awb in freight:
            page.get_by_role("checkbox", name=awb, exact=False).check()
        local_times = page.locator("[data-airport-times]")
        expect(local_times).to_contain_text("KCVG · Planned departure")
        expect(local_times).to_contain_text("KLAX · Estimated arrival")
        expect(local_times).to_contain_text("UTC-")
        if secure:
            page.get_by_label("Planning method").select_option("simbrief")
            expect(local_times).to_contain_text("Pending plan")
            doc = simbrief_document(A, "PAC1001", frame, aircraft_type, 20400, int(time.time()))
            page.get_by_text("Manual OFP import", exact=True).click()
            page.get_by_label("SimBrief JSON or XML").fill(json.dumps(doc))
            page.get_by_role("button", name="Validate imported OFP").click()
            expect(page.get_by_text("Validation passed", exact=False)).to_be_visible()
            expect(local_times).not_to_contain_text("Pending plan")
            page.get_by_role("button",name="Save as Preferred Routing").click()
            library_editor = page.get_by_role("dialog",name="Add preferred routing")
            expect(library_editor.get_by_role("combobox",name="Origin",exact=True)).to_have_value("KCVG")
            expect(library_editor.get_by_role("combobox",name="Destination",exact=True)).to_have_value("KLAX")
            expect(library_editor.get_by_label("Flight plan route")).to_have_value("")
            expect(library_editor.get_by_label("All aircraft types")).not_to_be_checked()
            library_editor.get_by_label("Flight plan route").fill("ALPHA J10 CHARL")
            library_editor.get_by_role("button",name="Resolve waypoints").click()
            expect(library_editor.get_by_text("1 expanded airways",exact=False)).to_be_visible()
            library_editor.get_by_role("button",name="Map preview").click()
            expect(library_editor.locator("[data-map-status]")).to_contain_text("nm")
            library_editor.get_by_role("button",name="Save and validate").click()
            expect(library_editor).not_to_be_visible()
            expect(page.locator("[data-create-routing-status]")).to_contain_text("Preferred routing saved")

            expect(page.get_by_text("Validation passed",exact=False)).to_be_visible()
            expect(page.get_by_label("SimBrief JSON or XML")).to_have_value(json.dumps(doc))

        with page.expect_response(lambda response: response.url.endswith(DISPATCH)) as reviewed:
            page.get_by_role("button", name="Review release").click()
        assert reviewed.value.ok, reviewed.value.text()
        assert reviewed.value.json()["payload_lbs"] == 20400
        assert reviewed.value.json()["aircraft"] == aircraft_type
        assert reviewed.value.json()["planning_method"] == ("simbrief" if secure else "estimated")
        review = page.locator("[data-review]")
        expect(review.get_by_text("Commercial freight", exact=True).locator("..")).to_contain_text("20,400 lb")
        expect(review.get_by_text("Departure local", exact=True).locator("..")).to_contain_text("UTC-")
        expect(review.get_by_text("Arrival local", exact=True).locator("..")).to_contain_text("UTC-")
        evidence = os.environ.get("PAC_OTTO_SCREENSHOTS")
        if evidence and not secure:
            page.set_viewport_size({"width":1440, "height":900})
            review.evaluate("element => element.scrollIntoView({block:'start'})")
            page.screenshot(path=Path(evidence) / "dispatch-release.jpg", type="jpeg", quality=82)
        table = page.get_by_role("table", name="Estimated revenue by AWB")
        rows = [table.get_by_role("row").filter(has_text=item[2]) for item in freight]
        if secure:
            expect(rows[0]).to_contain_text("Eligible shipment revenue for this sector")
            expect(rows[1]).to_contain_text("The shipment’s remaining charge is unverified")
            expect(rows[1].get_by_role("cell", name="Unknown", exact=True)).to_be_visible()
            expect(review.get_by_text("Commercial estimate incomplete", exact=False)).to_be_visible()
        else:
            for row in rows:
                expect(row).to_contain_text("Included in the flight-level cost-plus quote")
                expect(row.get_by_role("cell", name="—", exact=True)).to_be_visible()

        with page.expect_response(lambda response: response.url.endswith(DISPATCH)) as committed:
            page.get_by_role("button", name="Confirm Otto dispatch").click()
        response = committed.value
        assert response.ok, response.text()
        flight = response.json()
        packet = response.request.post_data_json
        key = packet["request_key"]
        assert UUID(key).version == 4 and str(UUID(key)) == key
        assert packet["departure"] is None and packet["source_id"] == "PAC1001"
        assert set(packet["cargo_ids"]) == {row[1] for row in freight}
        expect(page.locator("[data-policy]")).to_contain_text(f"{prior_count + 1} / 20 committed")
        expect(page.get_by_role("cell", name=frame, exact=False)).to_be_visible()

        # Replay from the same origin to exercise the same browser session and confirmation.
        # Identical keys preserve one release; an altered digest or missing confirmation is rejected.
        replay = page.evaluate("""async ([path, packet, confirmation]) => {
            const post = (body, headers) => fetch(path, {method:'POST', headers, body:JSON.stringify(body)});
            const basic = {'Content-Type':'application/json'};
            const authorized = {...basic, 'X-Otto-Confirmation':confirmation};
            const valid = await post(packet, authorized);
            const invalidReview = await post({...packet, review:'0'.repeat(64)}, authorized);
            const noConfirmation = await post(packet, basic);
            return [valid.status, await valid.json(), invalidReview.status, noConfirmation.status];
        }""", [DISPATCH, packet, response.request.header_value("X-Otto-Confirmation")])
        assert replay == [200, flight, 409, 403], replay
        with closing(A.db()) as con:
            row = con.execute("SELECT registration,payload_lbs FROM otto_flights WHERE id=?", (flight["id"],)).fetchone()
            assert tuple(row) == (frame, 20400)
            assert con.execute("SELECT COUNT(*) FROM otto_flights").fetchone()[0] == prior_count + 1
            cargo = con.execute("SELECT id FROM cargo_shipments WHERE reserved_booking_key=?",
                                ("OTTO:" + flight["id"],)).fetchall()
            assert {row[0] for row in cargo} == {row[1] for row in freight}
        if secure:
            context.grant_permissions(["clipboard-read", "clipboard-write"], origin=origin)
            modal, released = open_record(page, flight["id"], frame)
            routing = check_filed_route(modal, "DCT FIX0")
            routing.get_by_role("button", name="Copy Route", exact=True).click()
            expect(routing.get_by_role("status")).to_have_text("Route copied.")
            assert page.evaluate("navigator.clipboard.readText()") == released["plan"]["route"] == "DCT FIX0"
            modal.get_by_role("button", name="Save as Preferred Routing").click()
            editor = page.get_by_role("dialog", name="Add preferred routing")
            expect(editor.get_by_text("Use authorized SimBrief OFP data", exact=True)).to_be_visible()
            editor.get_by_role("button", name="Close", exact=True).click()
            modal.get_by_role("button", name="Close", exact=True).click()
            verify_map_and_expedite(page, frame)
        else:
            modal, release = open_record(page, flight["id"], frame)
            assert not (release["plan"] or {}).get("route")
            modal.get_by_role("tab", name="Routing", exact=True).click()
            expect(modal.get_by_text("No filed route was saved for this flight.")).to_be_visible()
            expect(modal.get_by_role("button", name="Copy Route", exact=True)).to_have_count(0)
            modal.get_by_role("button", name="Close", exact=True).click()
        return key
    finally:
        context.close()


def verify_role_visibility(browser, origin, accounts, frame):
    for name, policy_visible, dispatch_visible, expedite_visible in (
        ("site", True, True, True),
        ("dispatcher", False, True, False),
        ("observer_dispatcher", False, True, False),
        ("expeditor", False, False, True),
        ("observer", False, False, False),
        ("pilot", False, False, False),
    ):
        with browser.new_context(base_url=origin) as context:
            context.add_init_script("localStorage.setItem('pac-consent','1')")
            context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(origin) else route.abort())
            page = context.new_page()
            sign_in(page, accounts[name])
            page.goto("/#staff/otto")
            nav = page.locator('nav button[data-view="staff"]')
            if name == "pilot":
                expect(page.locator("#view-home")).to_be_visible()
                expect(nav).to_have_class(re.compile(r"\bauth-hidden\b"))
                expect(page.locator(".otto-workspace")).to_have_count(0)
                continue
            row = page.get_by_role("row").filter(has_text=frame)
            expect(row).to_be_visible()
            expect(nav).not_to_have_class(re.compile(r"\bauth-hidden\b"))
            expect(page.locator('#staffNav [data-st="features"]')).to_have_count(int(policy_visible))
            dispatch = page.get_by_role("button", name="Dispatch Flight")
            if dispatch_visible:
                expect(dispatch).to_be_enabled()
                expect(dispatch).to_be_visible()
            else:
                expect(dispatch).to_be_hidden()
            row.get_by_role("button", name="Details").click()
            expect(page.get_by_role("button", name="Expedite Arrival")).to_have_count(int(expedite_visible))
            expect(page.get_by_role("button", name="Close", exact=True)).to_be_enabled()


def verify_map_and_expedite(page, frame):
    nonce = staff.get("/api/staff/otto").json["confirmation"]
    pacific = stock(A, 1, aircraft="MD11F", now=time.time()) + stock(A, 17, now=time.time())
    for index, reserve in enumerate(pacific):
        body = dispatch_body("PAC7001", reserve)
        doc = simbrief_document(A, "PAC7001", reserve[0], "B77F" if index else "MD11F", 4000, int(time.time()),
                                points=[[33,142],[42.5,164],[48,179],[54,-165]])
        if index == 0:
            doc["general"]["route"] = PACIFIC_ROUTE
        accepted = staff.post("/api/staff/otto/plan", headers={"X-Otto-Confirmation":nonce},
                              json=dict(body, action="import", raw=json.dumps(doc)))
        assert accepted.status_code == 200, accepted.get_json()
        flight_id, _, reviewed = submit(staff, nonce, dict(body, planning_method="simbrief", plan_token=accepted.json["plan_token"]))
        if index == 0:
            assert reviewed["plan"]["route"] == PACIFIC_ROUTE
            pacific_id = flight_id
    assert otto.advance(A.db, A.app.logger) == (19, 0)
    page.set_viewport_size({"width": 1280, "height": 960})
    page.goto("/#live")
    expect(page.locator("#liveCount")).to_have_text("0 human flights · 20 Otto flights")
    expect(page.get_by_label("Automated flights")).to_be_checked()
    expect(page.locator(".live-plane.otto-plane")).to_have_count(20)
    assert page.locator(".otto-plane path").first.get_attribute("fill") == "#252b33"
    assert page.locator(".otto-plane path").first.get_attribute("stroke") == "#fff"
    page.locator("[data-live]").filter(has_text=frame).click()
    expect(page.get_by_text("estimated progress", exact=False)).to_be_visible()
    expect(page.locator(".occ-planned").first).to_be_visible()
    assert page.evaluate("""frame => {
      const f = S.live.automated.find(row => row.reg === frame);
      const plan = S.live.ottoPlans[f.id], fix = plan.points[1];
      const taxi = ottoMapFlight(f, f.out_at+plan.taxi_out/2, plan);
      const waypoint = ottoMapFlight(f, f.out_at+plan.taxi_out+fix[3], plan);
      const noTimes = {...plan, points:plan.points.map(p => [p[0],p[1],p[2],null,p[4]])};
      const fallback = ottoMapFlight(f, f.out_at+plan.taxi_out+plan.airborne_seconds/2, noTimes);
      return taxi.lon === f.origin[1] && Math.abs(waypoint.lon-fix[1]) < .00001 &&
        fallback.lon !== taxi.lon && Number.isFinite(fallback.hdg);
    }""", frame)
    expect(page.get_by_text("Ground speed", exact=True)).to_have_count(0)
    assert page.evaluate("""() => {
      const f = S.live.automated.find(item => item.planning_method === "estimated");
      const first = ottoMapFlight(f, f.out_at), mid = ottoMapFlight(f, (f.out_at+f.in_at)/2);
      const late = ottoMapFlight(f, f.in_at+1000);
      const dateline = greatCirclePoint({lat:65,lon:175}, {lat:65,lon:-175}, .5);
      const close = greatCirclePoint({lat:65,lon:175}, {lat:65.0001,lon:175.0001}, .5);
      const start = performance.now();
      for (let j=0;j<100;j++) for (const flight of S.live.automated)
        ottoMapFlight(flight, (flight.out_at+flight.in_at)/2, S.live.ottoPlans[flight.id]);
      const testMs = performance.now()-start;
      return first.lon !== mid.lon && late.lon === f.destination[1] && late.progress === 1 &&
        Math.abs(Math.abs(dateline[1])-180) < .01 && dateline[0] > 65 &&
        close[0] > 65 && close[0] < 65.0001 && Object.keys(S.live.ottoPlans).length === 19 && testMs < 750;
    }""")
    assert page.evaluate("frame => !Object.values(S.live.parkedGroups || {}).flat().some(r => r.reg === frame)", frame)
    page.get_by_label("Live flights").uncheck()
    expect(page.locator(".live-plane.otto-plane")).to_have_count(20)
    page.get_by_role("button", name="Globe", exact=True).click()
    expect(page.locator(".globe-plane").filter(has=page.locator("path[fill='#252b33']"))).to_have_count(20, timeout=15000)
    page.get_by_label("Automated flights").uncheck()
    expect(page.locator(".globe-plane")).to_have_count(0)
    page.reload()
    expect(page.get_by_label("Automated flights")).not_to_be_checked()
    page.get_by_label("Automated flights").check()
    page.get_by_role("button", name="Flat map", exact=True).click()

    page.goto("/#staff/otto")
    page.set_viewport_size({"width": 1440, "height": 900})
    modal, release = open_record(page, pacific_id, pacific[0][0])
    assert release["plan"]["route"] == PACIFIC_ROUTE and release["range_advisory"]
    routing = check_filed_route(modal, PACIFIC_ROUTE, wraps=True)
    expect(routing.get_by_text("Validated SimBrief OFP in use", exact=False)).to_be_visible()
    clock_lines = modal.locator(".otto-flight-heading .otto-time-facts dd")
    expect(clock_lines).to_have_count(4)
    expect(clock_lines.nth(0)).to_have_text(re.compile(r"\d{4}Z$"))
    expect(clock_lines.nth(1)).to_have_text(re.compile(r"^\d\d:\d\d "))
    with closing(A.db()) as con:
        stored = con.execute("SELECT detail, status FROM otto_flights WHERE id=?", (pacific_id,)).fetchone()
    page.set_viewport_size({"width": 390, "height": 480})
    check_filed_route(modal, PACIFIC_ROUTE, wraps=True)
    assert modal.locator("[data-detail-content]").evaluate("el => {el.scrollTop = el.scrollHeight; return el.scrollTop > 0;}")
    progress = modal.get_by_role("progressbar", name="Modeled flight progress")
    expect(progress).to_be_in_viewport()
    expect(modal.get_by_role("button", name="Close", exact=True)).to_be_in_viewport()
    copy = routing.get_by_role("button", name="Copy Route", exact=True)
    copy.click()
    expect(routing.get_by_role("status")).to_have_text("Route copied.")
    assert page.evaluate("navigator.clipboard.readText()") == PACIFIC_ROUTE
    # Exercise the existing non-secure browser workflow with the legacy Clipboard event.
    page.evaluate("navigator.clipboard.writeText('before fallback copy')")
    page.evaluate("Object.defineProperty(navigator, 'clipboard', {value: undefined, configurable: true})")
    copy.click()
    page.evaluate("delete navigator.clipboard")
    expect(routing.get_by_role("status")).to_have_text("Route copied.")
    assert page.evaluate("navigator.clipboard.readText()") == PACIFIC_ROUTE
    for tab in ("Overview", "Load & Fuel", "Finance", "History"):
        modal.get_by_role("tab", name=tab, exact=True).click()
        expect(modal.get_by_role("tabpanel", name=tab)).to_be_visible()
        expect(progress).to_be_in_viewport()
    modal.get_by_role("button", name="Close", exact=True).click()
    with closing(A.db()) as con:
        assert con.execute("SELECT detail, status FROM otto_flights WHERE id=?", (pacific_id,)).fetchone() == stored
    page.set_viewport_size({"width": 1280, "height": 960})
    page.get_by_role("row").filter(has_text=frame).get_by_role("button", name="Details").click()
    page.get_by_role("button", name="Expedite Arrival", exact=True).click()
    page.get_by_label("Audit reason").fill("Synthetic browser arrival")
    page.get_by_label("Confirm expedite arrival").check()
    page.get_by_role("button", name="Confirm action").click()
    expect(page.get_by_text("Expedited arrival queued for settlement.")).to_be_visible()
    assert otto.advance(A.db, A.app.logger) == (2, 0)
    page.get_by_role("button", name="Flight History").click()
    page.get_by_role("row").filter(has_text=frame).get_by_role("button", name="Details").click()
    page.get_by_role("tab", name="History", exact=True).click()
    expect(page.get_by_text("Synthetic browser arrival", exact=True)).to_be_visible()
    page.get_by_role("button", name="Close", exact=True).click()
    page.goto("/#live")
    expect(page.locator("#liveCount")).to_have_text("0 human flights · 19 Otto flights")
    expect(page.locator(".live-plane.otto-plane")).to_have_count(19)
    page.wait_for_function("""frame => (S.live.parkedGroups?.KLAX || []).some(r => r.reg === frame)""", arg=frame)


def verify_home_board(browser, origin, *, empty=False):
    with browser.new_context(base_url=origin) as context:
        context.add_init_script("localStorage.setItem('pac-consent','1')")
        context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(origin) else route.abort())
        page = context.new_page()
        if not empty:
            page.clock.install()
        page.goto("/#home")
        arrivals = page.locator("#fbArr")
        if empty:
            expect(arrivals.locator("caption")).to_have_text("Arrivals and active flights · 0 displayed · UTC")
            expect(arrivals.get_by_text("No flights to display right now.")).to_be_visible()
            return

        expect(arrivals.locator("caption")).to_have_text("Arrivals and active flights · 19 displayed · UTC")
        enroute = arrivals.get_by_text("EN ROUTE", exact=True)
        expect(enroute).to_have_count(19)
        expect(enroute.first).to_have_css("background-color", "rgb(81, 64, 24)")
        expect(page.locator("#boardFreshness")).to_contain_text("Updated")

        with closing(A.db()) as con:
            latest = con.execute("SELECT MAX(in_at) FROM otto_flights WHERE status='Enroute'").fetchone()[0]
        now = time.time()
        future = datetime.fromtimestamp(latest + 3600, timezone.utc).isoformat()
        frame = stock(A, 1, now=now, origin="KCVG", destination="KLAX", aircraft="B763F")[0]
        token = staff.get("/api/staff/otto").json["confirmation"]
        submit(staff, token, dispatch_body("PAC1001", frame, departure=future))
        assert otto.advance(A.db, A.app.logger, lambda: latest + 1, limit=50) == (38, 0)
        policy(staff, False, 20)

        with page.expect_response(lambda response: response.url.endswith("/api/va/board")) as refreshed:
            page.clock.fast_forward(30000)
        assert refreshed.value.ok
        departures = page.locator("#fbDep")
        expect(departures.get_by_role("row").filter(has_text=datetime.fromisoformat(future).strftime("%H%M"))
               .get_by_text("SCHEDULED", exact=True)).to_be_visible()
        arrived = arrivals.get_by_text("ARRIVED", exact=True)
        expect(arrived).to_have_count(10)
        expect(arrived.first).to_have_css("background-color", "rgb(22, 73, 46)")
        expect(arrivals.locator("caption")).to_have_text("Arrivals and active flights · 10 displayed · UTC")
        expect(arrivals.get_by_text("No flights to display right now.")).to_have_count(0)


def verify_positioning_workspace(browser, origin, pilot):
    policy(staff, True, 20)
    with closing(A.db()) as con, con:
        con.execute("INSERT INTO airframes(reg,type,location,status) VALUES ('OT-POS-MD11','MD11F','YBBN','Available')")
        offer = bring_home_offer(A, con, "OT-POS-MD11")
        insert_job(A.va, con, offer)
    with browser.new_context(base_url=origin) as context:
        context.add_init_script("localStorage.setItem('pac-consent','1')")
        context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(origin) else route.abort())
        page = context.new_page()
        sign_in(page, pilot)
        page.goto("/#staff/otto")
        page.get_by_role("button", name="Dispatch Flight").click()
        expect(page.get_by_label("Dispatch mode")).to_have_value("scheduled")
        page.get_by_label("Dispatch mode").select_option("positioning")
        page.get_by_label("Aircraft", exact=True).select_option("OT-POS-MD11")
        expect(page.get_by_text("YBBN", exact=True)).to_be_visible()
        destination = page.get_by_label("Destination airport")
        for query in ("YBBN", "ybbn", "BNE", "Brisbane", "Brisbane Airport", "YBB"):
            destination.fill(query)
            expect(page.get_by_role("option", name=re.compile(r"^YBBN — .*\(BNE\)$"))).to_be_visible()
        destination.press("ArrowDown")
        destination.press("Enter")
        expect(destination).to_have_value("YBBN")
        destination.fill("not-an-airport")
        page.get_by_role("button", name="Plan positioning route").click()
        expect(destination).to_have_js_property("validationMessage",
                                                "Enter a valid airport code or choose an airport from the results.")
        destination.fill("vhhh")
        expect(destination).to_have_value("VHHH")
        page.get_by_role("button", name="Plan positioning route").click()
        expect(page.get_by_role("heading", name="Positioning itinerary · YBBN → VHHH")).to_be_visible()
        page.get_by_label("Confirm empty positioning with zero cargo").check()
        page.get_by_role("button", name="Review release").click()
        itinerary = page.locator("[data-positioning-review]")
        expect(itinerary.get_by_role("heading", name=re.compile(r"Itinerary totals"))).to_be_visible()
        expect(itinerary.get_by_text("Recorded expenses · legacy basis", exact=True).last).to_be_visible()
        expect(page.get_by_text(f"Confirming this release will withdraw unclaimed ferry {offer['id']}", exact=False)).to_be_visible()
        assert A.va.job_by_id(offer["id"]) == (offer, "open")
        page.get_by_role("button", name="Confirm Otto dispatch and withdraw ferry").click()
        row = page.get_by_role("row").filter(has_text="OT-POS-MD11")
        expect(row.get_by_text("Empty positioning")).to_be_visible()
        assert A.va.job_by_id(offer["id"]) == (offer, "expired")
        expect(row).to_be_visible()
        row.get_by_role("button", name="Details").click()
        page.get_by_role("tab", name="Routing", exact=True).click()
        routing = page.get_by_role("tabpanel", name="Routing")
        expect(routing.get_by_text("Itinerary sector", exact=True).locator("..")).to_contain_text("1 of 2")
        expect(routing.get_by_text("Technical stops", exact=False)).to_be_visible()
        expect(routing.locator(".otto-record-sectors li .otto-time-facts")).to_have_count(2)
        expect(routing.locator(".otto-record-sectors .otto-time-local")).to_have_count(4)
        page.get_by_role("tab", name="Overview", exact=True).click()
        expect(page.get_by_role("tabpanel", name="Overview").get_by_text("No commercial freight is loaded", exact=False)).to_be_visible()
        page.get_by_role("tab", name="Finance", exact=True).click()
        finance = page.get_by_role("tabpanel", name="Finance")
        expect(finance.get_by_text("Empty positioning incurs operating expenses", exact=False)).to_be_visible()
        expect(finance.locator(".otto-finance-primary").get_by_text("$0", exact=True)).to_be_visible()
        expect(finance.get_by_text("Estimated expenses exceed revenue", exact=False)).to_have_count(0)
        expect(finance.get_by_text("Break-even payload", exact=True).locator("..")).to_contain_text("Not applicable")
        page.get_by_role("button", name="Close", exact=True).click()
        page.get_by_role("button", name="Flight History").click()
        page.get_by_text("Advanced filters", exact=True).click()
        history = page.get_by_label("Destination airport")
        history.fill("BNE")
        expect(page.get_by_role("option", name=re.compile(r"^YBBN —"))).to_be_visible()
        history.press("Enter")
        expect(history).to_have_value("YBBN")

        assert otto.advance(A.db, A.app.logger) == (1, 0)
        page.goto("/#home")
        positioned = page.locator("#fbArr").get_by_role("row").filter(has_text="FERRY")
        expect(positioned.get_by_text("EN ROUTE", exact=True)).to_be_visible()
        page.goto("/#live")
        expect(page.locator("#liveList").get_by_text("OTTO — POSITIONING · Enroute", exact=True)).to_be_visible()
        expect(page.locator(".live-plane.otto-plane")).to_have_count(1)
        page.get_by_role("button", name="Globe", exact=True).click()
        expect(page.locator('.globe-plane[aria-label^="Otto positioning"]')).to_have_count(1)


from nav_store import Store
from test_nav_reference import declaration, fixture_files

reference = Store(A.DATA / "navigation")
reference.stage([(fixture_files(A.DATA/"nav-fixture"),declaration())],"PAC0001",0)
reference.change("activate","PAC0001",1,reference.status()["staged"]["id"])
staff = A.app.test_client()
assert staff.post("/api/auth/setup", json={"password": PASSWORD}).status_code == 200
accounts = otto_accounts(A, PASSWORD)
freight = (stock(A, 2, now=time.time(), origin="KCVG", destination="KLAX", aircraft="B763F", weight_lbs=10200)
           + stock(A, 2, now=time.time(), origin="KCVG", destination="KLAX", aircraft="MD11F", weight_lbs=10200))
with closing(A.db()) as con, con:
    for item, deadline in zip(freight, (time.time()-3600, time.time()+3600, time.time()+3600, time.time()+172800)):
        con.execute("UPDATE cargo_movements SET details=? WHERE shipment_id=?",
                    (json.dumps({"deadline":deadline}), item[1]))
    cargo_revenue.record_review(con, freight[3][1], "unresolved", None, "Synthetic unverified freight", "PAC0001")
    assert con.execute("UPDATE airframes SET location='KCVG',status='Available' WHERE reg='N764PC' AND type='B763F'").rowcount == 1
with tempfile.TemporaryDirectory(prefix="pac-otto-tls-") as directory:
    cert, key = Path(directory) / "cert.pem", Path(directory) / "key.pem"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                    "-subj", "/CN=pac-staging.test", "-keyout", str(key), "-out", str(cert)],
                   check=True, capture_output=True)
    http = make_server("127.0.0.1", 0, A.app, threaded=True)
    https = make_server("127.0.0.1", 0, A.app, threaded=True, ssl_context=(str(cert), str(key)))
    for server in (http, https):
        Thread(target=server.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as p:
            chromium_args = ["--host-resolver-rules=MAP pac-staging.test 127.0.0.1",
                             "--no-proxy-server", "--enable-unsafe-swiftshader"]
            browser = p.chromium.launch(args=chromium_args)
            insecure_origin = f"http://pac-staging.test:{http.server_port}"
            verify_home_board(browser, insecure_origin, empty=True)
            first = exercise(browser, insecure_origin, secure=False, pilot=accounts["site_observer"],
                             frame="N764PC", freight=freight[:2], prior_count=0)
            assert otto.advance(A.db, A.app.logger) == (1, 0)
            verify_role_visibility(browser, insecure_origin, accounts, "N764PC")
            assert staff.post("/api/settings", json={"volumetric_loading": True}).status_code == 200
            second = exercise(browser, f"https://pac-staging.test:{https.server_port}",
                              secure=True, pilot=accounts["ceo"], frame=freight[2][0],
                              freight=freight[2:], prior_count=1)
            assert first != second
            verify_home_board(browser, insecure_origin)
            browser.close()
            # Start fresh after the prior contexts have exercised WebGL and the home board clock.
            browser = p.chromium.launch(args=chromium_args)
            with patch.dict(A.FLEET["MD11F"], usable_fuel_lbs=150_000):
                verify_positioning_workspace(browser, insecure_origin, accounts["site_observer"])
            browser.close()
    finally:
        for server in (http, https):
            server.shutdown()
print("Otto role visibility, HTTP and HTTPS dispatch, map, expedited arrival and public homepage refresh")
