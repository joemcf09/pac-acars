"""PAC simulation evidence for conditional sharing of warehouse ULDs."""
from typing import NamedTuple


VERSION = "uld-01c-v1"
EVIDENCE = "uld_compatibility"
PROVENANCE = ("pac_simulated_catalogue", "pac_reviewed_evidence")
SCREENED = frozenset(("SPX", "SCO", "SHR"))
TEMPERATURE_CODES = frozenset(("CRT", "COL", "PIL", "PER", "PEF", "PES"))
PHYSICAL_CODES = frozenset(("HEA", "BIG", "FRA"))
PALLETS_AND_CONTAINERS = frozenset(("PMC", "PAG", "AAY", "AKE", "AKC", "AMA", "ALF", "AAP", "AMP", "PGA"))
ENCLOSED = frozenset(("AKE", "AKC", "AMA", "ALF", "AAP", "AMP"))
ACTIVE_EQUIPMENT = ("RKN", "RAP")

# Each profile represents one validated PAC simulation operating band and
# package protocol. Mere overlap between the shipments' requested bands is
# insufficient. Active units and unverified refrigerants stay dedicated.
TEMPERATURE = {
    "room": ((18, 22), "validated_room_carton", frozenset(("CRT",)), PALLETS_AND_CONTAINERS),
    "chilled": ((3, 5), "qualified_passive_gel", frozenset(("COL", "PIL", "PER")), PALLETS_AND_CONTAINERS),
    "produce": ((3, 5), "ventilated_produce_pack", frozenset(("COL", "PER")), PALLETS_AND_CONTAINERS),
    "flowers": ((2, 3), "qualified_flower_pack", frozenset(("COL", "PER", "PEF")), PALLETS_AND_CONTAINERS),
    "seafood": ((2, 3), "qualified_leakproof_pack", frozenset(("COL", "PER", "PES")), ENCLOSED),
    "frozen": ((-25, -20), "qualified_passive_frozen", frozenset(("PER",)), ENCLOSED),
}
LABELS = {
    "room": "Controlled room temperature",
    "chilled": "Chilled passive packaging",
    "produce": "Chilled produce",
    "flowers": "Pre-cooled flowers",
    "seafood": "Chilled leakproof seafood",
    "frozen": "Frozen passive packaging",
    "packaged_food": "Shelf-stable packaged food",
    "food": "Packaged food",
    "security": "Matching controlled custody",
    "physical": "Verified no-stack packages",
}
FOOD = frozenset(("chilled", "produce", "seafood", "frozen"))


class Profile(NamedTuple):
    group: tuple
    cleared: frozenset
    equipment: frozenset
    footprint: tuple


def _positive_number(value):
    return type(value) in (int, float) and 0 < value < 10_000


def _range_contains(value, operating):
    return (isinstance(value, (tuple, list)) and len(value) == 2
            and all(type(bound) in (int, float) and -273 <= bound <= 100 for bound in value)
            and value[0] <= operating[0] <= operating[1] <= value[1])


def _temperature(evidence, codes):
    name = evidence.get("temperature_profile")
    definition = TEMPERATURE.get(name) if isinstance(name, str) else None
    if not definition:
        return None
    operating, packaging, marks, equipment = definition
    if (not codes or codes - marks or evidence.get("packaging") != packaging
            or not _range_contains(evidence.get("required_c"), operating)
            or evidence.get("active") is not False or evidence.get("refrigerant") != "none"):
        return None
    return name, equipment


def _physical(source, evidence):
    # The model can prove a straight, unstacked row of identical cartons.
    # Mixed sizes, restraint classes and undocumented concentrated loads
    # keep the existing dedicated fit and review path.
    if evidence.get("physical") != "upright_uniform_distributed" or evidence.get("restraint") != "independent":
        return ()
    dimensions = source.get("verified_piece_dimensions_cm")
    if not isinstance(dimensions, (list, tuple)) or not dimensions or any(
            not isinstance(dim, (list, tuple)) or len(dim) != 3 or not all(map(_positive_number, dim))
            or list(dim) != list(dimensions[0]) for dim in dimensions):
        return ()
    if type(source.get("pieces")) is not int or source["pieces"] <= 0:
        return ()
    length, width, height = dimensions[0]
    return (length, width, height)


def assess(data, source, codes, security):
    """Clear each eligible handling dimension with independently stored evidence."""
    record, unit = data.get(EVIDENCE), source.get(EVIDENCE)
    if record is None and unit is None:
        return None
    evidence = unit if unit is not None else record
    if (not isinstance(evidence, dict) or evidence.get("version") != VERSION
            or evidence.get("source") not in PROVENANCE
            or (record is not None and unit is not None and record != unit)):
        return None
    group, cleared, equipment = [], set(), PALLETS_AND_CONTAINERS
    thermal_marks = codes & TEMPERATURE_CODES
    if (evidence.get("temperature_profile") and not thermal_marks
            or evidence.get("security") and "VAL" not in codes
            or evidence.get("physical") and not source.get("verified_piece_dimensions_cm")):
        return None
    if thermal_marks - {"PER"} or thermal_marks and evidence.get("temperature_profile"):
        thermal = _temperature(evidence, thermal_marks)
        if thermal:
            name, allowed = thermal
            group.append(name)
            equipment &= allowed
            cleared |= thermal_marks
    if codes & {"EAT", "PES"} or "PER" in codes and (not group or group[0] != "flowers"):
        temperature = group[0] if group else None
        if (temperature in FOOD and evidence.get("food") == "closed_food_only"
                or temperature == "room" and evidence.get("food") == "closed_room_food_only"
                and evidence.get("source") == "pac_simulated_catalogue" and codes & {"EAT", "PER", "PES"} == {"EAT"}):
            group.append("food")
            cleared |= codes & {"EAT", "PER", "PES"}
        elif codes & {"EAT", "PER", "PES"} == {"EAT"} and not thermal_marks and (
                evidence.get("food") == "shelf_stable_closed" and evidence.get("packaging") == "closed_dry_carton"):
            group.append("packaged_food")
            cleared.add("EAT")
        else:
            cleared -= codes & {"EAT", "PER", "PES"}
    if ("VAL" in codes and security in SCREENED and evidence.get("security") == "shared_monitored_container"
            and evidence.get("security_control") == "same_escort_and_seal_protocol"):
        group.append("security")
        equipment &= ENCLOSED
        cleared.add("VAL")
    footprint = ()
    if (codes & PHYSICAL_CODES or source.get("verified_piece_dimensions_cm")) and evidence.get("source") == "pac_reviewed_evidence":
        footprint = _physical(source, evidence)
        if footprint:
            group.append("physical")
            cleared |= codes & PHYSICAL_CODES
    if "PEF" in codes and not footprint:
        cleared.discard("PEF")
    return Profile(tuple(group), frozenset(cleared), equipment, footprint) if group else None


def catalogue_evidence(data, units):
    """Add evidence only for narrowly identified new simulated package models."""
    if (data.get("non_commercial") or data.get("temperature_review")
            or any(u.get("dg") or u.get("dg_entry") or u.get("indivisible")
                   or u.get("verified_piece_dimensions_cm") or u.get("packaging_state") not in (None, "repackable")
                   for u in units)):
        return None
    codes = set(data["shc"])
    electronics = data.get("electronics_classification") or {}
    packaging = (data.get("awb_doc") or {}).get("packaging")
    room_model = (
        data.get("commodity_id") == "semis" and packaging == "Antistatic sealed cartons"
        and electronics.get("variant") == "semiconductors" and electronics.get("battery") == "none"
        or data.get("commodity_id") == "medicines" and packaging == "Protected pharmaceutical cartons"
    )
    if room_model and codes - {"GEN", "ECC", "AOG"} == {"CRT"}:
        return dict(version=VERSION, source="pac_simulated_catalogue", temperature_profile="room",
                    required_c=[15, 25], packaging="validated_room_carton", package_model=packaging,
                    active=False, refrigerant="none")
    if (data.get("warehouse_classification", {}).get("packaged_food") is True and codes == {"EAT"}):
        return dict(version=VERSION, source="pac_simulated_catalogue",
                    packaging="closed_dry_carton", food="shelf_stable_closed")
    return None


def describe(group):
    return " · ".join(
        f"{LABELS[entry]} ({TEMPERATURE[entry][0][0]:+} to {TEMPERATURE[entry][0][1]:+} °C)"
        if entry in TEMPERATURE else LABELS[entry] for entry in group)
