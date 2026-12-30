"""Exercise the pilot and Staff fleet views in Chromium with isolated PAC state."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from threading import Thread

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from ux_04_fixtures import PASSWORD, fixtures

ROOT = Path(os.environ.get("PAC_UX04_BASELINE", Path(__file__).resolve().parents[1]))
BASELINE = "PAC_UX04_BASELINE" in os.environ
SCREENSHOTS = os.environ.get("PAC_UX04_SCREENSHOTS")
expect.set_options(timeout=15000)

if __name__ == "__main__" and len(sys.argv) == 1:
    with tempfile.TemporaryDirectory(prefix="pac-ux04-browser-") as temp:
        shutil.copy2(ROOT / "data/runways.json", Path(temp) / "runways.json")
        sys.exit(subprocess.run([sys.executable, __file__, "--isolated"], cwd=ROOT,
                                env=dict(os.environ, PAC_DATA_DIR=temp, PAC_STAGING="1")).returncode)

sys.path.insert(0, str(ROOT))
import app as A


def capture(page, name):
    if SCREENSHOTS:
        folder = Path(SCREENSHOTS)
        folder.mkdir(parents=True, exist_ok=True)
        page.evaluate("document.fonts.ready")
        page.screenshot(path=folder / f"{name}.jpg", type="jpeg", quality=85, animations="disabled")


def login(page, account):
    page.goto("/up")
    assert page.evaluate("""async ([pilot_id, password]) => (await fetch('/api/auth/login', {
      method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({pilot_id,password})
    })).ok""", [account, PASSWORD])


def browser_fixture():
    accounts = fixtures(A)
    A.save_fleet_custom("A332F", {"retired": False})
    A.save_fleet_custom("B742F", {"retired": True})
    with A.db() as con:
        con.execute("UPDATE airframes SET status='Retired' WHERE type='B742F'")
    import liveries
    liveries.save([dict(id=id_, type=code, sim=sim, model="Test Add-on", title="PAC House Colours",
        painter="Fixture Painter", kind="link", url="https://example.com/pac-test-livery", file="", preview="")
        for id_, code, sim in [("ux04-livery", "A332F", "MSFS"), ("ux04-heritage", "B742F", "X-Plane")]])
    return accounts


def open_context(browser, base, width, height, theme):
    context = browser.new_context(base_url=base, viewport={"width":width, "height":height})
    context.add_init_script(f"localStorage.setItem('pac-consent','1');localStorage.setItem('pac-theme','{theme}')")
    context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(base) else route.abort())
    return context


ACTIVE_CODES = ["B733F", "B738F", "B752F", "A306F", "B763F", "A332F", "MD11F", "B77F", "B748F"]
NARROWBODY_CODES = ACTIVE_CODES[:3]
WIDEBODY_CODES = ACTIVE_CODES[3:]
HERITAGE_CODES = ["B732F", "B722F", "B742F"]


def expect_catalogue(page, codes):
    cards = page.locator("[data-fleet-code]")
    expect(cards).to_have_count(len(codes))
    assert cards.evaluate_all("cards => cards.map(card => card.dataset.fleetCode)") == codes


def check_pilot(page, accounts, size):
    login(page, accounts["pilot"])
    page.goto("/#fleet")
    if BASELINE:
        expect(page.get_by_role("heading", name="The fleet")).to_be_visible()
        capture(page, "before-catalogue-" + size)
        return
    expect(page.get_by_role("heading", name="PAC Fleet")).to_be_visible()
    expect_catalogue(page, ACTIVE_CODES)
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
    capture(page, "catalogue-" + size)
    page.get_by_role("button", name="Heritage", exact=True).click()
    expect_catalogue(page, HERITAGE_CODES)
    classic = page.locator('[data-fleet-code="B742F"]')
    expect(classic.get_by_text("Retired", exact=True)).to_be_visible()
    expect(classic.locator(".fleet-type-info dd").first).to_have_text("0")
    heritage_art = classic.get_by_role("img", name="Illustration of the Boeing 747-200F in PAC livery")
    heritage_art.scroll_into_view_if_needed()
    assert heritage_art.evaluate("img => img.decode().then(() => img.naturalWidth > 0)")
    classic.get_by_text("Aircraft Details", exact=False).click()
    expect(classic.get_by_text("Max takeoff weight")).to_be_visible()
    expect(classic.get_by_role("link", name="Get it on", exact=False)).to_have_attribute(
        "href", "/api/fleet/liveries/ux04-heritage/download")
    expect(page.locator('[data-fleet-code="B722F"]').get_by_text("Heritage", exact=True)).to_be_visible()
    page.get_by_role("button", name="Narrowbody").click()
    expect_catalogue(page, NARROWBODY_CODES)
    page.get_by_role("button", name="Widebody").click()
    expect_catalogue(page, WIDEBODY_CODES)
    a330 = page.locator('[data-fleet-code="A332F"]')
    expect(a330).to_contain_text("A332F / A333")
    art = a330.get_by_role("img", name="Illustration of the Airbus A330-300P2F in PAC livery")
    art.scroll_into_view_if_needed()
    expect(art).to_be_visible()
    assert art.evaluate("(img) => img.decode().then(() => img.naturalWidth > 0)")
    a330.get_by_text("Aircraft Details", exact=False).click()
    expect(a330.get_by_text("Minimum runway")).to_be_visible()
    a330.get_by_text("Cargo and ULD configuration", exact=False).click()
    expect(a330.get_by_role("columnheader", name="Supported ULD and maximum gross weight")).to_be_visible()
    link = a330.get_by_role("link", name="Get it on", exact=False)
    expect(link).to_have_attribute("href", "/api/fleet/liveries/ux04-livery/download")
    redirect = page.request.get("/api/fleet/liveries/ux04-livery/download", max_redirects=0)
    assert redirect.status == 302 and redirect.headers["location"] == "https://example.com/pac-test-livery"
    a330.scroll_into_view_if_needed()
    capture(page, "aircraft-details-" + size)

    locations = a330.get_by_role("button", name="Fleet Locations", exact=False)
    locations.focus()
    locations.press("Enter")
    dialog = page.get_by_role("dialog", name="Fleet Locations", exact=False)
    expect(dialog.get_by_role("button", name="Close")).to_be_focused()
    expect(dialog.get_by_role("status")).to_contain_text("1 in flight")
    expect(dialog.get_by_role("heading", name="Location unknown", exact=False)).to_be_visible()
    expect(dialog.get_by_text("UX-AIR", exact=True)).to_be_visible()
    dialog.get_by_label("Airport or registration").fill("UX-RES")
    expect(dialog.get_by_role("row").filter(has_text="UX-RES")).to_contain_text("Reserved / committed")
    expect(dialog.get_by_text("PAC9981")).to_have_count(0)
    dialog.get_by_label("Availability").select_option("available")
    expect(dialog.get_by_text("No aircraft match these filters.")).to_be_visible()
    dialog.get_by_label("Airport or registration").clear()
    dialog.get_by_label("Availability").select_option("")
    with A.db() as con:
        con.execute("UPDATE airframes SET location='KCVG' WHERE reg='UX-A330'")
    dialog.get_by_role("button", name="Refresh", exact=True).click()
    expect(dialog.get_by_role("row").filter(has_text="UX-A330")).to_contain_text("KCVG")
    assert dialog.locator(".staff-table-scroll").evaluate_all(
        "(regions) => regions.every(region => region.scrollWidth <= region.clientWidth + 1)"
    )
    capture(page, "pilot-locations-" + size)
    page.keyboard.press("Escape")
    expect(dialog).not_to_be_visible()
    expect(locations).to_be_focused()
    with A.db() as con:
        con.execute("UPDATE airframes SET location='PANC' WHERE reg='UX-A330'")

    if size == "desktop":
        page.route("**/static/fleet/profiles/B738F*", lambda route: route.abort())
        page.reload()
        b738 = page.locator('[data-fleet-code="B738F"]')
        expect(b738.get_by_text("Profile artwork unavailable")).to_be_visible()
        expect(b738.get_by_role("button", name="Fleet Locations", exact=False)).to_be_visible()


def check_inventory_changes(page):
    page.goto("/#fleet")
    expect_catalogue(page, ACTIVE_CODES)

    # B744F has no seeded tail. Exercise actual inventory changes on a type with existing artwork.
    b744 = page.locator('[data-fleet-code="B744F"]')
    with A.db() as con:
        con.execute("INSERT INTO airframes(reg,type,location,status) VALUES ('UX-744','B744F','KCVG','Available')")
    page.reload()
    expect_catalogue(page, ACTIVE_CODES[:-1] + ["B744F", "B748F"])
    page.get_by_role("button", name="Widebody").click()
    expect(b744).to_be_visible()
    with A.db() as con:
        con.execute("UPDATE airframes SET status='Retired' WHERE reg='UX-744'")
    page.reload()
    expect_catalogue(page, ACTIVE_CODES)
    page.get_by_role("button", name="Widebody").click()
    expect_catalogue(page, WIDEBODY_CODES)
    page.get_by_role("button", name="Heritage", exact=True).click()
    expect_catalogue(page, HERITAGE_CODES)
    with A.db() as con:
        con.execute("INSERT INTO airframes(reg,type,location,status) VALUES ('UX-744B','B744F','KCVG','Available')")
    page.reload()
    expect(b744).to_be_visible()
    with A.db() as con:
        con.execute("DELETE FROM airframes WHERE reg='UX-744B'")
    page.reload()
    expect_catalogue(page, ACTIVE_CODES)
    A.save_fleet_custom("B744F", {"retired": True})
    with A.db() as con:
        con.execute("UPDATE airframes SET status='Available' WHERE reg='UX-744'")
    page.reload()
    expect_catalogue(page, ACTIVE_CODES)
    page.get_by_role("button", name="Heritage", exact=True).click()
    expect_catalogue(page, HERITAGE_CODES + ["B744F"])
    expect(b744.locator(".fleet-type-info dd").first).to_have_text("1")

    # Keep only one active A332F at a time. Existing bookings and ACARS observations
    # classify UX-RES as reserved and UX-AIR as in flight in Fleet Locations.
    a330 = page.locator('[data-fleet-code="A332F"]')
    for reg, status in [("UX-MX", "Maintenance"), ("UX-RES", "Available"), ("UX-AIR", "Booked")]:
        with A.db() as con:
            con.execute("UPDATE airframes SET status='Retired' WHERE type='A332F'")
            con.execute("UPDATE airframes SET status=? WHERE reg=?", (status, reg))
        page.reload()
        expect(a330.locator(".fleet-type-info dd").first).to_have_text("1")
        page.get_by_role("button", name="Widebody").click()
        expect_catalogue(page, WIDEBODY_CODES)

    # Tied weights use model name, even when it differs from code order. Unknown weights come last.
    A.save_fleet_custom("B738F", {"mtow_lbs": A.FLEET["B733F"]["mtow_lbs"], "name": "Boeing 737-100 Test"})
    A.save_fleet_custom("A332F", {"mtow_lbs": None})
    A.save_fleet_custom("B742F", {"mtow_lbs": 0})
    page.reload()
    narrow = ["B738F", "B733F", "B752F"]
    wide = [code for code in WIDEBODY_CODES if code != "A332F"] + ["A332F"]
    expect_catalogue(page, narrow + wide)
    page.get_by_role("button", name="Narrowbody").click()
    expect_catalogue(page, narrow)
    page.get_by_role("button", name="Widebody").click()
    expect_catalogue(page, wide)
    page.get_by_role("button", name="Heritage", exact=True).click()
    expect_catalogue(page, ["B732F", "B722F", "B744F", "B742F"])


def check_staff(page, accounts, size):
    login(page, accounts["site"])
    page.goto("/#staff/otto")
    expect(page.get_by_role("button", name="Active Operations")).to_be_visible()
    if BASELINE:
        page.get_by_role("button", name="Dispatch Flight").click()
        page.get_by_label("Dispatch mode").select_option("positioning")
        expect(page.get_by_label("Aircraft", exact=True)).to_be_visible()
        capture(page, "before-otto-positioning-" + size)
        return
    page.get_by_role("button", name="Fleet Locations", exact=True).click()
    expect(page.get_by_role("heading", name="Fleet Locations")).to_be_visible()
    station = page.locator('[data-fleet-station="PANC"]')
    expect(station).to_contain_text("dispatchable")
    page.get_by_label("Airport", exact=True).fill("Anchorage")
    expect(page.locator('[data-fleet-station="KCVG"]')).to_have_count(0)
    station.locator("summary").click()
    expect(station.get_by_role("row").filter(has_text="UX-RES")).to_contain_text("PAC9981")
    capture(page, "staff-locations-" + size)
    station.get_by_role("button", name="Plan Otto dispatch for UX-A330").click()
    origin = page.get_by_role("combobox", name="Origin airport")
    tails = page.get_by_label("Aircraft", exact=True)
    expect(origin).to_have_value("PANC")
    expect(tails).to_have_value("UX-A330")
    page.get_by_label("Aircraft type").select_option("B738F")
    expect(tails).to_have_value("")
    expect(tails.locator('option[value="UX-737"]')).to_have_count(1)
    expect(tails.locator('option[value="UX-737B"]')).to_have_count(0)
    origin.fill("Cincinnati")
    expect(page.get_by_role("option", name="KCVG — Cincinnati", exact=False)).to_be_visible()
    capture(page, "otto-origins-" + size)
    origin.press("ArrowDown")
    origin.press("Enter")
    expect(origin).to_have_value("KCVG")
    expect(tails.locator('option[value="UX-737B"]')).to_have_count(1)
    expect(tails.locator('option[value="UX-737"]')).to_have_count(0)
    tails.select_option("UX-737B")
    refresh = page.get_by_role("button", name="Refresh aircraft availability")
    expect(refresh).to_be_enabled()
    with A.db() as con:
        con.execute("UPDATE airframes SET status='Maintenance' WHERE reg='UX-737B'")
    refresh.click()
    expect(tails).to_have_value("")
    expect(page.locator("[data-origin-status]")).to_contain_text("UX-737B is no longer eligible")
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
    with A.db() as con:
        con.execute("UPDATE airframes SET status='Available' WHERE reg='UX-737B'")


def run():
    accounts = browser_fixture()
    server = make_server("127.0.0.1", 0, A.app, threaded=True)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=os.environ.get("PAC_CHROMIUM_EXECUTABLE"))
            for size, width, height, theme in [("desktop", 1440, 1000, "light"), ("mobile", 390, 844, "dark")]:
                for exercise in (check_pilot, check_staff):
                    with open_context(browser, f"http://127.0.0.1:{server.server_port}", width, height, theme) as context:
                        page = context.new_page()
                        exercise(page, accounts, size)
            if not BASELINE:
                with open_context(browser, f"http://127.0.0.1:{server.server_port}", 1440, 1000, "light") as context:
                    check_inventory_changes(context.new_page())
            browser.close()
    finally:
        server.shutdown()
        thread.join()


if __name__ == "__main__":
    run()
