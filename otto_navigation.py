"""Simulated enroute geometry using PAC's existing airspace assessment."""

from contextlib import closing
import json
import math
import re
from uuid import uuid4

from flask import jsonify, request

import conflict_zones
import otto_planning
from staff_capabilities import OTTO_DISPATCH

RADIUS_NM = 3440.065


def xy(airport):
    return airport["lat"], airport["lon"]


def distance(a, b):
    lat1, lon1, lat2, lon2 = map(math.radians, (*a[:2], *b[:2]))
    chord = math.sin((lat2-lat1)/2)**2 + math.cos(lat1)*math.cos(lat2)*math.sin((lon2-lon1)/2)**2
    return 2*RADIUS_NM*math.asin(math.sqrt(min(1, chord)))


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


def geometry(origin, destination, fixes, **meta):
    points = [[*xy(origin), origin["icao"], None, 0]]
    for lat, lon, name, *_ in [*fixes, [*xy(destination), destination["icao"]]]:
        points.append([lat, lon, name, None, round(points[-1][4]+distance(points[-1], (lat, lon)), 4)])
    return dict(meta, points=points, distance_nm=points[-1][4])


def assessment(context, mission, route):
    return context["flight_zone"](mission, {"route_points": route["points"]})


def estimated(context, mission, feasible):
    origin, destination = mission["origin"], mission["destination"]
    direct = geometry(origin, destination, [], method="estimated", route="", provenance="PAC simulated")
    zone = assessment(context, mission, direct)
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
        risk = check(mission, {"route_points": route["points"]})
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
                    reference=facts["reference"], navigation_cycle=facts["navigation_cycle"])


def plan(con, context, mission, code, body, feasible):
    method = body.get("planning_method", "estimated")
    if method not in ("auto", "estimated", "preferred"):
        raise ValueError("Choose PAC estimated planning, a preferred routing or a validated SimBrief OFP.")
    if method != "estimated":
        key = body.get("preferred_route")
        if key is not None and (not isinstance(key, str) or not re.fullmatch(r"[0-9a-f]{32}", key)):
            raise ValueError("Choose a valid saved preferred routing.")
        saved = lookup(con, context, mission, code, key)
        if saved:
            risk = assessment(context, mission, saved)
            if not risk or risk["level"] != "restricted":
                if feasible(saved):
                    return saved
                if key or method == "preferred":
                    raise ValueError("The preferred routing exceeds the aircraft planning limits.")
            elif key or method == "preferred":
                raise otto_planning.AirspaceError(risk)
        if key or method == "preferred" or body.get("allow_estimated") is False:
            raise ValueError("No compliant preferred routing is available for this sector and aircraft.")
    return estimated(context, mission, feasible)


def text(value, field, limit):
    if not isinstance(value, str) or not 0 < len(value.strip()) <= limit or not value.isprintable():
        raise ValueError(f"Enter a valid {field}.")
    return value.strip()


def document(body, context):
    origin, dest = (text(body.get(key), key, 4).upper() for key in ("origin", "destination"))
    if origin == dest or any(code not in context["AIRPORTS"] for code in (origin, dest)):
        raise ValueError("Choose two different PAC airports.")
    source = body.get("source")
    if source not in ("Staff-authored", "Independently licensed") or body.get("permission_confirmed") is not True:
        raise ValueError("Confirm reusable rights for Staff-authored or independently licensed enroute coordinates.")
    fixes = body.get("fixes")
    if not isinstance(fixes, list) or not 1 <= len(fixes) <= 128:
        raise ValueError("Enter between 1 and 128 enroute fixes.")
    points = []
    for line, fix in enumerate(fixes, 1):
        if not isinstance(fix, list) or len(fix) != 3:
            raise ValueError(f"Waypoint {line} needs latitude, longitude and name.")
        lat, lon, name = fix
        if (type(lat) not in (int, float) or type(lon) not in (int, float)
                or not -90 <= lat <= 90 or not -180 <= lon <= 180):
            raise ValueError(f"Waypoint {line} has invalid coordinates.")
        name = text(name, f"name for waypoint {line}", 10).upper()
        if not re.fullmatch(r"[A-Z0-9]+", name) or name in (origin, dest):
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
                source_ref=text(body.get("source_ref"), "source description", 250),
                reference=reference, navigation_cycle=text(body["navigation_cycle"], "navigation cycle", 12)
                if body.get("navigation_cycle") else None)
    return origin, dest, sorted(set(types)), data


def register(app, context, access, clock):
    @app.route("/api/staff/otto/routings", methods=["GET", "POST"])
    def staff_otto_routings():
        with closing(context["db"]()) as con, con:
            actor, _ = access(con, OTTO_DISPATCH) if request.method == "POST" else access(con)
            if not actor:
                return jsonify(error="An authorized Staff browser session is required."), 403
            try:
                if request.method == "GET":
                    if key := request.args.get("id"):
                        row = con.execute("SELECT * FROM otto_preferred_route WHERE id=?", (key,)).fetchone()
                        if not row:
                            return jsonify(error="Preferred routing could not be found."), 404
                        data = json.loads(row["data"])
                        a, b = (context["AIRPORTS"].get(row[field]) for field in ("origin", "destination"))
                        route = geometry(a, b, data["fixes"], method="preferred") if a and b else None
                        risk = assessment(context, {"origin": a, "destination": b}, route) if route else None
                        return jsonify(routing=dict(row, data=data, types=json.loads(row["types"])),
                                       route=route, assessment=risk)
                    if request.args.get("view") == "library":
                        rows = [dict(row, types=json.loads(row["types"])) for row in con.execute("""
                            SELECT id,origin,destination,types,status,is_default,updated,
                                   json_extract(data,'$.name') AS name, json_extract(data,'$.distance_nm') AS distance_nm,
                                   json_array_length(data,'$.fixes') AS waypoint_count
                            FROM otto_preferred_route ORDER BY updated DESC,id
                        """)]
                        airports = {row[field] for row in rows for field in ("origin", "destination")}
                        return jsonify(routings=rows, airports={code: context["AIRPORTS"].get(code, {}).get("name", code)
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
                con.execute("BEGIN IMMEDIATE")
                now = clock()
                old = con.execute("SELECT * FROM otto_preferred_route WHERE id=?", (key,)).fetchone()
                if key and (not old or old["version"] != body.get("version") or old["status"] == "archived"):
                    raise ValueError("The routing changed or is archived. Refresh the library.")
                if action in ("deactivate", "archive") and old:
                    con.execute("""UPDATE otto_preferred_route SET status=?,is_default=0,version=version+1,updated=? WHERE id=?""",
                                ("inactive" if action == "deactivate" else "archived", now, key))
                    return jsonify(id=key)
                if action not in ("preview", "save"):
                    raise ValueError("Choose a routing action.")
                origin, dest, types, data = document(body, context)
                a, b = context["AIRPORTS"][origin], context["AIRPORTS"][dest]
                route = geometry(a, b, data["fixes"], method="preferred")
                data["distance_nm"] = route["distance_nm"]
                risk = assessment(context, {"origin": a, "destination": b}, route)
                if action == "preview":
                    return jsonify(route=route, assessment=risk)
                if risk and risk["level"] == "restricted":
                    raise ValueError(risk["text"])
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
                return jsonify(id=key, route=route, assessment=risk)
            except (TypeError, ValueError) as error:
                con.rollback()
                return jsonify(error=str(error)), 409
