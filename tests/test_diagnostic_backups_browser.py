"""Exercise website-only diagnostic downloads with independent authority."""

from threading import Thread
from zipfile import ZipFile

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from test_diagnostic_backups import clients
from test_staff_schedules import PASSWORD


def test_ceo_and_site_administrator_have_independent_diagnostic_workspaces(tmp_path, monkeypatch):
    import app as A

    clients(A, tmp_path, monkeypatch)
    server = make_server("127.0.0.1", 0, A.app, threaded=True)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}"
    try:
        with sync_playwright() as playwright, playwright.chromium.launch() as browser:
            for pid, profile in (("PAC0101", "cargo"), ("PAC0102", "system"), ("PAC0102", "finance")):
                with browser.new_context(base_url=url, accept_downloads=True) as context:
                    context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url) else route.abort())
                    context.add_init_script("localStorage.setItem('pac-consent','1')")
                    assert context.request.post("/api/auth/login", data={"pilot_id":pid,"password":PASSWORD}).ok
                    page = context.new_page()
                    page.goto("/#staff/backups")
                    expect(page.get_by_text("SQLite database file", exact=True)).to_be_visible()
                    expect(page.get_by_role("link",name="Download a full backup")).to_have_count(0)
                    expect(page.get_by_text("Restore from a backup…")).to_have_count(0)
                    if pid == "PAC0101":
                        page.get_by_role("button",name="Analyze database storage").click()
                        expect(page.get_by_role("heading",name="Database objects")).to_be_visible()
                        page.get_by_role("button",name="Object",exact=True).click()
                        expect(page.get_by_role("columnheader",name="Object",exact=True)).to_have_attribute("aria-sort","ascending")
                    page.get_by_role("button",name="Download Diagnostic Snapshot").click()
                    page.get_by_label("Diagnostic profile").select_option(profile)
                    with page.expect_download() as pending:
                        page.get_by_role("button",name="Confirm and download").click()
                    download = pending.value
                    assert download.suggested_filename.startswith(f"pac-{profile}-diagnostic-")
                    with ZipFile(download.path()) as archive:
                        assert "diagnostic-manifest.json" in archive.namelist()
                        assert "logbook.db" not in archive.namelist()
    finally:
        server.shutdown()
        thread.join(timeout=5)
