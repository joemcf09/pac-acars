"""Staff-directed scheduled cargo flights, using one durable execution path."""

from contextlib import closing
import json
import math
import sqlite3
import time
from datetime import datetime, timezone
from hashlib import sha256
from types import SimpleNamespace
from uuid import uuid4

from flask import jsonify, request, session

import acmi_fleet
import aircraft_fuel
import auth
import cargo_network
import company
import economics
from otto_state import ACTIVE
import schedule_operations as dated
import staff_roles
import va
import volume

VIEW = "operations.otto.view"
DISPATCH = "operations.otto.dispatch"
BATCH = 24
MAX_ATTEMPTS = 6


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def policy(con):
    return dict(con.execute("SELECT enabled,maximum,revision FROM otto_policy WHERE id=1").fetchone())


def audit(con, flight_id, actor, event, occurred, processed, detail=None):
    con.execute("""INSERT INTO otto_audit(flight_id,actor,event,occurred_at,processed_at,detail)
        VALUES (?,?,?,?,?,?)""", (flight_id, actor, event, occurred, processed, encode(detail or {})))


def bounded_text(value, label, limit):
    if not isinstance(value, str) or not value.strip() or len(value) > limit or not value.isprintable():
        raise ValueError(f"Enter a valid {label}.")
    return value.strip()


def legacy_time(value, now):
    if value is None or value == "":
        return None
    try:
        if not isinstance(value, str):
            raise ValueError()
        departure = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if departure.utcoffset() != timezone.utc.utcoffset(departure):
            raise ValueError()
        timestamp = departure.timestamp()
    except (ValueError, OverflowError, OSError) as exc:
        raise ValueError("Enter the planned departure as a UTC date and time.") from exc
    if timestamp < now:
        raise ValueError("Choose immediate departure or a future UTC departure.")
    return timestamp


def source(con, body, context, now, rules):
    network = dated.mode(con)["mode"]
    if body.get("network") != network:
        raise ValueError("The scheduled booking mode changed. Refresh the dispatch.")
    source_id = bounded_text(body.get("source_id"), "schedule identifier", 128)
    if network == "legacy":
        mission = context["ROUTES"].get(source_id)
        if not dated.ordinary_route(mission):
            raise ValueError("Choose an existing ordinary scheduled route.")
        dated.require_mode(con, mission, mission)
        if con.execute("""SELECT 1 FROM bookings WHERE CASE WHEN json_valid(data)
            THEN json_extract(data,'$.mission.id')=? AND json_extract(data,'$.mission.category')='Scheduled'
            END LIMIT 1""", (source_id,)).fetchone():
            raise ValueError("A human booking holds this scheduled service.")
        planned = legacy_time(body.get("departure"), now)
        return network, source_id, mission, planned, None, source_id
    if body.get("departure") not in (None, ""):
        raise ValueError("Dated SOC releases use the published departure time.")
    row = dated.find(con, source_id, now, dated.policy(rules))
    if not row or row["contract_id"]:
        raise ValueError("Choose an eligible, unclaimed ordinary SOC departure.")
    mission = context["dated_mission"](row, context["schedule_fleet"](), demand_context=None)
    if not mission or not dated.active_types(row, context["schedule_fleet"]()):
        raise ValueError("This published sector has no eligible aircraft types.")
    return network, source_id, mission, row["dep"], row["arr"], mission["soc"]["number"]


def aircraft(con, mission, registration, context, rules, now):
    fleet = context["FLEET"]
    frame = con.execute("SELECT * FROM airframes WHERE reg=?", (registration,)).fetchone()
    if (not frame or not frame["asset_id"] or frame["location"] != mission["origin"]["icao"]
            or frame["status"] != "Available"):
        raise ValueError("Choose an available company aircraft at the departure airport.")
    code = frame["type"]
    if code not in mission["aircraft"] or code not in fleet or fleet[code].get("retired"):
        raise ValueError("The aircraft type is ineligible for this scheduled service.")
    problem = va.booking_airframe_problem(dict(frame), mission, code, registration, rules)
    if problem:
        raise ValueError(problem)
    if (va.airframe_has_booking(con, registration)
            or acmi_fleet.committed(con, frame["asset_id"])
            or va.blocking_airframe_writeup(con, frame["asset_id"], now)):
        raise ValueError("The aircraft has a protected assignment or maintenance restriction.")
    return frame


def options(con, mission, context, now):
    return cargo_network.transfer_options(con, mission["origin"]["icao"], mission["destination"]["icao"],
                                          context["ROUTES"].values(), now=now)


def prepare(con, body, context, now):
    rules = context["settings"]()
    network, source_id, mission, planned, scheduled_in, number = source(con, body, context, now, rules)
    reg = bounded_text(body.get("registration"), "aircraft registration", 24).upper()
    frame = aircraft(con, mission, reg, context, rules, now)
    code = frame["type"]
    fleet = context["FLEET"]
    selected = cargo_network.selected_transfers(
        con, body.get("cargo_ids"), mission["origin"]["icao"], mission["destination"]["icao"], context["ROUTES"].values())
    if not selected:
        raise ValueError("Select at least one existing freight shipment.")
    versions = []
    for item in selected:
        stored = con.execute("SELECT booking_key,updated_at,handling,security_status FROM cargo_shipments WHERE id=?",
                             (item["id"],)).fetchone()
        if stored["booking_key"].startswith("INTERLINE:") or item["data"].get("interline"):
            raise ValueError(f"AWB {item['awb']} requires an interline custody workflow.")
        if stored["security_status"] and stored["security_status"] not in ("SPX", "SCO", "SHR"):
            raise ValueError(f"AWB {item['awb']} needs a supported cargo security status.")
        versions.append((item["id"], stored["updated_at"], stored["handling"], item["gross_weight_lbs"]))
    if context["flight_zone"](mission):
        raise ValueError("This flight needs an airspace review through the human dispatch workflow.")

    frame_profile = fleet[code]
    ownership = frame["ownership"]
    wet_lease = ownership == "wet_lease"
    mission = context["fit_mission"](mission, code, rules=rules, wet_lease=wet_lease)
    plan = context["plan_estimate"](mission, code)
    distance = plan["distance"]
    if frame_profile.get("range_nm") and distance > frame_profile["range_nm"]:
        raise ValueError("This route exceeds the fleet planning range for the selected aircraft.")
    fuel = plan["fuel"]
    capacity = frame_profile.get("usable_fuel_lbs")
    if type(capacity) not in (int, float) or not 0 < fuel["block"] <= capacity:
        raise ValueError("Verified fuel capacity is missing or the planned block fuel exceeds it.")
    block_min = mission.get("target_block_min") if network == "soc" else fuel["est_block_min"]
    if not block_min or block_min <= 25:
        raise ValueError("The scheduled block time cannot accommodate the PAC taxi and airborne estimate.")
    flight_min = max(1, block_min - 25)
    payload = sum(item["gross_weight_lbs"] for item in selected)
    if not math.isfinite(payload) or payload <= 0:
        raise ValueError("The selected cargo has an invalid payload.")
    fuel_inputs = dict(block_fuel_lbs=fuel["block"], taxi_fuel_lbs=fuel["taxi"], trip_fuel_lbs=fuel["trip"])
    empty_mission = dict(mission, payload_lbs=0)
    empty_mission.pop("volume_cap", None)
    room = context["transfer_room"](empty_mission, code, fuel_inputs, pilot_id="")
    if payload > room:
        raise ValueError(f"Selected freight exceeds the {room:,} lb payload limit with planned fuel.")
    booking = dict(mission=empty_mission, aircraft=code, airframe=reg, asset_id=frame["asset_id"],
                   flight_number=number, requested_at=now, ofp=None,
                   manifest_seed=f"OTTO:{network}:{source_id}:{reg}:{','.join(x['id'] for x in selected)}")
    booking["dispatch"] = context["build_dispatch_with_transfers"](
        booking, selected, room_lbs=room, captain={"name": "Otto", "rank": "System operator"})
    manifest = booking["dispatch"]
    if (len(manifest["shipments"]) != len(selected) or manifest["totals"]["weight_lbs"] != payload
            or any(not s.get("transfer") for s in manifest["shipments"])):
        raise ValueError("The loadsheet does not match the exact selected freight.")
    usable = volume.effective_capacity_m3(frame_profile)
    if volume.enabled(rules) and usable:
        _, occupied = volume.consignment(manifest)
        if occupied > usable + .01:
            raise ValueError("Selected freight exceeds the usable cargo volume.")
    booking["mission"] = mission
    booking["operating_terms"] = economics.operating_terms(frame_profile, ownership)
    quote_rules = context["economic_rules"](rules)
    booking.update(economics.booking_freight_terms(mission, code, fleet, quote_rules, distance, wet_lease=wet_lease))
    burn = round(fuel["trip"] + fuel["taxi"])
    report = dict(dep=mission["origin"]["icao"], arr=mission["destination"]["icao"], status="Delivered",
                  block_min=block_min, flight_min=flight_min, fuel_used_lbs=burn, payload_lbs=payload)
    estimate = economics.flight_economics(report, booking, fleet, quote_rules, distance)
    # The financial calculation and model inputs are retained with the release. The fuel inventory
    # settlement reuses its human-flight service at arrival with the modeled OUT/IN observation.
    inventory = rules.get(aircraft_fuel.ACCOUNTING_SETTING) is True
    fob, _ = aircraft_fuel.retained_inventory(con, frame, report["dep"], capacity, now)
    if fob is not None and fob > fuel["block"]:
        raise ValueError("Existing fuel exceeds planned ramp fuel. Resolve the fuel load before releasing.")
    detail = dict(booking=booking, report=report, estimates=estimate, fuel=fuel, inventory=inventory,
                  capacity=capacity, schedule={"network": network, "id": source_id, "out": planned, "in": scheduled_in},
                  distance_nm=distance, room_lbs=room, cargo=versions, asset_update=frame["updated"],
                  fuel_update=frame["fuel_updated_at"])
    # Ignore uncommitted preview timestamps while binding review to planning and source versions.
    review = {**detail, "booking": {key: value for key, value in booking.items()
                                    if key not in ("requested_at", "dispatch")}}
    review["positions"] = manifest["positions"]
    detail["review"] = sha256(encode(review).encode()).hexdigest()
    return detail


def projection(detail):
    booking = detail["booking"]
    estimate = detail["estimates"]
    return dict(review=detail["review"], schedule=detail["schedule"], payload_lbs=detail["report"]["payload_lbs"],
                aircraft=booking["aircraft"], flight_number=booking["flight_number"],
                origin=detail["report"]["dep"], destination=detail["report"]["arr"],
                block_min=detail["report"]["block_min"], room_lbs=detail["room_lbs"], fuel=detail["fuel"],
                revenue=estimate["revenue"], cost=estimate["total_cost"], profit=estimate["profit"],
                shipments=[{key: s.get(key) for key in ("awb", "shipment_id", "contents", "weight_lbs", "destination")}
                           for s in booking["dispatch"]["shipments"]])


def commit(con, body, actor, context, now):
    config = policy(con)
    requested = bounded_text(body.get("request_key"), "dispatch request identifier", 80)
    found = con.execute("SELECT id,detail FROM otto_flights WHERE actor=? AND request_key=?",
                        (actor, requested)).fetchone()
    if found:
        if json.loads(found["detail"])["review"] != body.get("review"):
            raise ValueError("This request identifier was used for a different dispatch.")
        return found["id"]
    if not config["enabled"]:
        raise ValueError("Otto is disabled in Feature Management.")
    count = con.execute(f"SELECT COUNT(*) FROM otto_flights WHERE {ACTIVE}").fetchone()[0]
    if count >= config["maximum"]:
        raise ValueError("The configured Otto commitment limit has been reached.")
    detail = prepare(con, body, context, now)
    if detail["review"] != body.get("review"):
        raise ValueError("The dispatch changed. Refresh and review the current release.")
    booking, report, schedule = detail["booking"], detail["report"], detail["schedule"]
    flight_id = uuid4().hex
    out = max(now, schedule["out"] or now)
    arrive = out + report["block_min"] * 60
    if not va.claim_airframe(con, booking["airframe"], booking["aircraft"], report["dep"]):
        raise ValueError("The aircraft was reserved by another operation.")
    cargo_network.register_booking(con, booking, None, owner_key="OTTO:" + flight_id, now=now)
    con.execute("""INSERT INTO otto_flights(id,actor,request_key,network,source_id,flight_number,asset_id,
        registration,aircraft,dep,arr,committed_at,out_at,in_at,block_min,flight_min,distance_nm,payload_lbs,
        fuel_used_lbs,status,next_at,detail) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'Committed',?,?)""",
        (flight_id, actor, requested, schedule["network"], schedule["id"], booking["flight_number"], booking["asset_id"],
         booking["airframe"], booking["aircraft"], report["dep"], report["arr"], now, out, arrive, report["block_min"],
         report["flight_min"], detail["distance_nm"], report["payload_lbs"], report["fuel_used_lbs"], out, encode(detail)))
    audit(con, flight_id, actor, "committed", now, now, {"limit": config["maximum"]})
    return flight_id


def owned_tail(con, row):
    frame = con.execute("SELECT * FROM airframes WHERE asset_id=?", (row["asset_id"],)).fetchone()
    if (not frame or frame["status"] != "Booked" or frame["location"] != row["dep"]
            or frame["type"] != row["aircraft"] or va.airframe_has_human_booking(con, frame["reg"])):
        raise ValueError("The committed aircraft requires reconciliation.")
    return frame


def transition(con, row, now):
    flight_id = row["id"]
    if row["status"] == "Committed":
        frame = owned_tail(con, row)
        if va.blocking_airframe_writeup(con, frame["asset_id"], now):
            raise ValueError("The committed aircraft has a blocking maintenance write-up.")
        con.execute("""UPDATE otto_flights SET status='Enroute',departed_at=?,next_at=in_at,
                       issue=NULL,attempts=0 WHERE id=?""", (row["out_at"], flight_id))
        audit(con, flight_id, None, "departed", row["out_at"], now)
        return
    if row["status"] == "Enroute":
        con.execute("""UPDATE otto_flights SET status='Settling',arrived_at=?,next_at=in_at,
                       issue=NULL,attempts=0 WHERE id=?""", (row["in_at"], flight_id))
        audit(con, flight_id, None, "arrived", row["in_at"], now)
        return

    frame = owned_tail(con, row)
    detail = json.loads(row["detail"])
    booking, report = detail["booking"], detail["report"]
    report["economics"] = detail["estimates"]
    rec = SimpleNamespace(booking=booking, oooi={"out": row["out_at"], "in": row["in_at"]},
                          fuel={"out": detail["fuel"]["block"], "in": detail["fuel"]["block"] - row["fuel_used_lbs"]})
    value = aircraft_fuel.settlement(con, frame, booking, report, rec, detail["capacity"], detail["inventory"], now)
    actual = economics.with_inventory_fuel(report["economics"], value) if value else report["economics"]
    report["economics"] = actual
    shipment_key = "OTTO:" + flight_id
    cargo_network.record_arrival(con, booking, booking["dispatch"]["shipments"], report,
                                 shipment_key, shipment_key + ":arrival", row["in_at"])
    arrival_status = "Maintenance" if va.blocking_airframe_writeup(con, frame["asset_id"], now) else "Available"
    va.apply_airframe_movement(con, frame, row["arr"], row["flight_min"], row["flight_number"], row["in_at"],
                               arrival_status=arrival_status, system_flight_id=flight_id, otto_fuel=(report, rec, now))
    con.execute("""UPDATE otto_flights SET status='Completed',next_at=NULL,completed_at=?,revenue=?,cost=?,
                   settlement=?,issue=NULL,attempts=0 WHERE id=?""",
                (row["in_at"], actual["revenue"], actual["total_cost"], encode(actual), flight_id))
    audit(con, flight_id, None, "completed", row["in_at"], now)


def advance(db, logger, clock=time.time, limit=BATCH):
    """Process bounded, ordered due transitions. Arrival effects and their completion marker are atomic."""
    started = time.monotonic()
    processed = failures = 0
    try:
        for _ in range(limit):
            now = clock()
            with closing(db()) as con, con:
                # Read-only on idle and feature-off databases. Re-read after taking the write lock.
                if not con.execute(f"""SELECT 1 FROM otto_flights WHERE {ACTIVE}
                    AND next_at<=? LIMIT 1""", (now,)).fetchone():
                    break
                con.execute("PRAGMA busy_timeout=500")
                con.execute("BEGIN IMMEDIATE")
                row = con.execute(f"""SELECT * FROM otto_flights WHERE {ACTIVE}
                    AND next_at<=? ORDER BY next_at,id LIMIT 1""", (now,)).fetchone()
                if not row:
                    break
                con.execute("SAVEPOINT otto_transition")
                try:
                    transition(con, row, now)
                except (ValueError, RuntimeError, KeyError, TypeError, sqlite3.Error) as exc:
                    con.execute("ROLLBACK TO otto_transition")
                    attempts = row["attempts"] + 1
                    next_at = now + min(900, 15 * 2 ** attempts) if attempts < MAX_ATTEMPTS else None
                    issue = str(exc) if isinstance(exc, ValueError) else "Database settlement failed. Review server logs."
                    con.execute("UPDATE otto_flights SET attempts=?,issue=?,next_at=? WHERE id=?",
                                (attempts, issue, next_at, row["id"]))
                    audit(con, row["id"], None, "retry_required", now, now, {"issue": issue, "attempt": attempts})
                    logger.warning("Otto transition %s interrupted (%s)", row["id"], type(exc).__name__)
                    failures += 1
                else:
                    processed += 1
                con.execute("RELEASE otto_transition")
    except sqlite3.Error as exc:
        logger.warning("Otto due processing interrupted (%s)", type(exc).__name__)
    if processed or failures:
        logger.info("Otto transitions=%d failures=%d duration_ms=%d",
                    processed, failures, (time.monotonic() - started) * 1000)
    return processed, failures


def recover(con, row, actor, body, now):
    reason = bounded_text(body.get("reason"), "reason", 240)
    if body.get("action") == "retry" and row["issue"] and row["status"] in ("Committed", "Enroute", "Settling"):
        con.execute("UPDATE otto_flights SET next_at=?,attempts=0 WHERE id=?", (now, row["id"]))
        audit(con, row["id"], actor, "retry_requested", now, now, {"reason": reason})
        return
    if body.get("action") != "cancel" or row["status"] != "Committed" or now >= row["out_at"]:
        raise ValueError("This release cannot be cancelled or retried in its current phase.")
    frame = owned_tail(con, row)
    booking = json.loads(row["detail"])["booking"]
    released = cargo_network.release_booking(con, booking, None, actor=actor,
                                              owner_key="OTTO:" + row["id"], now=now)
    if set(released) != set(booking["cargo_transfer_ids"]):
        raise ValueError("The cargo commitment needs reconciliation before cancellation can finish.")
    con.execute("UPDATE otto_flights SET status='Cancelled',next_at=NULL,issue=NULL WHERE id=?", (row["id"],))
    va.release_airframe(con, frame["reg"])
    audit(con, row["id"], actor, "cancelled", now, now, {"reason": reason})


def schedules_for(con, context, network, query, now):
    if network == "legacy":
        return [
            dict(id=route["id"], flight=route["id"], dep=route["origin"]["icao"], arr=route["destination"]["icao"])
            for route in sorted(context["ROUTES"].values(), key=lambda r: r["id"])
            if dated.ordinary_route(route) and query in " ".join((route["id"], route["origin"]["icao"],
                                                               route["destination"]["icao"]))
        ][:60]
    rules = dated.policy(context["settings"]())
    rows = con.execute(dated.SELECT + f""" WHERE {dated.available_clause()}
        AND {dated.expiry_expression(rules)}>? AND s.dep<=?
        AND COALESCE(json_extract(r.terms,'$.contract_id'),'')=''
        AND (s.namespace || s.number || ' ' || s.origin || ' ' || s.destination) LIKE ?
        ORDER BY s.dep,s.id LIMIT 60""", (dated.PREFIX, now, rules.booking_limit(now), "%" + query + "%"))
    return [dict(id=row["id"], flight=f"{row['namespace']}{row['number']}", dep=row["origin"],
                 arr=row["destination"], out=row["dep"], scheduled_in=row["arr"], revision=row["rev"]) for row in rows]


def register(app, context, clock=None):
    db = context["db"]
    clock = clock or (lambda: time.time())

    def access(con, *, write=False, administrator=False):
        pilot = auth.session_pilot(con)
        actor = pilot["id"] if pilot else None
        observer = actor is not None and company.is_observer(con, actor)
        staff = bool(pilot and pilot["staff"])
        grants = company.grants_of(con, actor) if actor else ()
        dispatcher = not observer and (staff or DISPATCH in grants)
        can_admin = not observer and bool(staff or (actor and staff_roles.can_administer(con, actor)))
        allowed = can_admin if administrator else dispatcher if write else staff or observer or VIEW in grants
        if write:
            nonce = session.get("hoppie_csrf_scope")
            allowed = allowed and nonce and request.headers.get("X-Otto-Confirmation") == nonce
        if not allowed or not auth.same_origin_browser_request(app):
            app.logger.warning("Otto authorization denied for %s (%s)", actor or "anonymous", request.method)
            return None, False
        return actor, dispatcher

    @app.get("/api/staff/otto")
    def staff_otto():
        with closing(db()) as con:
            actor, dispatcher = access(con)
            if actor is None:
                return jsonify(error="Use an authorized Staff browser session."), 403
            network = dated.mode(con)["mode"]
            config = policy(con)
            count = con.execute(f"SELECT COUNT(*) FROM otto_flights WHERE {ACTIVE}").fetchone()[0]
            filters = {key: request.args.get(key, "").strip()[:24] for key in ("status", "dep", "arr", "aircraft")}
            terms, values = ["1=1"], []
            for key, value in filters.items():
                if not value:
                    continue
                if key == "aircraft":
                    terms.append("(aircraft=? OR registration=?)")
                    values.extend((value.upper(), value.upper()))
                else:
                    terms.append(f"{key}=?")
                    values.append(value if key == "status" else value.upper())
            listing = f"""SELECT id,actor,network,source_id,flight_number,registration,aircraft,dep,arr,
                out_at,in_at,status,departed_at,arrived_at,completed_at,issue,revenue,cost,payload_lbs
                FROM otto_flights WHERE {' AND '.join(terms)}"""
            order = " ORDER BY committed_at DESC,id LIMIT ?"
            rows = con.execute(listing + f" AND {ACTIVE}" + order, (*values, 100)).fetchall()
            if len(rows) < 100:
                rows += con.execute(listing + f" AND NOT ({ACTIVE})" + order, (*values, 100-len(rows))).fetchall()
            return jsonify(network=network, config=config, count=count, flights=[dict(row) for row in rows],
                           can_dispatch=dispatcher, now=clock(),
                           confirmation=auth.ensure_website_csrf_scope() if dispatcher else None)

    @app.get("/api/staff/otto/<flight_id>")
    def staff_otto_record(flight_id):
        with closing(db()) as con:
            actor, _ = access(con)
            if not actor:
                return jsonify(error="Use an authorized Staff browser session."), 403
            row = con.execute("SELECT * FROM otto_flights WHERE id=?", (flight_id,)).fetchone()
            if not row:
                return jsonify(error="The Otto flight was not found."), 404
            events = con.execute("""SELECT actor,event,occurred_at,processed_at,detail FROM otto_audit
                WHERE flight_id=? ORDER BY id DESC LIMIT 50""", (flight_id,)).fetchall()
            return jsonify(id=flight_id, status=row["status"], release=projection(json.loads(row["detail"])),
                           events=[dict(event) | {"detail": json.loads(event["detail"])} for event in events],
                           settlement=json.loads(row["settlement"]) if row["settlement"] else None)

    @app.get("/api/staff/otto/schedules")
    def staff_otto_schedules():
        with closing(db()) as con:
            actor, dispatcher = access(con)
            if not actor or not dispatcher:
                return jsonify(error="Otto dispatch permission is required."), 403
            if not policy(con)["enabled"]:
                return jsonify(error="Otto is disabled in Feature Management."), 409
            network = dated.mode(con)["mode"]
            query = request.args.get("q", "").strip().upper()[:40]
            return jsonify(network=network, schedules=schedules_for(con, context, network, query, clock()))

    @app.get("/api/staff/otto/options")
    def staff_otto_options():
        with closing(db()) as con:
            actor, dispatcher = access(con)
            if not actor or not dispatcher:
                return jsonify(error="Otto dispatch permission is required."), 403
            if not policy(con)["enabled"]:
                return jsonify(error="Otto is disabled in Feature Management."), 409
            now = clock()
            try:
                _, _, mission, out, arrive, flight = source(con, request.args, context, now, context["settings"]())
                frames = []
                for row in con.execute("SELECT reg FROM airframes WHERE location=? AND status='Available' ORDER BY reg",
                                       (mission["origin"]["icao"],)):
                    try:
                        frame = aircraft(con, mission, row["reg"], context, context["settings"](), now)
                    except ValueError:
                        continue
                    frames.append(dict(reg=frame["reg"], type=frame["type"], fuel=frame["fuel_onboard_lbs"]))
                freight = options(con, mission, context, now)
            except ValueError as exc:
                return jsonify(error=str(exc)), 409
            return jsonify(flight=flight, scheduled_out=out, scheduled_in=arrive, aircraft=frames,
                           cargo=[{key: item[key] for key in ("id", "awb", "destination", "commodity", "gross_weight_lbs", "truck")}
                                  for item in freight[:150] if not item["data"].get("interline")])

    @app.post("/api/staff/otto/dispatch")
    def staff_otto_dispatch():
        body = request.get_json(silent=True)
        if not isinstance(body, dict) or body.get("action") not in ("preview", "commit"):
            return jsonify(error="Choose preview or commit."), 400
        try:
            with closing(db()) as con, con:
                changing = body["action"] == "commit"
                con.execute("BEGIN IMMEDIATE" if changing else "BEGIN")
                actor, _ = access(con, write=True)
                if actor is None:
                    return jsonify(error="Otto dispatch permission and confirmation are required."), 403
                now = clock()
                if changing:
                    return jsonify(id=commit(con, body, actor, context, now))
                if not policy(con)["enabled"]:
                    raise ValueError("Otto is disabled in Feature Management.")
                return jsonify(projection(prepare(con, body, context, now)))
        except ValueError as exc:
            return jsonify(error=str(exc)), 409
        except sqlite3.IntegrityError:
            return jsonify(error="A competing commitment took a requested resource. Refresh the release."), 409

    @app.post("/api/staff/otto/<flight_id>/recovery")
    def staff_otto_recovery(flight_id):
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return jsonify(error="Supply an action and reason."), 400
        try:
            with closing(db()) as con, con:
                con.execute("BEGIN IMMEDIATE")
                actor, _ = access(con, write=True)
                if actor is None:
                    return jsonify(error="Otto recovery permission and confirmation are required."), 403
                row = con.execute("SELECT * FROM otto_flights WHERE id=?", (flight_id,)).fetchone()
                if row is None:
                    return jsonify(error="The Otto flight was not found."), 404
                recover(con, row, actor, body, clock())
            return jsonify(ok=True)
        except ValueError as exc:
            return jsonify(error=str(exc)), 409

    @app.route("/api/staff/otto-policy", methods=["GET", "POST"])
    def staff_otto_policy():
        changing = request.method == "POST"
        try:
            with closing(db()) as con, con:
                con.execute("BEGIN IMMEDIATE" if changing else "BEGIN")
                actor, _ = access(con, write=changing, administrator=True)
                if actor is None:
                    return jsonify(error="An authorized administrator must manage Otto policy."), 403
                current = policy(con)
                if changing:
                    body = request.get_json(silent=True)
                    if (not isinstance(body, dict) or type(body.get("enabled")) is not bool
                            or type(body.get("maximum")) is not int or not 1 <= body["maximum"] <= 100
                            or body.get("confirmed") is not True):
                        return jsonify(error="Confirm enablement and a commitment limit from 1 to 100."), 400
                    if body.get("revision") != current["revision"]:
                        raise ValueError("Otto policy changed. Reload and review the current policy.")
                    reason = bounded_text(body.get("reason"), "reason", 240)
                    if (body["enabled"], body["maximum"]) != (current["enabled"], current["maximum"]):
                        con.execute("UPDATE otto_policy SET enabled=?,maximum=?,revision=revision+1 WHERE id=1",
                                    (body["enabled"], body["maximum"]))
                        now = clock()
                        audit(con, None, actor, "policy", now, now,
                              {"previous": current, "current": policy(con), "reason": reason})
                return jsonify(**policy(con), confirmation=auth.ensure_website_csrf_scope())
        except ValueError as exc:
            return jsonify(error=str(exc)), 409
