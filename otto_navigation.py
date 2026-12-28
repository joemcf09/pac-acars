"""Simulated enroute geometry using PAC's existing airspace assessment."""

from contextlib import closing, nullcontext
import hashlib
import os
from pathlib import Path
import sqlite3
import json
import math
import re
from uuid import uuid4

from flask import jsonify, request
from itsdangerous import BadData, URLSafeTimedSerializer

import airspace_policy
import conflict_zones
import otto_planning
from staff_capabilities import OTTO_DISPATCH

import auth
import nav_reference
import nav_store
from nav_reference import RADIUS_NM, distance, geometry


def xy(airport):
    return airport["lat"], airport["lon"]


def bearing(a, b):
    lat1, lon1, lat2, lon2 = map(math.radians, (*a[:2], *b[:2]))
    return math.atan2(math.sin(lon2-lon1)*math.cos(lat2),
        math.cos(lat1)*math.sin(lat2)-math.sin(lat1)*math.cos(lat2)*math.cos(lon2-lon1))


def offset(point, heading, nautical_miles):
    lat, lon = map(math.radians, point)
    angle = nautical_miles/RADIUS_NM
    new_lat = math.asin(math.sin(lat)*math.cos(angle)+math.cos(lat)*math.sin(angle)*math.cos(heading))
    new_lon = lon + math.atan2(math.sin(heading)*math.sin(angle)*math.cos(lat),
                              math.cos(angle)-math.sin(lat)*math.sin(new_lat))
    return math.degrees(new_lat), (math.degrees(new_lon)+180) % 360-180


def assessment(context, mission, route, *, at=None, con=None):
    return context["flight_zone"](mission, {"route_points": route["points"]}, at=at, con=con)


def estimated(context, mission, feasible, *, at=None, con=None):
    origin, destination = mission["origin"], mission["destination"]
    direct = geometry(origin, destination, [], method="estimated", route="", provenance="PAC simulated")
    zone = assessment(context, mission, direct, at=at, con=con)
    if not zone or zone["level"] != "restricted":
        return direct
    if zone.get("restricted_airport"):
        raise otto_planning.AirspaceError(zone)
    a, b = xy(origin), xy(destination)
    samples = list(conflict_zones._gc_points(*a, *b, step_nm=max(5, direct["distance_nm"]/24)))
    cap = min(1.35*direct["distance_nm"], direct["distance_nm"]+900)
    candidates = []
    for span in ((.5,), (.25,.75), (.15,.5,.85), (.08,.92)):
        for shift in (35, 75, 150, 300, 500, 750, 1000):
            for sign in (1, -1):
                fixes = []
                for index, relative in enumerate(span, 1):
                    i = min(len(samples)-2, int(relative*(len(samples)-1)))
                    p = samples[i]
                    fix = offset(p, bearing(p, samples[i+1])+sign*math.pi/2, shift)
                    fixes.append([*fix, f"PAC{index:02d}"])
                route = geometry(origin, destination, fixes, method="estimated", provenance="PAC simulated",
                                 route=" ".join(point[2] for point in fixes))
                if route["distance_nm"] <= cap:
                    candidates.append(route)
    check = context.get("otto_airspace_check", context["flight_zone"])
    for route in sorted(candidates, key=lambda row: row["distance_nm"]):
        risk = check(mission, {"route_points": route["points"]}, at=at, con=con)
        if (not risk or risk["level"] != "restricted") and feasible(route):
            return route
    raise otto_planning.AirspaceError(dict(zone, text="No compliant PAC Estimated route fits the detour and aircraft limits. " + zone["text"]))


def lookup(con, context, mission, code, key=None):
    origin, dest = mission["origin"], mission["destination"]
    route = con.execute("""SELECT * FROM otto_preferred_route WHERE origin=? AND destination=?
        AND status='active' AND (json_array_length(types)=0 OR ? IN (SELECT value FROM json_each(types)))
        AND (id=? OR (? IS NULL AND is_default=1))
        ORDER BY json_array_length(types)>0 DESC,id LIMIT 1""",
        (origin["icao"], dest["icao"], code, key, key)).fetchone()
    if not route:
        return None
    facts = json.loads(route["data"])
    return geometry(origin, dest, facts["fixes"], method="preferred", identity=route["id"],
                    name=facts["name"], version=route["version"], route=facts["route"], provenance=facts["source"],
                    reference=facts["reference"], navigation_cycle=facts["navigation_cycle"],
                    navigation_reference=facts.get("navigation_reference"),
                    validation_status=facts.get("validation_status"),original_route=facts.get("input_route"))


def plan(con, context, mission, code, body, feasible, *, at=None):
    method = body.get("planning_method", "estimated")
    if method not in ("auto", "estimated", "preferred"):
        raise ValueError("Choose PAC estimated planning, a preferred routing or a validated SimBrief OFP.")
    if method != "estimated" or body.get("preferred_route"):
        key = body.get("preferred_route")
        if key is not None and (not isinstance(key, str) or not re.fullmatch(r"[0-9a-f]{32}", key)):
            raise ValueError("Choose a valid saved preferred routing.")
        saved = lookup(con, context, mission, code, key)
        if saved:
            risk = assessment(context, mission, saved, at=at, con=con)
            if not risk or risk["level"] != "restricted":
                if feasible(saved):
                    return saved
                if key or method == "preferred":
                    raise ValueError("The preferred routing exceeds the aircraft planning limits.")
            elif key or method == "preferred":
                raise otto_planning.AirspaceError(risk)
        if key or method == "preferred" or body.get("allow_estimated") is False:
            raise ValueError("No compliant preferred routing is available for this sector and aircraft.")
    return estimated(context, mission, feasible, at=at, con=con)


def text(value, field, limit):
    if not isinstance(value, str) or not 0 < len(value.strip()) <= limit or not value.isprintable():
        raise ValueError(f"Enter a valid {field}.")
    return value.strip()


def document(body, context, resolved=None, snapshot=None, ofp=None):
    origin, dest = (text(body.get(key), key, 4).upper() for key in ("origin", "destination"))
    if origin == dest or any(code not in context["AIRPORTS"] for code in (origin, dest)):
        raise ValueError("Choose two different PAC airports.")
    source = body.get("source")
    has_manual = resolved is not None and any(point["kind"] == "MANUAL" for point in resolved["fixes"])
    automatic = resolved is not None and not has_manual
    if has_manual and body.get("permission_confirmed") is not True:
        raise ValueError("Confirm reuse rights for manually entered coordinates.")
    if snapshot:
        source = snapshot["source"]
    elif ofp:
        source = "SimBrief OFP"
    elif automatic:
        source = "PAC Navigation Reference"
    elif source not in ("Staff-authored", "Independently licensed") or body.get("permission_confirmed") is not True:
        raise ValueError("Confirm reusable rights for Staff-authored or independently licensed enroute coordinates.")
    if snapshot:
        fixes = snapshot["fixes"]
    elif ofp and body.get("use_ofp_geometry") is True:
        fixes = ofp["points"]
    elif resolved:
        fixes = [[p["lat"],p["lon"],p["ident"]] for p in resolved["fixes"]]
    else:
        fixes = body.get("fixes")
    if not isinstance(fixes, list) or not 1 <= len(fixes) <= 128:
        raise ValueError("Enter between 1 and 128 enroute fixes.")
    provenance_points = (snapshot.get("navigation_reference",{}).get("points",[]) if snapshot else
                         resolved["fixes"] if resolved else [])
    ofp_geometry = bool(ofp and body.get("use_ofp_geometry") is True or snapshot and snapshot.get("ofp_reference")
                        and not snapshot.get("navigation_reference"))
    coordinate_names = {point["ident"] for point in provenance_points if point["kind"] == "COORDINATE"}
    points = []
    for line, fix in enumerate(fixes, 1):
        if not isinstance(fix, list) or len(fix) != 3:
            raise ValueError(f"Waypoint {line} needs latitude, longitude and name.")
        lat, lon, name = fix
        if (type(lat) not in (int, float) or type(lon) not in (int, float)
                or not -90 <= lat <= 90 or not -180 <= lon <= 180):
            raise ValueError(f"Waypoint {line} has invalid coordinates.")
        name = text(name, f"name for waypoint {line}", 24 if ofp_geometry else 11 if isinstance(name,str) and name in coordinate_names else 10).upper()
        if not re.fullmatch(r"[A-Z0-9./_-]+" if ofp_geometry else r"[A-Z0-9-]+", name) or name in (origin, dest):
            raise ValueError(f"Waypoint {line} must be a named enroute fix other than the selected airports.")
        points.append([lat, lon, name])
    types = body.get("aircraft", [])
    if not isinstance(types, list) or any(not isinstance(code, str) or code not in context["FLEET"] for code in types):
        raise ValueError("Choose known aircraft types.")
    reference = {key: body.get(key) for key in ("enroute_min", "block_min")}
    for minutes in reference.values():
        if minutes is not None and (type(minutes) is not int or not 1 <= minutes <= 1500):
            raise ValueError("Enter reference times in whole minutes.")
    data = dict(name=text(body.get("name"), "routing name", 80), fixes=points,
                route=" ".join(point[2] for point in points), source=source,
                source_ref=(snapshot["source_ref"] if snapshot else ofp["provenance"] if ofp else resolved["dataset"]["name"] if automatic
                            else text(body.get("source_ref"), "source description", 250)),
                reference=reference, navigation_cycle=text(body["navigation_cycle"], "navigation cycle", 12)
                if body.get("navigation_cycle") else None)
    if snapshot:
        data.update({key:snapshot.get(key) for key in ("navigation_reference","input_route","navigation_cycle","ofp_reference","validation_status")})
    elif resolved:
        data["navigation_reference"] = dict(dataset=resolved["dataset"],points=resolved["fixes"],
            airways=[e for e in resolved["elements"] if e["kind"]=="airway"],
            procedures=[{key:value for key,value in e.items() if key not in ("legs","fixes","candidates")}
                        for e in resolved["elements"] if e["kind"]=="procedure"],
            selections=body.get("selections",{}),manual=body.get("manual",{}))
        data["validation_status"] = "partial" if not resolved["complete"] else "validated"
        data["input_route"] = resolved["route"]
        data["navigation_cycle"] = resolved["dataset"]["cycle"] or None
    if ofp:
        data["ofp_reference"] = {key:value for key,value in ofp.items() if key!="points"}
        if not resolved:
            data.update(input_route=ofp["route"],navigation_cycle=ofp["metadata"].get("cycle"),
                        validation_status="ofp_geometry")
    return origin, dest, sorted(set(types)), data


def register(app, context, access, clock):
    root = os.environ.get("PAC_NAVDATA_DIR") or Path(context.get("DATA", "data")) / "navigation"
    store = nav_store.Store(root)
    nav_store.register(app, context, access, store)
    signer = URLSafeTimedSerializer(app.secret_key, salt="pac-preferred-routing-preview-v1")

    ofp_signer = URLSafeTimedSerializer(app.secret_key,salt="otto-authorized-routing-source-v1")

    def ofp_seed(con,body,actor):
        rights = text(body.get("rights_reference"),"written OFP reuse authorization reference",250)
        if body.get("permission_confirmed") is not True:
            raise ValueError("Confirm authorization to store and display the OFP's reusable routing information.")
        if history := body.get("flight_id"):
            row = con.execute("SELECT * FROM otto_flights WHERE id=?",(history,)).fetchone()
            if not row or (row["actor"]!=actor and not auth.scheduling_administrator(con,auth.session_pilot(con))):
                raise ValueError("No accessible validated OFP is attached to that flight.")
            plan = json.loads(row["detail"]).get("ofp")
            code = row["aircraft"]
        else:
            token = body.get("plan_token")
            try:
                if not isinstance(token,str) or len(token)>80000:
                    raise ValueError()
                reviewed = otto_planning.seal().loads(token,max_age=otto_planning.TOKEN_AGE)
                if reviewed["inputs"]["actor"]!=actor:
                    raise ValueError()
                code,plan = reviewed["inputs"]["aircraft_type"],reviewed["plan"]
            except (BadData,ValueError,TypeError,KeyError) as exc:
                raise ValueError("Import and validate an OFP in your current dispatch session.") from exc
        if not plan or plan.get("method")!="simbrief" or len(plan.get("points",[]))<3:
            raise ValueError("No validated route information is available.")
        geometry = [point[:3] for point in plan["points"][1:-1]]
        seed = dict(origin=plan["points"][0][2],destination=plan["points"][-1][2],aircraft=code,
                    route=plan["route"],ofp_id=plan["identity"],provenance=plan["provenance"],
                    enroute_min=round(plan["airborne_seconds"]/60),block_min=round(plan["block_seconds"]/60),
                    metadata=plan.get("preferred_reference",{}),rights_reference=rights,points=geometry)
        return dict(seed=seed,ofp_reference=ofp_signer.dumps([actor,seed]))

    def resolve_route(body):
        airports = context["AIRPORTS"]
        origin = airports.get(text(body.get("origin"), "origin", 4).upper())
        destination = airports.get(text(body.get("destination"), "destination", 4).upper())
        if not origin or not destination or origin == destination:
            raise ValueError("Choose two different PAC airports.")
        selections, manual = body.get("selections", {}), body.get("manual", {})
        if (not isinstance(selections, dict) or not isinstance(manual, dict)
                or len(selections) > 128 or len(manual) > 128
                or any(type(value) is not int for value in selections.values())):
            raise ValueError("Invalid navigation selections.")
        runways = body.get("runways",{})
        if not isinstance(runways,dict) or len(runways)>2 or any(key not in ("SID","STAR") or not isinstance(value,str)
                or not re.fullmatch(r"(?:0[1-9]|[12][0-9]|3[0-6])[LCR]?",value) for key,value in runways.items()):
            raise ValueError("Choose valid terminal runways.")
        with store.active() as (version, reference):
            if body.get("dataset") is not None and body["dataset"] != version:
                raise ValueError("Navigation data changed. Resolve this route again.")
            result = nav_reference.resolve(reference, body.get("route_string"), origin, destination,
                                          selections=selections, manual=manual, runways=runways)
            metadata = reference.metadata()
            result["dataset"] = {field: metadata[field] for field in ("name","sources","mixed","cycle")}
            result["dataset"]["id"] = version
        result["endpoints"] = [[a["lat"], a["lon"], a["icao"]] for a in (origin, destination)]
        result["route"] = body["route_string"].strip()
        return result

    def preview_key(data, actor, origin, destination, types, body):
        canonical = json.dumps([actor, origin, destination, types, body.get("id"), body.get("version"), data],
                               sort_keys=True,separators=(",",":"))
        return hashlib.sha256(canonical.encode()).hexdigest()

    @app.route("/api/staff/otto/routings", methods=["GET", "POST"])
    def staff_otto_routings():
        with closing(context["db"]()) as con, con:
            actor, _ = access(con, OTTO_DISPATCH) if request.method == "POST" else access(con)
            if not actor:
                return jsonify(error="An authorized Staff browser session is required."), 403
            try:
                if request.method == "GET":
                    if requested := request.args.get("airspace"):
                        ids = requested.split(",")
                        if len(ids) > 25 or any(not re.fullmatch("[0-9a-f]{32}", key) for key in ids):
                            raise ValueError("Choose up to 25 preferred routings for airspace review.")
                        assessments = {}
                        if conflict_zones.enabled(context["settings"]()):
                            rows = con.execute("""SELECT * FROM otto_preferred_route
                                WHERE status='active' AND id IN (SELECT value FROM json_each(?))""",
                                (json.dumps(ids),))
                            for row in rows:
                                a, b = (context["AIRPORTS"].get(row[field]) for field in ("origin", "destination"))
                                if a and b:
                                    facts = json.loads(row["data"])
                                    route = geometry(a, b, facts["fixes"], method="preferred")
                                    risk = assessment(context, {"origin": a, "destination": b}, route, con=con)
                                    if risk:
                                        assessments[row["id"]] = risk
                        return jsonify(assessments=assessments)
                    if key := request.args.get("id"):
                        row = con.execute("SELECT * FROM otto_preferred_route WHERE id=?", (key,)).fetchone()
                        if not row:
                            return jsonify(error="Preferred routing could not be found."), 404
                        data = json.loads(row["data"])
                        a, b = (context["AIRPORTS"].get(row[field]) for field in ("origin", "destination"))
                        route = geometry(a, b, data["fixes"], method="preferred") if a and b else None
                        risk = assessment(context, {"origin": a, "destination": b}, route, con=con) if route else None
                        return jsonify(routing=dict(row, data=data, types=json.loads(row["types"])),
                                       route=route, assessment=risk)
                    if request.args.get("view") == "library":
                        rows = [dict(row, types=json.loads(row["types"])) for row in con.execute("""
                            SELECT id,origin,destination,types,status,is_default,updated,
                                   json_extract(data,'$.name') AS name, json_extract(data,'$.distance_nm') AS distance_nm,
                                   json_array_length(data,'$.fixes') AS waypoint_count,
                                   json_extract(data,'$.source') AS source,
                                   json_extract(data,'$.navigation_cycle') AS cycle,
                                   json_extract(data,'$.navigation_reference.dataset.id') AS dataset,
                                   json_extract(data,'$.validation_status') AS validation_status,
                                   json_extract(data,'$.reference.enroute_min') AS enroute_min,
                                   json_extract(data,'$.reference.block_min') AS block_min
                            FROM otto_preferred_route ORDER BY updated DESC,id
                        """)]
                        rules = context["settings"]()
                        if conflict_zones.enabled(rules):
                            active_zones = conflict_zones.zones(rules, con=con)
                            affected = {route["id"] for entry in airspace_policy.activation_impacts(con, active_zones)
                                        for route in entry["routings"]}
                            for item in rows:
                                if item["id"] in affected:
                                    item["airspace_revalidation"] = True
                        airports = {row[field] for row in rows for field in ("origin", "destination")}
                        try:
                            with store.control() as catalogue:
                                active = catalogue.execute("SELECT active FROM state").fetchone()[0] if catalogue else None
                        except sqlite3.Error:
                            active = None
                        return jsonify(routings=rows,active_dataset=active, airspace_enabled=conflict_zones.enabled(rules), airports={code: context["AIRPORTS"].get(code, {}).get("name", code)
                                       for code in sorted(airports)},
                                       fleet={code: aircraft.get("name", code) for code, aircraft in context["FLEET"].items()})
                    values = [str(request.args.get(key, "")).upper() for key in ("origin", "destination")]
                    rows = con.execute("""SELECT * FROM otto_preferred_route WHERE (?='' OR origin=?)
                        AND (?='' OR destination=?) ORDER BY status='archived',updated DESC LIMIT 250""",
                        (values[0], values[0], values[1], values[1]))
                    return jsonify(routings=[dict(row, data=json.loads(row["data"]), types=json.loads(row["types"])) for row in rows])
                body = request.get_json(silent=True)
                if not isinstance(body, dict):
                    raise ValueError("Submit routing details.")
                action = body.get("action")
                key = body.get("id")
                if key is not None and (not isinstance(key, str) or not re.fullmatch(r"[0-9a-f]{32}", key)):
                    raise ValueError("Choose a valid saved routing.")
                if action == "ofp_seed":
                    return jsonify(ofp_seed(con,body,actor))
                if action == "resolve":
                    return jsonify(resolve_route(body))
                ofp = None
                if token := body.get("ofp_reference"):
                    try:
                        if not isinstance(token,str) or len(token)>80000:
                            raise ValueError()
                        owner,ofp = ofp_signer.loads(token,max_age=1800)
                        if owner!=actor or (ofp["origin"],ofp["destination"])!=(body.get("origin"),body.get("destination")):
                            raise ValueError()
                    except (BadData,ValueError,TypeError,KeyError) as exc:
                        raise ValueError("The authorized OFP review expired or the endpoints changed.") from exc
                    if body.get("use_ofp_geometry") is not True and not body.get("route_string"):
                        raise ValueError("Resolve the OFP route locally or explicitly retain its original geometry.")
                if body.get("use_ofp_geometry") is True and ofp is None:
                    raise ValueError("Review and authorize the OFP before using its geometry.")
                resolved = resolve_route(body) if body.get("route_string") is not None and body.get("use_ofp_geometry") is not True else None
                if resolved and (not body.get("dataset") or not
                                 (resolved["complete"] or resolved["partial"] and body.get("defer_terminal") is True)):
                    raise ValueError("Resolve and review every route element with the active dataset.")
                if action != "preview":
                    con.execute("BEGIN IMMEDIATE")
                now = clock()
                old = con.execute("SELECT * FROM otto_preferred_route WHERE id=?", (key,)).fetchone()
                if key and (not old or old["version"] != body.get("version") or old["status"] == "archived"):
                    raise ValueError("The routing changed or is archived. Refresh the library.")
                if action == "remove_default" and old:
                    con.execute("UPDATE otto_preferred_route SET is_default=0,version=version+1,updated=? WHERE id=?",(now,key))
                    return jsonify(id=key)
                if action in ("deactivate", "archive") and old:
                    con.execute("""UPDATE otto_preferred_route SET status=?,is_default=0,version=version+1,updated=? WHERE id=?""",
                                ("inactive" if action == "deactivate" else "archived", now, key))
                    return jsonify(id=key)
                if action not in ("preview", "save"):
                    raise ValueError("Choose a routing action.")
                snapshot = None
                if body.get("keep_reference") is True:
                    if not old or resolved or (old["origin"],old["destination"]) != (body.get("origin"),body.get("destination")):
                        raise ValueError("To change airports, resolve a new route or provide authorized coordinates.")
                    snapshot = json.loads(old["data"])
                    if not (snapshot.get("navigation_reference") or snapshot.get("ofp_reference")):
                        raise ValueError("This routing has no validated navigation snapshot.")
                origin, dest, types, data = document(body, context, resolved, snapshot, ofp)
                a, b = context["AIRPORTS"][origin], context["AIRPORTS"][dest]
                route = geometry(a, b, data["fixes"], method="preferred")
                data["distance_nm"] = route["distance_nm"]
                risk = assessment(context, {"origin": a, "destination": b}, route)
                digest = preview_key(data, actor, origin, dest, types, body) if resolved or snapshot or ofp else None
                similar = [dict(row) for row in con.execute("""SELECT id,version,json_extract(data,'$.name') AS name
                    FROM otto_preferred_route WHERE origin=? AND destination=? AND types=? AND status<>'archived'
                    AND id IS NOT ? AND upper(json_extract(data,'$.route'))=upper(?) LIMIT 8""",
                    (origin,dest,json.dumps(types,separators=(",",":")),key,data["route"]))]
                saved_ref = snapshot.get("navigation_reference") if snapshot else None
                nav = resolved or (dict(elements=saved_ref["airways"] + saved_ref.get("procedures",[]),
                                        dataset=saved_ref["dataset"]) if saved_ref else None)
                if action == "preview":
                    difference = dict(previous_nm=json.loads(old["data"]).get("distance_nm"),new_nm=route["distance_nm"],
                                      geometry_changed=json.loads(old["data"])["fixes"]!=data["fixes"]) if old else None
                    comparison = dict(ofp_nm=geometry(a,b,ofp["points"])["distance_nm"],local_nm=route["distance_nm"],
                                      ofp_cycle=ofp["metadata"].get("cycle"),local_cycle=data.get("navigation_cycle")) if ofp and resolved else None
                    return jsonify(route=route,assessment=risk,validation=signer.dumps(digest) if digest else None,
                                   navigation=nav,similar=similar,comparison=comparison,difference=difference)
                if similar and ofp and body.get("allow_duplicate") is not True:
                    raise ValueError("A similar route is already in the library. Use it or confirm saving a separate routing.")
                if data.get("validation_status")=="partial" and body.get("default") is True:
                    raise ValueError("Resolve terminal procedures before making this routing a default.")
                if digest:
                    try:
                        valid_preview = signer.loads(body.get("validation") or "", max_age=1800) == digest
                    except BadData:
                        valid_preview = False
                    if not valid_preview:
                        raise ValueError("Preview and validate the current route before saving.")
                if risk and risk["level"] == "restricted":
                    raise ValueError(risk["text"])
                guard = store.guard_active(resolved["dataset"]["id"]) if resolved else nullcontext()
                with guard:
                    key = key or uuid4().hex
                    default = body.get("default") is True
                    types_json = json.dumps(types, separators=(",", ":"))
                    if default:
                        con.execute("""UPDATE otto_preferred_route SET is_default=0,version=version+1,updated=?
                            WHERE origin=? AND destination=? AND types=? AND id<>? AND is_default=1""",
                            (now, origin, dest, types_json, key))
                    con.execute("""INSERT INTO otto_preferred_route
                        (id,origin,destination,types,data,status,is_default,version,created,updated,validated,actor)
                        VALUES(?,?,?,?,?,'active',?,1,?,?,?,?)
                        ON CONFLICT(id) DO UPDATE SET origin=excluded.origin,destination=excluded.destination,
                        types=excluded.types,data=excluded.data,status='active',is_default=excluded.is_default,
                        version=version+1,updated=excluded.updated,validated=excluded.validated,actor=excluded.actor""",
                        (key, origin, dest, types_json, json.dumps(data), default, now, now, now, actor))
                    con.commit()
                return jsonify(id=key, route=route, assessment=risk)
            except (TypeError, ValueError) as error:
                con.rollback()
                return jsonify(error=str(error)), 409
            except (OSError, sqlite3.Error):
                con.rollback()
                app.logger.exception("Preferred routing storage unavailable")
                return jsonify(error="Preferred routing storage is temporarily unavailable."), 503
