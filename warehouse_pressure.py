"""Validated native warehouse pressure and its feature activation policy."""
from bisect import bisect_left
import math
import os
import re


SETTING = "soft_warehouse_capacity"
KEY = "warehouse_pressure"
PROFILES = "warehouse_pressure_profiles"
EFFECTIVE_CURVE = "effective_warehouse_pressure_curve"
EFFECTIVE_HUBS = "effective_warehouse_pressure_hubs"
DEFAULT_CURVE = ((0, 1), (50, 1), (70, 1), (85, .9), (100, .75), (125, .55),
                 (150, .35), (175, .2), (200, .1), (250, 0))
LEGACY = "legacy"
PRESETS = {
    LEGACY: {"name": "Legacy soft capacity", "curve": DEFAULT_CURVE},
    "balanced_hub": {"name": "Balanced hub",
        "curve": ((0, 1), (50, 1), (60, 1), (70, 1), (85, .9), (100, .75), (125, .30),
                  (150, .12), (175, .048), (200, .0192), (225, .0077), (250, 0))},
    "controlled_outstation": {"name": "Controlled outstation",
        "curve": ((0, 1), (50, 1), (60, 1), (70, .95), (85, .75), (100, .50), (125, .20),
                  (150, .08), (175, .03), (200, .01), (225, .0025), (250, 0))},
}
GROUPS = {"hub": "PAC hubs", "outstation": "Other stations"}
MAX_PROFILES = 24
MAX_AIRPORTS = 400
MIN_POINTS = 3
MAX_POINTS = 20


def available():
    return os.environ.get("PAC_STAGING") == "1" and os.environ.get("PAC_WAREHOUSE_EXPERIMENT") == "1"


def clean(settings):
    if not isinstance(settings, dict) or set(settings) - {"mode", "curve"}:
        raise ValueError("Choose a warehouse pressure mode and curve.")
    mode = settings.get("mode")
    if mode not in ("hard", "soft"):
        raise ValueError("Choose hard or soft warehouse pressure.")
    return {"mode": mode, "curve": clean_curve(settings.get("curve", DEFAULT_CURVE))}


def clean_curve(curve):
    if not isinstance(curve, (list, tuple)) or not MIN_POINTS <= len(curve) <= MAX_POINTS:
        raise ValueError("Enter three to twenty warehouse pressure breakpoints.")
    result = []
    for point in curve:
        if (not isinstance(point, (list, tuple)) or len(point) != 2
                or any(type(value) not in (int, float) or
                       (type(value) is float and not math.isfinite(value)) for value in point)):
            raise ValueError("Enter finite occupancy percentages and generation factors for each breakpoint.")
        pct, factor = point
        if not 0 <= pct <= 250 or not 0 <= factor <= 1 or (result and
                (pct <= result[-1][0] or factor > result[-1][1])):
            raise ValueError("Warehouse occupancy must increase and generation factors must stay level or decrease.")
        result.append([pct, factor])
    if (result[0] != [0, 1] or result[-1][1] != 0 or not 100 < result[-1][0]
            or any(factor == 0 for _, factor in result[:-1])):
        raise ValueError("Start at full generation, then reach zero only at a ceiling above normal capacity.")
    return result


def empty_profiles():
    return {"default": None, "groups": {}, "airports": {}, "custom": {}}


def clean_profiles(raw, airports):
    from staff_roles import text

    if not isinstance(raw, dict) or raw.keys() != empty_profiles().keys():
        raise ValueError("Enter warehouse pressure profiles and assignments.")
    custom = raw["custom"]
    if not isinstance(custom, dict) or len(custom) > MAX_PROFILES:
        raise ValueError(f"Use up to {MAX_PROFILES} custom warehouse pressure profiles.")
    profiles = {}
    names = {preset["name"].casefold() for preset in PRESETS.values()}
    for key, value in custom.items():
        if (not isinstance(key, str) or not re.fullmatch(r"custom-[a-z0-9-]{1,32}", key)
                or not isinstance(value, dict) or value.keys() != {"name", "curve"}):
            raise ValueError("Provide a name and curve for each custom warehouse pressure profile.")
        name = text(value["name"], 60, "Pressure profile name")
        if not name or name.casefold() in names:
            raise ValueError("Use a distinct name for each warehouse pressure profile.")
        names.add(name.casefold())
        profiles[key] = {"name": name, "curve": clean_curve(value["curve"])}

    identifiers = PRESETS.keys() | profiles.keys()
    default = raw["default"]
    if default is not None and (not isinstance(default, str) or default not in identifiers):
        raise ValueError("Select a saved or built-in default warehouse pressure profile.")
    groups, overrides = raw["groups"], raw["airports"]
    if not isinstance(groups, dict) or not groups.keys() <= GROUPS.keys():
        raise ValueError("Choose an existing airport group for each pressure profile assignment.")
    if (not isinstance(overrides, dict) or len(overrides) > MAX_AIRPORTS
            or not overrides.keys() <= airports.keys()):
        raise ValueError(f"Use up to {MAX_AIRPORTS} canonical airport codes for pressure overrides.")
    if any(not isinstance(key, str) or key not in identifiers for key in (*groups.values(), *overrides.values())):
        raise ValueError("Assign only saved or built-in warehouse pressure profiles.")
    return {"default": default, "groups": groups.copy(), "airports": overrides.copy(), "custom": profiles}


def enabled(settings):
    import cargo_daily

    return settings.get(SETTING) is True and cargo_daily.enabled(settings)


def experiment_available(settings):
    # An explicit Feature Management choice takes precedence, including a
    # disable on an isolated host. Older benchmark profiles have no choice.
    return SETTING not in settings and available()


def effective_config(config, settings, con=None):
    if enabled(settings):
        live = dict(config, **{EFFECTIVE_CURVE: DEFAULT_CURVE})
        if config.get(PROFILES, {}).get("groups"):
            live[EFFECTIVE_HUBS] = hub_codes(con)
        return live
    if SETTING in settings and KEY in config and available():
        return dict(config, **{EFFECTIVE_CURVE: None})
    return config


def hub_codes(con=None):
    import hubs

    return frozenset(hubs.codes(con))


def assignment(config, station, *, known_hubs=None):
    profiles = config.get(PROFILES, {})
    groups = profiles.get("groups", {})
    key = profiles.get("airports", {}).get(station)
    if key:
        source = "airport"
    else:
        if groups:
            if known_hubs is None:
                known_hubs = config.get(EFFECTIVE_HUBS)
                if known_hubs is None:
                    known_hubs = hub_codes()
            group = "hub" if station in known_hubs else "outstation"
            key = groups.get(group)
        if key:
            source = group
        elif key := profiles.get("default"):
            source = "default"
        else:
            key, source = LEGACY, "fallback"
    preset = PRESETS.get(key) or profiles["custom"][key]
    return key, source, preset


def active_curve(config, station=None):
    # With no station, return the original mode curve. Downstream and transfer
    # policies deliberately keep using that curve, including on staging.
    if config and EFFECTIVE_CURVE in config:
        if (station is not None and config[EFFECTIVE_CURVE] is not None
                and config.get(PROFILES)):
            return assignment(config, station)[2]["curve"]
        return config[EFFECTIVE_CURVE]
    if config and (settings := config.get(KEY)) and settings["mode"] == "soft" and available():
        return settings["curve"]
    return None


def description(config, station):
    if config and config.get(EFFECTIVE_CURVE) is not None:
        key, source, profile = assignment(config, station)
        return {"id": key, "name": profile["name"], "source": source}
    if active_curve(config):
        return {"id": "experiment", "name": "Isolated staging experiment", "source": "experiment"}
    return None


def multiplier(pct, curve=DEFAULT_CURVE):
    if pct <= 0:
        return 1
    if pct >= curve[-1][0]:
        return 0
    index = bisect_left(curve, pct, key=lambda point: point[0])
    lo, upper_factor = curve[index-1]
    hi, lower_factor = curve[index]
    return upper_factor + (lower_factor-upper_factor) * ((pct-lo)/(hi-lo))


def daily_remaining(allowance, admitted, factor):
    return max(0, allowance * factor - admitted)
