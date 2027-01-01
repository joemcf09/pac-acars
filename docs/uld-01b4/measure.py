"""Run isolated, synthetic packing and opportunity probes on a chosen checkout."""

import argparse
from collections import Counter
from contextlib import closing, redirect_stdout
from copy import deepcopy
from datetime import datetime, timezone
import json
from math import ceil
import os
from pathlib import Path
import resource
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter, process_time
from unittest.mock import patch


ORIGINS = ("PHNL", "PANC", "KCVG", "VHHH", "ZSPD", "LIMC")
CAPTAIN = {"id":"PAC-OPS", "name":"Synthetic verification"}
CLOCK = datetime(2027, 1, 1, 12, tzinfo=timezone.utc).timestamp()
ROUTES = (
    ("LIMC", "KJFK", "B77F", 224900, 113, "mixed"),
    ("PHNL", "KLAX", "B77F", 224900, 21, "perishables"),
    ("VHHH", "PANC", "B748F", 260000, 50, "electronics"),
    ("ZSPD", "PANC", "B744F", 237800, 50, "electronics"),
    ("RJAA", "PANC", "B77F", 224900, 42, "automotive"),
    ("PANC", "KORD", "B744F", 237800, 50, "partner"),
    ("PANC", "KCVG", "B77F", 224900, 50, "partner"),
    ("PANC", "KLAX", "B77F", 224900, 50, "mixed"),
    ("EDDF", "KCVG", "B748F", 260000, 50, "special"),
    ("EBLG", "KCVG", "A332F", 130000, 50, "general"),
    ("SKBO", "KMIA", "B763F", 100000, 50, "perishables"),
)

FAMILIES = {
    "luxury": ("Luxury goods", ("VAL",), None),
    "machinery": ("Industrial machinery", ("HEA",), None),
    "medical": ("Medical consumables", ("GEN",), None),
    "pharma": ("Pharmaceuticals, +2/+8 °C active containers", ("COL", "PIL"), "ice"),
    "dry_ice": ("Refrigerated pharmaceuticals with declared dry ice", ("COL", "PIL"), "ice"),
    "crt": ("Controlled room temperature pharmaceuticals", ("CRT",), None),
    "active": ("Refrigerated pharmaceuticals in active containers", ("COL", "PIL"), None),
    "secure": ("Declared valuable shipment under escort", ("VAL",), None),
    "outsize": ("Heavy oversized equipment", ("BIG", "HEA"), None),
    "produce": ("Fresh produce", ("COL", "EAT", "PER"), None),
    "flowers": ("Fresh-cut flowers", ("PEF", "PER", "COL"), None),
    "ordinary": ("Packaged apparel", ("GEN",), None),
    "partner": ("Native freight for onward partner", ("GEN",), None),
    "external": ("External freight in locally confirmed custody", ("GEN",), None),
    "electronics": ("Consumer electronics", ("ELI", "VAL"), "rli"),
    "servers": ("Servers and storage arrays", ("ELI", "VAL"), None),
    "auto": ("Automotive components", ("GEN",), None),
    "express": ("Express parcels", ("COU",), None),
    "food": ("Specialty packaged foods", ("EAT",), None),
}
MIXES = {
    "general": ("ordinary", "express", "medical"),
    "mixed": ("luxury", "machinery", "medical", "pharma", "dry_ice", "crt", "active", "secure", "outsize",
              "ordinary", "partner", "external", "food"),
    "special": ("secure", "pharma", "dry_ice", "crt", "active", "outsize", "medical", "food"),
    "electronics": ("electronics", "servers", "electronics", "ordinary", "secure"),
    "partner": ("partner", "ordinary", "express"),
    "external": ("external", "external", "ordinary"),
    "perishables": ("produce", "flowers", "partner", "ordinary", "food"),
    "automotive": ("auto", "ordinary", "outsize", "machinery"),
}
MILAN_FIRST = ("luxury", "machinery", "pharma", "secure", "active", "crt", "dry_ice",
               "partner", "external", "food", "luxury", "machinery", "outsize")


def fixture(origin, unload, count, mix, *, case):
    from tools.rjaa_uld_comparison import consignment
    import shipments

    result = []
    for index in range(count):
        family = MIXES[mix][index % len(MIXES[mix])]
        weight = 3300 + (index * 1973) % 8143
        cube = round(3.5 + (index % 9) * .58, 3)
        if (origin, unload, count) == ("LIMC", "KJFK", 113):
            if index < 42:
                family = MILAN_FIRST[index % len(MILAN_FIRST)]
                weight, cube = (2100 + index % 3 * 140, 2.9) if index % 4 == 3 else (4850 + index % 5 * 180, 5.5)
            else:
                weight += 4100
        name, handling, dg = FAMILIES[family]
        final = ("KCVG" if unload != "KCVG" else "KLAX") if family == "partner" else unload
        item = consignment(index, name, weight, cube, shc=handling, dg=dg, pieces=ceil(weight / 245),
                           origin=origin, destination=final,
                           verified=[[230, 170, 150]] if family == "outsize" else None,
                           packaging="dedicated" if family == "active" else "repackable")
        item.update(current_station=origin, claimed_by_me=False)
        item["customer_deadline"] = CLOCK + 86400 + index
        if family == "partner":
            item["routing"] = dict(classification="partner", partner="SYN", unload_station=unload)
            item["data"]["connection"] = unload
        if family == "external":
            item["booking_key"] = f"INTERLINE:fixture-{index}"
            item["data"]["interline"] = {"bridge_id":f"SYN{index}"}
        if case != "before":
            data = item["data"]
            mission = {"commodity_profile":"specialty_food"} if case == "after" and family == "food" else {}
            shipments.classify_warehouse_order(data, data["unit_details"], mission, authored=False)
            item["handling"] = list(data["shc"])
        result.append(item)
    return result


def run_pack(app, con, route, case, repeats, *, audit_rejections=False):
    import dispatch
    import uld_load
    from test_uld_01a import check_quantities

    origin, unload, aircraft, room, count, mix = route
    items = fixture(origin, unload, count, mix, case=case)
    mission = dict(id="ULD01B4", title="Synthetic warehouse packing", origin=app.airport_obj(origin), destination=app.airport_obj(unload),
                   payload_lbs=0, target_block_min=485, unified_persistent_cargo=True, category="Scheduled")
    booking = dict(mission=mission, aircraft=aircraft, requested_at=CLOCK, flight_number="ULD01B4",
                   manifest_seed="ULD01B4 fixture")
    measure = dict(automatic=[], selection_diagnostics=[], manual_preview=[], authoritative=[])
    rejections, placement = {}, Counter()

    def timed(kind, call):
        wall, cpu = perf_counter(), process_time()
        value = call()
        measure[kind].append(dict(wall_ms=round(1000*(perf_counter()-wall), 3),
                                  cpu_ms=round(1000*(process_time()-cpu), 3)))
        return value

    def build(selected, preliminary=False):
        return app.build_dispatch_with_transfers(deepcopy(booking), selected, preliminary=preliminary,
                                                 room_lbs=room, captain=CAPTAIN)

    original_build, original_placement = app.build_dispatch_with_transfers, uld_load.Buildup.add

    def counted_build(*args, **kwargs):
        placement["packing_trials"] += 1
        return original_build(*args, **kwargs)

    def counted_placement(*args, **kwargs):
        placement["awb_placement_attempts"] += 1
        return original_placement(*args, **kwargs)

    for _ in range(repeats):
        rejections = {}
        timed("selection_diagnostics", lambda: [uld_load.selection_handling(item) for item in items])
        with patch.object(app, "build_dispatch_with_transfers", counted_build), patch.object(uld_load.Buildup, "add", counted_placement):
            accepted = timed("automatic", lambda: app.automatic_cargo(con, mission, aircraft, room=room, now=CLOCK,
                                                                     eligible=items, diagnostics=rejections, max_shipments=100))
        preview = timed("manual_preview", lambda: build(accepted, preliminary=True))
        final = timed("authoritative", lambda: build(accepted))
    assert all(preview[key] == final[key] for key in ("positions", "shipments", "dg", "totals", "weights", "usable_cube"))
    check_quantities(accepted, final)
    selected = {item["awb"] for item in accepted}
    positions = final["positions"]
    totals = final["totals"]
    cube = final["usable_cube"]
    residual = uld_load.consolidation_space(final, room, cube["capacity_m3"])
    rejected = []
    if audit_rejections:
        for item in items:
            if item["awb"] in selected:
                continue
            try:
                build([*accepted, item])
            except (ValueError, dispatch.PackingError) as exc:
                reason = getattr(exc, "reason", str(exc))
            else:
                reason = "Not selected by automatic allocation"
            rejected.append({"awb":item["awb"], "reason":reason})
    p95 = {name:sorted(sample["wall_ms"] for sample in samples)[ceil(.95*len(samples))-1]
           for name, samples in measure.items()}
    return dict(origin=origin, arrival=unload, aircraft=aircraft, case=case, mix=mix,
                candidate_awbs=count, candidate_lbs=sum(item["gross_weight_lbs"] for item in items),
                ordered_awbs=[item["awb"] for item in items], accepted_awbs=[item["awb"] for item in accepted],
                accepted_pieces=sum(item["pieces"] for item in accepted), rejected_awbs=rejected, trial_failures=rejections,
                net_lbs=totals["weight_lbs"], chargeable_kg=round(sum(item["data"]["awb_doc"]["chg_kg"] for item in accepted), 1),
                gross_lbs=totals["loaded_payload_lbs"], tare_lbs=totals["uld_tare_lbs"], room_lbs=room,
                remaining_lbs=room-totals["loaded_payload_lbs"], payload_pct=round(100*totals["loaded_payload_lbs"]/room, 2),
                cube=cube, main=sum(pos["pos"].startswith("M") for pos in positions), lower=sum(not pos["pos"].startswith("M") for pos in positions),
                distinct_final_destinations=sorted({item["destination"] for item in accepted}),
                multi_awb_positions=sum(len(set(line["awb"] for line in pos["allocations"])) > 1 for pos in positions),
                dedicated_positions=sum(bool(pos.get("consolidation_restriction")) for pos in positions),
                residual={key:residual[key] for key in ("compatible_lbs", "compatible_m3", "occupied", "available")},
                notoc=final["dg"], preliminary_final_parity=True, measure=measure, p95_ms=p95, attempts=dict(placement))


def route_search(app, client, repeats):
    from otto_fixtures import stock
    from tools.pac_sqlite_trace import Recorder, actor
    from tools.rjaa_uld_comparison import consignment, store_fixture

    now = __import__("time").time()
    schedules = {origin: [row for row in app.ROUTES.values() if
                          row["origin"]["icao"] == origin and row["category"] == "Scheduled"] for origin in ORIGINS}
    for origin, services in schedules.items():
        for code in ("B77F", "B752F"):
            stock(app, 1, origin=origin, destination=services[0]["destination"]["icao"], aircraft=code, now=now)
    for offset, (origin, services) in enumerate(schedules.items(), 1):
        rows = []
        for i in range(150):
            row = consignment(offset*1000+i, "Controlled route stock", 500+i*19, 3, origin=origin,
                              destination=services[i % len(services)]["destination"]["icao"])
            row["current_station"] = origin
            rows.append(row)
        with closing(app.db()) as con, con:
            store_fixture(con, rows)
    traces = Recorder()
    results = []
    with patch.object(sqlite3, "connect", traces.connect):
        for origin in ORIGINS:
            for repeat in range(repeats):
                for name, query in (
                    ("initial", "opportunities=1"), ("sort", "sort=flight&dir=asc"), ("page", "size=10&page=2"),
                ):
                    started, cpu = perf_counter(), process_time()
                    with actor(f"{origin}.{name}"):
                        response = client.get(f"/api/staff/otto/schedules?dep={origin}&ready=1&{query}")
                    assert response.status_code == 200, response.json
                    data = response.json
                    candidates = data.get("opportunities", data.get("schedules"))
                    if name == "initial":
                        weights = [c["freight_lbs"] for c in candidates]
                        assert weights == sorted(weights, reverse=True)
                    results.append(dict(origin=origin, operation=name, repetition=repeat, bytes=len(response.data),
                                        count=data["total"], ids=[c["id"] for c in candidates],
                                        wall_ms=round(1000*(perf_counter()-started),3),
                                        cpu_ms=round(1000*(process_time()-cpu),3)))
    return dict(samples=results, sqlite=traces.result()["operations"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkout", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--workload", choices=("fixtures", "packing", "routes"), required=True)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--mix", choices=MIXES, help="Limit the packing benchmark to this inventory mix.")
    parser.add_argument("--size", type=int, choices=(50, 100, 250, 640), help="Limit the packing benchmark to this candidate count.")
    parser.add_argument("--case", choices=("before", "classification", "after"), help="Use this inventory case in the packing benchmark.")
    args = parser.parse_args()
    checkout = args.checkout.resolve()
    sys.path[:0] = [str(checkout), str(checkout / "tests")]
    with TemporaryDirectory(dir=args.output.resolve().parent, prefix="uld01b4-") as directory:
        import shutil

        shutil.copy2(checkout / "data/runways.json", directory)
        os.environ.update(PAC_DATA_DIR=directory, PAC_STAGING="1", PAC_PUBLIC="0")
        with redirect_stdout(sys.stderr):
            import app
            from test_otto_loadsheet import enable_unified_cargo
            from test_staff_schedules import PASSWORD
            from otto_fixtures import policy
            import shipments

        client = app.app.test_client()
        assert client.post("/api/auth/setup", json={"password":PASSWORD}).status_code == 200
        enable_unified_cargo(client)
        policy(client, True, 4)
        cases = ("before", "classification", "after") if hasattr(shipments, "classify_warehouse_order") else ("before",)
        if args.workload == "routes":
            report = route_search(app, client, args.repeats)
        else:
            with closing(app.db()) as con:
                con.execute("PRAGMA query_only=ON")
                if args.workload == "fixtures":
                    report = [run_pack(app, con, route, case, 1, audit_rejections=True)
                              for route in ROUTES for case in cases]
                else:
                    routes = [("LIMC", "KJFK", "B77F", 224900, count, mix) for count in (50, 100, 250, 640)
                              for mix in ("general", "electronics", "special", "partner", "external", "mixed")
                              if args.size in (None, count) and args.mix in (None, mix)]
                    case = args.case or cases[-1]
                    if case not in cases:
                        parser.error("This checkout lacks the requested prospective classification case.")
                    report = [run_pack(app, con, route, case, args.repeats) for route in routes]
    args.output.write_text(json.dumps(dict(workload=args.workload,
        revision=subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=checkout, text=True).strip(),
        peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss, results=report), indent=2) + "\n")


if __name__ == "__main__":
    main()
