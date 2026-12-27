"""Flexible schedule catalogue and non-destructive legacy migration."""

import json
import re
from collections import defaultdict

import schedule_calendar as cal
import schedule_operations as dated
import schedules

PREFIX = "BSC-"

# These fields carry the existing scheduled cargo and aircraft restrictions forward.
LEGACY_FIELDS = ("cargo", "payload_lbs", "cargo_density", "briefing", "region", "reward",
                 "priority", "gravel_kit")


def active(con, day, service=None):
    sql = """SELECT r.*, EXISTS (SELECT 1 FROM soc_legacy_migration m WHERE m.service=r.service
        AND m.number_source=1 AND m.source=json_extract(r.terms,'$.legs[0].route')) AS legacy_migrated
        FROM soc_revision r WHERE r.effective<=?
        AND r.rev=(SELECT MAX(p.rev) FROM soc_revision p
                   WHERE p.service=r.service AND p.effective<=?)
        AND r.state='published' AND json_extract(r.terms,'$.scheduling_model')='basic'
        AND COALESCE(json_extract(r.terms,'$.start'),'')<=?
        AND (r.end_day='' OR r.end_day>=?)
        AND NOT EXISTS (SELECT 1 FROM json_each(r.terms,'$.suspensions') s
                        WHERE ? BETWEEN json_extract(s.value,'$.start') AND json_extract(s.value,'$.end'))"""
    params = [day] * 5
    if service is not None:
        sql += " AND r.service=?"
        params.append(service)
    return ({**dict(row), "terms": json.loads(row["terms"]), "release": json.loads(row["release"])}
            for row in con.execute(sql, params))


def mission(row, fleet, airports, distance, *, allow_undesignated=False):
    doc, release = row["terms"], row["release"]
    leg = doc["legs"][0]
    types = [code for code in release["eligible"][0] if code in fleet and not fleet[code].get("retired")]
    if not types and not allow_undesignated:
        return None
    origin, destination = (airports.get(leg[key]) for key in ("origin", "destination"))
    if not origin or not destination:
        return None
    number = f"{doc['namespace']}{doc['numbers']['basic']}"
    legacy = release.get("legacy", {})
    return dict({"cargo": "General cargo", "payload_lbs": 0, "priority": "Standard", "reward": 0,
                 "briefing": "Review the release and eligible transfer cargo.", "region": ""}, **legacy,
                id=PREFIX + row["service"], title=doc["name"], category="Scheduled",
                origin=origin, destination=destination, aircraft=types, types_only=True,
                distance_nm=round(distance(origin["lat"], origin["lon"], destination["lat"], destination["lon"])),
                target_block_min=leg["block"], scheduling_model="basic",
                soc_basic=dict(service=row["service"], rev=row["rev"], number=number, category=doc["category"],
                               legacy_route=leg["route"], baseline_payload=legacy.get("payload_lbs", 0),
                               customer_ref=doc.get("customer_ref")))


def find(con, identity, now):
    if dated.mode(con)["mode"] != "soc" or not re.fullmatch(r"BSC-[0-9a-f]{32}", identity):
        return None
    return next(active(con, schedules.today(now).isoformat(), identity[len(PREFIX):]), None)


def validate_booking(con, snapshot, now):
    row = find(con, PREFIX + snapshot["service"], now)
    if not row or row["rev"] != snapshot["rev"]:
        raise ValueError("This Basic service changed or closed. Reopen it on the Schedule Network.")
    return row


def source_terms(key, route, context, fleet, *, corrected_types=None):
    match = re.fullmatch(r"([A-Z]+)([1-9][0-9]*)", key)
    if not match:
        raise ValueError("Source number is not in the supported original format. Verify the operating namespace and number.")
    return cal.definition(dict(
        scheduling_model="basic", name=route["title"][:90], namespace=match[1],
        category="Scheduled", numbers={"basic": int(match[2])}, legs=[dict(
            origin=route["origin"]["icao"], destination=route["destination"]["icao"],
            route=key, types=route["aircraft"] if corrected_types is None else corrected_types,
            block=route["target_block_min"])]),
        context["airports"], context["routes"], fleet, context["divisions"])


def retired_assignments(types, fleet):
    return sorted({code for code in types if fleet.get(code, {}).get("retired")})


def with_aircraft(terms, types):
    return dict(terms, legs=[dict(terms["legs"][0], types=types)])


def migration_eligibility(terms, context, fleet):
    types = terms["legs"][0]["types"]
    if missing := set(types) - fleet.keys():
        raise ValueError(f"Missing aircraft references: {', '.join(sorted(missing))}.")
    active_types = [code for code in types if not fleet.get(code, {}).get("retired")]
    # An empty explicit list would let the calculator consider unassigned types.
    candidates = with_aircraft(terms, active_types) if active_types and active_types != types else terms
    return cal.suitable_types(candidates, context["airports"], fleet, context["distance"], context["routes"])


def eligibility_diagnostic(route, context, fleet):
    airports = context["airports"]
    origin, destination = (airports.get(route.get(key, {}).get("icao")) for key in ("origin", "destination"))
    if not origin or not destination:
        return dict(issue_kind="missing_reference", detail="An endpoint is missing from the airport catalogue.",
                    alternatives=[])
    nm = context["distance"](origin["lat"], origin["lon"], destination["lat"], destination["lon"])
    gravel = set(route["aircraft"]) if route.get("gravel_kit") else set()
    failures = {}
    alternatives = []
    for code in sorted(fleet.keys() | set(route["aircraft"])):
        ac = fleet.get(code)
        if not ac:
            failures[code] = ["aircraft type is missing from the fleet"]
            continue
        if ac.get("retired"):
            continue
        reasons = []
        if not ac.get("range_nm"):
            reasons.append("range is missing from the aircraft reference")
        elif nm > ac["range_nm"]:
            reasons.append(f"route {nm:,.0f} NM exceeds the listed {ac['range_nm']:,.0f} NM range")
        if gravel and code not in gravel:
            reasons.append("source requires a listed gravel-kit type")
        elif not gravel:
            reasons.extend(f"{airport['icao']} runway {airport['rwy_ft']:,} ft is below the listed "
                           f"{ac['min_rwy_ft']:,} ft minimum" for airport in (origin, destination)
                           if airport.get("rwy_ft") and airport["rwy_ft"] < (ac.get("min_rwy_ft") or 0))
        if reasons:
            failures[code] = reasons
        else:
            alternatives.append(code)
    assigned = {code: failures[code] for code in route["aircraft"] if code in failures}
    if route["aircraft"] and not set(route["aircraft"]) - set(retired_assignments(route["aircraft"], fleet)):
        return dict(issue_kind="retired_aircraft", detail="All assigned aircraft types are retired. Choose an eligible replacement.",
                    alternatives=alternatives)
    missing = any("missing" in reason for reasons in assigned.values() for reason in reasons)
    return dict(issue_kind="missing_reference" if missing else "operational_restriction",
                detail="; ".join(f"{code}: {', '.join(reasons)}" for code, reasons in assigned.items()),
                alternatives=alternatives)


def migration(con, context, fleet, now, *, corrections=None):
    routes = context["routes"]
    corrections = corrections or {}
    ledger = {r["source"]: dict(r) for r in con.execute("SELECT * FROM soc_legacy_migration")}
    links, revisions = defaultdict(set), schedules._revisions(con)
    saved = {}
    draft_numbers = defaultdict(set)
    for row in con.execute("SELECT id,version,draft FROM soc_service WHERE draft IS NOT NULL"):
        terms = json.loads(row["draft"])
        saved[row["id"]] = (row["version"], terms)
        for number in set(terms["numbers"].values()):
            draft_numbers[terms["namespace"], number].add(row["id"])
        for leg in terms["legs"]:
            if leg["route"]:
                links[leg["route"]].add(row["id"])
    for service, definitions in revisions.items():
        for revision in definitions:
            for leg in revision["terms"]["legs"]:
                if leg["route"]:
                    links[leg["route"]].add(service)
    other_pac = schedules.other_pac_numbers(con, context)
    occupied = set(routes) | other_pac
    blocks = schedules.policies(con)
    claims = schedules.operational_number_claims(con)
    by_number = defaultdict(set)
    for namespace, number, service in con.execute("SELECT DISTINCT namespace,number,service FROM soc_revision_number"):
        by_number[namespace, number].add(service)
    drafts, records = {}, []
    day = schedules.today(now).isoformat()
    active_basics = {row["service"]: row["terms"]["legs"][0]["route"] for row in active(con, day)
                     if any(code in fleet and not fleet[code].get("retired") for code in row["release"]["eligible"][0])}
    upcoming_links = defaultdict(set)
    for row in con.execute(f"""SELECT DISTINCT s.service,
            json_extract(r.terms,'$.legs[' || (s.leg-1) || '].route') AS route
            FROM soc_sector s JOIN soc_revision r ON r.service=s.service AND r.rev=s.rev
            WHERE s.state='planned' AND s.dep>? AND s.dep<=? AND {dated.current_advanced_clause()}
            AND COALESCE(json_extract(r.terms,'$.contract_id'),'')=''
            AND NOT EXISTS (SELECT 1 FROM soc_cancellation c WHERE c.id=s.id)""",
            (now, now + cal.HORIZON_DAYS * cal.DAY_SECONDS)):
        if row["route"]:
            upcoming_links[row["route"]].add(row["service"])
    for key, route in routes.items():
        row = dict(route=key, services=sorted(links[key]), covered=False,
                   origin=route.get("origin", {}).get("icao", ""), destination=route.get("destination", {}).get("icao", ""),
                   aircraft=route.get("aircraft", []))
        records.append(row)
        if not dated.ordinary_route(route):
            row.update(status="out_of_scope", detail="Retained under its existing operating category.")
            continue
        fingerprint = schedules.signature(route)
        prior = ledger.get(key)
        active_basic = {service for service in links[key] if active_basics.get(service) == key}
        active_advanced = links[key] & upcoming_links[key]
        if prior:
            service = prior["service"]
            row.update(service=service, provenance=prior["fingerprint"])
            if prior["fingerprint"] != fingerprint:
                row.update(status="modified", detail="Source data changed since migration. Review and confirm the active mapping.")
                continue
            if service in active_basic or service in active_advanced:
                model = "basic" if service in active_basic else "advanced"
                active_revision = schedules._active(revisions[service], day)
                row.update(status="linked_" + model, covered=True,
                           grandfathered=bool(active_revision and active_revision["release"].get("legacy_number")))
                if model == "basic":
                    row["excluded_retired_aircraft"] = sorted({code for revision in revisions[service]
                        for code in revision["release"].get("excluded_retired_aircraft", [])})
                continue
            detail = "The mapped service is inactive, retired or discarded. Review the mapping before cutover."
            if service not in saved or service in revisions or not prior["number_source"]:
                row.update(status="review", detail=detail)
                continue
            version, terms = saved[service]
            if not schedules.migration_source(con, terms, service, context):
                row.update(status="draft", detail="The revised draft requires the ordinary SOC publication review.")
                continue
        elif links[key]:
            row.update(status="ambiguous" if len(links[key]) > 1 else
                              "linked_advanced" if active_advanced else "linked_basic" if active_basic else
                              "draft" if links[key] & saved.keys() else "review",
                       covered=len(links[key]) == 1 and bool(active_basic or active_advanced),
                       detail="Multiple linked services. Confirm the intended published mapping." if len(links[key]) > 1
                       else "" if active_basic or active_advanced else "An existing link needs publication or mapping review.")
            continue
        else:
            service = key
            row["excluded_retired_aircraft"] = retired_assignments(row["aircraft"], fleet)
            try:
                terms = source_terms(key, route, context, fleet, corrected_types=corrections.get(key))
            except (KeyError, TypeError, ValueError) as exc:
                row.update(status="invalid", detail=str(exc), issue_kind="missing_reference")
                continue
        row["excluded_retired_aircraft"] = retired_assignments(row["aircraft"] + terms["legs"][0]["types"], fleet)
        try:
            eligible, warnings = migration_eligibility(terms, context, fleet)
        except (KeyError, ValueError) as exc:
            diagnostic = eligibility_diagnostic(dict(route, aircraft=terms["legs"][0]["types"]), context, fleet)
            diagnostic["detail"] = diagnostic["detail"] or str(exc)
            row.update(status="invalid", **diagnostic)
            continue
        prefix, number = terms["namespace"], terms["numbers"]["basic"]
        if not prior and (matching_drafts := draft_numbers[prefix, number]):
            row.update(status="ambiguous", services=sorted(matching_drafts),
                       detail="A draft already uses this number. Review the draft and explicitly resolve the link.")
            continue
        policy_notice = schedules.number_problem(terms, number, blocks, occupied)
        grandfather = not prior or schedules.legacy_number_authority(con, terms, service, context, latest={}, verified=True)
        problem = schedules.number_problem(terms, number, blocks, occupied, legacy=grandfather, other_pac=other_pac)
        candidates = {s: revisions[s] for s in by_number[prefix, number]}
        collisions = schedules.open_number_conflicts([(service, terms, day)], candidates)
        hold = schedules.active_number_conflict(con, dict(service=service, terms=terms), claims)
        if problem or collisions or hold:
            row.update(status="conflict", detail=problem or hold or collisions[0]["message"])
            continue
        row.update(grandfathered=bool(policy_notice and grandfather), eligible=eligible[0], warnings=warnings)
        if prior:
            row.update(status="draft", version=version, publishable=True,
                       detail="Ready for publication." + (f" Existing number {policy_notice}" if policy_notice else ""))
        else:
            row.update(status="grandfathered" if policy_notice else "new",
                       detail=f"Existing number {policy_notice} Migration can retain it." if policy_notice else "")
            drafts[key] = (terms, fingerprint)
    counts = defaultdict(int)
    for row in records:
        counts[row["status"]] += 1
    return dict(total=len(records), counts=dict(counts), rows=records,
                prepared=len(drafts), publishable=sum(bool(r.get("publishable")) for r in records),
                uncovered=sum(not r["covered"] and r["status"] != "out_of_scope" for r in records)), drafts


def prepare(con, drafts, actor, now):
    result = []
    for key, (terms, fingerprint) in drafts.items():
        saved = schedules.save_draft(con, actor, now, terms)
        con.execute("""INSERT INTO soc_legacy_migration(source,fingerprint,service,actor,at,number_source)
                       VALUES(?,?,?,?,?,1)""", (key, fingerprint, saved["id"], actor, now))
        result.append(saved)
    schedules.audit(con, None, actor, now, "legacy_basic_migration", dict(count=len(result)))
    return result


def retirement_remediation(con, context, fleet, now):
    """Plan aircraft-only revisions for services created by legacy migration."""
    provenance = defaultdict(set)
    versions = {}
    for row in con.execute("""SELECT m.source,s.id,s.version,s.draft IS NOT NULL AS has_draft
        FROM soc_legacy_migration m JOIN soc_service s ON s.id=m.service
        WHERE m.number_source=1 ORDER BY s.id"""):
        provenance[row["id"]].add(row["source"])
        versions[row["id"]] = (row["version"], row["has_draft"])
    day = schedules.today(now).isoformat()
    rows, changes = [], []
    for service, revisions in schedules._revisions(con, provenance).items():
        previous = schedules._active(revisions, day)
        candidates = ([previous] if previous else []) + [r for r in revisions if r["effective"] > day]
        for candidate in candidates:
            terms, release = candidate["terms"], candidate["release"]
            if (candidate["state"] != "published" or cal.model(terms) != "basic"
                    or candidate["end_day"] and candidate["end_day"] < day):
                continue
            leg = terms["legs"][0]
            authorized = release["eligible"][0]
            # Flexible substitutions are already filtered at dispatch. Remediate
            # saved preferences or a division-only Restricted assignment.
            assigned = leg["types"] or (authorized if cal.assignment_policy(terms, migrated=True) == "restricted" else [])
            excluded = retired_assignments(assigned, fleet)
            if excluded:
                break
        else:
            continue
        source = leg["route"]
        version, has_draft = versions[service]
        row = dict(service=service, route=source, number=f"{terms['namespace']}{terms['numbers']['basic']}",
                   revision=candidate["rev"], excluded_retired_aircraft=excluded, eligible=[], detail="")
        rows.append(row)
        legacy = context["routes"].get(source)
        if (provenance[service] != {source} or not dated.ordinary_route(legacy) or terms.get("contract_id")
                or any(leg[end] != legacy[end]["icao"] for end in ("origin", "destination"))):
            row.update(detail="Review the service's legacy mapping.")
            continue
        if has_draft or candidate is not revisions[0] or candidate is not previous:
            row.update(detail="Resolve the open draft or future-effective revision before remediation.")
            continue
        # Keep the published assignment boundary even if the current fleet has expanded.
        old_types = set(leg["types"]) or set(authorized)
        active_types = sorted(old_types.intersection(authorized) - set(excluded))
        if not active_types:
            row.update(detail="No previously approved active aircraft type remains.")
            continue
        try:
            eligible, _ = migration_eligibility(with_aircraft(terms, active_types), context, fleet)
        except (KeyError, ValueError) as exc:
            diagnostic = eligibility_diagnostic(dict(legacy, aircraft=active_types), context, fleet)
            row.update(detail=diagnostic["detail"] or str(exc))
            continue
        eligible[0] = [code for code in eligible[0] if code in authorized]
        preferred = sorted(set(active_types) & set(eligible[0]))
        row["eligible"] = preferred
        history = sorted(set(excluded) | set(release.get("excluded_retired_aircraft", [])))
        revision = dict(candidate, rev=candidate["rev"] + 1, effective=day,
                        terms=with_aircraft(terms, preferred) if leg["types"] else terms,
                        release=dict(release, eligible=eligible, excluded_retired_aircraft=history))
        changes.append((row, version, revision))
    return dict(effective=day, rows=rows, ready=len(changes), blocked=len(rows) - len(changes)), changes


def apply_retirement_remediation(con, changes, actor, now, reason):
    revisions = {}
    for row, version, revision in changes:
        service = row["service"]
        # The plan is rebuilt under the caller's write transaction.
        schedules.insert_revision(con, revision, actor, now, reason,
                                  (schedules.encode(revision["terms"]), schedules.encode(revision["release"])))
        con.execute("UPDATE soc_service SET version=?,updated_at=?,updated_by=? WHERE id=?",
                    (version + 1, now, actor, service))
        schedules.audit(con, service, actor, now, "legacy_retirement_remediation",
                        dict(row, previous_revision=row["revision"], revision=revision["rev"],
                             effective=revision["effective"], reason=reason))
        revisions[service] = revision["rev"]
    if revisions:
        schedules.changed(con)
    return dict(revisions=revisions)


def confirm_mapping(con, context, now, actor, key, service, reason):
    route = context["routes"].get(key)
    if not dated.ordinary_route(route):
        raise ValueError("Choose an ordinary legacy route.")
    revision = schedules._active(schedules._revisions(con, [service]).get(service, []),
                                 schedules.today(now).isoformat())
    if not revision or revision["state"] != "published" or not any(
        leg["route"] == key and leg["origin"] == route["origin"]["icao"]
        and leg["destination"] == route["destination"]["icao"] for leg in revision["terms"]["legs"]
    ):
        raise ValueError("Publish an active service with an explicit link to this legacy route first.")
    prior = con.execute("SELECT * FROM soc_legacy_migration WHERE source=?", (key,)).fetchone()
    fingerprint = schedules.signature(route)
    if prior and (prior["service"], prior["fingerprint"]) == (service, fingerprint):
        return
    con.execute("""INSERT INTO soc_legacy_migration(source,fingerprint,service,actor,at,number_source)
        VALUES(?,?,?,?,?,0) ON CONFLICT(source) DO UPDATE SET fingerprint=excluded.fingerprint, service=excluded.service,
        actor=excluded.actor, at=excluded.at, number_source=CASE WHEN soc_legacy_migration.service=excluded.service
        THEN soc_legacy_migration.number_source ELSE 0 END""", (key, fingerprint, service, actor, now))
    schedules.audit(con, service, actor, now, "legacy_mapping_confirmed",
                    dict(source=key, fingerprint=fingerprint, previous=dict(prior) if prior else None, reason=reason))


def connectivity(con, day, routes, fleet, airports, distance, *, equipment=None):
    """Project current SOC releases to the shared route shape for connectivity readers."""
    if dated.mode(con)["mode"] == "legacy":
        return list(routes.values())
    result = [r for r in routes.values() if not dated.ordinary_route(r)]
    for row in active(con, day):
        offer = equipment(row) if equipment else mission(row, fleet, airports, distance)
        if offer:
            result.append(dict(offer, id=offer["soc_basic"]["legacy_route"] or offer["id"],
                               customer_ref=row["terms"].get("customer_ref")))
    for row in con.execute("""SELECT r.* FROM soc_revision r WHERE r.effective<=?
        AND r.rev=(SELECT MAX(p.rev) FROM soc_revision p WHERE p.service=r.service AND p.effective<=?)
        AND r.state='published' AND COALESCE(json_extract(r.terms,'$.scheduling_model'),'advanced')='advanced'
        AND (r.end_day='' OR r.end_day>=?) AND COALESCE(json_extract(r.terms,'$.contract_id'),'')=''
        AND NOT EXISTS (SELECT 1 FROM json_each(r.terms,'$.suspensions') s
                        WHERE ? BETWEEN json_extract(s.value,'$.start') AND json_extract(s.value,'$.end'))""", (day,) * 4):
        terms, release = json.loads(row["terms"]), json.loads(row["release"])
        if terms["start"] > day:
            continue
        for index, (leg, eligible) in enumerate(zip(terms["legs"], release["eligible"]), 1):
            origin, destination = (airports.get(leg[key]) for key in ("origin", "destination"))
            types = [code for code in eligible if code in fleet and not fleet[code].get("retired")]
            if not origin or not destination or (not types and not equipment):
                continue
            source = routes.get(leg["route"], {})
            offer = dict(source, id=leg["route"] or f"SOC-LANE:{row['service']}:{index}", origin=origin,
                               destination=destination, title=terms["name"], category="Scheduled",
                               aircraft=types, target_block_min=leg["block"],
                               distance_nm=round(distance(origin["lat"], origin["lon"],
                                                          destination["lat"], destination["lon"])),
                               customer_ref=terms.get("customer_ref"))
            offer = equipment(offer, leg, terms) if equipment else offer
            if offer:
                result.append(offer)
    return result
