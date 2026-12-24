"""Exercise the commercial and Training boards against the real site in Chromium."""

import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
from threading import Thread
import time

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import WSGIRequestHandler, make_server


ROOT = Path(__file__).resolve().parents[1]
PASSWORD = "Training-Board-Pilot-123"


def register_pilot(app):
    staff = app.app.test_client()
    assert staff.post("/api/auth/setup", json={"password": "Training-Board-Staff-123"}).status_code == 200
    assert staff.post("/api/settings", json={"direct_entry_checkrides": True, "require_type_ratings": True}).status_code == 200
    public = app.app.test_client()
    assert public.post("/api/applications", json={
        "name": "Training Board Pilot", "email": "training-board@example.com", "country": "US", "simulator": "MSFS",
        "hub": "KCVG", "experience": "100 hours", "motivation": "Fly cargo and train for additional ratings",
        "handbook": True, "agree": True, "read_handbook": True,
    }).status_code == 200
    application = staff.get("/api/staff/overview").json["applications"][0]
    pilot = staff.post(f"/api/staff/applications/{application['id']}", json={"action": "approve"}).json["pilot_id"]
    link = staff.post(f"/api/staff/pilots/{pilot}/signin-link").json["link"]
    token = link.split("set-password=")[1]
    assert public.post("/api/auth/accept", json={"token": token, "password": PASSWORD}).status_code == 200
    return pilot


def seed_missions(app):
    now = time.time()
    base = {"priority": "Standard", "payload_lbs": 24000, "aircraft": ["B738F"], "target_block_min": 80,
            "origin": app.airport_obj("KCVG"), "destination": app.airport_obj("KATL"), "distance_nm": 325,
            "reward": 120, "briefing": "Review the briefing.", "live": True, "expires": now + 86400}
    commercial = [{**base, "id": f"PAC97{i:02}", "title": f"Board fixture {i}", "category": "Express",
                   "cargo": "Commercial flight simulator training equipment"} for i in range(7)]
    designated = {**base, "id": "PAC9790", "title": "Board fixture proficiency sector", "category": "Company training",
                  "cargo": "Boxed electronics", "target_block_min": 1}
    app.ROUTES["PAC9791"] = {**base, "id": "PAC9791", "title": "Scheduled training fixture", "category": "Scheduled",
                             "cargo": "Boxed electronics", "target_block_min": 1, "training": {"course": "PAC001"}}
    featured_routes = app.va.featured_routes
    app.va.featured_routes = lambda: ["PAC9791", *featured_routes()]
    with app.db() as con:
        for mission in [*commercial, designated]:
            con.execute("INSERT INTO live_missions (id,data,scenario_key,created,expires,status) VALUES (?,?,?,?,?,'open')",
                        (mission["id"], json.dumps(mission), "training_board_test", now, mission["expires"]))


def exercise(app, url):
    pilot = register_pilot(app)
    type_course = app.va.rating_slug("B757/767")
    seed_missions(app)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(base_url=url, viewport={"width": 1366, "height": 900})
        ctx.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url) else route.abort())
        assert ctx.request.post("/api/auth/login", data={"pilot_id": pilot, "password": PASSWORD}).ok
        page = ctx.new_page()
        page.set_default_timeout(10000)
        with page.expect_response(lambda response: response.url.endswith("/api/bootstrap"), timeout=60000) as startup:
            page.goto("/#missions")
            page.locator("#consentOk").click()
        assert startup.value.ok, startup.value.text()
        board = page.locator("#trainingBoard")
        start = page.locator("#trainingStart")
        search = page.locator("#boardSearch")
        tab = lambda name: page.get_by_role("tab", name=name, exact=True)

        def search_flights(query):
            # Capture the current result count when the input event runs. Background
            # refreshes can replace results before Playwright dispatches the event.
            search.evaluate("""input => {
                window.trainingBoardPreviousResults = null;
                input.addEventListener('input', () => {
                    window.trainingBoardPreviousResults = document.querySelector('#boardPagination [role=status]');
                }, {once: true});
            }""")
            search.fill(query)
            page.wait_for_function("""() => window.trainingBoardPreviousResults &&
                !window.trainingBoardPreviousResults.isConnected""")
            expect(search).to_have_value(query)

        def open_training(button):
            with page.expect_response(lambda response: response.url.endswith("/api/training/options"),
                                      timeout=60000) as options:
                button.click()
            assert options.value.ok, options.value.text()

        expect(start).to_be_visible()
        start.get_by_role("button", name="Go to Training").click()
        expect(tab("Training")).to_have_attribute("aria-selected", "true")
        expect(board.get_by_role("heading", name="Initial qualification")).to_be_visible()
        expect(page.locator("#boardCount")).to_have_text("Company-funded, non-revenue flights. Training ballast only.")
        expect(page.locator("#missionBrowseTools")).to_be_hidden()
        expect(page.locator("#boardPagination")).to_be_hidden()
        other_flight = board.locator(".rating").filter(has_text="Board fixture proficiency sector")
        expect(other_flight).to_contain_text("24,000 lb training ballast")
        open_training(board.get_by_role("button", name="Start line checkride"))
        modal = page.get_by_role("dialog", name="Start checkride")
        expect(modal.get_by_role("combobox", name="Checkride", exact=True)).to_have_value("PAC001")
        expect(modal).to_contain_text("temporary training aircraft")
        modal.get_by_label("Training option").select_option("fleet")
        expect(modal).to_contain_text("PAC pays your positioning travel")
        expect(modal.get_by_role("button", name="Review checkride")).to_be_enabled()
        modal.get_by_role("button", name="Review checkride").click()
        expect(modal).to_contain_text("Free pilot travel is included at booking")
        modal.get_by_role("button", name="Close", exact=True).click()

        for name in ("Today's Ops", "Missions", "Events & tours", "Schedule Network"):
            tab(name).click()
            for query in ("PAC001", "TR-", "PAC979"):
                search_flights(query)
                expect(page.locator("#boardPagination")).to_contain_text("0 of 0 matching flights")
            search_flights("")
        tab("Missions").click()
        search_flights("Board fixture")
        page.get_by_label("Flights per page").select_option("6")
        expect(page.locator("#boardPagination")).to_contain_text("1–6 of 7 matching flights")
        expect(page.locator("#manifest")).to_contain_text("flight simulator training equipment")
        page.locator("#boardNext").click()
        expect(page.locator("#boardPagination")).to_contain_text("Page 2 of 2")
        tab("Training").click()
        tab("Missions").click()
        expect(search).to_have_value("Board fixture")
        expect(page.locator("#boardPagination")).to_contain_text("Page 2 of 2")
        page.locator("#manifest .mb-card").click()
        expect(page.locator("#dossier")).to_contain_text("Commercial flight simulator training equipment")
        page.get_by_role("button", name="Back to flights").click()
        page.evaluate("clearPlanningDraft()")

        with app.db() as con:
            app.va.mark_line_checkride_passed(con, pilot)
        page.reload()
        expect(start).to_be_hidden()
        tab("Training").click()
        expect(board.get_by_role("heading", name="Initial qualification")).to_have_count(0)
        expect(board.get_by_text("Completed qualifications and optional retakes")).to_be_visible()
        checkride = board.locator(f'[data-training-course="{type_course}"]')
        expect(checkride).to_be_visible()
        open_training(checkride)
        expect(modal.get_by_role("combobox", name="Checkride", exact=True)).to_have_value(type_course)
        modal.get_by_role("button", name="Close", exact=True).click()
        board.get_by_role("button", name="View Career qualifications").click()
        open_training(page.locator(f'#view-career [data-training-course="{type_course}"]'))
        expect(modal.get_by_role("combobox", name="Checkride", exact=True)).to_have_value(type_course)
        modal.get_by_role("button", name="Close", exact=True).click()

        with app.db() as con:
            for family in app.va.ratings_overview(pilot):
                app.va.grant_rating(con, pilot, family["family"], "staff")
        page.goto("/#missions")
        page.reload()
        tab("Today's Ops").click()
        expect(page.locator("#boardSuggestions [data-suggestion]").first).to_be_attached()
        assert not page.locator('#boardSuggestions :is([data-suggestion^="TR-"], [data-suggestion="PAC001"], [data-suggestion^="PAC979"])').count()
        dashboard = ctx.request.get("/api/pilot/dashboard").json()
        assert dashboard["departures"]
        assert "PAC9791" not in {route["id"] for route in dashboard["departures"]}
        tab("Training").click()
        expect(board).to_contain_text("No outstanding type checkrides are available right now")
        page.set_viewport_size({"width": 375, "height": 812})
        completed = board.locator("details").filter(has_text="Completed qualifications and optional retakes")
        completed.locator("summary").click()
        expect(completed.get_by_role("button", name="Retake line checkride (optional)")).to_be_visible()
        assert board.evaluate("el => el.scrollWidth <= el.clientWidth + 1")
        open_training(completed.get_by_role("button", name="Retake line checkride (optional)"))
        expect(modal.get_by_label("Training option")).to_have_value("dedicated")
        assert modal.evaluate("el => el.scrollWidth <= el.clientWidth + 1")
        modal.get_by_role("button", name="Review checkride").click()
        modal.get_by_role("button", name="Book checkride").click()
        bids = page.locator("#bidsRoot")
        expect(bids).to_contain_text("Training ballast")
        expect(bids).to_contain_text("Company-funded, non-revenue")
        status = ctx.request.get("/api/acars/status").json()
        assert status["booking"]["mission"]["training"]["mode"] == "dedicated"
        page.goto("/#missions")
        expect(page.locator("#heldBanner")).to_contain_text(status["booking"]["flight_number"])
        page.get_by_role("button", name="Review in My Bids").click()
        expect(bids.get_by_role("link", name="Open in PAC ACARS")).to_be_visible()
        bids.get_by_role("button", name="Flight page").click()
        expect(page.locator("#view-acars")).to_be_visible()
        browser.close()


class QuietRequests(WSGIRequestHandler):
    def log_request(self, code="-", size="-"):
        pass


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
    with tempfile.TemporaryDirectory(prefix="pac-training-board-") as data:
        os.environ.update(PAC_DATA_DIR=data, PAC_STAGING="1")
        shutil.copy2(ROOT / "data" / "runways.json", data)
        import app
        import relief

        relief.fetch_gdacs = lambda *_: []
        app.weather.metars = lambda *_, **__: {}
        server = make_server("127.0.0.1", 0, app.app, threaded=True, request_handler=QuietRequests)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            exercise(app, f"http://127.0.0.1:{server.server_port}")
            print("Training and commercial board checks passed on desktop and mobile.")
        finally:
            server.shutdown()
            thread.join()
