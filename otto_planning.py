"""Validate staff-supplied OFPs and seal their operational inputs until commitment."""

import json
import re
from xml.etree import ElementTree

from flask import current_app
from itsdangerous import BadData, URLSafeTimedSerializer

from aircraft_performance import fuel_problem, inconsistent_weights, number, ofp_weight_problem
from otto_load import ofp_payload_limit, payload_limit

MAX_DOCUMENT = 2_000_000
MAX_FIXES = 600
TOKEN_AGE = 2 * 3600
PLAN_AGE = 24 * 3600


class AirspaceError(ValueError):
    def __init__(self, assessment, confirmation=None):
        super().__init__(assessment["text"])
        self.assessment = assessment
        self.confirmation = confirmation


def seal():
    return URLSafeTimedSerializer(current_app.secret_key, salt="otto-reviewed-ofp-v1")


def bound_plan(token, inputs):
    try:
        if not isinstance(token, str) or len(token) > 80_000:
            raise ValueError()
        payload = seal().loads(token, max_age=TOKEN_AGE)
        if payload["inputs"] == inputs:
            return payload["plan"]
    except (BadData, TypeError, ValueError, KeyError):
        pass
    raise ValueError("The OFP review expired or the flight inputs changed. Import and validate the plan again.")


def load_document(context, body, actor):
    if body.get("raw"):
        raw = body["raw"]
        if not isinstance(raw, str) or len(raw.encode("utf-8")) > MAX_DOCUMENT or "<!DOCTYPE" in raw.upper():
            raise ValueError("Import a SimBrief JSON or XML document under 2 MB without a document type.")
        raw = raw.strip()
        try:
            doc = json.loads(raw) if raw.startswith("{") else context["xml_to_obj"](ElementTree.fromstring(raw))
        except (ValueError, ElementTree.ParseError) as exc:
            raise ValueError("The SimBrief JSON or XML document could not be read.") from exc
        return doc, "Uploaded SimBrief OFP"
    if body.get("ofp_id"):
        identity = body["ofp_id"]
        try:
            return context["fetch_simbrief_ofp_id"](identity), "SimBrief plan ID"
        except ElementTree.ParseError as exc:
            raise ValueError("SimBrief returned an unreadable OFP. Generate it again or import the document.") from exc
    return context["fetch_simbrief"](context["simbrief_settings"](actor)), "Dispatcher’s SimBrief account"


def route_points(doc, mission, airborne, context):
    nav = doc.get("navlog") or {}
    fixes = nav.get("fix") if isinstance(nav, dict) else nav
    if isinstance(fixes, dict):
        fixes = [fixes]
    if not isinstance(fixes, list) or not 1 <= len(fixes) <= MAX_FIXES:
        raise ValueError("The OFP needs a complete SimBrief navigation log with up to 600 fixes.")
    dep, arr = mission["origin"], mission["destination"]
    points = [[dep["lat"], dep["lon"], dep["icao"], 0]]
    for fix in fixes:
        if not isinstance(fix, dict):
            raise ValueError("The OFP contains an invalid navigation fix.")
        lat, lon = number(fix.get("pos_lat")), number(fix.get("pos_long"))
        if lat is None or lon is None or not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise ValueError("The OFP contains a route fix without valid coordinates.")
        name = str(fix.get("ident") or "").upper()
        if not re.fullmatch(r"[A-Z0-9./_-]{1,24}", name):
            raise ValueError("The OFP contains a fix without a valid identifier.")
        endpoint = dep if name == dep["icao"] else arr if name == arr["icao"] else None
        if endpoint and context["gc_distance_nm"](lat, lon, endpoint["lat"], endpoint["lon"]) < 5:
            continue
        points.append([lat, lon, name, number(fix.get("time_total"))])
    points.append([arr["lat"], arr["lon"], arr["icao"], airborne])
    distance = 0
    for i, point in enumerate(points):
        if i:
            distance += context["gc_distance_nm"](*points[i-1][:2], *point[:2])
        point.append(round(distance, 2))
    if distance <= 0:
        raise ValueError("The OFP navigation log has no usable flight path.")
    times = [point[3] for point in points]
    if any(t is None for t in times) or any(b <= a for a, b in zip(times, times[1:])):
        for point in points:
            point[3] = None
    return points, distance


def check_timing(generated, scheduled, departure, now):
    if not generated or not now - PLAN_AGE < generated <= now + 300:
        raise ValueError("The OFP generation time is missing or stale. Generate a fresh plan.")
    if not scheduled or abs(scheduled - (departure or now)) > (30 * 60 if departure else 2 * 3600):
        raise ValueError("The OFP departure time does not match the selected UTC departure.")


def normalize(doc, provenance, mission, frame, profile, payload, departure, now, context, number_on_release, *, selected=()):
    try:
        if "OFP" in doc:
            doc = doc["OFP"]
        # The shared importer uses the XML-style navlog wrapper.
        if isinstance(doc.get("navlog"), list):
            doc = dict(doc, navlog={"fix": doc["navlog"]})
        ofp = context["parse_ofp"](doc)
    except ValueError:
        raise
    except (AttributeError, KeyError, OverflowError, TypeError) as exc:
        raise ValueError("The SimBrief document is missing required flight plan information.") from exc
    code = frame["type"]
    fitted = dict(mission, payload_lbs=payload)
    fitted.pop("volume_cap", None)
    errors, _ = context["validate_ofp"](ofp, fitted, code)
    if not ofp["aircraft_icao"]:
        raise ValueError("The OFP does not identify the selected aircraft type.")
    clean = lambda value: re.sub(r"[^A-Z0-9]", "", str(value or "").upper())
    if not ofp["registration"] or clean(ofp["registration"]) != clean(frame["reg"]):
        raise ValueError("The OFP registration differs from the selected aircraft. Regenerate for this tail.")
    filed_num = re.search(r"(\d+)$", str(ofp["flight_number"]))
    expected = re.search(r"(\d+)$", number_on_release)
    if not filed_num or not expected or int(filed_num[1]) != int(expected[1]):
        raise ValueError("The SimBrief flight number differs from the selected departure.")
    expected_airline = context["filing_icao"]()
    if clean(ofp["airline"]) != clean(expected_airline):
        raise ValueError("Plan using PAC’s configured SimBrief filing identity.")
    imported, tolerance = context["ofp_payload_precision"](ofp)
    matched = imported is not None and abs(imported - payload) <= (tolerance + 1e-8 if payload else 0)
    if errors:
        if (selected and (ofp.get("origin") or {}).get("icao") == mission["origin"]["icao"]
                and (ofp.get("destination") or {}).get("icao") == mission["destination"]["icao"]
                and ofp["aircraft_icao"] in (profile["icao"], profile["simbrief_type"])
                and matched):
            ofp_payload_limit(ofp, code, profile, selected)
        raise ValueError(errors[0])
    if not matched or abs(ofp["cargo_lbs"] - payload) > (tolerance + .5 if payload else 0):
        if imported is not None and imported + tolerance < payload:
            # The OFP describes an exact load, so a smaller filed payload needs
            # a new OFP even if the aircraft could lift the selected AWBs.
            room = ofp["payload_lbs"]
            payload_limit(selected, room, f"The imported OFP specifies only {room:,} lb of cargo. Regenerate it for the selected AWBs.",
                          ofp_payload=True)
        raise ValueError("The OFP cargo and payload must match the selected load. Regenerate the plan.")
    generated, scheduled = number(ofp["generated"]), number(ofp["departure_time_utc"])
    check_timing(generated, scheduled, departure, now)
    fuel, times = doc.get("fuel") or {}, doc.get("times") or {}
    block, airborne = number(times.get("est_block")), number(times.get("est_time_enroute"))
    if not block or not airborne or not 0 < airborne <= block <= 24*3600:
        raise ValueError("The OFP block and airborne durations are missing or invalid.")
    taxi_out, taxi_in = number(times.get("taxi_out")), number(times.get("taxi_in"))
    taxi = block - airborne
    if taxi_out is None:
        taxi_out = taxi - taxi_in if taxi_in is not None else min(15*60, taxi)
    if taxi_in is None:
        taxi_in = taxi - taxi_out
    if not 0 <= taxi_out <= taxi or not 0 <= taxi_in <= taxi or abs(taxi_out+taxi_in-taxi) > 60:
        raise ValueError("The OFP taxi and block timings are inconsistent.")
    ramp, trip, taxi_fuel, reserve = (ofp[key] for key in
        ("block_fuel_lbs", "trip_fuel_lbs", "taxi_fuel_lbs", "reserve_fuel_lbs"))
    if number(fuel.get("taxi")) is None:
        raise ValueError("The OFP is missing planned taxi fuel.")
    if problem := fuel_problem(profile, ramp, trip, taxi_fuel, reserve, tolerance=2):
        raise ValueError(problem)
    check_weights(ofp, code, profile, payload)

    zfw, tow, ldw = (ofp[key] for key in ("zfw_lbs", "tow_lbs", "ldw_lbs"))
    if inconsistent_weights(zfw, tow, ldw, ramp, taxi_fuel, trip):
        raise ValueError("The OFP zero-fuel, takeoff and landing weights disagree with its fuel plan.")
    points, route_distance = route_points(doc, mission, airborne, context)
    distance = ofp["distance_nm"]
    if not distance or not .80 * route_distance <= distance <= 1.25 * route_distance:
        raise ValueError("The OFP route distance and navigation log disagree.")
    identity = str(ofp["request_id"] or generated)[:100]
    route = str(ofp["route"] or " ".join(point[2] for point in points))[:4000]
    raw = doc.get("OFP",doc)
    general = raw.get("general",{})
    metadata = {"cycle":general.get("airac") or raw.get("params",{}).get("airac"),
                "departure_runway":(ofp["origin"] or {}).get("runway"),
                "arrival_runway":(ofp["destination"] or {}).get("runway"),
                "sid":general.get("sid_ident"),"star":general.get("star_ident")}
    reference = {key:value for key,value in metadata.items()
                 if isinstance(value,str) and re.fullmatch(r"[A-Za-z0-9./-]{1,24}",value)}
    return dict(method="simbrief", identity=identity, provenance=provenance, generated=generated,
                preferred_reference=reference,
                scheduled_departure=scheduled, route=route, points=points, distance_nm=distance,
                block_seconds=block, airborne_seconds=airborne, taxi_out=taxi_out, taxi_in=taxi_in,
                aircraft=ofp["aircraft_icao"], profile=ofp["airframe_id"], registration=frame["reg"],
                payload_lbs=payload, zfw_lbs=zfw, tow_lbs=tow, ldw_lbs=ldw,
                max_zfw_lbs=ofp["max_zfw_lbs"], max_tow_lbs=ofp["max_tow_lbs"], max_ldw_lbs=ofp["max_ldw_lbs"],
                fuel=dict(block=ramp, trip=trip, taxi=taxi_fuel, reserve=reserve,
                          est_block_min=block/60, est_enroute_min=airborne/60))


def check_weights(ofp, code, profile, payload):
    if problem := ofp_weight_problem(ofp, code, profile, payload=payload):
        raise ValueError(problem)


def generation_params(context, profile, number, frame, mission, payload, departure, actor):
    from datetime import datetime, timezone

    when = datetime.fromtimestamp(departure, timezone.utc)
    identity = context["filing_icao"]()
    flight = re.search(r"(\d+)$", number)[1]
    prefs = context["simbrief_settings"](actor)
    airframes = prefs.get("simbrief_airframes") or {}
    own = airframes.get(frame["type"])
    if isinstance(own, dict):
        own = own.get("MSFS") or own.get("X-Plane")
    aircraft_type = own if isinstance(own, str) and context["AIRFRAME_ID_RE"].fullmatch(own) else (
        profile.get("simbrief_airframe") or profile["simbrief_type"])
    params = dict(airline=identity, fltnum=flight, callsign=identity+flight, orig=mission["origin"]["icao"],
                dest=mission["destination"]["icao"], type=aircraft_type, reg=frame["reg"], units="LBS",
                pax="0", cargo=f"{payload/1000:.3f}", date=when.strftime("%d%b%y").upper(),
                deph=when.strftime("%H"), depm=when.strftime("%M"), navlog="1")
    plan = context["plan_estimate"](mission, frame["type"])
    if plan.get("alternate"):
        params["altn"] = plan["alternate"]["icao"]
    return params
