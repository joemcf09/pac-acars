"""Staff administration of ACMI commercial proposals and established contracts."""
from contextlib import closing
import json
import re
import sqlite3
import time
from uuid import uuid4

from flask import Blueprint, jsonify, request, session
from itsdangerous import BadData, URLSafeTimedSerializer

import acmi
import auth
import company
from staff_capabilities import ACMI_DRAFT, ACMI_VIEW

COSTS = ("fuel", "landing_fees", "handling", "navigation")
HEADER = ("customer_id", "name", "starts_at", "ends_at", "base", "approved_aircraft_count")
DRAFT_ACTIONS = ("create", "edit", "duplicate", "validate")


class Denied(ValueError):
    pass


class Conflict(ValueError):
    pass


class Missing(ValueError):
    pass


def encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


def text(value, label, limit, *, optional=False):
    if optional and value in (None, ""):
        return None
    if (not isinstance(value, str) or not value.strip() or len(value) > limit
            or any(ord(ch) < 32 or ord(ch) == 127 for ch in value)):
        raise ValueError(f"Enter a valid {label} (up to {limit} characters).")
    return value.strip()


def pick(row, fields):
    return {key: row[key] for key in fields}


def revision(body, current):
    expected = acmi._whole(body.get("revision"), "revision", 0)
    if expected != current:
        raise Conflict("This record changed. Refresh and try again.")


def rows(con, table, key, where="", args=()):
    return [dict(row) for row in con.execute(
        f"SELECT * FROM acmi_{table} WHERE contract_id=? {where}", (key, *args))]


def contract_row(con, key):
    row = con.execute("""SELECT id,status,current_version,current_tier,revision,customer_id,
                                name,starts_at,ends_at,base,approved_aircraft_count
                         FROM acmi_contracts WHERE id=?""", (key,)).fetchone()
    if not row:
        raise Missing("Contract not found.")
    return dict(row)


def legacy_config(con, row):
    """Read PR1's normalized rows, including incomplete pre-existing drafts."""
    key = row["id"]
    version = row["current_version"]
    if version is None and row["status"] == "draft":
        version = con.execute("SELECT max(version) FROM acmi_contract_terms WHERE contract_id=?", (key,)).fetchone()[0]
    settings = rows(con, "contract_terms", key, "AND version=?", (version,))
    settings = settings[0] if settings else {}
    tiers = rows(con, "tiers", key, "AND version=? ORDER BY ordinal", (version,))
    links = rows(con, "tier_routes", key, "AND version=? ORDER BY ordinal,route_id", (version,))
    for tier in tiers:
        tier["routes"] = [pick(link, ("route_id", "frequency", "operating_days", "start_minute", "end_minute"))
                          for link in links if link["ordinal"] == tier["ordinal"]]
    return {**pick(row, HEADER), "eligible_types": json.loads(settings.get("eligible_types", "[]")),
            "cost_policy": json.loads(settings.get("cost_policy", "{}")), "livery": settings.get("livery"),
            "current_tier": row["current_tier"] or 1,
            "routes": [pick(route, ("route_id", "origin", "destination", "planned_minutes", "payload_profile",
                                    "flight_number")) for route in rows(con, "routes", key, "ORDER BY route_id")],
            "tiers": [pick(tier, ("ordinal", "name", "target_minutes", "rate_cents", "routes")) for tier in tiers]}


def configuration(con, row, saved=None):
    if row["status"] == "draft":
        if saved is None:
            record = con.execute("""SELECT proposal FROM acmi_draft_revisions
                                    WHERE contract_id=? AND revision=?""", (row["id"], row["revision"])).fetchone()
            saved = record[0] if record else None
        if saved:
            return json.loads(saved)
    return legacy_config(con, row)


def tier_summary(proposal, tier):
    planned = {r["route_id"]: r["planned_minutes"] for r in proposal["routes"]}
    departures = sum(r["frequency"] * r["operating_days"].bit_count() for r in tier["routes"])
    minutes = sum(r["frequency"] * r["operating_days"].bit_count() * planned[r["route_id"]]
                  for r in tier["routes"] if r["route_id"] in planned)
    return dict(weekly_departures=departures, weekly_minutes=minutes)


def catalogue(con):
    # The proposal is authoritative for a draft, including its customer association.
    result = []
    for record in con.execute("""SELECT c.*, d.proposal FROM acmi_contracts c LEFT JOIN acmi_draft_revisions d
                                 ON d.contract_id=c.id AND d.revision=c.revision"""):
        row = dict(record)
        proposal = configuration(con, row, row.pop("proposal"))
        tier = next((t for t in proposal["tiers"] if t["ordinal"] == proposal["current_tier"]), None)
        result.append({**pick(row, ("id", "status", "revision")), **pick(proposal, HEADER),
                       "eligible_types": proposal["eligible_types"],
                       "tier": pick(tier, ("ordinal", "name", "target_minutes", "rate_cents")) if tier else None})
    return sorted(result, key=lambda r: (r["name"].casefold(), r["id"]))


def detail(con, key, proposal_revision=None):
    row = contract_row(con, key)
    if proposal_revision is None:
        proposal = configuration(con, row)
    else:
        saved = con.execute("SELECT proposal FROM acmi_draft_revisions WHERE contract_id=? AND revision=?",
                            (key, proposal_revision)).fetchone()
        if not saved:
            raise Missing("Proposal revision not found.")
        proposal = json.loads(saved["proposal"])
    history = rows(con, "history", key, "ORDER BY at DESC,id DESC")
    # Prior PR1 audit states are arbitrary strings. Only project known structured
    # fields from PR2 events, and keep the internal legacy archive private.
    events = []
    for event in history:
        public = pick(event, ("id", "action", "actor", "reason", "at"))
        for field in ("old_state", "new_state"):
            raw = event[field]
            try:
                state = json.loads(raw) if raw else None
            except ValueError:
                state = raw if raw in acmi.STATUSES else None
            public[field] = ({k: state[k] for k in ("revision", "status", "tier", "version") if k in state}
                             if isinstance(state, dict) else state if state in acmi.STATUSES else None)
        events.append(public)
    events.sort(key=lambda e: (e["at"], (e["new_state"] or {}).get("revision", 0)
                               if isinstance(e["new_state"], dict) else 0), reverse=True)
    return {**pick(row, ("id", "status", "revision", "current_version")), "proposal": proposal,
            "proposal_revision": proposal_revision,
            "summaries": {tier["ordinal"]: tier_summary(proposal, tier) for tier in proposal["tiers"]},
            "history": events}


def normalize(data, prior):
    if not isinstance(data, dict):
        raise ValueError("Enter contract terms.")
    proposal = {k: data.get(k) for k in HEADER}
    for key, limit in (("name", 120), ("customer_id", 100), ("base", 4)):
        proposal[key] = text(data.get(key), key.replace("_", " "), limit)
    proposal.update(eligible_types=data.get("eligible_types"), cost_policy=data.get("cost_policy"),
                    current_tier=data.get("current_tier"), livery=text(data.get("livery"), "livery", 100, optional=True))
    old_numbers = {row["route_id"]: row.get("flight_number") for row in prior.get("routes", [])}
    routes = []
    for item in acmi._rows(data, "routes"):
        route_id = text(item.get("route_id"), "route ID", 100)
        routes.append(dict(route_id=route_id, origin=text(item.get("origin"), "origin", 4),
                           destination=text(item.get("destination"), "destination", 4),
                           planned_minutes=item.get("planned_minutes"),
                           payload_profile=text(item.get("payload_profile"), "payload profile", 100, optional=True),
                           flight_number=old_numbers.get(route_id)))
    tiers = []
    for tier in acmi._rows(data, "tiers"):
        links = [{**{k: link.get(k) for k in ("route_id", "frequency", "operating_days")},
                  "start_minute": link.get("start_minute", 0), "end_minute": link.get("end_minute", 1440)}
                 for link in acmi._rows(tier, "routes")]
        tiers.append(dict(ordinal=tier.get("ordinal"), name=text(tier.get("name"), "tier name", 80),
                          target_minutes=tier.get("target_minutes"), rate_cents=tier.get("rate_cents"), routes=links))
    return dict(proposal, routes=routes, tiers=tiers)


def validate(con, proposal, settings, context):
    fleet = {code: airframe for code, airframe in context["fleet"]().items() if not airframe.get("retired")}
    acmi.validate_contract(con, proposal, fleet=fleet, airports=context["airports"], settings=settings)
    if set(proposal["cost_policy"]) != set(COSTS):
        raise ValueError("Choose who pays each operating cost.")
    if proposal["livery"] and proposal["livery"] not in liveries(context):
        raise ValueError("Choose an existing livery.")


def liveries(context):
    return {r["id"]: r.get("title") or r["id"] for r in context["liveries"]() if r.get("id")}


def audit(con, key, action, actor, reason, now, old=None, new=None):
    con.execute("""INSERT INTO acmi_history(id,contract_id,action,actor,reason,at,old_state,new_state)
                   VALUES (?,?,?,?,?,?,?,?)""",
                (uuid4().hex, key, action, actor, reason, now, encode(old), encode(new)))


def start_draft(con, key, proposal, rev):
    con.execute("""INSERT INTO acmi_contracts(id,customer_id,name,starts_at,ends_at,base,
                   approved_aircraft_count,revision) VALUES (?,?,?,?,?,?,?,?)""",
                (key, *(proposal[k] for k in HEADER), rev))


def require_draft(row):
    if row["status"] != "draft":
        raise Conflict("Only a draft contract can use this action.")


def prepare_draft(con, body, actor, now, settings, context):
    action = body.get("action")
    if action not in DRAFT_ACTIONS:
        raise ValueError("Choose a draft action.")
    source = None
    prior = {}
    if action in ("edit", "duplicate") or (action == "validate" and body.get("id") is not None):
        source = contract_row(con, text(body.get("id"), "contract ID", 100))
        require_draft(source)
        revision(body, source["revision"])
        prior = configuration(con, source)
    data = body.get("proposal", prior if source else None)
    proposal = normalize(data, prior if action != "duplicate" else {})
    validate(con, proposal, settings, context)
    if action == "validate":
        return {"valid": True}

    if action == "edit":
        key, previous = source["id"], source["revision"]
        rev = previous + 1
        con.execute("UPDATE acmi_contracts SET revision=? WHERE id=?", (rev, key))
    else:
        key, rev, previous = "acmi-" + uuid4().hex, 1, None
        start_draft(con, key, proposal, rev)
    con.execute("INSERT INTO acmi_draft_revisions VALUES (?,?,?)", (key, rev, encode(proposal)))
    event = dict(status="draft", revision=rev)
    audit(con, key, action, actor,
          f"Duplicated draft {source['id']}." if action == "duplicate" else "Saved commercial proposal.",
          now, {"revision": previous} if previous is not None else None, event)
    return {"id": key, "revision": rev}


def finalize_header(con, row, proposal):
    """Reconstitute draft-only data under the same key, preserving all revisions and audit rows.

    PR1 can have immutable normalized records on a never-awarded draft. Discard
    those draft rows with PR1's cleanup, retain their exact content in the award
    event, and start the established terms at version 1. The caller owns the lock
    and transaction, including the recreation of the original contract identity.
    """
    key = row["id"]
    old = {table: rows(con, table, key) for table in ("contract_terms", "routes", "tiers", "tier_routes")}
    edits = rows(con, "draft_revisions", key)
    history = rows(con, "history", key)
    acmi.delete_draft(con, key)
    start_draft(con, key, proposal, row["revision"] + 1)
    con.executemany("INSERT INTO acmi_draft_revisions VALUES (:contract_id,:revision,:proposal)", edits)
    con.executemany("""INSERT INTO acmi_history(id,contract_id,action,old_state,new_state,actor,reason,at)
                       VALUES (:id,:contract_id,:action,:old_state,:new_state,:actor,:reason,:at)""", history)
    return old if any(old.values()) else None


def award(con, row, body, actor, now, settings, context):
    require_draft(row)
    saved = configuration(con, row)
    proposal = normalize(saved, saved)
    validate(con, proposal, settings, context)
    reason = confirmation(body)
    legacy = finalize_header(con, row, proposal)
    key, rev = row["id"], row["revision"] + 1
    con.execute("INSERT INTO acmi_contract_terms VALUES (?,1,?,?,?,?)",
                (key, proposal["starts_at"], encode(proposal["eligible_types"]),
                 encode(proposal["cost_policy"]), proposal["livery"]))
    for route in proposal["routes"]:
        con.execute("""INSERT INTO acmi_routes VALUES (:contract_id,:route_id,:origin,:destination,:flight_number,
                       :planned_minutes,:payload_profile)""", dict(route, contract_id=key))
    for tier in proposal["tiers"]:
        con.execute("""INSERT INTO acmi_tiers VALUES (:contract_id,1,:ordinal,:name,:target_minutes,:rate_cents)""",
                    dict(tier, contract_id=key))
        con.executemany("""INSERT INTO acmi_tier_routes VALUES (:contract_id,1,:ordinal,:route_id,:frequency,
                           :operating_days,:start_minute,:end_minute)""",
                        (dict(link, contract_id=key, ordinal=tier["ordinal"]) for link in tier["routes"]))
    selected = proposal["current_tier"]
    con.execute("UPDATE acmi_contracts SET status='awarded',current_version=1,current_tier=? WHERE id=?",
                (selected, key))
    previous = dict(status="draft", revision=row["revision"])
    if legacy:
        previous["legacy_configuration"] = legacy
    audit(con, key, "award", actor, reason, now, previous,
          dict(status="awarded", version=1, tier=selected, revision=rev))


def confirmation(body):
    if body.get("confirmed") is not True:
        raise ValueError("Confirm this action before continuing.")
    return text(body.get("reason"), "administrative reason", 500)


def change_tier(con, row, body, actor, now):
    if row["status"] != "awarded":
        raise Conflict("Tier changes require an awarded contract.")
    version, old = row["current_version"], row["current_tier"]
    target = acmi._whole(body.get("tier"), "target tier")
    if target == old:
        raise ValueError("Choose a different tier.")
    if not con.execute("""SELECT 1 FROM acmi_tier_routes WHERE contract_id=? AND version=? AND ordinal=?""",
                       (row["id"], version, target)).fetchone():
        raise ValueError("Choose a configured tier in the current terms version.")
    reason = confirmation(body)
    con.execute("UPDATE acmi_contracts SET current_tier=?,revision=revision+1 WHERE id=?", (target, row["id"]))
    audit(con, row["id"], "tier_change", actor, reason, now, dict(version=version, tier=old, revision=row["revision"]),
          dict(version=version, tier=target, revision=row["revision"] + 1))


def save_customer(con, body):
    name = text(body.get("name"), "customer name", 120)
    branding = text(body.get("branding"), "brand label", 100, optional=True)
    active = body.get("active")
    if type(active) is not bool:
        raise ValueError("Choose whether the customer is available for new contracts.")
    key = body.get("id")
    if key is None:
        code = text(body.get("code"), "customer code", 20).upper()
        if not re.fullmatch(r"[A-Z0-9_-]+", code):
            raise ValueError("Use letters, numbers, hyphens or underscores in the customer code.")
        if con.execute("SELECT 1 FROM acmi_customers WHERE code=?", (code,)).fetchone():
            raise Conflict("That customer code is already in use.")
        key = uuid4().hex
        con.execute("INSERT INTO acmi_customers(id,code,name,branding,active,revision) VALUES (?,?,?,?,?,1)",
                    (key, code, name, branding, active))
    else:
        key = text(key, "customer ID", 100)
        current = con.execute("SELECT revision FROM acmi_customers WHERE id=?", (key,)).fetchone()
        if not current:
            raise Missing("Customer not found.")
        revision(body, current["revision"])
        con.execute("UPDATE acmi_customers SET name=?,branding=?,active=?,revision=revision+1 WHERE id=?",
                    (name, branding, active, key))
    return {"id": key}


def register(app, db, settings, context):
    bp = Blueprint("acmi_admin", __name__, url_prefix="/api/staff/acmi")

    def signer():
        return URLSafeTimedSerializer(app.secret_key, salt="pac-staff-acmi-v1")

    def scope():
        return [session.get("pid"), session.get("hoppie_csrf_scope")]

    def permissions(con, *, edit=False, full=False):
        pilot = auth.session_pilot(con)
        if not pilot:
            raise Denied("Sign in with an active Staff session.")
        policy = settings()
        if not acmi.enabled(policy):
            raise Missing("ACMI administration is unavailable.")
        grants = set(company.grants_of(con, pilot["id"]))
        can_edit = pilot["staff"] or {ACMI_VIEW, ACMI_DRAFT} <= grants
        if ((full and not pilot["staff"]) or (edit and not can_edit)
                or not (pilot["staff"] or ACMI_VIEW in grants or company.is_observer(con, pilot["id"]))):
            raise Denied("Your Staff account does not have the required ACMI permission.")
        return pilot, bool(can_edit), policy

    def command(action, *, full=False, read_only=False):
        token = request.headers.get("X-ACMI-CSRF", "")
        try:
            valid = len(token) <= 400 and scope()[1] and signer().loads(token, max_age=3600) == scope()
        except BadData:
            valid = False
        if (not valid or not request.is_json or request.headers.get("Sec-Fetch-Site") in ("cross-site", "same-site")
                or not auth.same_origin(app, session_token=True)):
            raise Denied("Refresh ACMI Contracts and submit from your Staff session.")
        if request.content_length is None or request.content_length > 600_000:
            raise ValueError("The ACMI command exceeds the request size limit.")
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            raise ValueError("Expected an ACMI command.")
        with closing(db()) as con, con:
            con.execute("BEGIN" if read_only and body.get("action") == "validate" else "BEGIN IMMEDIATE")
            pilot, _, policy = permissions(con, edit=not full, full=full)
            result = action(con, body, pilot["id"], int(time.time()), policy)
        return jsonify(result)

    @bp.after_request
    def no_cache(response):
        response.headers["Cache-Control"] = "private, no-store"
        return response

    @bp.errorhandler(ValueError)
    def invalid(exc):
        code = {Denied: 403, Missing: 404, Conflict: 409}.get(type(exc), 400)
        return jsonify(error=str(exc)), code

    @bp.errorhandler(sqlite3.Error)
    def database_error(exc):
        if (getattr(exc, "sqlite_errorcode", 0) & 255) in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            return jsonify(error="ACMI records are busy. Retry this operation."), 409
        app.logger.error("ACMI database operation failed", exc_info=exc)
        return jsonify(error="The ACMI command could not be completed."), 500

    @bp.get("")
    def index():
        with closing(db()) as con, con:
            con.execute("BEGIN")
            pilot, can_edit, policy = permissions(con)
            if request.args.get("availability") == "1":
                return jsonify(available=True)
            can_write = can_edit and bool(scope()[1])
            result = dict(customers=[{**dict(r), "active": bool(r["active"])} for r in con.execute(
                "SELECT id,code,name,branding,active,revision FROM acmi_customers ORDER BY name COLLATE NOCASE,id")],
                contracts=catalogue(con), statuses=acmi.STATUSES,
                can_edit=can_write, full_staff=bool(pilot["staff"] and can_write))
            if can_write:
                result.update(csrf=signer().dumps(scope()),
                              fleet={k: a.get("name", k) for k, a in context["fleet"]().items() if not a.get("retired")},
                              liveries=liveries(context))
                try:
                    result["rate_limits"] = acmi.rate_limits(policy)
                except ValueError:
                    result["rate_error"] = "The current ACMI rate policy is invalid."
            return jsonify(result)

    @bp.get("/contracts/<key>")
    def inspect(key):
        with closing(db()) as con, con:
            con.execute("BEGIN")
            permissions(con)
            requested = request.args.get("proposal_revision")
            if requested is not None:
                if not re.fullmatch(r"[1-9][0-9]{0,18}", requested):
                    raise ValueError("Choose a valid draft proposal revision.")
                requested = acmi._whole(int(requested), "proposal revision")
            return jsonify(detail(con, key, requested))

    @bp.post("/drafts")
    def drafts():
        return command(lambda con, body, actor, now, policy: prepare_draft(con, body, actor, now, policy, context),
                       read_only=True)

    @bp.post("/customers")
    def customers():
        return command(lambda con, body, *_: save_customer(con, body), full=True)

    @bp.post("/contracts/<key>/award")
    @bp.post("/contracts/<key>/tier")
    @bp.post("/contracts/<key>/discard")
    def administer(key):
        action = request.path.rsplit("/", 1)[-1]

        def change(con, body, actor, now, policy):
            row = contract_row(con, key)
            revision(body, row["revision"])
            if action == "award":
                award(con, row, body, actor, now, policy, context)
            elif action == "tier":
                change_tier(con, row, body, actor, now)
            else:
                require_draft(row)
                if body.get("confirmed") is not True:
                    raise ValueError("Confirm draft deletion before continuing.")
                acmi.delete_draft(con, key)
                return {"id": key}
            return {"id": key, "revision": row["revision"] + 1}

        return command(change, full=True)

    app.register_blueprint(bp)
