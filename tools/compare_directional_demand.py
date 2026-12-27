"""Compare legacy, neutral, limited, and global scheduled cargo and matched live attempts."""
import argparse
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
import csv
import gzip
import json
import os
from pathlib import Path
import random
import shutil
from statistics import mean, median, quantiles
import sys
import tempfile
import time
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import cargo_demand
import dispatch
import economics
import missiongen
import shipments
import va
import volume

RULES = {"volumetric_loading": True}
LIMITED = {"AS": {"NA": 1.25, "EU": 1.25}, "NA": {"AS": .45, "EU": 1.0},
           "EU": {"AS": .55, "NA": .95, "SA": .85}, "SA": {"EU": 1.1}}
EXAMPLES = {
    frozenset(pair.split("-")) for pair in (
        "VHHH-PANC", "RJAA-KLAX", "VHHH-LIMC", "KCVG-EDDF", "KCVG-KCLT", "LIMC-EDDP", "VHHH-RCTP",
    )
}


def load_policies():
    config = json.loads(cargo_demand.CONFIG_PATH.read_text(encoding="utf-8"))
    return (cargo_demand.parse_policy(dict(config, version="neutral", multipliers={})),
            cargo_demand.parse_policy(dict(config, version="limited", multipliers=LIMITED)),
            cargo_demand.parse_policy(config))


def measure(app, mission, code, seed, distance=None):
    aircraft = app.FLEET[code]
    mission = app.fit_mission(mission, code, rules=RULES)
    dist = distance if distance is not None else mission["distance_nm"]
    booking = {"mission": mission, "aircraft": code, "flight_number": mission["id"], "manifest_seed": seed,
               "requested_at": 1795000000, **economics.freight_terms(mission, code, app.FLEET, RULES, dist)}
    booking["dispatch"] = shipments.enrich(dispatch.generate(booking, app.FLEET, {"name": "Demand comparison"}))
    lbs, cube = volume.consignment(booking["dispatch"])
    rated, usable = volume.capacity_m3(aircraft), volume.effective_capacity_m3(aircraft)
    result = economics.estimate(mission, code, app.FLEET, RULES, dist, booking=booking)
    return {"manifest_lbs": lbs, "manifest_m3": cube, "rated_m3": rated or 0, "usable_m3": usable or 0,
            "weight_factor": lbs / aircraft["max_payload_lbs"],
            "rated_factor": cube / rated if rated else "",
            "usable_factor": cube / usable if usable else "",
            "spare_lbs": max(0, min(aircraft["max_payload_lbs"], app.scheduled_payload_limit(mission, code)) - lbs),
            "spare_m3": max(0, usable - cube) if usable else "",
            "widebody": economics.is_wide(code, aircraft), "chargeable_kg": result.get("chargeable_weight_kg", ""),
            "revenue": result["revenue"], "cost": result["total_cost"], "profit": result["profit"],
            "specialist": economics.specialist(mission), "cube_exceedance": bool(usable and cube > usable + .01)}


def measure_key(mission, seed, code):
    return (mission["payload_lbs"], tuple(mission["aircraft"]), seed, code,
            (mission.get("cargo_density") or {}).get("kg_m3"))


def row(arm, source, pair, date_, mission, eligible, demand, quote, **extra):
    origin, dest = (mission[end]["icao"] for end in ("origin", "destination"))
    return dict(arm=arm, source=source, sample=pair, date=date_, id=mission["id"],
                origin=origin, destination=dest, origin_region=cargo_demand.market_region(origin),
                destination_region=cargo_demand.market_region(dest), scenario=mission.get("scenario", ""),
                cargo=mission["cargo"], eligible=eligible, offered_lbs=mission.get("payload_lbs", ""),
                recommendations=",".join(mission["aircraft"]), multiplier=demand.get("multiplier", 1.0),
                target=demand.get("adjusted_target_volume_factor", (mission.get("volume_plan") or {}).get("target_volume_factor", "")),
                saturated=demand.get("adjusted_target_volume_factor", 0) >= 1.0,
                generation_limit=demand.get("limited_by", (mission.get("volume_plan") or {}).get("limited_by", "")),
                fallback=mission.get("demand_fallback") or demand.get("fallback") or "",
                density_kg_m3=(mission.get("cargo_density") or {}).get("kg_m3", ""), **extra, **quote)


def scheduled_rows(app, dates, neutral, limited, global_):
    context = ["A", "B0", "B", "C", "D"]
    catalogue = [(route, "scheduled") for route in app.ROUTES.values()]
    # Matched synthetic examples share the same aircraft, cargo, nominal load and route length in both directions.
    for a, b in (("VHHH", "PANC"), ("RJAA", "KLAX"), ("VHHH", "LIMC"), ("KCVG", "EDDF"),
                 ("KCVG", "KCLT"), ("LIMC", "EDDP"), ("VHHH", "RCTP")):
        o, d = app.airport_obj(a), app.airport_obj(b)
        dist = round(app.gc_distance_nm(o["lat"], o["lon"], d["lat"], d["lon"]))
        code = "B77F" if dist > 1000 else "B738F"
        for origin, dest in ((o, d), (d, o)):
            catalogue.append(({"id": f"AUDIT-{origin['icao']}-{dest['icao']}", "origin": origin, "destination": dest,
                               "category": "Scheduled", "aircraft": [code], "distance_nm": dist,
                               "payload_lbs": 130000 if code == "B77F" else 30000, "title": "Matched scheduled comparison",
                               "briefing": "Matched scheduled comparison.", "cargo": "Cross-border e-commerce parcels",
                               "priority": "Standard"}, "matched_sector"))
    for route, source in catalogue:
        eligible = cargo_demand.scheduled_eligible(route, global_)
        cached = {}
        reference = cargo_demand.scheduled_offer(route, neutral, dates[0], app.FLEET, app.AIRPORTS, app.scheduled_payload_limit, daily=False)
        for day in dates:
            for arm, policy in zip(context, (None, neutral, neutral, limited, global_)):
                offer = reference if arm == "B0" else cargo_demand.scheduled_offer(route, policy, day, app.FLEET, app.AIRPORTS, app.scheduled_payload_limit)
                demand = offer.get("scheduled_demand") or {}
                # Primary estimates use each arm's representative offer when present. An additional fixed-type
                # projection isolates cargo quantity from the change in representative aircraft.
                lead = demand.get("reference_aircraft") or route["aircraft"][0]
                matched_code = (reference.get("scheduled_demand") or {}).get("reference_aircraft") or lead
                seed = f"PRE|{route['id']}|audit|{day}" if demand and arm != "B0" else f"PRE|{route['id']}|audit"
                k = measure_key(offer, seed, lead)
                if k not in cached:
                    cached[k] = measure(app, offer, lead, seed)
                fixed_key = measure_key(offer, seed, matched_code)
                if fixed_key not in cached:
                    cached[fixed_key] = measure(app, offer, matched_code, seed)
                matched = cached[fixed_key]
                yield row(arm, source, route["id"], day, offer, eligible, demand, cached[k], aircraft=lead,
                          matched_type=matched_code, matched_lbs=matched["manifest_lbs"],
                          matched_revenue=matched["revenue"], matched_cost=matched["cost"],
                          matched_profit=matched["profit"], rejection="")


def live_rows(app, attempts, seed, neutral, limited, global_):
    draw = random.Random(seed)
    scenarios = missiongen.SCENARIOS
    weights = [s["weight"] * (1.6 * len(s["months"]) / 12 if s["months"] else 1) for s in scenarios]
    for index in range(attempts):
        scenario = draw.choices(scenarios, weights)[0]
        location, flight_seed = draw.choice(va.LIVE_HUBS), draw.getrandbits(64)
        base = va._scenario_mission(random.Random(flight_seed), scenario, None, location, set(), demand_context=(RULES, None))
        if not base:
            for arm in "ABCD":
                yield dict(arm=arm, source="live", sample=index, scenario=scenario["key"],
                           eligible=bool(scenario.get("market_driven")), rejection="baseline_no_offer")
            continue
        origin, dest = (base[end]["icao"] for end in ("origin", "destination"))
        lead = base["aircraft"][0]
        cached = {}
        for arm, policy in zip("ABCD", (None, neutral, limited, global_)):
            # Force the observed baseline route and keep the lead. The same seed draws the
            # same commodity, target, shipment limit, and density in all four arms.
            def same_lead(rng, *unused):
                return lead
            with patch.object(va, "_pick_type", same_lead):
                offer = va._scenario_mission(random.Random(flight_seed), scenario, None, location, set(), origin, dest,
                                             demand_context=(RULES, policy))
            if not offer:
                yield dict(arm=arm, source="live", sample=index, origin=origin, destination=dest, scenario=scenario["key"],
                           eligible=bool(scenario.get("market_driven")), rejection="matched_no_offer")
                continue
            offer["id"] = f"PAC-AUDIT-{index}"
            p = (offer.get("volume_plan") or {}).get("directional_demand") or {}
            if arm == "A":
                a_offer = offer
            if arm == "B":
                assert {k: v for k, v in a_offer.items() if k != "volume_plan"} == {k: v for k, v in offer.items() if k != "volume_plan"}
            seed_ = f"PRE|matched-live|{index}"
            k = measure_key(offer, seed_, lead)
            if k not in cached:
                cached[k] = measure(app, offer, lead, seed_)
            yield row(arm, "live", index, "", offer, bool(scenario.get("market_driven") and offer.get("volume_plan")),
                      {**p, "limited_by": (offer.get("volume_plan") or {}).get("limited_by", "")},
                      cached[k], aircraft=lead, rejection="")


def summarize(rows):
    accepted = [r for r in rows if not r.get("rejection")]
    rejected = len(rows) - len(accepted)
    losses = [r["profit"] for r in accepted if r["profit"] < 0]
    result = {"attempts": len(rows), "rejected": rejected, "eligible": sum(x["eligible"] for x in accepted),
              "nonneutral": sum(x["multiplier"] != 1 for x in accepted),
              "saturated": sum(x["saturated"] for x in accepted),
              "cube_exceedance": sum(x["cube_exceedance"] for x in accepted),
              "specialist": sum(x["specialist"] for x in accepted),
              "losses": len(losses), "mean_loss": round(mean(losses)) if losses else 0,
              "median_loss": round(median(losses)) if losses else 0,
              "fallbacks": counts(accepted, "fallback"), "generation_limits": counts(accepted, "generation_limit")}
    for k in ("revenue", "cost", "profit"):
        result[k] = round(sum(r[k] for r in accepted))
    result["margin_pct"] = round(result["profit"] / (result["revenue"] or 1) * 100, 2)
    for k in ("target", "manifest_lbs", "chargeable_kg", "weight_factor", "rated_factor", "usable_factor", "spare_lbs", "spare_m3", "daily_payload_sd"):
        values = [r[k] for r in accepted if r.get(k, "") != ""]
        if values:
            p10, p50, p90 = (quantiles(values, n=10)[i] for i in (0, 4, 8)) if len(values) > 1 else (values[0],) * 3
            result[k] = [round(v, 3) for v in (mean(values), p10, p50, p90)]
    return result


def counts(rows, field):
    from collections import Counter
    return dict(Counter(x[field] for x in rows if x.get(field)))


def report(rows):
    from statistics import pstdev
    arms = defaultdict(list)
    lanes = defaultdict(list)
    aircraft = defaultdict(list)
    dates = defaultdict(list)
    matched = defaultdict(dict)
    route_examples = defaultdict(list)
    for r in rows:
        arms[r["source"], r["arm"]].append(r)
        if r.get("rejection"):
            continue
        matched[r["source"], r["sample"], r["date"]][r["arm"]] = r
        lanes[r["source"], r["arm"], f'{r["origin_region"]}→{r["destination_region"]}'].append(r)
        aircraft[r["source"], r["arm"], "widebody" if r["widebody"] else "narrowbody"].append(r)
        if r["source"] != "live":
            dates[r["source"], r["arm"], r["sample"]].append(r["manifest_lbs"])
            if frozenset((r["origin"], r["destination"])) in EXAMPLES:
                route_examples[r["source"], r["arm"], f'{r["origin"]}→{r["destination"]}'].append(r)
    result = {"network": {}, "lanes": {}, "aircraft": {}, "examples": {}, "material_change": {}}
    for key, group in arms.items():
        result["network"][" | ".join(key)] = summarize(group)
        stddev = [pstdev(values) for (source, arm, _), values in dates.items() if (source, arm) == key]
        if stddev:
            result["network"][" | ".join(key)]["median_daily_payload_sd_lbs"] = round(median(stddev))
    for key, group in lanes.items():
        result["lanes"][" | ".join(key)] = summarize(group)
    for key, group in aircraft.items():
        result["aircraft"][" | ".join(key)] = summarize(group)
    for key, group in route_examples.items():
        result["examples"][" | ".join(key)] = summarize(group)
    for source in ("scheduled", "live", "matched_sector"):
        comparisons = [m for (s, _, _), m in matched.items() if source == s]
        for before, after in (("A", "B0"), ("A", "B"), ("B0", "B"), ("B", "C"), ("B", "D"), ("C", "D"), ("A", "D")):
            pairs = [(m[before], m[after]) for m in comparisons if before in m and after in m]
            if pairs:
                result["material_change"][f"{source} | {before}→{after}"] = {
                    "paired": len(pairs), "material": sum(
                        abs(y["manifest_lbs"] - x["manifest_lbs"]) >= max(500, x["manifest_lbs"] * .05) for x, y in pairs),
                    "aircraft_changed": sum(x["aircraft"] != y["aircraft"] for x, y in pairs),
                    "recommendations_changed": sum(x["recommendations"] != y["recommendations"] for x, y in pairs),
                    "new_losses": sum(x["profit"] >= 0 > y["profit"] for x, y in pairs),
                    "loss_to_profit": sum(x["profit"] < 0 < y["profit"] for x, y in pairs),
                }
    return result


def save_csv(path, rows):
    cols = list(dict.fromkeys(k for r in rows for k in r))
    with gzip.open(path, "wt", newline="", encoding="utf-8") as out:
        writer = csv.DictWriter(out, cols)
        writer.writeheader()
        writer.writerows(rows)


def replay_live_board(app, policies):
    """Exercise publication, local station quotas, seasonal choices and repeated refreshes."""
    rows, stats = [], {}
    original = va._scenario_mission
    for arm, policy in zip("ABCD", (None, *policies)):
        failures, attempts, durations = 0, 0, []

        def track(*args, **kwargs):
            nonlocal attempts, failures
            attempts += 1
            mission = original(*args, **kwargs)
            failures += mission is None
            return mission

        with patch.dict(va.C, {"settings": lambda: {**RULES, "directional_cargo_demand": policy is not None}}), \
                patch.object(cargo_demand, "load_policy", return_value=policy), patch.object(va, "_scenario_mission", track):
            for here in va.LIVE_HUBS:
                for month, day in ((1, 15), (4, 15), (7, 15), (11, 8)):
                    with app.db() as con:
                        con.execute("DELETE FROM live_missions")
                    for offset in (0, 3, 6, 9):
                        now = datetime(2026, month, day, 12, tzinfo=timezone.utc) + timedelta(days=offset)

                        class Clock(datetime):
                            @classmethod
                            def now(cls, tz=None):
                                return now.astimezone(tz) if tz else now.replace(tzinfo=None)

                        started = time.monotonic()
                        with patch.object(va, "dt", SimpleNamespace(datetime=Clock, date=date, timedelta=timedelta, timezone=timezone)), \
                                patch.object(va, "time", SimpleNamespace(time=now.timestamp)):
                            va.refresh_mission_board(here=here)
                        durations.append(time.monotonic() - started)
                        with app.db() as con:
                            for record in con.execute("SELECT data FROM live_missions WHERE created=?", (now.timestamp(),)):
                                m = json.loads(record[0])
                                key = [s["key"] for s in missiongen.SCENARIOS if s.get("market_driven")]
                                demand = (m.get("volume_plan") or {}).get("directional_demand") or {}
                                rows.append(row(arm, "live_board", f"{here}|{m['id']}", now.date().isoformat(), m,
                                                m.get("scenario") in key and bool(m.get("volume_plan")), demand, {},
                                                aircraft=m["aircraft"][0], specialist=economics.specialist(m)))
        published = [r for r in rows if r["arm"] == arm]
        groups = defaultdict(int)
        for r in published:
            if r["eligible"]:
                groups[f"{r['origin_region']}→{r['destination_region']}"] += 1
        stats[arm] = {"refreshes": len(durations), "attempts": attempts, "rejected": failures,
                      "published": len(published), "eligible": sum(r["eligible"] for r in published),
                      "nonneutral": sum(r["multiplier"] != 1 for r in published), "eligible_lanes": dict(groups),
                      "median_ms": round(median(durations) * 1000, 2), "max_ms": round(max(durations) * 1000, 2)}
    return rows, stats


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("output", type=Path)
    p.add_argument("--dates", default=28, type=int)
    p.add_argument("--attempts", default=10000, type=int)
    p.add_argument("--seed", default=72026, type=int)
    p.add_argument("--replay-only", action="store_true")
    args = p.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    start = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="pac-demand-comparison-") as data:
        os.environ.update(PAC_DATA_DIR=data, PAC_STAGING="1")
        shutil.copy(ROOT / "data" / "runways.json", data)
        import app
        neutral, limited, global_ = load_policies()
        replay, stats = replay_live_board(app, (neutral, limited, global_))
        save_csv(args.output / "live-board-replay.csv.gz", replay)
        (args.output / "live-board-replay.json").write_text(json.dumps(stats, indent=2, ensure_ascii=False) + "\n")
        if args.replay_only:
            return
        dates = [(date(2026, 11, 1) + timedelta(days=i)).isoformat() for i in range(args.dates)]
        with patch.object(app, "learned_dow", lambda *args, **options: None), patch.object(app, "scheduled_payload_limit", lru_cache_on_route(app.scheduled_payload_limit)):
            scheduled = list(scheduled_rows(app, dates, neutral, limited, global_))
            print(f"Scheduled comparison finished in {time.monotonic()-start:.1f}s.", flush=True)
            save_csv(args.output / "scheduled-comparison.csv.gz", scheduled)
            live = list(live_rows(app, args.attempts, args.seed, neutral, limited, global_))
            print(f"Live comparison finished in {time.monotonic()-start:.1f}s.", flush=True)
            save_csv(args.output / "live-comparison.csv.gz", live)
        (args.output / "comparison-summary.json").write_text(json.dumps(report(scheduled + live), indent=2, ensure_ascii=False) + "\n")


def lru_cache_on_route(fn):
    # One estimate per aircraft and directed sector in this fixed catalogue replay.
    cache = {}
    def get(route, code):
        key = (route["origin"]["icao"], route["destination"]["icao"], route["distance_nm"], code)
        if key not in cache:
            cache[key] = fn(route, code)
        return cache[key]
    return get


if __name__ == "__main__":
    main()
