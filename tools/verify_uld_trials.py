"""Capture deterministic ULD releases and profile matched allocation checkouts."""

import argparse
from contextlib import closing, redirect_stdout
from copy import deepcopy
import cProfile
import gzip
import json
import os
from pathlib import Path
import pstats
import shutil
import sys
from tempfile import TemporaryDirectory
from time import perf_counter, process_time

ROOT = Path(__file__).resolve().parents[1]
if __package__:
    from tools import verify_electronics_uld as electronics
else:
    import verify_electronics_uld as electronics


def manifest_record(app, con, booking, sheet):
    import cargo_manifest
    import cargo_revenue
    import dispatch
    import economics
    import uld_load
    import volume

    room = booking["cargo_room_lbs"]
    carrier_booking = dict(booking, dispatch=sheet)
    quote = cargo_revenue.prepare(con, carrier_booking, app._airport_nm)
    types = app.FLEET
    paper = dispatch.paperwork(sheet, types, booking=carrier_booking)
    mission, aircraft = booking["mission"], booking["aircraft"]
    rules = app.economic_rules(app.settings(), con=con)
    distance = app._airport_nm(sheet["origin"]["icao"], sheet["destination"]["icao"])
    carrier_booking.update(economics.freight_terms(mission, aircraft, types, rules, distance), cargo_commercial=quote)
    estimate = economics.estimate(mission, aircraft, types, rules, distance, payload_lbs=sheet["totals"]["weight_lbs"],
                                  block_min=sheet["block_min"], booking=carrier_booking)
    return dict(positions=sheet["positions"], shipments=[
        dict(awb=s["awb"], pieces=s["pieces"], pounds=s["weight_lbs"], destination=s["destination"]["icao"],
             volume=s["awb_doc"]["vol_m3"], chargeable_kg=s["awb_doc"]["chg_kg"], shc=s["shc"],
             units=s["unit_details"]) for s in sheet["shipments"]],
        dg=sheet["dg"], totals=sheet["totals"], weights=sheet["weights"], cube=sheet["usable_cube"],
        loads=uld_load.consolidation_space(sheet, room, volume.effective_capacity_m3(types[booking["aircraft"]])),
        weights_for_billing=cargo_manifest.load_weights(sheet, quote), validation=dispatch.loadsheet_checks(paper["loadsheet"], paper["limits"]),
        notoc={"declarations": sheet["dg"], "revision": paper["form"]["notoc"]},
        projected_financials=cargo_revenue.project(quote) if quote else None,
        operating_estimate={key: estimate[key] for key in ("revenue", "costs", "total_cost", "profit")})


def frozen(app, con):
    import cargo_network
    import cargo_orders
    from tools import rjaa_uld_comparison as rjaa

    routes = app.scheduled_connectivity(con)

    def capture(booking, choices, pilot, room):
        accepted, rejected = [], {}
        for item in choices:
            try:
                app.build_dispatch_with_transfers(deepcopy(booking), [*accepted, item], preliminary=True,
                                                  room_lbs=room, captain=pilot)
            except ValueError as error:
                rejected[item["awb"]] = {"reason": getattr(error, "reason", None), "message": str(error)}
            else:
                accepted.append(item)
        preview = app.build_dispatch_with_transfers(deepcopy(booking), accepted, preliminary=True,
                                                    room_lbs=room, captain=pilot)
        final = app.build_dispatch_with_transfers(deepcopy(booking), accepted, room_lbs=room, captain=pilot)
        record = manifest_record(app, con, dict(booking, cargo_room_lbs=room), final)
        before_release = manifest_record(app, con, dict(booking, cargo_room_lbs=room), preview)
        assert before_release == record
        automatic = app.automatic_cargo(con, booking["mission"], booking["aircraft"], room=room,
                                        now=booking["requested_at"], eligible=choices)
        automatic_sheet = app.build_dispatch_with_transfers(deepcopy(booking), automatic, room_lbs=room, captain=pilot)
        return dict(accepted=[i["awb"] for i in accepted], rejected=rejected,
                    preliminary_matches_final=True, final=record,
                    automatic_selected=[i["awb"] for i in automatic],
                    automatic=manifest_record(app, con, dict(booking, cargo_room_lbs=room), automatic_sheet))

    reports = {}
    for route, room in electronics.ROUTES.items():
        booking = electronics.flight(app, route)
        con.execute("SAVEPOINT electronics_fixture")
        try:
            origin = booking["mission"]["origin"]["icao"]
            rjaa.store_fixture(con, list(electronics.fixture(origin)))
            choices = cargo_network.transfer_options(con, origin, "PANC", routes, now=electronics.NOW,
                                                     mission=booking["mission"], release_fields=True)
            reports[route] = capture(booking, choices, electronics.CAPTAIN, room)
        finally:
            con.execute("ROLLBACK TO electronics_fixture")
            con.execute("RELEASE electronics_fixture")
    for case in rjaa.SCENARIOS:
        with rjaa.fixture_warehouse(con, case) as items:
            route = app.ROUTES[rjaa.ROUTE]
            booking = dict(mission=cargo_orders.empty_offer(route), aircraft=rjaa.AIRCRAFT, requested_at=rjaa.NOW,
                           flight_number=rjaa.ROUTE, manifest_seed="ULD-01B.1 Narita comparison")
            choices = cargo_network.transfer_options(con, "RJAA", "PANC", routes, pilot_id=rjaa.CAPTAIN["id"],
                                                     now=rjaa.NOW, mission=booking["mission"], release_fields=True)
            order = {item["id"]: n for n, item in enumerate(items)}
            choices.sort(key=lambda i: order[i["id"]])
            reports[f"{rjaa.ROUTE}-{case}"] = capture(booking, choices, rjaa.CAPTAIN,
                                                     app.stock_payload_limit(route, rjaa.AIRCRAFT, con=con))
    return reports


def profile_functions(engine):
    stats = pstats.Stats(engine)
    rows = [{"file": Path(path).name, "line": line, "function": name, "calls": ncall,
             "time": round(local, 6), "cumulative": round(cumulative, 6)}
            for (path, line, name), (_, ncall, local, cumulative, _) in stats.stats.items()]
    return sorted(rows, key=lambda row: -row["cumulative"])


def profile(app, con, kind, count, *, aircraft="B748F", stored=None):
    import resource  # POSIX profiler only; the functional fixtures also run on Windows.
    from tools.rjaa_uld_comparison import store_fixture

    booking = electronics.flight(app, "PAC7001")
    items = stored[kind][:count] if stored is not None else electronics.fixture("VHHH", count, mixed=kind == "mixed")
    with con:
        store_fixture(con, list(items))
    calls = []
    con.set_trace_callback(lambda sql: calls.append(sql.split(maxsplit=1)[0].upper()))
    diagnostics = {}
    engine = cProfile.Profile()
    cpu, start = process_time(), perf_counter()
    selected = engine.runcall(app.automatic_cargo, con, booking["mission"], aircraft,
                              room=electronics.ROUTES["PAC7001"], now=electronics.NOW, diagnostics=diagnostics)
    elapsed, cpu = perf_counter() - start, process_time() - cpu
    from collections import Counter
    rows = profile_functions(engine)
    return dict(accepted=[i["awb"] for i in selected], rejected_trials=diagnostics,
                wall_s=elapsed, cpu_s=cpu, sql=Counter(calls), peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                function_calls=sum(row["calls"] for row in rows), functions=rows)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--checkout", type=Path, default=ROOT)
    cli.add_argument("--profile", choices=("electronics", "mixed"))
    cli.add_argument("--warehouse-fixture", type=Path, help="Read the same stored AWBs in each checkout.")
    cli.add_argument("--freeze-warehouse", action="store_true", help="Capture both corrected workloads for matched probes.")
    cli.add_argument("--count", type=int, default=640)
    args = cli.parse_args()
    sys.path.remove(str(ROOT))
    sys.path.insert(0, str(args.checkout.resolve()))
    with TemporaryDirectory(prefix="pac-uld-trials-") as directory, redirect_stdout(sys.stderr):
        os.environ.update(PAC_DATA_DIR=directory, PAC_STAGING="1")
        shutil.copyfile(args.checkout / "data/runways.json", Path(directory, "runways.json"))
        import app
        with closing(app.db()) as con, con:
            if args.freeze_warehouse:
                result = {kind: list(electronics.fixture("VHHH", 1000, mixed=kind == "mixed"))
                          for kind in ("electronics", "mixed")}
            elif args.profile:
                stored = None
                if args.warehouse_fixture:
                    with gzip.open(args.warehouse_fixture, "rt") as stream:
                        stored = json.load(stream)
                result = profile(app, con, args.profile, args.count, stored=stored)
            else:
                result = frozen(app, con)
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
