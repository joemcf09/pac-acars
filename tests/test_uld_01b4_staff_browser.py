"""Geometry checks over the live Staff registry with an isolated local service."""
from contextlib import closing
import json
import os
from pathlib import Path
from threading import Thread
import time

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from otto_fixtures import policy, stock
from staff_navigation import open_staff_page, staff_page_link
from test_staff_schedules import PASSWORD
from test_otto_loadsheet import enable_unified_cargo

VIEWPORTS = ((2560, 1440), (1920, 1080), (1440, 900), (1280, 720), (1024, 768), (768, 1024), (390, 844))
RESPONSIVE_PAGES = {"otto", "site", "schedules", "finance", "features", "shopadmin", "airframes", "cargostock"}
GEOMETRY = """() => {
  const rect = selector => document.querySelector(selector).getBoundingClientRect();
  const position = () => ({breadcrumb:rect('.staff-breadcrumb').top, heading:rect('.staff-heading h1').top,
    workspace:rect('.staff-workspace').top, body:rect('#staffBody').top,
    overflow:document.documentElement.scrollWidth-innerWidth});
  window.scrollTo(0, 0);
  const toggle = document.querySelector('.staff-menu-toggle');
  const before = position();
  toggle.click();
  const after = position();
  toggle.click();
  return {...after, heading_delta:after.heading-before.heading, breadcrumb_delta:after.breadcrumb-before.breadcrumb};
}"""


def measure(page):
    page.wait_for_function("document.querySelector('.staff-workspace').dataset.mobile === String(innerWidth <= 840)")
    return page.evaluate(GEOMETRY)


def geometry_ok(result):
    return (abs(result["heading_delta"]) < 2 and abs(result["breadcrumb_delta"]) < 2 and
            result["workspace"] <= result["breadcrumb"] <= result["heading"] <= result["body"])


def run():
    import app

    client = app.app.test_client()
    assert client.post("/api/auth/setup", json={"password": PASSWORD}).status_code == 200
    enable_unified_cargo(client)
    policy(client, True, 4)
    stock(app, 1, now=time.time(), origin="PHNL", destination="KLAX", aircraft="B77F")
    stock(app, 1, now=time.time(), origin="PANC", destination="KORD", aircraft="B77F")
    stock(app, 1, now=time.time(), origin="PANC", destination="KORD", aircraft="B752F")

    with closing(app.db()) as con:
        before = con.execute("SELECT COUNT(*), COUNT(reserved_booking_key) FROM cargo_shipments").fetchone()
    server = make_server("127.0.0.1", 0, app.app, threaded=True)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}"
    evidence = os.environ.get("PAC_ULD01B4_EVIDENCE")
    records = []
    try:
        with sync_playwright() as p, p.chromium.launch() as browser:
            with browser.new_context(base_url=url, viewport={"width":1440, "height":900}) as context:
                context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url) else route.abort())
                context.add_init_script("localStorage.setItem('pac-consent','1')")
                assert context.request.post("/api/auth/login", data={"pilot_id":"PAC0001", "password":PASSWORD}).ok
                page = context.new_page()
                page.goto("/#staff/otto")
                expect(page.get_by_role("heading", name="Otto Operations")).to_be_visible(timeout=20000)
                registry = page.evaluate("""() => staffWorkspaceEntries().map(e => ({
                    id:e.id, section:STAFF_GROUPS[e.group], page:e.label, route:e.target ? '#'+e.target : staffLocation(e.id),
                    accessible:e.visible(), external:!!e.target
                }))""")
                for entry in registry:
                    if not entry["accessible"] or entry["external"]:
                        records.append({**entry, "role":"owner", "functional":"not exercised",
                                        "limitation":"Role-scoped standalone workspace" if entry["external"] else "Feature or role unavailable"})
                        continue
                    page.evaluate("(route) => {location.hash = route}", entry["route"])
                    expect(page.locator(".staff-breadcrumb [aria-current=page]")).to_have_text(entry["page"])
                    expect(page.locator(".staff-heading h1")).to_be_visible(timeout=20000)
                    full_viewports = entry["id"] in RESPONSIVE_PAGES
                    for design in (("loadsheet", "classic") if full_viewports else ("loadsheet",)):
                        page.evaluate("(design) => document.documentElement.dataset.design = design", design)
                        for width, height in (VIEWPORTS if full_viewports else ((1440, 900),)):
                            page.set_viewport_size({"width":width, "height":height})
                            result = measure(page)
                            records.append({**entry, "role":"owner", "design":design, "viewport":[width,height],
                                            "correction":"Shared desktop row sizing and compact navigation",
                                            "functional":"registry navigation verified",
                                            "alignment":"pass" if geometry_ok(result) else "fail",
                                            "overflow_px":result["overflow"], "geometry":result})
                page.set_viewport_size({"width":1440, "height":900})
                page.evaluate("document.documentElement.dataset.design = 'loadsheet'")
                page.evaluate("location.hash = '#staff/otto'")
                expect(page.get_by_role("heading", name="Otto Operations")).to_be_visible()
                expect(page.locator("[data-operational-table]")).to_be_visible()
                page.set_viewport_size({"width":390, "height":844})
                layout = page.locator(".staff-workspace")
                navigation = page.locator("#staffNav")
                toggle = page.get_by_role("button", name="Staff navigation")
                expect(layout).to_have_attribute("data-mobile", "true")
                for destination in ("otto", "cargostock", "airframes", "flightops"):
                    open_staff_page(page, destination)
                    expect(navigation).to_be_hidden()
                    current_page = staff_page_link(page, destination)
                    current_page.press("Enter")
                    expect(navigation).to_be_hidden()
                    expect(layout.locator(".staff-heading h1")).to_be_focused()
                toggle.click()
                expect(navigation).to_be_visible()
                toggle.press("Escape")
                expect(navigation).to_be_hidden()
                expect(toggle).to_be_focused()
                toggle.click()
                page.set_viewport_size({"width":1440, "height":900})
                expect(layout).to_have_attribute("data-mobile", "false")
                expect(navigation).to_be_visible()
                open_staff_page(page, "otto")
                expect(page.locator("[data-operational-table]")).to_be_visible()
                for count in (0, 1, 3, 60):
                    page.evaluate("""count => {
                      const work = document.querySelector('[data-work]');
                      work.querySelector('[data-geometry-fixture]')?.remove();
                      const fixture = document.createElement('table');
                      fixture.dataset.geometryFixture = '';
                      for (let i=0;i<count;i++) fixture.insertRow().insertCell().textContent = 'Synthetic operation';
                      work.append(fixture);
                    }""", count)
                    assert geometry_ok(measure(page)), count
                page.get_by_role("button", name="Dispatch Flight").click()
                station = page.get_by_role("combobox", name="Origin airport")
                station.fill("PHNL")
                search = "/api/staff/otto/schedules?"
                requests = []
                page.on("request", lambda r: requests.append(r.url) if search in r.url else None)
                timing = {}
                start = time.perf_counter()
                page.get_by_role("option").filter(has_text="PHNL —").click()
                board = page.get_by_role("region", name="Scheduled flight results")
                expect(board.locator('[aria-sort="descending"]')).to_contain_text("Route-compatible")
                assert len(requests) == 1
                timing["PHNL initial"] = (time.perf_counter() - start) * 1000
                timing["PHNL after response"] = page.evaluate("""() => {
                    const response = performance.getEntriesByType('resource')
                      .findLast(r => r.name.includes('/api/staff/otto/schedules?'));
                    return response ? performance.now() - response.responseEnd : null;
                }""")
                start = time.perf_counter()
                board.get_by_role("button", name="Flight", exact=True).click()
                expect(board.locator('[aria-sort="ascending"]')).to_contain_text("Flight")
                timing["PHNL cached sort"] = (time.perf_counter() - start) * 1000
                assert len(requests) == 1
                if evidence:
                    page.screenshot(path=str(Path(evidence) / "otto-opportunities-phnl.png"))
                first_route = board.locator("tbody tr").first
                flight = first_route.locator("td").first.inner_text()
                action = first_route.get_by_role("button", name="Plan Flight")
                with page.expect_response(lambda response: "/options?" in response.url and "source_id" in response.url) as planning:
                    action.click()
                assert planning.value.json()["flight"] == flight
                start = time.perf_counter()
                page.get_by_role("button", name="Back to scheduled flights").click()
                expect(board.locator('[aria-sort="ascending"]')).to_contain_text("Flight")
                timing["PHNL return"] = (time.perf_counter() - start) * 1000
                assert len(requests) == 1
                page.get_by_role("button", name="Refresh opportunities").click()
                expect(board.locator('[aria-sort="ascending"]')).to_contain_text("Flight")
                assert len(requests) == 2
                page.get_by_role("combobox", name="Origin airport").fill("PANC")
                page.get_by_role("option").filter(has_text="PANC —").click()
                expect(page.locator("[data-route-status]")).to_contain_text("matching flights from PANC")
                assert len(requests) == 3
                page.get_by_label("Results per page").select_option("10")
                first_page = board.locator("tbody tr").all_text_contents()
                start = time.perf_counter()
                page.get_by_role("button", name="Next", exact=True).click()
                expect(page.locator(".staff-table-pages")).to_contain_text("Page 2")
                assert board.locator("tbody tr").all_text_contents() != first_page
                assert len(requests) == 3
                timing["PANC cached page"] = (time.perf_counter() - start) * 1000
                if evidence:
                    Path(evidence, "opportunities-browser.json").write_text(json.dumps(
                        {phase:round(ms, 3) if ms is not None else None for phase, ms in timing.items()}, indent=2) + "\n")
    finally:
        if evidence:
            Path(evidence, "staff-layout.json").write_text(json.dumps(records, indent=2) + "\n")
        server.shutdown()
        thread.join()
    failures = [row for row in records if row.get("alignment") == "fail"]
    assert not failures, failures[:6]
    with closing(app.db()) as con:
        assert tuple(con.execute("SELECT COUNT(*), COUNT(reserved_booking_key) FROM cargo_shipments").fetchone()) == tuple(before)
    print(f"ok {len(records)} recorded Staff layout and access combinations")


if __name__ == "__main__":
    run()
