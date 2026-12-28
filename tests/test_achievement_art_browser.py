"""Exercise real campaign images and earned artwork in Chromium."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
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

from staff_navigation import open_staff_page

ROOT = Path(__file__).resolve().parents[1]
PASSWORD = "Synthetic-Campaign-Artwork-UX01B"
DRAFT = "Synthetic Deep Freeze"
LEGACY = "Synthetic Valentine Bloom"
ORIGINAL = "/static/patches/valentine-bloom.png"
BLUE, RED, GREEN = (34, 65, 130), (146, 30, 60), (35, 115, 65)
expect.set_options(timeout=20000)

if len(sys.argv) == 1:
    with tempfile.TemporaryDirectory(prefix="pac-achievement-art-browser-") as data:
        shutil.copy2(ROOT / "data/runways.json", data)
        sys.exit(subprocess.run([sys.executable, __file__, "--isolated"], cwd=ROOT,
                                env=dict(os.environ, PAC_DATA_DIR=data, PAC_STAGING="1")).returncode)
sys.path.insert(0, str(ROOT))

import app as A
import auth
import shop_art
import weather

weather.metars = lambda *_args, **_kwargs: {}
owner = A.app.test_client()
assert owner.post("/api/auth/setup", json={"password": PASSWORD}).status_code == 200
tomorrow = (datetime.now(timezone.utc).date() + timedelta(days=1)).isoformat()
reply = owner.post("/api/staff/cargo-campaigns", json={"title": DRAFT, "start_date": tomorrow, "end_date": tomorrow,
                                                      "target_lbs": 500, "destinations": ["KSEA"]})
assert reply.status_code == 201, reply.json
draft_id = reply.json["id"]
now = time.time()
with closing(A.db()) as con, con:
    con.execute("INSERT INTO pilots(id,name,status,checkride) VALUES('PAC0002','Synthetic Contributor','Active','Passed')")
    legacy_id = con.execute("""INSERT INTO cargo_campaigns(title,description,starts,ends,target_lbs,destinations,patch,
                  state,created_at,created_by) VALUES(?,'Synthetic campaign',?,?,500,'["KSEA"]',?,
                  'published',?,'PAC0001')""", (LEGACY, now - 3600, now + 86400, ORIGINAL, now)).lastrowid
    con.executemany("""INSERT INTO pireps(pilot_id,filed_at,category,payload_lbs,dep,arr,
        status,review_status,aircraft,block_min,demo,score,grade)
        VALUES('PAC0002',?,'Medical',600,'KCVG','KSEA','Delivered','Accepted','B738F',60,0,90,'A')""",
                    [(now - i - 60,) for i in range(10)])
    programme_keys = {}
    for kind, laps in (("tour", 1), ("rotation", 5)):
        programme = con.execute("""SELECT id FROM operational_programme WHERE kind=? AND current_revision IS NOT NULL
                                  ORDER BY id LIMIT 1""", (kind,)).fetchone()["id"]
        programme_keys[kind] = programme
        legs = con.execute("""SELECT mission_id,origin,destination FROM operational_programme_leg
                              WHERE programme_id=? ORDER BY leg""", (programme,)).fetchall()
        con.executemany("""INSERT INTO pireps(pilot_id,filed_at,category,payload_lbs,mission_id,dep,arr,
            status,review_status,aircraft,block_min,demo,score,grade)
            VALUES('PAC0002',?,?,600,?,?,?,'Delivered','Accepted','B738F',60,0,90,'A')""",
                        [(now - 1800 + index, kind.title(), *leg) for index, leg in enumerate(legs * laps)])
auth._set_password("PAC0002", PASSWORD)


def png(color):
    out = BytesIO()
    Image.new("RGB", (110, 110), color).save(out, "PNG")
    return out.getvalue()


path = f"/api/staff/cargo-campaign-art/{legacy_id}"
meta = owner.get(path).json
already_uploaded = owner.post(path, data={"action": "upload", "revision": "", "image": (BytesIO(png(BLUE)), "saved.png")},
                              headers={"X-Artwork-Confirmation": meta["confirmation"]})
assert already_uploaded.status_code == 200, already_uploaded.json

server = make_server("127.0.0.1", 0, A.app, threaded=True)
Thread(target=server.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{server.server_port}"


def tab(context, route):
    page = context.new_page()
    page.goto("/#" + route)
    return page


def capture(element, name):
    output = os.environ.get("PAC_UX01B_SCREENSHOTS")
    if output:
        directory = Path(output)
        directory.mkdir(parents=True, exist_ok=True)
        element.screenshot(path=directory / (name + ".png"), animations="disabled")


def color(image, rgb):
    expect(image).to_be_visible()
    image.page.wait_for_function("""({image, rgb}) => {
        if (!image.complete || !image.naturalWidth) return false;
        const canvas = document.createElement('canvas');
        canvas.width = canvas.height = 1;
        const context = canvas.getContext('2d');
        context.drawImage(image, Math.floor(image.naturalWidth / 2), Math.floor(image.naturalHeight / 2), 1, 1, 0, 0, 1, 1);
        return rgb.every((value, channel) => Math.abs(context.getImageData(0, 0, 1, 1).data[channel] - value) <= 6);
    }""", arg={"image": image.element_handle(), "rgb": rgb})


def change(button, rgb, replace=False):
    button.click()
    dialog = button.page.get_by_role("dialog", name="artwork")
    dialog.get_by_label("Image file").set_input_files({"name": "patch.png", "mimeType": "image/png", "buffer": png(rgb)})
    dialog.get_by_role("button", name="Replace custom artwork" if replace else "Upload custom artwork").click()
    expect(dialog.get_by_role("status")).to_have_text("Custom artwork saved.")
    color(dialog.get_by_role("img", name="Current artwork"), rgb)
    dialog.get_by_role("button", name="Close", exact=True).click()


def restore(button):
    button.click()
    page = button.page
    dialog = page.get_by_role("dialog", name="artwork")
    page.once("dialog", lambda warning: warning.accept())
    dialog.get_by_role("button", name="Restore original artwork").click()
    expect(dialog.get_by_role("status")).to_have_text("Original artwork restored.")
    dialog.get_by_role("button", name="Close", exact=True).click()


def sign_in(browser, pilot):
    context = browser.new_context(base_url=base)
    context.add_init_script("localStorage.setItem('pac-consent','1')")
    context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(base) else route.abort())
    assert context.request.post("/api/auth/login", data={"pilot_id": pilot, "password": PASSWORD}).ok
    return context


try:
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        session = sign_in(browser, "PAC0001")
        page = tab(session, "staff/campaigns")
        draft = page.locator(".cargo-campaign").filter(has_text=DRAFT)
        legacy = page.locator(".cargo-campaign").filter(has_text=LEGACY)
        draft_button = draft.get_by_role("button", name="Campaign Patch Artwork", exact=True)
        legacy_button = legacy.get_by_role("button", name="Campaign Patch Artwork", exact=True)
        draft_url = f"/api/staff/cargo-campaign-art/{draft_id}/current"
        legacy_url = f"/media/achievement/campaign/{legacy_id}/current"
        assert session.request.get(draft_url).headers["content-type"].startswith("image/svg+xml")
        color(legacy.get_by_role("img", name=LEGACY + " patch"), BLUE)
        change(draft_button, GREEN)
        color(draft.get_by_role("img", name=DRAFT + " patch"), GREEN)
        page.reload()
        color(draft.get_by_role("img", name=DRAFT + " patch"), GREEN)
        capture(draft.locator(".cargo-card-top"), "private-campaign-card")
        assert session.request.get(f"/media/achievement/campaign/{draft_id}/current").status == 404

        home = tab(session, "home")
        home_art = home.locator(".home-op").filter(has_text=LEGACY).locator("img")
        stats = tab(session, "stats")
        stats.get_by_role("button", name="Cargo Campaigns").click()
        stats_art = stats.locator(".cargo-campaign").filter(has_text=LEGACY).locator("img")
        earned = tab(session, "pilots/PAC0002")
        earned_art = earned.locator(".ce-awards figure").filter(has_text=LEGACY).locator("img")
        for image in (home_art, stats_art, earned_art):
            color(image, BLUE)
            image.page.evaluate("window.artBeforeChange = true")
        change(legacy_button, RED, replace=True)
        for image in (legacy.locator(".cargo-card-top img"), home_art, stats_art, earned_art):
            color(image, RED)
        assert all(p.evaluate("window.artBeforeChange === true") for p in (home, stats, earned))
        capture(home_art.locator("xpath=.."), "pilot-home-campaign")
        capture(earned_art.locator("xpath=.."), "earned-campaign-patch")

        assert session.request.post(f"/api/staff/cargo-campaigns/{legacy_id}",
                                    data={"action": "extras", "reward_cash": 250, "baseline_lbs": 500}).status == 409
        expect(legacy.get_by_text("Edit draft", exact=True)).to_have_count(0)
        draft.get_by_text("Edit draft", exact=True).click()
        form = draft.locator("form[data-campaign-form]")
        expect(form.locator("[data-artwork-source]")).to_have_text("Custom")
        form.get_by_label("Base bonus per eligible pilot ($)").fill("250")
        form.get_by_label("Starting cargo balance (lb)").fill("500")
        form.get_by_role("button", name="Save changes", exact=True).click()
        expect(draft).to_contain_text("500 lb starting balance")
        color(draft.locator(".cargo-card-top img"), GREEN)
        with closing(A.db()) as con:
            row = con.execute("SELECT patch,reward_cash,baseline_lbs FROM cargo_campaigns WHERE id=?", (legacy_id,)).fetchone()
            assert tuple(row) == (ORIGINAL, 0, 0)
            row = con.execute("SELECT reward_cash,baseline_lbs FROM cargo_campaigns WHERE id=?", (draft_id,)).fetchone()
            assert tuple(row) == (250, 500)

        pilot = sign_in(browser, "PAC0002")
        pilot_home = tab(pilot, "home")
        color(pilot_home.locator(".home-op").filter(has_text=LEGACY).locator("img"), RED)
        assert pilot.request.get(draft_url).status == 403

        with Image.open(BytesIO(session.request.get(ORIGINAL).body())) as image:
            pixel = image.convert("RGB").getpixel((image.width // 2, image.height // 2))
        # An upload may still have a saved reference when its display derivative is unavailable.
        asset = session.request.get(path).json()["revision"]
        derivative = A.DATA / shop_art.DIRECTORY / shop_art.filename(asset, "medium")
        derivative.rename(derivative.with_suffix(".missing"))
        pilot_home.evaluate("window.dispatchEvent(new Event('focus'))")
        color(pilot_home.locator(".home-op").filter(has_text=LEGACY).locator("img"), pixel)
        legacy_button.click()
        editor = page.get_by_role("dialog", name="artwork")
        expect(editor.locator("[data-current-art-source]")).to_have_text("Existing artwork")
        color(editor.get_by_role("img", name="Current artwork"), pixel)
        editor.get_by_role("button", name="Close", exact=True).click()

        restore(legacy_button)
        original = session.request.get(legacy_url, max_redirects=0)
        assert original.status == 302 and original.headers["location"] == ORIGINAL
        for image in (legacy.locator(".cargo-card-top img"), home_art, stats_art, earned_art):
            color(image, pixel)

        open_staff_page(page, "relief")
        button = page.get_by_role("button", name="Relief pilot badge artwork")
        change(button, BLUE)
        color(earned.locator('img[data-achievement-current$="relief/badge%3Arelief_10/current"]'), BLUE)
        open_staff_page(page, "programmes")
        tour_key = programme_keys["tour"]
        page.locator(f'[data-programme-inspect="{tour_key}"]').click()
        change(page.locator(f'[data-artwork-key="{tour_key}"]'), GREEN)
        color(earned.locator(f'img[data-achievement-current$="tour/{tour_key}/current"]'), GREEN)
        page.locator(".programme-editor").get_by_role("button", name="Close", exact=True).click()
        page.get_by_role("tab", name="Legacy Rotations").click()
        page.get_by_text("Rotation achievements", exact=True).click()
        for selector, key in (
            (page.get_by_role("button", name="Rotation badge artwork"), "badge%3Arotation"),
            (page.get_by_role("button", name="Line pilot badge artwork"), "badge%3Arotations_5"),
        ):
            change(selector, GREEN)
            color(earned.locator(f'img[data-achievement-current$="tour/{key}/current"]'), GREEN)
        browser.close()
finally:
    server.shutdown()
print("ok Chromium campaign recovery, live cards, rewards, restoration and existing earned patches and medals")
