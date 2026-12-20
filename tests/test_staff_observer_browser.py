"""Small Chromium acceptance check for observer navigation and additive controls."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from threading import Thread

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

ROOT = Path(__file__).resolve().parent.parent
PASSWORD = "Synthetic-Observer-2026"
if len(sys.argv) == 1:
    with tempfile.TemporaryDirectory(prefix="pac-observer-browser-") as temp:
        data = Path(temp) / "data"
        data.mkdir()
        shutil.copy2(ROOT / "data" / "runways.json", data / "runways.json")
        sys.exit(subprocess.run([sys.executable, __file__, "--isolated"], cwd=ROOT,
                                env=dict(os.environ, PAC_DATA_DIR=str(data))).returncode)
sys.path.insert(0, str(ROOT))

import app as A  # noqa: E402
import auth  # noqa: E402
import company  # noqa: E402
import hoppie  # noqa: E402

staff = A.app.test_client()
assert staff.post("/api/auth/setup", json={"password": PASSWORD}).status_code == 200
with A.db() as con:
    for number in (2, 3):
        con.execute("INSERT INTO pilots(id,name,email,hub,joined,status,checkride,staff) VALUES(?,?,?,?,?,?,?,0)",
                    (f"PAC{number:04d}", f"Browser Pilot {number}", f"browser{number}@example.invalid", "KCVG", 1767225600, "Active", "Passed"))
    company.assign(con, "PAC0002", "staff_observer")
    company.assign(con, "PAC0003", "staff_observer")
    company.assign(con, "PAC0003", "dispatcher")
    con.execute("UPDATE hoppie_station_policy SET enabled=1 WHERE station='PACOPS'")
for number in (2, 3):
    auth._set_password(f"PAC{number:04d}", PASSWORD)
hoppie.save_logon(A.DATA, "SYNTHETICHOPPIECODE")
A.save_json(A.SETTINGS_PATH, {**A.settings(), "group_feed_key": "SYNTHETIC-GROUP-KEY",
                                 "pra_pass_secret": "SYNTHETIC-PRA-SECRET"})

server = make_server("127.0.0.1", 0, A.app, threaded=True)
thread = Thread(target=server.serve_forever, daemon=True)
thread.start()
url = f"http://127.0.0.1:{server.server_port}"
images = Path(os.environ["PAC_OBSERVER_SCREENSHOTS"]) if os.environ.get("PAC_OBSERVER_SCREENSHOTS") else None
if images:
    images.mkdir(parents=True, exist_ok=True)


def signin(browser, pilot):
    context = browser.new_context(base_url=url, viewport={"width": 1440, "height": 980})
    context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url) else route.abort())
    response = context.request.post("/api/auth/login", data={"pilot_id": pilot, "password": PASSWORD})
    assert response.ok, (pilot, response.status)
    page = context.new_page()
    page.set_default_timeout(12000)
    page.goto(url + "/#staff")
    expect(page.locator("#staffRoot h1")).to_have_text("Staff", timeout=30000)
    consent = page.locator("#consentOk")
    if consent.is_visible():
        consent.click()
    return context, page


try:
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        context, page = signin(browser, "PAC0002")
        expect(page.locator("#staffRoot")).to_contain_text("Staff Observer — Read-only access")
        page.locator('[data-sg="Company"]').click()
        expect(page.locator('[data-st="ceo"]')).to_be_visible()
        expect(page.locator('[data-st="market"]')).to_be_visible()
        expect(page.locator('[data-st="roles"]')).to_be_visible()
        page.locator('[data-st="roles"]').click()
        expect(page.locator("#rolePermissionMatrix")).to_be_visible()
        if images and os.environ.get("PAC_ROLES_BASELINE"):
            # Render the exact baseline Roles function against the same synthetic
            # data, then restore the current view for like-for-like screenshots.
            old = subprocess.check_output(["git", "show", os.environ["PAC_ROLES_BASELINE"] + ":static/app/13-company.js"], cwd=ROOT).decode("utf-8")
            old = old[old.index("async function staffRoles()") : old.index("async function staffRelief(")]
            page.evaluate("src => new Function(src + ';return staffRoles()')()", old)
            expect(page.locator("#staffBody")).to_contain_text("What they own")
            page.screenshot(path=str(images / "roles-before.png"), animations="disabled")
            page.evaluate("() => staffRoles()")
            expect(page.locator("#rolePermissionMatrix")).to_be_visible()
        expect(page.locator("#staffBody")).to_contain_text("No additional software permissions")
        expect(page.locator("#staffBody")).to_contain_text("Staff panel — read-only")
        expect(page.locator("#roGo")).to_have_count(0)
        if images:
            page.screenshot(path=str(images / "roles-after.png"), animations="disabled")
        page.locator("#rolePermissionMatrix summary").click()
        expect(page.locator("#rolePermissionTable")).to_be_visible()
        expect(page.locator("#rolePermissionTable")).to_contain_text("Full Staff (no role)")
        expect(page.locator("#rolePermissionTable")).to_contain_text("Restricted / Conditional")
        assert page.locator("#rolePermissionTable").evaluate("el => el.scrollWidth > el.parentElement.clientWidth")
        if images:
            page.screenshot(path=str(images / "roles-matrix-after.png"), animations="disabled")
        page.locator('[data-st="ceo"]').click()
        expect(page.locator("#ceoPost")).to_be_disabled()
        page.locator('[data-sg="Settings"]').click()
        page.locator('[data-st="site"]').click()
        expect(page.locator("#site_tagline")).to_have_value(A.va.DEFAULT_SITE["tagline"])
        expect(page.locator("#site_tagline")).to_be_disabled()
        expect(page.locator("#grpKey")).to_have_value("********")
        expect(page.locator("#ppSecret")).to_have_value("********")
        if images:
            page.screenshot(path=str(images / "observer-read-only.png"), full_page=False, animations="disabled")
        page.locator('[data-st="shopadmin"]').click()
        expect(page.locator("[data-shop-new]")).to_be_disabled()
        expect(page.locator(".shop-management-filters input")).to_be_enabled()
        page.locator('[data-st="programmes"]').click()
        expect(page.get_by_role("heading", name="Tours & Rotations")).to_be_visible()
        page.locator("[data-kind]").select_option("tour")
        page.locator("[data-state]").select_option("published")
        page.locator("[data-query]").fill("PAC9101")
        expect(page.locator("[data-programme-inspect]")).to_have_count(1)
        page.get_by_role("button", name="Inspect").click()
        expect(page.locator(".programme-editor")).to_contain_text("PAC9101")
        expect(page.locator("[data-save], [data-new], [data-duplicate]")).to_have_count(0)
        page.get_by_role("button", name="Close", exact=True).click()
        expect(page.locator(".programme-editor")).not_to_be_visible()
        assert "csrf" not in context.request.get("/api/staff/programmes").json()
        page.locator('[data-sg="Operations"]').click()
        page.locator('[data-st="hoppie"]').click()
        expect(page.locator("#hccTitle")).to_have_text("Hoppie Communications Center")
        expect(page.locator("#hccCompose")).to_be_disabled()
        expect(page.locator("#hccRefresh")).to_be_enabled()
        with A.db() as con:
            company.unassign(con, "PAC0002", "staff_observer")
        assert context.request.get("/api/staff/programmes").status == 403
        page.reload()
        # Revocation may redirect the active tab before reload. Verify that
        # reload lands on an ordinary pilot view in either navigation order.
        expect(page.locator("#view-home:visible, #view-dashboard:visible")).to_be_visible()
        expect(page.locator("#view-staff")).not_to_be_visible()
        expect(page.locator('#mainNav [data-view="staff"]')).to_be_hidden()
        context.close()

        context, page = signin(browser, "PAC0003")
        expect(page.locator("#staffRoot")).to_contain_text("assigned management roles remain available")
        page.locator('[data-sg="Operations"]').click()
        page.locator('[data-st="hoppie"]').click()
        expect(page.locator("#hccTitle")).to_have_text("Hoppie Communications Center")
        expect(page.locator("#hccCompose")).to_be_enabled()
        if images:
            page.screenshot(path=str(images / "observer-dispatcher.png"), full_page=False, animations="disabled")
        context.close()

        context, page = signin(browser, "PAC0001")
        page.locator('[data-sg="Company"]').click()
        page.locator('[data-st="ceo"]').click()
        expect(page.locator("#ceoPost")).to_be_enabled()
        page.locator('[data-sg="Settings"]').click()
        page.locator('[data-st="shopadmin"]').click()
        expect(page.locator("[data-shop-new]")).to_be_enabled()
        context.close()
        browser.close()
    print("STAFF OBSERVER BROWSER TEST PASSED")
finally:
    server.shutdown()
    thread.join(timeout=5)
