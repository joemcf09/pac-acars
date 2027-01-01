"""Browser exercise of single and reviewed bulk fleet artwork uploads."""
import os
import re
from pathlib import Path
import sys
import tempfile
from threading import Thread

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from test_fleet_profile_artwork import picture
from ux_04_fixtures import PASSWORD, fixtures

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
expect.set_options(timeout=20000)


def login(page, account):
    page.goto("/up")
    assert page.evaluate("""async ([pilot_id, password]) => (await fetch('/api/auth/login', {
        method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({pilot_id,password})
    })).ok""", [account, PASSWORD])


def open_context(browser, base, width, height, theme):
    context = browser.new_context(base_url=base, viewport={"width": width, "height": height})
    context.add_init_script(f"localStorage.setItem('pac-consent','1');localStorage.setItem('pac-theme','{theme}')")
    context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(base) else route.abort())
    return context


def file(name, color):
    return {"name": name, "mimeType": "image/png", "buffer": picture(color).getvalue()}


def capture(page, name):
    if target := os.environ.get("FLEET_ART_SCREENSHOTS"):
        folder = Path(target)
        folder.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=folder / (name + ".jpg"), type="jpeg", quality=85)


def editor(page, code):
    row = page.locator(f'[data-type="{code}"]')
    row.get_by_role("button", name="Actions for " + code).click()
    page.locator(".fleet-actions-menu:popover-open").get_by_role("button", name="Manage Profile Artwork").click()
    dialog = page.get_by_role("dialog", name="Profile Artwork · " + code)
    expect(dialog).to_be_visible()
    return row, dialog


def run():
    import app as A
    fixtures(A)
    server = make_server("127.0.0.1", 0, A.app, threaded=True)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=os.environ.get("PAC_CHROMIUM_EXECUTABLE"))
            with open_context(browser, base, 1440, 1000, "dark") as context:
                page = context.new_page()
                login(page, "PAC0001")
                page.on("dialog", lambda popup: popup.accept())
                page.goto("/#staff/types")
                row, dialog = editor(page, "B738F")
                expect(dialog.get_by_text("Packaged Default", exact=True)).to_be_visible()
                dialog.locator("[data-profile-file]").set_input_files(file("B738F.png", (220,30,40,255)))
                expect(dialog.get_by_text("1536 × 1024 · Transparency detected.")).to_be_visible()
                expect(dialog.get_by_role("button", name="Upload and Apply")).to_be_enabled()
                assert page.request.get("/api/fleet").json()["profile_artwork"]["B738F"]["source"] == "Packaged Default"
                capture(page, "single-preview")
                dialog.get_by_role("button", name="Upload and Apply").click()
                expect(row).to_contain_text("Custom Upload")
                page.goto("/#fleet")
                art = page.locator('[data-fleet-code="B738F"] [data-fleet-artwork]')
                expect(art).to_have_attribute("src", re.compile("/media/fleet-profile/B738F/"))
                expect(art).to_be_visible()
                assert art.evaluate("img => img.decode().then(() => img.naturalWidth > 0)")
                page.goto("/#staff/types")
                page.get_by_role("button", name="Bulk Upload Profile Artwork").click()
                bulk = page.get_by_role("dialog", name="Bulk Upload Profile Artwork")
                bulk.locator("[data-bulk-files]").set_input_files([file("B752F.png", (230,150,10,255)),
                    file("B722F.png", (30,180,160,255)), file("manual.png", (50,60,210,255))])
                expect(bulk.get_by_role("status")).to_have_text("2 of 3 ready for upload")
                assign = bulk.get_by_label("Aircraft type for manual.png")
                assign.select_option("B752F")
                expect(bulk.get_by_text("Duplicate assignment", exact=True)).to_have_count(2)
                expect(bulk.get_by_role("button", name="Apply reviewed uploads")).to_be_disabled()
                assign.select_option("B733F")
                expect(bulk.get_by_role("status")).to_have_text("3 of 3 ready for upload")
                capture(page, "bulk-review")
                bulk.get_by_role("button", name="Apply reviewed uploads").click()
                expect(bulk.get_by_role("status")).to_contain_text("3 applied · 0 failed")
                capture(page, "bulk-results")
                bulk.get_by_role("button", name="Close").click()
                expect(page.locator('[data-type="B722F"]')).to_contain_text("Custom Upload")
                expect(page.locator('[data-type="B733F"]')).to_contain_text("Custom Upload")
            with open_context(browser, base, 390, 844, "dark") as context:
                page = context.new_page()
                login(page, "PAC0001")
                page.on("dialog", lambda popup: popup.accept())
                page.goto("/#staff/types")
                row, dialog = editor(page, "B738F")
                expect(dialog.get_by_text("Custom Upload", exact=True)).to_be_visible()
                assert dialog.evaluate("d => d.getBoundingClientRect().width <= innerWidth")
                capture(page, "mobile-editor")
                dialog.get_by_role("button", name="Restore Packaged Default").click()
                expect(row).to_contain_text("Packaged Default")
            browser.close()
    finally:
        server.shutdown()
        thread.join()
    print("ok  single upload, public artwork, bulk duplicate and manual assignment, restore and mobile editor")


if __name__ == "__main__":
    if os.environ.get("PAC_DATA_DIR"):
        run()
    else:
        import shutil
        import subprocess
        with tempfile.TemporaryDirectory(prefix="pac-fleet-art-browser-") as temp:
            shutil.copy2(ROOT / "data/runways.json", Path(temp) / "runways.json")
            sys.exit(subprocess.run([sys.executable, __file__], cwd=ROOT,
                    env=dict(os.environ, PAC_DATA_DIR=temp, PAC_STAGING="1")).returncode)
