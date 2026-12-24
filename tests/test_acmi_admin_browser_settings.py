"""Exercise the shared ACMI administration control and Staff navigation."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from threading import Thread

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

ROOT = Path(__file__).resolve().parents[1]
if len(sys.argv) == 1:
    with tempfile.TemporaryDirectory(prefix="pac-acmi-settings-browser-") as data:
        shutil.copy2(ROOT / "data/runways.json", data)
        sys.exit(subprocess.run([sys.executable, __file__, "--isolated"], cwd=ROOT,
                                env=dict(os.environ, PAC_DATA_DIR=data, PAC_STAGING="1")).returncode)
sys.path.insert(0, str(ROOT))

import app as A
import auth
import relief
import weather

relief.fetch_gdacs = lambda *_: []
weather.metars = lambda *_, **__: {}
PASSWORD = "Synthetic-ACMI-Toggle-2027"
owner = A.app.test_client()
assert owner.post("/api/auth/setup", json={"password": PASSWORD}).status_code == 200
with A.db() as con:
    con.execute("INSERT INTO pilots(id,name,status) VALUES ('PAC0002','Synthetic Observer','Active')")
    con.execute("INSERT INTO pilots(id,name,status) VALUES ('PAC0003','Synthetic Site Administrator','Active')")
auth._set_password("PAC0002", PASSWORD)
auth._set_password("PAC0003", PASSWORD)
csrf = owner.get("/api/staff/roles").json["csrf_token"]
assert owner.post("/api/staff/roles", headers={"X-Role-CSRF": csrf},
                  json={"pilot_id": "PAC0002", "role": "staff_observer"}).status_code == 200
revision = owner.get("/api/staff/roles/access/PAC0003").json["authority_revision"]
assert owner.post("/api/staff/roles/authority", headers={"X-Role-CSRF": csrf},
                  json={"pilot_id": "PAC0003", "staff": True, "confirmed": True, "revision": revision,
                        "reason": "Synthetic ACMI maintenance coverage"}).status_code == 200

server = make_server("127.0.0.1", 0, A.app, threaded=True)
thread = Thread(target=server.serve_forever, daemon=True)
thread.start()
base = f"http://127.0.0.1:{server.server_port}"


def open_staff(browser, pid="PAC0001", width=1440):
    context = browser.new_context(base_url=base, viewport={"width": width, "height": 960})
    context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(base) else route.abort())
    assert context.request.post("/api/auth/login", data={"pilot_id": pid, "password": PASSWORD}).ok
    page = context.new_page()
    page.goto("/#staff")
    consent = page.locator("#consentOk")
    if consent.is_visible():
        consent.click()
    expect(page.locator("#staffRoot h1").first).to_have_text("Staff", timeout=30000)
    return context, page


def open_settings(page):
    from staff_navigation import open_staff_page
    open_staff_page(page, "features")
    return page.locator("[data-feature-acmi]")


def expect_contracts(page, available):
    if page.locator(".staff-workspace").count():
        from staff_navigation import open_staff_group
        open_staff_group(page, "Cargo & Commercial")
        expect(page.locator('#staffRoot a[data-st="acmi"]')).to_have_count(int(available))
    else:
        page.get_by_role("tab", name="Company", exact=True).click()
        expect(page.get_by_role("tab", name="ACMI Contracts", exact=True)).to_have_count(int(available))


try:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        _, page = open_staff(browser)
        errors = []
        page.on("pageerror", lambda error: errors.append(error.stack))
        expect_contracts(page, False)
        control = open_settings(page)
        status = control.locator("#acmiSettingsStatus")
        expect(status).to_have_text("Administration is disabled.")
        control.get_by_role("button", name="Enable administration").click()
        confirm = control.get_by_role("dialog")
        confirm.get_by_role("button", name="Cancel").click()
        expect(status).to_have_text("Administration is disabled.")
        control.get_by_role("button", name="Enable administration").click()
        confirm.get_by_role("button", name="Confirm enable").click()
        expect(status).to_have_text("Administration is enabled.")
        expect_contracts(page, True)

        observer, observer_page = open_staff(browser, "PAC0002")
        assert observer.request.get("/api/staff/acmi/settings").status == 403
        expect(observer_page.get_by_role("link", name="ACMI Contract Administration")).to_have_count(0)
        expect(observer_page.get_by_role("button", name="Disable administration")).to_have_count(0)

        mobile, mobile_page = open_staff(browser, "PAC0003", width=390)
        mobile_page.on("pageerror", lambda error: errors.append(error.stack))
        control = open_settings(mobile_page)
        status = control.locator("#acmiSettingsStatus")
        expect(status).to_have_text("Administration is enabled.")
        control.get_by_role("button", name="Disable administration").click()
        confirm = control.get_by_role("dialog")
        expect(confirm.get_by_text("Existing aircraft commitments", exact=False)).to_be_visible()
        mobile_page.route("**/api/staff/acmi/settings",
                          lambda route: route.fulfill(status=500, json={"error": "Synthetic save failure."}), times=1)
        confirm.get_by_role("button", name="Confirm disable").click()
        expect(confirm.get_by_role("alert")).to_have_text("Synthetic save failure.")
        assert mobile.request.get("/api/staff/acmi/settings").json()["enabled"] is True
        confirm.get_by_role("button", name="Confirm disable").click()
        expect(status).to_have_text("Administration is disabled.")
        expect(mobile_page.locator("#toast")).to_have_text("ACMI administration disabled.")
        mobile_page.get_by_text("Recent feature changes", exact=True).click()
        expect(mobile_page.locator(".staff-feature-history")).to_contain_text("Enabled → Disabled")
        expect(mobile_page.locator(".staff-feature-history")).to_contain_text("PAC0003")
        mobile_page.reload()
        expect(status).to_have_text("Administration is disabled.")
        expect_contracts(mobile_page, False)
        page.evaluate("refreshStaffAuthorization()")
        expect_contracts(page, False)
        assert not errors, errors
        browser.close()
finally:
    server.shutdown()
    thread.join()
