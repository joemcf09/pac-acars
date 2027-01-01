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
                summary = page.get_by_role("region", name="Load summary")
                details = page.locator("[data-flight-planning]")

                def check_summary(quote):
                    def field(label, display):
                        expect(details.get_by_text(label, exact=True).locator("..")).to_contain_text(display)

                    expect(details).to_contain_text("Current release review")
                    expect(summary.locator("[data-load-figure=awbs]")).to_have_text(str(len(quote["shipments"])))
                    expect(summary.locator("[data-load-figure=net]")).to_have_text(f"{quote['payload_lbs']:,.0f} lb")
                    expect(summary.locator("[data-load-figure=maximum]")).to_have_text(f"{quote['room_lbs']:,.0f} lb")
                    expect(details).to_have_js_property("open", True)
                    finance = quote["finance"]
                    assert finance["basis"] == "legacy" and finance["recognized_revenue"] == quote["revenue"]
                    field("Known freight revenue · incomplete" if finance["incomplete"] else "Estimated freight revenue",
                          f"${quote['revenue']:,.0f}")
                    field("Recorded expenses · legacy basis", f"${quote['cost']:,.0f}")
                    assert finance["direct_expenses"] == quote["cost"] - quote["costs"].get("ownership", 0)
                    field("Direct operating expenses", f"${finance['direct_expenses']:,.0f}")
                    contribution = quote["revenue"] - quote["cost"]
                    field("Contribution on recorded basis", "Unavailable" if finance["incomplete"] else
                          ("-" if contribution < 0 else "") + f"${abs(contribution):,.0f}")

                details.locator("summary").first.click()
                check_summary(original_quote)
                cargo_view.select_option("all")
                expect(extra).not_to_be_checked()
                extra.check()
                expect(summary).to_contain_text("6,600 lb")
                expect(details).to_contain_text("Inputs changed. Review the release again.")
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
