"""Exercise the Heritage type and modern tail controls through SimBrief and booking in Chromium."""
from threading import Thread
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import TimeoutError as BrowserTimeout, expect, sync_playwright
from werkzeug.serving import make_server

import app
from sb01_heritage_fixtures import configure_heritage, heritage_ofps
from test_directional_board import QuietRequests
from test_soc_operations import setup
from test_staff_schedules import PASSWORD


def test_generate_fetch_and_book_each_heritage_substitution(monkeypatch):
    staff, *_ = setup(app, enforce_airframes=True)
    mission, cases = configure_heritage(app, staff, monkeypatch)
    monkeypatch.setattr(app, "simbrief_api_key", lambda: "synthetic-test-key")
    documents = {}
    monkeypatch.setattr(app, "fetch_simbrief_ofp_id", lambda _: documents["generated"])
    monkeypatch.setattr(app, "fetch_simbrief", lambda _: documents["latest"])
    server = make_server("127.0.0.1", 0, app.app, threaded=True, request_handler=QuietRequests)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    origin = f"http://127.0.0.1:{server.server_port}"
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

    def import_from(page, selector, case):
        try:
            with page.expect_response(lambda response: response.url.endswith("/api/ofp/import")) as response:
                page.locator(selector).click()
        except BrowserTimeout as exc:
            raise AssertionError(f"{case} could not import OFP via {selector}: {exc}") from exc
        assert response.value.ok, response.value.json()
        result = response.value.json()
        page.wait_for_function("""result => S.ofp?.request_id === result.ofp.request_id &&
            S.ofpErrors?.length === result.errors.length && !S.sbGen""", arg=result)
        return result, response.value.request.post_data_json

    try:
        with sync_playwright() as playwright, playwright.chromium.launch() as browser:
            for classic, modern, reg in cases:
                case = f"{classic} on {modern} ({reg})"
                with browser.new_context(base_url=origin) as context:
                    context.add_init_script("localStorage.setItem('pac-consent','1')")
                    context.route("**/*", route_request)
                    assert context.request.post("/api/auth/login", data=dict(pilot_id="PAC0002", password=PASSWORD)).ok
                    page = context.new_page()
                    page.goto("/#missions")
                    page.wait_for_function("typeof selectMission === 'function' && !!S.fleet.R722F && !!S.airframes?.length && !!S.me")
                    page.evaluate("""fixture => {
                        S.selected = fixture.mission;
                        S.aircraft = fixture.modern;
                        S.airframe = null;
                        renderDossier();
                    }""", dict(mission=mission, modern=modern))
                    page.locator(f'label:has(input[name="ac"][value="{classic}"])').click()
                    tail = f'label:has(input[name="af"][value="{reg}"])'
                    page.locator(tail).click()
                    expect(page.locator(f'input[name="af"][value="{reg}"]')).to_be_checked()
                    with page.expect_response(lambda response: response.url.endswith("/api/plan/loadsheet")) as response:
                        page.get_by_role("tab", name="SimBrief & request", exact=False).click()
                    sheet = response.value.json()
                    assert sheet["aircraft"] == classic and sheet["tail"] == reg
                    await_sheet = page.locator("#sbCargo").get_by_text("Required loaded payload", exact=False)
                    expect(await_sheet).to_be_visible()
                    payload = sheet["loadsheet"]["payload"]
                    documents["generated"], documents["latest"] = heritage_ofps(app, mission, classic, reg, payload)
                    config = app.FLEET[classic]
                    expected = (config.get("simbrief_airframe_xp") if config["sim"] == "X-Plane" else None)
                    expected = expected or config.get("simbrief_airframe") or config["simbrief_type"]

                    generated, generation = import_from(page, "#sbGen", case)
                    assert submitted[-1]["type"] == [expected] and submitted[-1]["reg"] == [reg]
                    assert generation["aircraft"] == classic and generation["airframe"] == reg
                    assert generation["sim"] == config["sim"]
                    assert not generated["errors"] and generated["ofp"]["source_units"] == "lbs"
                    fetched, fetch = import_from(page, "#sbFetch", case)
                    assert fetch["aircraft"] == classic and fetch["airframe"] == reg and fetch["load_revision"]
                    assert not fetched["errors"] and fetched["ofp"]["source_units"] == "kgs"
                    assert abs(fetched["ofp"]["zfw_lbs"] - generated["ofp"]["zfw_lbs"]) <= 1

                    latest = documents["latest"]
                    documents["latest"], _ = heritage_ofps(app, mission, modern, reg, payload)
                    documents["latest"]["params"]["request_id"] += "-wrong-type"
                    wrong, _ = import_from(page, "#sbFetch", case)
                    assert wrong["aircraft"] == classic and wrong["errors"]
                    expect(page.get_by_text("Generate a new OFP using", exact=False).first).to_be_visible()
                    expect(page.locator("#request")).to_be_disabled()

                    documents["latest"] = latest
                    accepted, _ = import_from(page, "#sbFetch", case)
                    assert not accepted["errors"]
                    try:
                        with page.expect_response(lambda response: response.url.endswith("/api/booking")
                                                  and response.request.method == "POST") as booked:
                            page.locator("#request").click()
                    except BrowserTimeout as exc:
                        raise AssertionError(f"{case} could not request its reviewed flight: {exc}") from exc
                    assert booked.value.ok, booked.value.json()
                    booking = booked.value.json()
                    assert booking["aircraft"] == classic and booking["airframe"] == reg
                    assert booking["heritage"]["tail_type"] == modern
                    assert context.request.delete("/api/booking").ok
    finally:
        server.shutdown()
        thread.join(timeout=5)
