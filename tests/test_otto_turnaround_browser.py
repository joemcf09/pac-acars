"""Staff configuration, fleet readiness and future dispatch in a real browser."""
from datetime import datetime, timezone
import os
from pathlib import Path
import re
import tempfile
from threading import Thread

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from otto_fixtures import dispatch_body, policy, stock, submit
from staff_navigation import open_staff_page
from test_soc_rotations import isolated
from test_staff_schedules import PASSWORD, json_ok


def exercise(app, url, clock):
    staff = app.app.test_client()
    json_ok(staff.post("/api/auth/setup", json={"password": PASSWORD}))
    nonce = policy(staff, True, 20)
    at = clock.return_value
    (frame,) = stock(app, 1, now=at, aircraft="B748F")
    reg = frame[0]
    flight, _, quote = submit(staff, nonce, dispatch_body("PAC7001", frame))
    assert app.otto.advance(app.db, app.app.logger, clock=clock) == (1, 0)
    clock.return_value = quote["planned_in"]
    assert app.otto.advance(app.db, app.app.logger, clock=clock) == (2, 0)
    target = os.environ.get("PAC_TURNAROUND_SCREENSHOTS")

    def capture(surface, label):
        if target:
            dest = Path(target)
            dest.mkdir(parents=True, exist_ok=True)
            surface.screenshot(path=dest / (label + ".jpg"), type="jpeg", quality=84, animations="disabled")

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=os.environ.get("PAC_CHROMIUM_EXECUTABLE"),
                                             args=["--no-proxy-server"])
        context = browser.new_context(base_url=url, viewport={"width":1440, "height":1100})
        context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url) else route.abort())
        assert context.request.post("/api/auth/login", data=dict(pilot_id="PAC0001", password=PASSWORD)).ok
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto("/#staff")
        page.locator("#consentOk").click()
        open_staff_page(page, "otto")
        page.get_by_role("button", name="Settings", exact=True).click()
        expect(page.get_by_role("heading", name="Ground Turnaround", exact=True)).to_be_visible()
        expect(page.get_by_role("spinbutton", name="B748F commercial")).to_have_value("60")
        capture(page.locator("[data-turn-settings]"), "staff-configuration")
        page.get_by_label("Enable Ground Turnaround").uncheck()
        page.get_by_label("Confirm Ground Turnaround changes").check()
        page.get_by_role("button", name="Save Ground Turnaround").click()
        expect(page.get_by_text("Ground Turnaround settings saved.")).to_be_visible()
        page.get_by_label("Confirm Ground Turnaround changes").check()
        page.get_by_role("button", name="Restore recommended defaults").click()
        expect(page.get_by_label("Enable Ground Turnaround")).to_be_checked()

        page.get_by_role("button", name="Fleet Locations", exact=True).click()
        page.get_by_role("searchbox", name="Airport", exact=True).fill("PANC")
        page.get_by_text(re.compile(r"^PANC.*Anchorage")).first.click()
        row = page.get_by_role("row").filter(has_text=reg)
        expect(row).to_contain_text("Ground Turnaround")
        expect(row).to_contain_text("America/Anchorage")
        expect(row).to_contain_text("remaining")
        capture(page, "fleet-locations")
        row.get_by_role("button", name=re.compile("Plan Otto dispatch")).click()
        expect(page.get_by_label("Aircraft", exact=True)).to_have_value(reg)
        expect(page.get_by_label("Scheduled departure (UTC)")).to_be_visible()
        expect(page.locator("[data-positioning-aircraft]")).to_contain_text("Ground Turnaround")
        capture(page, "future-dispatch")

        page.get_by_role("button", name="Fleet Locations", exact=True).click()
        page.get_by_role("searchbox", name="Airport", exact=True).fill("PANC")
        page.get_by_text(re.compile(r"^PANC.*Anchorage")).first.click()
        row.get_by_text("Complete Turnaround Now", exact=True).first.click()
        row.get_by_label("Operational reason").fill("Verified dispatch release")
        row.get_by_label("Confirm completion").check()
        capture(page, "complete-turnaround")
        with page.expect_response(lambda response: response.url.endswith(f"/{flight}/turnaround")) as override:
            row.get_by_role("button", name="Complete Turnaround Now", exact=True).click()
        assert override.value.ok
        expect(row).to_contain_text("Dispatchable")
        detail = json_ok(staff.get(f"/api/staff/otto/{flight}"))
        assert detail["turnaround"]["ready_at"] == clock.return_value
        assert any(item["event"] == "turnaround_completed_now" for item in detail["events"])
        assert not errors, errors
        browser.close()


def run(folder):
    from unittest.mock import patch
    app = isolated(folder)

    # Keep the session and simulator on the same UTC clock.
    at = datetime.now(timezone.utc).replace(microsecond=0).timestamp()
    server = make_server("127.0.0.1", 0, app.app, threaded=True)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with patch.object(app.time, "time", return_value=at) as clock:
            exercise(app, f"http://127.0.0.1:{server.server_port}", clock)
    finally:
        server.shutdown()
        thread.join()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="pac-turnaround-browser-") as folder:
        run(Path(folder))
