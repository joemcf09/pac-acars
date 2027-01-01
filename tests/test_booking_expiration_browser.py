"""Exercise the real Flight Support and My Bids workflows in Chromium."""
import os
from pathlib import Path
import shutil
import sys
import tempfile
from threading import Thread

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import WSGIRequestHandler, make_server

from staff_navigation import open_staff_page
from test_booking_expiration import book

ROOT = Path(__file__).resolve().parents[1]
BASELINE = os.getenv("PAC_OPS01_BASELINE")
EVIDENCE = os.getenv("PAC_OPS01_SCREENSHOTS")


class QuietRequests(WSGIRequestHandler):
    def log_request(self, code="-", size="-"):
        pass


def screenshot(page, name):
    if EVIDENCE:
        Path(EVIDENCE).mkdir(parents=True, exist_ok=True)
        page.screenshot(path=Path(EVIDENCE) / (name + ".png"), full_page=True, animations="disabled")


def exercise(A, url):
    with sync_playwright() as playwright, playwright.chromium.launch() as browser:
        context = browser.new_context(base_url=url, viewport={"width": 1366, "height": 950})
        context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url) else route.abort())
        assert context.request.post("/api/auth/setup", data={"password": "OPS01-Browser-Setup-2026"}).ok
        mission = next(r for r in A.ROUTES.values() if r["origin"]["icao"] == "KCVG"
                       and r["destination"]["icao"] == "KMIA" and "B738F" in r["aircraft"])
        b = book(A, "PAC0001", hours_ago=26, mission={**mission, "category": "Scheduled"})
        page = context.new_page()
        page.on("pageerror", lambda err: print("Browser error:", err, flush=True))
        with page.expect_response(lambda r: r.url.endswith("/api/bootstrap"), timeout=60000):
            page.goto("/#bids")
            page.locator("#consentOk").click()
        page.get_by_role("button", name="My bids", exact=False).filter(visible=True).first.click()
        expect(page.locator("#bidsRoot")).to_contain_text("PAC4321", timeout=15000)
        if BASELINE:
            screenshot(page, "before-my-bids")
        else:
            expect(page.locator("[data-bid-validity]")).to_have_count(0)
        page.goto("/#staff")
        open_staff_page(page, "flightops")
        expect(page.get_by_role("heading", name="Flight intervention desk")).to_be_visible()
        if BASELINE:
            expect(page.locator("#staffBody")).to_contain_text("PAC4321")
            screenshot(page, "before-flight-support")
            return

        page.get_by_role("link", name="Configure expiration and preview activation").click()
        section = page.locator("#booking-expiration")
        expect(section.get_by_text("Enable automated expiration")).to_be_visible()
        section.get_by_label("Enable automated expiration").check()
        section.get_by_role("button", name="Save policy").click()
        expect(section.get_by_role("status")).to_have_text("Run the activation preview before enabling expiration.")
        section.get_by_role("button", name="Preview / dry run").click()
        expect(section.get_by_text("Preview complete.")).to_be_visible()
        expect(section.locator("[data-booking-preview]")).to_contain_text("PAC4321")
        page.once("dialog", lambda d: d.accept())
        section.get_by_role("button", name="Save policy").click()
        expect(section.get_by_text("Booking expiration policy saved.")).to_be_visible()

        open_staff_page(page, "flightops")
        pane = page.locator("#staffBody")
        expect(pane.get_by_text("Expiring within 24h", exact=True)).to_be_visible()
        pane.locator("#flightOpsFilter").select_option("soon")
        pane.get_by_label("Search bookings").fill("KMIA")
        expect(pane.get_by_role("row").filter(has_text="PAC4321")).to_be_visible()
        screenshot(page, "after-flight-support")
        pane.get_by_label("Search bookings").fill("No matching number")
        expect(pane.get_by_text("No matching bookings.")).to_be_visible()
        pane.get_by_label("Search bookings").fill("")
        pane.get_by_role("button", name="Inspect PAC4321").click()
        dialog = pane.get_by_role("dialog")
        expect(dialog).to_contain_text("N738PC")
        dialog.get_by_label("Staff reason").fill("Approved additional time for this booking")
        page.once("dialog", lambda d: d.accept())
        dialog.get_by_role("button", name="Review extension").click()
        expect(dialog).to_have_count(1)
        expect(dialog).not_to_be_visible()
        pane.locator("#flightOpsFilter").select_option("extended")
        expect(pane.get_by_role("row").filter(has_text="PAC4321")).to_contain_text("Staff extended")
        pane.get_by_role("button", name="Intervention history").click()
        expect(pane.get_by_text("Staff extension", exact=True)).to_be_visible()
        pane.get_by_role("button", name="Incidents", exact=True).click()
        expect(pane.get_by_role("button", name="Open incident")).to_be_visible()

        page.goto("/#bids")
        expect(page.locator("#bidLifecycle")).to_contain_text("Staff extended")
        expect(page.locator("[data-bid-validity]")).to_contain_text("remaining")
        screenshot(page, "after-my-bids")
        assert context.request.post("/api/acars/app/start", data={"requested_at":b["requested_at"], "source":"Demo"}).ok
        page.reload()
        expect(page.locator("[data-bid-validity]")).to_have_text("Active flight protected")
        page.set_viewport_size({"width": 390, "height": 844})
        page.evaluate("localStorage.setItem('pac-theme', 'dark'); applyTheme()")
        expect(page.locator("#bidLifecycle")).to_be_visible()
        screenshot(page, "my-bids-protected-mobile-dark")
        page.goto("/#staff")
        open_staff_page(page, "flightops")
        expect(page.locator("#staffNav")).to_be_hidden()
        pane.get_by_role("button", name="Booking management").click()
        pane.locator("#flightOpsFilter").select_option("protected")
        expect(pane.get_by_role("row").filter(has_text="PAC4321")).to_contain_text("Preflight protected")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
        if page.locator("#staffNav").is_visible():
            page.locator(".staff-menu-toggle").click()
        screenshot(page, "flight-support-mobile-dark")


if __name__ == "__main__":
    source = Path(BASELINE) if BASELINE else ROOT
    sys.path.insert(0, str(source))
    with tempfile.TemporaryDirectory(prefix="pac-ops01-ui-") as data:
        os.environ.update(PAC_DATA_DIR=data, PAC_STAGING="1")
        shutil.copy2(source / "data" / "runways.json", data)
        import app as A

        server = make_server("127.0.0.1", 0, A.app, threaded=True, request_handler=QuietRequests)
        t = Thread(target=server.serve_forever, daemon=True)
        t.start()
        try:
            exercise(A, f"http://127.0.0.1:{server.server_port}")
        finally:
            server.shutdown()
            t.join()
    print("OPS-01 Flight Support and My Bids browser checks passed.")
