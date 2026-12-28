"""Browser acceptance for fleet retirement presentation and shared artwork."""
from contextlib import closing
from io import BytesIO
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from threading import Thread
import time

from PIL import Image, ImageDraw
from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from staff_navigation import open_staff_page

ROOT = Path(__file__).resolve().parents[1]
PASSWORD = "Synthetic-Staff-Amendments-2026"
if len(sys.argv) == 1:
    with tempfile.TemporaryDirectory(prefix="pac-staff-amendments-") as temp:
        shutil.copy2(ROOT / "data/runways.json", Path(temp) / "runways.json")
        sys.exit(subprocess.run([sys.executable, __file__, "--isolated"], cwd=ROOT,
                                env=dict(os.environ, PAC_DATA_DIR=temp, PAC_STAGING="1")).returncode)
sys.path.insert(0, str(ROOT))

import app as A
import auth
import company
import relief

relief.fetch_gdacs = lambda *_args: []
expect.set_options(timeout=20000)
staff = A.app.test_client()
assert staff.post("/api/auth/setup", json={"password": PASSWORD}).status_code == 200
now = time.time()
with closing(A.db()) as con, con:
    con.execute("INSERT INTO pilots(id,name,status,checkride) VALUES('PAC0002','Synthetic Observer','Active','Passed')")
    con.execute("INSERT INTO pilots(id,name,status,checkride) VALUES('PAC0003','Synthetic Pilot','Active','Passed')")
    company.assign(con, "PAC0002", "staff_observer")
    for registration, kind, status in [
        ("UXF-A", "B738F", "Available"), ("UXF-B", "B738F", "Retired"), ("UXF-10", "B733F", "Available"),
        ("UXF-11", "B733F", "Available"), ("UXF-12", "B733F", "Retired"), ("UXF-13", "B733F", "Booked"),
        ("UXF-14", "B733F", "Maintenance"), ("UXF-15", "MISSING", "Available"),
    ]:
        con.execute("INSERT INTO airframes(reg,type,location,status,hours,cycles) VALUES(?,?,'KCVG',?,0,0)",
                    (registration, kind, status))
    booking = json.dumps({"flight_number": "PAC4242", "aircraft": "B733F", "airframe": "UXF-13", "mission": A.ROUTES["PAC1001"]})
    con.execute("INSERT INTO bookings(pilot_id,data,requested_at) VALUES('PAC0003',?,?)", (booking, now))
    con.execute("""INSERT INTO cargo_campaigns(title,description,starts,ends,target_lbs,destinations,state,created_at,created_by)
                   VALUES ('Sample Freight Campaign','Synthetic campaign',?,?,1000,'["KSEA"]','draft',?,'PAC0001')""",
                (now + 86400, now + 172800, now))
    con.execute("""INSERT INTO relief_drafts(id,data,status,created,updated) VALUES(
        'FL-synthetic','{"label":"Sample relief briefing","held":true,"help":[],"alert":"Orange"}','closed',?,?)""", (now, now))
    tour_id = con.execute("SELECT id FROM operational_programme WHERE kind='tour' ORDER BY id").fetchone()[0]

auth._set_password("PAC0002", PASSWORD)
auth._set_password("PAC0003", PASSWORD)
assert staff.post("/api/staff/fleet-types/B733F/retire", json={"retired": True}).status_code == 200
rejected = staff.post("/api/booking", json={"mission_id": "PAC1001", "aircraft": "B733F", "airframe": "UXF-10"})
assert rejected.status_code == 400 and "retired" in rejected.json["error"], rejected.json

server = make_server("127.0.0.1", 0, A.app, threaded=True)
Thread(target=server.serve_forever, daemon=True).start()
url = f"http://127.0.0.1:{server.server_port}"


def opened(browser, number, view):
    context = browser.new_context(base_url=url, viewport={"width": 1440, "height": 960}, color_scheme="light")
    context.add_init_script("localStorage.setItem('pac-consent','1')")
    context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url) else route.abort())
    assert context.request.post("/api/auth/login", data={"pilot_id": f"PAC{number:04}", "password": PASSWORD}).ok
    page = context.new_page()
    page.goto("/#" + view)
    return context, page


def picture(page, label):
    directory = os.environ.get("PAC_UX01_SCREENSHOTS")
    if directory:
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=directory / f"{label}.jpg", type="jpeg", quality=86, animations="disabled")


def upload(label, color):
    image = Image.new("RGBA", (320, 320))
    draw = ImageDraw.Draw(image)
    draw.ellipse((14, 14, 306, 306), fill=color, outline="#efc874", width=10)
    draw.polygon([(160, 56), (180, 142), (266, 168), (176, 191), (160, 261),
                  (145, 191), (55, 168), (140, 142)], fill="#efc874")
    out = BytesIO()
    image.save(out, "PNG")
    return {"name": label + ".png", "mimeType": "image/png", "buffer": out.getvalue()}


def round_trip(page, button, screenshot):
    button.click()
    dialog = page.get_by_role("dialog").filter(has=page.get_by_text("Current source", exact=True))
    expect(dialog).to_contain_text("Generated")
    dialog.get_by_label("Image file").set_input_files(upload("synthetic", "#223349"))
    dialog.get_by_role("button", name="Upload custom artwork").click()
    expect(dialog.get_by_role("status")).to_have_text("Custom artwork saved.")
    expect(dialog.get_by_role("img", name="Custom artwork")).to_be_visible()
    medium = dialog.get_by_role("img", name="Custom artwork").get_attribute("src")
    dialog.get_by_label("Image file").set_input_files(upload("synthetic-replacement", "#69342f"))
    dialog.get_by_role("button", name="Replace custom artwork").click()
    expect(dialog.get_by_role("img", name="Custom artwork")).not_to_have_attribute("src", medium)
    with page.expect_download() as fallback:
        dialog.get_by_role("link", name="Download generated fallback").click()
    assert fallback.value.suggested_filename.endswith(".svg")
    picture(page, screenshot)
    page.once("dialog", lambda warning: warning.accept())
    dialog.get_by_role("button", name="Restore original artwork").click()
    expect(dialog.get_by_role("status")).to_have_text("Original artwork restored.")
    expect(dialog.get_by_role("img", name="Custom artwork")).to_have_count(0)
    dialog.get_by_role("button", name="Close", exact=True).click()


try:
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        context, page = opened(browser, 1, "staff/airframes")
        search = page.get_by_role("searchbox", name="Search aircraft")
        search.fill("uxf-")
        expect(page.locator(".airframe-count")).to_contain_text("Showing 3 of")
        expect(page.locator("[data-reg=UXF-10]")).to_have_count(0)
        booked = page.locator("[data-reg=UXF-13]")
        expect(booked.get_by_text("Booked", exact=True)).to_be_visible()
        booked.get_by_role("button", name="Actions for UXF-13").click()
        menu = page.locator(".fleet-actions-menu:popover-open")
        expect(menu.get_by_role("button", name="Edit airframe", exact=True)).to_have_count(0)
        menu.get_by_role("button", name="View availability and intervals").click()
        commitment = page.get_by_role("dialog", name="Availability and intervals · UXF-13")
        expect(commitment).to_contain_text("PAC4242")
        commitment.get_by_role("button", name="Close").click()
        expect(page.locator("[data-reg=UXF-15]")).to_contain_text("Unknown type")
        expect(page.locator("[data-reg=UXF-A]")).to_be_visible()
        picture(page, "fleet-retirement-filtered")
        page.get_by_role("checkbox", name="Show retired aircraft").check()
        expect(page.locator(".airframe-count")).to_contain_text("Showing 8 of")
        expect(page.locator("[data-reg=UXF-10]")).to_contain_text("Type retired")
        expect(page.locator("[data-reg=UXF-11]")).to_contain_text("Type retired")
        retired = page.locator("[data-reg=UXF-12]")
        expect(retired).to_contain_text("Airframe retired")
        expect(retired).to_contain_text("Type retired")
        row = page.locator("[data-reg=UXF-10]")
        expect(row.locator("input, select")).to_have_count(0)
        row.get_by_role("button", name="Actions for UXF-10").click()
        page.get_by_role("button", name="Edit airframe", exact=True).click()
        editor = page.get_by_role("dialog", name="Edit airframe · UXF-10")
        editor.get_by_label("Location (ICAO)").fill("KJFK")
        editor.get_by_role("button", name="Cancel", exact=True).click()
        page.locator("[data-afsort=reg]").click()
        page.get_by_role("checkbox", name="Show retired aircraft").uncheck()
        page.get_by_role("checkbox", name="Show retired aircraft").check()
        expect(row).to_contain_text("KCVG")
        picture(page, "fleet-retirement-included")
        assert context.request.post("/api/staff/fleet-types/B733F/retire", data={"retired": False}).ok
        page.reload()
        page.get_by_role("searchbox", name="Search aircraft").fill("UXF-")
        page.get_by_role("checkbox", name="Show retired aircraft").check()
        expect(page.locator("[data-reg=UXF-12]")).to_contain_text("Airframe retired")
        grounded = page.locator("[data-reg=UXF-14]")
        expect(grounded).to_contain_text("Grounded")
        expect(grounded).to_contain_text("Recorded: Maintenance")
        with closing(A.db()) as con:
            assert con.execute("SELECT data FROM bookings WHERE pilot_id='PAC0003'").fetchone()[0] == booking

        open_staff_page(page, "campaigns")
        round_trip(page, page.get_by_role("button", name="Campaign Patch Artwork"), "campaign-patch-artwork")
        open_staff_page(page, "relief")
        page.locator(".relief-draft summary").first.click()
        round_trip(page, page.get_by_role("button", name="Relief mission artwork"), "relief-artwork")
        open_staff_page(page, "programmes")
        page.locator(f'[data-programme-inspect="{tour_id}"]').click()
        round_trip(page, page.locator(f'[data-artwork-key="{tour_id}"]'), "tour-badge-artwork")
        page.locator(".programme-editor").get_by_role("button", name="Close", exact=True).click()
        page.get_by_role("tab", name="Legacy Rotations").click()
        page.get_by_text("Rotation achievements", exact=True).click()
        round_trip(page, page.get_by_role("button", name="Rotation badge artwork"), "rotation-badge-artwork")
        context.close()

        observer, read_only = opened(browser, 2, "staff/campaigns")
        read_only.get_by_role("button", name="Campaign Patch Artwork").click()
        dialog = read_only.get_by_role("dialog")
        expect(dialog.get_by_role("img", name="Generated fallback")).to_be_visible()
        expect(dialog.get_by_role("button", name="Upload custom artwork")).to_have_count(0)
        dialog.get_by_role("button", name="Close", exact=True).click()
        assert observer.request.post("/api/staff/cargo-campaign-art/1", data={}).status == 403
        observer.close()
        browser.close()
finally:
    server.shutdown()
print("ok  Chromium retirement filters, protected commitments and four Staff artwork workflows")
