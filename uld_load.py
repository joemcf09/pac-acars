"""Offline ULD reference and shared warehouse-to-aircraft buildup."""
from contextvars import ContextVar
from copy import copy, deepcopy
from decimal import Decimal
from functools import lru_cache
import json
import math
from pathlib import Path
from typing import NamedTuple

import cargo_manifest
import native_cargo
import uld_compatibility
import uld_transfer

REFERENCE = json.loads(Path(__file__).with_name("data").joinpath("uld_configurations.json").read_text())
VERSION = REFERENCE["catalogue_version"]
HANDLING_POLICY_VERSION = uld_compatibility.VERSION
# The replay can hold calibration and consolidation independent. Dispatch has one policy.
MODES = ("baseline", "calibrated", "intra", "consolidated", "combined")
mode = ContextVar("warehouse_packing", default="combined")
destination_preference = ContextVar("warehouse_destination_preference", default=True)
# Replay selectors. Releases all use the default bounded comparison.
packing_strategy = ContextVar("warehouse_packing_strategy", default="best_fit")
KG_TO_LB = 2.20462262185
DG_CODES = frozenset(("RMD", "RLI", "RNG", "RCM", "RXG", "RFL", "RRY"))
LOOSE_CODES = frozenset(("GEN", "ECC", "MAL", "COU"))
# A priority annotation is orthogonal to the cargo's equipment and handling.
ORDINARY_CODES = LOOSE_CODES | {"AOG"}
DG_REVIEW_CODES = DG_CODES | {"ELI", "ELM", "ICE", "CAO", "DGR"}
SPECIAL_HANDLING_CODES = frozenset(("PER", "PIL", "COL", "CRT", "PEF", "PES", "EAT", "HEA", "BIG",
                                    "AVI", "HEG", "VAL", "HUM", "LHO", "WET", "FRA"))
SPECIAL_REASONS = (
    ("security", frozenset(("VAL",))),
    ("temperature", frozenset(("COL", "CRT", "PIL", "PEF", "PES"))),
    ("perishable_food", frozenset(("EAT", "PER"))),
    ("heavy_piece", frozenset(("HEA",))),
    ("oversized", frozenset(("BIG",))),
    ("fragile", frozenset(("FRA",))),
    ("controlled_handling", frozenset(("AVI", "HEG", "HUM", "LHO", "WET"))),
)
SEALED_PACKAGING = frozenset(("prebuilt", "sealed"))
DEDICATED_PACKAGING = frozenset(("equipment", "dedicated"))
LOCKED_PACKAGING = SEALED_PACKAGING | DEDICATED_PACKAGING
KNOWN_PACKAGING = LOCKED_PACKAGING | {None, "repackable"}
KNOWN_HANDLING = ORDINARY_CODES | SPECIAL_HANDLING_CODES | DG_REVIEW_CODES
UNASSESSED = object()
EVIDENCE_REASONS = frozenset(("unverified_handling", "unknown_packaging", "unknown_volume", "temperature_review",
                              "compatibility_review"))
CONDITIONAL_REASONS = frozenset(("temperature", "perishable_food"))
COMPARTMENT_LABELS = {
    "main_deck": "Main deck", "lower_hold": "Lower hold", "forward_hold": "Forward lower hold",
    "centre_hold": "Centre lower hold", "aft_hold": "Aft lower hold",
    "forward_bulk": "Forward bulk hold", "aft_bulk": "Aft bulk hold",
}
HANDLING_NOTES = (
    ("dg_classification", frozenset(("DGR",)),
     "Verify the dangerous-goods classification and any required declaration before departure."),
    ("cold_chain", frozenset(("PIL", "COL", "CRT", "PER", "PEF", "PES")),
     "Confirm the shipment’s temperature instructions before departure and at handover."),
    ("heavy_cargo", frozenset(("HEA", "BIG", "AOG")),
     "Confirm the floor load, restraint and door clearance for heavy or outsized pieces."),
    ("live_animals", frozenset(("AVI", "HEG")),
     "Confirm animal handling, ventilation and access requirements."),
    ("secured_cargo", frozenset(("VAL", "HUM", "LHO")),
     "Keep the shipment under its dedicated custody and handling instructions."),
)


@lru_cache(maxsize=None)
def profile(code, configuration=None):
    """Expand one layout. Alternate equipment layouts are available for offline study."""
    import dispatch
    import wb

    aircraft = REFERENCE["aircraft"].get(code)
    if aircraft is None:
        return {}
    if configuration is not None:
        alternate = aircraft["offline_layouts"][configuration]
        aircraft = dict(aircraft, **alternate)
    simulator = wb.position_limits_lbs(code) or {}
    deck = dispatch.deck_layout(code, 0)
    positions = dispatch.main_positions(code, {"main": sum(g["count"] for g in aircraft["main"])})
    lower = aircraft["lower"]
    lower_count = sum(g["count"] for g in lower)
    lower_positions = deck["lower"] if all(g["equipment"] == "BULK" for g in lower) else [
        f"L{i + 1}" for i in range(lower_count)
    ]
    compartments = ["main_deck"] * len(positions) + [
        name for name, count in aircraft["lower_compartments"].items() for _ in range(count)
    ]
    groups = [group for name in ("main", "lower") for group in aircraft[name] for _ in range(group["count"])]
    result = {}
    for pos, group, compartment in zip(positions + lower_positions, groups, compartments, strict=True):
        gross = dispatch.sim_cap(code, pos, min(group["gross_limit_lbs"], simulator.get(pos, math.inf)))
        equipment = (group["equipment"], *group["compatible"])
        result[pos] = dict(group, gross_limit_lbs=gross, equipment=equipment, compartment=compartment)
    return result


def group_limits(layout, equipment):
    return _group_limits(layout["gross_limit_lbs"], layout["usable_m3"], layout["equipment"][0], equipment)


@lru_cache(maxsize=1024)
def _group_limits(position_gross, cube, primary_equipment, equipment):
    """Reuse scalar limits derived from the shipped equipment catalogue."""
    specification = REFERENCE["equipment"][equipment]
    gross_limit = specification["max_gross_kg"]
    gross = min(position_gross, math.floor(gross_limit * KG_TO_LB)) if gross_limit else position_gross
    tare = round((specification["tare_kg"] or 0) * KG_TO_LB)
    # A narrower pallet in a wide hold is still limited by its own footprint.
    base = specification["base_in"]
    reference_base = REFERENCE["equipment"][primary_equipment]["base_in"]
    if base and reference_base:
        cube *= min(1, math.prod(base) / math.prod(reference_base))
    if specification["usable_m3"]:
        cube = min(specification["usable_m3"], cube)
    return gross, tare, round(cube, 3)


def shares(cube, weights):
    """Allocate cube in decimal millilitres with an exact final remainder."""
    remaining = Decimal(str(cube))
    if not remaining:
        return [Decimal(0)] * len(weights)
    scale = max(6, -remaining.as_tuple().exponent)
    total_weight = sum(weights, Decimal(0))
    contributions = []
    for weight in weights[:-1]:
        part = remaining * weight / total_weight
        part = part.quantize(Decimal(1).scaleb(-scale), rounding="ROUND_DOWN")
        contributions.append(part)
        remaining -= part
        total_weight -= weight
    return [*contributions, remaining]


RESTRICTIONS = {
    "sealed": "Sealed or prebuilt equipment must remain intact.",
    "dedicated": "Dedicated cargo or equipment requires its own position.",
    "required_equipment": "This shipment requires its declared equipment in a compatible aircraft position.",
    "dangerous_goods": "Dangerous goods require separate handling and NOTOC review.",
    "special_handling": "Special-handling cargo requires its own position.",
    "unverified_handling": "The shipment’s handling classification needs verification.",
    "security": "Declared valuable cargo requires protected handling.",
    "temperature": "The recorded temperature handling lacks compatible shared-position evidence.",
    "perishable_food": "Food or perishable handling lacks compatible shared-position evidence.",
    "heavy_piece": "Heavy pieces require a dedicated load and restraint assessment.",
    "oversized": "Outsize cargo requires an individual envelope and restraint assessment.",
    "fragile": "Fragile handling requires a dedicated assessment.",
    "controlled_handling": "Specialized cargo requires its own handling assessment.",
    "external_custody": "External or unverified custody requires a separate position.",
    "pilot_hold": "Freight held for a pilot requires a separate position.",
    "dimensions": "Verified piece dimensions require a dedicated fit check.",
    "indivisible": "Indivisible cargo requires its own position.",
    "unknown_packaging": "Repackable PAC warehouse packaging is unverified.",
    "unknown_volume": "A measured AWB cargo volume is required.",
    "temperature_review": "Confirm the product temperature range, packaging and equipment before consolidating.",
    "compatibility_review": "Verify the recorded sharing profile, qualification, package condition and custody.",
    "retained": "Through cargo remains intact aboard during the technical stop.",
    "intact_transfer": "The warehouse transferred this built ULD intact.",
    "packing_policy": "This loading policy assigns separate positions.",
    "legacy_load": "No consolidation assessment was saved with this load.",
    "volume_full": "The position has reached its usable volume limit.",
    "weight_full": "The position has reached its gross weight limit.",
    "aircraft_weight": "The aircraft, deck or compartment has reached its weight limit.",
    "aircraft_volume": "The aircraft has reached its usable cargo volume limit.",
    "footprint_full": "No verified upright package footprint remains in the available floor row.",
    "unknown_unloading": "Confirm a common commercial unloading point before sharing this position.",
}


def handling_code_set(raw):
    if raw is None:
        return set()
    if not isinstance(raw, (list, tuple)) or any(not isinstance(code, str) for code in raw):
        return {"UNVERIFIED"}
    return set(raw)


@lru_cache(maxsize=1)
def generated_handling_instructions():
    import shipments

    return {instruction: code for code, instruction in shipments.HANDLING.items()}


def corroborated_handling(item, recorded, codes):
    if recorded - KNOWN_HANDLING and not item.get("preserve_admission_envelope") and native_warehouse_order(item):
        # Native AWBs store both SHCs and their generated handling sentences.
        # Recognize exact duplicates, and retain inconsistent instructions for review.
        instructions = generated_handling_instructions()
        return {instructions[value] if instructions.get(value) in codes else value for value in recorded}
    return recorded


def shipment_codes(item):
    data = item["data"]
    handling = item.get("handling")
    if isinstance(handling, str):
        try:
            handling = json.loads(handling)
        except ValueError:
            handling = ["UNVERIFIED"]
    codes = handling_code_set(data.get("shc"))
    recorded = handling_code_set(data.get("handling")) | handling_code_set(handling)
    return codes | corroborated_handling(item, recorded, codes)


def source_codes(item, source, shipment=None):
    entry = source.get("dg_entry")
    if not isinstance(entry, dict):
        entry = {}
    codes = ((shipment if shipment is not None else shipment_codes(item)) | handling_code_set(source.get("shc")) |
             {code for code in (source.get("dg"), entry.get("imp")) if isinstance(code, str)})
    if not item.get("preserve_admission_envelope"):
        if "handling" in source:
            codes |= corroborated_handling(item, handling_code_set(source["handling"]), codes)
        if "VAL" not in codes and any(
                isinstance(record, dict) and record.get("security") == "controlled"
                for record in (source.get("electronics_classification"), item["data"].get("electronics_classification"))):
            codes.add("VAL")
    return codes


def handling_codes(item):
    shipment = shipment_codes(item)
    return sorted(set().union(*(source_codes(item, source, shipment) for source in item["data"]["unit_details"])))


def native_warehouse_order(item):
    """Recognize documented local PAC order provenance, including older inventory."""
    data = item["data"]
    return (str(item.get("booking_key") or "").startswith("ORDER:") and (
        data.get("unified_persistent_cargo") or data.get("order") and item.get("security_status") in ("SPX", "SCO", "SHR")))


def buildup_evidence(item):
    data = item["data"]
    return (data.get("unified_persistent_cargo") or native_warehouse_order(item) or data.get("packaging_state")
            or any(source.get("packaging_state") for source in data["unit_details"]))


def packaged_food(data):
    evidence = data.get("warehouse_classification")
    return (isinstance(evidence, dict) and evidence.get("version") == "uld-01b4"
            and evidence.get("packaged_food") is True and data.get("packaging_state") == "repackable")


def partner_handoff_repackable(item, packages):
    """A future partner routing is not evidence of current external custody.

    Only documented, available native PAC stock may be repacked for the
    common commercial unloading point. Partner acceptance is still checked
    by the existing routing and handoff workflows, never by this predicate.
    """
    routing = item.get("routing") or {}
    # Human transfer options convey an onward_partner; Otto records an
    # explicitly route-compatible partner classification. Neither grants
    # authority over a partner-owned, sealed, or already committed ULD.
    planned = bool(item.get("onward_partner")) or (
        routing.get("classification") == "partner" and bool(routing.get("partner"))
        and routing.get("route_compatible") is True)
    return (planned and routing.get("route_compatible") is not False
            and native_warehouse_order(item)
            and item.get("status") in ("AT_STATION", "HELD_AT_STATION")
            and item.get("security_status") in ("SPX", "SCO", "SHR")
            and not item.get("reserved_booking_key")
            and "repackable" in packages and not packages & LOCKED_PACKAGING)


def compatibility(item, source, codes):
    data = item["data"]
    if uld_compatibility.EVIDENCE not in data and uld_compatibility.EVIDENCE not in source:
        return None
    if (item.get("preserve_admission_envelope") or not native_warehouse_order(item)
            or item.get("status") not in ("AT_STATION", "HELD_AT_STATION") or item.get("reserved_booking_key")
            or item.get("security_status") not in uld_compatibility.SCREENED
            or data.get("customer_ref")
            or data.get("packaging_state") != "repackable"
            or source.get("packaging_state") not in (None, "repackable")):
        return None
    return uld_compatibility.assess(data, source, codes, item["security_status"])


def restriction(item, source, codes=None, conditional=UNASSESSED):
    return next(restriction_reasons(item, source, codes, conditional=conditional), None)


def declared_equipment(data, source):
    unit = source.get("uld")
    return source.get("required_uld") or data.get("required_uld") or (
        unit if unit in uld_compatibility.ACTIVE_EQUIPMENT else None)


def restriction_reasons(item, source, codes=None, *, detailed=False, conditional=UNASSESSED):
    """Evaluate in equipment-handling order, with optional independent diagnostics."""
    data = item["data"]
    packages = {state if state is None or isinstance(state, str) else "unverified"
                for state in (source.get("packaging_state"), data.get("packaging_state"))}
    booking_key = item.get("booking_key") or ""
    routing = item.get("routing") or {}
    if codes is None:
        codes = source_codes(item, source)
    if packages & SEALED_PACKAGING:
        yield "sealed"
    if declared_equipment(data, source) and not item.get("preserve_admission_envelope"):
        yield "required_equipment"
    if (booking_key.startswith(("INTERLINE:", "ACMI:")) or data.get("interline") or data.get("acmi")
            or ((item.get("onward_partner") or routing.get("partner") or routing.get("classification") == "partner")
                and not partner_handoff_repackable(item, packages))):
        yield "external_custody"
    if (source.get("dg_entry") or source.get("dg") or data.get("dg") or data.get("dg_entry")
            or codes & DG_CODES):
        yield "dangerous_goods"
    electronics = (source.get("electronics_classification"), data.get("electronics_classification"))
    if (any(entry is not None and (not isinstance(entry, dict) or entry.get("battery") != "none")
            for entry in electronics) and not (native_warehouse_order(item) and native_cargo.battery_confirmed(data, source))
            or codes & {"DGR", "ELI", "ELM"} or codes - KNOWN_HANDLING
            or codes & {"ICE", "CAO"} and not (source.get("dg_entry") or data.get("dg_entry"))):
        yield "unverified_handling"
    if conditional is UNASSESSED:
        conditional = compatibility(item, source, codes)
    special = codes & SPECIAL_HANDLING_CODES
    if conditional:
        special -= conditional.cleared
    if special == {"EAT"} and packaged_food(data):
        special = None
    if special:
        if detailed:
            yield from (reason for reason, group in SPECIAL_REASONS if special & group)
        else:
            yield "special_handling"
    if packages & DEDICATED_PACKAGING or data.get("contract") or data.get("contract_id") or data.get("non_commercial"):
        yield "dedicated"
    native = native_cargo.model(data)
    if data.get("temperature_review") or source.get("temperature_review") or (
            native and native.get("review") and codes & uld_compatibility.TEMPERATURE_CODES):
        yield "temperature_review"
    if (not conditional and not item.get("preserve_admission_envelope")
            and (uld_compatibility.EVIDENCE in data or uld_compatibility.EVIDENCE in source)):
        yield "compatibility_review"
    if source.get("verified_piece_dimensions_cm") and not (conditional and conditional.footprint):
        yield "dimensions"
    if source.get("indivisible") or data.get("indivisible"):
        yield "indivisible"
    if item.get("claimed_by_me"):
        yield "pilot_hold"
    # Older native orders predate packaging_state and unified stock admission.
    if packages - KNOWN_PACKAGING or (
            not packages & LOCKED_PACKAGING and not (native_warehouse_order(item) or "repackable" in packages)):
        yield "unknown_packaging"
    doc = data.get("awb_doc")
    if not isinstance(doc, dict) or not doc.get("vol_m3"):
        yield "unknown_volume"


def consolidation_status(item):
    return dict(selection_handling(item)["consolidation"], policy_version=HANDLING_POLICY_VERSION)


def handling_review(item, source, codes):
    data = item["data"]
    if codes - KNOWN_HANDLING:
        return "Verify unrecognized handling markings: " + ", ".join(sorted(codes - KNOWN_HANDLING)) + "."
    if codes & {"ELI", "ELM"} or any(
            evidence is not None and (not isinstance(evidence, dict) or evidence.get("battery") != "none")
            for evidence in (source.get("electronics_classification"), data.get("electronics_classification"))):
        return "Confirm the battery configuration and resolve any conflicting unit and AWB declarations."
    if codes & {"ICE", "CAO"}:
        return "Confirm the declared refrigerant or cargo-aircraft-only restriction against the NOTOC."
    if data.get("temperature_review") or source.get("temperature_review"):
        return RESTRICTIONS["temperature_review"]
    if "DGR" in codes:
        return "Verify the unresolved dangerous-goods marking against the original shipment declaration."
    return RESTRICTIONS["unverified_handling"]


def selection_handling(item, *, assess=True):
    shipment = shipment_codes(item)
    entries = [(source, source_codes(item, source, shipment)) for source in item["data"]["unit_details"]]
    codes = sorted(set().union(*(codes for _, codes in entries)))
    if not assess:
        return dict(shc=codes, consolidation=None)
    profiles = [compatibility(item, source, codes) for source, codes in entries]
    groups = [tuple(restriction_reasons(item, source, codes, detailed=True, conditional=profile))
              for (source, codes), profile in zip(entries, profiles, strict=True)]
    reasons = list(dict.fromkeys(reason for group in groups for reason in group))
    eligible = bool(groups) and not all(groups)
    sharing = sorted({uld_compatibility.describe(profile.group) for blockers, profile in zip(groups, profiles, strict=True)
                      if not blockers and profile})
    compatible_with = ("Matching " + " / ".join(sharing) + " at the same unloading point."
                       if sharing else "Shelf-stable packaged food for the same unloading point."
                       if eligible and packaged_food(item["data"]) else None)
    kinds = list(dict.fromkeys("review" if reason in EVIDENCE_REASONS else
                              "conditional" if reason in CONDITIONAL_REASONS else "dedicated" for reason in reasons))
    messages = list(dict.fromkeys(handling_review(item, source, codes)
                                  for (source, codes), blockers in zip(entries, groups, strict=True)
                                  if "unverified_handling" in blockers))
    details = [message for reason in reasons for message in (
        messages if reason == "unverified_handling" and messages else (RESTRICTIONS[reason],))]
    return dict(shc=codes, consolidation=dict(eligible=eligible, partial=bool(reasons) and eligible,
                                               compatible_with=compatible_with, restriction_kinds=kinds,
                                               **({"classification_review": True} if "unverified_handling" in reasons else {}),
                                               reason_codes=reasons, reasons=details))


def shared_key(item, source, across_awbs, unload=None):
    codes = source_codes(item, source)
    conditional = compatibility(item, source, codes) if mode.get() == "combined" else None
    if conditional and not ((item.get("routing") or {}).get("unload_station") or unload):
        return None
    return (None if restriction(item, source, codes, conditional) else
            _sharing_group(item, across_awbs, unload, conditional))


def _sharing_group(item, across_awbs, commercial_unload=None, conditional=None):
    # A mixed ULD must have one commercial breakdown point and custody mode.
    routing = item.get("routing") or {}
    unload = routing.get("unload_station") or commercial_unload
    group = (bool(item.get("truck")), unload, None if across_awbs else item["awb"])
    if conditional and conditional.group != ("packaged_food",):
        return (*group, conditional.group, conditional.footprint)
    if conditional:
        return (*group, "packaged_food")
    return (*group, "packaged_food") if packaged_food(item["data"]) else group


def open_space_allows(item, packing, allocation=None):
    """Rule out an AWB only when every deterministic trial would fail."""
    if item.get("commercial_uld"):
        # Adding the missing member can make a complete intact unit available.
        return True
    alternatives = packing.get("space_alternatives", [packing.get("open_uld_space")])
    if any(groups is None for groups in alternatives):
        return True
    data = item["data"]
    cube = (data.get("awb_doc") or {}).get("vol_m3")
    if not cube:
        return False
    unload = packing.get("unload")
    if allocation is not None:
        groups_needed = [(unit.group, unit.weight, unit.cube, unit.source["pieces"])
                         for unit in allocation.units(item, unload)]
    else:
        sources = data["unit_details"]
        weights = [cargo_manifest.weight(source["weight_lbs"]) for source in sources]
        groups_needed = [
            (shared_key(item, source, packing["across_awbs"], unload), weight, unit_cube, source["pieces"])
            for source, weight, unit_cube in zip(sources, weights, shares(cube, weights), strict=True)
        ]

    def could_fit(spaces, weight, cube, pieces):
        if any(weight <= net and (volume is None or cube <= volume) for net, volume in spaces):
            return True
        if not packing.get("can_repack") or pieces <= 1:
            return False
        # Count whole pieces against both bounds. Compartment contention is
        # ignored, so this can overstate space. The full trial still checks it.
        return sum(max(0, Buildup._piece_limit(net, volume, weight, cube, pieces)) for net, volume in spaces) >= pieces

    return any(all(could_fit(groups.get(key, ()), weight, unit_cube, pieces)
                   for key, weight, unit_cube, pieces in groups_needed) for groups in alternatives)


def loaded_weight(position):
    return position.get("loaded_weight_lbs", position["weight_lbs"])


def balance_positions(positions):
    return [dict(p, weight_lbs=loaded_weight(p)) for p in positions]


def awb_units(positions, awb):
    for position in positions:
        if "allocations" not in position:
            if position.get("awb") == awb:
                yield position
            continue
        for line in position["allocations"]:
            if line["awb"] == awb:
                yield dict(pos=position["pos"], unit=position["unit"], uld=position["uld"], **line)


def position_allows(d, position, target):
    """Use the frozen limits when load control proposes a different assignment."""
    if "allocations" not in position:
        return True
    if d.get("retained_buildup"):
        return target == position["pos"]
    layout = (d.get("uld_position_limits") or {}).get(target)
    equipment = position["uld"]
    options = layout.get("equipment", {}) if layout else {}
    limits = options.get(equipment)
    if not limits:
        return False
    original = d["uld_position_limits"].get(position["pos"], {})
    same_envelope = not position.get("protected_equipment") or original == layout
    return (same_envelope and loaded_weight(position) <= limits["gross_lbs"]
            and position["volume_m3"] <= limits["cube_m3"]
            and (position.get("max_piece_height_in") or 0) <= (layout.get("height_in") or 0)
            and (not position.get("dimensioned") or original == layout))


def snapshot(code):
    return {
        pos: dict(equipment={equipment: dict(zip(("gross_lbs", "tare_lbs", "cube_m3"), group_limits(layout, equipment)))
                             for equipment in layout["equipment"]},
                  height_in=layout["height_in"], contour=layout["contour"], compartment=layout["compartment"])
        for pos, layout in profile(code).items()
    }


def compartment_limits(code, positions):
    """Combine approved modeled position ceilings and any independent simulator hold limit."""
    import dispatch
    import wb

    limits = {}
    for pos, layout in positions.items():
        hold = layout["compartment"]
        context = limits.setdefault(hold, {"positions": 0, "gross_lbs": 0, "volume_m3": 0})
        primary = next(iter(layout["equipment"].values()))
        context["positions"] += 1
        context["gross_lbs"] += max(item["gross_lbs"] for item in layout["equipment"].values())
        context["volume_m3"] += primary["cube_m3"]
    for hold, entry in limits.items():
        entry["volume_m3"] = round(entry["volume_m3"], 3)
        independent = wb.compartment_limits_lbs(code).get(hold)
        if hold == "main_deck" and dispatch.main_deck_budget(code):
            independent = min(independent or math.inf, dispatch.main_deck_budget(code))
        entry["independent_weight_limit_lbs"] = independent
        if independent is not None:
            entry["gross_lbs"] = min(independent, entry["gross_lbs"])
    return limits


def loading_brief(dispatch, room_lbs=None):
    """Report physical load and existing special-handling evidence by compartment."""
    capacity = dispatch.get("uld_compartment_limits")
    if not capacity:
        return None
    layout = dispatch["uld_position_limits"]
    payload_ceiling = dispatch["weights"].get("max_payload_lbs") or math.inf
    if room_lbs is not None:
        payload_ceiling = min(room_lbs, payload_ceiling)
    compartments = {name: dict(rule, label=COMPARTMENT_LABELS[name], occupied=0, weight=0,
                               gross_lbs=min(payload_ceiling, rule["gross_lbs"]),
                               cargo_volume=0, tare=0) for name, rule in capacity.items()}
    positions = dispatch["positions"]
    by_position = {p["pos"]: p for p in positions}
    for p in positions:
        hold = compartments[layout[p["pos"]]["compartment"]]
        hold["occupied"] += 1
        hold["weight"] += loaded_weight(p)
        hold["cargo_volume"] += p["volume_m3"]
        hold["tare"] += p["tare_lbs"]
    remarks = []

    def remark(code, message, affected, level="review"):
        if affected:
            remarks.append(dict(code=code, level=level, message=message, positions=sorted(set(affected))))

    notoc = dispatch.get("dg", ())
    dg_positions = {entry["pos"] for entry in notoc}
    remark("notoc", "Review the existing NOTOC before departure.", dg_positions)
    for code, handling, message in HANDLING_NOTES:
        remark(code, message, [p["pos"] for p in positions if set(p.get("shc", ())) & handling])
    dg_sections = {layout[pos]["compartment"] for pos in dg_positions}
    remark("dg_bulk", "Confirm that the applicable NOTOC permits the assigned bulk compartment.",
           [pos for pos in dg_positions if layout[pos]["compartment"].endswith("_bulk")])
    remark("avi_dg", "Review applicable live-animal and dangerous-goods separation for this compartment.",
           [pos for pos, p in by_position.items() if "AVI" in p.get("shc", ())
            and layout[pos]["compartment"] in dg_sections])
    for hold, entry in compartments.items():
        if entry["gross_lbs"] and entry["weight"] >= .95 * entry["gross_lbs"]:
            remark("weight_margin", f"{entry['label']} is near its modeled loaded-weight limit.",
                   [pos for pos in by_position if layout[pos]["compartment"] == hold], "info")
        entry["cargo_volume"] = round(entry["cargo_volume"], 3)
    return dict(compartments=list(compartments.values()), remarks=remarks)


def consolidation_space(manifest, room_lbs, cube_limit):
    """Describe modeled spare capacity on occupied positions after balancing."""
    compartments = manifest.get("uld_compartment_limits") or {}
    limits = manifest.get("uld_position_limits") or {}
    positions = manifest["positions"]
    if not limits or not compartments or room_lbs is None or cube_limit is None:
        return None
    holds = {name: cargo_manifest.weight(rule["gross_lbs"]) for name, rule in compartments.items()}
    for p in positions:
        holds[limits[p["pos"]]["compartment"]] -= cargo_manifest.weight(loaded_weight(p))
    payload_left = max(Decimal(0), cargo_manifest.weight(room_lbs) - cargo_manifest.weight(manifest["weights"]["payload_lbs"]))
    cube_left = max(Decimal(0), Decimal(str(cube_limit)) - sum(Decimal(str(p["volume_m3"])) for p in positions))
    rows = {}
    shareable_lbs, shareable_cube = {}, Decimal(0)
    for p in positions:
        pos = p["pos"]
        hold = limits[pos]["compartment"]
        weight = max(0, cargo_manifest.weight(p["gross_limit_lbs"]) - cargo_manifest.weight(loaded_weight(p)))
        cube = max(0, Decimal(str(p["volume_limit_m3"])) - Decimal(str(p["volume_m3"])))
        policy = p.get("consolidation_restriction")
        if "consolidation_restriction" not in p:
            policy = "sealed" if p.get("protected_equipment") else "legacy_load"
        if manifest.get("retained_buildup"):
            policy = "retained"
        usable_weight = max(0, min(weight, holds[hold], payload_left))
        usable_cube = min(cube, cube_left)
        physical = [reason for reason, blocked in (
            ("weight_full", not weight), ("volume_full", not cube),
            ("aircraft_weight", holds[hold] <= 0 or not payload_left), ("aircraft_volume", not cube_left),
            ("footprint_full", p.get("floor_run_left_cm", math.inf) < p.get("package_run_cm", 0)))
            if blocked]
        eligible = not (policy or physical)
        if eligible:
            shareable_lbs[hold] = shareable_lbs.get(hold, 0) + weight
            shareable_cube += cube
        detail = p.get("consolidation_detail") if policy == p.get("consolidation_restriction") else None
        rows[pos] = dict(eligible=eligible, restriction=detail or RESTRICTIONS.get(policy),
                         limit=RESTRICTIONS[physical[0]] if physical else None,
                         capacity_reasons=[RESTRICTIONS[reason] for reason in physical],
                         usable_lbs=cargo_manifest.pounds(usable_weight) if eligible else 0,
                         usable_m3=cargo_manifest.pounds(usable_cube) if eligible else 0)
        if group := p.get("compatibility_group"):
            rows[pos].update(group=group, equipment=p["uld"], physical_lbs=cargo_manifest.pounds(weight),
                             physical_m3=cargo_manifest.pounds(cube))
    compatible_lbs = sum((min(holds[hold], net) for hold, net in shareable_lbs.items()), Decimal(0))
    return dict(positions=rows, occupied=len(positions),
                available=len(manifest["deck"]["main"]) + len(manifest["deck"]["lower"]) - len(positions),
                compatible_lbs=cargo_manifest.pounds(min(payload_left, compatible_lbs)),
                compatible_m3=cargo_manifest.pounds(min(cube_left, shareable_cube)))


class TrialOverPayload(Exception):
    """An alternate cannot beat an already packed overweight layout."""


class AllocationTrials:
    """Keep deterministic packing prefixes for one automatic allocation request.

    Alternatives have independent prefixes. The caller advances them only when
    the candidate passes both packing and the subsequent release checks.
    """

    def __init__(self):
        self.prefixes = {}
        self.sources = {}
        self.empty_sheet = None
        self.trial_sheet = None
        self.layout = None
        self.pending = {}
        self.checked_sources = None
        self.validated = set()
        self.checked_item = None
        self.checked_problem = None

    def problem(self, item):
        # The allocator owns these detached source records. Packed allocations
        # and the later reservation and release still validate independently.
        if id(item) in self.validated:
            return None
        if self.checked_item is not item:
            self.checked_item = item
            self.checked_problem = cargo_manifest.problem(item)
            self.checked_sources = None
        return self.checked_problem

    def begin(self):
        self.pending.clear()

    def accept(self, item):
        self.validated.add(id(item))
        self.prefixes.update(self.pending)
        if self.checked_item is item and self.checked_sources is not None:
            unload, units = self.checked_sources
            self.sources[id(item), unload] = units

    def units(self, item, unload):
        key = id(item), unload
        units = self.sources.get(key)
        if units is None:
            if self.checked_item is item:
                if self.checked_sources is None or self.checked_sources[0] != unload:
                    self.checked_sources = unload, prepare_sources(item, True, sharing=(True, unload))
                return self.checked_sources[1]
            units = self.sources[key] = prepare_sources(item, True, sharing=(True, unload))
        return units

    def prepare(self, aircraft, items, unload):
        if self.layout is None:
            positions = snapshot(aircraft)
            self.layout = positions, compartment_limits(aircraft, positions)
        prepared = [(item, self.units(item, unload)) for item in items]
        limits, compartments = self.layout
        return limits, compartments, prepared

    def pack(self, key, create, dispatch, prepared, payload_limit=None):
        from dispatch import PackingError

        # The last AWB is tentative. Any prefix work done to catch a strategy
        # up can be kept even if that last AWB is rejected.
        accepted = len(prepared) - 1
        if key in self.prefixes:
            size, prefix, failure = self.prefixes[key]
            if failure is not None:
                return prefix, PackingError(*failure)
        else:
            size, prefix = 0, create()
        if size < accepted:
            prefix = prefix.fork(dispatch)
            try:
                for item, sources in prepared[size:accepted]:
                    prefix.add(item, sources)
            except PackingError as error:
                self.prefixes[key] = accepted, prefix, (str(error), error.awb, error.reason)
                return prefix, error
        self.prefixes[key] = accepted, prefix, None
        item, sources = prepared[-1]
        tare_room = None
        if payload_limit is not None and all(unit.reason != "sealed" for unit in sources):
            # Split pieces preserve their unit weight. Round each term down
            # and the payload limit up for a conservative whole-pound bound.
            tare_room = math.ceil(payload_limit) - math.floor(prefix.payload) - sum(int(unit.weight) for unit in sources)
            if tare_room < 0:
                raise TrialOverPayload
        trial = prefix.fork(dispatch)
        try:
            trial.add(item, sources, tare_room=tare_room)
        except PackingError as error:
            self.pending[key] = len(prepared), trial, (str(error), error.awb, error.reason)
            return trial, error
        self.pending[key] = len(prepared), trial, None
        return trial, None


def build_up(dispatch, booking, items, unit_id, packing_state, allocation=None):
    # A newly available AWB can complete an arriving ULD and change the
    # initial placement. Re-run the original paths for any such inventory.
    has_intact_evidence = any(item.get("commercial_uld") for item in items)
    if mode.get() != "combined" or has_intact_evidence:
        allocation = None
    preferred = choose_buildup(dispatch, booking, items, unit_id, packing_state, allocation, has_intact_evidence)
    dispatch.update(preferred.d)
    if allocation is not None:
        # Final balance, offload, and callers may mutate a published sheet.
        # Prefix snapshots always stay in their original unbalanced positions.
        for key in ("positions", "dg", "uld_position_limits", "uld_compartment_limits"):
            dispatch[key] = deepcopy(dispatch[key])
    dispatch["uld_handling_policy_version"] = HANDLING_POLICY_VERSION
    units = {item["awb"]: [] for item in items}
    for position in dispatch["positions"]:
        for line in position["allocations"]:
            units[line["awb"]].append(dict(pos=position["pos"], unit=position["unit"], uld=position["uld"], **line))
    return units


def choose_buildup(dispatch, booking, items, unit_id, packing_state, allocation, has_intact_evidence=False):
    """Choose the same physical layout for an allocation trial or a release."""
    from dispatch import PackingError

    completed = []
    selected_mode = mode.get()
    unload = commercial_unload(dispatch, booking)
    if allocation is not None:
        limits, compartments, prepared = allocation.prepare(dispatch["aircraft"], items, unload)
    else:
        limits = snapshot(dispatch["aircraft"]) if selected_mode in ("calibrated", "combined") else None
        compartments = compartment_limits(dispatch["aircraft"], limits) if limits is not None else None
        sharing = ((selected_mode in ("consolidated", "combined"), unload)
                   if selected_mode in ("intra", "consolidated", "combined") else None)
        prepared = [(item, prepare_sources(item, limits is not None, sharing=sharing)) for item in items]
    intact = list(uld_transfer.arriving_groups(prepared, unload)) if selected_mode == "combined" and has_intact_evidence else []
    by_awb = {item["awb"]: (item, sources) for item, sources in prepared} if intact else None
    room = booking.get("cargo_room_lbs")
    gross_limited = packing_state is not None and room is not None and not booking.get("offload_units")
    skipped_over_payload = False

    def attempt(prefer_destinations, strategy, narrow_positions=False, preserve=True, previous=None):
        nonlocal skipped_over_payload

        def create():
            return Buildup(dict(dispatch, positions=[], dg=list(dispatch["dg"])), booking, unit_id,
                           prefer_destinations, strategy, selected_mode, limits, compartments, narrow_positions)

        if allocation is not None:
            payload_limit = room if gross_limited and previous is not None and not previous.within_payload(room) else None
            try:
                trial, error = allocation.pack((prefer_destinations, strategy, narrow_positions), create, dispatch,
                                               prepared, payload_limit)
            except TrialOverPayload as error:
                skipped_over_payload = True
                return None, error
            if error is None:
                completed.append(trial)
            return trial, error

        trial = create()
        carried = set()
        if preserve:
            for units, awbs in intact:
                if trial.adopt(units, by_awb):
                    carried.update(awbs)
        try:
            for item, sources in prepared:
                if item["awb"] not in carried:
                    trial.add(item, sources)
        except PackingError as error:
            return trial, error
        completed.append(trial)
        return trial, None

    strategy = packing_strategy.get() if selected_mode in ("combined", "consolidated", "intra") else "first_fit"
    destination_first = destination_preference.get()
    preferred, error = attempt(destination_first, "partial" if strategy == "best_fit" else strategy)
    # Preserve stable assignments when consolidation passes without fragmentation.
    # A competing layout may only replace a complete layout if it improves the
    # position/tare tradeoff or is the only one within the payload ceiling.
    full_prefix = not preferred.free
    if strategy == "best_fit" and (error or full_prefix or preferred.used_partial_space or preferred.reordered_at is not None):
        alternative, alternative_error = attempt(False, "best_fit", previous=preferred if error is None else None)
        if alternative_error is None and (error or alternative.better_than(preferred, room)):
            preferred, error = alternative, None
        if full_prefix or preferred.used_partial_space or preferred.reordered_at is not None or error:
            ordinary, ordinary_error = attempt(False, "first_fit", previous=preferred if error is None else None)
            if ordinary_error is None and (error or ordinary.better_than(preferred, room)
                    or ordinary.within_payload(room) and not preferred.within_balance() and ordinary.within_balance()):
                preferred, error = ordinary, None
    elif strategy == "first_fit" and preferred.reordered_at is not None and (error
            or len(preferred.d["positions"]) > preferred.reordered_at
            or full_prefix):
        ordinary, ordinary_error = attempt(False, "first_fit", previous=preferred if error is None else None)
        if ordinary_error is None and (error or ordinary.better_than(preferred, room)):
            preferred, error = ordinary, None
    if strategy == "best_fit" and limits and (error or full_prefix):
        if any(layout["compartment"] != "main_deck" for layout in limits.values()):
            narrow, narrow_error = attempt(True, "partial", narrow_positions=True,
                                           previous=preferred if error is None else None)
            if narrow_error is None and (error or narrow.better_than(preferred, room)):
                preferred, error = narrow, None
    if intact and (error or not preferred.within_payload(room) or not preferred.within_balance()):
        # Try one rebuild if preservation blocks a valid release.
        rebuilt, rebuild_error = attempt(destination_first, "partial", preserve=False)
        if rebuild_error is None and rebuilt.within_payload(room) and rebuilt.within_balance():
            preferred, error = rebuilt, None
    if error is not None:
        raise error
    # The trial already chose among every applicable placement strategy. A
    # positional rebalance cannot reduce its loaded weight. Check the budget
    # before publishing or copying a prefix that the allocator cannot accept.
    if gross_limited and not preferred.within_payload(room):
        raise ValueError("The selected AWBs and their ULD equipment exceed the planned payload limit.")
    if packing_state is not None:
        preferred_room = preferred.room()
        packing_state.update(preferred_room, can_repack=strategy != "first_fit" or preferred.reordered_at is not None)
        if strategy == "best_fit":
            # A faster rejection is only safe when all three prefix layouts
            # were actually tried. An untried alternate may still open a ULD.
            packing_state["space_alternatives"] = (
                [(preferred_room if trial is preferred else trial.room())["open_uld_space"] for trial in completed]
                if full_prefix and not skipped_over_payload else [None])
        elif skipped_over_payload:
            packing_state["space_alternatives"] = [None]
        elif len(completed) > 1:
            packing_state["space_alternatives"] = [
                (preferred_room if trial is preferred else trial.room())["open_uld_space"] for trial in completed]
    return preferred


def matches_allocation(buildup, items, net_weight):
    """Check packed AWB identities and quantities before accepting a trial."""
    weights, pieces = {}, {}
    physical_weight = Decimal(0)
    for position in buildup.d["positions"]:
        physical_weight += cargo_manifest.weight(position["weight_lbs"])
        for line in position["allocations"]:
            awb = line["awb"]
            weights[awb] = weights.get(awb, 0) + cargo_manifest.weight(line["weight_lbs"])
            pieces[awb] = pieces.get(awb, 0) + line["pieces"]
    return (physical_weight == net_weight and len(weights) == len(items) and all(
        weights.get(item["awb"]) == cargo_manifest.weight(item["gross_weight_lbs"])
        and pieces.get(item["awb"]) == item["data"]["pieces"] for item in items))


def commercial_unload(dispatch, booking):
    rotation = (booking.get("mission") or {}).get("soc_rotation") or {}
    return rotation.get("unload") or dispatch["destination"]["icao"]


class PreparedSource(NamedTuple):
    source: dict
    weight: Decimal
    cube: Decimal
    codes: frozenset
    conditional: uld_compatibility.Profile | None
    reason: str | None
    group: tuple | None


def prepare_sources(item, calibrated, *, sharing):
    data = item["data"]
    sources = data["unit_details"]
    cube = (data.get("awb_doc") or {}).get("vol_m3") or 0
    if calibrated and not cube:
        import shipments
        # Legacy shipments without measured cube keep separate loading.
        cube = round(data["weight_lbs"] / KG_TO_LB / shipments._goods(data.get("contents"))[3], 6)
    weights = [cargo_manifest.weight(source["weight_lbs"]) for source in sources]
    shipment = shipment_codes(item)
    unload = sharing[1] if sharing else None
    has_unload = (item.get("routing") or {}).get("unload_station") or unload
    result = []
    for source, weight, unit_cube in zip(sources, weights, shares(cube, weights), strict=True):
        codes = source_codes(item, source, shipment)
        conditional = compatibility(item, source, codes) if calibrated else None
        reason = restriction(item, source, codes, conditional)
        if conditional and sharing and not has_unload and reason is None:
            reason = "unknown_unloading"
        group = _sharing_group(item, *sharing, conditional) if sharing and reason is None else None
        result.append(PreparedSource(source, weight, unit_cube, frozenset(codes or {"GEN"}), conditional, reason, group))
    return tuple(result)


def narrow_position_order(limits):
    return tuple(sorted(limits, key=lambda pos: (
        limits[pos]["compartment"] == "main_deck",
        max(option["cube_m3"] for option in limits[pos]["equipment"].values()),
        max(option["gross_lbs"] for option in limits[pos]["equipment"].values()))))


class Buildup:
    """Fill the existing dispatch positions using a deterministic, bounded first fit."""

    def __init__(self, dispatch, booking, unit_id, prefer_destinations, strategy, selected_mode, limits, compartments,
                 narrow_positions):
        from dispatch import main_deck_budget, position_profiles

        self.d = dispatch
        self.unit_id = unit_id
        self.seed = booking.get("manifest_seed")
        self.unload = commercial_unload(dispatch, booking)
        self.combine = selected_mode in ("intra", "consolidated", "combined")
        self.across = selected_mode in ("consolidated", "combined")
        self.calibrated = selected_mode in ("calibrated", "combined")
        self.prefer_destinations = prefer_destinations and self.across
        self.strategy = strategy
        self.reordered_at = None
        self.used_partial_space = False
        self.destinations = {}
        self.onward_targets = {}
        self.groups = {}
        self.position_indices = {}
        self.allocation_indices = {}
        self.editable = set()
        self.payload = Decimal(0)
        self.tare = 0
        self.space = {}
        self.main = set(dispatch["deck"]["main"])
        self.main_left = main_deck_budget(dispatch["aircraft"])
        self.holds = {}
        if self.calibrated:
            self.limits = limits
            dispatch["uld_catalogue_version"] = VERSION
            dispatch["uld_position_limits"] = self.limits
            dispatch["uld_compartment_limits"] = compartments
            self.holds = {name: data["gross_lbs"] for name, data in compartments.items()}
        else:
            self.limits = {pos: dict(equipment={uld: dict(gross_lbs=weight, tare_lbs=0, cube_m3=None)})
                           for pos, uld, weight in position_profiles(dispatch)}
        self.free = dict(self.limits)
        self.narrow_positions = narrow_position_order(self.limits) if narrow_positions else ()
        self.position_holds = {pos: layout.get("compartment") for pos, layout in self.limits.items()}
        equipment_positions = {}
        for pos, layout in self.limits.items():
            for equipment in layout["equipment"]:
                equipment_positions.setdefault(equipment, []).append(pos)
        self.equipment_positions = {equipment: tuple(positions) for equipment, positions in equipment_positions.items()}
        self.minimum_tare = min((option["tare_lbs"] for layout in self.limits.values()
                                 for option in layout["equipment"].values()), default=0)
        self.ids = {p["unit"] for p in dispatch["positions"] if p.get("unit") and p["unit"] != "BULK"}
        for index, p in enumerate(dispatch["positions"]):
            self.position_indices[p["pos"]] = index
            self.allocation_indices[p["pos"]] = {line["awb"]: i for i, line in enumerate(p["allocations"])}
            self.payload += cargo_manifest.weight(loaded_weight(p))
            self.tare += p["tare_lbs"]
            self.free.pop(p["pos"], None)
            if self.main_left is not None and p["pos"] in self.main:
                self.main_left -= loaded_weight(p)

    def fork(self, dispatch):
        """Share unchanged positions and copy them when a trial edits them."""
        trial = copy(self)
        trial.d = dict(dispatch, positions=list(self.d["positions"]), dg=list(self.d["dg"]),
                       uld_catalogue_version=VERSION, uld_position_limits=self.limits,
                       uld_compartment_limits=self.d["uld_compartment_limits"])
        trial.groups = self.groups.copy()
        trial.position_indices = self.position_indices.copy()
        trial.allocation_indices = self.allocation_indices.copy()
        trial.editable = set()
        trial.destinations = self.destinations.copy()
        trial.onward_targets = self.onward_targets.copy()
        trial.holds = self.holds.copy()
        trial.free = self.free.copy()
        trial.space = self.space.copy()
        trial.ids = self.ids.copy()
        return trial

    def _edit(self, position):
        pos = position["pos"]
        if pos in self.editable:
            return position
        position = dict(position, allocations=list(position["allocations"]))
        self.d["positions"][self.position_indices[pos]] = position
        self.allocation_indices[pos] = self.allocation_indices[pos].copy()
        self.editable.add(pos)
        return position

    def _hold_room(self, pos):
        return self.holds.get(self.position_holds[pos], math.inf)

    def _consume(self, pos, weight):
        hold = self.position_holds[pos]
        if hold is not None:
            self.holds[hold] -= weight
        if self.main_left is not None and pos in self.main:
            self.main_left -= weight

    def _fits(self, pos, limits, weight, cube, tare):
        return (weight + tare <= min(limits["gross_lbs"], self._hold_room(pos))
                and (limits["cube_m3"] is None or cube <= Decimal(str(limits["cube_m3"])))
                and (self.main_left is None or pos not in self.main or weight + tare <= self.main_left))

    def _open_space(self, position):
        pos = position["pos"]
        net, cube = self.space[pos]
        weight = min(net, self._hold_room(pos))
        if self.main_left is not None and pos in self.main:
            weight = min(weight, self.main_left)
        return weight, cube

    def better_than(self, other, room):
        def metrics(build):
            return not build.within_payload(room), len(build.d["positions"]), build.tare

        over, positions, tare = metrics(self)
        other_over, other_positions, other_tare = metrics(other)
        if over == other_over and (positions > other_positions or tare > other_tare
                                  or (positions, tare) == (other_positions, other_tare)):
            return False
        return not over and (self.within_balance() or not other.within_balance())

    def within_payload(self, room):
        return room is None or cargo_manifest.pounds(self.payload) <= room

    def within_balance(self):
        import dispatch
        import wb

        control = self.d.get("load_control")
        if not control:
            return True
        plan = dispatch.buildup_balance_plan(self.d) or {}
        positions = [dict(p, pos=plan.get(p["pos"], p["pos"])) for p in balance_positions(self.d["positions"])]
        result = wb.balance(self.d["aircraft"], positions, control["dow"], control["tof"], control["trip"])
        return not result.get("available") or result["ok"]

    @staticmethod
    def _piece_limit(spare_lbs, spare_cube, weight, cube, pieces):
        count = min(pieces, int(spare_lbs * pieces / weight))
        if spare_cube is not None and cube:
            count = min(count, int(spare_cube * pieces / cube))
        return count

    def _existing(self, key, weight, cube, pieces, final, onward, row_length=0):
        first = best = None
        for index in self.groups.get(key, ()):
            position = self.d["positions"][index]
            spare_lbs, spare_cube = self._open_space(position)
            if row_length and position["floor_run_left_cm"] < row_length:
                continue
            if weight <= spare_lbs and (spare_cube is None or cube <= spare_cube):
                count = pieces
            else:
                if row_length or pieces == 1 or self.strategy == "first_fit" or spare_lbs <= 0:
                    continue
                count = self._piece_limit(spare_lbs, spare_cube, weight, cube, pieces)
                if count <= 0:
                    continue
            candidate = (position, count)
            if self.strategy == "first_fit" and not self.prefer_destinations:
                return candidate
            if first is None:
                first = candidate
            priority = 0
            if self.prefer_destinations and final:
                destinations = self.destinations[position["pos"]]
                common = final in destinations or onward in self.onward_targets[position["pos"]]
                priority = 0 if len(destinations) == 1 and final in destinations else 1 if common else 2
            tightness = 0
            if self.strategy == "best_fit":
                # Use the larger fraction of either remaining resource first.
                tightness = -max(weight * count / pieces / spare_lbs,
                                 cube * count / pieces / spare_cube if spare_cube else 0)
            rank = (priority, -count, tightness)
            if best is None or rank < best[0]:
                best = rank, candidate
            if priority == 0 and count == pieces and self.strategy != "best_fit":
                break
        if best is None:
            return None
        candidate = best[1]
        if self.prefer_destinations and candidate != first and self.reordered_at is None:
            self.reordered_at = len(self.d["positions"])
        return candidate

    def _open(self, pos, equipment, limits, key, source, item, reason, verified_dims=None):
        import random

        rng = random.Random(f"{self.seed}|{item['awb']}|{pos}")
        unit = "BULK" if equipment == "BULK" else self.unit_id(equipment, rng)
        preserve = reason in ("sealed", "intact_transfer")
        if preserve:
            unit = source.get("unit")
            if not unit or unit in self.ids:
                raise ValueError(f"AWB {item['awb']} has missing or duplicate prebuilt ULD identity.")
        while unit != "BULK" and unit in self.ids:
            unit = self.unit_id(equipment, rng)
        self.ids.add(unit)
        p = dict(pos=pos, uld=equipment, unit=unit, awb=item["awb"], contents=source.get("contents") or
                 item["data"].get("contents") or "Warehouse freight", pieces=0, weight_lbs=0, volume_m3=0,
                 loaded_weight_lbs=0, tare_lbs=limits["tare_lbs"], gross_limit_lbs=limits["gross_lbs"],
                 volume_limit_m3=limits["cube_m3"], shc=[], dg=source.get("dg"), allocations=[],
                 protected_equipment=preserve, indivisible=bool(source.get("indivisible")),
                 commercial_unload=(item.get("routing") or {}).get("unload_station") or self.unload,
                 warehouse_action=("intact_transfer" if reason == "intact_transfer" else
                                   "rebuilt" if item.get("commercial_uld") else "built"),
                 consolidation_restriction=reason or (None if self.combine else "packing_policy"),
                 opening_reason="separate" if reason or not self.combine else
                 "insufficient_compatible_space" if self.groups.get(key) else
                 "different_unloading_point" if key and any(group[0] == key[0] and group[1] != key[1] for group in self.groups)
                 else "no_compatible_uld")
        index = len(self.d["positions"])
        self.d["positions"].append(p)
        self.position_indices[pos] = index
        self.allocation_indices[pos] = {}
        self.editable.add(pos)
        del self.free[pos]
        if key is not None:
            self.groups[key] = (*self.groups.get(key, ()), index)
            self.destinations[pos] = frozenset()
            self.onward_targets[pos] = frozenset()
        cube = limits["cube_m3"]
        self.space[pos] = (limits["gross_lbs"] - limits["tare_lbs"], None if cube is None else Decimal(str(cube)))
        self._consume(pos, p["tare_lbs"])
        self.tare += p["tare_lbs"]
        if verified_dims:
            p["dimensioned"] = True
            p["max_piece_height_in"] = max(float(dim[2]) / 2.54 for dim in verified_dims)
        return p

    def _place(self, p, item, source, weight, cube, pieces, codes):
        awb = item["awb"]
        indices = self.allocation_indices[p["pos"]]
        index = indices.get(awb)
        if index is None:
            contents = source.get("contents") or item["data"].get("contents") or "Warehouse freight"
            existing = dict(awb=awb, pieces=0, weight_lbs=0, volume_m3=0, contents=contents, shc=[])
            if source.get("indivisible"):
                existing["indivisible"] = True
            if source.get("dg"):
                existing["dg"] = source["dg"]
            indices[awb] = len(p["allocations"])
            p["allocations"].append(existing)
        else:
            existing = p["allocations"][index].copy()
            p["allocations"][index] = existing
        old_loaded_weight = cargo_manifest.weight(p["loaded_weight_lbs"])
        for row in (p, existing):
            row["weight_lbs"] = cargo_manifest.pounds(cargo_manifest.weight(row["weight_lbs"]) + weight)
            row["volume_m3"] = cargo_manifest.pounds(Decimal(str(row["volume_m3"])) + cube)
            row["pieces"] += pieces
            row["shc"] = sorted(set(row["shc"]) | codes)
        if len(p["allocations"]) > 1:
            p["contents"] = "Consolidated warehouse freight"
        if p["warehouse_action"] == "built" and item.get("commercial_uld"):
            p["warehouse_action"] = "rebuilt"
        p["loaded_weight_lbs"] = cargo_manifest.total((p["weight_lbs"], p["tare_lbs"]))
        self.payload += cargo_manifest.weight(p["loaded_weight_lbs"]) - old_loaded_weight
        net, volume = self.space[p["pos"]]
        self.space[p["pos"]] = (net - weight, None if volume is None else volume - cube)
        self._consume(p["pos"], weight)

    def adopt(self, units, by_awb):
        """Fit an entire inbound group before assigning any of its positions."""
        free, holds, deck = dict(self.free), dict(self.holds), self.main_left
        placements = []
        for unit in sorted(units, key=lambda record: (-record["height_in"], record["unit"])):
            if unit["unit"] in self.ids:
                return False
            equipment = unit["uld"]
            weight, cube = uld_transfer.quantities(unit)
            loaded = weight + unit["tare_lbs"]
            for pos, layout in free.items():
                limits = layout["equipment"].get(equipment)
                hold = layout["compartment"]
                if (limits and limits["tare_lbs"] == unit["tare_lbs"] and limits["gross_lbs"] >= loaded
                        and holds[hold] >= loaded and (layout.get("height_in") or 0) >= unit["height_in"]
                        and layout.get("contour") == unit["contour"] and limits["cube_m3"] >= cube
                        and (deck is None or pos not in self.main or deck >= loaded)):
                    break
            else:
                return False
            placements.append((pos, limits, unit))
            del free[pos]
            holds[hold] -= loaded
            if deck is not None and pos in self.main:
                deck -= loaded
        for pos, limits, unit in placements:
            lead, _ = by_awb[unit["allocations"][0]["awb"]]
            p = self._open(pos, unit["uld"], limits, None, unit, lead, "intact_transfer")
            p["max_piece_height_in"] = unit["height_in"]
            p["dimensioned"] = True
            for line in unit["allocations"]:
                item, sources = by_awb[line["awb"]]
                codes = set().union(*(source.codes for source in sources))
                self._place(p, item, {}, cargo_manifest.weight(line["weight_lbs"]),
                            cargo_manifest.weight(line["volume_m3"]), line["pieces"], codes)
        return True

    def add(self, item, sources, *, tare_room=None):
        from dispatch import PackingError

        final = item.get("destination")
        unload = (item.get("routing") or {}).get("unload_station") or self.unload
        onward = uld_transfer.recorded_onward(item, unload)
        for source, weight, unit_cube, codes, conditional, reason, key in sources:
            pieces = source["pieces"]
            if conditional and not unload and not reason:
                reason = "unknown_unloading"
            active = conditional if self.calibrated and reason is None else None
            dg_entry = source.get("dg_entry")
            if dg_entry and not isinstance(dg_entry, dict):
                raise PackingError(f"AWB {item['awb']} has invalid dangerous-goods documentation.",
                                   item["awb"], "dg_document")
            equipment_required = None if item.get("preserve_admission_envelope") else declared_equipment(item["data"], source)
            if reason == "sealed":
                if equipment_required and equipment_required != source.get("uld"):
                    raise PackingError(f"AWB {item['awb']} has conflicting equipment for its sealed ULD.",
                                       item["awb"], "equipment")
                equipment_required = source.get("uld")
            if equipment_required and (not isinstance(equipment_required, str)
                    or equipment_required not in REFERENCE["equipment"]
                    or any(other and other != equipment_required for other in (
                        source.get("required_uld"), item["data"].get("required_uld")))):
                raise PackingError(f"AWB {item['awb']} has an unknown or conflicting equipment requirement.",
                                   item["awb"], "equipment")
            if reason == "sealed" and not equipment_required:
                raise PackingError(f"AWB {item['awb']} has no equipment designation for its sealed ULD.",
                                   item["awb"], "sealed_uld")
            verified_dims = source.get("verified_piece_dimensions_cm")
            row_length = active.footprint[0] * pieces if active and active.footprint else 0
            while pieces:
                existing = self._existing(key, weight, unit_cube, pieces, final, onward, row_length)
                if existing:
                    p, count = existing
                    p = self._edit(p)
                    self.used_partial_space |= count < pieces
                else:
                    # This tighter bound is only used for an alternate whose
                    # predecessor already exceeds the aircraft payload.
                    if self.free and tare_room is not None and tare_room < self.minimum_tare:
                        raise TrialOverPayload
                    choice = None
                    partial = None
                    slots = self.free.items()
                    if self.narrow_positions and reason is None:
                        slots = ((pos, self.free[pos]) for pos in self.narrow_positions if pos in self.free)
                    elif equipment_required:
                        slots = ((pos, self.free[pos]) for pos in self.equipment_positions.get(equipment_required, ())
                                 if pos in self.free)
                    for pos, layout in slots:
                        options = layout["equipment"]
                        equipment_choices = [equipment_required] if equipment_required else options
                        for equipment in equipment_choices:
                            if equipment not in options or not dimension_fits(verified_dims, equipment, layout):
                                continue
                            if active and equipment not in active.equipment:
                                continue
                            if row_length:
                                length, width = sorted(REFERENCE["equipment"][equipment]["base_in"], reverse=True)
                                if row_length > length * 2.54 or active.footprint[1] > width * 2.54:
                                    continue
                            limits = options[equipment]
                            tare = limits["tare_lbs"]
                            if self._fits(pos, limits, weight, unit_cube, tare):
                                choice = (pos, equipment, limits, pieces)
                                break
                            if row_length or pieces <= 1 or reason not in (None, "unknown_volume"):
                                continue
                            # Source weights and volumes are proportional within each
                            # undimensioned, repackable source grouping.
                            cap = min(limits["gross_lbs"], self._hold_room(pos)) - tare
                            if self.main_left is not None and pos in self.main:
                                cap = min(cap, self.main_left - tare)
                            spare_cube = limits["cube_m3"]
                            count = self._piece_limit(cap, None if spare_cube is None else Decimal(str(spare_cube)),
                                                      weight, unit_cube, pieces)
                            if count > 0 and (partial is None or count > partial[3]):
                                partial = (pos, equipment, limits, count)
                        if choice:
                            break
                    choice = choice or partial
                    if choice is None:
                        failure = "positions" if not self.free else "position_envelope"
                        issue = reason
                        if self.free and active and not any(active.equipment.intersection(layout["equipment"])
                                                            for layout in self.free.values()):
                            issue = "required_equipment"
                        elif self.free and row_length:
                            issue = "dimensions"
                        explanation = RESTRICTIONS.get(issue, "The remaining pieces need more compatible weight and volume in a position.")
                        raise PackingError(f"AWB {item['awb']} does not fit the remaining ULD position envelopes. {explanation}",
                                           item["awb"], failure)
                    pos, equipment, limits, count = choice
                    if tare_room is not None:
                        tare_room -= limits["tare_lbs"]
                        if tare_room < 0:
                            raise TrialOverPayload
                    p = self._open(pos, equipment, limits, key, source, item, reason, verified_dims)
                    if reason == "unverified_handling":
                        p["consolidation_detail"] = handling_review(item, source, codes)
                    elif reason == "special_handling":
                        remaining = codes - conditional.cleared if conditional else codes
                        p["consolidation_detail"] = " ".join(RESTRICTIONS[name] for name, marks in SPECIAL_REASONS
                                                            if remaining & marks)
                    if active:
                        p["compatibility_group"] = uld_compatibility.describe(active.group)
                    if row_length:
                        p["floor_run_left_cm"] = max(REFERENCE["equipment"][equipment]["base_in"]) * 2.54
                        p["package_run_cm"] = active.footprint[0]
                if row_length:
                    p["floor_run_left_cm"] -= row_length
                if final and key is not None:
                    self.destinations[p["pos"]] |= {final}
                    if onward:
                        self.onward_targets[p["pos"]] |= {onward}
                chunk = weight if count == pieces else (weight * count / pieces).quantize(Decimal("0.000001"), rounding="ROUND_DOWN")
                cube_part = unit_cube if count == pieces else shares(unit_cube, [Decimal(count), Decimal(pieces - count)])[0]
                self._place(p, item, source, chunk, cube_part, count, codes)
                if dg_entry:
                    self.d["dg"].append(dict(dg_entry, pos=p["pos"], awb=item["awb"]))
                    dg_entry = None
                weight -= chunk
                unit_cube -= cube_part
                pieces -= count

    def room(self):
        open_uld_space = None
        if not self.free:
            positions = self.d["positions"]
            open_uld_space = {key: [self._open_space(positions[i]) for i in group]
                              for key, group in self.groups.items()}
        return dict(positions=len(self.free), max_unit_lbs=None, physically_available_lbs=None,
                    open_uld_space=open_uld_space, across_awbs=self.across, unload=self.unload)


def dimension_fits(dims, equipment, layout):
    if not dims:
        return True
    spec = REFERENCE["equipment"].get(equipment)
    if not spec or not spec["base_in"] or not layout.get("height_in"):
        return False
    length, width = sorted(spec["base_in"], reverse=True)
    # Upright verified dimensions may be turned on the floor; do not assume
    # a package can be tipped to clear an aircraft door or a tapered contour.
    return isinstance(dims, (tuple, list)) and all(
        isinstance(dim, (tuple, list)) and len(dim) == 3 and all(type(value) in (int, float) for value in dim)
        and 0 < max(dim[:2]) <= 2.54 * length
        and 0 < min(dim[:2]) <= 2.54 * width and 0 < dim[2] <= 2.54 * layout["height_in"]
        for dim in dims)


def retained_units(dispatch, awb):
    """Capture physical units with the existing atomic flight-arrival evidence."""
    positions = [p for p in dispatch.get("positions", ()) if any(a["awb"] == awb for a in p.get("allocations", ()))]
    if not positions:
        return {}
    return dict(uld_buildup={
        "positions": positions,
        "version": dispatch.get("uld_catalogue_version"),
        "deck": dispatch["deck"],
        "compartments": dispatch.get("uld_compartment_limits"),
        "limits": {p["pos"]: dispatch["uld_position_limits"][p["pos"]] for p in positions
                   if p["pos"] in dispatch.get("uld_position_limits", {})},
        "dg": [entry for entry in dispatch.get("dg", ()) if entry["awb"] == awb],
    })


def restore_buildup(dispatch, items):
    """Continue verified technical-stop cargo in its original positions."""
    from copy import deepcopy

    retained = [item.get("uld_buildup") for item in items]
    if not any(retained):
        return False  # Committed pre-buildup rotations continue under their original dispatcher.
    if not all(retained):
        raise ValueError("The retained through cargo has incomplete ULD custody evidence.")
    first = retained[0]
    positions, limits, dg = {}, {}, []
    for snapshot_data in retained:
        if (snapshot_data["version"] != first["version"] or snapshot_data["deck"] != first["deck"]
                or snapshot_data.get("compartments") != first.get("compartments")):
            raise ValueError("Retained cargo has inconsistent aircraft loading records.")
        for p in snapshot_data["positions"]:
            if p != positions.setdefault(p["pos"], p):
                raise ValueError("Retained cargo has conflicting physical ULD records.")
        limits.update(snapshot_data["limits"])
        dg.extend(snapshot_data["dg"])
    built = list(positions.values())
    awbs = {line["awb"] for p in built for line in p["allocations"]}
    if awbs != {item["awb"] for item in items} or dispatch["positions"]:
        raise ValueError("The retained physical ULDs must continue intact and without new cargo.")
    dispatch.update(positions=deepcopy(built), dg=deepcopy(dg), deck=deepcopy(first["deck"]),
                    uld_position_limits=deepcopy(limits), retained_buildup=True)
    if first["version"]:
        dispatch["uld_catalogue_version"] = first["version"]
    if first.get("compartments"):
        dispatch["uld_compartment_limits"] = deepcopy(first["compartments"])
    return True
