"""Versioned Staff demand settings, committed with the existing audit record."""
from dataclasses import asdict, dataclass
from decimal import Decimal
import hashlib
import json
import math

import cargo_markets
import staff_roles
import warehouse_pressure
from warehouses import CAPACITY_MAX_LBS, CAPACITY_MIN_LBS

ACTION = "cargo_demand_configuration"
KEY = "cargo_demand_management"
VERSION = 1
MAX_OVERRIDES = 250
AIRPORT_MAX = 300
HARD_ADMISSION = 85
MAX_ORGANIC_EXPORT_LBS_DAY = 150_000
MAX_EXPORT_GATEWAYS = 5
EXPORT_PRESETS = {
    "North American Export": (85, 10, 5, 0, 0, 0, 0),
    "Transatlantic Export": (20, 70, 10, 0, 0, 0, 0),
    "Asia-Pacific Export": (10, 0, 0, 70, 0, 0, 20),
    "Balanced Global Export": (30, 25, 15, 15, 5, 5, 5),
}
EXPORT_REGIONS = ("NA", "EU", "ME", "AS", "AF", "SA", "OC")


@dataclass(frozen=True)
class Field:
    label: str
    default: float
    low: float
    high: float
    unit: str
    help: str
    group: str = "advanced"


DEPARTURE_TARGET = "departure_target_pct"

FIELDS = {
    DEPARTURE_TARGET: Field("Target freight load factor", 45, 0, 100, "%",
        "Share of estimated net lift considered when capturing freight for an eligible departure.", "general"),
    "daily_domestic_pct": Field("Domestic base load factor", 45, 0, 100, "%", "Reference share on a daily domestic service.", "daily"),
    "daily_international_pct": Field("International base load factor", 50, 0, 100, "%", "Reference share on a daily international service.", "daily"),
    "daily_variation_pct": Field("Daily variation", 20, 0, 40, "points", "Symmetric variation in percentage points, seeded once per UTC day.", "daily"),
    "daily_directional": Field("Directional adjustment", 1, 0, 1, "", "Set to 1 to apply the bounded regional direction profile.", "daily"),
    "daily_seasonal": Field("Seasonal adjustment", 1, 0, 1, "", "Set to 1 to use the applicable seasonal uplift once.", "daily"),
    "global_pct": Field("Global demand", 100, 0, 250, "%", "Scales both native tender components. Zero pauses new native orders.", "general"),
    "hub_pct": Field("Hub demand", 100, 0, 1000, "%", "Scales tenders originating at PAC hubs. Standard is equivalent to the old hub setting of 6.", "general"),
    "station_pct": Field("Other-station demand", 100, 0, 1000, "%", "Scales tenders originating elsewhere. Standard is equivalent to the old station setting of 2.", "general"),
    "baseline": Field("Thin-market baseline", 1200, 0, 12000, "lb/day per score", "Expected pounds on a market with no established service, before the other adjustments."),
    "profile": Field("Established tender multiplier", 2.60, 0, 4, "×", "Scales the existing route freight profile and service component only."),
    "published_pct": Field("Published timetable confidence", 55, 0, 100, "%", "Share of dated departures used as evidence. PAC uses the stronger of published and observed evidence."),
    "connect_baseline_pct": Field("Connecting baseline", 25, 0, 100, "%", "Share of the thin-market baseline used for an air connection."),
    "connect_profile_pct": Field("Established connections", 60, 0, 100, "%", "Share of the established component used for an air connection. The weaker sector limits service."),
    "road_pct": Field("Road-feeder demand", 12, 0, 50, "%", "Scales tenders for eligible domestic mainland-US road feeders."),
    "anchorage_pct": Field("Anchorage local endpoint", 35, 0, 100, "%", "Applies to Anchorage orders with an endpoint outside Alaska. Through freight keeps its original market."),
    "history_days": Field("Completed service window", 14, 7, 28, "days", "Lookback for completed human and commercial Otto flights. Published departures use the same forward window."),
    "grace_days": Field("Service inactivity grace", 2, 0, 7, "days", "Time since the last completion before the observed frequency starts to decline."),
    "decay_days": Field("Service inactivity decay", 12, 2, 28, "days", "Time after the grace period over which observed frequency tapers to zero."),
    "observed_pct": Field("Completed service weight", 100, 25, 125, "%", "Scales observed completion frequency before comparing it with the published timetable."),
    "service_ceiling": Field("Service frequency ceiling", 3, 1, 5, "departures/day", "Caps the frequency used in the market estimate. It does not limit operations."),
    "season_pct": Field("Seasonal uplift", 20, 0, 50, "%", "Adds demand once for a matching DC-02 season and supplies the seasonal share of orders."),
    "reputation_pct": Field("Reputation influence", 100, 0, 100, "%", "Controls how much of the retained commercial reputation adjustment affects new tenders."),
    "queue_tolerance": Field("Outbound queue tolerance", 1, .5, 2, "loads", "Amount of eligible waiting freight before new tenders for the same sector taper."),
    "queue_power": Field("Outbound queue taper", 2, 1, 4, "exponent", "A higher value reduces new orders more sharply once the sector queue exceeds its tolerance."),
    "shed_power": Field("Warehouse taper", 1.6, .5, 3, "exponent", "A higher value keeps more ordinary staging space usable before tapering toward the admission ceiling."),
    "admission_pct": Field("Native admission ceiling", HARD_ADMISSION, 30, HARD_ADMISSION, "% of physical capacity", "New native AWBs must fit below this ceiling. Existing and inbound commitments can still arrive."),
}
PRESETS = {
    "conservative": {"label": "Conservative", "global_pct": 75, "purpose": "Lower pressure when lift is limited or sheds are slow to turn.",
        "evidence": "Synthetic week · 48.7% utilization · 19.5% operating margin · 146 expirations"},
    "balanced": {"label": "Balanced", "global_pct": 100, "purpose": "Standard profile for established recurring service.",
        "evidence": "Synthetic week · 48.5% utilization · 22.4% operating margin · 165 expirations"},
    "aggressive": {"label": "Aggressive", "global_pct": 125, "purpose": "Additional tenders for monitored markets with available lift and shed room.",
        "evidence": "Synthetic week · 49.9% utilization · 24.9% operating margin · 183 expirations"},
}


def defaults():
    return {key: field.default for key, field in FIELDS.items()}


def preset_fields(name):
    if not isinstance(name, str) or name not in PRESETS:
        raise ValueError("Choose Conservative, Balanced or Aggressive.")
    return defaults() | {"global_pct": PRESETS[name]["global_pct"]}


def current(con, settings, legacy):
    """The latest audit snapshot is both the live configuration and its revision."""
    row = con.execute("""SELECT audit_id,after_state FROM staff_role_audit
        WHERE action='cargo_demand_configuration' AND role_id='cargo_demand_management'
        ORDER BY audit_id DESC LIMIT 1""").fetchone()
    if row:
        saved = json.loads(row["after_state"])["configuration"]
        return dict(saved, fields=defaults() | saved["fields"]), str(row["audit_id"]), False
    state, invalid = inherited(settings, legacy)
    fingerprint = hashlib.sha256(json.dumps(state, sort_keys=True).encode()).hexdigest()
    return state, "inherited-" + fingerprint, invalid


def runtime(con, settings, legacy):
    saved, revision, invalid = current(con, settings, legacy)
    return warehouse_pressure.effective_config(saved, settings, con), revision, invalid


def inherited(settings, legacy):
    participation, invalid = cargo_markets.configured(settings)
    fields = defaults() | {"hub_pct": legacy["hub_target"] * 100 / 6, "station_pct": legacy["station_target"] * 100 / 2}
    state = {"version": VERSION, "profile": "balanced" if fields == preset_fields("balanced") else "custom",
             "fields": fields, "participation": participation, "overrides": {},
             "legacy": {key: legacy[key] for key in ("hub_target", "station_target", "stations")}}
    return state, invalid


def metadata():
    return {"fields": {key: asdict(field) for key, field in FIELDS.items()},
            "presets": {name: dict(info, fields=preset_fields(name), version=VERSION)
                        for name, info in PRESETS.items()},
            "regions": cargo_markets.REGION_NAMES, "airport_max": AIRPORT_MAX, "airport_limit": MAX_OVERRIDES,
            "capacity_min_lbs": CAPACITY_MIN_LBS, "capacity_max_lbs": CAPACITY_MAX_LBS,
            "organic_export_max_lbs_day": MAX_ORGANIC_EXPORT_LBS_DAY,
            "organic_export_regions": EXPORT_REGIONS, "organic_export_max_gateways": MAX_EXPORT_GATEWAYS,
            "organic_export_presets": {name: dict(zip(EXPORT_REGIONS, shares)) for name, shares in EXPORT_PRESETS.items()}}


def number(value, low, high, label, *, whole=False):
    if (type(value) not in (int, float) or not low <= value <= high
            or not math.isfinite(value) or (whole and type(value) is not int)):
        raise ValueError(f"Enter {'a whole number' if whole else 'a number'} from {low} to {high} for {label}.")
    return value


def overrides(raw, airports):
    if not isinstance(raw, dict) or len(raw) > MAX_OVERRIDES:
        raise ValueError(f"Enter up to {MAX_OVERRIDES} explicit ICAO overrides.")
    result = {}
    for code, row in raw.items():
        if code not in airports or not isinstance(row, dict) or set(row) - {
                "origin_pct", "dest_pct", "reason", "admission_pct", "capacity_lbs", "intermediate_pressure_pct",
                "organic_export_enabled", "organic_export_lbs_day", "organic_export_distribution",
                "organic_export_apply_standard", "organic_export_gateways", "organic_export_redistribute",
                "organic_export_justification", "organic_export_additional"}:
            raise ValueError("Use an airport's canonical ICAO code and supported override fields.")
        origin = number(row.get("origin_pct", 100), 0, AIRPORT_MAX, "airport origin demand")
        dest = number(row.get("dest_pct", 100), 0, AIRPORT_MAX, "airport destination demand")
        reason = staff_roles.text(row.get("reason", ""), 240, "Override reason")
        export = export_configuration(code, row, airports, reason)
        cap = row.get("admission_pct")
        if cap is not None:
            cap = number(cap, 30, HARD_ADMISSION, "airport native admission ceiling")
        capacity = row.get("capacity_lbs")
        influence = row.get("intermediate_pressure_pct")
        if capacity is not None:
            capacity = number(capacity, CAPACITY_MIN_LBS, CAPACITY_MAX_LBS, "physical warehouse capacity (lb)", whole=True)
        if influence is not None:
            influence = number(influence, 0, 100, "intermediate warehouse pressure influence")
        if origin != 100 or dest != 100 or export or any(value is not None for value in (cap, capacity, influence)):
            result[code] = {"origin_pct": origin, "dest_pct": dest, "reason": reason, "admission_pct": cap} | export
            if capacity is not None:
                result[code]["capacity_lbs"] = capacity
            if influence is not None:
                result[code]["intermediate_pressure_pct"] = influence
    return result


def export_configuration(code, row, airports, reason):
    enabled, standard, redistribute, additional = switches = tuple(row.get(key, False) for key in
        ("organic_export_enabled", "organic_export_apply_standard", "organic_export_redistribute", "organic_export_additional"))
    if any(type(value) is not bool for value in switches):
        raise ValueError("Choose on or off for strategic export controls.")
    target = number(row.get("organic_export_lbs_day", 0), 0, MAX_ORGANIC_EXPORT_LBS_DAY,
                    "organic outbound demand (lb/day)", whole=True)
    distribution = row.get("organic_export_distribution")
    if distribution is not None:
        if not isinstance(distribution, dict) or distribution.keys() != cargo_markets.REGION_NAMES.keys():
            raise ValueError("Enter percentages for all seven commercial destination regions.")
        distribution = {region: number(distribution[region], 0, 100, cargo_markets.REGION_NAMES[region])
                        for region in EXPORT_REGIONS}
        shares = [Decimal(str(value)) for value in distribution.values()]
        if sum(shares) != 100 or any(share != share.quantize(Decimal("0.01")) for share in shares):
            raise ValueError("Destination percentages must total exactly 100%, with up to two decimal places each.")
    gateways = row.get("organic_export_gateways", [])
    if (not isinstance(gateways, list) or len(gateways) > MAX_EXPORT_GATEWAYS
            or any(not isinstance(gateway, str) or gateway not in airports or gateway == code for gateway in gateways)
            or len(set(gateways)) != len(gateways)):
        raise ValueError(f"Enter up to {MAX_EXPORT_GATEWAYS} distinct catalogue gateways outside the source airport.")
    justification = staff_roles.text(row.get("organic_export_justification", reason if enabled else ""), 240,
                                     "Commercial justification")
    if enabled and (not target or distribution is None or not justification.strip()):
        raise ValueError("Enter a positive daily target, a complete destination distribution and a commercial justification to enable exports.")
    if standard and distribution is None:
        raise ValueError("Enter a destination distribution before applying it to standard demand.")
    if not (target or distribution or gateways or standard or redistribute):
        return {}
    return dict(organic_export_enabled=enabled, organic_export_lbs_day=target,
                organic_export_distribution=distribution, organic_export_gateways=gateways,
                organic_export_apply_standard=standard, organic_export_redistribute=redistribute,
                organic_export_justification=justification, **({"organic_export_additional": True} if additional else {}))


def proposed(state, edits, airports):
    if not isinstance(edits, dict) or set(edits) - {
            "fields", "participation", "overrides", warehouse_pressure.KEY, warehouse_pressure.PROFILES}:
        raise ValueError("Choose supported demand configuration fields.")
    fields = edits.get("fields", {})
    if not isinstance(fields, dict) or set(fields) - FIELDS.keys():
        raise ValueError("Choose supported commercial settings.")
    clean = {key: number(value, FIELDS[key].low, FIELDS[key].high, FIELDS[key].label,
                         whole=key.endswith("_days")) for key, value in fields.items()}
    result = dict(state, fields=state["fields"] | clean)
    if result["fields"] != state["fields"]:
        result["profile"] = "custom"
    if "participation" in edits:
        result["participation"] = cargo_markets.participation(edits["participation"])
    if "overrides" in edits:
        result["overrides"] = overrides(edits["overrides"], airports)
    if warehouse_pressure.KEY in edits:
        if not warehouse_pressure.available():
            raise ValueError("Experimental warehouse pressure requires an isolated runtime.")
        result[warehouse_pressure.KEY] = warehouse_pressure.clean(edits[warehouse_pressure.KEY])
    if warehouse_pressure.PROFILES in edits:
        result[warehouse_pressure.PROFILES] = warehouse_pressure.clean_profiles(
            edits[warehouse_pressure.PROFILES], airports)
    return result


def change(state, body, airports):
    common = {"action", "revision", "reason", "confirmed", "confirm_capacity"}
    additional = {"save": {"edits"}, "legacy": {"edits"}, "preset": {"preset"},
                  "reset_regions": set(), "reset_overrides": set()}
    action = body.get("action") if isinstance(body, dict) else None
    if not isinstance(action, str) or action not in additional or set(body) - common - additional[action]:
        raise ValueError("Choose a supported configuration action.")
    reason = staff_roles.text(body.get("reason", ""), 240, "Reason")
    if action == "save":
        result = proposed(state, body.get("edits"), airports)
        if set(state["overrides"]) - result["overrides"].keys() and body.get("confirmed") is not True:
            raise ValueError("Confirm removal of the airport overrides.")
    elif action == "legacy":
        edits = body.get("edits")
        bounds = {"hub_target":40, "station_target":20, "stations":60}
        if not isinstance(edits, dict) or set(edits) != bounds.keys():
            raise ValueError("Enter all three legacy shipment-count settings.")
        result = dict(state, legacy={key: number(value, 0, bounds[key], key.replace("_", " "), whole=True)
                                     for key, value in edits.items()})
    elif body.get("confirmed") is not True:
        raise ValueError("Review and confirm the preset or reset.")
    elif action == "preset":
        profile = body.get("preset")
        result = dict(state, fields=preset_fields(profile) | {key: state["fields"][key] for key in FIELDS if key.startswith("daily_") or key == DEPARTURE_TARGET}, profile=profile)
    elif action == "reset_regions":
        result = dict(state, participation=cargo_markets.NEUTRAL.copy())
    elif action == "reset_overrides":
        result = dict(state, overrides={})
    else:
        raise ValueError("Choose a supported configuration action.")
    return result, reason


def persist(con, actor, previous, updated, action, reason):
    staff_roles.audit(con, actor, ACTION, KEY, {"configuration": previous},
                      {"configuration": updated, "operation": action, "reason": reason})


def admission(station, config):
    network_limit = config["fields"]["admission_pct"]
    airport_limit = config["overrides"].get(station, {}).get("admission_pct")
    return min(network_limit, airport_limit if airport_limit is not None else HARD_ADMISSION) / 100


def intermediate_influence(station, config):
    return config["overrides"].get(station, {}).get("intermediate_pressure_pct", 100) if config else 100


def organic_export_target(override):
    if override.get("organic_export_enabled") is True and override.get("organic_export_distribution"):
        return override.get("organic_export_lbs_day", 0)
    return 0


def export_activation_changed(saved, proposed):
    """A delegate can prepare an inactive strategy or stop further supplemental generation."""
    keys = ("organic_export_lbs_day", "organic_export_distribution", "organic_export_gateways",
            "organic_export_apply_standard", "organic_export_redistribute", "organic_export_additional")
    return any(organic_export_target(row) and (
        not organic_export_target(previous) or any(row.get(k) != previous.get(k) for k in keys)
    ) for code, row in proposed["overrides"].items() for previous in (saved["overrides"].get(code, {}),))


def market_adjustments(config, origin, destination, hubs):
    fields, airports = config["fields"], config["overrides"]
    return {"global": fields["global_pct"] / 100, "group": fields["hub_pct" if origin in hubs else "station_pct"] / 100,
            "origin": airports.get(origin, {}).get("origin_pct", 100) / 100,
            "destination": airports.get(destination, {}).get("dest_pct", 100) / 100}
