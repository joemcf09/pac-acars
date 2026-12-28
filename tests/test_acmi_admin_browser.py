"""Exercise ACMI staff permissions and the commercial workflow in Chromium."""
from staff_navigation import open_staff_page

import os
from pathlib import Path
from io import BytesIO
from PIL import Image
import shutil
import subprocess
import sys
import tempfile
from threading import Thread

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

ROOT = Path(__file__).resolve().parents[1]
if len(sys.argv) == 1:
    with tempfile.TemporaryDirectory(prefix="pac-acmi-browser-") as data:
        shutil.copy2(ROOT / "data/runways.json", data)
        sys.exit(subprocess.run([sys.executable, __file__, "--isolated"], cwd=ROOT,
                                env=dict(os.environ, PAC_DATA_DIR=data, PAC_STAGING="1")).returncode)
sys.path.insert(0, str(ROOT))

import app as A
import auth
import relief
import weather
from staff_capabilities import ACMI_AIRCRAFT, ACMI_AWARD, ACMI_CUSTOMERS, ACMI_DRAFT, ACMI_PREPARE, ACMI_VIEW

PASSWORD = "Synthetic-ACMI-Browser-2027"
images = Path(os.environ["PAC_ACMI_SCREENSHOTS"]) if os.environ.get("PAC_ACMI_SCREENSHOTS") else None
if images:
    images.mkdir(parents=True, exist_ok=True)
relief.fetch_gdacs = lambda *_: []
weather.metars = lambda *_, **__: {}
owner = A.app.test_client()
assert owner.post("/api/auth/setup", json={"password": PASSWORD}).status_code == 200
with A.db() as con:
    for number in range(2, 6):
        con.execute("INSERT INTO pilots(id,name,status) VALUES (?,?, 'Active')", (f"PAC{number:04d}", f"ACMI Staff {number}"))
    con.execute("""INSERT INTO airframes(reg,type,location,status,ownership,hours_since_heavy) VALUES
        ('PACBROW1','A306F','EPWA','Available','owned',0),
        ('PACBROW2','A306F','EDDP','Available','leased',0),
        ('PACBROW3','A306F','EDDP','Maintenance','owned',0)""")
for number in range(2, 6):
    auth._set_password(f"PAC{number:04d}", PASSWORD)
role_headers = {"X-Role-CSRF": owner.get("/api/staff/roles").json["csrf_token"]}


def grant(number, key):
    response = owner.post("/api/staff/roles", headers=role_headers, json={"pilot_id": f"PAC{number:04d}", "role": key})
    assert response.status_code == 200, response.json


def role(title, grants):
    response = owner.post("/api/staff/roles/catalogue", headers=role_headers,
                          json=dict(operation="create", title=title, grants=grants, stipend_cents=0))
    assert response.status_code == 200, response.json
    return response.json["role_id"]


grant(2, "staff_observer")
editor_role = role("ACMI draft editor", [ACMI_VIEW, ACMI_DRAFT])
grant(3, editor_role)
grant(4, "scheduler")
admin_role = role("Delegated commercial approval", [ACMI_VIEW, ACMI_CUSTOMERS, ACMI_AWARD])
grant(5, admin_role)
A.save_json(A.DATA / "liveries.json", [
    dict(id="synthetic-a300-msfs", type="A306F", title="PAC Official Livery", sim="MSFS", model="iniBuilds", registration="PACBROW1"),
    dict(id="synthetic-a300-xp", type="A306F", title="PAC Official Livery", sim="X-Plane", model="A300 variant"),
    dict(id="synthetic-767", type="B763F", title="PAC Official Livery", sim="MSFS", model="767 variant"),
])
A.save_json(A.SETTINGS_PATH, {**A.settings(), "acmi_enabled": True})

server = make_server("127.0.0.1", 0, A.app, threaded=True)
thread = Thread(target=server.serve_forever, daemon=True)
thread.start()
base = f"http://127.0.0.1:{server.server_port}"


def open_staff(browser, pid, width=1440, entry="staff"):
    context = browser.new_context(base_url=base, viewport={"width": width, "height": 960})
    context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(base) else route.abort())
    assert context.request.post("/api/auth/login", data=dict(pilot_id=pid, password=PASSWORD)).ok
    page = context.new_page()
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("console", lambda message: errors.append(message.text) if message.type == "error" else None)
    page.goto("/#" + entry)
    consent = page.locator("#consentOk")
    if consent.is_visible():
        consent.click()
    if entry == "operations":
        page.locator("#opsBody").get_by_role("button", name="ACMI Contracts", exact=True).click()
    if entry == "dashboard":
        expect(page.locator("#view-dashboard")).to_be_visible(timeout=30000)
        page.locator("#mgmtDisclosure").get_by_text("ACMI Contracts", exact=True).click()
    try:
        expect(page.locator("#staffRoot .staff-heading h1")).to_have_text("Staff", timeout=30000)
    except AssertionError as err:
        raise AssertionError(f"Staff did not open for {pid}: {errors}") from err
    if pid in ("PAC0001", "PAC0002"):
        open_staff_page(page, "acmi")
    pane = page.locator("#staffBody")
    expect(pane.get_by_role("heading", name="ACMI Contracts")).to_be_visible()
    return context, page, pane


def screenshot(page, name):
    if images:
        page.screenshot(path=str(images / name), animations="disabled")


def fill_tier(tier, name, rate, route):
    tier.get_by_label("Tier name").fill(name)
    tier.get_by_label("Monthly target (hours)").fill("80")
    tier.get_by_label("Rate per block hour (USD)").fill(rate)
    schedule = tier.locator('[data-service-panel="fixed_timetable"]')
    schedule.get_by_label("Authorized route").select_option(index=route)
    schedule.get_by_label("Departures per selected day").fill("2")


def fill_commercial_header(dialog, name, base):
    dialog.get_by_label("Contract name").fill(name)
    dialog.get_by_label("Operating base (ICAO)").fill(base)
    dialog.get_by_label("Effective from (UTC)").fill("2027-01-01T00:00")
    dialog.get_by_label("Expires (UTC, exclusive)").fill("2027-12-31T00:00")


def fill_route(dialog, origin, destination, minutes, index=0):
    dialog.get_by_label("Origin ICAO").nth(index).fill(origin)
    dialog.get_by_label("Destination ICAO").nth(index).fill(destination)
    dialog.get_by_label("Planned block minutes").nth(index).fill(str(minutes))


def exercise_models(page, pane):
    dialog = page.get_by_role("dialog")
    # Customer search and the customer detail both land on the permanent ID.
    pane.get_by_label("Search customers").fill("SYN")
    pane.get_by_role("button", name="Inspect customer Synthetic Parcel").click()
    dialog.get_by_role("button", name="New draft for this customer").click()
    expect(dialog.get_by_label("Customer", exact=True).locator("option:checked")).to_have_text("Synthetic Parcel · SYN")
    fill_commercial_header(dialog, "Greenland sustainment", "KBWI")
    dialog.get_by_role("radio", name="Flexible Frequency").check()
    dialog.get_by_role("radio", name="Shared Fleet").check()
    expect(dialog.get_by_label("Approved aircraft count")).to_be_hidden()
    expect(dialog.get_by_label("Departures per selected day").first).to_be_hidden()
    dialog.get_by_label("PAC Mainline").check()
    dialog.get_by_label("B752F", exact=True).check()
    dialog.get_by_label("B763F", exact=True).check()
    dialog.get_by_label("Operating restrictions").fill("Confirm dispatch readiness with the customer.")
    fill_route(dialog, "KBWI", "BGTL", 290)
    dialog.get_by_role("button", name="Add route", exact=True).click()
    fill_route(dialog, "BGTL", "KBWI", 300, 1)
    tier = dialog.locator("[data-acmi-tier]")
    tier.get_by_label("Tier name").fill("Sustainment")
    target = tier.get_by_label("Monthly target (hours)")
    target.fill("40:00")
    assert not target.evaluate("el => el.checkValidity()")
    target.fill("40")
    tier.get_by_label("Rate per block hour (USD)").fill("9430.50")
    tier.get_by_label("Fulfillment unit").select_option("round_trip")
    tier.get_by_label("Operating period (UTC)").select_option("weekly")
    tier.get_by_label("Sector 1", exact=True).select_option(index=1)
    tier.get_by_label("Sector 2", exact=True).select_option(index=2)
    dialog.get_by_role("button", name="Validate proposal").click()
    expect(dialog.get_by_role("status")).to_contain_text("Proposal is valid")
    tier.get_by_label("Fulfillment unit").scroll_into_view_if_needed()
    screenshot(page, "02-flexible-frequency.png")
    dialog.get_by_role("button", name="Save draft").click()
    expect(dialog.get_by_role("heading", name="Greenland sustainment")).to_be_visible()
    expect(dialog).to_contain_text("Round trip")
    expect(dialog).to_contain_text("1 per week")
    expect(dialog).to_contain_text("Shared Fleet")
    dialog.get_by_role("button", name="Award contract").click()
    expect(dialog).to_contain_text("Flexible Frequency")
    expect(dialog).to_contain_text("KBWI → BGTL / BGTL → KBWI")
    screenshot(page, "05-award-summary.png")
    dialog.get_by_label("Administrative reason").fill("Weekly synthetic logistics agreement")
    dialog.get_by_label("Confirm award contract").check()
    dialog.get_by_role("button", name="Award contract").click()
    expect(dialog.get_by_text("Commercial award", exact=True)).to_be_visible()
    expect(dialog).to_contain_text("Indicative availability")
    expect(dialog.get_by_role("button", name="Assign aircraft")).to_have_count(0)
    dialog.get_by_role("heading", name="Aircraft Commitments").scroll_into_view_if_needed()
    screenshot(page, "acmi-pr3-shared.png")
    dialog.get_by_role("button", name="Close").click()

    pane.get_by_role("button", name="New draft", exact=True).click()
    fill_commercial_header(dialog, "On-demand logistics", "KBWI")
    dialog.get_by_role("button", name="Create customer").click()
    child = page.get_by_role("dialog", name="New customer", exact=True)
    child.get_by_label("Customer code").fill("SUPPORT")
    child.get_by_label("Display name").fill("Synthetic Support")
    child.get_by_role("button", name="Save customer").click()
    expect(child).to_be_hidden()
    expect(dialog.get_by_label("Contract name")).to_have_value("On-demand logistics")
    expect(dialog.get_by_label("Customer", exact=True).locator("option:checked")).to_have_text("Synthetic Support · SUPPORT")
    dialog.get_by_label("Find registered customer").fill("SYN")
    expect(dialog.get_by_label("Customer", exact=True).locator("option").filter(has_text="Synthetic Parcel · SYN")).to_have_count(1)
    dialog.get_by_label("Customer", exact=True).select_option(label="Synthetic Parcel · SYN")
    dialog.get_by_role("radio", name="On Demand").check()
    dialog.get_by_role("radio", name="Shared Fleet").check()
    expect(dialog.get_by_label("Fulfillment unit")).to_be_hidden()
    expect(dialog.get_by_label("Departures per selected day").first).to_be_hidden()
    dialog.get_by_label("B752F", exact=True).check()
    fill_route(dialog, "KBWI", "BGTL", 290)
    tier = dialog.locator("[data-acmi-tier]")
    tier.get_by_label("Tier name").fill("Ad hoc")
    tier.get_by_label("Monthly target (hours)").fill("20")
    tier.get_by_label("Rate per block hour (USD)").fill("9400")
    tier.locator('[data-service-panel="on_demand"]').get_by_label("Authorized route").select_option(index=1)
    dialog.get_by_role("radio", name="On Demand").scroll_into_view_if_needed()
    screenshot(page, "03-on-demand.png")
    with page.expect_response(lambda response: response.url.endswith("/api/staff/acmi/drafts")
                              and response.request.method == "POST") as saved:
        dialog.get_by_role("button", name="Save draft").click()
    assert saved.value.ok, saved.value.text()
    expect(dialog.get_by_role("heading", name="On-demand logistics")).to_be_visible()
    expect(dialog).to_contain_text("On Demand")
    expect(dialog).not_to_contain_text("departures per week")
    dialog.get_by_role("button", name="Close").click()

    pane.get_by_role("button", name="Inspect customer Synthetic Parcel").click()
    for name in ("Overnight parcel service", "Greenland sustainment", "On-demand logistics"):
        expect(dialog.get_by_role("button", name=name)).to_be_visible()
    screenshot(page, "04-shared-customer.png")
    dialog.get_by_role("button", name="Close").click()



def exercise_commitments(staff, page, dialog):
    expect(dialog).to_contain_text("2 approved · 0 assigned · 2 remaining")
    dialog.get_by_role("button", name="Assign aircraft", exact=True).click()
    dialog.get_by_label("Search aircraft").fill("PACBROW")
    dialog.get_by_label("Eligibility").select_option("unavailable")
    expect(dialog.get_by_role("radio", name="PACBROW3")).to_be_disabled()
    expect(dialog.get_by_role("radio", name="PACBROW1")).to_be_hidden()
    dialog.get_by_label("Eligibility").select_option("eligible")
    dialog.get_by_role("radio", name="PACBROW1").check()
    expect(dialog).to_contain_text("Positioning required to EDDP")
    dialog.get_by_label("Administrative reason").fill("Reserve synthetic airframe for the agreement.")
    dialog.get_by_label("Confirm Assign for").check()
    screenshot(page, "acmi-pr3-candidates.png")
    dialog.get_by_role("button", name="Assign aircraft", exact=True).click()
    expect(dialog).to_contain_text("2 approved · 1 assigned · 1 remaining")
    dialog.get_by_role("heading", name="Aircraft Commitments").scroll_into_view_if_needed()
    screenshot(page, "acmi-pr3-dedicated.png")
    frames = staff.request.get("/api/staff/airframes").json()["airframes"]
    assert next(a for a in frames if a["reg"] == "PACBROW1")["commercial_assignment"]["base"] == "EDDP"
    dialog.get_by_role("button", name="Close").click()
    open_staff_page(page, "airframes")
    pane = page.locator("#staffBody")
    pane.get_by_role("searchbox", name="Search aircraft").fill("PACBROW1")
    held_row = pane.locator('[data-reg="PACBROW1"]')
    expect(held_row).to_contain_text("ACMI committed")
    expect(held_row).to_contain_text("Recorded: Available")
    screenshot(page, "acmi-pr3-staff-fleet.png")
    held_row.get_by_role("button", name="Actions for PACBROW1").click()
    page.get_by_role("button", name="View availability and intervals").click()
    availability = page.get_by_role("dialog", name="Availability and intervals · PACBROW1")
    expect(availability).to_contain_text("Overnight parcel service · Ordinary fleet restricted")
    expect(availability).to_contain_text("ACMI base")
    expect(availability).to_contain_text("EDDP")
    availability.get_by_role("button", name="Close").click()
    open_staff_page(page, "acmi")
    pane.get_by_role("button", name="Inspect Overnight parcel service").click()
    dialog.get_by_role("button", name="Substitute PACBROW1").click()
    dialog.get_by_label("Search aircraft").fill("PACBROW2")
    dialog.get_by_role("radio", name="PACBROW2").check()
    dialog.get_by_label("Administrative reason").fill("Use dry-leased replacement at the operating base.")
    dialog.get_by_label("Confirm Substitute for").check()
    dialog.get_by_role("button", name="Substitute aircraft", exact=True).click()
    expect(dialog.get_by_role("button", name="Release PACBROW2")).to_be_visible()
    dialog.get_by_role("button", name="Release PACBROW2").click()
    dialog.get_by_label("Administrative reason").fill("Release the synthetic capacity after review.")
    dialog.get_by_label("Confirm Release for").check()
    dialog.get_by_role("button", name="Release aircraft", exact=True).click()
    expect(dialog).to_contain_text("2 approved · 0 assigned · 2 remaining")
    dialog.get_by_text("Assignment history", exact=True).click()
    expect(dialog.get_by_text("Replacement assignment", exact=True)).to_be_visible()
    expect(dialog.get_by_text("Release the synthetic capacity after review.", exact=False).first).to_be_visible()
    dialog.get_by_text("Assignment history", exact=True).scroll_into_view_if_needed()
    screenshot(page, "acmi-pr3-history.png")


def exercise_operational_preparation(staff, page, pane):
    acmi = "/api/staff/acmi"
    soc = "/api/staff/schedules"
    entries = staff.request.get(acmi).json()["contracts"]
    key = next(x["id"] for x in entries if x["name"] == "Overnight parcel service")
    record = staff.request.get(acmi+"/contracts/"+key).json()
    customer_ref = "acmi:" + record["customer"]["id"]
    token = {"X-Schedule-CSRF":staff.request.get(soc+"/workspace").json()["csrf"]}
    # The Peak tier authorizes the westbound route on Tuesdays at 0600Z.
    draft = staff.request.post(soc+"/drafts", headers=token, data={"terms":dict(
        name="Parcel preparation", validity="once", start="2027-01-05", end="2027-01-05", basis="utc",
        namespace="PAC", numbers={"1":20500}, customer_ref=customer_ref, contract_id=key,
        legs=[dict(origin="EPWA", destination="EDDP", departure="06:00", block=100, types=["A306F"])])})
    assert draft.ok, draft.text()
    pane.get_by_role("button", name="Inspect Overnight parcel service").click()
    dialog = page.get_by_role("dialog")
    expect(dialog.get_by_role("heading",name="Operational Planning")).to_be_visible()
    dialog.get_by_role("button",name="Allocate number block").click()
    dialog.get_by_label("First number").fill("8400")
    dialog.get_by_label("Last number").fill("8499")
    dialog.get_by_role("button",name="Review number block").click()
    expect(dialog.get_by_role("status")).to_contain_text("existing PAC dynamic")
    dialog.get_by_label("First number").fill("20500")
    dialog.get_by_label("Last number").fill("20519")
    dialog.get_by_role("button",name="Review number block").click()
    expect(dialog.get_by_role("status")).to_contain_text("Preview validated")
    dialog.get_by_label("Administrative reason").fill("Reserve synthetic SOC flight numbers")
    dialog.get_by_label("Confirm number allocation decision").check()
    dialog.get_by_role("button",name="Allocate number block",exact=True).click()
    expect(dialog.get_by_text("PAC20500–PAC20519",exact=False).first).to_be_visible()
    dialog.get_by_role("button",name="Prepare operational plan").click()
    dialog.get_by_label("First operating date (UTC)").fill("2027-01-05")
    dialog.get_by_label("Last operating date (UTC)").fill("2027-01-05")
    dialog.get_by_label("Parcel preparation").check()
    dialog.get_by_role("button",name="Preview operational plan").click()
    expect(dialog.get_by_role("heading",name="Commercial coverage")).to_be_visible()
    expect(dialog.get_by_text("1 proposed",exact=False).first).to_be_visible()
    dialog.get_by_label("Administrative reason").fill("Prepare the selected dated sector")
    dialog.get_by_label("Confirm preparation and operational assumptions").check()
    screenshot(page, "acmi-pr4-fixed-preview.png")
    dialog.get_by_role("button",name="Prepare plan",exact=True).click()
    dialog.get_by_role("button",name="Approve operational plan").click()
    dialog.get_by_label("Administrative reason").fill("Approve isolated staff-only preparation")
    dialog.get_by_label("Confirm staff-only prepared status").check()
    dialog.get_by_role("button",name="Approve preparation",exact=True).click()
    expect(dialog.get_by_text("Approved preparation",exact=False).first).to_be_visible()
    dialog.get_by_text("Ordered sectors (1)").click()
    expect(dialog.get_by_role("cell",name="PAC20500",exact=True)).to_be_visible()
    screenshot(page, "acmi-pr4-prepared.png")
    dialog.get_by_role("button",name="Open SOC draft Parcel preparation").click()
    expect(page.get_by_role("heading",name="Scheduled Operations Center",exact=True)).to_be_visible()
    schedule_dialog = page.get_by_role("region",name="Parcel preparation")
    expect(schedule_dialog.get_by_role("button",name="Open ACMI operational planning")).to_be_visible()
    expect(schedule_dialog.get_by_role("button",name="Preview publication")).to_have_count(0)
    screenshot(page, "acmi-pr4-soc-link.png")
    schedule_dialog.get_by_role("button",name="Open ACMI operational planning").click()
    expect(page.get_by_role("dialog").get_by_role("heading",name="Operational Planning")).to_be_visible()




def exercise_other_operations(staff, page, pane):
    root = "/api/staff/acmi"
    catalogue = staff.request.get(root).json()
    csrf = {"X-ACMI-CSRF":catalogue["csrf"]}

    def record(name):
        key = next(x["id"] for x in staff.request.get(root).json()["contracts"] if x["name"] == name)
        path = root+"/contracts/"+key
        return path,staff.request.get(path).json()

    def allocate(path, revision, first):
        fields = dict(operation="allocate",namespace="PAC",first=first,last=first+19,revision=revision)
        preview = staff.request.post(path+"/numbers",headers=csrf,data=dict(fields,action="validate"))
        assert preview.ok, preview.text()
        result = staff.request.post(path+"/numbers",headers=csrf,data=dict(fields,action="apply",
                                    token=preview.json()["token"],confirmed=True,reason="Synthetic range approval"))
        assert result.ok, result.text()

    def open_contract(name):
        dlg = page.get_by_role("dialog")
        if dlg.is_visible():
            dlg.get_by_role("button",name="Close",exact=True).click()
        pane.get_by_role("button",name="Refresh").click()
        expect(pane.get_by_role("status").filter(has_text="Catalogue refreshed.")).to_be_visible()
        pane.get_by_role("button",name="Inspect " + name).click()
        return dlg

    def prepare_and_confirm(dlg, screenshot_name):
        dlg.get_by_label("Administrative reason").fill("Synthetic preparation")
        dlg.get_by_label("Confirm preparation and operational assumptions").check()
        dlg.get_by_role("button",name="Prepare plan",exact=True).click()
        dlg.get_by_role("button",name="Approve operational plan").click()
        dlg.get_by_label("Administrative reason").fill("Approve for staff review")
        dlg.get_by_label("Confirm staff-only prepared status").check()
        dlg.get_by_role("button",name="Approve preparation").click()
        expect(dlg.get_by_text("Approved preparation",exact=False).first).to_be_visible()
        dlg.locator("[data-op-detail]").scroll_into_view_if_needed()
        screenshot(page,screenshot_name)

    path, flex = record("Greenland sustainment")
    allocate(path,flex["revision"],20600)
    dlg = open_contract("Greenland sustainment")
    dlg.get_by_role("button",name="Prepare operational plan").click()
    dlg.get_by_label("Date in operating period (UTC)").fill("2027-01-05")
    dlg.get_by_label("Flight number 1",exact=True).fill("20600")
    dlg.get_by_label("Flight number 2",exact=True).fill("20601")
    dlg.get_by_role("button",name="Preview operational plan").click()
    expect(dlg.get_by_text("2 constituent sectors",exact=False)).to_be_visible()
    prepare_and_confirm(dlg,"acmi-pr4-flexible.png")

    path, demand = record("On-demand logistics")
    awarded = staff.request.post(path+"/award",headers=csrf,data=dict(revision=demand["revision"],confirmed=True,reason="Synthetic award"))
    assert awarded.ok, awarded.text()
    allocate(path,awarded.json()["revision"],20700)
    dlg = open_contract("On-demand logistics")
    dlg.get_by_role("button",name="Prepare operational plan").click()
    dlg.get_by_label("First operating date (UTC)").fill("2027-01-05")
    dlg.get_by_label("Last operating date (UTC)").fill("2027-01-05")
    dlg.get_by_label("Flight number",exact=True).fill("20700")
    dlg.get_by_label("Customer request reference (optional)").fill("SYN-017")
    dlg.get_by_role("button",name="Preview operational plan").click()
    expect(dlg.get_by_text("One customer-requested assignment",exact=True)).to_be_visible()
    prepare_and_confirm(dlg,"acmi-pr4-on-demand.png")

    path, fixed = record("Overnight parcel service")
    aircraft = next(a for a in staff.request.get("/api/staff/airframes").json()["airframes"] if a["reg"] == "PACBROW1")
    assigned = staff.request.post(path+"/aircraft",headers=csrf,data=dict(revision=fixed["revision"],action="assign",
        asset_id=aircraft["asset_id"],confirmed=True,reason="Synthetic positioning review"))
    assert assigned.ok, assigned.text()
    dlg = open_contract("Overnight parcel service")
    dlg.get_by_role("button",name="Plan positioning").click()
    dlg.get_by_label("First operating date (UTC)").fill("2027-01-05")
    dlg.get_by_label("Last operating date (UTC)").fill("2027-01-05")
    dlg.get_by_label("Positioning purpose").fill("Move to the agreement base after future authorization")
    dlg.get_by_role("button",name="Preview operational plan").click()
    expect(dlg.get_by_text("One positioning requirement",exact=True)).to_be_visible()
    prepare_and_confirm(dlg,"acmi-pr4-positioning.png")
    assert next(a for a in staff.request.get("/api/staff/airframes").json()["airframes"]
                if a["reg"] == "PACBROW1")["location"] == "EPWA"

try:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        staff, page, pane = open_staff(browser, "PAC0001")
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        dialog = page.get_by_role("dialog")
        pane.get_by_role("button", name="New customer").click()
        dialog.get_by_label("Customer code").fill("SYN")
        dialog.get_by_label("Display name").fill("Synthetic Parcel")
        dialog.get_by_label("Brand label").fill("Synthetic Freight")
        screenshot(page, "customer-logo-editor.png")
        artwork = BytesIO()
        Image.new("RGBA", (350, 100), "#5d2cb7").save(artwork, "PNG")
        dialog.get_by_label("Customer logo").set_input_files({
            "name":"synthetic-logo.png", "mimeType":"image/png", "buffer":artwork.getvalue()})
        dialog.get_by_role("button", name="Save customer").click()
        expect(dialog.get_by_role("heading", name="Synthetic Parcel")).to_be_visible()
        assert dialog.locator("img.acmi-logo").evaluate("(img) => img.decode().then(() => img.naturalWidth)") == 192
        screenshot(page, "customer-branding.png")
        dialog.get_by_role("button", name="Close").click()
        pane.get_by_role("button", name="New draft").click()
        dialog.get_by_label("Contract name").fill("Overnight parcel network")
        dialog.get_by_label("Customer", exact=True).select_option(label="Synthetic Parcel · SYN")
        dialog.get_by_label("Operating base (ICAO)").fill("EDDP")
        dialog.get_by_label("Approved aircraft count").select_option("2")
        dialog.get_by_label("Effective from (UTC)").fill("2027-01-01T00:00")
        dialog.get_by_label("Expires (UTC, exclusive)").fill("2027-12-31T00:00")
        dialog.get_by_label("A306F", exact=True).check()
        livery = dialog.locator('select[data-livery-type="A306F"]')
        expect(livery.locator("option")).to_have_count(3)
        dialog.get_by_label("Search livery catalogue").fill("iniBuilds")
        expect(livery.locator("option")).to_have_count(2)
        livery.select_option("synthetic-a300-msfs")
        dialog.get_by_label("Search livery catalogue").fill("")
        livery.scroll_into_view_if_needed()
        screenshot(page, "aircraft-livery-selector.png")
        dialog.get_by_label("Fuel", exact=True).select_option("customer")
        dialog.get_by_label("Origin ICAO").fill("EDDP")
        dialog.get_by_label("Destination ICAO").fill("EPWA")
        dialog.get_by_label("Planned block minutes").fill("95")
        dialog.get_by_role("button", name="Add route", exact=True).click()
        dialog.get_by_label("Origin ICAO").last.fill("EPWA")
        dialog.get_by_label("Destination ICAO").last.fill("EDDP")
        dialog.get_by_label("Planned block minutes").last.fill("100")
        expect(dialog.get_by_role("radio", name="Fixed Timetable")).to_be_checked()
        expect(dialog.get_by_role("radio", name="Dedicated Aircraft")).to_be_checked()
        dialog.get_by_role("radio", name="Fixed Timetable").scroll_into_view_if_needed()
        screenshot(page, "01-fixed-timetable.png")
        fill_tier(dialog.locator("[data-acmi-tier]").first, "Core", "9000.25", 1)
        dialog.get_by_role("button", name="Add tier", exact=True).click()
        peak = dialog.locator("[data-acmi-tier]").last
        fill_tier(peak, "Peak", "10250.50", 2)
        peak.get_by_label("Fri").uncheck()
        peak.get_by_label("Sun").check()
        peak.get_by_label("Window opens (UTC)").fill("02:15")
        peak.get_by_label("Window closes (UTC)").fill("09:30")
        dialog.get_by_role("button", name="Validate proposal").click()
        expect(dialog.get_by_role("status")).to_contain_text("Proposal is valid")
        screenshot(page, "fixed-tier-editor.png")
        dialog.get_by_role("button", name="Save draft").click()
        expect(dialog.get_by_role("heading", name="Overnight parcel network")).to_be_visible()
        expect(dialog).to_contain_text("10 departures per week")
        expect(dialog).to_contain_text("15h 50m indicative planned block time per week")
        expect(dialog.get_by_text("80h monthly target", exact=False)).to_have_count(2)
        # Simulate a target saved by the earlier minutes-capable editor.
        acmi_url = "/api/staff/acmi"
        catalogue = staff.request.get(acmi_url).json()
        draft = catalogue["contracts"][0]
        proposal = staff.request.get(f"{acmi_url}/contracts/{draft['id']}").json()["proposal"]
        assert proposal["tiers"][1]["target_minutes"] == 4800
        proposal["tiers"][1]["target_minutes"] = 4830
        response = staff.request.post(acmi_url + "/drafts", headers={"X-ACMI-CSRF": catalogue["csrf"]},
                                      data=dict(action="edit", id=draft["id"], revision=draft["revision"], proposal=proposal))
        assert response.ok, response.text()
        dialog.get_by_role("button", name="Close").click()
        pane.get_by_role("button", name="Inspect Overnight parcel network").click()
        dialog.get_by_role("button", name="Edit draft").click()
        targets = dialog.get_by_label("Monthly target (hours)", exact=True)
        expect(targets.first).to_have_value("80")
        expect(targets.last).to_have_value("")
        expect(dialog.get_by_text("Leave blank to keep the saved target of 80h 30m.")).to_be_visible()
        dialog.get_by_label("Contract name").fill("Overnight parcel service")
        dialog.get_by_role("button", name="Save draft").click()
        expect(dialog.get_by_role("heading", name="Overnight parcel service")).to_be_visible()
        expect(dialog).to_contain_text("80h 30m monthly target")
        dialog.get_by_role("button", name="Duplicate draft").click()
        dialog.get_by_label("Contract name").fill("Training catalogue example")
        dialog.get_by_role("button", name="Save draft").click()
        expect(dialog.get_by_role("heading", name="Training catalogue example")).to_be_visible()
        dialog.get_by_role("button", name="Delete draft").click()
        dialog.get_by_label("Confirm delete draft").check()
        dialog.get_by_role("button", name="Delete draft").click()
        expect(dialog).to_be_hidden()
        pane.get_by_role("button", name="Inspect Overnight parcel service").click()
        dialog.get_by_role("button", name="Validate draft").click()
        expect(dialog.get_by_role("status")).to_contain_text("Draft is valid")
        dialog.get_by_role("button", name="Award contract").click()
        dialog.get_by_label("Administrative reason").fill("Approved synthetic commercial terms")
        dialog.get_by_label("Confirm award contract").check()
        dialog.get_by_role("button", name="Award contract").click()
        expect(dialog.get_by_text("Commercial award", exact=True)).to_be_visible()
        expect(dialog.get_by_role("button", name="Edit draft")).to_have_count(0)
        dialog.get_by_role("button", name="Change service tier").click()
        dialog.get_by_label("Target service tier").select_option(label="Peak")
        dialog.get_by_role("button", name="Preview planning impact").click()
        dialog.get_by_label("Administrative reason").fill("Approved seasonal capacity")
        dialog.get_by_label("Confirm change service tier").check()
        dialog.get_by_role("button", name="Change service tier").click()
        expect(dialog.get_by_text("Service tier changed", exact=True)).to_be_visible()
        expect(dialog.get_by_role("heading", name="2. Peak Current tier")).to_be_visible()
        screenshot(page, "fixed-awarded-contract.png")
        expect(dialog.get_by_text("PAC Official Livery", exact=False)).to_be_visible()
        dialog.get_by_role("heading", name="Operational coverage").scroll_into_view_if_needed()
        screenshot(page, "contract-coverage.png")
        dialog.get_by_role("heading", name="Contract readiness").scroll_into_view_if_needed()
        screenshot(page, "contract-readiness.png")
        exercise_commitments(staff, page, dialog)
        dialog.get_by_role("button", name="Close").click()
        pane.get_by_label("Lifecycle").select_option("draft")
        expect(pane.get_by_text("No matching contracts.")).to_be_visible()
        pane.get_by_label("Lifecycle").select_option("awarded")
        expect(pane.get_by_role("button", name="Inspect Overnight parcel service")).to_be_visible()
        screenshot(page, "contract-catalogue.png")

        observer, small, observer_pane = open_staff(browser, "PAC0002", 390)
        expect(observer_pane.get_by_role("button", name="New draft")).to_have_count(0)
        observer_pane.get_by_label("Search contracts").fill("overnight")
        observer_pane.get_by_role("button", name="Refresh").click()
        expect(observer_pane.get_by_role("status")).to_contain_text("Catalogue refreshed.")
        observer_pane.get_by_role("button", name="Inspect Overnight parcel service").click()
        read = small.get_by_role("dialog")
        expect(read.get_by_text("Service tier changed", exact=True)).to_be_visible()
        expect(read.get_by_role("button", name="Change service tier")).to_have_count(0)
        expect(read.get_by_role("button", name="Assign aircraft")).to_have_count(0)
        expect(read.get_by_role("button", name="Close")).to_be_enabled()
        assert observer_pane.evaluate("el => el.scrollWidth <= el.clientWidth + 1")
        assert read.evaluate("el => el.scrollWidth <= el.clientWidth + 1")
        screenshot(small, "observer-mobile.png")
        read.get_by_role("button", name="Close").click()
        grant(2, editor_role)
        small.bring_to_front()
        small.reload()
        open_staff_page(small, "acmi")
        expect(observer_pane.get_by_role("button", name="New draft")).to_be_enabled()

        delegated, dp, desk = open_staff(browser, "PAC0003", 390)
        expect(desk.get_by_role("button", name="New draft")).to_be_visible()
        expect(desk.get_by_role("button", name="New customer")).to_have_count(0)
        desk.get_by_role("button", name="New draft").click()
        narrow_form = dp.get_by_role("dialog")
        expect(narrow_form.get_by_label("Contract name")).to_be_visible()
        assert narrow_form.evaluate("el => el.scrollWidth <= el.clientWidth + 1")
        screenshot(dp, "delegated-mobile-editor.png")
        assert delegated.request.get("/api/staff/overview").status == 403
        scheduler, scheduler_page, schedule_desk = open_staff(browser, "PAC0004", entry="operations")
        assert scheduler.request.get("/api/auth/me").json()["pilot"]["staff"] is False
        assert scheduler.request.get("/api/staff/acmi").json()["permissions"] == [ACMI_DRAFT]
        expect(schedule_desk.get_by_role("button", name="New draft", exact=True)).to_be_visible()
        expect(schedule_desk.get_by_role("button", name="New customer", exact=True)).to_have_count(0)
        schedule_desk.get_by_role("button", name="Inspect Overnight parcel service").click()
        review = scheduler_page.get_by_role("dialog")
        expect(review.get_by_text("Awarded contract", exact=False).first).to_be_visible()
        expect(review.get_by_role("button", name="Change service tier")).to_have_count(0)
        review.get_by_role("button", name="Close").click()
        screenshot(scheduler_page, "scheduler-acmi-contracts.png")

        delegate, delegate_page, delegate_desk = open_staff(browser, "PAC0005", entry="dashboard")
        assert delegate.request.get("/api/auth/me").json()["pilot"]["staff"] is False
        expect(delegate_desk.get_by_role("button", name="New draft", exact=True)).to_have_count(0)
        delegate_desk.get_by_role("button", name="New customer").click()
        customer_editor = delegate_page.get_by_role("dialog")
        customer_editor.get_by_label("Customer code").fill("GRANT")
        customer_editor.get_by_label("Display name").fill("Delegated customer")
        customer_editor.get_by_role("button", name="Save customer").click()
        expect(customer_editor.get_by_role("heading", name="Delegated customer")).to_be_visible()
        customer_editor.get_by_role("button", name="Close").click()
        response = owner.post("/api/staff/roles", headers=role_headers,
                              json=dict(pilot_id="PAC0005", role=admin_role, remove=True))
        assert response.status_code == 200
        delegate_page.evaluate("refreshStaffAuthorization()")
        expect(delegate_page.locator("#view-staff")).to_be_hidden()
        assert delegate.request.get("/api/staff/acmi").status == 403

        exercise_models(page, pane)
        exercise_operational_preparation(staff, page, pane)
        exercise_other_operations(staff, page, pane)
        aircraft_role = role("Delegated aircraft commitments", [ACMI_VIEW, ACMI_AIRCRAFT, ACMI_PREPARE])
        grant(5, aircraft_role)
        _, mobile, commitment_desk = open_staff(browser, "PAC0005", 390)
        mobile.evaluate("localStorage.setItem('pac-theme', 'dark'); applyTheme()")
        expect(mobile.locator("html")).to_have_attribute("data-theme", "dark")
        expect(commitment_desk.get_by_role("button", name="New draft")).to_have_count(0)
        commitment_desk.get_by_role("button", name="Inspect Overnight parcel service").click()
        picker = mobile.get_by_role("dialog")
        picker.get_by_role("button", name="Assign aircraft").click()
        picker.get_by_label("Search aircraft").fill("PACBROW")
        expect(picker.get_by_role("radio", name="PACBROW2")).to_be_enabled()
        assert picker.evaluate("el => el.scrollWidth <= el.clientWidth + 1")
        screenshot(mobile, "acmi-pr3-dark-mobile.png")
        picker.get_by_role("button", name="Cancel", exact=True).click()
        picker.get_by_role("button",name="Prepare operational plan").click()
        expect(picker.get_by_role("button",name="Preview operational plan")).to_be_visible()
        assert picker.evaluate("el => el.scrollWidth <= el.clientWidth + 1")
        screenshot(mobile, "acmi-pr4-dark-mobile.png")
        assert not errors, errors
        browser.close()
except Exception as error:
    lines = str(error).strip().splitlines()
    print("FAIL Chromium ACMI workflow", " | ".join(lines[:6]), flush=True)
    raise
finally:
    server.shutdown()
    thread.join()
print("ok  Chromium commercial, dedicated commitment, Shared Fleet, role and narrow viewport workflows")
