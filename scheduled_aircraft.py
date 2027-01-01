"""Shared equipment and tail checks for ordinary scheduled operations."""

from functools import cache
import math

import acmi_fleet
import aircraft_turnaround
import maintenance as mx
import schedule_calendar
import va


def with_equipment_rules(mission, leg, routes, policy, *, advanced=False, separate_divisions=False):
    """Separate published equipment intentions from mandatory route and division restrictions."""
    flexible = policy == "flexible"
    route = leg.get("route")
    source = routes.get(route, {})
    gravel = mission.get("gravel_kit") or source.get("gravel_kit")
    required = source["aircraft"] if source and (gravel or source.get("types_only")) else None
    if not flexible or route and not source:
        required = [code for code in mission["aircraft"] if required is None or code in required]
    group = str if separate_divisions else schedule_calendar.division_group
    divisions = {group(division) for division in leg.get("divisions", [])}
    if advanced:
        allowed = schedule_calendar.ADVANCED_DIVISIONS
        divisions = sorted(allowed & divisions if divisions else allowed)
    else:
        divisions = sorted(divisions) if divisions else None
    preferred = leg["types"] or ([] if flexible else mission["aircraft"])
    return dict(mission, aircraft_assignment=policy, types_only=True, required_aircraft=required,
                preferred_aircraft=preferred, aircraft_divisions=divisions, separate_aircraft_divisions=separate_divisions,
                gravel_kit=bool(gravel))


def eligible_types(mission, fleet, context, estimate):
    preferred = mission["preferred_aircraft"]
    required = mission["required_aircraft"]
    candidates = fleet if required is None else required
    return sorted((code for code in candidates if not type_problem(mission, code, context, estimate, fleet=fleet)),
                  key=lambda code: (code not in preferred, code))


def estimator(context, fleet=None):
    fleet = context["FLEET"] if fleet is None else fleet

    @cache
    def sector(dep, arr):
        origin, destination = context["airport_obj"](dep), context["airport_obj"](arr)
        if not all(airport and all(type(airport.get(key)) in (int, float) and math.isfinite(airport[key])
                                   for key in ("lat", "lon")) for airport in (origin, destination)):
            raise ValueError("The route requires two airports with valid coordinates in the PAC catalogue.")
        nm = context["gc_distance_nm"](origin["lat"], origin["lon"], destination["lat"], destination["lon"])
        return origin, destination, nm

    @cache
    def estimate(code, dep, arr):
        origin, destination, nm = sector(dep, arr)
        # Eligibility uses nominal block time, taxi and final reserve. Release planning chooses the alternate.
        return origin, destination, nm, context["planning_fuel"](fleet[code], nm, 0)

    return estimate


def type_problem(mission, code, context, estimate, *, fleet=None):
    profile = (context["FLEET"] if fleet is None else fleet).get(code)
    if not profile or profile.get("retired"):
        return "This aircraft type is retired or missing from the fleet."
    required = mission.get("required_aircraft")
    if "required_aircraft" not in mission and (mission.get("types_only") or mission.get("gravel_kit")):
        required = mission["aircraft"]
    if required is not None and code not in required:
        return "This route requires its designated gravel-kit aircraft." if mission.get("gravel_kit") else "This route requires its designated equipment."
    divisions = mission.get("aircraft_divisions")
    if divisions is not None:
        division = context["fleet_division"](code, fleet)
        if not mission.get("separate_aircraft_divisions"):
            division = schedule_calendar.division_group(division)
        if division not in divisions:
            return "This service restricts aircraft to the published fleet divisions."
    if not profile.get("min_rwy_ft") or not profile.get("usable_fuel_lbs"):
        return "The aircraft type needs verified runway and fuel capacity data."
    try:
        origin, destination, _, fuel = estimate(code, mission["origin"]["icao"], mission["destination"]["icao"])
    except ValueError as exc:
        return str(exc)
    if fuel["taxi"] + fuel["final_reserve"] >= profile["usable_fuel_lbs"]:
        return "The aircraft's tank capacity cannot cover taxi and required reserve fuel."
    if not mission.get("gravel_kit"):
        for airport in (origin, destination):
            runway = airport.get("rwy_ft")
            if not runway or not schedule_calendar.runways_fit((runway,), profile):
                return f"{airport['icao']} has no verified runway long enough for this aircraft."
    return None


def commitment_problem(con, frame, now, *, rotation=None, departure=None):
    import schedule_rotations
    if problem := schedule_rotations.asset_problem(con, frame["asset_id"], rotation):
        return problem
    if va.airframe_has_booking(con, frame["reg"], rotation=rotation):
        return "The aircraft is reserved by a pilot or an existing Otto flight."
    if acmi_fleet.committed(con, frame["asset_id"]):
        return acmi_fleet.RESTRICTED
    reasons = mx.restrictions(con, frame, now, legacy_limits=("A",))
    if reasons:
        return "A maintenance restriction prevents dispatching this aircraft. " + reasons[0]
    return aircraft_turnaround.problem(con, frame["asset_id"], frame["reg"], max(now, departure or now))


def operating_problem(frame, mission, context, rules, estimate, *, fleet=None, con=None, maintenance_evidence=None, now=None, departure=None):
    code = frame["type"]
    problem = type_problem(mission, code, context, estimate, fleet=fleet)
    if problem:
        return problem
    _, _, _, fuel = estimate(code, mission["origin"]["icao"], mission["destination"]["icao"])
    return va.booking_airframe_problem(frame, dict(mission, target_block_min=fuel["est_block_min"]), code, frame["reg"], rules,
                                      con=con, maintenance_evidence=maintenance_evidence, now=now, departure=departure)
