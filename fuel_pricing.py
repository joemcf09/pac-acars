"""PAC simulation prices in USD per US gallon. All operational reads are local."""

import math
from contextlib import closing

import fuel_market

DEFAULT_FUEL_PRICE = 2.85
MANUAL = "manual"
MARKET = "market_indexed"
REGIONAL = "regional_market_indexed"
NA, LATIN, EUROPE, MIDDLE, AFRICA, ASIA, OCEANIA = REGIONS = (
    "North America",
    "Latin America and Caribbean",
    "Europe",
    "Middle East",
    "Africa",
    "Asia",
    "Oceania",
)
UNKNOWN = "Unknown"
MIDDLE_EAST = {"AE", "BH", "IL", "IQ", "IR", "JO", "KW", "LB", "OM", "PS", "QA", "SA", "SY", "YE"}


def region(airport):
    country, continent = airport.get("country"), airport.get("continent")
    if country in MIDDLE_EAST:
        return MIDDLE
    if continent == "NA":
        if not country:
            return UNKNOWN
        return NA if country in ("US", "CA", "GL", "BM", "PM") else LATIN
    return {"EU": EUROPE, "SA": LATIN, "AS": ASIA, "OC": OCEANIA, "AF": AFRICA}.get(continent, UNKNOWN)


def defaults():
    return {
        "mode": MANUAL,
        "worldwide": 0,
        "regions": {r: {"multiplier": 1, "premium": 0} for r in REGIONS},
        "airports": {},
    }


def number(value, label, low, high):
    if type(value) not in (int, float) or not low <= value <= high:
        raise ValueError(f"Enter {label} between {low} and {high}.")
    return float(value)


def validate(policy, airports, market):
    if (
        not isinstance(policy, dict)
        or set(policy) != {"mode", "worldwide", "regions", "airports"}
        or policy["mode"] not in (MANUAL, MARKET, REGIONAL)
    ):
        raise ValueError("Choose a valid fuel pricing mode.")
    result = defaults()
    result.update(mode=policy["mode"], worldwide=number(policy["worldwide"], "a worldwide premium", 0, 100))
    areas, rules = policy["regions"], policy["airports"]
    if not isinstance(areas, dict) or set(areas) != set(REGIONS) or not isinstance(rules, dict):
        raise ValueError("Supply all seven regions and airport rules.")
    for name, entry in areas.items():
        if not isinstance(entry, dict) or set(entry) != {"multiplier", "premium"}:
            raise ValueError("Each region needs a multiplier and premium.")
        result["regions"][name] = {
            "multiplier": number(entry["multiplier"], "a multiplier", 0.01, 10),
            "premium": number(entry["premium"], "a regional premium", 0, 100),
        }
    for code, entry in rules.items():
        if code not in airports or not isinstance(entry, dict) or set(entry) not in ({"fixed"}, {"adjustment"}):
            raise ValueError("Choose a known PAC airport and one rule per airport.")
        if "fixed" in entry:
            result["airports"][code] = {"fixed": number(entry["fixed"], "a fixed price", 0.001, 100)}
        else:
            adjustment = number(entry["adjustment"], "an adjustment", -100, 100)
            result["airports"][code] = {"adjustment": adjustment}
            snapshot = resolve(code, region(airports[code]), dict(result, mode=REGIONAL), market, DEFAULT_FUEL_PRICE)
            if result["mode"] == REGIONAL and snapshot["fallback"] == "invalid adjustment":
                raise ValueError(f"The adjustment for {code} would give a nonpositive price.")
    return result


def resolve(icao, area, policy, market, manual):
    """The snapshot is safe to sign and show to a pilot. Raw observations stay in the staff cache."""
    mode = policy.get("mode", MANUAL)
    out = {"airport": icao, "region": area, "mode": mode, "price": manual, "fallback": None, "rule": "manual"}
    if mode == MANUAL:
        return out
    airport = policy["airports"].get(icao, {}) if mode == REGIONAL else {}
    if "fixed" in airport:
        return dict(out, rule="fixed", price=airport["fixed"])
    if not market.get("benchmark"):
        return dict(out, fallback="no benchmark")
    regional = mode == REGIONAL and area in REGIONS
    params = policy["regions"][area] if regional else {"multiplier": 1, "premium": policy["worldwide"]}
    adjustment = airport.get("adjustment", 0) if regional else 0
    price = round(market["benchmark"] * params["multiplier"] + params["premium"] + adjustment, 8)
    out.update(
        provider=market["provider"],
        observation_date=market["observation_date"],
        freshness=market["freshness"],
        adjustment=adjustment,
        **params,
    )
    if price <= 0 or not math.isfinite(price):
        return dict(out, fallback="invalid adjustment")
    if market["freshness"] != "fresh" or market["status"] == "failed":
        out["fallback"] = "last known"
    return dict(out, rule="regional" if regional else "worldwide", price=price)


class Pricing:
    """Read once for an estimate or route search, even with many candidate departures."""

    def __init__(self, settings, airports, market):
        self.policy = settings.get("fuel_economy") or {"mode": MANUAL}
        self.manual = float(settings.get("fuel_price_gal") or DEFAULT_FUEL_PRICE)
        self.airports = airports
        self.market = market

    def at(self, icao):
        return resolve(icao, region(self.airports.get(icao, {})), self.policy, self.market, self.manual)

    def minimum(self):
        # An admissible cost-to-go bound for the existing route search.
        candidates = [resolve("", area, self.policy, self.market, self.manual) for area in (*REGIONS, UNKNOWN)]
        candidates.extend(self.at(code) for code in self.policy.get("airports", {}))
        return min(item["price"] for item in candidates)


def context(settings, airports, db):
    market = {}
    if (settings.get("fuel_economy") or {}).get("mode", MANUAL) != MANUAL:
        with closing(db()) as con:
            market = fuel_market.read(con)
    return Pricing(settings, airports, market)


def departure(settings, mission, icao=None):
    pricing = settings.get("_fuel_pricing") or Pricing(settings, {}, {})
    return pricing.at(icao or (mission.get("origin") or {}).get("icao", ""))
