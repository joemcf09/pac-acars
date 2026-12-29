"""Stage and activate fixtures through Staff, then use route and viewport controls."""
import json
import os
from pathlib import Path
import re
import tempfile
from threading import Thread

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from staff_navigation import open_staff_page
from test_nav_fsbuild import package as fsbuild_package
from test_nav_reference import declaration, fixture_files, zip_files
from test_soc_operations import PASSWORD, setup
from test_soc_rotations import isolated


def exercise(site, url, folder):
    setup(site)
    source = fixture_files(folder / "records")
    navaids = source / "navaids.csv"
    navaids.write_text(navaids.read_text().replace("NVA,43,-90","NVA,41.4,-87.6"))
    with (source / "airway_segments.csv").open("a") as stream:
        stream.write("J20,a,f,N,2,18000,45000\n")
    (source / "fir_boundaries.geojson").write_text(json.dumps(dict(type="FeatureCollection",features=[
        dict(type="Feature",properties=dict(ident="TESTFIR",name="Synthetic FIR"),
             geometry=dict(type="LineString",coordinates=[[-89,42],[-90,44]]))])))
    package = zip_files(source)
    target = os.environ.get("PAC_NAV_SCREENSHOTS")
    def capture(page,name):
        if target:
            page.screenshot(path=str(Path(target)/f"{name}.png"),full_page=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.environ.get("PAC_CHROMIUM_EXECUTABLE"))
        context = browser.new_context(base_url=url,viewport={"width":1440,"height":1000})
        context.route("**/*",lambda route: route.continue_() if route.request.url.startswith(url) else route.abort())
        assert context.request.post("/api/auth/login",data=dict(pilot_id="PAC0001",password=PASSWORD)).ok
        page = context.new_page()
        errors = []
        page.on("pageerror",lambda e:errors.append(e.stack or str(e)))
        page.on("dialog",lambda dialog:dialog.accept())
        page.goto("/#staff")
        page.locator("#consentOk").click()
        open_staff_page(page,"otto")
        page.get_by_role("button",name="Navigation Data",exact=True).click()
        upload = page.locator("[data-nav-form]")
        expect(upload.get_by_label("Format")).to_have_value("")
        expect(page.get_by_text("No active dataset")).to_be_visible()
        expect(upload.get_by_label("License or permission terms")).to_be_hidden()
        upload.get_by_label("ZIP package").set_input_files({"name":"fixture.zip","mimeType":"application/zip","buffer":package.getvalue()})
        upload.get_by_label("Format").select_option("pac-csv")
        expect(upload.get_by_text("ZIP waypoints.csv",exact=False)).to_be_visible()
        expect(upload.get_by_label("Dataset display name")).to_be_hidden()
        upload.get_by_text("Optional details",exact=True).click()
        for label,key in (("Dataset display name","name"),("Provider or source","source"),
                          ("Release date or version","version"),("License or permission terms","license")):
            upload.get_by_label(label,exact=True).fill(declaration()[key])
        upload.get_by_role("checkbox").check()
        upload.get_by_role("button",name="Validate and stage").click()
        page.get_by_role("button",name="Activate validated dataset").click()
        expect(page.get_by_role("heading",name="Active dataset · Fixture")).to_be_visible()
        capture(page,"navigation-data")

        page.get_by_role("button",name="Preferred Routings",exact=True).click()
        page.get_by_role("button",name="Add routing").click()
        editor = page.get_by_role("dialog",name="Add preferred routing")
        editor.get_by_role("combobox",name="Origin",exact=True).fill("KCVG")
        editor.get_by_role("option",name=re.compile(r"^KCVG —")).click()
        editor.get_by_role("combobox",name="Destination",exact=True).fill("KORD")
        editor.get_by_role("option",name=re.compile(r"^KORD —")).click()
        route = editor.get_by_label("Flight plan route")
        route.fill("KCVG ALPHA DCT FIXLO KORD")
        editor.get_by_role("button",name="Resolve waypoints").click()
        expect(editor.get_by_text("1 need selection",exact=False)).to_be_visible()
        editor.get_by_role("button",name=re.compile(r"ALPHA.*K1")).click()
        expect(editor.get_by_text("2 resolved waypoints",exact=False)).to_be_visible()
        route.fill("KCVG ALPHA J20 FIXLO KORD")
        editor.get_by_role("button",name="Resolve waypoints").click()
        expect(editor.get_by_text("1 expanded airways",exact=False)).to_be_visible()
        editor.get_by_role("button",name="Map preview").click()
        expect(editor.locator("[data-map-status]")).to_contain_text("nm")
        map_panel = editor.get_by_role("region",name="Route preview map")
        for _ in range(2):
            map_panel.get_by_role("button",name="Zoom in").click()
        editor.get_by_label("High airways",exact=True).check()
        editor.get_by_label("Low airways",exact=True).check()
        editor.get_by_label("Nearby fixes",exact=True).check()
        editor.get_by_label("Radio navaids",exact=True).check()
        editor.get_by_label("FIR boundaries",exact=True).check()
        # Move the map to the selected airway, at lat/lon reached by the route.
        map_panel.get_by_role("button",name="Zoom out").click()
        expect(editor.locator("[data-map-source]")).to_contain_text("Fixture")
        expect(editor.locator("[data-map-status]")).to_contain_text("nm")
        expect(map_panel.locator('path[stroke="#6cdcaa"]').first).to_be_attached()
        expect(map_panel.locator('path[stroke="#f29bcc"]').first).to_be_attached()
        capture(page,"preferred-route-navigation")
        editor.get_by_label("Find a reference waypoint").fill("NVA")
        editor.get_by_role("button",name=re.compile("NVA · VOR")).click()
        expect(editor.locator("[data-map-status]")).to_contain_text("Waypoint added")
        editor.get_by_role("button",name="Resolve waypoints").click()
        expect(editor.get_by_text("3 resolved waypoints",exact=False)).to_be_visible()
        editor.get_by_role("button",name="Map preview").click()
        expect(editor.locator("[data-map-status]")).to_contain_text("nm")
        page.set_viewport_size({"width":390,"height":844})
        page.evaluate("document.documentElement.dataset.theme = 'dark'")
        expect(editor.get_by_role("button",name="Save and validate")).to_be_visible()
        capture(page,"preferred-route-navigation-mobile")
        editor.get_by_role("button",name="Save and validate").click()
        expect(editor).not_to_be_visible()
        expect(page.get_by_role("table",name="Preferred routings")).to_contain_text("PAC Navigation Reference")
        page.set_viewport_size({"width":1440,"height":1000})
        page.get_by_role("button",name="Navigation Data",exact=True).click()
        upload = page.locator("[data-nav-form]")
        terminal_zip = zip_files(fsbuild_package(folder / "terminal")).getvalue()
        upload.get_by_label("ZIP package").set_input_files(
            {"name":"terminal-fixture.zip","mimeType":"application/zip","buffer":terminal_zip})
        upload.get_by_label("Format").select_option("fsbuild")
        expect(upload.get_by_text("PAC reads the provider",exact=False)).to_be_visible()
        expect(upload.get_by_label("Provider or source",exact=True)).to_be_hidden()
        expect(upload.get_by_label("Release date or version")).to_be_hidden()
        upload.get_by_label("License or permission terms").fill("PAC test fixture")
        upload.get_by_role("checkbox").check()
        upload.get_by_role("button",name="Validate and stage").click()
        assert upload.get_by_label("Written authorization reference").evaluate("(node) => node.validity.valueMissing")
        upload.get_by_label("Written authorization reference").fill("Synthetic test fixture authored by PAC")
        upload.get_by_label("Written authorization reference").blur()
        if target:
            upload.screenshot(path=str(Path(target)/"navigation-import-desktop.png"))
        page.set_viewport_size({"width":390,"height":844})
        assert upload.evaluate("(form) => form.scrollWidth <= form.clientWidth")
        if target:
            upload.screenshot(path=str(Path(target)/"navigation-import-mobile.png"))
        page.set_viewport_size({"width":1440,"height":1000})
        upload.get_by_role("button",name="Validate and stage").click()
        page.get_by_role("button",name="Activate validated dataset").click()
        expect(page.get_by_role("heading",name="Active dataset · PAC TEST ONLY · AIRAC 2613 rev 1")).to_be_visible()
        page.get_by_text("Airport reference inspector",exact=True).click()
        page.get_by_label("PAC airport identifier").fill("KLAX")
        page.get_by_role("button",name="Inspect airport").click()
        expect(page.get_by_text("121.9 MHz",exact=False)).to_be_visible()
        page.get_by_role("button",name=re.compile(r"^APP · TEST")).click()
        expect(page.get_by_text("Procedure legs",exact=True)).to_be_visible()
        capture(page,"airport-reference")
        page.get_by_role("button",name="Preferred Routings",exact=True).click()
        page.get_by_role("button",name="Add routing").click()
        for label,code in (("Origin","KCVG"),("Destination","KLAX")):
            editor.get_by_role("combobox",name=label,exact=True).fill(code)
            editor.get_by_role("option",name=re.compile(r"^"+code+" —")).click()
        editor.get_by_label("Flight plan route").fill("TEST1.BRIDG J901 WEST1")
        editor.get_by_role("button",name="Resolve waypoints").click()
        expect(editor.get_by_text("1 expanded airways",exact=False)).to_be_visible()
        editor.get_by_role("button",name="Map preview").click()
        expect(editor.locator("[data-map-status]")).to_contain_text("nm")
        capture(page,"terminal-route-navigation")
        editor.get_by_role("region",name="Route preview map").get_by_role("button",name="Zoom in").click()
        editor.get_by_role("button",name="Close",exact=True).click()
        page.get_by_role("button",name="Navigation Data",exact=True).click()
        page.get_by_text("Previous releases and activity",exact=True).click()
        page.get_by_role("button",name="Restore this version").click()
        expect(page.get_by_role("heading",name="Active dataset · Fixture")).to_be_visible()
        assert not errors,errors
        browser.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="pac-nav-browser-") as temp:
        folder = Path(temp)
        site = isolated(folder)
        server = make_server("127.0.0.1",0,site.app,threaded=True)
        thread = Thread(target=server.serve_forever,daemon=True)
        thread.start()
        try:
            exercise(site,f"http://127.0.0.1:{server.server_port}",folder)
        finally:
            server.shutdown()
            thread.join()
