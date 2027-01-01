"""Staff-selected unscheduled itineraries planned with PAC's bounded ferry search."""
from functools import lru_cache
import math

from flask import current_app
from itsdangerous import BadData, URLSafeTimedSerializer

import acmi_fleet
import aircraft_turnaround
import conflict_zones
import economics
import ferry_routes
import fuel_pricing
import heavy_check
import system_flights
import technical_stops
import va
import aircraft_performance
import otto_navigation
import soc_positioning_numbers

MODE = "positioning"
PREFIX = "positioning:"
TURN_SECONDS = 3600


def serializer():
    return URLSafeTimedSerializer(current_app.secret_key, salt="otto-positioning-itinerary-v1")


def frame_for(con, registration, context, now, *, held=False, departure=None, planning=False):
    from shop import _reposition_mission

    reg = str(registration or "").strip().upper()
    frame = con.execute("SELECT * FROM airframes WHERE reg=?", (reg,)).fetchone()
    if not frame or not frame["asset_id"] or frame["status"] not in ({"Available", "Booked"} if held else {"Available"}):
        raise ValueError("Choose an available company aircraft.")
    frame = dict(frame)
    fleet = context["schedule_fleet"]() if "schedule_fleet" in context else context["FLEET"]
    profile = positioning_profile(frame, fleet)
    if acmi_fleet.committed(con, frame["asset_id"]) or (not held and va.airframe_has_booking(con, reg)):
        raise ValueError("The aircraft has a protected assignment or competing commitment.")
    ferry_offer = _reposition_mission(con, frame, now)
    if held and ferry_offer:
        raise ValueError("A ferry offer is holding this committed aircraft. Reconcile it before departure.")
    maintenance = context.get("mx")
    if maintenance:
        reasons = maintenance.restrictions(con, frame, now, legacy_limits=("A", "C"))
        if reasons:
            raise ValueError("The aircraft has a maintenance restriction. " + reasons[0])
    elif (va.blocking_airframe_writeup(con, frame["asset_id"], now)
          or (frame["hours_since_check"] or 0) >= va.A_CHECK_HOURS
          or (frame["hours_since_heavy"] or 0) >= heavy_check.HEAVY_CHECK_HOURS
          or con.execute("SELECT 1 FROM aog_cases WHERE reg=? AND status IN ('awaiting_parts','repairing')", (reg,)).fetchone()):
        raise ValueError("The aircraft has a protected assignment or maintenance restriction.")
    if not planning and (problem := aircraft_turnaround.problem(con, frame["asset_id"], reg, max(now, departure or now))):
        raise ValueError(problem)
    return frame, profile, ferry_offer


def positioning_profile(frame, fleet):
    profile = fleet.get(frame["type"])
    if not profile or profile.get("retired") or frame["ownership"] == "wet_lease":
        raise ValueError("This aircraft is ineligible for company positioning.")
    performance_fields = ("min_rwy_ft", "cruise_ktas", "fuel_burn_pph", "mtow_lbs", "usable_fuel_lbs")
    for field in performance_fields:
        value = profile.get(field)
        if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
            raise ValueError("The fleet type lacks verified positioning performance or fuel data.")
    return profile


def airport(context, code, profile):
    raw = context["AIRPORTS"].get(str(code or "").strip().upper())
    station = context["airport_obj"](raw["icao"]) if raw else None
    if not station or not all(type(station.get(key)) in (int, float) and math.isfinite(station[key]) for key in ("lat", "lon")):
        raise ValueError("Choose a known airport with valid coordinates.")
    if (station.get("rwy_ft") or 0) < profile["min_rwy_ft"]:
        raise ValueError(f"{station['icao']} has no known runway long enough for this aircraft.")
    return station


def mission(origin, destination, code, identity, *, commercial=False):
    return dict(id=identity, title="Unscheduled Cargo" if commercial else "Otto aircraft positioning",
                category="Scheduled" if commercial else "Ferry", origin=origin, destination=destination,
                aircraft=[code], payload_lbs=0, cargo="Cargo Transfer" if commercial else "Empty positioning")


def project_airframe(con, frame, destination, flight_min, arrival, context):
    maintenance = context.get("mx")
    if maintenance:
        return va.projected_airframe(frame, destination, flight_min, arrival, expanded=maintenance.enabled(con))
    return {**frame, **va.movement_projection(frame, destination, flight_min, arrival)}


def check_maintenance(con, frame, destination, block, context, now):
    mission = {"destination": destination, "target_block_min": block}
    maintenance = context.get("maintenance_planning")
    if maintenance:
        problem = maintenance.dispatch_problem(con, frame, mission, context, context["settings"](), now)
    else:
        problem = heavy_check.dispatch_problem(frame, mission, context["FLEET"], context["airport_obj"],
                                               context["gc_distance_nm"])
    if problem:
        raise ValueError(problem)


def route_distance(context, origin, destination):
    return context["gc_distance_nm"](origin["lat"], origin["lon"], destination["lat"], destination["lon"])


def plan_route(con, body, context, now, actor, departure, *, loading_mode="positioning", payload=0, cargo_versions=()):
    frame, profile, ferry_offer = frame_for(con, body.get("registration"), context, now, departure=departure)
    if body.get("origin") and body["origin"] != frame["location"]:
        raise ValueError("The aircraft moved to another station. Refresh aircraft availability and choose its current origin.")
    rules = context["settings"]()
    origin = airport(context, frame["location"], profile)
    destination = airport(context, body.get("destination"), profile)
    if origin["icao"] == destination["icao"]:
        raise ValueError("The aircraft is already at the destination.")
    if any(conflict_zones.restricted_airport(a["icao"], rules, at=departure or now, con=con) for a in (origin, destination)):
        raise ValueError("A restricted airspace policy blocks one of these airports.")
    if context["AIRPORTS"][origin["icao"]].get("fuel_available") is False:
        raise ValueError("The departure airport has no available refueling service.")

    code = frame["type"]
    terms = context["fleet_operating_terms"](con, code, profile, dict(frame))
    pricing = fuel_pricing.context(rules, context["AIRPORTS"], context["db"])
    stop_policy = rules["technical_stop_policy"]
    max_legs = rules.get("auto_ferry_max_legs", ferry_routes.DEFAULT_LEGS)

    def distance(a, b):
        return route_distance(context, a, b)

    @lru_cache(maxsize=None)
    def price(icao):
        return pricing.at(icao)

    def candidate(a, b, *, check_estimated_fit=True):
        nm = distance(a, b)
        alternate = context["scheduled_alternate_nm"](b["icao"], b["lat"], b["lon"], profile["min_rwy_ft"])
        fuel = context["planning_fuel"](profile, nm, alternate)
        room = None
        if check_estimated_fit:
            if fuel["block"] > profile["usable_fuel_lbs"] or fuel["est_block_min"] <= 25:
                return None
            leg = mission(a, b, code, "OTTO", commercial=loading_mode == "commercial")
            try:
                room = context["transfer_room"](leg, code, dict(block_fuel_lbs=fuel["block"], taxi_fuel_lbs=fuel["taxi"],
                    trip_fuel_lbs=fuel["trip"]), pilot_id="", require_empty_fit=True, con=con)
            except ValueError:
                return None
            if payload > room:
                return None
        estimate = system_flights.estimate_reposition(code, profile, nm, rules, fuel=price(a["icao"]),
                                                       ownership=frame["ownership"], terms=terms)
        estimate.update(block_min=fuel["est_block_min"], flight_min=fuel["est_block_min"] - 25)
        return dict(origin=a["icao"], destination=b["icao"], estimate=estimate,
                    room_lbs=room, block_fuel_lbs=fuel["block"])

    catalogue = conflict_zones.revisions(con) if conflict_zones.enabled(rules) else ()
    restricted_zones = conflict_zones.zones(rules, at=departure or now, con=con) if catalogue else ()
    airport_index = conflict_zones.index_for(restricted_zones)

    def screen(a, b):
        zone = conflict_zones.assess(a, b, None, rules, context["RESOURCE_DATA"], stop_at_restriction=True,
                                     at=departure or now, catalogue=catalogue)
        if zone and zone["level"] == "restricted":
            return None
        return zone["zones"] if zone else []

    def project(state, target, leg):
        try:
            check_maintenance(con, state, target, leg["estimate"]["block_min"], context, now)
        except ValueError:
            return None
        return project_airframe(con, state, target["icao"], leg["estimate"]["flight_min"], now, context)

    preferred = otto_navigation.lookup(con,context,mission(origin,destination,code,"OTTO"),code) if body.get("planning_method")=="preferred" else None
    direct = candidate(origin, destination)
    risk = otto_navigation.assessment(context, mission(origin,destination,code,"OTTO"), preferred, at=departure or now,
                                      con=con) if preferred else None
    preferred_clear = bool(preferred and (not risk or risk["level"]!="restricted"))
    if direct and project(frame, destination, direct) is not None and (
        body.get("planning_method") == "simbrief" or preferred_clear or screen(origin, destination) is not None
    ):
        legs = [direct]
    else:
        legs, limited = None, False
        if max_legs > 1:
            feasible = (a for a in context["AIRPORTS"].values() if (a.get("rwy_ft") or 0) >= profile["min_rwy_ft"]
                        and a.get("fuel_available") is not False
                        and not any(z["level"] == "restricted" for z in
                                    conflict_zones.airport_matches(a, restricted_zones, airport_index)))

            @lru_cache(maxsize=None)
            def minimum_cost(nm):
                return system_flights.estimate_reposition(code, profile, nm, rules, fuel={"price": pricing.minimum()},
                                                           ownership=frame["ownership"], terms=terms)["cost"]

            if not ferry_routes.SEARCH_SLOTS.acquire(blocking=False):
                raise ValueError("Positioning route planning is busy. Try again in a moment.")
            try:
                legs = ferry_routes.find(origin, destination, feasible, aircraft_performance.estimated_distance_bound(code, profile),
                                         max_legs, distance, candidate, project, frame, minimum_cost,
                                         screen if conflict_zones.enabled(rules) else None, policy=stop_policy)
            except ferry_routes.SearchLimit:
                limited = True
            finally:
                ferry_routes.SEARCH_SLOTS.release()
        if not legs and body.get("planning_method") == "simbrief" and not direct:
            # When PAC cannot estimate a workable itinerary, staff can still obtain a direct OFP.
            # Only a validated OFP can supply the alternate route, fuel and weights for a release.
            draft = candidate(origin, destination, check_estimated_fit=False)
            if project(frame, destination, draft) is not None:
                legs = [draft]
        if not legs:
            if limited:
                raise ValueError("No eligible itinerary was found within PAC's ferry search limits.")
            raise ValueError("No eligible itinerary fits the payload, fuel, weight, airspace and maintenance limits.")

    stops = [leg["destination"] for leg in legs[:-1]]
    with con:
        con.execute("BEGIN IMMEDIATE")
        fresh,_,fresh_offer = frame_for(con,frame["reg"],context,now)
        if fresh_offer != ferry_offer or (fresh["asset_id"],fresh["location"],fresh["type"]) != (frame["asset_id"],frame["location"],frame["type"]):
            raise ValueError("Aircraft assignment changed during positioning planning.")
        root,numbers = soc_positioning_numbers.reserve(con,context,actor,frame["asset_id"],
                                         [(leg["origin"],leg["destination"]) for leg in legs],now)
    start = departure if departure is not None else now
    sectors = []
    for index, leg in enumerate(legs):
        block = leg["estimate"]["block_min"]
        sectors.append(dict(origin=leg["origin"], destination=leg["destination"],
                            flight_number=f"PAC{numbers[index]}", filing_number=str(numbers[index]),
                            planned_out=start, planned_in=start + block * 60, block_min=block,
                            room_lbs=leg["room_lbs"], requires_ofp=leg["room_lbs"] is None,
                            block_fuel_lbs=leg["block_fuel_lbs"] if leg["room_lbs"] is not None else None,
                            range_advisory=aircraft_performance.range_advisory(profile, leg["estimate"]["distance_nm"])))
        start += block * 60 + TURN_SECONDS
    route = dict(id=root, actor=actor, asset_id=frame["asset_id"], registration=frame["reg"], aircraft=code,
                 origin=origin["icao"], destination=destination["icao"], departure=departure, sectors=sectors,
                 loading_mode=loading_mode, cargo_versions=list(cargo_versions), payload_lbs=payload,
                 stop_policy=technical_stops.snapshot(stop_policy, stops, context["AIRPORTS"]))
    if ferry_offer:
        route["ferry_offer"] = ferry_offer
    token = serializer().dumps(route)
    for sector, leg in zip(sectors, legs):
        estimate = leg["estimate"]
        sector["preferred"] = preferred_choices(con,context,sector["origin"],sector["destination"],code, at=sector["planned_out"])
        sector["finance"] = economics.expense_view(
            {**estimate, "total_cost": estimate["cost"], "revenue": 0 if loading_mode == "positioning" else None},
            sector["block_min"], incomplete=sector["requires_ofp"])
    route["block_min"] = sum(sector["block_min"] for sector in sectors)
    route["finance"] = economics.combined_expense_view([sector["finance"] for sector in sectors], route["block_min"])
    return dict(route=route, token=token)


def preferred_choices(con, context, origin, destination, code, *, at=None):
    a,b = context["AIRPORTS"][origin],context["AIRPORTS"][destination]
    sector = mission(a,b,code,"OTTO")
    default = otto_navigation.lookup(con,context,sector,code)
    rows = con.execute("""SELECT id FROM otto_preferred_route WHERE origin=? AND destination=? AND status='active'
        AND (json_array_length(types)=0 OR ? IN (SELECT value FROM json_each(types)))
        ORDER BY is_default DESC,updated DESC,id LIMIT 12""",(origin,destination,code))
    choices = []
    for row in rows:
        nav = otto_navigation.lookup(con,context,sector,code,row["id"])
        if nav:
            risk = otto_navigation.assessment(context, sector, nav, at=at, con=con)
            choices.append(dict(id=row["id"],name=nav["name"],distance_nm=nav["distance_nm"],
                cycle=nav["navigation_cycle"],reference=nav["reference"],default=bool(default and default["identity"]==row["id"]),
                assessment=risk,route={key:nav[key] for key in ("points","distance_nm")}))
    return choices


def route_for(con, token, actor, context, now):
    try:
        if not isinstance(token, str) or len(token) > 12_000:
            raise ValueError()
        route = serializer().loads(token, max_age=7200)
        if route["actor"] != actor:
            raise ValueError()
    except (BadData, KeyError, ValueError) as exc:
        raise ValueError("The positioning itinerary expired or belongs to another session. Plan it again.") from exc
    if all(sector["flight_number"].startswith("PAC") for sector in route["sectors"]):
        soc_positioning_numbers.validate(con,route,now)
    frame, profile, ferry_offer = frame_for(con, route["registration"], context, now, departure=route["departure"])
    if (route["asset_id"], route["origin"], route["aircraft"]) != (frame["asset_id"], frame["location"], frame["type"]):
        raise ValueError("The aircraft identity, location or type changed. Plan the itinerary again.")
    if route.get("ferry_offer") != ferry_offer:
        raise ValueError("The aircraft's ferry offer changed. Plan the itinerary again.")
    if route["departure"] is not None and route["departure"] < now:
        raise ValueError("Choose a future UTC departure and plan the itinerary again.")
    rules = context["settings"]()
    stops = [sector["destination"] for sector in route["sectors"][:-1]]
    if (len(route["sectors"]) > rules.get("auto_ferry_max_legs", ferry_routes.DEFAULT_LEGS)
        or technical_stops.snapshot(rules["technical_stop_policy"], stops, context["AIRPORTS"]) != route["stop_policy"]
        or any(context["AIRPORTS"][code].get("fuel_available") is False for code in [route["origin"], *stops])):
        raise ValueError("The stop policy or fuel availability changed. Plan the itinerary again.")
    return route, frame, profile, rules


def airport_refs(records):
    return [{key: row.get(key) for key in ("icao", "iata", "name", "city")} for row in records]


def airport_search(airports, query):
    query = query.strip().upper()[:80]
    if len(query) < 2:
        return []
    ranked = []
    words = query.split()
    for a in airports.values():
        iata = (a.get("iata") or "").upper()
        if query == a["icao"]:
            rank = 0
        elif query == iata:
            rank = 1
        elif query in a["icao"] or query in iata:
            rank = 2
        elif all(term in f"{a.get('name') or ''} {a.get('city') or ''}".upper() for term in words):
            rank = 3
        else:
            continue
        name = (a.get("name") or "").upper()
        city = (a.get("city") or "").upper()
        order = 0 if query in (name, city) else 1 if name.startswith(words[0]) else 2
        ranked.append((rank, order, a["icao"], a))
    return airport_refs(row for _, _, _, row in sorted(ranked)[:15])
