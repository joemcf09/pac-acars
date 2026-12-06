"""Compare PAC's previous and volume-driven live mission generation with paired draws.

Run from the repository with the normal server dependencies installed:
    python tools/compare_cargo_generation.py --missions 10000 --seed 72026
"""
import argparse
from collections import Counter, defaultdict
from contextlib import redirect_stdout
from dataclasses import dataclass
import os
from pathlib import Path
import random
import shutil
from statistics import mean, median, quantiles
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import economics
import missiongen
import shipments
import volume

ON = {"volumetric_loading": True}
OFF = {"volumetric_loading": False}


@dataclass
class Flight:
    aircraft: str
    commodity: str
    sector: str
    distance_nm: float
    loaded_lbs: int
    published_weight_pct: float
    published_volume_pct: float
    loaded_weight_pct: float
    loaded_volume_pct: float
    nearer_capacity: str
    generation_limit: str
    booked_cap: bool
    revenue: int
    cost: int
    profit: int
    margin: float
    awb_freight: float


def measure(app, mission, code, index, proposed):
    ac = app.FLEET[code]
    origin, dest = mission["origin"], mission["destination"]
    distance = app.gc_distance_nm(origin["lat"], origin["lon"], dest["lat"], dest["lon"])
    fitted = volume.booking_mission(dict(mission, id=f"COMPARE{index}"), code, app.FLEET, ON)
    booking = {"mission": fitted, "aircraft": code, "flight_number": "PAC7000",
               "requested_at": 1_795_000_000, "manifest_seed": f"COMPARE|{index}"}
    import dispatch
    manifest = shipments.enrich(dispatch.generate(booking, app.FLEET, {"name": "PAC Test"}))
    physical_lbs, manifested_m3 = volume.consignment(manifest)
    capacity = volume.capacity_m3(ac)
    max_lbs = ac["max_payload_lbs"]
    published_lbs = mission["payload_lbs"]
    published_m3 = published_lbs / volume.LB_PER_KG / volume.mission_density(mission)
    physical_weight_factor = physical_lbs / max_lbs
    physical_volume_factor = manifested_m3 / capacity
    if proposed:
        booking.update(freight_rate=economics.freight_rate(fitted, ac, ON, distance), dispatch=manifest)
    result = economics.estimate(fitted, code, app.FLEET, ON, distance, payload_lbs=physical_lbs, booking=booking)
    return Flight(
        code, mission["cargo"], shipments.sector_for(mission["cargo"]), distance, int(physical_lbs),
        100 * published_lbs / max_lbs, 100 * published_m3 / capacity, 100 * physical_weight_factor,
        100 * physical_volume_factor, "volume" if physical_volume_factor > physical_weight_factor else "weight",
        (mission.get("volume_plan") or {}).get("limited_by", "legacy"), bool(fitted.get("volume_cap")),
        result["revenue"], result["total_cost"], result["profit"], result["margin"],
        sum((s.get("awb_doc") or {}).get("freight", 0) for s in manifest["shipments"]),
    )


def paired_missions(app, count, seed):
    import va

    # Sample the live scenario catalog across a year using board weights and the fraction of the year in season.
    scenarios = [s for s in missiongen.SCENARIOS if not s.get("ferry")]
    weights = [s["weight"] * (1.6 * len(s["months"]) / 12 if s["months"] else 1) for s in scenarios]
    draws = random.Random(seed)
    left, right = [], []
    failed = 0
    original = va.C["settings"]
    try:
        while len(left) < count:
            scenario = draws.choices(scenarios, weights)[0]
            scenario = dict(scenario, cargo=[draws.choice(scenario["cargo"])])
            pair_seed = draws.getrandbits(64)
            va.C["settings"] = lambda: OFF
            old = va._scenario_mission(random.Random(pair_seed), scenario, None, "KCVG", set())
            if not old:
                failed += 1
                continue
            va.C["settings"] = lambda: ON
            new = va._scenario_mission(random.Random(pair_seed), scenario, None, "KCVG", set())
            assert new is not None, scenario["key"]
            code = old["aircraft"][0]
            assert (code, old["origin"], old["destination"]) == (new["aircraft"][0], new["origin"], new["destination"])
            index = len(left)
            left.append(measure(app, old, code, index, proposed=False))
            right.append(measure(app, new, code, index, proposed=True))
    finally:
        va.C["settings"] = original
    return left, right, failed


def averages(rows):
    return "/".join(f"{value:,.0f}" for value in (
        mean(r.revenue for r in rows), mean(r.cost for r in rows), mean(r.profit for r in rows)))


def distribution(rows):
    loads = [r.loaded_lbs for r in rows]
    p10, _, _, _, _, _, _, _, p90 = quantiles(loads, n=10, method="inclusive") if len(loads) > 1 else loads * 9
    return f"{p10:,.0f} / {median(loads):,.0f} / {p90:,.0f}"


def report(old, new, failed, seed, by_commodity):
    print(f"{len(old):,} paired missions per model with seed {seed} ({failed:,} rejected draws with no feasible legacy leg).")
    print("\n| Metric | Existing | Proposed |\n| --- | ---: | ---: |")
    for name, key in (
        ("Published weight load %", "published_weight_pct"), ("Published volume load %", "published_volume_pct"),
        ("Manifested weight load %", "loaded_weight_pct"), ("Manifested volume load %", "loaded_volume_pct"),
    ):
        print(f"| {name}, mean / median | " + " | ".join(
            f"{mean(getattr(r, key) for r in rows):.1f} / {median(getattr(r, key) for r in rows):.1f}"
            for rows in (old, new)) + " |")
    for name, predicate in (
        ("Manifest closer to volume capacity", lambda r: r.nearer_capacity == "volume"),
        ("Manifest closer to weight capacity", lambda r: r.nearer_capacity == "weight"),
        ("Booking volume caps", lambda r: r.booked_cap),
        ("Projected profitable flights", lambda r: r.profit > 0),
    ):
        print(f"| {name} | " + " | ".join(f"{sum(map(predicate, rows)) / len(rows):.1%}" for rows in (old, new)) + " |")
    for name in ("revenue", "cost", "profit", "margin"):
        places = 1 if name == "margin" else 0
        print(f"| Mean {name} | " + " | ".join(f"{mean(getattr(r, name) for r in rows):,.{places}f}" for rows in (old, new)) + " |")
    print("| Weighted margin | " + " | ".join(
        f"{sum(r.profit for r in rows) / sum(r.revenue for r in rows):.1%}" for rows in (old, new)) + " |")
    print(f"| Mean proposed AWB retail freight | — | {mean(r.awb_freight for r in new):,.0f} |")
    print("\nProposed generation bounds:", dict(sorted(Counter(r.generation_limit for r in new).items())))
    groups_to_report = [
        ("Aircraft", lambda r: r.aircraft), ("Cargo sector", lambda r: r.sector),
        ("Distance band", lambda r: "< 750 nm" if r.distance_nm < 750 else "750–2,499 nm" if r.distance_nm < 2500 else "≥ 2,500 nm"),
    ]
    if by_commodity:
        groups_to_report.append(("Cargo commodity", lambda r: r.commodity))
    for title, group in groups_to_report:
        groups = defaultdict(lambda: ([], []))
        for a, b in zip(old, new):
            assert group(a) == group(b)
            groups[group(a)][0].append(a)
            groups[group(b)][1].append(b)
        print(f"\n| {title} | Pairs | Existing payload lb P10 / median / P90 | Proposed payload lb P10 / median / P90 | Existing mean revenue/cost/profit | Proposed mean revenue/cost/profit | Proposed raw AWB freight mean |")
        print("| --- | ---: | ---: | ---: | ---: | ---: | ---: |")
        for value, (a, b) in sorted(groups.items()):
            print(f"| {value} | {len(a):,} | {distribution(a)} | {distribution(b)} | {averages(a)} | {averages(b)} | {mean(r.awb_freight for r in b):,.0f} |")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--missions", type=int, default=10_000, help="paired missions to generate per model")
    parser.add_argument("--seed", type=int, default=72026)
    parser.add_argument("--by-commodity", action="store_true", help="include a row for each cargo description")
    args = parser.parse_args()
    if args.missions < 1:
        parser.error("--missions must be positive")
    with tempfile.TemporaryDirectory(prefix="pac-compare-cargo-") as directory:
        os.environ["PAC_DATA_DIR"] = directory
        shutil.copy2(ROOT / "data" / "runways.json", directory)
        with redirect_stdout(sys.stderr):
            import app
        report(*paired_missions(app, args.missions, args.seed), seed=args.seed, by_commodity=args.by_commodity)


if __name__ == "__main__":
    main()
