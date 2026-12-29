"""Exercise the Staff MUFH draft, impact and publication workflow without AIRAC."""

from contextlib import closing
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import re
import tempfile
from threading import Thread

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from test_soc_operations import PASSWORD, setup
from test_soc_rotations import isolated

MUFH = "Habana FIR · isolated A0060/26"
PATH = "/api/staff/airspace"


def exercise(url):
    expect.set_options(timeout=30000)
    target = os.environ.get("PAC_AIRSPACE_SCREENSHOTS")

    def capture(page, name):
        if target:
            directory = Path(target)
            directory.mkdir(parents=True, exist_ok=True)
            page.evaluate("scrollTo(0, 0)")
            page.screenshot(path=directory / f"{name}.png", full_page=True, animations="disabled")

    def sign_in(browser, user):
        context = browser.new_context(base_url=url, viewport={"width": 1440, "height": 960}, color_scheme="light")
        context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url) else route.abort())
        assert context.request.post("/api/auth/login", data=dict(pilot_id=user, password=PASSWORD)).ok
        page = context.new_page()
        page.goto("/#staff/airspace")
        page.locator("#consentOk").click()
        expect(page.get_by_role("heading", name="Airspace Management")).to_be_visible()
        return context, page

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=os.environ.get("PAC_CHROMIUM_EXECUTABLE"))
        context, page = sign_in(browser, "PAC0001")
        errors, requests = [], []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on("dialog", lambda dialog: dialog.accept())
        page.on("request", lambda request: requests.append((request.method, request.url)))
        table = page.get_by_role("table", name="Airspace restrictions")
        expect(table).to_be_visible()
        expect(table.locator("tbody tr")).to_have_count(12)
        page.get_by_role("button", name="Next").click()
        expect(page.get_by_role("button", name="Previous")).to_be_enabled()
        page.get_by_role("button", name="Previous").click()
        expect(page.get_by_role("button", name="Previous")).to_be_disabled()
        expect(page.get_by_text("Pending publication", exact=True)).to_be_visible()
        expect(page.get_by_text("Upcoming expirations", exact=True)).to_be_visible()
        capture(page, "workspace-desktop")
        page.get_by_label("Classification").select_option("restricted")
        page.get_by_label("Search restrictions").fill("Russia")
        expect(table.locator("tbody tr")).to_have_count(1)
        page.set_viewport_size({"width":390, "height":844})
        expect(table).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 2"), page.evaluate("""() =>
            [...document.querySelectorAll("body *")].filter(el => el.getBoundingClientRect().right > innerWidth + 2)
            .slice(0, 12).map(el => [el.tagName, el.className, el.getBoundingClientRect().right])""")
        capture(page, "workspace-mobile")
        page.set_viewport_size({"width":1440, "height":960})
        page.get_by_label("Search restrictions").clear()
        page.get_by_label("Classification").select_option("")
        page.get_by_role("button", name="New restriction").click()
        expect(table).to_have_count(0)
        expect(page.get_by_label("Custom GeoJSON")).not_to_be_visible()
        expect(page.get_by_role("group", name="Effective period and altitude limits")).to_be_attached()
        page.get_by_label("Name", exact=True).fill(MUFH)
        page.get_by_label("Issuing authority").fill("FAA · isolated fixture")
        page.get_by_label("Source reference", exact=True).fill("A0060/26")
        effective = datetime.now(timezone.utc) + timedelta(days=2)
        page.get_by_label("Effective UTC").fill(effective.strftime("%Y-%m-%dT%H:%M"))
        page.get_by_label("Expiration UTC").fill((effective + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M"))
        page.get_by_label("Find boundary").fill("MUFH")
        page.get_by_role("button", name="Search", exact=True).click()
        expect(page.get_by_role("combobox", name="Boundary search results")).to_contain_text("MUFH")
        page.get_by_role("button", name="Add boundary").click()
        expect(page.get_by_role("list", name="Selected boundaries")).to_contain_text("Habana FIR (Havana)")
        expect(page.locator(".leaflet-overlay-pane path")).to_be_attached()
        capture(page, "editor-desktop")

        with page.expect_response(lambda response: response.url.endswith(PATH + "/prepare")) as saved:
            page.get_by_role("button", name="Save and Review").click()
        assert saved.value.ok, saved.value.text()
        draft = saved.value.json()
        expect(page.get_by_role("heading", name=MUFH)).to_be_visible()
        expect(page.get_by_role("button", name="Publish reviewed draft")).to_be_enabled()
        expect(page.get_by_role("button", name="Refresh impact preview")).to_be_visible()
        expect(page.get_by_role("table", name="Audit history")).to_have_count(0)
        expect(page.locator("details", has_text="Revision history")).not_to_have_attribute("open", "")
        assert any(method == "GET" and f"impact={draft['id']}&revision={draft['revision']}" in url for method, url in requests)
        preview_region = page.get_by_role("region", name="Impact review")
        for label in ("Airports", "Schedules", "Preferred routings", "Active operations"):
            expect(preview_region.get_by_text(label, exact=True)).to_be_visible()
        capture(page, "review-desktop")

        page.set_viewport_size({"width":390, "height":844})
        expect(preview_region).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 2"), page.evaluate("""() =>
            [...document.querySelectorAll("body *")].filter(el => el.getBoundingClientRect().right > innerWidth + 2)
            .slice(0, 12).map(el => [el.tagName, el.className, el.getBoundingClientRect().right])""")
        capture(page, "review-mobile")
        page.evaluate("document.documentElement.dataset.theme = 'dark'")
        expect(page.get_by_role("button", name="Publish reviewed draft")).to_be_enabled()
        capture(page, "review-mobile-dark")

        observer_context, observer = sign_in(browser, "PAC0097")
        observer.get_by_label("Lifecycle").select_option("Draft")
        observer.get_by_role("button", name=f"Review impact for {MUFH}").click()
        expect(observer.get_by_role("button", name="Publish reviewed draft")).to_be_disabled()
        expect(observer.get_by_text("Airspace approval permission is required to publish this draft.")).to_be_visible()
        expect(observer.get_by_text("Impact preview complete.")).to_be_visible()
        observer_context.close()

        # Appending a revision after preview must invalidate the browser's old approval.
        stale = context.request.post(PATH + "/prepare", data={**draft, "name": MUFH, "level": "restricted",
            "authority": "FAA · isolated fixture", "source_reference": "A0060/26",
            "effective": effective.isoformat(), "expires": (effective + timedelta(days=1)).isoformat(),
            "boundaries": ["fir:MUFH"]})
        assert stale.ok, stale.text()
        page.get_by_role("button", name="Publish reviewed draft").click()
        expect(page.get_by_role("alert")).to_contain_text("This restriction changed")
        expect(page.get_by_role("button", name="Publish reviewed draft")).to_be_disabled()
        expect(page.get_by_text("Open the latest revision to review its impact.")).to_be_visible()

        page.get_by_role("button", name="Open latest revision").click()
        expect(page.get_by_role("button", name="Publish reviewed draft")).to_be_enabled()
        with page.expect_response(lambda response: response.url.endswith(PATH + "/publish")) as published:
            page.get_by_role("button", name="Publish reviewed draft").click()
        assert published.value.ok, published.value.text()
        expect(page.get_by_text("Scheduled", exact=True)).to_be_visible()
        expect(page.get_by_role("heading", name=MUFH)).to_be_visible()
        page.locator("[data-airspace-back]").click()
        page.get_by_label("Lifecycle").select_option("Scheduled")
        expect(table).to_contain_text(MUFH)
        expect(table).to_contain_text("FAA · isolated fixture")
        expect(table).to_contain_text("UTC")

        page.get_by_role("button", name="Boundary Library", exact=True).click()
        page.get_by_label("Search boundaries").fill("MUFH")
        page.get_by_role("button", name=re.compile(r"^MUFH")).click()
        expect(page.get_by_text("VATSIM VATSpy Data Project contributors", exact=False)).to_be_visible()
        page.get_by_role("button", name="Audit History", exact=True).click()
        expect(page.get_by_role("table", name="Audit history")).to_contain_text("publish")

        page.get_by_role("button", name="Restrictions", exact=True).click()
        page.get_by_role("button", name="New restriction").click()
        page.get_by_label("Name", exact=True).fill("Airport draft")
        page.get_by_role("button", name="Save Draft", exact=True).click()
        expect(page.get_by_role("alert")).to_contain_text("Choose at least one boundary")
        page.get_by_label("Airports", exact=True).fill("MUHA")
        expect(page.get_by_role("list", name="Selected boundaries")).to_contain_text("MUHA")
        page.get_by_role("button", name="Save Draft", exact=True).click()
        expect(page.get_by_role("heading", name="Airport draft")).to_be_visible()
        expect(page.get_by_role("button", name="Publish reviewed draft")).to_be_disabled()
        expect(page.get_by_text("Run an impact preview for this revision before publishing.")).to_be_visible()
        assert not errors, errors
        browser.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="pac-airspace-browser-") as folder:
        site = isolated(Path(folder))
        setup(site)
        import auth
        import company

        with closing(site.db()) as con, con:
            con.execute("INSERT INTO pilots(id,name,status) VALUES('PAC0097','Airspace Observer','Active')")
            company.assign(con, "PAC0097", "staff_observer")
        auth._set_password("PAC0097", PASSWORD)

        server = make_server("127.0.0.1", 0, site.app, threaded=True)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            exercise(f"http://127.0.0.1:{server.server_port}")
        finally:
            server.shutdown()
            thread.join()
