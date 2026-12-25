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
    sql = """SELECT r.* FROM soc_revision r WHERE r.effective<=?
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


def mission(row, fleet, airports, distance):
    doc, release = row["terms"], row["release"]
    leg = doc["legs"][0]
    types = [code for code in release["eligible"][0] if code in fleet and not fleet[code].get("retired")]
    if not types:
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
                               legacy_route=leg["route"], baseline_payload=legacy.get("payload_lbs", 0)))


def find(con, identity, now):
    if dated.mode(con)["mode"] != "soc" or not re.fullmatch(r"BSC-[0-9a-f]{32}", identity):
        return None
    return next(active(con, schedules.today(now).isoformat(), identity[len(PREFIX):]), None)


def validate_booking(con, snapshot, code, fleet, now):
    row = find(con, PREFIX + snapshot["service"], now)
    if not row or row["rev"] != snapshot["rev"]:
        raise ValueError("This Basic service changed or closed. Reopen it on the Schedule Network.")
    if code not in row["release"]["eligible"][0] or code not in fleet or fleet[code].get("retired"):
        raise ValueError("The aircraft is no longer eligible for this Basic service.")


def migration(con, context, fleet, now):
    routes = context["routes"]
    ledger = {r["source"]: dict(r) for r in con.execute("SELECT * FROM soc_legacy_migration")}
    links, revisions = defaultdict(set), schedules._revisions(con)
    for service, document in con.execute("""SELECT id,draft FROM soc_service WHERE draft IS NOT NULL
                                           UNION ALL SELECT service,terms FROM soc_revision"""):
        for leg in json.loads(document)["legs"]:
            if leg["route"]:
                links[leg["route"]].add(service)
    occupied = schedules.occupied_pac(con, context)
    blocks = schedules.policies(con)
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
        row = dict(route=key, services=sorted(links[key]), covered=False)
        records.append(row)
        if not dated.ordinary_route(route):
            row.update(status="out_of_scope", detail="Retained under its existing operating category.")
            continue
        fingerprint = schedules.signature(route)
        if prior := ledger.get(key):
            unchanged = prior["fingerprint"] == fingerprint
            row.update(status="migrated" if unchanged else "modified",
                       service=prior["service"], covered=unchanged and (
                           active_basics.get(prior["service"]) == key or prior["service"] in upcoming_links[key]))
            continue
        if links[key]:
            active_basic = {service for service in links[key] if active_basics.get(service) == key}
            active_advanced = links[key] & upcoming_links[key]
            row.update(status="ambiguous" if len(links[key]) > 1 else
                              "linked_advanced" if active_advanced else
                              "linked_basic" if active_basic else "linked_draft_or_historical",
                       covered=len(links[key]) == 1 and bool(active_basic or active_advanced))
            continue
        match = re.fullmatch(r"([A-Z]+)([1-9][0-9]*)", key)
        try:
            if not match:
                raise ValueError("The source identifier needs a valid flight-number mapping.")
            prefix, number = match[1], int(match[2])
            terms = cal.definition(dict(
                scheduling_model="basic", name=route["title"][:90], namespace=prefix,
                category="Scheduled", numbers={"basic": number}, legs=[dict(
                    origin=route["origin"]["icao"], destination=route["destination"]["icao"],
                    route=key, types=route["aircraft"], block=route["target_block_min"])]),
                context["airports"], routes, fleet, context["divisions"])
            cal.suitable_types(terms, context["airports"], fleet, context["distance"], context["routes"])
        except (KeyError, TypeError, ValueError) as exc:
            row.update(status="invalid", detail=str(exc))
            continue
        problem = schedules.number_problem(terms, number, blocks, occupied)
        candidates = {service: revisions[service] for service in by_number[prefix, number]}
        collisions = schedules.open_number_conflicts([(key, terms, day)], candidates)
        if problem or collisions:
            row.update(status="conflict", detail=problem or collisions[0]["message"])
            continue
        row["status"] = "new"
        drafts[key] = (terms, fingerprint)
    counts = defaultdict(int)
    for row in records:
        counts[row["status"]] += 1
    return dict(total=len(records), counts=dict(counts), rows=records,
                uncovered=sum(not r["covered"] and r["status"] != "out_of_scope" for r in records)), drafts


def prepare(con, drafts, actor, now):
    result = []
    for key, (terms, fingerprint) in drafts.items():
        saved = schedules.save_draft(con, actor, now, terms)
        con.execute("INSERT INTO soc_legacy_migration VALUES(?,?,?,?,?)",
                    (key, fingerprint, saved["id"], actor, now))
        result.append(saved)
    schedules.audit(con, None, actor, now, "legacy_basic_migration", dict(count=len(result)))
    return result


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
    con.execute("""INSERT INTO soc_legacy_migration VALUES(?,?,?,?,?)
        ON CONFLICT(source) DO UPDATE SET fingerprint=excluded.fingerprint, service=excluded.service,
        actor=excluded.actor, at=excluded.at""", (key, fingerprint, service, actor, now))
    schedules.audit(con, service, actor, now, "legacy_mapping_confirmed",
                    dict(source=key, fingerprint=fingerprint, previous=dict(prior) if prior else None, reason=reason))


def connectivity(con, day, routes, fleet, airports, distance):
    """Project current SOC releases to the shared route shape for connectivity readers."""
    if dated.mode(con)["mode"] == "legacy":
        return list(routes.values())
    result = [r for r in routes.values() if not dated.ordinary_route(r)]
    for row in active(con, day):
        offer = mission(row, fleet, airports, distance)
        if offer:
            result.append(dict(offer, id=offer["soc_basic"]["legacy_route"] or offer["id"]))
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
            if not origin or not destination or not types:
                continue
            source = routes.get(leg["route"], {})
            result.append(dict(source, id=leg["route"] or f"SOC-LANE:{row['service']}:{index}", origin=origin,
                               destination=destination, title=terms["name"], category="Scheduled",
                               aircraft=types, target_block_min=leg["block"],
                               distance_nm=round(distance(origin["lat"], origin["lon"],
                                                          destination["lat"], destination["lon"]))))
    return result
