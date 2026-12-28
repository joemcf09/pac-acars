"""Exercise the strategic export draft and capture the Staff workflow in Chromium."""
import os
from pathlib import Path
from threading import Thread

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from test_cargo_intelligence import CARGO, setup
from test_staff_schedules import PASSWORD, json_ok


def test_strategic_export_staff_workflow():
    import app as A

    admin, _ = setup(A)
    server = make_server("127.0.0.1", 0, A.app, threaded=True)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as p, p.chromium.launch(args=["--no-sandbox"]) as chromium:
            url = f"http://127.0.0.1:{server.server_port}"
            page = chromium.new_page(base_url=url, viewport={"width": 1200, "height": 1000})
            page.clock.install()
            page.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url) else route.abort())
            page.add_init_script("localStorage.setItem('pac-consent','1')")
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto("/up")
            assert page.evaluate("""async password => (await fetch('/api/auth/login',{method:'POST',headers:{'Content-Type':'application/json'},
                body:JSON.stringify({pilot_id:'PAC0001',password})})).ok""", PASSWORD)
            page.goto("/#staff/cargostock")
            page.get_by_role("button", name="Airport overrides", exact=True).click()
            search = page.locator("[data-airport-search]")
            search.locator("input").fill("VHHH")
            search.locator("button").click()
            page.get_by_role("button", name="Edit selected airport").click()
            editor = page.locator("[data-export-editor]")
            editor.locator("summary").first.click()
            enabled = editor.get_by_label("Enable strategic export source")
            expect(enabled).not_to_be_checked()
            editor.get_by_label("Distribution template").select_option(label="North American Export")
            expect(enabled).not_to_be_checked()
            enabled.check()
            editor.get_by_label("Daily organic export target", exact=False).fill("75000")
            page.get_by_label("Physical warehouse capacity override (lb)").fill("1000000")
            editor.get_by_text("Advanced export settings", exact=True).click()
            editor.get_by_label("Preferred distribution gateways", exact=False).fill("PANC, KCVG")
            editor.get_by_label("North America percent", exact=True).fill("85")
            editor.get_by_label("Europe percent", exact=True).fill("10")
            editor.get_by_label("Middle East percent", exact=True).fill("6")
            editor.get_by_label("Asia percent", exact=True).fill("0")
            editor.get_by_label("South America percent", exact=True).fill("0")
            editor.get_by_label("Africa percent", exact=True).fill("0")
            editor.get_by_label("Oceania percent", exact=True).fill("0")
            page.get_by_label("Commercial justification", exact=True).fill("Isolated Pacific trial")
            add_draft = page.get_by_role("button", name="Add override draft", exact=True)
            add_draft.click()
            expect(page.locator("[data-cargo-status]")).to_contain_text("exactly 100%")
            editor.get_by_label("Middle East slider").press("End")
            expect(editor.get_by_label("Middle East percent", exact=True)).to_have_value("100")
            editor.get_by_label("Middle East percent", exact=True).fill("5")
            with page.expect_response(lambda response: response.url.endswith(CARGO+"/status")):
                page.clock.fast_forward(61_000)
            expect(editor.get_by_label("North America percent", exact=True)).to_have_value("85")
            expect(editor.locator("[data-export-total]")).to_contain_text("100%")
            assert "VHHH" not in json_ok(admin.get(CARGO+"/management"))["configuration"]["overrides"]
            screenshot_dir = os.environ.get("PAC_EXPORT_SCREENSHOTS")
            if screenshot_dir:
                location = Path(screenshot_dir)
                location.mkdir(parents=True, exist_ok=True)
                page.locator("[data-airport-editor]").screenshot(path=location/"strategic-export-desktop.png")
            page.set_viewport_size({"width": 390, "height": 844})
            assert editor.evaluate("(node) => node.scrollWidth <= node.clientWidth + 1")
            if screenshot_dir:
                page.locator("[data-airport-editor]").screenshot(path=location/"strategic-export-mobile.png")
            add_draft.click()
            page.get_by_role("button", name="Demand Explorer", exact=True).click()
            page.get_by_role("button", name="Compare demand").click()
            expect(page.get_by_text("Strategic Export Source", exact=True)).to_be_visible()
            if screenshot_dir:
                page.set_viewport_size({"width": 1200, "height": 1000})
                page.locator("#cargoDemandResult").screenshot(path=location/"strategic-export-preview.png")
            dialogs = []
            def approve(dialog):
                dialogs.append(dialog.message)
                dialog.accept()
            page.once("dialog", approve)
            page.get_by_role("button", name="Save changes").click()
            expect(page.locator("[data-cargo-status]")).to_contain_text("Saved.")
            assert dialogs == ["Apply strategic export changes for VHHH?"]
            strategy = json_ok(admin.get(CARGO+"/management"))["configuration"]["overrides"]["VHHH"]
            assert strategy["organic_export_enabled"] and strategy["organic_export_lbs_day"] == 75_000
            assert strategy["organic_export_distribution"]["NA"] == 85
            assert strategy["organic_export_gateways"] == ["PANC", "KCVG"] and strategy["capacity_lbs"] == 1_000_000
            assert not errors, errors
    finally:
        server.shutdown()
        thread.join(timeout=5)
