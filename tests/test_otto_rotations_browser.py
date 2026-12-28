"""Staff dispatch, reusable route preview, and rotation recovery UI."""
from datetime import datetime, timezone
from pathlib import Path
import os
import tempfile
from threading import Thread
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from otto_fixtures import policy, stock
from staff_navigation import open_staff_page
from test_soc_operations import PASSWORD, setup
from test_soc_rotations import definitions, isolated, services
from test_staff_schedules import json_ok


def exercise(app, url, clock):
    staff, *_ = setup(app)
    at = clock.return_value
    day = datetime.fromtimestamp(at, timezone.utc).date()
    refs, headers = services(app, staff, day, "basic")
    definitions(staff, refs, headers, day)
    policy(staff, True, 15)
    feature = json_ok(staff.get("/api/staff/features"))
    unified = next(row for row in feature["features"] if row["id"] == "unified_persistent_cargo")
    json_ok(staff.post("/api/staff/features", headers={"X-Staff-Feature-Confirmation":feature["confirmation"]},
                       json=dict(id=unified["id"], revision=unified["revision"], enabled=True, confirmed=True,
                                 reason="Browser rotation fixture")))
    (tail, _, _), = stock(app, 1, now=at, destination="KCVG")
    (other_tail, _, _), = stock(app, 1, now=at, destination="KLAX")
    target = os.environ.get("PAC_OTTO_SCREENSHOTS")

    def capture(page, label):
        if target:
            page.screenshot(path=str(Path(target) / (label+".png")), full_page=True)

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=os.environ.get("PAC_CHROMIUM_EXECUTABLE"),
                                             args=["--no-proxy-server"])
        context = browser.new_context(base_url=url, viewport={"width":1440,"height":1000})
        context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url) else route.abort())
        assert context.request.post("/api/auth/login", data=dict(pilot_id="PAC0001",password=PASSWORD)).ok
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto("/#staff")
        page.locator("#consentOk").click()
        open_staff_page(page, "otto")
        page.get_by_role("button", name="Preferred Routings", exact=True).click()
        page.get_by_role("button", name="Add routing").click()
        form = page.get_by_role("dialog", name="Preferred route")
        form.get_by_label("Name", exact=True).fill("North Pacific staff-authored alternative")
        form.get_by_label("Origin ICAO").fill("VHHH")
        form.get_by_label("Destination ICAO").fill("PANC")
        form.get_by_label("Source provenance").fill("Synthetic coordinates authored for the test")
        form.get_by_label("Enroute fixes", exact=False).fill("PACFIX, 41.1, 168.1")
        form.get_by_label("Confirm authority", exact=False).check()
        form.get_by_label("Set as default", exact=False).check()
        form.get_by_role("button", name="Map preview").click()
        expect(form.locator(".leaflet-container")).to_be_visible()
        expect(form.get_by_role("status")).to_contain_text("nm")
        capture(page, "preferred-route-map")
        form.get_by_role("button", name="Save and validate").click()
        expect(page.get_by_role("heading", name="North Pacific staff-authored alternative")).to_be_visible()
        capture(page, "preferred-routings")
        page.get_by_role("button", name="Rotations", exact=True).click()
        select = page.get_by_label("Published occurrence")
        value = select.locator("option").filter(has_text="to KCVG").first.get_attribute("value")
        select.select_option(value)
        page.get_by_label("Assigned registration").fill(tail)
        page.get_by_role("button", name="Review rotation release").click()
        expect(page.get_by_role("heading", name="Review first sector")).to_be_visible()
        capture(page, "rotation-dispatch")
        page.get_by_role("button", name="Authorize whole rotation").click()
        card = page.locator(".otto-rotation-card").filter(has_text="to KCVG")
        expect(card.get_by_text("Awaiting departure", exact=True)).to_be_visible()
        option = select.locator("option").filter(has_text="to KLAX").first.get_attribute("value")
        select.select_option(option)
        page.get_by_label("Assigned registration").fill(other_tail)
        page.get_by_role("button", name="Review rotation release").click()
        page.get_by_role("button", name="Authorize whole rotation").click()
        expect(page.locator(".otto-rotation-card").get_by_text("Awaiting departure", exact=True)).to_have_count(2)
        assert app.otto.advance(app.db, app.app.logger, clock=clock, context=vars(app)) == (2,0)
        page.get_by_role("button", name="Refresh", exact=True).click()
        expect(page.locator(".otto-rotation-card").get_by_text("Airborne", exact=True)).to_have_count(2)
        capture(page, "rotation-airborne")
        if target:
            map_page = context.new_page()
            clock.return_value += 4*3600
            map_page.goto("/#live")
            map_page.locator("#liveList .live-item").filter(has_text=tail).click()
            expect(map_page.locator("#liveMap .occ-waypoint")).not_to_have_count(0)
            capture(map_page, "airborne-waypoints")
            map_page.close()
        with app.db() as con:
            clock.return_value = con.execute("SELECT in_at FROM otto_flights WHERE registration=?", (tail,)).fetchone()[0]
        app.otto.advance(app.db, app.app.logger, clock=clock, context=vars(app))
        page.get_by_role("button", name="Refresh", exact=True).click()
        expect(card.get_by_text("Ground stop · next sector planning queued")).to_be_visible()
        capture(page, "rotation-ground-stop")
        page.set_viewport_size({"width":390,"height":844})
        capture(page, "rotation-ground-stop-mobile")
        page.set_viewport_size({"width":1440,"height":1000})
        clock.return_value += 90*60
        app.otto.advance(app.db, app.app.logger, clock=clock, context=vars(app))
        with app.db() as con:
            clock.return_value = con.execute("SELECT MAX(in_at) FROM otto_flights WHERE registration=?", (tail,)).fetchone()[0]
        app.otto.advance(app.db, app.app.logger, clock=clock, context=vars(app))
        page.get_by_role("button", name="Refresh", exact=True).click()
        expect(card.get_by_text("Completed", exact=True)).to_be_visible()
        expect(card.get_by_text("Contribution", exact=True)).to_be_visible()
        capture(page, "rotation-settlement")
        if target:
            # Show the same Staff release controls used by an uncovered single service.
            new_tail, _, _ = stock(app, 1, now=clock.return_value, destination="PANC")[0]
            with app.db() as con:
                con.execute("UPDATE soc_operating_mode SET mode='legacy'")
            page.get_by_role("button", name="Dispatch Flight").click()
            page.get_by_label("Origin airport").fill("VHHH")
            page.get_by_label("Flight number").fill("PAC7001")
            page.get_by_role("button", name="Find scheduled flights").click()
            page.get_by_role("row").filter(has_text="PAC7001").get_by_role("button", name="Plan Flight").click()
            page.get_by_label("Aircraft", exact=True).select_option(new_tail)
            expect(page.get_by_label("Planning method")).to_have_value("auto")
            page.get_by_label("Planning method").select_option("preferred")
            expect(page.locator("select[name=preferred_route]")).to_be_visible()
            capture(page, "individual-planning-options")
        assert not errors, errors
        browser.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="pac-otto-rot-browser-") as folder:
        app = isolated(Path(folder))
        now = datetime.now(timezone.utc).replace(hour=0,minute=1,second=0,microsecond=0).timestamp()
        server = make_server("127.0.0.1", 0, app.app, threaded=True)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with patch.object(app.time, "time", return_value=now) as clock:
                exercise(app, f"http://127.0.0.1:{server.server_port}", clock)
        finally:
            server.shutdown()
            thread.join()
