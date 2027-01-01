"""Website-only controls for the durable database maintenance workflow."""

from contextlib import closing
from datetime import date, datetime, time as clock_time, timezone
import hmac
from pathlib import Path
import sqlite3
import tempfile
from threading import Thread
import time
from uuid import uuid4

from flask import Blueprint, jsonify, request, session

import auth
import database_maintenance as maintenance
from diagnostic_backups import online_snapshot
import pirep_documents as documents
import pirep_storage_audit as storage_audit
from maintenance_lock import Busy, hold, workspace

BASE = "/api/staff/database-maintenance"
PRIVATE = {"Cache-Control": "private, no-store"}
KINDS = ("analyze", "preview", "backup", "migration", "compaction", "pirep_audit")
ACTIONS = {
    "analyze": "ANALYZE",
    "pirep_audit": "ANALYZE PIREP STORAGE",
    "preview": "PREVIEW",
    "backup": "BACK UP",
    "start": "START MIGRATION",
    "pause": "PAUSE MIGRATION",
    "resume": "RESUME MIGRATION",
    "approve": "APPROVE COMPACTION",
    "cancel": "CANCEL COMPACTION",
}


def register(app, database, legacy_verified, backup_dir):
    bp = Blueprint("database_maintenance", __name__, url_prefix=BASE)

    def fail(message, code):
        return jsonify(error=message), code, PRIVATE

    def authorized(con, pid):
        current = auth.session_pilot(con)
        return current and current["id"] == pid and auth.scheduling_administrator(con, current)

    def actor(db):
        with closing(maintenance.connect(db, readonly=True)) as con:
            current = auth.session_pilot(con)
            return current["id"] if auth.scheduling_administrator(con, current) else None

    @bp.before_request
    def guarded():
        if not session.get("pid"):
            return fail("Sign in on the PAC website.", 401)
        try:
            if not auth.same_origin_browser_request(app) or not actor(database()):
                return fail("An active CEO or Site Administrator website session is required.", 403)
        except (OSError, sqlite3.Error):
            return fail("Database maintenance is temporarily unavailable.", 503)

    @bp.get("")
    def overview():
        db = database()
        try:
            after = int(request.args.get("after", 0))
            if not 0 <= after <= 2**63-1:
                raise ValueError
        except ValueError:
            return fail("Invalid skipped-record cursor.", 400)
        try:
            with closing(maintenance.control(db)) as control, closing(maintenance.connect(db, readonly=True)) as con:
                con.execute("BEGIN")
                sampled_at = time.time()
                state = maintenance.migration(con)
                evidence = {"enabled": documents.enabled(con), "conversion": documents.progress(con),
                            "components": documents.metrics(con)}
                storage = maintenance.storage(con, db) | {"sampled_at": sampled_at}
                analysis = maintenance.job(control, "pirep_audit_result")
                jobs = {kind: maintenance.job(control, kind) for kind in KINDS}
                try:
                    with hold(db):
                        for work in jobs.values():
                            if work and work["state"] in maintenance.ACTIVE:
                                work["state"] = "interrupted"
                except Busy:
                    pass
                plan = jobs["compaction"]
                if plan and plan["state"] == "approved" and plan["details"]["ends"] <= time.time():
                    plan["state"] = "expired"
                skips = [dict(row) for row in con.execute("""SELECT pirep_id,reason FROM pirep_telemetry_skips
                    WHERE generation=? AND pirep_id>? ORDER BY pirep_id LIMIT 51""",
                    (state.get("generation", 0), after))]
                history = [dict(row) for row in control.execute("SELECT at,actor,kind,event FROM audit ORDER BY id DESC LIMIT 50")]
                saved = maintenance.job(control, "verified_backup")
                receipt = saved and saved["details"]
                verified = legacy_verified()
                if receipt:
                    path = workspace(db) / receipt["name"]
                    if path.is_file() and path.stat().st_size == receipt["bytes"]:
                        verified = max(verified or 0, receipt["verified_at"])
                try:
                    maintenance.fresh_backup(control, db)
                    backup_ready = True
                except maintenance.Rejected:
                    backup_ready = False
                preview = jobs["preview"]
                run = jobs["migration"]
                migration_backup_ready = (backup_ready and preview and preview["state"] == "complete"
                                            and receipt["verified_at"] >= preview["updated"]
                                            and receipt["end_id"] >= preview["details"]["end_id"]
                                            and not (run and run["state"] == "complete" and run["updated"] > preview["updated"]))
                for work in jobs.values():
                    if work:
                        for key in ("digest", "identity", "rollback", "name", "backup"):
                            work["details"].pop(key, None)
            return jsonify(storage=storage, migration=state, document_storage=evidence, jobs=jobs,
                           pirep_analysis=analysis["details"] if analysis else None, skipped=skips[:50],
                           next=skips[49]["pirep_id"] if len(skips) > 50 else None, history=history,
                           backup_ready=backup_ready, migration_backup_ready=bool(migration_backup_ready),
                           verified_at=verified,
                           confirmation=auth.ensure_website_csrf_scope()), 200, PRIVATE
        except (OSError, sqlite3.Error):
            return fail("Database maintenance details are temporarily unavailable.", 503)

    def migration_storage(con, db):
        # Capture page PRAGMAs inside one read view. The main file is sampled adjacent to it.
        with con:
            con.execute("BEGIN")
            return storage_audit.measure_pages(con) | {
                "main_bytes": db.stat().st_size, "measured_at": time.time(),
            }

    def analyze_pireps(db, control, pid, cuts):
        deadline = time.monotonic() + 240
        folder = workspace(db)
        with tempfile.TemporaryDirectory(prefix="pirep-audit-", dir=folder) as temporary:
            snapshot = Path(temporary) / "logbook.db"
            source_files = storage_audit.file_sizes(db)
            source_measured_at = time.time()
            captured_at, _ = online_snapshot(db, snapshot, deadline)

            def progress(done, total):
                with control:
                    maintenance.record(control, "pirep_audit", "running", pid,
                                       dict(processed=done, total=total), audit=False)

            result = storage_audit.audit(snapshot, cuts=cuts, deadline=deadline, progress=progress)
        result.update(captured_at=captured_at, source_files=source_files, source_measured_at=source_measured_at)
        try:
            result["backup_inventory"] = storage_audit.backup_groups(backup_dir(), folder)
        except (OSError, TimeoutError):
            result["backup_inventory"] = None
        result["backup_measured_at"] = time.time()
        with control:
            maintenance.record(control, "pirep_audit_result", "complete", pid, result, audit=False)
        return dict(processed=result["totals"].get("scanned", 0), total=result["total"])

    def worker(lock, db, pid, kind, details, authorize_job):
        try:
            with closing(maintenance.control(db)) as control, closing(maintenance.connect(
                    db, readonly=kind != "migration")) as con:
                try:
                    if not authorize_job(con, pid):
                        raise maintenance.Rejected("The operator's maintenance authority changed.")
                    if kind in ("analyze", "preview"):
                        details = maintenance.scan(con, control, db, kind, pid, authorize_job)
                        state = "complete"
                    elif kind == "pirep_audit":
                        details = analyze_pireps(db, control, pid, details["cuts"])
                        state = "complete"
                    elif kind == "backup":
                        started = time.monotonic()
                        details = maintenance.archive_snapshot(con, db, maintenance.storage(con, db)["allocated"],
                                                              workspace(db), f"backup-{uuid4().hex}.zip")
                        details["elapsed"] = time.monotonic() - started
                        with control:
                            maintenance.record(control, "verified_backup", "complete", pid, details, audit=False)
                        state = "complete"
                    else:
                        state = maintenance.migrate(con, control, db, pid, details, authorize_job)
                        details["storage_after"] = migration_storage(con, db)
                except Exception as exc:
                    app.logger.warning("Database maintenance %s stopped", kind, exc_info=True)
                    details = details | {"message": str(exc) if isinstance(exc, maintenance.Rejected)
                                         else "The operation stopped. Review storage and the server log."}
                    state = "interrupted" if kind == "migration" else "failed"
                with control:
                    maintenance.record(control, kind, state, pid, details)
        finally:
            lock.__exit__(None, None, None)

    def compaction(control, con, db, action, pid, body):
        plan = maintenance.job(control, "compaction")
        if action == "cancel":
            if not plan or plan["state"] != "approved":
                raise maintenance.Rejected("There is no approved compaction to cancel.")
            with control:
                maintenance.record(control, "compaction", "cancelled", pid)
            return
        now = time.time()
        if plan and plan["state"] == "approved" and plan["details"]["ends"] > now:
            raise maintenance.Rejected("Cancel the existing window before approving another.")
        starts, ends = body.get("starts"), body.get("ends")
        if (type(starts) not in (float, int) or type(ends) not in (float, int)
                or not now <= starts <= now + 7 * 86400 or not 900 <= ends - starts <= 10800):
            raise maintenance.Rejected("Choose a future window within seven days lasting 15 minutes to three hours.")
        maintenance.fresh_backup(control, db)
        if maintenance.migration(con)["state"] in ("migrating", "restoring"):
            raise maintenance.Rejected("Finish the telemetry migration or rollback before compaction.")
        if documents.conversion_pending(con):
            raise maintenance.Rejected("Finish the PIREP document conversion or re-inline before compaction.")
        sizes = maintenance.storage(con, db)
        if not sizes["recoverable"]:
            raise maintenance.Rejected("SQLite reports no reusable database pages.")
        if sizes["free"] < sizes["compact_required"]:
            raise maintenance.Rejected("Insufficient filesystem headroom for compaction.")
        with control:
            maintenance.record(control, "compaction", "approved", pid,
                               dict(starts=starts, ends=ends, estimated=sizes["recoverable"],
                                    identity=maintenance.identity(db)), start=True)

    @bp.post("")
    def change():
        body = request.get_json(silent=True)
        token = request.headers.get("X-Maintenance-Confirmation", "")
        scope = session.get("hoppie_csrf_scope")
        if not scope or not hmac.compare_digest(scope.encode(), token.encode()):
            return fail("Refresh the workspace before confirming a maintenance operation.", 403)
        if (not isinstance(body, dict) or not isinstance(body.get("action"), str)
                or body["action"] not in ACTIONS or body.get("confirm") != ACTIONS[body["action"]]):
            return fail("Explicit confirmation is required for this maintenance operation.", 400)
        db, action = database(), body["action"]
        lock = None
        locked = False
        try:
            pid = actor(db)
            if not pid:
                return fail("Current maintenance authority is required.", 403)
            maintenance.require_online(db)
            if action == "pause":
                with closing(maintenance.control(db)) as control, control:
                    control.execute("BEGIN IMMEDIATE")
                    current = maintenance.job(control, "migration")
                    if not current or current["state"] != "running" or current["started"] != body.get("started"):
                        raise maintenance.Rejected("There is no running migration to pause.")
                    maintenance.record(control, "migration", "pausing", pid)
                return jsonify(ok=True), 202, PRIVATE

            lock = hold(db)
            lock.__enter__()
            locked = True
            with closing(maintenance.control(db)) as control, closing(maintenance.connect(db, readonly=True)) as con:
                if not authorized(con, pid):
                    return fail("Current maintenance authority is required.", 403)
                for kind in KINDS:
                    previous = maintenance.job(control, kind)
                    if previous and previous["state"] in maintenance.ACTIVE:
                        with control:
                            maintenance.record(control, kind, "interrupted", previous["actor"])
                if action in ("approve", "cancel"):
                    compaction(control, con, db, action, pid, body)
                    return jsonify(ok=True), 202, PRIVATE

                kind = "migration" if action in ("start", "resume") else action
                details = {}
                if kind == "pirep_audit":
                    cuts = {}
                    for key, label in (("fin03a", "FIN-03A"), ("uld", "ULD consolidation")):
                        value = body.get(key)
                        if value:
                            if not isinstance(value, str) or len(value) != 10:
                                return fail("Enter deployment dates in YYYY-MM-DD format.", 400)
                            try:
                                cuts[label] = datetime.combine(date.fromisoformat(value), clock_time(), timezone.utc).timestamp()
                            except ValueError:
                                return fail("Enter valid deployment dates.", 400)
                    details["cuts"] = cuts
                if kind == "migration":
                    maintenance.require_online(db, exclusive_change=True)
                    old = maintenance.job(control, kind)
                    state = maintenance.migration(con)
                    if state["state"] == "restoring":
                        raise maintenance.Rejected("Finish the existing offline telemetry rollback first.")
                    if action == "resume":
                        if state["state"] != "migrating" and not (old and old["state"] in ("paused", "interrupted")):
                            raise maintenance.Rejected("There is no interrupted migration to resume.")
                        if old and old["details"].get("identity") == maintenance.identity(db):
                            generation = old["details"].get("generation")
                            if generation is not None and generation == state.get("generation") and state["state"] == "complete":
                                with control:
                                    maintenance.record(control, kind, "complete", pid)
                                return jsonify(ok=True), 202, PRIVATE
                            if generation is None or generation == state.get("generation"):
                                details = {key: value for key, value in old["details"].items() if key != "message"}
                    elif state["state"] == "migrating":
                        raise maintenance.Rejected("Resume the interrupted FIN-03A migration.")
                    elif old and old["state"] == "complete" and (
                            maintenance.job(control, "preview") or {}).get("updated", 0) < old["updated"]:
                        raise maintenance.Rejected("Complete a new preview before starting another migration.")
                    if not details:
                        preview = maintenance.completed_preview(control, db)
                        if preview["candidates"] == 0 and state["state"] != "migrating":
                            raise maintenance.Rejected("The preview found no eligible inline telemetry.")
                        details = dict(identity=preview["identity"], end_id=preview["end_id"], total=preview["processed"])
                    saved = maintenance.fresh_backup(control, db, end_id=details["end_id"])
                    if saved["verified_at"] < (maintenance.job(control, "preview") or {}).get("updated", 0):
                        raise maintenance.Rejected("Verify a backup after reviewing this migration preview.")
                    maintenance.headroom(db, maintenance.RESERVE + maintenance.BATCH * maintenance.telemetry.MAX_BYTES)
                    if "storage_before" not in details:
                        details["storage_before"] = migration_storage(con, db)

                with control:
                    maintenance.record(control, kind, "running", pid, details, start=action != "resume")
            # Copy the session subject into the worker instead of using a Flask request context there.
            subject = session.get("pilot_subject")

            def authorize_job(con, pilot):
                current = auth._session_pilot(pilot, con)
                if not current or (current["recycled"] if subject is None else subject != current["session_subject"]):
                    return False
                return auth.scheduling_administrator(con, current)

            Thread(target=worker, args=(lock, db, pid, kind, details, authorize_job),
                   name=f"database-maintenance-{kind}", daemon=True).start()
            locked = False
            return jsonify(ok=True), 202, PRIVATE
        except (Busy, maintenance.Rejected) as exc:
            return fail(str(exc), 409)
        except (OSError, sqlite3.Error):
            app.logger.exception("Database maintenance admission failed")
            return fail("Database maintenance is temporarily unavailable.", 503)
        finally:
            if locked:
                lock.__exit__(None, None, None)

    app.register_blueprint(bp)
