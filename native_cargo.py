"""Handling models for newly built PAC simulation warehouse orders."""

import hashlib
import re

import electronics_classification as electronics
import uld_compatibility as compatibility


VERSION = "uld-01c2-v1"
FIELD = "native_handling"
SOURCE = "pac_simulated_catalogue"
FIT_FIELDS = ("shc", "handling", "packaging_state", "temperature_review",
              "electronics_classification", "required_uld", "dg", "dg_entry", "verified_piece_dimensions_cm")

# Thermal choices describe the actual package and product selected for this
# synthetic AWB. Published commercial denominations and density stay on the AWB.
ROOM = ("room", (15, 25))
CHILLED = ("chilled", (2, 8))
PRODUCE = ("produce", (2, 7))
SEAFOOD = ("seafood", (0, 4))
FLOWERS = ("flowers", (2, 5))
FROZEN = ("frozen", (-30, -18))

THERMAL_PROFILES = {
    "semis": ROOM, "fab_tools": ROOM, "medicines": ROOM,
    "vaccines": CHILLED, "biologics": CHILLED, "reagents": CHILLED,
    "produce": PRODUCE, "flowers": FLOWERS, "seafood": SEAFOOD, "premium_seafood": SEAFOOD,
    "meat": CHILLED, "dairy": CHILLED, "wine": ROOM, "confectionery": ROOM,
}
THERMAL_TEMPLATES = {
    "Semiconductor wafers": ROOM,
    "Semiconductor production equipment": ROOM,
    "Semiconductor manufacturing equipment": ROOM,
    "Lithography tool modules in shock-isolated crates": ROOM,
    "Pharmaceuticals, +2/+8 °C active containers": CHILLED,
    "Test kits and reagents": CHILLED,
    "Human plasma and blood products, frozen": FROZEN,
    "Frozen plasma on dry ice": FROZEN,
    "Blood products on dry ice": FROZEN,
    "Fresh seafood on ice": SEAFOOD,
    "Fresh produce": PRODUCE,
    "Fresh-cut flowers": FLOWERS,
    "Chilled meat and dairy": CHILLED,
    "Wine in insulated pallet covers": ROOM,
    "Fine wine in temperature-controlled cases": ROOM,
    "Temperature-controlled medicines": ROOM,
    "Emergency medicines": ROOM,
    "Blood platelets at room temperature": ("platelets", (20, 24)),
    "Plasma in temperature-controlled containers": CHILLED,
    "Insulin in active +2/+8 °C containers": CHILLED,
    "Vaccines in active +2/+8 °C containers": CHILLED,
    "Veterinary vaccines in active +2/+8 °C containers": CHILLED,
    "Antivenom in cool boxes": CHILLED,
    "Live lobsters in chilled boxes": SEAFOOD,
    "Live crab in chilled tanks": SEAFOOD,
    "Fresh truffles in chilled boxes": CHILLED,
    "Fresh fruit in ventilated cartons": PRODUCE,
    "Fresh-cut roses": FLOWERS,
    "Fresh-cut tulips": FLOWERS,
    "Peach blossom branches": FLOWERS,
    "Potted orchids and kumquat trees": FLOWERS,
    "Gourmet foods: cured meats and specialties": CHILLED,
    "Aged cheese wheels": CHILLED,
    "Chocolate in insulated pallets": ROOM,
    "Fresh salmon on ice": SEAFOOD,
    "Penguins in chilled IATA LAR crates, keepers aboard": ("chilled_animal_crates", (2, 8)),
    "Artworks in climate-controlled crates, couriers aboard": ROOM,
    "Ancient artifacts in shock-logged crates, couriers aboard": ROOM,
    "Sculptures and paintings in shock-logged crates": ROOM,
}
PASSIVE_FOOD = frozenset({
    "Foodstuffs", "Emergency food rations", "Bottled drinking water", "Beaujolais Nouveau wine, palletized",
})
ACTIVE_TEMPLATES = frozenset({
    "Insulin in active +2/+8 °C containers", "Vaccines in active +2/+8 °C containers",
    "Veterinary vaccines in active +2/+8 °C containers", "Plasma in temperature-controlled containers",
})
CLOSED_CHILLED_FOOD = {"produce", "seafood", "premium_seafood", "meat", "dairy"}
CHILLED_FOOD_TEMPLATES = frozenset({
    "Fresh produce", "Fresh fruit in ventilated cartons", "Fresh seafood on ice",
    "Gourmet foods: cured meats and specialties", "Aged cheese wheels", "Chilled meat and dairy",
})
SENSITIVE = frozenset({"HEA", "BIG", "FRA", "AVI", "HUM", "LHO", "HEG", "WET", "PEF"})
BATTERY_PRODUCTS = {
    "handsets": ("Handsets", "Handsets shipped without cells"),
    "portable_computers": ("Laptops or tablets", "Laptops or tablets shipped without batteries"),
    "gaming_devices": ("Gaming devices", "Mains-powered consoles or wired controllers"),
    "cameras": ("Camera equipment", "Camera bodies and optics, batteries removed"),
    "precision_instruments": ("Precision electronics", "Mains-powered precision instruments"),
    "assorted_devices": ("Assorted electronics", "Wired displays, peripherals and accessories"),
}
FIXED_DG = {
    "installed_battery_review": ("Equipment containing modeled lithium-ion batteries", "contained_declared", "rli"),
    "packed_battery_review": ("Equipment packed with separate modeled lithium-ion batteries", "packed_declared", "rli_pack"),
    "standalone_battery_review": ("Standalone modeled lithium-ion batteries", "standalone_declared", "rli0"),
}
PACKED_WITH_SEPARATE = re.compile(r"\b(?:with separate batteries|batteries shipped alongside)\b", re.I)
RECOGNIZED_DECLARATIONS = {
    ("UN3481", "Lithium ion batteries contained in equipment"): "contained_declared",
    ("UN3481", "Lithium ion batteries packed with equipment"): "packed_declared",
    ("UN3480", "Lithium ion batteries"): "standalone_declared",
    ("UN2794", "Batteries, wet, filled with acid"): "wet_declared",
}


def model(data):
    value = data.get(FIELD)
    if isinstance(value, dict) and value.get("version") == VERSION and value.get("source") == SOURCE:
        return value
    return None


def electronics_model(label, record, seed, declaration, description):
    if label == "Automotive batteries requiring classification":
        return "Wet lead-acid starter batteries", "wet_declared", "acid"
    if not record:
        return None
    variant = record["variant"]
    if declaration and (battery := RECOGNIZED_DECLARATIONS.get((declaration.get("un"), declaration.get("name")))):
        return declaration["name"], battery, None
    if label == "Consumer electronics" and PACKED_WITH_SEPARATE.search(description):
        return FIXED_DG["packed_battery_review"]
    if variant in FIXED_DG:
        return FIXED_DG[variant]
    if variant in BATTERY_PRODUCTS:
        product, battery_free = BATTERY_PRODUCTS[variant]
        # Independent of the commercial RNG. Most generic devices use the
        # battery-free packaging choice. Explicit battery labels never do.
        if variant in ("handsets", "portable_computers") and hashlib.sha256(seed.encode()).digest()[0] % 4 == 0:
            return product + " with modeled installed batteries", "contained_declared", "rli"
        return battery_free, "none", None
    return record["product"], record["battery"], None


def battery_confirmed(data, unit):
    """Require matching new classifications and the original unit declaration."""
    profile, unit_profile = model(data), model(unit)
    record = unit.get("electronics_classification")
    if not profile or unit_profile != profile or record != data.get("electronics_classification") or not isinstance(record, dict):
        return False
    entry = unit.get("dg_entry")
    marks = unit.get("shc")
    if (not isinstance(entry, dict) or not isinstance(marks, (tuple, list))
            or entry.get("imp") != unit.get("dg") or entry.get("imp") not in marks):
        return False
    un, name = entry.get("un"), entry.get("name")
    declared = RECOGNIZED_DECLARATIONS.get((un, name)) if isinstance(un, str) and isinstance(name, str) else None
    return declared is not None and declared == record.get("battery") == profile.get("battery")


def _battery_declaration(key, unit):
    from dispatch import DG

    spec = DG[key]
    # Model a single declared component mass inside the existing gross piece
    # group. Use the catalogue range where the unit has that much mass.
    net_kg = round(min(spec["qty"][0], unit["weight_lbs"] * .45359237 / 4), 3)
    return dict(un=spec["un"], name=spec["name"], cls=spec["cls"], sub=spec.get("sub", ""), imp=spec["imp"],
                pieces=1, net=f"{net_kg:g} kg", pos=unit["pos"], awb=unit["awb"], cao=key == "rli0")


def _record_geometry(units, groups):
    """Assign the AWB's generated size groups to the matching piece counts."""
    if not groups or sum(group["n"] for group in groups) != sum(unit["pieces"] for unit in units):
        return False
    remaining = 0
    for unit in units:
        geometries = []
        pieces = unit["pieces"]
        while pieces:
            if not remaining:
                group, *groups = groups
                dimensions = [group[key] for key in ("l", "w", "h")]
                remaining = group["n"]
            consumed = min(pieces, remaining)
            pieces -= consumed
            remaining -= consumed
            geometries.append(dimensions)
        unit.setdefault("verified_piece_dimensions_cm", geometries)
    return True


def complete(data, units, seed, *, authored=False, description=""):
    """Finish a new order's evidence after its original commercial admission."""
    from shipments import HANDLING

    before = [_fit_fields(row) for row in (data, *units)]
    reference = data.get("warehouse_classification") or {}
    label = reference.get("contents", data["contents"])
    doc = data["awb_doc"]
    profile_id = data.get("commodity_id")
    codes = set(data.get("shc", ()))
    declared = [unit["dg_entry"] for unit in units if unit.get("dg_entry")]
    prior_electronics = data.get("electronics_classification")
    product, battery, dg = electronics_model(
        label, prior_electronics, seed, declared[0] if declared else None, "" if authored else description,
    ) or (data["contents"], None, None)
    temperature = THERMAL_TEMPLATES.get(label) or THERMAL_PROFILES.get(profile_id)
    split_temperature = label == "Chilled and frozen food for resorts"
    if "HEG" in codes:
        temperature = ("hatching_eggs", (15, 20))
    active = label in ACTIVE_TEMPLATES or (authored and label == "Pharmaceuticals, +2/+8 °C active containers")
    special = codes & SENSITIVE
    equipment = "RAP" if active else None
    geometry = "Generated AWB piece dimensions" if codes & compatibility.PHYSICAL_CODES and (
        _record_geometry(units, doc.get("dims"))) else None
    security = "Dedicated controlled custody" if "VAL" in codes else None
    state = "equipment" if data.get("non_commercial") else "dedicated" if active or special or security else "repackable"
    evidence = None
    if not (declared or dg or state != "repackable" or data.get("customer_ref")):
        evidence = _co_load(data, label, codes, temperature)
    # Resolve only the old placeholder emitted for the generated battery or
    # refrigeration choice. An independently declared DG line remains intact.
    if not declared and (battery or temperature and data.get("temperature_review")):
        codes.discard("DGR")
    if temperature or split_temperature:
        data.pop("temperature_review", None)
    if "DGR" in codes:
        review = "The selected template has an unresolved dangerous-goods declaration."
    elif data.get("temperature_review") or (not (temperature or split_temperature)
                                           and codes & {"CRT", "COL", "PIL", "PES", "PEF"}):
        review = "The template does not specify a supported temperature range."
    else:
        review = None
    new_declarations = [_battery_declaration(dg, unit) for unit in units] if dg and not declared else []
    codes.update(entry["imp"] for entry in new_declarations)
    record = None
    if battery and battery not in {"unknown", "contained_unverified", "packed_unverified", "standalone_unverified"}:
        record = dict(version=VERSION, source=SOURCE, variant=(prior_electronics or {}).get("variant", "automotive_battery"),
                      product=product, battery=battery, security="controlled" if security else "standard")
        data["electronics_classification"] = record
    profile = dict(version=VERSION, source=SOURCE, product=product, battery=battery, security=security,
                   packaging=doc.get("packaging"), packaging_state=state, required_uld=equipment,
                   temperature_profile=temperature[0] if temperature else None,
                   required_c=list(temperature[1]) if temperature else None, active=active,
                   geometry=geometry, policy_version=compatibility.VERSION, review=review)
    if temperature:
        name, (low, high) = temperature
        doc["temp"] = f"{low:+} to {high:+} °C · " + ("modeled active control" if active else "simulated package")
        if reference.get("packaging") == "Refrigeration and packaging to be confirmed":
            doc["packaging"] = "Dedicated insulated frozen shipper" if name == "frozen" else "Qualified insulated cartons"
            profile["packaging"] = doc["packaging"]
    elif split_temperature:
        profile.update(temperature_profile="separate_chilled_and_frozen_packs",
                       temperature_bands={"chilled": [0, 4], "frozen": [-30, -18]})
        doc["temp"] = "Separate sealed packs · chilled 0 to +4 °C · frozen −30 to −18 °C"
    data.update({FIELD: profile}, packaging_state=state)
    if equipment:
        data["required_uld"] = equipment
    if evidence:
        data[compatibility.EVIDENCE] = evidence
    if not codes:
        codes.add("GEN")
    data["shc"] = sorted(codes)
    for index, unit in enumerate(units):
        unit.update({FIELD: profile}, packaging_state=state)
        unit_codes = (set(unit.get("shc", ())) & codes) | (codes - {"RMD", "RLI", "RNG", "RCM", "RXG", "RFL", "RRY", "ICE"})
        if equipment:
            unit["required_uld"] = equipment
        if evidence:
            unit[compatibility.EVIDENCE] = evidence
        if record:
            unit["electronics_classification"] = record
        if new_declarations:
            entry = new_declarations[index]
            unit.update(dg=entry["imp"], dg_entry=entry)
            unit_codes.add(entry["imp"])
        unit["shc"] = sorted(unit_codes or {"GEN"})
    data["handling"] = [HANDLING[code] for code in data["shc"] if code in HANDLING]
    notes = [*data["handling"]]
    if temperature or split_temperature:
        notes.append(doc["temp"])
    if review:
        notes.append(review)
    doc["handling_info"] = " ".join(notes) or "NO SPECIAL HANDLING. STACKABLE."
    if before != [_fit_fields(row) for row in (data, *units)]:
        data["stock_fit_reference"] = before


def _fit_fields(row):
    return {key: row[key] for key in FIT_FIELDS if key in row}


def stock_fit(data, units):
    """Use the original sizing envelope when old admission counts waiting stock."""
    reference = data.get("stock_fit_reference")
    if (not model(data) or not isinstance(reference, list) or len(reference) != len(units) + 1
            or not all(isinstance(row, dict) for row in reference)):
        return data, units

    def restore(row, original):
        return {**{key: value for key, value in row.items() if key not in FIT_FIELDS and key != FIELD}, **original}

    return restore(data, reference[0]), [restore(row, original) for row, original in zip(units, reference[1:])]


def _co_load(data, label, codes, thermal):
    prefix = dict(version=compatibility.VERSION, source=SOURCE)
    marks = codes & compatibility.TEMPERATURE_CODES
    if thermal and thermal[0] in compatibility.TEMPERATURE:
        name, bounds = thermal
        _, packaging, supported, _ = compatibility.TEMPERATURE[name]
        if marks and marks <= supported:
            evidence = dict(prefix, temperature_profile=name, required_c=list(bounds), packaging=packaging,
                            package_model=data["awb_doc"].get("packaging"), active=False, refrigerant="none")
            food = data.get("commodity_id") in CLOSED_CHILLED_FOOD or label in CHILLED_FOOD_TEMPLATES
            if food:
                evidence["food"] = "closed_food_only"
            if name == "room" and "EAT" in codes and (data.get("commodity_id") in {"wine", "confectionery"} or
                                                      label in ("Wine in insulated pallet covers", "Chocolate in insulated pallets")):
                evidence["food"] = "closed_room_food_only"
            return evidence
    if codes == {"EAT"} and (data.get("warehouse_classification", {}).get("packaged_food") or label in PASSIVE_FOOD):
        return dict(prefix, packaging="closed_dry_carton", food="shelf_stable_closed")
    return None
