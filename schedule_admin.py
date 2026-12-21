"""Staff-only timetable, editor, CSV and planning API."""

from contextlib import closing
from datetime import timedelta
import json
import sqlite3
import time
from uuid import uuid4

from flask import Blueprint, Response, g, jsonify, request, session
from itsdangerous import BadData, URLSafeTimedSerializer

import auth
import company
import schedule_calendar as cal
import schedule_csv
import schedules as store


VIEW = "schedules.flights.view"
CREATE = "schedules.flights.create"
EDIT = "schedules.flights.edit"
PUBLISH = "schedules.flights.publish"
RETIRE = "schedules.flights.retire"
IMPORT = "schedules.flights.import"
EXPORT = "schedules.flights.export"
POLICY = "schedules.policy.manage"


def register(app, db, context):
    bp = Blueprint("schedule_admin", __name__, url_prefix="/api/staff/schedules")
    def signer():
        return URLSafeTimedSerializer(app.secret_key, salt="pac-staff-schedules-v1")

    def scope():
        return [auth.current_id(), session.get("hoppie_csrf_scope")]

    def clock():
        return int(time.time())

    def fleet():
        return context["fleet"]()

    def connect():
        con = db()
        con.execute("PRAGMA busy_timeout=500")
        return con

    def validate(data, aircraft):
        return cal.definition(data, context["airports"], context["routes"], aircraft, context["divisions"])

    def permissions(con):
        current = con.execute("SELECT staff,status,password_hash FROM pilots WHERE id=?", (auth.current_id(),)).fetchone()
        if current is None or not auth.active_pilot(dict(current)):
            raise cal.Denied("An active Staff account is required.")
        return bool(current["staff"]), set(company.grants_of(con, auth.current_id()))

    def require(con, *grants):
        full, current = permissions(con)
        if not full and not {VIEW, *grants} <= current:
            raise cal.Denied("Your Staff account does not have the required scheduling grants.")

    def detailed(con):
        full, grants = permissions(con)
        return full or VIEW in grants

    def seal(purpose, payload):
        return signer().dumps([purpose, scope(), payload])

    def unseal(token, purpose, age=900):
        if not isinstance(token, str) or len(token) > 2300:
            raise cal.Conflict("Run the preview again.")
        try:
            kind, session_scope, payload = signer().loads(token, max_age=age)
        except (BadData, ValueError):
            raise cal.Conflict("The preview expired. Run it again.") from None
        if purpose != kind or session_scope != scope():
            raise cal.Conflict("The preview belongs to another session. Run it again.")
        return payload

    @bp.before_request
    def authorize():
        pilot = auth.current()
        if not pilot or session.get("pid") != pilot["id"]:
            raise cal.Denied("Sign in with a Staff session.")
        if request.method == "GET":
            return
        matched = company.capability_for(request.url_rule.rule, request.method)
        with closing(connect()) as con:
            require(con, matched)
        try:
            unseal(request.headers.get("X-Schedule-CSRF"), "csrf", age=3600)
            if not scope()[1] or request.headers.get("Sec-Fetch-Site") == "cross-site":
                raise cal.Conflict("Reload the scheduling workspace.")
        except cal.Conflict:
            raise cal.Denied("Reload the scheduling workspace or sign in again.") from None
        if request.content_length is None or request.content_length > 600_000:
            raise ValueError("Scheduling command exceeds the request size limit.")
        g.schedule_body = request.get_json(silent=True)
        if not isinstance(g.schedule_body, dict):
            raise ValueError("Expected a scheduling command.")

    @bp.after_request
    def no_cache(response):
        response.headers["Cache-Control"] = "private, no-store"
        return response

    @bp.errorhandler(ValueError)
    def input_error(exc):
        code = 403 if isinstance(exc, cal.Denied) else 409 if isinstance(exc, cal.Conflict) else 400
        return jsonify(error=str(exc)), code

    @bp.errorhandler(sqlite3.OperationalError)
    def database_error(exc):
        if (getattr(exc, "sqlite_errorcode", 0) & 255) in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            return jsonify(error="The timetable is busy. Retry this operation."), 409
        raise exc

    @bp.get("")
    def listing():
        with closing(connect()) as con, con:
            con.execute("BEGIN")
            return jsonify(store.summary_query(con, request.args, detailed(con), clock()))

    @bp.get("/service/<service>")
    def service_detail(service):
        with closing(connect()) as con, con:
            con.execute("BEGIN")
            item = store.service_detail(con, service, detailed(con))
        return jsonify(item) if item else (jsonify(error="Schedule not found."), 404)

    @bp.get("/timetable")
    def timetable():
        with closing(connect()) as con:
            return jsonify(store.timetable(con, request.args, clock()))

    @bp.get("/workspace")
    def workspace():
        active = fleet()
        with closing(connect()) as con:
            require(con)
            return jsonify(csrf=seal("csrf", None) if scope()[1] else None,
                           zones=store.zone_map(con), blocks=store.policies(con), epoch=store.generation(con)[0],
                           aircraft={code: ac["name"] for code, ac in active.items() if not ac.get("retired")},
                           divisions=sorted(context["divisions"]))

    @bp.post("/drafts")
    def create():
        terms = validate(g.schedule_body.get("terms"), fleet())
        with closing(connect()) as con, con:
            con.execute("BEGIN IMMEDIATE")
            require(con, CREATE)
            return jsonify(store.save_draft(con, auth.current_id(), clock(), terms)), 201

    def selection(body, capacity=cal.MAX_BATCH):
        records = cal.entries(body.get("selection"), 1, capacity, "Selected schedules")
        result = []
        for row in records:
            row = cal.record(row, "schedule selection")
            result.append(dict(id=cal.text(row.get("id"), 32, "Schedule ID", True),
                               version=cal.bounded(row.get("version"), 1, 999999999, "Schedule version")))
        if len({row["id"] for row in result}) != len(result):
            raise ValueError("A schedule was selected twice.")
        return result

    def shift(terms, delta):
        def move(value):
            return (cal.local_date(value) + timedelta(days=delta)).isoformat()

        terms["start"], terms["end"] = (move(terms[k]) for k in ("start", "end"))
        terms["exceptions"] = [dict(item, date=move(item["date"])) for item in terms["exceptions"]]
        terms["suspensions"] = [dict(start=move(row["start"]), end=move(row["end"])) for row in terms["suspensions"]]
        if delta % 7:
            terms["numbers"] = {str((int(k) + delta) % 7): number for k, number in terms["numbers"].items()}

    def source_terms(con, row):
        current = store.draft(con, row["id"], row["version"])
        if current["draft"]:
            return json.loads(current["draft"])
        release = con.execute("SELECT terms FROM soc_revision WHERE service=? ORDER BY rev DESC LIMIT 1",
                              (row["id"],)).fetchone()
        if release:
            return json.loads(release["terms"])
        raise ValueError("The service has no schedule to copy.")

    @bp.post("/copy")
    def copy_schedule():
        body = g.schedule_body
        choosing, = selection(body, 1)
        mode = body.get("mode")
        if mode not in ("copy", "reverse", "season"):
            raise ValueError("Choose copy, reverse or seasonal clone.")
        with closing(connect()) as con:
            terms = source_terms(con, choosing)
            if mode == "season":
                shift(terms, cal.bounded(body.get("days"), -366, 730, "Season shift"))
            if mode == "reverse":
                original = terms["legs"]
                reversed_legs = []
                for timing, leg in zip(original, reversed(original)):
                    origin, destination = leg["destination"], leg["origin"]
                    route = context["directions"].get((origin, destination), "")
                    reversed_legs.append(dict(leg, origin=origin, destination=destination, route=route,
                                              departure=timing["departure"], offset=timing["offset"], turn=timing["turn"]))
                terms.update(legs=reversed_legs, exceptions=[])
            terms["name"] = cal.text(body.get("name", f"{terms['name'][:76]} ({mode})"), 90, "Service name", True)
            terms = validate(terms, fleet())
            with con:
                con.execute("BEGIN IMMEDIATE")
                require(con, CREATE)
                store.draft(con, choosing["id"], choosing["version"])
                return jsonify(store.save_draft(con, auth.current_id(), clock(), terms)), 201

    @bp.post("/edits")
    def edit():
        body = g.schedule_body
        selected = selection(body)
        aircraft = fleet()
        with closing(connect()) as con:
            records = []
            for choice in selected:
                if "terms" in body and len(selected) == 1:
                    terms = validate(body["terms"], aircraft)
                else:
                    current = store.draft(con, choice["id"], choice["version"])
                    if current["draft"] is None:
                        raise ValueError("Bulk editing requires saved drafts.")
                    terms = json.loads(current["draft"])
                    shift(terms, cal.bounded(body.get("days"), -366, 366, "Date shift"))
                    terms = validate(terms, aircraft)
                records.append((choice, terms))
            with con:
                con.execute("BEGIN IMMEDIATE")
                require(con, EDIT)
                results = [store.save_draft(con, auth.current_id(), clock(), terms, row["id"], row["version"])
                           for row, terms in records]
        return jsonify(schedules=results)

    def build_plan(body, actions):
        action = body.get("action", "publish")
        if action not in actions:
            raise ValueError("Choose an authorized publication action.")
        selected = selection(body)
        effective = cal.local_date(body.get("effective"), "Effective date").isoformat()
        reason = cal.text(body.get("reason", ""), 300, "Publication reason", required=action in ("retire", "restore"))
        with closing(connect()) as con, con:
            plan = store.publication(con, selected, action, effective, clock(), fleet(), context)
        return plan, reason

    def public_plan(plan):
        return {key: plan[key] for key in (
            "effective", "covered", "counts", "sample", "total", "projected", "errors", "warnings")}

    @bp.post("/validate")
    def validate_schedule():
        plan, _ = build_plan(g.schedule_body, {"publish"})
        return jsonify(public_plan(plan))

    def preview(actions):
        plan, reason = build_plan(g.schedule_body, actions)
        return jsonify(**public_plan(plan), token=(None if plan["errors"] else
                         seal("publish", [plan["fingerprint"], reason])))

    @bp.post("/publication-preview")
    def publication_preview():
        return preview({"publish", "restore"})

    @bp.post("/withdrawal-preview")
    def withdrawal_preview():
        return preview({"retire"})

    def publish(actions, grant):
        body = g.schedule_body
        if body.get("action", "publish") not in actions:
            raise ValueError("Choose an authorized publication action.")
        token = body.get("token")
        claim = unseal(token, "publish")
        # Include the normalized command in the replay key to reject changed payloads.
        command = store.signature([token, body])
        with closing(connect()) as con:
            previous = store.replay(con, auth.current_id(), command)
            if previous:
                return jsonify(previous)
        try:
            plan, reason = build_plan(body, actions)
        except cal.Conflict:
            with closing(connect()) as con:
                if previous := store.replay(con, auth.current_id(), command):
                    return jsonify(previous)
            raise
        if claim != [plan["fingerprint"], reason] or plan["errors"]:
            raise cal.Conflict("The schedule or its publication impact changed. Run the preview again.")
        store.stage_publication(plan, reason)
        with closing(connect()) as con, con:
            con.execute("BEGIN IMMEDIATE")
            require(con, grant)
            previous = store.replay(con, auth.current_id(), command)
            return jsonify(previous or store.commit_publication(con, plan, auth.current_id(), clock(), reason, command))

    @bp.post("/publish")
    def publish_schedule():
        return publish({"publish", "restore"}, PUBLISH)

    @bp.post("/withdraw")
    def withdraw_schedule():
        return publish({"retire"}, RETIRE)

    @bp.post("/extend")
    def extend():
        with closing(connect()) as con, con:
            plan = store.extension(con, clock())
            con.execute("BEGIN IMMEDIATE")
            require(con, PUBLISH)
            return jsonify(store.commit_extension(con, plan, auth.current_id(), clock()))

    @bp.post("/numbers")
    def numbers():
        body = g.schedule_body
        choosing, = selection(body, 1)
        weekday = cal.bounded(body.get("weekday"), 0, 6, "Operating weekday")
        with closing(connect()) as con, con:
            con.execute("BEGIN")
            terms = source_terms(con, choosing)
            return jsonify(store.suggest_number(con, terms, choosing["id"], weekday, body.get("parity", "any"), context))

    @bp.post("/policy")
    def change_policy():
        body = g.schedule_body
        mode = body.get("mode")
        if mode == "zone":
            entry = dict(airport=cal.airport(body.get("airport"), context["airports"]),
                         zone=cal.validate_zone(body.get("zone")))
        elif mode == "range":
            first = cal.bounded(body.get("first"), 1, 999999, "First number")
            last = cal.bounded(body.get("last"), first, 999999, "Last number")
            parity = body.get("parity", "any")
            if parity not in ("any", "odd", "even") or type(body.get("reserved")) is not bool:
                raise ValueError("Choose an allowed or reserved block and its parity.")
            entry = dict(namespace=cal.namespace(body.get("namespace")), first=first, last=last,
                         reserved=int(body["reserved"]), parity=parity,
                         customer=cal.text(body.get("customer", ""), 45, "Customer"),
                         label=cal.text(body.get("label", ""), 80, "Range label"),
                         id=cal.bounded(body["id"], 1, 999999999, "Block ID") if body.get("id") else None)
        elif mode == "remove_range":
            entry = dict(id=cal.bounded(body.get("id"), 1, 999999999, "Block ID"))
        else:
            raise ValueError("Choose an airport time zone or flight-number block.")
        with closing(connect()) as con, con:
            con.execute("BEGIN IMMEDIATE")
            require(con, POLICY)
            if store.generation(con)[0] != cal.bounded(body.get("epoch"), 0, 999999999, "Policy version"):
                raise cal.Conflict("Scheduling policy changed. Reload and try again.")
            if mode == "zone":
                con.execute("""INSERT INTO soc_airport_zone VALUES(:airport,:zone)
                               ON CONFLICT(airport) DO UPDATE SET zone=excluded.zone""", entry)
            elif mode == "remove_range":
                con.execute("DELETE FROM soc_number_block WHERE id=:id", entry)
            else:
                duplicate = con.execute("""SELECT 1 FROM soc_number_block WHERE namespace=:namespace AND reserved=:reserved
                          AND last>=:first AND first<=:last AND lower(customer)=lower(:customer)
                          AND id IS NOT :id""", entry).fetchone()
                if duplicate:
                    raise ValueError("This number block overlaps another block of the same purpose and customer.")
                con.execute("""INSERT INTO soc_number_block VALUES(:id,:namespace,:first,:last,:reserved,:parity,:customer,:label)
                               ON CONFLICT(id) DO UPDATE SET namespace=excluded.namespace,first=excluded.first,last=excluded.last,
                               reserved=excluded.reserved,parity=excluded.parity,customer=excluded.customer,label=excluded.label""", entry)
            store.changed(con)
            store.audit(con, None, auth.current_id(), clock(), mode, entry)
            return jsonify(epoch=store.generation(con)[0], zones=store.zone_map(con), blocks=store.policies(con))

    def csv_response(source, name):
        return Response(source, mimetype="text/csv", headers={"Content-Disposition": f'attachment; filename="{name}"'})

    @bp.get("/template")
    def template():
        with closing(connect()) as con:
            require(con, IMPORT)
        return csv_response(schedule_csv.write([]), "pac-schedule-template.csv")

    @bp.get("/export")
    def export():
        with closing(connect()) as con:
            require(con, EXPORT)
            if request.args.get("format") == "timetable":
                return csv_response(schedule_csv.write_timetable(store.timetable(con, request.args, clock())["sectors"]),
                                    "pac-timetable-page.csv")
            scheduled = store.summary_query(con, request.args, True, clock())["services"]
        return csv_response(schedule_csv.write((row["id"], row["terms"]) for row in scheduled), "pac-schedules-page.csv")

    @bp.post("/import")
    def csv_import():
        body = g.schedule_body
        source = body.get("csv")
        mode = body.get("action")
        aircraft = fleet()
        if mode not in ("preview", "apply"):
            raise ValueError("Choose preview or apply.")
        with closing(connect()) as con, con:
            require(con, IMPORT, CREATE)
            if mode == "apply":
                frozen = unseal(body.get("token"), "import")
                command = store.signature([body.get("token"), source])
                if previous := store.replay(con, auth.current_id(), command):
                    return jsonify(previous)
            parsed, errors = schedule_csv.parse(source, lambda terms: validate(terms, aircraft))
            if len(parsed) > cal.MAX_BATCH:
                raise ValueError(f"Import at most {cal.MAX_BATCH} distinct services.")
            cal.check_projection_size([row["terms"] for row in parsed], store.today(clock()))
            con.execute("BEGIN")
            epoch, _ = store.generation(con)
            zones, policy, occupied = store.zone_map(con), store.policies(con), store.occupied_pac(con, context)
            projected = []
            utc_today = store.today(clock()).isoformat()
            for row in parsed:
                terms = row["terms"]
                try:
                    eligible, _ = cal.suitable_types(terms, context["airports"], aircraft, context["distance"])
                    compiled, problems = cal.calendar(terms, zones, eligible)
                    projected.extend(dict(sector, service="csv:" + row["key"]) for sector in compiled
                                     if sector["service_day"] >= utc_today)
                    if problems:
                        errors.append(dict(row=row["row"], field="departure", message=problems[0]["message"]))
                    for n in sorted(set(terms["numbers"].values())):
                        if problem := store.number_problem(terms, n, policy, occupied):
                            errors.append(dict(row=row["row"], field="weekday_numbers", message=f"{terms['namespace']}{n} {problem}"))
                except ValueError as exc:
                    errors.append(dict(row=row["row"], field="types/divisions", message=str(exc)))
            if not errors:
                errors.extend(store.import_conflicts(con, parsed, projected))
            con.commit()
            fingerprint = store.signature([source, epoch, parsed, store.signature(aircraft), sorted(occupied)])
            if mode == "preview":
                return jsonify(count=len(parsed), services=[row["terms"]["name"] for row in parsed],
                               errors=errors, token=seal("import", fingerprint) if not errors else None)
            if frozen != fingerprint or errors:
                raise cal.Conflict("The import file or scheduling policy changed. Run the dry run again.")
            con.execute("BEGIN IMMEDIATE")
            require(con, IMPORT, CREATE)
            if previous := store.replay(con, auth.current_id(), command):
                return jsonify(previous)
            if store.generation(con)[0] != epoch:
                raise cal.Conflict("The timetable changed. Run the dry run again.")
            results = [store.save_draft(con, auth.current_id(), clock(), row["terms"]) for row in parsed]
            return jsonify(store.receipt(con, auth.current_id(), command, dict(drafts=results, count=len(results))))

    @bp.get("/rotations")
    def rotations():
        with closing(connect()) as con:
            include_tail = detailed(con)
            rows = [dict(r) for r in con.execute(
                "SELECT id,version,terms FROM soc_rotation ORDER BY updated_at DESC,id LIMIT 100")]
        for row in rows:
            row["terms"] = json.loads(row["terms"])
            if not include_tail:
                for k in ("asset", "tail"):
                    row["terms"].pop(k, None)
        if not include_tail:
            rows = [row for row in rows if not row["terms"]["retired"]]
        return jsonify(rotations=rows)

    @bp.post("/rotation")
    def rotation():
        body = g.schedule_body
        mode = body.get("action")
        if mode not in ("preview", "save", "retire"):
            raise ValueError("Choose preview, save or retire rotation.")
        rid = cal.text(body.get("id", ""), 32, "Rotation ID")
        with closing(connect()) as con, con:
            con.execute("BEGIN")
            epoch, _ = store.generation(con)
            old = con.execute("SELECT * FROM soc_rotation WHERE id=?", (rid,)).fetchone() if rid else None
            if rid and (not old or old["version"] != body.get("version")):
                raise cal.Conflict("The rotation changed. Reload it before editing.")
            if mode == "retire":
                if not old:
                    raise ValueError("Choose a rotation to retire.")
                terms = dict(json.loads(old["terms"]), retired=True)
            else:
                terms = store.rotation_terms(con, cal.record(body.get("terms"), "rotation"), fleet())
            result = store.rotation_preview(con, terms, rid) if mode != "retire" else {}
            if mode == "preview":
                return jsonify(result)
            con.commit()
            con.execute("BEGIN IMMEDIATE")
            require(con, EDIT)
            if store.generation(con)[0] != epoch:
                raise cal.Conflict("The timetable changed. Review the rotation again.")
            rid = rid or uuid4().hex
            version = old["version"] + 1 if old else 1
            if old:
                if not con.execute("""UPDATE soc_rotation SET version=?,terms=?,updated_by=?,updated_at=?
                                 WHERE id=? AND version=?""",
                                   (version, store.encode(terms), auth.current_id(), clock(), rid, old["version"])).rowcount:
                    raise cal.Conflict("The rotation changed. Reload it before editing.")
            else:
                con.execute("INSERT INTO soc_rotation VALUES(?,?,?,?,?)",
                            (rid, version, store.encode(terms), auth.current_id(), clock()))
            store.changed(con)
            store.audit(con, None, auth.current_id(), clock(), f"rotation_{mode}", dict(id=rid, version=version))
            return jsonify(id=rid, version=version, **result)

    app.register_blueprint(bp)
