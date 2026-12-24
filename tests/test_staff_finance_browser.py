"""Chromium verification of lazy Finance navigation and bounded report controls."""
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

ROOT = Path(__file__).resolve().parent.parent
if len(sys.argv) == 1:
    with tempfile.TemporaryDirectory(prefix="pac-finance-browser-") as tmp:
        data = Path(tmp)
        shutil.copy2(ROOT / "data" / "runways.json", data)
        sys.exit(subprocess.run([sys.executable, __file__, "--isolated"], cwd=ROOT,
                                env=dict(os.environ, PAC_DATA_DIR=tmp)).returncode)
sys.path.insert(0, str(ROOT))

import app as A
import auth
import company

PASSWORD = "Synthetic-Finance-Browser-2026"
admin = A.app.test_client()
assert admin.post("/api/auth/setup", json={"password": PASSWORD}).status_code == 200
with A.db() as con:
    con.execute("INSERT INTO pilots(id,name,hub,status,checkride,staff) VALUES('PAC0002','Reporting Pilot','KCVG','Active','Passed',0)")
    con.executemany("INSERT INTO company_ledger(time,kind,amount) VALUES(?,'aircraft_sale',?)",
                    ((time.time() - 10 - i, 100 + i) for i in range(56)))
auth._set_password("PAC0002", PASSWORD)
csrf = {"X-Role-CSRF": admin.get("/api/staff/roles").json["csrf_token"]}
role = admin.post("/api/staff/roles/catalogue", json={"operation": "create", "title": "Finance Browser",
    "description": "Synthetic finance role.", "watch": "", "action": "", "stipend_cents": 0,
    "grants": ["finance.overview.view"]}, headers=csrf)
assert role.status_code == 200, role.json
scoped = role.json["role_id"]
assert admin.post("/api/staff/roles", json={"role": scoped, "pilot_id": "PAC0002"}, headers=csrf).status_code == 200

server = make_server("127.0.0.1", 0, A.app, threaded=True)
Thread(target=server.serve_forever, daemon=True).start()
url = f"http://127.0.0.1:{server.server_port}"
prefix = "/api/staff/finance/"


def open_staff(browser, pid):
    context = browser.new_context(base_url=url, viewport={"width": 1400, "height": 920}, accept_downloads=True)
    context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url) else route.abort())
    assert context.request.post("/api/auth/login", data={"pilot_id": pid, "password": PASSWORD}).ok
    page = context.new_page()
    errors, reports = [], []
    page.on("pageerror", errors.append)
    page.on("request", lambda request: reports.append(request.url) if prefix in request.url else None)
    page.goto(url + "/#staff")
    expect(page.locator("#staffRoot h1")).to_have_text("Staff", timeout=30000)
    consent = page.locator("#consentOk")
    if consent.is_visible():
        consent.click()
    return context, page, errors, reports


with sync_playwright() as playwright:
    browser = playwright.chromium.launch()
    owner_context, page, errors, reports = open_staff(browser, "PAC0001")
    assert reports == []
    page.locator('[data-sg="Company"]').click()
    assert reports == []
    page.locator('[data-st="finance"]').focus()
    page.keyboard.press("Enter")
    expect(page.get_by_role("heading", name="Operating comparison")).to_be_visible()
    expect(page.locator("[data-fin-interval]")).to_contain_text("Incomplete period")
    assert len(reports) == 1 and "/overview?" in reports[-1]
    page.locator('[data-fin-report="fleet"]').click()
    expect(page.get_by_role("heading", name="Historical fleet economics")).to_be_visible()
    assert len(reports) == 2 and "/fleet?" in reports[-1]
    page.locator('select[name="sort"]').select_option("revenue")
    page.get_by_role("button", name="Apply / refresh").click()
    expect(page.get_by_role("heading", name="Historical fleet economics")).to_be_visible()
    assert "sort=revenue" in reports[-1]
    page.locator('[data-fin-report="commercial"]').click()
    expect(page.locator("[data-fin-results] .notice")).to_contain_text("disabled")
    page.locator('[data-fin-report="ledger"]').click()
    expect(page.get_by_role("heading", name="Transactions", exact=True)).to_be_visible()
    page.get_by_role("button", name="Next page").click()
    expect(page.get_by_role("button", name="Previous page")).to_be_enabled()
    page.get_by_role("button", name="Inspect").first.click()
    expect(page.get_by_role("dialog", name="Report detail")).to_be_visible()
    expect(page.get_by_role("heading", name="Report detail")).to_be_visible()
    page.get_by_role("button", name="Close", exact=True).click()
    with page.expect_download() as download:
        page.get_by_role("link", name="Export CSV").click()
    assert download.value.suggested_filename == "pac-finance-ledger.csv"
    page.locator('select[name="period"]').select_option("year")
    page.get_by_role("button", name="Apply / refresh").click()
    expect(page.locator("[data-fin-interval]")).to_contain_text("Completed period")
    page.locator('select[name="period"]').select_option("custom")
    page.locator('input[name="start"]').fill("2025-01-01")
    page.locator('input[name="end"]').fill("2025-02-01")
    page.get_by_role("button", name="Apply / refresh").click()
    expect(page.locator("[data-fin-interval]")).to_contain_text("Custom period")
    page.locator('[data-fin-report="scenario"]').click()
    page.locator('select[name="mode"]').select_option("fleet")
    page.locator('input[name="capital_outlay"]').fill("500")
    page.get_by_role("button", name="Calculate").click()
    expect(page.get_by_role("heading", name="Management scenario", exact=True)).to_be_visible()
    page.set_viewport_size({"width": 390, "height": 800})
    expect(page.get_by_role("button", name="Calculate")).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth") <= 391
    prior_count = len(reports)
    page.wait_for_timeout(1800)
    assert len(reports) == prior_count
    assert not errors, errors
    owner_context.close()

    context, limited, errors, calls = open_staff(browser, "PAC0002")
    expect(limited.get_by_role("heading", name="Operating comparison")).to_be_visible()
    expect(limited.locator('[data-fin-report="ledger"]')).to_have_count(0)
    assert context.request.get(prefix + "ledger").status == 403
    assert all("/overview?" in call for call in calls)
    with A.db() as con:
        company.unassign(con, "PAC0002", scoped)
    assert context.request.get(prefix + "overview").status == 403
    assert not errors, errors
    context.close()
    browser.close()

server.shutdown()
print("ok — responsive Staff Finance, independent loads, scenarios, pagination, export and revocation")
