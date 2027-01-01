"""Compare the real browser's Generate and Fetch requests for the same reviewed cargo."""
from threading import Thread
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

import app
from sim_sources import KG_TO_LB
from test_directional_board import QuietRequests
from test_sb01_weights import document
from test_soc_operations import setup
from test_staff_schedules import PASSWORD
from unittest.mock import patch


def test_generate_and_fetch_share_the_reviewed_load():
    setup(app)
    mission = dict(id="PAC9183", title="SB01 cargo", category="Express", priority="High", cargo="Regional freight",
                   aircraft=["B738F"], origin=app.airport_obj("TNCC"), destination=app.airport_obj("KMIA"),
                   payload_lbs=13870, target_block_min=120)
    external = document("KGS", "KMIA", round(13870 / KG_TO_LB))
    generated = document("LBS", "KMIA", round(13870 / KG_TO_LB))
    generated["weights"]["payload"] = generated["weights"]["cargo"] = str(13870)
    server = make_server("127.0.0.1", 0, app.app, threaded=True, request_handler=QuietRequests)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    origin = f"http://127.0.0.1:{server.server_port}"
    try:
        with (patch.dict(app.MISSIONS, {mission["id"]: mission}),
              patch.object(app, "simbrief_api_key", return_value="synthetic-test-key"),
              patch.object(app, "fetch_simbrief", return_value=external),
              patch.object(app, "fetch_simbrief_ofp_id", return_value=generated),
              sync_playwright() as playwright, playwright.chromium.launch() as browser):
            with browser.new_context(base_url=origin) as context:
                context.add_init_script("localStorage.setItem('pac-consent','1')")
                submitted = []
                def route_request(route):
                    url = urlsplit(route.request.url)
                    if route.request.url.startswith(origin):
                        route.continue_()
                    elif url.path.endswith("/ofp.loader.api.php"):
                        submitted.append(parse_qs(url.query))
                        route.fulfill(content_type="text/html", body="<script>window.close()</script>")
                    else:
                        route.abort()
                context.route("**/*", route_request)
                assert context.request.post("/api/auth/login", data=dict(pilot_id="PAC0002", password=PASSWORD)).ok
                page = context.new_page()
                page.goto("/#missions")
                page.wait_for_function("typeof selectMission === 'function' && !!S.fleet.B738F")
                page.evaluate("""mission => {
                    S.selected = mission;
                    S.aircraft = "B738F";
                    S.airframe = null;
                    renderDossier();
                }""", mission)
                page.get_by_role("tab", name="SimBrief & request", exact=False).click()
                expect(page.locator("#sbCargo")).to_contain_text("13,870 lb / 6,291 kg")
                requests = []
                results = []
                for selector in ("#sbGen", "#sbFetch"):
                    with page.expect_response(lambda response: response.url.endswith("/api/ofp/import")) as response:
                        page.locator(selector).click()
                    requests.append(response.value.request.post_data_json)
                    results.append(response.value.json())
                    assert response.value.ok, results[-1]
                    expect(page.get_by_text("OFP imported.", exact=True)).to_be_visible()
                assert submitted[0]["cargo"] == ["13.870"] and submitted[0]["units"] == ["LBS"]
                generated_request, fetched_request = requests
                assert generated_request.pop("ofp_id")
                assert generated_request == fetched_request and fetched_request["load_revision"], requests
                assert results[0]["ofp"]["payload_comparison"]["matches"]
                assert results[1]["ofp"]["payload_comparison"]["matches"]
                with patch.object(app, "fetch_simbrief", return_value=document("KGS", "KMIA", 6304)):
                    with page.expect_response(lambda response: response.url.endswith("/api/ofp/import")) as rejected:
                        page.locator("#sbFetch").click()
                    assert rejected.value.status == 409
                    message = page.get_by_role("alert").filter(has_text="Net freight")
                    expect(message).to_contain_text("required loaded payload 13,870.00 lb (6,291.33 kg)")
                    expect(message).to_contain_text("OFP payload 13,897.94 lb (6,304.00 kg)")
    finally:
        server.shutdown()
        thread.join(timeout=5)
