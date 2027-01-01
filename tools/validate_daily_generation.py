"""Measure real stocking passes on a private, deterministic 24-hour catalogue fixture."""
from argparse import ArgumentParser
from contextlib import ExitStack, closing
from datetime import datetime, timedelta, timezone
from inspect import signature
import gzip
import json
import os
from pathlib import Path
from random import Random
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
DAY = 86400
EXPORTS = {"VHHH": (2_000_000, 150_000, 10), "ZSPD": (1_200_000, 125_000, 20),
           **dict.fromkeys(("RKSI", "RJAA", "ZGGG", "ZGSZ", "ZHCC"), (900_000, 60_000, 100))}


def configure(app, con, args, now):
    import cargo_management as management
    import legacy_otto_rotations as legacy
    import programme_catalogue

    settings = app.settings()
    config, _, _ = management.current(con, settings, app.cargo_orders.policy(settings))
    config["fields"].update(global_pct=100, hub_pct=100, station_pct=100)
    if args.fixture == "cold":
        config["overrides"] = {airport: {"capacity_lbs": 20_000_000} for airport in set(
            route[key]["icao"] for route in app.ROUTES.values() for key in ("origin", "destination"))}
    if args.case in "CDE":
        for station, (capacity, pounds, dest) in EXPORTS.items():
            row = config["overrides"].setdefault(station, {})
            row.update(origin_pct=175, dest_pct=dest)
            if args.fixture != "cold":
                row["capacity_lbs"] = capacity
            if args.case in "DE":
                row.update(organic_export_enabled=True, organic_export_lbs_day=pounds,
                    organic_export_additional=args.case == "E", organic_export_gateways=[],
                    organic_export_redistribute=False, organic_export_distribution={
                        "NA": 80, "EU": 10, "ME": 5, "SA": 5, "AS": 0, "AF": 0, "OC": 0})
    if args.fixture == "pressure":
        for station in ("VHHH", "ZSPD", "MPTO", "KCVG", "PANC", "LIMC"):
            config["overrides"].setdefault(station, {})["capacity_lbs"] = 30_000
    management.persist(con, "PAC0001", config, config, "save", "Isolated generation validation")
    if args.network == "legacy":
        if any(row["id"] == "R1" for row in programme_catalogue.catalogue(con)):
            legacy.review(con, vars(app), dict(id="R1", revision=1, types=["B748F"],
                stops=[dict(kind=kind, minutes=minutes) for kind, minutes in (
                    ("technical", 90), ("commercial", 120), ("technical", 75))]), "PAC0001", now)
    else:
        sys.path.insert(1, str(args.dc06_checkout / "tools"))
        import cargo_calibrate

        first = datetime.fromtimestamp(now, timezone.utc)
        cargo_calibrate.stage_timetable(con, app, first, first + timedelta(days=2), Random(args.seed),
                                       sampled_basic=None, basic_only=args.network == "basic")
        con.execute("UPDATE soc_operating_mode SET mode='soc' WHERE id=1")
    return config


def seed_stock(app, con, args, routes, now):
    if args.fixture not in ("partial", "pressure", "reserved"):
        return []
    picks = dict.fromkeys(("KCVG", "PANC", "MPTO", "VHHH", "ZSPD", "RKSI", "RJAA", "LIMC"))
    rng = Random(args.seed)
    for route in sorted(routes, key=lambda route: route["id"]):
        station = route["origin"]["icao"]
        if station in picks and picks[station] is None and route.get("aircraft"):
            picks[station] = route
    captain = dict(id="PAC0001", name="Isolated validation", rank="Dispatch")
    for origin, route in picks.items():
        if route is None:
            continue
        for _ in range(6 if args.fixture == "pressure" else 2):
            tender = dict(route, title=route.get("title") or route["id"], payload_lbs=20_000)
            app.cargo_orders.make_order(con, tender, app.FLEET, captain, rng, now-1800,
                admission=lambda *_: True, target_weight=3000, maximum_lbs=5500,
                payload_limit=lambda leg, code: app.stock_payload_limit(leg, code, con=con))
    if args.fixture == "reserved":
        for station in picks:
            con.execute("""UPDATE cargo_shipments SET claimed_by='VALIDATION-HOLD',claimed_until=?
                WHERE id=(SELECT id FROM cargo_shipments WHERE origin=? ORDER BY awb LIMIT 1)""", (now+2*DAY, station))
    return [dict(row) for row in con.execute("""SELECT origin,destination,SUM(gross_weight_lbs) AS pounds,
        COUNT(*) AS awbs,claimed_by IS NOT NULL AS held FROM cargo_shipments GROUP BY origin,destination,held""")]


def snapshot(con, period):
    markets = [dict(row) for row in con.execute("""SELECT * FROM cargo_daily_markets WHERE period=?
        ORDER BY origin,destination""", (period,))]
    strategic = [dict(row) for row in con.execute("""SELECT s.origin,s.destination,s.status,
        json_extract(s.data,'$.organic_export_path') path,SUM(s.gross_weight_lbs) pounds,COUNT(*) awbs
        FROM cargo_shipments s WHERE json_extract(s.data,'$.organic_export_path') IS NOT NULL
        AND s.created_at>=? AND s.created_at<? GROUP BY s.origin,s.destination,s.status,path""", (period*DAY,(period+1)*DAY))]
    inventory = [dict(row) for row in con.execute("""SELECT current_station, status, COUNT(*) awbs,
        SUM(gross_weight_lbs) pounds FROM cargo_shipments GROUP BY current_station,status""")]
    return dict(markets=markets, strategic=strategic, inventory=inventory)


def run(args):
    runtime = args.checkout.resolve()
    commit = subprocess.check_output(["git", "-C", str(runtime), "rev-parse", "HEAD"], text=True).strip()
    if args.output.exists() or args.audit_output and args.audit_output.exists():
        raise ValueError("Choose a fresh result path.")
    if args.audit_output and args.case not in "DE":
        raise ValueError("A strategic audit requires case D or E.")
    if args.reuse_fixed_legacy_plan and (args.network != "legacy" or args.days != 1):
        raise ValueError("Fixed-plan reuse is for single-day, unchanged legacy publications only.")
    sys.path.insert(0, str(runtime))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="daily-validation-", dir=args.output.parent) as data:
        os.environ.update(PAC_DATA_DIR=data, PAC_STAGING="1")
        import app
        import cargo_supply

        now = datetime(2026, 11, 10, tzinfo=timezone.utc).timestamp() + (args.seed % 45) * DAY
        settings = app.settings() | dict(unified_persistent_cargo=True, simplified_daily_cargo=True,
            cargo_orders_enabled=False, departure_backed_cargo=False, ordinary_cargo_enabled=True,
            strategic_cargo_enabled=args.case in "DE")
        app.save_json(app.SETTINGS_PATH, settings)
        with ExitStack() as stack:
            clock = stack.enter_context(patch.object(app.time, "time", return_value=now))
            with closing(app.db()) as con, con:
                config = configure(app, con, args, now)
                routes = app.commercial_connectivity(con, now, days=1)
                def original_payload(route, code):
                    return app.stock_payload_limit(route, code, con=con)

                payload = app.daily_stock_payload(con) if hasattr(app, "daily_stock_payload") else original_payload
                markets = app.cargo_daily.build(con, routes, app.FLEET, config, now, payload)
                expected = [{"origin": market.origin, "destination": market.destination, "target_lbs": market.target,
                             "reference_lbs": market.reference,
                             "references": getattr(market,"references",None), "factors": getattr(market,"factors",None)}
                            for market in markets.values()]
                initial = seed_stock(app, con, args, routes, now)
            if args.reuse_fixed_legacy_plan:
                stack.enter_context(patch.object(app, "commercial_connectivity", return_value=routes))
                stack.enter_context(patch.object(app.cargo_daily, "build", return_value=markets))
            ticks, reports = [], []
            duplicate_checks = []
            strategic_paths = []
            strategic_plan = cargo_supply.strategic_plan

            def last_plan(*pos, **kwargs):
                return strategic_plan(*pos, **kwargs, path_details=strategic_paths)

            for day in range(args.days):
                for tick in range(48):
                    clock.return_value = now + day*DAY + tick*app.cargo_orders.TICK_S
                    start, cpu = time.perf_counter(), time.process_time()
                    if (args.audit_output and day == args.days-1 and tick == 47
                            and "path_details" in signature(strategic_plan).parameters):
                        with patch.object(cargo_supply, "strategic_plan", last_plan):
                            result = app.stock_cargo_orders(background=True)
                    else:
                        result = app.stock_cargo_orders(background=True)
                    ticks.append(dict(day=day, tick=tick, elapsed_s=time.perf_counter()-start,
                                      cpu_s=time.process_time()-cpu, result=result))
                    if result is None:
                        raise RuntimeError(f"Stocking failed day {day} tick {tick}.")
                    print(f"{args.case}/{args.seed}/{args.network}/{args.fixture} day {day} tick {tick}: {result['created']}", flush=True)
                    if tick in (0,24,47):
                        repeated = app.stock_cargo_orders(background=True)
                        assert repeated == {"created": 0, "withdrawn": 0}, repeated
                        duplicate_checks.append(dict(day=day,tick=tick,result=repeated))
                    if tick == 24 and hasattr(app, "_legacy_daily_projection"):
                        app._legacy_daily_projection = None
                with closing(app.db()) as con:
                    reports.append(snapshot(con, int(now//DAY)+day))
            if args.audit_output:
                import strategic_warehouse_evidence

                with closing(app.db()) as con:
                    audit = strategic_warehouse_evidence.snapshot(app, con, routes, markets, config,
                                                                  clock.return_value, strategic_paths)
                with gzip.open(args.audit_output, "xt") as out:
                    json.dump(dict(runtime_commit=commit, seed=args.seed, case=args.case, **audit), out, separators=(",", ":"))
            report = dict(runtime_commit=commit, case=args.case, seed=args.seed, network=args.network,
                          fixture=args.fixture, start=now, expected_markets=expected, windows=ticks, days=reports,
                          settings=config, initial_inventory=initial, duplicate_checks=duplicate_checks,
                          reused_fixed_publication=args.reuse_fixed_legacy_plan)
    with gzip.open(args.output, "xt") as out:
        json.dump(report, out, separators=(",", ":"))


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--checkout", type=Path, default=ROOT)
    parser.add_argument("--dc06-checkout", type=Path)
    parser.add_argument("--case", choices=tuple("ABCDE"), required=True)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--network", choices=("legacy", "basic", "mixed"), default="legacy")
    parser.add_argument("--fixture", choices=("cold", "configured", "partial", "pressure", "reserved"), default="cold")
    parser.add_argument("--days", type=int, choices=(1, 2), default=1)
    parser.add_argument("--reuse-fixed-legacy-plan", action="store_true",
                        help="Reuse an immutable catalogue plan without changing writer or generation limits.")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--audit-output", type=Path, help="Write isolated strategic custody, gateway and packing evidence.")
    run(parser.parse_args())
