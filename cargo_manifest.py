"""Quantity and identity checks shared by warehouse audit and flight packing."""

from decimal import Decimal
import math

from electronics_classification import VARIANTS
import native_cargo

def weight(value):
    """Interpret stored JSON/SQLite quantities as decimal pounds, without per-unit rounding."""
    if type(value) not in (int, float) or type(value) is float and not math.isfinite(value):
        return None
    return Decimal(str(value))


def pounds(value):
    return int(value) if value == value.to_integral_value() else float(value)


def total(values):
    return pounds(sum((weight(value) for value in values), Decimal(0)))


def handling_document(data):
    """Expose the operational handling fields from the retained AWB."""
    doc = data.get("awb_doc") or {}
    result = {name: doc[name] for name in ("temp", "handling_info") if isinstance(doc.get(name), str) and doc[name]}
    native = native_cargo.model(data)
    if native:
        result.update(native=native.get("product"), provenance="PAC simulated catalogue")
        for name in ("battery", "security", "required_uld", "review"):
            if isinstance(native.get(name), str) and native[name]:
                result[name] = native[name]
        return result
    classification = data.get("electronics_classification")
    if isinstance(classification, dict) and isinstance(classification.get("variant"), str):
        if profile := VARIANTS.get(classification["variant"]):
            result["electronics"] = profile[0]
    return result


def load_weights(manifest, commercial=None):
    """Read the physical dispatch and billing quantities without estimating missing historical tare."""
    totals = (manifest or {}).get("totals") or {}
    if totals.get("uld_tare_lbs") is None or totals.get("loaded_payload_lbs") is None:
        return None
    terms = {line["id"]: line["terms"] for line in (commercial or {}).get("lines", ()) if line.get("terms")}
    chargeable = [(terms.get(s.get("shipment_id")) or s.get("awb_doc") or {}).get("chargeable_kg",
                  (s.get("awb_doc") or {}).get("chg_kg")) for s in manifest.get("shipments", ())
                  if not s.get("non_commercial")]
    return dict(net_freight_lbs=totals["weight_lbs"], uld_tare_lbs=totals["uld_tare_lbs"],
                loaded_payload_lbs=totals["loaded_payload_lbs"],
                chargeable_kg=total(chargeable) if all(weight(kg) is not None for kg in chargeable) else None)


def positive(value):
    amount = weight(value)
    return amount if amount is not None and amount > 0 else None


def piece_count(value):
    return type(value) is int and value > 0


def inspect(item):
    """Return AWB-level discrepancies and the independently summed unit quantities."""
    data = item.get("data")
    if not isinstance(data, dict):
        data = {}
    findings = {}

    def differs(code, expected, found):
        findings[code] = {"expected": expected, "found": found}

    awb, sid = item["awb"], item["id"]
    for key, expected in (("awb", awb), ("shipment_id", sid), ("cargo_source_awb", item.get("source_awb"))):
        if expected is not None and data.get(key) is not None and data[key] != expected:
            differs(key, expected, data[key])

    for key in ("origin", "destination", "shipper", "consignee", "awb_doc", "interline"):
        if data.get(key) is not None and not isinstance(data[key], dict):
            differs("metadata_" + key, "object", data[key])
    for key in ("contents", "service"):
        if data.get(key) is not None and not isinstance(data[key], str):
            differs("metadata_" + key, "text", data[key])
    doc = data.get("awb_doc")
    if isinstance(doc, dict) and doc.get("vol_m3") is not None and positive(doc["vol_m3"]) is None:
        differs("volume_m3", "positive cubic metres", doc["vol_m3"])

    gross = item.get("gross_weight_lbs", data.get("weight_lbs"))
    pieces = item.get("pieces", data.get("pieces"))
    gross_weight = weight(gross)
    stored_weight = positive(data.get("weight_lbs"))
    if gross_weight is None or gross_weight <= 0:
        differs("gross_weight", "positive pounds", gross)
    if not piece_count(pieces):
        differs("piece_count", "positive whole pieces", pieces)
    if stored_weight is None or stored_weight != gross_weight:
        differs("metadata_weight", gross, data.get("weight_lbs"))
    if not piece_count(data.get("pieces")) or data["pieces"] != pieces:
        differs("metadata_pieces", pieces, data.get("pieces"))

    units = data.get("unit_details")
    if not isinstance(units, list) or not units:
        differs("missing_units", "stored unit manifest", None)
        return findings, None, None
    unit_weights, unit_pieces, positions, identifiers = [], [], set(), set()
    legacy_alias = item.get("source_awb") if data.get("order") and not data.get("unified_persistent_cargo") else None
    for index, unit in enumerate(units, start=1):
        if not isinstance(unit, dict):
            findings.setdefault("invalid_unit", []).append(index)
            continue
        w, pc = positive(unit.get("weight_lbs")), unit.get("pieces")
        if w is None or not piece_count(pc):
            findings.setdefault("invalid_unit", []).append(index)
        if w is not None:
            unit_weights.append(w)
        if piece_count(pc):
            unit_pieces.append(pc)
        if unit.get("awb") not in (None, awb, legacy_alias):
            findings.setdefault("unit_awb", []).append({"unit": index, "expected": awb, "found": unit["awb"]})
        for key, seen in (("pos", positions), ("unit", identifiers)):
            value = unit.get(key)
            if value is None or key == "unit" and value == "BULK":
                continue
            if not isinstance(value, str) or not value.strip():
                findings.setdefault("invalid_unit_identity", []).append({"unit": index, "field": key})
            elif value in seen:
                findings.setdefault("duplicate_unit", []).append({"field": key, "value": value})
            else:
                seen.add(value)
    declared = data.get("units")
    if declared is not None and positions and (not isinstance(declared, list)
            or any(not isinstance(pos, str) for pos in declared)
            or len(declared) != len(positions) or set(declared) != positions):
        differs("unit_positions", declared, sorted(positions))
    summed_weight = sum(unit_weights, Decimal(0)) if len(unit_weights) == len(units) else None
    summed_pieces = sum(unit_pieces) if len(unit_pieces) == len(units) else None
    if summed_weight is not None and summed_weight != gross_weight:
        differs("unit_weight", gross, pounds(summed_weight))
    if summed_pieces is not None and summed_pieces != pieces:
        differs("unit_pieces", pieces, summed_pieces)
    return findings, pounds(summed_weight) if summed_weight is not None else None, summed_pieces


def problem(item):
    findings, _, _ = inspect(item)
    if not findings:
        return None
    prefix = f"AWB {item['awb']}"
    for key, label, unit in (("unit_weight", "unit weight", "lb"), ("unit_pieces", "unit piece count", "pieces"),
                             ("metadata_weight", "stored shipment weight", "lb"),
                             ("metadata_pieces", "stored shipment piece count", "pieces")):
        if key in findings and findings[key]["found"] is not None:
            values = findings[key]
            return f"{prefix} has a {label} discrepancy (recorded {values['expected']} {unit}, stored {values['found']} {unit})."
    if "missing_units" in findings:
        return f"{prefix} has no stored unit manifest."
    if "duplicate_unit" in findings:
        return f"{prefix} has duplicate units or positions in its stored manifest."
    return f"{prefix} has an invalid stored manifest ({', '.join(findings).replace('_', ' ')})."
