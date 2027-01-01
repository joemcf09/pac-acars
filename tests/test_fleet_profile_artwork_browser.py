"""Chromium coverage for the Fleet Types artwork manager and public catalogue."""

from io import BytesIO
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
from threading import Thread
from zipfile import ZipFile

from PIL import Image
from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from test_fleet_profile_artwork import PASSWORD, ROOT, fixture, picture

expect.set_options(timeout=20000)


def capture(dialog, label):
    if folder := os.environ.get("PAC_PROFILE_ART_SCREENSHOTS"):
        path = Path(folder)
        path.mkdir(parents=True, exist_ok=True)
        dialog.page.evaluate("document.fonts.ready")
        dialog.screenshot(path=path / (label + ".jpg"), type="jpeg", quality=88, animations="disabled")


def context_for(browser, origin, pilot=None, *, phone=False):
    context = browser.new_context(base_url=origin, viewport={"width":390 if phone else 1440, "height":844 if phone else 960},
                                  is_mobile=phone, has_touch=phone)
    context.add_init_script("localStorage.setItem('pac-consent','1')")
    if phone:
        context.add_init_script("localStorage.setItem('pac-theme','dark')")
    context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(origin) else route.abort())
    if pilot:
        auth = context.request.post("/api/auth/login", data=dict(pilot_id=pilot, password=PASSWORD))
        assert auth.ok, auth.text()
    return context, context.new_page()


def record(page, code):
    return page.locator(f'tr[data-type="{code}"]')


def modal(page, code):
    record(page, code).get_by_role("button", name=f"Actions for {code}", exact=True).click()
    page.get_by_role("button", name="Manage Profile Artwork", exact=True).click()
    return page.get_by_role("dialog", name="Manage Profile Artwork", exact=True)


def upload(name, color="#c74135", size=(1536, 1024)):
    return dict(name=name, mimeType="image/png", buffer=picture(color, size))


def open_bulk(page):
    page.get_by_role("button", name="Bulk Upload Profile Artwork", exact=True).click()
    return page.get_by_role("dialog", name="Bulk Upload Profile Artwork", exact=True)


def verify_supplied_masters(page, source):
    """Optional owner ZIP fixture stays outside Git and is never sent in CI."""
    masters = []
    with ZipFile(source) as archive:
        for name in sorted(archive.namelist()):
            match = re.fullmatch(r"PAC-Port-Fleet-Profiles/common-scale/([A-Z0-9]{3,6})\.png", name)
            if match:
                masters.append((match[1], archive.read(name)))
    assert len(masters) == 13
    page.goto("/#staff/types")
    bulk = open_bulk(page)
    bulk.get_by_label("Source images").set_input_files([
        dict(name=code + ".png", mimeType="image/png", buffer=content) for code, content in masters])
    for code, _ in masters:
        expect(bulk.get_by_label(f"Aircraft type for {code}.png", exact=True)).to_have_value(code)
    if os.environ.get("PAC_PROFILE_ART_OWNER_SCREENSHOTS"):
        path = Path(os.environ["PAC_PROFILE_ART_OWNER_SCREENSHOTS"])
        path.mkdir(parents=True, exist_ok=True)
        bulk.screenshot(path=path / "common-scale-bulk.jpg", type="jpeg", quality=88, animations="disabled")
    bulk.get_by_role("checkbox").check()
    bulk.get_by_role("button", name="Apply 13 profiles", exact=True).click(timeout=40000)
    expect(bulk.get_by_role("status")).to_have_text("13 applied · 0 failed · 0 skipped", timeout=45000)
    assets = page.request.get("/api/fleet").json()["profile_artwork"]
    for code, content in masters:
        original = Image.open(BytesIO(content)).convert("RGBA")
        current = Image.open(BytesIO(page.request.get(assets[code]["master"]).body())).convert("RGBA")
        assert original.size == (1536, 1024)
        assert current.getchannel("A").getbbox() == original.getchannel("A").getbbox()
        assert current.tobytes() == original.tobytes(), code
    print("ok all 13 supplied common-scale masters matched by filename and retained exact master pixels")


def exercise(app, origin):
    _, accounts = fixture(app)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        staff, page = context_for(browser, origin, "PAC0001")
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto("/#staff/types")
        expect(record(page, "B738F").get_by_text("Packaged Default", exact=True)).to_be_visible()
        single = modal(page, "B738F")
        expect(single.get_by_text("Packaged Default", exact=True)).to_be_visible()
        expect(single.get_by_role("link", name="Download Packaged Default")).to_have_attribute(
            "href", "/static/fleet/profiles/B738F.png")
        single.get_by_label("New image").set_input_files(upload("B738F.png"))
        expect(single.get_by_role("status")).to_have_text("Preview ready.")
        expect(single.get_by_role("img", name="Proposed B738F artwork")).to_be_visible()
        assert page.request.get("/api/fleet").json()["profile_artwork"]["B738F"]["source"] == "packaged"
        capture(single, "desktop-single")
        single.get_by_role("button", name="Upload and Apply").click()
        expect(single).not_to_be_visible()
        thumbnail = record(page, "B738F").get_by_role("img", name="B738F profile artwork")
        expect(thumbnail).to_have_attribute("src", re.compile(r"/media/fleet-profiles/B738F/.+/small.webp"))
        expect(record(page, "B738F").get_by_text("Custom Upload", exact=True)).to_be_visible()

        bulk = open_bulk(page)
        bulk.get_by_label("Source images").set_input_files([
            upload("A306F.png", "#065a84"), upload("B742F.png", "#7b1a23"), upload("workshop.png", "#7738a8", (1000, 700)),
            upload("a306f.PNG", "#324362"), dict(name="invalid.png", mimeType="image/png", buffer=b"not a png")])
        rows = bulk.get_by_role("region", name="Artwork review")
        expect(rows.locator("[data-art-row='0']")).to_contain_text("Duplicate assignment")
        bulk.get_by_label("Aircraft type for a306f.PNG", exact=True).select_option("_")
        bulk.get_by_label("Aircraft type for workshop.png", exact=True).select_option("X900")
        expect(rows.get_by_role("row").filter(has_text="workshop.png")).to_contain_text("Ready")
        expect(rows.get_by_role("row").filter(has_text="invalid.png")).to_contain_text("Upload a readable PNG")
        apply_batch = bulk.get_by_role("button", name="Apply 3 profiles", exact=True)
        expect(apply_batch).to_be_disabled()
        capture(bulk, "desktop-bulk")
        bulk.get_by_role("checkbox").check()
        apply_batch.click()
        expect(bulk.get_by_role("status")).to_have_text("3 applied · 0 failed · 2 skipped")
        capture(bulk, "desktop-bulk-results")
        bulk.get_by_role("button", name="Done", exact=True).click()
        expect(record(page, "X900").get_by_role("img", name="X900 profile artwork")).to_be_visible()

        pilot, public = context_for(browser, origin, accounts["pilot"])
        public.goto("/#fleet")
        for code in ("B738F", "A306F", "X900"):
            img = public.locator(f'[data-fleet-code="{code}"] [data-fleet-artwork]')
            img.scroll_into_view_if_needed()
            assert img.evaluate("img => img.decode().then(() => img.currentSrc.includes('/media/fleet-profiles/'))")
        public.get_by_role("button", name="Heritage", exact=True).click()
        heritage = public.locator('[data-fleet-code="B742F"] [data-fleet-artwork]')
        heritage.scroll_into_view_if_needed()
        assert heritage.evaluate("img => img.decode().then(() => img.currentSrc.includes('/media/fleet-profiles/B742F/'))")
        assert public.request.get("/api/staff/fleet-types/artwork").status == 403
        pilot.close()

        mobile, phone = context_for(browser, origin, accounts["manager"], phone=True)
        phone.goto("/#fleetmgr")
        manage = modal(phone, "B738F")
        expect(manage.get_by_text("Custom Upload", exact=True)).to_be_visible()
        expect(manage.get_by_role("link", name="Download Current Artwork")).to_have_attribute(
            "href", re.compile(r"/media/fleet-profiles/B738F/.+/master.png"))
        manage.get_by_label("New image").set_input_files(upload("narrowbody-v2.png", "#2b62a5"))
        expect(manage.get_by_role("status")).to_have_text("Preview ready.")
        assert manage.evaluate("el => el.scrollWidth <= el.clientWidth + 1")
        assert phone.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
        capture(manage, "mobile-single")
        manage.get_by_role("button", name="Upload and Apply").scroll_into_view_if_needed()
        capture(manage, "mobile-actions")
        manage.get_by_role("button", name="Cancel", exact=True).click()
        manage = modal(phone, "B738F")
        phone.once("dialog", lambda confirmation: confirmation.accept())
        manage.get_by_role("button", name="Restore Packaged Default", exact=True).click()
        expect(manage).not_to_be_visible()
        expect(record(phone, "B738F").get_by_role("img", name="B738F profile artwork")).to_have_attribute(
            "src", "/static/fleet/profiles/B738F-480.webp")
        expect(record(phone, "B738F").get_by_text("Packaged Default", exact=True)).to_be_visible()
        custom = modal(phone, "X900")
        expect(custom.get_by_role("button", name="Remove Custom Artwork", exact=True)).to_be_visible()
        expect(custom.get_by_role("link", name="Download Packaged Default")).to_have_count(0)
        custom.get_by_role("button", name="Cancel").click()
        mobile.close()
        if source := os.environ.get("PAC_PROFILE_ART_SOURCE_ZIP"):
            verify_supplied_masters(page, source)
        assert not errors, errors
        staff.close()
        browser.close()
    print("ok Fleet Types modal, previews, bulk mappings, phone layout, catalogue and scoped Staff access")


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
    with tempfile.TemporaryDirectory(prefix="pac-fleet-art-browser-") as temporary:
        os.environ.update(PAC_DATA_DIR=temporary, PAC_STAGING="1")
        shutil.copy2(ROOT / "data/runways.json", temporary)
        import app

        server = make_server("127.0.0.1", 0, app.app, threaded=True)
        Thread(target=server.serve_forever, daemon=True).start()
        try:
            exercise(app, f"http://127.0.0.1:{server.server_port}")
        finally:
            server.shutdown()
