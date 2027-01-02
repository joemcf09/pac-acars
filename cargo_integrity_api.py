"""Staff Cargo Demand Management integration for retained integrity findings."""

from collections import defaultdict
from contextlib import closing
import io
import sqlite3
import json
import re
from hashlib import sha256
from threading import Lock
import time
from uuid import UUID, uuid4

from flask import Response, jsonify, request, session
from itsdangerous import BadData, URLSafeTimedSerializer

import auth
import cargo_manifest
import cargo_network
import native_cargo
import cargo_integrity_bulk as bulk
import cargo_reconciliation as reconciliation
from cargo_management_api import can_manage
from finance_api import report_access
from staff_roles import text as staff_text
import uld_compatibility
import uld_load

AUDIT = Lock()
PAGE_SIZE = 25
SORT = {"awb": "awb", "station": "station", "source": "source",
        "classification": "classification", "weight": "gross_weight_lbs DESC"}
PRIVATE = {"Cache-Control": "private, no-store"}
SNAPSHOT_SECONDS = 8
SNAPSHOT_SINGLE_PASS_BYTES = 128 * 1024 * 1024
PREVIEW_SECONDS = 300


def classification_rows(con, station=None):
    """Stream the recorded restrictions of current warehouse stock and protected stock."""
    query = """SELECT id,awb,current_station,booking_key,reserved_booking_key,claimed_by,commodity,data,handling,
                     security_status,status,gross_weight_lbs
                FROM cargo_shipments WHERE current_station IS NOT NULL
                 AND (status IN ('AT_STATION','HELD_AT_STATION','BOOKED','AWAITING_PARTNER','EXCEPTION')
                      OR reserved_booking_key IS NOT NULL)"""
    if station is not None:
        query += " AND current_station=?"
    for row in con.execute(query, (station,) if station is not None else ()):
        item = dict(row)
        data = item["data"] = cargo_network.shipment_data(row["data"])
        raw_units = data.get("unit_details")
        sources = [u for u in raw_units if isinstance(u, dict)] if isinstance(raw_units, list) else []
        custody = ("External" if cargo_network.external_custody(row["booking_key"], data) or data.get("acmi")
                   or (row["booking_key"] or "").startswith("ACMI:") else
                   "Committed or held" if row["reserved_booking_key"] or row["claimed_by"] or
                   row["status"] not in ("AT_STATION", "HELD_AT_STATION") else "Station stock")
        reasons, codes = ["unverified_handling"], sorted(uld_load.shipment_codes(item))
        messages = ["Review the original handling-unit manifest."]
        if sources:
            assessed = uld_load.selection_handling(dict(item, data=dict(data, unit_details=sources),
                                                       claimed_by_me=bool(row["claimed_by"])))
            result = assessed["consolidation"]
            reasons, codes, messages = result["reason_codes"], assessed["shc"], result["reasons"]
            if len(sources) != len(raw_units) and "unverified_handling" not in reasons:
                reasons = [*reasons, "unverified_handling"]
                messages = [*messages, "Review the original handling-unit manifest."]
        native = native_cargo.model(data) if custody != "External" else None
        if not reasons and not native:
            continue
        states = tuple(sorted({str(unit.get("packaging_state") or data.get("packaging_state") or "Unrecorded")
                               for unit in sources or ({},)}))
        declared = any(unit.get("dg_entry") for unit in sources) or data.get("dg_entry")
        evidence = ("Incomplete unit evidence" if not sources or len(sources) != len(raw_units) else
                    "Stored declaration" if declared else "Stored markings and package groups")
        correction = (custody == "Station stock" and "repackable" in states and len(states) == 1
                      and uld_load.native_warehouse_order(item) and row["security_status"] in uld_compatibility.SCREENED
                      and not data.get("customer_ref") and not data.get(uld_compatibility.EVIDENCE)
                      and bool(sources) and len(sources) == len(raw_units) and not declared
                      and set(reasons) <= {"temperature", "perishable_food"}
                      and bool(uld_compatibility.catalogue_evidence(dict(data, shc=codes), sources)))
        if native:
            classification = ("Native evidence review" if set(reasons) & uld_load.EVIDENCE_REASONS else
                              "Native restricted or dedicated" if reasons else "Native fully classified")
            evidence = "PAC simulated catalogue"
        else:
            classification = ("External evidence review" if custody == "External" and set(reasons) & uld_load.EVIDENCE_REASONS
                              else "Legacy restricted" if sources else "Evidence review")
        needs_review = not native or bool(set(reasons) & uld_load.EVIDENCE_REASONS)
        yield dict(awb=row["awb"], station=row["current_station"], commodity=row["commodity"] or "Unknown",
                   profile=str(data.get("commodity_id") or row["commodity"] or "Unknown"),
                   version=str(native["version"] if native else data.get("commodity_version") or "Legacy"),
                   classification=classification,
                   codes=tuple(codes), packaging=states, custody=custody, reason_codes=tuple(reasons), reasons=tuple(messages),
                   evidence=evidence, policy_version=uld_load.HANDLING_POLICY_VERSION,
                   correction_candidate=correction, manual_review=custody == "Station stock" and needs_review,
                   pounds=cargo_manifest.pounds(cargo_manifest.positive(row["gross_weight_lbs"]) or 0))


def classification_review(con, station):
    """Aggregate the per-AWB assessment for the existing paged Staff table."""
    groups = defaultdict(lambda: [0, 0])
    for row in classification_rows(con, station):
        pounds = row.pop("pounds")
        row.pop("awb")
        key = tuple(row.items())
        groups[key][0] += 1
        groups[key][1] += cargo_manifest.weight(pounds)
    return [dict(key, awbs=count, pounds=float(pounds),
                 disposition=("Candidate for a separately approved dry run" if dict(key)["correction_candidate"] else
                              "Manual evidence review" if dict(key)["manual_review"] else
                              "Recorded native handling" if dict(key)["custody"] == "Station stock" else "Protected custody"))
            for key, (count, pounds) in sorted(groups.items(), key=lambda entry: (-entry[1][0], entry[0]))]


def comparison_digest(comparison):
    def normalize(value):
        # Browser JSON represents whole-valued floats such as 41299.0 as integers.
        if type(value) is float and value.is_integer():
            return int(value)
        if isinstance(value, dict):
            return {name: normalize(item) for name, item in value.items()}
        if isinstance(value, list):
            return [normalize(item) for item in value]
        return value

    return sha256(json.dumps(normalize(comparison), sort_keys=True, separators=(",", ":")).encode()).hexdigest()


class SnapshotBusy(Exception):
    """An audit could not capture a consistent database within its retry budget."""


def copy_snapshot(source, target):
    deadline = time.monotonic() + SNAPSHOT_SECONDS

    def progress(status, remaining, page_count):
        if status != sqlite3.SQLITE_DONE and time.monotonic() >= deadline:
            raise SnapshotBusy

    source.execute("PRAGMA busy_timeout=100")
    page_size = source.execute("PRAGMA page_size").fetchone()[0]
    page_count = source.execute("PRAGMA page_count").fetchone()[0]
    # Small databases can be copied with one read lock. A burst avoids restarting
    # the entire copy on each concurrent commit. Larger databases yield between bursts.
    pages = SNAPSHOT_SINGLE_PASS_BYTES // page_size
    source.backup(target, pages=pages if page_count <= pages else 1024, sleep=.005, progress=progress)


def _busy(exc):
    return (getattr(exc, "sqlite_errorcode", 0) & 0xFF) in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)


def publish_snapshot(con, report, prepared):
    deadline = time.monotonic() + 5
    con.execute("PRAGMA busy_timeout=100")
    while True:
        try:
            with con:
                con.execute("BEGIN IMMEDIATE")
                reconciliation.publish(con, report, prepared=prepared)
            return
        except sqlite3.OperationalError as exc:
            if not _busy(exc) or time.monotonic() >= deadline:
                raise
            time.sleep(.025)


def register(app, database, endpoint, *, airports=None, station_inventory):
    @app.get(endpoint + "/classification")
    def cargo_integrity_classification():
        station = request.args.get("station", "").strip().upper()
        with closing(database()) as con, con:
            con.execute("BEGIN")
            pilot = auth.session_pilot(con)
            if not pilot or not can_manage(con, pilot):
                return jsonify(error="Cargo demand management is required."), 403, PRIVATE
            if not re.fullmatch(r"[A-Z0-9]{4}", station):
                return jsonify(error="Enter a four-character station code."), 400, PRIVATE
            rows = classification_review(con, station)
            pages = max(1, (len(rows) + PAGE_SIZE - 1) // PAGE_SIZE)
            page = min(max(request.args.get("page", 1, type=int), 1), pages)
            return jsonify(station=station, awbs=sum(row["awbs"] for row in rows),
                           pounds=sum(row["pounds"] for row in rows), page=page, pages=pages,
                           rows=rows[(page - 1) * PAGE_SIZE:page * PAGE_SIZE]), 200, PRIVATE

    @app.get(endpoint)
    def cargo_integrity_findings():
        try:
            where, args = bulk.finding_filters(request.args)
        except ValueError as exc:
            return jsonify(error=str(exc)), 400, PRIVATE
        order = SORT.get(request.args.get("sort"), SORT["awb"])
        with closing(database()) as con, con:
            con.execute("BEGIN")
            pilot = auth.session_pilot(con)
            if not pilot:
                return jsonify(error="Sign in on the PAC website."), 403, PRIVATE
            audit = con.execute("SELECT summary FROM cargo_integrity_snapshot WHERE id=1").fetchone()
            summary = json.loads(audit[0]) if audit else None
            finance = report_access(con, pilot, "ledger", export=request.args.get("format") == "csv")
            if not finance and request.args.get("finding", "").strip() in reconciliation.FINANCIAL_FINDINGS:
                return jsonify(error="Financial report access is required for this finding filter."), 403, PRIVATE
            if summary and not finance:
                summary["discrepancies"] = reconciliation.operational_findings(summary["discrepancies"])
            query = "SELECT data FROM cargo_integrity_findings" + where + f" ORDER BY {order}, awb"
            if request.args.get("format") == "csv":
                rows = con.execute(query, args).fetchall()
                con.commit()
                output = io.StringIO()
                reconciliation.write_csv(output, (json.loads(row[0]) for row in rows), finance=finance)
                return Response(output.getvalue(), mimetype="text/csv",
                                headers=PRIVATE | {"Content-Disposition": "attachment; filename=awb-integrity.csv"})
            count = con.execute("SELECT COUNT(*) FROM cargo_integrity_findings" + where, args).fetchone()[0]
            pages = max(1, (count + PAGE_SIZE - 1) // PAGE_SIZE)
            page = min(max(request.args.get("page", 1, type=int), 1), pages)
            shown = []
            for row in con.execute(query + " LIMIT ? OFFSET ?", (*args, PAGE_SIZE, (page - 1) * PAGE_SIZE)):
                finding = json.loads(row[0])
                if not finance:
                    if finding["findings"].keys() & reconciliation.FINANCIAL_FINDINGS:
                        finding["action"] = "Requires authorized reconciliation."
                    finding["findings"] = reconciliation.operational_findings(finding["findings"])
                fields = ("shipment_id", "awb", "station", "source", "classification", "gross_weight_lbs",
                          "findings", "action", "status", "custody")
                if finance:
                    fields += ("commercial_disposition", "commercial_movement", "recognized_cents", "remaining_cents", "financial_implication")
                evidence = [{key: event.get(key) for key in ("event_type", "event_time", "from_station", "to_station", "status")}
                            for event in (finding.get("movements") or ())[-12:]]
                archives = [{key: record.get(key) for key in ("source", "at", "status", "checks")}
                            for record in (finding.get("archive_references") or ())[:12]]
                shown.append({key: finding.get(key) for key in fields} | {"events": evidence, "archives": archives})
            return jsonify(summary=summary, findings=shown, page=page, pages=pages, count=count, financial_access=finance,
                           can_repair=auth.scheduling_administrator(con, pilot),
                           confirmation=auth.ensure_website_csrf_scope() if can_manage(con, pilot) else None), 200, PRIVATE

    @app.get(endpoint + "/history")
    def cargo_integrity_history():
        with closing(database()) as con, con:
            con.execute("BEGIN")
            if not auth.scheduling_administrator(con, auth.session_pilot(con)):
                return jsonify(error="The CEO or a Site Administrator may view repair approvals."), 403, PRIVATE
            count = con.execute("SELECT COUNT(*) FROM cargo_manifest_repairs").fetchone()[0]
            pages = max(1, (count + PAGE_SIZE - 1) // PAGE_SIZE)
            page = min(max(request.args.get("page", 1, type=int), 1), pages)
            rows = []
            for row in con.execute("""SELECT * FROM cargo_manifest_repairs ORDER BY recorded_at DESC,operation DESC
                LIMIT ? OFFSET ?""", (PAGE_SIZE, (page-1)*PAGE_SIZE)):
                approval = json.loads(row["request"])
                changes = json.loads(row["changes"])
                rows.append(dict(operation=row["operation"], actor=row["actor"], recorded_at=row["recorded_at"],
                                 reverses=row["reverses"], reason=approval.get("reason") if isinstance(approval, dict) else None,
                                 changes=[{key: change[key] for key in ("awb", "recovery", "before", "after") if key in change}
                                          for change in changes]))
            return jsonify(history=rows, count=count, page=page, pages=pages), 200, PRIVATE

    def confirmed():
        scope = session.get("hoppie_csrf_scope")
        return scope and auth.same_origin_browser_request(app) and request.headers.get("X-Cargo-Confirmation") == scope

    @app.post(endpoint + "/scan")
    def cargo_integrity_scan():
        if not confirmed():
            return jsonify(error="Confirm this audit from the PAC website."), 403, PRIVATE
        if not AUDIT.acquire(blocking=False):
            return jsonify(error="A cargo integrity audit is already running."), 409, PRIVATE
        try:
            with closing(sqlite3.connect(":memory:")) as snapshot:
                snapshot.row_factory = sqlite3.Row
                with closing(database()) as con:
                    pilot = auth.session_pilot(con)
                    if not pilot or not can_manage(con, pilot):
                        return jsonify(error="Cargo demand management is required to run this audit."), 403, PRIVATE
                    capture = time.time()
                    copy_snapshot(con, snapshot)
                snapshot.execute("PRAGMA query_only=ON")
                report = reconciliation.inspect(snapshot, capture, affected_only=True, airports=airports)
            report["summary"]["completed_at"] = time.time()
            prepared = reconciliation.publication_rows(report)
            with closing(database()) as con:
                publish_snapshot(con, report, prepared)
            return jsonify(completed_at=report["summary"]["completed_at"]), 200, PRIVATE
        except SnapshotBusy:
            return jsonify(error="The database is busy. The previous integrity results are still available."), 503, PRIVATE
        except sqlite3.OperationalError as exc:
            if not _busy(exc):
                raise
            return jsonify(error="The database is busy. The previous integrity results are still available."), 503, PRIVATE
        finally:
            AUDIT.release()

    @app.post(endpoint + "/repair")
    def cargo_integrity_repair():
        if not confirmed():
            return jsonify(error="Confirm the remediation from the PAC website."), 403, PRIVATE
        if (request.content_length or 0) > 128_000:
            return jsonify(error="The remediation request is too large."), 400, PRIVATE
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return jsonify(error="Supply a remediation request."), 400, PRIVATE
        execute = body.get("apply") is True
        reverse = body.get("reverse")
        try:
            if reverse is not None:
                reverse = str(UUID(reverse))
            with closing(database()) as con, con:
                con.execute("BEGIN IMMEDIATE" if execute else "BEGIN")
                actor = auth.session_pilot(con)
                if not auth.scheduling_administrator(con, actor):
                    return jsonify(error="The CEO or a Site Administrator must approve remediation."), 403, PRIVATE
                now = time.time()
                signer = URLSafeTimedSerializer(app.secret_key, salt="pac-cargo-integrity-repair-v1")
                if not execute:
                    plan = (reconciliation.reversal_plan(con, reverse, now) if reverse else
                            reconciliation.repair_plan(con, body.get("awbs"), now, handling=body.get("handling_evidence")))
                    operation = str(uuid4())
                    token = signer.dumps(dict(operation=operation, actor=actor["id"], reverse=reverse,
                                              digest=comparison_digest(plan))) if all("after" in row for row in plan) else None
                    return jsonify(dry_run=True, comparison=plan, operation=operation, preview=token), 200, PRIVATE
                if "diagnostic_snapshot" in reconciliation.tables_in(con):
                    raise ValueError("Diagnostic exports are read-only. Use an authorized operational clone to test repairs.")
                if body.get("confirmed") is not True:
                    raise ValueError("Explicitly confirm the reviewed repair.")
                reason = staff_text(body.get("reason", ""), 240, "Administrative reason")
                if not reason:
                    raise ValueError("Enter an administrative reason.")
                operation = str(UUID(body.get("operation", "")))
                approved = body.get("approved")
                retry = con.execute("SELECT 1 FROM cargo_manifest_repairs WHERE operation=?", (operation,)).fetchone()
                try:
                    token = signer.loads(body.get("preview"), max_age=None if retry else PREVIEW_SECONDS)
                except (BadData, TypeError) as exc:
                    raise ValueError("Review a fresh server-signed repair preview.") from exc
                if token != dict(operation=operation, actor=actor["id"], reverse=reverse, digest=comparison_digest(approved)):
                    raise ValueError("The preview does not match this administrator and comparison.")
                changes = reconciliation.apply(con, operation, actor["id"], approved, now, reverse=reverse, reason=reason)
                return jsonify(operation=operation, changes=changes), 200, PRIVATE
        except sqlite3.Error:
            app.logger.exception("Cargo manifest remediation rolled back")
            return jsonify(error="The repair was rolled back. Refresh the audit and retry."), 409, PRIVATE
        except (ValueError, AttributeError, TypeError) as exc:
            error = str(exc) if isinstance(exc, ValueError) else "Supply a valid remediation request."
            return jsonify(error=error), 409, PRIVATE

    bulk.register(app, database, endpoint, confirmed, station_inventory, airports=airports,
                  preview_seconds=PREVIEW_SECONDS)
