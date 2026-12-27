"""Staff Cargo Demand Management integration for retained integrity findings."""

from contextlib import closing
import io
import sqlite3
import json
from threading import Lock
import time
from uuid import UUID, uuid4

from flask import Response, jsonify, request, session

import auth
import cargo_reconciliation as reconciliation
from cargo_management_api import can_manage
from finance_api import report_access

AUDIT = Lock()
PAGE_SIZE = 25
SORT = {"awb": "awb", "station": "station", "source": "source",
        "classification": "classification", "weight": "gross_weight_lbs DESC"}
PRIVATE = {"Cache-Control": "private, no-store"}
SNAPSHOT_SECONDS = 8
SNAPSHOT_SINGLE_PASS_BYTES = 128 * 1024 * 1024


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


def register(app, database, endpoint):
    @app.get(endpoint)
    def cargo_integrity_findings():
        filters, args = [], []
        for name in ("classification", "station", "source"):
            if value := request.args.get(name, "").strip()[:80]:
                filters.append(f"{name}=?")
                args.append(value)
        if text := request.args.get("q", "").strip()[:80]:
            filters.append("(instr(upper(awb), upper(?)) OR instr(upper(station), upper(?)))")
            args.extend((text, text))
        where = " WHERE " + " AND ".join(filters) if filters else ""
        order = SORT.get(request.args.get("sort"), SORT["awb"])
        with closing(database()) as con, con:
            con.execute("BEGIN")
            pilot = auth.session_pilot(con)
            if not pilot:
                return jsonify(error="Sign in on the PAC website."), 403, PRIVATE
            audit = con.execute("SELECT summary FROM cargo_integrity_snapshot WHERE id=1").fetchone()
            summary = json.loads(audit[0]) if audit else None
            finance = report_access(con, pilot, "ledger", export=request.args.get("format") == "csv")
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
                          "findings", "action")
                if finance:
                    fields += ("commercial_disposition", "commercial_movement", "recognized_cents", "remaining_cents", "financial_implication")
                shown.append({key: finding.get(key) for key in fields})
            return jsonify(summary=summary, findings=shown, page=page, pages=pages, count=count, financial_access=finance,
                           can_repair=auth.scheduling_administrator(con, pilot),
                           confirmation=auth.ensure_website_csrf_scope() if can_manage(con, pilot) else None), 200, PRIVATE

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
                    copy_snapshot(con, snapshot)
                report = reconciliation.inspect(snapshot, time.time(), affected_only=True)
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
        if (request.content_length or 0) > 32_000:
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
                if not execute:
                    plan = (reconciliation.reversal_plan(con, reverse, now) if reverse else
                            reconciliation.repair_plan(con, body.get("awbs"), now, handling=body.get("handling_evidence")))
                    return jsonify(dry_run=True, comparison=plan, operation=str(uuid4())), 200, PRIVATE
                operation = str(UUID(body.get("operation", "")))
                changes = reconciliation.apply(con, operation, actor["id"], body.get("approved"), now, reverse=reverse)
                return jsonify(operation=operation, changes=changes), 200, PRIVATE
        except sqlite3.Error:
            app.logger.exception("Cargo manifest remediation rolled back")
            return jsonify(error="The repair was rolled back. Refresh the audit and retry."), 409, PRIVATE
        except (ValueError, AttributeError, TypeError) as exc:
            error = str(exc) if isinstance(exc, ValueError) else "Supply a valid remediation request."
            return jsonify(error=error), 409, PRIVATE
