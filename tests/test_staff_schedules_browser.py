"""Exercise the Staff schedule editor, publication, CSV, timetable and Observer in Chromium."""
from staff_navigation import open_staff_page

from contextlib import closing
from datetime import timedelta, timezone, datetime
from pathlib import Path
from threading import Thread
import os
import re
import shutil
import sys
import tempfile

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
PASSWORD = "Browser-Scheduling-123"
UUID4 = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}")


def choose_type(editor, code):
    editor.get_by_role("checkbox", name=re.compile("^" + code + " ·")).check()


def choose_customer(editor):
    editor.get_by_label("Find registered customer").fill("DHL")
    customer = editor.get_by_label("Registered customer (optional)")
    expect(customer.locator("option", has_text="DHL Global Forwarding")).to_have_count(1)
    customer.select_option("charter:dhl")


def check_problem_reports(page):
    page.evaluate("show('reports')")
    report = page.locator("#problemForm")
    tokens = []
    for attempt in range(2):
        report.get_by_label("What happened?").fill(f"Synthetic browser report {attempt}")
        report.get_by_label("What were you trying to do?").fill("Verify the request token on this origin.")
        with page.expect_response(lambda response: response.request.method == "POST"
                                  and response.url.endswith("/api/problem-reports")) as sent:
            report.get_by_role("button", name="Send report").click()
        response = sent.value
        assert response.ok, response.text()
        expect(page.locator("#problemResult")).to_contain_text("received")
        tokens.append(response.request.post_data_json["token"])
    assert all(UUID4.fullmatch(token) for token in tokens) and tokens[0] != tokens[1]


def check_lan_http(browser, origin):
    context = browser.new_context(base_url=origin)
    try:
        context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(origin) else route.abort())
        page = context.new_page()
        page.goto("/")
        assert page.evaluate("!isSecureContext && typeof crypto.randomUUID === 'undefined'")
        assert page.evaluate("""async password => (await fetch('/api/auth/login', {
            method: 'POST', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({pilot_id: 'PAC0001', password})
        })).ok""", PASSWORD)
        page.goto("/#staff")
        page.reload()
        page.locator("#consentOk").click()
        open_staff_page(page, "schedules")
        page.get_by_role("button", name="New outbound and return").click()
        assert "crypto.randomUUID" not in page.locator("#toast").text_content(), page.locator("#toast").text_content()
        dialog = page.locator(".soc-workpanel")
        expect(dialog.get_by_role("heading", name="New outbound and return")).to_be_visible()
        dialog.get_by_label("Service pair name").fill("LAN HTTP pair")
        dialog.get_by_label("Operating namespace").fill("LAN")
        dialog.get_by_role("checkbox", name="Use UTC times", exact=False).check()
        dialog.get_by_role("button", name="Daily", exact=True).click()
        outbound = dialog.locator('[data-pair-side="out"]')
        inbound = dialog.locator('[data-pair-side="back"]')
        outbound.get_by_label("Origin ICAO").fill("KCVG")
        outbound.get_by_label("Destination ICAO").fill("KMIA")
        outbound.get_by_label("Departure time").fill("10:00")
        inbound.get_by_label("Departure time").fill("15:00")
        choose_type(outbound, "B738F")
        outbound.get_by_label("Flight number").fill("161")
        inbound.get_by_label("Flight number").fill("162")
        for sector in (outbound, inbound):
            expect(sector.get_by_label("Block time (HH:MM)")).to_have_value(re.compile(r"\d{2}:\d{2}"))
            expect(sector.get_by_label("Departure time · UTC")).to_be_visible()
        with page.expect_response(lambda response: response.url.endswith("/api/staff/schedules/pair")) as saved:
            dialog.get_by_role("button", name="Create draft pair").click()
        response = saved.value
        assert response.status == 201, response.text()
        packet = response.request.post_data_json
        assert UUID4.fullmatch(packet["request_id"])
        created = response.json()["drafts"]
        assert len(created) == 2 and created[0]["id"] != created[1]["id"]
        replay = page.evaluate("""async ([packet, csrf]) => (await fetch('/api/staff/schedules/pair', {
            method: 'POST', headers: {'Content-Type': 'application/json', 'X-Schedule-CSRF': csrf},
            body: JSON.stringify(packet)
        })).json()""", [packet, response.request.header_value("X-Schedule-CSRF")])
        assert replay["drafts"] == created
        expect(page.get_by_role("row").filter(has_text="LAN HTTP pair")).to_have_count(2)
        check_problem_reports(page)
    finally:
        context.close()


def exercise(app):
    import auth
    import company
    import schedule_csv
    from schedule_calendar import catalogue_zones, INITIAL_ZONES

    server = make_server("127.0.0.1", 0, app.app, threaded=True)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(args=["--host-resolver-rules=MAP pac-staging.test 127.0.0.1"])
            staff = browser.new_context(base_url=base, viewport={"width": 1365, "height": 950})
            staff.route("**/*", lambda route: route.continue_() if route.request.url.startswith(base) else route.abort())
            assert staff.request.post("/api/auth/setup", data={"password": PASSWORD}).ok
            check_lan_http(browser, f"http://pac-staging.test:{server.server_port}")
            with closing(app.db()) as con, con:
                con.execute("INSERT INTO pilots(id,name,status) VALUES('PAC0097','SOC Observer','Active')")
                company.assign(con, "PAC0097", "staff_observer")
                con.execute("INSERT INTO acmi_customers(id,code,name) VALUES ('synthetic','SYN','Synthetic Parcel')")
                con.execute("""INSERT INTO acmi_contracts(id,customer_id,name,starts_at,ends_at,base)
                               VALUES ('synthetic-agreement','synthetic','Night Parcel Lift',100,200,'KCVG')""")
            auth._set_password("PAC0097", PASSWORD)
            page = staff.new_page()
            errors = []
            page.on("pageerror", lambda error: errors.append(error.stack or str(error)))
            page.goto("/#staff")
            assert page.evaluate("isSecureContext && typeof crypto.randomUUID === 'function'")
            page.locator("#consentOk").click()
            open_staff_page(page, "schedules")
            pane = page.locator("#staffBody")
            expect(pane.get_by_role("heading", name="Scheduled Operations Center")).to_be_visible()

            today = datetime.now(timezone.utc).date()
            start = today + timedelta(days=7)
            end = start + timedelta(days=6)
            weekday = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"][start.weekday()]
            pane.get_by_role("button", name="New schedule").click()
            dlg = page.locator(".soc-workpanel")
            expect(dlg.get_by_label("Aircraft assignment")).to_have_value("flexible")
            expect(dlg.get_by_label("Service validity")).to_have_value("indefinite")
            expect(dlg.get_by_label("Season ends")).not_to_be_visible()
            dlg.get_by_label("Service validity").select_option("once")
            expect(dlg.get_by_role("button", name="Daily", exact=True)).not_to_be_visible()
            dlg.get_by_label("Service validity").select_option("seasonal")
            dlg.get_by_label("Service name").fill("Browser night freight")
            dlg.get_by_text("Commercial association", exact=True).click()
            dlg.get_by_label("Ordinary planning label").fill("Synthetic Parcel")
            expect(dlg.get_by_label("Registered customer (optional)")).to_have_value("")
            dlg.get_by_label("Find registered customer").fill("SYN")
            registered = dlg.get_by_label("Registered customer (optional)")
            expect(registered.locator("option", has_text="Synthetic Parcel · SYN")).to_have_count(1)
            registered.select_option("acmi:synthetic")
            suggestions = dlg.locator("datalist option[value='synthetic-agreement']")
            expect(suggestions).to_have_text("Night Parcel Lift · draft")
            dlg.get_by_label("Contract ID (optional)").fill("synthetic-agreement")
            expect(dlg.get_by_label("Aircraft assignment")).to_have_value("restricted")
            # Continue the ordinary publication workflow with planning metadata.
            dlg.get_by_label("Contract ID (optional)").clear()
            registered.select_option("")
            dlg.get_by_label("Ordinary planning label").fill("Browser planning label")
            dlg.get_by_text("Commercial association", exact=True).click()
            dlg.get_by_label("Operating namespace").fill("BROWSER")
            dlg.get_by_label("Service starts").fill(start.isoformat())
            dlg.get_by_label("Season ends").fill(end.isoformat())
            dlg.get_by_role("button", name="Daily", exact=True).click()
            dlg.get_by_label("Common flight number").fill("161")
            dlg.get_by_role("button", name="Apply to days").click()
            expect(dlg.get_by_role("button", name="Daily", exact=True)).to_have_attribute("aria-pressed", "true")
            dlg.get_by_label("Origin ICAO").fill("KCVG")
            dlg.get_by_label("Destination ICAO").fill("KMIA")
            dlg.get_by_label("Departure time").fill("23:30")
            dlg.get_by_label("Origin ICAO").fill("KIAD")
            dlg.get_by_label("Departure time").focus()
            expect(dlg.get_by_label("Departure time · America/New_York")).to_be_visible()
            dlg.get_by_label("Origin ICAO").fill("KCVG")
            dlg.get_by_label("Departure time").focus()
            choose_type(dlg, "B738F")
            block = dlg.get_by_label("Block time (HH:MM)")
            automatic = dlg.get_by_role("checkbox",name="Use estimated block time")
            expect(automatic).to_be_checked()
            expect(block).to_have_value(re.compile(r"\d{2}:\d{2}"))
            block.fill("02:75")
            expect(automatic).not_to_be_checked()
            assert not block.evaluate("el => el.checkValidity()")
            block.fill("24:00")
            assert block.evaluate("el => el.checkValidity()")
            dlg.get_by_label("Destination ICAO").fill("KEWR")
            dlg.get_by_label("Departure time").focus()
            expect(block).to_have_value("24:00")
            # Hold one legitimate response and return it after the route changes.
            stale_estimate = re.compile(r"kind=estimate&origin=KCVG&destination=KEWR")
            delayed = []
            page.route(stale_estimate, lambda request: delayed.append(request))
            with page.expect_request(stale_estimate):
                automatic.check()
            dlg.get_by_label("Destination ICAO").fill("KMIA")
            dlg.get_by_label("Departure time").focus()
            expect(block).to_have_value(re.compile(r"\d{2}:\d{2}"))
            expected = block.input_value()
            assert delayed, "Expected the previous block estimate request to be pending"
            for held in delayed:
                held.fulfill(json={"estimate":{"minutes":900,"source":"Stale test response"}})
            page.unroute(stale_estimate)
            page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
            expect(block).to_have_value(expected)
            block.fill("02:36")
            clock = dlg.get_by_role("checkbox",name="Use UTC times",exact=False)
            clock.press("Space")
            modal = page.get_by_role("dialog",name="Change departure clock basis")
            expect(modal.get_by_label("Change method")).to_have_value("convert")
            modal.get_by_role("button",name="Cancel").click()
            expect(clock).not_to_be_checked()
            expect(dlg.get_by_label("Departure time")).to_have_value("23:30")
            for is_utc in (True, False):
                clock.press("Space")
                modal.get_by_label("Change method").select_option("reinterpret")
                modal.get_by_role("button",name="Apply clock basis").click()
                expect(clock).to_be_checked(checked=is_utc)
                expect(dlg.get_by_label("Departure time")).to_have_value("23:30")
            assert dlg.evaluate("el => getComputedStyle(el).overflowY") == "visible"
            dlg.get_by_placeholder("Code or name").fill("777")
            expect(dlg.get_by_role("checkbox", name=re.compile("^B738F ·"))).to_be_checked()
            dlg.get_by_placeholder("Code or name").clear()
            dlg.get_by_text("Exceptions and suspensions", exact=True).click()
            dlg.get_by_role("button",name="Add date exception").click()
            expect(dlg.get_by_label("On this date")).to_be_visible()
            expect(dlg.get_by_label("Override departure")).not_to_be_visible()
            dlg.get_by_label("On this date").select_option("retime")
            expect(dlg.get_by_label("Override departure")).to_be_visible()
            expect(dlg.get_by_label("Repeated local time")).not_to_be_visible()
            dlg.get_by_role("button",name="Remove exception").click()
            page.get_by_role("dialog",name="Remove date exception").get_by_role("button",name="Remove exception").click()
            expect(dlg.get_by_label("On this date")).to_have_count(0)
            dlg.get_by_text("Exceptions and suspensions", exact=True).click()
            expect(block).to_have_value("02:36")
            dlg.get_by_role("button", name="Save draft").click()
            expect(dlg.get_by_role("heading", name="Browser night freight")).to_be_visible()
            dlg.get_by_role("button", name="Validate draft").click()
            expect(dlg.get_by_role("status")).to_contain_text("7 projected sectors")
            dlg.get_by_role("button", name="Preview publication").click()
            expect(dlg.locator("[data-soc-preview]").get_by_role("status")).to_contain_text("7 additions")
            screenshots = os.environ.get("PAC_SOC_SCREENSHOTS")
            if screenshots:
                out = Path(screenshots)
                out.mkdir(parents=True,exist_ok=True)
                dlg.evaluate("el => el.scrollTop = 0")
                page.evaluate("window.scrollTo(0,0)")
                page.screenshot(path=str(out/"schedule-workstation.png"),animations="disabled")
                page.set_viewport_size({"width":800,"height":980})
                assert pane.evaluate("el => el.scrollWidth <= el.clientWidth + 1")
                page.evaluate("document.documentElement.dataset.theme = 'dark'")
                dlg.scroll_into_view_if_needed()
                page.screenshot(path=str(out/"schedule-narrow.png"),animations="disabled")
                page.evaluate("document.documentElement.dataset.theme = 'light'")
                page.set_viewport_size({"width":1365,"height":950})
            dlg.get_by_role("button", name="Publish timetable", exact=True).click()
            expect(dlg).not_to_be_visible()
            row = pane.get_by_role("row").filter(has_text="Browser night freight")
            expect(row.get_by_text("published", exact=True)).to_be_visible()
            row.get_by_role("button", name="Inspect").click()
            expect(dlg.get_by_role("heading", name="Revision history")).to_be_visible()
            dlg.get_by_role("button", name="View in timetable").click()
            expect(pane.get_by_text("BROWSER161", exact=True).first).to_be_visible()
            pane.get_by_role("button", name="Recurring timetable").click()
            expect(pane.get_by_text("BROWSER161 · Daily", exact=True)).to_be_visible()
            pane.get_by_role("button", name="Dated timetable").click()
            details = pane.get_by_role("button",name=re.compile("Details for BROWSER161"))
            details.first.click()
            expect(dlg.get_by_text("Instance ID")).to_be_visible()
            expect(dlg.get_by_text("America/New_York", exact=False).first).to_be_visible()
            instance_id = dlg.locator(".soc-dialog-body").get_by_text("Instance ID").locator("..").inner_text()
            dlg.get_by_role("button", name="Close").click()
            expect(details.first).to_be_focused()
            details.last.click()
            expect(dlg.get_by_text("Instance ID").locator("..")).not_to_have_text(instance_id)
            dlg.get_by_role("button", name="Close").click()

            pane.get_by_role("button", name="Schedules", exact=True).click()
            row.get_by_role("button", name="Edit", exact=True).click()
            expect(dlg.get_by_label("Block time (HH:MM)")).to_have_value("02:36")
            expect(dlg.get_by_role("checkbox", name="Use estimated block time")).not_to_be_checked()
            dlg.get_by_label("Departure time").fill("22:30")
            dlg.get_by_role("button", name="Save draft").click()
            expect(row.get_by_text("release retained", exact=False)).to_be_visible()
            dlg.get_by_role("button", name="Close").click()
            row.get_by_text("More", exact=True).click()
            row.get_by_role("button", name="Discard", exact=True).click()
            confirmation = page.get_by_role("dialog", name="Discard unpublished drafts")
            expect(confirmation.get_by_text("published revision retained", exact=False)).to_be_visible()
            confirmation.get_by_role("button", name="Confirm discard").click()
            expect(row.get_by_text("published", exact=True)).to_be_visible()
            row.get_by_role("button", name="Inspect").click()
            dlg.get_by_role("button", name="View in timetable").click()
            details.first.click()
            expect(dlg.get_by_text("Instance ID").locator("..")).to_have_text(instance_id)
            dlg.get_by_role("button", name="Close").click()

            pane.get_by_role("button", name="Import and export").click()
            expect(pane.get_by_role("heading", name="Import and export")).to_be_visible()
            src = dict(name="Imported freight", namespace="BROWSER", customer="", basis="utc", start=start.isoformat(),
                       end=end.isoformat(), numbers={str(start.weekday()): 162}, exceptions=[], suspensions=[],
                       legs=[dict(origin="KCVG", destination="KMIA", route="", departure="17:05", offset=0,
                                  block=120, turn=0, types=["B738F"], divisions=[])])
            valid = schedule_csv.write([("imported", src)])
            pane.get_by_label("CSV contents").fill(valid.replace("B738F", "MISSING"))
            pane.get_by_role("button", name="Dry run", exact=True).click()
            expect(pane.get_by_text("unknown aircraft type", exact=False)).to_be_visible()
            expect(pane.get_by_role("button", name="Import drafts")).to_have_count(0)
            conflicting = schedule_csv.write([("conflict", dict(src, numbers={str(start.weekday()): 161}))])
            pane.get_by_label("CSV contents").fill(conflicting)
            pane.get_by_role("button", name="Dry run", exact=True).click()
            expect(pane.get_by_role("status")).to_contain_text("1 Conflicting")
            expect(pane.get_by_role("button", name="Import drafts")).to_have_count(0)
            pane.get_by_label("CSV contents").fill(valid)
            pane.get_by_role("button", name="Dry run", exact=True).click()
            pane.get_by_role("button", name="Import drafts").click()
            expect(pane.get_by_role("status")).to_contain_text("1 Created")
            pane.get_by_role("button", name="Dry run", exact=True).click()
            expect(pane.get_by_role("status")).to_contain_text("1 Unchanged")
            if screenshots:
                page.screenshot(path=str(out/"import-preview.png"),full_page=True,animations="disabled")
            pane.get_by_role("button", name="Import drafts").click()
            expect(pane.get_by_role("status")).to_contain_text("0 Created")
            pane.get_by_role("button", name="Schedules", exact=True).click()
            imported = pane.get_by_role("row").filter(has_text="Imported freight")
            page.set_viewport_size({"width":800,"height":980})
            imported.get_by_text("More", exact=True).click()
            discard_button = imported.get_by_role("button", name="Discard", exact=True)
            discard_button.scroll_into_view_if_needed()
            schedule_table = pane.locator(".soc-schedule-table")
            metrics = "el => [el.clientWidth, el.scrollLeft, window.scrollY]"
            position = schedule_table.evaluate(metrics)
            discard_button.click()
            expect(confirmation.get_by_role("button",name="Cancel")).to_be_focused()
            assert schedule_table.evaluate(metrics) == position
            if screenshots:
                page.screenshot(path=str(out/"final-discard-dialog.png"),animations="disabled")
            page.keyboard.press("Escape")
            expect(confirmation).to_have_count(0)
            expect(discard_button).to_be_focused()
            assert schedule_table.evaluate(metrics) == position
            expect(imported).to_be_visible()
            imported.get_by_role("button", name="Discard", exact=True).click()
            confirmation.get_by_role("button", name="Confirm discard").click()
            expect(imported).to_have_count(0)
            page.set_viewport_size({"width":1365,"height":950})
            pane.get_by_role("button", name="Rotations", exact=True).click()
            pane.get_by_role("button", name="New rotation").click()
            expect(dlg.get_by_label("Schedule sector", exact=True).first).to_contain_text("Browser night freight")
            dlg.get_by_role("button", name="Close").click()

            pane.get_by_role("button", name="Scheduling policy").click()
            airport = pane.get_by_label("Airport",exact=True)
            airport.fill("IAD")
            airport.press("Tab")
            expect(airport).to_have_value("KIAD")
            expect(pane.get_by_label("IANA time zone")).to_have_value("America/New_York")
            expect(pane.get_by_text("Offline airport catalogue",exact=True)).to_be_visible()
            expect(pane.get_by_role("button",name="Save override")).to_be_disabled()
            pane.get_by_role("button",name="Correct zone").click()
            pane.get_by_label("IANA time zone").fill("Etc/UTC")
            pane.get_by_role("button",name="Save override").click()
            expect(pane.get_by_label("Airport",exact=True)).to_have_value("")
            airport.fill("KIAD")
            airport.press("Tab")
            expect(pane.get_by_label("IANA time zone")).to_have_value("Etc/UTC")
            expect(pane.get_by_text("Stored override",exact=True)).to_be_visible()
            pane.get_by_role("button",name="Clear",exact=True).click()
            expect(airport).to_have_value("")
            unresolved = next(code for code in app.AIRPORTS if len(code)==4 and code not in catalogue_zones() and code not in INITIAL_ZONES)
            airport.fill(unresolved)
            airport.press("Tab")
            expect(pane.get_by_text("Airport clock unresolved.",exact=True)).to_be_visible()
            expect(pane.get_by_label("IANA time zone")).to_have_value("")
            pane.get_by_role("button",name="Clear",exact=True).click()
            pane.get_by_label("Operating namespace").fill("PAIR")
            pane.get_by_label("First number").fill("200")
            pane.get_by_label("Last number").fill("299")
            pane.get_by_role("button", name="Save number block").click()
            expect(pane.get_by_text("200–299", exact=True)).to_be_visible()
            pane.get_by_role("button", name="Schedules", exact=True).click()
            pane.get_by_role("button", name="New outbound and return").click()
            dlg.get_by_label("Service pair name").fill("Anchorage return plan")
            dlg.get_by_label("Operating namespace").fill("PAIR")
            dlg.get_by_text("Commercial association", exact=True).click()
            choose_customer(dlg)
            dlg.get_by_label("Contract ID (optional)").fill("acmi-browser-pair")
            dlg.get_by_role("button", name="Weekdays", exact=True).click()
            outbound = dlg.locator('[data-pair-side="out"]')
            inbound = dlg.locator('[data-pair-side="back"]')
            outbound.get_by_label("Origin ICAO").fill("KCVG")
            outbound.get_by_label("Destination ICAO").fill("PANC")
            outbound.get_by_label("Departure time").fill("08:00")
            outbound.get_by_label("Block time (HH:MM)").fill("07:00")
            inbound.get_by_label("Block time (HH:MM)").fill("06:50")
            choose_type(outbound, "B77F")
            expect(outbound.get_by_label("Legacy route").locator("option").last).to_contain_text("KCVG–PANC")
            expect(inbound.get_by_label("Legacy route").locator("option").last).to_contain_text("PANC–KCVG")
            dlg.get_by_role("button", name="Suggest numbers").click()
            dlg.get_by_role("button", name="Use suggested numbers").click()
            dlg.get_by_role("button", name="Suggest return time").click()
            dlg.get_by_role("button", name="Use return suggestion").click()
            dlg.get_by_role("button", name="Review pair").click()
            expect(dlg.get_by_text("Destination turn", exact=True)).to_be_visible()
            expect(dlg.get_by_text("120 min", exact=True).first).to_be_visible()
            dlg.get_by_label("Prepare a planned aircraft rotation").check()
            with page.expect_response(lambda response: response.url.endswith("/api/staff/schedules/pair")) as saved:
                dlg.get_by_role("button", name="Create draft pair").click()
            assert saved.value.status == 201, saved.value.text()
            assert UUID4.fullmatch(saved.value.request.post_data_json["request_id"])
            assert [saved.value.request.post_data_json[key]["legs"][0]["block"] for key in ("outbound","inbound")] == [420,410]
            outbound_row = pane.get_by_role("row").filter(has_text="Anchorage return plan · Outbound")
            return_row = pane.get_by_role("row").filter(has_text="Anchorage return plan · Return")
            expect(outbound_row).to_be_visible()
            for row in (outbound_row, return_row):
                row.get_by_role("button", name="Edit", exact=True).click()
                expect(dlg.get_by_label("Contract ID (optional)")).to_have_value("acmi-browser-pair")
                expect(dlg.get_by_label("Registered customer (optional)")).to_have_value("charter:dhl")
                dlg.get_by_role("button", name="Close").click()
            outbound_row.get_by_role("checkbox").check()
            return_row.get_by_role("checkbox").check()
            pane.get_by_role("button", name="Plan rotation").click()
            expect(dlg.get_by_text("Draft services are included.", exact=False)).to_be_visible()
            expect(dlg.get_by_label("Schedule sector").first).to_contain_text("Anchorage return plan")
            dlg.get_by_role("button", name="Close").click()
            pane.get_by_role("button", name="Preview selected drafts").click()
            dlg.get_by_role("button", name="Preview changes").click()
            dlg.get_by_role("button", name="Publish timetable").click()
            expect(outbound_row.get_by_text("published", exact=True)).to_be_visible()
            pane.get_by_role("button", name="Rotations", exact=True).click()
            plan_row = pane.get_by_role("row").filter(has_text="paired rotation")
            expect(plan_row.get_by_text("Needs review", exact=True)).to_be_visible()
            plan_row.get_by_role("button",name="Inspect plan").click()
            expect(dlg.get_by_text("Block hours / day", exact=True)).to_be_visible()
            timeline_day = dlg.get_by_label("Timeline date")
            first_day = timeline_day.input_value()
            expect(timeline_day.locator("option")).to_have_count(7)
            dlg.get_by_role("button",name="Next dates").click()
            expect(timeline_day).not_to_have_value(first_day)
            dlg.get_by_role("button",name="Previous dates").click()
            expect(timeline_day).to_have_value(first_day)
            dlg.get_by_label("Minimum ground minutes").last.fill("121")
            dlg.get_by_role("button", name="Validate rotation").click()
            expect(dlg.get_by_text("120 ground minutes", exact=False)).to_be_visible()
            dlg.get_by_label("Minimum ground minutes").last.fill("120")
            dlg.get_by_role("button", name="Validate rotation").click()
            expect(dlg.get_by_text("120 ground minutes", exact=False)).to_have_count(0)
            if screenshots:
                dlg.get_by_text("Block hours / day", exact=True).scroll_into_view_if_needed()
                page.screenshot(path=str(out/"rotation-plan.png"),animations="disabled")
            dlg.get_by_role("button", name="Save rotation").click()

            pane.get_by_role("button", name="Schedules", exact=True).click()
            pane.get_by_role("button", name="From existing routes").click()
            dlg.get_by_label("Find existing routes").fill("PAC1022")
            dlg.get_by_role("button", name="Find routes").click()
            dlg.get_by_label("PAC1022", exact=True).check()
            dlg.get_by_label("Find existing routes").fill("PAC1023")
            dlg.get_by_role("button", name="Find routes").click()
            dlg.get_by_label("PAC1023", exact=True).check()
            dlg.get_by_text("Commercial association", exact=True).click()
            choose_customer(dlg)
            dlg.get_by_label("Contract ID (optional)").fill("acmi-browser-convert")
            dlg.get_by_role("button", name="Preview drafts").click()
            expect(dlg.get_by_text("Departure time required", exact=False)).to_have_count(2)
            dlg.get_by_role("button", name="Create this draft group").click()
            expect(pane.get_by_text("Timing needed", exact=True)).to_have_count(2)
            convert = pane.get_by_role("row").filter(has_text="Timing needed")
            convert.first.get_by_role("button", name="Edit", exact=True).click()
            expect(dlg.get_by_label("Contract ID (optional)")).to_have_value("acmi-browser-convert")
            dlg.get_by_role("button", name="Close").click()
            for index in range(2):
                convert.nth(index).get_by_role("checkbox").check()
            pane.get_by_role("button",name="Discard drafts").click()
            expect(confirmation.get_by_text("Discard 2 selected drafts?", exact=True)).to_be_visible()
            confirmation.get_by_role("button",name="Confirm discard").click()
            expect(convert).to_have_count(0)

            # Materialize a through-flight whose sectors span two timetable pages.
            api_root = "/api/staff/schedules"
            csrf = staff.request.get(api_root + "/workspace").json()["csrf"]
            headers = {"X-Schedule-CSRF": csrf}
            paging_start = today + timedelta(days=1)
            paging_end = paging_start + timedelta(days=27)
            terms = dict(name="Paged through-flight",namespace="PAGING",basis="utc",
                         start=paging_start.isoformat(),end=paging_end.isoformat(),
                         numbers={str(day):171 for day in range(7)},legs=[
                             dict(origin=origin,destination=dest,departure=clock,block=120,types=["B738F"])
                             for origin,dest,clock in (("KCVG","KORD","04:00"),("KORD","KMIA","09:00"),("KMIA","KCVG","14:00"))])
            response = staff.request.post(api_root+"/drafts",data={"terms":terms},headers=headers)
            assert response.ok, response.text()
            publish = dict(selection=[response.json()],action="publish",effective=paging_start.isoformat())
            response = staff.request.post(api_root+"/publication-preview",data=publish,headers=headers)
            assert response.ok and response.json()["token"], response.text()
            publish["token"] = response.json()["token"]
            assert staff.request.post(api_root+"/publish",data=publish,headers=headers).ok
            pane.get_by_role("button",name="Timetable",exact=True).click()
            all_services=pane.get_by_role("button",name="All services")
            expect(all_services).to_be_visible()
            all_services.click()
            expect(all_services).to_have_count(0)
            pane.get_by_label("From (UTC date)").fill(paging_start.isoformat())
            pane.get_by_label("Through (UTC date)").fill(paging_end.isoformat())
            pane.get_by_label("Flight number",exact=True).fill("PAGING171")
            pane.get_by_role("button",name="Apply filters").click()
            next_page=pane.get_by_role("button",name="Next page")
            next_page.click()
            expect(pane.get_by_role("button",name="First page")).to_be_visible()
            on_second_page=pane.get_by_role("button",name=re.compile("Details for PAGING171.*sector 3")).first
            occurrence=on_second_page.get_attribute("data-sector-id")
            on_second_page.click()
            expect(dlg.get_by_text("Instance ID").locator("..")).to_contain_text(occurrence)
            dlg.get_by_role("button",name="Close").click()
            expect(on_second_page).to_be_focused()
            expect(pane.get_by_label("Flight number",exact=True)).to_have_value("PAGING171")
            expect(pane.get_by_role("button",name="First page")).to_be_visible()

            observer = browser.new_context(base_url=base, viewport={"width": 390, "height": 844})
            observer.route("**/*", lambda route: route.continue_() if route.request.url.startswith(base) else route.abort())
            assert observer.request.post("/api/auth/login", data={"pilot_id": "PAC0097", "password": PASSWORD}).ok
            read = observer.new_page()
            read.on("pageerror", lambda error: errors.append(error.stack or str(error)))
            read.goto("/#staff")
            read.locator("#consentOk").click()
            open_staff_page(read, "schedules")
            observer_pane = read.locator("#staffBody")
            expect(observer_pane.get_by_text("Browser night freight", exact=True)).to_be_visible()
            expect(observer_pane.get_by_text("Imported freight", exact=True)).to_have_count(0)
            expect(observer_pane.get_by_role("button", name="New schedule")).to_have_count(0)
            expect(observer_pane.get_by_role("button", name="Import and export")).to_have_count(0)
            observer_pane.get_by_label("Search", exact=True).fill("Browser night")
            observer_pane.get_by_role("button", name="Apply filters").focus()
            read.keyboard.press("Enter")
            expect(observer_pane.get_by_text("Browser night freight", exact=True)).to_be_visible()
            assert observer_pane.evaluate("el => el.scrollWidth <= el.clientWidth + 1")
            check_problem_reports(page)
            assert not errors, errors
            browser.close()
    finally:
        server.shutdown()
        thread.join()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="pac-soc-browser-") as folder:
        os.environ.update(PAC_DATA_DIR=folder, PAC_STAGING="1")
        shutil.copy2(ROOT / "data/runways.json", folder)
        import app
        exercise(app)
    print("ok real Chromium Staff scheduling, validation, publication, CSV, timetable and mobile Observer")
