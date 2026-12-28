"""Render the live dispatch estimate in Chromium with a stocked native AWB."""
import os
from pathlib import Path
import random
import shutil
import sys
import tempfile
from threading import Thread
import time

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def run(data):
    os.environ["PAC_DATA_DIR"] = str(data)
    shutil.copyfile(ROOT / "data/runways.json", data / "runways.json")
    import app as A
    import cargo_orders

    route = A.ROUTES["PAC1022"]
    with A.db() as con:
        awbs = cargo_orders.make_order(con, route, A.FLEET, {"name": "Synthetic"},
                                       random.Random(40), time.time(),
                                       season={"id": "test", "name": "Synthetic", "cargo": route["cargo"]})
        sid = con.execute("SELECT id FROM cargo_shipments WHERE awb=?", (awbs[0],)).fetchone()[0]
    server = make_server("127.0.0.1", 0, A.app, threaded=True)
    Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}"
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            session = browser.new_context(base_url=url)
            session.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url) else route.abort())
            assert session.request.post("/api/auth/setup", data={"password": "Synthetic-cargo-browser-01"}).ok
            assert session.request.post("/api/settings", data={"volumetric_loading": True, "cargo_orders_enabled": False}).ok
            page = session.new_page()
            page.add_init_script("localStorage.setItem('pac-consent','1')")
            page.goto("/#missions")
            page.wait_for_function("() => typeof econBox === 'function'")
            results = page.evaluate("""async ({id}) => {
                const result = await fetch("/api/economics/estimate", {
                    method: "POST", headers: {"Content-Type": "application/json"},
                    body: JSON.stringify({mission_id: "PAC1022", aircraft: "B738F", cargo_transfer_ids: [id]})
                });
                const estimate = await result.json();
                if (!result.ok) throw Error(estimate.error);
                const panel = document.createElement("section");
                panel.id = "cargo-finance-test";
                panel.innerHTML = econBox(estimate);
                document.querySelector("main").prepend(panel);
                return estimate.cargo_revenue.items;
            }""", {"id": sid})
            assert any(row["shipment_id"] == sid and row["amount_cents"] > 0 for row in results)
            expect(page.locator("#cargo-finance-test [data-cargo-revenue]")).to_contain_text(
                "Estimated AWB revenue for this sector")
            awaitable = """async id => {
                const box = document.createElement("section");
                box.id = "commercial-review-test";
                document.querySelector("main").prepend(box);
                await openCargoCommercial(box, {id});
            }"""
            page.evaluate(awaitable, sid)
            review = page.locator("#commercial-review-test")
            expect(review).to_contain_text("Unpaid")
            review.get_by_label("Verified disposition").select_option("approved_charge")
            review.get_by_label("Verified remaining charge (USD)").fill("268.95")
            review.get_by_label("Commercial evidence reference").fill("Synthetic commercial record 018")
            review.get_by_label("Reason for the decision").fill("The original invoice verifies the fee")
            review.get_by_role("button", name="Preview decision").click()
            expect(review.get_by_text("Review the proposed decision")).to_be_visible()
            assert session.request.get(f"/api/staff/cargo-commercial/{sid}").json()["review"] is None
            review.get_by_role("button", name="Approve decision").click()
            expect(review).to_contain_text("Effective decision")
            assert session.request.get(f"/api/staff/cargo-commercial/{sid}").json()["review"]["eligible_cents"] == 26_895
            review.get_by_label("Verified disposition").select_option("no_charge")
            review.get_by_label("Commercial evidence reference").fill("Synthetic carrier waiver 019")
            review.get_by_label("Reason for the decision").fill("The carrier waived the charge")
            review.get_by_role("button", name="Preview decision").click()
            expect(review.locator("[data-commercial-comparison]")).to_contain_text("Synthetic commercial record 018")
            review.get_by_role("button", name="Approve decision").click()
            expect(review.locator("p").filter(has_text="Effective decision")).to_contain_text("Synthetic carrier waiver 019")
            saved = session.request.get(f"/api/staff/cargo-commercial/{sid}").json()
            assert [item["disposition"] for item in saved["review_history"]] == ["approved_charge", "no_charge"]
            assert browser.new_context(base_url=url).request.get(
                f"/api/staff/cargo-commercial/{sid}").status in (401, 403)
            browser.close()
    finally:
        server.shutdown()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="pac-cargo-revenue-browser-") as directory:
        run(Path(directory))
