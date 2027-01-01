"""Staff dispatch, reusable route preview, and rotation recovery UI."""
from datetime import datetime, timezone
from pathlib import Path
import json
import os
import re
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
            page.screenshot(path=str(Path(target) / (label + ".jpg")), type="jpeg", quality=82)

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
        form = page.get_by_role("dialog", name=re.compile("preferred routing", re.I))
        origin = form.get_by_role("combobox", name="Origin", exact=True)
        origin.fill("HKG")
        form.get_by_role("option", name=re.compile(r"^VHHH —")).click()
        destination = form.get_by_role("combobox", name="Destination", exact=True)
        destination.fill("PANC")
        form.get_by_role("option", name=re.compile(r"^PANC —")).click()
        expect(origin).to_have_value("VHHH")
        expect(form.locator('[data-airport-detail="destination"]')).to_contain_text("Anchorage")
        expect(form.locator('[name="name"]')).to_have_value("VHHH to PANC")
        form.locator('[name="name"]').fill("North Pacific staff-authored alternative")
        expect(form.get_by_label("All aircraft types")).to_be_checked()
        expect(form.get_by_label("Reference airborne time")).not_to_be_visible()
        form.get_by_text("Advanced reference information", exact=True).click()
        form.get_by_label("Reference airborne time").fill("09:35")
        form.get_by_label("Reference block time").fill("10:00")
        form.get_by_label("Source description", exact=False).fill("Synthetic coordinates authored for the test")
        fixes = form.get_by_label("Enroute fixes", exact=True)
        fixes.fill("PACFIX, 41.1, 168.1\nTEST, 99, 170")
        expect(form.locator("[data-waypoint-errors]")).to_contain_text("Line 2")
        fixes.fill("PACFIX, 41.1, 168.1")
        form.get_by_role("button", name="Waypoint table").click()
        form.get_by_role("button", name="Add waypoint").click()
        form.get_by_label("Waypoint 2 fix name").fill("TEST")
        form.get_by_label("Waypoint 2 latitude").fill("43.2")
        form.get_by_label("Waypoint 2 longitude").fill("175.5")
        form.get_by_role("button", name="Move waypoint 2 up").click()
        expect(form.get_by_label("Waypoint 1 fix name")).to_have_value("TEST")
        form.get_by_role("button", name="Remove waypoint 1").click()
        form.get_by_role("button", name="Paste waypoints").click()
        expect(fixes).to_have_value("PACFIX, 41.1, 168.1")
        expect(form.locator("[data-waypoint-count]")).to_have_text("1 waypoint")
        form.get_by_label("Confirm authority", exact=False).check()
        form.get_by_label("Set as default", exact=False).check()
        form.get_by_role("button", name="Map preview").click()
        expect(form.locator(".leaflet-container")).to_be_visible()
        expect(form.get_by_role("status")).to_contain_text("nm")
        expect(form.locator(".leaflet-tooltip").filter(has_text="PANC")).to_be_visible()
        fixes.fill("PACFIX, 41.2, 168.1")
        expect(form.get_by_role("status")).to_contain_text("out of date")
        form.get_by_role("button", name="Map preview").click()
        expect(form.get_by_role("status")).to_contain_text("nm")
        capture(page, "preferred-route-map")
        form.get_by_role("button", name="Save and validate").click()
        library = page.get_by_role("table", name="Preferred routings")
        original = library.get_by_role("row", name=re.compile("North Pacific staff-authored alternative"))
        expect(original).to_contain_text("All aircraft types")
        expect(original).to_contain_text("Yes")
        capture(page, "preferred-routings")
        original.get_by_role("button", name="Duplicate").click()
        expect(form.locator('[name="name"]')).to_have_value("North Pacific staff-authored alternative (copy)")
        expect(form.get_by_label("Set as default", exact=False)).not_to_be_checked()
        expect(form.get_by_label("Confirm authority", exact=False)).not_to_be_checked()
        expect(library.get_by_role("row")).to_have_count(2)
        form.get_by_label("All aircraft types").uncheck()
        form.get_by_label("Applicable aircraft types", exact=False).select_option(["B77F", "B748F"])
        form.get_by_role("button", name="Save and validate").click()
        expect(form).to_be_visible()
        expect(form.get_by_label("Confirm authority", exact=False)).not_to_be_checked()
        form.get_by_label("Confirm authority", exact=False).check()
        form.get_by_role("button", name="Save and validate").click()
        copy = library.get_by_role("row", name=re.compile(r"\(copy\)"))
        expect(copy).to_contain_text("B748F, B77F")
        page.get_by_label("Search routings").fill("copy")
        expect(library.get_by_role("row")).to_have_count(2)
        page.locator('[data-filter="type"]').select_option("MD11F")
        expect(library.get_by_text("No matching routings.")).to_be_visible()
        page.locator('[data-filter="type"]').select_option("B77F")
        copy.get_by_role("button", name="View or edit").click()
        form.get_by_text("Advanced reference information", exact=True).click()
        expect(form.get_by_label("Reference airborne time")).to_have_value("09:35")
        page.evaluate("document.documentElement.dataset.theme = 'dark'")
        page.set_viewport_size({"width":390, "height":844})
        expect(form).to_be_visible()
        assert form.evaluate("(modal) => modal.clientWidth >= modal.scrollWidth")
        form.evaluate("(modal) => modal.scrollTop = 0")
        expect(form.get_by_role("button", name="Close")).to_be_in_viewport()
        capture(page, "preferred-route-mobile")
        page.set_viewport_size({"width":1440, "height":1000})
        form.get_by_role("button", name="Deactivate").click()
        expect(copy).to_contain_text("Inactive")
        page.locator('[data-filter="status"]').select_option("active")
        expect(library.get_by_text("(copy)", exact=False)).to_have_count(0)
        page.locator('[data-filter="status"]').select_option("inactive")
        copy.get_by_role("button", name="View or edit").click()
        page.once("dialog", lambda prompt: prompt.accept())
        form.get_by_role("button", name="Archive").click()
        expect(copy).to_contain_text("Archived")
        copy.get_by_role("button", name="View", exact=True).click()
        expect(form.get_by_role("button", name="Save and validate")).to_have_count(0)
        form.get_by_role("button", name="Map preview").click()
        expect(form.locator(".leaflet-container")).to_be_visible()
        form.get_by_role("button", name="Close").click()
        with app.db() as con:
            saved = con.execute("SELECT data,is_default,version FROM otto_preferred_route WHERE status='active'").fetchone()
            assert json.loads(saved["data"])["reference"] == {"enroute_min":575, "block_min":600}
            assert (saved["is_default"], saved["version"]) == (1, 1)
        page.get_by_role("button", name="Rotations", exact=True).click()
        select = page.get_by_label("Published occurrence")
        value = select.locator("option").filter(has_text="to KCVG").first.get_attribute("value")
        select.select_option(value)
        page.get_by_label("Assigned registration").fill(tail)
        page.get_by_role("button", name="Review rotation release").click()
        expect(page.get_by_role("heading", name="Review first sector")).to_be_visible()
        ground = page.get_by_role("heading", name="Rotation ground time")
        expect(ground).to_be_visible()
        expect(page.get_by_role("columnheader", name="Minimum turnaround")).to_be_visible()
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
        expect(card.locator(".staff-page-bar").get_by_text("Completed", exact=True)).to_be_visible()
        sector_links = card.locator("[data-sector-flight]")
        expect(sector_links).to_have_count(2)
        for i, filed in enumerate(("DCT FIRST", "DCT SECOND")):
            flight_id = sector_links.nth(i).get_attribute("data-sector-flight")
            with app.db() as con:
                stored = json.loads(con.execute("SELECT detail FROM otto_flights WHERE id=?", (flight_id,)).fetchone()[0])
                stored["nav_plan"] = {**(stored.get("nav_plan") or {}), "route": filed}
                con.execute("UPDATE otto_flights SET detail=? WHERE id=?", (json.dumps(stored), flight_id))
            sector_links.nth(i).click()
            detail = page.locator("[data-details-dialog]")
            expect(detail.get_by_text("Recorded completion", exact=False)).to_be_visible()
            detail.get_by_role("tab", name="Routing").click()
            expect(detail.locator("[data-filed-route]")).to_have_text(filed)
            expect(detail.get_by_text("Itinerary sector", exact=True).locator("..")).to_contain_text(f"{i + 1} of 2")
            page.keyboard.press("Escape")
            expect(sector_links.nth(i)).to_be_focused()
        expect(card.get_by_text("Contribution", exact=True)).to_be_visible()
        capture(page, "rotation-settlement")
        if target:
            # Show the same Staff release controls used by an uncovered single service.
            new_tail, _, _ = stock(app, 1, now=clock.return_value, destination="PANC")[0]
            with app.db() as con:
                con.execute("UPDATE soc_operating_mode SET mode='legacy'")
            page.get_by_role("button", name="Dispatch Flight").click()
            page.get_by_label("Origin airport").fill("VHHH")
            page.get_by_role("option").filter(has_text="VHHH —").click()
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
