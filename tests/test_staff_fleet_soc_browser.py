"""Chromium checks for shared guidance, ownership and SOC naming controls."""
from contextlib import closing
import os
from pathlib import Path
import shutil
import tempfile
from threading import Thread
import time

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from test_nominal_range import csv_fixture, prepare_policy
from test_soc_csv_numbers import abx_fixture, prepare_abx
from test_soc_operations import PASSWORD, change_policy, setup
from test_staff_schedules import URL, json_ok


ROOT = Path(__file__).resolve().parents[1]
expect.set_options(timeout=20000)


def connect(browser, origin, *, dark=False, touch=False):
    context = browser.new_context(base_url=origin, viewport={"width": 390 if touch else 1600, "height": 900},
                                  color_scheme="dark" if dark else "light", has_touch=touch, is_mobile=touch)
    context.add_init_script("localStorage.setItem('pac-consent','1')")
    context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(origin) else route.abort())
    assert context.request.post("/api/auth/login", data={"pilot_id":"PAC0001","password":PASSWORD}).ok
    return context, context.new_page()


def ownership(browser, origin):
    colors = []
    for touch, dark in ((False, False), (True, True)):
        context, page = connect(browser, origin, dark=dark, touch=touch)
        page.goto("/#staff/airframes")
        help_button = page.get_by_role("button", name="Help for Ownership", exact=True)
        roster = page.get_by_role("region", name="Airframes", exact=True)
        selector = page.get_by_label("Ownership", exact=True)
        expect(roster.locator("[data-reg=N001PC]")).to_contain_text("Dry lease")
        expect(roster.locator("[data-reg=N002PC]")).to_contain_text("Wet lease")
        selector.select_option("leased")
        expect(roster.locator("[data-reg=N001PC]")).to_be_visible()
        expect(roster.locator("[data-reg=N002PC]")).to_have_count(0)
        selector.select_option("owned")
        expect(roster.locator("[data-reg=N001PC]")).to_have_count(0)
        selector.select_option("")
        tooltip = page.locator(".staff-help-popover:popover-open")
        if touch:
            help_button.tap()
        else:
            help_button.hover()
        expect(tooltip).to_contain_text("dry lease")
        colors.append(tooltip.evaluate("element => getComputedStyle(element).backgroundColor"))
        assert tooltip.evaluate("""element => {
            const rect = element.getBoundingClientRect();
            return rect.left >= 0 && rect.right <= innerWidth && rect.top >= 0 && rect.bottom <= innerHeight;
        }""")
        if touch:
            help_button.tap()
            expect(tooltip).to_have_count(0)
        else:
            page.mouse.move(0, 0)
            expect(tooltip).to_have_count(0)
            help_button.focus()
            expect(tooltip).to_be_visible()
            assert help_button.get_attribute("aria-describedby")
            help_button.press("Escape")
            expect(tooltip).to_have_count(0)
        context.close()
    assert colors[0] != colors[1], colors


def edit_name(page):
    page.goto("/#staff/schedules")
    page.get_by_role("button", name="New schedule", exact=True).click()
    editor = page.get_by_role("region", name="New Basic service")
    model = editor.get_by_label("Scheduling model", exact=True)
    expect(model).to_have_value("basic")
    expect(editor.locator('[name="departure"],[name="offset"]')).to_have_count(0)
    editor.get_by_label("Departure airport", exact=True).fill("KCVG")
    editor.get_by_label("Arrival airport", exact=True).fill("KCLT")
    editor.get_by_label("Estimated block", exact=True).fill("01:35")
    editor.get_by_label("Flight number", exact=True).fill("575")
    editor.get_by_role("checkbox", name="B738F", exact=False).first.check()
    expect(editor.locator("[data-service-name]")).to_have_text("KCVG – KCLT")
    model.select_option("advanced")
    advanced = page.get_by_role("region", name="New schedule", exact=True)
    expect(advanced.get_by_label("Origin ICAO", exact=True)).to_have_value("KCVG")
    expect(advanced.locator('[name="departure"]')).to_be_visible()
    advanced.locator('[name="departure"]').fill("10:30")
    advanced.get_by_label("Scheduling model", exact=True).select_option("basic")
    expect(editor.get_by_label("Flight number", exact=True)).to_have_value("575")
    model.select_option("advanced")
    expect(advanced.locator('[name="departure"]')).to_have_value("10:30")
    advanced.get_by_role("button", name="Add sector", exact=True).click()
    advanced.get_by_label("Destination ICAO", exact=True).last.fill("KMIA")
    expect(advanced.locator("[data-service-name]")).to_have_text("KCVG – KCLT – KMIA")
    advanced.get_by_role("button", name="Close", exact=True).click()
    page.get_by_role("button", name="New schedule", exact=True).click()
    editor.get_by_label("Departure airport", exact=True).fill("KCVG")
    editor.get_by_label("Arrival airport", exact=True).fill("KCLT")
    editor.get_by_label("Estimated block", exact=True).fill("01:35")
    editor.get_by_label("Flight number", exact=True).fill("575")
    editor.get_by_role("checkbox", name="B738F", exact=False).first.check()
    editor.get_by_text("Advanced settings", exact=True).click()
    editor.get_by_label("Custom service name", exact=True).fill("Retained UI name")
    editor.get_by_role("button", name="Save draft", exact=True).click()
    expect(editor.get_by_text("Draft saved.", exact=True)).to_be_visible()
    editor.get_by_role("button", name="Close", exact=True).click()
    page.get_by_label("Search", exact=True).fill("Retained UI name")
    page.get_by_role("button", name="Apply filters", exact=True).click()
    row = page.get_by_role("row").filter(has_text="Retained UI name")
    row.get_by_role("button", name="Edit", exact=True).click()
    editor = page.get_by_role("region", name="Basic service editor")
    expect(editor.locator("[data-service-name]")).to_have_text("Retained UI name")
    editor.get_by_text("Advanced settings", exact=True).click()
    editor.get_by_role("button", name="Reset to automatic").click()
    expect(editor.locator("[data-service-name]")).to_have_text("KCVG – KCLT")
    editor.get_by_role("button", name="Save draft", exact=True).click()
    expect(editor.get_by_text("Draft saved.", exact=True)).to_be_visible()
    editor.get_by_role("button", name="Close", exact=True).click()


def bulk_review(page):
    page.get_by_label("Search", exact=True).fill("Label test")
    page.get_by_role("button", name="Apply filters", exact=True).click()
    expect(page.get_by_role("button", name="Label test 01", exact=True)).to_be_visible()
    page.get_by_label("Select current page").check()
    page.get_by_role("button", name="Next page", exact=True).click()
    next_page_service = page.get_by_role("button", name="Label test 26", exact=True)
    expect(next_page_service).to_be_visible()
    expect(page.locator("[data-soc-selected]")).to_contain_text("25 selected")
    page.get_by_label("Select current page").check()
    expect(page.locator("[data-soc-selected]")).to_contain_text("27 selected")
    next_page_service.click()
    detail = page.get_by_role("region", name="Label test 26", exact=True)
    expect(detail).to_contain_text("Publication")
    expect(detail.locator("details").last).not_to_have_attribute("open", "")
    detail.get_by_role("button", name="Close", exact=True).click()
    expect(next_page_service).to_be_focused()
    page.get_by_role("button", name="Regenerate selected names").click()
    dialog = page.get_by_role("region", name="Regenerate Service Names")
    dialog.get_by_role("button", name="Preview name changes").click()
    expect(dialog).to_contain_text("27 skipped")
    dialog.get_by_label("Approve Label test 01", exact=True).check()
    dialog.get_by_role("button", name="Preview name changes").click()
    expect(dialog).to_contain_text("1 will change")
    dialog.get_by_role("button", name="Review and confirm").click()
    confirmation = page.get_by_role("dialog", name="Confirm service name regeneration")
    confirmation.get_by_role("button", name="Regenerate service names").click()
    expect(dialog.get_by_role("status")).to_contain_text("1 drafts updated")
    dialog.get_by_role("button", name="Close", exact=True).click()
    page.get_by_role("button", name="Import and export", exact=True).click()
    expect(page.get_by_role("button", name="Legacy migration", exact=True)).to_be_visible()


def exercise(app, origin):
    owner, *_ = setup(app)
    change_policy(owner, default_scheduling_model="basic", allow_new_advanced=True)
    prepare_policy(app)
    with closing(app.db()) as con, con:
        now = time.time()
        con.execute("UPDATE airframes SET ownership='leased',lease_until=?,next_payment=? WHERE reg='N001PC'",
                    (now + 864000, now + 86400))
        con.execute("UPDATE airframes SET ownership='wet_lease',lease_until=? WHERE reg='N002PC'", (now + 864000,))
    headers = {"X-Schedule-CSRF": json_ok(owner.get(URL + "/workspace"))["csrf"]}
    for index in range(1, 28):
        terms = dict(name=f"Label test {index:02}", namespace="PAC", scheduling_model="basic",
                     numbers={"basic": 700 + index},
                     legs=[dict(origin="KCVG", destination="KCLT", block=90, types=["B738F"])])
        json_ok(owner.post(URL + "/drafts", json=dict(terms=terms), headers=headers), 201)
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        ownership(browser, origin)
        context, page = connect(browser, origin)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        edit_name(page)
        bulk_review(page)
        page.get_by_label("CSV contents", exact=True).fill(csv_fixture(app))
        page.get_by_role("button", name="Dry run", exact=True).click()
        report = page.locator("[data-soc-import-result]")
        expect(report.get_by_text("Range advisory (B763F)", exact=False)).to_have_count(2)
        expect(report.get_by_role("button", name="Import drafts", exact=True)).to_be_enabled()
        prepare_abx(app, owner, headers)
        page.get_by_label("CSV contents", exact=True).fill(abx_fixture(app))
        resolve = page.get_by_label("Automatically resolve flight-number conflicts", exact=True)
        expect(resolve).to_be_checked()
        resolve.uncheck()
        page.get_by_role("button", name="Dry run", exact=True).click()
        expect(report.get_by_role("button", name="Import 23 eligible drafts and skip 2 unresolved")).to_be_visible()
        resolve.check()
        expect(report.get_by_role("button", name="Import 23 eligible drafts and skip 2 unresolved")).to_have_count(0)
        page.get_by_role("button", name="Dry run", exact=True).click()
        reassigned = report.get_by_role("row").filter(has_text="ABX EDDK – KCVG")
        expect(reassigned).to_contain_text("PAC221 → PAC225")
        expect(reassigned).to_contain_text("Automatically reassigned")
        expect(report.get_by_role("status")).to_contain_text("2 Automatically reassigned")
        expect(report.get_by_text("3,708 NM", exact=False)).to_have_count(2)
        report.get_by_role("button", name="Import drafts", exact=True).click()
        expect(report.get_by_role("status")).to_contain_text("25 Created")
        assert not errors, errors
        context.close()
        browser.close()
    print("ok Fleet ownership and hover, focus and touch help; SOC naming, editor modes and cross-page normalization")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="pac-fleet-soc-browser-") as temp:
        os.environ["PAC_DATA_DIR"] = temp
        shutil.copy2(ROOT / "data/runways.json", temp)
        import app

        server = make_server("127.0.0.1", 0, app.app, threaded=True)
        Thread(target=server.serve_forever, daemon=True).start()
        try:
            exercise(app, f"http://127.0.0.1:{server.server_port}")
        finally:
            server.shutdown()
