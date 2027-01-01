"""PAC's shared nominal range advisory and fuel-based performance estimates."""

import math
from functools import lru_cache

import dispatch
import economics

MIN_ALTERNATE_NM = 40

def number(value):
    try:
        value = float(value)
        return value if math.isfinite(value) else None
    except (TypeError, ValueError, OverflowError):
        return None


def range_advisory(profile, distance_nm):
    nominal = number(profile.get("range_nm"))
    if nominal and 0 < nominal < distance_nm:
        return {"distance_nm": distance_nm, "nominal_nm": nominal}
    return None


def range_notice(code, profile, distance_nm):
    if warning := range_advisory(profile, distance_nm):
        return (f"Range advisory ({code}): {warning['distance_nm']:,.0f} NM exceeds the nominal range of "
                f"{warning['nominal_nm']:,.0f} NM. Review fuel and payload before release.")
    return None


def planning_fuel(profile, distance_nm, alternate_nm):
    block = economics.planned_block(profile, distance_nm)
    burn = profile.get("fuel_burn_pph") or 5000
    trip = round(burn * max(0.3, (block - 25) / 60) * 1.05)
    contingency = round(trip * 0.05)
    alternate = round(burn * (alternate_nm / max(300, profile.get("cruise_ktas") or 450) + 0.25))
    reserve = round(burn * 0.5 * 0.85)
    taxi = round(burn * 0.08)
    return {"trip": trip, "contingency": contingency, "alternate": alternate, "final_reserve": reserve, "taxi": taxi,
            "block": trip + contingency + alternate + reserve + taxi, "est_block_min": round(block)}


def fuel_problem(profile, block, trip, taxi, reserve, *, tolerance=0):
    capacity = number(profile.get("usable_fuel_lbs"))
    if not capacity or capacity <= 0:
        return "The aircraft needs verified usable fuel capacity for release."
    if block > capacity:
        return f"The planned block fuel of {block:,.0f} lb exceeds verified tank capacity of {capacity:,.0f} lb."
    if not 0 < trip <= block or min(taxi, reserve) < 0 or trip + taxi + reserve > block + tolerance:
        return "The fuel plan must cover required trip, taxi and reserve fuel."
    return None


def weight_limits(code, profile):
    mtow = profile["mtow_lbs"]
    mzfw, mlw = dispatch.LIMITS.get(code, (round(mtow * .75, -2), round(mtow * .8, -2)))
    return mzfw, mtow, mlw


def ofp_weights(ofp, code, profile):
    """Return the reported weights and the applicable PAC and OFP limits."""
    keys = ("zfw_lbs", "tow_lbs", "ldw_lbs")
    limits = ("max_zfw_lbs", "max_tow_lbs", "max_ldw_lbs")
    for key, flag, limit in zip(keys, limits, weight_limits(code, profile)):
        yield key, number(ofp.get(key)) or 0, min(limit, number(ofp.get(flag)) or limit)


def ofp_weight_problem(ofp, code, profile, *, payload=None):
    if any(value > limit or (payload is not None and value <= payload)
           for _, value, limit in ofp_weights(ofp, code, profile)):
        return "The OFP is missing weights or exceeds a PAC or SimBrief airframe weight limit."
    return None


def inconsistent_weights(zfw, tow, ldw, block, taxi, trip):
    return not zfw <= ldw <= tow or abs(tow - zfw - (block - taxi)) > 100 or abs(tow - ldw - trip) > 100


def payload_headroom(code, profile, block, trip, taxi, *, dry_weight=None, riders=0):
    mzfw, mtow, mlw = weight_limits(code, profile)
    maximum = profile["max_payload_lbs"]
    if dry_weight is None:
        dry_weight = round(mzfw - maximum, -2)
        if code not in dispatch.LIMITS:
            dry_weight = max(dry_weight, round(mtow * .45, -2))
    empty = dry_weight + riders
    takeoff_fuel = block - taxi
    return min(maximum, mzfw - empty, mtow - empty - takeoff_fuel, mlw - empty - max(0, takeoff_fuel - trip))


def estimated_payload(code, profile, distance_nm, alternate_nm=150):
    """An inexpensive nonstop planning screen. None means the empty plan cannot be established."""
    inputs = tuple(profile.get(key) for key in
                   ("fuel_burn_pph", "cruise_ktas", "mtow_lbs", "max_payload_lbs", "usable_fuel_lbs"))
    if not all((number(value) or 0) > 0 for value in inputs):
        return None
    return _estimated_payload(code, inputs, dispatch.LIMITS.get(code), distance_nm, alternate_nm)


@lru_cache(maxsize=32768)
def _estimated_payload(code, inputs, limits, distance_nm, alternate_nm):
    # Every editable performance input, including the active structural limits,
    # belongs to the key. This cache contains no load, aircraft or AWB availability.
    profile = dict(zip(("fuel_burn_pph", "cruise_ktas", "mtow_lbs", "max_payload_lbs", "usable_fuel_lbs"), inputs))
    fuel = planning_fuel(profile, distance_nm, alternate_nm)
    if fuel_problem(profile, fuel["block"], fuel["trip"], fuel["taxi"], fuel["final_reserve"]):
        return None
    room = payload_headroom(code, profile, fuel["block"], fuel["trip"], fuel["taxi"])
    return math.floor(room) if room >= 0 else None


def estimated_distance_bound(code, profile):
    """Optimistic upper bound for candidate search. Each leg still checks alternate fuel."""
    low, high = 0, math.ceil(math.pi * 3440.065)
    while high - low > 1:
        nm = (low + high) // 2
        if estimated_payload(code, profile, nm, MIN_ALTERNATE_NM) is None:
            high = nm
        else:
            low = nm
    return high


def can_lift(code, profile, distance_nm, payload=0):
    room = estimated_payload(code, profile, distance_nm)
    return room is not None and room >= payload
