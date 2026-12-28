"""Publish relief with shared artwork, feature an earned patch and download the crew badge in Chromium."""
from contextlib import closing
from io import BytesIO
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from threading import Thread
import time

from PIL import Image
from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

ROOT = Path(__file__).resolve().parents[1]
if len(sys.argv) == 1:
    with tempfile.TemporaryDirectory(prefix="pac-relief-browser-") as data:
        shutil.copy2(ROOT / "data/runways.json", data)
        sys.exit(subprocess.run([sys.executable, __file__, "--isolated"], cwd=ROOT,
                                env=dict(os.environ, PAC_DATA_DIR=data, PAC_STAGING="1")).returncode)
sys.path.insert(0, str(ROOT))

import app as A
import auth
import conflict_zones
import relief

PASSWORD = "Synthetic-Relief-Browser-2026"
TITLE = "Synthetic Cyclone Artemis"
NOW = time.time()
EVENT = {
    "key": "gdacs:TC:8801", "type": "TC", "type_name": "Tropical cyclone", "name": TITLE, "title": TITLE,
    "alert": "Red", "country": "Jamaica", "countries": ["Jamaica"], "iso2": ["JM"], "lat": 18.0, "lon": -76.8,
    "start": NOW - 86400, "severity": "", "report_url": "https://www.gdacs.org/",
}
COLOR = (33, 161, 114)
expect.set_options(timeout=15000)

assert A.app.test_client().post("/api/auth/setup", json={"password": PASSWORD}).status_code == 200
with closing(A.db()) as con, con:
    con.execute("""INSERT INTO pilots(id,name,status,checkride,hub,location)
        VALUES('PAC0002','Synthetic Relief Pilot','Active','Passed','KCVG','KCVG')""")
    ctx = {"airports": A.AIRPORTS, "fleet": A.FLEET, "gc_distance_nm": A.gc_distance_nm, "airport_obj": A.airport_obj,
           "zones": [], "airport_zone": conflict_zones.airport_zone}
    relief.refresh(con, ctx, NOW, events=[EVENT])
    con.execute("INSERT OR REPLACE INTO relief_meta VALUES('fetched',?)", (str(NOW),))
auth._set_password("PAC0002", PASSWORD)


def sign_in(browser, base, pilot):
    context = browser.new_context(base_url=base)
    context.add_init_script("localStorage.setItem('pac-consent','1')")
    context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(base) else route.abort())
    assert context.request.post("/api/auth/login", data={"pilot_id": pilot, "password": PASSWORD}).ok
    return context


def verify_image(img):
    img.scroll_into_view_if_needed()
    expect(img).to_be_visible()
    img.page.wait_for_function("""({img, color}) => {
        if (!img.complete || !img.naturalWidth) return false;
        const canvas = document.createElement("canvas");
        canvas.width = canvas.height = 1;
        const ctx = canvas.getContext("2d");
        ctx.drawImage(img, 0, 0, 1, 1);
        return color.every((channel, i) => Math.abs(ctx.getImageData(0, 0, 1, 1).data[i] - channel) <= 3);
    }""", arg={"img": img.element_handle(), "color": COLOR})


server = make_server("127.0.0.1", 0, A.app, threaded=True)
Thread(target=server.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{server.server_port}"
try:
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        owner = sign_in(browser, base, "PAC0001")
        staff = owner.new_page()
        staff.goto("/#staff/relief")
        event = staff.locator("details.relief-draft").filter(has_text=TITLE)
        expect(event.get_by_label("Award an operation patch")).to_be_checked()
        event.get_by_role("button", name="Relief mission artwork").click()
        dialog = staff.get_by_role("dialog", name=TITLE + " artwork")
        data = BytesIO()
        Image.new("RGB", (128, 128), COLOR).save(data, "PNG")
        dialog.get_by_label("Image file").set_input_files({"name": "patch.png", "mimeType": "image/png", "buffer": data.getvalue()})
        dialog.get_by_role("button", name="Upload custom artwork").click()
        expect(dialog.get_by_role("status")).to_have_text("Custom artwork saved.")
        dialog.get_by_role("button", name="Close", exact=True).click()
        verify_image(event.get_by_role("img", name="Operation patch preview"))
        for checkbox in event.locator(".relief-checks input").all():
            checkbox.check()
        event.get_by_role("button", name="Post mission").click()
        expect(event.get_by_text("Posted", exact=True)).to_be_visible()
        expect(event.get_by_label("Award an operation patch")).to_have_count(0)

        with closing(A.db()) as con, con:
            mission = con.execute("SELECT mission_id FROM relief_drafts WHERE id=?", (EVENT["key"],)).fetchone()[0]
            con.execute("""INSERT INTO pireps(pilot_id,filed_at,category,mission_id,flight_number,source,demo,status,
                review_status,payload_lbs,aircraft,block_min,dep,arr,planned_arr,detail,score,grade,relief_event_id)
                VALUES('PAC0002',?,'Urgent',?,?,'SimConnect',0,'Delivered','Accepted',2000,'B738F',90,
                'MPTO','MKJP','MKJP','{}',90,'A',?)""", (NOW, mission, mission, EVENT["key"]))
        staff.reload()
        event.locator("summary").click()
        expect(event.get_by_text("2,000 lb", exact=True)).to_be_visible()
        expect(event.get_by_text("Event patches earned", exact=True).locator("..")).to_have_text("Event patches earned1")

        pilot = sign_in(browser, base, "PAC0002")
        page = pilot.new_page()
        page.goto("/#profile")
        shelf = page.locator(".relief-awards")
        expect(shelf).to_contain_text("Jamaica")
        expect(shelf).to_contain_text("1 flight · 2,000 lb delivered")
        expect(shelf).to_contain_text("First earned")
        verify_image(shelf.get_by_role("img", name=TITLE + " patch"))
        shelf.get_by_role("button", name="Choose featured patches").click()
        showcase = page.locator(".px-prep").filter(has=page.get_by_role("heading", name="Your patch showcase"))
        expect(showcase.get_by_role("heading", name="Earned humanitarian operation patches")).to_be_visible()
        showcase.get_by_role("button", name="Feature patch", exact=True).click()
        expect(showcase.get_by_role("button", name="Featured · remove")).to_be_visible()
        page.goto("/#profile")
        verify_image(page.locator(".crewid-areas img[alt='" + TITLE + " patch']"))
        with page.expect_download() as download:
            page.locator("#badgeDl").click()
        with Image.open(download.value.path()) as badge:
            assert badge.size == (1296, 1158)
            # Sample the center of the existing patch slot in front of the barcode.
            actual = badge.convert("RGB").getpixel((560, 996))
            assert all(abs(a - b) <= 3 for a, b in zip(actual, COLOR)), actual

        career = pilot.new_page()
        career.goto("/#career")
        career.get_by_role("button", name="Awards & records").click()
        expect(career.locator(".medal").filter(has_text=TITLE)).to_contain_text("2,000 lb delivered")
        roster = owner.new_page()
        roster.goto("/#pilots/PAC0002")
        expect(roster.locator(".pilot-awards").filter(has_text=TITLE)).to_contain_text("First earned")

        event.get_by_role("button", name="Close this mission now").click()
        expect(event.get_by_text("Closed", exact=True)).to_be_visible()
        page.reload()
        verify_image(page.locator(".relief-awards").get_by_role("img", name=TITLE + " patch"))
        browser.close()
finally:
    server.shutdown()
print("ok  Chromium relief artwork, staff publishing, pilot awards, showcase and downloaded crew badge")
