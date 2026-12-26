"""Chromium coverage for live Staff badges, responsive layout, and exact count descriptions."""
from contextlib import closing
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from threading import Thread
import time

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from staff_navigation import staff_page_link

ROOT = Path(__file__).resolve().parents[1]
PASSWORD = "Synthetic-Staff-Badges-2026"
SCREENSHOTS = os.environ.get("PAC_UX01C_SCREENSHOTS")
if len(sys.argv) == 1:
    with tempfile.TemporaryDirectory(prefix="pac-staff-badges-browser-") as data:
        shutil.copy2(ROOT / "data/runways.json", data)
        sys.exit(subprocess.run([sys.executable, __file__, "--isolated"], cwd=ROOT,
                                env=dict(os.environ, PAC_DATA_DIR=data, PAC_STAGING="1")).returncode)
sys.path.insert(0, str(ROOT))

import app as A

owner = A.app.test_client()
assert owner.post("/api/auth/setup", json={"password": PASSWORD}).status_code == 200
now = time.time()
with closing(A.db()) as con, con:
    con.executemany("INSERT INTO applications(submitted,name,email,hub,status) VALUES(?,?,?,'KCVG','Pending')",
                    [(now, name, email) for name, email in (
                        ("Synthetic Applicant A", "a@example.invalid"), ("Synthetic Applicant B", "b@example.invalid"))])
    con.executemany("""INSERT INTO pireps(pilot_id,filed_at,demo,source,review_status,detail,dep,arr,flight_number)
                       VALUES('PAC0001',?,0,?,'Pending','{}','KCVG','KMIA',?)""",
                    [(now, "Manual" if i % 2 else "ACARS", f"PAC{7200+i}") for i in range(102)])

server = make_server("127.0.0.1", 0, A.app, threaded=True)
Thread(target=server.serve_forever, daemon=True).start()
url = f"http://127.0.0.1:{server.server_port}"
expect.set_options(timeout=20000)


def screenshot(page, name):
    if SCREENSHOTS:
        directory = Path(SCREENSHOTS)
        directory.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=directory / f"{name}.jpg", type="jpeg", quality=86, animations="disabled")


def count(control):
    return control.locator(":scope > .staff-nav-count")


def no_overflow(page):
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 2")


try:
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        context = browser.new_context(base_url=url, viewport={"width": 1440, "height": 920}, color_scheme="light")
        context.route("**/*", lambda r: r.continue_() if r.request.url.startswith(url) else r.abort())
        context.add_init_script("""localStorage.setItem('pac-consent','1');
                                  localStorage.setItem('pac-staff-PAC0001-groups','personnel');""")
        assert context.request.post("/api/auth/login", data={"pilot_id": "PAC0001", "password": PASSWORD}).ok
        page = context.new_page()
        requests = []
        browser_errors = []
        pending_notifications = []
        page.on("pageerror", lambda error: browser_errors.append(str(error)))
        page.on("console", lambda msg: browser_errors.append(msg.text) if msg.type == "error" and not msg.text.startswith("Failed to load resource:") else None)
        page.on("request", lambda request: requests.append(request.url))
        endpoint = url + "/api/staff/notifications"
        page.route(endpoint, pending_notifications.append, times=1)
        page.goto("/#staff/features")
        try:
            expect(page.get_by_role("heading", name="Feature Management")).to_be_visible(timeout=45000)
        except AssertionError as error:
            api_paths = [request.removeprefix(url) for request in requests if "/api/" in request]
            raise AssertionError(f"Staff workspace did not load. API requests: {api_paths}. "
                                 f"Messages: {browser_errors}, {page.locator('#toast').text_content()}") from error
        applications = staff_page_link(page, "applications")
        reviews = staff_page_link(page, "reviews")
        transfers = staff_page_link(page, "transfers")
        personnel = page.locator("[data-staff-group=personnel]")
        toggle = page.get_by_role("button", name="Staff navigation")
        expect(count(applications)).to_be_hidden()
        # The page renders even when the first badge request is held back.
        assert len(pending_notifications) == 1
        pending_notifications.pop().continue_()
        expect(count(applications)).to_have_text("2")
        expect(count(applications)).to_be_visible()
        expect(count(reviews)).to_have_text("99+")
        expect(reviews).to_have_accessible_description("PIREPs awaiting review · 102")
        expect(personnel).to_have_accessible_description("outstanding actions · 104")
        expect(count(transfers)).to_be_hidden()
        expect(page.locator("[data-st=acmi]")).to_have_count(0)
        assert requests.count(endpoint) == 1, requests
        assert url + "/api/staff/overview" not in requests
        screenshot(page, "staff-badges-desktop-light")

        personnel.click()
        expect(applications).to_be_hidden()
        expect(count(personnel)).to_be_visible()
        expect(personnel).to_have_accessible_description("outstanding actions · 104")
        screenshot(page, "staff-badges-group-collapsed")
        toggle.click()
        expect(page.locator("#staffNav")).to_be_hidden()
        expect(toggle).to_have_accessible_description("outstanding actions · 104")
        toggle.click()
        personnel.click()
        assert requests.count(endpoint) == 1

        applications.click()
        expect(page.locator("#staffBody")).to_contain_text("Synthetic Applicant A")
        expect(count(applications)).to_have_text("2")
        page.locator("[data-act=reject][data-app]").first.click()
        expect(page.locator("#letterDlg")).to_be_visible()
        expect(count(applications)).to_have_text("1")
        expect(personnel).to_have_accessible_description("outstanding actions · 103")
        page.keyboard.press("Escape")
        page.locator("[data-act=approve][data-app]").click()
        expect(page.locator("#letterDlg")).to_be_visible()
        expect(count(applications)).to_be_hidden()
        expect(personnel).to_have_accessible_description("outstanding actions · 102")
        page.keyboard.press("Escape")

        with closing(A.db()) as con, con:
            con.execute("UPDATE pireps SET review_status='Accepted' WHERE flight_number='PAC7200'")
            con.execute("UPDATE pireps SET review_status='Rejected' WHERE flight_number='PAC7201'")
        page.evaluate("window.dispatchEvent(new Event('focus'))")
        expect(reviews).to_have_accessible_description("PIREPs awaiting review · 100")
        expect(page.locator("#staffBody")).to_contain_text("Synthetic Applicant A")

        staff_page_link(page, "features").click()
        expect(page.get_by_role("heading", name="Feature Management")).to_be_visible()
        for width in (768, 390):
            page.set_viewport_size({"width": width, "height": 844})
            expect(page.locator("#staffNav")).to_be_hidden()
            expect(toggle).to_have_accessible_description("outstanding actions · 100")
            no_overflow(page)
        page.emulate_media(color_scheme="dark")
        page.evaluate("localStorage.setItem('pac-theme','dark'); applyTheme()")
        screenshot(page, "staff-badges-mobile-dark-compact")
        toggle.press("Enter")
        expect(page.locator("#staffNav")).to_be_visible()
        expect(count(reviews)).to_be_visible()
        no_overflow(page)
        assert not browser_errors, browser_errors
        screenshot(page, "staff-badges-mobile-dark")
        reviews.focus()
        page.keyboard.press("Escape")
        expect(toggle).to_be_focused()
        expect(page.locator("#staffNav")).to_be_hidden()
        page.set_viewport_size({"width": 2560, "height": 1080})
        expect(count(reviews)).to_be_visible()
        no_overflow(page)
        browser.close()
finally:
    server.shutdown()
print("ok  Chromium Staff badges, workflow updates, refocus, exact values, and responsive navigation")
