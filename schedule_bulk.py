"""Versioned bulk editing of ordinary SOC services."""
from collections import defaultdict
from copy import deepcopy
from itertools import chain, islice
import json

import schedule_calendar as cal
import schedules as store


MAX_SELECTION = 5000
MAX_BLOCK = 20000
IMPORT_NUMBER_ATTEMPTS = 2000
SCALARS = {"group": (60, True), "category": (48, False)}
LISTS = {"types", "divisions"}
DATES = {"start", "end"}
FIELDS = (*SCALARS, "types", "divisions", "aircraft_assignment", "start", "end", "numbers")


def row_values(terms):
    return {field: ([leg[field] for leg in terms["legs"]] if field in LISTS else terms.get(field))
            for field in FIELDS}


def edit_actions(packet, fleet, divisions):
    packet = cal.record(packet, "Bulk field actions")
    if packet.keys() - set(FIELDS[:-1]):
        raise ValueError("Choose supported bulk edit fields.")
    actions = {}
    for field, command in packet.items():
        command = cal.record(command, field)
        action, value = command.get("action"), command.get("value")
        if action == "keep":
            continue
        if field in LISTS:
            if action == "clear" and field == "divisions":
                value = []
            elif action in ("add", "remove", "replace"):
                value = sorted({cal.text(item, 50, field, True) for item in cal.entries(value, 1, 25, field)})
                permitted = divisions if field == "divisions" else (
                    fleet.keys() if action == "remove" else {code for code, data in fleet.items() if not data.get("retired")})
                if set(value) - permitted:
                    raise ValueError(f"Choose available {field}. Retired aircraft may only be removed.")
            else:
                raise ValueError(f"Choose an explicit action for {field}.")
        elif action == "set":
            if field in SCALARS:
                value = cal.text(value, SCALARS[field][0], field, True)
            elif field in DATES:
                value = cal.local_date(value, field.title()).isoformat()
            elif value not in ("flexible", "restricted"):
                raise ValueError("Choose Flexible or Restricted.")
        elif action == "clear" and (field in DATES or field == "group"):
            value = "" if field != "end" else None
        else:
            raise ValueError(f"Choose an explicit action for {field}.")
        actions[field] = (action, value)
    return actions


def edit_terms(before, actions, groups, categories, context, fleet):
    terms = deepcopy(before)
    for field, (action, value) in actions.items():
        if field in LISTS:
            for leg in terms["legs"]:
                assigned = set(leg[field])
                result = set(value) if action in ("clear", "replace") else (
                    assigned | set(value) if action == "add" else assigned - set(value))
                if (field == "types" and assigned and not result
                        and actions.get("aircraft_assignment", ("keep", cal.assignment_policy(before)))[1] == "restricted"):
                    raise ValueError("Restricted services cannot lose all designated aircraft.")
                leg[field] = sorted(result)
        elif field in SCALARS and value:
            catalogue = groups if field == "group" else categories
            terms[field] = catalogue.setdefault(value.casefold(), value)
        else:
            terms[field] = value
    if DATES.intersection(actions) and cal.model(terms) == "advanced":
        if not terms["start"]:
            raise ValueError("Advanced services require a first service date.")
        if cal.validity(before) == "once" and terms["end"] != terms["start"]:
            raise ValueError("Change one-time service validity in the individual editor.")
        terms["validity"] = "seasonal" if terms["end"] and cal.validity(before) != "once" else (
            "once" if terms["end"] else "indefinite")
    normal = cal.definition(terms, context["airports"], context["routes"], fleet, context["divisions"], incomplete=True)
    # Keep fields outside the bulk editor, including operational dates and commercial labels.
    for field in actions:
        if field in LISTS:
            for original, proposed in zip(terms["legs"], normal["legs"]):
                original[field] = proposed[field]
        else:
            terms[field] = normal[field] if field in normal else terms[field]
    for key in ("validity",):
        if DATES.intersection(actions) and cal.model(terms) == "advanced":
            if key in normal:
                terms[key] = normal[key]
            else:
                terms.pop(key, None)
    return terms


def reciprocal_pairs(con, proposals):
    by_route = defaultdict(list)
    for service, terms in proposals.items():
        if len(terms["legs"]) == 1:
            leg = terms["legs"][0]
            by_route[terms["namespace"], leg["origin"], leg["destination"]].append(service)
    pairs, paired = {}, set()
    explicit = defaultdict(set)
    for service, other in con.execute("""SELECT service,json_extract(detail,'$.other_service')
        FROM soc_audit WHERE action='pair' AND service IN (SELECT value FROM json_each(?))""",
                                      (store.encode(sorted(proposals)),)):
        if other in proposals:
            explicit[service].add(other)
    for (_, origin, destination), selected in by_route.items():
        namespace = proposals[selected[0]]["namespace"]
        reverse = by_route.get((namespace, destination, origin), [])
        for service in selected:
            if service in paired:
                continue
            alternatives = set(reverse) & explicit[service]
            if not alternatives and len(selected) == len(reverse) == 1:
                alternatives = set(reverse)
            if len(alternatives) == 1:
                other = next(iter(alternatives))
                if other not in paired and (not explicit[other] or explicit[other] == {service}):
                    pairs[service] = other
                    pairs[other] = service
                    paired.update((service, other))
    return pairs


class NumberPlan:
    def __init__(self, con, context, effective, request, *, namespaces=None):
        self.con, self.effective = con, effective
        self.blocks = store.policies(con)
        self.programmes = store.other_pac_numbers(con, context)
        self.occupied = set(context["routes"]) | self.programmes
        self.claims = store.operational_number_claims(con)
        self.releases = defaultdict(set)
        restriction = " IN (SELECT value FROM json_each(?))" if namespaces is not None else ""
        args = (store.encode(sorted(namespaces)),) if restriction else ()
        releases = "SELECT DISTINCT namespace,number,service FROM soc_revision_number"
        for prefix, number, service in con.execute(releases + (" WHERE namespace" + restriction if restriction else ""), args):
            self.releases[prefix, number].add(service)
        self.history = store._revisions(con, {service for services in self.releases.values() for service in services})
        self.drafts = defaultdict(dict)
        drafts = "SELECT id,draft FROM soc_service WHERE draft IS NOT NULL"
        for service, raw in con.execute(drafts + (" AND json_extract(draft,'$.namespace')" + restriction if restriction else ""), args):
            terms = json.loads(raw)
            for number in set(terms["numbers"].values()):
                self.drafts[terms["namespace"], number][service] = terms
        self.zones = store.zone_map(con)
        self.cache = {}
        self.block = None
        self.start = None
        if request:
            key = cal.bounded(request.get("block"), 1, 999999999, "Number block")
            self.block = next((row for row in self.blocks if row["id"] == key and not row["reserved"]), None)
            if not self.block:
                raise ValueError("Choose an allowed flight-number block.")
            self.start = cal.bounded(request.get("start") or self.block["first"], self.block["first"],
                                     self.block["last"], "Preferred starting number")
            if self.block["last"] - self.block["first"] + 1 > MAX_BLOCK:
                raise ValueError(f"Choose a number block with at most {MAX_BLOCK:,} entries for bulk allocation.")

    def policy_problem(self, terms, number, *, block=None, legacy=False):
        if block:
            if terms["namespace"] != block["namespace"] or not block["first"] <= number <= block["last"]:
                return "The number is outside the selected operating block."
            parity = "odd" if number % 2 else "even"
            if (block["parity"] not in ("any", parity)
                    or block["customer"] and block["customer"].casefold() != terms["customer"].casefold()):
                return "The selected block's customer or parity does not permit this number."
        return store.number_problem(terms, number, self.blocks, self.occupied, legacy=legacy, other_pac=self.programmes)

    def conflict(self, service, terms, number, *, check_drafts, projected=None, incomplete=False, renumber=False):
        key = terms["namespace"], number
        current = {other: self.history[other] for other in self.releases[key] if other != service}
        narrowed = dict(terms, numbers={day: n for day, n in terms["numbers"].items() if n == number})
        if incomplete:
            # A draft without departure times cannot demonstrate safe timed reuse.
            narrowed["scheduling_model"] = "basic"
        if check_drafts and any(other != service for other in self.drafts[key]):
            return "The number is assigned to another unpublished draft."
        if result := store.open_number_conflicts([(service, narrowed, self.effective)], current):
            return result[0]["message"]
        if cal.model(narrowed) == "basic":
            return store.active_number_conflict(self.con, dict(service=service, terms=narrowed), self.claims)
        if not current and not self.claims.get(key):
            return None
        if projected is None:
            projected, errors = cal.calendar(narrowed, self.zones, [leg["types"] for leg in terms["legs"]],
                                             first=cal.local_date(self.effective))
            if errors:
                return errors[0]["message"]
            projected = [dict(row, service=service) for row in projected]
        rows = [dict(row, number=number) for row in projected] if renumber else [row for row in projected if row["number"] == number]
        hold = store.active_number_conflict(self.con, dict(service=service, terms=narrowed), self.claims, sectors=rows)
        if hold:
            return hold
        if errors := store._window_conflicts(rows, current, self.cache):
            return errors[0]["message"]
        return None

    def allocation_problem(self, service, terms, number, allocated, *, block=None, projected=None, incomplete=False):
        if number in allocated and allocated[number] != service:
            return "The number is already proposed in this batch."
        if problem := self.policy_problem(terms, number, block=block or self.block):
            return problem
        patterned = dict(terms, numbers={day: number for day in (terms["numbers"] or {"basic": None})})
        return self.conflict(service, patterned, number, check_drafts=True, projected=projected,
                             incomplete=incomplete, renumber=projected is not None)

    def capacity(self, proposals, assignments):
        if not self.block:
            return None
        block = self.block
        counts = dict(occupied=0, restricted=0, protected=0, available=0)
        # For a Basic allocation, a published Basic range or a held operation consumes
        # the number across its interval. Finite Advanced reuse is checked per candidate.
        eligible_profiles = {}
        for service, terms in proposals.items():
            eligible_profiles.setdefault((terms["namespace"], terms["customer"], cal.model(terms)), (service, terms))
        for number in range(block["first"], block["last"] + 1):
            key = block["namespace"], number
            if not eligible_profiles or all(self.policy_problem(t, number, block=block) for _, t in eligible_profiles.values()):
                counts["restricted"] += 1
            elif self.claims.get(key) and not any(cal.model(t) == "advanced" and
                     not self.allocation_problem(s, t, number, {}) for s, t in eligible_profiles.values()):
                counts["protected"] += 1
            elif (self.releases.get(key) or self.drafts.get(key)) and not any(
                    not self.allocation_problem(s, t, number, {}) for s, t in eligible_profiles.values()):
                counts["occupied"] += 1
            else:
                counts["available"] += 1
        return dict(name=block["label"], namespace=block["namespace"], first=block["first"], last=block["last"],
                    total=block["last"] - block["first"] + 1, required=len(proposals), assigned=len(assignments),
                    remaining=max(0, counts["available"] - len(assignments)), shortfall=len(proposals) - len(assignments), **counts)


def allocate(con, planner, proposals, request, rows):
    if not planner.block:
        return {}, None
    manual = cal.record(request.get("manual", {}), "Manual flight numbers")
    def priority(service):
        terms = proposals[service]
        route = terms["legs"][0]["origin"], terms["legs"][-1]["destination"]
        number = min(terms["numbers"].values(), default=1000000)
        name = terms["name"].casefold()
        ordering = request.get("order", "number")
        return {"number": (number, name), "name": (name, number), "route": (*route, name)}[ordering] + (service,)

    if request.get("order", "number") not in ("number", "name", "route"):
        raise ValueError("Choose a supported allocation order.")
    capacity = planner.capacity(proposals, {})
    paired = reciprocal_pairs(con, proposals) if request.get("pair") is True else {}
    occupied, assignments = {}, {}

    def reserve(service, number):
        occupied[number], assignments[service] = service, number

    for service in sorted(manual.keys() & proposals.keys()):
        number = cal.bounded(manual[service], 1, 999999, "Manual flight number")
        if problem := planner.allocation_problem(service, proposals[service], number, occupied):
            rows[service]["errors"].append(problem)
        else:
            reserve(service, number)
    pool = range(planner.start, planner.block["last"] + 1)
    for service in sorted(proposals, key=priority):
        if service in manual or service in assignments:
            continue
        terms = proposals[service]
        other = paired.get(service)
        pairing = other and not rows[other]["errors"]
        chosen = None
        if pairing:
            if other in assignments:
                preferred = [assignments[other] + offset for offset in (1, -1)]
                chosen = next((number for number in preferred if number in pool
                               and not planner.allocation_problem(service, terms, number, occupied)), None)
            elif other not in manual:
                for number in pool:
                    if planner.allocation_problem(service, terms, number, occupied):
                        continue
                    neighbour = next((option for option in (number + 1, number - 1) if option in pool
                                      and not planner.allocation_problem(other, proposals[other], option, occupied)), None)
                    if neighbour is not None:
                        chosen = number
                        reserve(other, neighbour)
                        break
            if chosen is None:
                rows[service]["notices"].append("No eligible consecutive number could be paired with the selected return.")
        if chosen is None:
            chosen = next((number for number in pool if not planner.allocation_problem(service, terms, number, occupied)), None)
        if chosen is None:
            rows[service]["errors"].append("The selected block has no eligible number from this starting point.")
        else:
            reserve(service, chosen)
    capacity.update(assigned=len(assignments), remaining=max(0, capacity["available"] - len(assignments)),
                    shortfall=len(proposals) - len(assignments))
    return assignments, capacity


def import_candidates(planner, terms, requested, adjacent=()):
    """Keep replacements in configured blocks, starting with the requested block and convention."""
    customer = terms["customer"].casefold()
    blocks = [block for block in planner.blocks if block["namespace"] == terms["namespace"] and not block["reserved"]
              and (not block["customer"] or block["customer"].casefold() == customer)]
    blocks.sort(key=lambda block: (not block["first"] <= requested <= block["last"], not block["customer"], block["first"]))
    seen = set()
    for block in blocks:
        first, last = block["first"], block["last"]
        parity = block["parity"]
        start = requested if first <= requested <= last else first
        if parity != "any" and start % 2 != (parity == "odd"):
            start += 1
        opposite = range(first + ((start - first + 1) % 2), last + 1, 2) if parity == "any" else ()
        numbers = chain(adjacent, range(start, last + 1, 2), range(first + ((start - first) % 2), start, 2), opposite)
        for number in numbers:
            if first <= number <= last and number not in seen and parity in ("any", "odd" if number % 2 else "even"):
                seen.add(number)
                yield number, block


def resolve_import_numbers(con, planner, entries, projections, *, enabled):
    """Reserve all valid requests before using the bulk planner to allocate replacements."""
    proposals = {"csv:" + row["key"]: row["terms"] for row in entries}
    occupied, assignments, problems, unresolved = defaultdict(dict), {}, {}, {}
    patterns, projections_by_number, incomplete_services = {}, {}, set()

    for service, terms in proposals.items():
        prefix = terms["namespace"]
        incomplete = cal.model(terms) == "advanced" and not all(leg["departure"] for leg in terms["legs"])
        if incomplete:
            incomplete_services.add(service)
        for number in dict.fromkeys(terms["numbers"].values()):
            slot = service, number
            sectors = [row for row in projections[service] if row["number"] == number]
            projections_by_number[slot] = sectors
            patterns[slot] = dict(terms, numbers={day: n for day, n in terms["numbers"].items() if n == number})
            problem = planner.policy_problem(terms, number) or planner.conflict(
                service, terms, number, check_drafts=True, projected=sectors, incomplete=incomplete)
            if not problem and number in occupied[prefix]:
                problem = "The number is already requested by another eligible service in this file."
            if problem:
                problems[slot] = problem
            else:
                occupied[prefix][number] = service
                assignments[slot] = number

    singles = {service: terms for service, terms in proposals.items() if len(set(terms["numbers"].values())) == 1}
    pairs = reciprocal_pairs(con, singles) if enabled and problems else {}

    def commercial(terms):
        return terms.get("contract_id") or (terms.get("customer_ref") or "").startswith("acmi:")

    def available(slot, number, block):
        service, _ = slot
        terms = proposals[service]
        reserved = occupied[terms["namespace"]]
        if number in reserved:
            return False
        return not planner.allocation_problem(service, patterns[slot], number, reserved, block=block,
                                              projected=projections_by_number[slot], incomplete=service in incomplete_services)

    def reserve(slot, number):
        service, _ = slot
        occupied[proposals[service]["namespace"]][number] = service
        assignments[slot] = number

    blocked = set()
    for slot in problems:
        if slot in assignments:
            continue
        service, requested = slot
        terms = proposals[service]
        if service in blocked:
            unresolved[slot] = "This service has another unresolved flight number."
            continue
        if commercial(terms):
            unresolved[slot] = "Resolve the number through the controlled commercial workflow."
            continue
        if not enabled:
            unresolved[slot] = "Automatic flight-number conflict resolution is off."
            continue
        other = pairs.get(service)
        other_slot = (other, next(iter(singles[other]["numbers"].values()))) if other else None
        partner = assignments.get(other_slot)
        adjacent = (partner + 1, partner - 1) if partner else ()
        try_pair = other_slot in problems and other_slot not in unresolved and not partner and not commercial(singles[other])
        fallback = None
        attempts = 0
        for number, block in islice(import_candidates(planner, terms, requested, adjacent), IMPORT_NUMBER_ATTEMPTS):
            attempts += 1
            if not available(slot, number, block):
                continue
            fallback = number if fallback is None else fallback
            if try_pair:
                neighbor = next((n for n in (number + 1, number - 1) if available(other_slot, n, block)), None)
                if neighbor is None:
                    continue
                reserve(other_slot, neighbor)
            reserve(slot, number)
            break
        if slot not in assignments:
            if fallback is not None:
                reserve(slot, fallback)
            else:
                unresolved[slot] = ("No eligible number was found within the 2,000-candidate search. Review the number blocks."
                                    if attempts == IMPORT_NUMBER_ATTEMPTS else
                                    "No eligible replacement is available in the allowed number blocks for this service.")
                blocked.add(service)
                for allocation in [key for key in assignments if key[0] == service and key in problems]:
                    del occupied[terms["namespace"]][assignments.pop(allocation)]
                    unresolved[allocation] = "This service has another unresolved flight number."

    return assignments, problems, unresolved


def preview(con, selection, body, context, fleet, now):
    day = store.today(now).isoformat()
    effective = cal.local_date(body.get("effective") or day, "Revision effective date").isoformat()
    if effective < day:
        raise ValueError("Choose a current or future revision effective date.")
    actions = edit_actions(body.get("changes", {}), fleet, context["divisions"])
    number_request = cal.record(body.get("renumber", {}), "Flight number allocation")
    if not actions and not number_request:
        raise ValueError("Choose at least one bulk change.")
    selected = {row["id"]: row["version"] for row in selection}
    excluded = {cal.text(item, 32, "Schedule ID", True) for item in
                cal.entries(number_request.get("exclude", []), 0, MAX_SELECTION, "Retained flight numbers")}
    if excluded - selected.keys():
        raise ValueError("A flight-number exclusion is outside the selection.")
    if number_request and cal.record(number_request.get("manual", {}), "Manual flight numbers").keys() - selected.keys():
        raise ValueError("A manual flight number is outside the selection.")
    groups = store.schedule_labels(con, "group") if "group" in actions else {}
    categories = store.schedule_labels(con, "category") if "category" in actions else {}
    revisions = store._revisions(con, selected)
    services = {row["id"]: row for row in con.execute(
        "SELECT * FROM soc_service WHERE id IN (SELECT value FROM json_each(?))", (store.encode(sorted(selected)),))}
    if services.keys() != selected.keys() or any(services[key]["version"] != version for key, version in selected.items()):
        raise cal.Conflict("A selected service changed. Refresh the selection and review again.")
    legacy = defaultdict(list)
    for source, service, number_source in con.execute("SELECT source,service,number_source FROM soc_legacy_migration"):
        legacy[service].append((source, number_source))
    protected = defaultdict(int)
    for query in (
        """SELECT data FROM bookings WHERE json_valid(data)""",
        """SELECT json_extract(detail,'$.booking') FROM otto_flights
            WHERE status IN ('Committed','Enroute','Settling') AND network='soc'""",
    ):
        for (data,) in con.execute(query):
            mission = json.loads(data or "{}").get("mission", {})
            reference = mission.get("soc_basic") or mission.get("soc") or {}
            if reference.get("service") in selected:
                protected[reference["service"]] += 1

    rows, proposed, numbers = {}, {}, {}
    planner = NumberPlan(con, context, effective, number_request)
    for service in sorted(selected):
        saved = services[service]
        latest = next(iter(revisions.get(service, ())), None)
        terms = json.loads(saved["draft"]) if saved["draft"] else latest["terms"] if latest else None
        if not terms:
            raise cal.Conflict("A selected service no longer has schedule terms. Refresh the selection.")
        before = store.equipment_terms(con, service, terms)
        current_state = "pending revision" if latest and saved["draft"] else (
            latest["state"] if latest else "draft")
        protected_route = bool(terms.get("contract_id"))
        row = dict(id=service, version=selected[service], state=current_state,
                   name="Protected contracted service" if protected_route else terms["name"],
                   namespace=terms["namespace"], model=cal.model(terms), errors=[], notices=[], protected=protected[service],
                   route=[] if protected_route else [[leg["origin"], leg["destination"]] for leg in terms["legs"]],
                   before={} if protected_route else row_values(before), after={}, fields=[])
        rows[service] = row
        if protected_route:
            row["errors"].append("Use the controlled commercial workflow for contracted schedules.")
        elif latest and (latest["state"] != "published" or saved["draft"] or latest["effective"] > day):
            row["errors"].append("Resolve the pending draft, future-effective revision or withdrawal in the service editor.")
        elif saved["draft"] and any(origin for _, origin in legacy[service]) and not store.migration_source(con, terms, service, context):
            row["errors"].append("Resolve the legacy source mapping before editing this migration draft.")
        if row["errors"]:
            continue
        try:
            after = edit_terms(before, actions, groups, categories, context, fleet)
            if not terms.get("aircraft_assignment") and "aircraft_assignment" not in actions:
                after.pop("aircraft_assignment", None)
            proposed[service] = after
            if number_request and service not in excluded:
                if cal.model(after) == "advanced" and len(set(after["numbers"].values())) != 1:
                    row["errors"].append("Review this Advanced weekday-number pattern in the individual editor, or retain its current numbers.")
                elif after["namespace"] != planner.block["namespace"]:
                    row["errors"].append("This service uses a different operating namespace.")
                else:
                    numbers[service] = after
            elif service in excluded:
                row["notices"].append("Existing number retained by request.")
        except (ValueError, KeyError) as exc:
            row["errors"].append(str(exc))

    if number_request.get("capacity_only") is True:
        return dict(effective=effective, capacity=planner.capacity(numbers, {}), selected=len(rows),
                    blocked=sum(bool(row["errors"]) for row in rows.values())), {}
    assignments, capacity = allocate(con, planner, numbers, number_request, rows)
    for service, number in assignments.items():
        terms = proposed[service]
        terms["numbers"] = {key: number for key in (terms["numbers"] or {"basic": None})}

    result, dated_sectors, conflict_terms = {}, [], []
    for service, after in proposed.items():
        row = rows[service]
        shown = store.equipment_terms(con, service, after)
        row["after"] = row_values(shown)
        row["fields"] = [key for key in FIELDS if row["before"][key] != row["after"][key]]
        if row["errors"] or not row["fields"]:
            continue
        try:
            eligibility_terms = shown if shown["aircraft_assignment"] == "flexible" else after
            eligible, warnings = cal.suitable_types(eligibility_terms, context["airports"], fleet,
                                                    context["distance"], context["routes"])
            row["notices"].extend(warnings)
            if "types" in actions and actions["types"][0] in ("add", "replace"):
                for ordinal, fit in enumerate(eligible, 1):
                    invalid = set(actions["types"][1]) - set(fit)
                    if invalid:
                        raise ValueError(f"Sector {ordinal} cannot use {', '.join(sorted(invalid))} under its route and division restrictions.")
            if {"types", "divisions", "aircraft_assignment"} & set(row["fields"]):
                old = json.loads(services[service]["draft"]) if services[service]["draft"] else revisions[service][0]["terms"]
                old_equipment = store.equipment_terms(con, service, old)
                if old_equipment["aircraft_assignment"] == "flexible":
                    old = old_equipment
                try:
                    previous, _ = cal.suitable_types(old, context["airports"], fleet, context["distance"], context["routes"])
                except (ValueError, KeyError):
                    previous = [[] for _ in after["legs"]]
                changes = [dict(added=sorted(set(new) - set(prior)), removed=sorted(set(prior) - set(new)))
                           for prior, new in zip(previous, eligible)]
                row["eligibility"] = changes
                for ordinal, change in enumerate(changes, 1):
                    for action, label in (("added", "eligible types added"), ("removed", "eligible types removed")):
                        if change[action]:
                            row["notices"].append(f"Sector {ordinal}: {label}: {', '.join(change[action])}.")
            if after["end"] and after["end"] < effective:
                raise ValueError("Service validity ends before the requested revision effective date.")
            if not after["numbers"]:
                row["notices"].append("Assign a flight number before publication.")
            elif cal.model(after) == "advanced" and any(not leg["departure"] for leg in after["legs"]):
                row["notices"].append("Set all Advanced departure times before publication.")
            else:
                latest = revisions.get(service, [{}])[0].get("terms", {})
                legacy_number = store.legacy_number_authority(con, after, service, context, latest=latest)
                expanded, errors = cal.calendar(after, planner.zones, eligible, first=cal.local_date(effective))
                if errors:
                    raise ValueError(errors[0]["message"])
                sectors = [dict(item, service=service) for item in expanded]
                if len(dated_sectors) + len(sectors) > cal.MAX_PROJECTION:
                    raise ValueError("The Advanced preview exceeds the dated projection limit. Select a smaller group.")
                for number in set(after["numbers"].values()):
                    problem = planner.policy_problem(after, number, legacy=legacy_number) or planner.conflict(
                        service, after, number, check_drafts=service in assignments, projected=sectors)
                    if problem:
                        raise ValueError(f"{after['namespace']}{number}: {problem}")
                conflict_terms.append((service, after, effective))
                dated_sectors.extend(sectors)
            if row["protected"]:
                row["notices"].append("Existing operational commitments retain their original release. Review dated impacts at publication.")
            result[service] = (row["version"], after)
        except (KeyError, ValueError) as exc:
            row["errors"].append(str(exc))

    conflicts = store.open_number_conflicts(conflict_terms, {}) + store._collisions(dated_sectors, [])
    for conflict in conflicts:
        rows[conflict["service"]]["errors"].append(conflict["message"])
        result.pop(conflict["service"], None)
    counts = dict(selected=len(rows), changed=0, unchanged=0, valid=0, review=0, blocked=0,
                  protected=sum(row["protected"] for row in rows.values()), excluded=len(excluded))
    for service, row in rows.items():
        row["status"] = ("blocked" if row["errors"] else "unchanged" if not row["fields"]
                         else "review" if row["notices"] else "valid")
        counts[row["status"]] += 1
        counts["changed"] += bool(row["fields"])
    report = dict(rows=list(rows.values()), counts=counts, effective=effective, capacity=capacity)
    return report, result


def name_preview(con, selection, body, routes, now):
    """Plan name-only drafts without rebuilding operational terms or dated sectors."""
    if body.get("changes") or body.get("renumber"):
        raise ValueError("Review service names separately from other bulk changes.")
    selected = {row["id"]: row["version"] for row in selection}
    accepted = {cal.text(key, 32, "Approved service ID", True) for key in
                cal.entries(body.get("approved_names", []), 0, MAX_SELECTION, "Approved replacements")}
    if accepted - selected.keys():
        raise ValueError("An approved replacement is outside the selection.")
    effective = store.today(now).isoformat()
    records = con.execute("""SELECT s.id,s.version,s.draft,r.state,r.effective,r.terms
        FROM soc_service s LEFT JOIN soc_revision r ON r.service=s.id AND r.rev=(
            SELECT MAX(rev) FROM soc_revision WHERE service=s.id)
        WHERE s.id IN (SELECT value FROM json_each(?)) ORDER BY s.id""", (store.encode(list(selected)),)).fetchall()
    if len(records) != len(selected) or any(row["version"] != selected[row["id"]] for row in records):
        raise cal.Conflict("A selected service changed. Refresh the selection and review again.")
    rows, proposed = [], {}
    counts = dict(selected=len(records), changed=0, unchanged=0, skipped=0, blocked=0, excluded=0)
    allow_additional = body.get("approve_additional_names") is True
    for row in records:
        terms = json.loads(row["draft"] or row["terms"] or "{}")
        name = terms.get("name", "")
        suggestion = cal.route_name(terms["legs"]) if terms.get("legs") else ""
        contracted = bool(terms.get("contract_id"))
        custom = terms.get("name_mode") == "custom"
        legacy_title = False
        if len(terms.get("legs", [])) == 1:
            leg = terms["legs"][0]
            route = routes.get(leg.get("route"))
            legacy_title = bool(route and route["origin"]["icao"] == leg["origin"]
                                and route["destination"]["icao"] == leg["destination"]
                                and route["title"][:90] == name and not terms.get("customer_ref")
                                and not terms.get("customer"))
        automatic = not custom and (terms.get("name_mode") == "auto" or legacy_title)
        classification = ("Contract protected" if contracted else "Custom" if custom else
                          "Automatic" if automatic else "Unclassified")
        question = not automatic and not contracted
        status, note = "changed", ""
        if contracted:
            status, note = "skipped", "Use the controlled commercial workflow."
        elif not suggestion:
            status, note = "blocked", "No airport sequence is available."
        elif row["state"] and (row["state"] != "published" or row["effective"] > effective or row["draft"] is not None):
            status, note = "skipped", "Review the pending, future-effective or withdrawn service individually."
        elif name == suggestion:
            status, note = "unchanged", "Already matches the airport sequence."
        elif question and not (allow_additional or row["id"] in accepted):
            status, note = "skipped", "Explicit approval is required for this name."
        elif terms.get("end") and terms["end"] < effective:
            status, note = "skipped", "Service validity has ended."
        if status == "changed":
            try:
                store.check_model_policy(con, terms, row["id"])
            except ValueError as error:
                status, note = "blocked", str(error)
        if status == "changed":
            proposed[row["id"]] = (row["version"], dict(terms, name=suggestion, name_mode="auto"))
            note = "Saves a revision draft for separate publication." if row["state"] else "Updates the unpublished draft."
        counts[status] += 1
        rows.append(dict(id=row["id"], status=status, classification=classification, note=note, fields=["name"],
                         before={"name": "Protected contracted service" if contracted else name},
                         after={"name": "" if contracted else suggestion}))
    rows.sort(key=lambda row: (row["before"]["name"].casefold(), row["id"]))
    return dict(regenerate_names=True, rows=rows, counts=counts, effective=effective), proposed
