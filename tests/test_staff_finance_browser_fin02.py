"""Exercise earnings publication and Pilot Finance in Chromium with synthetic records."""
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
    with tempfile.TemporaryDirectory(prefix="pac-earnings-browser-") as tmp:
        shutil.copy2(ROOT / "data" / "runways.json", tmp)
        sys.exit(subprocess.run([sys.executable, __file__, "--isolated"], cwd=ROOT,
                                env=dict(os.environ, PAC_DATA_DIR=tmp, PAC_STAGING="1")).returncode)
sys.path[:0] = [str(ROOT), str(ROOT / "tests" / "fixtures")]

import app as A
import auth
from fin02_data import flight, seed

PASSWORD = "Synthetic-Earnings-Browser-2026"
PUBLIC = "/investor-relations/"
API = "/api/staff/finance/publications"
before = os.environ.get("PAC_FIN02_BEFORE") == "1"
evidence = os.environ.get("PAC_FIN02_SCREENSHOTS")
assert A.app.test_client().post("/api/auth/setup", json={"password": PASSWORD}).status_code == 200
with A.db() as con:
    seed(con)
    flight(con, datetime.now(timezone.utc).isoformat(), revenue=0, cost=35000, profit=-35000)
    con.execute("INSERT INTO company_ledger(time,kind,amount) VALUES(NULL,'insurance',-703.25)")
auth._set_password("PAC0002", PASSWORD)
auth._set_password("PAC0006", PASSWORD)
server = make_server("127.0.0.1", 0, A.app, threaded=True)
Thread(target=server.serve_forever, daemon=True).start()
url = f"http://127.0.0.1:{server.server_port}"


def capture(page, name):
    if evidence:
        output = Path(evidence)
        output.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=output / (name + ".jpg"), full_page=True, quality=77)


def context(browser, pid=None):
    browser_context = browser.new_context(base_url=url, viewport={"width": 1440, "height": 920},
                                          color_scheme="light")
    browser_context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url) else route.abort())
    if pid:
        assert browser_context.request.post("/api/auth/login", data={"pilot_id": pid, "password": PASSWORD}).ok
    page = browser_context.new_page()
    failures = []
    page.on("pageerror", lambda error: failures.append(str(error)))
    return browser_context, page, failures


def dismiss_consent(page):
    consent = page.locator("#consentOk")
    if consent.is_visible():
        consent.click()


def width_fits(page, width):
    assert page.evaluate("document.documentElement.scrollWidth") <= width + 1


with sync_playwright() as playwright:
    browser = playwright.chromium.launch()
    pilot, page, errors = context(browser, "PAC0002")
    requests = []
    page.on("request", lambda request: requests.append(request.url))
    page.goto("/#finance")
    expect(page.get_by_role("heading", name="Finance", exact=True)).to_be_visible(timeout=30000)
    dismiss_consent(page)
    if before:
        expect(page.get_by_text("Your share so far", exact=True)).to_be_visible()
        capture(page, "pilot-finance-before")
        server.shutdown()
        sys.exit(0)

    expect(page.get_by_role("heading", name="Your profit sharing")).to_be_visible()
    expect(page.locator('[data-fin-metric="pilot_share"] .finance-sr')).to_have_text("$200.27")
    expect(page.locator('[data-fin-metric="pilot_month"]')).to_have_attribute("data-tone", "loss")
    expect(page.get_by_text("1 movement has a missing or invalid date.")).to_be_visible()
    width_fits(page, 1440)
    assert not any(PUBLIC in path or API in path for path in requests)
    expect(page.get_by_role("link", name="Investor Relations")).to_have_attribute("href", PUBLIC)
    capture(page, "pilot-finance-after")
    page.get_by_text("Exact values").click()
    expect(page.get_by_role("region", name="Retained treasury values")).to_be_visible()
    page.locator("[data-pilot-treasury-window]").select_option("90")
    page.evaluate("localStorage.setItem('pac-theme', 'dark'); applyTheme()")
    expect(page.locator("html")).to_have_attribute("data-theme", "dark")
    page.set_viewport_size({"width": 390, "height": 860})
    width_fits(page, 390)
    capture(page, "pilot-finance-mobile")
    response = pilot.request.get(API)
    assert response.status in (401, 403)
    assert not errors, errors

    guest, public, public_errors = context(browser)
    public_calls = []
    public.on("request", lambda request: public_calls.append(request.url))
    public.goto("/")
    dismiss_consent(public)
    public.get_by_role("link", name="Investor Relations", exact=True).click(timeout=30000)
    expect(public.get_by_role("heading", name="Investor Relations")).to_be_visible()
    expect(public.get_by_text("PAC has not published an earnings report yet.", exact=False)).to_be_visible()
    assert public.goto(PUBLIC + "2025-Q1").status == 404
    expect(public.get_by_role("heading", name="Earnings report archive")).to_be_visible()
    public_calls.clear()

    owner, operator, operator_errors = context(browser, "PAC0001")
    operator.goto("/#staff")
    expect(operator.locator("#staffRoot h1").first).to_have_text("Staff", timeout=30000)
    dismiss_consent(operator)
    if operator.locator(".staff-workspace").count():
        from staff_navigation import open_staff_page
        open_staff_page(operator, "finance")
    else:
        operator.locator('[data-sg="Company"]').click()
        operator.locator('[data-st="finance"]').click()
    operator.locator('[data-fin-report="publications"]').click()
    desk = operator.locator("[data-ir-publications]")
    expect(desk.get_by_role("heading", name="Choose a completed period")).to_be_visible()
    operator.on("dialog", lambda dialog: dialog.accept())
    period = desk.locator('select[name="key"]')
    period.select_option("2025-Q1")
    desk.get_by_role("button", name="Open period").click()
    desk.get_by_role("button", name="Generate draft").click()
    expect(desk.get_by_role("heading", name="Unpublished draft · edition 1")).to_be_visible()
    desk.get_by_label("Management commentary").fill("Synthetic operating review. <strong>Sample text</strong>")
    expect(desk.get_by_role("button", name="Publish edition 1")).to_be_disabled()
    desk.get_by_role("button", name="Save draft").click()
    expect(desk.get_by_role("button", name="Publish edition 1")).to_be_enabled()
    capture(operator, "ceo-publication")
    with operator.expect_popup() as opened:
        desk.get_by_role("link", name="Preview saved draft").click()
    preview = opened.value
    expect(preview.get_by_text("Unpublished draft · proposed edition 1")).to_be_visible()
    expect(preview.get_by_text("<strong>Sample text</strong>", exact=False)).to_be_visible()
    assert preview.locator(".ir-copy strong").count() == 0
    preview.close()
    desk.get_by_role("button", name="Publish edition 1").click()
    expect(desk.get_by_text("Published edition 1", exact=True)).to_be_visible()
    assert public.goto(PUBLIC + "2025-Q1").ok
    expect(public.get_by_role("heading", name="2025 Q1 earnings report")).to_be_visible()
    expect(public.get_by_role("heading", name="Operational highlights")).to_be_visible()
    capture(public, "investor-quarter")
    assert all("/api/" not in request for request in public_calls)

    desk.get_by_role("button", name="Generate a revised draft").click()
    desk.get_by_label("Correction explanation").fill("Corrected the synthetic management explanation.")
    desk.get_by_role("button", name="Save draft").click()
    desk.get_by_role("button", name="Publish edition 2").click()
    expect(desk.get_by_text("Published edition 2", exact=True)).to_be_visible()
    public.reload()
    expect(public.get_by_text("Revised · edition 2")).to_be_visible()
    desk.locator('select[name="type"]').select_option("year")
    period.select_option("2025")
    desk.get_by_role("button", name="Open period").click()
    desk.get_by_role("button", name="Generate draft").click()
    desk.get_by_role("button", name="Publish edition 1").click()
    expect(desk.get_by_text("Published edition 1", exact=True)).to_be_visible()
    public.goto(PUBLIC)
    expect(public.get_by_role("heading", name="2025 annual earnings report"),
           "The landing page selects the most recently approved annual edition").to_be_visible()
    expect(public.get_by_role("region", name="Quarterly results within the fiscal year")).to_be_visible()
    capture(public, "investor-annual")
    public.emulate_media(media="print")
    expect(public.locator("#ir-print")).to_be_hidden()
    expect(public.get_by_role("heading", name="Financial highlights")).to_be_visible()
    capture(public, "investor-print")
    public.emulate_media(media="screen")
    public.locator("#ir-appearance").click()
    expect(public.locator("html")).to_have_attribute("data-theme", "dark")
    public.set_viewport_size({"width": 390, "height": 860})
    width_fits(public, 390)
    capture(public, "investor-mobile")
    public.locator("#archive a").filter(has_text="Q1").click()
    expect(public.get_by_text("Revised · edition 2")).to_be_visible()
    desk.get_by_label("Withdrawal explanation").fill("Synthetic withdrawal verification.")
    desk.get_by_role("button", name="Withdraw from public archive").click()
    expect(desk.get_by_text("Withdrawn", exact=True)).to_be_visible()
    assert public.goto(PUBLIC + "2025").status == 404
    public.goto(PUBLIC)
    expect(public.get_by_role("heading", name="2025 Q1 earnings report")).to_be_visible()
    assert public.locator("#archive a").count() == 1
    assert not public_errors and not operator_errors, (public_errors, operator_errors)

    with A.db() as con:
        for table in ("pireps", "system_flights", "wallet", "company_ledger"):
            con.execute(f"DELETE FROM {table}")
    page.reload()
    expect(page.get_by_text("No timestamped treasury movements in this window.")).to_be_visible()
    expect(page.locator('[data-fin-metric="pilot_share"] .finance-sr')).to_have_text("$0.00")
    width_fits(page, 390)
    browser.close()

server.shutdown()
print("ok FIN-02 public, CEO, and pilot Finance browser workflows")
