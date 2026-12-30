"""Chromium exercise of the fleet economics preview and activation in the existing Staff workspace."""
from contextlib import closing
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

ROOT = Path(os.environ.get("FIN03_SOURCE", Path(__file__).resolve().parents[1])).resolve()
if len(sys.argv) == 1:
    with TemporaryDirectory(prefix="pac-fin03-browser-") as data:
        shutil.copyfile(ROOT / "data" / "runways.json", Path(data) / "runways.json")
        sys.exit(subprocess.run([sys.executable, __file__, "--isolated"], cwd=ROOT,
                                env=dict(os.environ, PAC_DATA_DIR=data, PAC_STAGING="1")).returncode)
sys.path.insert(0, str(ROOT))

import app
from otto_fixtures import policy

PASSWORD = "PAC-FIN03-Synthetic-Fixture"
assert app.app.test_client().post("/api/auth/setup", json={"password":PASSWORD}).status_code == 200
with closing(app.db()) as con, con:
    con.execute("INSERT INTO airframes(reg,type,location,status,ownership,lease_rate) VALUES "
                "('FIN-03', 'B763F','KCVG','Available','leased',350000)")
    con.execute("INSERT INTO airframes(reg,type,location,status,ownership) VALUES "
                "('FIN-04', 'B738F','KCVG','Available','owned')")
    con.execute("INSERT INTO airframes(reg,type,location,status) VALUES "
                "('FIN-05', 'B738F','KCVG','Available')")
    con.execute("INSERT INTO airframes(reg,type,location,status,ownership) VALUES "
                "('FIN-OTTO', 'MD11F','YBBN','Available','owned')")
app.FLEET["MD11F"]["usable_fuel_lbs"] = 150_000
owner = app.app.test_client()
assert owner.post("/api/auth/login", json={"pilot_id":"PAC0001", "password":PASSWORD}).status_code == 200
policy(owner, True, 10)

server = make_server("127.0.0.1", 0, app.app, threaded=True)
Thread(target=server.serve_forever, daemon=True).start()
url = f"http://127.0.0.1:{server.server_port}"
directory = os.environ.get("FIN03_SCREENSHOTS")


def capture(page, name):
    if directory:
        page.screenshot(path=Path(directory) / (name + ".jpg"), type="jpeg", quality=82,
                        animations="disabled")


def review_otto(page, earlier):
    page.goto("/#staff/otto")
    page.get_by_role("button", name="Dispatch Flight").click()
    page.get_by_label("Dispatch mode").select_option("positioning")
    page.get_by_label("Aircraft", exact=True).select_option("FIN-OTTO")
    page.get_by_label("Destination airport").fill("VHHH")
    page.get_by_role("button", name="Plan positioning route").click()
    page.get_by_label("Confirm empty positioning with zero cargo").check()
    page.get_by_role("button", name="Review release").click()
    review = page.locator("[data-positioning-review]")
    if earlier:
        expect(review.get_by_text("Estimated total operating expenses", exact=False)).to_be_visible()
    else:
        expect(review.get_by_text("Fully allocated expenses", exact=True).last).to_be_visible()
        expect(page.locator("[data-draft-itinerary]")).to_be_hidden()
        summary = page.locator("[data-release-summary]")
        summary.get_by_text("Fuel, timing and financial details", exact=True).click()
        expect(summary.get_by_text("Fully allocated contribution", exact=True)).to_be_visible()
        expect(summary.get_by_text("Aircraft allocation", exact=True)).to_be_visible()
    review.evaluate("node => node.scrollIntoView({block:'end'})")
    capture(page, "otto-itinerary-before" if earlier else "otto-itinerary-after")


try:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context(base_url=url, viewport={"width":1460,"height":1080})
        context.route("**/*", lambda request: request.continue_() if request.request.url.startswith(url) else request.abort())
        assert context.request.post("/api/auth/login", data={"pilot_id":"PAC0001", "password":PASSWORD}).ok
        page = context.new_page()
        page_errors = []
        page.on("pageerror", lambda error: page_errors.append(error))
        page.goto("/#fleetmgr")
        expect(page.locator("#fleetMgrBody table")).to_be_visible(timeout=30000)
        if page.locator("#consentOk").is_visible():
            page.locator("#consentOk").click()
        if os.environ.get("FIN03_SOURCE"):
            capture(page, "fleet-types-before")
            page.get_by_role("button", name="Airframes", exact=True).click()
            expect(page.locator("[data-reg='FIN-03']")).to_be_visible()
            capture(page, "airframes-before")
            review_otto(page, True)
        else:
            page.get_by_text("Fleet economics", exact=True).click()
            panel = page.locator("#fleetEconomics")
            expect(panel.get_by_text("The reference profile awaits owner activation.", exact=False)).to_be_visible()
            panel.get_by_role("searchbox").fill("B763F")
            expect(panel.locator("tbody tr")).to_have_count(1)
            panel.get_by_role("searchbox").fill("")
            panel.get_by_role("combobox", name="Sort economic profiles").select_option("maintenance")
            expect(panel.locator("tbody tr").first).to_contain_text("B742F")
            panel.get_by_role("button", name="Preview fleet reference").click()
            panel.get_by_label("Change reason").fill("Isolated test of reference activation")
            panel.get_by_label("Example revenue (USD)").fill("65000")
            panel.get_by_role("button", name="Preview flight and changes").click()
            expect(panel.get_by_text("Changed profiles (13)")).to_be_visible()
            page.locator("[data-econ-preview]").evaluate("(node) => node.scrollIntoView({block:'center'})")
            capture(page, "fleet-reference-preview")
            panel.get_by_text("I accept the reviewed fallback and unresolved fleet coverage.").click()
            panel.get_by_role("button", name="Apply to future releases").click()
            expect(panel.get_by_text("Active profile 2025-usd-r1", exact=False)).to_be_visible()
            page.evaluate("window.scrollTo(0, 0)")
            capture(page, "fleet-types-after")
            page.get_by_role("button", name="Airframes", exact=True).click()
            row = page.locator("[data-reg='FIN-03']")
            expect(row).to_contain_text("$1,650/h")
            row.get_by_role("button", name="Costs", exact=True).click()
            page.get_by_label("Aircraft allocation override ($/h)").fill("1875")
            page.get_by_label("Change reason").fill("Synthetic private lease rate")
            page.get_by_role("button", name="Preview flight and changes").click()
            page.get_by_role("button", name="Apply to future releases").click()
            expect(row).to_contain_text("$1,875/h")
            expect(row).to_contain_text("Airframe override")
            expect(row).to_contain_text("$350,000/month contracted")
            capture(page, "airframes-after")
            page.get_by_role("combobox", name="Ownership", exact=True).select_option("unclassified")
            page.get_by_role("button", name="Select aircraft", exact=True).click()
            page.get_by_role("checkbox", name="Select FIN-05").check()
            page.get_by_role("button", name="Classify selected").click()
            form = page.locator("[data-airframe-economics]")
            form.get_by_label("Ownership", exact=True).select_option("owned")
            form.get_by_label("Reason and source").fill("Synthetic register")
            form.get_by_role("button", name="Preview ownership changes").click()
            expect(form.get_by_text("FIN-05 · Unclassified → Owned")).to_be_visible()
            capture(page, "airframe-ownership-review")
            form.get_by_role("button", name="Confirm ownership changes").click()
            expect(page.locator("[data-reg='FIN-05']")).to_have_count(0)
            page.get_by_role("combobox", name="Ownership", exact=True).select_option("owned")
            expect(page.locator("[data-reg='FIN-05']")).to_contain_text("Owned")
            review_otto(page, False)
        assert not page_errors, page_errors
        browser.close()
finally:
    server.shutdown()
