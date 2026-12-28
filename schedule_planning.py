"""Staff-only interactive lookups and draft planning. No operational assignments."""

from datetime import datetime, timedelta
from itertools import islice

import schedule_calendar as cal
import schedules as store
from economics import planned_block
from charter_customers import CUSTOMERS


def customer(con, ref):
    kind, _, key = ref.partition(":")
    if kind == "acmi":
        row = con.execute("SELECT name,code FROM acmi_customers WHERE id=?", (key,)).fetchone()
        return dict(ref=ref, name=row[0], code=row[1], source="ACMI customer") if row else None
    if kind == "charter":
        row = next((row for row in CUSTOMERS if row["id"] == key), None)
        return dict(ref=ref, name=row["name"], source="Charter catalogue") if row else None
    return None


def customers(con, query):
    matches = [dict(ref="charter:" + row["id"], name=row["name"], source="Charter catalogue")
               for row in CUSTOMERS if query in (row["name"] + " Charter catalogue").casefold()]
    matches.extend(dict(ref="acmi:" + row[0], name=row[1], code=row[2], source="ACMI customer")
                   for row in con.execute("""SELECT id,name,code FROM acmi_customers WHERE active=1
                       AND instr(lower(name || ' ' || code || ' ACMI customer'),lower(?))>0
                       ORDER BY name COLLATE NOCASE,id LIMIT 24""", (query,)))
    return sorted(matches, key=lambda row: (row["name"].casefold(), row["ref"]))[:24]


def customer_contracts(con, ref, query):
    kind, _, key = ref.partition(":")
    if kind != "acmi":
        return []
    return [dict(row) for row in con.execute("""WITH contracts AS (
        SELECT c.id,c.status,COALESCE(json_extract(d.proposal,'$.name'),c.name) AS name,
               COALESCE(json_extract(d.proposal,'$.customer_id'),c.customer_id) AS customer
        FROM acmi_contracts c LEFT JOIN acmi_draft_revisions d
        ON c.status='draft' AND d.contract_id=c.id AND d.revision=c.revision)
        SELECT id,name,status FROM contracts WHERE customer=? AND instr(lower(name || ' ' || id),lower(?))>0
        ORDER BY name COLLATE NOCASE,id LIMIT 24""", (key, query))]


def route_option(row):
    return dict(id=row["id"], origin=row["origin"]["icao"], destination=row["destination"]["icao"],
                name=row.get("title", row["id"]), types=row["aircraft"], minutes=row.get("target_block_min"),
                distance=row.get("distance_nm"))


def linked_routes(con):
    return {row[0] for row in con.execute("""
        WITH terms AS (
            SELECT draft AS doc FROM soc_service WHERE draft IS NOT NULL
            UNION ALL
            SELECT terms FROM soc_revision r WHERE state='published' AND rev=(
                SELECT MAX(rev) FROM soc_revision WHERE service=r.service)
        )
        SELECT DISTINCT json_extract(l.value,'$.route') FROM terms, json_each(doc,'$.legs') l
    """) if row[0]}


def route_catalogue(con, context, args):
    linked = linked_routes(con)
    if args.get("unlinked") == "1":
        context = dict(context, routes={key: row for key, row in context["routes"].items() if key not in linked})
    result = catalogue(context, {}, args)
    for route in result["routes"]:
        route["linked"] = route["id"] in linked
    return result


def legacy_export(con, context, aircraft, first, departure=""):
    blocks, occupied = store.policies(con), store.occupied_pac(con, context)
    for route_id, source in sorted(context["routes"].items()):
        route = route_option(source)
        types = [code for code in route["types"] if code in aircraft and not aircraft[code].get("retired")]
        divisions = sorted({aircraft[code].get("division") for code in types}
                           & {"PAC Mainline", "PAC Feeder"})
        if not divisions or not route["minutes"] or source.get("category") != "Scheduled":
            continue
        preferred = [code for code in types if aircraft[code].get("division") in divisions]
        terms = dict(name=route["name"][:90], basis="local", namespace="PAC", customer="",
                     start=first, end=None, validity="indefinite", exceptions=[], suspensions=[],
                     legs=[dict(origin=route["origin"], destination=route["destination"], route=route_id,
                                departure=source.get("departure_time") or departure, block=route["minutes"],
                                offset=0, turn=0, types=preferred, divisions=divisions)])
        number = int(route_id[3:]) if route_id.startswith("PAC") and route_id[3:].isdigit() else 0
        terms["numbers"] = {str(day): number for day in range(7)} if number and not store.number_problem(
            terms, number, blocks, occupied) else {}
        yield route_id, terms


def catalogue(context, zones, args, *, overrides=()):
    query = cal.text(args.get("q", ""), 60, "Search").casefold()
    page = cal.bounded(args.get("page", 1), 1, 100, "Page")
    dep, arr = (args.get(key, "").upper() for key in ("origin", "destination"))
    if args.get("kind") == "airports":
        def matches(a):
            code, iata, name = [(a.get(key) or "").casefold() for key in ("icao","iata","name")]
            return (0 if query==code else 1 if query in (iata,name) else 2 if code.startswith(query) else 3, code)
        if len(query) < 2:
            return dict(airports=[])
        results = [a for a in context["airports"].values() if any(query in str(a.get(k) or "").casefold()
                                                               for k in ("icao", "iata", "name", "city"))]
        return dict(airports=[dict(icao=a["icao"], iata=a.get("iata"), name=a["name"], city=a.get("city"),
                                   zone=zones.get(a["icao"]), override=a["icao"] in overrides)
                              for a in sorted(results, key=matches)[:18]])
    if dep and arr:
        key = context["directions"].get((dep, arr))
        return dict(routes=[route_option(context["routes"][key])] if key else [],
                    zones={a: zones.get(a) for a in (dep, arr)})
    def matches_route(row):
        values = (row["id"], row.get("title", ""), row["origin"]["icao"], row["destination"]["icao"])
        return query in " ".join(values).casefold()
    routes = list(islice((route_option(row) for row in context["routes"].values() if matches_route(row)),
                         (page - 1) * 25, page * 25 + 1))
    return dict(routes=routes[:25], page=page, more=len(routes) > 25)


def block_estimate(context, args, routes):
    origin, destination = (args.get(key, "").strip().upper() for key in ("origin", "destination"))
    airports = context["airports"]
    if origin not in airports or destination not in airports or origin == destination:
        return None
    types, divisions = [cal.entries(args.getlist(key), 0, limit, key) for key, limit in (("types", 25), ("divisions", 12))]
    legacy = next((route for route in routes if route["id"] == args.get("route")), None)
    if not (types or divisions):
        return dict(minutes=legacy["minutes"], source="Legacy route") if legacy and legacy["minutes"] else None
    fleet = context["fleet"]()
    if set(types) - fleet.keys() or set(divisions) - context["divisions"]:
        return None
    leg = dict(origin=origin, destination=destination, types=types, divisions=divisions, block=1440)
    try:
        (eligible,), _ = cal.suitable_types(dict(legs=[leg]), airports, fleet, context["distance"])
    except ValueError:
        return None
    distance = context["distance"](*[airports[airport][coord] for airport in (origin, destination) for coord in ("lat", "lon")])
    minutes = round(max(planned_block(fleet[code], distance) for code in eligible))
    return dict(minutes=minutes, source="Aircraft performance") if 1 <= minutes <= 1440 else None


def clock_details(zones, body):
    day = cal.local_date(body.get("date"), "Reference service date")
    basis = body.get("basis")
    if basis not in ("local", "utc"):
        raise ValueError("Choose airport-local or UTC entry.")
    legs = cal.entries(body.get("legs"), 1, cal.MAX_LEGS, "Sectors")
    target = "utc" if basis == "local" else "local"
    converted, samples = [], []
    for index, leg in enumerate(legs):
        zone = zones.get(cal.text(leg.get("origin"), 4, "Origin").upper())
        offset = cal.bounded(leg.get("offset", 0), -2, cal.MAX_OFFSET, "Day offset")
        instant_day = day + offset * cal.DAY
        clock = cal.clock(leg.get("departure"))
        source_zone = "UTC" if basis == "utc" else zone
        if not source_zone:
            raise ValueError(f"Set the airport clock for {leg['origin']}.")
        choices = cal.clock_choices(instant_day, clock, source_zone)
        if len(set(choices.values())) > 1:
            samples.append([dict(fold=fold, local=cal.local_label(value, zone),
                                 utc=datetime.fromtimestamp(value, cal.UTC).isoformat()) for fold, value in choices.items()])
        else:
            samples.append([])
        if body.get("convert") is not True:
            continue
        dest_zone = "UTC" if target == "utc" else zone
        if not dest_zone:
            raise ValueError(f"Set the airport clock for {leg['origin']} before converting.")
        instant = cal.resolve_clock(instant_day, clock, source_zone)
        converted.append(datetime.fromtimestamp(instant, cal.zinfo(dest_zone)))
    if not converted:
        return dict(folds=samples)
    anchor = converted[0].date()
    return dict(basis=target, shift=(anchor-day).days,
                legs=[dict(departure=instant.strftime("%H:%M"), offset=(instant.date()-anchor).days)
                      for instant in converted])


def draft_check(con, terms, service, context, aircraft, now, *, brief=False):
    zones, blocks = store.zone_map(con), store.policies(con, contract=terms.get("contract_id"))
    eligible, warnings = cal.suitable_types(terms, context["airports"], aircraft, context["distance"], context["routes"])
    first = max(cal.local_date(terms["start"]), store.today(now)) if terms["start"] else store.today(now)
    last = first + timedelta(days=7) if brief else None
    rows, errors = cal.calendar(terms, zones, eligible, first=first, last=last)
    if not brief:
        other_pac = store.other_pac_numbers(con, context)
        occupied = set(context["routes"]) | other_pac
        legacy = store.legacy_number_authority(con, terms, service, context)
        for n in sorted(set(terms["numbers"].values())):
            if problem := store.number_problem(terms, n, blocks, occupied, legacy=legacy, other_pac=other_pac):
                errors.append(dict(message=f"{terms['namespace']}{n} {problem}"))
        proposed = [dict(row, service="csv:proposal") for row in rows]
        errors.extend(store.import_conflicts(con, [dict(key="proposal", row=1, terms=terms)], proposed,
                                             exclude={service}))
    first_service = rows[0]["service_day"] if rows else None
    return dict(errors=errors[:store.PREVIEW_LIMIT], warnings=warnings,
                sample=[r for r in rows if r["service_day"] == first_service], total=len(rows))


def return_suggestion(outbound, zones, turn, now):
    first = max(cal.local_date(outbound["start"]), store.today(now))
    rows, errors = cal.calendar(outbound, zones, [[]], first=first, last=first + timedelta(days=13))
    if not rows:
        raise ValueError(errors[0]["message"] if errors else "Choose a future outbound operating date.")
    origin = rows[0]
    target = origin["arr"] + turn * 60
    zone = zones.get(origin["destination"]) if outbound["basis"] == "local" else "UTC"
    if not zone:
        raise ValueError(f"Set the IANA time zone for {origin['destination']} or use UTC entry.")
    earliest = datetime.fromtimestamp(target, cal.zinfo(zone))
    offset = (earliest.date() - cal.local_date(origin["service_day"])).days
    return dict(departure=earliest.strftime("%H:%M"), offset=offset,
                departure_local=cal.local_label(target, zones.get(origin["destination"])),
                departure_utc=target, outbound=origin)


def pair_check(outbound, inbound, zones, offset, turn, now):
    first = store.today(now)
    outbound_rows, out_errors = cal.calendar(outbound, zones, [[]], first=first)
    last = cal.last_date(outbound, first)
    return_rows, in_errors = cal.calendar(inbound, zones, [[]], first=first + timedelta(days=min(0, offset)),
                                         last=last + offset * cal.DAY)
    errors = out_errors + in_errors
    if not outbound_rows:
        errors.append(dict(message="Choose a future outbound operating date."))
    expected = {row["service_day"]: row for row in return_rows}
    examples = []
    for row in outbound_rows:
        day = (cal.local_date(row["service_day"]) + offset * cal.DAY).isoformat()
        match = expected.get(day)
        if match is None:
            errors.append(dict(date=row["service_day"], message="The return does not operate on the paired date."))
            continue
        mins = (match["dep"] - row["arr"]) // 60
        if mins < turn:
            errors.append(dict(date=row["service_day"], message=f"Return has {mins} ground minutes. Allow {turn}."))
        examples.append(dict(outbound=row, inbound=match, ground=mins))
    errors.extend(store._collisions([dict(row,service="outbound") for row in outbound_rows] +
                                    [dict(row,service="return") for row in return_rows], []))
    errors.extend(store.open_number_conflicts(
        [("outbound", outbound, outbound["start"]), ("return", inbound, inbound["start"])], {}))
    return dict(errors=errors[:store.PREVIEW_LIMIT], examples=examples[:8], days=len(examples))


def rotation_seed(con, definitions, now):
    """Use airport continuity and validated dated times to propose a planning sequence."""
    zones = store.zone_map(con)
    start = max(store.today(now), *(cal.local_date(terms["start"]) for terms in definitions.values()))
    if sum(len(terms["legs"]) for terms in definitions.values()) > cal.MAX_LEGS:
        raise ValueError("Select up to eight rotation sectors.")
    legs, calendars = {}, {}
    for service, terms in definitions.items():
        legs[service] = terms["legs"]
        if all(leg["departure"] for leg in terms["legs"]):
            rows, _ = cal.calendar(terms, zones, [[] for _ in legs[service]], first=start, last=start + 20 * cal.DAY)
            calendars[service] = store.groups([dict(row, service=service) for row in rows])
        else:
            calendars[service] = {}
    def course(first):
        remaining = set(legs) - {first}
        ordered = [first]
        while remaining:
            previous = ordered[-1]
            next_service = min(remaining, key=lambda key: (
                legs[previous][-1]["destination"] != legs[key][0]["origin"], key))
            ordered.append(next_service)
            remaining.remove(next_service)
        return ordered

    def score(order):
        return sum(legs[a][-1]["destination"] == legs[b][0]["origin"] for a,b in zip(order,order[1:]))

    ordered = max((course(key) for key in legs), key=score)
    offsets = {service: 0 for service in ordered}
    for anchor in cal.dates(start, start + 6 * cal.DAY):
        previous = None
        trial = {}
        for i, service in enumerate(ordered):
            matches = [(offset, rows) for offset in range(8 if i else 1)
                       if (rows := calendars[service].get((service, (anchor + offset * cal.DAY).isoformat())))
                       and (previous is None or rows[0]["dep"] >= previous + 30 * 60)]
            if cal.model(definitions[service]) == "basic":
                trial[service] = 0
                continue
            if not matches:
                break
            offset, rows = matches[0]
            trial[service] = offset
            previous = rows[-1]["arr"]
        if len(trial) == len(ordered):
            offsets = trial
            break
    end = min([start + (cal.ROTATION_DAYS - 1) * cal.DAY] + [
        cal.local_date(terms["end"]) - offsets[service] * cal.DAY for service, terms in definitions.items() if terms["end"]])
    weekdays = [day for day in range(7) if all(cal.model(terms) == "basic" or str((day + offsets[service]) % 7) in terms["numbers"]
                                                for service, terms in definitions.items())]
    return dict(name=definitions[ordered[0]]["name"][:74] + " rotation", start=start.isoformat(),
                end=max(start,end).isoformat(), weekdays=weekdays, aircraft="", tail="",
                legs=[dict(service=service, leg=index, offset=offsets[service],
                           turn=leg["turn"] if index>1 else 30)
                      for service in ordered for index,leg in enumerate(legs[service],1)])
