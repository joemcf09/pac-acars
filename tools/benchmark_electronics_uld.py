"""Run the PAC-PERF ULD probes against equivalent disposable electronics stock."""

import argparse
from contextlib import closing, ExitStack, nullcontext
from copy import deepcopy
import gzip
import json
import os
from pathlib import Path
import random
import resource
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from unittest.mock import patch

import benchmark_uld01b as uld
from benchmark_pac_opt import distribution
from verify_electronics_uld import CAPTAIN, PRODUCTS, fixture
from verify_electronics_uld import NOW as FIXTURE_TIME

SIZES = (50, 100, 250, 640)


def seed(con, origin, final, mixed, *, offset=0):
    from tools.rjaa_uld_comparison import store_fixture

    items = list(fixture("VHHH" if offset else origin, max(uld.SIZES), mixed=mixed, stamp=uld.EPOCH))
    for index, item in enumerate(items, 1):
        if offset:
            sid = f"{index + offset:032x}"
            awb = f"901-{20000000 + index + offset:08d}"
            item.update(id=sid, awb=awb, booking_key="ORDER:" + sid, origin=origin, current_station=origin)
            item["data"].update(shipment_id=sid, awb=awb, origin={"icao": origin})
            for unit in item["data"]["unit_details"]:
                unit["awb"] = awb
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


def release_probes(repeats, mixed, sizes, aircraft, stress_repeats, *, report_load_quality=False):
    import app
    import cargo_network
    import dispatch
    from verify_electronics_uld import NOW, ROUTES, flight

    results = []
    booking = flight(app, "PAC7001")
    booking["aircraft"] = aircraft
    mission = booking["mission"]
    room = min(ROUTES["PAC7001"], app.FLEET[aircraft]["max_payload_lbs"])
    build_dispatch = app.build_dispatch_with_transfers
    transfer_trial = getattr(dispatch, "transfer_trial", None)
    builds = 0
    trials = 0

    def count_build(*args, **kwargs):
        nonlocal builds
        builds += 1
        return build_dispatch(*args, **kwargs)

    def build(selected, *, preliminary):
        return app.build_dispatch_with_transfers(dict(booking), selected, preliminary=preliminary, room_lbs=room,
                                                 captain=CAPTAIN)

    def count_trial(*args, **kwargs):
        nonlocal trials
        trials += 1
        return transfer_trial(*args, **kwargs)

    for size in sizes:
        samples = {}
        with closing(app.db()) as con:
            from tools.rjaa_uld_comparison import store_fixture

            stock = list(fixture("VHHH", size, mixed=mixed))
            with con:
                store_fixture(con, stock)
            routes = app.scheduled_connectivity(con)
            selected = cargo_network.transfer_options(con, "VHHH", "PANC", routes, now=NOW, mission=mission,
                                                      release_fields=True)[:4]
            phases = ("automatic", "incremental", "preliminary", "final")
            if report_load_quality:
                phases += ("repacking",)
            for phase in phases:
                wall, cpu, query_counts, attempts, placement_trials = [], [], [], [], []
                statements = []
                con.set_trace_callback(statements.append)
                with ExitStack() as stack:
                    stack.enter_context(patch.object(app, "build_dispatch_with_transfers", count_build))
                    if transfer_trial is not None:
                        stack.enter_context(patch.object(dispatch, "transfer_trial", count_trial))
                    for _ in range(stress_repeats if size >= 1000 else repeats):
                        builds = trials = 0
                        statements.clear()
                        start, start_cpu = time.perf_counter(), time.process_time()
                        if phase == "automatic":
                            app.automatic_cargo(con, mission, aircraft, room=room, now=NOW)
                        elif phase == "incremental":
                            for count in (2, 3, 4):
                                build(selected[:count], preliminary=True)
                        elif phase == "repacking":
                            build(selected[1:] + selected[:1], preliminary=True)
                        else:
                            build(selected, preliminary=phase == "preliminary")
                        wall.append(1000 * (time.perf_counter() - start))
                        cpu.append(1000 * (time.process_time() - start_cpu))
                        query_counts.append(len(statements))
                        attempts.append(builds)
                        placement_trials.append(trials)
                samples[phase] = dict(wall=distribution(wall), cpu=distribution(cpu),
                                      sqlite_statement_count=max(query_counts), packing_attempts=max(attempts),
                                      raw=dict(wall_ms=wall, cpu_ms=cpu, statements=query_counts, builds=attempts,
                                               placement_trials=placement_trials))
            con.set_trace_callback(None)
            quality = {}
            if report_load_quality:
                recommended = app.automatic_cargo(con, mission, aircraft, room=room, now=NOW)
                load = build(recommended, preliminary=False)
                quality["automatic_load"] = dict(awbs=[item["awb"] for item in recommended], totals=load["totals"],
                                                 occupied=len(load["positions"]), volume=load["usable_cube"])
            with con:
                con.executemany("DELETE FROM cargo_shipments WHERE id=?", ((item["id"],) for item in stock))
        results.append(dict(inventory=size, phases=samples, control_awbs=[item["awb"] for item in selected], **quality))
        print(f"Completed {aircraft} packing probes for {size:,} candidates", file=sys.stderr, flush=True)
    return dict(samples=results, aircraft=aircraft, room_lb=room,
                peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkout", type=Path, required=True)
    parser.add_argument("--mix", choices=("electronics", "mixed", "temperature", "special", "interline"), required=True)
    parser.add_argument("--repeats", type=int, default=20)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--release-probes-only", action="store_true")
    parser.add_argument("--report-load-quality", action="store_true", help="Include a repacking phase and final load metrics.")
    parser.add_argument("--sizes", type=int, nargs="+", default=SIZES)
    parser.add_argument("--warehouse-fixture", type=Path, help="Use identical stored AWBs from a frozen fixture.")
    parser.add_argument("--aircraft", default="B748F")
    parser.add_argument("--stress-repeats", type=int, default=6)
    parser.add_argument("--mixed-only", action="store_true", help="Repeat concurrent dispatch and ACARS only.")
    parser.add_argument("--single-only", action="store_true", help="Skip concurrent requests after the isolated HTTP probes.")
    parser.add_argument("--http-matrix", action="store_true", help="Include manual, auto, fill and booking HTTP probes.")
    parser.add_argument("--profile-http", action="store_true", help="Record cProfile output per isolated HTTP operation.")
    parser.add_argument("--manual-http", action="store_true", help="Run the isolated manual HTTP operations without automatic fill.")
    parser.add_argument("--humans", type=int, default=1)
    parser.add_argument("--active", type=int, default=0, help="Add distributed on-hand PAC-PERF AWBs up to this size.")
    parser.add_argument("--terminal-awbs", type=int, default=0, help="Include this many delivered PAC-PERF fixture records.")
    parser.add_argument("--journal", choices=("delete", "wal"), help="SQLite journal mode for the disposable benchmark database.")
    parser.add_argument("--transaction-profile", action="store_true", help="Capture bounded, redacted transaction timelines.")
    parser.add_argument("--profile-stock", action="store_true", help="Profile the stocking thread for attribution runs.")
    parser.add_argument("--bridge-probe", action="store_true",
                        help="Include mocked partner intake and a gateway handoff in each stock window.")
    parser.add_argument("--windows", type=int, default=2)
    parser.add_argument("--queue-automatic", action="store_true", help="Review and release automatically selected Otto cargo.")
    parser.add_argument("--otto-worker-process", action="store_true", help="Run the supervised Otto worker loop in a separate process.")
    parser.add_argument("--stock-worker-process", action="store_true", help="Run the existing dedicated stock worker against the disposable database.")
    parser.add_argument("--stock-recovery-seconds", type=float, default=0,
                        help="Observe normal worker retries after a failed stock attempt for this long.")
    parser.add_argument("--continue-http-errors", action="store_true",
                        help="Record failed recurring HTTP requests and continue the workload at the configured cadence.")
    parser.add_argument("--planned-stock", action="store_true", help="Use the existing planned admission policy for the isolated topology probe.")
    parser.add_argument("--seconds-per-window", type=float, default=0, help="Minimum wall time of each workload window.")
    parser.add_argument("--pace-seconds", type=float, default=0, help="Pause between recurring Human and ACARS requests.")
    parser.add_argument("--scenario", choices=("human", "manual-auto", "otto-auto", "queued", "acars", "stock", "stock-only", "stock-human"),
                        default="stock")
    args = parser.parse_args()
    args.checkout = args.checkout.resolve()
    if (min(args.repeats, args.stress_repeats, args.humans, args.windows, *args.sizes) < 1
            or min(args.seconds_per_window, args.pace_seconds, args.stock_recovery_seconds, args.active, args.terminal_awbs) < 0 or args.output.exists()
            or args.single_only and args.mixed_only
            or args.planned_stock and not args.stock_worker_process or args.profile_stock and args.stock_worker_process
            or args.bridge_probe and (args.scenario != "stock" or not args.terminal_awbs or args.single_only)
            or (args.profile_http or args.manual_http) and not (args.http_matrix and args.single_only)):
        parser.error("Use a positive sample count and a fresh output file.")
    workload = None
    if args.warehouse_fixture:
        with gzip.open(args.warehouse_fixture, "rt") as stream:
            workload = json.load(stream)[args.mix]
        if max(args.sizes) > len(workload):
            parser.error("The warehouse fixture does not have enough AWBs.")
    elif args.mix not in ("electronics", "mixed"):
        parser.error("The selected mix requires a frozen warehouse fixture.")

    def stored_fixture(origin, count, *, mixed, stamp=FIXTURE_TIME):
        for item in deepcopy(workload[:count]):
            assert item["origin"] == origin
            item["data"]["deadline"] += stamp - FIXTURE_TIME
            yield item

    fixture_context = patch.dict(globals(), {"fixture": stored_fixture}) if workload is not None else nullcontext()
    source = "frozen warehouse" if workload is not None else "classification from checkout"
    # Do not fall back to the candidate's import roots in the upstream arm.
    sys.path[:] = [p for p in sys.path if p != str(Path(__file__).resolve().parents[1])]
    with fixture_context, TemporaryDirectory(dir=args.output.parent, prefix="electronics-perf-") as folder:
        if args.release_probes_only:
            sys.path.insert(0, str(args.checkout))
            os.environ.update(PAC_DATA_DIR=folder, PAC_STAGING="1")
            shutil.copyfile(args.checkout / "data/runways.json", Path(folder) / "runways.json")
            import app

            if Path(app.__file__).resolve().parent != args.checkout:
                raise RuntimeError("The packing probe imported an application outside its selected checkout.")
            result = release_probes(args.repeats, args.mix == "mixed", args.sizes, args.aircraft, args.stress_repeats,
                                    report_load_quality=args.report_load_quality)
            revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=args.checkout, text=True).strip()
            args.output.write_text(json.dumps(result | {"case": args.mix, "input": source, "counter": "calls only",
                                                         "revision": revision},
                                              indent=2, sort_keys=True) + "\n")
            return
        with patch.object(time, "time", return_value=uld.EPOCH), patch.object(uld, "SIZES", tuple(sorted(args.sizes))), \
                patch.object(uld, "AIRCRAFT", args.aircraft), patch.object(
                    uld, "seed", side_effect=lambda con, origin, final, **kw: seed(con, origin, final, args.mix == "mixed", **kw)):
            args.output.write_text(json.dumps(uld.run(args, Path(folder)) | {
                "case": args.mix, "input": source, "counter": "calls only", "active_target": args.active, "scenario": args.scenario,
                "humans": args.humans, "queue_automatic": args.queue_automatic, "profiled_http": args.profile_http,
                "manual_http": args.manual_http,
                "minimum_window_s": args.seconds_per_window, "pace_s": args.pace_seconds,
                "generation": generation_probes(args.repeats)}, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
