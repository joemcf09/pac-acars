"""Inspect and replay DC-02 markets offline with the app's bundled reference data."""
import argparse
from dataclasses import asdict
import json
from pathlib import Path
import sys
from statistics import median
from timeit import repeat
import tracemalloc

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import cargo_markets as markets

PAIRS = (("VHHH", "KCVG"), ("RJAA", "PANC"), ("SCEL", "KMIA"), ("EDDF", "KJFK"),
         ("PANC", "PABE"), ("EDDP", "LIMC"), ("KCVG", "KCLT"), ("ZSPD", "LIMC"))
PROFILES = {
    "neutral": markets.NEUTRAL,
    "pac-example": markets.PAC_EXAMPLE,
    "europe-example": {"EU": 80, "AS": 40, "NA": 15, "SA": 10, "OC": 5, "ME": 10, "AF": 15},
    "all-zero": dict.fromkeys(markets.REGION_NAMES, 0),
}
SEASON_CASES = (
    ("SCEL", "KMIA", "2026-12-04"), ("SCEL", "KMIA", "2027-01-10"), ("SCEL", "KMIA", "2027-06-01"),
    ("ENGM", "VHHH", "2026-12-04"), ("ENGM", "VHHH", "2027-12-04"), ("ENGM", "VHHH", "2027-06-01"),
    ("VHHH", "EDDP", "2026-11-25"), ("VHHH", "EDDP", "2026-09-20"),
    ("SKBO", "KMIA", "2027-02-05"),
)


def catalogue():
    raw = json.loads((markets.REFERENCE_PATH.parent / "routes.json").read_text(encoding="utf-8"))
    return markets.candidate_routes(raw)


def scenarios(routes):
    result = {}
    for name, values in PROFILES.items():
        model = markets.DemandModel(values, markets.scenario_date("2027-06-01"))
        result[name] = [markets.comparison(model, routes, a, b) for a, b in PAIRS]
    result["seasons"] = [
        {"date": day, "lanes": markets.comparison(
            markets.DemandModel(markets.NEUTRAL, markets.scenario_date(day)), routes, a, b)}
        for a, b, day in SEASON_CASES
    ]
    model = markets.DemandModel(markets.PAC_EXAMPLE, markets.scenario_date("2026-12-04"))
    return {"context": model.context(), "scenarios": result,
            "pac_example_budget": markets.ranked(model, routes, limit=10, budget_lbs=100_000, window_days=7)}


def benchmark(routes):
    model = markets.DemandModel(markets.NEUTRAL, markets.scenario_date("2026-12-04"))
    pair = ("VHHH", "EDDP")
    operations = {
        "reference_parse_and_validate": (lambda: markets.read_reference(markets.REFERENCE_PATH), 500),
        "warm_lane": (lambda: model.lane(*pair, routes[pair]), 10_000),
        "pair_breakdown_with_new_model": (
            lambda: markets.comparison(markets.DemandModel(markets.NEUTRAL, model.day), routes, *pair), 500),
        "catalogue_ranking_top_20": (
            lambda: markets.ranked(markets.DemandModel(markets.NEUTRAL, model.day), routes), 30),
    }
    times = {name: round(median(repeat(operation, number=count, repeat=3)) * 1e6 / count, 2)
             for name, (operation, count) in operations.items()}
    tracemalloc.start()
    data = markets.read_reference(markets.REFERENCE_PATH)
    retained, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return {"reference_bytes": markets.REFERENCE_PATH.stat().st_size, "reference_version": data["version"],
            "reference_retained_bytes": retained, "reference_peak_bytes": peak,
            "candidate_markets": len(routes), "median_microseconds": times}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    validator = sub.add_parser("validate", help="Validate provenance, ICAO/IATA mappings and coefficients")
    validator.add_argument("--reference", type=Path, default=markets.REFERENCE_PATH)
    sub.add_parser("scenarios", help="Replay the same versioned representative cases")
    sub.add_parser("benchmark", help="Time and measure memory for offline reference and scoring operations")
    commands = {key: sub.add_parser(key, help=help_text) for key, help_text in (
        ("airport", "Inspect one or more airport priors"), ("lane", "Compare both directions"),
        ("rank", "Rank listed scheduled markets and optionally distribute a fixed simulation budget"),
    )}
    for command in commands.values():
        command.add_argument("--date", required=True, type=markets.scenario_date)
        profile = command.add_mutually_exclusive_group()
        profile.add_argument("--profile", choices=PROFILES, default="neutral")
        profile.add_argument("--participation", type=json.loads, metavar="JSON",
                             help="Supply all seven existing region codes and values from 0 to 100")
    commands["airport"].add_argument("airports", nargs="+")
    commands["lane"].add_argument("origin")
    commands["lane"].add_argument("destination")
    commands["rank"].add_argument("--origin")
    commands["rank"].add_argument("--limit", type=int, default=20)
    commands["rank"].add_argument("--budget-lbs", type=float)
    commands["rank"].add_argument("--window-days", type=int)
    args = parser.parse_args()
    try:
        if args.command == "validate":
            data = markets.read_reference(args.reference)
            out = {"version": data["version"], "airport_overrides": len(data["airports"]),
                   "directional_overrides": len(data["trade_overrides"]), "sources": data["sources"]}
        elif args.command == "scenarios":
            out = scenarios(catalogue())
        elif args.command == "benchmark":
            out = benchmark(catalogue())
        else:
            values = PROFILES[args.profile] if args.participation is None else args.participation
            model = markets.DemandModel(values, args.date)
            out = model.context()
            if args.command == "airport":
                if len(args.airports) > 100:
                    raise ValueError("Inspect up to 100 airports at a time.")
                out["airports"] = [asdict(model.airport(markets.airport_code(code))) for code in args.airports]
            elif args.command == "lane":
                out["lanes"] = markets.comparison(model, catalogue(), markets.airport_code(args.origin),
                                                  markets.airport_code(args.destination))
            else:
                origin = markets.airport_code(args.origin) if args.origin else None
                out.update(markets.ranked(model, catalogue(), origin=origin, limit=args.limit,
                                          budget_lbs=args.budget_lbs, window_days=args.window_days))
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(out, indent=2, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
