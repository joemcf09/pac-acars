"""Export the PAC catalogue inventory and the ULD-01B.4 review dispositions."""
import csv
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import cargo_themes
import commodity_catalog as catalogue
import dispatch
import shipments
import uld_load


COLD = {"PIL", "COL", "CRT", "PER", "PEF", "PES"}
SECURITY = {"VAL", "HUM", "LHO"}
DESCRIBED_SECURITY = ("escorted", "under escort", "under seal", "courier aboard", "on loan")
SOURCES = {
    "dg": "ICAO Doc 9284; IATA DGR; 49 CFR 173.217 and 175.900 where applicable",
    "cold": "IATA TCR and PCR; Lufthansa Cargo Perishables",
    "security": "Lufthansa Cargo Conditions of Carriage, April 2025",
    "equipment": "IATA ULDR; PAC ULD and aircraft configuration references",
    "heavy": "SHGM Kargo Hizmetleri §3.7.7; PAC aircraft and position reference",
}
PROSPECTIVE = {
    "Luxury goods": "Remove automatic VAL and simulated escort paperwork for ordinary warehouse cartons.",
    "Luxury leather goods": "Separate simulated commercial value and service from declared security handling.",
    "Industrial machinery": "Retain HEA for modeled heavy individual pieces and verified special requirements.",
    "Fresh produce": "Replace inferred universal holding temperature with a product-specific review flag.",
}
PROFILE_CORRECTIONS = {"luxury", "machinery", "produce", "specialty_food", "beverages"}
ELECTRONICS = {"electronics", "telecom", "servers", "semis", "fab_tools"}


def review(label, codes, dg, provenance, profile=None):
    codes = set(codes)
    if profile in ELECTRONICS or ("ELI" in codes and dg in (None, "rli")):
        return "Additional evidence required", "ULD-01B.2 owns the electronics integration.", SOURCES["dg"]
    if profile in ("specialty_food", "beverages"):
        return ("Corrected compatibility-policy defect", "New evidenced shelf-stable packs may share with the same class at the same unload.",
                SOURCES["cold"])
    if profile in PROFILE_CORRECTIONS or provenance == "legacy-keyword" and label in PROSPECTIVE:
        reason = PROSPECTIVE[label]
        return ("Corrected classification defect", reason,
                SOURCES["security" if "VAL" in codes else "heavy" if "HEA" in codes else "cold"])
    if provenance == "legacy-keyword" and label in shipments.LEGACY_REFRIGERANT_TEMPLATES:
        return ("Corrected classification defect", "Generic warehouse match cannot establish dry ice or active equipment. Retain a review flag.",
                SOURCES["dg"] + "; " + SOURCES["cold"])
    if dg and (provenance in ("versioned-profile", "authored-theme") or label not in shipments.LEGACY_REFRIGERANT_TEMPLATES):
        return ("Intentionally conservative restriction retained", "Retain PAC's modeled declaration. Confirm the exact product and carrier conditions.",
                SOURCES["dg"])
    if codes & COLD:
        return ("Additional evidence required", "Record the actual range, cooling package, co-load and equipment conditions.",
                SOURCES["cold"])
    if codes & SECURITY:
        if any(word in label.casefold() for word in DESCRIBED_SECURITY) or profile in ("bullion", "valuables"):
            return ("Intentionally conservative restriction retained", "Dedicated custody or documented escort is modeled.", SOURCES["security"])
        return ("Additional evidence required", "Retain the handling pending independent security and custody evidence.", SOURCES["security"])
    if codes & {"HEA", "BIG"}:
        return ("Intentionally conservative restriction retained", "Retain physical and restraint assessment pending verified dimensions and weights.",
                SOURCES["heavy"])
    if codes - uld_load.ORDINARY_CODES or profile in ("empty_uld", "company_equipment"):
        return ("Intentionally conservative restriction retained", "Use the recorded specialized handling or protected equipment.",
                SOURCES["equipment"])
    return "Verified appropriate", "Ordinary within PAC's modeled description and packaging evidence.", SOURCES["equipment"]


def record(identity, label, codes, dg, provenance, *, packaging=None, density=None, aliases=(), temperature=None,
           profile=None, units=None, match=None):
    disposition, review_note, evidence = review(label, codes, dg, provenance, profile)
    return dict(identifier=identity, description=label, version=catalogue.VERSION,
                provenance=provenance, aliases=aliases, matching=match, packaging=packaging, density_kg_m3=density,
                piece_model="Equal-weight modeled pieces within a warehouse unit group" if codes else "Inherits matched cargo",
                authored_unit_cap=units, handling=codes, declaration=dispatch.DG.get(dg),
                temperature=temperature or ("Product-specific handling required" if set(codes) & COLD else None),
                security="Declared or pending evidence" if set(codes) & SECURITY else None,
                equipment="Dedicated equipment" if profile in ("empty_uld", "company_equipment") else
                "Protect the configured unit" if "ACTIVE TEMPERATURE" in (packaging or "").upper() else None,
                restriction="See handling and compatibility matrices" if codes or dg else "Inherits matched cargo",
                disposition=disposition, supporting_evidence=evidence, review=review_note)


def inventory():
    for key, profile in catalogue.PROFILES.items():
        yield record(key, profile["name"], profile["handling"], profile.get("dg"), "versioned-profile",
                     aliases=profile["aliases"], packaging=profile["packaging"], density=profile["density_kg_m3"],
                     temperature=profile["temperature"], profile=key, match="Exact name, then longest matching alias")
    for index, entry in enumerate(dispatch.CATALOG, 1):
        name, codes, dg, *units = entry["item"]
        _, _, pack, density = shipments._goods(name)
        yield record(f"legacy:{index}", name, codes, dg, "legacy-keyword", packaging=pack, density=density,
                     aliases=entry["keys"], units=units[0] if units else None,
                     match={key: entry[key] for key in ("not", "needs", "with") if key in entry})
    for family, table in (("job", cargo_themes.JOB), ("urgent", cargo_themes.URGENT), ("short", cargo_themes.SHORT)):
        for theme, definition in table.items():
            for index, (name, codes, dg, units, _, _, pack, density) in enumerate(definition["items"], 1):
                yield record(f"{family}:{theme}:{index}", name, codes, dg, "authored-theme",
                             packaging=pack, density=density, units=units, match="Theme overrides matching")
    for index, (keys, _, label, package, density) in enumerate(catalogue.LEGACY["GOODS"], 1):
        row = record(f"legacy:goods:{index}", label, [], None, "legacy-document", aliases=keys, packaging=package, density=density,
                     match="First matching goods row; theme description takes precedence")
        if any(word in package.casefold() for word in ("dry ice", "sealed", "active", "steel frame", "un-specification")):
            row.update(disposition="Additional evidence required", review="Packaging text does not independently prove DG, a seal or equipment identity.")
        yield row
    for alias, target in catalogue.LEGACY["PACKAGED_ALIASES"].items():
        _, label, pack, density = shipments._goods(target)
        yield record(f"legacy:alias:{alias}", label, [], None, "packaging-alias", aliases=[alias],
                     packaging=pack, density=density, match=target)
    _, label, package, density = catalogue.LEGACY["GENERAL_GOODS"]
    yield record("legacy:goods:fallback", label, [], None, "legacy-fallback", packaging=package, density=density)
    for index, (label, codes, dg) in enumerate(dispatch.GENERAL, 1):
        yield record(f"legacy:ordinary:{index}", label, codes, dg, "legacy-fallback")


def main():
    path = Path(__file__).with_name("commodity-audit.csv")
    rows = list(inventory())
    assert len({row["identifier"] for row in rows}) == len(rows)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, rows[0].keys(), lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({key: json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list, tuple)) else value
                             for key, value in row.items()})
    equipment = {}
    for key, definition in uld_load.REFERENCE["equipment"].items():
        special = key in ("RKN", "RAP", "COMPACT")
        equipment[key] = dict(reference=definition, disposition=(
            "Intentionally conservative restriction retained" if special else "Verified appropriate"
        ), review=(
            "Require the declared equipment, compatible aircraft position and retained identity. "
            "Additional equipment approval and operating evidence is needed outside PAC's modeled configuration."
            if special else "Use configured position limits, tare and equipment identity as documented by PAC."
        ))
    path.with_name("equipment-audit.json").write_text(json.dumps(dict(
        catalogue_version=uld_load.VERSION, source=SOURCES["equipment"], equipment=equipment
    ), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
