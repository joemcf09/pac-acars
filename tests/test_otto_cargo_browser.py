"""Chromium coverage for selection, unscheduled dispatch and the operations workspace."""

from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import shutil
import tempfile
from threading import Thread
import time
from unittest.mock import patch
from zoneinfo import ZoneInfo

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from otto_fixtures import policy, simbrief_document, stock
from test_soc_operations import setup
from test_staff_schedules import PASSWORD


def exercise(A, browser, origin, pilot):
    direct = stock(A, 1, now=time.time(), origin="YPAD", destination="YSCB", aircraft="MD11F")[0]
    import bridge

    with closing(A.db()) as con, con:
        bridge._record_intake(con, {"id": "BROWSER-TEST-AWB", "gateway": "YPAD", "dest": "VHHH",
                                   "from_va": "TEST", "lb": 4000, "pcs": 20, "description": "Synthetic Interline freight"}, time.time())
        sid, awb = con.execute("SELECT shipment_id,awb FROM bridge_inbound WHERE bridge_id='BROWSER-TEST-AWB'").fetchone()
        extra = (None, sid, awb)
    heavy = stock(A, 1, now=time.time(), origin="YPAD", destination="VHHH", aircraft="MD11F", weight_lbs=240_000)[0]
    with browser.new_context(base_url=origin, timezone_id="Pacific/Honolulu") as context:
        context.add_init_script("localStorage.setItem('pac-consent','1')")
        context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(origin) else route.abort())
        page = context.new_page()
        assert context.request.post("/api/auth/login", data=dict(pilot_id=pilot, password=PASSWORD)).ok
        page.goto("/#staff/otto")
        page.get_by_role("button", name="Dispatch Flight").click()
        page.get_by_label("Dispatch mode").select_option("positioning")
        page.get_by_label("Aircraft", exact=True).select_option(direct[0])
        page.get_by_label("Loading mode").select_option("commercial")
        page.get_by_label("Destination airport").fill("YSCB")
        page.get_by_role("button", name="Load available cargo").click()
        clocks = page.locator("[data-airport-times]")
        expect(clocks).to_contain_text("YPAD · Planned departure")
        expect(clocks).to_contain_text("YSCB · Estimated arrival")
        expect(clocks).to_contain_text("Local now")
        expect(page.locator("[data-range-advisory]")).to_contain_text("Use SimBrief for detailed flight planning.")
        scope = page.get_by_label("Cargo selection")
        direct_awb = page.get_by_label(f"Select AWB {direct[2]}")
        extra_awb = page.get_by_label(f"Select AWB {extra[2]}")
        expect(scope).to_have_value("route")
        expect(extra_awb).to_be_hidden()
        direct_awb.check()
        scope.select_option("all")
        expect(extra_awb).to_be_visible()
        page.get_by_text("More cargo filters", exact=True).click()
        source = page.get_by_label("Cargo source")
        source.select_option("interline")
        expect(extra_awb).to_be_visible()
        expect(direct_awb).to_have_count(0)
        expect(page.get_by_text("Interline · TEST", exact=True)).to_be_visible()
        source.select_option("native")
        expect(direct_awb).to_be_checked()
        expect(extra_awb).to_have_count(0)
        source.select_option("")
        expect(page.get_by_text("Onward connection unconfirmed", exact=False).first).to_be_visible()
        page.get_by_label("Select filtered AWBs").click()
        expect(page.get_by_role("status").filter(has_text="matching AWBs left unselected")).to_be_visible()
        expect(extra_awb).to_be_checked()
        expect(page.get_by_label(f"Select AWB {heavy[2]}")).not_to_be_checked()
        scope.select_option("route")
        expect(direct_awb).to_be_checked()
        expect(page.get_by_text("1 selected AWB outside this view", exact=False)).to_be_visible()
        scope.select_option("all")
        expect(extra_awb).to_be_checked()
        page.get_by_role("combobox", name="Final destination", exact=True).select_option("VHHH")
        expect(direct_awb).to_be_hidden()
        page.get_by_role("combobox", name="Final destination", exact=True).select_option("")

        def check_local(local, day_offset=0):
            rollover = " (+1)" if day_offset else ""
            expect(clocks).to_contain_text(f"{local.day} {local:%b %Y}{rollover} {local:%H:%M}")

        page.get_by_role("combobox", name="Departure", exact=True).select_option("later")
        origin_zone = ZoneInfo("Australia/Adelaide")
        destination_zone = ZoneInfo("Australia/Sydney")
        now = datetime.now(origin_zone)
        local_start = now.replace(hour=22, minute=30, second=0, microsecond=0)
        if local_start <= now + timedelta(hours=1):
            local_start += timedelta(days=1)
        start = local_start.astimezone(timezone.utc)
        for hours, expected_day_offset in ((0, 1), (2, 0)):
            departure = start + timedelta(hours=hours)
            local_departure = departure.astimezone(origin_zone)
            page.get_by_label("Scheduled departure (UTC)").fill(departure.strftime("%Y-%m-%dT%H:%M"))
            check_local(local_departure)
            with page.expect_response(lambda response: response.url.endswith("/api/staff/otto/plan")) as planned:
                page.get_by_role("button", name="Plan cargo itinerary").click()
            assert planned.value.ok
            itinerary = planned.value.json()["route"]
            assert itinerary["sectors"][0]["planned_out"] == departure.timestamp()
            local_arrival = datetime.fromtimestamp(itinerary["sectors"][-1]["planned_in"], destination_zone)
            day_offset = (local_arrival.date() - local_departure.date()).days
            assert day_offset == expected_day_offset
            check_local(local_arrival, day_offset)
        page.get_by_role("button", name="Review release").click()
        expect(page.get_by_role("heading", name="Review Unscheduled Cargo release")).to_be_visible()
        expect(page.locator("[data-positioning-review] .otto-itinerary-local")).to_contain_text("UTC+")
        expect(page.locator("[data-positioning-review]")).to_contain_text("Nominal aircraft range 200 nm")
        expect(page.locator("[data-release-summary]")).to_contain_text("Current release review")
        expect(page.locator("[data-release-summary] progress")).to_have_count(2)
        extra_awb.uncheck()
        expect(page.locator("[data-release-summary]")).to_contain_text("Inputs changed")
        expect(page.get_by_role("button", name="Confirm Otto dispatch", exact=True)).to_have_count(0)
        extra_awb.check()
        page.get_by_role("button", name="Plan cargo itinerary").click()
        page.get_by_role("button", name="Review release").click()
        expect(page.get_by_role("heading", name="Review Unscheduled Cargo release")).to_be_visible()
        page.get_by_role("button", name="Confirm Otto dispatch", exact=True).click()
        row = page.get_by_role("row").filter(has_text=direct[0])
        expect(row.get_by_text("Unscheduled Cargo", exact=True)).to_be_visible()
        row.get_by_role("button", name="Details").focus()
        page.keyboard.press("Enter")
        expect(page.get_by_role("dialog")).to_be_visible()
        page.keyboard.press("Escape")
        expect(page.get_by_role("dialog")).to_be_hidden()
        with page.expect_response(lambda response: "tab=active" in response.url):
            page.get_by_role("button", name="Refresh", exact=True).click()
        expect(row).to_be_visible()
        page.goto("/#interline")
        expect(page.get_by_role("tab", name="Available Freight")).to_have_attribute("aria-selected", "true")
        page.get_by_label("Availability").select_option("network")
        expect(page.get_by_role("row").filter(has_text=awb)).to_contain_text("Reserved")
        page.goto("/#staff/otto")
        page.get_by_role("button", name="Flight History", exact=True).click()
        page.get_by_text("Advanced filters", exact=True).click()
        page.get_by_label("Network", exact=True).select_option("unscheduled")
        page.get_by_label("Loading mode", exact=True).select_option("commercial")
        with page.expect_response(lambda response: "operation=unscheduled" in response.url):
            page.get_by_role("button", name="Filter flights").click()
        expect(page.get_by_text("No historical Otto flights match these filters.")).to_be_visible()
        with closing(A.db()) as con:
            row = con.execute("SELECT id,loading_mode,payload_lbs FROM otto_flights WHERE registration=?", (direct[0],)).fetchone()
            assert row is not None and row["loading_mode"] == "commercial" and row["payload_lbs"] == 8000
            ids = {r[0] for r in con.execute("SELECT id FROM cargo_shipments WHERE reserved_booking_key=?", ("OTTO:" + row["id"],))}
            assert ids == {direct[1], extra[1]}


def exercise_scheduled_range(A, browser, origin):
    from sim_sources import gc_interpolate

    now = int(time.time())
    tail, _, awb = stock(A, 1, now=now, aircraft="MD11F")[0]
    mission = A.ROUTES["PAC7001"]
    departure, arrival = mission["origin"], mission["destination"]
    midpoint = gc_interpolate(departure["lat"], departure["lon"], arrival["lat"], arrival["lon"], .5)
    ofp = simbrief_document(A, "PAC7001", tail, "MD11F", 4_000, now, points=[midpoint])
    with browser.new_context(base_url=origin) as context:
        context.add_init_script("localStorage.setItem('pac-consent','1')")
        context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(origin) else route.abort())
        assert context.request.post("/api/auth/login", data={"pilot_id": "PAC0001", "password": PASSWORD}).ok
        page = context.new_page()
        page.goto("/#staff/otto")
        page.get_by_role("button", name="Dispatch Flight").click()
        page.get_by_role("combobox", name="Origin airport").fill("VHHH")
        page.get_by_role("option").filter(has_text="VHHH —").click()
        page.get_by_role("row").filter(has_text="PAC7001").get_by_role("button", name="Plan Flight").click()
        page.get_by_label("Aircraft", exact=True).select_option(tail)
        advisory = page.locator("[data-range-advisory]")
        expect(advisory).to_contain_text("Estimated route distance 4,408 nm")
        expect(advisory).to_contain_text("Nominal aircraft range 3,900 nm")
        expect(advisory).to_contain_text("Use SimBrief for detailed flight planning.")
        page.get_by_label(f"Select AWB {awb}").check()
        expect(page.get_by_role("button", name="Review release")).to_be_enabled()
        page.get_by_label("Planning method").select_option("simbrief")
        page.get_by_text("Manual OFP import", exact=True).click()
        page.get_by_label("SimBrief JSON or XML").fill(json.dumps(ofp))
        page.get_by_role("button", name="Validate imported OFP").click()
        expect(advisory).to_contain_text("Validated SimBrief OFP in use.")
        page.get_by_role("button", name="Review release").click()
        expect(page.locator("[data-review]")).to_contain_text("OFP route distance")
        expect(page.locator("[data-review]").get_by_role("checkbox")).to_have_count(0)
        page.get_by_role("button", name="Confirm Otto dispatch", exact=True).click()
        expect(page.get_by_role("row").filter(has_text=tail)).to_be_visible()


def exercise_interline_commercial_settings(browser, origin):
    with browser.new_context(base_url=origin) as context:
        context.add_init_script("localStorage.setItem('pac-consent','1')")
        context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(origin) else route.abort())
        assert context.request.post("/api/auth/login", data={"pilot_id": "PAC0001", "password": PASSWORD}).ok
        page = context.new_page()
        page.goto("/#staff/site?section=interline")
        form = page.locator("[data-interline-commercial]")
        expect(form.get_by_role("heading", name="Interline Commercial Settings")).to_be_visible()
        model = form.get_by_label("Revenue model")
        multiplier = form.get_by_label("Tariff multiplier (%)")
        expect(model).to_have_value("standard")
        expect(multiplier).to_be_disabled()
        model.select_option("adjusted")
        multiplier.fill("140")
        form.get_by_role("button", name="Save commercial policy").click()
        expect(form.get_by_role("status")).to_have_text("Commercial policy saved.")
        assert context.request.get("/api/staff/bridge").json()["commercial"] == {"model": "adjusted", "multiplier": 140}


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="pac-otto-cargo-browser-") as folder:
        os.environ["PAC_DATA_DIR"] = folder
        os.environ["PAC_STAGING"] = "1"
        shutil.copy2(Path(__file__).resolve().parents[1] / "data/runways.json", folder)
        import app
        staff, *_ = setup(app, enforce_airframes=True, volumetric_loading=True)
        policy(staff, True, 20)
        server = make_server("127.0.0.1", 0, app.app, threaded=True)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with sync_playwright() as p, p.chromium.launch() as browser:
                origin = f"http://127.0.0.1:{server.server_port}"
                with patch.dict(app.FLEET["MD11F"], range_nm=200):
                    exercise(app, browser, origin, "PAC0001")
                exercise_scheduled_range(app, browser, origin)
                exercise_interline_commercial_settings(browser, origin)
        finally:
            server.shutdown()
            thread.join()
    print("ok Chromium cargo views, capacity, stale quote, unscheduled release, keyboard details, history and scheduled range advisories")
