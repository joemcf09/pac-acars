"""Read-only structural analysis of the effective SOC schedule catalogue."""

from collections import defaultdict
from datetime import datetime, timedelta, timezone
from itertools import groupby
import json

import schedule_calendar as cal
import scheduled_aircraft
import schedules

DEFAULT_DAYS = 7
MAX_DAYS = 31


def _walk(seed, neighbors, seen):
    seen.add(seed)
    pending = [seed]
    component = {seed}
    while pending:
        for airport in neighbors(pending.pop()):
            if airport not in seen:
                seen.add(airport)
                component.add(airport)
                pending.append(airport)
    return component


def _components(airports, neighbors):
    seen = set()
    return [_walk(code, neighbors, seen) for code in airports if code not in seen]


def _largest(components):
    # Stable even when two networks have the same number of airports.
    return min(components, key=lambda component: (-len(component), min(component)))


def _directional(main, inbound, outbound):
    # Kosaraju's algorithm uses an explicit stack so long chains work as well
    # as the dense hub network. Use the largest strongly connected core.
    visited, ordered = set(), []
    for airport in sorted(main):
        if airport in visited:
            continue
        visited.add(airport)
        stack = [(airport, iter(outbound[airport]))]
        while stack:
            code, neighbors = stack[-1]
            neighbor = next(neighbors, None)
            if neighbor is None:
                ordered.append(code)
                stack.pop()
            elif neighbor not in visited:
                visited.add(neighbor)
                stack.append((neighbor, iter(outbound[neighbor])))
    core = _largest(_components(reversed(ordered), inbound.__getitem__))
    if len(core) == len(main):
        return set()
    anchor = min(core)
    return _walk(anchor, outbound.__getitem__, set()) - _walk(anchor, inbound.__getitem__, set())


def _report(lanes, services, sectors):
    inbound, outbound = defaultdict(set), defaultdict(set)
    incoming_types, outgoing_types = defaultdict(set), defaultdict(set)
    for (origin, destination), types in lanes.items():
        outbound[origin].add(destination)
        inbound[destination].add(origin)
        outgoing_types[origin].update(types)
        incoming_types[destination].update(types)
    airports = sorted(inbound.keys() | outbound.keys())
    components = _components(airports, lambda code: inbound[code] | outbound[code])
    main = _largest(components) if components else set()
    directional = _directional(main, inbound, outbound) if main else set()
    isolated = sorted(sorted(group) for group in components if group is not main)
    summary = dict(airports=len(airports), connections=len(lanes), services=len(services), scheduled_sectors=sectors,
                   both=0, no_entry=0, no_exit=0, limited=0, aircraft_exceptions=0,
                   aircraft_type_pairs=0, isolated_components=len(isolated), directional_isolation=len(directional))
    exceptions = []
    for code in airports:
        arrivals, departures = len(inbound[code]), len(outbound[code])
        summary["both"] += bool(arrivals and departures)
        types = sorted(incoming_types[code] - outgoing_types[code])
        summary["aircraft_type_pairs"] += len(types)
        issues = []
        for key, found in (
            ("no_entry", not arrivals),
            ("no_exit", not departures),
            ("limited", arrivals == 1 or departures == 1),
            ("aircraft_exceptions", bool(types)),
        ):
            if found:
                issues.append(key)
                summary[key] += 1
        if code not in main:
            issues.append("isolated")
        if code in directional:
            issues.append("directional_isolation")
        if issues:
            exceptions.append(dict(airport=code, inbound=arrivals, outbound=departures,
                                   types=types, advisories=issues))
    return dict(summary=summary, exceptions=exceptions, isolated_components=isolated,
                main_component_airports=len(main))


def _effective_periods(rows, days, draft):
    def active(day):
        release = schedules._active(rows, day)
        if draft and day >= draft[2] and (not release or release["state"] != "retired"):
            return draft[0], draft[1], True
        if release and release["state"] == "published":
            return release["terms"], release["release"], False
        return None

    # Group contiguous days with the same definition. A retirement supersedes
    # an older release and any unsubmitted draft still retained on the service.
    for definition, period in groupby(days, active):
        if definition:
            first, *rest = period
            terms, release, is_draft = definition
            yield terms, release, first, rest[-1] if rest else first, is_draft


def _draft(terms, day, last, fleet, context, zones):
    first = max(day, terms["start"])
    advanced = cal.model(terms) == "advanced"
    if not terms["numbers"] or any(not leg["block"] or (advanced and not leg["departure"]) for leg in terms["legs"]):
        return None
    if terms["end"] and terms["end"] < first:
        return None
    try:
        eligible, _ = cal.suitable_types(terms, context["airports"], fleet, context["distance"], context["routes"])
    except ValueError:
        return None
    if advanced:
        _, errors = cal.calendar(terms, zones, eligible, first=cal.local_date(day), last=cal.local_date(last))
        if errors:
            return None
    return terms, dict(eligible=eligible, zones=zones), first


def _sector_types(terms, release, fleet, context, estimate, migrated):
    policy = cal.assignment_policy(terms, migrated=migrated)
    advanced = cal.model(terms) == "advanced"
    separate = policy == "restricted" and (not terms.get("aircraft_assignment") or bool(terms.get("contract_id")))
    for index, (leg, published) in enumerate(zip(terms["legs"], release["eligible"], strict=True)):
        mission = dict(aircraft=published, origin={"icao": leg["origin"]}, destination={"icao": leg["destination"]})
        if index == 0 and not advanced and release.get("legacy", {}).get("gravel_kit"):
            mission["gravel_kit"] = True
        rules = scheduled_aircraft.with_equipment_rules(
            mission, leg, context["routes"], policy, advanced=advanced, separate_divisions=separate)
        yield scheduled_aircraft.eligible_types(rules, fleet, context, estimate)


def _sectors(service, terms, release, first, last, proposed, cancelled, withdrawn):
    if cal.model(terms) == "basic":
        dates = cal.dates(cal.local_date(max(first, terms["start"])), cal.local_date(min(last, terms["end"] or last)))
        if any(not any(p["start"] <= day.isoformat() <= p["end"] for p in terms["suspensions"]) for day in dates):
            leg = terms["legs"][0]
            yield 1, leg["origin"], leg["destination"]
        return
    rows, errors = cal.calendar(terms, release["zones"], release["eligible"],
                                first=cal.local_date(first), last=cal.local_date(last))
    blocked_days = {error["date"] for error in errors}
    for row in rows:
        day = row["service_day"]
        identity = f"{service}:{day}:{row['leg']}"
        if day not in blocked_days and identity not in cancelled and (proposed or identity not in withdrawn):
            yield row["leg"], row["origin"], row["destination"]


def _released(con, first, last):
    groups = defaultdict(list)
    for row in con.execute("""SELECT service,rev,state,effective,terms,release
        FROM soc_revision r WHERE effective<=?
        AND (effective>? OR rev=(SELECT MAX(p.rev) FROM soc_revision p WHERE p.service=r.service AND p.effective<=?))
        ORDER BY service,rev DESC""", (last, first, first)):
        groups[row["service"]].append(dict(row, terms=json.loads(row["terms"]), release=json.loads(row["release"])))
    return groups


def _exceptions(con, first, last):
    # Use the existing departure indexes. The UTC bounds allow for IANA
    # offsets and later sectors relative to the anchor service day.
    def midnight(day):
        return int(datetime.combine(day, datetime.min.time(), timezone.utc).timestamp())

    bounds = (midnight(first) - 3 * 86400, midnight(last) + (cal.MAX_OFFSET + 2) * 86400,
              first.isoformat(), last.isoformat())
    cancelled = {row[0] for row in con.execute(
        "SELECT id FROM soc_cancellation WHERE dep>=? AND dep<? AND service_day BETWEEN ? AND ?", bounds)}
    withdrawn = {row[0] for row in con.execute(
        "SELECT id FROM soc_sector WHERE dep>=? AND dep<? AND service_day BETWEEN ? AND ? AND state='withdrawn'", bounds)}
    return cancelled, withdrawn


def audit(con, filters, now, fleet, context, *, commercial=False):
    today = schedules.today(now)
    first = cal.local_date(filters.get("start") or today.isoformat(), "Analysis start")
    days = cal.bounded(filters.get("days", DEFAULT_DAYS), 1, MAX_DAYS, "Analysis days")
    last = first + timedelta(days=days - 1)
    cal.local_date(last.isoformat(), "Analysis end")
    model, type_code, division = (filters.get(key, "") for key in ("scheduling_model", "type", "division"))
    scope = filters.get("scope", "published")
    if (scope not in ("published", "proposed") or model not in ("", "basic", "advanced") or
            type_code and (type_code not in fleet or fleet[type_code].get("retired")) or
            division and division not in context["divisions"]):
        raise ValueError("Choose a valid network, scheduling model, active aircraft type and fleet division.")
    calendar_days = [day.isoformat() for day in cal.dates(first, last)]
    releases = _released(con, calendar_days[0], calendar_days[-1])
    drafts = {row[0]: json.loads(row[1]) for row in con.execute(
        "SELECT id,draft FROM soc_service WHERE draft IS NOT NULL")} if scope == "proposed" and last >= today else {}
    zones = schedules.zone_map(con) if drafts else {}
    managed_contracts = {row[0] for row in con.execute("SELECT id FROM acmi_contracts")} if commercial else set()

    def visible(terms):
        contract = terms.get("contract_id")
        return not contract or (commercial and contract not in managed_contracts)

    cancelled, withdrawn = _exceptions(con, first, last)
    migration = {(row["service"], row["source"]) for row in con.execute(
        "SELECT service,source FROM soc_legacy_migration WHERE number_source=1")}
    route_estimate = scheduled_aircraft.estimator(context, fleet)

    def estimate(code, origin, destination):
        # The structural estimate uses great-circle distance and fuel reserves.
        # A reciprocal sector reuses that calculation with its airports reversed.
        if origin <= destination:
            return route_estimate(code, origin, destination)
        arrival, departure, distance, fuel = route_estimate(code, destination, origin)
        return departure, arrival, distance, fuel

    selected_fleet = {code: profile for code, profile in fleet.items() if (not type_code or code == type_code)
                      and (not division or profile["division"] == division)}
    lanes, services = defaultdict(set), set()
    sector_count = omitted_drafts = 0
    draft_start = max(today.isoformat(), calendar_days[0])
    for service in releases.keys() | drafts.keys():
        draft = drafts.get(service)
        proposed = None
        if (draft and visible(draft) and draft["start"] <= calendar_days[-1]
                and (not draft["end"] or draft["end"] >= draft_start)):
            proposed = _draft(draft, draft_start, calendar_days[-1], fleet, context, zones)
            omitted_drafts += proposed is None
        basic_sectors = set()
        for terms, release, left, right, is_draft in _effective_periods(releases.get(service, ()), calendar_days, proposed):
            if not visible(terms) or (model and cal.model(terms) != model):
                continue
            advanced = cal.model(terms) == "advanced"
            sectors = list(_sectors(service, terms, release, left, right, is_draft, cancelled, withdrawn))
            if not sectors:
                continue
            migrated = (service, terms["legs"][0]["route"]) in migration
            types = list(_sector_types(terms, release, selected_fleet, context, estimate, migrated))
            for index, origin, destination in sectors:
                if types[index - 1]:
                    edge = (origin, destination)
                    lanes[edge].update(types[index - 1])
                    services.add(service)
                    if advanced or edge not in basic_sectors:
                        sector_count += 1
                    if not advanced:
                        basic_sectors.add(edge)
    result = _report(lanes, services, sector_count)
    return dict(result, omitted_drafts=omitted_drafts, scope=scope, start=first.isoformat(), end=last.isoformat())
