"""Validated native warehouse pressure and its feature activation policy."""
from bisect import bisect_left
import math
import os


SETTING = "soft_warehouse_capacity"
KEY = "warehouse_pressure"
EFFECTIVE_CURVE = "effective_warehouse_pressure_curve"
DEFAULT_CURVE = ((0, 1), (50, 1), (70, 1), (85, .9), (100, .75), (125, .55),
                 (150, .35), (175, .2), (200, .1), (250, 0))


def available():
    return os.environ.get("PAC_STAGING") == "1" and os.environ.get("PAC_WAREHOUSE_EXPERIMENT") == "1"


def clean(settings):
    if not isinstance(settings, dict) or set(settings) - {"mode", "curve"}:
        raise ValueError("Choose a warehouse pressure mode and curve.")
    mode = settings.get("mode")
    if mode not in ("hard", "soft"):
        raise ValueError("Choose hard or soft warehouse pressure.")
    curve = settings.get("curve", DEFAULT_CURVE)
    if not isinstance(curve, (list, tuple)) or not 3 <= len(curve) <= 20:
        raise ValueError("Enter three to twenty warehouse pressure breakpoints.")
    result = []
    for point in curve:
        if (not isinstance(point, (list, tuple)) or len(point) != 2
                or any(type(value) not in (int, float) or not math.isfinite(value) for value in point)):
            raise ValueError("Enter finite occupancy percentages and generation factors for each breakpoint.")
        pct, factor = point
        if not 0 <= pct <= 250 or not 0 <= factor <= 1 or (result and
                (pct <= result[-1][0] or factor > result[-1][1])):
            raise ValueError("Warehouse occupancy must increase and generation factors must stay level or decrease.")
        result.append([pct, factor])
    if (result[0] != [0, 1] or result[-1][1] != 0 or not 100 < result[-1][0]
            or any(factor == 0 for _, factor in result[:-1])):
        raise ValueError("Start at full generation, then reach zero only at a ceiling above normal capacity.")
    return {"mode": mode, "curve": result}


def enabled(settings):
    import cargo_daily

    return settings.get(SETTING) is True and cargo_daily.enabled(settings)


def experiment_available(settings):
    # An explicit Feature Management choice takes precedence, including a
    # disable on an isolated host. Older benchmark profiles have no choice.
    return SETTING not in settings and available()


def effective_config(config, settings):
    if enabled(settings):
        return dict(config, **{EFFECTIVE_CURVE: DEFAULT_CURVE})
    if SETTING in settings and KEY in config and available():
        return dict(config, **{EFFECTIVE_CURVE: None})
    return config


def active_curve(config):
    if config and EFFECTIVE_CURVE in config:
        return config[EFFECTIVE_CURVE]
    if config and (settings := config.get(KEY)) and settings["mode"] == "soft" and available():
        return settings["curve"]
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
