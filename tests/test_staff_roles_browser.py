"""Chromium acceptance of Staff Roles, scoped navigation and authorization refresh."""
from staff_navigation import open_staff_group, open_staff_page

import hashlib
import json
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
PASSWORD = "Synthetic-Roles-Browser-2026"
if len(sys.argv) == 1:
    with tempfile.TemporaryDirectory(prefix="pac-roles-browser-") as temp:
        data = Path(temp) / "data"
        data.mkdir()
        shutil.copy2(ROOT / "data" / "runways.json", data / "runways.json")
        sys.exit(subprocess.run([sys.executable, __file__, "--isolated"], cwd=ROOT,
                                env=dict(os.environ, PAC_DATA_DIR=str(data))).returncode)
sys.path.insert(0, str(ROOT))

import app as A
import auth
import company
import relief

relief.fetch_gdacs = lambda *_: []

owner = A.app.test_client()
assert owner.post("/api/auth/setup", json={"password": PASSWORD}).status_code == 200
with A.db() as con:
    con.execute("""INSERT INTO pilots(id,name,email,hub,joined,status,checkride,staff)
        VALUES ('PAC0002','Morgan Lee','morgan@example.invalid','KCVG',1767225600,'Active','Passed',0)""")
    con.executemany("""INSERT INTO pilots(id,name,status,staff) VALUES (?,?,'Active',0)""",
                    (("PAC0003", "Casey Patel"), ("PAC0004", "Jamie Chen")))
    company.assign(con, "PAC0003", "staff_observer")
for pid in ("PAC0002", "PAC0003", "PAC0004"):
    auth._set_password(pid, PASSWORD)

server = make_server("127.0.0.1", 0, A.app, threaded=True)
thread = Thread(target=server.serve_forever, daemon=True)
thread.start()
url = f"http://127.0.0.1:{server.server_port}"
images = Path(os.environ["PAC_ROLE_SCREENSHOTS"]) if os.environ.get("PAC_ROLE_SCREENSHOTS") else None
if images:
    images.mkdir(parents=True, exist_ok=True)


def signin(browser, pilot, view):
    context = browser.new_context(base_url=url, viewport={"width": 1440, "height": 1000})
    context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url) else route.abort())
    response = context.request.post("/api/auth/login", data={"pilot_id": pilot, "password": PASSWORD})
    assert response.ok, (pilot, response.status)
    page = context.new_page()
    page.set_default_timeout(12000)
    page.goto(url + "/#" + view)
    consent = page.locator("#consentOk")
    if consent.is_visible():
        consent.click()
    return context, page


def screenshot(page, name):
    if images:
        page.screenshot(path=str(images / name), animations="disabled", full_page=name.startswith("01-"))


def role_row(page, title):
    return page.locator("#staffRoleTable tbody tr").filter(has_text=title)


try:
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        owner_context, page = signin(browser, "PAC0001", "staff")
        expect(page.locator("#staffRoot .staff-heading h1")).to_have_text("Staff", timeout=30000)
        open_staff_group(page, "Company")
        open_staff_page(page, "roles")
        expect(role_row(page, "Chief Executive Officer")).to_contain_text("Protected")
        page.get_by_role("button", name="Create role").click()
        dlg = page.get_by_role("dialog", name="Create role")
        dlg.get_by_label("Display title").fill("Cargo Operations Manager")
        dlg.get_by_label("Weekly stipend (USD)").fill("1250.50")
        dlg.get_by_label("Position description").fill("Coordinate cargo campaigns and relief operations.")
        dlg.get_by_label("Operational responsibilities").fill("Review active campaigns and outstanding relief drafts.")
        dlg.get_by_label("Playbook guidance").fill("Confirm readiness before publishing and record handoffs in Crew Mail.")
        dlg.locator('input[value="cargo.campaigns.manage"]').check()
        dlg.locator('input[value="cargo.relief.manage"]').check()
        dlg.get_by_role("button", name="Create role").click()
        expect(role_row(page, "Cargo Operations Manager")).to_contain_text("$1,250.50")
        expect(role_row(page, "Cargo Operations Manager")).to_contain_text("Cargo campaigns, Relief drafts")
        expect(page.locator("#toast")).to_be_hidden(timeout=8000)

        page.get_by_role("button", name="Assignments", exact=True).click()
        page.locator("#roleAssign").get_by_label("Pilot ID", exact=True).fill("PAC0002")
        page.locator("#roleAssign select").select_option(label="Cargo Operations Manager")
        page.get_by_label("Assignment note").fill("Primary contact for relief campaign planning")
        page.get_by_role("button", name="Review assignment").click()
        dlg = page.get_by_role("dialog", name="Effective access preview")
        expect(dlg).to_contain_text("Gains Cargo campaigns, Relief drafts")
        dlg.get_by_role("button", name="Assign role", exact=True).click()
        expect(page.locator("#roleWorkspace")).to_contain_text("Morgan Lee")
        page.locator('[data-access-pilot="PAC0002"]').click()
        expect(dlg).to_contain_text("From Cargo Operations Manager")
        expect(dlg).to_contain_text("$1,250.50")
        screenshot(page, "04-effective-access.png")
        dlg.get_by_role("button", name="Close", exact=True).click()

        page.get_by_role("button", name="Manage Roles").click()
        page.get_by_label("Search roles").fill("cargo")
        expect(role_row(page, "Cargo Operations Manager")).to_contain_text("1")
        expect(role_row(page, "Chief Pilot")).to_have_count(0)
        page.get_by_label("Search roles").clear()
        screenshot(page, "01-role-catalogue.png")
        page.get_by_role("button", name="Permissions Matrix").click()
        matrix = page.locator("#rolePermissionTable")
        expect(matrix).to_contain_text("Site Administrator (account authority)")
        expect(matrix).to_contain_text("Cargo Operations Manager")
        expect(matrix).to_contain_text("Fleet acquisition approval")
        assert matrix.evaluate("el => el.scrollWidth > el.parentElement.clientWidth")
        matrix.evaluate("""el => {
          const viewport = el.parentElement;
          const cargo = [...el.querySelectorAll('th[scope=rowgroup]')].find(th => th.textContent === 'Cargo');
          viewport.scrollLeft = el.scrollWidth;
          viewport.scrollTop = cargo.offsetTop - el.tHead.offsetHeight;
        }""")
        screenshot(page, "03-permissions-matrix.png")
        matrix.get_by_role("button", name="Cargo Operations Manager").click()
        edit = page.get_by_role("dialog", name="Edit Cargo Operations Manager")
        page.evaluate("localStorage.setItem('pac-theme', 'dark'); applyTheme()")
        expect(page.locator("html")).to_have_attribute("data-theme", "dark")
        expect(edit.get_by_text("Role administration", exact=True)).to_be_visible()
        expect(edit.locator(".role-cap").filter(has_text="Role administration").locator("input")).to_be_disabled()
        screenshot(page, "02-role-editor.png")

        pilot_context, pilot = signin(browser, "PAC0002", "operations")
        expect(pilot.locator("#opsRoot h1")).to_have_text("Ops desk", timeout=30000)
        expect(pilot.locator("#opsRoot [data-otab]")).to_have_count(2)
        expect(pilot.locator("#opsRoot [data-otab='campaigns']")).to_be_visible()
        assert pilot_context.request.get("/api/staff/cargo-campaigns").ok
        assert pilot_context.request.get("/api/staff/events").status == 403
        edit.locator('input[value="cargo.campaigns.manage"]').uncheck()
        edit.get_by_role("button", name="Review changes").click()
        expect(edit).to_contain_text("Loses Cargo campaigns")
        expect(edit).to_contain_text("Impact on 1 assigned pilot")
        edit.get_by_role("button", name="Save changes").click()
        expect(edit).not_to_be_visible()
        assert pilot_context.request.get("/api/staff/cargo-campaigns").status == 403
        assert pilot_context.request.get("/api/staff/relief").ok
        pilot.evaluate("window.dispatchEvent(new Event('focus'))")
        expect(pilot.locator("#opsRoot [data-otab]")).to_have_count(1)
        expect(pilot.locator("#opsRoot [data-otab='relief']")).to_be_visible()

        page.get_by_role("button", name="Manage Roles").click()
        role_row(page, "Cargo Operations Manager").get_by_role("button", name="Retire").click()
        lifecycle = page.get_by_role("dialog", name="Retire Cargo Operations Manager")
        expect(lifecycle).to_contain_text("Loses Relief drafts")
        lifecycle.get_by_role("button", name="Retire role").click()
        expect(role_row(page, "Cargo Operations Manager")).to_contain_text("Retired")
        pilot.evaluate("window.dispatchEvent(new Event('focus'))")
        expect(pilot.locator("#view-home")).to_be_visible()
        assert pilot_context.request.get("/api/staff/relief").status == 403

        page.get_by_role("button", name="Audit history").click()
        audit = page.get_by_role("dialog", name="Role audit history")
        expect(audit).to_contain_text("retire")
        expect(audit).to_contain_text("assign")
        audit.get_by_role("button", name="Close").click()

        page.get_by_role("button", name="Account Authority").click()
        page.get_by_label("Pilot name or ID").fill("Morgan")
        page.get_by_role("button", name="Search pilots").click()
        page.get_by_role("button", name="Morgan Lee · PAC0002").click()
        details = page.locator("#authorityDetails")
        expect(details.locator("dd").nth(1)).to_have_text("Not assigned")
        expect(details).to_contain_text("Cargo Operations Manager (retired)")
        screenshot(page, "05-account-authority.png")
        details.get_by_role("button", name="Grant Site Administrator").click()
        dlg = page.get_by_role("dialog", name="Grant Site Administrator")
        expect(dlg).to_contain_text("Broad website administration")
        dlg.get_by_label("Administrative reason").fill("Synthetic website administration handoff")
        dlg.get_by_label("I confirm this authority change.").check()
        screenshot(page, "06-confirm-authority.png")
        dlg.get_by_role("button", name="Grant Site Administrator").click()
        expect(details).to_contain_text("Site Administrator granted.")

        assert pilot_context.request.get("/api/staff/overview").ok
        pilot.evaluate("refreshStaffAuthorization()")
        pilot.evaluate("show('staff')")
        expect(pilot.locator("#staffRoot .staff-heading h1")).to_have_text("Staff", timeout=30000)
        open_staff_group(pilot, "Company")
        expect(pilot.locator('[data-st="roles"], [data-st="ceo"], [data-st="market"]')).to_have_count(0)
        expect(pilot.get_by_role("button", name="Account Authority")).to_have_count(0)
        assert pilot_context.request.get("/api/staff/roles/authority").status == 403
        assert pilot_context.request.post("/api/staff/market/order", data={}).status == 403
        open_staff_group(pilot, "Personnel")
        open_staff_page(pilot, "support")
        pilot.locator("#supportPilot").select_option("PAC0002")
        expect(pilot.locator("#supportResult")).to_contain_text("Site Administrator")
        screenshot(pilot, "07-site-administrator-without-ceo.png")

        # Exercise the real Downloads controls, including the browser's signed
        # multipart upload and the use of the new release by ordinary pilots.
        page.evaluate("show('downloads')")
        publish = page.get_by_role("button", name="Publish build")
        expect(publish).to_be_visible()
        name = "PAC-ACARS-Setup-9.9.9.exe"
        contents = b"MZ-synthetic-release"
        checksum = hashlib.sha256(contents).hexdigest()
        manifest = {"version": "9.9.9", "platform": "windows", "arch": "x86_64",
                    "revision": "a" * 40, "release_date": "2026-12-01", "sha256": checksum}
        page.locator("#acarsUp").set_input_files({"name": name, "mimeType": "application/octet-stream",
                                                "buffer": contents})
        page.locator("#acarsProof").set_input_files({"name": name + ".json", "mimeType": "application/json",
                                                   "buffer": json.dumps(manifest).encode()})
        expect(page.get_by_role("button", name="Remove " + name)).to_have_count(0)
        publish.click()
        expect(page.get_by_role("button", name="Remove " + name)).to_be_visible(timeout=15000)
        pilot.evaluate("show('downloads')")
        expect(pilot.get_by_role("link", name="Download Installer")).to_be_visible()
        pilot.get_by_text("SHA-256 checksum and source revision").click()
        expect(pilot.get_by_text(checksum, exact=True)).to_be_visible()
        expect(pilot.locator("#acarsUp, [data-acars-del]")).to_have_count(0)
        expect(pilot.locator("#dlForm")).to_be_visible()  # ordinary staff uploads are independent
        assert pilot_context.request.get("/api/acars/build/" + name).body() == b"MZ-synthetic-release"
        assert pilot_context.request.get("/api/staff/acars/build").status == 403
        page.once("dialog", lambda dialog: dialog.accept())
        page.get_by_role("button", name="Remove " + name).click()
        expect(page.get_by_role("button", name="Remove " + name)).to_have_count(0)
        assert pilot_context.request.get("/api/acars/build/" + name).status == 404
        pilot.evaluate("show('staff')")
        expect(pilot.locator("#staffRoot .staff-heading h1")).to_have_text("Staff")
        page.evaluate("show('staff')")
        expect(page.get_by_role("button", name="Account Authority")).to_be_visible()
        page.get_by_label("Pilot name or ID").fill("Morgan")
        page.get_by_role("button", name="Search pilots").click()
        page.get_by_role("button", name="Morgan Lee · PAC0002").click()

        for pid, view in (("PAC0003", "staff"), ("PAC0004", "dashboard")):
            context, tab = signin(browser, pid, view)
            if view == "staff":
                expect(tab.locator("#staffRoot .staff-heading h1")).to_have_text("Staff", timeout=30000)
                open_staff_group(tab, "Company")
                open_staff_page(tab, "roles")
                expect(tab.get_by_role("button", name="Permissions Matrix")).to_be_visible()
            expect(tab.get_by_role("button", name="Account Authority")).to_have_count(0)
            assert context.request.post("/api/staff/roles/authority", data={}).status == 403
            context.close()

        details.get_by_role("button", name="Revoke Site Administrator").click()
        dlg = page.get_by_role("dialog", name="Revoke Site Administrator")
        dlg.get_by_label("Administrative reason").fill("Synthetic handoff complete")
        dlg.get_by_label("I confirm this authority change.").check()
        dlg.get_by_role("button", name="Revoke Site Administrator").click()
        expect(details).to_contain_text("Site Administrator revoked.")
        assert pilot_context.request.get("/api/staff/overview").status == 403
        pilot.evaluate("window.dispatchEvent(new Event('focus'))")
        expect(pilot.locator("#view-home")).to_be_visible()
        pilot_context.close()
        owner_context.close()
        browser.close()
    print("  ok  Chromium catalogue, editor, matrix, assignments, preview, audit and live navigation refresh")
finally:
    server.shutdown()
    thread.join()
