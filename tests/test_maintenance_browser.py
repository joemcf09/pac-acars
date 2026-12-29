"""Use the Staff workspace against an isolated staging database in Chromium."""
from contextlib import closing
import os
from pathlib import Path
import shutil
import tempfile
from threading import Thread
import time
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

PASSWORD = "Synthetic-Mx-Browser-2026"


def test_staff_maintenance_workspace():
    with tempfile.TemporaryDirectory(prefix="pac-mx-browser-") as folder, patch.dict(os.environ, PAC_DATA_DIR=folder, PAC_STAGING="1"):
        shutil.copy2(Path(__file__).resolve().parents[1] / "data/runways.json", folder)
        import app as A
        import maintenance_planning as mx
        client = A.app.test_client()
        assert client.post("/api/auth/setup", json={"password": PASSWORD}).status_code == 200
        with closing(A.db()) as con, con:
            con.execute("UPDATE pilots SET name='Synthetic Maintenance Operator' WHERE id='PAC0001'")
            con.execute("""INSERT INTO airframes(reg,type,location,status,hours,cycles,hours_since_check,hours_since_heavy)
                VALUES ('MX-913','B738F','KCVG','Available',9800,532,81,5965),
                       ('MX-914','B738F','KMIA','Available',4501,282,120,5900)""")
            first = con.execute("SELECT asset_id FROM airframes WHERE reg='MX-913'").fetchone()[0]
            second = con.execute("SELECT asset_id FROM airframes WHERE reg='MX-914'").fetchone()[0]
            now = time.time()
            order = mx.create_order(con, dict(asset_id=first, check_code="C", facility_id="pac-kcvg"), vars(A), "PAC0001", now)
            mx.transition(con, order["id"], "reserve", dict(starts=now + 7200), vars(A), "PAC0001", now)
            other = mx.create_order(con, dict(asset_id=second, check_code="B", facility_id="pac-kcvg"), vars(A), "PAC0001", now)
            mx.transition(con, other["id"], "reserve", dict(starts=now + 24 * 3600), vars(A), "PAC0001", now)

        server = make_server("127.0.0.1", 0, A.app, threaded=True)
        Thread(target=server.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{server.server_port}"
        evidence = os.environ.get("PAC_MX_SCREENSHOTS")

        def capture(page, name):
            if evidence:
                directory = Path(evidence)
                directory.mkdir(parents=True, exist_ok=True)
                page.screenshot(path=directory / (name + ".jpg"), type="jpeg", quality=82, animations="disabled")

        expect.set_options(timeout=35000)
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch()
                context = browser.new_context(base_url=url, viewport={"width": 1440, "height": 940})
                context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url) else route.abort())
                context.add_init_script("localStorage.setItem('pac-consent','1')")
                assert context.request.post("/api/auth/login", data={"pilot_id": "PAC0001", "password": PASSWORD}).ok
                page = context.new_page()
                errors = []
                page.on("pageerror", lambda error: (errors.append(error), print(error)))
                page.goto("/#staff/mx-control")
                expect(page.get_by_role("heading", name="Maintenance Control", exact=True)).to_be_visible()
                page.get_by_placeholder("Registration, type or airport").fill("MX-")
                page.get_by_role("button", name="Apply", exact=True).click()
                expect(page.locator("#staffBody tbody tr")).to_have_count(2)
                capture(page, "maintenance-control")
                page.get_by_role("button", name="MX-913", exact=True).click()
                expect(page.get_by_role("heading", name="Maintenance history")).to_be_visible()
                expect(page.locator("#mxDialog")).to_contain_text("C-check")
                expect(page.locator("#mxDialog header")).to_have_css("position", "static")
                expect(page.locator("header.pac-nav-v2")).to_be_in_viewport()
                capture(page, "airframe-maintenance")
                page.locator("#mxDialog").get_by_role("button", name="Close").click()

                page.goto("/#staff/mx-planning")
                expect(page.get_by_role("heading", name="Maintenance Planning", exact=True)).to_be_visible()
                expect(page.locator("#staffBody")).to_contain_text("Position from KMIA")
                capture(page, "maintenance-planning")
                page.get_by_role("button", name="Plan maintenance", exact=True).click()
                dialog = page.locator("#mxDialog")
                dialog.get_by_label("Aircraft registration").fill("MX-913")
                dialog.locator("select[name=check]").select_option("A")
                dialog.get_by_role("button", name="Compare facilities").click()
                expect(dialog.get_by_role("heading", name="Facility comparison")).to_be_visible()
                expect(dialog.get_by_role("button", name="Create work order")).to_be_visible()
                capture(page, "facility-comparison")
                dialog.get_by_role("button", name="Create work order").click()
                expect(dialog.get_by_text("Draft · A")).to_be_visible()
                dialog.get_by_role("button", name="Close").click()

                page.goto("/#staff/mx-config")
                expect(page.get_by_role("heading", name="Maintenance Configuration", exact=True)).to_be_visible()
                page.get_by_role("button", name="Add provider").click()
                dialog.get_by_label("Name", exact=True).fill("Example Contracted MRO")
                dialog.get_by_label("Provider type").select_option("Commercial MRO")
                dialog.get_by_role("button", name="Save provider").click()
                expect(page.locator("#staffBody")).to_contain_text("Example Contracted MRO")
                capture(page, "maintenance-configuration")

                page.goto("/#staff/features")
                page.get_by_text("Expanded aircraft maintenance", exact=True).click()
                expect(page.get_by_text("Legacy enforcement enabled", exact=True)).to_be_visible()
                page.locator("[data-maintenance-activation]").get_by_label("Reason").fill("Synthetic browser acceptance.")
                page.get_by_label("I reviewed the preview and approve this change").check()
                page.get_by_role("button", name="Enable expanded maintenance").click()
                expect(page.get_by_text("Expanded enforcement enabled", exact=True)).to_be_visible()
                capture(page, "maintenance-activation")
                assert not errors, errors
        finally:
            server.shutdown()
