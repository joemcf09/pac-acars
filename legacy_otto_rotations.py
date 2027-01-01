"""Adapt a reviewed, published pilot rotation to the shared Otto duty contract."""

import json
import re

import cargo_demand
import programme_catalogue
import schedule_operations
import schedule_rotations
import scheduled_aircraft


IDENTITY = re.compile(r"L-([A-Z][A-Z0-9]{1,7})-(\d+):(\d{4}-\d{2}-\d{2})")


def published(con, identity):
    item = next((row for row in programme_catalogue.catalogue(con) if row["id"] == identity), None)
    if not item or item["kind"] != "rotation" or item["state"] != "published":
        raise ValueError("Choose a currently published legacy rotation. Pilot tours cannot be dispatched by Otto.")
    return item


def saved_review(con, item):
    row = con.execute("SELECT * FROM legacy_rotation_review WHERE programme=?", (item["id"],)).fetchone()
    return dict(json.loads(row["terms"]), revision=row["revision"], updated=row["updated"]) if row else None


def route_sources(context, item):
    stops = item["legs"]
    pairs = set(zip(stops, stops[1:]))
    sources = {pair: [] for pair in pairs}
    for route in context["ROUTES"].values():
        pair = (route["origin"]["icao"], route["destination"]["icao"])
        if pair in sources and route.get("category") == "Scheduled":
            sources[pair].append(route)
    return sources


def review(con, context, body, actor, now):
    item = published(con, body.get("id"))
    if body.get("revision") != item["revision"]:
        raise ValueError("The published programme changed. Refresh before reviewing its operating terms.")
    prior = saved_review(con, item)
    if body.get("expected_review") != (prior and prior["updated"]):
        raise ValueError("Another reviewer updated these operating terms. Refresh and review again.")
    stops = body.get("stops")
    if not isinstance(stops, list) or len(stops) != len(item["legs"]) - 2:
        raise ValueError("Review every intermediate stop.")
    if any(not isinstance(stop, dict) or stop.get("kind") not in ("technical", "commercial")
           or type(stop.get("minutes")) is not int or not 0 <= stop["minutes"] <= 1440 for stop in stops):
        raise ValueError("Choose each stop type and enter a whole number from 0 to 1440 for ground minutes.")
    types = body.get("types", [])
    if not isinstance(types, list) or any(not isinstance(code, str) or code not in item["types"] for code in types):
        raise ValueError("Restrict aircraft using types from the published programme.")
    terms = dict(stops=[dict(kind=stop["kind"], minutes=stop["minutes"]) for stop in stops],
                 types=sorted(set(types)), programme_only=body.get("programme_only") is True)
    # Validate the sources and all physical sectors before accepting the review.
    build_plan(con, context, item, terms, now)
    con.execute("""INSERT INTO legacy_rotation_review VALUES(?,?,?,?,?)
        ON CONFLICT(programme) DO UPDATE SET revision=excluded.revision,terms=excluded.terms,
        actor=excluded.actor,updated=excluded.updated""",
        (item["id"], item["revision"], schedule_rotations.store.encode(terms), actor, now))
    con.execute("""INSERT INTO operational_programme_audit(programme_id,revision,action,actor,occurred)
        VALUES(?,?,'otto_operating_review',?,?)""", (item["id"], item["revision"], actor, now))


def source_mission(context, row, types):
    return dict(origin=context["airport_obj"](row["origin"]), destination=context["airport_obj"](row["destination"]),
                category="Scheduled", id=row["mission_id"], cargo=row["cargo"], payload_lbs=0,
                target_block_min=row["block"], distance_nm=row["distance_nm"], aircraft=types, types_only=True,
                required_aircraft=row["types"], gravel_kit=row["gravel_kit"])


def build_plan(con, context, item, terms, now, *, indexed_routes=None, fleet=None, estimate=None):
    fleet = context["schedule_fleet"]() if fleet is None else fleet
    estimate = scheduled_aircraft.estimator(context, fleet) if estimate is None else estimate
    sources = route_sources(context, item) if indexed_routes is None else indexed_routes
    day = schedule_rotations.store.today(now)
    allowed = set(terms["types"] or item["types"])
    chain = list(zip(item["legs"], item["legs"][1:]))
    reserved = {row["leg"]: (row["mission_id"], row["origin"], row["destination"]) for row in con.execute(
        "SELECT leg,mission_id,origin,destination FROM operational_programme_leg WHERE programme_id=?", (item["id"],))}
    policy = cargo_demand.load_policy()
    protected = policy.protected_routes if policy else ()
    stop_policy = context["settings"]().get("technical_stop_policy", {}).get("airports", {})
    rows = []
    for index, pair in enumerate(chain):
        origin, destination = pair
        number = item["series"] + index + 1
        mission_id = f"PAC{number}"
        if reserved.get(index + 1) != (mission_id, origin, destination):
            raise ValueError(f"{mission_id} is missing its reserved programme number.")
        candidates = sources[pair]
        ordinary = [route for route in candidates if schedule_operations.ordinary_route(route) and
                    route["id"] not in protected and cargo_demand.market_freight(route)]
        if candidates and not ordinary:
            raise ValueError(f"{origin}–{destination} has only protected scheduled service.")
        if not ordinary and not terms["programme_only"]:
            raise ValueError(f"Review programme-only sector {origin}–{destination} for commercial applicability.")
        stop = terms["stops"][index]["kind"] if index < len(chain) - 1 else "commercial"
        if stop == "technical" and stop_policy.get(destination) == "prohibited":
            raise ValueError(f"{destination} is prohibited by the technical stop policy.")
        turn = terms["stops"][index - 1]["minutes"] if index else 0
        row = dict(origin=origin, destination=destination, namespace="PAC", number=number, mission_id=mission_id,
                   cargo=item["cargo"][index], model="legacy", stop=stop, turn=turn, dep=None, arr=None,
                   legacy_routes=[route["id"] for route in ordinary], block=0, distance_nm=0,
                   division_limits=[dict(divisions=route["aircraft_divisions"],
                                         separate=bool(route.get("separate_aircraft_divisions")))
                                    for route in ordinary if route.get("aircraft_divisions") is not None],
                   gravel_kit=any(route.get("gravel_kit") for route in ordinary))
        compatible, problems = [], []
        for code in sorted(allowed):
            leg = source_mission(context, dict(row, types=[code]), [code])
            constraints = [leg, *ordinary]
            problem = next((problem for route in constraints
                            if (problem := scheduled_aircraft.type_problem(route, code, context, estimate, fleet=fleet))), None)
            if problem:
                problems.append(f"{code}: {problem}")
                continue
            _, _, distance, fuel = estimate(code, origin, destination)
            profile = fleet[code]
            # Alternate and detailed routing are checked again for the selected
            # aircraft by the same Otto flight planner used during release.
            if fuel["block"] > profile["usable_fuel_lbs"]:
                problems.append(f"{code}: insufficient fuel capacity.")
                continue
            row["block"] = max(row["block"], fuel["est_block_min"])
            row["distance_nm"] = round(distance)
            compatible.append(code)
        if not compatible:
            raise ValueError(f"{origin}–{destination} has no eligible aircraft. " + " ".join(problems))
        allowed.intersection_update(compatible)
        row["types"] = compatible
        rows.append(row)
    schedule_rotations.describe_chain(rows, day)
    count = con.execute("""SELECT COUNT(*) FROM soc_rotation_instance
        WHERE rotation IS NULL AND json_extract(plan,'$.legacy_source.id')=? AND service_day=?""",
        (item["id"], day.isoformat())).fetchone()[0]
    return dict(id=f"L-{item['id']}-{count + 1}:{day}", version=item["revision"], mode="legacy",
                service_day=day.isoformat(), name=item["name"], aircraft=sorted(allowed), asset=None,
                routing=item["legs"], block=sum(row["block"] for row in rows), ground=sum(row["turn"] for row in rows),
                sectors=rows, legacy_source=dict(id=item["id"], revision=item["revision"], terms=terms))


def current_plan(con, context, identity, now):
    if schedule_operations.mode(con)["mode"] != "legacy":
        raise ValueError("New legacy Otto duties are unavailable while SOC is authoritative.")
    match = IDENTITY.fullmatch(identity)
    if not match:
        raise ValueError("Choose a valid legacy rotation duty.")
    item = published(con, match[1])
    terms = saved_review(con, item)
    if not terms or terms["revision"] != item["revision"]:
        raise ValueError("Review the published programme's stop and aircraft terms before dispatch.")
    plan = build_plan(con, context, item, terms, now)
    if plan["id"] != identity:
        raise ValueError("This legacy duty changed or was already authorized. Refresh the rotations.")
    return plan


def opportunities(con, context, now):
    fleet = context["schedule_fleet"]()
    estimate = scheduled_aircraft.estimator(context, fleet)
    ready, blocked = [], []
    for item in programme_catalogue.catalogue(con):
        if item["kind"] != "rotation" or item["state"] != "published":
            continue
        try:
            terms = saved_review(con, item)
            if not terms or terms["revision"] != item["revision"]:
                raise ValueError("Operating terms need review.")
            plan = build_plan(con, context, item, terms, now, fleet=fleet, estimate=estimate)
            ready.append(plan)
        except ValueError as error:
            blocked.append(dict(id=item["id"], name=item["name"], reason=str(error)))
    return ready, blocked


def cargo_routes(con, context, routes, now):
    """Use each reviewed legacy sector in its published commercial span."""
    plans, _ = opportunities(con, context, now)
    consumed, projected = set(), []
    for plan in plans:
        for span in schedule_rotations.commercial_spans(plan):
            if span[0]["origin"] == span[-1]["destination"]:
                continue
            types = plan["aircraft"]
            physical = [dict(source_mission(context, row, types),
                             ground_before_min=row["turn"] if index else 0)
                        for index, row in enumerate(span)]
            origin, destination = physical[0]["origin"], physical[-1]["destination"]
            source = plan["legacy_source"]["id"]
            identity = f"ROT-LANE:{source}:{origin['icao']}:{destination['icao']}"
            projected.append(dict(physical[0], id=identity, origin=origin, destination=destination,
                title=plan["name"], target_block_min=sum(row["block"] for row in span),
                distance_nm=sum(row["distance_nm"] for row in span), rotation_path=physical, rotation_daily_available=True,
                rotation_opportunities=[dict(id=plan["id"], day=plan["service_day"], published=True,
                    path=[row["destination"] for row in span], types=types,
                    sectors=[row["mission_id"] for row in span], departure=None)]))
            consumed.update(key for row in span for key in row["legacy_routes"])
    return [route for route in routes if route["id"] not in consumed] + projected


def mission(con, context, plan, step, pilot, now):
    next_step, _ = schedule_rotations.next_sector(con, plan, now, schedule_operations.policy(context["settings"]()), pilot=pilot)
    if next_step != step:
        raise ValueError("Only the next sector of this duty can be released.")
    row = plan["sectors"][step]
    allowed = context["settings"]().get("technical_stop_policy", {}).get("airports", {})
    if (row["stop"] == "technical" and allowed.get(row["destination"]) == "prohibited"
            or row["technical_origin"] and allowed.get(row["origin"]) == "prohibited"):
        raise ValueError("An airport on the duty is now prohibited for technical stops.")
    current = schedule_rotations.instance(con, plan["id"])
    types = [current["aircraft"]] if current else plan["aircraft"]
    if current:
        check_divisions(context, row, current["aircraft"], context["schedule_fleet"]())
    return sector_mission(context, plan, step, types, current["asset"] if current else None)


def check_divisions(context, row, code, fleet):
    division = context["fleet_division"](code, fleet)
    for limit in row["division_limits"]:
        current = division if limit["separate"] else schedule_rotations.cal.division_group(division)
        if current not in limit["divisions"]:
            raise ValueError("This sector restricts equipment to its reviewed fleet divisions.")


def sector_mission(context, plan, step, types, asset=None):
    row = plan["sectors"][step]
    identity = f"{schedule_rotations.PREFIX}{plan['id']}:{step}"
    result = source_mission(context, row, types)
    result["legacy_rotation"] = dict(id=plan["legacy_source"]["id"], revision=plan["version"],
                                     mission_id=row["mission_id"], sources=row["legacy_routes"])
    return context["apply_rotation_terms"](result, identity, plan, step, asset, None, types)


def conversion_sources(con):
    return [dict(id=item["id"], name=item["name"], routing=item["legs"],
                 reviewed=bool((terms := saved_review(con, item)) and terms["revision"] == item["revision"]))
            for item in programme_catalogue.catalogue(con) if item["kind"] == "rotation" and item["state"] == "published"]


def conversion(con, context, body, actor, now, *, create=False):
    """Map an existing programme to published SOC services and save only a draft."""
    from uuid import uuid4

    import schedule_calendar as cal
    import schedules as store

    item = published(con, body.get("programme"))
    prior = con.execute("""SELECT id,version FROM soc_rotation
        WHERE json_extract(terms,'$.legacy_source.id')=? ORDER BY updated_at DESC LIMIT 1""", (item["id"],)).fetchone()
    if prior:
        return dict(existing=dict(prior))
    terms = saved_review(con, item)
    if not terms or terms["revision"] != item["revision"]:
        raise ValueError("Review the published programme's operating terms before preparing an SOC draft.")
    day = cal.local_date(body.get("start") or store.today(now).isoformat())
    plan = build_plan(con, context, item, terms, now)
    selected = body.get("mappings", {})
    if not isinstance(selected, dict):
        raise ValueError("Choose a mapping per sector.")
    fleet = context["schedule_fleet"]()
    resolve = context["rotation_equipment"](fleet)
    releases = store._revisions(con)
    pairs = [(leg["origin"], leg["destination"]) for leg in plan["sectors"]]
    matches = {pair: [] for pair in pairs}
    for offset in range(8):
        date = day + offset * cal.DAY
        for service, history in releases.items():
            active = store._active(history, date.isoformat())
            if not active or active["state"] != "published" or active["terms"].get("contract_id"):
                continue
            for index, leg in enumerate(active["terms"]["legs"], 1):
                pair = leg["origin"], leg["destination"]
                if pair in matches and (offset == 0 or cal.model(active["terms"]) != "basic"):
                    matches[pair].append((service, index, offset, date))
    mappings, legs, timeline = [], [], []
    for index, (pair, sector) in enumerate(zip(pairs, plan["sectors"])):
        choices = []
        for service, number, offset, date in matches[pair]:
            if index == 0 and offset:
                continue
            row = schedule_rotations.sector_for(releases, dict(service=service, leg=number, stop=sector["stop"], turn=sector["turn"]),
                                                date, con, fleet, resolve)
            if row and not row["problem"] and not row["customer_ref"] and set(row["types"]).intersection(plan["aircraft"]):
                choices.append(dict(id=f"{service}:{number}:{offset}", service=service, leg=number, offset=offset,
                                    model=row["model"], number=f"{row['namespace']}{row['number']}",
                                    name=row["title"], rev=row["rev"], dep=row["dep"], arr=row["arr"], block=row["block"]))
        explicit = selected.get(str(index))
        choice = (next((row for row in choices if row["id"] == explicit), None) if explicit
                  else choices[0] if len(choices) == 1 else None)
        mappings.append(dict(origin=pair[0], destination=pair[1], choices=choices,
                             selected=choice["id"] if choice else None, stop=sector["stop"], turn=sector["turn"]))
        if choice:
            legs.append({**{key: choice[key] for key in ("service", "leg", "offset")}, "turn":sector["turn"], "stop":sector["stop"]})
            timeline.append(dict(choice, turn=sector["turn"], origin=pair[0]))
    result = dict(programme=item["id"], name=item["name"], start=day.isoformat(), aircraft=plan["aircraft"], mappings=mappings)
    if len(legs) != len(pairs):
        if create:
            raise ValueError("Choose a compatible published SOC service for every sector.")
        return result
    timed, _ = schedule_rotations.align_times(timeline)
    if timed:
        for reference, entry, mapping in zip(legs, timeline, mappings):
            if entry["model"] == "basic":
                offset = (store.today(entry["dep"]) - day).days
                if -2 <= offset <= 7:
                    reference["offset"] = offset
                    mapping["resolved_offset"] = offset
    draft = store.rotation_terms(con, dict(name=item["name"], start=day.isoformat(), end=day.isoformat(),
        weekdays=[day.weekday()], aircraft="", legs=legs), fleet, operational=True)
    draft.update(status="draft", legacy_source={"id":item["id"], "revision":item["revision"]},
                 aircraft_types=plan["aircraft"])
    report = schedule_rotations.report(con, draft, fleet, resolve, payload=context["rotation_payload"])
    review_token = store.signature([draft, terms, mappings, report])
    if create:
        if body.get("review") != review_token:
            raise ValueError("The programme review or SOC mappings changed. Preview again.")
        identity = uuid4().hex
        con.execute("INSERT INTO soc_rotation VALUES(?,?,?,?,?)", (identity, 1, store.encode(draft), actor, now))
        store.changed(con)
        store.audit(con, None, actor, now, "legacy_rotation_draft", dict(id=identity, source=draft["legacy_source"]))
        return dict(id=identity, version=1, status="draft")
    return dict(result, review=review_token, warnings=report["warnings"], operating_days=report["days"])
