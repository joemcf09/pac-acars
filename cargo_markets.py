"""On-demand commercial market comparisons. All inputs are reference or scenario data."""
from dataclasses import asdict, dataclass
from datetime import date
from functools import lru_cache
import json
import math
from pathlib import Path
import re

import cargo_demand
import seasons
import shipments

CALIBRATION_PATH = Path(__file__).resolve().parent / "data" / "cargo_market_calibration.json"
DEPARTURE_SETTING = "departure_backed_cargo"
REFERENCE_PATH = Path(__file__).resolve().parent / "data" / "cargo_markets.json"
SETTING = "cargo_market_participation"
REGION_NAMES = {"NA": "North America", "EU": "Europe", "AS": "Asia", "SA": "South America",
                "OC": "Oceania", "ME": "Middle East", "AF": "Africa"}
NEUTRAL = dict.fromkeys(REGION_NAMES, 100)
PAC_EXAMPLE = dict(zip(REGION_NAMES, (50, 20, 15, 10, 5, 5, 5)))
SEASON_FACTOR = 1.20
SPECIAL_SEASONS = {"f1-early", "f1-late", "hurricane"}
MAX_CANDIDATES = 2500
ICAO = re.compile(r"[A-Z0-9]{4}", re.ASCII)


def participation(value):
    """Validate one complete configuration. Keep legitimate zeros."""
    if not isinstance(value, dict) or value.keys() != cargo_demand.REGIONS:
        raise ValueError("Enter participation for all seven regions.")
    for region, number in value.items():
        if type(number) not in (int, float) or not 0 <= number <= 100:
            raise ValueError(f"Enter a value from 0 to 100 for {REGION_NAMES[region]}.")
    return {region: value[region] for region in REGION_NAMES}


def configured(settings):
    value = settings.get(SETTING)
    if SETTING not in settings:
        return NEUTRAL.copy(), False
    try:
        return participation(value), False
    except ValueError:
        return NEUTRAL.copy(), True


def _coefficient(value, limit):
    return type(value) in (float, int) and 0 < value <= limit


def read_reference(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"), object_pairs_hook=cargo_demand._unique_pairs)
    if not isinstance(data, dict) or data.keys() != {"version", "sources", "airports", "trade_overrides"}:
        raise ValueError("Invalid airport reference structure.")
    if not isinstance(data["version"], str) or not data["version"].strip():
        raise ValueError("The airport reference needs a version.")
    sources, airports, overrides = (data[k] for k in ("sources", "airports", "trade_overrides"))
    if not all(isinstance(x, dict) for x in (sources, airports, overrides)) or not sources or not airports:
        raise ValueError("Invalid airport reference sections.")
    for key, source in sources.items():
        if (not isinstance(source, dict) or source.keys() != {"period", "measure", "url"}
                or any(not isinstance(v, str) or not v.strip() for v in source.values())
                or not source["url"].startswith("https://")):
            raise ValueError(f"Invalid provenance for {key}.")
    for code, row in airports.items():
        airport = shipments.airports().get(code)
        if (not ICAO.fullmatch(code) or not airport or not isinstance(row, dict)
                or row.keys() != {"iata", "weight", "role", "sources"}
                or row["iata"] != airport["iata"] or not row["iata"]
                or not _coefficient(row["weight"], 1) or not isinstance(row["role"], str) or not row["role"].strip()
                or not isinstance(row["sources"], list) or not row["sources"]
                or any(not isinstance(s, str) or s not in sources for s in row["sources"])):
            raise ValueError(f"Invalid airport reference for {code}.")
    for key, row in overrides.items():
        origin, _, dest = key.partition("-")
        if (origin not in cargo_demand.REGIONS or dest not in cargo_demand.REGIONS or origin == dest
                or not isinstance(row, dict) or row.keys() != {"factor", "source"}
                or not isinstance(row["source"], str) or row["source"] not in sources
                or not _coefficient(row["factor"], 3)):
            raise ValueError(f"Invalid directional override for {key}.")
    return data


@lru_cache(maxsize=1)
def reference():
    """Load and validate the version bundled with this release on first use."""
    return read_reference(REFERENCE_PATH)


@dataclass(frozen=True)
class AirportMarket:
    icao: str
    weight: float
    region: str | None
    role: str
    fallback: str | None
    sources: tuple


@dataclass(frozen=True)
class LaneDemand:
    origin: AirportMarket
    destination: AirportMarket
    legacy_trade_factor: float
    trade_factor: float
    trade_source: str | None
    trade_fallback: str | None
    origin_participation: float
    destination_participation: float
    participation: float
    seasonal_factor: float
    seasons: tuple
    weight: float


@lru_cache(maxsize=1)
def calibration():
    return json.loads(CALIBRATION_PATH.read_text(encoding="utf-8"))


def research_enabled(settings):
    return bool(settings and settings.get(DEPARTURE_SETTING) is True)


@lru_cache(maxsize=4096)
def potential_market(origin, destination):
    """Directional FAF domestic air/truck-air in whole pounds per day."""
    data = calibration()
    zones = data["station_zones"]
    a, b = zones.get(origin), zones.get(destination)
    row = data["markets"].get(f"{a}-{b}")
    if row is None:
        return dict(source="directional_proxy", coverage="missing_faf_cell" if a and b else "outside_faf",
                    regional_lbs_day=None, allocated_lbs_day=None)
    pounds, annual_value, commodities = row
    regional = pounds / data["period_days"]
    # The same FAF flow can be allocated only once across catalogue station pairs.
    return dict(source=data["version"], coverage="reported" if pounds else "reported_zero",
                regional_lbs_day=round(regional, 2), origin_zone=a, destination_zone=b,
                allocated_lbs_day=regional / (data["station_counts"][a] * data["station_counts"][b]),
                annual_value_usd=annual_value, leading_sctg=commodities)


def arrival_attempts(rng, expected, maximum):
    """Bounded Poisson count with a separate indication that work was deferred."""
    remaining = expected
    attempts = 0
    while attempts <= maximum:
        remaining -= rng.expovariate(1)
        if remaining <= 0:
            return attempts, False
        attempts += 1
    return maximum, True


class DemandModel:
    def __init__(self, values, day, *, data=None, season_factor=SEASON_FACTOR, research=False):
        self.values = participation(values)
        self.excluded = not any(self.values.values())
        self.day = day
        self.research = research
        self.season_factor = season_factor
        self.data = reference() if data is None else data
        self.policy = cargo_demand.load_policy()
        self.active_seasons = [s for s in seasons.active(day) if s["id"] not in SPECIAL_SEASONS]
        self._airports = {}

    def airport(self, code):
        if code not in self._airports:
            self._airports[code] = self._airport(code)
        return self._airports[code]

    def _airport(self, code):
        region = cargo_demand.market_region(code)
        row = self.data["airports"].get(code)
        if row:
            return AirportMarket(code, row["weight"], region, row["role"], None, tuple(row["sources"]))
        airport = shipments.airports().get(code)
        if not airport:
            return AirportMarket(code, 0.08, region, "Unclassified airfield", "missing_airport", ())
        if code in shipments.PAC_HUBS:
            weight, role = 0.45, "Existing PAC hub"
        elif airport["size"] == "L" and (airport["rwy_ft"] or 0) >= 7500:
            weight, role = 0.40, "Large airport with long runway"
        elif airport["size"] in ("L", "M"):
            weight, role = 0.22, "Regional airport"
        else:
            weight, role = 0.08, "Small or limited-infrastructure airfield"
        return AirportMarket(code, weight, region, role, "airport_attributes", ())

    def lane(self, origin, dest, route=None):
        a, b = self.airport(origin), self.airport(dest)
        legacy = 1.0
        trade_fallback = None
        override = self.data["trade_overrides"].get(f"{a.region}-{b.region}")
        if not a.region or not b.region:
            trade_fallback = "unknown_region"
        elif a.region == b.region:
            trade_fallback = "same_region"
        else:
            legacy = self.policy.multipliers.get(a.region, {}).get(b.region) if self.policy else None
            if legacy is None:
                legacy, trade_fallback = 1.0, "missing_directional_policy"
        factor = override["factor"] if override else legacy
        pa = self.values.get(a.region, 100) / 100
        pb = self.values.get(b.region, 100) / 100
        blend = math.sqrt(pa * pb)
        # A syntactically valid but unclassified airport must not defeat an explicit all-zero policy.
        if self.excluded:
            blend = 0.0
        matches = tuple(s["id"] for s in self.active_seasons if route and seasons.routes_for(s, (route,)))
        seasonal = self.season_factor if matches else 1.0
        weight = a.weight * b.weight * factor * blend * seasonal
        return LaneDemand(a, b, legacy, factor, override["source"] if override else None, trade_fallback,
                          pa, pb, blend, seasonal, matches, weight)

    def context(self):
        return {"date": self.day.isoformat(), "reference_version": self.data["version"],
                "legacy_trade_version": self.policy.version if self.policy else None,
                "legacy_trade_revision": self.policy.revision if self.policy else None,
                "participation": self.values, "sources": self.data["sources"]}


def scenario_date(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError("Use a date in YYYY-MM-DD format.")
    return date.fromisoformat(value)


def airport_code(value):
    code = value.strip().upper()
    if not ICAO.fullmatch(code) or code not in shipments.airports():
        raise ValueError("Enter a known four-character ICAO airport code.")
    return code


def candidate_routes(routes):
    """Collect distinct, existing scheduled markets with nominal cargo and listed aircraft."""
    result = {}
    for index, r in enumerate(routes):
        if index >= MAX_CANDIDATES:
            raise ValueError(f"Use at most {MAX_CANDIDATES} candidate routes.")
        origin = (r.get("origin") or {}).get("icao")
        dest = (r.get("destination") or {}).get("icao")
        if (r.get("category") == "Scheduled" and origin and dest and origin != dest
                and r.get("payload_lbs", 0) > 0 and r.get("aircraft")):
            result.setdefault((origin, dest), r)
    return result


def lane_result(lane, route):
    """Expose the catalogue commodity and season context independently of the demand score."""
    cargo = route.get("cargo") if route else None
    return {**asdict(lane), "route_id": route.get("id") if route else None, "cargo": cargo,
            "commodity_sector": shipments.sector_for(cargo) if cargo else None,
            "seasonal_cargo": [seasons.BY_ID[s]["cargo"] for s in lane.seasons]}


def comparison(model, candidates, origin, dest):
    if origin == dest:
        raise ValueError("Choose two different airports.")
    rows = []
    for a, b in ((origin, dest), (dest, origin)):
        route = candidates.get((a, b))
        rows.append(lane_result(model.lane(a, b, route), route))
    return rows


def ranked(model, candidates, *, origin=None, limit=20, budget_lbs=None, window_days=None):
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("Choose a result limit from 1 to 100.")
    if budget_lbs is not None or window_days is not None:
        if (type(budget_lbs) not in (float, int) or not 0 <= budget_lbs <= 1e12
                or type(window_days) is not int or not 1 <= window_days <= 366):
            raise ValueError("Provide a hypothetical budget of 0–1 trillion pounds and a window of 1–366 days.")
    protected = model.policy.protected_routes if model.policy else ()
    rows = [(model.lane(a, b, route), route) for (a, b), route in candidates.items()
            if origin in (None, a) and route.get("id") not in protected and cargo_demand.market_freight(route)]
    positive = [(lane, route) for lane, route in rows if lane.weight > 0]
    positive.sort(key=lambda item: (-item[0].weight, item[0].origin.icao, item[0].destination.icao))
    total = math.fsum(lane.weight for lane, _ in positive)
    results = []
    for lane, route in positive[:limit]:
        row = lane_result(lane, route)
        if budget_lbs is not None:
            row["simulated_lbs"] = budget_lbs * lane.weight / total
        results.append(row)
    return {"candidates": len(rows), "positive_markets": len(positive), "markets": results,
            "budget_lbs": budget_lbs, "window_days": window_days,
            "unassigned_lbs": budget_lbs if not positive else 0 if budget_lbs is not None else None}
