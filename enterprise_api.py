"""Authenticated entry points for enterprise operating expenses in Staff Finance."""
from contextlib import closing
from datetime import timedelta

from finance_periods import shift_month
import json
import sqlite3
import time

from flask import Blueprint, jsonify, request, session

import auth
import company
import cargo_management
import cargo_orders
import warehouses
import worker_health
import enterprise_director as director
import enterprise_expenses as expenses
import staff_capabilities as capabilities



def overview(con, now, full, scope=None, load_settings=None, airborne=None, *, can_resolve=False):
    today = expenses.utc_day(now)
    revision, policy = expenses.settings(con)
    centers = []
    projections = {days: expenses.forecast(con, today, days, future_only=True) for days in (30, 90, 365)}
    fixed = {days: expenses.forecast(con, today, days, include_usage_limits=False, future_only=True) for days in projections}
    posted = dict(con.execute("""SELECT p.center,SUM(p.cents) FROM enterprise_postings p
        WHERE p.created>=? GROUP BY p.center""", (expenses.stamp(today.replace(day=1)),)))
    visible = lambda key: scope is None or key in scope
    for key, rev, raw in con.execute("""SELECT c.id,c.revision,v.data FROM enterprise_centers c
        JOIN enterprise_center_versions v ON v.center=c.id AND v.revision=c.revision ORDER BY c.id"""):
        if not visible(key):
            continue
        data = json.loads(raw)
        director_rev, station_policy = director.director_policy(con, key)
        activity = [dict(r) for r in con.execute("""SELECT source,direction,SUM(movements) AS movements
            FROM enterprise_activity WHERE airport=? AND day>=? GROUP BY source,direction""",
            (data["airport"], (today-timedelta(days=90)).isoformat()))]
        equipment = director.equipment_recommendation(con, data["airport"], today-timedelta(days=30),
                                                      station_policy or {}) if data["airport"] else None
        centers.append(dict(id=key, revision=rev, **data, director_revision=director_rev, equipment=equipment,
                            director_policy=station_policy, activity=activity,
                            cargo=director.station_cargo(con, data["airport"], today-timedelta(days=90)),
                            posted_cents=posted.get(key, 0),
                            forecast_30=projections[30].get(key, 0)))
    selected = sorted(scope or ())
    scope_filter = "1" if scope is None else (
        "p.center IN (" + ",".join("?" for _ in selected) + ")" if selected else "0")
    airports = {center["airport"] for center in centers if center["airport"]}
    if airports and load_settings and policy["mode"] != "disabled":
        settings = load_settings()
        config, _, _ = cargo_management.runtime(con, settings, cargo_orders.policy(settings))
        capacity = warehouses.airport_capacities(con, config, airports,
            unified=cargo_orders.enabled(settings), human_airborne=airborne(con, now) if airborne else ())
        for center in centers:
            observed = capacity.get(center["airport"])
            if observed:
                occupancy = observed["occupancy_pct"]
                center["warehouse"] = dict(occupancy_pct=occupancy, physical_lbs=observed["physical_lbs"],
                    capacity_lbs=observed["capacity_lbs"],
                    recommendation="Review temporary overflow or contractor capacity" if occupancy >= 85 else
                    "Review sustained facility utilization before reducing dedicated space" if occupancy < 30 else
                    "Observe capacity")
    postings = [dict(row) for row in con.execute(f"""SELECT p.id,p.center,p.contract,p.billing_day,p.revision,
        p.cents,p.ledger_id,p.created,p.reason,p.reversal_of,c.service,v.data AS terms,v.decision,u.units AS verified_units
        FROM enterprise_postings p JOIN enterprise_contracts c ON c.id=p.contract
        JOIN enterprise_contract_versions v ON v.contract=p.contract AND v.revision=p.revision
        LEFT JOIN enterprise_usage u ON u.contract=p.contract AND u.billing_day=p.billing_day
        WHERE {scope_filter} ORDER BY p.created DESC,p.id DESC LIMIT 100""", selected)]
    for posting in postings:
        posting["terms"] = json.loads(posting["terms"])
    decisions = [dict(row) for row in con.execute(f"""SELECT id,center,contract,assessed,status,data,resolved
        FROM enterprise_decisions p WHERE {scope_filter} ORDER BY assessed DESC,id DESC LIMIT 100""", selected)]
    for decision in decisions:
        decision["data"] = json.loads(decision["data"])
    # Allocate posted corporate overhead using only completely observed days.
    allocation = None
    budgets = []
    if scope is None:
        month = today.replace(day=1)
        year = month.replace(month=1)
        for period, start, end in (("monthly", month, shift_month(month, 1)), ("annual", year, shift_month(year, 12))):
            category_forecast = expenses.forecast(con, start, (end-start).days, by_category=True)
            actual = dict(con.execute("""SELECT kind,SUM(-ROUND(amount*100)) FROM company_ledger
                WHERE kind IN (?,?) AND time>=? AND time<? GROUP BY kind""",
                (*expenses.LEDGER_LABELS, expenses.stamp(start), expenses.stamp(end))))
            for category, name in expenses.LEDGER_LABELS.items():
                approved = policy.get(f"{category}_{period}_budget")
                forecast = category_forecast.get(category, 0)
                budgets.append(dict(period=period, category=name, approved=approved, posted=actual.get(category, 0),
                                    forecast=forecast, variance=None if approved is None else approved-forecast))
        if policy.get("allocate_overhead"):
            corporate = con.execute("""SELECT COALESCE(SUM(p.cents),0) FROM enterprise_postings p
                JOIN enterprise_contracts c ON c.id=p.contract
                WHERE p.created>=? AND c.service IN ('corporate_personnel','corporate_technology','corporate_professional')""",
                (expenses.stamp(month),)).fetchone()[0]
            allocation = director.allocate(con, corporate, month, today)
    health = con.execute("SELECT * FROM enterprise_health WHERE id=1").fetchone()
    if scope is not None:
        policy = {k: policy[k] for k in ("mode", "effective", "suspended", "autonomy")}
    contracts = [c for c in expenses.commitments(con) if visible(c["center"])]
    workforce = 0
    for contract in contracts:
        if contract["basis"] != "annual_salary" or contract["start"] > today.isoformat():
            continue
        _, terms, _, _ = expenses.contract_version(con, contract["id"], today.isoformat())
        if not terms["end"] or terms["end"] > today.isoformat():
            workforce += terms["units"]
    return dict(revision=revision, settings=policy, centers=centers,
                contracts=contracts, workforce=workforce, worker=worker_health.snapshot("enterprise_director"),
                posted_cents=sum(v for k, v in posted.items() if visible(k)),
                forecast={k: sum(amount for key, amount in v.items() if visible(key)) for k, v in projections.items()},
                committed={k: sum(amount for key, amount in v.items() if visible(key)) for k, v in fixed.items()},
                allocation=allocation, budgets=budgets, postings=postings, decisions=decisions, health=dict(health) if health else None,
                last_assessment=con.execute("SELECT MAX(performed_at) FROM enterprise_assessments").fetchone()[0],
                presets=expenses.presets(), manage=full, can_resolve=can_resolve or full, basis="Simulated USD · UTC")


def register(app, db, load_settings, airborne):
    bp = Blueprint("enterprise_expenses", __name__, url_prefix="/api/staff/finance/enterprise")

    @bp.after_request
    def no_store(response):
        response.cache_control.private = True
        response.cache_control.no_store = True
        return response

    @bp.get("")
    @bp.post("/<action>")
    def view(action=None):
        if not session.get("pid"):
            return jsonify(error="Please sign in to the website."), 401
        if action and (not auth.same_origin_browser_request(app) or
                       request.headers.get("X-PAC-Finance") != "enterprise" or not request.is_json):
            return jsonify(error="Submit changes from the Operating Expenses workspace."), 403
        if action and not 0 < (request.content_length or 0) <= 16384:
            return jsonify(error="Invalid request size."), 413
        try:
            with closing(db()) as con, con:
                con.execute("BEGIN IMMEDIATE" if action and action not in ("preview", "preset-preview") else "BEGIN")
                pilot = auth.session_pilot(con)
                if not pilot:
                    return jsonify(error="Please sign in to the website."), 401
                actor = pilot["id"]
                roles = company.roles_of(con, actor)
                full = bool(pilot["staff"] or "ceo" in roles)
                grants = set(company.grants_of(con, actor))
                scope = None
                if not full and capabilities.ENTERPRISE_VIEW not in grants:
                    if "hub_mgr" in roles and capabilities.ENTERPRISE_STATION in grants and pilot["session_subject"]:
                        scope = {r[0] for r in con.execute("""SELECT center FROM enterprise_station_access a
                           WHERE subject=? AND active=1 AND revision=(SELECT MAX(revision)
                             FROM enterprise_station_access b WHERE b.center=a.center AND b.subject=a.subject)""",
                             (pilot["session_subject"],))}
                    else:
                        return jsonify(error="Enterprise operating expense permission is required."), 403
                approval_grant = capabilities.ENTERPRISE_APPROVE if scope is None else capabilities.ENTERPRISE_STATION_APPROVE
                can_resolve = approval_grant in grants
                if action and not full and (action != "decision" or not can_resolve):
                    return jsonify(error="Enterprise operating expense permission is required."), 403
                now = time.time()
                if not action:
                    return jsonify(overview(con, now, full, scope, load_settings, airborne, can_resolve=can_resolve))
                body = request.get_json(silent=True)
                if not isinstance(body, dict):
                    return jsonify(error="Provide an expense configuration object."), 400
                if action == "preview":
                    return jsonify(expenses.preview(con, body, now))
                if action == "preset-preview":
                    return jsonify(expenses.preset_preview(con, body, now))
                if action == "preset":
                    return jsonify(expenses.apply_preset(con, body, actor, now))
                if action == "settings":
                    _, current = expenses.settings(con)
                    if actor != company.OWNER and (body.get("mode") == "active" or current["mode"] == "active"):
                        return jsonify(error="Active posting changes require the site owner."), 403
                    return jsonify(expenses.save_settings(con, body, actor, now))
                if action == "center":
                    return jsonify(expenses.save_center(con, body, actor, now))
                if action == "contract":
                    return jsonify(id=expenses.save_contract(con, body, actor, now))
                if action == "director-policy":
                    return jsonify(director.save_policy(con, body, actor, now))
                if action == "station-access":
                    if actor != company.OWNER:
                        return jsonify(error="Assigning station scope requires the site owner."), 403
                    center, subject = body.get("center"), body.get("pilot_id")
                    _, site = expenses.center(con, center)
                    account = auth._session_pilot(subject, con) if isinstance(subject, str) else None
                    if not site["airport"] or not account or not account["session_subject"]:
                        raise ValueError("Select a station and an established PAC account.")
                    active = expenses.flag(body.get("active"), "Station access")
                    rev = con.execute("""SELECT COALESCE(MAX(revision),0) FROM enterprise_station_access
                        WHERE center=? AND subject=?""", (center, account["session_subject"])).fetchone()[0]
                    con.execute("INSERT INTO enterprise_station_access VALUES (?,?,?,?,?,?)",
                                (center, account["session_subject"], rev+1, int(active), actor, now))
                    return jsonify(saved=True)
                if action == "usage":
                    expenses.approve_usage(con, body, actor, now)
                    return jsonify(saved=True)
                if action == "decision":
                    key = body.get("id")
                    if scope is not None:
                        item = con.execute("SELECT center FROM enterprise_decisions WHERE id=?", (key,)).fetchone()
                        if not item or item[0] not in scope:
                            return jsonify(error="This decision is outside your assigned station scope."), 403
                    director.resolve(con, key, body.get("decision"), actor, now)
                    return jsonify(saved=True)
                if action == "retry":
                    director.request_retry(con, body.get("reason"), actor, now)
                    return jsonify(saved=True)
                if action == "reversal":
                    if actor != company.OWNER:
                        return jsonify(error="A treasury reversal requires the site owner."), 403
                    return jsonify(ledger_id=expenses.reverse(con, body.get("id"), body.get("reason"), actor, now))
                return jsonify(error="Unknown enterprise action."), 404
        except expenses.Conflict as exc:
            return jsonify(error=str(exc)), 409
        except (ValueError, TypeError, OverflowError) as exc:
            return jsonify(error=str(exc)), 400
        except sqlite3.OperationalError:
            app.logger.exception("Enterprise finance request failed")
            return jsonify(error="Operating Expenses is temporarily unavailable."), 503

    app.register_blueprint(bp)
