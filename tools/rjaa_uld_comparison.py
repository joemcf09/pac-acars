"""Compare four Narita packing cases using fixed, synthetic warehouse evidence."""

import argparse
from collections import Counter, defaultdict
from contextlib import closing, contextmanager, redirect_stdout
from copy import deepcopy
import json
import os
from pathlib import Path
from statistics import median
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import cargo_network
import cargo_orders
import dispatch
import uld_load
import volume
import wb
from tools.uld_packing_comparison import awb_item


ROUTE = "PAC7004"
AIRCRAFT = "B77F"
NOW = 1798512000
CAPTAIN = {"id": "FIXTURE", "name": "Narita ULD fixture"}
SCENARIOS = "ABCD"


def reference_matrix(routes):
    scheduled = {code for route in routes if route["category"] == "Scheduled"
                 and "RJAA" in (route["origin"]["icao"], route["destination"]["icao"]) for code in route["aircraft"]}
    result = {}
    for code in sorted(scheduled | {"B744F"}):
        aircraft = uld_load.REFERENCE["aircraft"][code]
        layout = uld_load.snapshot(code)
        groups = defaultdict(list)
        for position, values in layout.items():
            groups[json.dumps(values, sort_keys=True)].append(position)
        result[code] = dict(scheduled=code in scheduled,
                            envelopes=[dict(json.loads(key), positions=slots) for key, slots in groups.items()],
                            compartment_limits=uld_load.compartment_limits(code, layout),
                            simulator_position_limits_lbs=wb.position_limits_lbs(code),
                            simulator_compartment_limits_lbs=wb.compartment_limits_lbs(code),
                            alternates=aircraft["alternate_configurations"], offline_layouts=aircraft.get("offline_layouts", {}),
                            confidence=aircraft["position_weight_confidence"], sources=aircraft["sources"])
    return dict(aircraft=result, equipment=uld_load.REFERENCE["equipment"], sources=uld_load.REFERENCE["sources"])


def consignment(index, label, weight, cube, *, shc=("GEN",), dg=None, packaging="repackable", pieces=1,
                destination="PANC", origin="RJAA", verified=None):
    item = awb_item(index, [weight], cube, origin=origin, destination=destination, shc=shc)
    data = item["data"]
    source, = data["unit_details"]
    if dg:
        spec = dispatch.DG[dg]
        shc = (*shc, spec["imp"]) if spec["imp"] not in shc else shc
        source["dg"] = spec["imp"]
        source["dg_entry"] = dict(un=spec["un"], name=spec["name"], cls=spec["cls"], sub=spec.get("sub", ""),
                                  imp=spec["imp"], pieces=1, net="5 kg", cao=False)
    item.update(commodity=label, handling=list(shc), current_station="RJAA", status="AT_STATION", security_status="SPX")
    data.update(contents=label, packaging_state=packaging, pieces=pieces, shc=list(shc), order=True)
    source.update(contents=label, pieces=pieces, shc=list(shc))
    if verified:
        source["verified_piece_dimensions_cm"] = verified
    item["pieces"] = pieces
    return item


def inventory(case):
    automotive = ("Automotive components", ("GEN",), "acid") if case == "A" else next(
        item for item in dispatch.pool_for("Automotive and precision parts", "Scheduled") if item[0] == "Automotive components")
    parcels = ("E-commerce parcels in containers", ("ECC",), "id8000") if case in "AB" else next(
        item for item in dispatch.pool_for("E-commerce parcels", "Scheduled", {"job_type": "Peak"})
        if item[0] == "E-commerce parcels in containers")
    power_banks = ("Consumer electronics", ("ELI", "VAL"), "rli") if case in "AB" else dispatch.pool_for("Power banks", "Scheduled")[0]
    items = [consignment(n, "Precision components in crates", 2700 + 31 * n, 15.5 + (n % 3) * .7)
             for n in range(20)]
    for start, (label, codes, dg), weight, cube, count in (
        (20, automotive, 3900, 4.9, 4), (24, parcels, 3650, 5.8, 4), (28, power_banks, 750, 1.6, 1),
    ):
        items.extend(consignment(start + n, label, weight, cube, shc=codes, dg=dg, pieces=6) for n in range(count))
    items.extend([
        consignment(29, "Wet acid-filled batteries", 1150, 2, dg="acid"),
        consignment(30, "Consumer commodity (declared ID8000)", 700, 1.9, shc=("ECC",), dg="id8000"),
        consignment(31, "Pharmaceuticals", 850, 4.8, shc=("PIL", "CRT"), packaging="dedicated"),
        consignment(32, "Mail bags", 1250, 3.8, shc=("MAL",), packaging="sealed"),
        consignment(33, "Verified small machine part", 1100, .25, verified=[[80, 60, 50]]),
        consignment(34, "Unverified battery-containing equipment", 610, 2, shc=("ECC", "ELI")),
        consignment(35, "Semiconductor wafers", 900, 2, shc=("VAL", "CRT")),
        consignment(36, "Empty ULD repositioning", 420, 2.93, packaging="equipment", pieces=2 if case in "AB" else 1),
        consignment(37, "Electronics in cartons", 1200, 3, destination="KCVG", origin="RCKH"),
        consignment(38, "Express parcels", 1250, 3.4, shc=("COU",), destination="KCVG"),
        consignment(39, "Electronics in cartons", 3900, 4.9, destination="KCVG", pieces=6),
        consignment(40, "Spare parts in cartons", 2950, 6.5),
        consignment(41, "Oversized precision tooling", 1700, 9, shc=("BIG",), verified=[[370, 290, 150]]),
        consignment(42, "Automotive stillages", 4100, 8, destination="RKSI"),
        consignment(43, "Airport transfer cartons", 1400, 2),
        consignment(44, "Booked precision parts", 1200, 2.5),
        consignment(45, "Held precision parts", 1350, 2.5),
    ])
    items[36]["data"].update(non_commercial=True, commodity_id="empty_uld")
    items[37]["data"]["organic_export_path"] = ["RJAA", "PANC", "KCVG"]
    for index in (38, 39):
        items[index]["data"]["organic_export_path"] = ["PANC", "KCVG"]
    items[43].update(booking_key="INTERLINE:fixture", security_status="SCO")
    items[43]["data"]["interline"] = {"bridge_id": "fixture"}
    items[44].update(status="BOOKED", reserved_booking_key="OTTO:fixture")
    items[45].update(status="HELD_AT_STATION", claimed_by="OTHER", claimed_until=NOW + 3600)
    return items


def store_fixture(con, items):
    for item in items:
        data = item["data"]
        con.execute("""INSERT INTO cargo_shipments(id,awb,source_awb,booking_key,origin,destination,current_station,status,
                     shipper,consignee,commodity,pieces,gross_weight_lbs,chargeable_weight_kg,handling,security_status,
                     created_at,updated_at,reserved_booking_key,claimed_by,claimed_until,data)
                     VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (item["id"], item["awb"], item["awb"], item["booking_key"], item["origin"], item["destination"], item["current_station"],
                     item["status"], "Fixture", "Fixture", item["commodity"], item["pieces"], item["gross_weight_lbs"],
                     data["awb_doc"]["chg_kg"], json.dumps(item["handling"]), item["security_status"], NOW - 100, NOW - 100,
                     item.get("reserved_booking_key"), item.get("claimed_by"), item.get("claimed_until"), json.dumps(data)))


@contextmanager
def fixture_warehouse(con, case):
    con.execute("SAVEPOINT rjaa_fixture")
    try:
        items = inventory(case)
        store_fixture(con, items)
        yield items
    finally:
        con.execute("ROLLBACK TO SAVEPOINT rjaa_fixture")
        con.execute("RELEASE SAVEPOINT rjaa_fixture")


def replay(app, con, routes, room, items, rounds=1):
    booking = dict(mission=cargo_orders.empty_offer(app.ROUTES[ROUTE]), aircraft=AIRCRAFT, requested_at=NOW,
                   flight_number=ROUTE, manifest_seed="ULD-01B.1 Narita comparison")
    blocked = []
    available = cargo_network.waiting_transfers(con, "RJAA", NOW, CAPTAIN["id"])
    eligible = cargo_network.transfer_options(con, "RJAA", "PANC", routes, pilot_id=CAPTAIN["id"], now=NOW,
                                             mission=booking["mission"], release_fields=True, blocked=blocked)
    order = {item["id"]: n for n, item in enumerate(items)}
    eligible.sort(key=lambda item: order[item["id"]])

    def build(selected, *, preliminary=False):
        return app.build_dispatch_with_transfers(deepcopy(booking), selected, preliminary=preliminary,
                                                 room_lbs=room, captain=CAPTAIN)

    timings = []
    for _ in range(rounds):
        accepted, rejected = [], []
        start = perf_counter()
        for item in eligible:
            try:
                build([*accepted, item], preliminary=True)
            except ValueError as error:
                rejected.append(dict(awb=item["awb"], category=getattr(error, "reason", "load_limit"), reason=str(error)))
            else:
                accepted.append(item)
        timings.append(1000 * (perf_counter() - start))
    result = build(accepted)
    preview = build(accepted, preliminary=True)
    assert all(preview[key] == result[key] for key in ("positions", "shipments", "dg", "totals", "weights", "usable_cube"))
    position_rows = result["positions"]
    multi_awb = [p for p in position_rows if len({a["awb"] for a in p["allocations"]}) > 1]
    destinations = {item["awb"]: item["destination"] for item in items}
    same_destination = sum(len({destinations[a["awb"]] for a in p["allocations"]}) == 1 for p in multi_awb)
    cube = volume.effective_capacity_m3(app.FLEET[AIRCRAFT])
    packing_space = uld_load.consolidation_space(result, room, cube)
    return dict(station_awbs=len(items), station_net_lb=sum(i["gross_weight_lbs"] for i in items),
                available_awbs=len(available), available_net_lb=sum(i["gross_weight_lbs"] for i in available),
                unavailable=[dict(awb=i["awb"], reason="Held for another pilot" if i.get("claimed_by") else "Committed reservation")
                             for i in items if i["id"] not in {row["id"] for row in available}],
                eligible_awbs=len(eligible), eligible_net_lb=sum(i["gross_weight_lbs"] for i in eligible),
                accepted=[item["awb"] for item in accepted], excluded=blocked, rejected=rejected,
                net_lb=result["totals"]["weight_lbs"], tare_lb=sum(p["tare_lbs"] for p in position_rows),
                gross_lb=result["weights"]["payload_lbs"], payload_limit_lb=room,
                weight_pct=round(100 * result["weights"]["payload_lbs"] / room, 2),
                volume_pct=round(100 * result["usable_cube"]["occupied_m3"] / cube, 2),
                **result["usable_cube"], main=sum(p["pos"].startswith("M") for p in position_rows),
                lower=sum(p["pos"].startswith("L") for p in position_rows), multi_awb=len(multi_awb),
                same_destination_multi_awb=same_destination, dedicated=sum(bool(p["consolidation_restriction"]) for p in position_rows),
                protected_reasons=Counter(p["consolidation_restriction"] for p in position_rows if p["consolidation_restriction"]),
                compatible_lb=packing_space["compatible_lbs"], compatible_m3=packing_space["compatible_m3"],
                packing_ms=round(median(timings), 2), preliminary_matches_final=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", default=3, type=int, choices=range(1, 11), metavar="1–10")
    args = parser.parse_args()
    with TemporaryDirectory(prefix="pac-narita-uld-fixture-") as directory, redirect_stdout(sys.stderr):
        os.environ.update(PAC_DATA_DIR=directory, PAC_STAGING="1")
        shutil_path = Path(directory) / "runways.json"
        shutil_path.write_bytes(Path(__file__).resolve().parents[1].joinpath("data/runways.json").read_bytes())
        import app

        with closing(app.db()) as con:
            routes = app.scheduled_connectivity(con)
            room = app.stock_payload_limit(app.ROUTES[ROUTE], AIRCRAFT, con=con)
            comparisons = {}
            for case in SCENARIOS:
                with fixture_warehouse(con, case) as items:
                    comparisons[case] = replay(app, con, routes, room, items, args.rounds)
        result = dict(evidence="Deterministic synthetic inventory", route=ROUTE, aircraft=AIRCRAFT,
                      load_comparison=comparisons, matrix=reference_matrix(app.ROUTES.values()))
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
