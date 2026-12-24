"""Public artifact delivery and isolated CEO publication administration."""
from collections import defaultdict
from datetime import datetime, timezone
from hashlib import sha256
from threading import BoundedSemaphore

from flask import Blueprint, jsonify, make_response, render_template, request, session
from itsdangerous import BadData, URLSafeTimedSerializer
import sqlite3

import auth
import earnings_reports as earnings
import finance_reporting as finance
from investor_store import Conflict, Store, StoreError
import schedule_operations
import staff_roles

ADMIN_PATH = "/api/staff/finance/publications"
MONEY = {"USD", "USD/hr"}
BODY_LIMIT = 32_768


class Unauthorized(Exception):
    def __init__(self, status):
        self.status = status


def ordered(state):
    active = [(key, record) for key, record in state["reports"].items() if record["ref"]]
    return sorted(active, key=lambda pair: pair[0], reverse=True)


def format_number(value, unit):
    if value is None:
        return "N/A"
    if unit == "types":
        return ", ".join(value)
    if unit in MONEY:
        sign = "−" if value < 0 else ""
        return f"{sign}${abs(value):,.2f}" + ("/hr" if unit == "USD/hr" else "")
    if unit == "%":
        return f"{value:,.2f}%"
    return f"{value:,.2f}".rstrip("0").rstrip(".") if type(value) is float else f"{value:,}"


def present_report(report, state):
    if not report:
        return None
    public = {**report, "title": earnings.label(report["key"]),
              "dates": earnings.dates(report["key"])}
    # Former editions stay private after explicit correction or withdrawal.
    # This can suppress a comparison, but never changes the approved figures.
    public["comparisons"] = [prior for prior in report["comparisons"] if (
        (active := state["reports"].get(prior["key"])) and active["ref"] and active["revision"] == prior["revision"])]
    return public


def period_history(state, key):
    quarterly = "-Q" in key
    pairs = [(name, item["summary"]) for name, item in ordered(state)
             if ("-Q" in name) == quarterly and name <= key and item["summary"]]
    return list(reversed(pairs[:8]))


def _draft_response(entry):
    return None if entry is None else {"token": entry["token"], "based_on": entry["based_on"],
                                       "eligible": list(entry["source"]["metrics"]), "report": entry["report"]}


def _project(source, selected, commentary, correction, state, store, now):
    selected = earnings.validate_selection(selected)
    if not set(selected) <= source["metrics"].keys():
        raise ValueError("Select metrics in the generated draft.")
    report = {**source, "metrics": {k: source["metrics"][k] for k in selected},
              "quarters": [{**row, "metrics": {k: row["metrics"][k] for k in selected if k in row["metrics"]}}
                           for row in source["quarters"]],
              "commentary": earnings.text(commentary, earnings.COMMENT_LIMIT, "Commentary"),
              "correction": earnings.text(correction, earnings.REASON_LIMIT, "Correction explanation")}
    report["comparisons"] = earnings.comparisons(report, lambda key: store.active(state, key), now)
    return report


def register(app, database, root, settings, fleet_types):
    store = Store(root)
    admin = Blueprint("staff_earnings", __name__)
    public = Blueprint("public_earnings", __name__)
    generation_slot = BoundedSemaphore(1)
    signer = URLSafeTimedSerializer(app.secret_key, salt="pac-investor-publication-v1")

    def authorized(con=None):
        if not session.get("pid"):
            raise Unauthorized(401)
        if con is None:
            with finance.snapshot(database()) as (connection, _):
                return authorized(connection)
        pilot = auth.session_pilot(con)
        if not pilot:
            raise Unauthorized(401)
        if not staff_roles.can_administer(con, pilot["id"]):
            raise Unauthorized(403)
        return pilot["id"]

    def csrf_scope(pid):
        return [pid, session.get("pilot_subject"), session.get("hoppie_csrf_scope")]

    def valid_token(pid):
        try:
            return (bool(session.get("hoppie_csrf_scope")) and auth.same_origin_browser_request(app)
                    and signer.loads(request.headers.get("X-PAC-Publication", ""), max_age=3600) == csrf_scope(pid))
        except BadData:
            return False

    @admin.after_request
    def private_response(response):
        response.headers["Cache-Control"] = "private, no-store"
        return response

    def admin_call(action):
        try:
            return action(authorized())
        except Unauthorized as exc:
            return jsonify(error="An active CEO Site Administrator website session is required."), exc.status
        except Conflict as exc:
            return jsonify(error=str(exc)), 409
        except ValueError as exc:
            return jsonify(error=str(exc)), 400
        except (StoreError, OSError, finance.Unavailable, sqlite3.Error):
            app.logger.warning("Investor Relations publication operation unavailable.")
            return jsonify(error="Publication data is temporarily unavailable. Refresh before retrying."), 503

    @admin.get(ADMIN_PATH)
    def publications():
        def execute(pid):
            state = store.manifest()
            rows, next_page = store.history(state, request.args.get("cursor"))
            records = {key: {k: row[k] for k in ("revision", "at")} | {"active": bool(row["ref"])}
                       for key, row in state["reports"].items()}
            return jsonify(csrf=signer.dumps(csrf_scope(pid)), metrics=earnings.METRICS,
                           publications=records, drafts=store.drafts(), history=rows, cursor=next_page)

        return admin_call(execute)

    @admin.get(ADMIN_PATH + "/<key>")
    def publication(key):
        def execute(_pid):
            if not earnings.KEY.fullmatch(key):
                raise ValueError("Invalid fiscal period.")
            state = store.manifest()
            if request.args.to_dict() == {"preview": "1"}:
                entry = store.draft(key)
                if not entry:
                    return jsonify(error="Draft unavailable."), 404
                report = {**entry["report"], "revision": entry["based_on"] + 1, "published_at": ""}
                return render_template("investor_relations.html", report=present_report(report, state), archive={},
                                       draft=True, history=[], detail="", metrics=earnings.METRICS,
                                       coverage=earnings.COVERAGE, format_number=format_number,
                                       disclaimer=earnings.DISCLAIMER)
            if set(request.args) == {"revision"}:
                report = store.revision(state, request.args["revision"])
                return (jsonify(report=report), 200) if report and report["key"] == key else (jsonify(error="Revision unavailable."), 404)
            if request.args:
                raise ValueError("Unknown publication request.")
            return jsonify(draft=_draft_response(store.draft(key)), published=store.active(state, key),
                           revision=state["reports"].get(key, {}).get("revision", 0))

        return admin_call(execute)

    @admin.post(ADMIN_PATH + "/<key>")
    def publication_action(key):
        def execute(pid):
            if not valid_token(pid):
                return jsonify(error="Refresh Publications before submitting an action."), 403
            if not request.is_json or not 0 < (request.content_length or 0) <= BODY_LIMIT:
                return jsonify(error="Publication requests must be bounded JSON."), 400
            body = request.get_json(silent=True)
            if not isinstance(body, dict) or not earnings.KEY.fullmatch(key):
                raise ValueError("Choose a valid action and fiscal period.")
            action = body.get("action")
            fields = {
                "generate": {"action", "token"},
                "edit": {"action", "token", "metrics", "commentary", "correction"},
                "delete": {"action", "token", "confirm"},
                "publish": {"action", "token", "confirm", "revision"},
                "withdraw": {"action", "confirm", "revision", "reason"},
            }
            if not isinstance(action, str) or action not in fields or set(body) != fields[action]:
                raise ValueError("Unknown publication action or fields.")
            if action in {"delete", "publish", "withdraw"} and body["confirm"] != key:
                raise ValueError("Confirm the exact fiscal period before continuing.")
            token = body.get("token")
            now = datetime.now(timezone.utc)
            if action == "generate":
                return generate(pid, key, token, now)
            with store.lock():
                # Recheck after acquiring the publication lock. Generation
                # also rechecks after its separate, potentially slower read.
                authorized()
                state = store.manifest()
                if action == "edit":
                    entry = store.draft(key)
                    store.expect_draft(entry, token)
                    if not entry:
                        raise Conflict("Generate a draft first.")
                    source = entry["source"]
                    report = _project(source, body["metrics"], body["commentary"], body["correction"], state, store, now)
                    saved = store.save_draft(key, source, report, token, entry["based_on"])
                    return jsonify(draft=_draft_response(saved))
                if action == "delete":
                    store.discard_draft(key, token)
                    return jsonify(ok=True)
                if type(body["revision"]) is not int:
                    raise ValueError("Confirm the expected edition.")
                if action == "publish":
                    earnings.fiscal_period(key, now)
                    if body["revision"] != state["reports"].get(key, {}).get("revision", 0) + 1:
                        raise Conflict("Edition changed. Review it again.")
                    return jsonify(published=store.publish(key, token, pid))
                reason = earnings.text(body["reason"], earnings.REASON_LIMIT, "Withdrawal explanation")
                if not reason:
                    raise ValueError("Enter a withdrawal explanation.")
                store.withdraw(key, body["revision"], reason, pid)
                return jsonify(ok=True)

        return admin_call(execute)

    def generate(pid, key, token, now):
        entry = store.draft(key)
        store.expect_draft(entry, token)
        revision = store.manifest()["reports"].get(key, {}).get("revision", 0)
        earnings.fiscal_period(key, now)
        if not generation_slot.acquire(blocking=False):
            raise Conflict("Another earnings draft is being generated. Try again shortly.")
        try:
            with finance.snapshot(database()) as (con, objects):
                authorized(con)
                hours = schedule_operations.policy(settings()).late_hours
                source = earnings.calculate(con, objects, key, now, hours, fleet_types())
        finally:
            generation_slot.release()
        selected = list(entry["report"]["metrics"]) if entry else list(source["metrics"])
        commentary = entry["report"]["commentary"] if entry else ""
        correction = entry["report"]["correction"] if entry else ""
        with store.lock():
            authorized()
            state = store.manifest()
            report = _project(source, selected, commentary, correction, state, store, now)
            saved = store.save_draft(key, source, report, token, revision)
        return jsonify(draft=_draft_response(saved))

    @public.get("/investor-relations/")
    @public.get("/investor-relations/<key>")
    def investor_page(key=None):
        status, report, history, archive = 200, None, [], defaultdict(list)
        detail = ""
        try:
            if key is not None and not earnings.KEY.fullmatch(key):
                return public_response(None, {}, [], "This earnings report is unavailable.", 404)
            state = store.manifest()
            reports = ordered(state)
            # Group by year, with the annual report first.
            for name, record in sorted(reports, key=lambda pair: (pair[0][:4], len(pair[0]) == 4, pair[0]), reverse=True):
                archive[name[:4]].append({"key": name, "label": earnings.label(name), "revision": record["revision"]})
            chosen = key or (max(reports, key=lambda item: item[1]["at"])[0] if reports else None)
            if chosen:
                report = present_report(store.active(state, chosen), state)
                if report:
                    history = period_history(state, chosen)
                else:
                    status, detail = 404, "This earnings report is unavailable."
        except (StoreError, OSError, ValueError, TypeError):
            status, detail = 503, "Earnings reports are temporarily unavailable."
        return public_response(report, archive, history, detail, status)

    def public_response(report, archive, history, detail, status):
        html = render_template("investor_relations.html", report=report, archive=archive, history=history, detail=detail,
                               metrics=earnings.METRICS, coverage=earnings.COVERAGE, format_number=format_number,
                               disclaimer=earnings.DISCLAIMER)
        response = make_response(html, status)
        if status == 200:
            response.headers["Cache-Control"] = "public, max-age=0, must-revalidate"
            response.set_etag(sha256(html.encode()).hexdigest())
            response.make_conditional(request)
        else:
            response.headers["Cache-Control"] = "no-store"
        return response

    app.register_blueprint(admin)
    app.register_blueprint(public)
