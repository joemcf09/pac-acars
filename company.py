"""The company itself: management roles, the company ledger and the monthly profit and loss statement.

Roles: Staff can assign responsibilities and reviewed capability grants to pilots. The protected CEO and
Observer roles have independent authority, alongside the Site Administrator flag on pilot accounts.

Ledger: money the company spends or earns outside flights (aircraft purchases, lease and wet-lease payments, goodwill
discounts to shippers). Flight revenue and costs stay on each PIREP, as before; the ledger adds the rest so the cash
balance and the monthly statement cover everything."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import secrets
import time

import staff_capabilities as capabilities
import staff_roles

OWNER = "PAC0001"
ROLES = {
    "staff_observer": ("Staff Observer", "Airline-wide read-only Staff panel access for observation, auditing and feature development"),
    "ceo": ("Chief Executive Officer", "Hub visits, key accounts, fleet purchases and leases, the monthly letter"),
    "chief_pilot": ("Chief Pilot", "Checkrides, landing reviews, safety stand-downs"),
    "dir_ops": ("Director of Operations", "Mission boards, events, group flights, campaigns"),
    "dispatcher": ("Dispatcher", "Monitor company ACARS traffic and respond to aircraft operational messages"),
    "fleet_mgr": ("Fleet & Maintenance Manager", "Heavy checks, AOG recovery, aircraft retirements"),
    "commercial": ("Commercial Director", "Shipper accounts, complaints, partner airlines"),
    "creative": ("Creative / Media Director", "Screenshots, promo graphics and social media; site announcements and company NOTAMs; promoting PAC on forums and social channels"),
    "livery_mgr": ("Livery Manager", "The PAC livery library and paint kits, across MSFS and X-Plane"),
    "hub_mgr": ("Hub Manager", "A hub's station report, backlog and regular pilots"),
    "academy_director": ("Academy Director", "Build and publish PAC Academy courses, lessons and training resources"),
}
# Shown to each role holder on their dashboard. Keep the action and escalation
# explicit; a role title alone does not tell a new staff member what to do.
ROLE_PLAYBOOK = {
    "staff_observer": ("Inspect current airline operations and policies without changing them.", "Escalate findings to the responsible manager; actions from other assigned roles remain available."),
    "ceo": ("Review unresolved staff alerts and decisions; assign an owner for each issue.", "Use Staff for cross-team review and approve spending or exceptions that need owner authority."),
    "chief_pilot": ("Review flight safety concerns referred by Operations or Maintenance.", "Ask the CEO for the relevant PIREP, contact the pilot for context, and escalate any safety restriction; do not clear maintenance write-ups."),
    "dir_ops": ("Follow diversions, delayed freight and AOG cases in Ops desk → Exceptions.", "Record a hold, onward carriage or recovery decision and send the pilot an OCC instruction. Publish a separate company NOTAM or announcement when all pilots need an update; confirm cargo movement through the accepted PIREP flow."),
    "dispatcher": ("Monitor incoming aircraft TELEX, unresolved transmissions and company station health.", "Respond to routine messages and coordinate with Operations and Maintenance. Escalate station outages, dispatch release changes and unresolved operational issues to authorized staff."),
    "fleet_mgr": ("Review grounded aircraft and write-ups in Fleet & maintenance → Maintenance.", "Check the linked flight measurements and AOG recovery status; keep the tail grounded until the inspection or repair is complete, then record rectification before clearing."),
    "commercial": ("Review customer complaints and affected shipments in Commercial.", "Coordinate a customer update with Operations; do not promise delivery until the shipment record confirms it."),
    "creative": ("Review approved company announcements and NOTAMs in Media & comms.", "Publish operational notices only after Operations confirms the facts; avoid presenting an open AOG as resolved."),
    "livery_mgr": ("Maintain the approved livery library and installation guidance.", "Check a submitted paint against the aircraft type and simulator before publishing; refer flight or maintenance issues to the owning team."),
    "hub_mgr": ("Watch the assigned hub's cargo backlog and aircraft availability.", "Ask the CEO for the station report, raise handling or aircraft issues with Operations, and confirm the shipment record before reporting a delivery."),
    "academy_director": ("Keep Academy lessons and training resources current.", "Update training guidance when a confirmed procedure changes; route live flight incidents to Operations and Maintenance."),
}


def playbook_for(con, pid):
    """Return current responsibilities to their assignee's dashboard."""
    sources = staff_roles.grant_sources(con, pid)
    return [{"role": row["role_id"], "title": row["title"], "description": row["description"],
             "watch": row["watch"], "action": row["action"],
             "sections": capabilities.sections(key for key, roles in sources.items() if row["role_id"] in roles)}
            for row in staff_roles.assigned_roles(con, pid)]


# Legacy navigation identifiers. Handler checks use specific grants instead.
SCOPE = dict.fromkeys(cap.section for cap in capabilities.CATALOGUE.values() if cap.section)
HANDLER_GRANTS = {"fleet_recs": "fleet.acquisition.recommend", "complaints": "company.complaints.manage",
                  "accounts": "company.accounts.view"}


def capability_for(rule, method):
    """Resolve the exact registered rule and method. New endpoints default to Site Administrator."""
    return capabilities.OPERATIONS.get((method, rule))


def grants_of(con, pid):
    return sorted(staff_roles.grant_sources(con, pid))


def caps_of(con, pid):
    sources = staff_roles.grant_sources(con, pid)
    return capabilities.sections(sources, creative="creative" in sources.get("media.notices.manage", ()))


def may_path(con, pid, rule, method):
    cap = capability_for(rule, method)
    return bool(cap) and cap in grants_of(con, pid)


def migrate(con):
    import payroll
    con.execute("CREATE TABLE IF NOT EXISTS roles (pilot_id TEXT, role TEXT, note TEXT, since REAL, PRIMARY KEY (pilot_id, role))")
    # A recycled pilot ID must never inherit a previous account's assignments.
    con.execute("""CREATE TRIGGER IF NOT EXISTS company_revoke_roles_on_pilot_delete
        AFTER DELETE ON pilots BEGIN DELETE FROM roles WHERE pilot_id=OLD.id; END""")
    con.execute("""CREATE TABLE IF NOT EXISTS company_ledger (id INTEGER PRIMARY KEY AUTOINCREMENT, time REAL, kind TEXT, amount REAL,
        description TEXT, ref TEXT, by_pilot TEXT)""")
    staff_roles.migrate(con, ROLES, ROLE_PLAYBOOK, payroll.ROLE_STIPEND, OWNER)
    staff_roles.migrate_scheduler(con)
    staff_roles.migrate_maintenance(con)


def roles_of(con, pid):
    return {r["role_id"] for r in staff_roles.assigned_roles(con, pid)}


def role_stamp(con, pid):
    return tuple((r["role_id"], r["revision"]) for r in staff_roles.assigned_roles(con, pid))


def is_observer(con, pid):
    return bool(con.execute("""SELECT 1 FROM roles r JOIN staff_role_definitions d ON d.role_id=r.role
        WHERE r.pilot_id=? AND r.role='staff_observer' AND d.protected=1 AND d.status='active'""", (pid,)).fetchone())


def may(con, pid, what):
    return "ceo" in roles_of(con, pid) or HANDLER_GRANTS.get(what) in grants_of(con, pid)


def holders(con):
    return staff_roles.assignments(con)


def _assignment(con, pid, role):
    row = con.execute("SELECT note,since FROM roles WHERE pilot_id=? AND role=?", (pid, role)).fetchone()
    return {"note": row[0], "since": row[1]} if row else None


def assignment_changed(con, pid, role, before, after, actor):
    con.execute("UPDATE staff_role_definitions SET revision=revision+1, updated_at=? WHERE role_id=?", (time.time(), role))
    staff_roles.audit(con, actor, "assign" if after else "revoke", role, before, after, pilot=pid)


def assign(con, pid, role, note="", *, actor=None):
    if not con.execute("SELECT 1 FROM staff_role_definitions WHERE role_id=? AND status='active'", (role,)).fetchone():
        raise ValueError("Choose an active role.")
    if not con.execute("SELECT 1 FROM pilots WHERE id=?", (pid,)).fetchone():
        raise ValueError(f"No pilot {pid}.")
    before = _assignment(con, pid, role)
    if before is not None and before["note"] == note:
        return
    con.execute("""INSERT INTO roles (pilot_id,role,note,since) VALUES (?,?,?,?)
        ON CONFLICT(pilot_id,role) DO UPDATE SET note=excluded.note""", (pid, role, note, time.time()))
    if role == "ceo" and before is None:
        con.execute("UPDATE invites SET used=? WHERE pilot_id=? AND used IS NULL", (time.time(), pid))
    assignment_changed(con, pid, role, before, _assignment(con, pid, role), actor)


def unassign(con, pid, role, *, actor=None):
    before = _assignment(con, pid, role)
    if not before:
        return
    if role == "ceo" and (staff_roles.is_last_administrator(con, pid) or
            con.execute("SELECT COUNT(*) FROM roles WHERE role='ceo'").fetchone()[0] <= 1):
        raise ValueError(staff_roles.LAST_ADMINISTRATOR)
    con.execute("DELETE FROM roles WHERE pilot_id=? AND role=?", (pid, role))
    assignment_changed(con, pid, role, before, None, actor)


def post(con, kind, amount, description, ref=None, by=None, when=None):
    """amount: positive = money in, negative = money out."""
    migrate(con)
    con.execute("INSERT INTO company_ledger (time, kind, amount, description, ref, by_pilot) VALUES (?,?,?,?,?,?)",
                (when or time.time(), kind, round(float(amount), 2), description, ref, by))


def ledger_total(con):
    migrate(con)
    return con.execute("SELECT COALESCE(SUM(amount),0) FROM company_ledger").fetchone()[0]


LEDGER_LINE = {"aircraft_purchase": "Aircraft purchases", "conversion": "Freighter conversions", "lease": "Aircraft leases",
               "wet_lease": "Wet leases (ACMI)", "goodwill": "Customer goodwill", "insurance": "Insurance premiums", "insurance_settlement": "Insurance settlements", "hotel": "Crew hotels", "exec_travel": "Executive travel", "hub_opening": "New hub setup", "hub_station": "Hub station costs", "aog_repair": "AOG repairs", "aog_overlap": "AOG repair overlap adjustments", "aog_contractor": "AOG contractor charters", "aircraft_sale": "Aircraft sales", "other": "Other"}
LEDGER_LINE.update({"enterprise_corporate": "Enterprise corporate overhead",
                    "enterprise_ground": "Enterprise ground operations"})
COST_LINE = {"fuel": "Fuel", "crew": "Crew", "maintenance": "Maintenance", "ownership": "Aircraft ownership", "landing_fees": "Landing fees",
             "navigation": "Navigation", "handling": "Handling", "incidents": "Incidents"}


def _month(t):
    try:
        return dt.datetime.fromtimestamp(t, dt.timezone.utc).strftime("%Y-%m")
    except (TypeError, ValueError, OverflowError, OSError):
        return None


OPERATING_SCOPE = "(source IN ('system','otto') OR (demo=0 AND review_status='Accepted' AND revenue IS NOT NULL))"


def operating_rows(con, *, breakdown=True):
    costs = """, CASE WHEN json_valid(detail) THEN CASE WHEN source IN ('system','otto') THEN json_extract(detail,'$.costs')
            ELSE json_extract(detail,'$.economics.costs') END END AS cost_json""" if breakdown else ""
    return [dict(r) for r in con.execute(f"""SELECT id,source,filed_at,flight_number,mission_title,category,aircraft,
        dep,arr,block_min,revenue,COALESCE(cost,0) AS cost,
        CASE WHEN json_valid(detail) THEN CASE WHEN source IN ('system','otto') THEN json_extract(detail,'$.aircraft_allocation')
            ELSE json_extract(detail,'$.economics.aircraft_allocation') END END AS aircraft_allocation,
        COALESCE(profit,revenue-COALESCE(cost,0)) AS profit{costs}
        FROM flight_operations WHERE {OPERATING_SCOPE} ORDER BY filed_at,id""")]


def operating_profit(con):
    return con.execute(f"SELECT COALESCE(SUM(COALESCE(profit,revenue-COALESCE(cost,0))),0) FROM flight_operations WHERE {OPERATING_SCOPE}").fetchone()[0]


def operating_cost_lines(row):
    breakdown = json.loads(row["cost_json"] or "{}")
    costs = {key: value for key, value in breakdown.items()
             if type(value) in (int, float)} if isinstance(breakdown, dict) else {}
    difference = round((row["cost"] or 0) - sum(costs.values()), 2)
    if difference:
        costs["other"] = costs.get("other", 0) + difference
    return costs


def statements(con, months=6, *, operations=None):
    """The monthly profit and loss statement for the last `months` months, newest first."""
    migrate(con)
    out = {}
    def m(key):
        return out.setdefault(key, {"month": key, "revenue": 0.0, "flights": 0, "ferries": 0, "ferry_cost": 0,
                                    "fin03_flights": 0, "legacy_flights": 0, "operating": {}, "people": {}, "other": {}})
    for row in operating_rows(con) if operations is None else operations:
        month = _month(row["filed_at"])
        if month is None:
            continue
        s = m(month)
        s["revenue"] += row["revenue"] or 0
        s["flights"] += 1
        s["legacy_flights" if row.get("aircraft_allocation") is None else "fin03_flights"] += 1
        if row["source"] == "system":
            s["ferries"] += 1
            s["ferry_cost"] += row["cost"]
        for k, v in operating_cost_lines(row).items():
            lbl = COST_LINE.get(k, k.replace("_", " ").capitalize())
            s["operating"][lbl] = s["operating"].get(lbl, 0) + v
    for r in con.execute("SELECT time, kind, amount FROM wallet WHERE kind IN ('per_diem','profit_share','campaign','base_pay','role_stipend')"):
        lbl = {"per_diem": "Per diem", "profit_share": "Pilot profit share", "campaign": "Campaign rewards", "base_pay": "Pilot base pay", "role_stipend": "Staff stipends"}[r[1]]
        month = _month(r[0])
        if month is None:
            continue
        s = m(month); s["people"][lbl] = s["people"].get(lbl, 0) + (r[2] or 0)
    for r in con.execute("SELECT time, kind, amount FROM company_ledger"):
        lbl = LEDGER_LINE.get(r[1], r[1])
        month = _month(r[0])
        if month is None:
            continue
        s = m(month); s["other"][lbl] = s["other"].get(lbl, 0) + (r[2] or 0)
    res = []
    for k in sorted(out, reverse=True)[:months]:
        s = out[k]
        op = sum(s["operating"].values()); ppl = sum(s["people"].values()); oth = sum(s["other"].values())
        s["operating_profit"] = round(s["revenue"] - op)
        s["net"] = round(s["revenue"] - op - ppl + oth)
        for grp in ("operating", "people", "other"):
            s[grp] = {a: round(b) for a, b in sorted(s[grp].items(), key=lambda kv: -abs(kv[1]))}
        s["revenue"] = round(s["revenue"])
        res.append(s)
    return res


def register(app, g):
    from flask import jsonify, request

    from contextlib import closing
    from flask import session
    from itsdangerous import BadData, URLSafeTimedSerializer

    import auth
    import staff_role_permissions

    def signer():
        return URLSafeTimedSerializer(app.secret_key, salt="pac-staff-role-csrf-v1")

    def csrf_scope():
        return [auth.current_id(), session.get("hoppie_csrf_scope")]

    def valid_role_csrf(token):
        if not token or not session.get("hoppie_csrf_scope") or session.get("pid") != auth.current_id():
            return False
        try:
            return signer().loads(token, max_age=3600) == csrf_scope()
        except BadData:
            return False

    def can_admin(con):
        return staff_roles.can_administer(con, auth.current_id())

    def denied():
        return jsonify(error="Role administration requires CEO and Site Administrator authority."), 403

    def private(payload):
        response = jsonify(payload)
        response.cache_control.private = True
        response.cache_control.no_store = True
        return response

    @app.get("/api/staff/roles")
    def roles_list():
        with closing(g["db"]()) as con, con:
            con.execute("BEGIN")
            roles = staff_roles.definitions(con)
            assigned = holders(con)
            can_assign = can_admin(con)
            if not can_assign:
                for holder in assigned:
                    holder.pop("note")
            csrf_token = None
            if can_assign and session.get("pid") == auth.current_id():
                if not session.get("hoppie_csrf_scope"):
                    session["hoppie_csrf_scope"] = secrets.token_urlsafe(18)
                csrf_token = signer().dumps(csrf_scope())
            return private({"roles": roles, "holders": assigned, "mine": sorted(roles_of(con, auth.current_id())),
                            "can_assign": can_assign, "csrf_token": csrf_token,
                            "capabilities": capabilities.editor_catalogue(),
                            "permissions": staff_role_permissions.metadata(app.url_map, roles)})

    @app.post("/api/staff/roles")
    def roles_change():
        if not request.is_json or request.headers.get("Sec-Fetch-Site") in ("cross-site", "same-site"):
            return jsonify(error="Use a same-origin JSON request."), 403
        token = request.headers.get("X-Role-CSRF")
        # Authenticated requests without a pilot session use the existing bearer API.
        if (session.get("pid") or token is not None) and not valid_role_csrf(token):
            return jsonify(error="Refresh Staff Roles and try again."), 403
        if not auth.same_origin(app, session_token=token is not None):
            return jsonify(error="Use a same-origin JSON request."), 403
        b = request.get_json(silent=True)
        try:
            with closing(g["db"]()) as con, con:
                con.execute("BEGIN IMMEDIATE")
                if not can_admin(con):
                    return denied()
                if not isinstance(b, dict) or b.keys() - {"pilot_id", "role", "note", "remove"}:
                    raise ValueError("Unexpected assignment fields.")
                if "remove" in b and not isinstance(b["remove"], bool):
                    raise ValueError("Remove must be true or false.")
                pid = staff_roles.text(b.get("pilot_id"), 50, "Pilot ID").upper()
                role = staff_roles.text(b.get("role"), 80, "Role")
                if b.get("remove"):
                    unassign(con, pid, role, actor=auth.current_id())
                else:
                    note = staff_roles.text(b.get("note", ""), 500, "Assignment note")
                    assign(con, pid, role, note, actor=auth.current_id())
                return private({"holders": holders(con)})
        except ValueError as error:
            return jsonify(error=str(error)), 400

    @app.post("/api/staff/roles/catalogue")
    def roles_catalogue():
        if not valid_role_csrf(request.headers.get("X-Role-CSRF")):
            return jsonify(error="Refresh Staff Roles and try again."), 403
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return jsonify(error="Expected a role operation."), 400
        try:
            with closing(g["db"]()) as con, con:
                con.execute("BEGIN" if body.get("preview") is True else "BEGIN IMMEDIATE")
                if not can_admin(con):
                    return denied()
                return private(staff_roles.role_change(con, auth.current_id(), body))
        except staff_roles.Conflict as error:
            return jsonify(error=str(error)), 409
        except ValueError as error:
            return jsonify(error=str(error)), 400

    def authority_actor(con):
        pilot = auth.session_pilot(con)
        return pilot["id"] if pilot and staff_roles.can_administer(con, pilot["id"]) else None

    def authority_snapshot(con, pilot):
        pid = pilot["id"]
        revision = con.execute("""SELECT COALESCE(MAX(audit_id),0) FROM staff_role_audit
            WHERE pilot_id=? AND role_id IN (?, 'ceo')""", (pid, staff_roles.SITE_AUTHORITY)).fetchone()[0]
        current = [pilot["session_subject"], bool(pilot["staff"]), pilot["status"], auth.active_pilot(pilot),
                   staff_roles.has_ceo(con, pid), revision]
        stamp = hashlib.sha256(json.dumps(current).encode()).hexdigest()
        return ["site-authority", csrf_scope(), pid, stamp]

    @app.get("/api/staff/roles/authority")
    def authority_search():
        with closing(g["db"]()) as con, con:
            con.execute("BEGIN")
            if not authority_actor(con):
                return denied()
            q = request.args.get("q", "").strip().lower()
            if not 1 <= len(q) <= 100:
                return private({"pilots": []})
            rows = con.execute("""SELECT id,name,status FROM pilots WHERE instr(lower(id),?) OR instr(lower(name),?)
                ORDER BY lower(id)=? DESC, lower(name), id LIMIT 30""", (q, q, q))
            return private({"pilots": [dict(row) for row in rows]})

    @app.post("/api/staff/roles/authority")
    def authority_change():
        token = request.headers.get("X-Role-CSRF")
        if not valid_role_csrf(token):
            return jsonify(error="Refresh Staff Roles and try again."), 403
        if (not request.is_json or request.headers.get("Sec-Fetch-Site") in ("cross-site", "same-site")
                or not auth.same_origin(app, session_token=True)):
            return jsonify(error="Use a same-origin JSON request."), 403
        body = request.get_json(silent=True)
        try:
            with closing(g["db"]()) as con, con:
                con.execute("BEGIN IMMEDIATE")
                actor = authority_actor(con)
                if not actor:
                    return denied()
                if not isinstance(body, dict) or body.keys() != {"pilot_id", "staff", "revision", "confirmed", "reason"}:
                    raise ValueError("Provide a pilot, authority change, revision, confirmation and reason.")
                pid = staff_roles.text(body["pilot_id"], 50, "Pilot ID").upper()
                staff = body["staff"]
                if type(staff) is not bool or body["confirmed"] is not True:
                    raise ValueError("Choose and explicitly confirm the proposed authority change.")
                reason = staff_roles.text(body["reason"], 500, "Administrative reason")
                if not reason:
                    raise ValueError("Enter an administrative reason.")
                pilot = auth._session_pilot(pid, con)
                if not pilot:
                    return jsonify(error="Pilot not found."), 404
                revision = staff_roles.text(body["revision"], 2048, "Authority revision")
                if signer().loads(revision, max_age=3600) != authority_snapshot(con, pilot) or staff == bool(pilot["staff"]):
                    raise staff_roles.Conflict("Account authority has changed. Reload the pilot and review the change again.")
                if staff and not auth.active_pilot(pilot):
                    raise ValueError("The pilot must be able to sign in before receiving Site Administrator authority.")
                if not staff and staff_roles.is_last_administrator(con, pid):
                    raise staff_roles.Conflict(staff_roles.LAST_ADMINISTRATOR)
                con.execute("UPDATE pilots SET staff=? WHERE id=?", (int(staff), pid))
                con.execute("UPDATE invites SET used=? WHERE pilot_id=? AND used IS NULL", (time.time(), pid))
                action = "grant_site_administrator" if staff else "revoke_site_administrator"
                staff_roles.audit(con, actor, action, staff_roles.SITE_AUTHORITY,
                                  {"staff": not staff}, {"staff": staff, "reason": reason}, pilot=pid)
                return private({"pilot_id": pid, "staff": staff})
        except BadData:
            return jsonify(error="The account review has expired. Reload the pilot and review the change again."), 409
        except staff_roles.Conflict as error:
            return jsonify(error=str(error)), 409
        except ValueError as error:
            return jsonify(error=str(error)), 400

    @app.get("/api/staff/roles/access/<pid>")
    def roles_access(pid):
        with closing(g["db"]()) as con, con:
            con.execute("BEGIN")
            if not can_admin(con):
                return denied()
            pid = pid.upper()
            pilot = auth._session_pilot(pid, con)
            if not pilot:
                return jsonify(error="Pilot not found."), 404
            assigned = staff_roles.assignments(con, pid=pid)
            sources = staff_roles.grant_sources(con, pid)
            active = {r["role"] for r in assigned if r["status"] == "active"}
            projection = None
            proposed_key = request.args.get("role")
            if proposed_key:
                operation = request.args.get("operation")
                proposed = next((role for role in staff_roles.definitions(con) if role["key"] == proposed_key), None)
                held = next((role for role in assigned if role["role"] == proposed_key), None)
                if operation == "assign" and proposed and proposed["status"] == "active":
                    gains = set(proposed["grants"]) - sources.keys()
                    losses, retained = set(), set(proposed["grants"]) & sources.keys()
                    pay = proposed["stipend_cents"] if not held else 0
                elif operation == "revoke" and held:
                    losses = {cap for cap, roles in sources.items() if roles == [proposed_key]}
                    gains, retained = set(), {cap for cap, roles in sources.items() if proposed_key in roles and len(roles) > 1}
                    pay = -held["stipend_cents"] if held["status"] == "active" else 0
                else:
                    return jsonify(error="Choose a current assignment or an active role."), 400
                projection = {"gained": sorted(gains), "lost": sorted(losses), "retained": sorted(retained),
                              "pay_change_cents": pay, "protected_role": proposed_key if proposed_key in staff_roles.PROTECTED else None,
                              "operation": operation, "blocked": operation == "revoke" and proposed_key == "ceo"
                              and (staff_roles.is_last_administrator(con, pid)
                                   or con.execute("SELECT COUNT(*) FROM roles WHERE role='ceo'").fetchone()[0] <= 1)}
            return private({"pilot": {"id": pilot["id"], "name": pilot["name"], "status": pilot["status"]},
                            "projection": projection, "can_sign_in": auth.active_pilot(pilot),
                            "assignments": assigned, "grants": sources,
                            "pay_cents": sum(r["stipend_cents"] for r in assigned if r["status"] == "active"),
                            "full_staff": bool(pilot["staff"]), "ceo": "ceo" in active,
                            "role_admin": staff_roles.can_administer(con, pid),
                            "observer_assigned": "staff_observer" in active,
                            "authority_revision": signer().dumps(authority_snapshot(con, pilot)) if authority_actor(con) else None,
                            "authority_revoke_blocked": staff_roles.is_last_administrator(con, pid),
                            "observer": "staff_observer" in active and not pilot["staff"]})

    @app.get("/api/staff/roles/audit")
    def roles_audit():
        with closing(g["db"]()) as con:
            if not can_admin(con):
                return denied()
            before = request.args.get("before", type=int, default=2**63 - 1)
            return private(staff_roles.history(con, min(before, 2**63 - 1)))

    @app.get("/api/staff/statements")
    def statement_list():
        with g["db"]() as con:
            return jsonify({"months": statements(con, int(request.args.get("months", 6)))})
