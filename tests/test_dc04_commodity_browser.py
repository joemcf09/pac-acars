"""Exercise the retained commodity report in the existing Staff workspace."""
from contextlib import closing
import random
from threading import Thread
import time

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from test_staff_schedules import PASSWORD


def test_commodity_performance_and_reference():
    import app as A
    import cargo_orders

    client = A.app.test_client()
    assert client.post("/api/auth/setup", json={"password": PASSWORD}).status_code == 200
    assert client.post("/api/settings", json={"calibrated_commercial_tariffs": True}).status_code == 403
    features = client.get("/api/staff/features").get_json()
    assert all(not feature["effective"] for feature in features["features"]
               if feature["id"] in {"calibrated_commercial_tariffs","calibrated_commodity_mix"})
    route = dict(next(r for r in A.ROUTES.values() if r["origin"]["icao"] == "VHHH"),
                 origin={"icao":"VHHH"},destination={"icao":"KLAX"},aircraft=["B77F"],
                 cargo="Consumer electronics",payload_lbs=30_000)
    with closing(A.db()) as con, con:
        assert cargo_orders.make_order(con,route,A.FLEET,{"id":"PAC-OPS","name":"PAC Operations"},random.Random(747),
                                      time.time()-60,admission=lambda *_: True,target_weight=3000,
                                      commodity_mix=True,revised_tariff=True)
    server = make_server("127.0.0.1",0,A.app,threaded=True)
    Thread(target=server.serve_forever,daemon=True).start()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            url = f"http://127.0.0.1:{server.server_port}"
            context = browser.new_context(base_url=url,viewport={"width":390,"height":860})
            context.route("**/*",lambda r:r.continue_() if r.request.url.startswith(url) else r.abort())
            context.add_init_script("localStorage.setItem('pac-consent','1')")
            assert context.request.post("/api/auth/login",data={"pilot_id":"PAC0001","password":PASSWORD}).ok
            page = context.new_page()
            page.goto("/#staff/cargostock")
            page.get_by_role("button",name="Financial performance",exact=True).click()
            expect(page.get_by_text("Commodity performance",exact=True)).to_be_visible()
            expect(page.get_by_role("heading",name="Realized freight yields and market benchmarks")).to_be_visible()
            page.get_by_text("Lane profitability and commercial coverage",exact=True).click()
            expect(page.get_by_text("No scheduled flight observations in this period.",exact=True)).to_be_visible()
            page.get_by_text("Commodity catalogue and calibration sources",exact=True).click()
            expect(page.get_by_role("cell",name="Consumer electronics",exact=True)).to_be_visible()
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 2")
            page.get_by_label("Filter to airport ICAO").fill("LIMC")
            page.get_by_role("button",name="Refresh report").click()
            expect(page.get_by_text("Commodity performance",exact=True)).to_be_visible()
            assert not page.get_by_role("row",name="technology",exact=False).first.is_visible()
            browser.close()
    finally:
        server.shutdown()
