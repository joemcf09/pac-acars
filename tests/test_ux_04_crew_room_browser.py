"""Exercise Crew Room navigation, direct links, history and role-scoped requests."""
from threading import Thread
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from test_ux_04_crew_room import seed_log
from ux_04_fixtures import PASSWORD, fixtures


def test_crew_room_browser():
    import app as A

    accounts = fixtures(A)
    seed_log(A, accounts)
    server = make_server("127.0.0.1", 0, A.app, threaded=True)
    server_thread = Thread(target=server.serve_forever, daemon=True)
    server_thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        with sync_playwright() as playwright, playwright.chromium.launch() as browser:
            with browser.new_context(base_url=base, viewport={"width": 1440, "height": 900}) as context:
                context.add_init_script("localStorage.setItem('pac-consent','1')")
                context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(base) else route.abort())
                assert context.request.post("/api/auth/login", data={"pilot_id": accounts["pilot"], "password": PASSWORD}).ok
                page = context.new_page()
                errors, requests = [], []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.on("request", lambda request: requests.append(urlsplit(request.url).path + "?" + urlsplit(request.url).query))
                page.goto("/")
                crew = page.get_by_role("navigation", name="Main")
                crew.get_by_role("button", name="Crew room").click()
                expect(crew.locator("#navGroup2 button[data-view=pilots]")).to_have_count(1)
                expect(crew.locator("#navGroup2 button[data-view=roster]")).to_have_count(0)
                crew.get_by_role("button", name="Pilots & Flight Log").click()
                roster = page.get_by_role("tab", name="Pilot Roster")
                log = page.get_by_role("tab", name="Flight Log")
                expect(roster).to_have_attribute("aria-selected", "true")
                expect(page.get_by_role("link", name="Morgan Example")).to_be_visible()
                assert "/api/pilots?" in requests and not any("/api/public/roster?" in url for url in requests)
                search = page.get_by_role("searchbox", name="Search pilots")
                search.fill("Morgan")
                expect(page.get_by_role("row").filter(has_text="Morgan")).to_contain_text("KJFK")
                page.get_by_role("link", name="Morgan Example").click()
                expect(page.get_by_role("heading", name="Morgan Example")).to_be_visible()
                page.get_by_role("button", name="All pilots", exact=False).click()
                expect(search).to_have_value("Morgan")

                roster.focus()
                roster.press("ArrowRight")
                expect(log).to_be_focused()
                expect(roster).to_have_attribute("aria-selected", "true")
                roster_requests = requests.count("/api/pilots?")
                log.press("Enter")
                expect(log).to_have_attribute("aria-selected", "true")
                expect(page.get_by_text("50 flights · Page 1 of 2")).to_be_visible()
                assert requests.count("/api/pilots?") == roster_requests
                assert requests.count("/api/public/roster?part=flights") == 1
                page.get_by_role("button", name="Next").click()
                expect(page.get_by_text("50 flights · Page 2 of 2")).to_be_visible()
                assert requests.count("/api/public/roster?part=flights") == 1
                query = page.get_by_role("searchbox", name="Search flights")
                query.fill("PAC8154")
                detail = page.get_by_role("button", name="PAC8154")
                expect(detail).to_be_visible()
                detail.click()
                expect(page.locator("#detailDlg")).to_be_visible()
                page.keyboard.press("Escape")
                roster.click()
                expect(search).to_have_value("Morgan")
                log.click()
                expect(query).to_have_value("PAC8154")
                page.reload()
                expect(log).to_have_attribute("aria-selected", "true")
                expect(query).to_have_value("PAC8154")
                page.set_viewport_size({"width": 390, "height": 844})
                page.evaluate("document.documentElement.dataset.theme = 'dark'")
                for tab in (roster, log):
                    tab.click()
                    region = page.locator("[data-crew-content] .crew-table")
                    expect(region).to_be_visible()
                    assert region.evaluate("node => node.scrollHeight <= node.clientHeight + 1 && document.documentElement.scrollWidth <= innerWidth")
                assert errors == []

            with browser.new_context(base_url=base) as guest:
                guest.add_init_script("localStorage.setItem('pac-consent','1')")
                guest.route("**/*", lambda route: route.continue_() if route.request.url.startswith(base) else route.abort())
                page = guest.new_page()
                page.goto("/#roster")
                expect(page.get_by_role("tab", name="Pilot Roster")).to_have_attribute("aria-selected", "true")
                expect(page.get_by_text("Morgan E.", exact=True)).to_be_visible()
                expect(page.get_by_role("columnheader", name="Now at")).to_have_count(0)
                page.goto("/#pilots/flight-log")
                expect(page.get_by_text("50 flights · Page 1 of 2")).to_be_visible()
                expect(page.get_by_role("button", name="PAC8154")).to_have_count(0)
                page.goto("/#pilots/" + accounts["pilot"])
                expect(page.locator("#signinDlg")).to_be_visible()
                expect(page.get_by_role("heading", name="Morgan Example")).to_have_count(0)
    finally:
        server.shutdown()
        server_thread.join()
