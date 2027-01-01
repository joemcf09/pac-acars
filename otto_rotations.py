"""Authorize a published SOC occurrence and feed its sectors to Otto's existing worker."""

from contextlib import closing
from hashlib import sha256
import json
import sqlite3
from types import SimpleNamespace
from uuid import uuid4

from flask import jsonify, request

import aircraft_turnaround
import cargo_manifest
import cargo_network
import cargo_orders
import legacy_otto_rotations as legacy
import otto
import otto_queue
import otto_cargo
import schedule_operations
import schedule_rotations as rotations
import scheduled_aircraft
from staff_capabilities import OTTO_DISPATCH
import va
import volume


def owner(actor):
    return "OTTO:" + actor


def planning(body, plan):
    method = body.get("planning_method", "auto")
    if method not in ("auto", "preferred", "estimated"):
        raise ValueError("Choose automatic, preferred or PAC estimated planning for the rotation.")
    overrides = body.get("preferred_routes", {})
    if not isinstance(overrides, dict) or any(
            i not in {str(n) for n in range(len(plan["sectors"]))}
            or not isinstance(key, str) or len(key) != 32 for i, key in overrides.items()):
        raise ValueError("Select valid preferred routes for the applicable sectors.")
    fallback = body.get("allow_estimated", True)
    if not isinstance(fallback, bool):
        raise ValueError("Choose whether automatic planning may use PAC Estimated Planning.")
    return dict(planning_method=method, preferred_routes=overrides, allow_estimated=fallback)


def sector_inputs(con, context, plan, step, registration, options, actor, now, *, importing=False):
    sector = plan["sectors"][step]
    source_id = f"{rotations.PREFIX}{plan['id']}:{step}"
    mission = (legacy.mission(con, context, plan, step, owner(actor), now) if plan.get("legacy_source")
               else context["rotation_mission"](con, source_id, now, owner(actor)))
    rules = context["settings"]()
    if not cargo_orders.enabled(rules):
        if not rotations.instance(con, plan["id"]):
            raise ValueError("Operational Otto rotations require Unified Persistent Cargo.")
        mission = cargo_orders.empty_offer(mission)
    frame = otto.aircraft(con, mission, registration, context, rules, now, departure=sector["dep"])
    route_id = options["preferred_routes"].get(str(step))
    inputs = dict(planning_method="preferred" if route_id else options["planning_method"],
                  preferred_route=route_id, allow_estimated=options["allow_estimated"], rotation=True,
                  zone_ack=options.get("zone_ack") if step == 0 else None)
    if step == 0 and options.get("first_plan") == "simbrief":
        inputs.update(planning_method="simbrief", plan_token=options.get("first_plan_token"))
    departure = max(now, sector["dep"] or now)
    nav = (None if importing or inputs["planning_method"] == "simbrief"
           else otto.navigation(con, frame, mission, inputs, context, at=departure))
    network = "legacy" if plan.get("legacy_source") else "soc"
    flight = otto.flight_plan(con, frame, mission, network, context, rules, now, nav=nav, departure=departure)
    room = flight[4]
    # Check downstream lift before accepting a through manifest. Each release still
    # replans with actual conditions and actual retained fuel at its departure.
    for leg in mission.get("rotation_payload_sectors", ()):
        room = min(room, context["stock_payload_limit"](leg, frame["type"], con=con))
    origin, dest = sector["origin"], sector["destination"]
    routes = context["scheduled_connectivity"](con)
    eligible = cargo_network.transfer_options(con, origin, dest, routes, now=now, release_fields=True, mission=mission)
    through = mission["soc_rotation"]["technical_origin"]
    if not through:
        eligible = [item for item in eligible if cargo_network.automatic_progress(item, origin, sector["unload"])]
    selected = eligible if through else context["automatic_cargo"](
        con, mission, frame["type"], room=room, now=now, eligible=eligible, max_shipments=cargo_network.TRANSFER_LIMIT,
        arrival_at=departure + flight[3] * 60)
    for item in selected:
        stored = con.execute("SELECT updated_at,handling FROM cargo_shipments WHERE id=?", (item["id"],)).fetchone()
        if through:
            # Preserve the original AWB and its aboard assignment. Evaluate only
            # the permissible disposition at the commercial unloading point.
            routing = otto_cargo.classification(routes, origin, sector["unload"], item["destination"], item["data"],
                allow_partner=not cargo_network.external_custody(item["booking_key"], item["data"]))
        else:
            routing = dict(classification="partner" if item.get("onward_partner") else "ground" if item.get("truck") else "air")
        item.update(dict(stored), routing=routing)
    payload = cargo_manifest.total(item["gross_weight_lbs"] for item in selected)
    if payload > room:
        raise ValueError("The approved plan cannot lift all freight already aboard through the remaining technical sectors.")
    release = SimpleNamespace(rules=rules, mission=mission, frame=frame, selected=selected,
                              versions=otto_cargo.versions(selected), payload=payload, mode="commercial",
                              schedule=dict(network=network, id=source_id, out=sector["dep"], in_at=sector["arr"]),
                              number=f"{sector['namespace']}{sector['number']}")
    return release, inputs, nav, flight, room, eligible


def prepare(con, context, plan, step, registration, options, actor, now):
    release, inputs, nav, flight, room, eligible = sector_inputs(con, context, plan, step, registration, options, actor, now)
    detail = otto.prepare_release(con, inputs, context, now, actor, release, nav=nav,
                                  fitted_plan=None if inputs["planning_method"] == "simbrief" else flight,
                                  approved_caution=options.get("caution", {}).get(str(step)))
    payload, selected = release.payload, release.selected
    through = release.mission["soc_rotation"]["technical_origin"]
    room = min(room, detail["room_lbs"])
    manifest = detail["booking"]["dispatch"]
    _, occupied = volume.consignment(manifest)
    usable = volume.effective_capacity_m3(flight[0])
    eligible_lbs = cargo_manifest.total(row["gross_weight_lbs"] for row in eligible)
    detail["payload_reconciliation"] = dict(achievable_lbs=room, eligible_lbs=eligible_lbs,
        eligible_awbs=len(eligible), reserved_lbs=payload, reserved_awbs=len(selected),
        through_lbs=payload if through else 0, new_lbs=0 if through else payload,
        unused_lbs=room-payload, weight_pct=round(100*payload/room, 1) if room else None,
        volume_pct=round(100*occupied/usable, 1) if usable else None,
        constraint=("sealed through manifest" if through else
                    "eligible supply" if eligible_lbs == payload else "whole-AWB weight, cube, or loading positions"))
    return detail


def launch(con, plan, step, detail, actor, now):
    booking = detail["booking"]
    out = max(now, detail["schedule"]["out"] or now)
    otto.check_released_airspace(con, va.C, detail, out, otto.planned_arrival(detail, out), step)
    if not va.claim_airframe(con, booking["airframe"], booking["aircraft"], detail["report"]["dep"],
                             mission=booking["mission"], now=now, departure=out):
        raise ValueError("A human booking or fleet restriction holds this aircraft.")
    flight_id = uuid4().hex
    rotations.reserve(con, plan, step, booking["asset_id"], booking["aircraft"], owner(actor), flight_id, now, whole=True)
    otto.save_sector(con, detail, flight_id, uuid4().hex, actor, now, earliest=now)
    otto.audit(con, flight_id, actor, "rotation_sector_committed", now, now, {"rotation": plan["id"], "sector": step})
    if detail["zone_ack"]:
        otto.audit(con, flight_id, actor, "airspace_acknowledged", now, now, detail["zone_ack"])
    return flight_id


def opening(con, context, body, now):
    identity = otto.bounded_text(body.get("rotation"), "rotation occurrence", 64)
    fleet = context["schedule_fleet"]()
    if rotations.instance(con, identity):
        raise ValueError("This occurrence has already been assigned or executed.")
    plan = (legacy.current_plan(con, context, identity, now) if identity.startswith("L-")
            else rotations.read_opportunity(con, identity, fleet, context["rotation_equipment"](fleet)))
    rotations.next_sector(con, plan, now, schedule_operations.policy(context["settings"]()))
    reg = otto.bounded_text(body.get("registration"), "aircraft registration", 24).upper()
    options = planning(body, plan)
    options["zone_ack"] = body.get("zone_ack")
    if plan.get("legacy_source"):
        options["duty_ack"] = body.get("duty_ack")
    if body.get("first_plan") == "simbrief":
        options.update(first_plan="simbrief", first_plan_token=body.get("first_plan_token"))
    elif body.get("first_plan") not in (None, ""):
        raise ValueError("Choose whether to import a SimBrief OFP for the first sector.")
    return plan, reg, options


def import_inputs(con, context, body, actor, now):
    plan, reg, options = opening(con, context, body, now)
    return sector_inputs(con, context, plan, 0, reg, options, actor, now, importing=True)[0]


def legacy_duty(con, context, plan, options, detail, actor, now):
    """Validate the entire duty against the projected state of its single tail."""
    booking = detail["booking"]
    frame = dict(con.execute("SELECT * FROM airframes WHERE asset_id=?", (booking["asset_id"],)).fetchone())
    rules = context["settings"]()
    fleet = context["schedule_fleet"]()
    estimate = scheduled_aircraft.estimator(context, fleet)
    duty, cautions = [], {}
    turn_config = aircraft_turnaround.policy(con, fleet)
    ready = arrival = now
    residual = None
    span_payload = detail["report"]["payload_lbs"]
    for index, row in enumerate(plan["sectors"]):
        mission = legacy.sector_mission(context, plan, index, [frame["type"]], frame["asset_id"])
        departure = next_departure(row, arrival, ready)
        if not index:
            block = detail["report"]["block_min"]
            airborne = detail["report"]["flight_min"]
            room = detail["room_lbs"]
            method = "simbrief" if detail.get("ofp") else detail["nav_plan"]["method"]
            fuel = detail["fuel"]
        else:
            try:
                legacy.check_divisions(context, row, frame["type"], fleet)
                problem = scheduled_aircraft.operating_problem(frame, mission, context, rules, estimate, fleet=fleet, con=con, departure=departure, now=now)
                if problem:
                    raise ValueError(problem)
                route = options["preferred_routes"].get(str(index))
                nav = otto.navigation(con, frame, mission, dict(options, preferred_route=route, rotation=True,
                                      planning_method="preferred" if route else options["planning_method"]), context,
                                      at=departure)
                _, _, flight, block, room, _, _ = otto.flight_plan(
                    con, frame, mission, "legacy", context, rules, departure, projected_fuel=residual, nav=nav)
                assessment = context["flight_zone"](mission, dict(nav, route_points=nav["points"]), at=departure,
                                                    end_at=departure + round(block * 60), con=con)
                if assessment and assessment["level"] == "restricted":
                    raise ValueError(assessment["text"])
                if assessment and assessment["level"] == "caution":
                    cautions[str(index)] = assessment["zones"]
                if row["technical_origin"] and room < span_payload:
                    raise ValueError("This fuel plan cannot carry the approved through payload.")
                fuel, method, airborne = flight["fuel"], nav["method"], block - 25
            except ValueError as error:
                raise ValueError(f"Sector {index + 1} · {row['origin']}–{row['destination']}: {error}") from error
        duty.append(dict(origin=row["origin"], destination=row["destination"], number=f"PAC{row['number']}",
                         block=block, ground=row["turn"], stop=row["stop"], method=method, room_lbs=room))
        if row["stop"] == "commercial":
            span_payload = 0   # Subsequent commercial stops select current freight at release.
        arrival = departure + round(block * 60)
        profile = "technical" if row["stop"] == "technical" else "commercial"
        ready = arrival + aircraft_turnaround.minutes(turn_config, frame["type"], profile) * 60
        if detail["inventory"] and frame["ownership"] == "owned":
            residual = fuel["block"] - round(fuel["trip"] + fuel["taxi"])
        frame = otto.positioning.project_airframe(con, frame, mission["destination"]["icao"], airborne, arrival, context)
        if index + 1 < len(plan["sectors"]) and frame["status"] != "Available":
            raise ValueError(f"The assigned aircraft would need maintenance at {row['destination']} before continuing.")
    if cautions:
        token = sha256(otto.encode([plan, booking["asset_id"], actor, cautions]).encode()).hexdigest()
        if options.get("duty_ack") != token:
            zones = list({zone["id"]: zone for sector in cautions.values() for zone in sector}.values())
            error = otto.otto_planning.AirspaceError(
                dict(level="caution", zones=zones, text="Review caution areas on later sectors of this duty."), token)
            error.duty = True
            raise error
        options["caution"] = cautions
    return duty


def turnaround_projection(con, context, plan, detail, now):
    code = detail["booking"]["aircraft"]
    config = aircraft_turnaround.policy(con, context["FLEET"])
    result = []
    out = max(now, detail["schedule"]["out"] or now)
    duty = detail.get("duty_preview")
    for index, sector in enumerate(plan["sectors"]):
        block = duty[index]["block"] if duty else detail["report"]["block_min"] if not index else sector["block"]
        arrival = out + block * 60
        profile = "technical" if sector["stop"] == "technical" else "commercial"
        minimum = aircraft_turnaround.minutes(config, code, profile)
        after = plan["sectors"][index + 1] if index + 1 < len(plan["sectors"]) else None
        ground = after["ground"] if after else None
        earliest = None
        delay = None
        if after:
            earliest = next_departure(after, arrival, arrival + minimum * 60)
            scheduled = after["dep"] or arrival + (ground or 0) * 60
            delay = max(0, earliest - scheduled)
            out = earliest
        result.append(dict(flight=sector["namespace"] + str(sector["number"]), arrival=arrival, ground=ground,
                           minimum=minimum, next_departure=earliest, delay_minutes=round(delay / 60, 1) if delay is not None else None))
    return result


def review(con, context, body, actor, now):
    plan, reg, options = opening(con, context, body, now)
    detail = prepare(con, context, plan, 0, reg, options, actor, now)
    binding = [plan["version"], reg, options, detail["review"]]
    if plan.get("legacy_source"):
        detail["duty_preview"] = legacy_duty(con, context, plan, options, detail, actor, now)
        binding += [plan, detail["duty_preview"]]
    token = sha256(otto.encode(binding).encode()).hexdigest()
    return plan, options, detail, token


def dispatch(con, context, body, actor, now, *, prepared=None, queued=None):
    if body.get("confirmed") is not True:
        raise ValueError("Explicitly confirm dispatch of this rotation.")
    key = otto.bounded_text(body.get("request_key"), "request key", 80)
    existing = con.execute("SELECT instance FROM otto_rotation_dispatch WHERE actor=? AND request_key=?", (actor, key)).fetchone()
    if existing:
        if existing["instance"] != body.get("rotation"):
            raise ValueError("This request key already authorized a different rotation.")
        return existing["instance"]
    config = otto.policy(con)
    if not config["enabled"]:
        raise ValueError("Otto is disabled in Feature Management.")
    if otto.commitment_count(con) >= config["maximum"]:
        raise ValueError("The configured Otto commitment limit has been reached.")
    plan, options, detail, token = prepared if prepared is not None else review(con, context, body, actor, now)
    if token != body.get("review"):
        raise ValueError("The rotation release changed. Refresh and review current freight and planning.")
    for field in ("zone_ack", "duty_ack", "first_plan", "first_plan_token"):
        options.pop(field, None)
    if queued:
        detail["queue"] = queued
    flight_id = launch(con, plan, 0, detail, actor, now)
    con.execute("""INSERT INTO otto_rotation_dispatch(instance,actor,request_key,options,sector,flight,status,updated)
        VALUES(?,?,?,?,0,?,'flight',?)""", (plan["id"], actor, key, otto.encode(options), flight_id, now))
    return plan["id"]


def next_departure(sector, arrival, turnaround_ready):
    return max(arrival + sector["turn"] * 60, sector["dep"] or 0, turnaround_ready)


def turnaround_completed_now(con, flight_id, now):
    row = con.execute("""SELECT i.plan,j.sector,j.instance,f.arrived_at,t.ready_at FROM
        soc_rotation_automated_execution e JOIN otto_rotation_dispatch j ON j.instance=e.instance
        JOIN soc_rotation_instance i ON i.id=e.instance JOIN otto_flights f ON f.id=e.operation
        JOIN aircraft_turnarounds t ON t.flight_id=f.id
        WHERE e.operation=? AND j.status='ground' AND j.sector=e.sector+1""", (flight_id,)).fetchone()
    if row:
        sector = json.loads(row["plan"])["sectors"][row["sector"]]
        con.execute("UPDATE otto_rotation_dispatch SET next_at=?,updated=? WHERE instance=?",
                    (next_departure(sector, row["arrived_at"], row["ready_at"]), now, row["instance"]))


def completed(con, flight, arrival, booking, turnaround_ready):
    rotation = booking["mission"]["soc_rotation"]
    identity, step = rotation["id"], rotation["index"]
    rotations.settle(con, identity, step, flight["id"], "completed", arrival,
                     payload=flight["payload_lbs"], automated_operation=flight["id"])
    plan = json.loads(rotations.instance(con, identity)["plan"])
    if step+1 == len(plan["sectors"]):
        con.execute("""UPDATE otto_rotation_dispatch SET status='completed',flight=NULL,next_at=NULL,updated=?
            WHERE instance=? AND flight=?""", (arrival, identity, flight["id"]))
    else:
        sector = plan["sectors"][step+1]
        ready = next_departure(sector, arrival, turnaround_ready)
        con.execute("""UPDATE otto_rotation_dispatch SET status='ground',sector=?,flight=NULL,next_at=?,updated=?
            WHERE instance=? AND flight=?""", (step+1, ready, arrival, identity, flight["id"]))


def due(con, now, *, queued=False):
    condition = ""
    if queued:
        if not otto.policy(con)["enabled"] or otto_queue.sealed(con) or otto_queue.pending(con) >= otto_queue.limits()["queue"]:
            return None
        condition = """AND NOT EXISTS(SELECT 1 FROM otto_dispatch_queue q
            WHERE q.kind='continuation' AND q.occurrence=json_array('continuation',j.instance,j.sector))"""
    else:
        # A mode change with an undrained queue never bypasses its release ownership.
        condition = """AND NOT EXISTS(SELECT 1 FROM otto_dispatch_queue q
            WHERE q.kind='continuation' AND q.occurrence=json_array('continuation',j.instance,j.sector)
            AND q.state IN ('queued','planning','ready','committing','retry'))"""
    if otto.commitment_count(con) >= otto.policy(con)["maximum"]:
        return None
    return con.execute(f"""SELECT * FROM otto_rotation_dispatch j WHERE status='ground' AND next_at<=?
        {condition} ORDER BY next_at,instance LIMIT 1""", (now,)).fetchone()


def continuation_plan(con, job, context, now):
    current = rotations.instance(con, job["instance"])
    plan = json.loads(current["plan"])
    tail = con.execute("SELECT reg FROM airframes WHERE asset_id=?", (current["asset"],)).fetchone()
    if not tail:
        raise ValueError("The assigned tail is missing. Reconcile the aircraft before continuing.")
    detail = prepare(con, context, plan, job["sector"], tail["reg"], json.loads(job["options"]), job["actor"], now)
    return plan, detail


def release_continuation(con, job, plan, detail, now):
    flight = launch(con, plan, job["sector"], detail, job["actor"], now)
    con.execute("""UPDATE otto_rotation_dispatch SET status='flight',issue=NULL,caution=NULL,flight=?,next_at=NULL,updated=?
        WHERE instance=?""", (flight, now, job["instance"]))
    return flight


def hold_continuation(con, job, issue, caution, now):
    con.execute("""UPDATE otto_rotation_dispatch SET status='hold',issue=?,caution=?,next_at=NULL,updated=?
        WHERE instance=? AND sector=? AND status='ground'""",
        (issue, otto.encode(caution) if caution and caution.get("level") == "caution" else None,
         now, job["instance"], job["sector"]))


def continue_sector(con, job, context, now, logger):
    con.execute("SAVEPOINT otto_rotation_sector")
    try:
        policy = otto.policy(con)
        if not policy["enabled"]:
            raise ValueError("Otto is disabled in Feature Management.")
        if con.execute(f"SELECT COUNT(*) FROM otto_flights WHERE {otto.ACTIVE}").fetchone()[0] >= policy["maximum"]:
            raise ValueError("The current Otto concurrent flight limit is reached. Resume when a slot is clear.")
        plan, detail = continuation_plan(con, job, context, now)
        release_continuation(con, job, plan, detail, now)
    except (ValueError, RuntimeError, KeyError, TypeError) as error:
        con.execute("ROLLBACK TO otto_rotation_sector")
        issue = str(error) if isinstance(error, ValueError) else "Release reconciliation failed. Review server logs."
        if not isinstance(error, ValueError):
            logger.exception("Otto could not prepare rotation %s sector %s", job["instance"], job["sector"])
        caution = getattr(error, "assessment", None)
        hold_continuation(con, job, issue, caution, now)
    finally:
        con.execute("RELEASE otto_rotation_sector")


def recover(con, job, actor, body, now):
    reason = otto.bounded_text(body.get("reason"), "reason", 240)
    action = body.get("action")
    if body.get("confirmed") is not True or action not in ("retry", "cancel"):
        raise ValueError("Explicitly confirm resuming or interrupting this rotation.")
    if job["flight"]:
        row = con.execute("SELECT * FROM otto_flights WHERE id=?", (job["flight"],)).fetchone()
        otto.recover(con, row, actor, body, now)
    elif job["status"] in ("hold", "ground"):
        if action == "retry":
            if job["status"] != "hold":
                raise ValueError("The minimum ground stop or scheduled departure time still applies.")
            options = json.loads(job["options"])
            if body.get("planning_method"):
                plan = json.loads(rotations.instance(con, job["instance"])["plan"])
                options.update(planning({**options, "planning_method":body["planning_method"],
                                         "preferred_routes":{key: value for key,value in options["preferred_routes"].items()
                                                             if int(key) < job["sector"]}}, plan))
            if job["caution"]:
                options.setdefault("caution", {})[str(job["sector"])] = json.loads(job["caution"])["zones"]
            con.execute("""UPDATE otto_rotation_dispatch SET options=?,status='ground',issue=NULL,caution=NULL,
                next_at=?,updated=? WHERE instance=?""", (otto.encode(options), now, now, job["instance"]))
            if otto_queue.enabled():
                otto_queue.reset_continuation(con, job["instance"], job["sector"], now)
        else:
            otto_queue.cancel_continuation(con, job["instance"], job["sector"], actor, now, reason)
            interrupt(con, job["instance"], now)
        otto.audit(con, None, actor, "rotation_"+action, now, now, {"rotation": job["instance"], "reason": reason, "planning_method":body.get("planning_method")})
    else:
        raise ValueError("The rotation is already closed.")


def interrupt(con, identity, now):
    rotations.interrupt(con, identity, now)
    con.execute("""UPDATE otto_rotation_dispatch SET status='interrupted',flight=NULL,next_at=NULL,updated=?
        WHERE instance=?""", (now, identity))


def register(app, context, access, clock):
    db = context["db"]

    @app.route("/api/staff/otto/rotations", methods=["GET", "POST"])
    def staff_otto_rotations():
        with closing(db()) as con, con:
            actor, grants = access(con, OTTO_DISPATCH) if request.method == "POST" else access(con)
            if not actor:
                return jsonify(error="An authorized Staff browser session is required."), 403
            now = clock()
            try:
                if request.method == "GET":
                    money = OTTO_DISPATCH in grants
                    jobs = []
                    for row in con.execute("""SELECT j.instance,j.status,j.sector,j.next_at,j.issue,j.caution,
                        i.plan,a.reg,f.status AS flight_status,f.issue AS flight_issue,f.out_at,f.id AS flight_id,
                        json_extract(f.detail,'$.payload_reconciliation') AS reconciliation,
                        COALESCE(json_extract(f.detail,'$.nav_plan.method'),f.planning_method) AS planning_method
                        FROM otto_rotation_dispatch j JOIN soc_rotation_instance i ON i.id=j.instance
                        LEFT JOIN airframes a ON a.asset_id=i.asset LEFT JOIN otto_flights f ON f.id=j.flight
                        ORDER BY (j.status IN ('completed','interrupted')),j.updated DESC LIMIT 100"""):
                        item = dict(row, plan=json.loads(row["plan"]),
                                    reconciliation=json.loads(row["reconciliation"] or "null"))
                        jobs.append(item)
                    jobs_by_id = {item["instance"]: item for item in jobs}
                    for item in jobs:
                        item["sector_flights"] = []
                        if money and item["status"] in ("completed", "interrupted"):
                            item["results"] = dict(sectors=0, revenue=0, cost=0)
                    for sector in con.execute("""SELECT e.instance,e.sector,f.id,f.status,f.revenue,f.cost,f.arrived_at,t.minutes AS turnaround_minutes
                        FROM json_each(?) j JOIN soc_rotation_automated_execution e ON e.instance=j.value
                        JOIN otto_flights f ON f.id=e.operation
                        LEFT JOIN aircraft_turnarounds t ON t.flight_id=f.id ORDER BY e.instance,e.sector""",
                        (otto.encode(list(jobs_by_id)),)):
                        job = jobs_by_id[sector["instance"]]
                        job["sector_flights"].append({key: sector[key] for key in ("sector", "id", "status", "arrived_at", "turnaround_minutes")})
                        if totals := job.get("results"):
                            totals["sectors"] += 1
                            totals["revenue"] += sector["revenue"] or 0
                            totals["cost"] += sector["cost"] or 0
                    fleet = context["schedule_fleet"]()
                    day = rotations.store.today(now)
                    mode = schedule_operations.mode(con)["mode"]
                    offers, blocked = [], []
                    if money:
                        if mode == "legacy":
                            offers, blocked = legacy.opportunities(con, context, now)
                            for plan in offers:
                                plan["tails"] = []
                                mission = legacy.sector_mission(context, plan, 0, plan["aircraft"])
                                for tail in con.execute("SELECT reg,type FROM airframes WHERE status='Available' AND location=? ORDER BY reg",
                                                        (plan["routing"][0],)):
                                    if tail["type"] in plan["aircraft"]:
                                        try:
                                            otto.aircraft(con, mission, tail["reg"], context, context["settings"](), now)
                                            plan["tails"].append(dict(tail))
                                        except ValueError:
                                            continue
                        else:
                            offers = [plan for plan in rotations.opportunities(con, day, day+6*rotations.cal.DAY, fleet,
                                      context["rotation_equipment"](fleet)) if not plan["instance_status"]]
                    return jsonify(rotations=jobs, opportunities=offers, blocked=blocked, mode=mode,
                                   cargo_enabled=cargo_orders.enabled(context["settings"]()),
                                   can_dispatch=money and bool(otto.policy(con)["enabled"]))
                body = request.get_json(silent=True)
                if not isinstance(body, dict):
                    raise ValueError("Submit rotation dispatch details.")
                if otto_queue.enabled() and body.get("action") != "review":
                    con.execute("PRAGMA busy_timeout=1500")
                con.execute("BEGIN IMMEDIATE" if body.get("action") != "review" else "BEGIN")
                actor, _ = access(con, OTTO_DISPATCH)
                if not actor:
                    return jsonify(error="Otto dispatch permission and confirmation are required."), 403
                if body.get("action") == "review":
                    plan, _, detail, token = review(con, context, body, actor, now)
                    return jsonify(plan=plan, review=token, release=otto.release_view(con, detail), duty=detail.get("duty_preview"),
                                   turnaround=turnaround_projection(con, context, plan, detail, now))
                if body.get("action") == "dispatch":
                    if otto_queue.enabled():
                        return otto_queue.acknowledgment(otto_queue.enqueue(con, "rotation", body, actor, now))
                    if otto_queue.pending(con):
                        raise ValueError("Drain the Otto queue before switching to inline dispatch.")
                    return jsonify(instance=dispatch(con, context, body, actor, now))
                job = con.execute("SELECT * FROM otto_rotation_dispatch WHERE instance=?", (body.get("rotation"),)).fetchone()
                if not job:
                    raise ValueError("Choose an authorized Otto rotation instance.")
                recover(con, job, actor, body, now)
                return jsonify(instance=job["instance"])
            except otto.otto_planning.AirspaceError as error:
                con.rollback()
                field = "duty_ack" if getattr(error, "duty", False) else "zone_ack"
                return jsonify(error=str(error), assessment=error.assessment, **{field: error.confirmation}), 409
            except (ValueError, sqlite3.IntegrityError) as error:
                con.rollback()
                return jsonify(error=str(error) if isinstance(error, ValueError) else
                               "This operation changed while it was being reserved. Refresh and try again."), 409
            except sqlite3.OperationalError as error:
                if not otto_queue.enabled() or not otto_queue.busy(error):
                    raise
                return jsonify(error="Otto queue is temporarily busy. Resubmit this request."), 503
