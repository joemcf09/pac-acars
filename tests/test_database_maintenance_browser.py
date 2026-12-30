from contextlib import closing
from threading import Thread

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from test_diagnostic_backups import clients
from test_pirep_telemetry import ORIGINAL
from test_staff_schedules import PASSWORD


def test_maintenance_preview_backup_migrate_and_show_skips(tmp_path, monkeypatch):
    import app as A

    clients(A, tmp_path, monkeypatch)
    with closing(A.db()) as con, con:
        con.executemany("INSERT INTO pireps(detail,score,pilot_id) VALUES(?,97,'PAC0001')",
                        [(ORIGINAL,), ('{"track":[NaN]}',)])
    server = make_server("127.0.0.1", 0, A.app, threaded=True)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}"
    try:
        with sync_playwright() as playwright, playwright.chromium.launch() as browser:
            context = browser.new_context(base_url=url)
            context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url) else route.abort())
            context.add_init_script("localStorage.setItem('pac-consent','1')")
            assert context.request.post("/api/auth/login", data={"pilot_id": "PAC0102", "password": PASSWORD}).ok
            page = context.new_page()
            page.goto("/#staff/backups")
            section = page.locator("[data-database-maintenance]")
            expect(section.get_by_role("heading", name="Database Maintenance")).to_be_visible()
            expect(section.get_by_role("button", name="Start historical migration")).to_be_disabled()

            def confirm(name):
                section.get_by_role("button", name=name).click()
                section.get_by_role("dialog").get_by_role("button", name="Confirm", exact=True).click()

            confirm("Preview telemetry migration")
            expect(section.get_by_text("1 eligible", exact=False)).to_be_visible(timeout=12000)
            confirm("Create and verify a maintenance backup")
            expect(section.get_by_text("Verified maintenance archive", exact=False)).to_be_visible(timeout=12000)
            confirm("Start historical migration")
            expect(section.get_by_text("Malformed or unsupported legacy detail")).to_be_visible(timeout=12000)
            expect(section.get_by_text("1 separated records", exact=False)).to_be_visible()
            assert page.get_by_role("link", name="Download a full backup").count() == 0
            context.close()
    finally:
        server.shutdown()
        thread.join(timeout=5)
