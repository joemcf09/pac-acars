"""Replay Phase 1's matched missions against the density refinement and sample type/commodity pairs.

Run with PAC's Python dependencies. Pass Phase 1's mission_rows.csv.gz to control route,
lead aircraft, cargo, scenario load draw, shipment cap, and dispatch seed.
"""
import argparse
from collections import defaultdict
from contextlib import redirect_stdout
import csv
import gzip
import os
from pathlib import Path
import random
import shutil
from statistics import mean, median, quantiles, stdev
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import dispatch
import economics
import missiongen
import shipments
import va
import volume

ON = {"volumetric_loading": True}
AIRCRAFT = ("B738F", "B752F", "B763F", "B77F", "B744F")
COMMODITIES = ("Cross-border e-commerce parcels", "Fresh-cut roses", "Fresh produce",
               "Mail bags", "Industrial machinery", "Bottled drinking water")


class ScenarioDraws(random.Random):
    def __init__(self, seed, draws=()):
        super().__init__(seed)
        self.draws = draws
        self.used = []

    def uniform(self, low, high):
        value = super().uniform(low, high)
        if self.draws:
            reference = self.draws[len(self.used)]
            assert (low, high) == reference[:2]
            value = reference[2]
        self.used.append((low, high, value))
        return value


def measure(app, mission, code, seed, identity, *, charter_candidate=False):
    ac = app.FLEET[code]
    mission = volume.prepare_mission(dict(mission, id=identity), ac, ON)
    mission = volume.booking_mission(mission, code, app.FLEET, ON)
    o, d = mission["origin"], mission["destination"]
    distance = app.gc_distance_nm(o["lat"], o["lon"], d["lat"], d["lon"])
    terms = economics.freight_terms(mission, code, app.FLEET, ON, distance)
    booking = {"mission": mission, "aircraft": code, "flight_number": "PAC7000", "manifest_seed": seed,
               "requested_at": 1_795_000_000, **terms}
    booking["dispatch"] = shipments.enrich(dispatch.generate(booking, app.FLEET, {"name": "PAC Test"}))
    weight, cube = volume.consignment(booking["dispatch"])
    result = economics.estimate(mission, code, app.FLEET, ON, distance, booking=booking)
    rated = volume.capacity_m3(ac)
    effective = volume.effective_capacity_m3(ac)
    assert abs(effective - rated * volume.UTILISATION) < 1e-8
    sensitivity = {}
    if charter_candidate:
        dedicated = dict(mission, charter={"dedicated_aircraft": True})
        charter_terms = economics.freight_terms(dedicated, code, app.FLEET, ON, distance)
        charter = economics.estimate(dedicated, code, app.FLEET, ON, distance, booking={**booking, **charter_terms})
        assert charter["total_cost"] == result["total_cost"]
        sensitivity = {"charter_floor_usd": charter_terms["reservation_floor_usd"], "charter_revenue": charter["revenue"],
                       "charter_profit": charter["profit"]}
    return {"aircraft": code, "commodity": mission["cargo"], "scenario": mission["scenario"],
            "origin": o["icao"], "destination": d["icao"], "payload_lbs": weight,
            "rated_m3": rated, "usable_m3": effective,
            "density_kg_m3": volume.mission_density(mission), "weight_pct": 100 * weight / ac["max_payload_lbs"],
            "volume_rated_pct": 100 * cube / rated, "volume_usable_pct": 100 * cube / effective,
            "target_usable_pct": (mission.get("volume_plan") or {}).get("target_volume_factor", 0) * 100,
            "revenue": result["revenue"], "cost": result["total_cost"], "profit": result["profit"],
            "volume_cap": bool(mission.get("volume_cap")), "generation_limit": (mission.get("volume_plan") or {}).get("limited_by", "fixed"),
            "nearer_rated_volume": cube / rated > weight / ac["max_payload_lbs"],
            "nearer_usable_volume": cube / effective > weight / ac["max_payload_lbs"], **sensitivity}


def write_csv(path, rows):
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def controlled(app, reference, output, dedicated):
    with gzip.open(reference, "rt", newline="", encoding="utf-8") as stream:
        before = [r for r in csv.DictReader(stream) if r["arm"] == "matched"]
    scenarios = [s for s in missiongen.SCENARIOS if not s.get("ferry")]
    weights = [s["weight"] * (1.6 * len(s["months"]) / 12 if s["months"] else 1) for s in scenarios]
    draws = random.Random(72026)
    pairs = []
    charter_rows = []
    for ref in before:
        while True:
            scenario = draws.choices(scenarios, weights)[0]
            scenario = dict(scenario, cargo=[draws.choice(scenario["cargo"])])
            seed = draws.getrandbits(64)
            legacy_rng = ScenarioDraws(seed)
            va.C["settings"] = lambda: {}
            legacy = va._scenario_mission(legacy_rng, scenario, None, "KCVG", set())
            if legacy:
                break
        replay = ScenarioDraws(seed, legacy_rng.used)
        va.C["settings"] = lambda: ON
        mission = va._scenario_mission(replay, scenario, None, "KCVG", set())
        assert replay.used == legacy_rng.used
        code = mission["aircraft"][0]
        assert (code, mission["cargo"], mission["scenario"], mission["origin"]["icao"], mission["destination"]["icao"]) == (
            ref["aircraft"], ref["commodity"], ref["scenario"], ref["origin"], ref["destination"])
        assert replay.used[0][2] * 100 == float(ref["load_draw_pct"])
        assert replay.used[1][2] * 100 == float(ref["shipment_cap_draw_pct"])
        n = ref["pair"]
        candidate = mission["scenario"] in dedicated
        after = measure(app, mission, code, f"COMPARE|{n}", f"COMPARE{n}", charter_candidate=candidate)
        assert bool(after["target_usable_pct"]) == (ref["eligibility"] == "eligible")
        if candidate:
            charter_rows.append({"pair": n, "scenario": after["scenario"], "cost": after["cost"],
                                 "no_floor_revenue": after["revenue"], "no_floor_profit": after["profit"],
                                 **{key: after.pop(key) for key in ("charter_floor_usd", "charter_revenue", "charter_profit")}})
        pairs.append({"pair": n, "eligibility": ref["eligibility"], **after,
                      **{f"before_{key}": float(ref[reference_key]) for key, reference_key in (
                          ("payload_lbs", "physical_lbs"), ("density_kg_m3", "planned_density_kg_m3"),
                          ("weight_pct", "weight_pct"), ("volume_rated_pct", "volume_rated_pct"),
                          ("volume_usable_pct", "volume_effective_pct"), ("volume_cap", "booking_volume_cap"),
                          ("nearer_rated_volume", "nearer_rated_volume"), ("nearer_usable_volume", "nearer_effective_volume"),
                          ("revenue", "tariff_revenue"), ("cost", "operating_cost"), ("profit", "tariff_profit"))}})
        if len(pairs) % 1000 == 0:
            print(f"{len(pairs):,} matched missions", flush=True)
    write_csv(output / "matched_missions.csv", pairs)
    for label in ("all", "eligible", "excluded_fixed_consignment"):
        rows = pairs if label == "all" else [r for r in pairs if r["eligibility"] == label]
        print(label, len(rows))
        for key in ("weight_pct", "volume_rated_pct", "volume_usable_pct", "volume_cap", "revenue", "cost", "profit"):
            print(f"  {key} {mean(r['before_' + key] for r in rows):.3f} → {mean(r[key] for r in rows):.3f}")
        for key in ("weight_pct", "volume_rated_pct", "volume_usable_pct"):
            print(f"  median {key} {median(r['before_' + key] for r in rows):.3f} → {median(r[key] for r in rows):.3f}")
        for key in ("nearer_rated_volume", "nearer_usable_volume"):
            print(f"  {key} {mean(r['before_' + key] for r in rows):.2%} → {mean(r[key] for r in rows):.2%}")
        print(f"  margin {mean(r['before_profit'] for r in rows) / mean(r['before_revenue'] for r in rows):.2%}"
              f" → {mean(r['profit'] for r in rows) / mean(r['revenue'] for r in rows):.2%}")
        print(f"  profitable {mean(r['before_profit'] > 0 for r in rows):.2%} → {mean(r['profit'] > 0 for r in rows):.2%}")
        for key in ("volume_rated_pct", "volume_usable_pct"):
            print(f"  over {key} {mean(r['before_' + key] > 100 for r in rows):.2%} → {mean(r[key] > 100 for r in rows):.2%}")
    if charter_rows:
        write_csv(output / "charter_sensitivity.csv", charter_rows)
        lifted = sum(r["charter_revenue"] > r["no_floor_revenue"] for r in charter_rows)
        print(f"95% floor sensitivity for {len(charter_rows):,} assumed dedicated bookings ({lifted:,} floors bind)")
        for key in ("revenue", "profit"):
            print(f"  mean {key} {mean(r['no_floor_' + key] for r in charter_rows):,.2f}"
                  f" → {mean(r['charter_' + key] for r in charter_rows):,.2f}")
        print(f"  profitable {mean(r['no_floor_profit'] > 0 for r in charter_rows):.2%}"
              f" → {mean(r['charter_profit'] > 0 for r in charter_rows):.2%}")


def profiles(app, count, output):
    va.C["settings"] = lambda: ON
    groups = defaultdict(list)
    for code in AIRCRAFT:
        for cargo in COMMODITIES:
            scenario = {"key": "refinement_validation", "category": "Express", "priority": "Standard",
                        "from": ("KCVG",), "to": ("KMIA",), "types": [code], "cargo": [cargo], "load": (0.45, 0.95),
                        "titles": ["Cargo validation"], "briefs": ["Ship {cargo}."]}
            for i in range(count):
                rng = random.Random(f"PHASE3-COMMON-DRAWS|{i}")
                mission = va._scenario_mission(rng, scenario, None, "KCVG", set(), origin="KCVG", dest="KMIA")
                row = measure(app, mission, code, f"PROFILE|{i}", f"PROFILE{i}")
                groups[code, cargo].append({"draw": i, **row, "binding_limit": mission["volume_plan"]["limited_by"]})
    write_csv(output / "aircraft_profile_draws.csv", [row for group in groups.values() for row in group])
    summary = []
    for (code, cargo), rows in groups.items():
        entry = {"aircraft": code, "commodity": cargo, "n": len(rows),
                 "structural_cap_pct": round(100 * mean(r["binding_limit"] == "weight" for r in rows), 2)}
        for key in ("payload_lbs", "density_kg_m3", "weight_pct", "volume_rated_pct", "volume_usable_pct"):
            a = [r[key] for r in rows]
            p10, *_, p90 = quantiles(a, n=10, method="inclusive")
            for label, value in (("mean", mean(a)), ("p10", p10), ("median", median(a)), ("p90", p90), ("sd", stdev(a))):
                entry[f"{key}_{label}"] = round(value, 2)
        summary.append(entry)
    write_csv(output / "aircraft_profile_summary.csv", summary)
    print(f"{len(groups)} aircraft and commodity combinations, {count:,} draws each")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phase1", type=Path, help="Phase 1 mission_rows.csv.gz")
    parser.add_argument("--phase2-classification", type=Path, help="Phase 2 commercial_scenario_classification.csv for an optional floor sensitivity")
    parser.add_argument("--profiles", type=int, default=0, help="number of draws per aircraft/commodity combination")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not args.phase1 and args.profiles < 2:
        parser.error("provide --phase1 or --profiles with at least 2 draws")
    dedicated = set()
    if args.phase2_classification:
        with args.phase2_classification.open(newline="", encoding="utf-8") as stream:
            dedicated = {r["scenario"] for r in csv.DictReader(stream)
                         if r["assessment_assumption"] == "dedicated_proxy_requires_confirmed_reservation"}
        if not args.phase1 or not dedicated:
            parser.error("the floor sensitivity needs --phase1 and at least one dedicated candidate in the classification")
    args.output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="pac-cargo-refine-") as directory:
        os.environ["PAC_DATA_DIR"] = directory
        shutil.copy2(ROOT / "data" / "runways.json", directory)
        with redirect_stdout(sys.stderr):
            import app
        if args.phase1:
            controlled(app, args.phase1, args.output, dedicated)
        if args.profiles >= 2:
            profiles(app, args.profiles, args.output)


if __name__ == "__main__":
    main()
