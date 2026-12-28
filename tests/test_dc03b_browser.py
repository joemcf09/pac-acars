"""Staff sees a retained audit with actionable cargo findings in Chromium."""

from contextlib import closing
from threading import Thread
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from test_dc03b_manifest import pieces, warehouse
from test_soc_operations import setup
from test_staff_schedules import PASSWORD


def test_staff_manifest_integrity():
    import app as A

    setup(A)
    awb = "901-29148254"
    with closing(A.db()) as con, con:
        warehouse(con, uuid4().hex, awb, pieces([20_000.5, 21_298.5]), metadata=40_000)
    server = make_server("127.0.0.1", 0, A.app, threaded=True)
    Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}"
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            session = browser.new_context(base_url=url, viewport={"width": 1050, "height": 800})
            session.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url) else route.abort())
            assert session.request.post("/api/auth/login", data={"pilot_id": "PAC0001", "password": PASSWORD}).ok
            page = session.new_page()
            page.add_init_script("localStorage.setItem('pac-consent','1')")
            page.goto("/#staff/cargostock")
            page.get_by_role("button", name="Cargo Integrity").click()
            expect(page.get_by_text("No completed audit.")).to_be_visible()
            page.get_by_role("button", name="Run audit").click()
            expect(page.get_by_role("row").filter(has_text=awb)).to_contain_text("Repairable")
            expect(page.get_by_text("Last completed audit", exact=False)).to_contain_text("1 AWBs examined")
            page.get_by_role("button", name=awb).click()
            expect(page.get_by_text("Recorded AWB weight")).to_be_visible()
            page.get_by_text("Review a repair or reversal").click()
            page.get_by_label("AWBs (up to 25", exact=False).fill(awb)
            page.get_by_role("button", name="Preview", exact=True).click()
            expect(page.get_by_text("weight lbs 41299", exact=True)).to_be_visible()
            page.get_by_label("Administrative reason").fill("Confirmed the original synthetic intake receipt")
            page.get_by_role("button", name="Confirm repair").click()
            expect(page.get_by_text("Recorded operation", exact=False)).to_be_visible()
            page.get_by_text("Administrative repair history").click()
            expect(page.get_by_text("Confirmed the original synthetic intake receipt")).to_be_visible()
            page.get_by_label("Search AWB or station").fill("KSFO")
            page.get_by_role("button", name="Filter", exact=True).click()
            expect(page.get_by_text("0 findings", exact=False)).to_be_visible()
            response = session.request.get(page.get_by_role("link", name="Export findings CSV").get_attribute("href"))
            assert response.ok and awb not in response.text()
            browser.close()
    finally:
        server.shutdown()
