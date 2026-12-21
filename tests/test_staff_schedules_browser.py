"""Exercise the Staff schedule editor, publication, CSV, timetable and Observer in Chromium."""
from contextlib import closing
from datetime import timedelta, timezone, datetime
from pathlib import Path
from threading import Thread
import os
import shutil
import sys
import tempfile

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
PASSWORD = "Browser-Scheduling-123"


def exercise(app):
    import auth
    import company
    import schedule_csv

    server = make_server("127.0.0.1", 0, app.app, threaded=True)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            staff = browser.new_context(base_url=base, viewport={"width": 1365, "height": 950})
            staff.route("**/*", lambda route: route.continue_() if route.request.url.startswith(base) else route.abort())
            assert staff.request.post("/api/auth/setup", data={"password": PASSWORD}).ok
            with closing(app.db()) as con, con:
                con.execute("INSERT INTO pilots(id,name,status) VALUES('PAC0097','SOC Observer','Active')")
                company.assign(con, "PAC0097", "staff_observer")
            auth._set_password("PAC0097", PASSWORD)
            page = staff.new_page()
            errors = []
            page.on("pageerror", lambda error: errors.append(error.stack or str(error)))
            page.goto("/#staff")
            page.locator("#consentOk").click()
            page.get_by_role("tab", name="Operations").click()
            page.get_by_role("tab", name="Scheduled Operations Center").click()
            pane = page.locator("#staffBody")
            expect(pane.get_by_role("heading", name="Scheduled Operations Center")).to_be_visible()

            today = datetime.now(timezone.utc).date()
            start = today + timedelta(days=7)
            end = start + timedelta(days=6)
            weekday = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"][start.weekday()]
            pane.get_by_role("button", name="New schedule").click()
            dlg = page.get_by_role("dialog")
            dlg.get_by_label("Service name").fill("Browser night freight")
            dlg.get_by_label("Operating namespace").fill("BROWSER")
            dlg.get_by_label("Season starts").fill(start.isoformat())
            dlg.get_by_label("Season ends").fill(end.isoformat())
            dlg.get_by_label(weekday, exact=True).fill("161")
            dlg.get_by_label("Origin ICAO").fill("KCVG")
            dlg.get_by_label("Destination ICAO").fill("KMIA")
            dlg.get_by_label("Departure time").fill("23:30")
            dlg.get_by_label("Aircraft types").select_option("B738F")
            dlg.get_by_role("button", name="Save draft").click()
            expect(dlg.get_by_role("heading", name="Browser night freight")).to_be_visible()
            dlg.get_by_role("button", name="Validate draft").click()
            expect(dlg.get_by_role("status")).to_contain_text("1 projected sectors")
            dlg.get_by_role("button", name="Preview publication").click()
            dlg.get_by_role("button", name="Preview changes").click()
            expect(dlg.get_by_role("status")).to_contain_text("1 additions")
            dlg.get_by_role("button", name="Publish timetable", exact=True).click()
            expect(dlg).not_to_be_visible()
            row = pane.get_by_role("row").filter(has_text="Browser night freight")
            expect(row.get_by_text("published", exact=True)).to_be_visible()
            row.get_by_role("button", name="Inspect").click()
            expect(dlg.get_by_role("heading", name="Revision history")).to_be_visible()
            dlg.get_by_role("button", name="View in timetable").click()
            expect(pane.get_by_text("BROWSER161", exact=True)).to_be_visible()
            pane.get_by_role("button", name="Sector details").click()
            expect(dlg.get_by_text("Instance ID")).to_be_visible()
            expect(dlg.get_by_text("America/New_York", exact=False).first).to_be_visible()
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
            pane.get_by_label("CSV contents").fill(valid)
            pane.get_by_role("button", name="Dry run", exact=True).click()
            pane.get_by_role("button", name="Import drafts").click()
            expect(pane.get_by_role("row").filter(has_text="Imported freight").get_by_text("draft", exact=True)).to_be_visible()
            pane.get_by_role("button", name="Rotations", exact=True).click()
            pane.get_by_role("button", name="New rotation").click()
            expect(dlg.get_by_label("Published service", exact=True).first).to_contain_text("Browser night freight")
            dlg.get_by_role("button", name="Close").click()

            observer = browser.new_context(base_url=base, viewport={"width": 390, "height": 844})
            observer.route("**/*", lambda route: route.continue_() if route.request.url.startswith(base) else route.abort())
            assert observer.request.post("/api/auth/login", data={"pilot_id": "PAC0097", "password": PASSWORD}).ok
            read = observer.new_page()
            read.on("pageerror", lambda error: errors.append(error.stack or str(error)))
            read.goto("/#staff")
            read.locator("#consentOk").click()
            read.get_by_role("tab", name="Operations").click()
            read.get_by_role("tab", name="Scheduled Operations Center").click()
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
