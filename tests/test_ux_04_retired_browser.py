"""Verify both Live Map projections, summaries, airport details and fit bounds."""
from threading import Thread

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from test_ux_04_retired_fleet import seed_retirement
from ux_04_fixtures import PASSWORD, fixtures


def test_retired_parked_aircraft_browser():
    import app as A

    accounts = fixtures(A)
    seed_retirement(A)
    with A.db() as con:
        con.execute("UPDATE airframes SET status='Retired' WHERE type='B738F' AND reg NOT LIKE 'UX-%'")
    server = make_server("127.0.0.1", 0, A.app, threaded=True)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        with sync_playwright() as playwright, playwright.chromium.launch(args=["--enable-unsafe-swiftshader"]) as browser:
            with browser.new_context(base_url=base, viewport={"width": 1440, "height": 900}) as context:
                context.add_init_script("localStorage.setItem('pac-consent','1');localStorage.setItem('pac.liveView','flat')")
                context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(base) else route.abort())
                assert context.request.post("/api/auth/login", data={"pilot_id":accounts["pilot"], "password":PASSWORD}).ok
                page = context.new_page()
                page.goto("/#live")
                page.wait_for_function("S.live?.parkedAt && !S.live.parkedBusy")
                # This type isolates the exact mixed station totals and keeps KVCV a retired-only station.
                page.locator("#pmType").select_option("B738F")
                parked = page.locator("#pmStations")
                cvg = parked.get_by_role("button", name="KCVG · 2", exact=True)
                expect(cvg).to_be_visible()
                expect(parked.get_by_role("button", name="PANC · 1", exact=True)).to_be_visible()
                expect(parked.locator('[data-parked-station="KVCV"]')).to_have_count(0)
                expect(page.locator("#pmStatus")).to_contain_text("3 aircraft at 2 airports")
                expect(page.locator("#liveMap .pm-marker")).to_have_count(2)
                expected_points = page.evaluate("['KCVG','PANC'].map(code => {const a=S.live.airportCache[code]; return [a.lat,a.lon]})")
                page.evaluate("""() => {
                    const map = S.live.base.map, original = map.fitBounds.bind(map);
                    map.fitBounds = (points, options) => { window.fitPoints = points; return original(points, options); };
                }""")
                page.get_by_role("button", name="Fit parked fleet").click()
                # The wrapped map fits the shortest circular longitude interval,
                # not the original list of canonical airport coordinates.
                bounds = page.evaluate("window.fitPoints")
                assert bounds[0][0] == min(p[0] for p in expected_points)
                assert bounds[1][0] == max(p[0] for p in expected_points)
                assert abs(bounds[1][1] - bounds[0][1] - abs(expected_points[0][1] - expected_points[1][1])) < 1e-6

                cvg.click()
                dialog = page.locator("#pmDialog")
                expect(dialog.get_by_role("heading", name="UX-737B", exact=False)).to_be_visible()
                expect(dialog.get_by_role("heading", name="UX-CVG-MX", exact=False)).to_be_visible()
                expect(dialog.get_by_text("UX-CVG-OLD", exact=False)).to_have_count(0)
                dialog.get_by_role("button", name="Close").click()
                page.get_by_label("Available only").check()
                expect(parked.get_by_role("button", name="KCVG · 1", exact=True)).to_be_visible()
                expect(page.locator("#pmStatus")).to_contain_text("2 aircraft at 2 airports")
                expect(parked.locator('[data-parked-station="KVCV"]')).to_have_count(0)
                page.get_by_role("button", name="Globe", exact=True).click()
                expect(page.locator("#liveGlobe .globe-pm")).to_have_count(2, timeout=20000)
                expect(page.locator('#liveGlobe .globe-pm[title="KCVG · 1 aircraft"]')).to_have_count(1)
                expect(page.locator('#liveGlobe .globe-pm[title^="KVCV"]')).to_have_count(0)
                page.get_by_label("Available only").uncheck()
                expect(page.locator('#liveGlobe .globe-pm[title="KCVG · 2 aircraft"]')).to_have_count(1)
                page.locator("#pmType").select_option("")
                parked.locator('[data-parked-station="KCVG"]').click()
                expect(dialog.get_by_role("heading", name="UX-CVG-HERITAGE", exact=False)).to_be_visible()
                expect(dialog.get_by_text("UX-CVG-OLD", exact=False)).to_have_count(0)
    finally:
        server.shutdown()
        thread.join()
