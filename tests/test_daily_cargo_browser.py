"""Staff can read a populated daily roll on desktop and phone."""
from pathlib import Path
from contextlib import closing
import os
from threading import Thread
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from test_daily_cargo import switch
from test_soc_operations import setup
from test_staff_schedules import PASSWORD


def test_daily_market_explorer():
    import app as A
    import cargo_daily
    import cargo_management
    import cargo_orders

    admin, *_ = setup(A, volumetric_loading=True)
    switch(admin, cargo_orders.SETTING, True)
    switch(admin, cargo_daily.SETTING, True)
    with closing(A.db()) as con, con:
        settings = A.settings()
        config = cargo_management.current(con, settings, cargo_orders.policy(settings))[0]
        export_source = {"organic_export_enabled": True, "organic_export_lbs_day": 30000,
            "organic_export_justification": "Isolated strategic status display",
            "organic_export_distribution": dict.fromkeys(("EU","ME","SA","AS","AF","OC"), 0) | {"NA": 100}}
        updated = cargo_management.proposed(config, {"overrides":{"MPTO": export_source}}, A.AIRPORTS)
        cargo_management.persist(con, "PAC0001", config, updated, "save", "Isolated strategic status display")
    routes = {"PAC1146": A.ROUTES["PAC1146"]}
    with patch.object(A, "ROUTES", routes):
        result = A.stock_cargo_orders(background=True)
    assert result and result["created"] > 0
    server = make_server("127.0.0.1", 0, A.app, threaded=True)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with patch.object(A, "ROUTES", routes), sync_playwright() as playwright, playwright.chromium.launch() as browser:
            url = f"http://127.0.0.1:{server.server_port}"
            page = browser.new_page(base_url=url, viewport={"width":1366,"height":900})
            page.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url) else route.abort())
            page.add_init_script("localStorage.setItem('pac-consent','1')")
            page.goto("/up")
            assert page.evaluate("""async password => (await fetch('/api/auth/login',{method:'POST',
                headers:{'Content-Type':'application/json'},body:JSON.stringify({pilot_id:'PAC0001',password})})).ok""",PASSWORD)
            page.goto("/#staff/cargostock")
            page.get_by_text("Strategic allowances at last stock", exact=True).click()
            expect(page.get_by_role("columnheader",name="Credited stock")).to_be_visible()
            expect(page.get_by_role("columnheader", name="Admitted today")).to_be_visible()
            page.get_by_role("button", name="Demand Explorer", exact=True).click()
            page.get_by_label("Origin ICAO").fill("MPTO")
            page.get_by_label("Final destination ICAO").fill("KMIA")
            page.get_by_role("button", name="Compare demand").click()
            expect(page.get_by_role("heading",name="MPTO → KMIA")).to_be_visible()
            expect(page.get_by_text("daily target",exact=False)).to_be_visible()
            assert page.get_by_text("Established service uses dated departures",exact=False).count() == 0
            if folder := os.environ.get("PAC_DC07A_SCREENSHOTS"):
                Path(folder).mkdir(parents=True, exist_ok=True)
                page.screenshot(path=Path(folder) / "staff-demand-desktop.png")
                page.set_viewport_size({"width":390,"height":844})
                page.screenshot(path=Path(folder) / "staff-demand-mobile.png")
    finally:
        server.shutdown()
        thread.join(timeout=5)
