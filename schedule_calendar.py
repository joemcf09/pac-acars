"""Deterministic calendar and eligibility validation for Staff timetables."""

from datetime import date, datetime, time, timedelta, timezone
from functools import lru_cache
from itertools import pairwise
import re
import json
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, available_timezones

import aircraft_performance

UTC = timezone.utc
DAY = timedelta(days=1)
DAY_SECONDS = 86400
HORIZON_DAYS = 30
ROTATION_DAYS = 90
MAX_SEASON = 366
MAX_LEGS = 8
MAX_DELTA = 720
MAX_BATCH = 25
MAX_PROJECTION = 30_000
MAX_CSV = 200
MAX_OFFSET = 7
WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
INITIAL_ZONES = {
    "KCVG": "America/New_York", "PANC": "America/Anchorage",
    "KMIA": "America/New_York", "LIMC": "Europe/Rome",
    "VHHH": "Asia/Hong_Kong", "OMDW": "Asia/Dubai",
    "KORD": "America/Chicago", "RJTT": "Asia/Tokyo", "KLAX": "America/Los_Angeles",
}


class Conflict(ValueError):
    """An operation must be reviewed again against newer state."""


class Denied(ValueError):
    """The current Staff session lacks the required authority."""


def bounded(value, low, high, label):
    if isinstance(value, str) and re.fullmatch(r"-?[0-9]{1,9}", value):
        value = int(value)
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{label} must be a whole number from {low} to {high}.")
    return value


def text(value, limit, label, required=False):
    if not isinstance(value, str) or len(value) > limit or (required and not value.strip()) or any(
        ord(char) < 32 for char in value
    ):
        raise ValueError(f"{label} must be valid text of up to {limit} characters.")
    return value.strip()


def local_date(value, label="Date"):
    if isinstance(value, str) and re.fullmatch(r"[2-9][0-9]{3}-[0-9]{2}-[0-9]{2}", value) and not value.startswith("9999"):
        try:
            return date.fromisoformat(value)
        except ValueError:
            pass
    raise ValueError(f"{label} must be a calendar date in YYYY-MM-DD format.")


def dates(start, end):
    return (start + timedelta(days=i) for i in range((end - start).days + 1))


def validity(terms):
    return terms.get("validity") or ("indefinite" if not terms.get("end") else
                                    "once" if terms["start"] == terms["end"] else "seasonal")


def last_date(terms, first, days=MAX_SEASON):
    return local_date(terms["end"]) if terms.get("end") else max(first, local_date(terms["start"])) + DAY * (days - 1)


def overlap(left, right):
    return ((not left.get("end") or right["start"] <= left["end"]) and
            (not right.get("end") or left["start"] <= right["end"]))


def namespace(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Z][A-Z0-9]{1,7}", value.strip().upper()):
        raise ValueError("Use a 2–8 character operating namespace, such as PAC or a customer code.")
    return value.strip().upper()


def clock(value):
    if not isinstance(value, str) or not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", value):
        raise ValueError("Departure time must use 24-hour HH:MM format.")
    return value


def airport(value, airports):
    if not isinstance(value, str) or len(value) > 4 or value.strip().upper() not in airports:
        raise ValueError(f"Unknown airport ICAO code: {str(value)[:20]}.")
    return value.strip().upper()


@lru_cache(maxsize=1)
def iana_zones():
    return available_timezones()


def validate_zone(value):
    zone = text(value, 80, "IANA time zone", required=True)
    if zone not in iana_zones():
        raise ValueError(f"Unknown IANA time zone: {zone}.")
    return zone


@lru_cache(maxsize=256)
def zinfo(key):
    return ZoneInfo(key)


@lru_cache(maxsize=1)
def catalogue_zones():
    source = Path(__file__).with_name("schedule_airport_zones.json")
    return {airport: zone for airport, zone in json.loads(source.read_text(encoding="utf-8")).items()
            if zone in iana_zones()}


def clock_choices(day, hhmm, zone):
    local = datetime.combine(day, time.fromisoformat(hhmm))
    tz = zinfo(zone)
    candidates = {}
    for possibility in (0, 1):
        instant = local.replace(tzinfo=tz, fold=possibility).astimezone(UTC)
        if instant.astimezone(tz).replace(tzinfo=None) == local:
            candidates[possibility] = int(instant.timestamp())
    return candidates


def resolve_clock(day, hhmm, zone, fold=None):
    candidates = clock_choices(day, hhmm, zone)
    distinct = set(candidates.values())
    if not distinct:
        raise ValueError(f"{day} {hhmm} {zone} does not exist. Retiming or suppressing this date is required.")
    if len(distinct) == 1:
        return distinct.pop()
    if fold in candidates:
        return candidates[fold]
    alternatives = " or ".join(
        f"{datetime.fromtimestamp(ts, UTC):%H:%M} UTC (fold {f})" for f, ts in candidates.items()
    )
    raise ValueError(f"{day} {hhmm} {zone} is ambiguous. Choose {alternatives} or retime this date.")


def entries(data, low, high, label):
    if not isinstance(data, list) or not low <= len(data) <= high:
        raise ValueError(f"{label} must have {low}–{high} entries.")
    return data


def record(data, label):
    if not isinstance(data, dict):
        raise ValueError(f"Invalid {label}.")
    return data


def model(terms):
    # Immutable releases created before SOC-03 all describe dated services.
    return terms.get("scheduling_model", "advanced")


def route_name(legs):
    return " – ".join([legs[0]["origin"], *(leg["destination"] for leg in legs)])


def name_fields(data, legs):
    mode = data.get("name_mode") or ""
    if mode not in ("", "auto", "custom"):
        raise ValueError("Choose an automatic or custom service name.")
    if mode == "auto":
        return dict(name=route_name(legs), name_mode="auto")
    name = text(data.get("name", ""), 90, "Service name", required=mode == "custom")
    if not name:
        return dict(name=route_name(legs), name_mode="auto")
    return dict(name=name, **({"name_mode": mode} if mode else {}))


def definition_legs(data, airports, routes, fleet, divisions, *, incomplete):
    legs = []
    for ordinal, leg in enumerate(entries(data.get("legs"), 1, MAX_LEGS, "Sectors"), 1):
        leg = record(leg, f"sector {ordinal}")
        origin, destination = (airport(leg.get(key), airports) for key in ("origin", "destination"))
        if origin == destination:
            raise ValueError(f"Sector {ordinal} must depart and arrive at different airports.")
        if legs and legs[-1]["destination"] != origin:
            raise ValueError(f"Sector {ordinal} must depart from {legs[-1]['destination']}.")
        route = text(leg.get("route", ""), 24, "Legacy route").upper()
        if route and (
            route not in routes or routes[route]["origin"]["icao"] != origin
            or routes[route]["destination"]["icao"] != destination
        ):
            raise ValueError(f"Sector {ordinal} legacy route does not match {origin}–{destination}.")
        types = {text(t, 16, "Aircraft type").upper() for t in entries(leg.get("types", []), 0, 25, "Types")}
        groups = {text(t, 50, "Division") for t in entries(leg.get("divisions", []), 0, 12, "Divisions")}
        if types - fleet.keys() or groups - divisions:
            raise ValueError(f"Sector {ordinal} includes an unknown aircraft type or division.")
        if not types and not groups:
            raise ValueError(f"Choose aircraft types or divisions for sector {ordinal}.")
        departure = leg.get("departure")
        if departure or not incomplete:
            departure = clock(departure)
        legs.append(dict(origin=origin, destination=destination, route=route, departure=departure or "",
                         offset=bounded(leg.get("offset", 0), -2 if ordinal > 1 else 0,
                                        MAX_OFFSET if ordinal > 1 else 0, "Local day offset"),
                         block=bounded(leg.get("block"), 1, 1440, "Block minutes"),
                         turn=bounded(leg.get("turn", 0), 0, 1440, "Minimum ground minutes"),
                         types=sorted(types), divisions=sorted(groups)))
    return legs


def assignment_policy(terms, *, migrated=False):
    if terms.get("contract_id"):
        return "restricted"
    return terms.get("aircraft_assignment") or ("flexible" if migrated else "restricted")


def editable_assignment(data):
    value = data.get("aircraft_assignment") or ("restricted" if data.get("contract_id") else "flexible")
    if value not in ("flexible", "restricted"):
        raise ValueError("Choose Flexible or Restricted aircraft assignment.")
    if value == "flexible" and data.get("contract_id"):
        raise ValueError("Contracted services require Restricted aircraft assignment.")
    return value


def division_group(division):
    return "PAC Mainline" if division == "PAC Heavy" else division


ADVANCED_DIVISIONS = frozenset({"PAC Mainline", "PAC Feeder"})


def basic_definition(data, airports, routes, fleet, divisions, *, incomplete):
    start = local_date(data["start"], "First service date") if data.get("start") else None
    end = local_date(data["end"], "Last service date") if data.get("end") else None
    if start and end and end < start:
        raise ValueError("Last service date precedes the first service date.")
    if data.get("contract_id") and not str(data.get("customer_ref", "")).startswith("acmi:"):
        raise ValueError("The Basic contract draft requires its registered ACMI customer.")
    if data.get("exceptions"):
        raise ValueError("Basic services cannot have departure exceptions.")
    leg = record(entries(data.get("legs"), 1, 1, "Basic sectors")[0], "sector")
    if leg.get("departure") or any(leg.get(key) not in (0, "0", "", None) for key in ("offset", "turn")):
        raise ValueError("Basic services cannot have timetable times, offsets or turnaround.")
    numbers = record(data.get("numbers", {}), "flight number")
    if set(numbers) - {"basic"}:
        raise ValueError("Enter one Basic flight number.")
    number = numbers.get("basic")
    if not number and not incomplete:
        raise ValueError("Enter the Basic flight number.")
    legs = definition_legs(data, airports, routes, fleet, divisions, incomplete=True)
    common = dict(scheduling_model="basic", aircraft_assignment=editable_assignment(data), start=start.isoformat() if start else "",
                  end=end.isoformat() if end else None, suspensions=[], exceptions=[],
                  namespace=namespace(data.get("namespace")),
                  customer=text(data.get("customer", ""), 45, "Customer"),
                  numbers={"basic": bounded(number, 1, 999999, "Flight number")} if number else {},
                  category=text(data.get("category", "Mainline"), 48, "Service category", required=True),
                  group=text(data.get("group", ""), 60, "Schedule group"),
                  notes=text(data.get("notes", ""), 500, "Staff notes"),
                  legs=legs, **name_fields(data, legs))
    if data.get("customer_ref"):
        common["customer_ref"] = text(data["customer_ref"], 160, "Customer reference", True)
    if data.get("contract_id"):
        common["contract_id"] = text(data["contract_id"], 100, "Contract ID", True)
    for period in entries(data.get("suspensions", []), 0, 25, "Suspensions"):
        datespan = record(period, "suspension")
        left, right = (local_date(datespan.get(key), "Suspension date") for key in ("start", "end"))
        if left > right or start and left < start or end and right > end:
            raise ValueError("Suspension dates must fall within the service validity.")
        common["suspensions"].append(dict(start=left.isoformat(), end=right.isoformat()))
    return common


def definition(data, airports, routes, fleet, divisions, *, incomplete=False):
    """Normalize an editable document. Membership is checked again on publication."""
    data = record(data, "schedule")
    if model(data) == "basic":
        return basic_definition(data, airports, routes, fleet, divisions, incomplete=incomplete)
    if model(data) != "advanced":
        raise ValueError("Choose Basic or Advanced scheduling.")
    start = local_date(data.get("start"), "First service date")
    mode = data.get("validity") or ("once" if data.get("start") == data.get("end") else "seasonal")
    if mode not in ("indefinite", "seasonal", "once"):
        raise ValueError("Choose Indefinite, Seasonal or One-time validity.")
    end = (None if mode == "indefinite" else start if mode == "once" else
           local_date(data.get("end"), "Last service date"))
    if end and not 0 <= (end - start).days < MAX_SEASON:
        raise ValueError(f"Choose a date range of at most {MAX_SEASON} inclusive days.")
    basis = data.get("basis")
    if basis not in ("local", "utc"):
        raise ValueError("Choose airport-local or UTC departure entry.")
    numbers = {}
    for weekday, number in record(data.get("numbers"), "weekday numbers").items():
        weekday = bounded(weekday, 0, 6, "Weekday")
        numbers[str(weekday)] = bounded(number, 1, 999999, f"{WEEKDAYS[weekday]} flight number")
    if not numbers and not incomplete:
        raise ValueError("Enter a flight number for at least one operating day.")
    if mode == "once" and numbers and set(numbers) != {str(start.weekday())}:
        raise ValueError("Enter one flight number for the one-time service date.")
    legs = definition_legs(data, airports, routes, fleet, divisions, incomplete=incomplete)

    exceptions = {}
    for item in entries(data.get("exceptions", []), 0, MAX_SEASON, "Date exceptions"):
        item = record(item, "date exception")
        day = local_date(item.get("date"), "Exception date")
        key = day.isoformat()
        if day < start or end and day > end or key in exceptions or str(day.weekday()) not in numbers:
            raise ValueError(f"Exception {key} must be unique and fall on an operating date.")
        action = item.get("action")
        if action == "skip":
            exceptions[key] = dict(date=key, action=action)
            continue
        if action != "retime":
            raise ValueError("Choose suppress or retime for the date exception.")
        timings = {}
        for timing in entries(item.get("timings"), 1, len(legs), "Exception sectors"):
            timing = record(timing, "sector exception")
            leg = bounded(timing.get("sector"), 1, len(legs), "Exception sector")
            if leg in timings:
                raise ValueError(f"Exception {key} repeats sector {leg}.")
            entry = {"sector": leg}
            if timing.get("departure") not in (None, ""):
                entry["departure"] = clock(timing["departure"])
            if timing.get("fold") not in (None, ""):
                entry["fold"] = bounded(timing["fold"], 0, 1, "DST fold")
            if not entry.keys() & {"departure", "fold"}:
                raise ValueError("Enter a replacement time or DST fold for the exception.")
            timings[leg] = entry
        exceptions[key] = dict(date=key, action=action, timings=list(timings.values()))
    suspensions = []
    for item in entries(data.get("suspensions", []), 0, 25, "Suspensions"):
        item = record(item, "suspension")
        left = local_date(item.get("start"), "Suspension start")
        right = local_date(item.get("end"), "Suspension end")
        if not start <= left <= right or end and right > end:
            raise ValueError("Suspension dates must fall within the service season.")
        suspensions.append(dict(start=left.isoformat(), end=right.isoformat()))
    contract = text(data.get("contract_id", ""), 100, "Contract ID")
    commercial = {"contract_id": contract} if contract else {}
    if data.get("customer_ref"):
        commercial["customer_ref"] = text(data["customer_ref"], 160, "Customer reference", True)
    if mode == "indefinite" or (mode == "seasonal" and start == end):
        commercial["validity"] = mode
    for key, limit in (("group", 60), ("category", 48), ("notes", 500)):
        if label := text(data.get(key, ""), limit, key.title()):
            commercial[key] = label
    return dict(aircraft_assignment=editable_assignment(data),
                namespace=namespace(data.get("namespace")), customer=text(data.get("customer", ""), 45, "Customer"),
                basis=basis, start=start.isoformat(), end=end.isoformat() if end else None, numbers=numbers, legs=legs,
                exceptions=list(exceptions.values()), suspensions=suspensions, **name_fields(data, legs), **commercial)


def runways_fit(runways, profile):
    return all(not runway or runway >= profile.get("min_rwy_ft", 0) for runway in runways)


def suitable_types(terms, airports, fleet, distance, routes=None):
    warnings = []
    eligible = []
    for ordinal, leg in enumerate(terms["legs"], 1):
        origin, dest = [airports[leg[k]] for k in ("origin", "destination")]
        runways = [a.get("rwy_ft") for a in (origin, dest)]
        nm = distance(origin["lat"], origin["lon"], dest["lat"], dest["lon"])
        flexible = assignment_policy(terms) == "flexible"
        grouped = flexible or bool(terms.get("aircraft_assignment") and not terms.get("contract_id"))
        ordinary_advanced = grouped and model(terms) == "advanced"
        groups = {division_group(name) if grouped else name for name in leg["divisions"]}
        if ordinary_advanced:
            groups = (groups & ADVANCED_DIVISIONS) if groups else ADVANCED_DIVISIONS
        division_limited = bool(leg["divisions"]) or ordinary_advanced
        permitted = [code for code, cfg in fleet.items() if not division_limited or
                     (division_group(cfg.get("division")) if grouped else cfg.get("division")) in groups]
        requested = [code for code in permitted if not leg["types"] or code in leg["types"]]
        legacy = (routes or {}).get(leg.get("route"), {})
        gravel_types = set(legacy["aircraft"]) if legacy.get("gravel_kit") else set()
        required = set(legacy["aircraft"]) if legacy.get("types_only") else None

        def fits_route(code):
            profile = fleet[code]
            return (not profile.get("retired")
                    and (required is None or code in required)
                    and (code in gravel_types or not gravel_types and runways_fit(runways, profile)))

        fits = sorted(code for code in requested if fits_route(code))
        if not fits:
            raise ValueError(f"Sector {ordinal} has no eligible active type for the route and runway.")
        if set(requested) - set(fits):
            warnings.append(f"Sector {ordinal} excludes {', '.join(sorted(set(requested) - set(fits)))} on current fleet data.")
        if not all(runways):
            warnings.append(f"Sector {ordinal} has incomplete runway data.")
        speeds = [fleet[code].get("cruise_ktas") or 0 for code in fits]
        speed = max(speeds)
        if speed and leg["block"] < nm * 60 / speed:
            warnings.append(f"Sector {ordinal} block time is shorter than the nominal cruise estimate.")
        for code in fits:
            if advisory := aircraft_performance.range_notice(code, fleet[code], nm):
                warnings.append(f"Sector {ordinal} {leg['origin']}–{leg['destination']}: {advisory}")
        if flexible:
            fits.extend(sorted(code for code in permitted if code not in fits and fits_route(code)))
        eligible.append(fits)
    return eligible, warnings


def check_projection_size(definitions, first):
    """Reject oversized proposals before resolving clocks or creating sector dictionaries."""
    count = sum(
        len(terms["legs"]) * sum(str(day.weekday()) in terms["numbers"]
                                 for day in dates(max(first, local_date(terms["start"])), last_date(terms, first)))
        for terms in definitions if model(terms) == "advanced"
    )
    if count > MAX_PROJECTION:
        raise ValueError(f"Preview at most {MAX_PROJECTION:,} dated sectors at once.")


def calendar(terms, zones, eligible, *, first=None, last=None):
    """Expand one season with frozen clock mappings. Errors retain date and sector."""
    if model(terms) == "basic":
        return [], []
    exceptions = {row["date"]: row for row in terms["exceptions"]}
    errors, sectors = [], []
    first = max(first or date.min, local_date(terms["start"]))
    finish = min(last, local_date(terms["end"])) if last and terms.get("end") else last or last_date(terms, first)
    for day in dates(first, finish):
        key = day.isoformat()
        number = terms["numbers"].get(str(day.weekday()))
        exception = exceptions.get(key, {})
        if (number is None or exception.get("action") == "skip"
                or any(period["start"] <= key <= period["end"] for period in terms["suspensions"])):
            continue
        timings = {item["sector"]: item for item in exception.get("timings", [])}
        occurrence = []
        for i, leg in enumerate(terms["legs"], 1):
            timing = timings.get(i, {})
            origin_zone = zones.get(leg["origin"])
            arrival_zone = zones.get(leg["destination"])
            if terms["basis"] == "local" and not origin_zone:
                errors.append(dict(date=key, sector=i, message=f"Set the IANA time zone for {leg['origin']}."))
                continue
            try:
                dep = resolve_clock(day + timedelta(days=leg["offset"]), timing.get("departure", leg["departure"]),
                                    origin_zone if terms["basis"] == "local" else "UTC", timing.get("fold"))
                arr = dep + leg["block"] * 60
                dep_local = local_label(dep, origin_zone)
                arr_local = local_label(arr, arrival_zone)
            except (ValueError, ZoneInfoNotFoundError) as exc:
                errors.append(dict(date=key, sector=i, message=str(exc)))
                continue
            occurrence.append(dict(service_day=key, leg=i, number=number, namespace=terms["namespace"],
                                   origin=leg["origin"], destination=leg["destination"], dep=dep, arr=arr,
                                   dep_local=dep_local, arr_local=arr_local, types=eligible[i - 1]))
        for previous, current in pairwise(occurrence):
            if current["dep"] < previous["arr"] + terms["legs"][current["leg"] - 1]["turn"] * 60:
                errors.append(dict(date=key, sector=current["leg"], message="Departure overlaps the previous sector or its required turnaround."))
        if len(occurrence) == len(terms["legs"]):
            sectors.extend(occurrence)
    return sectors, errors


def local_label(timestamp, zone):
    if zone:
        return f"{datetime.fromtimestamp(timestamp, zinfo(zone)):%Y-%m-%d %H:%M %Z %z} [{zone}]"
    return None
