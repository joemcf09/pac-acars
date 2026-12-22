"""Chromium verification for Staff cutover and the existing dated flight planner."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import shutil
import tempfile
from threading import Thread

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from test_soc_operations import PASSWORD, publish, setup


def exercise(app, url):
    staff, *_ = setup(app, enforce_ranks=True, require_type_ratings=True,
                      enforce_pilot_location=True, enforce_airframes=True)
    with closing(app.db()) as con, con:
        con.execute("UPDATE pilots SET checkride='Waived',location='KCVG' WHERE id='PAC0001'")
        con.execute("""UPDATE airframes SET location='KCVG',status='Available'
                       WHERE reg=(SELECT reg FROM airframes WHERE type='B763F' LIMIT 1)""")
    day = datetime.now(timezone.utc).date()+timedelta(days=1)
    publish(staff,day,aircraft="B763F")
    screenshots = os.environ.get("PAC_SOC02_SCREENSHOTS")
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        ctx = browser.new_context(base_url=url,viewport={"width":1366,"height":950})
        ctx.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url) else route.abort())
        assert ctx.request.post("/api/auth/login", data=dict(pilot_id="PAC0001",password=PASSWORD)).ok
        page = ctx.new_page()
        page.goto("/#staff")
        page.locator("#consentOk").click()
        page.get_by_role("tab",name="Settings",exact=True).click()
        activate = page.get_by_role("button",name="Activate dated booking")
        expect(activate).to_be_enabled()
        page.once("dialog",lambda dialog: dialog.accept())
        activate.click()
        expect(page.get_by_role("button",name="Restore legacy booking")).to_be_visible()

        page.goto("/#missions")
        page.get_by_role("tab",name="Scheduled network").click()
        form = page.locator("#datedNetworkSearch")
        expect(form).to_be_visible()
        form.get_by_label("Departure date (UTC)").fill(day.isoformat())
        form.get_by_label("From",exact=False).fill("KCVG")
        with page.expect_response(lambda response: "origin=KCVG" in response.url and "/api/scheduled-network?" in response.url) as result:
            form.get_by_role("button",name="Find flights").click()
        offers = result.value.json()["flights"]
        assert len(offers) == 1
        card = page.locator("#manifest [data-id=" + '"' + offers[0]["id"] + '"' + "]")
        expect(card).to_be_visible()
        expect(card).to_contain_text("SOC1702")
        expect(card).to_contain_text("Sector 1 of 2")
        expect(card).to_contain_text("UTC")
        expect(card).to_contain_text("local")
        expect(card).to_contain_text("Review rank or type-rating requirements")
        for name, param in (("Qualified recommended types", "qualified=1"), ("Ready from my station", "ready=1")):
            toggle = page.get_by_role("button",name=name,exact=True)
            with page.expect_response(lambda response: "/api/scheduled-network?" in response.url
                                      and param in response.url) as filtered:
                toggle.click()
            assert filtered.value.json()["flights"] == []
            expect(card).to_have_count(0)
            with page.expect_response(lambda response: "/api/scheduled-network?" in response.url
                                      and param not in response.url):
                toggle.click()
            expect(card).to_be_visible()
        form.get_by_label("From",exact=True).fill("ZZZZ")
        with page.expect_response(lambda response: "origin=ZZZZ" in response.url):
            form.get_by_role("button",name="Find flights").click()
        expect(card).to_have_count(0)
        page.locator("#boardReset").click()
        expect(form.get_by_label("From",exact=True)).to_have_value("")
        expect(form.get_by_label("Departure date (UTC)")).to_have_value("")
        expect(card).to_be_visible()
        if screenshots:
            page.get_by_role("heading",name="Scheduled network").evaluate("el => el.scrollIntoView()")
            page.add_style_tag(content="#toast { visibility: hidden }")
            page.screenshot(path=str(Path(screenshots)/"dated-network.png"),animations="disabled")
        card.click()
        expect(page.locator("#dossier")).to_contain_text("SOC1702")
        expect(page.locator("#dossier")).to_contain_text("Block 01:30")
        expect(page.locator("#dossier")).to_contain_text("B757/767")
        if screenshots:
            page.screenshot(path=str(Path(screenshots)/"dated-planner.png"),animations="disabled")
        page.set_viewport_size({"width":390,"height":844})
        expect(page.locator("#dossier")).to_contain_text("KCLT")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
        browser.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="pac-soc02-web-") as folder:
        path = Path(folder)
        os.environ["PAC_DATA_DIR"] = folder
        shutil.copy2(Path(__file__).resolve().parents[1]/"data/runways.json",path)
        import app

        server = make_server("127.0.0.1",0,app.app,threaded=True)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            exercise(app,f"http://127.0.0.1:{server.server_port}")
            print("ok Chromium Staff activation and desktop/mobile dated flight planning")
        finally:
            server.shutdown()
            thread.join()
