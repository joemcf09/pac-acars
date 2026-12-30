"""Verify lazy Staff Demand Explorer and read-only Observer access in Chromium."""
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
if len(sys.argv) == 1:
    with tempfile.TemporaryDirectory(prefix="pac-market-browser-") as folder:
        shutil.copy2(ROOT / "data" / "runways.json", folder)
        sys.exit(subprocess.run([sys.executable, __file__, "--isolated"], cwd=ROOT,
                                env=dict(os.environ, PAC_DATA_DIR=folder)).returncode)
sys.path.insert(0, str(ROOT))

import app as A
import auth
import company

PASSWORD = "Synthetic-Market-Browser-2026"
assert A.app.test_client().post("/api/auth/setup", json={"password": PASSWORD}).status_code == 200
with A.db() as con:
    con.execute("INSERT INTO pilots(id,name,hub,status,checkride,staff) VALUES('PAC0002','Observer','KCVG','Active','Passed',0)")
    company.assign(con, "PAC0002", "staff_observer")
auth._set_password("PAC0002", PASSWORD)

server = make_server("127.0.0.1", 0, A.app, threaded=True)
Thread(target=server.serve_forever, daemon=True).start()
url = f"http://127.0.0.1:{server.server_port}"


def open_explorer(browser, pid):
    context = browser.new_context(base_url=url)
    context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url) else route.abort())
    assert context.request.post("/api/auth/login", data={"pilot_id": pid, "password": PASSWORD}).ok
    page = context.new_page()
    requests, errors = [], []
    page.on("request", lambda request: requests.append(request) if "/api/staff/cargo-demand" in request.url else None)
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(url + "/#staff")
    expect(page.locator("#staffRoot h1").first).to_have_text("Staff", timeout=30000)
    if page.locator("#consentOk").is_visible():
        page.locator("#consentOk").click()
    if page.locator(".staff-workspace").count():
        from staff_navigation import open_staff_page
        open_staff_page(page, "cargostock")
    else:
        page.locator('[data-sg="Cargo"]').click()
        page.locator('[data-st="cargostock"]').click()
    expect(page.get_by_role("heading", name="Cargo Demand Management")).to_be_visible(timeout=30000)
    assert requests and requests[0].method == "GET"
    assert not any("/preview" in req.url for req in requests)
    return page, requests, errors


with sync_playwright() as playwright:
    browser = playwright.chromium.launch()
    page, requests, errors = open_explorer(browser, "PAC0001")
    page.get_by_role("button", name="Preview Conservative").click()
    expect(page.get_by_role("heading", name="Apply Conservative v1")).to_be_visible()
    page.get_by_role("button", name="Confirm Conservative").click()
    expect(page.get_by_role("status").filter(has_text="Saved.")).to_be_visible()
    page.get_by_role("button", name="General demand", exact=True).click()
    expect(page.get_by_label("Global demand · %")).to_have_value("75")
    page.get_by_label("Asia · %", exact=True).fill("0")
    page.get_by_label("Asia · %", exact=True).blur()
    page.get_by_role("button", name="Demand Explorer").click()
    page.get_by_role("button", name="Compare demand").click()
    expect(page.locator("#cargoDemandResult")).to_contain_text("Expected organic intake 0 lb per day")
    expect(page.locator("[data-mode]")).to_contain_text("Unsaved changes")
    page.get_by_role("button", name="Save changes").click()
    expect(page.locator("[data-mode]")).not_to_contain_text("Unsaved changes")
    expect(page.get_by_role("status").filter(has_text="Saved.")).to_be_visible()
    page.get_by_role("button", name="Airport overrides").click()
    page.get_by_label("Find airport by ICAO, IATA or name").fill("ANC")
    page.get_by_role("button", name="Search airports").click()
    result = page.locator("[data-airport-result]")
    expect(result).to_contain_text("PANC", timeout=10000)
    result.locator("select").select_option("PANC")
    page.get_by_role("button", name="Edit selected airport").click()
    page.get_by_label("Local origin %").fill("50")
    page.get_by_label("Reason").fill("Staging local market")
    page.get_by_role("button", name="Add override draft").click()
    expect(page.get_by_text("Staging local market")).to_be_visible()
    page.get_by_role("button", name="Save changes").click()
    expect(page.get_by_role("status").filter(has_text="Saved.")).to_be_visible()
    page.get_by_role("button", name="Financial performance").click()
    expect(page.get_by_text("Warehouse inventory now")).to_be_visible()
    assert not errors, errors
    page.context.close()

    page, requests, errors = open_explorer(browser, "PAC0002")
    expect(page.get_by_role("button", name="Save changes")).to_have_count(0)
    page.get_by_role("button", name="Airport overrides").click()
    expect(page.get_by_text("Staging local market")).to_be_visible()
    expect(page.get_by_role("button", name="Remove", exact=True)).to_have_count(0)
    page.get_by_role("button", name="Demand Explorer").click()
    page.get_by_role("button", name="Compare demand").click()
    expect(page.locator("#cargoDemandResult")).to_contain_text("Saved")
    assert all(req.method == "GET" for req in requests) and not errors, errors
    browser.close()
server.shutdown()
print("  ok  Staff presets, regional/airport saves, retained reporting and Observer comparisons in Chromium")
