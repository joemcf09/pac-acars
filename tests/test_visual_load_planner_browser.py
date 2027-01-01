"""Compare the visual planner with the printed dispatch release in Chromium."""

import re
from pathlib import Path
import sys
from threading import Thread
import time

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def save_fixture(app, aircraft):
    route = next(r for r in app.ROUTES.values() if aircraft in r["aircraft"] or (
        aircraft == "B722F" and "B738F" in r["aircraft"]))
    pid = app.founder_pid()
    booking = dict(mission=route, aircraft=aircraft, flight_number=route["id"], requested_at=time.time())
    manifest = app.dispatch.generate(booking, app.FLEET, {"name": "Test Pilot", "id": pid})
    deck = manifest["deck"]
    main = [pos for pos in deck["main"] if pos in {f"M{i:02}" for i in (1, 2, 3, 5, 6, 7, 8, 9, 10)}]
    lower = deck["lower"][:2]
    assert len(main) == 9 and len(lower) == 2, deck
    positions = []
    for i, pos in enumerate([*main, *lower], 1):
        is_main = pos in main
        weight = 2647 if pos == "M02" else 3328
        unit = dict(pos=pos, unit=f"TEST{i:02}", uld=deck["uld"] if is_main else deck["luld"],
                    contents="Fresh-cut flowers", shc=["PER"], awb=f"901-{i:08}", pieces=1, weight_lbs=weight)
        # The incident had nine tared ULDs and two bulk positions. Leave one bulk record in the older format.
        if pos != lower[-1]:
            tare = 500 if is_main else 0
            unit.update(loaded_weight_lbs=weight + tare, tare_lbs=tare)
        positions.append(unit)
    manifest.update(positions=positions, shipments=[], dg=[], onward=[])
    manifest["totals"].update(weight_lbs=35927, loaded_payload_lbs=40427, uld_tare_lbs=4500,
                              main_lbs=29271, lower_lbs=6656, units=len(positions), pieces=len(positions))
    manifest["weights"].update(payload_lbs=40427, zfw_lbs=125926)
    booking["dispatch"] = manifest
    app.save_booking(booking, pid, notify=False)
    return main, lower


def printed_weights(page, occupied):
    page.goto("/dispatch")
    instruction = page.locator(".page").filter(has_text="LOADING INSTRUCTION / REPORT")
    expect(instruction.first).to_contain_text("WT LBS")
    lines = "\n".join(instruction.locator(".body pre").all_text_contents()).splitlines()
    header = next(line for line in lines if "WT LBS" in line)
    end = header.index("WT LBS") + len("WT LBS")
    positions = {line[:9].strip(): int(line[end-8:end]) for line in lines if line[:9].strip() in occupied}
    assert positions.keys() == set(occupied), positions
    total_line = next(line for line in lines if re.match(r"^TOTAL\s+\d+\s+\.{6}", line))
    return positions, int(total_line.split()[1])


def verify(page, main, lower, weights, total):
    for pos in main:
        card = page.locator(f'#deck [data-pos="{pos}"]')
        expect(card.locator(".weight")).to_have_text(f"{weights[pos]:,} lb")
        expect(card).to_contain_text("Incl. 500 lb tare")
    for pos in lower:
        card = page.locator(f'#fixedDeck [data-pos="{pos}"]')
        expect(card.locator(".weight")).to_have_text(f"{weights[pos]:,} lb")
    expect(page.locator("#cargoTotal")).to_have_text(f"{total:,} lb")
    expect(page.locator("#payloadBreakdown")).to_have_text("35,927 lb net freight · 4,500 lb ULD tare")
    expect(page.locator("#fixedTotal")).to_have_text("6,656 lb")
    side_mark = page.locator('.map-station.side[title^="M01:"]')
    if page.locator("#aircraftStations").count():
        expect(side_mark).to_have_attribute("title", re.compile(rf"^M01: .+ · {weights['M01']:,} lb$"))


def exercise(context, app):
    planner, release = context.new_page(), context.new_page()
    for aircraft, path, move_load in (("B738F", "/load-planner", True), ("B738F", "/load-planner-all", False),
                                      ("B722F", "/load-planner-727", False)):
        main, lower = save_fixture(app, aircraft)
        weights, total = printed_weights(release, [*main, *lower])
        assert (weights["M01"], weights["M02"], weights[lower[-1]], total) == (3828, 3147, 3328, 40427)
        assert sum(weights.values()) == total
        planner.goto(path)
        verify(planner, main, lower, weights, total)
        if path == "/load-planner":
            expect(planner.locator("#forwardTotal")).to_have_text("14,631 lb")
            expect(planner.locator("#aftTotal")).to_have_text("19,140 lb")
        if move_load:
            planner.locator('#deck select[data-origin="M01"]').select_option("M02")
            weights["M01"], weights["M02"] = weights["M02"], weights["M01"]
            verify(planner, main, lower, weights, total)
            planner.locator("#save").click()
            expect(planner.locator("#status")).to_contain_text("Allocation saved")
            assert printed_weights(release, [*main, *lower]) == (weights, total)
            planner.reload()
            verify(planner, main, lower, weights, total)


if __name__ == "__main__":
    import app

    password = "Visual-Load-Fixture-1"
    assert app.app.test_client().post("/api/auth/setup", json={"password": password}).status_code == 200
    server = make_server("127.0.0.1", 0, app.app, threaded=True)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    origin = f"http://127.0.0.1:{server.server_port}"
    try:
        with sync_playwright() as playwright, playwright.chromium.launch() as browser:
            with browser.new_context(base_url=origin, locale="en-US") as context:
                context.route("**/api/weather?*", lambda route: route.fulfill(json={}))
                assert context.request.post("/api/auth/login", data={"pilot_id": app.founder_pid(), "password": password}).ok
                exercise(context, app)
    finally:
        server.shutdown()
        thread.join()
    print("ok 737, 727 and general planner weights match the printed release before and after an allocation change")
