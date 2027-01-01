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

    items = list(fixture(origin, max(SIZES), mixed=mixed, stamp=uld.EPOCH))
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


def release_probes(repeats, mixed):
    import app
    import cargo_network
    from verify_electronics_uld import AIRCRAFT, NOW, ROUTES, flight, load

    results = []
    booking = flight(app, "PAC7001")
    mission = booking["mission"]
    for size in SIZES:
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
                    for _ in range(repeats):
                        builds.reset_mock()
                        statements.clear()
                        start, start_cpu = time.perf_counter(), time.process_time()
                        if phase == "automatic":
                            app.automatic_cargo(con, mission, AIRCRAFT, room=ROUTES["PAC7001"], now=NOW)
                        elif phase == "incremental":
                            for count in (2, 3, 4):
                                load(app, booking, selected[:count], preliminary=True)
                        else:
                            load(app, booking, selected, preliminary=phase == "preliminary")
                        wall.append(1000 * (time.perf_counter() - start))
                        cpu.append(1000 * (time.process_time() - start_cpu))
                        query_counts.append(len(statements))
                        attempts.append(builds.call_count)
                samples[phase] = dict(wall=distribution(wall), cpu=distribution(cpu),
                                      sqlite_statement_count=max(query_counts), packing_attempts=max(attempts))
            con.execute("ROLLBACK TO release_probe")
            con.execute("RELEASE release_probe")
        results.append(dict(inventory=size, phases=samples))
    return dict(samples=results, peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkout", type=Path, required=True)
    parser.add_argument("--mix", choices=("electronics", "mixed"), required=True)
    parser.add_argument("--repeats", type=int, default=20)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--release-probes-only", action="store_true")
    parser.add_argument("--mixed-only", action="store_true", help="Repeat concurrent dispatch and ACARS only.")
    args = parser.parse_args()
    args.checkout = args.checkout.resolve()
    if args.repeats < 1 or args.output.exists():
        parser.error("Use a positive sample count and a fresh output file.")
    # Do not fall back to the candidate's import roots in the upstream arm.
    sys.path[:] = [p for p in sys.path if p != str(Path(__file__).resolve().parents[1])]
    with TemporaryDirectory(dir=args.output.parent, prefix="electronics-perf-") as folder:
        if args.release_probes_only:
            sys.path.insert(0, str(args.checkout))
            os.environ.update(PAC_DATA_DIR=folder, PAC_STAGING="1")
            shutil.copyfile(args.checkout / "data/runways.json", Path(folder) / "runways.json")
            result = release_probes(args.repeats, args.mix == "mixed")
            args.output.write_text(json.dumps(result | {"case": args.mix}, indent=2, sort_keys=True) + "\n")
            return
        with patch.object(time, "time", return_value=uld.EPOCH), patch.object(uld, "SIZES", SIZES), patch.object(
                uld, "seed", side_effect=lambda con, origin, final: seed(con, origin, final, args.mix == "mixed")):
            args.output.write_text(json.dumps(uld.run(args, Path(folder)) | {
                "case": args.mix, "generation": generation_probes(args.repeats)}, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
