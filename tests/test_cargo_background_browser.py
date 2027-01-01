"""The lightweight status poll updates its own view while preserving work in progress."""
from threading import Thread
import time
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from test_cargo_intelligence import setup
from test_staff_schedules import PASSWORD
import worker_health


def test_worker_status_refresh_preserves_cargo_workspace():
    import app as A
    setup(A)
    observer = worker_health.Worker("maintenance", "Timetable and cargo maintenance")
    observer.schedule("Cargo stocking", time.monotonic()+300, budget=300)
    live = A.cargo_management_api.stock_status

    def stock_status(*args, **kwargs):
        result = live(*args, **kwargs)
        result.update(state="error" if updates else "waiting")
        if updates:
            result["last_attempt"] = {"result": "error", "failure": {
                "stage": "checkpoint", "category": "writer_budget", "mode": "dedicated",
                "completed_batches": 2, "committed_awbs": 7, "remaining_batches": 0,
                "cycle": 1798761600, "failed_at": 1798761620,
            }}
        updates.append(result["state"])
        return result

    updates = []
    server = make_server("127.0.0.1", 0, A.app, threaded=True)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with (patch.object(A.cargo_management_api, "stock_status", stock_status),
              patch.object(A, "stock_cargo_orders", side_effect=AssertionError("Staff status triggered stocking")),
              sync_playwright() as p, p.chromium.launch() as browser):
            url = f"http://127.0.0.1:{server.server_port}"
            page = browser.new_page(base_url=url)
            page.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url) else route.abort())
            page.add_init_script("localStorage.setItem('pac-consent','1')")
            page.clock.install()
            page.goto("/up")
            assert page.evaluate("""password => fetch('/api/auth/login',{method:'POST',
                headers:{'Content-Type':'application/json'},body:JSON.stringify({pilot_id:'PAC0001',password})}).then(r=>r.ok)""",
                PASSWORD)
            page.goto("/#staff/cargostock")
            health = page.get_by_role("region", name="Cargo stocking status")
            expect(health).to_contain_text("Waiting for next eligibility window")
            expect(health).to_contain_text("Waiting for next check")
            expect(health).to_contain_text("Next worker check")
            table = page.locator("[data-warehouse-stock]")
            query = table.locator('input[name=q]')
            query.fill("PANC")
            table.get_by_role("button", name="Apply filters").click()
            expect(table).to_contain_text("PANC")
            page.clock.fast_forward(60_001)
            expect(health).to_contain_text("Last attempt failed")
            expect(health).to_contain_text("Partial stocking saved")
            expect(health).to_contain_text("Writer time limit · Final checkpoint")
            expect(health).to_contain_text("2 batches and 7 AWBs committed")
            expect(query).to_have_value("PANC")
            page.get_by_role("button", name="General demand").click()
            field = page.get_by_label("Global demand", exact=False).first
            field.fill("123")
            field.press("Tab")
            expect(page.get_by_role("button", name="Save changes")).to_be_enabled()
            prior_updates = len(updates)
            with page.expect_response(lambda response: response.url.endswith("/cargo-demand/status")):
                page.clock.fast_forward(60_001)
            expect(health).to_contain_text("Last attempt failed")
            expect(field).to_have_value("123")
            expect(page.get_by_role("button", name="Save changes")).to_be_enabled()
            assert len(updates) > prior_updates
            # A long airport option must not extend the viewport on phones.
            page.set_viewport_size({"width":390, "height":950})
            page.get_by_role("button", name="Airport overrides", exact=True).click()
            page.get_by_label("Find airport by ICAO, IATA or name").fill("PANC")
            page.get_by_role("button", name="Search airports", exact=True).click()
            page.get_by_role("button", name="Edit selected airport").click()
            expect(page.get_by_label("Physical warehouse capacity override (lb)")).to_be_visible()
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 2")
            page.goto("/#staff/health")
            card = page.get_by_role("article").filter(has_text="Timetable and cargo maintenance")
            expect(card).to_contain_text("Waiting for the next scheduled check")
            expect(card).to_contain_text("Last heartbeat")
            observer.stop()
            page.get_by_role("button", name="Refresh status").click()
            expect(card).to_contain_text("Worker stopped")
    finally:
        server.shutdown()
        thread.join(timeout=5)
