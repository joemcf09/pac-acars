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
    page.on("pageerror", errors.append)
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
    expect(page.get_by_text("Demand Explorer", exact=True)).to_be_visible()
    assert not requests
    page.get_by_text("Demand Explorer", exact=True).click()
    expect(page.get_by_role("button", name="Compare directions")).to_be_enabled()
    assert len(requests) == 1 and requests[0].method == "GET"
    return page, requests, errors


with sync_playwright() as playwright:
    browser = playwright.chromium.launch()
    page, requests, errors = open_explorer(browser, "PAC0001")
    expect(page.get_by_label("Asia", exact=True)).to_have_value("100")
    page.get_by_label("Asia", exact=True).fill("0")
    page.get_by_role("button", name="Save participation").click()
    expect(page.get_by_role("status").filter(has_text="Participation saved.")).to_be_visible()
    page.get_by_role("button", name="Compare directions").click()
    rows = page.locator("#cargoDemandResult tbody tr")
    expect(rows).to_have_count(2)
    expect(rows.first.locator("td").nth(4)).to_have_text("0.00")
    page.get_by_role("button", name="Reset to neutral").click()
    expect(page.get_by_label("Asia", exact=True)).to_have_value("100")
    expect(page.get_by_role("status").filter(has_text="Reset to neutral participation.")).to_be_visible()
    assert [request.method for request in requests] == ["GET", "POST", "GET", "POST"]
    assert not errors, errors
    page.context.close()

    page, requests, errors = open_explorer(browser, "PAC0002")
    expect(page.get_by_role("button", name="Save participation")).to_have_count(0)
    expect(page.get_by_role("button", name="Reset to neutral")).to_have_count(0)
    page.get_by_label("Origin ICAO").fill("SCEL")
    page.get_by_label("Destination ICAO").fill("KMIA")
    page.get_by_label("Scenario date (UTC)").fill("2027-01-10")
    page.get_by_role("button", name="Compare directions").click()
    expect(page.locator("#cargoDemandResult")).to_contain_text("Fresh cherries, chilled")
    assert [request.method for request in requests] == ["GET", "GET"] and not errors, errors
    browser.close()
server.shutdown()
print("  ok  Staff save/reset and Observer read-only comparisons in Chromium")
