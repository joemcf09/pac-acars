"""Equipment and tail checks for Otto's ordinary scheduled releases."""

from functools import cache
import math

import acmi_fleet
import schedule_calendar
import schedule_operations
import va


def division_group(division):
    return "PAC Mainline" if division == "PAC Heavy" else division


def with_equipment_rules(mission, leg, routes, *, advanced=False):
    """Separate published equipment preferences from linked route and division restrictions."""
    source = routes.get(leg["route"], {})
    gravel = mission.get("gravel_kit") or source.get("gravel_kit")
    required = (source["aircraft"] if source else mission["aircraft"]) if gravel or source.get("types_only") else None
    divisions = {division_group(division) for division in leg.get("divisions", [])}
    if advanced:
        allowed = {division_group(division) for division in schedule_operations.DIVISIONS}
        divisions = sorted(allowed & divisions if divisions else allowed)
    else:
        divisions = sorted(divisions) if divisions else None
    return dict(mission, types_only=required is not None, required_aircraft=required,
                aircraft_divisions=divisions, gravel_kit=bool(gravel))


def estimator(context):
    @cache
    def estimate(code, dep, arr):
        profile = context["FLEET"][code]
        origin, destination = context["airport_obj"](dep), context["airport_obj"](arr)
        if not all(airport and all(type(airport.get(key)) in (int, float) and math.isfinite(airport[key])
                                   for key in ("lat", "lon")) for airport in (origin, destination)):
            raise ValueError("The route requires two airports with valid coordinates in the PAC catalogue.")
        nm = context["gc_distance_nm"](origin["lat"], origin["lon"], destination["lat"], destination["lon"])
        alternate = context["scheduled_alternate_nm"](arr, destination["lat"], destination["lon"], profile.get("min_rwy_ft") or 6000)
        fuel = context["planning_fuel"](profile, nm, alternate)
        return origin, destination, nm, fuel

    return estimate


def type_problem(mission, code, context, estimate):
    profile = context["FLEET"].get(code)
    if not profile or profile.get("retired"):
        return "This aircraft type is retired or missing from the fleet."
    required = mission.get("required_aircraft")
    if required is None and (mission.get("types_only") or mission.get("gravel_kit")):
        required = mission["aircraft"]
    if required is not None and code not in required:
        return "This route requires its designated gravel-kit aircraft." if mission.get("gravel_kit") else "This route requires its designated equipment."
    divisions = mission.get("aircraft_divisions")
    if divisions is not None and division_group(context["fleet_division"](code)) not in divisions:
        return "This service restricts aircraft to the published fleet divisions."
    if not profile.get("range_nm") or not profile.get("min_rwy_ft") or not profile.get("usable_fuel_lbs"):
        return "The aircraft type needs verified range, runway and fuel capacity data."
    try:
        origin, destination, nm, fuel = estimate(code, mission["origin"]["icao"], mission["destination"]["icao"])
    except ValueError as exc:
        return str(exc)
    if nm > profile["range_nm"]:
        return "This route exceeds the fleet planning range for the selected aircraft."
    if fuel["taxi"] + fuel["final_reserve"] >= profile["usable_fuel_lbs"]:
        return "The aircraft's tank capacity cannot cover taxi and required reserve fuel."
    if not mission.get("gravel_kit"):
        for airport in (origin, destination):
            runway = airport.get("rwy_ft")
            if not runway or not schedule_calendar.runways_fit((runway,), profile):
                return f"{airport['icao']} has no verified runway long enough for this aircraft."
    return None


def commitment_problem(con, frame, now):
    if va.airframe_has_booking(con, frame["reg"]):
        return "The aircraft is reserved by a pilot or an existing Otto flight."
    if acmi_fleet.committed(con, frame["asset_id"]):
        return "An ACMI assignment protects this aircraft."
    if (va.blocking_airframe_writeup(con, frame["asset_id"], now)
        or (frame["hours_since_check"] or 0) >= va.A_CHECK_HOURS
        or con.execute("SELECT 1 FROM aog_cases WHERE reg=? AND status IN ('awaiting_parts','repairing')",
                       (frame["reg"],)).fetchone()):
        return "A maintenance restriction prevents dispatching this aircraft."
    return None


def operating_problem(frame, mission, context, rules, estimate):
    code = frame["type"]
    problem = type_problem(mission, code, context, estimate)
    if problem:
        return problem
    _, _, _, fuel = estimate(code, mission["origin"]["icao"], mission["destination"]["icao"])
    return va.booking_airframe_problem(frame, dict(mission, target_block_min=fuel["est_block_min"]), code, frame["reg"], rules)
