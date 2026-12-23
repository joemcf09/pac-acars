"""Read-only operational views for an exact PAC pilot and booking timestamp."""
from contextlib import closing
from datetime import datetime, timezone
import json
import math
import re
from urllib.parse import quote

from flask import Blueprint, jsonify, request, session

import communications
import paperwork_release as releases

CONTEXT_PATH = "/api/staff/hoppie/flight-context"


def browser_access(db):
    import auth

    pilot = auth.current()
    if not pilot or session.get("pid") != pilot["id"]:
        return False
    if pilot["staff"]:
        return True
    import company

    with closing(db()) as con:
        return company.may_path(con, pilot["id"], CONTEXT_PATH, "GET")


def booking_ref():
    pid, stamp = request.args.get("pilot_id", ""), request.args.get("booking_at", "")
    if len(request.query_string) > 512 or not re.fullmatch(r"[A-Z0-9_-]{1,24}", pid):
        raise ValueError("Select an exact flight booking.")
    key = float(stamp)
    if not 0 < key < 2**53:
        raise ValueError("Invalid booking timestamp.")
    return pid, key


def saved_flight(con, pid, key):
    """The held release wins while the exact booking is still present."""
    current = con.execute("SELECT data FROM bookings WHERE pilot_id=? AND requested_at=?", (pid, key)).fetchone()
    if current:
        return json.loads(current["data"]), None
    text_key = str(key)
    legacy_key = str(int(key)) if key.is_integer() else text_key
    archived = list(con.execute("""SELECT id, detail, flight_number, aircraft, registration, airframe, dep, arr,
        planned_arr, status FROM pireps WHERE pilot_id=? AND booking_key IN (?,?) AND demo=0 LIMIT 2""",
                                (pid, text_key, legacy_key)))
    return None, archived[0] if len(archived) == 1 else None


def numeric(value, low, high):
    if isinstance(value, bool):
        return None
    try:
        value = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return value if low <= value <= high else None


def coord(lat, lon):
    a, b = numeric(lat, -90, 90), numeric(lon, -180, 180)
    return [a, b] if a is not None and b is not None else None


def text(value, size):
    return value[:size] if isinstance(value, str) and value else None


def code(value):
    return value if isinstance(value, str) and re.fullmatch(r"[A-Z]{4}", value) else None


def airport(planned, fallback, airports):
    planned = planned if isinstance(planned, dict) else {}
    icao = code(planned.get("icao")) or code(fallback)
    if not icao:
        return None
    saved = airports.get(icao) or {}
    pos = coord(planned.get("lat"), planned.get("lon")) or coord(saved.get("lat"), saved.get("lon"))
    return dict(icao=icao, position=pos)


def map_points(points, *, limit, named=False):
    """Bound selected geometry and preserve invalid coordinates as breaks in the path."""
    if not isinstance(points, list):
        return []
    step = max(1, math.ceil((len(points) - 1) / (limit - 1)))
    result = []
    for index, point in enumerate(points):
        if len(result) >= limit:
            break
        pos = coord(*point[:2]) if isinstance(point, (list, tuple)) and len(point) >= 2 else None
        if pos is None:
            if result and result[-1] is not None:
                result.append(None)
            continue
        if index % step and index < len(points) - 1 and result and result[-1] is not None:
            continue
        if named:
            pos.append(text(point[2], 24) if len(point) > 2 else None)
        result.append(pos)
    return result


def generated_at(value):
    try:
        if (seconds := numeric(value, 1, 253402300799)) is not None:
            stamp = datetime.fromtimestamp(seconds, timezone.utc)
        else:
            stamp = datetime.fromisoformat(value)
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=timezone.utc)
        return stamp.astimezone(timezone.utc).isoformat()
    except (TypeError, ValueError, OverflowError, OSError):
        return None


# SkyVector's public fpl links use a cruise prefix followed by airports and route tokens.
# Preserve ICAO oceanic coordinates and step modifiers. Unknown syntax falls back to the airport pair.
OCEANIC = r"\d{2}(?:\d{2}){0,2}[NS]\d{3}(?:\d{2}){0,2}[EW]"
NAV_TOKEN = re.compile(rf"(?:[A-Z0-9]{{2,7}}|{OCEANIC})(?:/(?:[NM]\d{{3,4}}(?:[AF]\d{{3}})?|[AF]\d{{3}}))?")


def skyvector(dep, arr, route, speed, altitude, *, callsign=None, pilot=None, registration=None):
    if not code(dep) or not code(arr):
        return None
    tokens = (route or "").upper().split()
    while tokens and tokens[0] == dep:
        tokens.pop(0)
    while tokens and tokens[-1] == arr:
        tokens.pop()
    private_tokens = {name.upper() for name in (callsign, pilot, registration) if name}
    supported = (len(route or "") <= 1600 and
                 all(NAV_TOKEN.fullmatch(token) and token.split("/")[0] not in private_tokens for token in tokens))
    cruise = (f"N{round(speed):04d}" if speed else "")
    if altitude:
        cruise += f"{'F' if altitude >= 18000 else 'A'}{round(altitude / 100):03d}"
    imported = bool(route and supported)
    plan = [cruise, dep, *(tokens if imported else []), arr]
    return dict(url="https://skyvector.com/?fpl=" + quote(" ".join(filter(None, plan))), imported=imported)


def flight_context(con, context, pid, key):
    booking, report = saved_flight(con, pid, key)
    if not booking and not report:
        return None
    info = booking or json.loads(report["detail"] or "{}")
    ofp = info.get("ofp") or {}
    dispatch = info.get("dispatch") or {}
    mission = (booking or {}).get("mission") or {}
    row = con.execute("""SELECT name FROM pilots WHERE id=? AND (joined IS NULL OR joined<=?)""", (pid, key)).fetchone()
    dep = ((mission.get("origin") or {}).get("icao") if booking else report["dep"])
    arr = ((mission.get("destination") or {}).get("icao") if booking else report["planned_arr"] or report["arr"])
    airports = context["AIRPORTS"]
    departure = airport(ofp.get("origin"), dep, airports)
    destination = airport(ofp.get("destination"), arr, airports)
    alternate = airport(ofp.get("alternate"), None, airports)
    tracking = context["_communications_tracking"](pid, key) if booking else "archived"
    match = context["SESSIONS"].get(pid) or {}
    remote = match.get("remote") or {}
    status = (match.get("remote_status") or {}) if booking and remote.get("requested_at") == key else {}
    recorder = match.get("recorder")
    same_recorder = bool(booking and recorder and recorder.booking.get("requested_at") == key)
    track = (status.get("track") or (getattr(recorder, "track", None) if same_recorder else None)) if booking else info.get("track")
    if report and not track and isinstance(info.get("profile"), list):
        track = [point[1:3] if isinstance(point, list) else None for point in info["profile"]]
    active = False
    if booking:
        try:
            communications.destination(con, context["_communications_tracking"], pid, key)
            active = True
        except communications.Rejected:
            pass
    release_signed = releases.valid_signature(booking) if booking else bool(dispatch.get("signed"))
    saved = info.get("occ_flight") or {}
    callsign = (ofp.get("callsign") or (context["atc_callsign"](booking) if booking else
                saved.get("callsign") or ((info.get("online") or {}).get("callsign"))))
    registration = (booking.get("airframe") or booking.get("partner_reg") if booking else
                    report["airframe"] or report["registration"]) or ofp.get("registration")
    route = ofp.get("route") if isinstance(ofp.get("route"), str) else None
    speed = numeric(ofp.get("cruise_tas_kt"), 1, 9999)
    altitude = numeric(ofp.get("cruise_ft"), 1, 99900)
    aircraft = booking["aircraft"] if booking else report["aircraft"]
    flight = booking.get("flight_number") if booking else report["flight_number"]
    profile = info.get("profile")
    replay = []
    if report and isinstance(profile, list):
        step = max(1, math.ceil((len(profile) - 1) / 799))
        for point in profile[::step] + (profile[-1:] if len(profile) > 1 and (len(profile) - 1) % step else []):
            if not isinstance(point, list) or len(point) < 9 or coord(*point[1:3]) is None or numeric(point[0], 0, 2**40) is None:
                replay = []
                break
            replay.append([float(point[0]), *coord(*point[1:3]), *point[3:9]])
    return dict(pilot_id=pid, booking_at=key, pilot_name=row["name"] if row else None,
                flight_number=flight, callsign=callsign, aircraft=context["FLEET"].get(aircraft, {}).get("name") or aircraft,
                registration=registration, departure=departure, destination=destination, alternate=alternate,
                status=(status.get("phase_label") or "Booked") if active else (report["status"] if report else "Tracking completed"),
                active=active, historical=report is not None, native_tracking=tracking,
                preference=communications.effective(booking) if booking else saved.get("preference"),
                release_available=bool(dispatch), signed=release_signed,
                release_amended=bool(booking and booking.get("release_amended")),
                ofp_available=bool(ofp), route=route, generated=generated_at(ofp.get("generated")),
                speed=speed, altitude=altitude, cost_index=numeric(ofp.get("cost_index"), 0, 9999),
                block=numeric(ofp.get("est_block_min"), 1, 9999), enroute=numeric(ofp.get("est_enroute_min"), 1, 9999),
                planned=map_points(ofp.get("route_points"), limit=500, named=True),
                actual=map_points(track, limit=800), replay=replay,
                skyvector=skyvector(departure and departure["icao"], destination and destination["icao"],
                                   route, speed, altitude, pilot=pid, callsign=callsign, registration=registration))


def register(app, context):
    import auth

    bp = Blueprint("occ_flight_context", __name__, url_prefix="/api/staff/hoppie")

    @bp.before_request
    def authorize():
        # The main staff gate verifies the capability for the exact route.
        if session.get("pid") != auth.current_id() or not auth.current_id():
            return jsonify(error="Sign in to the website to view dispatch flight details."), 403

    @bp.after_request
    def private(response):
        response.headers["Cache-Control"] = "private, no-store"
        return response

    @bp.errorhandler(ValueError)
    def invalid_selection(_):
        return jsonify(error="Select a valid flight booking."), 400

    @bp.get("/flight-context")
    def view_context():
        pid, key = booking_ref()
        with closing(context["db"]()) as con, con:
            con.execute("BEGIN")
            flight = flight_context(con, context, pid, key)
        if not flight:
            return jsonify(error="No flight plan available. This booking has no current release or matching PIREP."), 404
        return jsonify(flight)

    @bp.get("/flight-release")
    def view_release():
        pid, key = booking_ref()
        with closing(context["db"]()) as con, con:
            con.execute("BEGIN")
            booking, report = saved_flight(con, pid, key)
        detail = json.loads(report["detail"] or "{}") if report else None
        if not (booking or detail or {}).get("dispatch"):
            return jsonify(error="No dispatch release is available for this booking."), 404
        result = context["release_document"](booking, pid) if booking else context["archived_release"](detail)
        # The SimBrief request ID offers external access to the imported plan and is unnecessary in this view.
        result.pop("simbrief_request_id", None)
        result.pop("signed_snapshot", None)
        result.pop("revision", None)
        result.pop("ofp_id", None)
        briefing = (result.get("paper") or {}).get("briefing")
        if isinstance(briefing, dict):
            briefing.pop("request_id", None)
        if not auth.is_staff():
            result.pop("fuel_order", None)
        return jsonify(result)

    app.register_blueprint(bp)
