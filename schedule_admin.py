"""Staff-only timetable, editor, CSV and planning API."""

from contextlib import closing
from datetime import timedelta
from io import BytesIO, StringIO
import csv
import json
import sqlite3
import time
from uuid import uuid4
from zipfile import ZipFile, ZIP_DEFLATED

from flask import Blueprint, Response, g, jsonify, request, session
from itsdangerous import BadData, URLSafeTimedSerializer

import acmi
import auth
import company
import schedule_basic
import schedule_bulk
import schedule_calendar as cal
import schedule_csv
import schedule_network_health
import schedule_planning as planning
import schedule_operations as dated
import schedule_rotations as operations
import legacy_otto_rotations
import soc_positioning_numbers
import schedules as store
from staff_capabilities import ACMI_VIEW


VIEW = "schedules.flights.view"
CREATE = "schedules.flights.create"
EDIT = "schedules.flights.edit"
DISCARD = "schedules.flights.discard"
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

    def validate(data, aircraft, *, incomplete=False):
        if isinstance(data, dict) and data.get("customer_ref"):
            data = {**data, "customer": ""}
        terms = cal.definition(data, context["airports"], context["routes"], aircraft, context["divisions"],
                               incomplete=incomplete)
        if terms.get("customer_ref") or terms.get("contract_id"):
            with closing(connect()) as con:
                ref = terms.get("customer_ref")
                if ref:
                    match = planning.customer(con, ref)
                    if not match:
                        raise ValueError("Unknown customer reference.")
                    terms["customer"] = match["name"][:45]
                acmi.validate_soc_association(con, terms)
        return terms

    def require_editor(con):
        full, grants = permissions(con)
        if not full and (VIEW not in grants or not {CREATE, EDIT} & grants):
            raise cal.Denied("Schedule creation or editing permission is required.")

    def permissions(con):
        pilot = auth.session_pilot(con)
        if pilot is None:
            raise cal.Denied("An active Staff account is required.")
        return auth.scheduling_administrator(con, pilot), set(company.grants_of(con, pilot["id"]))

    def require(con, *grants):
        full, current = permissions(con)
        if not full and not {VIEW, *grants} <= current:
            raise cal.Denied("Your Staff account does not have the required scheduling grants.")
        return full, current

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
            if (not scope()[1] or request.headers.get("Sec-Fetch-Site") in ("cross-site", "same-site")
                    or not auth.same_origin(app, session_token=True)):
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
            filters = dict(request.args)
            require_filter_access(con, filters)
            if filters.get("mode") == "recurring":
                return jsonify(store.recurring(con, filters, detailed(con), clock()))
            result = store.summary_query(con, filters, detailed(con), clock(), airports=context["airports"])
            result["cities"] = {code: context["airports"].get(code, {}).get("city", "") for row in result["services"]
                                for leg in row["terms"]["legs"] for code in (leg["origin"], leg["destination"])}
            return jsonify(result)

    def require_filter_access(con, filters):
        if filters.get("customer_ref") or filters.get("contract_id"):
            require(con)
            full, grants = permissions(con)
            if filters.get("contract_id") and not full and ACMI_VIEW not in grants:
                raise cal.Denied("ACMI inspection permission is required for contract filters.")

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

    @bp.get("/network-health")
    def network_health():
        with closing(connect()) as con, con:
            con.execute("BEGIN")
            full, grants = require(con)
            return jsonify(schedule_network_health.audit(con, request.args, clock(), fleet(), context,
                                                         commercial=full or ACMI_VIEW in grants))

    @bp.get("/workspace")
    def workspace():
        active = fleet()
        with closing(connect()) as con:
            require(con)
            if auth.same_origin_browser_request(app):
                auth.ensure_website_csrf_scope()
            blocks = soc_positioning_numbers.describe_blocks(con, store.policies(con, include_acmi=False), context, clock())
            return jsonify(**store.model_policy(con), operating_mode=dated.mode(con)["mode"],
                           csrf=seal("csrf", None) if scope()[1] else None,
                           zones=store.zone_map(con, overrides_only=True), blocks=blocks, epoch=store.generation(con)[0],
                           aircraft={code: ac["name"] for code, ac in active.items() if not ac.get("retired")},
                           retired_aircraft={code: ac["name"] for code, ac in active.items() if ac.get("retired")},
                           groups=list(store.schedule_labels(con, "group").values()),
                           categories=sorted(set(store.schedule_labels(con, "category").values()) |
                                             {"Mainline", "Feeder", "Scheduled"}, key=str.casefold),
                           countries=sorted({airport["country"] for airport in context["airports"].values()
                                             if airport.get("country")}, key=str.casefold),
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

    @bp.post("/bulk-selection")
    def bulk_selection():
        filters = dict(cal.record(g.schedule_body.get("filters", {}), "Schedule filters"), page=1)
        for_names = g.schedule_body.get("for_names") is True
        if not for_names:
            filters.pop("ids", None)
        with closing(connect()) as con, con:
            con.execute("BEGIN")
            require(con, EDIT)
            require_filter_access(con, filters)
            result = store.summary_query(con, filters, True, clock(), page_size=schedule_bulk.MAX_SELECTION,
                                         airports=context["airports"])
            if result["more"]:
                raise ValueError("More than 5,000 services match. Refine the filters before selecting all.")
            if for_names:
                return jsonify(services=[{k: row[k] for k in ("id", "version")} for row in result["services"]],
                               matching=result["matching"], excluded=0)
            rows = [row for row in result["services"] if not row["terms"].get("contract_id")]
            return jsonify(services=rows, matching=result["matching"], excluded=result["matching"] - len(rows))

    def bulk_plan(con, body):
        reason = cal.text(body.get("reason", ""), 300, "Bulk edit reason")
        selected = selection(body, schedule_bulk.MAX_SELECTION)
        if body.get("regenerate_names") is True:
            report, proposed = schedule_bulk.name_preview(con, selected, body, context["routes"], clock())
        else:
            report, proposed = schedule_bulk.preview(con, selected, body, context, fleet(), clock())
        return reason, report, proposed

    @bp.post("/bulk-preview")
    def bulk_preview():
        with closing(connect()) as con, con:
            con.execute("BEGIN")
            reason, report, proposed = bulk_plan(con, g.schedule_body)
            claim = store.signature([reason, report, proposed])
            return jsonify(**report, review=seal("bulk-export", claim),
                           token=seal("bulk-edit", claim) if proposed and
                           (report.get("regenerate_names") or not report["counts"]["blocked"]) else None)

    @bp.post("/bulk-apply")
    def bulk_apply():
        body = g.schedule_body
        if body.get("confirmed") is not True:
            raise cal.Conflict("Explicitly confirm the reviewed bulk edits.")
        claim = unseal(body.get("token"), "bulk-edit")
        actor, command = auth.current_id(), store.signature(["bulk-edit", body])
        with closing(connect()) as con, con:
            con.execute("BEGIN IMMEDIATE")
            require(con, EDIT)
            if prior := store.replay(con, actor, command):
                return jsonify(prior)
            reason, report, proposed = bulk_plan(con, body)
            names = report.get("regenerate_names")
            if claim != store.signature([reason, report, proposed]) or (report["counts"]["blocked"] and not names) or not proposed:
                raise cal.Conflict("The selection, allocation or operational state changed. Run the bulk preview again.")
            now = clock()
            saved = [store.save_draft(con, actor, now, terms, service, version, normalize_group=False)
                     for service, (version, terms) in proposed.items()]
            versions = {row["id"]: row["version"] for row in saved}
            for row in report["rows"]:
                if row["id"] in proposed:
                    store.audit(con, row["id"], actor, now, "regenerate_service_name" if names else "bulk_edit", dict(
                        batch=command, draft_version=versions[row["id"]], reason=reason,
                        effective=report["effective"], outcome="draft saved",
                        previous={key: row["before"][key] for key in row["fields"]},
                        new={key: row["after"][key] for key in row["fields"]}))
            return jsonify(store.receipt(con, actor, command, dict(
                schedules=saved, updated=len(saved), unchanged=report["counts"]["unchanged"],
                excluded=report["counts"]["excluded"], skipped=report["counts"].get("skipped", 0),
                failed=report["counts"]["blocked"] if names else 0, audit=command)))

    @bp.post("/bulk-export")
    def bulk_export():
        with closing(connect()) as con, con:
            con.execute("BEGIN")
            require(con, EDIT, EXPORT)
            reason, report, proposed = bulk_plan(con, g.schedule_body)
            if "rows" not in report or report.get("regenerate_names") or unseal(g.schedule_body.get("review"), "bulk-export") != store.signature([reason, report, proposed]):
                raise cal.Conflict("The change plan changed. Refresh the preview before exporting.")
            source = StringIO()
            writer = csv.writer(source)
            writer.writerow(["Service ID", "Name", "Namespace", "Sectors", "Model", "Publication status", "Validation",
                             "Old terms", "New terms", "Errors", "Notices", "Revision effective UTC"])
            for row in report["rows"]:
                cells = [row["id"], row["name"], row["namespace"], " / ".join("–".join(r) for r in row["route"]),
                         row["model"], row["state"], row["status"], store.encode(row["before"]),
                         store.encode(row["after"]), " | ".join(row["errors"]), " | ".join(row["notices"]),
                         report["effective"]]
                writer.writerow(["'" + cell if cell.lstrip().startswith(("=", "+", "-", "@")) else cell for cell in cells])
            return jsonify(csv=source.getvalue())

    def shift(terms, delta):
        def move(value):
            return (cal.local_date(value) + timedelta(days=delta)).isoformat()

        if terms["start"]:
            terms["start"] = move(terms["start"])
        if terms["end"]:
            terms["end"] = move(terms["end"])
        terms["exceptions"] = [dict(item, date=move(item["date"])) for item in terms["exceptions"]]
        terms["suspensions"] = [dict(start=move(row["start"]), end=move(row["end"])) for row in terms["suspensions"]]
        if delta % 7 and cal.model(terms) == "advanced":
            terms["numbers"] = {str((int(k) + delta) % 7): number for k, number in terms["numbers"].items()}

    def source_terms(con, row):
        current = store.draft(con, row["id"], row["version"])
        if current["draft"]:
            return store.equipment_terms(con, row["id"], json.loads(current["draft"]))
        release = con.execute("SELECT terms FROM soc_revision WHERE service=? ORDER BY rev DESC LIMIT 1",
                              (row["id"],)).fetchone()
        if release:
            return store.equipment_terms(con, row["id"], json.loads(release["terms"]))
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
                if cal.model(terms) == "basic":
                    first, last = [cal.local_date(body.get(k)) for k in ("start", "end")]
                    terms.update(start=first.isoformat(), end=last.isoformat(), suspensions=[])
                elif body.get("start"):
                    first, last = [cal.local_date(body.get(k)) for k in ("start", "end")]
                    days = (first - cal.local_date(terms["start"])).days
                    original_numbers = terms["numbers"]
                    shift(terms, days)
                    if cal.validity(terms) != "once":
                        terms["numbers"] = original_numbers
                    terms.update(validity="seasonal", start=first.isoformat(), end=last.isoformat())
                    terms["exceptions"] = [row for row in terms["exceptions"] if row["date"] <= terms["end"]
                                           and str(cal.local_date(row["date"]).weekday()) in terms["numbers"]]
                    terms["suspensions"] = [dict(row, end=min(row["end"], terms["end"])) for row in
                                             terms["suspensions"] if row["start"] <= terms["end"]]
                else:
                    shift(terms, cal.bounded(body.get("days"), -366, 730, "Season shift"))
            if mode == "reverse":
                original = terms["legs"]
                reversed_legs = []
                for timing, leg in zip(original, reversed(original)):
                    origin, destination = leg["destination"], leg["origin"]
                    route = "" if cal.model(terms) == "basic" else context["directions"].get((origin, destination), "")
                    reversed_legs.append(dict(leg, origin=origin, destination=destination, route=route,
                                              departure=timing["departure"], offset=timing["offset"], turn=timing["turn"]))
                terms.update(legs=reversed_legs, exceptions=[])
            if mode == "reverse" and cal.model(terms) == "basic":
                terms["numbers"] = {}
            if body.get("name"):
                terms.update(name=body["name"], name_mode="custom")
            elif not (terms.get("contract_id") or
                      terms.get("name_mode") != "auto" and (terms.get("customer_ref") or terms.get("customer")) or
                      mode != "reverse" and terms.get("name_mode") == "custom"):
                terms["name_mode"] = "auto"
            terms = validate(terms, fleet(), incomplete=True)
            with con:
                con.execute("BEGIN IMMEDIATE")
                require(con, CREATE)
                store.draft(con, choosing["id"], choosing["version"])
                if mode == "reverse" and cal.model(terms) == "basic" and body.get("generate_number") is True:
                    block = cal.bounded(body["block_id"], 1, 999999999, "Number block") if body.get("block_id") else None
                    outbound = source_terms(con, choosing)["numbers"].get("basic")
                    try:
                        proposed = store.suggest_number(con, terms, "", 0, "any", context, block_id=block, paired_with=outbound)
                        terms["numbers"] = {"basic": proposed["number"]}
                    except ValueError:
                        if block:
                            raise
                        saved = store.save_draft(con, auth.current_id(), clock(), terms)
                        return jsonify(**saved, notice="No automatic number is available. Enter a return number before publication."), 201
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
                    submitted = cal.record(body["terms"], "schedule")
                    previous = source_terms(con, choice)
                    retained = {key: previous[key] for key in
                                ("customer", "customer_ref", "contract_id", "aircraft_assignment", "name", "name_mode") if key in previous}
                    if "name_mode" not in submitted and submitted.get("name") and submitted["name"] != previous["name"]:
                        retained.pop("name_mode", None)
                    if previous.get("contract_id") and previous.get("name_mode") != "auto" and submitted.get("name_mode") == "auto":
                        raise ValueError("Retain or explicitly edit the custom name for this contracted service.")
                    terms = validate({**retained, **submitted}, aircraft, incomplete=True)
                else:
                    current = store.draft(con, choice["id"], choice["version"])
                    if current["draft"] is None:
                        raise ValueError("Bulk editing requires saved drafts.")
                    terms = store.equipment_terms(con, choice["id"], json.loads(current["draft"]))
                    shift(terms, cal.bounded(body.get("days"), -366, 366, "Date shift"))
                    terms = validate(terms, aircraft, incomplete=True)
                records.append((choice, terms))
            with con:
                con.execute("BEGIN IMMEDIATE")
                require(con, EDIT)
                results = [store.save_draft(con, auth.current_id(), clock(), terms, row["id"], row["version"])
                           for row, terms in records]
        return jsonify(schedules=results)

    @bp.post("/discard")
    def discard():
        body = g.schedule_body
        selected = selection(body)
        if body.get("confirmed") is not True:
            raise ValueError("Confirm the selection before discarding drafts.")
        with closing(connect()) as con, con:
            con.execute("BEGIN IMMEDIATE")
            require(con, DISCARD)
            return jsonify(discarded=store.discard_drafts(con, selected, auth.current_id(), clock()))

    def build_plan(body, actions):
        action = body.get("action", "publish")
        if action not in actions:
            raise ValueError("Choose an authorized publication action.")
        migration = body.get("migration") is True and action == "publish"
        selected = selection(body, max(cal.MAX_BATCH, len(context["routes"])) if migration else cal.MAX_BATCH)
        effective = cal.local_date(body.get("effective"), "Effective date").isoformat()
        reason = cal.text(body.get("reason", ""), 300, "Publication reason", required=action in ("retire", "restore"))
        with closing(connect()) as con, con:
            if migration:
                require(con, IMPORT, EDIT if request.endpoint == "schedule_admin.validate_schedule" else PUBLISH)
            plan = store.publication(con, selected, action, effective, clock(), fleet(), context,
                                     legacy_batch=migration, review_errors=body.get("bulk_review") is True)
        if plan["renumbered"] and not reason:
            plan["errors"].append(dict(message="Enter the reason for changing the published flight number."))
        return plan, reason

    def public_plan(plan):
        return {key: plan[key] for key in (
            "effective", "covered", "counts", "sample", "total", "projected", "errors", "warnings", "earliest", "conversions", "retained", "basic_services", "renumbered")}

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
            if plan["legacy_batch"]:
                require(con, IMPORT)
            previous = store.replay(con, auth.current_id(), command)
            return jsonify(previous or store.commit_publication(con, plan, auth.current_id(), clock(), reason, command, context))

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
        with closing(connect()) as con, con:
            con.execute("BEGIN")
            terms = source_terms(con, choosing)
            weekday = 0 if cal.model(terms) == "basic" else cal.bounded(body.get("weekday"), 0, 6, "Operating weekday")
            return jsonify(store.suggest_number(con, terms, choosing["id"], weekday, body.get("parity", "any"), context))

    @bp.get("/catalogue")
    def catalogue():
        with closing(connect()) as con:
            kind = request.args.get("kind")
            query = cal.text(request.args.get("q", ""), 60, "Search").casefold()
            if kind in ("customers", "contracts", "zones"):
                require(con)
                if kind == "zones":
                    return jsonify(matches=[zone for zone in sorted(cal.iana_zones()) if query in zone.casefold()][:24])
                if kind == "contracts":
                    full, grants = permissions(con)
                    if not full and ACMI_VIEW not in grants:
                        return jsonify(matches=[])
                    ref = cal.text(request.args.get("customer_ref", ""), 160, "Customer reference")
                    return jsonify(matches=planning.customer_contracts(con, ref, query))
                return jsonify(matches=planning.customers(con, query))
            if kind == "routes":
                require(con, CREATE)
                return jsonify(planning.route_catalogue(con, context, request.args))
            result = planning.catalogue(context, store.zone_map(con), request.args,
                                        overrides=store.zone_map(con, overrides_only=True) if kind == "airports" else ())
            if kind == "estimate":
                require(con)
                return jsonify(estimate=planning.block_estimate(context, request.args, result["routes"]))
            return jsonify(result)

    @bp.post("/editor-check")
    def editor_check():
        body = g.schedule_body
        if "clock" in body:
            with closing(connect()) as con:
                require_editor(con)
                return jsonify(planning.clock_details(store.zone_map(con), cal.record(body["clock"], "clock details")))
        aircraft = fleet()
        terms = validate(body.get("terms"), aircraft)
        service = cal.text(body.get("service", ""), 32, "Service")
        with closing(connect()) as con, con:
            con.execute("BEGIN")
            require_editor(con)
            return jsonify(planning.draft_check(con, terms, service, context, aircraft, clock(),
                                                brief=body.get("brief") is True))

    @bp.post("/editor-number")
    def editor_number():
        body = g.schedule_body
        document = cal.record(body.get("terms"), "schedule")
        basic = cal.model(document) == "basic"
        weekday = 0 if basic else cal.bounded(body.get("weekday"), 0, 6, "Operating weekday")
        days = [cal.bounded(day,0,6,"Operating weekday") for day in cal.entries(
            body.get("weekdays", [weekday]),1,7,"Operating days")]
        terms = validate({**document, "numbers": {"basic": 1} if basic else {str(day): 1 for day in days}}, fleet(),
                         incomplete=True)
        if not basic and any(not leg["departure"] for leg in terms["legs"]):
            raise ValueError("Set the departure time to check number conflicts.")
        with closing(connect()) as con, con:
            con.execute("BEGIN")
            require_editor(con)
            return jsonify(store.suggest_number(con, terms, cal.text(body.get("service", ""), 32, "Service"),
                                                weekday, body.get("parity", "any"), context, weekdays=days,
                                                block_id=cal.bounded(body["block_id"], 1, 999999999, "Number block")
                                                if body.get("block_id") else None))

    @bp.post("/pair")
    def create_pair():
        body = g.schedule_body
        action = body.get("action")
        if action not in ("suggest", "preview", "create"):
            raise ValueError("Choose suggest, preview or create.")
        aircraft = fleet()
        outbound = validate(body.get("outbound"), aircraft)
        turn = cal.bounded(body.get("turn"), 0, 1440, "Destination turnaround")
        if len(outbound["legs"]) != 1:
            raise ValueError("A paired service has one sector in each direction.")
        with closing(connect()) as con, con:
            con.execute("BEGIN")
            require(con, CREATE)
            zones = store.zone_map(con)
            epoch = store.generation(con)[0]
            if action == "suggest":
                return jsonify(planning.return_suggestion(outbound, zones, turn, clock()))
            inbound = validate(body.get("inbound"), aircraft)
            offset = cal.bounded(body.get("offset"), -2, 7, "Return service-day offset")
            rotation_requested = body.get("rotation") is True
            request_id = cal.text(body.get("request_id", ""), 64, "Pair request ID")
            actor = auth.current_id()
            command = (store.signature(["pair", request_id, outbound, inbound, offset, turn, rotation_requested])
                       if request_id else None)
            if action == "create" and command and (prior := store.replay(con, actor, command)):
                return jsonify(prior), 201
            first = outbound["legs"][0]
            if len(inbound["legs"]) != 1 or (inbound["legs"][0]["origin"], inbound["legs"][0]["destination"]) != (
                    first["destination"], first["origin"]):
                raise ValueError("The return must operate in the opposite direction.")
            result = planning.pair_check(outbound, inbound, zones, offset, turn, clock())
            for terms in (outbound, inbound):
                check = planning.draft_check(con, terms, "", context, aircraft, clock())
                result["errors"].extend(check["errors"])
                result.setdefault("warnings", []).extend(check["warnings"])
            con.commit()
            if action == "preview":
                return jsonify(result)
            if result["errors"]:
                return jsonify(result), 400
            con.execute("BEGIN IMMEDIATE")
            require(con, CREATE)
            if command and (prior := store.replay(con, actor, command)):
                return jsonify(prior), 201
            if store.generation(con)[0] != epoch:
                raise cal.Conflict("The timetable changed. Preview the pair again.")
            now = clock()
            drafts = [store.save_draft(con, actor, now, terms) for terms in (outbound, inbound)]
            for idx, row in enumerate(drafts):
                store.audit(con, row["id"], actor, now, "pair", dict(other_service=drafts[1-idx]["id"]))
            rotation = None
            if rotation_requested:
                require(con, EDIT)
                rotation = uuid4().hex
                start = cal.local_date(outbound["start"])
                end = min(cal.last_date(outbound, start), start + (cal.ROTATION_DAYS - 1) * cal.DAY)
                terms = dict(name=f"{outbound['name'][:70]} · paired rotation", start=outbound["start"], end=end.isoformat(),
                             weekdays=sorted(map(int, outbound["numbers"])), aircraft="", tail="", asset=None, retired=False,
                             legs=[dict(service=row["id"], leg=1, offset=0 if idx == 0 else offset,
                                        turn=0 if idx == 0 else turn) for idx, row in enumerate(drafts)])
                con.execute("INSERT INTO soc_rotation VALUES(?,?,?,?,?)", (rotation, 1, store.encode(terms), actor, now))
                store.audit(con, None, actor, now, "paired_rotation", dict(id=rotation, drafts=[r["id"] for r in drafts]))
            result = dict(drafts=drafts, rotation=rotation)
            if command:
                store.receipt(con, actor, command, result)
            return jsonify(result), 201

    def legacy_publication(con, body, report, aircraft, actor, now, command):
        action = body["action"]
        reason = cal.text(body.get("reason", ""), 300, "Publication reason", required=True)
        chosen = [dict(id=row["service"], version=row["version"]) for row in report["rows"] if row.get("publishable")]
        if not chosen:
            raise ValueError("There are no validated migration drafts to publish.")
        con.commit()
        plan = store.publication(con, chosen, "publish", store.today(now).isoformat(), now, aircraft, context,
                                 legacy_batch=True)
        claim = [plan["fingerprint"], reason]
        if action == "validate_publication":
            return jsonify(count=len(chosen), effective=plan["effective"], errors=plan["errors"],
                           warnings=plan["warnings"], token=None if plan["errors"] else seal("legacy-publish", claim))
        if body.get("confirmed") is not True or unseal(body.get("token"), "legacy-publish") != claim or plan["errors"]:
            raise cal.Conflict("Review and explicitly confirm the current bulk publication preview.")
        store.stage_publication(plan, reason)
        con.execute("BEGIN IMMEDIATE")
        require(con, IMPORT, CREATE, PUBLISH)
        if previous := store.replay(con, actor, command):
            return jsonify(previous)
        return jsonify(store.commit_publication(con, plan, actor, clock(), reason, command, context))

    def retired_aircraft_remediation(con, body, actor, now, command):
        require(con, IMPORT, EDIT, PUBLISH)
        preview = body["action"] == "preview_remediation"
        if not preview and (previous := store.replay(con, actor, command)):
            return jsonify(previous)
        reason = cal.text(body.get("reason", ""), 300, "Remediation reason", required=True)
        report, changes = schedule_basic.retirement_remediation(con, context, fleet(), now)
        claim = [store.signature([report, changes]), reason]
        if preview:
            return jsonify(**report, token=seal("legacy-retirement", claim) if changes else None)
        if body.get("confirmed") is not True or unseal(body.get("token"), "legacy-retirement") != claim:
            raise cal.Conflict("Review and explicitly confirm the current aircraft remediation preview.")
        result = schedule_basic.apply_retirement_remediation(con, changes, actor, now, reason)
        return jsonify(store.receipt(con, actor, command, result))

    @bp.post("/legacy-migration")
    def legacy_migration():
        body = g.schedule_body
        action = body.get("action")
        if action not in ("preview", "apply", "repair", "confirm_mapping", "validate_publication", "publish_all",
                          "preview_remediation", "remediate"):
            raise ValueError("Choose a supported legacy migration action.")
        actor, now = auth.current_id(), clock()
        with closing(connect()) as con, con:
            read_first = action in ("preview", "validate_publication", "publish_all", "preview_remediation")
            con.execute("BEGIN" if read_first else "BEGIN IMMEDIATE")
            command = store.signature(["legacy_basic", body])
            if action in ("preview_remediation", "remediate"):
                return retired_aircraft_remediation(con, body, actor, now, command)
            require(con, IMPORT, CREATE)
            if action in ("confirm_mapping", "validate_publication", "publish_all"):
                require(con, PUBLISH)
            if action not in ("preview", "validate_publication") and (previous := store.replay(con, actor, command)):
                return jsonify(previous)
            aircraft = fleet()
            report, drafts = schedule_basic.migration(con, context, aircraft, now)
            if action in ("validate_publication", "publish_all"):
                return legacy_publication(con, body, report, aircraft, actor, now, command)
            fingerprint = store.signature([report, drafts, store.generation(con), store.draft_generation(con)])
            if action == "preview":
                return jsonify(**report, token=seal("legacy-basic", fingerprint))
            if unseal(body.get("token"), "legacy-basic") != fingerprint:
                raise cal.Conflict("The source catalogue or SOC changed. Preview the migration again.")
            if action == "confirm_mapping":
                key = cal.text(body.get("route"), 24, "Legacy route", required=True)
                service = cal.text(body.get("service"), 32, "SOC service", required=True)
                reason = cal.text(body.get("reason"), 300, "Mapping decision", required=True)
                schedule_basic.confirm_mapping(con, context, now, actor, key, service, reason)
                return jsonify(store.receipt(con, actor, command, dict(route=key, service=service)))
            if action == "repair":
                key = cal.text(body.get("route"), 24, "Legacy route", required=True)
                row = next((r for r in report["rows"] if r["route"] == key and r["status"] == "invalid"), None)
                if not row or row.get("service"):
                    raise ValueError("Choose an invalid source record without a migration draft.")
                types = cal.entries(body.get("aircraft"), 1, 25, "Aircraft types")
                reason = cal.text(body.get("reason"), 300, "Aircraft correction reason", required=True)
                corrected, ready = schedule_basic.migration(con, context, aircraft, now, corrections={key: types})
                if key not in ready:
                    issue = next(r for r in corrected["rows"] if r["route"] == key)
                    raise ValueError(issue.get("detail") or "The selected aircraft do not resolve the source issue.")
                drafts = {key: ready[key]}
                store.audit(con, None, actor, now, "legacy_aircraft_correction",
                            dict(source=key, previous=row["aircraft"], aircraft=types, reason=reason))
            prepared = schedule_basic.prepare(con, drafts, actor, now)
            return jsonify(store.receipt(con, actor, command, dict(drafts=prepared, count=len(prepared))))

    @bp.post("/convert")
    def convert_routes():
        body = g.schedule_body
        keys = [cal.text(k, 24, "Route ID") for k in cal.entries(body.get("routes"), 1, cal.MAX_BATCH, "Routes")]
        if len(set(keys)) != len(keys) or any(key not in context["routes"] for key in keys):
            raise ValueError("Choose unique existing routes.")
        shared = cal.record(body.get("terms"), "common schedule fields")
        days = {str(cal.bounded(d, 0, 6, "Weekday")) for d in cal.entries(body.get("days"), 1, 7, "Operating days")}
        aircraft = fleet()
        generation = body.get("numbers")
        if generation not in ("legacy", "range", "blank"):
            raise ValueError("Choose a flight-number strategy.")
        with closing(connect()) as con, con:
            con.execute("BEGIN")
            require(con, CREATE)
            epoch = store.generation(con)[0]
            blocks, occupied = store.policies(con), store.occupied_pac(con, context)
            drafted, rows = [], []
            overrides = cal.record(body.get("overrides", {}), "route overrides")
            if overrides.keys() - set(keys):
                raise ValueError("Apply changes only to the selected routes.")
            next_number = cal.bounded(body.get("first"), 1, 999999, "First flight number") if generation == "range" else None
            for key in keys:
                route = planning.route_option(context["routes"][key])
                changes = cal.record(overrides.get(key, {}), "route override")
                types = [t for t in route["types"] if t in aircraft and not aircraft[t].get("retired")]
                terms = validate(dict(shared, name_mode="auto", numbers={}, legs=[dict(
                    origin=route["origin"], destination=route["destination"], route=key,
                    departure=changes.get("departure", body.get("departure") or ""),
                    block=route["minutes"], types=types)]), aircraft, incomplete=True)
                n = None
                if generation == "legacy" and key.startswith(terms["namespace"]) and key[len(terms["namespace"]):].isdigit():
                    n = int(key[len(terms["namespace"]):])
                elif generation == "range":
                    for candidate in range(next_number, min(next_number+2000, 1000000)):
                        if any(b["namespace"] == terms["namespace"] and not b["reserved"]
                               and b["first"] <= candidate <= b["last"] for b in blocks) and not store.number_problem(
                                   terms, candidate, blocks, occupied):
                            n, next_number = candidate, candidate + 1
                            break
                if "number" in changes:
                    n = cal.bounded(changes["number"], 1, 999999, "Flight number") if changes["number"] else None
                if n and not store.number_problem(terms, n, blocks, occupied):
                    terms["numbers"] = {d:n for d in days}
                issues = []
                if not terms["legs"][0]["departure"]:
                    issues.append("Departure time required")
                if not terms["numbers"]:
                    issues.append("Confirm operating-day flight numbers")
                else:
                    related = store._candidate_ids(con, [terms])
                    if related and not terms["legs"][0]["departure"]:
                        issues.append("Check the number against dated services after entering a time")
                    elif terms["legs"][0]["departure"]:
                        check = planning.draft_check(con, terms, "", context, aircraft, clock())
                        issues.extend(dict.fromkeys(r["message"] for r in check["errors"]))
                rows.append(dict(route=route, numbers=terms["numbers"], issues=issues,
                                 departure=terms["legs"][0]["departure"]))
                drafted.append(terms)
            con.commit()
            fingerprint = store.signature([keys, drafted, epoch, rows])
            if body.get("action") == "preview":
                return jsonify(rows=rows, token=seal("convert", fingerprint))
            if body.get("action") != "apply" or unseal(body.get("token"), "convert") != fingerprint:
                raise cal.Conflict("Review the current route conversion preview before saving drafts.")
            command = store.signature([body.get("token"), keys])
            con.execute("BEGIN IMMEDIATE")
            require(con, CREATE)
            if result := store.replay(con, auth.current_id(), command):
                return jsonify(result)
            if store.generation(con)[0] != epoch:
                raise cal.Conflict("The timetable changed. Preview the routes again.")
            drafts = [store.save_draft(con, auth.current_id(), clock(), terms) for terms in drafted]
            return jsonify(store.receipt(con, auth.current_id(), command, dict(drafts=drafts, count=len(drafts))))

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
            con.execute("DELETE FROM soc_positioning_number WHERE expires IS NOT NULL AND expires<=?",(clock(),))
            if store.generation(con)[0] != cal.bounded(body.get("epoch"), 0, 999999999, "Policy version"):
                raise cal.Conflict("Scheduling policy changed. Reload and try again.")
            if mode == "zone":
                con.execute("""INSERT INTO soc_airport_zone VALUES(:airport,:zone)
                               ON CONFLICT(airport) DO UPDATE SET zone=excluded.zone""", entry)
            elif mode == "remove_range":
                if con.execute("SELECT 1 FROM soc_positioning_number WHERE block=:id",entry).fetchone():
                    raise ValueError("Release this block's positioning reservations before removing it.")
                con.execute("DELETE FROM soc_number_block WHERE id=:id", entry)
            else:
                if entry["id"] and con.execute("""SELECT 1 FROM soc_positioning_number WHERE block=:id
                        AND (number<:first OR number>:last OR :namespace<>'PAC' OR :reserved<>1
                             OR :label<>'Unscheduled Positioning and Ferry'
                             OR (:parity='odd' AND number%2=0) OR (:parity='even' AND number%2=1))""",entry).fetchone():
                    raise ValueError("The change conflicts with existing positioning reservations.")
                if entry["reserved"] and con.execute("""SELECT 1 FROM soc_acmi_block
                        WHERE namespace=:namespace AND released IS NULL AND first<=:last AND last>=:first""",
                        entry).fetchone():
                    raise ValueError("This reservation overlaps a confirmed ACMI allocation.")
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
            return jsonify(epoch=store.generation(con)[0], zones=store.zone_map(con, overrides_only=True), blocks=soc_positioning_numbers.describe_blocks(con, store.policies(con, include_acmi=False), context, clock()))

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
            if request.args.get("format") == "legacy":
                first = cal.local_date(request.args.get("start") or store.today(clock()).isoformat()).isoformat()
                departure = request.args.get("departure", "")
                if departure:
                    cal.clock(departure)
                entries = list(planning.legacy_export(con, context, fleet(), first, departure))
                output = BytesIO()
                with ZipFile(output, "w", ZIP_DEFLATED) as archive:
                    for offset in range(0, len(entries), cal.MAX_BATCH):
                        archive.writestr(f"pac-legacy-{offset // cal.MAX_BATCH + 1:02}.csv",
                                         schedule_csv.write(entries[offset:offset + cal.MAX_BATCH]))
                return Response(output.getvalue(), mimetype="application/zip",
                                headers={"Content-Disposition": 'attachment; filename="pac-legacy-schedules.zip"'})
            if request.args.get("format") == "timetable":
                full_range = request.args.get("scope") == "range"
                result = store.timetable(con, request.args, clock(), 200 if full_range else 75, commercial=True)
                if full_range and result["next"]:
                    raise ValueError("The date range exceeds 200 sectors. Narrow the dates or export individual pages.")
                return csv_response(schedule_csv.write_timetable(result["sectors"]), "pac-timetable.csv")
            full_filter = request.args.get("scope") == "filtered"
            filters = dict(request.args, page=1) if full_filter else request.args
            result = store.summary_query(con, filters, True, clock(), page_size=2500 if full_filter else 25,
                                         airports=context["airports"])
            if full_filter and result["more"]:
                raise ValueError("The filter matches more than 2,500 schedules. Refine the filter or export by page.")
            return csv_response(schedule_csv.write((row["id"], store.equipment_terms(con, row["id"], row["terms"]))
                                                   for row in result["services"]), "pac-schedules.csv")

    def import_number_rows(entry, proposed, problems, unresolved):
        terms = entry["terms"]
        service, prefix = "csv:" + entry["key"], terms["namespace"]
        result = []
        for number in dict.fromkeys(terms["numbers"].values()):
            days = [day for day, value in terms["numbers"].items() if value == number]
            resolved = proposed.get(days[0])
            slot = service, number
            result.append(dict(requested=f"{prefix}{number}", proposed=f"{prefix}{resolved}" if resolved is not None else None,
                               days=[cal.WEEKDAYS[int(day)] for day in days if day != "basic"],
                               reason=problems.get(slot), unresolved=unresolved.get(slot)))
        return result

    def import_preview(con, parsed, errors, source, aircraft, resolve):
        con.execute("BEGIN")
        require(con, IMPORT, CREATE)
        epoch, _ = store.generation(con)
        draft_epoch = store.draft_generation(con)
        entries = store.import_matches(con, parsed)
        new = [row for row in entries if row["status"] == "new"]
        today = store.today(clock())
        cal.check_projection_size([row["terms"] for row in new], today)
        planner = schedule_bulk.NumberPlan(con, context, today.isoformat(), None,
                                          namespaces={row["terms"]["namespace"] for row in new})
        findings, warnings, projected, eligible = list(errors), [], {}, []
        for row in new:
            terms = row["terms"]
            service = "csv:" + row["key"]
            try:
                store.check_model_policy(con, terms, None)
                aircraft_types, notices = cal.suitable_types(terms, context["airports"], aircraft, context["distance"], context["routes"])
                warnings.extend({"row": row["row"], "message": notice} for notice in notices)
                complete = bool(terms["numbers"]) and (cal.model(terms) == "basic" or all(leg["departure"] for leg in terms["legs"]))
                compiled, problems = cal.calendar(terms, planner.zones, aircraft_types, first=today) if complete else ([], [])
                if problems:
                    findings.append(dict(row=row["row"], field="departure", message=problems[0]["message"]))
                    continue
                projected[service] = [dict(sector, service=service) for sector in compiled]
                if overlapping := store._collisions(projected[service], []):
                    findings.append(dict(row=row["row"], field="weekday_numbers", status="conflicting",
                                         message=overlapping[0]["message"]))
                    continue
                eligible.append(row)
            except ValueError as exc:
                findings.append(dict(row=row["row"], field="types/divisions", message=str(exc)))
        assignments, number_problems, unresolved = schedule_bulk.resolve_import_numbers(
            con, planner, eligible, projected, enabled=resolve)
        reviewed = {}
        for row in eligible:
            service, terms = "csv:" + row["key"], row["terms"]
            numbers = {}
            for day, number in terms["numbers"].items():
                if (service, number) in assignments:
                    numbers[day] = assignments[service, number]
            if len(numbers) == len(terms["numbers"]):
                reviewed[row["row"]] = dict(terms, numbers=numbers)
            else:
                for number in dict.fromkeys(terms["numbers"].values()):
                    slot = service, number
                    if slot in unresolved:
                        original = number_problems[slot]
                        prefix = f"{terms['namespace']}{number}"
                        message = f"{prefix} {original}" if original.startswith("is ") else f"{prefix} · {original}"
                        findings.append(dict(row=row["row"], field="weekday_numbers", status="conflicting",
                                             message=f"{message} {unresolved[slot]}"))
        statuses = {row["row"]: row.get("status", "invalid") for row in findings}
        rows, identical = [], {}
        for entry in entries:
            terms, line = entry["terms"], entry["row"]
            status = statuses.get(line, entry["status"])
            service = "csv:" + entry["key"]
            matched = entry["matched_terms"]
            if matched is not None:
                identical[str(line)] = matched["numbers"]
                proposed = matched["numbers"]
            else:
                proposed = {day: assignments[service, number] for day, number in terms["numbers"].items()
                            if (service, number) in assignments}
            renumbered = status == "new" and terms["numbers"] != proposed
            rows.append(dict(key=entry["key"], row=line, status=status, existing=entry["existing"],
                             name=terms["name"], origin=terms["legs"][0]["origin"], destination=terms["legs"][-1]["destination"],
                             unresolved=(["Departure time"] if cal.model(terms) == "advanced" and any(not leg["departure"] for leg in terms["legs"]) else [])
                                        + (["Flight number"] if not terms["numbers"] else []),
                             season=[terms["start"], terms["end"]], renumbered=renumbered,
                             numbers=import_number_rows(entry, proposed, number_problems, unresolved)))
        parsed_lines = {row["row"] for row in rows}
        rows.extend(dict(row=line, status=status) for line, status in statuses.items() if line not in parsed_lines)
        counts = dict(created=0, new=len(reviewed), reassigned=sum(row.get("renumbered", False) for row in rows),
                      unchanged=sum(r["status"].startswith("identical_") or r["status"] == "duplicate_in_file" for r in rows),
                      skipped=sum(r["status"] == "modified" for r in rows),
                      conflicting=sum(r["status"] == "conflicting" for r in rows),
                      invalid=sum(r["status"] == "invalid" for r in rows))
        preview = dict(count=counts["new"], services=[terms["name"] for terms in reviewed.values()],
                       rows=sorted(rows, key=lambda r: r["row"]), summary=counts, errors=findings, warnings=warnings,
                       partial=bool(counts["new"] and counts["conflicting"] and not counts["invalid"]))
        # Active operational claims and programme updates can change without a SOC draft epoch.
        keys = {(terms["namespace"], number) for terms in reviewed.values() for number in terms["numbers"].values()}
        claims = {key: planner.claims.get(key, []) for key in keys}
        numbering_policy = store.signature([sorted(planner.occupied), planner.blocks, store.model_policy(con)])
        fingerprint = store.signature([source, parsed, resolve, epoch, today.isoformat(), store.signature(aircraft), numbering_policy])
        con.commit()
        return preview, reviewed, identical, (epoch, draft_epoch), fingerprint, claims, numbering_policy

    @bp.post("/import")
    def csv_import():
        body = g.schedule_body
        source, mode = body.get("csv"), body.get("action")
        aircraft = fleet()
        if mode not in ("preview", "apply"):
            raise ValueError("Choose preview or apply.")
        token, actor = body.get("token"), auth.current_id()
        frozen = unseal(token, "import-v3") if mode == "apply" else None
        resolve = body.get("resolve_conflicts", frozen[1] if frozen else True)
        if type(resolve) is not bool:
            raise ValueError("Choose whether to resolve flight-number conflicts automatically.")
        skip = body.get("skip_conflicts") is True
        command = store.signature([token, source, resolve, skip]) if frozen else None
        with closing(connect()) as con:
            if command and (previous := store.replay(con, actor, command)):
                require(con, IMPORT, CREATE)
                return jsonify(previous)
            parsed, errors = schedule_csv.parse(source, lambda terms, **options: validate(terms, aircraft, **options))
            if len(parsed) > cal.MAX_BATCH:
                raise ValueError(f"Import at most {cal.MAX_BATCH} distinct services.")
            by_line = {row["row"]: row for row in parsed}
            for _ in range(2):
                with con:
                    plan, reviewed, identical, epochs, fingerprint, claims, numbering_policy = import_preview(
                        con, parsed, errors, source, aircraft, resolve)
                    excluded = [row["row"] for row in plan["rows"] if row["status"] == "conflicting"]
                    numbers = {str(line): store.signature(terms["numbers"]) for line, terms in reviewed.items()}
                    allowed = not plan["errors"] or plan["partial"]
                    if mode == "preview":
                        token = seal("import-v3", [fingerprint, resolve, numbers, excluded]) if allowed else None
                        return jsonify(**plan, token=token)
                    if frozen[3] and not skip:
                        raise cal.Conflict("Confirm that the unresolved services will be excluded from this import.")
                    original = frozen[2]
                    if (not allowed or frozen[0] != fingerprint or excluded != frozen[3]
                            or any(original.get(line) != digest for line, digest in numbers.items())
                            or any(line not in identical or store.signature(identical[line]) != original[line]
                                   for line in original.keys() - numbers.keys())):
                        raise cal.Conflict("The reviewed import or flight-number availability changed. Run the dry run again.")
                    con.execute("BEGIN IMMEDIATE")
                    require(con, IMPORT, CREATE)
                    if previous := store.replay(con, actor, command):
                        return jsonify(previous)
                    current_claims = store.operational_number_claims(con) if claims else {}
                    policy_now = store.signature([sorted(store.occupied_pac(con, context)), store.policies(con), store.model_policy(con)])
                    if ((store.generation(con)[0], store.draft_generation(con)) != epochs
                            or policy_now != numbering_policy
                            or any(current_claims.get(key, []) != held for key, held in claims.items())):
                        con.rollback()
                        continue
                    drafts = []
                    for line, terms in reviewed.items():
                        row = by_line[line]
                        provenance = dict(key=row["key"], requested=store._import_signature(row["terms"]))
                        if row["terms"]["numbers"] != terms["numbers"]:
                            provenance.update(previous=row["terms"]["numbers"], proposed=terms["numbers"])
                        saved = store.save_draft(con, actor, clock(), terms, csv_source=provenance)
                        con.execute("INSERT INTO soc_import_source VALUES(?,?)", (row["key"], saved["id"]))
                        drafts.append(saved)
                    plan["summary"]["created"] = len(drafts)
                    return jsonify(store.receipt(con, actor, command, dict(plan, drafts=drafts, count=len(drafts))))
        raise cal.Conflict("The schedule list is changing. Run the dry run again.")

    @bp.get("/rotations")
    def rotations():
        with closing(connect()) as con, con:
            con.execute("BEGIN")
            include_tail = detailed(con)
            rows = [dict(r, terms=json.loads(r["terms"])) for r in con.execute(
                "SELECT id,version,terms FROM soc_rotation ORDER BY updated_at DESC,id LIMIT 100")]
            released = store.rotation_releases(con, {leg["service"] for row in rows for leg in row["terms"]["legs"]})
            execution = {row["rotation"]: dict(row) for row in con.execute("""SELECT i.rotation,
                COUNT(DISTINCT i.id) AS allocations,
                COALESCE(SUM(CASE WHEN e.status='completed' THEN e.payload ELSE 0 END),0) AS flown_sector_lbs
                FROM soc_rotation_instance i JOIN soc_rotation_execution e ON e.instance=i.id
                WHERE i.rotation IN (SELECT value FROM json_each(?)) GROUP BY i.rotation""",
                (store.encode([row["id"] for row in rows]),))} if include_tail else {}
        visible = []
        for row in rows:
            terms = row["terms"]
            row["status"] = operations.status(terms)
            row["execution"] = execution.get(row["id"])
            if terms.get("draft"):
                row["has_draft"] = True
                if include_tail:
                    row["terms"] = terms["draft"]
            terms.pop("draft", None)
            sources = {leg["service"]: released.get(leg["service"]) for leg in terms["legs"]}
            row["pending"] = any(version is None for version in sources.values())
            row["needs_review"] = row["pending"] or terms.pop("reviewed_releases", None) != sources
            if not include_tail:
                if row["status"] != "published" and (terms["retired"] or row["pending"] or row["status"] != "planning"):
                    continue
                for k in ("asset", "tail"):
                    terms.pop(k, None)
            visible.append(row)
        return jsonify(rotations=visible)

    @bp.post("/rotation")
    def rotation():
        body = g.schedule_body
        mode = body.get("action")
        if mode in ("legacy_sources", "legacy_preview", "legacy_convert"):
            create = mode == "legacy_convert"
            with closing(connect()) as con, con:
                con.execute("BEGIN IMMEDIATE" if create else "BEGIN")
                require(con, EDIT)
                if mode == "legacy_sources":
                    return jsonify(programmes=legacy_otto_rotations.conversion_sources(con))
                return jsonify(legacy_otto_rotations.conversion(con, context, body, auth.current_id(), clock(), create=create))
        if mode == "suggest":
            with closing(connect()) as con, con:
                con.execute("BEGIN")
                require(con, EDIT)
                choices = selection(body, cal.MAX_LEGS)
                return jsonify(planning.rotation_seed(con, {row["id"]:source_terms(con,row) for row in choices}, clock()))
        if mode not in ("preview", "save", "retire", "publish", "deactivate", "archive", "duplicate"):
            raise ValueError("Choose a rotation action.")
        operational = body.get("operational") is True or mode in ("publish", "deactivate", "archive", "duplicate")
        if operational:
            grants = (PUBLISH,) if mode == "publish" else (RETIRE,) if mode in ("deactivate", "archive") else ()
            with closing(connect()) as con:
                require(con, EDIT, *grants)
            return operational_rotation(body, mode, grants)
        rid = cal.text(body.get("id", ""), 32, "Rotation ID")
        with closing(connect()) as con, con:
            con.execute("BEGIN")
            epoch, _ = store.generation(con)
            old = con.execute("SELECT * FROM soc_rotation WHERE id=?", (rid,)).fetchone() if rid else None
            if rid and (not old or old["version"] != body.get("version")):
                raise cal.Conflict("The rotation changed. Reload it before editing.")
            if old and "status" in json.loads(old["terms"]):
                raise cal.Conflict("Use the operational rotation editor to update this rotation.")
            if mode == "retire":
                if not old:
                    raise ValueError("Choose a rotation to retire.")
                terms = dict(json.loads(old["terms"]), retired=True)
            else:
                terms = store.rotation_terms(con, cal.record(body.get("terms"), "rotation"), fleet())
            if mode != "retire":
                services = {leg["service"] for leg in terms["legs"]}
                releases = store.rotation_releases(con, services)
                terms["reviewed_releases"] = {service: releases.get(service) for service in services}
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

    def operational_rotation(body, action, grants):
        rid = cal.text(body.get("id", ""), 32, "Rotation ID")
        now, actor = clock(), auth.current_id()
        aircraft = fleet()
        resolver = context["rotation_equipment"](aircraft)
        with closing(connect()) as con, con:
            con.execute("BEGIN" if action == "preview" else "BEGIN IMMEDIATE")
            require(con, EDIT, *grants)
            old = con.execute("SELECT * FROM soc_rotation WHERE id=?", (rid,)).fetchone() if rid else None
            if rid and (not old or old["version"] != body.get("version")):
                raise cal.Conflict("The rotation changed. Reload it before editing.")
            saved = json.loads(old["terms"]) if old else {}
            current = operations.status(saved)
            if current == "archived" and action not in ("preview", "duplicate"):
                raise ValueError("Duplicate this archived rotation to reuse it.")
            if action in ("deactivate", "archive"):
                if not old or action == "deactivate" and current != "published":
                    raise ValueError("Choose a published rotation to deactivate.")
                terms = dict(saved.get("draft", saved), status="inactive" if action == "deactivate" else "archived")
                terms["retired"] = action == "archive"
                result = {}
            else:
                data = body.get("terms")
                terms = store.rotation_terms(con, cal.record(data, "rotation"), aircraft, operational=True)
                if saved.get("legacy_source") and action != "duplicate":
                    terms.update(legacy_source=saved["legacy_source"], aircraft_types=saved["aircraft_types"])
                result = operations.report(con, terms, aircraft, resolver,
                                           payload=context["rotation_payload"])
                if action == "preview":
                    return jsonify(result)
                if action == "publish":
                    if not result["days"] or result["warnings"]:
                        raise ValueError(result["warnings"][0] if result["warnings"] else "Choose an operating date.")
                    operations.check_publication(con, rid, terms, aircraft, resolver)
                    terms["status"] = "published"
                elif action == "duplicate":
                    rid, old = "", None
                    terms.update(name=(terms["name"][:83] + " (copy)"), status="draft")
                elif current == "published":
                    terms = dict(saved, draft=terms)
                else:
                    terms["status"] = "draft"
                sources = {leg["service"] for leg in terms["legs"]}
                releases = store.rotation_releases(con, sources)
                terms["reviewed_releases"] = {service: releases.get(service) for service in sources}
            rid = rid or uuid4().hex
            version = old["version"] + 1 if old else 1
            if old:
                con.execute("UPDATE soc_rotation SET version=?,terms=?,updated_by=?,updated_at=? WHERE id=?",
                            (version, store.encode(terms), actor, now, rid))
            else:
                con.execute("INSERT INTO soc_rotation VALUES(?,?,?,?,?)", (rid, version, store.encode(terms), actor, now))
            store.changed(con)
            store.audit(con, None, actor, now, f"rotation_{action}", dict(id=rid, version=version))
            return jsonify(id=rid, version=version, status=operations.status(terms), **result)

    app.register_blueprint(bp)
