"""Export the ULD restriction and complete catalogue inventory for review."""
import argparse
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import dispatch
import shipments
import uld_compatibility as policy
import uld_load


SOURCES = {
    "sealed": ("Individual prebuilt ULD identity and seals", "Keep intact"),
    "dedicated": ("Dedicated packaging, equipment, non-commercial or contract stock", "Keep separate"),
    "required_equipment": ("Explicit requested ULD or recorded active container", "Require the matching position envelope"),
    "dangerous_goods": ("All declared DG and authoritatively assigned NOTOC positions", "Keep separate"),
    "special_handling": ("All supported non-ordinary handling families", "Replace blanket treatment only for validated groups"),
    "unverified_handling": ("Unknown markings, contradictory stored instructions, battery or DG review", "Recognize exact generated duplicates and retain other review"),
    "security": ("VAL and documented monitored custody", "Allow matching controlled group only in qualified enclosed equipment"),
    "temperature": ("CRT, COL, PIL, PEF, PES and declared thermal PER", "Require a validated shared operating band, package and equipment"),
    "perishable_food": ("EAT, temperature-specific perishables and packaged foods", "Separate food-only classes and approved temperature groups"),
    "heavy_piece": ("HEA individual weights and restraint", "Allow only a documented distributed, individually restrained floor row"),
    "oversized": ("BIG envelope, contour and restraints", "Require every piece to fit the calibrated envelope and verified floor row"),
    "fragile": ("FRA packaging, restraints and no-stack protection", "Require a verified upright floor row"),
    "controlled_handling": ("AVI, HEG, HUM, LHO and WET", "Keep separate"),
    "external_custody": ("Interline inbound, ACMI, unverified partners or later handoff authority", "Require native screened custody for the existing future-handoff exception"),
    "pilot_hold": ("Freight with an active pilot hold", "Keep separate"),
    "dimensions": ("Verified piece dimensions", "Keep separate unless the explicit physical group can share without stacking"),
    "indivisible": ("Indivisible shipment or handling unit", "Keep separate"),
    "unknown_packaging": ("Unknown or non-repackable package state", "Keep separate pending source evidence"),
    "unknown_volume": ("Unverified AWB cube", "Keep separate pending source evidence"),
    "temperature_review": ("Unverified actual product-specific conditions", "Keep separate pending source evidence"),
    "compatibility_review": ("Invalid, conflicting or unqualified compatibility profile", "Keep separate pending source evidence"),
    "unknown_unloading": ("Missing common commercial unloading point", "Keep separate pending routing evidence"),
    "retained": ("Technical stop with a retained onboard ULD", "Preserve complete committed buildup"),
    "intact_transfer": ("Complete commercial inbound transfer matched under established conditions", "Carry intact"),
    "packing_policy": ("Separate allocation in an offline comparison mode", "Keep the comparison control"),
    "legacy_load": ("Committed load without current packing metadata", "Preserve the saved load"),
    "volume_full": ("Calibrated ULD and position cube", "Enforce"),
    "weight_full": ("Calibrated ULD and position gross weight", "Enforce"),
    "aircraft_weight": ("Payload, deck weight, compartment and balance constraints", "Enforce"),
    "aircraft_volume": ("Total modeled aircraft cube", "Enforce"),
    "footprint_full": ("Committed footprint in a validated no-stack row", "Enforce"),
}


def disposition(code):
    if code in uld_load.DG_REVIEW_CODES:
        return "Dedicated with NOTOC when declared; otherwise review if evidence is missing or conflicting"
    if code in uld_load.ORDINARY_CODES:
        return "Ordinary, subject to other markings, custody, package and physical constraints"
    reasons = [reason for reason, codes in uld_load.SPECIAL_REASONS if code in codes]
    if reasons:
        return " / ".join(SOURCES[reason][1] for reason in reasons)
    return "Review an unmodeled or contradictory marking"


def build():
    source = ROOT / "docs" / "uld-01b4" / "catalogue_audit.py"
    spec = spec_from_file_location("uld01b4_catalogue_inventory", source)
    previous = module_from_spec(spec)
    spec.loader.exec_module(previous)
    assert set(SOURCES) == set(uld_load.RESTRICTIONS)
    rows = list(previous.inventory())
    codes = sorted(uld_load.KNOWN_HANDLING | dispatch.SHC_NAMES.keys() | shipments.HANDLING.keys()
                   | {code for row in rows for code in row["handling"]})
    return dict(
        version=policy.VERSION,
        restrictions=[dict(code=code, origin=("uld_load.Buildup / consolidation_space" if code in (
            "volume_full", "weight_full", "aircraft_weight", "aircraft_volume", "footprint_full",
            "unknown_unloading", "intact_transfer", "retained", "packing_policy", "legacy_load")
            else "uld_load.restriction_reasons"), affected=family, disposition=decision,
            operator_evidence=uld_load.RESTRICTIONS[code]) for code, (family, decision) in SOURCES.items()],
        handling={code: dict(label=dispatch.SHC_NAMES.get(code, code), policy=disposition(code)) for code in codes},
        temperature={name: dict(operating_c=bounds, package=package, codes=sorted(marks), equipment=sorted(equipment))
                     for name, (bounds, package, marks, equipment) in policy.TEMPERATURE.items()},
        catalogue=[dict(row, current_policy={code: disposition(code) for code in row["handling"]}) for row in rows],
        combination_rule="Apply independent restrictions cumulatively. Unknown flags or missing evidence keep the unit separate.",
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    with args.output.open("w", encoding="utf-8") as stream:
        json.dump(build(), stream, ensure_ascii=False, indent=2)
        stream.write("\n")
