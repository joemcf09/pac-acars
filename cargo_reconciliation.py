"""Warehouse and commercial evidence. Inspection never changes its database."""

from collections import Counter, defaultdict
import csv
from hashlib import sha256
import json

import cargo_legacy
import cargo_manifest
import cargo_network
import cargo_revenue

CLASSIFICATIONS = ("Valid", "Repairable", "Incomplete", "Conflicting", "Protected", "Historical")
HISTORICAL = {"DELIVERED", "DELIVERED_LATE", "WITHDRAWN"}
RECEIPTS = {"ORDER_RECEIVED", "SPLIT_LOAD_WAITING"}
QUANTITY_FIELDS = {"metadata_weight": "weight_lbs", "metadata_pieces": "pieces"}
MAX_REPAIRS = 25
ADMIN_LEGACY_WITHDRAWAL = "administrative_legacy_withdrawal"
ADMIN_LEGACY_EVENT = "LEGACY_ADMIN_WITHDRAWN"
ADMIN_LEGACY_EVIDENCE = cargo_legacy.BOOKING_EVIDENCE | {
    "airframes", "otto_audit", "bridge_pieces", "cargo_commercial_operations", "cargo_movements",
}


def migrate(con):
    con.execute("""CREATE TABLE IF NOT EXISTS cargo_integrity_snapshot (
        id INTEGER PRIMARY KEY CHECK(id=1), completed_at REAL NOT NULL, summary TEXT NOT NULL)""")
    con.execute("""CREATE TABLE IF NOT EXISTS cargo_integrity_findings (
        shipment_id TEXT PRIMARY KEY, awb TEXT NOT NULL, station TEXT NOT NULL, source TEXT NOT NULL,
        classification TEXT NOT NULL, gross_weight_lbs REAL, data TEXT NOT NULL)""")
    con.execute("""CREATE TABLE IF NOT EXISTS cargo_manifest_repairs (
        operation TEXT PRIMARY KEY, actor TEXT NOT NULL, recorded_at REAL NOT NULL,
        request TEXT NOT NULL, changes TEXT NOT NULL, reverses TEXT UNIQUE)""")


def tables_in(con):
    return {row[0] for row in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def diagnostic_evidence(con, tables):
    if "diagnostic_snapshot" not in tables:
        return {}
    profile, version = con.execute("SELECT profile,projection_version FROM diagnostic_snapshot").fetchone()
    if profile != "cargo":
        raise ValueError("Use the Cargo Integrity Diagnostic Snapshot for cargo audits.")
    return {"diagnostic_export": {"profile": profile, "projection_version": version,
            "coverage": "Consult diagnostic-manifest.json. Missing projected evidence requires source verification."}}


def held_manifests(con, tables):
    ids, awbs = cargo_network.current_manifest_refs(con)
    if "otto_flights" in tables:
        for row in con.execute("SELECT detail FROM otto_flights WHERE status IN ('Committed','Enroute','Settling')"):
            detail = safe_object(row["detail"])
            booking = detail.get("booking")
            if not isinstance(booking, dict):
                continue
            dispatch = booking.get("dispatch")
            if not isinstance(dispatch, dict):
                continue
            for shipment in dispatch.get("shipments") or []:
                if isinstance(shipment, dict):
                    if isinstance(shipment.get("shipment_id"), str):
                        ids.add(shipment["shipment_id"])
                    if isinstance(shipment.get("awb"), str):
                        awbs.add(shipment["awb"])
    return ids, awbs


def safe_object(value):
    return cargo_network.shipment_data(value)


def movements(con, sid):
    return [dict(row) for row in con.execute("""SELECT id,event_type,event_key,event_time,from_station,to_station,
        flight_number,pirep_id,status,details FROM cargo_movements WHERE shipment_id=? ORDER BY event_time,id""", (sid,))]


def bridge_evidence(con, sid, tables, awb=None):
    result = {}
    if "bridge_inbound" in tables:
        inbound = [dict(row) for row in con.execute("""SELECT bridge_id,awb,from_va,gateway,dest,lb,status,taken_at,delivered_at,flight
            FROM bridge_inbound WHERE shipment_id=?""", (sid,))]
        if inbound:
            result["inbound"] = inbound
    if awb and "bridge_pieces" in tables:
        pieces = [dict(row) for row in con.execute("""SELECT id,pirep_id,ref,status,carrier_va,carrier_flight,delivered_at
            FROM bridge_pieces WHERE id=?""", ("PAC-AWB-" + awb,))]
        if pieces:
            result["partner_status"] = pieces
    if "bridge_handoffs" in tables:
        outgoing = con.execute("""SELECT ref,arrival_key,partner,state,pirep_id,otto_id,arrived_at,piece
            FROM bridge_handoffs WHERE shipment_id=?""", (sid,)).fetchone()
        if outgoing:
            result["outbound"] = {key: outgoing[key] for key in outgoing.keys() if key != "piece"}
            piece = safe_object(outgoing["piece"])
            result["outbound"].update(weight_lbs=piece.get("lb"), pieces=piece.get("pcs"))
    return result


def flight_evidence(con, history, effects, tables, *, sid=None):
    operations = {effect["operation"] for effect in effects}
    for event in history:
        if event["pirep_id"]:
            operations.add(f"PIREP:{event['pirep_id']}")
        details = safe_object(event["details"])
        if isinstance(details.get("otto_id"), str):
            operations.add("OTTO:" + details["otto_id"])
    result = []
    for operation in sorted(operations):
        mode, _, key = operation.partition(":")
        state = con.execute("SELECT state,result FROM cargo_commercial_operations WHERE operation=?", (operation,)).fetchone() \
            if "cargo_commercial_operations" in tables else None
        flight = None
        can_classify = False
        if mode == "OTTO" and "otto_flights" in tables:
            flight = con.execute("""SELECT flight_number,registration,dep,arr,status,revenue,cost,completed_at
                FROM otto_flights WHERE id=?""", (key,)).fetchone()
        elif mode == "PIREP" and "pireps" in tables:
            columns = {column["name"] for column in con.execute("PRAGMA table_info(pireps)")}
            can_classify = {"review_status", "demo", "revenue", "detail"} <= columns
            fields = [field for field in ("flight_number", "registration", "dep", "arr", "status", "review_status",
                                          "revenue", "total_cost", "filed_at", "demo") if field in columns]
            if fields:
                flight = con.execute("SELECT " + ",".join(fields) + " FROM pireps WHERE id=?", (key,)).fetchone()
        retained = safe_object(state["result"]) if state else {}
        items = retained.get("items")
        recorded = [{key: item.get(key) for key in ("awb", "start", "end", "amount_cents")}
                    for item in items if isinstance(item, dict) and item.get("shipment_id") == sid] if isinstance(items, list) else []
        result.append(dict(operation=operation, recognition_state=state["state"] if state else None,
                           recorded_effects=recorded, flight=dict(flight) if flight else None, can_classify=can_classify))
    return result


def recognition_findings(awb, history, active_effects, settled_flights):
    findings = {}
    if not active_effects:
        return findings
    if any(left["upper_bound"] > right["lower_bound"] for left, right in zip(active_effects, active_effects[1:])):
        findings["overlapping_recognition"] = True
    intervals = {(effect["operation"], effect["lower_bound"], effect["upper_bound"]) for effect in active_effects}
    if len(intervals) != len(active_effects):
        findings["duplicate_recognition"] = True
    arrived_operations = set()
    for event in history:
        if event["event_type"] != "FLIGHT_ARRIVAL":
            continue
        if event["pirep_id"] is not None:
            arrived_operations.add(f"PIREP:{event['pirep_id']}")
        otto_id = safe_object(event["details"]).get("otto_id")
        if isinstance(otto_id, str):
            arrived_operations.add(f"OTTO:{otto_id}")
    states = {record["operation"]: record["recognition_state"] for record in settled_flights}
    recorded = {(record["operation"], item["start"], item["end"], item["amount_cents"])
                for record in settled_flights for item in record["recorded_effects"]
                if item["awb"] == awb and all(type(item[key]) is int for key in ("start", "end", "amount_cents"))}
    if any(effect["operation"] not in arrived_operations or states.get(effect["operation"]) != "settled"
           or (effect["operation"], effect["lower_bound"], effect["upper_bound"], effect["amount_cents"]) not in recorded
           for effect in active_effects):
        findings["unsupported_recognition"] = True
    return findings


def source_of(row, data, bridge, history):
    key = row["booking_key"]
    if key.startswith("INTERLINE:") or data.get("interline") or bridge.get("inbound"):
        return "Interline inbound"
    if bridge.get("outbound") or bridge.get("partner_status"):
        return "Interline outbound"
    if data.get("contract") or data.get("contract_id") or str(data.get("customer_ref", "")).startswith("acmi:"):
        return "ACMI or contract"
    if key.startswith("RECOVERY:") or data.get("recovery"):
        return "Recovery"
    if data.get("unified_persistent_cargo"):
        return "Unified Persistent Cargo"
    if key.startswith("ORDER:"):
        return "Native order"
    if key.startswith("OTTO:") or any(safe_object(event["details"]).get("otto_id") for event in history):
        return "Otto"
    return "Human or legacy"


def protection(row, data, held, bridge, now, *, permit_inbound=False):
    claim = row.get("claimed_until")
    if (row["status"] not in cargo_network.WAITING_STATES or row.get("reserved_booking_key")
            or row["id"] in held[0] or row["awb"] in held[1]
            or row.get("claimed_by") and (not cargo_network.valid_deadline(claim) or claim >= now)):
        return "Custody state, claim or flight commitment requires review."
    if data.get("contract") or data.get("contract_id") or data.get("customer_ref"):
        return "Customer or contract commitments require separate review."
    if not permit_inbound and (bridge or cargo_network.external_custody(row["booking_key"], data)):
        return "Partner custody or synchronization requires separate review."
    return None


def interline_handling_receipt(row, data, history, bridge, held, now):
    """A unit-only correction needs local custody and a shipment still at intake."""
    partner = data.get("interline")
    inbound = bridge.get("inbound", [])
    if (not isinstance(partner, dict) or len(inbound) != 1 or len(history) != 1
            or bridge.keys() != {"inbound"} or protection(row, data, held, {}, now, permit_inbound=True)):
        return None
    receipt, event = inbound[0], history[0]
    evidence = safe_object(event["details"])
    if (receipt["status"] != "taken" or event["event_type"] != "INTERLINE_RECEIVED"
            or event["status"] != "AT_STATION" or event["to_station"] != row["current_station"]
            or receipt["gateway"] != row["current_station"] or receipt["dest"] != row["destination"]
            or receipt["awb"] != row["awb"]
            or not receipt["bridge_id"] == partner.get("bridge_id") == row["source_awb"]
            or row["booking_key"] != "INTERLINE:" + receipt["bridge_id"]
            or cargo_manifest.weight(receipt["lb"]) != cargo_manifest.weight(row["gross_weight_lbs"])
            or evidence.get("bridge_id") != receipt["bridge_id"]
            or evidence.get("handling_form") == "indivisible" or evidence.get("handling_method") == "intact"):
        return None
    original = evidence.get("original_pieces", partner.get("original_pieces"))
    return original if cargo_manifest.piece_count(original) else None


def handling_comparison(row, data, evidence, receipt_pieces):
    """Compare measured operational handling units entered from retained partner documentation."""
    if not isinstance(evidence, dict) or set(evidence) != {"reference", "units"}:
        raise ValueError("Supply the retained aggregate handling reference and measured units.")
    reference, units = evidence["reference"], evidence["units"]
    if (not isinstance(reference, str) or not 5 <= len(reference.strip()) <= 200
            or not isinstance(units, list) or not 2 <= len(units) <= 50
            or any(not isinstance(unit, dict) or set(unit) != {"weight_lbs", "pieces"}
                   or cargo_manifest.positive(unit["weight_lbs"]) is None
                   or not cargo_manifest.piece_count(unit["pieces"]) for unit in units)):
        raise ValueError("Supply a documented aggregate with 2 to 50 measured handling units.")
    source = data.get("unit_details")
    if (not isinstance(source, list) or len(source) != 1 or not isinstance(source[0], dict)
            or source[0].get("dg") or source[0].get("dg_entry")
            or set(source[0].get("shc") or data.get("shc") or ()) & {"BIG", "HEA", "AVI"}
            or data.get("units") or row["pieces"] != receipt_pieces
            or cargo_manifest.inspect(dict(row, data=data))[0]):
        raise ValueError("This handling configuration requires a separate shipment review.")
    if cargo_manifest.total(unit["weight_lbs"] for unit in units) != row["gross_weight_lbs"]:
        raise ValueError("The measured handling units must match the retained receipt weight.")
    new_pieces = sum(unit["pieces"] for unit in units)
    if new_pieces < receipt_pieces:
        raise ValueError("Handling units cannot account for fewer than the original partner pieces.")
    common = {key: value for key, value in source[0].items() if key not in ("weight_lbs", "pieces", "unit", "pos")}
    return dict(before={"pieces": data["pieces"], "unit_details": source},
                after={"pieces": new_pieces, "unit_details": [dict(common, **unit) for unit in units]},
                handling_evidence={"reference": reference.strip(), "units": units})



def receipt_supports(row, history, unit_lbs, unit_pieces):
    if len(history) != 1:
        return False
    event = history[0]
    if event["event_type"] not in RECEIPTS or event["to_station"] != row["current_station"] or event["status"] != "AT_STATION":
        return False
    receipt = safe_object(event["details"])
    return (cargo_manifest.positive(unit_lbs) is not None and cargo_manifest.piece_count(unit_pieces)
            and cargo_manifest.weight(receipt.get("weight_lbs")) == cargo_manifest.weight(row["gross_weight_lbs"])
            == cargo_manifest.weight(unit_lbs) and receipt.get("pieces") == row["pieces"] == unit_pieces)


def describe(con, row, tables, held, now, *, effect_index=None, review_index=None, onboard=None, legacy=None, airports=None):
    data = safe_object(row["data"])
    findings, unit_lbs, unit_pieces = cargo_manifest.inspect(dict(row, data=data))
    manifest_findings = bool(findings)
    sid = row["id"]
    history = movements(con, sid)
    if "cargo_discretionary_movements" in tables:
        audit = con.execute("""SELECT id,booking_key,channel,actor,acknowledged_at,policy_version,
            unloading,state,arrival_id FROM cargo_discretionary_movements WHERE shipment_id=?""", (sid,)).fetchall()
        events = {event["id"]: event for event in history}
        audit_ids = {entry["id"] for entry in audit}
        if any(safe_object(event["details"]).get("discretionary_release") not in audit_ids
               for event in history if "discretionary_release" in safe_object(event["details"])):
            findings["missing_discretionary_release"] = True
        for entry in audit:
            if (not entry["actor"] or not entry["acknowledged_at"] or not entry["policy_version"]
                    or (entry["channel"] == "staff_otto") != entry["booking_key"].startswith("OTTO:")
                    or not any(event["event_key"] == f"transfer-booking:{entry['booking_key']}:{sid}" for event in history)):
                findings["discretionary_authorization"] = True
            arrival = events.get(entry["arrival_id"])
            if entry["state"] in ("completed", "diverted", "rejected", "pending_review") and (
                    not arrival or arrival["event_type"] != "FLIGHT_ARRIVAL"
                    or safe_object(arrival["details"]).get("discretionary_release") != entry["id"]):
                findings["discretionary_arrival_evidence"] = True
            elif entry["state"] == "completed" and (arrival["to_station"] != entry["unloading"]
                    or safe_object(arrival["details"]).get("retained_aboard")):
                findings["discretionary_unloading_location"] = True
    bridge = bridge_evidence(con, sid, tables, row["awb"])
    source = source_of(row, data, bridge, history)
    terms = review = None
    effects = []
    if "cargo_commercial_terms" in tables:
        terms = con.execute("SELECT * FROM cargo_commercial_terms WHERE shipment_id=?", (sid,)).fetchone()
    if review_index is not None:
        review = review_index.get(sid)
    elif "cargo_commercial_reviews" in tables:
        review = cargo_revenue.effective_review(con, sid, legacy="cargo_commercial_review_decisions" not in tables)
    if effect_index is not None:
        effects = effect_index.get(sid, [])
    elif "cargo_commercial_effects" in tables:
        effects = [dict(effect) for effect in con.execute("""SELECT operation,lower_bound,upper_bound,
            amount_cents,voided_at,void_reason FROM cargo_commercial_effects WHERE shipment_id=? ORDER BY id""", (sid,))]
    settled_flights = flight_evidence(con, history, effects, tables, sid=sid)
    if not history:
        findings["missing_movement_history"] = True
    destination = data.get("destination")
    if isinstance(destination, dict) and destination.get("icao") not in (None, row["destination"]):
        findings["destination"] = {"expected": row["destination"], "found": destination.get("icao")}
    if not cargo_network.station_code(row["current_station"]):
        findings["current_station"] = {"found": row["current_station"]}
    if row["status"] in cargo_network.WAITING_STATES:
        # Booking events can name the planned destination. Only compare actual station receipts.
        receipt = next((event for event in reversed(history) if event["status"] in cargo_network.WAITING_STATES
                        and event["event_type"] in RECEIPTS | {"INTERLINE_RECEIVED", "FLIGHT_ARRIVAL"}
                        and event["to_station"]), None)
        if receipt and receipt["to_station"] != row["current_station"]:
            findings["custody_station"] = {"expected": receipt["to_station"], "found": row["current_station"]}
    if bridge.get("inbound"):
        for receipt in bridge["inbound"]:
            if (receipt["bridge_id"] != row["source_awb"] or receipt["awb"] != row["awb"]
                    or receipt["dest"] != row["destination"] or receipt["gateway"] != row["origin"]
                    or cargo_manifest.weight(receipt["lb"]) != cargo_manifest.weight(row["gross_weight_lbs"])):
                findings["bridge_receipt_conflict"] = True
    elif source == "Interline inbound":
        findings["missing_bridge_receipt"] = True
    if (source == "Interline inbound" and isinstance(data.get("unit_details"), list)
            and any(isinstance(unit, dict) and unit.get("pieces") == 1
                    and not unit.get("indivisible")
                    and (cargo_manifest.positive(unit.get("weight_lbs")) or 0) > 2000 for unit in data["unit_details"])):
        findings["interline_handling_review"] = True
    if bridge.get("outbound"):
        handoff = bridge["outbound"]
        if (cargo_manifest.weight(handoff["weight_lbs"]) != cargo_manifest.weight(row["gross_weight_lbs"])
                or handoff["pieces"] != row["pieces"]):
            findings["bridge_handoff_conflict"] = True
    doc = data.get("awb_doc")
    doc = doc if isinstance(doc, dict) else {}
    cube, db_kg, doc_kg = doc.get("vol_m3"), row.get("chargeable_weight_kg"), doc.get("chg_kg")
    flight_contract = bool(terms and terms["model"] == "sector_contract")
    for name, value in (("volume_m3", cube), ("database_chargeable_kg", db_kg), ("document_chargeable_kg", doc_kg)):
        if flight_contract and name != "volume_m3" and value == 0:
            continue
        if value is not None and cargo_manifest.positive(value) is None:
            findings[name] = {"expected": "positive quantity", "found": value}
    # Chargeable weight on a frozen commercial quote is distinct from AWB paperwork rounding.
    if cube is None and source != "Interline inbound":
        findings["missing_recorded_volume"] = True
    if db_kg is None and doc_kg is not None and not flight_contract:
        findings["missing_database_chargeable_weight"] = True
    if doc_kg is not None and db_kg is not None and doc_kg != db_kg and not terms:
        findings["chargeable_weight"] = {"expected": db_kg, "found": doc_kg}
    disposition = None
    if terms and cargo_revenue.terms_conflict(row, terms, review):
        findings["frozen_terms_conflict"] = True
    if not terms:
        arrivals = [event for event in history if event["event_type"] == "FLIGHT_ARRIVAL"]
        classification_history = history if not arrivals else ()
        if not review and source != "Interline inbound" and any(record["can_classify"] for record in settled_flights):
            classification_history = cargo_revenue._history(con, (sid,))[sid]
        disposition = cargo_revenue.classification(row, data, classification_history, review)
    if source == "Interline inbound" and disposition in ("external_unresolved", "unresolved"):
        findings["missing_commercial_terms"] = True
    if effects and not terms:
        findings["recognition_without_terms"] = True
    active_effects = sorted((e for e in effects if e["voided_at"] is None), key=lambda e: e["lower_bound"])
    findings.update(recognition_findings(row["awb"], history, active_effects, settled_flights))
    recognition_conflict = findings.keys() & {"overlapping_recognition", "unsupported_recognition",
        "duplicate_recognition", "recognition_without_terms", "frozen_terms_conflict"}
    balance = cargo_revenue.commercial_balance(terms, active_effects, disposition, review, conflict=bool(recognition_conflict))
    disposition = balance["disposition"]
    unknown = disposition in ("unresolved", "external_unresolved")
    if onboard is None and row["status"] == "BOOKED" and {"airframes", "otto_flights", "otto_audit"} <= tables:
        from warehouses import onboard_cargo

        onboard = onboard_cargo(con)
    if legacy is None:
        legacy = cargo_legacy.evidence_index(con, tables)
    custody_findings, custody = cargo_legacy.assess(row, data, history, legacy, held, now,
        onboard=sid in (onboard or ()), airports=airports,
        protected=bool(bridge or source in ("Interline inbound", "Interline outbound", "ACMI or contract", "Recovery")
                       or data.get("customer_ref") or effects or review or terms and terms["model"] != "tariff"))
    if custody["recovery"] and (custody_findings.get("invalid_routing_reference") or
                                custody["recovery"] != "release_expired_claim" and (terms or manifest_findings)):
        custody["recovery"] = None
    findings.update(custody_findings)
    movement = "retained_aboard" if sid in (onboard or ()) else "pending_review" if any(
        (record["flight"] or {}).get("review_status") == "Pending" for record in settled_flights) else None

    action = "No discrepancy found in retained records."
    classification = "Valid"
    protected = protection(row, data, held, bridge, now)
    if findings:
        if row["status"] in cargo_legacy.CLOSED:
            classification, action = "Historical", "Reconcile retained records separately. Preserve the historical shipment and ledger."
        elif custody["recovery"]:
            classification, action = "Repairable", "Review the verified custody recovery and confirm it with an administrative reason."
        elif protected or custody["active"] or effects or terms or review:
            classification, action = "Protected", protected or "Commercial terms, review or recognition require separate approval."
        elif (set(findings) <= QUANTITY_FIELDS.keys() and
              {"bookings", "bridge_inbound", "bridge_handoffs", "cargo_commercial_terms",
               "cargo_commercial_reviews", "cargo_commercial_effects"} <= tables
              and receipt_supports(row, history, unit_lbs, unit_pieces)):
            classification, action = "Repairable", "Correct metadata to the independently retained receipt and unit quantities."
        elif {"missing_units", "missing_movement_history", "missing_commercial_terms", "missing_bridge_receipt",
              "missing_recorded_volume", "missing_database_chargeable_weight"} & findings.keys():
            classification, action = "Incomplete", "Obtain the original intake, manifest, movement or agreement evidence."
        else:
            classification, action = "Conflicting", "Compare the original documents and movement history before changing cargo."
    severity = "dispatch_blocked" if manifest_findings else "reconciliation" if findings else "none"
    return dict(shipment_id=sid, awb=row["awb"], source_reference=row["source_awb"], booking_key=row["booking_key"],
                station=row["current_station"], origin=row["origin"], destination=row["destination"], status=row["status"],
                source=source, reservation=row.get("reserved_booking_key"), held=sid in held[0] or row["awb"] in held[1],
                gross_weight_lbs=row["gross_weight_lbs"], affected_weight_lbs=row["gross_weight_lbs"], metadata_weight_lbs=data.get("weight_lbs"),
                unit_weight_lbs=unit_lbs, pieces=row["pieces"], metadata_pieces=data.get("pieces"), unit_pieces=unit_pieces,
                volume_m3=cube, chargeable_kg=db_kg, document_chargeable_kg=doc_kg,
                bridge=bridge, commercial_disposition=disposition, terms=dict(terms) if terms else None,
                review=dict(review) if review else None, effects=effects, flights=settled_flights,
                recognized_cents=balance["recognized_cents"], remaining_cents=balance["remaining_cents"],
                commercial_movement=movement,
                movements=[{key: event[key] for key in event if key != "details"}
                           | {"quantities": {k: v for k, v in safe_object(event["details"]).items()
                                              if k in ("weight_lbs", "pieces", "intake_policy", "source_awbs", "otto_id")}}
                           for event in history],
                findings=findings, custody=custody, classification=classification, severity=severity, action=action,
                operational_implication="Dispatch requires a reconciled unit manifest." if manifest_findings else None,
                financial_implication="Entitlement is unverified. Review retained terms and coverage."
                if unknown else "Recorded charges require reconciliation." if recognition_conflict else None)


def archived_awbs(con, tables, known_ids, known_awbs, linked):
    """Reconcile retained identities before attributing an archived manifest."""
    sources = {
        "bookings": ("SELECT pilot_id,requested_at AS at,'BOOKED' AS status,",
                     "data", "$.dispatch", "Human booking", True),
        "pireps": ("SELECT id,filed_at AS at,status,", "detail", "$.dispatch", "Human PIREP", False),
        "otto_flights": ("SELECT id,committed_at AS at,status,", "detail", "$.booking.dispatch", "Otto",
                         False),
    }
    archives = {}
    for table, (select, column, path, source, active) in sources.items():
        if table not in tables:
            continue
        raw = f"CASE WHEN json_valid({column}) THEN json_extract({column},'{path}') END"
        for record in con.execute(f"{select} {raw} AS manifest FROM {table}"):
            manifest = safe_object(record["manifest"])
            if not isinstance(manifest.get("shipments"), list):
                continue
            origin = manifest.get("origin")
            station = origin.get("icao", "") if isinstance(origin, dict) else ""
            units_by_awb = defaultdict(list)
            if isinstance(manifest.get("positions"), list):
                for unit in manifest["positions"]:
                    if isinstance(unit, dict) and isinstance(unit.get("awb"), str):
                        units_by_awb[unit["awb"]].append(unit)
            reused = Counter(item["awb"] for item in manifest["shipments"]
                             if isinstance(item, dict) and isinstance(item.get("awb"), str))
            for item in manifest["shipments"]:
                if not isinstance(item, dict):
                    continue
                awb, sid = item.get("awb"), item.get("shipment_id")
                if not isinstance(awb, str) or not awb:
                    if isinstance(sid, str) and sid in known_ids:
                        linked[sid].append(dict(source=source, operation=record[0], at=record["at"],
                                                status=record["status"], checks=["archive_awb_missing"]))
                    continue
                committed = active or table == "otto_flights" and record["status"] in ("Committed", "Enroute", "Settling")
                details = item.get("unit_details") or units_by_awb.get(awb)
                issues, unit_lbs, unit_pieces = cargo_manifest.inspect(
                    {"awb": awb, "id": sid, "data": dict(item, unit_details=details)})
                reference = dict(source=source, operation=record[0], at=record["at"], status=record["status"],
                    station=station, awb=awb, shipment_id=sid, metadata_weight_lbs=item.get("weight_lbs"),
                    unit_weight_lbs=unit_lbs, metadata_pieces=item.get("pieces"), unit_pieces=unit_pieces,
                    manifest_findings=issues)
                by_id = known_ids.get(sid) if isinstance(sid, str) else None
                by_awb = known_awbs.get(awb)
                if by_id or by_awb:
                    stored = by_id or by_awb
                    alias = by_id and stored["booking_key"].startswith("ORDER:") and awb == stored["source_awb"]
                    conflicts = []
                    if sid and (not by_id or (by_awb and by_awb["id"] != sid)
                                or (awb != stored["awb"] and not alias)):
                        conflicts.append("archive_identity_conflict")
                    elif not sid:
                        conflicts.append("archive_identity_unverified")
                    if reused[awb] > 1:
                        conflicts.append("archive_duplicate_identity")
                    if units_by_awb.get(awb) and issues:
                        conflicts.append("archive_manifest_conflict")
                    if (cargo_manifest.weight(item.get("weight_lbs")) != cargo_manifest.weight(stored["gross_weight_lbs"])
                            or item.get("pieces") != stored["pieces"]):
                        fragments = [fragment for fragment in manifest.get("offloaded_cargo") or ()
                                     if isinstance(fragment, dict) and
                                     (fragment.get("awb") == awb or fragment.get("cargo_source_awb") == stored["source_awb"])]
                        quantities = [item, *fragments]
                        explained = bool(fragments and all(cargo_manifest.positive(q.get("weight_lbs")) is not None
                                                          and cargo_manifest.piece_count(q.get("pieces")) for q in quantities)
                            and cargo_manifest.total(q["weight_lbs"] for q in quantities) == stored["gross_weight_lbs"]
                            and sum(q["pieces"] for q in quantities) == stored["pieces"])
                        if not explained:
                            conflicts.append("archive_quantity_unverified")
                    if conflicts or not committed:
                        reference["checks"] = conflicts
                        linked[stored["id"]].append(reference)
                        if by_awb and by_id and by_id["id"] != by_awb["id"]:
                            linked[by_awb["id"]].append(reference)
                    continue
                row = archives.setdefault(awb, dict(shipment_id="archive:" + awb, awb=awb, station=station,
                    source=source, status=record["status"], gross_weight_lbs=None, metadata_weight_lbs=item.get("weight_lbs"),
                    pieces=None, metadata_pieces=item.get("pieces"), unit_weight_lbs=None, unit_pieces=None,
                    volume_m3=None, chargeable_kg=None, commercial_disposition="unverified", recognized_cents=None,
                    classification="Historical", severity="reconciliation", findings={"missing_shipment_row": True},
                    operational_implication=None, financial_implication="Match the archived release to its commercial evidence.",
                    action="Review the retained release and custody history before attributing it to a shipment.",
                    archive_references=[]))
                if committed:
                    row.update(classification="Protected", operational_implication="An active flight references this AWB.")
                if reused[awb] > 1:
                    row["findings"]["archive_duplicate_identity"] = True
                row["archive_references"].append(reference)
    for row in archives.values():
        weights = {cargo_manifest.positive(ref["metadata_weight_lbs"]) for ref in row["archive_references"]}
        # Use one known archival quantity per AWB only when all retained versions agree.
        if len(weights) == 1 and None not in weights:
            row["affected_weight_lbs"] = cargo_manifest.pounds(next(iter(weights)))
        else:
            row["findings"]["archive_weight_unverified"] = True
        yield row


def inspect(con, now, *, affected_only=False, airports=None):
    """Enumerate the entire retained shipment table in one consistent read transaction."""
    tables = tables_in(con)
    required = {"cargo_shipments", "cargo_movements"}
    if not required <= tables:
        raise ValueError("Snapshot is missing cargo shipment or movement tables.")
    held = held_manifests(con, tables)
    legacy = cargo_legacy.evidence_index(con, tables)
    from warehouses import onboard_cargo

    onboard = onboard_cargo(con) if {"airframes", "otto_flights", "otto_audit"} <= tables else {}
    counts, stations, sources, discrepancies, severity = (Counter() for _ in range(5))
    effect_index = defaultdict(list)
    if "cargo_commercial_effects" in tables:
        for effect in con.execute("""SELECT shipment_id,operation,lower_bound,upper_bound,amount_cents,voided_at,void_reason
            FROM cargo_commercial_effects ORDER BY id"""):
            evidence = dict(effect)
            effect_index[evidence.pop("shipment_id")].append(evidence)
    affected_weight = 0
    reviews = {}
    if "cargo_commercial_reviews" in tables:
        source = "cargo_effective_commercial_reviews" if "cargo_commercial_review_decisions" in tables else "cargo_commercial_reviews"
        reviews = {row["shipment_id"]: dict(row) for row in con.execute(f"SELECT * FROM {source}")}
    rows = []
    known_ids = {row["id"]: dict(row) for row in con.execute(
        "SELECT id,awb,source_awb,booking_key,gross_weight_lbs,pieces FROM cargo_shipments")}
    known_awbs = {row["awb"]: row for row in known_ids.values()}
    linked = defaultdict(list)
    orphans = list(archived_awbs(con, tables, known_ids, known_awbs, linked))

    def evidence():
        for stored in con.execute("SELECT * FROM cargo_shipments ORDER BY awb"):
            row = describe(con, dict(stored), tables, held, now, effect_index=effect_index, review_index=reviews,
                           onboard=onboard, legacy=legacy, airports=airports)
            refs = []
            for ref in linked.get(stored["id"], ()):
                checks = ref["checks"]
                if (ref["source"] in ("Human PIREP", "Otto") and
                        ref["status"] in ("Completed", "Delivered", "Delivered late", "Diverted") and not any(
                        event["event_type"] == "FLIGHT_ARRIVAL" and
                        (event["pirep_id"] == ref["operation"] and ref["source"] == "Human PIREP"
                         or (event["quantities"].get("otto_id") == ref["operation"]
                             or event["event_key"].startswith(f"OTTO:{ref['operation']}:")) and ref["source"] == "Otto")
                        for event in row["movements"])):
                    checks = [*checks, "archive_arrival_missing"]
                if checks:
                    refs.append(dict(ref, checks=checks))
                    row["findings"].update(dict.fromkeys(checks, True))
            if row["custody"]["recovery"] and any(ref["source"] in ("Human PIREP", "Otto")
                                                   for ref in linked.get(stored["id"], ())):
                row["custody"]["recovery"] = None
                row["classification"] = "Protected"
                row["action"] = "Retained manifests reference this AWB. Verify custody against the flight records."
            if refs:
                row["archive_references"] = refs
                if row["classification"] in ("Valid", "Repairable"):
                    row["custody"]["recovery"] = None
                    row["classification"] = "Protected" if row["held"] or row["reservation"] else (
                        "Historical" if row["status"] in HISTORICAL else "Conflicting")
                    row["severity"] = "reconciliation"
                    row["action"] = "Reconcile the retained release, identity and movements with its source records."
            yield row
        yield from orphans

    archived = 0
    for row in evidence():
        archived += row["shipment_id"].startswith("archive:")
        counts[row["classification"]] += 1
        if row["findings"]:
            stations[row["station"]] += 1
            sources[row["source"]] += 1
            discrepancies.update(row["findings"].keys())
            severity[row["severity"]] += 1
            affected_weight += cargo_manifest.positive(row.get("affected_weight_lbs", row["gross_weight_lbs"])) or 0
        if row["findings"] or not affected_only:
            rows.append(row)
    evidence_tables = {"bridge_inbound", "bridge_handoffs", "bridge_pieces", "bookings", "otto_flights", "pireps",
                       "cargo_commercial_terms", "cargo_commercial_effects", "cargo_commercial_reviews",
                       "cargo_commercial_operations"}
    return dict(summary=dict(snapshot_at=now, examined=sum(counts.values()), archive_only_awbs=archived, affected=sum(stations.values()),
                             affected_lbs=cargo_manifest.pounds(affected_weight) if affected_weight else 0,
                             classifications=dict(counts), stations=dict(stations), sources=dict(sources),
                             discrepancies=dict(discrepancies), severity=dict(severity),
                             missing_evidence_tables=sorted(evidence_tables - tables)), rows=rows)


def publication_rows(report):
    columns = set(CSV_FIELDS) | {"shipment_id", "custody", "movements", "archive_references"}
    return [(row["shipment_id"], row["awb"], row["station"], row["source"], row["classification"],
             row["gross_weight_lbs"], json.dumps({key: row.get(key) for key in columns}))
            for row in report["rows"] if row["findings"]]


def publish(con, report, *, prepared=None):
    """Replace the Staff display with the latest completed point-in-time scan."""
    summary = report["summary"]
    current = con.execute("SELECT completed_at FROM cargo_integrity_snapshot WHERE id=1").fetchone()
    if current and current[0] > summary["snapshot_at"]:
        return
    con.execute("DELETE FROM cargo_integrity_findings")
    con.executemany("INSERT INTO cargo_integrity_findings VALUES (?,?,?,?,?,?,?)",
                    publication_rows(report) if prepared is None else prepared)
    con.execute("INSERT OR REPLACE INTO cargo_integrity_snapshot VALUES (1,?,?)",
                (summary["snapshot_at"], json.dumps(summary)))


def repair_evidence(con, *, selected=None, administrative=False):
    from warehouses import onboard_cargo

    tables = tables_in(con)
    return (tables, held_manifests(con, tables), cargo_legacy.evidence_index(con, tables),
            onboard_cargo(con) if {"airframes", "otto_flights", "otto_audit"} <= tables else {},
            retained_manifest_references(con, tables, selected, administrative=administrative)
            if selected is not None else None)


def administrative_legacy_plan(con, row, identity, diagnostic, tables, retained):
    """Classify provisional booking inventory independently of historical cancellation."""
    history = movements(con, row["id"])
    key = row["booking_key"]
    owner = cargo_legacy.owner_identity(key)
    data = safe_object(row["data"])
    findings = diagnostic["findings"]
    state = diagnostic["custody"]
    reasons = []
    protected = []
    if ADMIN_LEGACY_EVIDENCE - tables:
        reasons.append("Required custody or financial evidence is unavailable.")
    if (row["status"] != "BOOKED" or row["reserved_booking_key"] is not None
            or row["reserved_previous_status"] is not None or not isinstance(owner, tuple)
            or diagnostic["source"] != "Human or legacy"):
        reasons.append("The AWB is not legacy provisional booking inventory.")
    if (state["active"] or diagnostic["held"] or state["category"] in ("retained_aboard", "airborne", "settling")
            or "booked_after_completed_operation" in findings or "conflicting_manifest_owners" in findings):
        protected.append("Booking, flight, aircraft or settlement custody references the AWB.")
    if retained:
        protected.append("A retained operational manifest or settlement record references the AWB.")
    if (diagnostic["bridge"] or cargo_network.external_custody(key, data) or data.get("customer_ref")
            or data.get("contract") or data.get("contract_id") or "bridge_inbound" in tables and con.execute(
                "SELECT 1 FROM bridge_inbound WHERE awb=? LIMIT 1", (row["awb"],)).fetchone()):
        protected.append("Partner cargo or a customer commitment references the AWB.")
    if diagnostic["terms"] or diagnostic["effects"] or diagnostic["review"] or diagnostic["recognized_cents"]:
        protected.append("Commercial terms, a financial review or recognition references the AWB.")
    if row["claimed_by"] is not None or row["claimed_until"] is not None:
        protected.append("This AWB has a pilot claim marker.")
    if (not data or "invalid_routing_reference" in findings or row["current_station"] != row["origin"]
            or cargo_manifest.positive(row["gross_weight_lbs"]) is None
            or findings.keys() & {"awb", "shipment_id", "destination"}):
        reasons.append("The recorded origin, route, identity or physical weight needs further review.")

    def provisional_history(event):
        details = safe_object(event["details"])
        return (event["to_station"] == row["origin"] and event["from_station"] in (None, row["origin"])
                and event["pirep_id"] is None and not (details.get("otto_id") or details.get("retained_aboard"))
                and (event["event_type"] == "BOOKED" and event["status"] == "BOOKED"
                     and event["event_key"].startswith(f"booking:{key}:")
                     or event["event_type"] == "BOOKING_CANCELLED" and details.get("booking_key") == key
                     and details.get("action") in ("cancelled", "expired")))

    if not any(event["event_type"] == "BOOKED" for event in history):
        reasons.append("The original provisional booking movement could not be verified.")
    if any(not provisional_history(event) for event in history):
        protected.append("Movement history includes transport, physical custody or an inconsistent booking reference.")
    if "provisional_booking_origin_record" not in findings and not protected:
        reasons.append("The current evidence does not classify this AWB as an orphaned provisional booking.")
    if protected or reasons:
        return dict(identity, classification="Protected" if protected else "Incomplete",
                    action=" ".join(protected + reasons))
    before = {field: row[field] for field in ("status", "reserved_booking_key", "reserved_previous_status",
                                               "claimed_by", "claimed_until")}
    proof = [key, row["source_awb"], row["origin"], row["destination"], row["current_station"],
             row["gross_weight_lbs"], row["pieces"], data, history]
    return dict(identity, classification="Administrative", recovery=ADMIN_LEGACY_WITHDRAWAL, before=before,
                after=dict(before, status="WITHDRAWN"),
                prerequisite=dict(owner=key, station=row["current_station"], gross_weight_lbs=row["gross_weight_lbs"],
                                  booking_movements=[event["id"] for event in history if event["event_type"] == "BOOKED"],
                                  historical_cancellation_retained=any(event["event_type"] == "BOOKING_CANCELLED"
                                                                       for event in history),
                                  no_custody_or_financial_reference=True,
                                  digest=sha256(json.dumps(proof, sort_keys=True).encode()).hexdigest()))


def repair_plan(con, awbs, now, *, handling=None, evidence=None, diagnostics=None, airports=None, administrative=False):
    if not isinstance(awbs, list) or not 1 <= len(awbs) <= MAX_REPAIRS or any(
            not isinstance(awb, str) or not 1 <= len(awb) <= 40 for awb in awbs) or len(set(awbs)) != len(awbs):
        raise ValueError(f"Choose 1 to {MAX_REPAIRS} distinct AWBs.")
    if handling and (not isinstance(handling, dict) or set(handling) - set(awbs)):
        raise ValueError("Handling evidence must reference a selected AWB.")
    tables, held, legacy, onboard, retained = evidence or repair_evidence(con, administrative=administrative)
    if administrative and retained is None:
        selected = dict(con.execute("SELECT id,awb FROM cargo_shipments WHERE awb IN (SELECT value FROM json_each(?))",
                                    (json.dumps(awbs),)))
        retained = retained_manifest_references(con, tables, selected, administrative=True)
    results = []
    for awb in awbs:
        row = con.execute("SELECT * FROM cargo_shipments WHERE awb=?", (awb,)).fetchone()
        if not row:
            raise ValueError(f"AWB {awb} was not found.")
        identity = dict(awb=awb, shipment_id=row["id"], revision=row["updated_at"])
        diagnostic = describe(con, dict(row), tables, held, now, legacy=legacy, onboard=onboard, airports=airports)
        if diagnostics is not None:
            diagnostics[awb] = diagnostic
        if administrative:
            results.append(administrative_legacy_plan(con, row, identity, diagnostic, tables, retained.get(row["id"])))
            continue
        if handling and awb in handling:
            data = safe_object(row["data"])
            original = interline_handling_receipt(dict(row), data, movements(con, row["id"]),
                                                 diagnostic["bridge"], held, now)
            if original is None or diagnostic["effects"] or diagnostic["review"]:
                raise ValueError(f"AWB {awb} is protected by custody or prior recognition.")
            if data["interline"].get("original_pieces") != original:
                raise ValueError(f"AWB {awb} requires separate verification of the original partner piece count.")
            results.append(dict(identity, classification="Repairable",
                                **handling_comparison(dict(row), data, handling[awb], original)))
            continue
        if diagnostic["classification"] != "Repairable":
            results.append(dict(identity, classification=diagnostic["classification"], action=diagnostic["action"]))
            continue
        if recovery := diagnostic["custody"]["recovery"]:
            if retained is None:
                selected = dict(con.execute("SELECT id,awb FROM cargo_shipments WHERE awb IN (SELECT value FROM json_each(?))",
                                            (json.dumps(awbs),)))
                retained = retained_manifest_references(con, tables, selected)
            if row["id"] in retained:
                results.append(dict(identity, classification="Protected",
                                    action="Retained manifests reference this AWB. Verify custody against the flight records."))
                continue
            before = {key: row[key] for key in ("status", "reserved_booking_key", "reserved_previous_status", "claimed_by", "claimed_until")}
            after = dict(before)
            if recovery == "release_expired_claim":
                after.update(claimed_by=None, claimed_until=None)
            else:
                after.update(status=row["reserved_previous_status"] if row["reserved_booking_key"] else "WITHDRAWN",
                             reserved_booking_key=None, reserved_previous_status=None)
            proof = [row["booking_key"], row["current_station"], row["origin"], row["destination"],
                     row["gross_weight_lbs"], row["pieces"], movements(con, row["id"])]
            digest = sha256(json.dumps(proof, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
            results.append(dict(identity, classification="Repairable", recovery=recovery, before=before, after=after,
                                prerequisite=dict(diagnostic["custody"], digest=digest)))
            continue
        data = safe_object(row["data"])
        after = {field: diagnostic["findings"][code]["expected"] for code, field in QUANTITY_FIELDS.items()
                 if code in diagnostic["findings"]}
        results.append(dict(identity, classification="Repairable", before={k: data[k] for k in after if k in data},
                            after=after))
    return results


def retained_manifest_references(con, tables, selected, *, administrative=False):
    """Check selected identities in retained manifests before a custody change."""
    references = defaultdict(list)
    if not selected:
        return references
    awbs = {awb: sid for sid, awb in selected.items()}
    sources = [("pireps", "detail", "$.dispatch.shipments", "$.shipment_id"),
               ("otto_flights", "detail", "$.booking.dispatch.shipments", "$.shipment_id")]
    if administrative:
        sources.extend([("pireps", "detail", "$.dispatch.offloaded_cargo", "$.shipment_id"),
                        ("pireps", "detail", "$.cargo_settlement.plan.lines", "$.id"),
                        ("cargo_commercial_operations", "result", "$.items", "$.shipment_id"),
                        ("cargo_commercial_operations", "result", "$.shipments", "$.shipment_id")])
    else:
        sources.append(("manual_pirep_booking_snapshots", "dispatch", "$.shipments", "$.shipment_id"))

    def record(table, sid, awb):
        for matched in {sid if isinstance(sid, str) and sid in selected else None,
                        awbs.get(awb) if isinstance(awb, str) else None} - {None}:
            if table not in references[matched]:
                references[matched].append(table)

    for table, column, path, identity in sources:
        if table not in tables:
            continue
        columns = {row["name"] for row in con.execute(f"PRAGMA table_info({table})")}
        if column not in columns:
            continue
        for sid, awb in con.execute(f"""
            SELECT json_extract(line.value,?),json_extract(line.value,'$.awb')
            FROM {table} AS source
            JOIN json_each(CASE WHEN json_valid(source.{column}) THEN json_extract(source.{column},?) END) AS line
            WHERE line.type='object'""", (identity, path)):
            record(table, sid, awb)
    def held_booking(table, booking):
        if not isinstance(booking, dict):
            return
        for line in cargo_network.held_booking_lines(booking):
            record(table, line.get("shipment_id"), line.get("awb"))
        released = booking.get("cargo_released_ids")
        selected_ids = booking.get("cargo_transfer_ids")
        if isinstance(selected_ids, list):
            for sid in selected_ids:
                if not isinstance(released, list) or sid not in released:
                    record(table, sid, None)
        deck = booking.get("rotation_aboard")
        if isinstance(deck, dict):
            for sid in deck:
                record(table, sid, None)

    if administrative:
        if "bookings" in tables:
            for row in con.execute("SELECT data FROM bookings"):
                held_booking("bookings", safe_object(row["data"]))
        if "otto_flights" in tables:
            for row in con.execute("SELECT detail FROM otto_flights WHERE status IN ('Committed','Enroute','Settling')"):
                flight = safe_object(row["detail"])
                held_booking("otto_flights", flight.get("booking"))
                remaining = flight.get("remaining")
                for sector in remaining if isinstance(remaining, list) else ():
                    if isinstance(sector, dict):
                        held_booking("otto_flights", sector.get("booking"))
    return references


def reversal_plan(con, reverse, now):
    original = con.execute("SELECT * FROM cargo_manifest_repairs WHERE operation=? AND reverses IS NULL", (reverse,)).fetchone()
    if not original or con.execute("SELECT 1 FROM cargo_manifest_repairs WHERE reverses=?", (reverse,)).fetchone():
        raise ValueError("The original repair is missing or was already reversed.")
    changes = []
    tables = tables_in(con)
    held = held_manifests(con, tables)
    for old in json.loads(original["changes"]):
        if old.get("recovery"):
            raise ValueError("Custody recovery cannot recreate a cancelled booking or expired claim. Use normal allocation.")
        stored = con.execute("SELECT * FROM cargo_shipments WHERE id=?", (old["shipment_id"],)).fetchone()
        if not stored or stored["updated_at"] != old["applied_at"]:
            raise ValueError(f"AWB {old['awb']} changed after the repair.")
        row = dict(stored)
        data = safe_object(row["data"])
        diagnosis = describe(con, row, tables, held, now)
        if old.get("handling_evidence"):
            blocked = (interline_handling_receipt(row, data, movements(con, row["id"]), diagnosis["bridge"], held, now) is None
                       or row["pieces"] != old["after"]["pieces"])
        else:
            blocked = protection(row, data, held, diagnosis["bridge"], now) or diagnosis["terms"]
        if (blocked or diagnosis["review"] or diagnosis["effects"]
                or any(data.get(key) != val for key, val in old["after"].items())):
            raise ValueError(f"AWB {old['awb']} now requires separate review.")
        changes.append(dict(old, before=old["after"], after=old["before"], revision=old["applied_at"]))
    return changes


def apply(con, operation, actor, approved, now, *, reverse=None, reason=None, evidence=None, airports=None,
          administrative_operation=None):
    """Caller holds an IMMEDIATE write transaction. Return the recorded result on exact retry."""
    approval = {"approved": approved, "reason": reason} if reason is not None else approved
    if administrative_operation:
        if not reason or reverse:
            raise ValueError("Administrative withdrawal requires an authorized bulk operation and reason.")
        approval["administrative_operation"] = administrative_operation
    request = json.dumps(approval, sort_keys=True)
    existing = con.execute("SELECT * FROM cargo_manifest_repairs WHERE operation=?", (operation,)).fetchone()
    if existing:
        if (existing["actor"], existing["request"], existing["reverses"]) != (actor, request, reverse):
            raise ValueError("That operation ID belongs to a different approval.")
        return json.loads(existing["changes"])
    if not isinstance(approved, list) or not approved or any(not isinstance(row, dict) or "awb" not in row for row in approved):
        raise ValueError("An approved dry-run comparison is required.")
    if reverse:
        changes = reversal_plan(con, reverse, now)
    else:
        handling = {entry["awb"]: entry["handling_evidence"] for entry in approved if "handling_evidence" in entry}
        changes = repair_plan(con, [entry["awb"] for entry in approved], now, handling=handling,
                              evidence=evidence, airports=airports, administrative=bool(administrative_operation))
        classification = "Administrative" if administrative_operation else "Repairable"
        if any(entry["classification"] != classification for entry in changes):
            raise ValueError("The batch includes an AWB that cannot be repaired.")
    if changes != approved:
        raise ValueError("The approved comparison has changed. Run a new dry-run.")
    for change in changes:
        if recovery := change.get("recovery"):
            sid = change["shipment_id"]
            if recovery == "release_expired_claim":
                cargo_network.release_claim(con, sid, change["before"]["claimed_by"])
                con.execute("UPDATE cargo_shipments SET updated_at=? WHERE id=?", (now, sid))
            elif recovery == ADMIN_LEGACY_WITHDRAWAL:
                from cargo_orders import withdraw_order

                proof = change["prerequisite"]
                shipment = dict(id=sid, status=change["before"]["status"], current_station=proof["station"])
                if not withdraw_order(con, shipment, now, actor, ADMIN_LEGACY_EVENT, f"legacy-admin:{operation}:{sid}",
                                      dict(operation=administrative_operation, batch=operation, actor=actor, reason=reason,
                                           booking_key=proof["owner"], previous_status=shipment["status"],
                                           eligibility=proof)):
                    raise ValueError("Administrative withdrawal did not produce the reviewed result.")
            else:
                cargo_network.release_booking(con, {}, None, actor=actor, only_ids={sid}, now=now,
                                              owner_key=change["prerequisite"]["owner"])
            columns = ",".join(change["after"])
            actual = con.execute(f"SELECT {columns} FROM cargo_shipments WHERE id=?", (sid,)).fetchone()
            if actual is None or dict(actual) != change["after"]:
                raise ValueError("The custody lifecycle did not produce the reviewed result.")
            change["applied_at"] = now
            continue
        row = con.execute("SELECT data FROM cargo_shipments WHERE id=?", (change["shipment_id"],)).fetchone()
        data = safe_object(row["data"])
        for key in change["before"].keys() - change["after"].keys():
            data.pop(key, None)
        data.update(change["after"])
        if change.get("handling_evidence"):
            con.execute("UPDATE cargo_shipments SET pieces=?,data=?,updated_at=? WHERE id=?",
                        (data["pieces"], json.dumps(data), now, change["shipment_id"]))
        else:
            con.execute("UPDATE cargo_shipments SET data=?,updated_at=? WHERE id=?",
                        (json.dumps(data), now, change["shipment_id"]))
        change["applied_at"] = now
    con.execute("INSERT INTO cargo_manifest_repairs VALUES (?,?,?,?,?,?)",
                (operation, actor, now, request, json.dumps(changes), reverse))
    return changes

CSV_FIELDS = ("awb", "shipment_id", "station", "source", "classification", "severity", "status",
              "custody_category", "verified_recovery",
              "gross_weight_lbs", "affected_weight_lbs", "metadata_weight_lbs", "unit_weight_lbs", "pieces", "metadata_pieces",
              "unit_pieces", "volume_m3", "chargeable_kg", "commercial_disposition", "commercial_movement",
              "recognized_cents", "remaining_cents",
              "findings", "operational_implication", "financial_implication", "action")


FINANCIAL_FIELDS = {"commercial_disposition", "commercial_movement", "recognized_cents", "remaining_cents", "financial_implication"}
FINANCIAL_FINDINGS = {"missing_commercial_terms", "frozen_terms_conflict", "recognition_without_terms",
                      "overlapping_recognition", "unsupported_recognition", "duplicate_recognition"}


def operational_findings(findings):
    # Finding payloads can include raw malformed metadata. Expose only finding names outside Finance.
    return {key: True for key in findings if key not in FINANCIAL_FINDINGS}


def write_csv(target, rows, *, finance=True):
    columns = CSV_FIELDS if finance else [key for key in CSV_FIELDS if key not in FINANCIAL_FIELDS]
    writer = csv.DictWriter(target, columns)
    writer.writeheader()
    for row in rows:
        values = {key: row.get(key) for key in columns}
        custody = row.get("custody") or {}
        values.update(custody_category=custody.get("category"), verified_recovery=custody.get("recovery"))
        findings = row["findings"] if finance else operational_findings(row["findings"])
        values["findings"] = json.dumps(findings, ensure_ascii=False)
        if not finance and row["findings"].keys() & FINANCIAL_FINDINGS:
            values["action"] = "Requires authorized reconciliation."
        for key, value in values.items():
            if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
                values[key] = "'" + value
        writer.writerow(values)
