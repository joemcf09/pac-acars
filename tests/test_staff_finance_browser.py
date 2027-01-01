"""Chromium verification of lazy Finance navigation and bounded report controls."""
from staff_navigation import open_staff_group

from datetime import datetime, timezone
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
    with tempfile.TemporaryDirectory(prefix="pac-finance-browser-") as tmp:
        data = Path(tmp)
        shutil.copy2(ROOT / "data" / "runways.json", data)
        sys.exit(subprocess.run([sys.executable, __file__, "--isolated"], cwd=ROOT,
                                env=dict(os.environ, PAC_DATA_DIR=tmp, PAC_STAGING="1")).returncode)
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "docs" / "fin-00"))

import app as A
import auth
import company
import finance_api
from capture_ui import seed

PASSWORD = "Synthetic-Finance-Browser-2026"
# Keep the default quarter populated even when CI runs just after a UTC quarter boundary.
FIXTURE_NOW = datetime(2026, 11, 10, 12, tzinfo=timezone.utc)


class ReportClock(datetime):
    @classmethod
    def now(cls, tz=None):
        return FIXTURE_NOW.astimezone(tz)


finance_api.datetime = ReportClock
admin = A.app.test_client()
assert admin.post("/api/auth/setup", json={"password": PASSWORD}).status_code == 200
with A.db() as con:
    con.execute("INSERT INTO pilots(id,name,hub,status,checkride,staff) VALUES('PAC0002','Reporting Pilot','KCVG','Active','Passed',0)")
    con.execute("""INSERT INTO pireps(filed_at,pilot_id,asset_id,airframe,aircraft,dep,arr,category,
        mission_id,block_min,revenue,cost,profit,status,review_status,demo,detail,score)
        VALUES(?,'PAC0001','coverage-fixture','N137TEST-COVERAGE-PARTIAL-AVAILABLE-RECORDS-LONG',
        'B763F','KCVG','KSEA','Scheduled','synthetic-loss',60,0,24000,-24000,'Delivered','Accepted',0,'{}',90)""",
                (datetime(2024, 2, 2, 12, tzinfo=timezone.utc).timestamp(),))
seed(A, FIXTURE_NOW)
A.save_json(A.SETTINGS_PATH, {**A.settings(), "acmi_enabled": False})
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
    page.clock.set_fixed_time(FIXTURE_NOW)
    errors, reports = [], []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("request", lambda request: reports.append(request.url) if prefix in request.url else None)
    page.goto(url + "/#staff")
    expect(page.locator("#staffRoot .staff-heading h1")).to_have_text("Staff", timeout=30000)
    consent = page.locator("#consentOk")
    if consent.is_visible():
        consent.click()
    return context, page, errors, reports


with sync_playwright() as playwright:
    browser = playwright.chromium.launch()
    owner_context, page, errors, reports = open_staff(browser, "PAC0001")
    assert reports == []
    open_staff_group(page, "Finance")
    assert reports == []
    page.locator('[data-st="finance"]').focus()
    with page.expect_response(lambda r: "/overview?" in r.url) as overview_response:
        page.keyboard.press("Enter")
    summary = overview_response.value.json()
    expect(page.get_by_role("heading", name="Operating comparison")).to_be_visible()
    treasury = page.locator('[data-fin-metric="current_legacy_treasury"]')
    expect(treasury.locator('strong span[aria-hidden="true"]')).to_contain_text("M")
    full_amount = summary["treasury"]["current_legacy_treasury"]
    expect(treasury.locator(".finance-sr")).to_have_text(f"${full_amount:,.2f}")
    expect(page.locator('[data-fin-report="overview"]')).to_have_attribute("aria-pressed", "true")
    expect(page.locator("#pac-test-banner")).to_contain_text("TEST SITE")
    page.locator('[data-fin-report="overview"]').focus()
    page.keyboard.press("ArrowRight")
    expect(page.locator('[data-fin-report="statements"]')).to_be_focused()
    expect(page.locator("[data-fin-interval]")).to_contain_text("Incomplete period")
    assert len(reports) == 1 and "/overview?" in reports[-1]
    page.locator('[data-fin-report="fleet"]').click()
    expect(page.get_by_role("heading", name="Historical fleet economics")).to_be_visible()
    assert len(reports) == 2 and "/fleet?" in reports[-1]
    page.get_by_role("button", name="Sort by Operating revenue").click()
    expect(page.get_by_role("heading", name="Historical fleet economics")).to_be_visible()
    assert "sort=revenue" in reports[-1]
    expect(page.locator('th[aria-sort="ascending"]')).to_contain_text("Operating revenue")
    page.get_by_role("button", name="Inspect").first.click()
    expect(page.get_by_role("dialog")).to_be_visible()
    page.get_by_role("button", name="Compare with prior period").click()
    expect(page.get_by_role("dialog").get_by_role("heading", name="Previous year")).to_be_visible()
    page.get_by_role("button", name="Close", exact=True).click()

    page.locator('[data-fin-report="statements"]').click()
    expect(page.get_by_role("heading", name="Simulated treasury bridge")).to_be_visible()
    expense = page.get_by_role("region", name="Management statement").get_by_role("row", name="Operating expenses")
    expect(expense.locator("td").last).to_have_attribute("data-tone", "neutral")
    calls = len(reports)
    page.get_by_text("Revenue by operating activity", exact=True).click()
    expect(page.get_by_role("heading", name="Operating activities")).to_be_visible()
    assert len(reports) == calls + 1 and "detail=activity" in reports[-1]
    page.locator('[data-fin-report="network"]').click()
    expect(page.get_by_role("heading", name="Historical network economics")).to_be_visible()
    expect(page.get_by_role("heading", name="Current unreserved station stock")).to_be_visible()
    page.locator('[data-fin-report="costs"]').click()
    expect(page.get_by_role("heading", name="Recorded flight cost by category")).to_be_visible()
    assert page.get_by_role("region", name="Comparable-period cost drivers").evaluate(
        "(e) => e.scrollWidth <= e.clientWidth + 1")
    page.locator('[data-fin-report="trends"]').click()
    expect(page.get_by_role("heading", name="Quarterly operating results")).to_be_visible()
    assert "cost_trend" not in reports[-1] and "cargo_trend" not in reports[-1]
    page.locator("[data-fin-extra] summary").click()
    calls = len(reports)
    page.locator('select[name="dataset"]').select_option("costs")
    assert len(reports) == calls
    page.get_by_role("button", name="Apply / refresh").click()
    expect(page.get_by_role("heading", name="Fuel and maintenance")).to_be_visible()
    assert len(reports) == calls + 1 and "cost_trend=1" in reports[-1]
    page.locator('[data-fin-report="commercial"]').click()
    expect(page.locator("[data-fin-results] .notice")).to_contain_text("disabled")
    expect(page.locator("[data-fin-export]")).to_be_hidden()
    A.save_json(A.SETTINGS_PATH, {**A.settings(), "acmi_enabled": True})
    page.get_by_role("button", name="Apply / refresh").click()
    expect(page.get_by_role("heading", name="Awarded ACMI terms")).to_be_visible()
    page.get_by_role("button", name="Sort by Block-hour rate").click()
    rates = page.get_by_role("region", name="Awarded ACMI terms").locator("tbody tr td:nth-child(7)")
    raw = [float(value) for value in rates.evaluate_all("cells => cells.map(cell => cell.dataset.value)")]
    assert raw == sorted(raw)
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
    expect(page.get_by_text("No matching retained records.", exact=True)).to_be_visible()
    page.locator('input[name="start"]').fill("2024-02-01")
    page.locator('input[name="end"]').fill("2024-02-03")
    page.locator('[data-fin-report="overview"]').click()
    expect(page.get_by_text("No comparable prior-period observations.")).to_be_visible()
    loss = page.locator('[data-fin-metric="operating_result"]')
    expect(loss).to_have_attribute("data-tone", "loss")
    expect(loss.locator(".finance-sr")).to_have_text("-$24,000.00")
    expect(page.locator('[data-fin-metric="revenue"] .finance-sr')).to_have_text("$0.00")
    expect(page.locator("svg .finance-loss[data-value='-24000']")).to_have_count(1)
    expect(page.locator("svg .finance-zero[data-value='0']")).to_have_count(1)
    assert len(page.locator("svg [data-value]").all()) == 3
    page.locator('[data-fin-report="fleet"]').click()
    expect(page.get_by_role("region", name="Historical fleet economics").get_by_text("N137TEST-COVERAGE-PARTIAL-AVAILABLE-RECORDS-LONG")).to_be_visible()
    page.locator('[data-fin-report="network"]').click()
    expect(page.get_by_role("region", name="Historical network economics").get_by_text("N/A").first).to_be_visible()
    page.locator('[data-fin-report="scenario"]').click()
    page.locator('select[name="mode"]').select_option("fleet")
    page.locator('input[name="capital_outlay"]').fill("500")
    page.get_by_role("button", name="Calculate").click()
    expect(page.get_by_role("heading", name="Management scenario", exact=True)).to_be_visible()
    for theme in ("light", "dark"):
        page.evaluate("(theme) => { localStorage.setItem('pac-theme', theme); applyTheme(); }", theme)
        expect(page.locator("html")).to_have_attribute("data-theme", theme)
        for width in (2560, 1440, 1100, 820, 390):
            page.set_viewport_size({"width": width, "height": 800})
            expect(page.get_by_role("button", name="Calculate")).to_be_visible()
            assert page.evaluate("document.documentElement.scrollWidth") <= width + 1, (theme, width)
    assert page.evaluate("""() => {
        window.scrollTo(0, document.documentElement.scrollHeight);
        const footer = document.querySelector('#pac-test-banner').getBoundingClientRect();
        return document.querySelector('.finance-center').getBoundingClientRect().bottom <= footer.top + 1;
    }""")
    def busy_report(route):
        route.fulfill(status=503, json={"error": "Finance is busy. Try again."})

    failure_route = "**/api/staff/finance/overview?*"
    page.route(failure_route, busy_report, times=1)
    page.locator('[data-fin-report="overview"]').click()
    expect(page.get_by_role("alert")).to_have_text("Finance is busy. Try again.")
    expect(page.locator("[data-fin-export]")).to_be_hidden()
    page.get_by_role("button", name="Apply / refresh").click()
    expect(page.get_by_role("heading", name="Operating comparison")).to_be_visible()
    attempts = []

    def contended_report(route):
        attempts.append(route.request.url)
        route.fulfill(status=503, json={"code": "database_busy", "error": "The logbook is temporarily busy."})

    page.route(failure_route, contended_report, times=2)
    page.get_by_role("button", name="Apply / refresh").click()
    expect(page.get_by_role("alert")).to_contain_text("last successful report (stale)")
    expect(page.locator("[data-fin-content]")).to_be_visible()
    expect(page.locator("[data-fin-export]")).to_be_hidden()
    assert len(attempts) == 2 and attempts[0] == attempts[1]
    page.get_by_role("button", name="Retry report").click()
    expect(page.get_by_role("heading", name="Operating comparison")).to_be_visible()
    expect(page.get_by_role("alert")).to_have_count(0)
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
