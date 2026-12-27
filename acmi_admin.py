"""Staff administration of ACMI commercial proposals and established contracts."""
from contextlib import closing
import json
import re
import sqlite3
import time
import unicodedata
from uuid import uuid4

from flask import Blueprint, abort, jsonify, request, session
from itsdangerous import BadData, URLSafeTimedSerializer

import acmi
import acmi_coverage
import acmi_fleet
import acmi_lifecycle
import acmi_numbers
import acmi_operations
import schedule_calendar as cal
import schedules as soc
import shop_art
import auth
import company
from staff_capabilities import ACMI_DRAFT, ACMI_MUTATIONS, ACMI_VIEW, CATALOGUE

COSTS = ("fuel", "landing_fees", "handling", "navigation")
HEADER = ("customer_id", "name", "starts_at", "ends_at", "base", "approved_aircraft_count")
PAGE_SIZE = 40
CONTRACTS = """SELECT c.*, d.proposal, COALESCE(json_extract(d.proposal,'$.customer_id'),c.customer_id) AS customer_key,
                      COALESCE(json_extract(d.proposal,'$.name'),c.name) AS display_name
               FROM acmi_contracts c LEFT JOIN acmi_draft_revisions d
               ON c.status='draft' AND d.contract_id=c.id AND d.revision=c.revision"""
DRAFT_ACTIONS = ("create", "edit", "duplicate", "validate")


def delegated_mutations(grants):
    return tuple(cap for cap in ACMI_MUTATIONS
                 if cap in grants and set(CATALOGUE[cap].prerequisites) <= grants)


class Denied(ValueError):
    pass


class Conflict(ValueError):
    pass


class DuplicateCustomer(Conflict):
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
    models = rows(con, "terms_models", key, "AND version=?", (version,))
    model = models[0] if models else {}
    requirements = json.loads(model.get("requirements", "{}"))
    service = model.get("service_model", "fixed_timetable")
    tiers = rows(con, "tiers", key, "AND version=? ORDER BY ordinal", (version,))
    links = rows(con, "tier_routes", key, "AND version=? ORDER BY ordinal,route_id", (version,))
    for tier in tiers:
        tier["routes"] = [pick(link, ("route_id", "frequency", "operating_days", "start_minute", "end_minute"))
                          for link in links if link["ordinal"] == tier["ordinal"]]
    for tier in tiers:
        requirements_for_tier = requirements.get(str(tier["ordinal"]), [])
        if service == "flexible_frequency":
            tier["commitments"] = requirements_for_tier
        elif service == "on_demand":
            tier["routes"] = requirements_for_tier
    return {**pick(row, HEADER), "eligible_types": json.loads(settings.get("eligible_types", "[]")),
            "cost_policy": json.loads(settings.get("cost_policy", "{}")), "livery": settings.get("livery"),
            "type_liveries": requirements.get("_liveries", {}),
            "current_tier": row["current_tier"] or 1,
            "routes": [pick(route, ("route_id", "origin", "destination", "planned_minutes", "payload_profile",
                                    "flight_number")) for route in rows(con, "routes", key, "ORDER BY route_id")],
            "tiers": [pick(tier, ("ordinal", "name", "target_minutes", "rate_cents", "routes"))
                      | ({"commitments": tier["commitments"]} if "commitments" in tier else {}) for tier in tiers],
            "service_model": service, "aircraft_commitment": model.get("aircraft_commitment", "dedicated"),
            "operating_divisions": json.loads(model.get("operating_divisions", "[]")),
            "operating_restrictions": model.get("operating_restrictions"),
            "approved_aircraft_count": None if model.get("aircraft_commitment") == "shared_fleet"
            else row["approved_aircraft_count"]}


def proposal_document(saved):
    return {**acmi.MODEL_DEFAULTS, "operating_divisions": [], **json.loads(saved)}


def configuration(con, row, saved=None):
    if row["status"] == "draft":
        if saved is None:
            record = con.execute("""SELECT proposal FROM acmi_draft_revisions
                                    WHERE contract_id=? AND revision=?""", (row["id"], row["revision"])).fetchone()
            saved = record[0] if record else None
        if saved:
            return proposal_document(saved)
    return legacy_config(con, row)


def tier_summary(proposal, tier):
    if proposal["service_model"] != "fixed_timetable":
        return {}
    planned = {r["route_id"]: r["planned_minutes"] for r in proposal["routes"]}
    departures = sum(r["frequency"] * r["operating_days"].bit_count() for r in tier["routes"])
    minutes = sum(r["frequency"] * r["operating_days"].bit_count() * planned[r["route_id"]]
                  for r in tier["routes"] if r["route_id"] in planned)
    return dict(weekly_departures=departures, weekly_minutes=minutes)


def page_offset(value):
    if not re.fullmatch(r"[0-9]{1,6}", value):
        raise ValueError("Choose a valid catalogue page.")
    return (max(1, int(value)) - 1) * PAGE_SIZE


def catalogue(con, args):
    # Page summary rows before decoding any proposal or projecting routes.
    query = text(args.get("q", ""), "contract search", 120, optional=True) or ""
    status = args.get("status", "")
    customer = args.get("customer", "")
    if status and status not in acmi.STATUSES and status != "expired":
        raise ValueError("Choose a valid contract status.")
    filters = []
    params = []
    if query:
        filters.append("""instr(lower(c.id || ' ' || c.display_name || ' ' || u.name || ' ' || u.code || ' ' ||
                           COALESCE(json_extract(c.proposal,'$.base'),c.base) || ' ' ||
                           COALESCE(json_extract(c.proposal,'$.eligible_types'),t.eligible_types,'')), lower(?))""")
        params.append(query)
    if status == "expired":
        filters.append("c.status NOT IN ('draft','completed','terminated') AND c.ends_at<=?")
        params.append(int(time.time()))
    elif status:
        filters.append("c.status=?")
        params.append(status)
    if customer:
        filters.append("c.customer_key=?")
        params.append(customer)
    where = "WHERE " + " AND ".join(filters) if filters else ""
    records = con.execute(f"""WITH proposals AS ({CONTRACTS})
        SELECT c.*,u.name AS customer_name,u.code AS customer_code,u.id AS brand_customer, art.asset AS logo_asset,t.eligible_types AS stored_types,
               ti.name AS tier_name,ti.ordinal,ti.rate_cents,ti.target_minutes,m.service_model,m.aircraft_commitment
        FROM proposals c JOIN acmi_customers u ON u.id=c.customer_key
        LEFT JOIN achievement_artwork art ON art.kind='acmi_customer' AND art.subject=u.id
        LEFT JOIN acmi_contract_terms t ON t.contract_id=c.id AND t.version=COALESCE(c.current_version,
           (SELECT MAX(version) FROM acmi_contract_terms WHERE contract_id=c.id))
        LEFT JOIN acmi_tiers ti ON ti.contract_id=t.contract_id AND ti.version=t.version AND ti.ordinal=COALESCE(c.current_tier,1)
        LEFT JOIN acmi_terms_models m ON m.contract_id=t.contract_id AND m.version=t.version
        {where} ORDER BY c.display_name COLLATE NOCASE,c.id LIMIT ? OFFSET ?""",
        (*params, PAGE_SIZE + 1, page_offset(args.get("page", "1")))).fetchall()
    result = []
    tier_keys = ("ordinal", "name", "target_minutes", "rate_cents")
    for row in records[:PAGE_SIZE]:
        if row["proposal"]:
            p = proposal_document(row["proposal"])
            tier = next((x for x in p["tiers"] if x["ordinal"] == p["current_tier"]), None)
        else:
            p = dict(row)
            p.update(service_model=row["service_model"] or "fixed_timetable",
                     aircraft_commitment=row["aircraft_commitment"] or "dedicated",
                     approved_aircraft_count=None if row["aircraft_commitment"] == "shared_fleet"
                     else row["approved_aircraft_count"], eligible_types=json.loads(row["stored_types"] or "[]"))
            tier = dict(row, name=row["tier_name"]) if row["ordinal"] else None
        result.append({**pick(row, ("id", "status", "revision", "customer_name", "customer_code")), **pick(p, HEADER),
                       **pick(p, ("service_model", "aircraft_commitment", "eligible_types")),
                       "tier": pick(tier, tier_keys) if tier else None,
                       "customer_logo_url": logo_url(row["brand_customer"], row["logo_asset"])})
    return result, len(records) > PAGE_SIZE


def logo_url(customer, asset):
    return f"/api/staff/acmi/customers/{customer}/logo/{asset}" if shop_art.valid_id(asset) else None


CUSTOMER_FIELDS = """c.id,c.code,c.name,c.branding,c.active,c.revision,c.number_namespace,c.number_start,a.asset AS logo_asset"""
CUSTOMER_JOIN = """acmi_customers c LEFT JOIN achievement_artwork a ON a.kind='acmi_customer' AND a.subject=c.id"""


def customer_record(row):
    record = dict(row)
    record["active"] = bool(record["active"])
    record["logo_url"] = logo_url(record["id"], record.pop("logo_asset"))
    return record


def customer_page(con, args, *, lookup=False):
    query = text(args.get("customer_q", ""), "customer search", 120, optional=True) or ""
    scope = "AND active=1" if lookup else ""
    offset = 0 if lookup else page_offset(args.get("customer_page", "1"))
    records = con.execute(f"""SELECT {CUSTOMER_FIELDS} FROM {CUSTOMER_JOIN}
            WHERE (instr(lower(name),lower(?)) OR instr(lower(code),lower(?))) {scope}
            ORDER BY name COLLATE NOCASE,c.id LIMIT ? OFFSET ?""",
            (query, query, PAGE_SIZE + 1, offset)).fetchall()
    result = [customer_record(r) for r in records[:PAGE_SIZE]]
    if not lookup and result:
        keys = [r["id"] for r in result]
        counts = dict(con.execute(f"""WITH proposals AS ({CONTRACTS})
            SELECT customer_key, count(*) FROM proposals WHERE customer_key IN (SELECT value FROM json_each(?))
            GROUP BY customer_key""", (encode(keys),)).fetchall())
        for r in result:
            r["contract_count"] = counts.get(r["id"], 0)
    return result, len(records) > PAGE_SIZE


def detail(con, key, proposal_revision=None, history_offset=0):
    row = contract_row(con, key)
    if proposal_revision is None:
        proposal = configuration(con, row)
    else:
        saved = con.execute("SELECT proposal FROM acmi_draft_revisions WHERE contract_id=? AND revision=?",
                            (key, proposal_revision)).fetchone()
        if not saved:
            raise Missing("Proposal revision not found.")
        proposal = proposal_document(saved["proposal"])
    history = rows(con, "history", key, """ORDER BY at DESC,
        CASE WHEN json_valid(new_state) THEN CAST(json_extract(new_state,'$.revision') AS INTEGER) END DESC,
        id DESC LIMIT ? OFFSET ?""", (PAGE_SIZE + 1, history_offset))
    # Prior PR1 audit states are arbitrary strings. Only project known structured
    # fields from PR2 events, and keep the internal legacy archive private.
    events = []
    for event in history[:PAGE_SIZE]:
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
    return {**pick(row, ("id", "status", "revision", "current_version")), "proposal": proposal,
            "proposal_revision": proposal_revision,
            "customer": customer_record(con.execute(f"SELECT {CUSTOMER_FIELDS} FROM {CUSTOMER_JOIN} WHERE c.id=?",
                                                     (proposal["customer_id"],)).fetchone()),
            "summaries": {tier["ordinal"]: tier_summary(proposal, tier) for tier in proposal["tiers"]},
            "history": events, "history_more": len(history) > PAGE_SIZE}


def normalize(data, prior):
    if not isinstance(data, dict):
        raise ValueError("Enter contract terms.")
    proposal = {k: data.get(k) for k in HEADER}
    for key, limit in (("name", 120), ("customer_id", 100), ("base", 4)):
        proposal[key] = text(data.get(key), key.replace("_", " "), limit)
    proposal.update(eligible_types=data.get("eligible_types"), cost_policy=data.get("cost_policy"),
                    current_tier=data.get("current_tier"),
                    livery=text(data.get("livery", prior.get("livery")), "livery", 100, optional=True))
    associations = data.get("type_liveries", prior.get("type_liveries", {}))
    if not isinstance(associations, dict) or len(associations) > 64:
        raise ValueError("Choose at most one livery for each eligible aircraft type.")
    proposal["type_liveries"] = {text(code, "aircraft type", 16): text(asset, "livery", 100)
                                 for code, asset in associations.items()}
    old_numbers = {row["route_id"]: row.get("flight_number") for row in prior.get("routes", [])}
    routes = []
    for item in acmi._rows(data, "routes"):
        route_id = text(item.get("route_id"), "route ID", 100)
        routes.append(dict(route_id=route_id, origin=text(item.get("origin"), "origin", 4),
                           destination=text(item.get("destination"), "destination", 4),
                           planned_minutes=item.get("planned_minutes"),
                           payload_profile=text(item.get("payload_profile"), "payload profile", 100, optional=True),
                           flight_number=old_numbers.get(route_id)))
    # An older client editing a fixed draft can omit the additive fields.
    # An older client cannot silently convert a newer non-fixed draft.
    for key, default in acmi.MODEL_DEFAULTS.items():
        proposal[key] = data.get(key, prior.get(key, [] if key == "operating_divisions" else default))
    proposal["operating_restrictions"] = text(proposal["operating_restrictions"], "operating restrictions",
                                              500, optional=True)
    service = proposal["service_model"]
    tiers = []
    for tier in acmi._rows(data, "tiers"):
        entry = dict(ordinal=tier.get("ordinal"), name=text(tier.get("name"), "tier name", 80),
                     target_minutes=tier.get("target_minutes"), rate_cents=tier.get("rate_cents"), routes=[])
        if service == "flexible_frequency":
            if tier.get("routes"):
                raise ValueError("Configure flexible routes within ordered fulfillment commitments.")
            entry["commitments"] = [
                dict(commitment_id=text(c.get("commitment_id"), "commitment ID", 100),
                     **{key: c.get(key) for key in ("unit", "period", "required_count", "route_ids")})
                for c in acmi._rows(tier, "commitments")]
        else:
            if tier.get("commitments"):
                raise ValueError("Fulfillment commitments apply to Flexible Frequency.")
            if service == "on_demand":
                entry["routes"] = acmi._rows(tier, "routes")
            else:
                entry["routes"] = [
                    {**{k: link.get(k) for k in ("route_id", "frequency", "operating_days")},
                     "start_minute": link.get("start_minute", 0), "end_minute": link.get("end_minute", 1440)}
                    for link in acmi._rows(tier, "routes")]
        tiers.append(entry)
    return dict(proposal, routes=routes, tiers=tiers)


def validate(con, proposal, settings, context):
    fleet = {code: airframe for code, airframe in context["fleet"]().items() if not airframe.get("retired")}
    acmi.validate_contract(con, proposal, fleet=fleet, airports=context["airports"], settings=settings,
                           divisions=context["divisions"])
    if set(proposal["cost_policy"]) != set(COSTS):
        raise ValueError("Choose who pays each operating cost.")
    issues = [entry for entry in selected_liveries(proposal, liveries(context)) if entry["issue"]]
    if issues:
        raise ValueError(issues[0]["issue"])


def liveries(context):
    fields = ("id", "type", "title", "sim", "model", "registration", "version", "painter")
    return {r["id"]: {field: r.get(field) or "" for field in fields}
            for r in context["liveries"]() if r.get("id")}


def selected_liveries(proposal, catalogue):
    selected = dict(proposal.get("type_liveries", {}))
    if legacy := proposal.get("livery"):
        selected[""] = legacy
    result = []
    for code, asset in selected.items():
        row = catalogue.get(asset)
        issue = None
        if not row:
            issue = f"Livery {asset} is unavailable. Select a replacement or clear the requirement."
        elif not code and row["type"] in proposal.get("type_liveries", {}):
            issue = f"Clear the historical selection or the aircraft-specific livery for {row['type']}."
        elif (code and code != row["type"]) or row["type"] not in proposal["eligible_types"]:
            issue = f"Livery {row['title'] or asset} is incompatible with the eligible aircraft types."
        result.append({**(row or {"id": asset}), "aircraft_type": code or (row or {}).get("type"), "issue": issue})
    return result


def audit(con, key, action, actor, reason, now, old=None, new=None):
    con.execute("""INSERT INTO acmi_history(id,contract_id,action,actor,reason,at,old_state,new_state)
                   VALUES (?,?,?,?,?,?,?,?)""",
                (uuid4().hex, key, action, actor, reason, now, encode(old), encode(new)))


def start_draft(con, key, proposal, rev):
    con.execute("""INSERT INTO acmi_contracts(id,customer_id,name,starts_at,ends_at,base,
                   approved_aircraft_count,revision) VALUES (?,?,?,?,?,?,?,?)""",
                (key, *(proposal[k] for k in HEADER[:-1]), proposal["approved_aircraft_count"] or 1, rev))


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
    if source and action != "duplicate":
        acmi_lifecycle.validate_successor(con, source["id"], proposal)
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
    old = {table: rows(con, table, key) for table in ("contract_terms", "routes", "tiers", "tier_routes", "terms_models")}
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
    link = acmi_lifecycle.validate_successor(con, row["id"], proposal)
    acmi_lifecycle.approve_successor(con, link, row, actor, now, reason)
    if link:
        con.execute("DELETE FROM acmi_successor WHERE successor=?", (row["id"],))
    legacy = finalize_header(con, row, proposal)
    if link:
        con.execute("INSERT INTO acmi_successor VALUES (?,?,?)", (row["id"], link["predecessor"], link["kind"]))

    key, rev = row["id"], row["revision"] + 1
    con.execute("INSERT INTO acmi_contract_terms VALUES (?,1,?,?,?,?)",
                (key, proposal["starts_at"], encode(proposal["eligible_types"]),
                 encode(proposal["cost_policy"]), proposal["livery"]))
    for route in proposal["routes"]:
        con.execute("""INSERT INTO acmi_routes VALUES (:contract_id,:route_id,:origin,:destination,:flight_number,
                       :planned_minutes,:payload_profile)""", dict(route, contract_id=key))
    service = proposal["service_model"]
    requirements = {"_liveries": proposal.get("type_liveries", {})}
    for tier in proposal["tiers"]:
        con.execute("""INSERT INTO acmi_tiers VALUES (:contract_id,1,:ordinal,:name,:target_minutes,:rate_cents)""",
                    dict(tier, contract_id=key))
        if service == "fixed_timetable":
            con.executemany("""INSERT INTO acmi_tier_routes VALUES (:contract_id,1,:ordinal,:route_id,:frequency,
                               :operating_days,:start_minute,:end_minute)""",
                            (dict(link, contract_id=key, ordinal=tier["ordinal"]) for link in tier["routes"]))
        else:
            requirements[tier["ordinal"]] = tier["commitments"] if service == "flexible_frequency" else tier["routes"]
    con.execute("INSERT INTO acmi_terms_models VALUES (?,1,?,?,?,?,?)",
                (key, service, proposal["aircraft_commitment"], encode(proposal["operating_divisions"]),
                 proposal["operating_restrictions"], encode(requirements)))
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
    if not any(t["ordinal"] == target for t in configuration(con, row)["tiers"]):
        raise ValueError("Choose a configured tier in the current terms version.")
    reason = confirmation(body)
    con.execute("UPDATE acmi_contracts SET current_tier=?,revision=revision+1 WHERE id=?", (target, row["id"]))
    audit(con, row["id"], "tier_change", actor, reason, now, dict(version=version, tier=old, revision=row["revision"]),
          dict(version=version, tier=target, revision=row["revision"] + 1))


def tier_impact(con, row, proposal, target, now):
    def routes(tier):
        return {item["route_id"] for item in tier["routes"]} | {
            route for item in tier.get("commitments", ()) for route in item["route_ids"]}
    old = next(t for t in proposal["tiers"] if t["ordinal"] == row["current_tier"])
    authorized = routes(target)
    result = dict(added=sorted(authorized - routes(old)), retained=[], removed=[], superseded=[])
    plans = acmi_coverage.active_plans(con, row["id"], now, acmi.MAX_TIMESTAMP)
    if len(plans) > acmi_coverage.PLAN_LIMIT:
        raise ValueError("The tier change exceeds the planning review limit. Withdraw or reconcile older preparations first.")
    active = {p["id"]: p for p in plans if not p["successor"] and not p["withdrawn"]}
    for plan_id, raw in acmi_coverage.sectors(con, active):
        sector = json.loads(raw)
        if sector["arr"] <= now:
            continue
        route = sector.get("route_id")
        kind = active[plan_id]["kind"]
        if route is None or route in authorized:
            classification = "retained" if route is None or kind == "fixed_timetable" and any(
                x == y for x in old["routes"] for y in target["routes"] if x["route_id"] == route) else "superseded"
        else:
            classification = "removed"
        result[classification].append(dict(id=sector["id"], plan_id=plan_id, route_id=route))
    return result


def customer_name_key(value):
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def check_customer_name(con, name, key, body):
    if body.get("confirm_duplicate_name") is True:
        return
    normalized = customer_name_key(name)
    if any(customer_name_key(r["name"]) == normalized
           for r in con.execute("SELECT name FROM acmi_customers WHERE id<>?", (key,))):
        raise DuplicateCustomer("A customer already uses this name. Inspect the registry or confirm a distinct organization.")


def save_customer(con, body, artwork_root, normalized_image):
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
        check_customer_name(con, name, key, body)
        con.execute("INSERT INTO acmi_customers(id,code,name,branding,active,revision) VALUES (?,?,?,?,?,1)",
                    (key, code, name, branding, active))
    else:
        key = text(key, "customer ID", 100)
        current = con.execute("SELECT revision,name FROM acmi_customers WHERE id=?", (key,)).fetchone()
        if not current:
            raise Missing("Customer not found.")
        revision(body, current["revision"])
        if customer_name_key(name) != customer_name_key(current["name"]):
            check_customer_name(con, name, key, body)
        con.execute("UPDATE acmi_customers SET name=?,branding=?,active=?,revision=revision+1 WHERE id=?",
                    (name, branding, active, key))
    if "number_namespace" in body or "number_start" in body:
        namespace = cal.namespace(body["number_namespace"]) if body.get("number_namespace") else None
        start = cal.bounded(body["number_start"], 1, 999999, "Preferred first number") if body.get("number_start") else None
        if start and not namespace:
            raise ValueError("Enter a namespace for the preferred flight number.")
        con.execute("UPDATE acmi_customers SET number_namespace=?,number_start=? WHERE id=?", (namespace, start, key))
    if normalized_image is not None:
        if body.get("remove_logo"):
            raise ValueError("Choose either a replacement logo or removal.")
        asset = shop_art.save(con, artwork_root, *normalized_image)
        con.execute("INSERT OR REPLACE INTO achievement_artwork VALUES ('acmi_customer',?,?)", (key, asset))
    elif body.get("remove_logo") is True:
        con.execute("DELETE FROM achievement_artwork WHERE kind='acmi_customer' AND subject=?", (key,))
    return {"id": key, "customer": customer_record(con.execute(
        f"SELECT {CUSTOMER_FIELDS} FROM {CUSTOMER_JOIN} WHERE c.id=?", (key,)).fetchone())}


def register(app, db, settings, context):
    bp = Blueprint("acmi_admin", __name__, url_prefix="/api/staff/acmi")

    def signer():
        return URLSafeTimedSerializer(app.secret_key, salt="pac-staff-acmi-v1")

    def scope():
        return [session.get("pid"), session.get("hoppie_csrf_scope")]

    def permissions(con):
        pilot = auth.session_pilot(con)
        if not pilot:
            raise Denied("Sign in with an active Staff session.")
        policy = settings()
        if not acmi.enabled(policy):
            raise Missing("ACMI administration is unavailable.")
        if pilot["staff"]:
            return pilot, ACMI_MUTATIONS, policy
        grants = set(company.grants_of(con, pilot["id"]))
        if ACMI_VIEW in grants:
            return pilot, delegated_mutations(grants), policy
        if company.is_observer(con, pilot["id"]):
            return pilot, (), policy
        raise Denied("Your Staff account does not have the ACMI inspection permission.")

    def command(action, *, read_only=False, artwork=False):
        token = request.headers.get("X-ACMI-CSRF", "")
        try:
            valid = len(token) <= 400 and scope()[1] and signer().loads(token, max_age=3600) == scope()
        except BadData:
            valid = False
        multipart = artwork and request.mimetype == "multipart/form-data"
        if (not valid or not (request.is_json or multipart) or request.headers.get("Sec-Fetch-Site") in ("cross-site", "same-site")
                or not auth.same_origin(app, session_token=True)):
            raise Denied("Refresh ACMI Contracts and submit from your Staff session.")
        limit = shop_art.MAX_BYTES + 65536 if multipart else 600_000
        if request.content_length is None or request.content_length > limit:
            raise ValueError("The ACMI command exceeds the request size limit.")
        if multipart:
            try:
                body = json.loads(request.form.get("customer", ""))
            except ValueError:
                raise ValueError("Expected a customer command.") from None
        else:
            body = request.get_json(silent=True)
        if not isinstance(body, dict):
            raise ValueError("Expected an ACMI command.")
        body.pop("_normalized_logo", None)
        upload = request.files.get("logo") if multipart else None
        if upload:
            with closing(db()) as con:
                _, allowed, _ = permissions(con)
                if company.capability_for(request.url_rule.rule, request.method) not in allowed:
                    raise Denied("Your Staff account does not have the required ACMI permission.")
            body["_normalized_logo"] = shop_art.normalize(upload.stream, "artwork")
        with closing(db()) as con, con:
            con.execute("BEGIN" if read_only and body.get("action") == "validate" else "BEGIN IMMEDIATE")
            pilot, allowed, policy = permissions(con)
            permission = company.capability_for(request.url_rule.rule, request.method)
            if permission not in allowed:
                raise Denied("Your Staff account does not have the required ACMI permission.")
            result = action(con, body, pilot["id"], int(time.time()), policy)
        return jsonify(result)

    @bp.after_request
    def no_cache(response):
        response.headers["Cache-Control"] = "private, no-store"
        return response

    @bp.errorhandler(ValueError)
    def invalid(exc):
        if isinstance(exc, DuplicateCustomer):
            return jsonify(error=str(exc), code="duplicate_customer_name"), 409
        code = {Denied: 403, Missing: 404, Conflict: 409, cal.Conflict: 409}.get(type(exc), 400)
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
            pilot, allowed, policy = permissions(con)
            if request.args.get("availability") == "1":
                return jsonify(available=True)
            if request.args.get("customer_lookup") == "1":
                customers, more = customer_page(con, request.args, lookup=True)
                return jsonify(customers=customers, more=more)
            contracts, more = catalogue(con, request.args)
            if request.args.get("contracts_only") == "1":
                return jsonify(contracts=contracts, more=more)
            customers, customers_more = customer_page(con, request.args)
            allowed = allowed if scope()[1] else ()
            can_edit = ACMI_DRAFT in allowed
            result = dict(customers=customers, customers_more=customers_more, contracts=contracts, more=more,
                          statuses=acmi.STATUSES, can_edit=can_edit, full_staff=bool(pilot["staff"] and allowed),
                          permissions=allowed)
            if allowed:
                result["csrf"] = signer().dumps(scope())
            if can_edit:
                result.update(fleet={k: a.get("name", k) for k, a in context["fleet"]().items() if not a.get("retired")},
                              liveries=liveries(context), divisions=sorted(context["divisions"]))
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
            record = detail(con, key, requested, page_offset(request.args.get("history_page", "1")))
            record["commercial_links"] = acmi_lifecycle.links(con, key)
            record["selected_liveries"] = selected_liveries(record["proposal"], liveries(context))
            if requested is None and record["current_version"] is not None:
                contract = contract_row(con, key)
                record["aircraft_commitments"] = acmi_fleet.inspect(
                    con, contract, context["fleet"](), int(time.time()),
                    history_offset=page_offset(request.args.get("aircraft_page", "1")), page_size=PAGE_SIZE)
                record["operational_planning"] = acmi_operations.read(
                    con, contract, offset=(page_offset(request.args.get("operations_page", "1")) // PAGE_SIZE)
                    * acmi_operations.PAGE_SIZE, selected=request.args.get("operational_plan"))
                coverage, checks = acmi_coverage.snapshot(
                    con, contract, record["proposal"], record["aircraft_commitments"], record["operational_planning"],
                    record["selected_liveries"], context["fleet"](), int(time.time()), request.args.get("coverage_date"))
                record.update(coverage=coverage, readiness=checks,
                              lifecycle_dependencies=acmi_lifecycle.dependencies(con, key, int(time.time())))
            return jsonify(record)

    @bp.post("/drafts")
    def drafts():
        return command(lambda con, body, actor, now, policy: prepare_draft(con, body, actor, now, policy, context),
                       read_only=True)

    @bp.post("/customers")
    def customers():
        return command(lambda con, body, *_:
                       save_customer(con, body, context["artwork_root"], body.get("_normalized_logo")), artwork=True)

    @bp.get("/customers/<key>/logo/<asset>")
    def customer_logo(key, asset):
        with closing(db()) as con:
            permissions(con)
            if not con.execute("""SELECT 1 FROM achievement_artwork
                    WHERE kind='acmi_customer' AND subject=? AND asset=?""", (key, asset)).fetchone():
                abort(404)
            return shop_art.deliver(con, context["artwork_root"], asset, "small", private=True)

    @bp.post("/contracts/<key>/aircraft")
    def aircraft(key):
        def apply(con, body, actor, now, policy):
            row = contract_row(con, key)
            revision(body, row["revision"])
            reason = confirmation(body)
            action = body.get("action")
            if action not in ("assign", "substitute", "release"):
                raise ValueError("Choose an aircraft commitment action.")
            asset = text(body.get("asset_id"), "aircraft", 64) if action != "release" else None
            assignment = text(body.get("assignment_id"), "current assignment", 64) if action != "assign" else None
            if assignment:
                if acmi_lifecycle.protected(con, key):
                    raise Conflict("A booking or pending report still depends on this agreement.")
                current = con.execute("""SELECT asset_id FROM acmi_aircraft_commitments
                    WHERE id=? AND contract_id=? AND released_at IS NULL""", (assignment, key)).fetchone()
                if current and acmi_operations.aircraft_dependency(con, key, current["asset_id"], assignment, now):
                    raise Conflict("An approved future preparation still references this aircraft. Reconcile it before changing the commitment.")
                if action == "release":
                    deps = acmi_lifecycle.dependencies(con, key, now)
                    if deps["approved"] and deps["aircraft"] <= row["approved_aircraft_count"]:
                        raise Conflict("Reconcile future approved plans before releasing contracted aircraft capacity.")
            try:
                old, new = acmi_fleet.change(con, row, action, asset, assignment, reason, actor, now, context["fleet"]())
            except ValueError as exc:
                raise Conflict(str(exc)) from exc
            new_revision = row["revision"] + 1
            con.execute("UPDATE acmi_contracts SET revision=? WHERE id=?", (new_revision, key))
            audit(con, key, "aircraft_" + action, actor, reason, now,
                  {"assignment_id": old} if old else None, {"assignment_id": new, "revision": new_revision})
            return {"id": key, "revision": new_revision, "assignment_id": new}

        return command(apply)

    def check_preview(token, payload):
        try:
            valid = isinstance(token, str) and len(token) <= 1600 and signer().loads(token, max_age=900) == [scope(), payload]
        except BadData:
            valid = False
        if not valid:
            raise Conflict("The proposal changed or the preview expired. Review it again.")

    @bp.post("/contracts/<key>/numbers")
    def operational_numbers(key):
        def apply(con, body, actor, now, policy):
            row = contract_row(con, key)
            revision(body, row["revision"])
            action = body.get("operation")
            if not row["current_version"]:
                raise ValueError("Choose an awarded contract.")
            if action == "suggest":
                return acmi_numbers.availability(con, row, body, context)
            if action != "release" and (row["status"] not in acmi_fleet.OPEN_STATES or row["ends_at"] <= now):
                raise ValueError("The contract must be open for new allocations.")
            if action not in ("allocate", "amend", "release"):
                raise ValueError("Choose allocate, amend or release.")
            old = body.get("block_id")
            if action != "allocate" and not any(r["id"] == old for r in acmi_numbers.live(con, key)):
                raise Conflict("The current allocation could not be found.")
            try:
                proposed = (acmi_numbers.validate(con, row, body, context, ignore=old if action == "amend" else None)
                            if action != "release" else None)
            except ValueError as exc:
                if body.get("action") == "validate" and action == "allocate":
                    suggestion = acmi_numbers.alternative(con, row, body, context)
                    if suggestion:
                        ns = suggestion["namespace"]
                        raise ValueError(f"{exc} Review {ns}{suggestion['first']}–{ns}{suggestion['last']} as an alternative.") from exc
                raise
            payload = ["number", key, row["revision"], soc.generation(con)[0], action, old, proposed]
            if body.get("action") == "validate":
                return dict(block=proposed, token=signer().dumps([scope(),payload]))
            if body.get("action") != "apply":
                raise ValueError("Preview the number allocation before confirming it.")
            reason = confirmation(body)
            check_preview(body.get("token"), payload)
            result = acmi_numbers.change(con, row, dict(body, action=action), context, actor, now, reason)
            audit(con, key, "number_" + action, actor, reason, now, {"allocation":old}, {"allocation":result["id"]})
            return result

        return command(apply, read_only=True)

    @bp.post("/contracts/<key>/operations")
    def operational_proposals(key):
        def apply(con, body, actor, now, policy):
            row = contract_row(con, key)
            spec = cal.record(body.get("proposal"), "Operational proposal")
            request_key = text(body.get("request_key"), "Operational request identity", 80)
            action = body.get("action")
            if action in ("prepare", "validate"):
                existing = con.execute("""SELECT id,input FROM acmi_operational_plan
                    WHERE contract_id=? AND request_key=?""", (key, request_key)).fetchone()
                if existing:
                    if existing["input"] != soc.encode(spec):
                        raise Conflict("That request identity already has a different proposal.")
                    if action == "prepare":
                        return dict(id=existing["id"], replay=True)
                    prior = acmi_operations.read(con, row, selected=existing["id"])["detail"]["result"]
                    return dict(id=existing["id"], replay=True, result=prior, token=None)
            revision(body, row["revision"])
            proposal = configuration(con, row)
            result = acmi_operations.validate(con, row, proposal, spec, request_key, context, now)
            payload = ["operations", key, request_key, acmi_operations.fingerprint(result),
                       acmi_operations.fingerprint(spec)]
            if action == "validate":
                return dict(result=result, token=signer().dumps([scope(),payload]))
            if action != "prepare":
                raise ValueError("Choose preview or prepare.")
            reason = confirmation(body)
            check_preview(body.get("token"), payload)
            saved = acmi_operations.prepare(con, row, spec, request_key, result, actor, now, reason)
            if not saved["replay"]:
                audit(con, key, "operations_prepared", actor, reason, now, None, {"plan":saved["id"]})
            return saved

        return command(apply, read_only=True)

    @bp.post("/contracts/<key>/operations/approve")
    def operational_approval(key):
        def apply(con, body, actor, now, policy):
            row = contract_row(con, key)
            reason = confirmation(body)
            entry = acmi_operations.plan(con, key, text(body.get("id"), "Plan", 40))
            saved = acmi_operations.approve(con, row, configuration(con, row), entry, context, actor, now, reason)
            if not saved["replay"]:
                audit(con, key, "operations_approved", actor, reason, now,
                      {"plan":entry["supersedes"]}, {"plan":entry["id"]})
            return saved

        return command(apply)

    @bp.post("/contracts/<key>/lifecycle")
    def lifecycle(key):
        def apply(con, body, actor, now, policy):
            row = contract_row(con, key)
            revision(body, row["revision"])
            reason = confirmation(body)
            action = body.get("action")
            if row["current_version"] is None:
                raise ValueError("Choose an established agreement.")
            if action in acmi_lifecycle.SUCCESSORS:
                if row["status"] == "completed" and action == "amendment":
                    raise ValueError("Choose renewal or extension for a closed agreement.")
                proposal = configuration(con, row)
                duration = proposal["ends_at"] - proposal["starts_at"]
                if action != "amendment":
                    proposal["starts_at"] = row["ends_at"]
                    proposal["ends_at"] = min(acmi.MAX_TIMESTAMP, row["ends_at"] + duration)
                new = "acmi-" + uuid4().hex
                start_draft(con, new, proposal, 1)
                con.execute("INSERT INTO acmi_draft_revisions VALUES (?,?,?)", (new, 1, encode(proposal)))
                con.execute("INSERT INTO acmi_successor VALUES (?,?,?)", (new, key, action))
                audit(con, new, "create", actor, reason, now, None, {"revision": 1, "predecessor": key})
                con.execute("UPDATE acmi_contracts SET revision=revision+1 WHERE id=?", (key,))
                audit(con, key, "propose_" + action, actor, reason, now, None, {"successor": new})
                return {"id": new, "revision": 1}
            target = acmi_lifecycle.transition(con, row, action, actor, now, reason)
            audit(con, key, action, actor, reason, now, {"status": row["status"]},
                  {"status": target, "revision": row["revision"] + 1})
            return {"id": key, "revision": row["revision"] + 1}
        return command(apply)

    @bp.post("/contracts/<key>/operations/withdraw")
    def operational_withdrawal(key):
        def apply(con, body, actor, now, policy):
            row = contract_row(con, key)
            revision(body, row["revision"])
            reason = confirmation(body)
            entry = acmi_operations.plan(con, key, text(body.get("id"), "Plan", 40))
            if acmi_lifecycle.protected(con, key):
                raise Conflict("An operation or pending report is still protected by this agreement.")
            changed = con.execute("INSERT OR IGNORE INTO acmi_plan_withdrawal VALUES (?,?,?,?)",
                                  (entry["id"], actor, now, reason)).rowcount
            if changed:
                audit(con, key, "operations_withdrawn", actor, reason, now, None, {"plan": entry["id"]})
            return {"id": entry["id"], "replay": not changed}
        return command(apply)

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
                target = acmi._whole(body.get("tier"), "target tier")
                p = configuration(con, row)
                chosen = next((t for t in p["tiers"] if t["ordinal"] == target), None)
                if not chosen or target == row["current_tier"]:
                    raise ValueError("Choose a different configured tier.")
                affected = tier_impact(con, row, p, chosen, now)
                payload = ["tier", key, row["revision"], target, acmi_operations.fingerprint(affected)]
                if body.get("action") == "validate":
                    return {"impact": affected, "token": signer().dumps([scope(), payload])}
                if any(affected[name] for name in ("retained", "removed", "superseded")):
                    check_preview(body.get("token"), payload)
                    if acmi_lifecycle.protected(con, key):
                        raise Conflict("Resolve protected operations before withdrawing affected preparations.")
                    acmi_operations.withdraw(con, key, actor, now, confirmation(body))
                change_tier(con, row, body, actor, now)
            else:
                require_draft(row)
                if body.get("confirmed") is not True:
                    raise ValueError("Confirm draft deletion before continuing.")
                con.execute("DELETE FROM acmi_successor WHERE successor=?", (key,))
                acmi.delete_draft(con, key)
                return {"id": key}
            return {"id": key, "revision": row["revision"] + 1}

        return command(change, read_only=action == "tier")

    app.register_blueprint(bp)
