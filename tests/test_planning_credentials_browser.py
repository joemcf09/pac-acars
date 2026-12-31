"""Browser acceptance of Staff credential management in an isolated PAC installation."""

import os
from pathlib import Path
from threading import Thread

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from test_planning_credentials import PASSWORD


def test_planning_management_in_chromium(monkeypatch):
    import app as A

    monkeypatch.setenv("PAC_PLANNING_ALLOW_LOCAL_HTTP", "1")
    assert A.app.test_client().post("/api/auth/setup", json={"password": PASSWORD}).status_code == 200
    server = make_server("127.0.0.1", 0, A.app, threaded=True)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}"
    try:
        with sync_playwright() as playwright, playwright.chromium.launch(args=["--no-sandbox"]) as chromium:
            context = chromium.new_context(base_url=url, viewport={"width": 1280, "height": 1000},
                                          permissions=["clipboard-read", "clipboard-write"])
            context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url) else route.abort())
            assert context.request.post("/api/auth/login", data={"pilot_id": "PAC0001", "password": PASSWORD}).ok
            page = context.new_page()
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.add_init_script("localStorage.setItem('pac-consent','1')")
            page.goto("/#staff/planning-api")
            panel = page.locator("[data-planning-admin]")
            panel.get_by_role("button", name="Enable API", exact=True).click(timeout=30000)
            expect(panel.get_by_text("Enabled · API", exact=False)).to_be_visible()
            panel.get_by_role("button", name="Create API key", exact=True).click()
            editor = page.get_by_role("dialog", name="Create API key")
            editor.get_by_label("Name", exact=True).fill("Synthetic APS")
            editor.get_by_label("Description", exact=True).fill("Browser acceptance credential")
            editor.get_by_label("planning:manifest", exact=False).check()
            editor.get_by_role("button", name="Save credential").click()

            issue = page.get_by_role("dialog", name="Copy the issued API key")
            assert issue.get_by_label("Planning API key").input_value().startswith("pacp_")
            issue.get_by_role("button", name="Copy key").click()
            expect(issue.get_by_role("status")).to_have_text("Key copied.")
            issue.get_by_role("button", name="Test connectivity").click()
            expect(issue.get_by_role("status")).to_have_text("The Planning API accepted this key.")
            issue.get_by_role("button", name="Done").click()
            expect(issue).not_to_be_visible()
            expect(panel.get_by_role("row").filter(has_text="Synthetic APS")).to_contain_text("enabled")
            screenshots = os.environ.get("PAC_PLANNING_SCREENSHOTS")
            if screenshots:
                folder = Path(screenshots)
                folder.mkdir(parents=True, exist_ok=True)
                panel.screenshot(path=folder / "staff-credentials-desktop.png", animations="disabled")
                page.set_viewport_size({"width": 390, "height": 844})
                mobile_revoke = panel.get_by_role("row").filter(has_text="Synthetic APS").get_by_role("button", name="Revoke", exact=True)
                mobile_revoke.scroll_into_view_if_needed()
                expect(mobile_revoke).to_be_in_viewport()
                page.screenshot(path=folder / "staff-credentials-mobile.png", full_page=True, animations="disabled")
                page.set_viewport_size({"width": 1280, "height": 1000})
            row = panel.get_by_role("row").filter(has_text="Synthetic APS")
            row.get_by_role("button", name="Edit", exact=True).click()
            editor = page.get_by_role("dialog", name="Edit credential")
            editor.get_by_label("Description").fill("Edited in Chromium")
            editor.get_by_role("button", name="Save credential").click()
            expect(row).to_contain_text("Edited in Chromium")
            row.get_by_role("button", name="Disable", exact=True).click()
            expect(row).to_contain_text("disabled")
            row.get_by_role("button", name="Enable", exact=True).click()
            expect(row).to_contain_text("enabled")
            page.once("dialog", lambda confirmation: confirmation.accept())
            row.get_by_role("button", name="Rotate", exact=True).click()
            issue.get_by_role("button", name="Done").click()
            page.once("dialog", lambda confirmation: confirmation.accept())
            row.get_by_role("button", name="Revoke", exact=True).click()
            expect(row).to_contain_text("revoked")
            assert errors == []
    finally:
        server.shutdown()
        thread.join(5)
