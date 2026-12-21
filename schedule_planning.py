"""Staff-only interactive lookups and draft planning. No operational assignments."""

from datetime import datetime, timedelta
from itertools import islice

import schedule_calendar as cal
import schedules as store


def route_option(row):
    return dict(id=row["id"], origin=row["origin"]["icao"], destination=row["destination"]["icao"],
                name=row.get("title", row["id"]), types=row["aircraft"], minutes=row.get("target_block_min"),
                distance=row.get("distance_nm"))


def catalogue(context, zones, args):
    query = cal.text(args.get("q", ""), 60, "Search").casefold()
    page = cal.bounded(args.get("page", 1), 1, 100, "Page")
    dep, arr = (args.get(key, "").upper() for key in ("origin", "destination"))
    if args.get("kind") == "airports":
        def matches(a):
            fields = [a.get(k) or "" for k in ("icao", "iata", "name", "city")]
            key = str(fields[0]).casefold()
            return (0 if query == key else 1 if key.startswith(query) else 2, key)
        if len(query) < 2:
            return dict(airports=[])
        results = [a for a in context["airports"].values() if any(query in str(a.get(k) or "").casefold()
                                                               for k in ("icao", "iata", "name", "city"))]
        return dict(airports=[dict(icao=a["icao"], iata=a.get("iata"), name=a["name"], city=a.get("city"),
                                   zone=zones.get(a["icao"])) for a in sorted(results, key=matches)[:18]])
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


def draft_check(con, terms, service, context, aircraft, now, *, brief=False):
    zones, blocks = store.zone_map(con), store.policies(con)
    eligible, warnings = cal.suitable_types(terms, context["airports"], aircraft, context["distance"])
    first = max(cal.local_date(terms["start"]), store.today(now))
    last = first + timedelta(days=7) if brief else None
    rows, errors = cal.calendar(terms, zones, eligible, first=first, last=last)
    if not brief:
        occupied = store.occupied_pac(con, context)
        for n in sorted(set(terms["numbers"].values())):
            if problem := store.number_problem(terms, n, blocks, occupied):
                errors.append(dict(message=f"{terms['namespace']}{n} {problem}"))
        proposed = [dict(row, service="csv:proposal") for row in rows]
        errors.extend(store.import_conflicts(con, [dict(key="proposal", row=1, terms=terms)], proposed,
                                             exclude={service}))
    first_service = rows[0]["service_day"] if rows else None
    return dict(errors=errors[:store.PREVIEW_LIMIT], warnings=warnings,
                sample=[r for r in rows if r["service_day"] == first_service], total=len(rows))


def return_suggestion(outbound, zones, turn, now):
    first, last = cal.local_date(outbound["start"]), cal.local_date(outbound["end"])
    first = max(first, store.today(now))
    rows, errors = cal.calendar(outbound, zones, [[]], first=first, last=min(last, first + timedelta(days=13)))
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
    return_rows, in_errors = cal.calendar(inbound, zones, [[]], first=first + timedelta(days=min(0, offset)))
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
    return dict(errors=errors[:store.PREVIEW_LIMIT], examples=examples[:8], days=len(examples))
