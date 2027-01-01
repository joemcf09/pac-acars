"""Run matched Hong Kong and Shanghai ULD fixtures on a selected PAC checkout."""

import argparse
from collections import Counter
from contextlib import closing, redirect_stdout
from copy import deepcopy
import importlib.util
import json
import os
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
NOW = 1798512000
ROUTES = {"PAC7001": 279_000, "PAC7005": 267_000}
CAPTAIN = {"id": "PAC0001", "name": "Electronic cargo fixture"}
AIRCRAFT = "B748F"
PRODUCTS = ("Mains-powered televisions and monitors", "Wired cables and adapters", "Desktop computers",
            "Smartphones", "Battery-powered devices", "Lithium batteries packed with equipment",
            "General cargo")


def fixture(origin, count=82, *, mixed=True, stamp=NOW):
    """Stable identities and physical inputs. Modern classification uses independent product evidence."""
    import dispatch
    from tools.uld_packing_comparison import awb_item

    classifier = None
    if importlib.util.find_spec("electronics_classification"):
        import electronics_classification as classifier

    for index in range(count):
        groups = (3 if index < 8 else 2) if index < 20 else 1
        weights = ([2270 + (index * 19 + part * 13) % 75 for part in range(groups)] if index < 20
                   else [9700 + index % 200])
        product = PRODUCTS[index % 3] if index < 15 else PRODUCTS[index % len(PRODUCTS)]
        if index == 15:
            product = "Battery-powered devices"
        if index == 19:
            weights = [1995, 2020]
        route_text = "Consumer electronics"
        if mixed:
            if index in (17, 49):
                route_text = product = "Wet lead-acid batteries"
            elif index in (18, 57):
                route_text = product = "Bullion"
            elif origin == "ZSPD" and index in (9, 20, 27, 35):
                route_text = product = "E-commerce parcels"
            elif origin == "ZSPD" and index in (12, 30, 44):
                route_text = product = "Semiconductor wafers"
            elif origin == "ZSPD" and index in (14, 25, 36):
                route_text = product = "Telecommunications equipment"
            elif index == 19 or index > 20 and index % 5 == 0:
                route_text = product = "Aerospace components"
        # Upstream only sees the broad route description. Product evidence is
        # fixed up front and applies when the selected checkout supports it.
        template = dispatch.pool_for(route_text, "Scheduled")[0]
        contents, codes, dg = template[:3]
        # Only the candidate resolves the independently modeled product evidence.
        evidence = None
        if classifier:
            evidence, codes = classifier.generated(contents, product, f"uld01b2:{index}", codes, dg)
        codes = list(codes)
        if dg and dispatch.DG[dg]["imp"] not in codes:
            codes.append(dispatch.DG[dg]["imp"])
        final = ("PANC", "KCVG", "KJFK")[index % 3]
        cube = round(sum(weights) / 415, 3)
        item = awb_item(index, weights, cube, origin=origin, destination=final, shc=codes)
        sid = f"{index + 1:032x}"
        item["id"] = sid
        item.update(commodity=contents, handling=codes, current_station=origin, status="AT_STATION", security_status="SPX")
        item["data"].update(order=True, shipment_id=sid, contents=contents, deadline=stamp + 86400 * (2 + index % 3),
                            organic_export_path=["PANC"] if final == "PANC" else ["PANC", final])
        if evidence:
            item["data"]["electronics_classification"] = evidence
        for source in item["data"]["unit_details"]:
            source["contents"] = contents
            if evidence:
                source["electronics_classification"] = evidence
            if dg:
                spec = dispatch.DG[dg]
                source.update(dg=spec["imp"], dg_entry=dict(un=spec["un"], name=spec["name"], cls=spec["cls"],
                              imp=spec["imp"], pieces=1, net="8 kg", cao=False))
        yield item


def flight(app, route, stamp=NOW):
    import cargo_orders

    return dict(mission=cargo_orders.empty_offer(app.ROUTES[route]), aircraft=AIRCRAFT, flight_number=route,
                airframe="N749PC", requested_at=stamp, manifest_seed="ULD-01B.2 evidence")


def load(app, booking, items, *, preliminary=False):
    return app.build_dispatch_with_transfers(deepcopy(booking), items, preliminary=preliminary,
                                             room_lbs=ROUTES[booking["flight_number"]], captain=CAPTAIN)


def replay(app, con, route, count=82, *, mixed=True, capture=None):
    import cargo_network
    import uld_load
    import volume
    from tools.rjaa_uld_comparison import store_fixture

    booking = flight(app, route)
    mission = booking["mission"]
    origin = mission["origin"]["icao"]
    items = list(fixture(origin, count, mixed=mixed))
    store_fixture(con, items)
    eligible = cargo_network.transfer_options(con, origin, "PANC", app.scheduled_connectivity(con),
                                              now=NOW, mission=mission, release_fields=True)
    accepted, rejected = [], Counter()
    started, cpu = time.perf_counter(), time.process_time()
    for item in eligible:
        try:
            load(app, booking, [*accepted, item], preliminary=True)
        except ValueError as error:
            category = getattr(error, "reason", "payload" if "payload limit" in str(error) else "release_validation")
            rejected[category] += 1
        else:
            accepted.append(item)
    elapsed = time.perf_counter() - started
    cpu = time.process_time() - cpu
    final = load(app, booking, accepted)
    preliminary = load(app, booking, accepted, preliminary=True)
    keys = ("positions", "shipments", "weights", "totals", "dg", "usable_cube")
    assert all(final[key] == preliminary[key] for key in keys)
    if capture:
        capture(dict(booking, dispatch=final))
    known = {item["awb"]: item for item in items}
    for shipment in final["shipments"]:
        original = known[shipment["awb"]]
        assert shipment["pieces"] == original["pieces"] and shipment["weight_lbs"] == original["gross_weight_lbs"]
        assert shipment["awb_doc"]["vol_m3"] == original["data"]["awb_doc"]["vol_m3"]
        assert shipment["awb_doc"]["chg_kg"] == original["data"]["awb_doc"]["chg_kg"]
        assert shipment["destination"]["icao"] == original["destination"]
    positions = final["positions"]
    summary = final["totals"]
    room = ROUTES[route]
    cube = volume.effective_capacity_m3(app.FLEET[AIRCRAFT])
    space = uld_load.consolidation_space(final, room, cube)
    result = dict(route=route, aircraft=AIRCRAFT, candidate_awbs=len(eligible),
                  candidate_lb=sum(item["gross_weight_lbs"] for item in eligible), accepted_awbs=len(accepted),
                  accepted_awb_ids=[item["awb"] for item in accepted], net_freight_lb=summary["weight_lbs"],
                  gross_lb=summary["loaded_payload_lbs"], tare_lb=summary["uld_tare_lbs"],
                  payload_pct=round(100 * summary["loaded_payload_lbs"] / room, 2),
                  unused_payload_lb=room - summary["loaded_payload_lbs"],
                  used_cube=final["usable_cube"]["occupied_m3"], available_cube=cube,
                  volume_pct=round(100 * final["usable_cube"]["occupied_m3"] / cube, 2),
                  main=sum(p["pos"].startswith("M") for p in positions), lower=sum(p["pos"].startswith("L") for p in positions),
                  main_max=len(final["deck"]["main"]), lower_max=len(final["deck"]["lower"]),
                  multi_awb=sum(len({a["awb"] for a in p["allocations"]}) > 1 for p in positions),
                  dedicated=sum(bool(p["consolidation_restriction"]) for p in positions),
                  dg_entries=Counter(entry["un"] for entry in final["dg"]),
                  restrictions=Counter(p["consolidation_restriction"] for p in positions if p["consolidation_restriction"]),
                  compatible_lb=round(space["compatible_lbs"], 2), compatible_cube=round(space["compatible_m3"], 3),
                  rejected=dict(rejected), packing_attempts=len(eligible), elapsed_ms=round(1000 * elapsed, 2),
                  cpu_ms=round(1000 * cpu, 2), preliminary_matches_final=True)
    return result


def screenshot(app, booking, path):
    from unittest.mock import patch
    from playwright.sync_api import sync_playwright

    with patch.object(app, "load_booking", return_value=booking):
        token = app.loadplan_token(CAPTAIN["id"], booking)
        response = app.app.test_client().get(f"/loadplan/{CAPTAIN['id']}/{token}")
    assert response.status_code == 200
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 920, "height": 1100})
        page.set_content(response.get_data(as_text=True), wait_until="domcontentloaded")
        page.locator("table").first.wait_for()
        page.screenshot(path=path, full_page=True)
        browser.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkout", type=Path, default=ROOT)
    parser.add_argument("--screenshots", type=Path)
    args = parser.parse_args()
    sys.path.remove(str(ROOT))
    sys.path.insert(0, str(args.checkout.resolve()))
    with TemporaryDirectory(prefix="pac-electronics-uld-") as directory, redirect_stdout(sys.stderr):
        os.environ.update(PAC_DATA_DIR=directory, PAC_STAGING="1")
        shutil.copyfile(args.checkout / "data/runways.json", Path(directory) / "runways.json")
        import app
        results = []
        if args.screenshots:
            args.screenshots.mkdir(parents=True, exist_ok=True)
        with closing(app.db()) as con:
            for route in ROUTES:
                con.execute("SAVEPOINT electronics_fixture")
                try:
                    capture = None if not args.screenshots else lambda booking: screenshot(
                        app, booking, args.screenshots / f"{route.lower()}.png")
                    results.append(replay(app, con, route, capture=capture))
                finally:
                    con.execute("ROLLBACK TO electronics_fixture")
                    con.execute("RELEASE electronics_fixture")
    print(json.dumps(dict(evidence="Controlled synthetic inventory", results=results), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
