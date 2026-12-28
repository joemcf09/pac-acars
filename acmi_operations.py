"""Staff-only proposals. These records are never SOC publication or pilot offers."""
from collections import Counter
from datetime import datetime, timedelta
import hashlib
import json
from uuid import NAMESPACE_URL, uuid4, uuid5

import acmi_fleet
import acmi_numbers as numbers
import schedule_calendar as cal
import schedules as soc

SECTOR_LIMIT = 1200
PAGE_SIZE = 25


def migrate(con):
    con.execute("""CREATE TABLE IF NOT EXISTS acmi_operational_plan (
        id TEXT PRIMARY KEY, customer_id TEXT NOT NULL REFERENCES acmi_customers(id),
        contract_id TEXT NOT NULL REFERENCES acmi_contracts(id), terms_version INTEGER NOT NULL,
        tier INTEGER NOT NULL, kind TEXT NOT NULL, fleet_model TEXT NOT NULL,
        request_key TEXT NOT NULL, scope_key TEXT NOT NULL, supersedes TEXT REFERENCES acmi_operational_plan(id),
        window_start INTEGER NOT NULL, window_end INTEGER NOT NULL CHECK(window_end>window_start),
        input TEXT NOT NULL CHECK(json_valid(input)), result TEXT NOT NULL CHECK(json_valid(result)),
        fingerprint TEXT NOT NULL, actor TEXT NOT NULL, created INTEGER NOT NULL, reason TEXT NOT NULL,
        UNIQUE(contract_id,request_key), UNIQUE(contract_id,scope_key),
        FOREIGN KEY(contract_id,terms_version,tier) REFERENCES acmi_tiers(contract_id,version,ordinal)
    ) WITHOUT ROWID""")
    con.execute("""CREATE TABLE IF NOT EXISTS acmi_plan_approval (
        plan_id TEXT PRIMARY KEY REFERENCES acmi_operational_plan(id),
        replaces TEXT UNIQUE REFERENCES acmi_operational_plan(id),
        actor TEXT NOT NULL, approved INTEGER NOT NULL, reason TEXT NOT NULL
    ) WITHOUT ROWID""")
    con.execute("""CREATE TABLE IF NOT EXISTS acmi_prepared_sector (
        plan_id TEXT NOT NULL REFERENCES acmi_operational_plan(id), sector_id TEXT NOT NULL,
        obligation_id TEXT, ordinal INTEGER NOT NULL, route_id TEXT,
        soc_service TEXT, soc_version INTEGER, service_day TEXT,
        block_id TEXT REFERENCES soc_acmi_block(id), namespace TEXT, number INTEGER,
        dep INTEGER NOT NULL, arr INTEGER NOT NULL CHECK(arr>dep), detail TEXT NOT NULL CHECK(json_valid(detail)),
        PRIMARY KEY(plan_id,sector_id)
    ) WITHOUT ROWID""")
    con.execute("""CREATE TABLE IF NOT EXISTS acmi_plan_withdrawal (
        plan_id TEXT PRIMARY KEY REFERENCES acmi_operational_plan(id),
        actor TEXT NOT NULL, withdrawn INTEGER NOT NULL, reason TEXT NOT NULL
    ) WITHOUT ROWID""")
    for sql in (
        "CREATE INDEX IF NOT EXISTS idx_acmi_plan_window ON acmi_operational_plan(contract_id,window_start,window_end)",
        "CREATE INDEX IF NOT EXISTS idx_acmi_plan_recent ON acmi_operational_plan(contract_id,created DESC,id DESC)",
        "CREATE INDEX IF NOT EXISTS idx_acmi_prepared_block ON acmi_prepared_sector(block_id,number)",
        """CREATE INDEX IF NOT EXISTS idx_soc_draft_contract ON soc_service(json_extract(draft,'$.contract_id'))
           WHERE draft IS NOT NULL""",
    ):
        con.execute(sql)
    for table, key in (
        ("acmi_operational_plan", "id=NEW.id OR (contract_id=NEW.contract_id AND (request_key=NEW.request_key OR scope_key=NEW.scope_key))"),
        ("acmi_plan_approval", "plan_id=NEW.plan_id OR replaces=NEW.replaces"),
        ("acmi_prepared_sector", "plan_id=NEW.plan_id AND sector_id=NEW.sector_id"),
    ):
        for event in ("UPDATE", "DELETE"):
            con.execute(f"""CREATE TRIGGER IF NOT EXISTS {table}_immutable_{event.lower()} BEFORE {event} ON {table}
                BEGIN SELECT RAISE(ABORT,'Prepared operational history is immutable'); END""")
        con.execute(f"""CREATE TRIGGER IF NOT EXISTS {table}_no_replace BEFORE INSERT ON {table}
            WHEN EXISTS(SELECT 1 FROM {table} WHERE {key})
            BEGIN SELECT RAISE(ABORT,'Prepared operational identity already exists'); END""")
    con.execute("""CREATE TRIGGER IF NOT EXISTS acmi_prepared_sector_parent BEFORE INSERT ON acmi_prepared_sector
        WHEN NOT EXISTS (SELECT 1 FROM acmi_operational_plan p WHERE p.id=NEW.plan_id)
          OR (NEW.block_id IS NOT NULL AND NOT EXISTS (
              SELECT 1 FROM soc_acmi_block b JOIN acmi_operational_plan p ON p.contract_id=b.contract_id
              WHERE p.id=NEW.plan_id AND b.id=NEW.block_id AND b.released IS NULL
                AND NEW.namespace=b.namespace AND NEW.number BETWEEN b.first AND b.last))
        BEGIN SELECT RAISE(ABORT,'Invalid prepared sector references'); END""")
    con.execute("""CREATE TRIGGER IF NOT EXISTS acmi_plan_approval_parent BEFORE INSERT ON acmi_plan_approval
        WHEN NOT EXISTS (SELECT 1 FROM acmi_operational_plan WHERE id=NEW.plan_id AND supersedes IS NEW.replaces)
        BEGIN SELECT RAISE(ABORT,'Invalid prepared approval references'); END""")
    con.execute("""CREATE TRIGGER IF NOT EXISTS acmi_plan_commercial_identity BEFORE INSERT ON acmi_operational_plan
        WHEN NOT EXISTS (SELECT 1 FROM acmi_contracts c JOIN acmi_tiers t ON t.contract_id=c.id
            WHERE c.id=NEW.contract_id AND c.customer_id=NEW.customer_id
              AND t.version=NEW.terms_version AND t.ordinal=NEW.tier)
          OR (NEW.supersedes IS NOT NULL AND NOT EXISTS (SELECT 1 FROM acmi_operational_plan p
              WHERE p.id=NEW.supersedes AND p.contract_id=NEW.contract_id AND p.kind=NEW.kind))
        BEGIN SELECT RAISE(ABORT,'Invalid prepared commercial identity'); END""")


def _id(*parts):
    return uuid5(NAMESPACE_URL, "pac/acmi/" + soc.encode(parts)).hex


def _midnight(day):
    return int(datetime.combine(day, datetime.min.time(), tzinfo=cal.UTC).timestamp())


def _period(day, kind):
    if kind == "daily":
        return day, day + cal.DAY
    if kind == "weekly":
        first = day - timedelta(days=day.weekday())
        return first, first + timedelta(days=7)
    first = day.replace(day=1)
    return first, (first + timedelta(days=32)).replace(day=1)


def _window(spec, now, *, max_days=cal.HORIZON_DAYS):
    first = cal.local_date(spec.get("start"), "First UTC date")
    last = cal.local_date(spec.get("end") or spec.get("start"), "Last UTC date")
    if first < soc.today(now) or not 0 <= (last - first).days < max_days:
        raise ValueError(f"Choose a current or future window of at most {max_days} days.")
    return first, last


def _whole_window(contract, dep, arr):
    if dep < contract["starts_at"] or arr > contract["ends_at"]:
        raise ValueError("The UTC operating window extends outside commercial validity.")


def _types(proposal, fleet):
    allowed = proposal["eligible_types"]
    divisions = proposal["operating_divisions"]
    return {key: item for key, item in fleet.items()
            if key in allowed and (not divisions or item.get("division") in divisions) and not item.get("retired")}


def _route(proposal, tier, key, *, entitlement=True):
    if entitlement and key not in {row["route_id"] for row in tier["routes"]}:
        raise ValueError("Choose a current tier route.")
    route = next((r for r in proposal["routes"] if r["route_id"] == key), None)
    if not route:
        raise ValueError("Choose an authorized contract route.")
    return route


def _number(spec, blocks):
    namespace = cal.namespace(spec.get("namespace"))
    number = cal.bounded(spec.get("number"), 1, 999999, "Flight number")
    block = numbers.block_for(blocks, namespace, number)
    return dict(namespace=namespace, number=number, block_id=block["id"])


def _fits(route, types, context, block):
    legs = [dict(origin=route["origin"], destination=route["destination"], types=[], divisions=[], block=block or 1440)]
    (fits,), warnings = cal.suitable_types({"legs": legs}, context["airports"], types, context["distance"])
    return fits, warnings


def _fixed(con, spec, contract, proposal, tier, fleet, blocks, context, now):
    first, last = _window(spec, now)
    selection = cal.entries(spec.get("services"), 1, cal.MAX_BATCH, "SOC drafts")
    limits = {}
    for link in tier["routes"]:
        route = _route(proposal, tier, link["route_id"])
        limits[(route["origin"], route["destination"])] = (route, link)
    rows, warnings, revisions = [], [], []
    zones = soc.zone_map(con)
    for item in selection:
        item = cal.record(item, "SOC draft selection")
        service = cal.text(item.get("id"), 40, "SOC service", required=True)
        if any(row["id"] == service for row in revisions):
            raise ValueError("Select each SOC draft once.")
        src = soc.draft(con, service, item.get("version"))
        if not src["draft"]:
            raise ValueError("Choose a saved SOC draft.")
        terms = json.loads(src["draft"])
        if cal.model(terms) != "advanced":
            raise ValueError("Fixed Timetable requires an Advanced SOC draft. Prepare a separate Advanced draft in SOC.")
        if terms.get("contract_id") != contract["id"] or terms.get("customer_ref") != "acmi:" + contract["customer_id"]:
            raise ValueError("The SOC draft must reference this contract and registered customer.")
        if not terms["numbers"] or any(not leg["departure"] for leg in terms["legs"]):
            raise ValueError("Complete operating-day numbers and departure times in the SOC draft.")
        if len(rows) + (last - first).days * len(terms["legs"]) > SECTOR_LIMIT:
            raise ValueError(f"Prepare at most {SECTOR_LIMIT} sectors at once.")
        eligible, notes = cal.suitable_types(terms, context["airports"], fleet, context["distance"])
        warnings.extend(notes)
        proposed, errors = cal.calendar(terms, zones, eligible, first=first, last=last)
        if errors:
            issue = errors[0]
            raise ValueError(f"{issue['date']} sector {issue['sector']}: {issue['message']}")
        for seat in proposed:
            route, link = limits.get((seat["origin"], seat["destination"]), (None, None))
            if not route:
                raise ValueError(f"{seat['origin']}–{seat['destination']} is outside the current tier routes.")
            utc = datetime.fromtimestamp(seat["dep"], cal.UTC)
            minutes = utc.hour * 60 + utc.minute
            if seat["dep"] <= now:
                raise ValueError("Choose future departures.")
            _whole_window(contract, seat["dep"], seat["arr"])
            if not (link["operating_days"] & (1 << utc.weekday()) and link["start_minute"] <= minutes < link["end_minute"]):
                raise ValueError(f"{route['route_id']} departure on {utc.isoformat()} is outside the authorized UTC days or operating window.")
            if route["planned_minutes"] is not None and (seat["arr"] - seat["dep"]) // 60 != route["planned_minutes"]:
                raise ValueError(f"{route['route_id']} block minutes must match the awarded route.")
            block = numbers.block_for(blocks, seat["namespace"], seat["number"])
            rows.append(dict(seat, id=f"{service}:{seat['service_day']}:{seat['leg']}", route_id=route["route_id"],
                             ordinal=seat["leg"], turn=terms["legs"][seat["leg"]-1]["turn"],
                             service=service, soc_version=src["version"], block_id=block["id"]))
        revisions.append(dict(id=service, version=src["version"], name=terms["name"]))
    if not rows or len(rows) > SECTOR_LIMIT:
        raise ValueError(f"Select a window with 1–{SECTOR_LIMIT} prepared departures.")
    for row in rows:
        if not _midnight(first) <= row["dep"] < _midnight(last + cal.DAY):
            raise ValueError("An expanded UTC departure is outside the selected 30-day planning window. Include its UTC date.")
    return rows, warnings, revisions, _midnight(first), _midnight(last + cal.DAY), limits


def _flexible(spec, contract, proposal, tier, fleet, blocks, context, now):
    key = spec.get("commitment_id")
    rule = next((r for r in tier["commitments"] if r["commitment_id"] == key), None)
    if not rule:
        raise ValueError("Choose a commitment from the current tier.")
    first, last = _period(cal.local_date(spec.get("start"), "Operating period"), rule["period"])
    left, right = max(_midnight(first), contract["starts_at"]), min(_midnight(last), contract["ends_at"])
    if left >= right or right <= now:
        raise ValueError("Choose a future period within the agreement.")
    partial = (left, right) != (_midnight(first), _midnight(last))
    if partial and (spec.get("partial_confirmed") is not True or not str(spec.get("partial_reason") or "").strip()):
        raise ValueError("Explicitly approve a partial-period count and enter the reason.")
    requested = spec.get("count") if partial else rule["required_count"]
    count = cal.bounded(requested, 1, min(rule["required_count"], SECTOR_LIMIT // len(rule["route_ids"])), "Obligation count")
    slots = cal.entries(spec.get("numbers"), len(rule["route_ids"]), len(rule["route_ids"]), "Ordered operational numbers")
    prepared = []
    warnings = []
    for ordinal, (route_key, slot) in enumerate(zip(rule["route_ids"], slots), 1):
        route = _route(proposal, tier, route_key, entitlement=False)
        fits, notes = _fits(route, fleet, context, route["planned_minutes"])
        warnings.extend(notes)
        prepared.append(dict(route_id=route_key, ordinal=ordinal, origin=route["origin"], destination=route["destination"],
                             minutes=route["planned_minutes"], dep=left, arr=right, types=fits,
                             **_number(cal.record(slot, "Operational number"), blocks)))
    rows = []
    for index in range(1, count + 1):
        obligation = _id(contract["id"], contract["current_version"], contract["current_tier"], key, first.isoformat(), index)
        rows.extend(dict(leg, obligation_id=obligation, id=_id(obligation, leg["ordinal"]), fulfillment=index)
                    for leg in prepared)
    coverage = dict(required=rule["required_count"], prepared=count, sectors=len(rows), unit=rule["unit"],
                    period=rule["period"], period_start=first.isoformat(), period_end=last.isoformat(),
                    partial=partial, unallocated=rule["required_count"]-count, commitment_id=key)
    if spec.get("preferred_from") or spec.get("preferred_to"):
        first_time, last_time = (cal.clock(spec.get(k)) for k in ("preferred_from", "preferred_to"))
        if first_time >= last_time:
            raise ValueError("Choose a same-day advisory UTC time window.")
        coverage["preferred_window"] = [first_time, last_time]
    if partial:
        coverage["partial_reason"] = cal.text(spec["partial_reason"], 500, "Partial period reason", required=True)
        warnings.append("The period intersects a commercial boundary. Review the explicit partial-period count.")
    return rows, warnings, [], left, right, coverage


def _individual(spec, contract, proposal, tier, fleet, blocks, context, now, request_key, opts):
    first, last = _window(spec, now)
    left = _midnight(first)
    right = _midnight(last + cal.DAY)
    # Date windows are inclusive at the UI and half-open in persistence.
    # A same-day request uses the part of that UTC date still inside validity.
    left, right = max(left, contract["starts_at"]), min(right, contract["ends_at"])
    if left >= right or right <= now or _midnight(first + cal.DAY) <= contract["starts_at"] or _midnight(last) >= contract["ends_at"]:
        raise ValueError("Choose an operating window inside contract validity.")
    if spec["kind"] == "positioning":
        assignment = next((a for a in opts.get("current", ()) if a["id"] == spec.get("assignment_id")), None)
        if not assignment:
            raise ValueError("Choose an aircraft currently committed to this contract.")
        aircraft = assignment["aircraft"]
        if not aircraft or aircraft["type"] not in fleet or aircraft["location"] == proposal["base"]:
            raise ValueError("Choose a compatible committed aircraft parked away from the operating base.")
        if aircraft["location"] not in context["airports"]:
            raise ValueError("Record a valid current airframe airport before preparing positioning.")
        if aircraft["lease_until"] and aircraft["lease_until"] < right:
            raise ValueError("The lease does not cover the proposed positioning window.")
        route = dict(origin=aircraft["location"], destination=proposal["base"])
        fits, warnings = _fits(route, {aircraft["type"]: fleet[aircraft["type"]]}, context, None)
        detail = dict(assignment_id=assignment["id"], asset_id=assignment["asset_id"],
                      purpose=cal.text(spec.get("purpose"), 500, "Positioning purpose", required=True))
        if aircraft["readiness"] or aircraft["restriction"]:
            warnings.append(aircraft["restriction"] or aircraft["readiness"])
        rows = [dict(route, **detail, id=_id(contract["id"], request_key, "positioning"), ordinal=1,
                     types=fits, dep=left, arr=right)]
        return rows, warnings, [], left, right, dict(positioning=1)
    route = _route(proposal, tier, spec.get("route_id"))
    raw = spec.get("minutes")
    minutes = route["planned_minutes"] if raw is None else cal.bounded(raw, 1, 1440, "Estimated block minutes")
    fits, warnings = _fits(route, fleet, context, minutes)
    if (minutes or 0) * 60 > right - left:
        raise ValueError("Estimated block time exceeds the requested operating window.")
    row = dict(route_id=route["route_id"], origin=route["origin"], destination=route["destination"],
               dep=left, arr=right, types=fits, minutes=minutes, ordinal=1,
               notes=cal.text(spec.get("notes", ""), 500, "Operational notes"),
               customer_request=cal.text(spec.get("customer_request", ""), 100, "Customer request reference"),
               id=_id(contract["id"], request_key, "on_demand"), **_number(spec, blocks))
    return [row], warnings, [], left, right, dict(prepared_assignments=1)


def _linked_drafts(con, contract, selections, model):
    found = []
    for selection in cal.entries(selections, 1, cal.MAX_BATCH, "Linked SOC drafts"):
        item = cal.record(selection, "SOC draft selection")
        key = cal.text(item.get("id"), 40, "SOC draft", required=True)
        row = soc.draft(con, key, item.get("version"))
        terms = json.loads(row["draft"] or "{}")
        if (not terms or terms.get("contract_id") != contract["id"]
                or terms.get("customer_ref") != "acmi:" + contract["customer_id"] or cal.model(terms) != model):
            raise ValueError(f"Choose {model.title()} SOC drafts linked to this contract and customer.")
        if any(previous["id"] == key for previous, _ in found):
            raise ValueError("Select each SOC draft once.")
        found.append((dict(id=key, version=row["version"], name=terms["name"]), terms))
    return found


def _attach_soc(con, kind, contract, spec, rows, context, allowed, start, end, now):
    selections = spec.get("services")
    if not selections or kind not in ("flexible_frequency", "on_demand"):
        return []
    found = _linked_drafts(con, contract, selections, "basic" if kind == "flexible_frequency" else "advanced")
    if kind == "flexible_frequency":
        legs = [(terms, leg) for _, terms in found for leg in terms["legs"]]
        first = [row for row in rows if row["fulfillment"] == 1]
        if len(legs) != len(first):
            raise ValueError("Select one ordered Basic route definition for each commitment sector.")
        for (terms, leg), prepared in zip(legs, first):
            if ((leg["origin"], leg["destination"]) != (prepared["origin"], prepared["destination"])
                    or terms["namespace"] != prepared["namespace"] or terms["numbers"].get("basic") != prepared["number"]):
                raise ValueError("The linked Basic route and number must match the ordered commercial sector.")
            eligible, _ = cal.suitable_types(terms, context["airports"], allowed, context["distance"])
            if not set(eligible[0]).intersection(prepared["types"]):
                raise ValueError("The linked Basic route has no commercially eligible aircraft type.")
    else:
        if len(found) != 1 or cal.validity(found[0][1]) != "once" or len(found[0][1]["legs"]) != 1:
            raise ValueError("Choose one Advanced one-time service with a single sector.")
        ref, terms = found[0]
        eligible, _ = cal.suitable_types(terms, context["airports"], allowed, context["distance"])
        first = cal.local_date(terms["start"], "One-time service date")
        seats, errors = cal.calendar(terms, soc.zone_map(con), eligible, first=first, last=first)
        replay = rows[0]
        if errors or len(seats) != 1:
            raise ValueError("The linked one-time SOC service must resolve to one valid departure.")
        seat = seats[0]
        if (seat["dep"] <= now or not start <= seat["dep"] < seat["arr"] <= end
                or any(seat[key] != replay[key] for key in ("origin", "destination", "namespace", "number"))):
            raise ValueError("The SOC sector must match the assignment route, number and future operating window.")
        replay.update(soc_departure=seat["dep"], soc_arrival=seat["arr"], soc_reference=ref["id"])
    return [item for item, _ in found]


def withdraw(con, contract, actor, now, reason):
    con.execute("""INSERT OR IGNORE INTO acmi_plan_withdrawal
        SELECT p.id,?,?,? FROM acmi_operational_plan p
        WHERE p.contract_id=? AND p.window_end>? AND NOT EXISTS (
            SELECT 1 FROM acmi_plan_approval WHERE replaces=p.id)""",
        (actor, now, reason, contract, now))


def aircraft_dependency(con, contract, asset, assignment, now):
    return con.execute("""SELECT 1 FROM acmi_operational_plan p JOIN acmi_plan_approval a ON a.plan_id=p.id
        JOIN acmi_prepared_sector s ON s.plan_id=p.id
        WHERE p.contract_id=? AND p.window_end>? AND s.arr>?
        AND NOT EXISTS (SELECT 1 FROM acmi_plan_approval WHERE replaces=p.id)
        AND NOT EXISTS (SELECT 1 FROM acmi_plan_withdrawal WHERE plan_id=p.id)
        AND (json_extract(s.detail,'$.asset_id')=? OR json_extract(s.detail,'$.assignment_id')=?) LIMIT 1""",
        (contract, now, now, asset, assignment)).fetchone()


def _active(con, key, start, end, replace):
    sql = """SELECT p.* FROM acmi_operational_plan p JOIN acmi_plan_approval a ON a.plan_id=p.id
        WHERE p.contract_id=? AND p.window_end>? AND p.window_start<? AND p.id IS NOT ?
          AND NOT EXISTS (SELECT 1 FROM acmi_plan_approval s WHERE s.replaces=p.id)
          AND NOT EXISTS (SELECT 1 FROM acmi_plan_withdrawal w WHERE w.plan_id=p.id) ORDER BY p.id LIMIT 101"""
    plans = list(con.execute(sql, (key, start, end, replace)))
    if len(plans) > 100:
        raise ValueError("Narrow the preparation window to review existing coverage.")
    ids = [p["id"] for p in plans]
    rows = [json.loads(r[0]) for r in con.execute("""SELECT detail FROM acmi_prepared_sector
        WHERE plan_id IN (SELECT value FROM json_each(?)) ORDER BY plan_id,sector_id""", (soc.encode(ids),))]
    return plans, rows


def _fixed_coverage(rows, current, limits, start, end, contract):
    existing = Counter((r["route_id"], r["dep"] // 86400) for r in current if r.get("service") and start <= r["dep"] < end)
    proposed = Counter((r["route_id"], r["dep"] // 86400) for r in rows)
    coverage = []
    for route, link in limits.values():
        key = route["route_id"]
        authorized = 0
        for day in range(start // 86400, end // 86400):
            date = datetime.fromtimestamp(day * 86400, cal.UTC)
            window_start = day * 86400 + link["start_minute"] * 60
            window_end = day * 86400 + link["end_minute"] * 60
            enabled = (bool(link["operating_days"] & (1 << date.weekday()))
                       and window_end > contract["starts_at"] and window_start < contract["ends_at"])
            limit = link["frequency"] if enabled else 0
            authorized += limit
            if proposed[key, day] and proposed[key, day] + existing[key, day] > limit:
                raise ValueError(f"{key} exceeds authorized UTC frequency on {date.date().isoformat()}.")
        used = sum(n for (route_id, _), n in existing.items() if route_id == key)
        count = sum(n for (route_id, _), n in proposed.items() if route_id == key)
        coverage.append(dict(route_id=key, authorized=authorized, existing=used, proposed=count,
                             remaining=max(0, authorized-used-count)))
    conflicts = soc._collisions(rows, [r for r in current if r.get("service")])
    if conflicts:
        raise ValueError(conflicts[0]["message"])
    if {r["id"] for r in rows} & {r["id"] for r in current}:
        raise ValueError("An active preparation already contains a selected SOC sector. Choose it as the predecessor.")
    return dict(routes=coverage, minutes=sum((r["arr"]-r["dep"])//60 for r in rows))


def check_pending(con, key, kind, request_key, start, end, predecessor, rows):
    if kind in ("fixed_timetable", "on_demand", "positioning"):
        pending = con.execute("""SELECT s.sector_id,s.namespace,s.number,s.dep,s.arr,s.detail,
                  json_extract(s.detail,'$.assignment_id') AS assignment_id
            FROM acmi_operational_plan p JOIN acmi_prepared_sector s ON s.plan_id=p.id
            WHERE p.contract_id=? AND p.kind=? AND p.request_key<>? AND p.window_end>? AND p.window_start<?
            AND p.id IS NOT ? AND NOT EXISTS (SELECT 1 FROM acmi_plan_approval WHERE plan_id=p.id OR replaces=p.id)
            AND NOT EXISTS (SELECT 1 FROM acmi_plan_withdrawal WHERE plan_id=p.id)
            LIMIT ?""", (key, kind, request_key, start, end, predecessor, SECTOR_LIMIT + 1)).fetchall()
        if len(pending) > SECTOR_LIMIT:
            raise cal.Conflict("Narrow the date range to review overlapping pending proposals.")
        ids = {r["sector_id"] for r in pending}
        if kind == "fixed_timetable":
            conflicts = soc._collisions(rows, [json.loads(r["detail"]) for r in pending])
            if conflicts:
                raise cal.Conflict(conflicts[0]["message"])
        for row in rows:
            if row["id"] in ids or (kind != "fixed_timetable" and any(
                row["dep"] < r["arr"] and row["arr"] > r["dep"] and (
                    (r["namespace"], r["number"]) == (row["namespace"], row["number"])
                    if kind == "on_demand" else r["assignment_id"] == row["assignment_id"])
                for r in pending)):
                raise cal.Conflict("An overlapping proposal already exists. Revise it explicitly.")


def validate(con, contract, proposal, spec, request_key, context, now):
    if contract["status"] not in acmi_fleet.OPEN_STATES or contract["ends_at"] <= now:
        raise ValueError("The contract must be awarded and open for operational preparation.")
    kind = spec.get("kind")
    if kind not in (proposal["service_model"], "positioning"):
        raise ValueError("The proposal must use the awarded service model.")
    tier = next(t for t in proposal["tiers"] if t["ordinal"] == contract["current_tier"])
    fleet = context["fleet"]()
    allowed = _types(proposal, fleet)
    blocks = numbers.live(con, contract["id"])
    readiness = acmi_fleet.inspect(con, contract, fleet, now)
    if proposal["aircraft_commitment"] == "shared_fleet":
        readiness = {k: readiness[k] for k in ("counts","exclusions","divisions")}
    else:
        readiness = {k: readiness[k] for k in ("approved","assigned","remaining","current")}
    if kind == "fixed_timetable":
        rows, warnings, revisions, start, end, limits = _fixed(con, spec, contract, proposal, tier, allowed, blocks, context, now)
    elif kind == "flexible_frequency":
        rows, warnings, revisions, start, end, coverage = _flexible(spec, contract, proposal, tier, allowed, blocks, context, now)
    else:
        rows, warnings, revisions, start, end, coverage = _individual(spec, contract, proposal, tier, allowed, blocks,
                                                                       context, now, request_key, readiness)
    revisions.extend(_attach_soc(con, kind, contract, spec, rows, context, allowed, start, end, now))
    predecessor = cal.text(spec.get("supersedes") or "", 40, "Previous plan") or None
    if predecessor:
        row = con.execute("""SELECT p.* FROM acmi_operational_plan p
            WHERE p.id=? AND p.contract_id=? AND p.kind=?
              AND NOT EXISTS (SELECT 1 FROM acmi_plan_approval s WHERE s.replaces=p.id)""",
            (predecessor, contract["id"], kind)).fetchone()
        if not row or row["window_end"] <= now:
            raise cal.Conflict("Choose an active preparation of the same kind on this contract.")
        if kind in ("positioning", "on_demand"):
            previous = con.execute("SELECT sector_id,detail FROM acmi_prepared_sector WHERE plan_id=?", (predecessor,)).fetchone()
            if previous:
                old = json.loads(previous["detail"])
                identity = ("assignment_id",) if kind == "positioning" else ("route_id", "customer_request")
                if all(old.get(key) == rows[0].get(key) for key in identity):
                    rows[0]["id"] = previous["sector_id"]
        if row["window_start"] < now and kind != "flexible_frequency":
            # Old preparations keep individual historical rows even after a later window is revised.
            warnings.append("Review the previously prepared window. Historical prepared identities are retained.")
    check_pending(con, contract["id"], kind, request_key, start, end, predecessor, rows)
    active, current = _active(con, contract["id"], start, end, predecessor)
    if kind == "fixed_timetable":
        coverage = _fixed_coverage(rows, current, limits, start, end, contract)
        if any(r["remaining"] for r in coverage["routes"]):
            warnings.append("Some authorized departures remain unallocated.")
    elif kind == "flexible_frequency":
        for plan in active:
            if plan["kind"] == kind and (plan["tier"] != tier["ordinal"]
                    or json.loads(plan["input"]).get("commitment_id") == spec["commitment_id"]):
                raise ValueError("This period already has prepared coverage. Reconcile the existing plan explicitly.")
    elif kind == "on_demand":
        if any(r.get("namespace") == rows[0]["namespace"] and r.get("number") == rows[0]["number"]
               and r["dep"] < end and r["arr"] > start for r in current):
            raise ValueError("This number already has overlapping prepared coverage.")
    elif any(r.get("assignment_id") == rows[0]["assignment_id"] and r["dep"] < end and r["arr"] > start for r in current):
        raise ValueError("This commitment already has an overlapping positioning proposal.")
    elif any(r.get("asset_id") == rows[0]["asset_id"] and r["dep"] < end and r["arr"] > start for r in current):
        warnings.append("Review overlapping service preparation for this airframe.")
    if kind != "positioning":
        if "current" in readiness:
            if not readiness["assigned"] or readiness["remaining"]:
                warnings.append("Dedicated capacity is below the approved quantity.")
            current_assets = {a["asset_id"]: a for a in readiness["current"]}
            for a in current_assets.values():
                f = a["aircraft"]
                if f and (f["readiness"] or f["restriction"] or f["positioning"]):
                    warnings.append(f"{f['reg']} requires readiness or positioning review.")
            for types in {tuple(r["types"]) for r in rows}:
                if not any(a["aircraft"] and a["aircraft"]["type"] in types for a in current_assets.values()):
                    warnings.append("No current dedicated aircraft matches a prepared sector's types.")
            asset = cal.text(spec.get("preferred_asset") or "", 64, "Preferred asset")
            if asset:
                frame = current_assets.get(asset)
                if not frame or not frame["aircraft"] or any(frame["aircraft"]["type"] not in r["types"] for r in rows):
                    raise ValueError("The preferred aircraft must be committed and compatible with every selected sector.")
                for row in rows:
                    row["asset_id"] = asset
                if any(r.get("asset_id") == asset and r["arr"] > start and r["dep"] < end for r in current):
                    warnings.append("Review overlapping plans for the same preferred airframe.")
                if kind == "fixed_timetable":
                    ordered = sorted(rows, key=lambda item: item["dep"])
                    if any(a["arr"] + b["turn"] * 60 > b["dep"] for a, b in zip(ordered, ordered[1:])):
                        warnings.append("The preferred airframe has overlapping sectors or insufficient planned turnaround.")
        else:
            if spec.get("preferred_asset"):
                raise ValueError("Shared Fleet preparation does not select a preferred fleet asset.")
            if any(not any(readiness["counts"].get(t) for t in row["types"]) for row in rows):
                warnings.append("Indicative Shared Fleet availability has a capacity shortfall.")
    rotation_id = cal.text(spec.get("rotation_id") or "", 40, "Advisory rotation ID")
    if rotation_id:
        rotation = con.execute("SELECT * FROM soc_rotation WHERE id=?", (rotation_id,)).fetchone()
        if kind != "fixed_timetable" or not rotation:
            raise ValueError("Choose a SOC advisory rotation for a Fixed Timetable plan.")
        terms = json.loads(rotation["terms"])
        if terms.get("retired") or not {leg["service"] for leg in terms["legs"]} <= {r["id"] for r in revisions}:
            raise ValueError("All advisory rotation legs must be selected services on this plan.")
        revisions.append(dict(rotation=rotation_id, version=rotation["version"]))
    customer = con.execute("SELECT name FROM acmi_customers WHERE id=?", (contract["customer_id"],)).fetchone()[0]
    policy = soc.policies(con, include_acmi=False)
    for namespace, number in {(r["namespace"], r["number"]) for r in rows if r.get("block_id")}:
        if issue := soc.number_problem(dict(namespace=namespace, customer=customer, legs=[]), number, policy, set()):
            raise ValueError(f"{namespace}{number} {issue}")
    return dict(kind=kind, revision=contract["revision"], version=contract["current_version"], tier=tier["ordinal"],
                lifecycle=contract["status"], validity=[contract["starts_at"], contract["ends_at"]],
                start=start, end=end, rows=rows, warnings=sorted(set(warnings)), coverage=coverage,
                readiness=readiness, revisions=revisions, active=[r["id"] for r in active],
                supersedes=predecessor, fleet_model=proposal["aircraft_commitment"])


def fingerprint(result):
    return hashlib.sha256(soc.encode(result).encode()).hexdigest()


def plan(con, key, plan_id):
    row = con.execute("SELECT * FROM acmi_operational_plan WHERE id=? AND contract_id=?", (plan_id, key)).fetchone()
    if not row:
        raise ValueError("The plan does not belong to this contract.")
    return dict(row)


def awaiting_approval(con, now):
    states = acmi_fleet.OPEN_STATES
    return con.execute(f"""SELECT COUNT(*) FROM acmi_contracts c JOIN acmi_operational_plan p ON p.contract_id=c.id
        WHERE c.status IN ({','.join('?' for _ in states)}) AND c.ends_at>? AND p.window_end>?
          AND p.terms_version=c.current_version AND p.tier=c.current_tier
          AND json_extract(p.result,'$.revision')=c.revision
          AND NOT EXISTS (SELECT 1 FROM acmi_plan_approval WHERE plan_id=p.id)
          AND NOT EXISTS (SELECT 1 FROM acmi_plan_approval WHERE replaces=p.id)
          AND NOT EXISTS (SELECT 1 FROM acmi_plan_withdrawal WHERE plan_id=p.id)""",
        (*states, now, now)).fetchone()[0]


def read(con, contract, *, offset=0, selected=None):
    key = contract["id"]
    entries = [dict(r) for r in con.execute("""SELECT p.id,p.kind,p.terms_version,p.tier,p.created,p.actor,p.reason,
          p.window_start,p.window_end,p.supersedes, json_extract(p.result,'$.coverage') AS coverage,
          json_extract(p.result,'$.revision') AS contract_revision,a.approved,
          x.plan_id AS successor, w.withdrawn FROM acmi_operational_plan p
        LEFT JOIN acmi_plan_approval a ON a.plan_id=p.id
        LEFT JOIN acmi_plan_approval x ON x.replaces=p.id
        LEFT JOIN acmi_plan_withdrawal w ON w.plan_id=p.id WHERE p.contract_id=?
        ORDER BY p.created DESC,p.id DESC LIMIT ? OFFSET ?""", (key, PAGE_SIZE+1, offset))]
    for entry in entries:
        entry["coverage"] = json.loads(entry["coverage"])
        entry["needs_review"] = (entry["contract_revision"] != contract["revision"] or entry["tier"] != contract["current_tier"] or
                                 entry["terms_version"] != contract["current_version"] or
                                 contract["status"] not in acmi_fleet.OPEN_STATES)
    blocks = numbers.live(con, key)
    used = {(r[0], r[1]) for r in con.execute("""SELECT DISTINCT s.block_id,s.number
        FROM acmi_prepared_sector s JOIN soc_acmi_block b ON b.id=s.block_id AND b.contract_id=?
        WHERE b.released IS NULL""", (key,))}
    for block in blocks:
        candidates = [n for n in range(block["first"],block["last"]+1)
                      if block["parity"] in ("any","odd" if n % 2 else "even")]
        block["used"] = [n for n in candidates if (block["id"],n) in used]
        fresh = [n for n in candidates if (block["id"],n) not in used]
        block.update(remaining=len(fresh), suggestions=fresh[:12])
    drafts = [dict(r) for r in con.execute("""SELECT id,version,json_extract(draft,'$.name') AS name,
        COALESCE(json_extract(draft,'$.scheduling_model'),'advanced') AS model
        FROM soc_service WHERE draft IS NOT NULL AND json_extract(draft,'$.contract_id')=?
        ORDER BY updated_at DESC,id LIMIT 100""", (key,))]
    detail = plan(con, key, selected) if selected else None
    if detail:
        detail["input"] = json.loads(detail["input"])
        detail["result"] = json.loads(detail["result"])
        detail["result"]["rows"] = [json.loads(r[0]) for r in con.execute("""
            SELECT detail FROM acmi_prepared_sector WHERE plan_id=?
            ORDER BY dep, CAST(json_extract(detail,'$.fulfillment') AS INTEGER), ordinal, sector_id""", (selected,))]
        approval = con.execute("SELECT * FROM acmi_plan_approval WHERE plan_id=?", (selected,)).fetchone()
        detail["approval"] = dict(approval) if approval else None
        withdrawal = con.execute("SELECT * FROM acmi_plan_withdrawal WHERE plan_id=?", (selected,)).fetchone()
        detail["withdrawal"] = dict(withdrawal) if withdrawal else None
    return dict(plans=entries[:PAGE_SIZE], more=len(entries)>PAGE_SIZE, blocks=blocks, drafts=drafts, detail=detail)


def prepare(con, contract, spec, request_key, result, actor, now, reason):
    key = contract["id"]
    scope = request_key
    if result["kind"] == "flexible_frequency":
        summary = result["coverage"]
        scope = "period:" + _id(result["version"], result["tier"], summary["commitment_id"], summary["period_start"],
                                result["supersedes"])
    existing = con.execute("""SELECT id,input FROM acmi_operational_plan
        WHERE contract_id=? AND (request_key=? OR scope_key=?)""", (key, request_key, scope)).fetchone()
    if existing:
        if existing["input"] != soc.encode(spec):
            raise cal.Conflict("This request or period was prepared with different terms. Use an explicit revision.")
        return dict(id=existing["id"], replay=True)
    plan_id = uuid4().hex
    con.execute("""INSERT INTO acmi_operational_plan VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (plan_id,contract["customer_id"],key,result["version"],result["tier"],result["kind"],result["fleet_model"],
                 request_key,scope,result["supersedes"],result["start"],result["end"],soc.encode(spec),
                 soc.encode({k: v for k,v in result.items() if k != "rows"}), fingerprint(result),actor,now,reason))
    con.executemany("""INSERT INTO acmi_prepared_sector VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", [
        (plan_id,r["id"],r.get("obligation_id"),r["ordinal"],r.get("route_id"),r.get("service"),r.get("soc_version"),
         r.get("service_day"),r.get("block_id"),r.get("namespace"),r.get("number"),r["dep"],r["arr"],soc.encode(r))
        for r in result["rows"]])
    return dict(id=plan_id, replay=False)


def approve(con, contract, proposal, entry, context, actor, now, reason):
    if con.execute("SELECT 1 FROM acmi_plan_withdrawal WHERE plan_id=?", (entry["id"],)).fetchone():
        raise cal.Conflict("This proposal has been withdrawn.")
    if con.execute("SELECT 1 FROM acmi_plan_approval WHERE replaces=?", (entry["id"],)).fetchone():
        raise cal.Conflict("This proposal has been superseded.")
    if con.execute("SELECT 1 FROM acmi_plan_approval WHERE plan_id=?", (entry["id"],)).fetchone():
        return dict(id=entry["id"], replay=True)
    spec = json.loads(entry["input"])
    result = validate(con, contract, proposal, spec, entry["request_key"], context, now)
    if fingerprint(result) != entry["fingerprint"]:
        raise cal.Conflict("Commercial, scheduling, number or aircraft state changed. Review a new proposal.")
    con.execute("INSERT INTO acmi_plan_approval VALUES(?,?,?,?,?)",
                (entry["id"], entry["supersedes"], actor, now, reason))
    return dict(id=entry["id"], replay=False)
