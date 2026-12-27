"""Warehouse and commercial evidence. Inspection never changes its database."""

from collections import Counter, defaultdict
import csv
import json

import cargo_manifest
import cargo_network
import cargo_revenue

CLASSIFICATIONS = ("Valid", "Repairable", "Incomplete", "Conflicting", "Protected", "Historical")
HISTORICAL = {"DELIVERED", "DELIVERED_LATE", "WITHDRAWN"}
RECEIPTS = {"ORDER_RECEIVED", "SPLIT_LOAD_WAITING"}
QUANTITY_FIELDS = {"metadata_weight": "weight_lbs", "metadata_pieces": "pieces"}
MAX_REPAIRS = 25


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


def flight_evidence(con, history, effects, tables):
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
        state = con.execute("SELECT state FROM cargo_commercial_operations WHERE operation=?", (operation,)).fetchone() \
            if "cargo_commercial_operations" in tables else None
        flight = None
        if mode == "OTTO" and "otto_flights" in tables:
            flight = con.execute("""SELECT flight_number,registration,dep,arr,status,revenue,cost,completed_at
                FROM otto_flights WHERE id=?""", (key,)).fetchone()
        elif mode == "PIREP" and "pireps" in tables:
            columns = {column["name"] for column in con.execute("PRAGMA table_info(pireps)")}
            fields = [field for field in ("flight_number", "registration", "dep", "arr", "status", "review_status",
                                          "revenue", "total_cost", "filed_at", "demo") if field in columns]
            if fields:
                flight = con.execute("SELECT " + ",".join(fields) + " FROM pireps WHERE id=?", (key,)).fetchone()
        result.append(dict(operation=operation, recognition_state=state[0] if state else None,
                           flight=dict(flight) if flight else None))
    return result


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


def protection(row, data, held, bridge, now):
    if (row["status"] not in cargo_network.WAITING_STATES or row.get("reserved_booking_key")
            or row["id"] in held[0] or row["awb"] in held[1]
            or row.get("claimed_by") and (row.get("claimed_until") or 0) >= now):
        return "Custody state, claim or flight commitment requires review."
    if bridge or cargo_network.external_custody(row["booking_key"], data):
        return "Partner custody or synchronization requires separate review."
    if data.get("contract") or data.get("contract_id") or data.get("customer_ref"):
        return "Customer or contract commitments require separate review."
    return None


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


def key_is_prepaid(row, data):
    return row["booking_key"].startswith("RECOVERY:") and bool(data.get("recovery_prepaid_lbs"))


def describe(con, row, tables, held, now, *, effect_index=None):
    data = safe_object(row["data"])
    findings, unit_lbs, unit_pieces = cargo_manifest.inspect(dict(row, data=data))
    manifest_findings = bool(findings)
    sid = row["id"]
    history = movements(con, sid)
    bridge = bridge_evidence(con, sid, tables, row["awb"])
    source = source_of(row, data, bridge, history)
    terms = review = None
    effects = []
    if "cargo_commercial_terms" in tables:
        terms = con.execute("SELECT * FROM cargo_commercial_terms WHERE shipment_id=?", (sid,)).fetchone()
    if "cargo_commercial_reviews" in tables:
        review = con.execute("""SELECT disposition,eligible_cents,reference,recorded_at
            FROM cargo_commercial_reviews WHERE shipment_id=?""", (sid,)).fetchone()
    if effect_index is not None:
        effects = effect_index.get(sid, [])
    elif "cargo_commercial_effects" in tables:
        effects = [dict(effect) for effect in con.execute("""SELECT operation,lower_bound,upper_bound,
            amount_cents,voided_at,void_reason FROM cargo_commercial_effects WHERE shipment_id=? ORDER BY id""", (sid,))]
    settled_flights = flight_evidence(con, history, effects, tables)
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
    if bridge.get("outbound"):
        handoff = bridge["outbound"]
        if (cargo_manifest.weight(handoff["weight_lbs"]) != cargo_manifest.weight(row["gross_weight_lbs"])
                or handoff["pieces"] != row["pieces"]):
            findings["bridge_handoff_conflict"] = True
    doc = data.get("awb_doc")
    doc = doc if isinstance(doc, dict) else {}
    cube, db_kg, doc_kg = doc.get("vol_m3"), row.get("chargeable_weight_kg"), doc.get("chg_kg")
    for name, value in (("volume_m3", cube), ("database_chargeable_kg", db_kg), ("document_chargeable_kg", doc_kg)):
        if value is not None and cargo_manifest.positive(value) is None:
            findings[name] = {"expected": "positive quantity", "found": value}
    # Chargeable weight on a frozen commercial quote is distinct from AWB paperwork rounding.
    if cube is None and source != "Interline inbound":
        findings["missing_recorded_volume"] = True
    if db_kg is None and doc_kg is not None:
        findings["missing_database_chargeable_weight"] = True
    if doc_kg is not None and db_kg is not None and doc_kg != db_kg and not terms:
        findings["chargeable_weight"] = {"expected": db_kg, "found": doc_kg}
    if terms:
        if (cargo_manifest.weight(terms["weight_lbs"]) != cargo_manifest.weight(row["gross_weight_lbs"])
                or terms["model"] == "tariff" and terms["origin"] != row["origin"]
                or terms["destination"] != row["destination"]
                or cargo_manifest.positive(terms["chargeable_kg"]) is None):
            findings["frozen_terms_conflict"] = True
        disposition = "sector_contract" if terms["model"] == "sector_contract" else (
            "no_charge" if terms["maximum_cents"] == 0 else "frozen_terms")
    elif review:
        disposition = review["disposition"]
    elif source == "Interline inbound":
        disposition = "external_unresolved"
    elif key_is_prepaid(row, data):
        disposition = "prepaid_recovery"
    else:
        disposition = "unverified" if effects else "no_frozen_terms"
    if source == "Interline inbound" and disposition in ("external_unresolved", "unresolved", "unverified"):
        findings["missing_commercial_terms"] = True
    if effects and not terms:
        findings["recognition_without_terms"] = True
    active_effects = sorted((e for e in effects if e["voided_at"] is None), key=lambda e: e["lower_bound"])
    if any(left["upper_bound"] > right["lower_bound"] for left, right in zip(active_effects, active_effects[1:])):
        findings["overlapping_recognition"] = True

    action = "No discrepancy found in retained records."
    classification = "Valid"
    protected = protection(row, data, held, bridge, now)
    if findings:
        if row["status"] in HISTORICAL:
            classification, action = "Historical", "Reconcile retained records separately. Preserve the historical shipment and ledger."
        elif protected or effects or terms or review:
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
                recognized_cents=sum(e["amount_cents"] for e in active_effects),
                movements=[{key: event[key] for key in event if key != "details"}
                           | {"quantities": {k: v for k, v in safe_object(event["details"]).items()
                                              if k in ("weight_lbs", "pieces", "intake_policy", "source_awbs", "otto_id")}}
                           for event in history],
                findings=findings, classification=classification, severity=severity, action=action,
                operational_implication="Dispatch requires a reconciled unit manifest." if manifest_findings else None,
                financial_implication="Entitlement is unverified. Review retained terms and coverage."
                if disposition in ("unresolved", "external_unresolved", "unverified") else None)


def archived_awbs(con, tables, known_ids, known_awbs):
    """Find retained manifest AWBs that have no persistent shipment row."""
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
            for item in manifest["shipments"]:
                if not isinstance(item, dict):
                    continue
                awb, sid = item.get("awb"), item.get("shipment_id")
                if not isinstance(awb, str) or not awb or awb in known_awbs or isinstance(sid, str) and sid in known_ids:
                    continue
                committed = active or table == "otto_flights" and record["status"] in ("Committed", "Enroute", "Settling")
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
                details = item.get("unit_details")
                if not details and isinstance(manifest.get("positions"), list):
                    details = [p for p in manifest["positions"] if isinstance(p, dict) and p.get("awb") == awb]
                issues, unit_lbs, unit_pieces = cargo_manifest.inspect(
                    {"awb": awb, "id": sid, "data": dict(item, unit_details=details)})
                row["archive_references"].append(dict(source=source, operation=record[0], at=record["at"],
                    status=record["status"], station=station, metadata_weight_lbs=item.get("weight_lbs"),
                    unit_weight_lbs=unit_lbs, metadata_pieces=item.get("pieces"), unit_pieces=unit_pieces,
                    manifest_findings=issues))
    for row in archives.values():
        weights = {cargo_manifest.positive(ref["metadata_weight_lbs"]) for ref in row["archive_references"]}
        # Use one known archival quantity per AWB only when all retained versions agree.
        if len(weights) == 1 and None not in weights:
            row["affected_weight_lbs"] = cargo_manifest.pounds(next(iter(weights)))
        else:
            row["findings"]["archive_weight_unverified"] = True
        yield row


def inspect(con, now, *, affected_only=False):
    """Enumerate the entire retained shipment table in one consistent read transaction."""
    tables = tables_in(con)
    required = {"cargo_shipments", "cargo_movements"}
    if not required <= tables:
        raise ValueError("Snapshot is missing cargo shipment or movement tables.")
    held = held_manifests(con, tables)
    counts, stations, sources, discrepancies, severity = (Counter() for _ in range(5))
    effect_index = defaultdict(list)
    if "cargo_commercial_effects" in tables:
        for effect in con.execute("""SELECT shipment_id,operation,lower_bound,upper_bound,amount_cents,voided_at,void_reason
            FROM cargo_commercial_effects ORDER BY id"""):
            evidence = dict(effect)
            effect_index[evidence.pop("shipment_id")].append(evidence)
    affected_weight = 0
    rows = []
    known_ids, known_awbs = set(), set()

    def evidence():
        for stored in con.execute("SELECT * FROM cargo_shipments ORDER BY awb"):
            known_ids.add(stored["id"])
            known_awbs.add(stored["awb"])
            yield describe(con, dict(stored), tables, held, now, effect_index=effect_index)
        yield from archived_awbs(con, tables, known_ids, known_awbs)

    archived = 0
    for row in evidence():
        archived += "archive_references" in row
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


def publish(con, report):
    """Replace the Staff display with the latest completed point-in-time scan."""
    summary = report["summary"]
    current = con.execute("SELECT completed_at FROM cargo_integrity_snapshot WHERE id=1").fetchone()
    if current and current[0] > summary["snapshot_at"]:
        return
    con.execute("DELETE FROM cargo_integrity_findings")
    con.executemany("INSERT INTO cargo_integrity_findings VALUES (?,?,?,?,?,?,?)",
                    ((row["shipment_id"], row["awb"], row["station"], row["source"], row["classification"],
                      row["gross_weight_lbs"], json.dumps(row)) for row in report["rows"] if row["findings"]))
    con.execute("INSERT OR REPLACE INTO cargo_integrity_snapshot VALUES (1,?,?)",
                (summary["snapshot_at"], json.dumps(summary)))


def repair_plan(con, awbs, now):
    if not isinstance(awbs, list) or not 1 <= len(awbs) <= MAX_REPAIRS or any(
            not isinstance(awb, str) or not 1 <= len(awb) <= 40 for awb in awbs) or len(set(awbs)) != len(awbs):
        raise ValueError(f"Choose 1 to {MAX_REPAIRS} distinct AWBs.")
    tables = tables_in(con)
    held = held_manifests(con, tables)
    results = []
    for awb in awbs:
        row = con.execute("SELECT * FROM cargo_shipments WHERE awb=?", (awb,)).fetchone()
        if not row:
            raise ValueError(f"AWB {awb} was not found.")
        identity = dict(awb=awb, shipment_id=row["id"], revision=row["updated_at"])
        diagnostic = describe(con, dict(row), tables, held, now)
        if diagnostic["classification"] != "Repairable":
            results.append(dict(identity, classification=diagnostic["classification"], action=diagnostic["action"]))
            continue
        data = safe_object(row["data"])
        after = {field: diagnostic["findings"][code]["expected"] for code, field in QUANTITY_FIELDS.items()
                 if code in diagnostic["findings"]}
        results.append(dict(identity, classification="Repairable", before={k: data[k] for k in after if k in data},
                            after=after))
    return results


def reversal_plan(con, reverse, now):
    original = con.execute("SELECT * FROM cargo_manifest_repairs WHERE operation=? AND reverses IS NULL", (reverse,)).fetchone()
    if not original or con.execute("SELECT 1 FROM cargo_manifest_repairs WHERE reverses=?", (reverse,)).fetchone():
        raise ValueError("The original repair is missing or was already reversed.")
    changes = []
    tables = tables_in(con)
    held = held_manifests(con, tables)
    for old in json.loads(original["changes"]):
        stored = con.execute("SELECT * FROM cargo_shipments WHERE id=?", (old["shipment_id"],)).fetchone()
        if not stored or stored["updated_at"] != old["applied_at"]:
            raise ValueError(f"AWB {old['awb']} changed after the repair.")
        row = dict(stored)
        data = safe_object(row["data"])
        diagnosis = describe(con, row, tables, held, now)
        if (protection(row, data, held, diagnosis["bridge"], now)
                or diagnosis["terms"] or diagnosis["review"] or diagnosis["effects"]
                or any(data.get(key) != val for key, val in old["after"].items())):
            raise ValueError(f"AWB {old['awb']} now requires separate review.")
        changes.append(dict(old, before=old["after"], after=old["before"], revision=old["applied_at"]))
    return changes


def apply(con, operation, actor, approved, now, *, reverse=None):
    """Caller holds an IMMEDIATE write transaction. Return the recorded result on exact retry."""
    request = json.dumps(approved, sort_keys=True)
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
        changes = repair_plan(con, [entry["awb"] for entry in approved], now)
        if any(entry["classification"] != "Repairable" for entry in changes):
            raise ValueError("The batch includes an AWB that cannot be repaired.")
    if changes != approved:
        raise ValueError("The approved comparison has changed. Run a new dry-run.")
    for change in changes:
        row = con.execute("SELECT data FROM cargo_shipments WHERE id=?", (change["shipment_id"],)).fetchone()
        data = safe_object(row["data"])
        for key in change["before"].keys() - change["after"].keys():
            data.pop(key, None)
        data.update(change["after"])
        con.execute("UPDATE cargo_shipments SET data=?,updated_at=? WHERE id=?",
                    (json.dumps(data), now, change["shipment_id"]))
        change["applied_at"] = now
    con.execute("INSERT INTO cargo_manifest_repairs VALUES (?,?,?,?,?,?)",
                (operation, actor, now, request, json.dumps(changes), reverse))
    return changes

CSV_FIELDS = ("awb", "shipment_id", "station", "source", "classification", "severity", "status",
              "gross_weight_lbs", "affected_weight_lbs", "metadata_weight_lbs", "unit_weight_lbs", "pieces", "metadata_pieces",
              "unit_pieces", "volume_m3", "chargeable_kg", "commercial_disposition", "recognized_cents",
              "findings", "operational_implication", "financial_implication", "action")


def write_csv(target, rows):
    writer = csv.DictWriter(target, CSV_FIELDS, extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        values = {key: row.get(key) for key in CSV_FIELDS}
        values["findings"] = json.dumps(row["findings"], ensure_ascii=False)
        for key, value in values.items():
            if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
                values[key] = "'" + value
        writer.writerow(values)
