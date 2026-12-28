"""Real Chromium Fleet workspace and Heritage controls across a server restart."""
from contextlib import closing, contextmanager
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
PASSWORD = "Synthetic-Fleet-Workspace-2026"
HERITAGE = "/api/staff/fleet-types/B733F/heritage"
expect.set_options(timeout=20000)


def serve(data, seed):
    from werkzeug.serving import make_server

    sys.path.insert(0, str(ROOT))
    import app as pac
    import auth
    import company
    from test_acmi_schema import draft

    if seed:
        staff = pac.app.test_client()
        assert staff.post("/api/auth/setup", json={"password": PASSWORD}).status_code == 200
        assert staff.post("/api/staff/fleet-types/B733F/retire", json={"retired": True}).status_code == 200
        with closing(pac.db()) as con, con:
            con.execute("""INSERT INTO pilots(id,name,status,staff,hub,checkride)
                VALUES('PAC0002','Synthetic Observer','Active',0,'KCVG','Passed')""")
            company.assign(con, "PAC0002", "staff_observer")
            con.executemany("""INSERT INTO airframes
                (reg,type,location,status,hours,cycles,hours_since_check,last_flight,fuel_onboard_lbs,
                 fuel_value_usd,fuel_updated_at,fuel_observation_pirep_id,fuel_continuity)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""", [
                ("N001QT", "B752F", "KSEA", "Available", 25.5, 3, 1, "PAC1001", 4600, 2050.25, 1797000000, 101, 1),
                ("N002QT", "B77F", "KJFK", "Inspection", 50.5, 6, 2, "PAC1002", 4900, 2130, 1797000000, 102, 0),
                ("N003QT", "B744F", "PANC", "Available", 75.5, 9, 3, "PAC1003", None, None, None, None, 0),
                ("N004QT", "B738F", "KCVG", "Retired", 100, 12, 4, "PAC1004", None, None, None, None, 0),
                ("N005QT", "B733F", "KSEA", "Available", 125.5, 15, 5, None, None, None, None, None, 0),
                ("N006QT", "A306F", "EDDP", "Available", 150.5, 18, 6, None, None, None, None, None, 0),
            ])
            con.executemany("""INSERT INTO airframes(reg,type,location,status)
                VALUES (?,'B738F','KCVG','Available')""", [(f"N{number:03}QT",) for number in range(8, 57)])
            con.execute("""INSERT INTO airframes(reg,type,location,status,updated)
                VALUES ('N007QT','B733F','KCVG','Booked',?)""", (time.time(),))
            con.execute("INSERT INTO acmi_customers(id,code,name) VALUES ('customer','QA','Synthetic ACMI Customer')")
            draft(con, "roster-contract")
            now = int(time.time())
            con.execute("UPDATE acmi_contracts SET name='Synthetic ACMI Commitment', status='awarded' WHERE id='roster-contract'")
            asset = con.execute("SELECT asset_id FROM airframes WHERE reg='N006QT'").fetchone()[0]
            con.execute("INSERT INTO acmi_aircraft_identities VALUES (?)", (asset,))
            con.execute("""INSERT INTO acmi_aircraft_commitments(id,contract_id,version,asset_id,registration,assigned_at,
                assigned_by,assignment_reason) VALUES ('roster-tail','roster-contract',1,?,'N006QT',?,'PAC0001','Synthetic')""", (asset, now))
        auth._set_password("PAC0002", PASSWORD)
    server = make_server("127.0.0.1", 0, pac.app, threaded=True)
    (data / "port").write_text(str(server.server_port))
    server.serve_forever()


@contextmanager
def server(data, seed=False):
    port = data / "port"
    port.unlink(missing_ok=True)
    with (data / "server.log").open("w", encoding="utf-8") as log:
        process = subprocess.Popen([sys.executable, __file__, "seed" if seed else "restart", str(data)],
                                   cwd=ROOT, env=dict(os.environ, PAC_DATA_DIR=str(data), PAC_STAGING="1"),
                                   stdout=log, stderr=subprocess.STDOUT)
        try:
            for _ in range(300):
                if port.is_file() and port.read_text():
                    break
                if process.poll() is not None:
                    raise RuntimeError((data / "server.log").read_text())
                time.sleep(.1)
            yield f"http://127.0.0.1:{port.read_text()}", process.pid
        finally:
            process.terminate()
            process.wait(timeout=20)


def sign_in(browser, url, pilot="PAC0001"):
    context = browser.new_context(base_url=url, viewport={"width": 1920, "height": 1080}, color_scheme="dark")
    context.route("**/*", lambda request: request.continue_() if request.request.url.startswith(url) else request.abort())
    context.add_init_script("localStorage.setItem('pac-consent','1'); localStorage.setItem('pac-theme','dark')")
    assert context.request.post("/api/auth/login", data={"pilot_id": pilot, "password": PASSWORD}).ok
    return context, context.new_page()


def action(page, identity, name):
    page.get_by_role("button", name=f"Actions for {identity}", exact=True).click()
    page.locator(".fleet-actions-menu:popover-open").get_by_role("button", name=name, exact=True).click()


def roster_checks(page):
    page.goto("/#staff/airframes")
    roster = page.get_by_role("region", name="Airframes", exact=True)
    expect(roster.locator("[data-reg=N001QT]")).to_be_visible()
    for width, height, minimum in ((1280, 720, 8), (1920, 1080, 17), (2560, 1440, 23)):
        page.set_viewport_size({"width": width, "height": height})
        stats = roster.evaluate("""region => {
            const rows = [...region.querySelectorAll('tbody tr[data-reg]')];
            const bottom = Math.min(innerHeight, region.getBoundingClientRect().bottom);
            return {visible: rows.filter(row => row.getBoundingClientRect().bottom <= bottom).length,
                    ordinary: ['N001QT', 'N003QT'].map(reg => region.querySelector('[data-reg=' + reg + ']').offsetHeight),
                    overflow: region.scrollWidth - region.clientWidth,
                    pageOverflow: document.documentElement.scrollWidth - innerWidth};
        }""")
        assert stats["visible"] >= minimum and all(40 <= row <= 52 for row in stats["ordinary"]), (width, stats)
        assert stats["pageOverflow"] <= 2, (width, stats)
        assert stats["overflow"] <= 2, (width, stats)
    page.set_viewport_size({"width": 1920, "height": 1080})
    search = page.get_by_role("searchbox", name="Search aircraft")
    search.fill("qt")
    page.get_by_label("Aircraft type", exact=True).select_option("B752F")
    page.get_by_label("Location", exact=True).select_option("KSEA")
    expect(roster.locator("tr[data-reg]")).to_have_count(1)
    expect(roster.locator("tr[data-reg]")).to_have_attribute("data-reg", "N001QT")
    page.get_by_label("Aircraft type", exact=True).select_option("")
    page.get_by_label("Location", exact=True).select_option("")
    page.get_by_label("Operational status", exact=True).select_option("Grounded")
    expect(roster.locator("tr[data-reg]")).to_have_count(1)
    expect(roster.locator("tr[data-reg]")).to_contain_text("Recorded: Inspection")
    page.get_by_label("Operational status", exact=True).select_option("ACMI committed")
    expect(roster.locator("tr[data-reg]")).to_have_count(1)
    expect(roster.locator("tr[data-reg]")).to_have_attribute("data-reg", "N006QT")
    page.get_by_role("button", name="Actions for N006QT").click()
    menu = page.locator(".fleet-actions-menu:popover-open")
    for unavailable in ("Edit airframe", "Sign off A-check", "Retire airframe", "Delete airframe"):
        expect(menu.get_by_role("button", name=unavailable, exact=True)).to_have_count(0)
    page.keyboard.press("Escape")
    page.get_by_label("Operational status", exact=True).select_option("")
    retired = page.get_by_label("Show retired aircraft")
    expect(roster.locator("[data-reg=N004QT], [data-reg=N005QT]")).to_have_count(0)
    expect(roster.locator("[data-reg=N007QT]")).to_contain_text("Booked")
    retired.check()
    expect(roster.locator("[data-reg=N004QT]")).to_contain_text("Airframe retired")
    expect(roster.locator("[data-reg=N005QT]")).to_contain_text("Type retired")
    retired.uncheck()
    search.fill("N001QT")
    action(page, "N001QT", "View fuel inventory")
    fuel = page.get_by_role("dialog", name="Fuel inventory · N001QT")
    expect(fuel).to_contain_text("$2,050.25")
    expect(fuel).to_contain_text("PIREP 101")
    expect(fuel).to_contain_text("Average unit cost")
    fuel.get_by_role("button", name="Close").click()
    roster.get_by_role("link", name="N001QT").click()
    expect(page.locator("#detailTitle")).to_contain_text("N001QT")
    page.keyboard.press("Escape")
    return roster, search, retired


def airframe_actions(page, roster, search, retired):
    page.get_by_role("button", name="Add airframe", exact=True).click()
    add = page.get_by_role("dialog", name="Add airframe")
    add.get_by_label("Registration").fill("N099QT")
    add.get_by_label("Aircraft type").select_option("B738F")
    add.get_by_label("Ownership", exact=True).select_option("owned")
    add.get_by_role("button", name="Add airframe").click()
    expect(add).to_be_hidden()
    search.fill("N099QT")
    expect(roster.locator("[data-reg=N099QT]")).to_be_visible()
    action(page, "N099QT", "Edit airframe")
    edit = page.get_by_role("dialog", name="Edit airframe · N099QT")
    edit.get_by_label("Location (ICAO)").fill("KSEA")
    edit.get_by_label("Recorded status").select_option("Inspection")
    edit.get_by_role("button", name="Save airframe").click()
    expect(roster.locator("[data-reg=N099QT]")).to_contain_text("KSEA")
    page.once("dialog", lambda prompt: prompt.accept("N098QT"))
    action(page, "N099QT", "Rename registration")
    expect(roster.locator("[data-reg=N099QT]")).to_have_count(0)
    search.fill("N098QT")
    renamed = roster.locator("[data-reg=N098QT]")
    availability = renamed.locator(".fleet-status")
    expect(availability).to_have_text("Grounded")
    page.once("dialog", lambda confirm: confirm.accept())
    with page.expect_response(lambda response: response.url.endswith("/api/staff/airframes") and response.request.method == "POST") as request:
        action(page, "N098QT", "Sign off A-check")
    assert request.value.ok, request.value.text()
    # The POST completes before the roster reload. Wait for the new status so a
    # later action cannot open a menu in a roster that is about to be replaced.
    expect(availability).to_have_text("Available")
    page.once("dialog", lambda confirm: confirm.accept())
    action(page, "N098QT", "Retire airframe")
    expect(roster.locator("[data-reg=N098QT]")).to_have_count(0)
    retired.check()
    expect(roster.locator("[data-reg=N098QT]")).to_contain_text("Airframe retired")
    page.once("dialog", lambda confirm: confirm.accept())
    action(page, "N098QT", "Restore airframe")
    expect(roster.locator("[data-reg=N098QT]")).to_contain_text("Available")
    page.once("dialog", lambda confirm: confirm.dismiss())
    action(page, "N098QT", "Delete airframe")
    expect(roster.locator("[data-reg=N098QT]")).to_be_visible()
    page.once("dialog", lambda confirm: confirm.accept())
    action(page, "N098QT", "Delete airframe")
    expect(roster.locator("[data-reg=N098QT]")).to_have_count(0)


def heritage_dialog(page):
    action(page, "B733F", "Configure Heritage")
    return page.get_by_role("dialog", name="Configure Heritage · B733F")


def browser_checks(folder):
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        with server(folder, seed=True) as (url, first_pid):
            owner, page = sign_in(browser, url)
            errors = []
            page.on("pageerror", lambda error: errors.append(error))
            airframe_actions(page, *roster_checks(page))
            for route, heading in (("mx", "Maintenance"), ("mx-control", "Maintenance Control"),
                                   ("mx-planning", "Maintenance Planning"), ("mx-config", "Maintenance Configuration"),
                                   ("recs", "Recommendations"), ("types", "Fleet Types")):
                page.locator(f"#staffNav [data-st={route}]").click()
                expect(page.get_by_role("heading", name=heading, exact=True)).to_be_visible()
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 2"), route
            dialog = heritage_dialog(page)
            dialog.get_by_role("checkbox", name="B738F").check()
            dialog.get_by_role("checkbox", name="B752F").check()
            page.route("**" + HERITAGE, lambda route: route.fulfill(status=409, json={"error": "Fixture rejected save"}))
            dialog.get_by_role("button", name="Save", exact=True).click()
            expect(dialog.get_by_role("alert")).to_have_text("Fixture rejected save")
            expect(page.locator("[data-type=B733F]")).to_contain_text("Retired")
            page.unroute("**" + HERITAGE)
            dialog.get_by_role("button", name="Save", exact=True).click()
            expect(page.locator("[data-type=B733F]")).to_contain_text("Heritage")
            assert not errors, errors
            owner.close()
            observer, page = sign_in(browser, url, "PAC0002")
            page.goto("/#staff/airframes")
            page.get_by_role("button", name="Actions for N001QT").click()
            expect(page.locator(".fleet-actions-menu:popover-open").get_by_role("button")).to_have_count(3)
            assert observer.request.delete("/api/staff/airframes/N001QT").status == 403
            observer.close()

        with server(folder) as (url, restarted_pid):
            assert first_pid != restarted_pid
            owner, page = sign_in(browser, url)
            page.goto("/#staff/types")
            expect(page.locator("[data-type=B733F]")).to_contain_text("Heritage")
            dialog = heritage_dialog(page)
            for aircraft in ("B738F", "B752F"):
                expect(dialog.get_by_role("checkbox", name=aircraft)).to_be_checked()
            dialog.get_by_role("checkbox", name="B738F").uncheck()
            dialog.get_by_role("button", name="Cancel").click()
            expect(heritage_dialog(page).get_by_role("checkbox", name="B738F")).to_be_checked()
            owner.close()
            browser.close()
    print("ok  Chromium Fleet navigation, 3 desktop sizes, restrictions, roster actions and restart-persistent Heritage")


if __name__ == "__main__":
    if len(sys.argv) > 1:
        serve(Path(sys.argv[2]), sys.argv[1] == "seed")
    else:
        with tempfile.TemporaryDirectory(prefix="pac-fleet-browser-") as temp:
            data = Path(temp)
            shutil.copy2(ROOT / "data/runways.json", data)
            browser_checks(data)
