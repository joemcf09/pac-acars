"""Verify the Operating Expenses workspace through the normal Staff entry point."""
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import sys
from threading import Thread

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from staff_navigation import open_staff_group

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app as pac

password = "Synthetic-Enterprise-Finance-2027"
owner = pac.app.test_client()
assert owner.post("/api/auth/setup", json={"password": password}).status_code == 200
with pac.db() as con:
    con.execute("UPDATE pilots SET name='Finance Demo' WHERE id='PAC0001'")
public = pac.app.test_client()
assert public.get("/api/staff/finance/enterprise").status_code == 401
assert owner.post("/api/staff/finance/enterprise/settings", json={}).status_code == 403

server = make_server("127.0.0.1", 0, pac.app, threaded=True)
Thread(target=server.serve_forever, daemon=True).start()
url = f"http://127.0.0.1:{server.server_port}"
errors = []

with sync_playwright() as p:
    browser = p.chromium.launch()
    context = browser.new_context(base_url=url, viewport={"width": 1440, "height": 950})
    context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url) else route.abort())
    assert context.request.post("/api/auth/login", data={"pilot_id": "PAC0001", "password": password}).ok
    page = context.new_page()
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(url + "/#staff")
    expect(page.locator("#staffRoot .staff-heading h1")).to_have_text("Staff", timeout=30000)
    if page.locator("#consentOk").is_visible():
        page.locator("#consentOk").click()
    open_staff_group(page, "Finance")
    page.locator('[data-st="finance"]').click()
    page.get_by_role("button", name="Operating Expenses", exact=True).click()
    expect(page.get_by_text("Disabled", exact=True).first).to_be_visible()
    page.get_by_text("Manage cost centers", exact=True).click()
    form = page.locator('[data-editor="center"]')
    for name, value in {"name": "Ground services", "airport": "KCVG", "description": "Test cost center",
                        "department": "Ground Operations", "manager": "CEO", "region": "US"}.items():
        form.locator(f'input[name="{name}"]').fill(value)
    form.get_by_role("button", name="Save").click()
    expect(page.get_by_role("cell", name="Ground services")).to_be_visible()
    page.get_by_text("Manage recurring expenses and workforce", exact=True).click()
    contract = page.locator('[data-editor="contract"]')
    contract.locator('[name="center"]').select_option(label="Ground services")
    contract.locator('[name="name"]').fill("Cargo temperature monitoring")
    contract.locator('[name="service"]').select_option("temperature_control")
    contract.locator('[name="cadence"]').select_option("daily")
    tomorrow = (datetime.now(timezone.utc).date() + timedelta(days=1)).isoformat()
    contract.locator('[name="effective"]').fill(tomorrow)
    contract.locator('[name="rate_cents"]').fill("12500")
    contract.locator('[name="coverage"]').fill("Dedicated cold-room data logging")
    contract.get_by_role("button", name="Save").click()
    expect(page.get_by_role("cell", name="Cargo temperature monitoring")).to_be_visible()
    page.get_by_text("Manage cost centers", exact=True).click()
    form = page.locator('[data-editor="center"]')
    for name, value in {"name": "Corporate systems", "description": "Synthetic headquarters",
                        "department": "Finance", "manager": "CEO", "region": "US"}.items():
        form.locator(f'input[name="{name}"]').fill(value)
    form.get_by_role("button", name="Save").click()
    expect(page.get_by_role("cell", name="Corporate systems")).to_be_visible()
    page.get_by_text("Apply an approved preset", exact=True).click()
    preset = page.locator('[data-editor="preset"]')
    next_month = (datetime.now(timezone.utc).date().replace(day=1) + timedelta(days=35)).replace(day=1)
    preset.locator('[name="corporate"]').select_option(label="Corporate systems")
    preset.locator('[name="effective"]').fill(next_month.isoformat())
    preset.locator('[name="evidence"]').fill("Synthetic approved software outside legacy flight and hub costs")
    preset.get_by_role("button", name="Preview preset").click()
    expect(preset.locator("output")).to_contain_text("1 proposed commitments")
    preset.get_by_role("button", name="Confirm preview").click()
    expect(page.get_by_role("cell", name="Corporate technology services")).to_be_visible()
    page.get_by_text("Rollout and financial controls", exact=True).click()
    config = page.locator('[data-editor="settings"]')
    config.locator('[name="mode"]').select_option("shadow")
    config.locator('[name="allocate_overhead"]').check()
    config.get_by_role("button", name="Preview financial impact").click()
    expect(config.locator("output")).to_contain_text("Projected commitments")
    config.get_by_role("button", name="Confirm preview").click()
    expect(page.get_by_role("cell", name="Shadow")).to_be_visible()
    expect(page.get_by_role("cell", name="$0.00").first).to_be_visible()
    output = os.environ.get("PAC_FIN04_SCREENSHOTS")
    if output:
        Path(output).mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(Path(output) / "enterprise-shadow.png"), full_page=True)
    page.set_viewport_size({"width": 420, "height": 850})
    page.evaluate("""() => {
        localStorage.setItem('pac-theme', 'dark');
        applyTheme();
    }""")
    expect(page.locator("html")).to_have_attribute("data-theme", "dark")
    expect(page.get_by_role("heading", name="Ground Operations Director")).to_be_visible()
    if output:
        page.screenshot(path=str(Path(output) / "enterprise-dark-mobile.png"), full_page=True)
    assert not errors, errors
    browser.close()

server.shutdown()
