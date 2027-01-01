"""Chromium workspace, layout, authorization and feature confirmation on synthetic data."""
from contextlib import closing
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from threading import Thread

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from staff_navigation import open_staff_page, staff_page_link

expect.set_options(timeout=20000)
ROOT = Path(__file__).resolve().parent.parent
PASSWORD = "Synthetic-Staff-Workspace-2026"
if len(sys.argv) == 1:
    with tempfile.TemporaryDirectory(prefix="pac-staff-workspace-") as temp:
        shutil.copy2(ROOT / "data/runways.json", Path(temp) / "runways.json")
        sys.exit(subprocess.run([sys.executable, __file__, "--isolated"], cwd=ROOT,
                                env=dict(os.environ, PAC_DATA_DIR=temp, PAC_STAGING="1")).returncode)
sys.path.insert(0, str(ROOT))

import app as A
import auth
import company

owner = A.app.test_client()
assert owner.post("/api/auth/setup", json={"password": PASSWORD}).status_code == 200
with closing(A.db()) as con, con:
    for number, role in [(2, "Site Administrator"), (3, "Observer"), (4, "Scheduler"), (5, "Pilot")]:
        con.execute("""INSERT INTO pilots(id,name,status,staff,hub,checkride) VALUES(?,?,'Active',?,'KCVG','Passed')""",
                    (f"PAC{number:04}", "Synthetic " + role, int(number == 2)))
    company.assign(con, "PAC0003", "staff_observer")
    company.assign(con, "PAC0004", "scheduler")
for number in range(2, 6):
    auth._set_password(f"PAC{number:04}", PASSWORD)

server = make_server("127.0.0.1", 0, A.app, threaded=True)
Thread(target=server.serve_forever, daemon=True).start()
url = f"http://127.0.0.1:{server.server_port}"
evidence = os.environ.get("PAC_UX01_SCREENSHOTS")


def render(browser, number, route="staff", width=1440):
    context = browser.new_context(base_url=url, viewport={"width": width, "height": 920},
                                  device_scale_factor=1, color_scheme="light")
    context.route("**/*", lambda request: request.continue_() if request.request.url.startswith(url) else request.abort())
    context.add_init_script("localStorage.setItem('pac-consent','1')")
    if number:
        assert context.request.post("/api/auth/login", data={"pilot_id": f"PAC{number:04}", "password": PASSWORD}).ok
    page = context.new_page()
    page.set_default_timeout(15000)
    page.goto("/#" + route)
    return context, page


def capture(page, name):
    if evidence:
        directory = Path(evidence)
        directory.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=directory / f"{name}.jpg", type="jpeg", quality=86, animations="disabled")


def no_overflow(page):
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 2")


try:
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        desk, page = render(browser, 1)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        expect(page.locator("#staffNav [aria-current=page]")).to_have_attribute("data-st", "reviews")
        capture(page, "staff-desktop")
        shop = staff_page_link(page, "shopadmin")
        shop.focus()
        shop.press("Enter")
        expect(page.locator(".staff-breadcrumb")).to_contain_text("Shop Management")
        expect(page.get_by_role("region", name="Product table").locator("tbody tr")).to_have_count(25)
        page.get_by_role("button", name="Next", exact=True).click()
        expect(page.locator(".staff-table-pages")).to_contain_text("Page 2 of 2")
        page.get_by_label("Products per page").select_option("50")
        expect(page.get_by_role("region", name="Product table").locator("tbody tr")).to_have_count(40)
        page.get_by_role("searchbox", name="Search products").fill("aircraft")
        expect(page.locator(".staff-table-count")).to_be_visible()
        page.get_by_role("searchbox", name="Search products").fill("")
        capture(page, "shop-desktop")
        page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        expect(page.locator(".staff-menu-toggle")).to_be_in_viewport()
        page.locator(".staff-menu-toggle").click()
        expect(page.locator("#staffNav")).to_be_hidden()
        page.reload()
        expect(page.get_by_role("heading", name="Shop Management")).to_be_visible()
        expect(page.locator("#staffNav")).to_be_hidden()
        capture(page, "shop-collapsed")
        open_staff_page(page, "features")
        expect(page.get_by_role("heading", name="Feature Management")).to_be_visible()
        page.go_back()
        expect(page.get_by_role("heading", name="Shop Management")).to_be_visible()
        page.go_forward()
        expect(page.get_by_role("heading", name="Feature Management")).to_be_visible()
        capture(page, "features-desktop")
        page.get_by_role("button", name="Disable PAC Shop purchases").click()
        dialog = page.get_by_role("dialog", name="Disable PAC Shop purchases?")
        dialog.get_by_label("Reason").fill("Synthetic catalogue break")
        capture(page, "feature-confirmation")
        dialog.get_by_role("button", name="Confirm change").click()
        expect(page.locator(".staff-feature-feedback")).to_have_text("PAC Shop purchases disabled.")
        page.get_by_text("Recent feature changes", exact=True).click()
        expect(page.locator(".staff-feature-history")).to_contain_text("Synthetic catalogue break")
        capture(page, "feature-history")
        def set_feature(action):
            page.get_by_role("button", name=action, exact=True).click()
            confirm = page.get_by_role("dialog", name=action + "?")
            confirm.get_by_label("Reason").fill("Synthetic warehouse rollout")
            confirm.get_by_role("button", name="Confirm change").click()
            expect(confirm).not_to_be_visible()

        set_feature("Enable Unified Persistent Cargo")
        set_feature("Enable Soft warehouse capacity")
        soft = page.locator(".staff-feature").filter(has=page.get_by_role("heading", name="Soft warehouse capacity"))
        expect(soft).to_contain_text("Configured enabled")
        expect(soft.get_by_role("button", name="Disable Soft warehouse capacity")).to_be_visible()
        soft.get_by_role("link", name="Open workspace").click()
        expect(page.get_by_text("Soft capacity configured.", exact=False)).to_be_visible()
        page.go_back()
        expect(page.get_by_role("heading", name="Feature Management")).to_be_visible()
        set_feature("Enable Simplified daily scheduled demand")
        expect(soft.locator(".tag")).to_have_text("Enabled")
        soft.get_by_role("link", name="Open workspace").click()
        expect(page.locator(".cargo-summary").filter(has_text="Warehouse admission").first).to_contain_text("Soft")
        page.go_back()
        expect(page.get_by_role("heading", name="Feature Management")).to_be_visible()
        set_feature("Disable Soft warehouse capacity")
        set_feature("Disable Simplified daily scheduled demand")
        set_feature("Disable Unified Persistent Cargo")

        open_staff_page(page, "shopadmin")
        expect(page.locator("#staffBody")).to_contain_text("Shop closed")
        page.goto("/#staff")
        expect(page.get_by_role("heading", name="Shop Management")).to_be_visible()
        open_staff_page(page, "site")
        site_form = page.locator("#siteForm")
        expect(site_form).to_be_visible()
        # The PRA Pass settings load after the group connection panel finishes.
        # Measure navigation changes once the page's own settings have loaded.
        expect(page.locator("#ppUrl")).to_be_visible()
        site_form.locator("#site_tagline").fill("Unsaved synthetic headline")
        pending = []
        page.on("request", lambda request: pending.append(request.url) if "/api/" in request.url else None)
        page.wait_for_load_state("networkidle")
        pending.clear()
        toggle = page.get_by_role("button", name="Staff navigation")
        toggle.click()
        expect(toggle).to_have_attribute("aria-expanded", "false")
        page.set_viewport_size({"width": 390, "height": 844})
        expect(page.locator("#staffNav")).to_be_hidden()
        page.evaluate("window.scrollTo(0, 600)")
        page.wait_for_function("document.querySelector('.staff-toolbar').getBoundingClientRect().top <= 1")
        toggle.click()
        expect(page.locator("#staffNav")).to_be_visible()
        page.set_viewport_size({"width": 1920, "height": 1080})
        expect(page.locator("#staffNav")).to_be_hidden()
        toggle.click()
        expect(page.locator("#staffNav")).to_be_visible()
        expect(site_form.locator("#site_tagline")).to_have_value("Unsaved synthetic headline")
        assert not pending, pending
        no_overflow(page)
        assert not errors, errors
        desk.close()

        for width in (390, 768, 2560):
            context, responsive = render(browser, 2, "staff/features", width)
            expect(responsive.get_by_role("heading", name="Feature Management")).to_be_visible()
            no_overflow(responsive)
            if width < 840:
                expect(responsive.locator("#staffNav")).to_be_hidden()
                responsive.get_by_role("button", name="Staff navigation").press("Enter")
                expect(responsive.locator("#staffNav")).to_be_visible()
                responsive.locator("[data-st=features]").focus()
                responsive.keyboard.press("Escape")
                expect(responsive.get_by_role("button", name="Staff navigation")).to_be_focused()
                expect(responsive.locator("#staffNav")).to_be_hidden()
            capture(responsive, f"features-{width}")
            context.close()

        ob, observer = render(browser, 3, "staff/features")
        expect(observer.locator("#staffNav")).to_be_visible()
        expect(observer.locator("[data-st=features]")).to_have_count(0)
        expect(observer.locator(".staff-access-note")).to_contain_text("Read-only")
        open_staff_page(observer, "shopadmin")
        expect(observer.get_by_role("button", name="Create product")).to_be_disabled()
        expect(observer.get_by_role("button", name="Next", exact=True)).to_be_enabled()
        assert ob.request.get("/api/staff/features").status == 403
        ob.close()

        scope, scheduler = render(browser, 4, "staff/schedules")
        expect(scheduler.locator("#staffNav [aria-current=page]")).to_have_attribute("data-st", "schedules")
        expect(scheduler.locator("#staffNav [data-st=features]")).to_have_count(0)
        expect(scheduler.locator("#staffNav [data-st=roster]")).to_have_count(0)
        scope.close()

        regular, pilot = render(browser, 5, "staff/features")
        expect(pilot.locator("#view-home")).to_be_visible()
        assert regular.request.get("/api/staff/features").status == 403
        regular.close()
        guest, anonymous = render(browser, None, "staff/features")
        expect(anonymous.locator("#signinDlg")).to_be_visible()
        assert guest.request.get("/api/staff/features").status == 401
        guest.close()
        browser.close()
finally:
    server.shutdown()
print("ok  Chromium Staff shell, roles, routes, Shop and Feature Management")
