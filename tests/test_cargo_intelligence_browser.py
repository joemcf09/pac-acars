"""Isolated Chromium walkthrough of Staff advice and manual Otto handoff."""
from contextlib import closing
import time
from threading import Thread

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from otto_fixtures import stock
from test_cargo_intelligence import CARGO, setup, seed_advice, state
from test_staff_schedules import PASSWORD, json_ok


def test_staff_analytics_and_dispatch_handoff():
    import app as A

    admin, _ = setup(A)
    waiting = seed_advice(A)
    server = make_server("127.0.0.1", 0,A.app,threaded=True)
    thread = Thread(target=server.serve_forever,daemon=True)
    thread.start()
    try:
        with sync_playwright() as p, p.chromium.launch(args=["--no-sandbox"]) as browser:
            url = f"http://127.0.0.1:{server.server_port}"
            page = browser.new_page(base_url=url)
            page.route("**/*",lambda route: route.continue_() if route.request.url.startswith(url) else route.abort())
            page.add_init_script("localStorage.setItem('pac-consent','1')")
            errors = []
            page.on("pageerror",lambda e: errors.append(str(e)))
            page.goto("/up")
            assert page.evaluate("""async password => (await fetch('/api/auth/login',{method:'POST',headers:{'Content-Type':'application/json'},
                body:JSON.stringify({pilot_id:'PAC0001',password})})).ok""",PASSWORD)
            page.goto("/#staff/cargostock")
            page.get_by_role("button",name="Financial performance",exact=True).click()
            expect(page.get_by_role("heading",name="Warehouse inventory")).to_be_visible()
            page.get_by_label("Reporting window").select_option("1")
            expect(page.get_by_text("Historical warehouse snapshots are unavailable.",exact=False)).to_be_visible()
            page.get_by_role("button",name="Recommended adjustments",exact=True).click()
            expect(page.get_by_role("heading",name="KCVG → KCLT · Consider increasing demand")).to_be_visible()
            original = state(A)
            page.get_by_role("button",name="Projected Financial Impact",exact=True).click()
            expect(page.get_by_role("heading",name="Projected Financial Impact")).to_be_visible()
            expect(page.get_by_role("cell",name="Expected tenders",exact=True)).to_be_visible()
            after = state(A)
            assert after==original,[key for key in after if after[key]!=original[key]]
            page.get_by_role("button",name="Review Suggested Change").click()
            expect(page.get_by_label("Final destination %")).to_have_value("110")
            expect(page.get_by_text("Suggested change opened as an unsaved proposal.")).to_be_visible()
            assert json_ok(admin.get(CARGO+"/management"))["configuration"]["overrides"]=={}
            page.get_by_role("button",name="Add override draft").click()
            page.get_by_role("button",name="Save changes").click()
            expect(page.get_by_text("Saved. New demand uses these values",exact=False)).to_be_visible()
            assert json_ok(admin.get(CARGO+"/management"))["configuration"]["overrides"]["KCLT"]["dest_pct"]==110
            consolidation = stock(A, 1, now=time.time(), origin="KCVG", destination="VHHH",
                                  aircraft="B738F", weight_lbs=2700)[0]
            page.goto("/#staff/otto?tab=priorities&dep=KCVG&arr=KCLT")
            expect(page.get_by_role("button",name="Dispatch Priorities")).to_have_attribute("aria-pressed","true")
            page.get_by_label("Financial result").select_option("all")
            page.get_by_role("button",name="Find dispatch priorities").click()
            expect(page.get_by_text("KCVG → KCLT",exact=False).first).to_be_visible()
            with page.expect_response(lambda response: response.url.endswith("/api/staff/otto/dispatch")) as opened:
                page.get_by_role("button",name="Plan Flight",exact=True).first.click()
            original_quote = opened.value.json()
            assert original_quote["payload_lbs"] == 3900
            assert {row["shipment_id"] for row in original_quote["shipments"]} == {waiting[1]}
            expect(page.get_by_role("heading",name="Review release")).to_be_visible()
            expect(page.get_by_role("button",name="Confirm Otto dispatch")).to_be_visible()
            if getattr(A, "otto_cargo_consolidation", False):
                cargo_view = page.get_by_role("combobox", name="Cargo selection", exact=True)
                expect(cargo_view).to_have_value("route")
                expect(page.get_by_label(f"Select AWB {waiting[2]}")).to_be_checked()
                extra = page.get_by_label(f"Select AWB {consolidation[2]}")
                expect(extra).to_have_count(0)
                summary = page.locator("[data-release-summary]")

                def check_summary(quote):
                    def field(label, display):
                        expect(summary.get_by_text(label, exact=True).locator("..")).to_contain_text(display)

                    expect(summary).to_contain_text("Current release review")
                    field("Selected AWBs", str(len(quote["shipments"])))
                    field("Selected weight", f"{quote['payload_lbs']:,.0f} lb")
                    field("Maximum allowable payload", f"{quote['room_lbs']:,.0f} lb")
                    field("Freight revenue", f"${quote['revenue']:,.0f}")
                    field("Operating expenses", f"${quote['cost']:,.0f}")
                    contribution = quote["revenue"] - quote["cost"]
                    field("Contribution", ("-" if contribution < 0 else "") + f"${abs(contribution):,.0f}")

                check_summary(original_quote)
                cargo_view.select_option("all")
                expect(extra).not_to_be_checked()
                extra.check()
                expect(summary).to_contain_text("6,600 lb")
                expect(summary).to_contain_text("Inputs changed. Review the release again.")
                expect(page.get_by_role("button",name="Confirm Otto dispatch")).to_have_count(0)

                with page.expect_response(lambda response: response.url.endswith("/api/staff/otto/dispatch")) as revised:
                    page.get_by_role("button",name="Review release",exact=True).click()
                revised_quote = revised.value.json()
                assert revised_quote["payload_lbs"] == 6600
                assert {row["shipment_id"] for row in revised_quote["shipments"]} == {waiting[1], consolidation[1]}
                check_summary(revised_quote)
                expect(page.get_by_role("button",name="Confirm Otto dispatch")).to_be_enabled()
            assert not errors,errors
            with closing(A.db()) as con:
                assert con.execute("SELECT COUNT(*) FROM otto_flights").fetchone()[0]==0
                assert con.execute("""SELECT COUNT(*) FROM cargo_shipments
                    WHERE id IN (?,?) AND reserved_booking_key IS NOT NULL""", (waiting[1], consolidation[1])).fetchone()[0] == 0
    finally:
        server.shutdown()
        thread.join(timeout=5)


def test_strategic_export_staff_workflow():
    import app as A
    import os
    from pathlib import Path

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
            editor.get_by_label("North America percent", exact=True).fill("85")
            editor.get_by_label("Europe percent", exact=True).fill("10")
            editor.get_by_label("Middle East percent", exact=True).fill("6")
            editor.get_by_label("Asia percent", exact=True).fill("0")
            editor.get_by_label("South America percent", exact=True).fill("0")
            editor.get_by_label("Africa percent", exact=True).fill("0")
            editor.get_by_label("Oceania percent", exact=True).fill("0")
            page.get_by_label("Reason or commercial justification").fill("Isolated Pacific trial")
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
            page.get_by_role("button", name="Save changes").click()
            expect(page.locator("[data-cargo-status]")).to_contain_text("Saved.")
            strategy = json_ok(admin.get(CARGO+"/management"))["configuration"]["overrides"]["VHHH"]
            assert strategy["organic_export_enabled"] and strategy["organic_export_lbs_day"] == 75_000
            assert strategy["organic_export_distribution"]["NA"] == 85
            assert not errors, errors
    finally:
        server.shutdown()
        thread.join(timeout=5)
