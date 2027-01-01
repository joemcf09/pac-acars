"""Maintenance facility eligibility, reservations and work-order transitions."""
import json
import time
from uuid import uuid4

import acmi_fleet
import economics
import aircraft_performance
import heavy_check
import maintenance as mx

TERMINAL = ("completed", "cancelled")
PHYSICAL = ("Available", "Maintenance", "Inspection", "Damaged")


def records(con, table):
    # Table names are supplied by internal callers.
    return [unpack(row) for row in con.execute(f"SELECT * FROM {table} ORDER BY id")]


def unpack(row):
    result = dict(row)
    return dict(json.loads(result.pop("data")), **result)


def facilities(con):
    providers = {row["id"]: row for row in records(con, "mx_providers")}
    return [dict(row, provider=providers[row["provider_id"]]) for row in records(con, "mx_facilities")]


def frame_for(con, asset):
    mx.text(asset, "airframe asset identifier", 80, required=True)
    row = con.execute("SELECT * FROM airframes WHERE asset_id=?", (asset,)).fetchone()
    if not row:
        raise ValueError("The aircraft is no longer on the fleet roster.")
    return dict(row)


def type_size(profile):
    # Fleet profiles may declare a size. Legacy profiles use the PAC payload division threshold.
    return profile.get("maintenance_size") or ("widebody" if (profile.get("max_payload_lbs") or 0) >= 100000 else "narrowbody")


def fits(facility, frame, checks, context):
    from va import rating_family
    if not facility["active"] or not facility["provider"]["active"]:
        return "Facility or provider inactive."
    if any(check["capability"] not in facility["checks"] for check in checks):
        return "Required check or included work package is unsupported."
    code = frame["type"]
    profile = context["FLEET"].get(code)
    if not profile or profile.get("retired"):
        return "Aircraft type is retired or missing."
    if "*" not in facility["types"] and code not in facility["types"] and rating_family(code) not in facility["families"]:
        return "Aircraft type or family is unsupported."
    if type_size(profile) not in facility["sizes"]:
        return "Aircraft size is unsupported."
    return None


def routing(frame, origin, target, context, rules):
    """Direct positioning estimate. PAC's multi-leg release belongs to MX-03."""
    import conflict_zones
    from shop import ferry_cautions
    if not origin or not target:
        return None, "Origin or facility airport is missing."
    if origin == target:
        return dict(distance_nm=0, positioning_hours=0, positioning_cycles=0), None
    a, b = context["airport_obj"](origin), context["airport_obj"](target)
    profile = context["FLEET"].get(frame["type"], {})
    if not a or not b or not profile.get("min_rwy_ft") or not profile.get("cruise_ktas"):
        return None, "Airport or aircraft performance data is incomplete."
    if context["AIRPORTS"].get(origin, {}).get("fuel_available") is False:
        return None, "No refueling service at departure."
    if any((airport.get("rwy_ft") or 0) < profile["min_rwy_ft"] for airport in (a, b)):
        return None, "Aircraft requires a longer verified runway."
    if any(conflict_zones.restricted_airport(airport, rules, persistent=True) for airport in (origin, target)):
        return None, "An airport is restricted by company policy."
    distance = context["gc_distance_nm"](a["lat"], a["lon"], b["lat"], b["lon"])
    alternate = context["scheduled_alternate_nm"](b["icao"], b["lat"], b["lon"], profile["min_rwy_ft"])
    if aircraft_performance.estimated_payload(frame["type"], profile, distance, alternate) is None:
        return None, "No feasible nonstop positioning fuel and weight plan."
    try:
        ferry_cautions(a, b, rules)
    except ValueError as exc:
        return None, str(exc)
    hours = (45 + 60 * distance * economics.PLANNED_ROUTE_FACTOR / profile["cruise_ktas"]) / 60
    return dict(distance_nm=round(distance), positioning_hours=hours, positioning_cycles=1,
                range_advisory=aircraft_performance.range_advisory(profile, distance)), None


def exceeds(check, hours, cycles, arrival):
    return ((check["hours_left"] is not None and hours > check["hours_left"])
            or (check["cycles_left"] is not None and cycles > check["cycles_left"])
            or (check["calendar_due"] is not None and arrival > check["calendar_due"]))


def dispatch_problem(con, frame, mission, context, rules, now=None, *, held=False, evidence=None):
    """Use one conservative blocking estimate, including a suitable onward maintenance leg."""
    now = time.time() if now is None else now
    is_enabled, checks, facts, registry = evidence if evidence is not None else (mx.enabled(con), None, None, None)
    ferry = heavy_check.authorized_ferry(frame, mission)
    if held and frame["status"] == "Booked" and mission.get("heavy_check"):
        ferry = heavy_check.authorized_ferry(dict(frame, status=heavy_check.DUE), mission)
    reasons = mx.restrictions(con, frame, now, expanded=is_enabled, legacy_ferry=ferry, checks=checks, evidence=facts)
    if reasons:
        return reasons[0]
    if not is_enabled:
        return None if ferry else heavy_check.dispatch_problem(
            frame, mission, context["FLEET"], context["airport_obj"], context["gc_distance_nm"])
    if frame.get("ownership") == "wet_lease":
        return None
    if checks is None:
        checks = mx.progress(con, frame, now)
    destination = (mission.get("destination") or {}).get("icao")
    hours = (mission.get("target_block_min") or 0) / 60
    if not hours and checks:
        origin = (mission.get("origin") or {}).get("icao") or frame["location"]
        estimate, issue = routing(frame, origin, destination, context, rules)
        if issue:
            return issue
        hours = estimate["positioning_hours"]
    arrival = now + hours * 3600
    routes = {}
    for check in checks:
        if check["code"] == "UNSCHEDULED" or ferry and check["code"] == "C":
            continue
        if exceeds(check, hours, 1, arrival):
            return f"This flight exceeds the remaining {check['name']} allowance."
        if registry is None:
            registry = facilities(con)
        for facility in registry:
            if fits(facility, frame, [check], context):
                continue
            airport = facility["airport"]
            if airport not in routes:
                routes[airport] = routing(frame, destination, airport, context, rules)
            estimate, _ = routes[airport]
            if estimate and not exceeds(check, hours + estimate["positioning_hours"],
                                        1 + estimate["positioning_cycles"],
                                        arrival + estimate["positioning_hours"] * 3600):
                break
        else:
            return f"This flight would leave insufficient {check['name']} allowance to reach an eligible maintenance facility."
    return None


def commitments(con, frame, now):
    from va import OTTO_ACTIVE, airframe_has_human_booking
    reasons = []
    if airframe_has_human_booking(con, frame["reg"]):
        reasons.append("Pilot booking or recoverable ACARS flight")
    otto = list(con.execute(f"SELECT flight_number,in_at FROM otto_flights WHERE asset_id=? AND {OTTO_ACTIVE}",
                            (frame["asset_id"],)))
    reasons.extend("Otto " + row["flight_number"] for row in otto)
    if acmi_fleet.committed(con, frame["asset_id"]):
        reasons.append("Dedicated ACMI aircraft commitment")
    if frame.get("lease_until") and frame["lease_until"] <= now:
        reasons.append("Aircraft lease expired")
    return reasons


def scope(con, frame, code, now):
    selected = mx.program(con, frame["type"])
    checks = {check["code"]: check for check in mx.progress(con, frame, now, selected=selected)}
    if code is not None and code not in checks:
        raise ValueError("Choose an applicable maintenance check.")
    if code is None:
        return selected, checks
    primary = checks[code]
    return selected, [primary, *(checks[sub] for sub in primary["includes"] if sub in checks)]


def intervals(con, facility_id, now, omit=None):
    for row in con.execute("""SELECT id, state, starts, ends, inducted FROM mx_orders
        WHERE facility_id=? AND state IN ('reserved','in_maintenance','awaiting_approval')""", (facility_id,)):
        if row["id"] == omit:
            continue
        if row["state"] in mx.OCCUPIED:
            yield row["inducted"], row["ends"] if row["ends"] > now else float("inf")
        elif row["ends"] > now:
            yield row["starts"], row["ends"]


def room(intervals, start, end, bays):
    # With half-open intervals, a departure releases its bay before the next induction.
    events = sorted((max(start, a), 1) for a, b in intervals if a < end and b > start)
    events += [(min(end, b), -1) for a, b in intervals if a < end and b > start]
    occupied = 0
    for _, change in sorted(events):
        occupied += change
        if occupied >= bays:
            return False
    return True


def next_slot(taken, start, duration, bays):
    candidates = [start, *sorted({end for _, end in taken if end > start and end != float("inf")})]
    return next((at for at in candidates if room(taken, at, at + duration, bays)), None)


def recommendations(con, frame, code, context, rules, now, *, omit=None):
    from va import blocking_airframe_writeup
    selected, checks = scope(con, frame, code, now)
    all_checks = mx.progress(con, frame, now, selected=selected)
    results = []
    for facility in facilities(con):
        issue = fits(facility, frame, checks, context)
        if frame.get("ownership") == "wet_lease":
            issue = "Maintenance is the wet-lease operator's responsibility."
        route = None
        if not issue:
            route, issue = routing(frame, frame["location"], facility["airport"], context, rules)
        if route and route["positioning_cycles"] and (mx.aog_open(con, frame)
                or blocking_airframe_writeup(con, frame["asset_id"], now) or mx.occupied(con, frame["asset_id"])):
            issue = "Grounding maintenance prevents positioning."
        if route and route["positioning_cycles"] and not issue and any(exceeds(
                check, route["positioning_hours"], 1, now + route["positioning_hours"] * 3600)
                for check in all_checks):
            issue = "The direct positioning flight exceeds remaining maintenance allowance."
        duration = (facility["turnaround_hours"] or checks[0]["downtime_hours"]) * facility["turnaround"] * selected["compression"]
        cost = round(duration * facility["hourly_cost"] * facility["cost_multiplier"], 2) if facility["hourly_cost"] else None
        earliest = max(facility["lead_hours"], route["positioning_hours"] if route else 0)
        taken = list(intervals(con, facility["id"], now, omit))
        opening = next_slot(taken, now + earliest * 3600, duration * 3600, facility["bays"]) if not issue else None
        results.append(dict(facility_id=facility["id"], facility=facility["name"], airport=facility["airport"],
                            provider=facility["provider"]["name"], eligible=not issue, exclusion=issue, route=route,
                            downtime_hours=duration, estimate_usd=cost, opening=opening, occupied=sum(
                                a <= now < b for a, b in taken), bays=facility["bays"]))
    return dict(recommendations=sorted(results, key=lambda r: (not r["eligible"], r["opening"] is None,
                                                               r["opening"] or 0, r["facility"])),
                commitments=commitments(con, frame, now), allowance=[
                    dict(code=c["code"], name=c["name"], hours=c["hours_left"], cycles=c["cycles_left"], calendar_due=c["calendar_due"])
                    for c in all_checks])


def save_registry(con, kind, body, context, actor, now):
    identity = body.get("id") or uuid4().hex
    mx.text(identity, "record identifier", 80, required=True)
    table = "mx_providers" if kind == "provider" else "mx_facilities"
    prior = con.execute(f"SELECT * FROM {table} WHERE id=?", (identity,)).fetchone()
    if body.get("id") and not prior:
        raise ValueError("The provider or facility no longer exists.")
    name = mx.text(body.get("name"), "name", 100, required=True)
    active = mx.flag(body.get("active", True), "the record is active")
    notes = mx.text(body.get("notes", ""), "notes", 1000)
    if kind == "provider":
        provider_kind = body.get("kind")
        if provider_kind not in ("PAC", "Commercial MRO", "Contracted line maintenance", "Specialized"):
            raise ValueError("Choose a maintenance provider type.")
        data = dict(kind=provider_kind, contact=mx.text(body.get("contact", ""), "contact"),
                    relationship=mx.text(body.get("relationship", ""), "relationship"), notes=notes)
        con.execute("""INSERT INTO mx_providers VALUES (?,?,?,?) ON CONFLICT(id)
            DO UPDATE SET name=excluded.name,active=excluded.active,data=excluded.data""",
                    (identity, name, active, mx.encode(data)))
    else:
        import re
        from va import rating_family
        provider, airport = body.get("provider_id"), body.get("airport")
        if not isinstance(provider, str) or not con.execute("SELECT 1 FROM mx_providers WHERE id=?", (provider,)).fetchone():
            raise ValueError("Choose an existing provider.")
        if not isinstance(airport, str) or airport not in context["AIRPORTS"]:
            raise ValueError("Choose an airport in the PAC catalogue.")
        if prior and (prior["airport"], prior["provider_id"]) != (airport, provider) and con.execute(
                "SELECT 1 FROM mx_orders WHERE facility_id=? AND state NOT IN ('completed','cancelled')", (identity,)).fetchone():
            raise ValueError("Resolve open orders before changing the airport or provider.")
        caps = body.get("checks", [])
        if not isinstance(caps, list) or not caps or any(not isinstance(cap, str) or not re.fullmatch(r"[A-Z0-9_-]{1,24}", cap) for cap in caps):
            raise ValueError("Choose valid check capability codes.")
        fleet = context["FLEET"]
        data = dict(checks=list(dict.fromkeys(caps)), types=mx.choices(body.get("types", []), {"*", *fleet}, "aircraft types"),
                    families=mx.choices(body.get("families", []), {rating_family(code) for code in fleet}, "families"),
                    sizes=mx.choices(body.get("sizes", []), {"narrowbody", "widebody"}, "aircraft sizes", required=True),
                    bays=mx.number(body.get("bays", 1), "bay count", 1, 100, integer=True),
                    lead_hours=mx.number(body.get("lead_hours", 0), "lead time", 0, 8760),
                    turnaround=mx.number(body.get("turnaround", 1), "turnaround multiplier", .05, 10),
                    turnaround_hours=mx.number(body.get("turnaround_hours", 0), "standard turnaround hours", 0, 8760),
                    hourly_cost=mx.number(body.get("hourly_cost", 0), "estimated hourly cost"),
                    cost_multiplier=mx.number(body.get("cost_multiplier", 1), "cost multiplier", 0, 20),
                    aog=mx.flag(body.get("aog", False), "the facility supports AOG work"), notes=notes)
        if not (data["types"] or data["families"]):
            raise ValueError("Specify supported types or families.")
        taken = list(intervals(con, identity, now))
        if any(not room(taken, max(now, start), end, data["bays"] + 1)
               for start, end in taken if end > now):
            raise ValueError("The new capacity conflicts with existing reservations.")
        con.execute("""INSERT INTO mx_facilities VALUES (?,?,?,?,?,?) ON CONFLICT(id)
            DO UPDATE SET provider_id=excluded.provider_id,airport=excluded.airport,name=excluded.name,
                          active=excluded.active,data=excluded.data""", (identity, provider, airport, name, active, mx.encode(data)))
    updated = unpack(con.execute(f"SELECT * FROM {table} WHERE id=?", (identity,)).fetchone())
    mx.event(con, uuid4().hex, kind, actor, now, dict(before=unpack(prior) if prior else None, after=updated))
    con.execute("UPDATE mx_control SET revision=revision+1 WHERE id=1")
    return updated


def order_row(con, identity):
    row = con.execute("SELECT * FROM mx_orders WHERE id=?", (identity,)).fetchone()
    if not row:
        raise ValueError("Maintenance work order not found.")
    return unpack(row)


def create_order(con, body, context, actor, now):
    frame = frame_for(con, body.get("asset_id"))
    if frame["status"] in ("Stored", "Retired", "On order") or frame.get("ownership") == "wet_lease":
        raise ValueError("The aircraft is outside PAC's active maintenance inventory.")
    code = body.get("check_code")
    if not isinstance(code, str):
        raise ValueError("Choose an applicable maintenance check.")
    selected, scope_checks = scope(con, frame, code, now)
    facility = next((f for f in facilities(con) if f["id"] == body.get("facility_id")), None)
    if not facility:
        raise ValueError("Select a maintenance facility.")
    options = recommendations(con, frame, code, context, context["settings"](), now)["recommendations"]
    estimate = next(option for option in options if option["facility_id"] == facility["id"])
    if not estimate["eligible"]:
        raise ValueError(estimate["exclusion"])
    if con.execute("""SELECT 1 FROM mx_orders WHERE asset_id=? AND check_code=? AND state NOT IN ('completed','cancelled')""",
                   (frame["asset_id"], code)).fetchone():
        raise ValueError("An open work order already covers this requirement.")
    defects = [str(row[0]) for row in con.execute("SELECT id FROM maint WHERE asset_id=? AND status='open'", (frame["asset_id"],))]
    linked = mx.choices(body.get("defects", []), defects, "open defects")
    identity = "MX-" + uuid4().hex[:16].upper()
    data = dict(program_id=selected["id"], program_name=selected["name"], program_revision=selected["revision"],
                planned_checks=[c["code"] for c in scope_checks], provider=facility["provider"]["name"],
                facility=facility["name"], airport=facility["airport"], registration_at_creation=frame["reg"],
                aircraft_type=frame["type"], notes=mx.text(body.get("notes", ""), "notes", 1000),
                defects=linked, created_by=actor, created_at=now, estimate_usd=estimate["estimate_usd"],
                downtime_hours=estimate["downtime_hours"])
    con.execute("""INSERT INTO mx_orders(id,asset_id,check_code,facility_id,state,updated,data)
                   VALUES (?,?,?,?,'draft',?,?)""", (identity, frame["asset_id"], code, facility["id"], now, mx.encode(data)))
    mx.event(con, uuid4().hex, "draft", actor, now, dict(order=identity, snapshot=data), frame)
    return order_row(con, identity)


def transition(con, identity, action, body, context, actor, now):
    order = order_row(con, identity)
    old_state = order["state"]
    if old_state in TERMINAL:
        raise ValueError("This work order is closed.")
    frame = frame_for(con, order["asset_id"])
    facility = next(f for f in facilities(con) if f["id"] == order["facility_id"])
    data = json.loads(con.execute("SELECT data FROM mx_orders WHERE id=?", (identity,)).fetchone()[0])
    start, end, inducted, finished = (order[key] for key in ("starts", "ends", "inducted", "completed"))
    note = mx.text(body.get("notes", ""), "notes", 1000, required=action in ("cancel", "record_scope", "approve"))
    if action == "cancel" and old_state not in mx.OCCUPIED:
        state = "cancelled"
    elif action == "plan" and old_state == "draft":
        state = "planned"
    elif action == "reserve" and old_state in ("draft", "planned", "reserved"):
        selected, _ = scope(con, frame, order["check_code"], now)
        if (selected["id"], selected["revision"], frame["type"]) != (
                order["program_id"], order["program_revision"], order["aircraft_type"]):
            raise ValueError("Program or aircraft type changed. Cancel this order and create a new one.")
        options = recommendations(con, frame, order["check_code"], context, context["settings"](), now, omit=identity)["recommendations"]
        option = next(r for r in options if r["facility_id"] == facility["id"])
        if not option["eligible"]:
            raise ValueError(option["exclusion"])
        start = mx.number(body.get("starts"), "UTC induction date", now - 60, now + 3 * 366 * mx.DAY)
        earliest = max(facility["lead_hours"], option["route"]["positioning_hours"])
        if start < now + earliest * 3600 - 60:
            raise ValueError("The slot does not allow enough facility lead or positioning time.")
        end = start + option["downtime_hours"] * 3600
        taken = list(intervals(con, facility["id"], now, omit=identity))
        if not room(taken, start, end, facility["bays"]):
            raise ValueError("No compatible bay is free for the entire requested slot.")
        if con.execute("""SELECT 1 FROM mx_orders WHERE asset_id=? AND id<>? AND
            ((state='reserved' AND starts<? AND ends>?) OR
             (state IN ('in_maintenance','awaiting_approval') AND (ends>? OR ends<=?)))""",
                       (order["asset_id"], identity, end, start, start, now)).fetchone():
            raise ValueError("This aircraft has an overlapping maintenance visit.")
        state = "reserved"
        data.update(downtime_hours=option["downtime_hours"], estimate_usd=option["estimate_usd"])
    elif action == "induct" and old_state == "reserved":
        if not mx.enabled(con):
            raise ValueError("Enable expanded maintenance enforcement before inducting an aircraft.")
        if frame["location"] != facility["airport"]:
            raise ValueError("The aircraft has not arrived at the assigned facility.")
        if now < start or now >= end:
            raise ValueError("Use the reserved window or reschedule the visit.")
        if frame["status"] not in PHYSICAL or mx.aog_open(con, frame) or mx.occupied(con, frame["asset_id"]):
            raise ValueError("Resolve the conflicting aircraft status or legacy case before induction.")
        conflicts = commitments(con, frame, now)
        if conflicts:
            raise ValueError("Resolve these commitments before induction: " + ", ".join(conflicts))
        selected, checks = scope(con, frame, order["check_code"], now)
        if (selected["id"], selected["revision"], frame["type"]) != (
                order["program_id"], order["program_revision"], order["aircraft_type"]):
            raise ValueError("Program or aircraft type changed. Cancel and recreate the order.")
        issue = fits(facility, frame, checks, context)
        if issue:
            raise ValueError(issue)
        end = now + data["downtime_hours"] * 3600
        if not room(list(intervals(con, facility["id"], now, omit=identity)), now, end, facility["bays"]):
            raise ValueError("Induction would conflict with another facility booking. Reschedule the visit.")
        state, inducted = "in_maintenance", now
        data.update(inducted_by=actor, entry_hours=frame["hours"], entry_cycles=frame["cycles"],
                    status_at_entry=frame["status"], registration_at_induction=frame["reg"])
        con.execute("UPDATE airframes SET status='MX work order',note=?,updated=? WHERE asset_id=?",
                    (identity, now, frame["asset_id"]))
    elif action == "record_scope" and old_state == "in_maintenance":
        if frame["location"] != facility["airport"]:
            raise ValueError("The aircraft is no longer at the assigned facility.")
        codes = mx.choices(body.get("checks"), data["planned_checks"], "completed checks", required=True)
        if order["check_code"] not in codes:
            raise ValueError("The primary requirement must be completed before approval.")
        state = "awaiting_approval"
        data.update(completed_checks=codes, scope_notes=note, scope_by=actor, scope_at=now)
    elif action == "approve" and old_state == "awaiting_approval":
        if frame["status"] != "MX work order" or frame["location"] != facility["airport"] or commitments(con, frame, now):
            raise ValueError("The aircraft or its commitments changed during maintenance.")
        state, finished = "completed", now
        data.update(approved_by=actor, approval_notes=note, completion_hours=frame["hours"], completion_cycles=frame["cycles"])
        mx.reset(con, frame, data["completed_checks"], now, identity)
        mx.event(con, identity, "completed", actor, now, dict(data, starts=inducted, ends=now, order=identity), frame)
    else:
        raise ValueError("The requested transition is invalid for this work order.")
    con.execute("""UPDATE mx_orders SET state=?,starts=?,ends=?,inducted=?,completed=?,updated=?,data=? WHERE id=?""",
                (state, start, end, inducted, finished, now, mx.encode(data), identity))
    if state == "completed":
        fresh = frame_for(con, frame["asset_id"])
        status, status_note = mx.available_status(con, fresh, now)
        if status == "Available" and data["status_at_entry"] != "Available":
            status, status_note = data["status_at_entry"], "Maintenance restriction predates the work order."
        con.execute("UPDATE airframes SET status=?,note=?,updated=? WHERE asset_id=?",
                    (status, status_note, now, frame["asset_id"]))
    mx.event(con, uuid4().hex, action, actor, now,
             dict(order=identity, before=old_state, after=state, starts=start, ends=end, notes=note), frame)
    return order_row(con, identity)


def cancel_pending(con, frame, actor, now, reason):
    for row in con.execute("""SELECT id,state FROM mx_orders WHERE asset_id=?
        AND state IN ('draft','planned','reserved')""", (frame["asset_id"],)).fetchall():
        con.execute("UPDATE mx_orders SET state='cancelled',updated=? WHERE id=?", (now, row["id"]))
        mx.event(con, uuid4().hex, "cancel", actor or "PAC Maintenance Control", now,
                 dict(order=row["id"], before=row["state"], after="cancelled", notes=reason), frame)
