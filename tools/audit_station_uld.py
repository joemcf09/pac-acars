"""Review station ULD evidence from an owner-authorized Cargo Integrity v2 ZIP.

The JSON contains AWBs and should stay in the owner's private workspace.
"""

import argparse
from collections import Counter, defaultdict
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import cargo_manifest
import electronics_classification
import uld_load
from diagnostic_backups import TITLE
from tools import cargo_capacity_baseline as baseline
from tools import cargo_health as health


def source_evidence(item, groups):
    shipment = uld_load.shipment_codes(item)
    rows = []
    for group in groups:
        codes = uld_load.source_codes(item, group, shipment)
        reason = uld_load.restriction(item, group, codes)
        rows.append({"position": group.get("pos"), "uld": group.get("uld"), "unit": group.get("unit"),
                     "net_lb": group.get("weight_lbs"), "pieces": group.get("pieces"), "cube_m3": group.get("volume_m3"),
                     "shc": sorted(codes), "group_shc": group.get("shc"), "dg": group.get("dg_entry"),
                     "packaging_state": group.get("packaging_state"), "indivisible": group.get("indivisible"),
                     "verified_dimensions_cm": group.get("verified_piece_dimensions_cm"),
                     "electronics_classification": group.get("electronics_classification"),
                     "consolidation_restriction": reason})
    return rows


def classification(codes, entries, commodity):
    ids = {entry.get("un") for entry in entries}
    if ((commodity == "Automotive components" and "RCM" in codes and ids == {"UN2794"})
            or (commodity in {"E-commerce parcels", "E-commerce parcels in containers"}
                and {"ECC", "RMD"} <= codes and ids == {"ID8000"})):
        return "historical_template_match_review_required"
    if ids - {None}:
        return "structured_dg_recorded"
    if codes & (uld_load.DG_REVIEW_CODES | {"Other", "UNVERIFIED"}) or entries or not codes:
        return "classification_unverified"
    return "no_dg_evidence_in_export"


def electronics_review(commodity, data, sources, codes, declarations, flags):
    provenance = data.get("electronics_classification")
    group_provenance = [s["electronics_classification"] for s in sources]
    if (not provenance and commodity not in electronics_classification.ITEM_VARIANTS
            and data.get("commodity_id") not in {"electronics", "telecom", "servers", "semis", "fab_tools", "batteries"}
            and not any(group_provenance)):
        return None
    un = {entry.get("un") for entry in declarations}
    section = {entry.get("section") for entry in declarations}
    instructions = {str(entry.get("packing_instruction", "")).removeprefix("PI ") for entry in declarations}
    if {"ELI", "RLI"} <= codes and "UN3481" in un:
        finding = "legacy_broad_template_signature"
    elif not provenance and codes & {"ELI", "RLI", "VAL"}:
        finding = "historical_handling_review"
    else:
        finding = "recorded_classification"
    candidate = None
    # A contradictory waybill or an incomplete source group never clears itself.
    if declarations and all(entry.get("net") for entry in declarations) and not flags["external"]:
        if un == {"UN3481"} and instructions <= {"966", "967"} and section == {"II"}:
            candidate = "ELI documented for owner review"
        elif un == {"UN3481"} and instructions <= {"966", "967"} and section == {"I"}:
            candidate = "RLI documented for owner review"
        elif un == {"UN3480"} and instructions == {"965"} and section <= {"IA", "IB"}:
            candidate = "RLI recorded for standalone batteries"
    review_required = (finding != "recorded_classification" or not provenance
                       or provenance.get("battery") not in {"none", "standalone_declared"})
    return dict(finding=finding, provenance=provenance, candidate=candidate, owner_review_required=review_required)


def route_evidence(published, station, unload, final, data):
    if final == unload:
        return "direct_destination_candidate"
    export = data.get("organic_export_path") or data.get("strategic_export_path") or []
    path = [(data.get("origin") or {}).get("icao"), *export]
    if data.get("unified_persistent_cargo") and station in path and path[-1] == final:
        remaining = path[path.index(station):]
        if unload not in remaining and all(edge in published for edge in zip(remaining, remaining[1:])):
            return "different_published_export_path"
    if (unload, final) in published:
        return "onward_air_service_in_capture"
    return "no_direct_or_onward_air_service_in_capture"


def review(con, captured_at, network, station, destination):
    cutoff = datetime.fromisoformat(captured_at).timestamp()
    schema = {key: health.optional_schema(con, table, set(cols.split()))
              for key, (table, cols) in baseline.SCHEMA.items()}
    inputs = baseline.Inputs.load(None, None)
    _, index, owners = baseline.commitments(con, cutoff, schema, inputs)
    evidence = {r["id"]: r for r in baseline.inventory(con, cutoff, schema, (index, owners))}
    published = {(r.get("origin"), r.get("destination")) for r in network}
    records, statuses, combinations = [], Counter(), Counter()
    buckets = defaultdict(baseline.totals)
    register, on_hand = baseline.totals(), baseline.totals()
    for row in con.execute("SELECT * FROM cargo_shipments ORDER BY awb,id"):
        observation = evidence[row["id"]]
        if station not in (row["current_station"], observation["station"]):
            continue
        data = observation["packing_data"]
        item = dict(row, data=data)
        doc = data.get("awb_doc") or {}
        groups = [group for group in data.get("unit_details") or () if isinstance(group, dict)]
        sources = source_evidence(item, groups)
        codes = uld_load.shipment_codes(item).union(*(source["shc"] for source in sources))
        entries = [entry for entry in (data.get("dg_entry"), *(s["dg"] for s in sources)) if isinstance(entry, dict)]
        for entry in entries:
            if entry.get("imp"):
                codes.add(entry["imp"])
        owner = row["booking_key"] or ""
        packages = {data.get("packaging_state"), *(s["packaging_state"] for s in sources)}
        custody = observation["custody"]
        recorded_here = row["current_station"] == station
        physically_on_hand = observation["station"] == station and custody in baseline.ON_HAND
        held = bool(row["claimed_by"] and (row["claimed_until"] or 0) >= cutoff)
        available = physically_on_hand and custody == "unreserved" and not held
        final = row["destination"]
        route = route_evidence(published, station, destination, final, data)
        integrity = cargo_manifest.problem(item)
        reasons = {source["consolidation_restriction"] for source in sources}
        eligible = ("unverified" if integrity or not sources else "eligible" if reasons == {None}
                    else "some_groups_eligible" if None in reasons else "restricted")
        flags = dict(interline=owner.startswith("INTERLINE:") or bool(data.get("interline")),
                     external=owner.upper().startswith(("INTERLINE:", "ACMI:")) or bool(data.get("interline") or data.get("acmi")),
                     transfer=row["origin"] != station, native_order=owner.startswith("ORDER:"),
                     reserved=custody == "reserved_on_hand" or row["status"] == "BOOKED" or bool(row["reserved_booking_key"]),
                     protected_equipment=bool(packages & uld_load.LOCKED_PACKAGING),
                     empty_uld=data.get("commodity_id") == "empty_uld" or row["commodity"] == "Empty ULD repositioning")
        buckets_added = (observation["lb"], observation["m3"], observation["pieces"])
        if recorded_here:
            statuses[row["status"]] += 1
            baseline.add_cargo(register, *buckets_added)
        baseline.add_cargo(buckets[custody], *buckets_added)
        if physically_on_hand:
            baseline.add_cargo(on_hand, *buckets_added)
            combinations["+".join(sorted(codes)) or "Missing"] += 1
        commodity = data.get("contents") or row["commodity"]
        records.append(dict(awb=row["awb"], commodity=commodity, commodity_id=data.get("commodity_id"),
                            catalogue=data.get("commodity_version") or data.get("commodity_catalogue_version"),
                            ledger_station=row["current_station"], observed_station=observation["station"],
                            status=row["status"], custody=custody, custody_evidence=observation["reason"],
                            on_hand=physically_on_hand, available_at_station=available, held=held, **flags,
                            origin=row["origin"], destination=final, connection=data.get("connection"),
                            truck_from=data.get("truck_from"), export_path=data.get("organic_export_path") or data.get("strategic_export_path"),
                            published_route_evidence=route, security=row["security_status"],
                            net_lb=row["gross_weight_lbs"], pieces=row["pieces"], cube_m3=doc.get("vol_m3"),
                            chargeable_kg=row["chargeable_weight_kg"], illustrative_dimensions_cm=doc.get("dims"),
                            shipper_packaging=doc.get("packaging"), packaging_state=data.get("packaging_state"),
                            shc=sorted(codes), dg=data.get("dg_entry"), dg_evidence=classification(codes, entries, commodity),
                            electronics_review=electronics_review(commodity, data, sources, codes, entries, flags),
                            consolidation=eligible, integrity=integrity, source_groups=sources))
    assert register["awbs"] == sum(statuses.values()) == sum(r["ledger_station"] == station for r in records)
    assert on_hand["awbs"] == sum(r["on_hand"] for r in records)
    return dict(station=station, selected_destination=destination, captured_at=captured_at, ledger=register,
                ledger_statuses=statuses, observed_on_hand=on_hand, custody_totals=buckets,
                on_hand_handling_combinations=combinations, records=records,
                limitations=["Published connectivity omits live acceptance, road feeder eligibility and partner clearance.",
                             "Consolidation evaluates source groups only. Release availability and aircraft fit are separate.",
                             "A historical template match requires independent provenance and never authorizes reclassification.",
                             "Missing projected fields remain unknown. Shipper packaging and illustrated sizes are documentary evidence."])


def audit(archive, station, destination):
    with ZipFile(archive) as package, TemporaryDirectory(prefix="pac-station-audit-") as folder:
        manifest = json.loads(package.read("diagnostic-manifest.json"))
        if (manifest.get("notice"), manifest.get("profile"), manifest.get("projection_version")) != (TITLE, "cargo", 2):
            raise ValueError("An owner-authorized Cargo Integrity version 2 diagnostic archive is required.")
        network = package.read("network.json")
        checksums = manifest["members_sha256"]
        if sha256(network).hexdigest() != checksums["network.json"]:
            raise ValueError("Diagnostic network checksum mismatch.")
        database = Path(folder) / "diagnostic.sqlite"
        with package.open(database.name) as source, database.open("xb") as target:
            shutil.copyfileobj(source, target)
        if baseline.digest(database) != checksums[database.name]:
            raise ValueError("Diagnostic database checksum mismatch.")
        with baseline.read_backup(database) as con:
            marker = con.execute("SELECT notice,profile,projection_version FROM diagnostic_snapshot").fetchone()
            if marker is None or tuple(marker) != (TITLE, "cargo", 2):
                raise ValueError("Unexpected diagnostic database marker.")
            return review(con, manifest["captured_at"], json.loads(network), station, destination)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--station", default="RJAA", type=str.upper)
    parser.add_argument("--destination", default="PANC", type=str.upper)
    args = parser.parse_args()
    print(json.dumps(audit(args.archive, args.station, args.destination), indent=2, sort_keys=True))
