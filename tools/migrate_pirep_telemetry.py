"""Inspect, migrate or re-inline PIREP telemetry after an explicit operator decision."""

from argparse import ArgumentParser
from contextlib import closing, nullcontext
import json
from pathlib import Path
import shutil
import sqlite3
import sys
import time

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pirep_telemetry as telemetry
from maintenance_lock import Busy, hold

RESERVE = 64 * 1024 * 1024


def check_space(db, backup, estimate):
    # The replacement pages, write journal/WAL and backup can coexist.
    if (shutil.disk_usage(db.parent).free < 2 * estimate + RESERVE
            or shutil.disk_usage(backup.parent).free < estimate + RESERVE
            or (db.stat().st_dev == backup.parent.stat().st_dev
                and shutil.disk_usage(db.parent).free < 3 * estimate + RESERVE)):
        raise OSError("Insufficient free space for the backup and migration")


def verified_backup(con, db, backup, estimate, *, full_check=False, space_check=True):
    if space_check:
        check_space(db, backup, estimate)
    # Refuse existing paths and restrict access before SQLite opens the file.
    import os
    descriptor = os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    os.close(descriptor)
    deadline = time.monotonic() + 600

    def progress(status, remaining, total):
        if time.monotonic() >= deadline or shutil.disk_usage(backup.parent).free < RESERVE:
            raise OSError("Backup timed out or exhausted its disk reserve")

    try:
        with closing(sqlite3.connect(backup)) as copy:
            con.backup(copy, pages=256, progress=progress, sleep=.025)
            check = "integrity_check" if full_check else "quick_check"
            if copy.execute("PRAGMA " + check).fetchone()[0] != "ok":
                raise ValueError("Backup integrity check failed")
    except BaseException:
        backup.unlink()
        raise


def begin(con, restore, *, end_id=None):
    state = "restoring" if restore else "migrating"
    source = "pirep_telemetry" if restore else "pireps"
    key = "pirep_id" if restore else "id"
    with con:
        con.execute("BEGIN IMMEDIATE")
        row = con.execute("SELECT state,generation FROM pirep_telemetry_migration WHERE id=1").fetchone()
        current = row["state"] if row else None
        if current == state:
            return
        if current in ("migrating", "restoring") and not restore:
            raise ValueError("Finish the rollback before starting another migration")
        last = con.execute(f"SELECT COALESCE(MAX({key}),0) FROM {source}").fetchone()[0]
        con.execute("""INSERT OR REPLACE INTO pirep_telemetry_migration
            (id,state,last_id,end_id,moved,skipped,generation) VALUES(1,?,0,?,0,0,?)""",
            (state, min(end_id, last) if end_id is not None else last, row["generation"] + 1 if row else 1))


def prepare_inline(row):
    raw = row["detail"]
    if raw is None or raw == "":
        return None
    if not isinstance(raw, str):
        raise ValueError("Unsupported inline detail")
    original = telemetry.members(raw)
    recorded = {key: value for key, value in original.items() if key in telemetry.FIELDS}
    if not recorded:
        return None
    core = telemetry.document({key: value for key, value in original.items() if key not in telemetry.FIELDS})
    recorder = telemetry.document(recorded)
    encoded = telemetry.encode(recorder)
    if telemetry.decode(*encoded) != recorder:
        raise ValueError("PIREP projection did not round trip")
    return core, encoded


def prepare_restore(row):
    core = telemetry.members(row["detail"])
    recorded = telemetry.members(telemetry.unpack(row))
    if core.keys() & recorded.keys() or recorded.keys() - telemetry.FIELDS:
        raise ValueError("Conflicting PIREP telemetry")
    return telemetry.document(core | recorded), None


# Bound total inline documents in memory as well as the number of rows in a transaction.
# An oversized row is represented by a sentinel and left intact.
INLINE = """SELECT p.id, CASE WHEN length(CAST(p.detail AS BLOB))>? THEN 0 ELSE p.detail END AS detail
    FROM pireps p WHERE p.id>? AND p.id<=?
    AND NOT EXISTS (SELECT 1 FROM pirep_telemetry t WHERE t.pirep_id=p.id)
    ORDER BY p.id LIMIT ?"""


def inline_rows(con, last, end, limit):
    total = 0
    cursor = con.execute(INLINE, (telemetry.MAX_BYTES, last, end, limit))
    try:
        for row in cursor:
            size = len(row["detail"].encode("utf-8")) if isinstance(row["detail"], str) else 0
            if total + size > telemetry.MAX_BYTES:
                break
            total += size
            yield row
    finally:
        cursor.close()


def inspect_inline(row):
    if row["detail"] == 0:
        return None, "Detail exceeds the supported size"
    try:
        return prepare_inline(row), None
    except (ValueError, RecursionError):
        return None, "Malformed or unsupported legacy detail"


def document_sizes(row, change):
    core, encoded = change
    return len(row["detail"].encode("utf-8")), len(core.encode("utf-8")) + len(encoded[-1])


def step(con, batch_size, *, restore=False):
    state = con.execute("SELECT state,last_id,end_id,generation FROM pirep_telemetry_migration WHERE id=1").fetchone()
    expected = "restoring" if restore else "migrating"
    if not state or state["state"] != expected:
        raise ValueError("Telemetry migration state changed")
    bounds = (state["last_id"], state["end_id"], batch_size)
    if restore:
        query = f"""SELECT p.id,p.detail,{telemetry.COLUMNS} FROM pirep_telemetry t
            JOIN pireps p ON p.id=t.pirep_id WHERE t.pirep_id>? AND t.pirep_id<=?
            ORDER BY t.pirep_id LIMIT ?"""
        rows = con.execute(query, bounds).fetchall()
    else:
        rows = list(inline_rows(con, *bounds))
    changes, skipped = [], []
    before_bytes = after_bytes = 0
    for row in rows:
        if restore:
            change = prepare_restore(row)
        else:
            change, reason = inspect_inline(row)
            if reason:
                skipped.append((state["generation"], row["id"], reason))
            if change is not None:
                before, after = document_sizes(row, change)
                before_bytes += before
                after_bytes += after
        if change is not None:
            changes.append((row, *change))
    with con:
        con.execute("BEGIN IMMEDIATE")
        if con.execute("""UPDATE pirep_telemetry_migration
            SET last_id=?,moved=moved+?,skipped=skipped+?,state=?,processed=processed+?,
                before_bytes=before_bytes+?,after_bytes=after_bytes+?
            WHERE id=1 AND last_id=? AND end_id=? AND state=? AND generation=?""",
            (rows[-1]["id"] if rows else state["end_id"], len(changes), len(skipped),
             expected if rows else "restored" if restore else "complete",
             len(rows), before_bytes, after_bytes, state["last_id"], state["end_id"], expected, state["generation"])).rowcount != 1:
            raise ValueError("Telemetry migration state changed")
        con.executemany("INSERT OR REPLACE INTO pirep_telemetry_skips VALUES(?,?,?)", skipped)
        for row, core, encoded in changes:
            if not restore:
                telemetry.store(con, row["id"], encoded)
                persisted = con.execute(f"SELECT {telemetry.COLUMNS} FROM pirep_telemetry t WHERE pirep_id=?",
                                        (row["id"],)).fetchone()
                telemetry.unpack(persisted)
                if persisted["digest"] != encoded[3]:
                    raise ValueError("Stored PIREP telemetry failed verification")
            # A review or deletion could have committed since the batch was read.
            # Roll back and leave the cursor unchanged if its source changed.
            if con.execute("UPDATE pireps SET detail=? WHERE id=? AND detail IS ?",
                           (core, row["id"], row["detail"])).rowcount != 1:
                raise ValueError("A PIREP changed during preparation. Resume the migration.")
            if restore:
                if con.execute("DELETE FROM pirep_telemetry WHERE pirep_id=? AND digest=?",
                               (row["id"], row["digest"])).rowcount != 1:
                    raise ValueError("PIREP telemetry changed. Resume the rollback.")
    return bool(rows)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("--action", choices=("status", "migrate", "restore-inline"), default="status")
    parser.add_argument("--backup", type=Path, help="New private SQLite backup file required for any write")
    parser.add_argument("--batch", type=int, choices=range(1, 17), default=4, metavar="1..16")
    parser.add_argument("--batches", type=int, help="Stop after this many committed batches")
    args = parser.parse_args()
    db = args.database.resolve(strict=True)
    identity = db.stat()
    if args.batches is not None and args.batches < 1:
        parser.error("--batches must be positive")
    writing = args.action != "status"
    if writing and not args.backup:
        parser.error("--backup is required for any write")
    mode = "rw" if writing else "ro"
    with (hold(db) if writing else nullcontext()), closing(sqlite3.connect(db.as_uri() + f"?mode={mode}", uri=True, timeout=.5)) as con:
        con.row_factory = sqlite3.Row
        if con.execute("SELECT 1 FROM sqlite_schema WHERE name='diagnostic_snapshot'").fetchone():
            parser.error("Open an operational database or an isolated full backup")
        if writing:
            import database_maintenance as maintenance
            maintenance.require_online(db)
            with con:
                telemetry.migrate(con)
            backup = args.backup.absolute()
            page_size = con.execute("PRAGMA page_size").fetchone()[0]
            estimate = page_size * con.execute("PRAGMA page_count").fetchone()[0]
            verified_backup(con, db, backup, estimate)
            restore = args.action == "restore-inline"
            if restore:
                expanded = con.execute("SELECT COALESCE(SUM(raw_bytes+?),0) FROM pirep_telemetry",
                                       (page_size,)).fetchone()[0]
                if shutil.disk_usage(db.parent).free < 2 * expanded + RESERVE:
                    raise OSError("Insufficient free space to restore inline telemetry")
            current = db.stat()
            if (current.st_dev, current.st_ino) != (identity.st_dev, identity.st_ino):
                raise OSError("The database changed during backup")
            begin(con, restore)
            batches = 0
            while args.batches is None or batches < args.batches:
                current = db.stat()
                if (current.st_dev, current.st_ino) != (identity.st_dev, identity.st_ino):
                    raise OSError("The database changed during migration")
                if shutil.disk_usage(db.parent).free < RESERVE + args.batch * telemetry.MAX_BYTES:
                    raise OSError("Migration paused to preserve its disk reserve")
                if not step(con, args.batch, restore=restore):
                    break
                batches += 1
        print(json.dumps(telemetry.status(con)))


if __name__ == "__main__":
    try:
        main()
    except (Busy, OSError, ValueError, sqlite3.Error) as exc:
        if isinstance(exc, sqlite3.Error):
            sys.exit(f"SQLite stopped the operation ({getattr(exc, 'sqlite_errorname', 'error')}).")
        sys.exit(str(exc))
