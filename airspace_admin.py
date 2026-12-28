"""Airspace Management Staff actions and bounded impact previews."""

from contextlib import closing
import gzip
import json
import math
import os
from pathlib import Path
import sqlite3
import tempfile
import time

from flask import jsonify, request, session
from itsdangerous import BadData, URLSafeTimedSerializer

import airspace_policy
import airspace_reference
import auth
import company
import conflict_zones
import nav_reference
from staff_capabilities import AIRSPACE_APPROVE, AIRSPACE_PREPARE


def access(con):
    pilot = auth.current()
    if not pilot or session.get("pid") != pilot["id"]:
        return None, False, False
    grants = company.grants_of(con, pilot["id"])
    admin = auth.scheduling_administrator(con, pilot)
    return pilot["id"], admin or AIRSPACE_PREPARE in grants, admin or AIRSPACE_APPROVE in grants


def preview(con, restriction, context, *, now):
    """Use local data and cap each route source. Prefer stored route geometry."""
    where = max(now, restriction["effective"])
    if restriction.get("expires") is not None and restriction.get("expiry_mode") == "automatic":
        where = min(where, math.nextafter(restriction["expires"], -math.inf))
    policy = dict(restriction, state="published")
    geometry = conflict_zones.index_for([policy])
    airports = []
    if policy.get("geometry") or policy.get("airports") or policy.get("prefixes"):
        for airport in context["AIRPORTS"].values():
            if conflict_zones.airport_matches(airport, [policy], geometry):
                airports.append(airport["icao"])

    def assess(origin, destination, points, depart=where, arrive=None):
        pair = [context["airport_obj"](code) for code in (origin, destination)]
        if not all(pair):
            return None
        return conflict_zones.assess(*pair, points, {"conflict_zones_enabled": True}, context["RESOURCE_DATA"],
                                     at=depart, end_at=arrive, catalogue=(policy,))

    routings, schedules, flights = [], [], []
    preferred = con.execute("""SELECT * FROM otto_preferred_route
        WHERE status='active' ORDER BY updated DESC LIMIT 101""").fetchall()
    for row in preferred[:100]:
        data = json.loads(row["data"])
        a, b = [context["airport_obj"](row[field]) for field in ("origin", "destination")]
        if not a or not b:
            continue
        points = nav_reference.geometry(a, b, data["fixes"], method="preferred", route=data["route"])["points"]
        if assess(row["origin"], row["destination"], points):
            routings.append(dict(id=row["id"], name=data["name"], origin=row["origin"], destination=row["destination"]))
    occurrences = con.execute("""SELECT id,origin,destination,dep,arr FROM soc_sector
        WHERE state='planned' AND dep>=? AND dep<=? ORDER BY dep LIMIT 101""",
        (where, where+7*86400)).fetchall()
    if occurrences:
        planned = [dict(id=row["id"], origin={"icao": row["origin"]}, destination={"icao": row["destination"]},
                        dep=row["dep"], arr=row["arr"]) for row in occurrences]
    else:
        planned = list(context["ROUTES"].values())
    for mission in planned[:100]:
        a, b = mission["origin"]["icao"], mission["destination"]["icao"]
        if assess(a, b, None, depart=mission.get("dep", where),
                  arrive=mission.get("arr", where+60*(mission.get("target_block_min") or 0))):
            schedules.append(dict(id=mission.get("id"), origin=a, destination=b))
    active = con.execute("""SELECT id,detail,dep,arr,out_at,in_at,status FROM otto_flights
        WHERE status IN ('Committed','Enroute','Settling') ORDER BY out_at LIMIT 101""").fetchall()
    for row in active[:100]:
        details = json.loads(row["detail"])
        route = details.get("ofp") or details.get("nav_plan") or {}
        if assess(row["dep"], row["arr"], route.get("points"), row["out_at"], row["in_at"]):
            flights.append(dict(id=row["id"], origin=row["dep"], destination=row["arr"], status=row["status"]))
    for row in con.execute("SELECT data FROM bookings ORDER BY requested_at DESC LIMIT 100"):
        booked = json.loads(row["data"])
        if not booked.get("release_start"):
            continue
        mission = booked.get("mission") or {}
        a, b = [(mission.get(field) or {}).get("icao") for field in ("origin", "destination")]
        ofp = booked.get("ofp") or {}
        depart = (booked.get("release_start") or {}).get("at") or booked.get("requested_at") or where
        arrive = depart + 60*(ofp.get("est_block_min") or mission.get("target_block_min") or 0)
        if a and b and assess(a, b, ofp.get("route_points"), depart, arrive):
            flights.append(dict(id=booked.get("flight_number"), origin=a, destination=b, status="Human flight"))
    return dict(airports=sorted(airports)[:150], airport_count=len(airports), routings=routings, schedules=schedules,
                flights=flights, truncated=dict(routings=len(preferred)>100, schedules=len(planned)>100,
                                               flights=len(active)>100))


def refresh(data_dir, source, document):
    target = {"country": airspace_reference.FILES[0], "fir": airspace_reference.FILES[1]}.get(source)
    if target is None:
        raise ValueError("Choose Natural Earth or VATSpy.")
    entries = airspace_reference.validate_dataset(document, check_geometry=True)
    if source == "fir" and (not entries.get("fir:MUFH") or
                            document["metadata"]["license"] != "CC BY-SA 4.0"):
        raise ValueError("The VATSpy release must include MUFH and its CC BY-SA 4.0 license.")
    if source == "country" and len(entries) < 200:
        raise ValueError("Provide a worldwide Natural Earth release with coverage for at least 200 entries.")
    folder = Path(data_dir) / "airspace"
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=folder, delete=False) as handle:
        staged = Path(handle.name)
        try:
            handle.write(gzip.compress(json.dumps(document, allow_nan=False).encode(), mtime=0))
            handle.flush()
            os.fsync(handle.fileno())
            os.replace(staged, folder / target)
        finally:
            staged.unlink(missing_ok=True)
    return len(entries)


def register(app, context):
    db = context["db"]

    def preview_token():
        return URLSafeTimedSerializer(app.secret_key, salt="airspace-impact")

    def references(con):
        geometry = conflict_zones.legacy_geometry(str(context["RESOURCE_DATA"]))
        custom = {key: (conflict_zones.DEFAULT_ZONES[key][0], geometry[key])
                  for key in conflict_zones.CUSTOM_SHAPES}
        return {**airspace_reference.library(context["DATA"], context["RESOURCE_DATA"], custom),
                **airspace_policy.boundaries(con)}

    @app.get("/api/staff/airspace")
    def staff_airspace():
        with closing(db()) as con:
            actor, prepare, approve = access(con)
            if not actor:
                return jsonify(error="An active Staff website session is required."), 403
            library = request.args.get("library")
            if library is not None:
                key = request.args.get("boundary")
                if key:
                    boundary = references(con).get(key)
                    return jsonify(boundary) if boundary else (jsonify(error="Boundary unavailable."), 404)
                query = library.strip().casefold()
                kind = request.args.get("kind")
                matches = [{k: v for k, v in item.items() if k != "geometry"} for item in references(con).values()
                           if (not kind or item["kind"] == kind)
                           and query in " ".join([item["id"], item["name"], *item.get("aliases", [])]).casefold()]
                matches.sort(key=lambda item: (item["id"].casefold() != query, item["name"].casefold(), item["id"]))
                return jsonify(entries=matches[:100], total=len(matches))
            impact = request.args.get("impact")
            if impact:
                rows = airspace_policy.history(con, impact)
                if not rows or rows[0]["revision"] != request.args.get("revision", type=int):
                    return jsonify(error="This restriction changed. Reload it before reviewing impact."), 409
                result = preview(con, rows[0], context, now=time.time())
                return jsonify(impact=result, approval=preview_token().dumps({
                    "identity": [actor, impact, rows[0]["revision"]],
                    "impact": {key: result[key] for key in ("routings", "schedules", "flights")},
                }))
            key = request.args.get("id")
            if key:
                rows = airspace_policy.history(con, key)
                return jsonify(history=rows) if rows else (jsonify(error="Restriction unavailable."), 404)
            now = time.time()
            latest = airspace_policy.history(con)
            current = [zone for zone, _, _ in airspace_policy.intervals(conflict_zones.revisions(con), now, now)]
            future = [zone for zone, _, _ in airspace_policy.intervals(conflict_zones.revisions(con), now, math.inf)
                      if zone["effective"] > now]
            relevant = {zone["revision"] for zone in current + future}
            impacts = []
            for row in con.execute("""SELECT detail FROM airspace_audit WHERE action='activation_impact'
                                      ORDER BY serial DESC LIMIT 100"""):
                impact = json.loads(row[0])
                if impact["revision"] in relevant:
                    impacts.append(impact)
            audits = [dict(row) for row in con.execute("SELECT * FROM airspace_audit ORDER BY serial DESC LIMIT 100")]
            upcoming = [item for item in current if item.get("expires") is not None and item["expires"] <= now+7*86400]
            compact = lambda rows: [airspace_policy.public_record(row) for row in rows]
            return jsonify(active=compact(current), scheduled=compact(future), restrictions=compact(latest),
                           upcoming=compact(upcoming), impacts=impacts, audit=audits, permissions=dict(prepare=prepare, approve=approve),
                           enabled=conflict_zones.enabled(context["settings"]()))

    def staff_airspace_change(action):
        if request.headers.get("Sec-Fetch-Site") == "cross-site":
            return jsonify(error="Use the Staff Airspace Management page."), 403
        if request.content_length is not None and request.content_length > 16*1024*1024:
            return jsonify(error="The airspace document exceeds 16 MB."), 413
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return jsonify(error="Submit an airspace policy object."), 400
        try:
            with closing(db()) as con, con:
                con.execute("BEGIN IMMEDIATE")
                actor, prepare, approve = access(con)
                if not actor or (action in ("prepare", "duplicate", "boundary") and not prepare) or (
                        action not in ("prepare", "duplicate", "boundary") and not approve):
                    return jsonify(error="You do not have permission for this airspace action."), 403
                now = time.time()
                if action == "enforcement":
                    if type(body.get("enabled")) is not bool:
                        raise ValueError("Use a Boolean enforcement setting.")
                    settings = context["settings"](strict=True)
                    enabled = body["enabled"]
                    if enabled != conflict_zones.enabled(settings):
                        if enabled:
                            settings["conflict_zones_since"] = now
                        settings["conflict_zones_enabled"] = enabled
                        airspace_policy.audit(con, actor, "enforcement", {"enabled": enabled})
                        context["save_settings"](settings)
                    return jsonify(enabled=enabled)
                if action == "refresh":
                    try:
                        count = refresh(context["DATA"], body.get("source"), body.get("dataset"))
                    except (ValueError, TypeError, KeyError, OSError) as exc:
                        airspace_policy.audit(con, actor, "reference_refresh_failed", {"error": str(exc)})
                        return jsonify(error="Reference import failed. The previous release is still available."), 400
                    airspace_policy.audit(con, actor, "reference_refresh",
                                          {"source": body["source"], "version": body["dataset"]["metadata"]["version"],
                                           "count": count})
                    return jsonify(count=count)
                if action == "boundary":
                    boundary = airspace_policy.save_boundary(con, body, actor)
                    return jsonify(boundary=boundary)
                if action == "publish":
                    try:
                        expected = [actor, body.get("id"), body.get("revision")]
                        approved = preview_token().loads(body.get("approval") or "", max_age=1800)
                        if approved.get("identity") != expected:
                            raise ValueError
                    except (BadData, ValueError):
                        raise ValueError("Preview the current draft's impact before publishing.") from None
                library = references(con) if action == "prepare" else {}
                key, revision = airspace_policy.save(con, body, library, now=now, actor=actor, action=action)
                if action == "publish":
                    airspace_policy.audit(con, actor, "activation_impact",
                                         {"id": key, "revision": revision, **approved["impact"]})
                return jsonify(id=key, revision=revision)
        except (ValueError, TypeError) as exc:
            return jsonify(error=str(exc)), 400
        except sqlite3.OperationalError:
            return jsonify(error="Airspace policy is busy. Try again in a moment."), 503

    for action in ("prepare", "duplicate", "boundary", "publish", "disable", "archive", "refresh", "enforcement"):
        app.add_url_rule("/api/staff/airspace/" + action, "staff_airspace_" + action,
                         staff_airspace_change, defaults={"action": action}, methods=["POST"])
