"""Run the real Shop ferry and Staff history in Chromium on desktop and mobile."""
from staff_navigation import open_staff_page

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from threading import Thread
from unittest.mock import patch
from test_multi_leg_ferry import ferry_tank_limit


from playwright.sync_api import expect, sync_playwright
from werkzeug.security import generate_password_hash
from werkzeug.serving import WSGIRequestHandler, make_server

ROOT = Path(__file__).resolve().parents[1]


class QuietRequests(WSGIRequestHandler):
    def log_request(self, code="-", size="-"):
        pass


def exercise(app, url):
    import va
    from test_ferry_bring_home import insert_job, regular_job
    from va import add_tx, set_location

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context(base_url=url, viewport={"width": 1366, "height": 900})
        context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url) else route.abort())
        assert context.request.post("/api/auth/setup", data={"password": "Ferry-Browser-Staff-123"}).ok
        set_location("PAC0001", "KMIA")
        add_tx("PAC0001", "adjustment", 10_000, "Fixture credit")
        with app.db() as con:
            con.execute("""UPDATE airframes SET status='Available', location='KCVG', hours_since_check=10,
                           hours_since_heavy=10 WHERE reg='N738PC'""")
            direct_mission = regular_job(app, va, con)
            # The board was generated before the new instance metadata shipped.
            direct_mission.pop("ferry_offer")
            direct_mission.pop("ferry_instance")
            insert_job(va, con, direct_mission)

        page = context.new_page()
        page.set_default_timeout(12_000)
        with page.expect_response(lambda response: response.url.endswith("/api/bootstrap"), timeout=60000) as startup:
            page.goto("/#shop")
            page.locator("#consentOk").click()
        assert startup.value.ok, startup.value.text()
        page.get_by_role("button", name="Choose an aircraft").click()
        picker = page.locator("#shopAircraftPicker")
        picker.get_by_role("searchbox").fill("N738PC")
        expect(picker.get_by_role("textbox", name="Destination ICAO")).to_have_value("KMIA")
        messages = []

        def accept(dialog):
            messages.append(dialog.message)
            dialog.accept()

        page.once("dialog", lambda dialog: dialog.dismiss())
        with page.expect_event("dialog"):
            picker.get_by_role("button", name="Review delivery quote").click()
        assert va.job_by_id(direct_mission["id"])[1] == "open"
        page.get_by_role("button", name="Choose an aircraft").click()
        picker.get_by_role("searchbox").fill("N738PC")
        page.once("dialog", accept)
        with page.expect_response(lambda r: r.url.endswith("/api/shop/reposition") and r.ok) as response:
            picker.get_by_role("button", name="Review delivery quote").click()
        flight = response.value.json()
        assert "Estimated fuel" in messages[0] and "Company operating cost" in messages[0]
        assert f"ferry to KMIA will withdraw unclaimed regular ferry mission {direct_mission['id']} (KCVG → KJFK)" in messages[0]
        assert "Bring It Home mission PAC9603" in page.evaluate("ferryWithdrawalNotice({to:'KMIA', withdrawn_mission:{id:'PAC9603', from:'KCVG', to:'KJFK', kind:'bring_home'}})")
        assert flight["arrival_status"] == "Available"
        assert va.job_by_id(direct_mission["id"])[1] == "expired"

        page.goto("/#staff")
        open_staff_page(page, "autoferry")
        pane = page.locator("#staffBody")
        expect(pane.get_by_role("heading", name="Completed system flights")).to_be_visible()
        pane.get_by_role("searchbox", name="Aircraft").fill("N738PC")
        pane.get_by_role("button", name="Apply filters").click()
        row = pane.get_by_role("button", name=flight["flight_number"])
        expect(row).to_be_visible()
        pane.get_by_role("spinbutton", name="Company cost multiplier").fill("1.2")
        pane.get_by_role("button", name="Save", exact=True).click()
        expect(pane.get_by_role("status")).to_contain_text("Saved")
        expect(pane.get_by_role("searchbox", name="Aircraft")).to_have_value("N738PC")
        pane.get_by_role("button", name="View metrics").click()
        expect(pane).to_contain_text("1 automatic ferries")

        evidence = os.environ.get("PAC_FERRY_EVIDENCE")
        if evidence:
            dest = Path(evidence)
            dest.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=dest / "staff-automated-operations.png", full_page=True, animations="disabled")
        row.click()
        dialog = page.locator("#detailDlg")
        expect(dialog).to_contain_text("company-operated", ignore_case=True)
        expect(dialog).to_contain_text("Estimated block / airborne")
        page.set_viewport_size({"width": 375, "height": 812})
        assert dialog.evaluate("el => el.scrollWidth <= el.clientWidth + 1")
        if evidence:
            page.screenshot(path=dest / "automatic-ferry-detail-mobile.png", full_page=True, animations="disabled")
        page.keyboard.press("Escape")
        pane.get_by_role("button", name="Restore defaults").click()
        expect(pane.get_by_role("spinbutton", name="Company cost multiplier")).to_have_value("1")
        assert pane.evaluate("el => el.scrollWidth <= el.clientWidth + 1")

        editor = pane.locator("#afStops")
        search = editor.get_by_label("Find airport")
        search.fill("Anchorage")
        expect(editor.get_by_label("Classification for PANC")).to_have_value("preferred")
        expect(editor.get_by_label("Classification for PADK")).to_have_count(0)
        if evidence:
            editor.screenshot(path=dest / "technical-stops-mobile.png", animations="disabled")
        search.fill("")
        editor.get_by_label("Filter classification").select_option("last_resort")
        expect(editor.get_by_label("Classification for PANC")).to_have_count(0)
        editor.get_by_label("Classification for PADK").select_option("prohibited")
        editor.get_by_label("Filter classification").select_option("prohibited")
        expect(editor.get_by_label("Classification for PADK")).to_have_value("prohibited")
        editor.get_by_label("Remove PADK").click()
        expect(editor.get_by_label("Classification for PADK")).to_have_count(0)
        save = editor.get_by_role("button", name="Save stop policy")
        corridor = editor.get_by_label("Preferred corridor")
        corridor.fill("1001")
        save.click()
        assert not corridor.evaluate("el => el.validity.valid")
        corridor.fill("200")
        save.click()
        expect(editor.locator("#afStopMessage")).to_contain_text("Saved")
        assert "PADK" not in app.settings()["technical_stop_policy"]["airports"]
        restore = editor.get_by_role("button", name="Restore suggested")
        page.once("dialog", lambda dialog: dialog.dismiss())
        restore.click()
        expect(corridor).to_have_value("200")
        page.once("dialog", accept)
        restore.click()
        expect(corridor).to_have_value("300")
        expect(editor.get_by_label("Classification for PADK")).to_have_value("last_resort")
        assert app.settings()["technical_stop_policy"]["corridor_nm"] == 200
        assert editor.evaluate("el => el.scrollWidth <= el.clientWidth + 1")
        editor.get_by_label("Airport ICAO").fill("ZZZZ")
        editor.get_by_role("button", name="Add airport").click()
        expect(editor.locator("#afStopMessage")).to_contain_text("Unknown airport")
        editor.get_by_label("Airport ICAO").fill("kabq")
        editor.get_by_role("button", name="Add airport").click()
        expect(editor.get_by_label("Classification for KABQ")).to_have_value("preferred")
        save.click()
        expect(editor.locator("#afStopMessage")).to_contain_text("Saved")
        assert app.settings()["technical_stop_policy"]["airports"]["PADK"] == "last_resort"

        page.set_viewport_size({"width": 1366, "height": 900})
        pane.get_by_role("spinbutton", name="Maximum ferry legs").fill("2")
        pane.get_by_role("button", name="Save", exact=True).click()
        expect(pane.get_by_role("status")).to_contain_text("Saved")
        if evidence:
            editor.get_by_label("Find airport").fill("KABQ")
            editor.screenshot(path=dest / "technical-stops.png", animations="disabled", style="#toast{visibility:hidden}")
        with app.db() as con:
            con.execute("UPDATE airframes SET location='KCVG' WHERE reg='N738PC'")
        with ferry_tank_limit(app, 1220):
            page.goto("/#shop")
            page.get_by_role("button", name="Choose an aircraft").click()
            picker.get_by_role("textbox", name="Destination ICAO").fill("KSFO")
            picker.get_by_role("searchbox").fill("N738PC")
            picker.get_by_role("button", name="Review delivery quote").click()
            review = page.get_by_role("dialog", name="Ferry N738PC")
            expect(review).to_contain_text("Preferred technical stop")
            expect(review).to_contain_text("KABQ")
            expect(review).to_contain_text("Technical stops: 1")
            expect(review).to_contain_text("Aircraft cycles: +2")
            expect(review).to_contain_text("10% extra distance and 15% extra cost")
            expect(review).to_contain_text("Reference")
            expect(review).to_contain_text("Final wallet charge")
            expect(review.locator("li")).to_have_count(2)
            for leg in review.locator("li").all():
                expect(leg).to_contain_text("/US gal")
                expect(leg).to_contain_text("fuel")
            assert review.evaluate("el => el.scrollWidth <= el.clientWidth + 1")
            if evidence:
                page.screenshot(path=dest / "preferred-ferry.png", animations="disabled", style="#toast{visibility:hidden}")
            review.get_by_role("button", name="Cancel").click()
            expect(review).to_have_count(0)
            with app.db() as con:
                assert con.execute("SELECT location FROM airframes WHERE reg='N738PC'").fetchone()[0] == "KCVG"
            page.get_by_role("button", name="Choose an aircraft").click()
            picker.get_by_role("textbox", name="Destination ICAO").fill("KSFO")
            picker.get_by_role("searchbox").fill("N738PC")
            picker.get_by_role("button", name="Review delivery quote").click()
            with page.expect_response(lambda r: r.url.endswith("/api/shop/reposition") and r.ok) as response:
                review.get_by_role("button", name="Confirm ferry").click()
            assert response.value.json()["leg_count"] == 2
        page.goto("/#staff")
        open_staff_page(page, "autoferry")
        operation = pane.locator("details").filter(has_text="2 legs")
        operation.locator("summary").click()
        assert operation.get_by_role("button").count() == 2
        expect(operation).to_contain_text("KSFO")
        operation.get_by_role("button").first.click()
        expect(dialog).to_contain_text("Leg 1 of 2")
        expect(dialog).to_contain_text("Total purchase wallet fee")
        page.keyboard.press("Escape")
        operation.get_by_role("button").last.click()
        expect(dialog).to_contain_text("Leg 2 of 2")
        expect(dialog).to_contain_text("Wallet charge included in the parent repositioning purchase")
        page.set_viewport_size({"width": 375, "height": 812})
        assert dialog.evaluate("el => el.scrollWidth <= el.clientWidth + 1")

        page.keyboard.press("Escape")
        editor.get_by_label("Classification for KABQ").select_option("last_resort")
        save.click()
        expect(editor.locator("#afStopMessage")).to_contain_text("Saved")

        # Two different departure prices in the mobile last-resort quote.
        import fuel_pricing
        policy = fuel_pricing.defaults()
        policy.update(mode=fuel_pricing.REGIONAL, airports={"KABQ": {"fixed": 3.10}, "KCVG": {"fixed": 2.92}})
        endpoint = "/api/staff/fuel"
        csrf = context.request.get(endpoint).json()["csrf"]
        assert context.request.post(endpoint, data={"policy": policy, "manual": 2.85},
                                    headers={"X-Fuel-CSRF": csrf}).ok
        password = "Ferry-Browser-Pilot-123"
        with app.db() as con:
            con.execute("INSERT INTO pilots(id,name,status,password_hash,location) VALUES (?,?,?,?,?)",
                        ("PAC0091", "Browser pilot", "Active", generate_password_hash(password), "KSFO"))
            con.execute("UPDATE airframes SET location='KCVG' WHERE reg='N738PC'")
            multi_mission = regular_job(app, va, con)
            insert_job(va, con, multi_mission)
        add_tx("PAC0091", "adjustment", 10_000, "Fixture credit")
        pilot = browser.new_context(base_url=url, viewport={"width":375, "height":812})
        pilot.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url) else route.abort())
        login = pilot.request.post("/api/auth/login", data={"pilot_id":"PAC0091", "password":password})
        assert login.ok and not login.json()["pilot"]["staff"]
        pilot_page = pilot.new_page()
        pilot_page.set_default_timeout(12_000)
        assert pilot.request.get("/api/staff/automated-operations").status == 403
        with ferry_tank_limit(app, 1220), patch.dict(va.C, AIRPORTS={
                code: app.AIRPORTS[code] for code in ("KCVG", "KSFO", "KABQ")}):
            pilot_page.goto("/#shop")
            pilot_page.locator("#consentOk").click()
            pilot_page.get_by_role("button", name="Choose an aircraft").click()
            picker = pilot_page.locator("#shopAircraftPicker")
            expect(picker).to_contain_text("Bring an aircraft to KSFO")
            expect(picker.locator("#shopFerryDestination")).to_have_count(0)
            picker.get_by_role("searchbox").fill("N738PC")
            picker.get_by_role("button", name="Review delivery quote").click()
            review = pilot_page.get_by_role("dialog", name="Ferry N738PC")
            expect(review).to_contain_text("Warning: Last-resort stop at KABQ")
            expect(review).to_contain_text("planning limits")
            expect(review).to_contain_text("KABQ · $3.100/US gal")
            expect(review).to_contain_text("Company operating cost")
            expect(review).to_contain_text(
                f"ferry to KSFO will withdraw unclaimed regular ferry mission {multi_mission['id']} (KCVG → KJFK)")
            assert review.evaluate("el => el.scrollWidth <= el.clientWidth + 1")
            if evidence:
                pilot_page.screenshot(path=dest / "last-resort-ferry-mobile.png", animations="disabled")
            review.get_by_role("button", name="Cancel").click()
            expect(review).to_have_count(0)
            assert va.job_by_id(multi_mission["id"])[1] == "open"
            pilot_page.get_by_role("button", name="Choose an aircraft").click()
            picker.get_by_role("searchbox").fill("N738PC")
            picker.get_by_role("button", name="Review delivery quote").click()
            expect(review).to_contain_text("unclaimed regular ferry mission")
            with pilot_page.expect_response(lambda r: r.url.endswith("/api/shop/reposition") and r.ok) as response:
                review.get_by_role("button", name="Confirm ferry and withdraw mission").click()
            receipt = response.value.json()
            assert va.job_by_id(multi_mission["id"])[1] == "expired"
            expect(pilot_page.locator("#afStops")).to_have_count(0)
            assert receipt["to"] == "KSFO" and receipt["leg_count"] == 2
        browser.close()


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
    if "--isolated-ferry" in sys.argv:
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
            print("Shop ferry, Staff filters and settings, and desktop/mobile detail passed.")
        finally:
            server.shutdown()
            thread.join()
    else:
        # Release all of the server's SQLite handles before Windows cleanup.
        with tempfile.TemporaryDirectory(prefix="pac-ferry-browser-") as data:
            shutil.copy2(ROOT / "data" / "runways.json", data)
            subprocess.run([sys.executable, __file__, "--isolated-ferry"], check=True,
                           env=dict(os.environ, PAC_DATA_DIR=data, PAC_STAGING="1"))
