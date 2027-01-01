"""The reported MD-11 load has a neutral, collapsed and paginated advisory."""
from copy import deepcopy
import os
from pathlib import Path
import sys
from threading import Thread
import time
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from otto_fixtures import stock
from ux_04_fixtures import PASSWORD, fixtures


def test_md11_routing_advisory():
    baseline = os.environ.get("PAC_UX04_ADVISORY_BASELINE")
    if baseline:
        sys.path.insert(0, baseline)
    import app as A

    accounts = fixtures(A)
    route = dict(deepcopy(A.ROUTES["PAC1022"]), id="PAC8240", title="Cincinnati to Cleveland",
                 destination=A.airport_obj("KCLE"), aircraft=["MD11F"], distance_nm=190, target_block_min=60)
    A.ROUTES[route["id"]] = route
    now = time.time()
    _, eligible, awb = stock(A, 1, now=now, origin="KCVG", destination="KCLE", aircraft="MD11F", weight_lbs=625)[0]
    stock(A, 18, now=now, origin="KCVG", destination="YSSY", aircraft="MD11F", weight_lbs=14000)
    stock(A, 1, now=now, origin="KCVG", destination="RJAA", aircraft="MD11F", weight_lbs=14640)
    server = make_server("127.0.0.1", 0, A.app, threaded=True)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    evidence = os.environ.get("PAC_UX04_ADVISORY_EVIDENCE")
    folder = Path(evidence) if evidence else None
    if folder:
        folder.mkdir(parents=True, exist_ok=True)

    def capture(page, name):
        if folder:
            page.screenshot(path=folder / f"{name}.jpg", type="jpeg", quality=82, animations="disabled")

    try:
        with patch.object(A.weather, "metars", return_value={}), sync_playwright() as playwright, playwright.chromium.launch() as browser:
            with browser.new_context(base_url=base, viewport={"width":1440,"height":900}) as context:
                context.add_init_script("localStorage.setItem('pac-consent','1');localStorage.setItem('pac-theme','light')")
                context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(base) else route.abort())
                assert context.request.post("/api/auth/login", data={"pilot_id":accounts["site"],"password":PASSWORD}).ok
                assert context.request.post("/api/settings", data={"enforce_ranks":False, "enforce_airframes":False,
                    "enforce_pilot_location":False, "cargo_orders_enabled":False}).ok
                payload = dict(mission_id=route["id"], aircraft="MD11F")
                api = context.request.post("/api/plan/loadsheet", data=payload)
                assert api.ok, api.text()
                release = api.json()
                excluded = release["cargo_manifest_exclusions"]
                assert len(excluded) == 19 and sum(row["gross_weight_lbs"] for row in excluded) == 266640
                assert sum(row["gross_weight_lbs"] for row in release["transfer_options"]) == 625
                assert release["transfer_options"][0]["id"] == eligible

                page = context.new_page()
                page.goto("/#missions")
                page.get_by_role("tab", name="Schedule Network").click()
                page.locator("#boardSearch").fill(route["id"])
                page.locator('#manifest [data-id="PAC8240"]').click()
                dossier = page.locator("#dossier")
                dossier.locator('input[name="ac"][value="MD11F"]').check()
                dossier.get_by_role("tab", name="Load sheet", exact=False).click()
                advisory = dossier.locator("details").filter(has_text="266,640 lb").first if baseline else dossier.locator("[data-excluded-freight]")
                expect(advisory).to_be_visible()
                expect(advisory.locator("summary")).to_contain_text("19 AWBs" if baseline else "19 excluded AWBs")
                expect(advisory).not_to_have_attribute("open", "")
                eligible_row = dossier.get_by_text(awb, exact=True)
                expect(eligible_row).to_be_visible()
                expect(eligible_row.locator("..")).to_contain_text("625 lb")
                advisory.evaluate("node => node.scrollIntoView({block:'center'})")
                capture(page, "routing-advisory-collapsed")
                advisory.locator("summary").click()
                if not baseline:
                    expect(advisory.get_by_role("table")).to_be_visible()
                    assert advisory.get_attribute("class") == "cargo-exclusions"
                    expect(advisory.locator("tbody:visible tr")).to_have_count(10)
                    expect(advisory.get_by_role("columnheader", name="Commodity")).to_be_visible()
                    expect(advisory.get_by_role("columnheader", name="Exclusion reason")).to_be_visible()
                    advisory.get_by_role("button", name="Next excluded AWBs").click()
                    expect(advisory.locator("tbody:visible tr")).to_have_count(9)
                    expect(advisory.get_by_text("Page 2 of 2")).to_be_visible()
                    assert advisory.locator(".cargo-excluded-table").evaluate("(el) => el.scrollHeight <= el.clientHeight + 1")
                capture(page, "routing-advisory-expanded")
                if not baseline:
                    options = context.request.get("/api/staff/otto/options?network=legacy&source_id=PAC8240&cargo_scope=all_available")
                    assert options.ok, options.text()
                    items = options.json()
                    assert len(items["cargo_manifest_exclusions"]) == 19
                    assert len(items["cargo"]) == 20
                    page.goto("/#staff/otto?tab=dispatch")
                    page.get_by_role("combobox", name="Origin airport", exact=True).fill("KCVG")
                    page.get_by_role("option").filter(has_text="KCVG —").click()
                    flight_sort = page.locator('[data-routes] [data-sort="flight"]')
                    flight_sort.click()
                    expect(flight_sort.locator("..")).to_have_attribute("aria-sort", "ascending")
                    flight_sort.click()
                    expect(flight_sort.locator("..")).to_have_attribute("aria-sort", "descending")
                    page.get_by_role("row").filter(has_text="PAC8240").get_by_role("button", name="Plan Flight").click()
                    ottos = page.locator("#staffBody [data-cargo-exclusions] [data-excluded-freight]")
                    expect(ottos.locator("summary")).to_contain_text("19 excluded AWBs · 266,640 lb")
                    expect(ottos).not_to_have_attribute("open", "")
                    page.locator("#staffBody [data-cargo-view]").select_option("all")
                    expect(ottos).to_have_count(0)
    finally:
        server.shutdown()
        thread.join()
