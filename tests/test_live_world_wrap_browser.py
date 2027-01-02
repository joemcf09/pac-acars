"""Exercise the actual flat Live Map on repeated Pacific world copies."""
import time
from threading import Thread

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from ux_04_fixtures import PASSWORD, fixtures


def test_live_world_wrap():
    import app as A

    accounts = fixtures(A)
    server = make_server("127.0.0.1", 0, A.app, threaded=True)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    zone = {"type": "FeatureCollection", "features": [{"type": "Feature",
        "properties": {"name": "Synthetic date-line zone", "level": "restricted"},
        "geometry": {"type": "Polygon", "coordinates": [[[178, 40], [-178, 40], [-178, 44], [178, 44], [178, 40]]]}}]}
    flights = [{"flight": "PAC9001", "aircraft": "B77F", "dep": "PANC", "arr": "VHHH", "lat": 42,
                "lon": -179, "hdg": 270, "alt_ft": 35000, "gs": 480, "track": [[42, 176], [42, 179], [42, -179]],
                "arr_pos": [22.3, 113.9], "phase_label": "Cruise"},
               {"flight": "PAC9002", "aircraft": "B77F", "dep": "VHHH", "arr": "PANC", "lat": 43,
                "lon": 179, "hdg": 90, "alt_ft": 35000, "gs": 480, "track": [[43, -176], [43, -179], [43, 179]],
                "phase_label": "Cruise"}]
    try:
        with sync_playwright() as playwright, playwright.chromium.launch() as browser:
            with browser.new_context(base_url=base, viewport={"width": 1440, "height": 900}) as context:
                context.add_init_script("localStorage.setItem('pac-consent','1');localStorage.setItem('pac.liveView','flat');localStorage.setItem('pac.zonesOnMap','1');localStorage.setItem('pac.dayNight','1')")
                context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(base) else route.abort())
                context.route("**/api/conflict-zones/map", lambda route: route.fulfill(json=zone))
                context.route("**/api/live", lambda route: route.fulfill(json={"flights": flights, "automated": [], "time": time.time()}))
                assert context.request.post("/api/auth/login", data={"pilot_id": accounts["pilot"], "password": PASSWORD}).ok
                page = context.new_page()
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto("/#live")
                page.wait_for_function("S.live?.flights?.length === 2 && S.live.parkedAt && !S.live.parkedBusy")
                page.evaluate("clearInterval(S.liveTimer); S.live.base.setStyle('offline')")
                expect(page.locator("#liveCount")).to_contain_text("2 human flights")
                expect(page.locator("#liveList [data-live]")).to_have_count(2)
                page.get_by_label("Center map").select_option("flights")
                assert abs(abs(page.evaluate("worldLongitude(S.live.base.map.getCenter().lng)")) - 180) < 3
                assert page.evaluate("S.live.base.map.getZoom()") >= 4
                # Mount the same route layer used by real OCC and Otto selections,
                # with a missing segment plus independently wrapped endpoint labels.
                page.evaluate("""() => {
                    const map = S.live.base.map;
                    window.testRoute = mountOccRoute(map, {route:'DCT', planned:[[42,176,'W1'],[42,179,'W2'],null,[42,-179,'W3'],[42,-175,'W4']],
                       actual:[[42,176],[42,179],[42,-179]], departure:{icao:'PANC',position:[42,176]},
                       destination:{icao:'VHHH',position:[42,-175]}}, {planned:true,actual:true,labels:true},-179);
                }""")
                page.wait_for_function("""() => [...Object.values(S.live.base.map._layers)].some(l => l.options?.pane === 'zones' && l instanceof L.Polygon) &&
                    [...Object.values(S.live.base.map._layers)].some(l => l.options?.pane === 'world' && l instanceof L.Polygon)""")
                for center in (180, 540, -180, -540, 900):
                    page.evaluate("center => { S.live.base.map.setView([42,center],5,{animate:false}); }", center)
                    result = page.evaluate("""() => {
                        const map = S.live.base.map, center=map.getCenter().lng;
                        const near = lon => Math.abs(lon-center)<20;
                        const layers = Object.values(map._layers);
                        const routes = layers.filter(x => x.options?.className === 'occ-planned' || x.options?.className === 'occ-actual');
                        const lines = S.live.layer.getLayers().filter(x => x instanceof L.Polyline);
                        const markers = S.live.layer.getLayers().filter(x => x instanceof L.Marker);
                        const zones = layers.filter(x => x instanceof L.Polygon && x.options.pane === 'zones');
                        const night = layers.filter(x => x instanceof L.Polygon && x.options.renderer === S.live.nightRenderer);
                        return {markers:markers.length, aligned:markers.every(x=>near(x.getLatLng().lng)),
                            continuous:lines.every(x => {const p=x.getLatLngs();return p.every((a,i)=>!i||Math.abs(a.lng-p[i-1].lng)<180)&&p.every(a=>near(a.lng));}),
                            routes:routes.length, routeAligned:routes.every(x=>x.getLatLngs().every(p=>near(p.lng))),
                            zones:zones.length, zoneWidth:zones[0]?.getBounds().getEast()-zones[0]?.getBounds().getWest(),
                            night:night.length, land:layers.some(x=>x instanceof L.Polygon&&x.options.pane==='world'&&x.getBounds().getWest()<center+20&&x.getBounds().getEast()>center-20)};
                    }""")
                    assert result["markers"] == 2 and result["aligned"] and result["continuous"], result
                    assert result["routes"] == 3 and result["routeAligned"], result
                    assert result["zones"] == 1 and abs(result["zoneWidth"] - 4) < 1e-6, result
                    assert result["night"] >= 3 and result["land"], result
                # Selecting a copy focuses the equivalent coordinate in this world,
                # while the logical list remains unduplicated.
                page.locator('#liveMap .live-plane').first.click()
                assert abs(page.evaluate("S.live.base.map.getCenter().lng") - 900) < 10
                expect(page.locator("#liveList [data-live]")).to_have_count(2)
                # Poll across the antimeridian: retain the viewport and selection,
                # with the new position still in the same visible world copy.
                flights[0]["lon"] = 178
                flights[0]["track"].append([42, 178])
                page.evaluate("pollLive()")
                page.wait_for_function("S.live.humanFlights[0].lon === 178")
                assert page.evaluate("S.live.layer.getLayers().filter(l=>l instanceof L.Marker).every(l=>Math.abs(l.getLatLng().lng-900)<10)")
                page.evaluate("testRoute.close()")
                expect(page.locator("#liveMap path.occ-planned")).to_have_count(0)
                # Parked aircraft remain a single logical station but its marker
                # opens the same station dialog when panned to another copy.
                page.evaluate("""() => {const a=S.live.airportCache.PANC; S.live.base.map.setView([a.lat,a.lon+720],6,{animate:false});}""")
                assert page.evaluate("""() => S.live.parkedLayer.getLayers().some(m=>Math.abs(m.getLatLng().lng-S.live.airportCache.PANC.lon-720)<1e-6)""")
                page.evaluate("""() => { S.live.parkedLayer.getLayers().find(m=>Math.abs(m.getLatLng().lng-S.live.airportCache.PANC.lon-720)<1e-6).fire('click'); }""")
                expect(page.locator("#pmDialog h2")).to_contain_text("PANC")
                page.locator("#pmClose").click()
                page.get_by_label("Center map").select_option("pacific")
                assert abs(abs(page.evaluate("worldLongitude(S.live.base.map.getCenter().lng)")) - 180) < 1
                page.get_by_label("Center map").select_option("atlantic")
                assert abs(page.evaluate("worldLongitude(S.live.base.map.getCenter().lng)") + 30) < 1
                # Atlantic-centered at world zoom puts two copies of the Pacific
                # at the edges of a wide map simultaneously.
                page.evaluate("""() => { S.live.base.map.setView([42,0],1,{animate:false}); }""")
                assert page.evaluate("S.live.layer.getLayers().filter(l=>l instanceof L.Marker).length") > 2
                expect(page.locator("#liveList [data-live]")).to_have_count(2)
                page.evaluate("""() => { S.live.base.map.setView([42,180],1,{animate:false}); }""")
                page.reload()
                page.wait_for_function("S.live?.flights?.length === 2")
                assert abs(abs(page.evaluate("worldLongitude(S.live.base.map.getCenter().lng)"))-180) < 1
                assert page.evaluate("S.live.base.map.getZoom()") == 1
                assert not errors, errors
    finally:
        server.shutdown()
        thread.join()
