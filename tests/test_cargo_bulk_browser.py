"""Exercise cross-page bulk approval and read-only review in Chromium."""
from contextlib import closing
from threading import Thread

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from test_cargo_bulk_reconciliation import INTEGRITY, legacy_provisional, provisional
from test_soc_operations import setup
from test_staff_schedules import PASSWORD


def test_review_and_repair_a_cross_page_selection(tmp_path, monkeypatch):
    import app as A

    monkeypatch.setattr(A, "DB_PATH", tmp_path / "bulk-browser.sqlite")
    monkeypatch.setattr(A, "SETTINGS_PATH", tmp_path / "bulk-browser-settings.json")
    staff, *_ = setup(A)
    with closing(A.db()) as con, con:
        for i in range(27):
            provisional(con, i)
    headers = {"X-Cargo-Confirmation": staff.get(INTEGRITY).get_json()["confirmation"]}
    assert staff.post(INTEGRITY + "/scan", headers=headers).status_code == 200
    server = make_server("127.0.0.1", 0, A.app, threaded=True)
    server.daemon_threads = False
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright, playwright.chromium.launch(args=["--no-sandbox"]) as chromium:
            url = f"http://127.0.0.1:{server.server_port}"
            page = chromium.new_page(base_url=url, viewport={"width":980,"height":880})
            page.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url) else route.abort())
            page.add_init_script("localStorage.setItem('pac-consent','1')")
            page.goto("/up")
            assert page.evaluate("""async password => (await fetch('/api/auth/login',{method:'POST',
                headers:{'Content-Type':'application/json'},body:JSON.stringify({pilot_id:'PAC0001',password})})).ok""", PASSWORD)
            page.goto("/#staff/cargostock")
            page.get_by_role("button", name="Cargo Integrity", exact=True).click()
            page.get_by_label("Verify 901-80000000", exact=True).check()
            page.get_by_role("button", name="Next", exact=True).click()
            page.get_by_label("Verify 901-80000026", exact=True).check()
            page.get_by_text("Bulk Reconciliation", exact=True).click()
            bulk = page.locator("[data-bulk-tools]")
            bulk.get_by_role("button", name="Verify selected findings (2)", exact=True).click()
            expect(bulk).to_contain_text("2 examined")
            bulk.get_by_role("button", name="Preview bulk reconciliation", exact=True).click()
            expect(bulk).to_contain_text("Withdraw 2 independently verified AWBs")
            bulk.get_by_label("Administrative reason").fill("Verified archived cancellation")
            bulk.get_by_label("Approve this exact recovery group").check()
            bulk.get_by_role("button", name="Confirm withdrawal", exact=True).click()
            expect(bulk).to_contain_text("2 approved")
            bulk.get_by_role("button", name="Process approved AWBs", exact=True).click()
            expect(bulk).to_contain_text("2 reconciled")
            bulk.get_by_text("Bulk reconciliation history", exact=True).click()
            bulk.get_by_role("button", name="Open operation", exact=True).click()
            expect(bulk).to_contain_text("2 reconciled")
            assert bulk.get_by_role("link", name="Export reconciliation CSV").get_attribute("href").endswith("?format=csv")
            with closing(A.db()) as con:
                assert dict(con.execute("SELECT status,COUNT(*) FROM cargo_shipments GROUP BY status")) == {
                    "BOOKED":25, "WITHDRAWN":2}
            with closing(A.db()) as con, con:
                legacy_provisional(con, 40)
            bulk.get_by_role("button", name="Verify legacy withdrawal candidates", exact=True).click()
            expect(bulk).to_contain_text("26 eligible for administrative withdrawal")
            bulk.get_by_role("button", name="Preview bulk reconciliation", exact=True).click()
            expect(bulk).to_contain_text("Administratively withdraw 26 eligible legacy AWBs")
            bulk.get_by_label("Administrative reason").fill("Legacy fixture authorization")
            bulk.get_by_label("Approve this exact recovery group").check()
            approve = bulk.get_by_role("button", name="Confirm administrative withdrawal", exact=True)
            approve.click()
            expect(approve).to_be_visible()
            bulk.get_by_label("I acknowledge that historical cancellation evidence may be unavailable").check()
            approve.click()
            expect(bulk).to_contain_text("26 approved")
            bulk.get_by_role("button", name="Process approved AWBs", exact=True).click()
            expect(bulk).to_contain_text("26 administratively withdrawn")
            with closing(A.db()) as con:
                assert con.execute("SELECT COUNT(*) FROM cargo_movements WHERE event_type='LEGACY_ADMIN_WITHDRAWN'").fetchone()[0] == 26
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()
