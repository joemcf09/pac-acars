"""Verify AWBs against retained evidence and reconcile separately approved custody groups."""

from collections import Counter, defaultdict
from contextlib import closing
import csv
from hashlib import sha256
import io
import json
import math
import sqlite3
import time
from uuid import UUID, uuid4, uuid5

from flask import Response, jsonify, request
from itsdangerous import BadData, URLSafeSerializer

import auth
import cargo_legacy
import cargo_manifest
import cargo_reconciliation as reconciliation
import warehouses
from staff_roles import text as staff_text

MAX_CANDIDATES = 10_000
PUBLICATION_BATCH = 250
READ_SECONDS = 45
PAGE_SIZE = 25
ACTIONS = {"withdraw_cancelled_provisional": "A", "release_cancelled_transfer": "B", "release_expired_claim": "B"}
LEGACY_WITHDRAWAL = "G"
PRIVATE = {"Cache-Control": "private, no-store"}


def migrate(con):
    con.execute("""CREATE TABLE IF NOT EXISTS cargo_bulk_operations (
        id TEXT PRIMARY KEY, actor TEXT NOT NULL, subject TEXT, created_at REAL NOT NULL, state TEXT NOT NULL,
        preview TEXT, expires_at REAL, reason TEXT, approved_at REAL, finished_at REAL)""")
    con.execute("""CREATE TABLE IF NOT EXISTS cargo_bulk_records (
        operation TEXT NOT NULL REFERENCES cargo_bulk_operations(id), ordinal INTEGER NOT NULL,
        shipment_id TEXT NOT NULL, awb TEXT NOT NULL, station TEXT NOT NULL, lbs REAL NOT NULL,
        outcome TEXT NOT NULL, status TEXT NOT NULL, evidence TEXT NOT NULL, result TEXT,
        PRIMARY KEY(operation, ordinal)) WITHOUT ROWID""")
    con.execute("""CREATE UNIQUE INDEX IF NOT EXISTS cargo_bulk_active_shipment ON cargo_bulk_records(shipment_id)
        WHERE status='queued'""")
    con.execute("""CREATE INDEX IF NOT EXISTS cargo_bulk_queue ON cargo_bulk_records(operation,status,ordinal)""")
    con.execute("""CREATE INDEX IF NOT EXISTS cargo_bulk_history ON cargo_bulk_operations(created_at DESC,id)""")


def bounded_number(value):
    try:
        number = float(value)
    except (ValueError, TypeError, OverflowError) as exc:
        raise ValueError("Enter valid date or weight limits.") from exc
    if not math.isfinite(number) or number < 0:
        raise ValueError("Enter valid date or weight limits.")
    return number


def finding_filters(filters):
    clauses, args = [], []
    for name in ("classification", "station", "source"):
        if value := staff_text(filters.get(name, ""), 80, name):
            clauses.append(f"{name}=?")
            args.append(value.upper() if name == "station" else value)
    if search := staff_text(filters.get("q", ""), 80, "Search"):
        clauses.append("(instr(upper(awb),upper(?)) OR instr(upper(station),upper(?)))")
        args.extend((search, search))
    if finding := staff_text(filters.get("finding", ""), 80, "Finding"):
        clauses.append("EXISTS (SELECT 1 FROM json_each(data,'$.findings') WHERE key=?)")
        args.append(finding)
    for name, comparison in (("min_weight", ">="), ("max_weight", "<="), ("from_at", ">="), ("to_at", "<=")):
        if filters.get(name) not in ("", None):
            column = ("COALESCE(json_extract(data,'$.movements[#-1].event_time'),"
                      "json_extract(data,'$.archive_references[0].at'))"
                      if name.endswith("_at") else "gross_weight_lbs")
            clauses.append(f"{column}{comparison}?")
            args.append(bounded_number(filters[name]))
    return (" WHERE " + " AND ".join(clauses) if clauses else ""), args


def candidates(con, body):
    mode = body.get("mode")
    if mode == "orphans":
        # Include any booked provisional identity or reservation so live ownership can be checked.
        rows = con.execute("""SELECT id AS shipment_id,awb,current_station AS station,gross_weight_lbs
            FROM cargo_shipments WHERE status='BOOKED' ORDER BY awb LIMIT ?""", (MAX_CANDIDATES + 1,))
    elif mode == "legacy":
        rows = con.execute("""SELECT id AS shipment_id,awb,current_station AS station,gross_weight_lbs
            FROM cargo_shipments WHERE status='BOOKED' AND reserved_booking_key IS NULL
                AND booking_key LIKE 'PAC%:%' ORDER BY awb LIMIT ?""", (MAX_CANDIDATES + 1,))
    elif mode == "filtered":
        filters = body.get("filters", {})
        if not isinstance(filters, dict):
            raise ValueError("Supply valid finding filters.")
        if not con.execute("SELECT 1 FROM cargo_integrity_snapshot").fetchone():
            raise ValueError("Run the integrity audit before verifying filtered findings.")
        where, args = finding_filters(filters)
        rows = con.execute("SELECT * FROM cargo_integrity_findings" + where + " ORDER BY awb,shipment_id LIMIT ?",
                           (*args, MAX_CANDIDATES + 1))
    elif mode == "selected":
        selected = body.get("ids")
        if (not isinstance(selected, list) or not 1 <= len(selected) <= MAX_CANDIDATES
                or any(not isinstance(sid, str) or not 1 <= len(sid) <= 350 for sid in selected)):
            raise ValueError(f"Choose between 1 and {MAX_CANDIDATES:,} findings.")
        rows = con.execute("""SELECT * FROM cargo_integrity_findings
            WHERE shipment_id IN (SELECT value FROM json_each(?)) ORDER BY awb,shipment_id""", (json.dumps(selected),))
    else:
        raise ValueError("Choose selected findings, filtered findings, orphaned bookings or legacy candidates.")
    result = [dict(row) for row in rows]
    if len(result) > MAX_CANDIDATES:
        raise ValueError(f"Verification is limited to {MAX_CANDIDATES:,} candidates. Narrow the finding filters.")
    if mode == "selected" and len(result) != len(set(selected)):
        raise ValueError("Some selected findings are no longer in the audit. Refresh the selection.")
    return result


def groups(records, size):
    for start in range(0, len(records), size):
        yield records[start:start + size]


def outcome(diagnostic, plan, retained):
    if plan and plan.get("recovery") in ACTIONS:
        return ACTIONS[plan["recovery"]]
    if diagnostic is None:
        return "E"
    findings = diagnostic["findings"]
    if diagnostic["status"] in cargo_legacy.CLOSED and not findings:
        return "D"
    if (retained or diagnostic["custody"]["active"]
            or diagnostic["bridge"] or diagnostic["effects"] or diagnostic["review"]
            or diagnostic["terms"] or "booked_after_completed_operation" in findings
            or diagnostic["source"] in ("Interline inbound", "Interline outbound", "ACMI or contract", "Recovery")):
        return "E"
    if "booked_without_owning_booking" not in findings and plan["classification"] == "Protected":
        return "E"
    if diagnostic["classification"] == "Valid":
        return "D"
    return "F"


def verify(con, operation, body, now, *, airports=None):
    requested = candidates(con, body)
    administrative = body["mode"] == "legacy"
    stored = {row["id"]: row["awb"] for row in con.execute("""SELECT id,awb FROM cargo_shipments
        WHERE id IN (SELECT value FROM json_each(?))""", (json.dumps([row["shipment_id"] for row in requested]),))}
    plans, diagnostics = {}, {}
    evidence = reconciliation.repair_evidence(con, selected=stored, administrative=administrative)
    projected = "diagnostic_snapshot" in evidence[0]
    records = []
    for batch in groups(requested, reconciliation.MAX_REPAIRS):
        awbs = [stored[row["shipment_id"]] for row in batch if row["shipment_id"] in stored]
        if awbs:
            plans = {entry["awb"]: entry for entry in reconciliation.repair_plan(
                con, awbs, now, evidence=evidence, diagnostics=diagnostics, airports=airports,
                administrative=administrative)}
        for candidate in batch:
            sid = candidate["shipment_id"]
            awb = stored.get(sid, candidate["awb"])
            diagnostic = diagnostics.get(awb) if sid in stored else None
            plan = plans.get(awb) if diagnostic else None
            current = diagnostic or json.loads(candidate.get("data", "{}"))
            if body["mode"] == "orphans" and "booked_without_owning_booking" not in current.get("findings", {}):
                continue
            if administrative:
                classification = (plan or {}).get("classification")
                result = LEGACY_WITHDRAWAL if classification == "Administrative" else "E" if classification == "Protected" else "F"
            else:
                result = outcome(diagnostic, plan, sid in evidence[-1])
            if projected and result in ("A", "B"):
                result = "F"
            comparison = plan if result in ("A", "B", LEGACY_WITHDRAWAL) else None
            detail = dict(source=current.get("source"),
                          classification=(plan or {}).get("classification") if administrative else current.get("classification"),
                          status=current.get("status"), findings=sorted(current.get("findings", {})),
                          custody=current.get("custody"), destination=current.get("destination"),
                          review=("Projected evidence requires verification against an operational copy."
                                  if projected and not administrative else None)
                          or (plan or current).get("action") or (
                              "Eligible for administrative withdrawal. Historical cancellation is unverified."
                              if result == LEGACY_WITHDRAWAL else
                              "Verified against booking, movement, retained manifest and financial evidence." if comparison else
                              "Preserve the retained records pending custody verification."),
                          comparison=comparison,
                          retained_manifests=evidence[-1].get(sid, []),
                          movements=[{key: move.get(key) for key in (
                              "id", "event_type", "event_time", "from_station", "to_station", "status", "pirep_id")}
                              for move in (current.get("movements") or [])[-10:]])
            if administrative:
                detail["audit_classification"] = current.get("classification")
            weight = cargo_manifest.positive(current.get("gross_weight_lbs")) or cargo_manifest.positive(
                current.get("affected_weight_lbs"))
            records.append((operation, len(records) + 1, sid, awb, current.get("station", candidate["station"]),
                            float(weight or 0), result,
                            "verified", json.dumps(detail)))
        diagnostics.clear()
    return records


def changes_for(row):
    """Warehouse deltas attributable to a committed or independently verified transition."""
    change = json.loads(row["evidence"])["comparison"]
    lbs = row["lbs"]
    if row["outcome"] in ("A", LEGACY_WITHDRAWAL):
        return Counter(physical_lbs=-lbs, admission_used_lbs=-lbs, reserved_lbs=-lbs)
    if change["recovery"] == "release_cancelled_transfer":
        # The verification rejects live claims. Apply the same test as the warehouse availability view.
        return Counter(available_lbs=lbs, reserved_lbs=-lbs)
    return Counter()  # The expired claim was already available under the warehouse clock.


def station_changes(rows, *, unified):
    changes = defaultdict(Counter)
    for row in rows:
        adjustment = changes_for(row)
        if not unified:
            # Legacy admission uses transfer shelf inventory, excluding booked stock.
            adjustment["admission_used_lbs"] = adjustment["available_lbs"]
        changes[row["station"]].update(adjustment)
    return changes


def preview(con, operation, body, now, station_inventory):
    action = body.get("outcome")
    if action not in ("A", "B", LEGACY_WITHDRAWAL):
        raise ValueError("Review each recovery action separately.")
    stations = body.get("stations", [])
    selected = body.get("ordinals", [])
    if (not isinstance(stations, list) or len(stations) > MAX_CANDIDATES
            or any(not isinstance(item, str) or len(item) > 4 for item in stations)
            or not isinstance(selected, list) or len(selected) > MAX_CANDIDATES
            or any(type(item) is not int or not 1 <= item <= MAX_CANDIDATES for item in selected)):
        raise ValueError("Choose verified AWBs or stations.")
    if "ordinals" in body and not selected:
        raise ValueError("Select at least one verified AWB.")
    rows = con.execute("""SELECT * FROM cargo_bulk_records WHERE operation=? AND outcome=?
        AND (?='[]' OR station IN (SELECT value FROM json_each(?)))
        AND (?='[]' OR ordinal IN (SELECT value FROM json_each(?))) ORDER BY ordinal""",
        (operation, action, json.dumps(stations), json.dumps(stations), json.dumps(selected), json.dumps(selected))).fetchall()
    if not rows or selected and len(rows) != len(set(selected)):
        raise ValueError("Choose an eligible group for this recovery action.")
    config, unified, stock = station_inventory(con, now, {row["station"] for row in rows})
    summaries = []
    for code, delta in sorted(station_changes(rows, unified=unified).items()):
        fields = ("physical_lbs", "available_lbs", "reserved_lbs", "admission_used_lbs", "admission_headroom_lbs",
                  "onboard_lbs", "awaiting_partner_lbs")
        before = {key: stock[code][key] for key in fields}
        after = {key: max(0, value + delta[key]) for key, value in before.items()}
        after["admission_headroom_lbs"] = warehouses.station_capacity(
            code, config, after["physical_lbs"], after["admission_used_lbs"], unified=unified)["admission_headroom_lbs"]
        summaries.append(dict(station=code, before=before, after=after))
    result = dict(token=uuid4().hex, ordinals=[row["ordinal"] for row in rows], outcome=action, unified=unified,
                  previewed_at=now, count=len(rows), weight_lbs=sum(row["lbs"] for row in rows), stations=summaries,
                  financial_impact="No change to commercial terms, recognized amounts or the treasury.",
                  warning="Each AWB will be checked again. Other warehouse activity can change the station totals.")
    if action == LEGACY_WITHDRAWAL:
        result["cohort_digest"] = cohort_digest(rows)
    return result


def payload_digest(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def cohort_digest(rows):
    return payload_digest([[row["ordinal"], row["shipment_id"], row["awb"], row["outcome"],
                            row["station"], row["lbs"], row["evidence"]] for row in rows])


def binding(entry, review):
    preview_data = {key: value for key, value in review.items() if key not in ("token", "acknowledged")}
    return dict(operation=entry["id"], actor=entry["actor"], subject=entry["subject"],
                preview_digest=payload_digest(preview_data))


def operation_detail(con, operation, *, page=1, outcome_filter="", status_filter=""):
    oid = operation["id"]
    outcomes = {}
    counts = Counter()
    applied_outcomes = Counter()
    for row in con.execute("""SELECT outcome,status,COUNT(*) AS n,SUM(lbs) AS weight_lbs
                               FROM cargo_bulk_records WHERE operation=? GROUP BY outcome,status""", (oid,)):
        subtotal = outcomes.setdefault(row["outcome"], dict(count=0, weight_lbs=0))
        subtotal["count"] += row["n"]
        subtotal["weight_lbs"] += row["weight_lbs"]
        counts[row["status"]] += row["n"]
        if row["status"] == "applied":
            applied_outcomes[row["outcome"]] += row["n"]
    stored_preview = json.loads(operation["preview"]) if operation["preview"] else None
    where = " WHERE operation=? AND (?='' OR outcome=?) AND (?='' OR status=?)"
    args = (oid, outcome_filter, outcome_filter, status_filter, status_filter)
    total = con.execute("SELECT COUNT(*) FROM cargo_bulk_records" + where, args).fetchone()[0]
    pages = max(1, math.ceil(total / PAGE_SIZE))
    page = min(max(1, page), pages)
    shown = con.execute("SELECT * FROM cargo_bulk_records" + where + " ORDER BY ordinal LIMIT ? OFFSET ?",
                        (*args, PAGE_SIZE, (page - 1) * PAGE_SIZE))
    applied = con.execute("SELECT * FROM cargo_bulk_records WHERE operation=? AND status='applied'", (oid,)).fetchall()
    actual = station_changes(applied, unified=stored_preview["unified"]) if applied else {}
    return dict({key: operation[key] for key in (
                    "id", "actor", "state", "created_at", "expires_at", "reason", "approved_at", "finished_at")},
                examined=sum(counts.values()), outcomes=outcomes, counts=counts, applied_outcomes=applied_outcomes,
                approved=sum(counts[key] for key in ("queued", "applied", "skipped", "cancelled")),
                processed=counts["applied"] + counts["skipped"],
                weight_reconciled_lbs=sum(row["lbs"] for row in applied), actual_changes=actual,
                preview={key: value for key, value in stored_preview.items() if key != "ordinals"} if stored_preview else None,
                records=[dict(row) | {"evidence": json.loads(row["evidence"]), "result": json.loads(row["result"])}
                         if row["result"] else dict(row) | {"evidence": json.loads(row["evidence"])} for row in shown],
                page=page, pages=pages)


def require_actor(con):
    actor = auth.session_pilot(con)
    if not auth.scheduling_administrator(con, actor):
        raise PermissionError("The CEO or a Site Administrator must authorize bulk reconciliation.")
    return actor["id"], actor["session_subject"]


def owns(entry, actor):
    return (entry["actor"], entry["subject"]) == actor


def get_operation(con, operation):
    row = con.execute("SELECT * FROM cargo_bulk_operations WHERE id=?", (operation,)).fetchone()
    if not row:
        raise ValueError("Bulk reconciliation operation was not found.")
    return row


def approve(con, operation, body, now, *, signer=None):
    reason = staff_text(body.get("reason", ""), 240, "Administrative reason")
    reviewed = json.loads(operation["preview"]) if operation["preview"] else None
    administrative = reviewed and reviewed["outcome"] == LEGACY_WITHDRAWAL
    if administrative and body.get("acknowledged") is not True:
        raise ValueError("Acknowledge that historical cancellation evidence may be unavailable.")
    if operation["state"] in ("approved", "complete") and operation["preview"]:
        if (body.get("token") == reviewed["token"]
                and body.get("confirmed") is True and reason == operation["reason"]):
            return
    if operation["state"] != "verified" or not operation["preview"] or operation["expires_at"] < now:
        raise ValueError("Review a fresh bulk preview.")
    if body.get("token") != reviewed["token"] or body.get("confirmed") is not True:
        raise ValueError("Explicitly confirm the current server-generated preview.")
    if not reason:
        raise ValueError("Enter an administrative reason.")
    if "diagnostic_snapshot" in reconciliation.tables_in(con):
        raise ValueError("Diagnostic exports are read-only. Use an authorized operational clone to test repairs.")
    if administrative:
        try:
            signed = signer.loads(reviewed["token"]) if signer else None
        except BadData as error:
            raise ValueError("The administrative withdrawal preview signature is invalid.") from error
        cohort = con.execute("""SELECT * FROM cargo_bulk_records WHERE operation=?
            AND ordinal IN (SELECT value FROM json_each(?)) ORDER BY ordinal""",
            (operation["id"], json.dumps(reviewed["ordinals"]))).fetchall()
        if (signed != binding(operation, reviewed) or len(cohort) != reviewed["count"]
                or cohort_digest(cohort) != reviewed["cohort_digest"]):
            raise ValueError("The signed administrative withdrawal cohort has changed. Review a fresh preview.")
        reviewed["acknowledged"] = True
        con.execute("UPDATE cargo_bulk_operations SET preview=? WHERE id=?", (json.dumps(reviewed), operation["id"]))
    con.execute("""UPDATE cargo_bulk_records SET status='queued' WHERE operation=?
        AND ordinal IN (SELECT value FROM json_each(?))""", (operation["id"], json.dumps(reviewed["ordinals"])))
    con.execute("UPDATE cargo_bulk_operations SET state='approved',reason=?,approved_at=? WHERE id=?",
                (reason, now, operation["id"]))


def progress(con, oid):
    entry = get_operation(con, oid)
    processed = con.execute("""SELECT COUNT(*) FROM cargo_bulk_records
        WHERE operation=? AND status IN ('applied','skipped')""", (oid,)).fetchone()[0]
    return dict(state=entry["state"], processed=processed)


def step(con, operation, now, airports, processed):
    if operation["state"] in ("complete", "cancelled"):
        return
    if operation["state"] != "approved":
        raise ValueError("Approve a current bulk preview before processing.")
    oid = operation["id"]
    review = json.loads(operation["preview"])
    administrative = review["outcome"] == LEGACY_WITHDRAWAL
    if administrative and not review.get("acknowledged"):
        raise ValueError("Administrative withdrawal requires explicit acknowledgement.")
    if type(processed) is not int or processed < 0:
        raise ValueError("Load current operation progress before processing.")
    if progress(con, oid)["processed"] != processed:
        return  # The batch was already advanced by a retry or another browser tab.
    pending = con.execute("""SELECT * FROM cargo_bulk_records WHERE operation=? AND status='queued'
        ORDER BY ordinal LIMIT ?""", (oid, reconciliation.MAX_REPAIRS)).fetchall()
    exists = dict(con.execute("""SELECT id,awb FROM cargo_shipments WHERE id IN (SELECT value FROM json_each(?))""",
                              (json.dumps([row["shipment_id"] for row in pending]),)))
    same = [row["awb"] for row in pending if exists.get(row["shipment_id"]) == row["awb"]]
    evidence = reconciliation.repair_evidence(con, selected=exists, administrative=administrative)
    reviewed = {item["awb"]: item for item in reconciliation.repair_plan(
        con, same, now, evidence=evidence, airports=airports, administrative=administrative)} if same else {}
    eligible, skipped = [], []
    for row in pending:
        comparison = json.loads(row["evidence"])["comparison"]
        fresh = reviewed.get(row["awb"])
        if comparison == fresh and row["outcome"] == review["outcome"]:
            eligible.append((row["ordinal"], fresh))
        else:
            skipped.append((json.dumps(dict(reason="Identity, custody or evidence changed since preview.", current=fresh)),
                            oid, row["ordinal"]))
    if eligible:
        changes = reconciliation.apply(con, str(uuid5(UUID(oid), str(pending[0]["ordinal"]))), operation["actor"],
                                       [item for _, item in eligible], now, reason=operation["reason"],
                                       evidence=evidence, airports=airports, administrative_operation=oid if administrative else None)
        con.executemany("UPDATE cargo_bulk_records SET status='applied',result=? WHERE operation=? AND ordinal=?",
                        [(json.dumps(change), oid, ordinal) for (ordinal, _), change in zip(eligible, changes)])
    con.executemany("UPDATE cargo_bulk_records SET status='skipped',result=? WHERE operation=? AND ordinal=?", skipped)
    if not con.execute("SELECT 1 FROM cargo_bulk_records WHERE operation=? AND status='queued' LIMIT 1", (oid,)).fetchone():
        con.execute("UPDATE cargo_bulk_operations SET state='complete',finished_at=? WHERE id=?", (now, oid))


def export(con, entry):
    output = io.StringIO()
    fields = ("operation", "ordinal", "awb", "station", "lbs", "outcome", "status", "evidence", "result")
    approval_fields = ("actor", "reason", "approved_at", "finished_at")
    writer = csv.writer(output)
    writer.writerow(fields + approval_fields)
    for record in con.execute("SELECT * FROM cargo_bulk_records WHERE operation=? ORDER BY ordinal", (entry["id"],)):
        row = dict(record) | {key: entry[key] for key in approval_fields}
        writer.writerow(["'" + value if isinstance(value := row[key], str) and value.lstrip().startswith(("=", "+", "-", "@"))
                         else value for key in fields + approval_fields])
    return Response(output.getvalue(), mimetype="text/csv",
                    headers=PRIVATE | {"Content-Disposition": "attachment; filename=cargo-bulk-reconciliation.csv"})


def register(app, database, endpoint, confirmed, station_inventory, *, airports, preview_seconds):
    base = endpoint + "/bulk"

    def preview_signer():
        return URLSafeSerializer(app.secret_key, salt="cargo-administrative-legacy-withdrawal")

    @app.get(base)
    def bulk_history():
        try:
            with closing(database()) as con, con:
                require_actor(con)
                count = con.execute("SELECT COUNT(*) FROM cargo_bulk_operations").fetchone()[0]
                pages = max(1, math.ceil(count / PAGE_SIZE))
                page = min(max(request.args.get("page", 1, type=int), 1), pages)
                rows = con.execute("""SELECT id,actor,created_at,state,reason,approved_at,finished_at FROM cargo_bulk_operations
                    ORDER BY created_at DESC,id LIMIT ? OFFSET ?""", (PAGE_SIZE, (page - 1) * PAGE_SIZE))
                return jsonify(history=[dict(row) for row in rows], page=page, pages=pages), 200, PRIVATE
        except PermissionError as exc:
            return jsonify(error=str(exc)), 403, PRIVATE

    @app.get(base + "/<operation>")
    def bulk_detail(operation):
        try:
            with closing(database()) as con, con:
                con.execute("BEGIN")
                actor = require_actor(con)
                entry = get_operation(con, operation)
                if request.args.get("format") == "csv":
                    return export(con, entry)
                detail = operation_detail(con, entry, page=request.args.get("page", 1, type=int),
                                          outcome_filter=request.args.get("outcome", ""),
                                          status_filter=request.args.get("status", ""))
                detail["may_modify"] = owns(entry, actor)
                if not detail["may_modify"] and detail["preview"]:
                    detail["preview"].pop("token", None)
                return jsonify(detail), 200, PRIVATE
        except PermissionError as exc:
            return jsonify(error=str(exc)), 403, PRIVATE
        except ValueError as exc:
            return jsonify(error=str(exc)), 404, PRIVATE

    @app.post(base + "/verify")
    @app.post(base + "/<operation>/<action>")
    def bulk_mutate(operation=None, action="verify"):
        if not confirmed():
            return jsonify(error="Confirm this operation from the PAC website."), 403, PRIVATE
        if (request.content_length or 0) > 1_500_000:
            return jsonify(error="The bulk request is too large."), 400, PRIVATE
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return jsonify(error="Supply a bulk reconciliation request."), 400, PRIVATE
        now = time.time()
        try:
            with closing(database()) as con:
                con.execute("PRAGMA busy_timeout=2000")
                if action == "verify" and operation is None:
                    operation = str(uuid4())
                    with con:
                        con.execute("BEGIN")
                        actor = require_actor(con)
                        deadline = time.monotonic() + READ_SECONDS
                        con.set_progress_handler(lambda: time.monotonic() >= deadline, 2_000)
                        records = verify(con, operation, body, now, airports=airports)
                        con.set_progress_handler(None, 0)
                    if time.monotonic() >= deadline:
                        raise ValueError("Verification exceeded its time budget. Narrow the filters.")
                    with con:
                        con.execute("BEGIN IMMEDIATE")
                        if require_actor(con) != actor:
                            raise PermissionError("The requesting administrator changed during verification.")
                        con.execute("""INSERT INTO cargo_bulk_operations(id,actor,subject,created_at,state)
                            VALUES (?,?,?,?,'building')""", (operation, *actor, now))
                    for batch in groups(records, PUBLICATION_BATCH):
                        with con:
                            con.execute("BEGIN IMMEDIATE")
                            require_actor(con)
                            if get_operation(con, operation)["state"] != "building":
                                raise ValueError("Verification publication was cancelled.")
                            con.executemany("""INSERT INTO cargo_bulk_records
                                (operation,ordinal,shipment_id,awb,station,lbs,outcome,status,evidence)
                                VALUES (?,?,?,?,?,?,?,?,?)""", batch)
                    with con:
                        con.execute("BEGIN IMMEDIATE")
                        require_actor(con)
                        con.execute("UPDATE cargo_bulk_operations SET state='verified' WHERE id=? AND state='building'",
                                    (operation,))
                elif action in ("preview", "approve", "step", "cancel"):
                    with con:
                        con.execute("BEGIN" if action == "preview" else "BEGIN IMMEDIATE")
                        entry = get_operation(con, operation)
                        if not owns(entry, require_actor(con)):
                            raise PermissionError("Only the requesting administrator may modify this operation.")
                        if action == "preview":
                            if entry["state"] != "verified":
                                raise ValueError("This verification can no longer be previewed.")
                            reviewed = preview(con, operation, body, now, station_inventory)
                            if reviewed["outcome"] == LEGACY_WITHDRAWAL:
                                reviewed["token"] = preview_signer().dumps(binding(entry, reviewed))
                        elif action == "approve":
                            approve(con, entry, body, time.time(), signer=preview_signer())
                        elif action == "step":
                            if "diagnostic_snapshot" in reconciliation.tables_in(con):
                                raise ValueError("Diagnostic exports are read-only. Use an authorized operational clone to test repairs.")
                            step(con, entry, time.time(), airports, body.get("processed"))
                            return jsonify(operation=operation, **progress(con, operation)), 200, PRIVATE
                        elif entry["state"] not in ("complete", "cancelled"):
                            con.execute("UPDATE cargo_bulk_records SET status='cancelled' WHERE operation=? AND status='queued'",
                                        (operation,))
                            con.execute("UPDATE cargo_bulk_operations SET state='cancelled',finished_at=? WHERE id=?",
                                        (now, operation))
                    if action == "preview":
                        with con:
                            con.execute("BEGIN IMMEDIATE")
                            if not owns(entry, require_actor(con)):
                                raise PermissionError("The requesting administrator changed during preview.")
                            updated = con.execute("""UPDATE cargo_bulk_operations SET preview=?,expires_at=? WHERE id=?
                                AND state='verified'""", (json.dumps(reviewed), time.time() + preview_seconds, operation))
                            if not updated.rowcount:
                                raise ValueError("This verification can no longer be previewed.")
                else:
                    raise ValueError("Unknown bulk reconciliation action.")
                return jsonify(operation=operation), 200, PRIVATE
        except PermissionError as exc:
            return jsonify(error=str(exc)), 403, PRIVATE
        except sqlite3.IntegrityError as exc:
            if getattr(exc, "sqlite_errorname", "") == "SQLITE_CONSTRAINT_UNIQUE" and action == "approve":
                return jsonify(error="At least one AWB is queued in another approved bulk operation."), 409, PRIVATE
            app.logger.exception("Cargo bulk reconciliation transaction rolled back")
            return jsonify(error="The transaction rolled back. Previously committed batches are preserved."), 409, PRIVATE
        except sqlite3.OperationalError as exc:
            if getattr(exc, "sqlite_errorcode", None) in (sqlite3.SQLITE_INTERRUPT, sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                return jsonify(error="Verification timed out or the database is busy. Narrow filters or retry."), 409, PRIVATE
            raise
        except ValueError as exc:
            return jsonify(error=str(exc)), 409, PRIVATE
