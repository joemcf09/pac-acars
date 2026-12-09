"""Commercial cargo quantity by ordered regional market. The tariff lives in economics."""
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import lru_cache
import hashlib
import json
import logging
import math
from pathlib import Path
import random
import re

import economics
import shipments
import training
import volume

REGIONS = frozenset(("NA", "SA", "EU", "AS", "ME", "AF", "OC"))
CONFIG_PATH = Path(__file__).resolve().parent / "data" / "cargo_demand.json"
DAILY_VARIATION = (0.85, 1.15, 1.0)
PLAN_MAX_AGE = 72 * 60 * 60
LOG = logging.getLogger(__name__)


def revision(value):
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(encoded.encode()).hexdigest()[:24]


@dataclass(frozen=True)
class Policy:
    version: str
    revision: str
    seed_version: int
    multipliers: dict
    protected_routes: frozenset


def parse_policy(data):
    if not isinstance(data, dict) or set(data) - {"version", "seed_version", "multipliers", "protected_routes"}:
        raise ValueError("expected a directional demand configuration object")
    version = data.get("version")
    seed = data.get("seed_version", 1)
    matrix = data.get("multipliers")
    protected = data.get("protected_routes", {})
    if not isinstance(version, str) or not version.strip() or type(seed) is not int or seed < 1 or not isinstance(matrix, dict):
        raise ValueError("expected version, positive seed_version and a multiplier matrix")
    if not isinstance(protected, dict) or any(not k or not isinstance(v, str) or not v.strip() for k, v in protected.items()):
        raise ValueError("expected protected route IDs mapped to their reasons")
    for origin, row in matrix.items():
        if origin not in REGIONS or not isinstance(row, dict):
            raise ValueError(f"invalid origin region or row: {origin}")
        for dest, factor in row.items():
            if (dest not in REGIONS or type(factor) not in (int, float) or factor < 0
                    or not math.isfinite(factor) or (origin == dest and factor != 1)):
                raise ValueError(f"invalid multiplier for {origin} to {dest}")
    return Policy(version, revision(data), seed, matrix, frozenset(protected))


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate key {key}")
        result[key] = value
    return result


@lru_cache(maxsize=8)
def _read_policy(path, stamp):
    if stamp is None:
        LOG.warning("Directional demand configuration unavailable. Using baseline cargo generation.")
        return None
    try:
        return parse_policy(json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique_pairs))
    except (OSError, ValueError, OverflowError) as error:
        LOG.warning("Invalid directional demand configuration. Using baseline cargo generation. %s", error)
        return None


def load_policy(path=None):
    path = CONFIG_PATH if path is None else Path(path)
    try:
        stat = path.stat()
        stamp = (stat.st_ino, stat.st_mtime_ns, stat.st_size)
    except OSError:
        stamp = None
    return _read_policy(path, stamp)


def enabled(rules):
    return volume.enabled(rules) and rules.get("directional_cargo_demand") is True


def operating_day():
    return datetime.now(timezone.utc).date().isoformat()


def market_region(icao):
    region = shipments.region(icao, default=None)
    return region if region in REGIONS else None


def adjustment(policy, origin, dest, baseline, *, clamp_baseline=False):
    a, b = market_region(origin), market_region(dest)
    factor = policy.multipliers.get(a, {}).get(b, 1.0) if a and b and a != b else 1.0
    target = baseline * factor
    return {"origin_region": a, "destination_region": b, "multiplier": factor,
            "baseline_target_volume_factor": baseline,
            "adjusted_target_volume_factor": min(1.0, target) if clamp_baseline or factor != 1.0 else baseline,
            "calibration_version": policy.version, "calibration_revision": policy.revision,
            "fallback": "unknown_region" if not a or not b else None}


def market_freight(mission):
    return not (training.is_training_mission(mission, "PAC001") or economics.specialist(mission)
                or any(mission.get(key) for key in ("charter", "contract", "ferry", "relief", "urgent", "job",
                                                    "classic", "trip", "tour", "rotation", "recovery", "prepaid",
                                                    "aog_case", "dedicated_aircraft", "wet_lease"))
                or mission.get("category") in ("Ferry", "Humanitarian", "Sports & events"))


def live_adjustment(scenario, policy, origin, dest, baseline):
    # economics.specialist() accepts published mission metadata as well as the fixed_consignment flag.
    if policy and scenario.get("market_driven") and market_freight(scenario):
        return adjustment(policy, origin, dest, baseline)
    return None


def scheduled_eligible(route, policy):
    return (route.get("category") == "Scheduled" and route.get("payload_lbs", 0) > 0
            and route["id"] not in policy.protected_routes and market_freight(route))


@lru_cache(maxsize=1024)
def _scheduled_pack_template(cargo):
    import dispatch

    # Eligible scheduled routes have no themed or AOG manifest overrides.
    pool = dispatch.pool_for(cargo, "Scheduled")
    return pool, volume.density_plan({"cargo": cargo}, pool=pool)


def scheduled_offer(route, policy, day, fleet, airports, payload_limit, *, daily=True):
    """Resolve one commercial consignment before the pilot selects a type or tail."""
    if not policy or not scheduled_eligible(route, policy):
        return route
    origin, dest = route["origin"]["icao"], route["destination"]["icao"]
    if not market_region(origin) or not market_region(dest):
        return dict(route, demand_fallback="unknown_region")
    a, b = airports.get(origin, {}), airports.get(dest, {})
    rwy_ft = min(a.get("rwy_ft") or 99999, b.get("rwy_ft") or 99999)
    dist = route["distance_nm"]
    wanted = route["payload_lbs"]
    feasible = []
    for code in route["aircraft"]:
        ac = fleet.get(code)
        if (not ac or ac.get("retired") or ac["range_nm"] < dist * 1.05 or ac["min_rwy_ft"] > rwy_ft):
            continue
        cube = volume.effective_capacity_m3(ac)
        if cube:
            feasible.append((code, ac, cube))
    if not feasible:
        reason = "missing_volume" if any(
            fleet.get(code) and not fleet[code].get("retired") and fleet[code]["range_nm"] >= dist * 1.05
            and fleet[code]["min_rwy_ft"] <= rwy_ft for code in route["aircraft"]
        ) else "no_feasible_aircraft"
        return dict(route, demand_fallback=reason)
    ordered = sorted(feasible, key=lambda item: item[1]["max_payload_lbs"] < wanted)
    for code, ac, cube in ordered:
        ceiling = min(ac["max_payload_lbs"], payload_limit(route, code))
        if ceiling >= 500:
            break
    else:
        return dict(route, demand_fallback="no_operational_payload")
    seed = f"{policy.seed_version}|{route['id']}|{day}"
    pool, nominal_pack = _scheduled_pack_template(route.get("cargo", ""))
    nominal_density = nominal_pack["kg_m3"]
    density = volume.density_plan(route, random.Random(seed + "|density"), pool=pool) if daily else nominal_pack
    nominal = min(1.0, wanted / volume.LB_PER_KG / nominal_density / cube)
    variation = random.Random(seed + "|target").triangular(*DAILY_VARIATION) if daily else 1.0
    demand = adjustment(policy, origin, dest, nominal * variation, clamp_baseline=True)
    target_lbs = cube * demand["adjusted_target_volume_factor"] * density["kg_m3"] * volume.LB_PER_KG
    pounds = int(min(target_lbs, ceiling) // 500 * 500)
    demand.update(operating_date=day, reference_aircraft=code, nominal_payload_lbs=wanted,
                  nominal_usable_factor=nominal, nominal_density_kg_m3=nominal_density, daily_variation=variation,
                  usable_m3=cube, rated_m3=volume.capacity_m3(ac), operational_cap_lbs=ceiling,
                  limited_by=("weight" if ceiling == ac["max_payload_lbs"] else "operational") if ceiling < target_lbs else "volume")
    demand["id"] = revision((route, demand, density, pounds))
    briefing = re.sub(r" on a typical load of [\d,]+ lb(?=\.)", "", route.get("briefing") or "")
    return dict(route, payload_lbs=pounds, cargo_density=density, briefing=briefing, scheduled_demand=demand)
