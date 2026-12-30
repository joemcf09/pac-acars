"""Privileged, bounded diagnostics. Export data is projected into a fresh SQLite file."""

from collections import defaultdict
from contextlib import closing
from datetime import datetime, timezone
from hashlib import file_digest
from itertools import islice
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import sqlite3
import stat
import subprocess
import tempfile
from threading import Lock
import time
from zipfile import ZIP_DEFLATED, ZipFile

from flask import Response, jsonify, request, session
from itsdangerous import BadData, URLSafeTimedSerializer

import auth
from maintenance_lock import Busy, hold
from diagnostic_projection import FINANCE_SETTINGS, MAX_JSON_BYTES, PROFILES, PROJECTION_VERSION, Projection, SETTINGS
import staff_roles


BASE = "/api/staff/diagnostic-backups"
PRIVATE = {"Cache-Control": "private, no-store, max-age=0", "X-Content-Type-Options": "nosniff",
           "Referrer-Policy": "no-referrer"}
TITLE = "SANITIZED DIAGNOSTIC SNAPSHOT - NOT A PRODUCTION BACKUP"
PREVIEW_SECONDS = 300
EXPORT_SECONDS = 300
TRANSFER_SECONDS = 900
ANALYSIS_SECONDS = 4
DISK_RESERVE = 64 * 1024 * 1024
MUTEX = Lock()
ANALYSIS = Lock()
STATUS_LOCK = Lock()
STATUS = {}
INDEXES = {
    "cargo_shipments": ("id", "awb", "current_station,status", "reserved_booking_key,status"),
    "cargo_movements": ("shipment_id,event_time,id", "event_key", "pirep_id"),
    "cargo_commercial_terms": ("shipment_id", "root_id"),
    "cargo_commercial_effects": ("shipment_id,lower_bound", "operation"),
    "cargo_commercial_operations": ("operation",),
    "otto_flights": ("id",),
    "bookings": ("pilot_id",),
    "pireps": ("id", "booking_key"),
    "bridge_inbound": ("shipment_id",),
    "bridge_handoffs": ("shipment_id",),
    "bridge_pieces": ("id",),
    "cargo_commercial_review_decisions": ("shipment_id,sequence",),
}
REVIEW_VIEW = """CREATE VIEW cargo_effective_commercial_reviews AS
    SELECT r.*, NULL AS operation, NULL AS reason FROM cargo_commercial_reviews r
    WHERE NOT EXISTS (SELECT 1 FROM cargo_commercial_review_decisions d WHERE d.shipment_id=r.shipment_id)
    UNION ALL
    SELECT shipment_id,disposition,eligible_cents,reference,reviewer,recorded_at,operation,reason
    FROM cargo_commercial_review_decisions d
    WHERE d.sequence=(SELECT MAX(later.sequence) FROM cargo_commercial_review_decisions later
                      WHERE later.shipment_id=d.shipment_id)"""
LIMITATIONS = (
    "Credentials, protected account data, pilot profiles, free text, track coordinates, attachments, "
    "full archived payloads, and private integrations are excluded.",
    "Pseudonyms preserve operational links within this package. Identifiers can differ across packages.",
    "The general profile omits cargo relationships. Use the Cargo Integrity profile for cargo diagnostics.",
    "A checkpoint's presence is evidence of tracking, not a live position. External acknowledgements "
    "reflect only retained records. Some historical loadsheets did not record rejected offers.",
    "The settings file is sampled adjacent to database capture. Configuration audit rows are from the database snapshot.",
    "Use on isolated, read-only diagnostic copies. This is not a production restore artifact.",
)
CATEGORIES = (
    (("cargo_shipments", "cargo_orders", "cargo_features"), "Cargo and AWBs"),
    (("cargo_movements",), "Cargo movement history"),
    (("bookings", "manual_pirep_booking"), "Manifests"),
    (("pirep_telemetry",), "PIREP telemetry"),
    (("pireps", "pirep_", "manual_pirep"), "Human flights and PIREPs"),
    (("acars_",), "ACARS tracking and checkpoints"),
    (("otto_",), "Otto operations"),
    (("soc_", "acmi_"), "SOC schedules and dated sectors"),
    (("airframe", "mx_", "maint", "aog_"), "Fleet and maintenance"),
    (("wallet", "company_ledger", "cargo_commercial", "finance"), "Finance and treasury"),
    (("bridge_",), "Interline"),
    (("hoppie_", "communications"), "Communications and Hoppie"),
    (("staff_", "cargo_integrity", "cargo_manifest_repairs", "roles"), "Administration and audit history"),
)


def quote(name):
    return '"' + name.replace('"', '""') + '"'


def readonly(path):
    con = sqlite3.connect(Path(path).resolve(strict=True).as_uri() + "?mode=ro", uri=True, timeout=.15)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA query_only=ON")
    con.execute("PRAGMA trusted_schema=OFF")
    return con


def utc(value=None):
    return datetime.fromtimestamp(time.time() if value is None else value, timezone.utc).isoformat()


def source_version(root):
    try:
        result = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, timeout=2, capture_output=True, text=True, check=True)
        value = result.stdout.strip()
        if re.fullmatch(r"[a-f0-9]{40}", value):
            return value
    except (OSError, subprocess.SubprocessError):
        pass
    release = Path(root).name
    return release if re.fullmatch(r"[0-9]{8}-[0-9]{6}(?:-[a-f0-9]{7,40})?", release) else "unavailable"


def guard(workspace, deadline, forecast=0):
    if time.monotonic() > deadline:
        raise TimeoutError("Diagnostic preparation exceeded its time budget.")
    if shutil.disk_usage(workspace).free < forecast + DISK_RESERVE:
        raise OSError("Insufficient space for a diagnostic snapshot.")


def online_snapshot(live, raw, deadline):
    with closing(readonly(live)) as source, closing(sqlite3.connect(raw)) as output:
        wal = source.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        if wal:
            source.execute("BEGIN")
            source.execute("SELECT name FROM sqlite_schema LIMIT 1").fetchone()
            # Pin the read view only in WAL mode, where writers can commit during the copy.
            captured_at = time.time()
        page_size = source.execute("PRAGMA page_size").fetchone()[0]
        pages = source.execute("PRAGMA page_count").fetchone()[0]
        guard(raw.parent, deadline, pages * page_size * 3)

        def progress(status, remaining, total):
            guard(raw.parent, deadline)
            if status == sqlite3.SQLITE_DONE:
                capture["at"] = time.time()

        capture = {}
        # SQLite includes committed WAL pages and releases a read lock between batches.
        source.backup(output, pages=1024, progress=progress, sleep=.025)
    return (captured_at if wal else capture["at"]), raw.stat().st_size


def project_database(raw, clean, profile, projection, deadline):
    rules = PROFILES[profile][1]
    absent, rows_by_table = [], {}
    required = {"airframes", "pireps", "otto_flights"}
    if profile == "cargo":
        required |= {"bookings", "cargo_shipments", "cargo_movements", "cargo_commercial_terms"}
    if profile == "finance":
        required |= {"system_flights", "wallet", "company_ledger", "maint", "soc_rotation_instance"}
    with closing(readonly(raw)) as source, closing(sqlite3.connect(clean)) as target:
        source.set_progress_handler(lambda: time.monotonic() > deadline, 10_000)
        target.set_progress_handler(lambda: time.monotonic() > deadline, 10_000)
        target.execute("PRAGMA temp_store=FILE")
        target.execute("PRAGMA cache_size=-4096")
        target.execute("PRAGMA max_page_count=" + str(max(16_384, raw.stat().st_size // 2048)))
        source_objects = {row["name"]: row["type"] for row in source.execute("PRAGMA table_list")
                          if row["schema"] == "main"}
        if any(source_objects.get(table) != "table" for table in required):
            raise ValueError("Required diagnostic tables are unavailable.")
        schema_version = source.execute("PRAGMA user_version").fetchone()[0]
        with target:
            for name, columns in rules.items():
                if source_objects.get(name) != "table":
                    absent.append(name)
                    continue
                columns_available = {row["name"] for row in source.execute(f"PRAGMA table_xinfo({quote(name)})") if row["hidden"] == 0}
                if columns.keys() - columns_available:
                    raise ValueError(f"Unsupported diagnostic schema for {name}.")
                names = ",".join(map(quote, columns))
                # Never copy database DDL, row payloads, triggers, indexes, or extensions verbatim.
                numeric_id = profile == "finance" and name in ("pireps", "wallet", "company_ledger", "cargo_movements")
                definition = ",".join(quote(k) + (" INTEGER PRIMARY KEY" if numeric_id and k == "id"
                                                   else " TEXT" if v != "n" else "") for k, v in columns.items())
                target.execute(f"CREATE TABLE {quote(name)} ({definition})")
                where = (" WHERE action='cargo_demand_configuration' AND role_id='cargo_demand_management'"
                         if name == "staff_role_audit" else "")
                expressions = []
                for field, rule in columns.items():
                    column = quote(field)
                    if profile == "finance" and (name, field) == ("pireps", "detail"):
                        # Legacy detail can contain a full recorder track. Remove it in
                        # SQLite before fetching the retained object for sanitization.
                        expressions.append(f"""CASE WHEN detail IS NULL THEN NULL
                            WHEN typeof(detail)!='text' OR length(CAST(detail AS BLOB))>{MAX_JSON_BYTES} THEN 0
                            WHEN json_valid(detail) THEN json_remove(detail,'$.track','$.profile','$.timeline','$.events')
                            END""")
                    elif rule == "n":
                        expressions.append(f"CASE WHEN typeof({column}) IN ('integer','real') THEN {column} END")
                    elif rule == "redact":
                        expressions.append(f"CASE WHEN {column} IS NOT NULL THEN 'Redacted' END")
                    else:
                        limit = MAX_JSON_BYTES if isinstance(rule, tuple) else 1024
                        # Bound retrieval before SQLite constructs Python strings or BLOB objects.
                        expressions.append(f"CASE WHEN {column} IS NULL THEN NULL "
                                           f"WHEN typeof({column})='text' AND length(CAST({column} AS BLOB))<={limit} THEN {column} "
                                           "ELSE 0 END")
                cursor = source.execute(f"SELECT {','.join(expressions)} FROM {quote(name)}{where}")
                insert = f"INSERT INTO {quote(name)} VALUES ({','.join('?' for _ in columns)})"
                total = 0
                batch = []
                for row in cursor:
                    batch.append(tuple(projection.project(rule, value) for rule, value in zip(columns.values(), row)))
                    if len(batch) == 16 or any(isinstance(value, str) and len(value) > 65_536 for value in batch[-1]):
                        guard(clean.parent, deadline)
                        target.executemany(insert, batch)
                        total += len(batch)
                        batch.clear()
                target.executemany(insert, batch)
                total += len(batch)
                rows_by_table[name] = total
                for index, fields in enumerate(INDEXES.get(name, ())):
                    keys = fields.split(",")
                    if set(keys) <= columns.keys():
                        index_columns = ",".join(map(quote, keys))
                        target.execute(f"CREATE INDEX {quote('diag_' + name + '_' + str(index))} ON {quote(name)} ({index_columns})")
            if profile == "finance":
                from finance_reporting import migrate as finance_indexes

                finance_indexes(target)
                target.execute("CREATE INDEX idx_pireps_asset_filed ON pireps(asset_id,filed_at)")
                target.execute("CREATE INDEX idx_pireps_feed ON pireps(demo,review_status,filed_at)")
                target.execute("CREATE INDEX soc_sector_reports ON pireps(mission_id)")
                target.execute("CREATE INDEX idx_system_flight_time ON system_flights(completed_at)")
                target.execute("CREATE INDEX otto_history ON otto_flights(completed_at) WHERE status='Completed'")
            if {"cargo_commercial_reviews", "cargo_commercial_review_decisions"} <= rows_by_table.keys():
                target.execute(REVIEW_VIEW)
            target.execute("CREATE TABLE diagnostic_snapshot (profile TEXT, projection_version INTEGER, notice TEXT)")
            target.execute("INSERT INTO diagnostic_snapshot VALUES (?,?,?)", (profile, PROJECTION_VERSION, TITLE))
        if target.execute("PRAGMA integrity_check").fetchone()[0] != "ok" or target.execute("PRAGMA freelist_count").fetchone()[0]:
            raise ValueError("The clean diagnostic database could not be verified.")
    return schema_version, rows_by_table, absent


def export_directory(data):
    directory = Path(data) / ".diagnostic-exports"
    directory.mkdir(mode=0o700, exist_ok=True)
    expire_exports(data)
    return directory


def expire_exports(data):
    directory = Path(data) / ".diagnostic-exports"
    if not directory.exists() and not directory.is_symlink():
        return
    info = directory.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_mode & (stat.S_IRWXG | stat.S_IRWXO) and os.name == "posix":
        raise OSError("The diagnostic working directory must be private.")
    # Hard stops can bypass normal cleanup. Reap only our expired, non-symlink workspaces on the next export.
    cutoff = time.time() - EXPORT_SECONDS - TRANSFER_SECONDS - 60
    for entry in directory.glob("pac-diagnostic-*"):
        info = entry.lstat()
        if stat.S_ISDIR(info.st_mode) and info.st_mtime < cutoff:
            shutil.rmtree(entry)


def archive(live, data, settings, airports, fleet, routes, profile, root, update):
    """Return an anonymous file. The source copy and projection workspace are removed before streaming."""
    deadline = time.monotonic() + EXPORT_SECONDS
    projection = Projection(airports, fleet)
    directory = export_directory(data)
    zipped = tempfile.TemporaryFile(mode="w+b", dir=directory)
    try:
        with tempfile.TemporaryDirectory(prefix="pac-diagnostic-", dir=directory) as workspace_path:
            workspace = Path(workspace_path)
            raw, clean = workspace / "source.sqlite", workspace / "diagnostic.sqlite"
            update("capturing")
            captured, source_size = online_snapshot(live, raw, deadline)
            settings_copy = projection.project(FINANCE_SETTINGS if profile == "finance" else SETTINGS, settings())
            update("sanitizing")
            version, counts, absent = project_database(raw, clean, profile, projection, deadline)
            raw.unlink()
            # Catalogue references are reduced to known types, stations and flight identifiers.
            reference = [{"flight": projection.scalar("flight", row.get("id")),
                          "origin": projection.scalar("airport", (row.get("origin") or {}).get("icao")),
                          "destination": projection.scalar("airport", (row.get("destination") or {}).get("icao")),
                          "types": projection.project(["aircraft"], row.get("aircraft"))} for row in routes.values()]
            payloads = {"settings.json": json.dumps(settings_copy).encode(), "network.json": json.dumps(reference).encode()}
            update("compressing")
            with clean.open("rb") as handle:
                checksums = {"diagnostic.sqlite": file_digest(handle, "sha256").hexdigest()}
            checksums.update({name: file_hash(content) for name, content in payloads.items()})
            manifest = dict(notice=TITLE, profile=profile, projection_version=PROJECTION_VERSION, captured_at=utc(captured),
                            source_version=source_version(root), schema_version=version, source_database_bytes=source_size,
                            diagnostic_database_bytes=clean.stat().st_size, members_sha256=checksums,
                            projected_rows=counts, unavailable_tables=absent, sanitized_values=dict(projection.omissions),
                            limitations=LIMITATIONS)
            guard(workspace, deadline)
            with ZipFile(zipped, "w", compression=ZIP_DEFLATED, compresslevel=3) as package:
                with clean.open("rb") as handle, package.open("diagnostic.sqlite", "w", force_zip64=True) as member:
                    while chunk := handle.read(1024 * 1024):
                        guard(workspace, deadline)
                        member.write(chunk)
                for name, content in payloads.items():
                    package.writestr(name, content)
                package.writestr("diagnostic-manifest.json", json.dumps(manifest, indent=2, sort_keys=True))
            size = zipped.tell()
        zipped.seek(0)
        return zipped, size, manifest
    except BaseException:
        zipped.close()
        raise
    finally:
        projection.identifier.cache_clear()


def file_hash(content):
    import hashlib
    return hashlib.sha256(content).hexdigest()


def size(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return {"bytes": 0, "allocated_bytes": 0}
    if not stat.S_ISREG(info.st_mode):
        return {"bytes": 0, "allocated_bytes": 0}
    return {"bytes": info.st_size, "allocated_bytes": info.st_blocks * 512 if hasattr(info, "st_blocks") else None}


def tree_size(path, deadline):
    total, allocated, entries = 0, 0, 0
    if path.is_symlink() or not path.is_dir():
        return total, allocated
    for root, _, names in os.walk(path, followlinks=False):
        entries += len(names)
        if entries > 100_000 or time.monotonic() > deadline:
            raise TimeoutError("Storage inventory exceeded its budget.")
        for name in names:
            record = size(Path(root) / name)
            total += record["bytes"]
            if allocated is not None:
                used = record["allocated_bytes"]
                allocated = allocated + used if used is not None else None
    return total, allocated


def backup_inventory(folder):
    deadline = time.monotonic() + ANALYSIS_SECONDS
    entries = []
    paths = list(islice(folder.iterdir(), 501)) if folder.is_dir() else []
    if len(paths) > 500:
        raise TimeoutError("Backup inventory exceeded its entry budget.")
    for path in paths:
        if path.is_symlink() or not (path.is_dir() or path.suffix.lower() == ".zip"):
            continue
        if path.is_dir():
            total, allocated = tree_size(path, deadline)
            marker = path / "backup-complete.json"
            complete = marker.is_file() and not marker.is_symlink()
            database_bytes = size(path / "logbook.db")["bytes"]
        else:
            result = size(path)
            total, allocated, complete, database_bytes = result["bytes"], result["allocated_bytes"], False, None
        match = re.fullmatch(r"([0-9]{8}-[0-9]{6})(?:-([a-z-]+))?(?:\.zip)?", path.name)
        backup_type = match[2] if match and match[2] in ("startup", "manual", "before-restore", "nightly") else (
            "Directory" if path.is_dir() else "ZIP archive")
        # The legacy app names folders in server-local time. File metadata supplies the displayed UTC timestamp.
        entries.append(dict(name=path.name, at=path.stat().st_mtime, backup_type=backup_type,
                            bytes=total, allocated_bytes=allocated, database_bytes=database_bytes, complete=complete))
    return sorted(entries, key=lambda item: item["at"], reverse=True)


def storage(live, folder):
    files = {suffix or "main": size(Path(str(live) + suffix)) for suffix in ("", "-wal", "-shm", "-journal")}
    with closing(readonly(live)) as con:
        pages = {key: con.execute(f"PRAGMA {key}").fetchone()[0] for key in ("page_size", "page_count", "freelist_count")}
    backups = backup_inventory(folder)
    return dict(files=files, pages=pages, reusable_bytes=pages["page_size"] * pages["freelist_count"],
                used_page_bytes=pages["page_size"] * (pages["page_count"]-pages["freelist_count"]),
                backup_bytes=sum(item["bytes"] for item in backups),
                latest_complete_bytes=next((item["bytes"] for item in backups if item["complete"]), None),
                free_filesystem_bytes=shutil.disk_usage(live.parent).free, backups=backups)


def analyze(live, *, connect=readonly):
    deadline = time.monotonic() + ANALYSIS_SECONDS
    with closing(connect(live)) as con:
        con.set_progress_handler(lambda: time.monotonic() > deadline, 1000)
        try:
            rows = con.execute("""SELECT d.name,s.type,s.tbl_name AS related_table,d.pgsize AS bytes
                FROM dbstat d LEFT JOIN sqlite_schema s ON s.name=d.name
                WHERE d.aggregate=TRUE ORDER BY bytes DESC,d.name""").fetchall()
        except sqlite3.OperationalError as exc:
            if "no such table: dbstat" in str(exc):
                return {"objects": [], "available": False,
                        "message": "This SQLite build does not provide dbstat. File and page estimates are available above."}
            raise
        page_size = con.execute("PRAGMA page_size").fetchone()[0]
        page_count = con.execute("PRAGMA page_count").fetchone()[0]
        denominator = page_size*page_count
        groups = defaultdict(int)
        objects = []
        for row in rows:
            item = dict(row)
            source = item["related_table"] or item["name"]
            item["area"] = next((label for prefixes, label in CATEGORIES if source.startswith(prefixes)), "Other or unclassified")
            item["type"] = item["type"] or "SQLite metadata"
            groups["Indexes" if item["type"] == "index" else item["area"]] += item["bytes"]
            item["percent"] = round(item["bytes"]*100/denominator, 2)
            item["count"] = None
            if item["type"] == "table" and item["bytes"] <= page_size*8 and time.monotonic() < deadline-.35:
                item["count"] = con.execute(f"SELECT COUNT(*) FROM {quote(item['name'])}").fetchone()[0]
            objects.append(item)
        return dict(available=True, objects=objects, grouped=dict(groups),
                    unclassified_bytes=max(0, denominator-sum(groups.values())))


def register(app, context):
    database = lambda: Path(context["DB_PATH"]).resolve()
    signed = lambda: URLSafeTimedSerializer(app.secret_key, salt="pac-diagnostic-download-v1")

    def actor():
        # Read authorizations without invoking migrations or bearer last-used telemetry.
        with closing(readonly(database())) as con:
            pilot = auth.session_pilot(con)
            return pilot["id"] if auth.scheduling_administrator(con, pilot) else None

    def audit(pilot, details):
        with closing(context["db"]()) as con, con:
            con.execute("PRAGMA busy_timeout=500")
            staff_roles.audit(con, pilot, "diagnostic_snapshot", "diagnostic_export", None, details)

    def failed(message, status):
        return jsonify(error=message), status, PRIVATE

    @app.get(BASE)
    def diagnostic_overview():
        pilot = actor()
        if not pilot or not auth.same_origin_browser_request(app):
            return failed("An eligible CEO or Site Administrator website session is required.", 403)
        scope = auth.ensure_website_csrf_scope()
        try:
            overview = storage(database(), Path(context["BACKUP_DIR"]))
        except (OSError, sqlite3.Error, TimeoutError):
            return failed("Storage details are temporarily unavailable.", 503)
        request_id = secrets.token_urlsafe(16)
        overview.update(profiles={key: value[0] for key, value in PROFILES.items()}, request_id=request_id,
                        confirmation=signed().dumps([pilot, scope, request_id]))
        return jsonify(overview), 200, PRIVATE

    @app.get(BASE + "/progress")
    def diagnostic_progress():
        pilot = actor()
        if not pilot or not auth.same_origin_browser_request(app):
            return failed("An eligible website session is required.", 403)
        with STATUS_LOCK:
            return jsonify(STATUS.get("progress", {}) if STATUS.get("pilot") == pilot and
                           STATUS.get("session") == session.get("hoppie_csrf_scope") else {}), 200, PRIVATE

    def confirmed(pilot, token):
        if not pilot or not auth.same_origin_browser_request(app) or not session.get("hoppie_csrf_scope"):
            return False
        try:
            approval = signed().loads(token, max_age=PREVIEW_SECONDS)
            if isinstance(approval, list) and len(approval) == 3 and approval[:2] == [pilot, session["hoppie_csrf_scope"]]:
                return approval[2]
        except (BadData, TypeError, AttributeError):
            return False

    @app.post(BASE + "/analysis")
    def diagnostic_analysis():
        pilot = actor()
        if not confirmed(pilot, request.headers.get("X-Diagnostic-Confirmation")):
            return failed("Review a fresh diagnostic confirmation from the PAC website.", 403)
        if not ANALYSIS.acquire(blocking=False):
            return failed("Database analysis is already in progress.", 409)
        try:
            with hold(database()):
                return jsonify(analyze(database())), 200, PRIVATE
        except Busy as exc:
            return failed(str(exc), 409)
        except (OSError, sqlite3.Error):
            return failed("Database analysis did not finish within its read budget.", 503)
        finally:
            ANALYSIS.release()

    @app.post(BASE + "/download")
    def diagnostic_download():
        if (request.content_length or 0) > 16_384:
            return failed("The diagnostic confirmation is too large.", 400)
        pilot = actor()
        request_id = confirmed(pilot, request.form.get("confirmation"))
        if not request_id:
            return failed("Review a fresh diagnostic confirmation from the PAC website.", 403)
        profile = request.form.get("profile")
        if profile not in PROFILES or request.form.get("reviewed") != "yes":
            return failed("Confirm one of the listed diagnostic profiles.", 400)
        if not MUTEX.acquire(blocking=False):
            return failed("A diagnostic download is already in progress.", 409)

        def update(stage):
            with STATUS_LOCK:
                STATUS["progress"] = {"phase": stage, "at": time.time(), "request_id": request_id}

        with STATUS_LOCK:
            if STATUS.get("progress", {}).get("request_id") == request_id:
                MUTEX.release()
                return failed("Review a new confirmation for another export.", 409)
            STATUS.update(pilot=pilot, session=session["hoppie_csrf_scope"], progress={})
        handle = None
        try:
            source = database()
            with hold(source):
                original = source.stat()
                audit(pilot, {"profile": profile, "result": "started", "source_version": source_version(app.root_path)})
                handle, length, manifest = archive(source, context["DATA"], context["settings"], context["AIRPORTS"],
                                                   context["FLEET"], context["ROUTES"], profile, app.root_path, update)
                if not os.path.samestat(original, database().stat()):
                    raise OSError("The source database changed during preparation.")
            if actor() != pilot:
                raise PermissionError("Authority changed during preparation.")
            details = {key: manifest[key] for key in ("profile", "captured_at", "source_version")}
            audit(pilot, details | {"result": "prepared", "bytes": length})
        except Busy as exc:
            update("failed")
            MUTEX.release()
            return failed(str(exc), 409)
        except Exception as exc:
            if handle:
                handle.close()
            update("failed")
            try:
                audit(pilot, {"profile": profile, "result": "failed", "error_type": type(exc).__name__})
            except (sqlite3.Error, OSError):
                app.logger.warning("Diagnostic failure audit could not be recorded.")
            finally:
                MUTEX.release()
            app.logger.warning("Diagnostic preparation failed (%s)", type(exc).__name__)
            if isinstance(exc, PermissionError):
                return failed("Current diagnostic download authority is required.", 403)
            return failed("Diagnostic preparation failed. Check the Staff audit and available storage.", 503)

        sent = 0
        closed = False
        deadline = time.monotonic()+TRANSFER_SECONDS

        def close():
            nonlocal closed
            if closed:
                return
            closed = True
            handle.close()
            try:
                outcome = "downloaded" if sent == length else "interrupted"
                update(outcome)
                audit(pilot, details | {"result": outcome, "bytes": sent})
            except (sqlite3.Error, OSError):
                app.logger.warning("Diagnostic delivery audit could not be recorded.")
            finally:
                MUTEX.release()

        def chunks():
            nonlocal sent
            try:
                while time.monotonic() < deadline and (chunk := handle.read(256 * 1024)):
                    yield chunk
                    sent += len(chunk)
            finally:
                close()

        update("delivering")
        stamp = datetime.fromisoformat(manifest["captured_at"]).strftime("%Y%m%d-%H%M%SZ")
        res = Response(chunks(), mimetype="application/zip", headers=PRIVATE | {"Content-Length": str(length),
                       "Content-Disposition": f'attachment; filename="pac-{profile}-diagnostic-{stamp}.zip"'})
        res.call_on_close(close)
        return res
