"""Versioned commodity profiles and deterministic tender assortment."""
from collections import Counter
from functools import lru_cache
import json
import math
from statistics import median
from pathlib import Path
import random
import re

DATA = Path(__file__).resolve().parent / "data"
SETTING = "calibrated_commodity_mix"
CATALOGUE = json.loads((DATA / "commodities.json").read_text(encoding="utf-8"))
VERSION = CATALOGUE["version"]
PROFILES = CATALOGUE["profiles"]
LEGACY = CATALOGUE["legacy"]
EXACT = {profile["name"].casefold(): key for key, profile in PROFILES.items()}
MARKET_GENERIC = {"general cargo", "general freight", "mixed freight", "mixed cargo", "consolidated freight", "general merchandise"}
EQUIPMENT = re.compile(r"\bempty (?:ulds?|unit load devices?)\b", re.I)


def enabled(settings):
    return settings.get(SETTING) is True


@lru_cache(maxsize=2048)
def classify(contents):
    from dispatch import keyword_hit

    text = " ".join((contents or "").casefold().split())
    if text in EXACT:
        return EXACT[text]
    matches = sorted(
        ((len(alias.rstrip("*")), key) for key, profile in PROFILES.items()
         for alias in profile["aliases"] if keyword_hit(alias, text)), reverse=True)
    return matches[0][1] if matches else None


def item(key):
    profile = PROFILES[key]
    return profile["name"], profile["handling"], profile.get("dg")


def commercial_description(text):
    """Strip explicit equipment from an otherwise commercial route description."""
    return re.sub(r"\s*(?:,?\s*(?:and|plus|with)\s+|,\s*)?empty (?:ulds?|unit load devices?)\b[, ]*",
                  " ", text, flags=re.I).strip(" ,") or "General cargo"


def weights(origin, final, path, month):
    from cargo_demand import market_region

    mix = CATALOGUE["mix"]
    area, destination = market_region(origin), market_region(final)
    if origin == "PANC" and final.startswith("PA"):
        return mix["alaska"]
    # Anchorage is a transfer point when the origin-to-final path continues
    # overseas. Local Anchorage exports use the local market's base mix.
    result = Counter(mix["baseline"])
    if origin == "PANC" and len(path) == 1:
        return result
    for component in (mix["origin_region"].get(area, {}), mix["direction"].get(f"{area}:{destination}", {}),
                      mix["airport"].get(origin, {}), mix["months"].get(f"{month:02d}", {})):
        result.update(component)
    return result + us_import_mix(area, final, tuple(sorted(result)))


@lru_cache(maxsize=128)
def us_import_mix(region, final, keys):
    """Add at most two points for well-represented HS baskets on US imports."""
    from shipments import airports

    if (airports().get(final) or {}).get("country") != "US" or region not in {"AS", "EU", "SA"}:
        return Counter()
    profiles = valuations()["profiles"]
    kg = {key: profiles.get(key, {}).get("regions", {}).get(region, {}).get("gross_kg", 0) for key in keys}
    samples = [weight for weight in kg.values() if weight]
    if len(samples) < 3:
        return Counter()
    center = median(samples)
    return Counter({key: 2 if weight >= 2*center else 1 for key, weight in kg.items() if weight >= center})


def choose(text, origin, final, path, month, seed):
    """Select one profile per existing tender. The market RNG is untouched."""
    clean = commercial_description(text)
    rng = random.Random(f"{seed}|commodity")
    if classify(text) == "company_equipment":
        return "company_equipment", clean
    if EQUIPMENT.search(text) and len(path) == 1 and (
            EQUIPMENT.fullmatch(text.strip()) or rng.randrange(16) == 0):
        return "empty_uld", clean
    if clean.casefold() in MARKET_GENERIC:
        options = weights(origin, final, path, month)
        keys = sorted(options)
        return rng.choices(keys, weights=[options[key] for key in keys])[0], clean
    return None, clean


def pack(key, rng):
    profile = PROFILES[key]
    # Statistical HS groupings stay in the reference catalogue. A simulated
    # commodity description alone cannot establish a precise customs code.
    return dict(hs="", description=profile["description"], packaging=profile["packaging"],
                kg_m3=round(profile["density_kg_m3"] * rng.uniform(.9, 1.1), 2))


@lru_cache(maxsize=1)
def valuations():
    return json.loads((DATA / "commodity_valuations.json").read_text(encoding="utf-8"))


def declaration(key, gross_kg, rng, origin=None, final=None, *, evidence=None):
    """Return a simulated customs amount and its evidence, when support exists."""
    from shipments import airports

    profile = PROFILES[key]
    basis = profile["valuation"]
    value = None
    source = "manual_reference_required"
    if basis == "per_kg":
        reference = valuations()
        entry = reference["profiles"].get(key)
        if entry and "range_usd_kg" in entry:
            dep, arr = (airports().get(code, {}) for code in (origin, final))
            region = dep.get("continent") if arr.get("country") == "US" else None
            low, high = entry.get("regions", {}).get(region, entry)["range_usd_kg"]
            value = round(gross_kg * rng.uniform(low, high), 2)
            source = reference["version"]
    elif basis in {"non_commercial", "postal", "pro_forma"}:
        source = basis
    elif evidence and evidence.get("basis") == basis and evidence.get("source"):
        # A specialist reference must supply explicit sale units, fine metal
        # mass, or a consignment price. AWB pieces and packaged kg are unrelated.
        price = evidence.get("unit_usd")
        quantity = (1 if basis == "per_consignment" else evidence.get("fine_kg")
                    if basis == "reference_price" else evidence.get("units"))
        valid = all(type(number) in (int, float) and math.isfinite(number) and number > 0
                    for number in (price, quantity))
        if valid and (basis != "reference_price" or quantity <= gross_kg):
            value, source = round(price * quantity, 2), str(evidence["source"])
    return value, source
