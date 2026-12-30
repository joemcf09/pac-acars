"""Durable job and backup state for the administrative SQLite workspace."""

from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
import time
from zipfile import ZIP_DEFLATED, ZipFile

from maintenance_lock import Busy, hold, workspace
import pirep_telemetry as telemetry
from tools import migrate_pirep_telemetry as engine


BATCH = 4
FRESH_SECONDS = 24 * 3600
OFFLINE = ("offline", "recovery")
ACTIVE = ("running", "pausing")
RESERVE = engine.RESERVE
COPY_CHUNK = 1024 * 1024


class Rejected(ValueError):
    pass


def connect(path, *, readonly=False, timeout=.25):
    uri = Path(path).resolve().as_uri() + ("?mode=ro" if readonly else "?mode=rw")
    con = sqlite3.connect(uri, uri=True, timeout=timeout)
    con.row_factory = sqlite3.Row
    return con


def control(db):
    folder = workspace(db)
    folder.mkdir(mode=0o700, exist_ok=True)
    con = sqlite3.connect(folder / "control.sqlite", timeout=2)
    con.row_factory = sqlite3.Row
    try:
        con.executescript("""
            CREATE TABLE IF NOT EXISTS jobs (
                kind TEXT PRIMARY KEY, state TEXT NOT NULL, actor TEXT NOT NULL,
                started REAL NOT NULL, updated REAL NOT NULL, details TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS audit (
                id INTEGER PRIMARY KEY, at REAL NOT NULL, actor TEXT NOT NULL,
                kind TEXT NOT NULL, event TEXT NOT NULL
            );
        """)
    except BaseException:
        con.close()
        raise
    return con


def job(con, kind):
    row = con.execute("SELECT * FROM jobs WHERE kind=?", (kind,)).fetchone()
    return dict(row) | {"details": json.loads(row["details"])} if row else None


def record(con, kind, state, actor, details=None, *, start=False, audit=True):
    now = time.time()
    previous = job(con, kind)
    begun = now if start or not previous else previous["started"]
    data = details if details is not None else previous["details"] if previous else {}
    con.execute("INSERT OR REPLACE INTO jobs VALUES(?,?,?,?,?,?)",
                (kind, state, actor, begun, now, json.dumps(data)))
    if audit:
        con.execute("INSERT INTO audit(at,actor,kind,event) VALUES(?,?,?,?)", (now, actor, kind, state))


def require_online(db, *, exclusive_change=False):
    """Fail closed before app startup and before other administrative writes."""
    if not (workspace(db) / "control.sqlite").exists():
        return
    with closing(control(db)) as con:
        plan = job(con, "compaction")
        if plan and plan["state"] in OFFLINE:
            raise Busy("The database requires offline compaction recovery.")
        if exclusive_change and plan and plan["state"] == "approved" and plan["details"]["ends"] > time.time():
            raise Busy("Cancel the approved compaction window before replacing the database.")


def identity(db):
    stat = db.stat()
    return [stat.st_dev, stat.st_ino]


def physical_bytes(path):
    stat = path.stat()
    return stat.st_blocks * 512 if hasattr(stat, "st_blocks") else stat.st_size


def storage(con, db):
    page = con.execute("PRAGMA page_size").fetchone()[0]
    allocated = page * con.execute("PRAGMA page_count").fetchone()[0]
    reusable = con.execute("PRAGMA freelist_count").fetchone()[0]
    free = shutil.disk_usage(db.parent).free
    physical = 0
    for suffix in ("", "-wal", "-shm", "-journal"):
        try:
            physical += physical_bytes(db.with_name(db.name + suffix))
        except FileNotFoundError:
            continue
    return dict(allocated=allocated, active=allocated-page*reusable, reusable_pages=reusable,
                recoverable=page*reusable, free=free, physical=physical,
                backup_required=2*allocated + RESERVE, compact_required=3*allocated + RESERVE)


def headroom(db, required):
    if shutil.disk_usage(db.parent).free < required:
        raise Rejected("Insufficient filesystem headroom for this operation.")


def check_integrity(con):
    if con.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
        raise Rejected("SQLite integrity verification failed.")


def flush_file(path):
    with path.open("rb") as file:
        os.fsync(file.fileno())


def flush_directory(path):
    if os.name != "nt":
        descriptor = os.open(path, os.O_RDONLY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)


def archive_snapshot(con, db, size, folder, name):
    """Verify an independent SQLite copy and a lossless, byte-identical archive."""
    headroom(db, 2 * size + RESERVE)
    dest = folder / name
    source_identity = identity(db)
    with tempfile.TemporaryDirectory(prefix="snapshot-", dir=folder) as temp:
        raw, archive = Path(temp) / "logbook.db", Path(temp) / "backup.zip"
        engine.verified_backup(con, db, raw, size, full_check=True, space_check=False)
        with closing(connect(raw)) as snapshot:
            snapshot.execute("PRAGMA journal_mode=DELETE")
            end_id = snapshot.execute("SELECT coalesce(max(id),0) FROM pireps").fetchone()[0]
        with ZipFile(archive, "x", ZIP_DEFLATED, compresslevel=3) as zipped:
            zipped.write(raw, "logbook.db")
        digest = sha256()
        with ZipFile(archive) as zipped, zipped.open("logbook.db") as restored, raw.open("rb") as original:
            for chunk in iter(lambda: original.read(COPY_CHUNK), b""):
                if restored.read(len(chunk)) != chunk:
                    raise Rejected("Backup archive did not reproduce the verified database.")
                digest.update(chunk)
            if restored.read(1):
                raise Rejected("Backup archive contains unexpected database data.")
        if identity(db) != source_identity:
            raise Rejected("The database changed while its maintenance backup was being created.")
        flush_file(archive)
        os.replace(archive, dest)
        flush_directory(folder)
    return dict(name=name, bytes=dest.stat().st_size, verified_at=time.time(),
                identity=source_identity, end_id=end_id, digest=digest.hexdigest())


def fresh_backup(control_db, db, *, end_id=0):
    saved = job(control_db, "verified_backup")
    data = saved["details"] if saved else {}
    if not data.get("verified_at") or data["verified_at"] < time.time() - FRESH_SECONDS:
        raise Rejected("Create and verify a fresh maintenance backup first.")
    path = workspace(db) / data["name"]
    if (data["identity"] != identity(db) or data["end_id"] < end_id
            or not path.is_file() or path.stat().st_size != data["bytes"]):
        raise Rejected("Create a new verified backup for this database and preview.")
    return data


def migration(con):
    state = con.execute("SELECT * FROM pirep_telemetry_migration WHERE id=1").fetchone()
    return telemetry.status(con) | (dict(state) if state else {})


def completed_preview(control_db, db):
    preview = job(control_db, "preview")
    if (not preview or preview["state"] != "complete" or preview["updated"] < time.time() - FRESH_SECONDS
            or preview["details"]["identity"] != identity(db)):
        raise Rejected("Complete a fresh migration preview first.")
    return preview["details"]


def scan(con, control_db, db, kind, actor, authorized):
    state = migration(con)
    cursor = state.get("last_id", 0) if state["state"] == "migrating" else 0
    end = state.get("end_id") if state["state"] == "migrating" else con.execute(
        "SELECT coalesce(max(id),0) FROM pireps").fetchone()[0]
    result = dict(identity=identity(db), end_id=end, processed=0, candidates=0, skipped=0,
                  before_bytes=0, after_bytes=0)
    if kind == "analyze":
        # Walk by primary key to avoid pinning a read snapshot for the full database.
        query = """SELECT p.id,length(CAST(p.detail AS BLOB)) FROM pireps p
                   WHERE p.id>? AND p.id<=? AND NOT EXISTS
                   (SELECT 1 FROM pirep_telemetry t WHERE t.pirep_id=p.id) ORDER BY p.id LIMIT 128"""
    next_report = time.monotonic() + 1
    while True:
        if not authorized(con, actor):
            raise Rejected("The operator's maintenance authority changed.")
        rows = (con.execute(query, (cursor, end)).fetchall() if kind == "analyze"
                else list(engine.inline_rows(con, cursor, end, BATCH)))
        if not rows:
            return result
        cursor = rows[-1][0]
        result["processed"] += len(rows)
        if kind == "analyze":
            result["before_bytes"] += sum(row[1] or 0 for row in rows)
        else:
            for row in rows:
                change, reason = engine.inspect_inline(row)
                result["skipped"] += bool(reason)
                if change is not None:
                    before, after = engine.document_sizes(row, change)
                    result["candidates"] += 1
                    result["before_bytes"] += before
                    result["after_bytes"] += after
        if time.monotonic() >= next_report:
            with control_db:
                record(control_db, kind, "running", actor, result, audit=False)
            next_report = time.monotonic() + 1


def migrate(con, control_db, db, actor, details, authorized):
    engine.begin(con, False, end_id=details["end_id"])
    details["generation"] = con.execute("SELECT generation FROM pirep_telemetry_migration WHERE id=1").fetchone()[0]
    with control_db:
        control_db.execute("UPDATE jobs SET details=? WHERE kind='migration'", (json.dumps(details),))
    began = time.monotonic()
    elapsed = details.get("elapsed", 0)
    next_report = began + 1
    try:
        while True:
            active = job(control_db, "migration")
            if active["state"] == "pausing":
                return "paused"
            if not authorized(con, actor):
                raise Rejected("The operator's maintenance authority changed.")
            if details["identity"] != identity(db):
                raise Rejected("The database changed. Create a new preview and backup.")
            headroom(db, RESERVE + BATCH * telemetry.MAX_BYTES)
            try:
                changed = engine.step(con, BATCH)
            except sqlite3.OperationalError as exc:
                if getattr(exc, "sqlite_errorcode", 0) & 255 not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                    raise
                raise Rejected("SQLite is busy. Resume after active writes finish.") from exc
            if not changed:
                return "complete"
            # Let queued operational writers acquire the lock between batches.
            time.sleep(.01)
            if time.monotonic() >= next_report:
                details["elapsed"] = elapsed + time.monotonic() - began
                # Keep a concurrent pause request intact.
                control_db.execute("UPDATE jobs SET details=?,updated=? WHERE kind='migration'",
                                   (json.dumps(details), time.time()))
                control_db.commit()
                next_report = time.monotonic() + 1
    finally:
        details["elapsed"] = elapsed + time.monotonic() - began
