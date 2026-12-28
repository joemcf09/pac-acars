"""Staff maintenance workspace API."""
from contextlib import closing
from functools import wraps
from hashlib import sha256
import json
import sqlite3
import time
from uuid import uuid4

from flask import jsonify, request, session

import auth
import company
import maintenance as mx
import maintenance_planning as planning
import staff_roles

ROOT = "/api/staff/mx"
VIEW = "fleet.mx.view"
PROGRAM = "fleet.mx.program"
REGISTRY = "fleet.mx.registry"
PLAN = "fleet.mx.plan"
WORK = "fleet.mx.work"
APPROVE = "fleet.mx.approve"
ADJUST = "fleet.mx.adjust"


def page_arg():
    try:
        return min(100000, max(1, int(request.args.get("page", 1))))
    except ValueError as exc:
        raise ValueError("Choose a valid page.") from exc


def frame_view(con, frame, now, *, forecast=True, expanded=None, program=None):
    program = mx.program(con, frame["type"]) if program is None else program
    checks = mx.progress(con, frame, now, forecast=forecast, selected=program)
    active_orders = con.execute("""SELECT id, check_code, state, ends FROM mx_orders
        WHERE asset_id=? AND state NOT IN ('completed','cancelled')""", (frame["asset_id"],)).fetchall()
    orders = {row["check_code"]: row for row in active_orders}
    for check in checks:
        if (order := orders.get(check["code"])) is not None:
            check["order"] = dict(order)
        if check["last_event"]:
            check["last_completed"] = con.execute("SELECT recorded FROM mx_events WHERE id=?", (check["last_event"],)).fetchone()[0]
    defects = [dict(row) for row in con.execute("""SELECT id,ata,description,severity,due,
        (severity='grounding' OR due<?) AS blocking FROM maint
        WHERE asset_id=? AND status='open' ORDER BY time""", (now, frame["asset_id"]))]
    blocking = any(defect["blocking"] for defect in defects)
    for defect in defects:
        del defect["blocking"]
    held = any(order["state"] in mx.OCCUPIED for order in active_orders)
    reasons = mx.restrictions(con, frame, now, expanded=expanded, checks=checks,
                              evidence=(blocking, mx.aog_open(con, frame), held))
    visits = [order["ends"] for order in orders.values() if order["state"] in mx.LIVE and order["ends"] is not None]
    return dict(asset_id=frame["asset_id"], reg=frame["reg"], type=frame["type"], location=frame["location"],
                status="Maintenance restricted" if reasons and frame["status"] == "Available" else frame["status"],
                physical_status=frame["status"], checks=checks, restrictions=reasons, defects=defects,
                hours=frame["hours"], cycles=frame["cycles"], program=program["name"], program_id=program["id"],
                program_revision=program["revision"],
                estimated_return=frame["heavy_until"] or (min(visits) if visits else None))


def preview(con, now):
    control = mx.control(con)
    impacts = []
    for frame in con.execute("SELECT * FROM airframes WHERE status NOT IN ('Stored','Retired','On order') ORDER BY reg"):
        old = mx.restrictions(con, frame, now, expanded=False, legacy_limits=("A", "C"))
        new = mx.restrictions(con, frame, now, expanded=True)
        added = [reason for reason in new if reason not in old]
        lost = [reason for reason in old if reason not in new]
        if new or lost:
            take = planning.commitments(con, dict(frame), now)
            impacts.append(dict(reg=frame["reg"], asset_id=frame["asset_id"], status=frame["status"],
                                current=old, projected=new, added=added, released=lost, commitments=take))
    revision = sha256(mx.encode([control, impacts]).encode()).hexdigest()
    return dict(enabled=bool(control["enabled"]), initialized=control["initialized"], revision=revision, aircraft=impacts,
                additional_restrictions=sum(bool(row["added"]) for row in impacts),
                newly_unavailable=sum(bool(row["added"]) and not row["current"] and row["status"] == "Available"
                                      for row in impacts))


def order_view(con, row, now):
    order = planning.unpack(row)
    frame = con.execute("SELECT * FROM airframes WHERE asset_id=?", (order["asset_id"],)).fetchone()
    status = order["state"]
    if status == "reserved":
        status = ("awaiting_induction" if frame and frame["location"] == order["airport"] else "awaiting_arrival")
    order.update(display_status=status, registration=frame["reg"] if frame else order["registration_at_creation"],
                 location=frame["location"] if frame else None,
                 commitments=planning.commitments(con, dict(frame), now) if frame and status not in planning.TERMINAL else [],
                 slot_expired=bool(status.startswith("awaiting_") and order["ends"] and order["ends"] <= now
                                   and order["state"] == "reserved"))
    return order


def register(app, context):
    db = context["db"]

    def route(path, cap=VIEW, *, post=False, admin=False):
        def register_handler(handler):
            @app.route(ROOT + path, methods=["POST" if post else "GET"], endpoint="mx_" + handler.__name__)
            @wraps(handler)
            def guarded(**params):
                if not auth.same_origin_browser_request(app):
                    return jsonify(error="Open Aircraft Maintenance from the PAC website."), 403
                try:
                    with closing(db()) as con, con:
                        con.execute("BEGIN IMMEDIATE" if post else "BEGIN")
                        pilot = auth.session_pilot(con)
                        privileged = pilot and auth.scheduling_administrator(con, pilot)
                        if not privileged and (admin or not pilot or cap not in company.grants_of(con, pilot["id"])):
                            return jsonify(error="This maintenance operation requires a Staff grant."), 403
                        body = request.get_json(silent=True) if post else {}
                        if post and (not isinstance(body, dict) or not session.get("hoppie_csrf_scope")
                                     or request.headers.get("X-Maintenance-Confirmation") != session["hoppie_csrf_scope"]):
                            return jsonify(error="Reload Aircraft Maintenance and confirm the operation."), 403
                        return jsonify(handler(con, pilot["id"], time.time(), body, **params))
                except ValueError as exc:
                    return jsonify(error=str(exc)), 400
                except sqlite3.IntegrityError:
                    return jsonify(error="This operation conflicts with a current record. Refresh and try again."), 409
            return guarded
        return register_handler

    @route("")
    def dashboard(con, actor, now, body):
        page = page_arg()
        query = mx.text(request.args.get("q", ""), "registration or airport", 30).upper()
        where = "WHERE instr(reg,?) OR instr(location,?) OR instr(type,?)"
        args = (query, query, query)
        total = con.execute(f"SELECT COUNT(*) FROM airframes {where}", args).fetchone()[0]
        active = mx.enabled(con)
        programs, rows = {}, []
        for frame in con.execute(f"SELECT * FROM airframes {where} ORDER BY reg LIMIT 30 OFFSET ?",
                                 (*args, (page - 1) * 30)):
            code = frame["type"]
            if code not in programs:
                programs[code] = mx.program(con, code)
            rows.append(frame_view(con, frame, now, expanded=active, program=programs[code]))
        return dict(aircraft=rows, total=total, page=page, per_page=30, enabled=active, as_of=now,
                    confirmation=auth.ensure_website_csrf_scope(),
                    administrator=auth.scheduling_administrator(con, auth.session_pilot(con)))

    @route("/aircraft/<asset>")
    def aircraft(con, actor, now, body, asset):
        page = page_arg()
        frame = con.execute("SELECT * FROM airframes WHERE asset_id=?", (asset,)).fetchone()
        history = [dict(row) | {"data": json.loads(row["data"])} for row in con.execute(
            "SELECT * FROM mx_events WHERE asset_id=? ORDER BY recorded DESC, rowid DESC LIMIT 25 OFFSET ?",
            (asset, (page - 1) * 25))]
        history_count = con.execute("SELECT COUNT(*) FROM mx_events WHERE asset_id=?", (asset,)).fetchone()[0]
        if not frame and not history_count:
            raise ValueError("Aircraft maintenance record not found.")
        return dict(aircraft=frame_view(con, frame, now) if frame else None, history=history, page=page,
                    history_count=history_count, orders=[order_view(con, row, now) for row in con.execute(
                        "SELECT * FROM mx_orders WHERE asset_id=? ORDER BY updated DESC LIMIT 25", (asset,))])

    @route("/history")
    def archive(con, actor, now, body):
        query = mx.text(request.args.get("q", ""), "registration or asset ID", 80).upper()
        history = con.execute("""SELECT e.asset_id, e.registration AS reg,e.aircraft_type AS type,MAX(e.recorded) AS last
            FROM mx_events e WHERE e.asset_id IS NOT NULL AND (instr(upper(e.registration),?) OR instr(upper(e.asset_id),?))
            AND NOT EXISTS(SELECT 1 FROM airframes a WHERE a.asset_id=e.asset_id)
            GROUP BY e.asset_id ORDER BY last DESC LIMIT 30""", (query, query))
        return dict(aircraft=[dict(row) for row in history])

    @route("/planning")
    def calendar(con, actor, now, body):
        page = page_arg()
        archive = request.args.get("closed") == "1"
        where = "state IN ('completed','cancelled')" if archive else "state NOT IN ('completed','cancelled')"
        sort = "updated DESC" if archive else "starts IS NULL, starts, updated DESC"
        total = con.execute(f"SELECT COUNT(*) FROM mx_orders WHERE {where}").fetchone()[0]
        orders = [order_view(con, row, now) for row in con.execute(
            f"SELECT * FROM mx_orders WHERE {where} ORDER BY {sort} LIMIT 30 OFFSET ?", ((page - 1) * 30,))]
        registry = planning.facilities(con)
        windows = {f["id"]: list(planning.intervals(con, f["id"], now)) for f in registry}
        by_id = {f["id"]: f for f in registry}
        for order in orders:
            facility = by_id[order["facility_id"]]
            if order["state"] == "reserved" and order["ends"] > now:
                others = list(planning.intervals(con, facility["id"], now, omit=order["id"]))
                order["capacity_conflict"] = not planning.room(others, max(now, order["starts"]), order["ends"], facility["bays"])
            order["overrun"] = order["state"] in mx.OCCUPIED and order["ends"] <= now
        for facility in registry:
            taken = windows[facility["id"]]
            facility["occupied"] = con.execute("""SELECT COUNT(*) FROM mx_orders WHERE facility_id=?
                AND state IN ('in_maintenance','awaiting_approval')""", (facility["id"],)).fetchone()[0]
            facility["reserved_now"] = sum(start <= now < end for start, end in taken)
            facility["available_bays"] = max(0, facility["bays"] - facility["reserved_now"])
            facility["next_opening"] = planning.next_slot(taken, now, 3600, facility["bays"])
        return dict(orders=orders, facilities=registry, providers=planning.records(con, "mx_providers"),
                    page=page, per_page=30, total=total)

    @route("/programs")
    def programs(con, actor, now, body):
        from va import rating_family
        types = sorted(context["FLEET"])
        return dict(programs=planning.records(con, "mx_programs"), defaults=mx.defaults(), types=types,
                    families=sorted({rating_family(code) for code in types}))

    @route("/recommend")
    def recommend(con, actor, now, body):
        frame = planning.frame_for(con, request.args.get("asset"))
        code = request.args.get("check")
        if not code:
            raise ValueError("Choose a maintenance requirement.")
        return planning.recommendations(con, frame, code, context, context["settings"](), now)

    @route("/programs", PROGRAM, post=True)
    def save_program(con, actor, now, body):
        new = mx.normalize_program(body, context["FLEET"])
        previous = con.execute("SELECT * FROM mx_programs WHERE selector=?", (new["selector"],)).fetchone()
        if previous:
            if body.get("revision") != previous["revision"]:
                raise ValueError("The program changed. Reload the current revision before saving.")
            identity, revision = previous["id"], previous["revision"] + 1
            con.execute("UPDATE mx_programs SET revision=?, data=? WHERE id=?", (revision, mx.encode(new), identity))
        else:
            identity, revision = uuid4().hex, 1
            con.execute("INSERT INTO mx_programs VALUES (?,?,?,?)", (identity, new["selector"], revision, mx.encode(new)))
        con.execute("UPDATE mx_control SET revision=revision+1 WHERE id=1")
        result = dict(new, id=identity, revision=revision)
        mx.event(con, uuid4().hex, "program", actor, now, dict(
            before=planning.unpack(previous) if previous else None, after=result))
        return result

    @route("/providers", REGISTRY, post=True)
    def providers(con, actor, now, body):
        return planning.save_registry(con, "provider", body, context, actor, now)

    @route("/facilities", REGISTRY, post=True)
    def facilities(con, actor, now, body):
        return planning.save_registry(con, "facility", body, context, actor, now)

    @route("/orders", WORK, post=True)
    def create(con, actor, now, body):
        return planning.create_order(con, body, context, actor, now)

    @route("/orders/<identity>/plan", PLAN, post=True)
    def set_plan(con, actor, now, body, identity):
        action = body.get("action")
        if action not in ("plan", "reserve", "cancel"):
            raise ValueError("Choose plan, reserve or cancel.")
        return planning.transition(con, identity, action, body, context, actor, now)

    @route("/orders/<identity>/work", WORK, post=True)
    def work(con, actor, now, body, identity):
        action = body.get("action")
        if action not in ("induct", "record_scope"):
            raise ValueError("Choose induction or completed work scope.")
        return planning.transition(con, identity, action, body, context, actor, now)

    @route("/orders/<identity>/approve", APPROVE, post=True)
    def approve(con, actor, now, body, identity):
        return planning.transition(con, identity, "approve", body, context, actor, now)

    @route("/aircraft/<asset>/adjust", ADJUST, post=True)
    def adjust(con, actor, now, body, asset):
        frame = planning.frame_for(con, asset)
        code = mx.text(body.get("check"), "check code", 24, required=True)
        _, applicable = planning.scope(con, frame, code, now)
        if planning.commitments(con, frame, now) or mx.occupied(con, asset):
            raise ValueError("Finish the booking, commitment or inducted visit before adjusting counters.")
        reason = mx.text(body.get("reason"), "adjustment reason", 500, required=True)
        hours = mx.number(body.get("hours"), "hours since baseline", 0, 100000)
        cycles = mx.number(body.get("cycles"), "cycles since baseline", 0, 100000, integer=True)
        days = mx.number(body.get("days"), "days since baseline", 0, 36500)
        mx.initialize(con, frame, now)
        con.execute("""UPDATE mx_baselines SET hours=?,cycles=?,calendar_start=?,basis='authorized adjustment'
            WHERE asset_id=? AND check_code=?""", ((frame["hours"] or 0) - hours, (frame["cycles"] or 0) - cycles,
                                                    now - days * mx.DAY, asset, code))
        if code in ("A", "C"):
            column = "hours_since_check" if code == "A" else "hours_since_heavy"
            con.execute(f"UPDATE airframes SET {column}=? WHERE asset_id=?", (hours, asset))
        mx.event(con, uuid4().hex, "adjustment", actor, now, dict(check=code, reason=reason,
                 before=applicable[0], after=dict(hours=hours, cycles=cycles, days=days)), frame)
        con.execute("UPDATE mx_control SET revision=revision+1 WHERE id=1")
        return dict(ok=True)

    @route("/activation", admin=True)
    def migration_preview(con, actor, now, body):
        return dict(preview(con, now), confirmation=auth.ensure_website_csrf_scope())

    @route("/activation", admin=True, post=True)
    def activation(con, actor, now, body):
        current = preview(con, now)
        enabled = mx.flag(body.get("enabled"), "expanded maintenance is enabled")
        reason = mx.text(body.get("reason"), "activation or rollback reason", 500, required=True)
        if body.get("revision") != current["revision"] or body.get("confirmed") is not True:
            raise ValueError("Review the current migration preview and explicitly confirm the change.")
        if enabled != current["enabled"]:
            if enabled:
                con.execute("""UPDATE airframes SET mx_legacy_ferry=1 WHERE status='Booked' AND reg IN
                    (SELECT json_extract(data,'$.airframe') FROM bookings
                     WHERE json_valid(data) AND json_extract(data,'$.mission.heavy_check')=1)""")
            con.execute("UPDATE mx_control SET enabled=?, revision=revision+1 WHERE id=1", (enabled,))
            mx.event(con, uuid4().hex, "activation", actor, now,
                     dict(before=current["enabled"], after=enabled, reason=reason, preview=current["revision"],
                          impact=current["aircraft"]))
        return preview(con, now)
