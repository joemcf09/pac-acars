"""Chromium acceptance for directory, historical audit, contextual links and downloads."""
from contextlib import closing
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from threading import Thread
import time

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

ROOT = Path(__file__).resolve().parents[1]
if len(sys.argv) == 1:
    with tempfile.TemporaryDirectory(prefix="pac-personnel-browser-") as data:
        shutil.copy2(ROOT / "data/runways.json", data)
        sys.exit(subprocess.run([sys.executable, __file__, "--isolated"], cwd=ROOT,
                                env=dict(os.environ, PAC_DATA_DIR=data, PAC_STAGING="1")).returncode)
sys.path.insert(0, str(ROOT))

import app as A
import auth
import company

PASSWORD = "Synthetic-Personnel-Browser"
evidence = os.environ.get("PAC_UX01D_SCREENSHOTS")
now = time.time()
client = A.app.test_client()
assert client.post("/api/auth/setup", json={"password":PASSWORD}).status_code == 200
with closing(A.db()) as con, con:
    con.executemany("""INSERT INTO pilots(id,name,joined,hub,status,checkride,prefs,email)
        VALUES(?,?,?,'KCVG','Active','Passed', '{}','synthetic@example.invalid')""",
        [(f"PAC{i:04}", "Directory Pilot " + str(i).zfill(2), now-90000) for i in range(2, 38)])
    company.assign(con, "PAC0003", "staff_observer")
    con.execute("UPDATE pilots SET name='Target Pilot',prefs=? WHERE id='PAC0035'",
                ('{"vatsim_cid":"1234567","ivao_vid":"188244"}',))
    con.execute("UPDATE pilots SET hub='KMIA' WHERE id='PAC0035'")
    subject = con.execute("SELECT subject FROM shop_subject WHERE pilot_id='PAC0035'").fetchone()[0]
    con.execute("DELETE FROM pilots WHERE id='PAC0037'")
    con.execute("""INSERT INTO pilots(id,name,joined,hub,status,checkride)
        VALUES('PAC0037','Reused Pilot',?,'KCVG','Active','Passed')""", (now,))
    detail = json.dumps({"events":[{"t":now-350,"text":"Fictional departure event"}], "oooi":{"out":now-400},
        "track":[[39.01,-84.7],[34,-82],[25.79,-80.28]], "ofp":{"route":"SYNTHETIC ROUTE"},
        "breakdown":[["Fictional warning",-4]],"economics":{"fuel_cost":149,"revenue":1234,"cost":580},
        "dispatch":{"shipments":[{"awb":"901-12340123","description":"Synthetic cargo","gross_weight_lbs":800}]}})
    con.executemany("""INSERT INTO pireps(pilot_id,filed_at,flight_number,dep,arr,aircraft,registration,review_status,
        block_min,payload_lbs,score,source,detail,demo,status,review_note)
        VALUES('PAC0035',? ,?,'KCVG','KMIA','A306F','N35PC',?,120,800,96,?,?,0,'Delivered','Reviewed in staging')""",
        [(now-i*7200, f"PAC{7400+i}", "Pending" if i == 1 else "Rejected" if i == 2 else "Accepted",
          "Manual" if i == 1 else "X-Plane", detail if i == 0 else "{}") for i in range(29)])
    con.executemany("INSERT INTO applications(submitted,name,pilot_id,status) VALUES(?,?,?,'Approved')",
                    [(now-400, "Linked application", "PAC0035"), (now-500, "Former application", "PAC0037"),
                     (now-600, "Deleted account reference", "PAC9999"), (now-700, "Automated identity", "OTTO")])
    con.execute("""INSERT INTO wallet(pilot_id,time,kind,amount,description,pirep_id)
        VALUES('PAC0035',?,'flight_pay',72,'Synthetic payout',1)""", (now,))
with closing(sqlite3.connect(Path(A.DB_PATH).parent / "problem_reports.sqlite3")) as con, con:
    con.executemany("""INSERT INTO reports(pilot,created,updated,status,description,expected,page,version,browser,token)
        VALUES(?,?,?,'New',?,'Expected behavior','home','test','Chromium',?)""",
        [("PAC0035", now-i, now, f"Report fixture {i}", str(i)) for i in range(26)])
auth._set_password("PAC0003", PASSWORD)
auth._set_password("PAC0004", PASSWORD)

csv = client.get("/api/staff/roster.csv")
assert csv.status_code == 200
assert client.get("/api/bootstrap").status_code == 200
server = make_server("127.0.0.1", 0, A.app, threaded=True)
Thread(target=server.serve_forever, daemon=True).start()
url = f"http://127.0.0.1:{server.server_port}"
expect.set_options(timeout=17000)


def open_site(browser, pid, route, width=1440, scheme="light"):
    context = browser.new_context(base_url=url, viewport={"width":width,"height":920}, color_scheme=scheme)
    context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url) else route.abort())
    context.add_init_script("localStorage.setItem('pac-consent','1')")
    assert context.request.post("/api/auth/login", data={"pilot_id":pid,"password":PASSWORD}).ok
    page = context.new_page()
    page.set_default_timeout(45000)
    page.goto("/#" + route, wait_until="commit")
    return context, page


def shot(page, name):
    if evidence:
        path = Path(evidence)
        path.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=path / f"{name}.jpg", type="jpeg", quality=85, animations="disabled")


def tab(page, name):
    page.get_by_role("navigation", name="Pilot Record sections").get_by_role("link", name=name, exact=True).click()


try:
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        context, page = open_site(browser, "PAC0001", "staff/roster")
        logs = []
        page.on("pageerror", lambda error: logs.append(str(error)))
        toolbar = page.get_by_role("link", name="Download Audit Roster (CSV)")
        page.locator('#staffBody a[href="/api/staff/roster.csv"]').wait_for(timeout=60000)
        expect(toolbar).to_be_visible()
        grid = page.get_by_role("region", name="Pilot directory")
        assert not any("/api/staff/overview" in entry["name"] for entry in page.evaluate("performance.getEntriesByType('resource').map(({name})=>({name}))"))
        expect(grid.locator("tbody tr")).to_have_count(25)
        shot(page,"roster-desktop")
        page.get_by_label("Search pilots").fill("Directory")
        page.get_by_label("Hub",exact=True).select_option("KCVG")
        page.get_by_label("Status",exact=True).select_option("Active")
        page.get_by_role("button",name="Rank",exact=True).click()
        page.get_by_role("button",name="Next",exact=True).click()
        expect(page.get_by_role("status").filter(has_text="Page 2 of 2")).to_be_visible()
        with page.expect_download() as filtered_page:
            toolbar.click()
        assert Path(filtered_page.value.path()).read_bytes() == csv.data
        page.get_by_role("button",name="Clear filters").click()
        page.get_by_role("button",name="Pilot",exact=True).click()
        page.get_by_role("button", name="Next", exact=True).click()
        expect(page.get_by_text("37 pilots · Page 2 of 2")).to_be_visible()
        page.get_by_role("link", name="PAC0035", exact=True).click()
        expect(page.get_by_role("heading", name="Target Pilot PAC0035")).to_be_visible()
        assert subject in page.url
        shot(page,"record-overview")
        page.go_back()
        expect(page.get_by_text("37 pilots · Page 2 of 2")).to_be_visible()
        page.get_by_label("Search pilots").fill("Target")
        page.get_by_label("Hub",exact=True).select_option("KMIA")
        page.get_by_label("Network identifiers").select_option("vatsim")
        expect(grid).to_contain_text("No pilots match")
        page.get_by_label("Network identifiers").select_option("")
        page.get_by_role("button", name="Pilot", exact=True).click()
        expect(page.get_by_text("1 pilots · Page 1 of 1")).to_be_visible()
        with page.expect_download() as download:
            toolbar.click()
        downloaded = download.value
        assert downloaded.suggested_filename == "pac-roster.csv"
        assert Path(downloaded.path()).read_bytes() == csv.data

        with context.expect_page() as opened:
            page.get_by_role("link", name="PAC0035",exact=True).click(modifiers=["Control"])
        new_tab = opened.value
        expect(new_tab.get_by_role("heading", name="Target Pilot PAC0035")).to_be_visible(timeout=45000)
        new_tab.close()
        page.get_by_role("link", name="PAC0035",exact=True).click()
        expect(page.get_by_role("heading", name="Target Pilot PAC0035")).to_be_visible()
        page.get_by_label("Home hub").select_option("KCVG")
        navigation = page.get_by_role("button",name="Staff navigation")
        navigation.click()
        expect(page.get_by_label("Home hub")).to_have_value("KCVG")
        shot(page,"record-collapsed")
        navigation.click()
        page.once("dialog", lambda dialog: dialog.dismiss())
        with page.expect_event("dialog") as pending_confirmation:
            tab(page,"Finance")
        assert "without saving" in pending_confirmation.value.message
        expect(page.get_by_label("Home hub")).to_have_value("KCVG")
        page.get_by_label("Home hub").select_option("KMIA")

        tab(page,"Flight History")
        expect(page.get_by_text("29 flight reports · Page 1 of 2")).to_be_visible()
        shot(page,"flight-history")
        page.get_by_role("button",name="Next",exact=True).click()
        expect(page.get_by_text("29 flight reports · Page 2 of 2")).to_be_visible()
        page.get_by_label("Aircraft type").fill("A306F")
        page.get_by_label("PIREP status").select_option("Accepted")
        page.get_by_role("button",name="Apply filters").click()
        expect(page.get_by_text("27 flight reports · Page 1 of 2")).to_be_visible()
        page.get_by_role("link",name="PAC7400",exact=True).click()
        expect(page.get_by_role("heading", name="PIREP audit · PAC7400")).to_be_visible()
        expect(page.get_by_text("Fictional departure event",exact=False)).to_be_visible()
        expect(page.get_by_text("901-12340123",exact=False)).to_be_visible()
        expect(page.get_by_text("Synthetic payout",exact=False)).to_be_visible()
        shot(page,"pirep-audit")
        page.get_by_role("link",name="← Flight History",exact=True).click()
        expect(page.get_by_label("Aircraft type")).to_have_value("A306F")

        tab(page,"Qualifications")
        expect(page.get_by_role("button",name="Manage type ratings")).to_be_visible()
        page.get_by_label("Transfer hours").fill("12.5")
        page.get_by_role("button",name="Save",exact=True).click()
        expect(page.get_by_text("Pilot Record updated.")).to_be_visible()
        expect(page.get_by_label("Transfer hours")).to_have_value("12.5")
        shot(page,"qualifications")
        tab(page,"Finance")
        expect(page.get_by_text("Synthetic payout",exact=False)).to_be_visible()
        page.get_by_label("Wallet adjustment").fill("10")
        page.once("dialog",lambda dialog: dialog.accept())
        page.get_by_role("button", name="Adjust",exact=True).click()
        expect(page.get_by_text("Staff advance / bonus",exact=True)).to_be_visible()
        shot(page,"finance")
        tab(page,"Account Administration")
        expect(page.get_by_role("button",name="Remove this pilot")).to_be_visible()
        shot(page,"account")
        page.get_by_role("link",name="Pilot Support View",exact=True).last.click()
        expect(page.get_by_label("Pilot",exact=True)).to_have_value("PAC0035")
        expect(page.locator("#supportResult .staff-pilot-link")).to_have_text("PAC0035")

        page.goto("/#staff/applications")
        expect(page.get_by_role("link",name="PAC0035",exact=True)).to_be_visible()
        for name, text in (("Former application","PAC0037"),("Deleted account reference","PAC9999"),("Automated identity","OTTO")):
            expect(page.locator(".q-item").filter(has_text=name)).to_contain_text(text)
            expect(page.get_by_role("link",name=text,exact=True)).to_have_count(0)
        page.get_by_role("link",name="PAC0035",exact=True).click()
        expect(page.get_by_role("heading",name="Target Pilot PAC0035")).to_be_visible()
        page.get_by_role("link",name="Return to previous Staff page",exact=False).click()
        expect(page.get_by_text("Linked application",exact=True)).to_be_visible()

        page.goto("/#staff/reports")
        page.get_by_role("button",name="Next",exact=True).click()
        expect(page.get_by_text("Page 2 of 2 · 26 reports")).to_be_visible()
        page.locator(".problem-card summary").first.click()
        page.get_by_role("link",name="PAC0035",exact=True).click()
        expect(page.get_by_role("heading",name="Target Pilot PAC0035")).to_be_visible()
        page.go_back()
        expect(page.get_by_text("Page 2 of 2 · 26 reports")).to_be_visible()
        assert not logs, logs

        dark, mobile = open_site(browser, "PAC0003", f"staff/pilot-record?pilot={subject}", 390, "dark")
        expect(mobile.get_by_role("heading",name="Target Pilot PAC0035")).to_be_visible(timeout=45000)
        expect(mobile.get_by_role("navigation",name="Pilot Record sections").get_by_role("link",name="Account Administration")).to_have_count(0)
        expect(mobile.get_by_text("synthetic@example.invalid")).to_have_count(0)
        shot(mobile,"observer-mobile-dark")
        mobile.get_by_role("button",name="Staff navigation").click()
        expect(mobile.locator("#staffNav")).to_be_visible()
        for width in (390,768,2560):
            mobile.set_viewport_size({"width":width,"height":920})
            assert mobile.evaluate("document.documentElement.scrollWidth <= innerWidth + 2")
        assert dark.request.get("/api/staff/roster.csv").status == 403
        regular, pilot_page = open_site(browser,"PAC0004",f"staff/pilot-record?pilot={subject}")
        expect(pilot_page.locator("#view-home")).to_be_visible(timeout=45000)
        assert regular.request.get("/api/staff/personnel/record/"+subject).status == 403
        browser.close()
finally:
    server.shutdown()
print("ok  Chromium Personnel directory, Pilot Record, audit, return state, and unchanged roster download")
