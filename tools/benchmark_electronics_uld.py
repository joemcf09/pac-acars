"""Run the PAC-PERF ULD probes against equivalent disposable electronics stock."""

import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import random
import resource
import shutil
import sys
from tempfile import TemporaryDirectory
import time
from unittest.mock import patch

import benchmark_uld01b as uld
from benchmark_pac_opt import distribution
from verify_electronics_uld import CAPTAIN, PRODUCTS, fixture

SIZES = (50, 100, 250, 640)


def seed(con, origin, final, mixed):
    from tools.rjaa_uld_comparison import store_fixture

    items = list(fixture(origin, max(uld.SIZES), mixed=mixed, stamp=uld.EPOCH))
    for item in items:
        item.update(destination=final)
        item["data"].update(destination={"icao": final}, organic_export_path=[final])
    store_fixture(con, items)
    return [item["id"] for item in items]


def generation_probes(repeats):
    import app
    import cargo_orders
    import dispatch

    route = dict(app.ROUTES[uld.ROUTE], aircraft=[uld.AIRCRAFT], cargo="Electronics bound for the US")
    options = {}
    cpu = {}
    queries = {}
    for phase in ("classify", "batch_tenders", "manual_stock"):
        times, cpu_times, counts = [], [], []
        with closing(app.db()) as con:
            statements = []
            con.set_trace_callback(statements.append)
            for sample in range(repeats):
                con.execute("SAVEPOINT electronic_generation")
                start, start_cpu = time.perf_counter(), time.process_time()
                statements.clear()
                if phase == "manual_stock":
                    cargo_orders.make_order(con, route, app.FLEET, CAPTAIN, random.Random(sample), uld.EPOCH,
                                            admission=lambda *_: True, target_weight=3800,
                                            maximum_lbs=10_000, manual_stock={"operation": "fixture", "strategic": False})
                else:
                    for index, description in enumerate(PRODUCTS[:-1]):
                        mission = dict(route, cargo=description)
                        if phase == "classify":
                            pool = dispatch.warehouse_commodity_pool(mission)
                            # Record the classification step independently of constructing AWBs.
                            if electronics := sys.modules.get("electronics_classification"):
                                label, codes, dg, *_ = pool[0]
                                electronics.generated(label, description, f"{sample}:{index}", codes, dg)
                        else:
                            dispatch.warehouse_tender(mission, uld.AIRCRAFT, app.FLEET[uld.AIRCRAFT], 3900,
                                                      f"probe:{sample}:{index}", uld.EPOCH)
                times.append((time.perf_counter() - start) * 1000)
                cpu_times.append((time.process_time() - start_cpu) * 1000)
                counts.append(len(statements))
                con.execute("ROLLBACK TO electronic_generation")
                con.execute("RELEASE electronic_generation")
        options[phase] = distribution(times)
        cpu[phase] = distribution(cpu_times)
        queries[phase] = {"median": sorted(counts)[len(counts) // 2], "max": max(counts)}
    return dict(timing=options, cpu=cpu, sqlite_statement_counts=queries, batch_items=len(PRODUCTS)-1)


def release_probes(repeats, mixed, sizes, aircraft, stress_repeats):
    import app
    import cargo_network
    from verify_electronics_uld import NOW, ROUTES, flight

    results = []
    booking = flight(app, "PAC7001")
    booking["aircraft"] = aircraft
    mission = booking["mission"]
    room = min(ROUTES["PAC7001"], app.FLEET[aircraft]["max_payload_lbs"])

    def build(selected, *, preliminary):
        return app.build_dispatch_with_transfers(dict(booking), selected, preliminary=preliminary, room_lbs=room,
                                                 captain=CAPTAIN)

    for size in sizes:
        samples = {}
        with closing(app.db()) as con:
            con.execute("SAVEPOINT release_probe")
            from tools.rjaa_uld_comparison import store_fixture
            store_fixture(con, list(fixture("VHHH", size, mixed=mixed)))
            routes = app.scheduled_connectivity(con)
            selected = cargo_network.transfer_options(con, "VHHH", "PANC", routes, now=NOW, mission=mission,
                                                      release_fields=True)[:4]
            for phase in ("automatic", "incremental", "preliminary", "final"):
                wall, cpu, query_counts, attempts = [], [], [], []
                statements = []
                con.set_trace_callback(statements.append)
                with patch.object(app, "build_dispatch_with_transfers", wraps=app.build_dispatch_with_transfers) as builds:
                    for _ in range(stress_repeats if size >= 1000 else repeats):
                        builds.reset_mock()
                        statements.clear()
                        start, start_cpu = time.perf_counter(), time.process_time()
                        if phase == "automatic":
                            app.automatic_cargo(con, mission, aircraft, room=room, now=NOW)
                        elif phase == "incremental":
                            for count in (2, 3, 4):
                                build(selected[:count], preliminary=True)
                        else:
                            build(selected, preliminary=phase == "preliminary")
                        wall.append(1000 * (time.perf_counter() - start))
                        cpu.append(1000 * (time.process_time() - start_cpu))
                        query_counts.append(len(statements))
                        attempts.append(builds.call_count)
                samples[phase] = dict(wall=distribution(wall), cpu=distribution(cpu),
                                      sqlite_statement_count=max(query_counts), packing_attempts=max(attempts),
                                      raw=dict(wall_ms=wall, cpu_ms=cpu, statements=query_counts, builds=attempts))
            con.execute("ROLLBACK TO release_probe")
            con.execute("RELEASE release_probe")
        results.append(dict(inventory=size, phases=samples))
    return dict(samples=results, aircraft=aircraft, room_lb=room,
                peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkout", type=Path, required=True)
    parser.add_argument("--mix", choices=("electronics", "mixed"), required=True)
    parser.add_argument("--repeats", type=int, default=20)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--release-probes-only", action="store_true")
    parser.add_argument("--sizes", type=int, nargs="+", default=SIZES)
    parser.add_argument("--aircraft", default="B748F")
    parser.add_argument("--stress-repeats", type=int, default=6)
    parser.add_argument("--mixed-only", action="store_true", help="Repeat concurrent dispatch and ACARS only.")
    parser.add_argument("--http-matrix", action="store_true", help="Include manual, auto, fill and booking HTTP probes.")
    parser.add_argument("--humans", type=int, default=1)
    parser.add_argument("--active", type=int, default=0, help="Add distributed on-hand PAC-PERF AWBs up to this size.")
    parser.add_argument("--windows", type=int, default=2)
    parser.add_argument("--seconds-per-window", type=float, default=0, help="Minimum wall time of each workload window.")
    parser.add_argument("--pace-seconds", type=float, default=0, help="Pause between recurring Human and ACARS requests.")
    parser.add_argument("--scenario", choices=("human", "manual-auto", "otto-auto", "queued", "acars", "stock"),
                        default="stock")
    args = parser.parse_args()
    args.checkout = args.checkout.resolve()
    if (min(args.repeats, args.stress_repeats, args.humans, args.windows, *args.sizes) < 1
            or min(args.seconds_per_window, args.pace_seconds) < 0 or args.output.exists()):
        parser.error("Use a positive sample count and a fresh output file.")
    # Do not fall back to the candidate's import roots in the upstream arm.
    sys.path[:] = [p for p in sys.path if p != str(Path(__file__).resolve().parents[1])]
    with TemporaryDirectory(dir=args.output.parent, prefix="electronics-perf-") as folder:
        if args.release_probes_only:
            sys.path.insert(0, str(args.checkout))
            os.environ.update(PAC_DATA_DIR=folder, PAC_STAGING="1")
            shutil.copyfile(args.checkout / "data/runways.json", Path(folder) / "runways.json")
            result = release_probes(args.repeats, args.mix == "mixed", args.sizes, args.aircraft, args.stress_repeats)
            args.output.write_text(json.dumps(result | {"case": args.mix}, indent=2, sort_keys=True) + "\n")
            return
        with patch.object(time, "time", return_value=uld.EPOCH), patch.object(uld, "SIZES", tuple(sorted(args.sizes))), \
                patch.object(uld, "AIRCRAFT", args.aircraft), patch.object(
                    uld, "seed", side_effect=lambda con, origin, final: seed(con, origin, final, args.mix == "mixed")):
            args.output.write_text(json.dumps(uld.run(args, Path(folder)) | {
                "case": args.mix, "active_target": args.active, "scenario": args.scenario,
                "humans": args.humans, "minimum_window_s": args.seconds_per_window, "pace_s": args.pace_seconds,
                "generation": generation_probes(args.repeats)}, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
