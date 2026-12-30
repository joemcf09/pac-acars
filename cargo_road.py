"""Shared eligibility and release evidence for PAC's simulated road feeder."""

from functools import cache

import uld_load

FIELD = "road_max_nm"
DEFAULT_NM = 300
MAX_NM = 500
TRANSFER_MINUTES = 12 * 60  # Existing PAC order-transit allowance for a road feeder.
HANDLING = frozenset(("GEN", "HEA", "AOG"))
OFFSHORE = frozenset(("KACK", "KMVY", "KAVX", "KORS", "KFHR", "KBID", "KNSI", "KNUC", "KMCD"))


def limit(config=None):
    return (config or {}).get("fields", {}).get(FIELD, DEFAULT_NM)


def mainland(code, airport=None):
    """PAC's domestic mainland service region, including road-connected terminals."""
    if len(code or "") != 4 or not code.startswith("K") or code in OFFSHORE:
        return False
    if airport is None:
        return True
    lat, lon = airport.get("lat"), airport.get("lon")
    return (airport.get("country") in (None, "US") and lat is not None and lon is not None
            and 24 <= lat < 50 and -125 <= lon < -66)


def handling_allowed(data, handling=None):
    if data.get("contract") or data.get("contract_id") or data.get("interline") or data.get("non_commercial"):
        return False
    if not isinstance(data.get("unit_details"), list) or not data["unit_details"] or any(
            not isinstance(unit, dict) or unit.get("dg") or unit.get("dg_entry") for unit in data["unit_details"]):
        return False
    return set(uld_load.handling_codes({"data": data, "handling": handling})) <= HANDLING


class Policy:
    """A planning snapshot. Distances and competing departures are read once per scope."""

    def __init__(self, maximum, distance, airports=None, alternatives=None, *, now=None):
        self.maximum = maximum
        self.distance = cache(distance)
        self.airports = airports
        self.alternatives = alternatives
        self.now = now

    def corridor(self, via, final):
        if not self.maximum or via == final:
            return None
        if self.airports is not None and (via not in self.airports or final not in self.airports):
            return None
        if not all(mainland(code, None if self.airports is None else self.airports[code]) for code in (via, final)):
            return None
        nm = self.distance(via, final)
        return nm if nm is not None and 0 < nm <= self.maximum else None

    def progress(self, origin, via, final, detour):
        if origin == via or final in (origin, via) or not (nm := self.corridor(via, final)):
            return None
        direct, air = self.distance(origin, final), self.distance(origin, via)
        return nm if direct and air and nm < direct and air + nm <= direct * detour else None

    def plan(self, origin, via, final, data, *, external=False, handling=None, deadline=None,
             arrival=None, weight=None, detour=1.45):
        if origin == via or final in (origin, via):
            return None
        if data.get("truck_from") == via:
            nm = self.distance(via, final)
            return dict(via=via, destination=final, distance_nm=round(nm) if nm is not None else None, authorized=True)
        if any(data.get(field) for field in ("truck_from", "connection", "organic_export_path", "strategic_export_path")):
            return None
        if external or not (nm := self.progress(origin, via, final, detour)) or not handling_allowed(data, handling):
            return None
        if via == (data.get("origin") or {}).get("icao"):
            return None
        final_at = arrival + TRANSFER_MINUTES * 60 if arrival else None
        if deadline and final_at and final_at > deadline:
            return None
        if final_at and self.alternatives:
            customer = data.get("customer_ref")
            if self.alternatives(origin, final, customer, weight, self.now, final_at):
                return None
            if self.alternatives(via, final, customer, weight, arrival, final_at):
                return {"onward": True}
        return dict(via=via, destination=final, distance_nm=round(nm), transit_min=TRANSFER_MINUTES,
                    authorized=False)


def frozen(items):
    return {item["id"]: item["road_feeder"] for item in items if item.get("road_feeder")}


def delivered_at(feeder, arrival):
    return arrival + feeder.get("transit_min", 0) * 60
