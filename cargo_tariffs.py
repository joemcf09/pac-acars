"""Commercial rates for newly issued native warehouse AWBs."""
from functools import lru_cache
import json
import math
from statistics import median

import cargo_demand
import cargo_revenue
from commodity_catalog import DATA
from sim_sources import gc_distance_nm
import shipments

SETTING = "calibrated_commercial_tariffs"


def enabled(settings):
    return settings.get(SETTING) is True


@lru_cache(maxsize=1)
def reference():
    return json.loads((DATA / "cargo_tariffs.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=64)
def benchmark(origin_region, destination_region):
    lane = reference()["lanes"].get(f"{origin_region}:{destination_region}")
    if not lane:
        return None
    prices = [item["usd_kg"] for item in lane["observations"]]
    center = median(prices)
    return dict(label=lane["sample_lane"], low=min(prices), high=max(prices), median=center,
                confidence=lane["confidence"],
                factor=math.sqrt(center / cargo_revenue.tariff_basis(lane["anchor_nm"])))


def market_for_route(origin, destination):
    origin_region, destination_region = (cargo_demand.market_region(code) for code in (origin, destination))
    lane = reference()["lanes"].get(f"{origin_region}:{destination_region}")
    if not lane:
        return None
    for field, code in (("origin_countries", origin), ("destination_countries", destination)):
        if field in lane and (shipments.airports().get(code) or {}).get("country") not in lane[field]:
            return None
    return benchmark(origin_region, destination_region)


def quote(service, origin, destination, distance_nm):
    """Apply a directional market factor after the existing service premium."""
    rate = cargo_revenue.service_tariff(service, distance_nm)
    market = market_for_route(origin, destination)
    if market:
        return round(rate * market["factor"], 4), reference()["version"]
    return rate, "native_order"


def distance_nm(origin, destination):
    a, b = (shipments.airports().get(code) for code in (origin, destination))
    if origin == destination:
        return 0
    if not (a and b and a.get("lat") is not None and b.get("lat") is not None
            and a.get("lon") is not None and b.get("lon") is not None):
        return None
    return gc_distance_nm(a["lat"], a["lon"], b["lat"], b["lon"])


def freeze(con, data, origin, destination, *, revised):
    """Write immutable terms during the same transaction that admits the AWB."""
    equipment = data.get("non_commercial") is True
    if not (revised or equipment):
        return
    distance = distance_nm(origin, destination)
    if distance is None and not equipment:
        return
    if equipment:
        rate, provenance = 0, "company_equipment"
    else:
        rate, provenance = quote(data["service"], origin, destination, distance)
    if provenance == "native_order":
        return
    sid, kg = data["shipment_id"], cargo_revenue.chargeable_kg(data, {})
    cents = round(kg * rate * 100)
    cargo_revenue.remember(con, cargo_revenue.frozen_terms(
        sid, sid, "agreed" if equipment else "tariff", origin, destination, distance or 0, rate, kg,
        data["weight_lbs"], cents, provenance))
    doc = data["awb_doc"]
    doc.update(rate=rate, chg_kg=kg, freight=cents / 100, total=cents / 100, others=[],
               tariff_reference=provenance)
