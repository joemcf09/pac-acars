"""Small Chromium acceptance check for observer navigation and additive controls."""
from staff_navigation import open_staff_group, open_staff_page, staff_page_link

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
PASSWORD = "Synthetic-Observer-2026"
if len(sys.argv) == 1:
    with tempfile.TemporaryDirectory(prefix="pac-observer-browser-") as temp:
        data = Path(temp) / "data"
        data.mkdir()
        shutil.copy2(ROOT / "data" / "runways.json", data / "runways.json")
        sys.exit(subprocess.run([sys.executable, __file__, "--isolated"], cwd=ROOT,
                                env=dict(os.environ, PAC_DATA_DIR=str(data))).returncode)
sys.path.insert(0, str(ROOT))

import app as A  # noqa: E402
import auth  # noqa: E402
import company  # noqa: E402
import hoppie  # noqa: E402
from test_fuel_economy import policy as fuel_policy  # noqa: E402

staff = A.app.test_client()
assert staff.post("/api/auth/setup", json={"password": PASSWORD}).status_code == 200
with A.db() as con:
    for number in (2, 3):
        con.execute("INSERT INTO pilots(id,name,email,hub,joined,status,checkride,staff) VALUES(?,?,?,?,?,?,?,0)",
                    (f"PAC{number:04d}", f"Browser Pilot {number}", f"browser{number}@example.invalid", "KCVG", 1767225600, "Active", "Passed"))
    company.assign(con, "PAC0002", "staff_observer")
    company.assign(con, "PAC0003", "staff_observer")
    company.assign(con, "PAC0003", "dispatcher")
    con.execute("UPDATE hoppie_station_policy SET enabled=1 WHERE station='PACOPS'")
    con.executemany("""INSERT INTO airframes
                    (reg,type,location,status,hours,cycles,hours_since_check,hours_since_heavy,last_flight,fuel_onboard_lbs,note)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?)""", [
        ("NQAT2", "B738F", "KCVG", "Available", 20, 2, 20, 90, "PAC010", 100, None),
        ("NQAT10", "B77F", "KSEA", "Maintenance", 9, 10, 90, 20, "PAC002", 9, None),
        ("NQAT20", "B738F", "KCVG", "Stored", 20, 0, 0, 0, "PAC020", 0, None),
        ("NQAT30", "B738F", "KSEA", "Retired", 100, 30, 100, 100, "PAC030", None, "Retirement history"),
        ("NQAT40", None, None, None, None, None, None, None, None, None, None),
    ])
    con.execute("INSERT INTO aog_cases (reg,status,station) VALUES ('NQAT10','awaiting_parts','KSEA')")
for number in (2, 3):
    auth._set_password(f"PAC{number:04d}", PASSWORD)
hoppie.save_logon(A.DATA, "SYNTHETICHOPPIECODE")
A.save_json(A.SETTINGS_PATH, {**A.settings(), "group_feed_key": "SYNTHETIC-GROUP-KEY",
                                 "pra_pass_secret": "SYNTHETIC-PRA-SECRET"})

server = make_server("127.0.0.1", 0, A.app, threaded=True)
thread = Thread(target=server.serve_forever, daemon=True)
thread.start()
url = f"http://127.0.0.1:{server.server_port}"
images = Path(os.environ["PAC_OBSERVER_SCREENSHOTS"]) if os.environ.get("PAC_OBSERVER_SCREENSHOTS") else None
if images:
    images.mkdir(parents=True, exist_ok=True)


def signin(browser, pilot):
    context = browser.new_context(base_url=url, viewport={"width": 1440, "height": 980})
    context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url) else route.abort())
    response = context.request.post("/api/auth/login", data={"pilot_id": pilot, "password": PASSWORD})
    assert response.ok, (pilot, response.status)
    page = context.new_page()
    page.set_default_timeout(12000)
    page.goto(url + "/#staff")
    expect(page.locator("#staffRoot .staff-heading h1")).to_have_text("Staff", timeout=30000)
    consent = page.locator("#consentOk")
    if consent.is_visible():
        consent.click()
    return context, page


def open_airframes(page):
    open_staff_group(page, "Fleet & Maintenance")
    open_staff_page(page, "airframes")
    return page.locator("#staffBody")


def check_airframe_controls(page):
    errors = []
    requests = []
    page.on("pageerror", lambda error: errors.append(error))
    body = open_airframes(page)
    expect(body.locator("tr[data-reg='NQAT2']")).to_be_visible()
    if images and os.environ.get("PAC_AIRFRAMES_BASELINE"):
        old = subprocess.check_output(
            ["git", "show", os.environ["PAC_AIRFRAMES_BASELINE"] + ":static/app/09-staff.js"], cwd=ROOT
        ).decode("utf-8")
        old = old[old.index("async function staffAirframes("):old.index("async function staffEvents(")]
        page.evaluate("src => new Function(src + ';return staffAirframes()')()", old)
        body.screenshot(path=str(images / "airframes-before.png"), animations="disabled")
        page.evaluate("() => staffAirframes()")
        body.screenshot(path=str(images / "airframes-after.png"), animations="disabled")

    table = body.get_by_role("region", name="Airframes")
    search = body.get_by_role("searchbox", name="Search aircraft")
    retired = body.get_by_role("checkbox", name="Show retired aircraft")
    count = body.locator(".airframe-count")
    rows = table.locator("tbody tr[data-reg^='NQAT']")
    sort = lambda key: table.locator(f"[data-afsort='{key}']")
    registrations = lambda: rows.evaluate_all("rows => rows.map(row => row.dataset.reg)")
    frames = staff.get("/api/staff/airframes").json["airframes"]
    original_retired = next(frame for frame in frames if frame["reg"] == "NQAT30")
    assert next(frame for frame in frames if frame["reg"] == "NQAT10")["aog"]
    total = len(frames)
    shown = sum(not ((frame["status"] == "Retired" or A.FLEET.get(frame["type"], {}).get("retired"))
                    and frame["status"] != "Booked") for frame in frames)
    expect(retired).not_to_be_checked()
    expect(count).to_have_text(f"Showing {shown} of {total} airframes")
    expect(table.locator("th[aria-sort]")).to_contain_text("Registration")
    expect(table.locator("thead button")).to_have_count(10)

    record = lambda request: requests.append(request.url) if "/api/staff/" in request.url else None
    page.on("request", record)
    search.fill("nqat")
    assert registrations() == ["NQAT2", "NQAT10", "NQAT20", "NQAT40"]
    expect(count).to_have_text(f"Showing 4 of {total} airframes")
    sort("reg").press("Enter")
    expect(sort("reg").locator("..")).to_have_attribute("aria-sort", "descending")
    expect(sort("reg")).to_be_focused()
    assert registrations() == ["NQAT40", "NQAT20", "NQAT10", "NQAT2"]
    retired.check()
    assert registrations() == ["NQAT40", "NQAT30", "NQAT20", "NQAT10", "NQAT2"]
    expect(rows.get_by_text("Airframe retired", exact=True)).to_have_count(1)
    retired.uncheck()
    assert registrations() == ["NQAT40", "NQAT20", "NQAT10", "NQAT2"]
    for key, ascending, descending in (
        ("hours", [10, 2, 20, 40], [2, 20, 10, 40]),
        ("cycles", [20, 2, 10, 40], [10, 2, 20, 40]),
        ("check_due_in", [10, 2, 20, 40], [20, 40, 2, 10]),
        ("heavy_due_in", [2, 10, 20, 40], [20, 40, 10, 2]),
        ("fuel_onboard_lbs", [20, 10, 2, 40], [2, 10, 20, 40]),
        ("last_flight", [10, 2, 20, 40], [20, 2, 10, 40]),
    ):
        sort(key).click()
        assert registrations() == [f"NQAT{n}" for n in ascending], key
        sort(key).click()
        assert registrations() == [f"NQAT{n}" for n in descending], key
    for term, matches in (
        ("nqaT2", ["NQAT20", "NQAT2"]),
        ("b738f", ["NQAT20", "NQAT2"]),
        ("737-800bcf", ["NQAT20", "NQAT2"]),
        ("ksea", ["NQAT10"]),
    ):
        search.fill(term)
        assert registrations() == matches, term
    retired.check()
    assert registrations() == ["NQAT30", "NQAT10"]
    retired.uncheck()
    assert registrations() == ["NQAT10"]
    search.fill("no such aircraft")
    expect(table.get_by_text("No aircraft match the current filters.")).to_be_visible()
    expect(count).to_have_text(f"Showing 0 of {total} airframes")
    search.fill("")
    expect(count).to_have_text(f"Showing {shown} of {total} airframes")

    target = table.locator("tr[data-reg='NQAT2']")
    sort("reg").click()
    search.fill("nqat10")
    expect(target).to_have_count(0)
    search.fill("nqat")
    expect(target.locator("input, select")).to_have_count(0)
    assert not requests, requests
    page.remove_listener("request", record)
    target.get_by_role("button", name="Actions for NQAT2", exact=True).click()
    page.get_by_role("button", name="Edit airframe", exact=True).click()
    editor = page.get_by_role("dialog", name="Edit airframe · NQAT2")
    editor.get_by_label("Location (ICAO)").fill("kjfk")
    with page.expect_response(lambda response: response.url.endswith("/api/staff/airframes") and
                              response.request.method == "POST") as saved:
        editor.get_by_role("button", name="Save airframe", exact=True).click()
    assert saved.value.ok
    # The save response precedes a fresh table render. Wait for the normalized
    # location from the server before interacting with the replacement controls.
    expect(target).to_contain_text("KJFK")
    expect(count).to_have_text(f"Showing 4 of {total} airframes")
    expect(sort("reg").locator("..")).to_have_attribute("aria-sort", "ascending")
    expect(search).to_have_value("nqat")
    current = {frame["reg"]: frame for frame in staff.get("/api/staff/airframes").json["airframes"]}
    assert current["NQAT2"]["location"] == "KJFK"
    assert current["NQAT10"]["location"] == "KSEA"
    assert current["NQAT30"] == original_retired

    page.set_viewport_size({"width": 650, "height": 640})
    page.evaluate("document.documentElement.dataset.theme = 'dark'")
    search.fill("")
    sort("reg").scroll_into_view_if_needed()
    assert table.evaluate("el => el.scrollWidth > el.clientWidth && el.scrollHeight > el.clientHeight")
    table.evaluate("el => el.scrollTop = 180")
    assert table.locator("th").first.evaluate(
        "th => Math.abs(th.getBoundingClientRect().top - th.closest('[role=region]').getBoundingClientRect().top) <= 2"
    )
    expect(retired).to_be_enabled()
    assert not errors, errors


try:
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        context, page = signin(browser, "PAC0002")
        expect(page.locator("#staffRoot")).to_contain_text("Staff Observer — Read-only access")
        airframes = open_airframes(page)
        airframes.get_by_role("searchbox", name="Search aircraft").fill("nqat30")
        airframes.get_by_role("checkbox", name="Show retired aircraft").check()
        row = airframes.locator("tr[data-reg='NQAT30']")
        expect(row).to_be_visible()
        expect(airframes.get_by_role("button", name="Add airframe", exact=True)).to_have_count(0)
        row.get_by_role("button", name="Actions for NQAT30").click()
        menu = page.locator(".fleet-actions-menu:popover-open")
        expect(menu.get_by_role("button")).to_have_count(3)
        menu.get_by_role("button", name="View fuel inventory").click()
        inventory = page.get_by_role("dialog", name="Fuel inventory · NQAT30")
        expect(inventory).to_contain_text("Unknown")
        inventory.get_by_role("button", name="Close").click()
        assert context.request.post("/api/staff/airframes", data={"reg": "NQAT30", "type": "B738F", "location": "KJFK"}).status == 403
        open_staff_group(page, "Company")
        expect(page.locator('[data-st="ceo"]')).to_be_visible()
        expect(staff_page_link(page, "market")).to_be_visible()
        expect(page.locator('[data-st="roles"]')).to_be_visible()
        open_staff_page(page, "roles")
        expect(page.locator("#staffRoleTable")).to_be_visible()
        if images and os.environ.get("PAC_ROLES_BASELINE"):
            # Render the exact baseline Roles function against the same synthetic
            # data, then restore the current view for like-for-like screenshots.
            old = subprocess.check_output(["git", "show", os.environ["PAC_ROLES_BASELINE"] + ":static/app/13-company.js"], cwd=ROOT).decode("utf-8")
            old = old[old.index("async function staffRoles()") : old.index("async function staffRelief(")]
            page.evaluate("src => new Function(src + ';return staffRoles()')()", old)
            expect(page.locator("#staffBody")).to_contain_text("What they own")
            page.screenshot(path=str(images / "roles-before.png"), animations="disabled")
            page.evaluate("() => staffRoles()")
            expect(page.locator("#staffRoleTable")).to_be_visible()
        expect(page.locator("#staffBody")).to_contain_text("No additional software permissions")
        expect(page.locator("#staffBody")).to_contain_text("Staff panel — read-only")
        expect(page.locator("#roGo")).to_have_count(0)
        if images:
            page.screenshot(path=str(images / "roles-after.png"), animations="disabled")
        page.get_by_role("button", name="Permissions Matrix").click()
        expect(page.locator("#rolePermissionTable")).to_be_visible()
        expect(page.locator("#rolePermissionTable")).to_contain_text("Site Administrator (account authority)")
        expect(page.locator("#rolePermissionTable")).to_contain_text("Restricted / conditional")
        fuel_row = page.locator("#rolePermissionTable tbody tr").filter(has_text="Fuel economy")
        expect(fuel_row).to_contain_text("inventory settlement setting")
        expect(fuel_row).to_contain_text("Read-only")
        assert page.locator("#rolePermissionTable").evaluate("el => el.scrollWidth > el.parentElement.clientWidth")
        if images:
            page.screenshot(path=str(images / "roles-matrix-after.png"), animations="disabled")
        open_staff_page(page, "ceo")
        expect(page.locator("#ceoPost")).to_be_disabled()
        open_staff_group(page, "Administration")
        open_staff_page(page, "site")
        expect(page.locator("#site_tagline")).to_have_value(A.va.DEFAULT_SITE["tagline"])
        expect(page.locator("#site_tagline")).to_be_disabled()
        expect(page.locator("#grpKey")).to_have_value("********")
        expect(page.locator("#ppSecret")).to_have_value("********")
        if images:
            page.screenshot(path=str(images / "observer-read-only.png"), full_page=False, animations="disabled")

        fuel_url = "/api/staff/fuel"
        fuel = staff.get(fuel_url).json
        headers = {"X-Fuel-CSRF": fuel["csrf"]}
        inventory_setting = "fuel_inventory_accounting_enabled"
        desk = page.locator("#fuelDesk")
        for mode, label, manual_label, market_panel in (
            ("manual", "Manual", "Manual fuel price", "#fuelExternal"),
            ("market_indexed", "Market Indexed", "Manual fallback", "#fuelExternal"),
            ("regional_market_indexed", "Regional Market Indexed", "Manual fallback", "#fuelExternal"),
            ("manual_regional", "Manual Regional (with variability)", "Manual benchmark", "#fuelOffline"),
        ):
            policy = dict(fuel_policy(), mode=mode)
            payload = {"policy": policy, "manual": 2.85}
            if inventory_setting in fuel:
                payload[inventory_setting] = True
            assert staff.post(fuel_url, headers=headers, json=payload).status_code == 200
            open_staff_page(page, "fuel")
            expect(desk.locator("#fuelMode")).to_have_value(mode)
            expect(desk.locator("#fuelMode option:checked")).to_have_text(label)
            expect(desk.locator("#fuelMode")).to_be_disabled()
            expect(desk.get_by_label(manual_label, exact=True)).to_have_value("2.85")
            expect(desk.locator(market_panel)).to_be_visible()
            if inventory_setting in fuel:
                expect(desk.locator("#fuelInventoryAccounting")).to_be_checked()
                expect(desk.locator("#fuelInventoryAccounting")).to_be_disabled()
            expect(desk.get_by_role("heading", name="Regional pricing")).to_be_visible()
            expect(desk.locator(".fuel-entry").filter(has_text="KCVG")).to_contain_text("Fixed $3.100")
            for selector in ("#fuelPolicy button", "#fuelSeed", "#fuelRegenerate", "#fuelCPX",
                             "#fuelPreview", "#fuelRefresh", "#airportRule button",
                             '[data-edit="KCVG"]', '[data-remove="KCVG"]'):
                expect(desk.locator(selector)).to_be_disabled()
            if mode == "manual_regional":
                desk.get_by_label("Departure ICAO").fill("kcvg")
                desk.get_by_role("button", name="Look up saved price").click()
                expect(desk.locator("#fuelResult")).to_contain_text("KCVG · $3.100/US gal · Airport fixed")
            open_staff_page(page, "site")

        def incomplete_fuel(route):
            response = route.fetch()
            data = response.json()
            data.pop("modes")
            route.fulfill(response=response, json=data)

        page.route("**/api/staff/fuel", incomplete_fuel)
        open_staff_page(page, "fuel")
        expect(desk.get_by_role("alert")).to_contain_text("Fuel economy data is incomplete")
        expect(desk.locator("#fuelMode")).to_have_count(0)
        page.unroute("**/api/staff/fuel", incomplete_fuel)

        open_staff_page(page, "shopadmin")
        expect(page.locator("[data-shop-new]")).to_be_disabled()
        expect(page.locator(".shop-management-filters input")).to_be_enabled()
        open_staff_page(page, "programmes")
        expect(page.get_by_role("heading", name="Tours & Rotations")).to_be_visible()
        page.get_by_role("tab", name="Tours", exact=True).click()
        page.locator("[data-state]").select_option("published")
        page.locator("[data-query]").fill("PAC9101")
        expect(page.locator("[data-programme-inspect]")).to_have_count(1)
        page.get_by_role("button", name="Inspect").click()
        expect(page.locator(".programme-editor")).to_contain_text("PAC9101")
        expect(page.locator("[data-save], [data-new], [data-duplicate]")).to_have_count(0)
        page.get_by_role("button", name="Close", exact=True).click()
        expect(page.locator(".programme-editor")).not_to_be_visible()
        assert "csrf" not in context.request.get("/api/staff/programmes").json()
        open_staff_group(page, "Flight Operations")
        open_staff_page(page, "hoppie")
        expect(page.locator("#hccTitle")).to_have_text("Communications Center")
        expect(page.locator("#hccCompose")).to_be_disabled()
        expect(page.locator("#hccRefresh")).to_be_enabled()
        with A.db() as con:
            company.unassign(con, "PAC0002", "staff_observer")
        assert context.request.get("/api/staff/programmes").status == 403
        page.reload()
        # Revocation may redirect the active tab before reload. Verify that
        # reload lands on an ordinary pilot view in either navigation order.
        expect(page.locator("#view-home:visible, #view-dashboard:visible")).to_be_visible()
        expect(page.locator("#view-staff")).not_to_be_visible()
        expect(page.locator('#mainNav [data-view="staff"]')).to_be_hidden()
        context.close()

        context, page = signin(browser, "PAC0003")
        expect(page.locator("#staffRoot")).to_contain_text("assigned management roles remain available")
        open_staff_group(page, "Flight Operations")
        open_staff_page(page, "hoppie")
        expect(page.locator("#hccTitle")).to_have_text("Communications Center")
        expect(page.locator("#hccCompose")).to_be_enabled()
        if images:
            page.screenshot(path=str(images / "observer-dispatcher.png"), full_page=False, animations="disabled")
        context.close()

        context, page = signin(browser, "PAC0001")
        check_airframe_controls(page)
        page.set_viewport_size({"width": 1440, "height": 980})
        expect(page.locator(".staff-workspace")).to_have_attribute("data-mobile", "false")
        open_staff_group(page, "Company")
        open_staff_page(page, "ceo")
        expect(page.locator("#ceoPost")).to_be_enabled()
        open_staff_group(page, "Administration")
        open_staff_page(page, "shopadmin")
        expect(page.locator("[data-shop-new]")).to_be_enabled()
        context.close()
        browser.close()
    print("STAFF OBSERVER BROWSER TEST PASSED")
finally:
    server.shutdown()
    thread.join(timeout=5)
