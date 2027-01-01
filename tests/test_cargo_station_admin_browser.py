"""Verify the administrator's warehouse and exact strategic allocation workflow in Chromium."""
import os
import re
from contextlib import closing
from pathlib import Path
from threading import Thread
import time

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from otto_fixtures import stock
from test_cargo_intelligence import CARGO, setup
from test_staff_schedules import PASSWORD, json_ok


def test_station_inventory_and_zero_allocation_editor(tmp_path, monkeypatch):
    import app as A

    monkeypatch.setattr(A, "DB_PATH", tmp_path/"browser-station.sqlite")
    monkeypatch.setattr(A, "SETTINGS_PATH", tmp_path/"browser-station-settings.json")
    admin, _ = setup(A)
    existing = stock(A, 4, now=time.time(), weight_lbs=8000)
    with closing(A.db()) as con, con:
        con.execute("UPDATE cargo_shipments SET claimed_by='PAC0001', claimed_until=? WHERE id=?",
                    (time.time()+3600, existing[0][1]))
    server = make_server("127.0.0.1", 0, A.app, threaded=True)
    server.daemon_threads = False
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright, playwright.chromium.launch(args=["--no-sandbox"]) as chromium:
            url = f"http://127.0.0.1:{server.server_port}"
            page = chromium.new_page(base_url=url, viewport={"width":1200,"height":1000})
            page.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url) else route.abort())
            page.add_init_script("localStorage.setItem('pac-consent','1')")
            page.goto("/up")
            assert page.evaluate("""async password => (await fetch('/api/auth/login',{method:'POST',
                headers:{'Content-Type':'application/json'},body:JSON.stringify({pilot_id:'PAC0001',password})})).ok""", PASSWORD)
            page.goto("/#staff/cargostock")
            page.get_by_role("button", name="Airport overrides", exact=True).click()
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            screenshots = os.environ.get("PAC_EXPORT_SCREENSHOTS")

            def capture(locator, name):
                if screenshots:
                    path = Path(screenshots)
                    path.mkdir(parents=True, exist_ok=True)
                    locator.screenshot(path=path/name, style=".staff-menu-toggle,.staff-toolbar, header {visibility:hidden}")

            def edit():
                search = page.locator("[data-airport-search]")
                search.locator("input").fill("VHHH")
                search.locator("button").click()
                page.get_by_role("button",name="Edit selected airport").click()
                editor = page.locator("[data-export-editor]")
                if editor.get_attribute("open") is None:
                    editor.locator("summary").first.click()
                return editor

            def save(*, confirm=False):
                if confirm:
                    page.once("dialog", lambda dialog: dialog.accept())
                page.get_by_role("button",name="Save changes",exact=True).click()
                expect(status).to_contain_text("Saved.")

            def change(label, value):
                editor.get_by_label(label+" percent", exact=True).fill(value)

            status = page.locator("[data-cargo-status]")
            editor = edit()
            page.get_by_label("Physical warehouse capacity override (lb)").fill("200000")
            enabled = editor.get_by_label("Enable strategic export source")
            enabled.check()
            editor.get_by_label("Daily organic export target",exact=False).fill("75000")
            editor.get_by_label("Commercial justification", exact=True).fill("Isolated workflow")
            change("North America", "70")
            change("Europe", "20")
            change("Asia", "11")
            page.get_by_role("button",name="Add override draft",exact=True).click()
            expect(status).to_contain_text("exactly 100%")
            change("Asia", "10")
            expect(status).not_to_contain_text("exactly 100%")
            for region in ("Middle East","Africa","South America","Oceania"):
                expect(editor.get_by_label(region+" percent",exact=True)).to_have_value("0")
            expect(editor.locator("[data-export-total]")).to_contain_text("100%")
            page.get_by_role("button",name="Add override draft",exact=True).click()
            save(confirm=True)
            expected = {"NA":70,"EU":20,"ME":0,"AS":10,"AF":0,"SA":0,"OC":0}
            assert json_ok(admin.get(CARGO+"/management"))["configuration"]["overrides"]["VHHH"][
                "organic_export_distribution"] == expected

            page.reload()
            page.get_by_role("button",name="Airport overrides",exact=True).click()
            editor = edit()
            expect(editor.get_by_label("North America percent",exact=True)).to_have_value("70")
            change("North America","-1")
            number = editor.get_by_label("North America percent",exact=True)
            assert number.evaluate("(node) => node.validity.rangeUnderflow")
            change("North America","101")
            assert number.evaluate("(node) => node.validity.rangeOverflow")
            change("North America","69.99")
            expect(editor.get_by_label("North America slider",exact=True)).to_have_value("69.99")
            editor.get_by_label("Europe slider",exact=True).press("ArrowRight")
            expect(editor.get_by_label("Europe percent",exact=True)).to_have_value("20.01")
            enabled = editor.get_by_label("Enable strategic export source")
            enabled.uncheck()
            page.get_by_role("button",name="Update override draft",exact=True).click()
            save(confirm=True)
            saved = json_ok(admin.get(CARGO+"/management"))["configuration"]["overrides"]["VHHH"]
            assert not saved["organic_export_enabled"]
            assert saved["organic_export_distribution"] == expected | {"NA":69.99,"EU":20.01}

            editor = edit()
            editor.get_by_label("Distribution template").select_option(label="North American Export")
            expect(editor.get_by_label("Enable strategic export source")).not_to_be_checked()
            change("North America","0")
            page.get_by_role("button",name="Update override draft",exact=True).click()
            expect(status).to_contain_text("exactly 100%")
            page.get_by_role("button",name="Demand Explorer",exact=True).click()
            expect(status).not_to_contain_text("exactly 100%")
            page.get_by_role("button",name="Airport overrides",exact=True).click()
            editor = edit()
            editor.get_by_role("button",name="Reset source to inherited",exact=True).click()
            expect(editor.get_by_label("North America percent",exact=True)).to_have_value("0")
            page.get_by_role("button",name="Update override draft",exact=True).click()
            save()
            saved = json_ok(admin.get(CARGO+"/management"))["configuration"]["overrides"]["VHHH"]
            assert saved.get("organic_export_distribution") is None and saved["capacity_lbs"] == 200_000

            edit()
            inventory = page.locator("[data-station-tools]")
            inventory.locator("summary").click()
            expect(inventory.locator("[data-station-summary]")).to_contain_text("32,000")
            inventory.get_by_role("button",name="Clear Station Inventory",exact=True).click()
            expect(inventory.get_by_label("Include eligible native transfer cargo")).not_to_be_checked()
            with page.expect_response(lambda response: response.request.method == "POST" and response.url.endswith("/VHHH/inventory")) as preview_call:
                inventory.get_by_role("button",name="Preview clearing").click()
            assert preview_call.value.ok, preview_call.value.json()
            expect(inventory.get_by_text("Clearing preview",exact=False)).to_be_visible()
            expect(inventory.locator("[data-station-preview]")).to_contain_text("24,000")
            expect(inventory.locator("[data-station-preview]")).to_contain_text("8,000")
            capture(inventory, "station-inventory-desktop.png")
            for width in (320, 390):
                page.set_viewport_size({"width":width,"height":844})
                page.wait_for_function("(node) => node.scrollWidth <= node.clientWidth + 1",
                                       arg=inventory.element_handle(), timeout=5000)
            capture(inventory, "station-inventory-mobile.png")
            inventory.get_by_label("Administrative reason").fill("Test local withdrawal")
            page.once("dialog", lambda dialog: dialog.accept())
            inventory.get_by_role("button",name="Confirm Clear Station Inventory").click()
            expect(inventory.locator("[data-station-result]")).to_contain_text("24,000")
            inventory.locator("[data-stock-after-clear]").click()
            expect(inventory.get_by_label("Target",exact=True)).to_have_value("50")
            inventory.get_by_role("button",name="Preview stocking").click()
            expect(inventory.locator("[data-station-preview]")).to_contain_text("100,000")
            capture(inventory, "station-inventory-stock-preview.png")
            assert not errors, errors
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()


def test_cargo_operations_use_filtered_counts_and_station_actions(tmp_path, monkeypatch):
    import app as A

    monkeypatch.setattr(A, "DB_PATH", tmp_path/"operations.sqlite")
    monkeypatch.setattr(A, "SETTINGS_PATH", tmp_path/"operations-settings.json")
    setup(A)
    now = time.time()
    loads = stock(A, 23, now=now, origin="HAAB", destination="LIMC", weight_lbs=36_890)
    with closing(A.db()) as con, con:
        con.executemany("UPDATE cargo_shipments SET status='DELIVERED',updated_at=? WHERE id=?",
                        ((now-8*86400, shipment[1]) for shipment in loads[2:]))
        con.execute("INSERT INTO pilots(id,name,status,location) VALUES('PAC0002','Synthetic Observer','Active','HAAB')")
        A.company.assign(con, "PAC0002", "staff_observer")
    A.auth._set_password("PAC0002", PASSWORD)
    connectivity = A.commercial_connectivity
    monkeypatch.setattr(A, "commercial_connectivity", lambda con, now: [
        route for route in connectivity(con, now) if route["id"] == "PAC7001"])
    server = make_server("127.0.0.1", 0, A.app, threaded=True)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright, playwright.chromium.launch(args=["--no-sandbox"]) as chromium:
            url = f"http://127.0.0.1:{server.server_port}"

            def session(pilot):
                page = chromium.new_page(base_url=url)
                page.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url) else route.abort())
                page.add_init_script("localStorage.setItem('pac-consent','1')")
                page.goto("/up")
                assert page.evaluate("""async ([pilot_id,password]) => (await fetch('/api/auth/login',{method:'POST',
                    headers:{'Content-Type':'application/json'},body:JSON.stringify({pilot_id,password})})).ok""", [pilot, PASSWORD])
                page.goto("/#dashboard")
                expect(page.locator("#view-dashboard")).to_be_visible()
                page.locator("#mainNav .nav-disclosure").filter(has_text="Operations").click()
                page.get_by_role("button", name="Cargo Operations", exact=True).click()
                expect(page.locator("#view-cargo")).to_be_visible()
                return page

            page = session("PAC0001")
            station = page.get_by_label("Current station")
            actions = page.locator("#cgoInventoryActions")
            results = page.locator("#cargoResults")
            stock_station = actions.get_by_role("button", name="Stock Station", exact=True)
            expect(stock_station).to_be_disabled()
            expect(actions.get_by_role("button", name="Clear Station Inventory", exact=True)).to_be_disabled()
            station.select_option("HAAB")
            expect(station.locator("option:checked")).to_have_text("HAAB · 2")
            expect(results).to_have_text("2 shipments · 73,780 lb")
            page.get_by_role("tab", name="Shipment Tracking").click()
            page.get_by_role("tab", name="Delivered", exact=False).click()
            expect(station.locator("option:checked")).to_have_text("HAAB · no matching shipments")
            page.get_by_label("Older deliveries too").check()
            expect(station.locator("option:checked")).to_have_text("HAAB · 21")
            expect(results).to_contain_text("21 shipments")
            expect(stock_station).not_to_be_visible()

            page.get_by_role("tab", name="Freight Opportunities").click()
            expect(station.locator('option[value="VHHH"]')).to_have_count(0)
            page.get_by_label("Inventory management station").fill("VHHH")
            page.get_by_role("button", name="Select station", exact=True).click()
            expect(page.get_by_text("Managing VHHH", exact=False)).to_be_visible()
            page.get_by_label("Sort by").select_option("weight")
            expect(station).to_have_value("HAAB")
            stock_station.click()
            panel = page.locator("#cgoInventoryOperation")
            panel.get_by_label("Inventory target").select_option("pounds")
            panel.get_by_label("Target", exact=True).fill("30000")
            panel.get_by_role("button", name="Preview stocking").click()
            panel.get_by_label("Administrative reason").fill("Isolated operations stocking")
            page.once("dialog", lambda dialog: dialog.accept())
            panel.get_by_role("button", name="Confirm Stock Station", exact=True).click()
            expect(panel.get_by_text("Stocking result", exact=False)).to_be_visible()
            expect(station.locator('option[value="VHHH"]')).to_have_count(1)
            station.select_option("VHHH")
            expect(results).to_have_text(re.compile(r"^[1-9]\d* shipments?"))
            expect(station).to_have_value("VHHH")
            expect(page.get_by_label("Sort by")).to_have_value("weight")

            with closing(A.db()) as con, con:
                sid = con.execute("SELECT id FROM cargo_shipments WHERE origin='VHHH' LIMIT 1").fetchone()[0]
                con.execute("UPDATE cargo_shipments SET claimed_by='PAC0002',claimed_until=? WHERE id=?", (time.time()+3600,sid))
            page.get_by_label("Availability").select_option("all")
            actions.get_by_role("button", name="Clear Station Inventory", exact=True).click()
            panel.get_by_role("button", name="Preview clearing").click()
            expect(panel.locator("[data-station-preview]")).to_contain_text("Protected 1 AWB")
            panel.get_by_label("Administrative reason").fill("Isolated operations withdrawal")
            page.once("dialog", lambda dialog: dialog.accept())
            panel.get_by_role("button", name="Confirm Clear Station Inventory").click()
            expect(panel.get_by_text("Clearing result", exact=False)).to_be_visible()
            expect(results).to_contain_text("1 shipment ·")
            expect(page.get_by_label("Availability")).to_have_value("all")
            expect(station.locator("option:checked")).to_have_text("VHHH · 1")
            page.get_by_label("Availability").select_option("")
            expect(station.locator("option:checked")).to_have_text("VHHH · no matching shipments")
            expect(results).to_contain_text("Choose another station or change the filters")
            panel.get_by_label("Inventory category").select_option("claimed")
            expect(panel.get_by_text("VHHH → PANC")).to_be_visible()

            observer = session("PAC0002")
            observer.get_by_label("Current station").select_option("HAAB")
            expect(observer.locator("#cargoResults")).to_have_text("2 shipments · 73,780 lb")
            expect(observer.locator("#cgoInventoryActions")).not_to_be_visible()
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()
