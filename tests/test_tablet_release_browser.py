"""The printed dispatch release (the page pilots save as a PDF), opened in Chromium, says the same as the cockpit
tablet's JSON for one release: release number, weights and fuel, every unit and the whole NOTOC.

Run from the PAC folder:   python tests/test_tablet_release_browser.py
"""
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path
from threading import Thread

from playwright.sync_api import sync_playwright
from werkzeug.serving import WSGIRequestHandler, make_server

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


class Quiet(WSGIRequestHandler):
    def log_request(self, code="-", size="-"):
        pass


def sheets(page):
    """Each printed sheet's title and its fixed-width text."""
    return page.evaluate("""() => [...document.querySelectorAll('section.page')].map(s => ({
        title: s.querySelector('.ids').textContent, text: s.querySelector('.body pre').textContent }))""")


def section(lines, start):
    """The lines under a bold heading such as OTHER SPECIAL LOAD, up to the next blank line."""
    out, on = [], False
    for line in lines:
        if line.strip() == start:
            on = True
            continue
        if on:
            if not line.strip():
                break
            out.append(line)
    return out


def exercise(base):
    failures = []

    def check(name, cond, detail=""):
        print(("  ok  " if cond else "  FAIL ") + name + ("" if cond else f" · {detail}"))
        if not cond:
            failures.append(name)

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        ctx = browser.new_context(base_url=base, viewport={"width": 1300, "height": 1000})
        ctx.route("**/*", lambda route: route.continue_() if route.request.url.startswith(base) else route.abort())
        # live weather is fetched from the internet: the printed page has its own "not available" wording for that
        ctx.route("**/api/weather*", lambda route: route.fulfill(status=503, json={"error": "offline in tests"}))
        assert ctx.request.post("/api/auth/setup", data={"password": "Tablet-Browser-1"}).ok
        assert ctx.request.post("/api/settings", data={"enforce_pilot_location": False, "enforce_airframes": False,
                                                       "enforce_ranks": False, "require_type_ratings": False,
                                                       "cargo_orders_enabled": False}).ok
        booked = ctx.request.post("/api/booking", data={"mission_id": "PAC266", "aircraft": "B748F", "airframe": None, "zone_ack": True})
        assert booked.ok, booked.text()
        key = ctx.request.post("/api/profile/tablet-key").json()["new_key"]
        tablet = pw.request.new_context(base_url=base, extra_http_headers={"Authorization": "Bearer " + key})
        j = tablet.get("/api/tablet/release/current").json()

        page = ctx.new_page()
        page.set_default_timeout(20000)
        page.goto("/dispatch?layout=new")
        page.wait_for_selector("section.page")
        printed = sheets(page)
        text = {}
        for s in printed:
            name = re.sub(r"\s*\(CONT\)$", "", s["title"].split("CENTER CVG")[-1].strip())
            text.setdefault(name, []).extend(s["text"].split("\n"))
        release = text.get("DISPATCH RELEASE", [])
        check("the release prints the same release number", any(f"RELEASE NBR {j['release']}" in l for l in release), j["release"])

        w = j["weights"]
        weights = {line[:30].strip(): int(line[30:44]) for line in release
                   if line[:30].strip() in ("ZERO FUEL WEIGHT", "TAKEOFF WEIGHT", "LANDING WEIGHT", "PAYLOAD")}
        check("release page weights match", weights == {"ZERO FUEL WEIGHT": w["zeroFuel"], "TAKEOFF WEIGHT": w["takeoff"],
                                                        "LANDING WEIGHT": w["landing"], "PAYLOAD": w["payload"]}, (weights, w))
        fuel = {line[:14].strip(): int(line[56:70]) for line in release if line[:14].strip() in ("TAKEOFF FUEL", "TAXI", "BLOCK FUEL")}
        check("release page fuel matches", fuel == {"TAKEOFF FUEL": w["takeoffFuel"], "TAXI": w["taxiFuel"], "BLOCK FUEL": w["blockFuel"]},
              (fuel, w))
        trip = next((int(line[56:70]) for line in release if line.startswith("TRIP ")), None)
        check("release page trip fuel matches", trip == w["tripFuel"], (trip, w["tripFuel"]))
        ls = text.get("LOADSHEET", [])
        dow = next((int(line[21:29]) for line in ls if line.startswith("DRY OPERATING WEIGHT")), None)
        check("loadsheet dry operating weight matches", dow == w["dryOperating"], (dow, w["dryOperating"]))

        manifest = [line for line in text.get("CARGO MANIFEST", []) if re.match(r"^[ML]\d{1,2}\s", line)]
        units = [(line[:9].strip(), line[9:21].strip(), line[21:35].strip(), int(line[35:40]), int(line[40:49])) for line in manifest]
        check("the manifest lists the same units, in the same order, with the same weights",
              units == [(u["position"], u["uld"], u["awb"], u["pieces"], u["weight"]) for u in j["units"]],
              (units[:3], j["units"][:3]))
        check("unit weights add up to the payload on the printed manifest too", sum(u[4] for u in units) == w["payload"])

        notoc = text.get("NOTIFICATION TO CAPTAIN (NOTOC)", [])
        other = section(notoc, "OTHER SPECIAL LOAD")
        printed_other = [] if other == ["NIL"] else [(l[5:19].strip(), l[19:31].split(), l[31:36].strip()) for l in other]
        check("the printed NOTOC lists the same other special loads",
              printed_other == [(x["awb"], " ".join(x["shc"])[:12].split(), x["position"]) for x in j["notoc"]["otherSpecialLoad"]],
              (printed_other, j["notoc"]["otherSpecialLoad"]))
        check("the printed NOTOC goes past the old 12-row limit on this load", len(printed_other) > 12, len(printed_other))
        check("no general-freight-only unit on the printed NOTOC", all(set(codes) - {"GEN", "ECC", "COU", "MAL"} for _, codes, _ in printed_other))
        dg_lines = [l for l in section(notoc, "DANGEROUS GOODS")[1:] if re.match(r"^\S{3}\s{2}\d{3}-\d{8}", l)]
        printed_dg = [(l[5:19].strip(), l[23:31].strip(), l[62:67].strip()) for l in dg_lines]
        check("the printed NOTOC lists the same dangerous goods",
              printed_dg == [(g["awb"], g["unId"], g["position"]) for g in j["notoc"]["dangerousGoods"]],
              (printed_dg, j["notoc"]["dangerousGoods"]))
        sup = [l for l in notoc if l.startswith("LOADING SUPERVISOR")]
        check("the printed loading supervisor is the JSON's", sup and j["staff"]["loadingSupervisor"] in sup[0], sup)
        check("the printed dispatcher is the JSON's", any(l.startswith("DISPATCHER") and j["staff"]["dispatcher"] in l for l in release))
        browser.close()
    return failures


def main():
    with tempfile.TemporaryDirectory(prefix="pac-tablet-browser-") as temp:
        data = Path(temp) / "data"
        data.mkdir()
        shutil.copy2(ROOT / "data" / "runways.json", data / "runways.json")
        os.environ["PAC_DATA_DIR"] = str(data)
        import app as A
        server = make_server("127.0.0.1", 0, A.app, threaded=True, request_handler=Quiet)
        Thread(target=server.serve_forever, daemon=True).start()
        try:
            failures = exercise(f"http://127.0.0.1:{server.server_port}")
        finally:
            server.shutdown()
    if failures:
        print(f"\n{len(failures)} FAILED")
        sys.exit(1)
    print("\nThe printed release and the tablet JSON agree")


if __name__ == "__main__":
    main()
