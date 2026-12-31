"""PAC simulation prices in USD per US gallon. All operational reads are local."""

import hashlib
import math
import re
from contextlib import closing
from datetime import date, timedelta

import fuel_market

DEFAULT_FUEL_PRICE = 2.85
MANUAL = "manual"
MANUAL_REGIONAL = "manual_regional"
MARKET = "market_indexed"
REGIONAL = "regional_market_indexed"
MODES = (MANUAL, MANUAL_REGIONAL, MARKET, REGIONAL)


def uses_market_benchmark(mode):
    return mode in (MARKET, REGIONAL)


def uses_regional_pricing(mode):
    return mode in (MANUAL_REGIONAL, REGIONAL)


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


ALGORITHM = "pac-airport-v1"
EPOCH = date(1970, 1, 5)  # First Monday of 1970, 00:00 UTC.


def variability_defaults():
    return {
        "persistent": False,
        "persistent_min": -10,
        "persistent_max": 20,
        "temporary": False,
        "temporary_min": -5,
        "temporary_max": 5,
        "days": 7,
        "seed": "PAC",
    }


def validate_variability(options):
    if not isinstance(options, dict) or options.keys() != variability_defaults().keys():
        raise ValueError("Supply all airport variability settings.")
    if not isinstance(options["seed"], str) or not re.fullmatch(r"[A-Za-z0-9._-]{1,64}", options["seed"]):
        raise ValueError("Use 1–64 letters, digits, dots, underscores or hyphens for the seed.")
    if type(options["days"]) is not int or not 1 <= options["days"] <= 365:
        raise ValueError("Choose a whole number of days from 1 to 365.")
    minimum = 0
    for kind in ("persistent", "temporary"):
        if type(options[kind]) is not bool:
            raise ValueError("Choose whether to enable each type of variability.")
        low = number(options[kind + "_min"], kind + " minimum (%)", -100, 100)
        high = number(options[kind + "_max"], kind + " maximum (%)", -100, 100)
        if low > high:
            raise ValueError(f"The {kind} minimum must not exceed the maximum.")
        if options[kind]:
            minimum += low
    if minimum <= -100:
        raise ValueError("The combined enabled minimum must be greater than −100%.")
    return dict(options)


def period_start(options, day):
    return (day - timedelta(days=(day - EPOCH).days % options["days"])).isoformat()


def _percent(options, icao, kind, period=None):
    if not options[kind]:
        return 0
    low, high = options[kind + "_min"], options[kind + "_max"]
    # Separate hash domains keep the persistent component independent of time.
    key = f"{ALGORITHM}|{options['seed']}|{icao}|{kind}"
    if period:
        key += f"|{options['days']}|{period}"
    digest = hashlib.sha256(key.encode("ascii")).digest()
    fraction = int.from_bytes(digest[:8], "big") / (1 << 64)
    return max(low, min(high, round(low + (high - low) * fraction, 6)))


def defaults():
    return {
        "mode": MANUAL,
        "worldwide": 0,
        "regions": {r: {"multiplier": 1, "premium": 0} for r in REGIONS},
        "airports": {},
        "variability": variability_defaults(),
    }


def number(value, label, low, high):
    if type(value) not in (int, float) or not low <= value <= high:
        raise ValueError(f"Enter {label} between {low} and {high}.")
    return float(value)


def validate(policy, airports, market, *, manual=DEFAULT_FUEL_PRICE):
    if isinstance(policy, dict) and "variability" not in policy:
        policy = dict(policy, variability=variability_defaults())
    if (
        not isinstance(policy, dict)
        or set(policy) != {"mode", "worldwide", "regions", "airports", "variability"}
        or policy["mode"] not in MODES
    ):
        raise ValueError("Choose a valid fuel pricing mode.")
    result = defaults()
    result["variability"] = validate_variability(policy["variability"])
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
    pricing = Pricing({"fuel_economy": result, "fuel_price_gal": manual}, airports, market)
    for code, entry in rules.items():
        if code not in airports or not isinstance(entry, dict) or set(entry) not in ({"fixed"}, {"adjustment"}):
            raise ValueError("Choose a known PAC airport and one rule per airport.")
        if "fixed" in entry:
            result["airports"][code] = {"fixed": number(entry["fixed"], "a fixed price", 0.001, 100)}
        else:
            adjustment = number(entry["adjustment"], "an adjustment", -100, 100)
            result["airports"][code] = {"adjustment": adjustment}
            snapshot = pricing.at(code)
            if uses_regional_pricing(result["mode"]) and snapshot["fallback"] == "invalid adjustment":
                raise ValueError(f"The adjustment for {code} would give a nonpositive price.")
    return result


def resolve(icao, area, policy, market, manual, *, period=None, lower_bound=False):
    """The snapshot is safe to sign and show to a pilot. Raw observations stay in the staff cache."""
    mode = policy.get("mode", MANUAL)
    out = {"airport": icao, "region": area, "mode": mode, "price": manual, "fallback": None, "rule": "manual"}
    if mode == MANUAL:
        return out
    airport = policy["airports"].get(icao, {}) if uses_regional_pricing(mode) else {}
    if "fixed" in airport:
        return dict(out, rule="fixed", price=airport["fixed"])
    if mode == MANUAL_REGIONAL:
        market = {"benchmark": manual, "provider": "staff", "observation_date": None, "freshness": None}
        out["benchmark"] = manual
    if not market.get("benchmark"):
        return dict(out, fallback="no benchmark")
    regional = uses_regional_pricing(mode) and area in REGIONS
    params = policy["regions"][area] if regional else {"multiplier": 1, "premium": policy["worldwide"]}
    adjustment = airport.get("adjustment", 0) if regional else 0
    base = market["benchmark"] * params["multiplier"] + params["premium"]
    options = policy.get("variability")
    if regional and options and (options["persistent"] or options["temporary"]):
        if lower_bound:
            persistent = options["persistent_min"] if options["persistent"] else 0
            temporary = options["temporary_min"] if options["temporary"] else 0
        elif icao:
            if options["temporary"] and period is None:
                period = period_start(options, fuel_market.today())
            persistent = _percent(options, icao, "persistent")
            temporary = _percent(options, icao, "temporary", period)
            out.update(
                algorithm=ALGORITHM,
                persistent_pct=persistent,
                temporary_pct=temporary,
                period_start=period,
                period_days=options["days"] if options["temporary"] else None,
            )
        else:  # Unadjusted base rate for the staff regional table.
            persistent = temporary = 0
        base *= 1 + (persistent + temporary) / 100
    price = round(base + adjustment, 8)
    out.update(
        provider=market["provider"],
        observation_date=market["observation_date"],
        freshness=market["freshness"],
        adjustment=adjustment,
        **params,
    )
    if lower_bound:
        # A rounded zero is a safe bound even when the actual station would fall back to manual.
        return dict(out, price=max(0, price))
    if price <= 0 or not math.isfinite(price):
        return dict(out, fallback="invalid adjustment")
    if uses_market_benchmark(mode) and (market["freshness"] != "fresh" or market["status"] == "failed"):
        out["fallback"] = "last known"
    return dict(out, rule="regional" if regional else "worldwide", price=price)


def policy_from(settings):
    # v1.0 validates exactly four policy keys. Keep the extension beside them
    # in settings.json so its staff editor still works on downgrade.
    policy = settings.get("fuel_economy") or {"mode": MANUAL}
    if "variability" not in policy and "fuel_variability" in settings:
        return dict(policy, variability=settings["fuel_variability"])
    return policy


class Pricing:
    """Read once for an estimate or route search, even with many candidate departures."""

    def __init__(self, settings, airports, market, *, day=None):
        self.policy = policy_from(settings)
        self.manual = float(settings.get("fuel_price_gal") or DEFAULT_FUEL_PRICE)
        self.airports = airports
        self.market = market
        options = self.policy.get("variability") or {}
        self.period = None
        if uses_regional_pricing(self.policy["mode"]) and options.get("temporary"):
            self.period = period_start(options, day or fuel_market.today())

    def at(self, icao):
        return resolve(
            icao, region(self.airports.get(icao, {})), self.policy, self.market, self.manual, period=self.period
        )

    def minimum(self):
        # Every unlisted departure is bounded by its region at both enabled minima,
        # or the unvaried worldwide fallback. Explicit stations are finite: evaluate
        # their exact price in this same period, including any manual fallback.
        candidates = [
            resolve("", area, self.policy, self.market, self.manual, lower_bound=True) for area in (*REGIONS, UNKNOWN)
        ]
        candidates.extend(self.at(code) for code in self.policy.get("airports", {}))
        return min(item["price"] for item in candidates)


def context(settings, airports, db, *, con=None):
    market = {}
    if uses_market_benchmark(policy_from(settings).get("mode")):
        if con is None:
            with closing(db()) as opened:
                market = fuel_market.read(opened)
        else:
            market = fuel_market.read(con)
    return Pricing(settings, airports, market)


def departure(settings, mission, icao=None):
    pricing = settings.get("_fuel_pricing") or Pricing(settings, {}, {})
    return pricing.at(icao or (mission.get("origin") or {}).get("icao", ""))
