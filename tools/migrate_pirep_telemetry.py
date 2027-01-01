"""Inspect, migrate or re-inline PIREP evidence after an explicit operator decision."""

from argparse import ArgumentParser
from contextlib import closing, contextmanager, nullcontext, ExitStack
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import time

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pirep_telemetry as telemetry
import pirep_documents as documents
from maintenance_lock import Busy, hold

RESERVE = 64 * 1024 * 1024
TABLES = {
    False: ("pirep_telemetry", "pirep_telemetry_migration", "pirep_telemetry_skips"),
    True: ("pirep_documents", "pirep_document_migration", "pirep_document_skips"),
}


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


def begin(con, restore, *, end_id=None, document_mode=False):
    state = "restoring" if restore else "migrating"
    payload_table, state_table, _ = TABLES[document_mode]
    source = payload_table if restore else "pireps"
    key = "pirep_id" if restore else "id"
    with con:
        con.execute("BEGIN IMMEDIATE")
        row = con.execute(f"SELECT state,generation FROM {state_table} WHERE id=1").fetchone()
        current = row["state"] if row else None
        if current == state:
            return
        if current in ("migrating", "restoring") and not restore:
            raise ValueError("Finish the rollback before starting another migration")
        last = con.execute(f"SELECT COALESCE(MAX({key}),0) FROM {source}").fetchone()[0]
        con.execute(f"""INSERT OR REPLACE INTO {state_table}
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
    {filter}
    ORDER BY p.id LIMIT ?"""


def inline_rows(con, last, end, limit, *, document_mode=False):
    total = 0
    table = TABLES[document_mode][0]
    present = not document_mode or con.execute("SELECT 1 FROM sqlite_schema WHERE name=?", (table,)).fetchone()
    filter = f"AND NOT EXISTS (SELECT 1 FROM {table} t WHERE t.pirep_id=p.id)" if present else ""
    cursor = con.execute(INLINE.format(filter=filter), (telemetry.MAX_BYTES, last, end, limit))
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


def inspect_documents(row):
    raw = row["detail"]
    if raw == 0:
        return None, "Detail exceeds the supported size"
    if raw is None or raw == "":
        return None, None
    if not isinstance(raw, str):
        return None, "Unsupported inline detail"
    try:
        fields = telemetry.members(raw)
        if documents.MARKER in fields:
            return None, "PIREP has a document reference without a payload"
        if any(field in fields and fields[field].startswith("{") and
               len(fields[field]) >= documents.MIN_SAVING for field in documents.COMPONENTS):
            for field in documents.COMPONENTS:
                if fields.get(field, "").startswith("{"):
                    telemetry.members(fields[field])
        projected, payloads = documents.pack(fields)
        return ((telemetry.document(projected), payloads) if payloads else None), None
    except (ValueError, RecursionError):
        return None, "Malformed or ambiguous document detail"


def preview_documents(con, *, limit=4):
    end = con.execute("SELECT COALESCE(MAX(id),0) FROM pireps").fetchone()[0]
    cursor = processed = eligible = skipped = before = after = 0
    while rows := list(inline_rows(con, cursor, end, limit, document_mode=True)):
        for row in rows:
            processed += 1
            change, reason = inspect_documents(row)
            skipped += bool(reason)
            if change:
                eligible += 1
                core, packed = change
                before += len(row["detail"].encode())
                after += len(core.encode()) + sum(len(value[-1]) for value in packed.values())
        cursor = rows[-1]["id"]
    return dict(end_id=end, processed=processed, eligible=eligible, skipped=skipped,
                before_bytes=before, after_bytes=after)


def step(con, batch_size, *, restore=False, document_mode=False):
    payload_table, state_table, skip_table = TABLES[document_mode]
    state = con.execute(f"SELECT state,last_id,end_id,generation FROM {state_table} WHERE id=1").fetchone()
    expected = "restoring" if restore else "migrating"
    if not state or state["state"] != expected:
        raise ValueError("PIREP evidence migration state changed")
    bounds = (state["last_id"], state["end_id"], 1 if restore and document_mode else batch_size)
    if restore:
        if document_mode:
            rows = con.execute("""SELECT p.id, p.detail FROM pireps p
                WHERE p.id>? AND p.id<=? AND EXISTS(SELECT 1 FROM pirep_documents d WHERE d.pirep_id=p.id)
                ORDER BY p.id LIMIT ?""", bounds).fetchall()
        else:
            rows = con.execute(f"""SELECT p.id,p.detail,{telemetry.COLUMNS} FROM pirep_telemetry t
                JOIN pireps p ON p.id=t.pirep_id WHERE t.pirep_id>? AND t.pirep_id<=?
                ORDER BY t.pirep_id LIMIT ?""", bounds).fetchall()
    else:
        rows = list(inline_rows(con, *bounds, document_mode=document_mode))
    changes, skipped = [], []
    before_bytes = after_bytes = 0
    for row in rows:
        if restore and document_mode:
            records = documents.rows(con, row["id"])
            core = documents.restore_fields(telemetry.members(row["detail"]), records)
            change = telemetry.document(core), records
        elif restore:
            change = prepare_restore(row)
        else:
            change, reason = (inspect_documents if document_mode else inspect_inline)(row)
            if reason:
                skipped.append((state["generation"], row["id"], reason))
            if change is not None:
                if document_mode:
                    core, packed = change
                    before = len(row["detail"].encode())
                    after = len(core.encode()) + sum(len(value[-1]) for value in packed.values())
                else:
                    before, after = document_sizes(row, change)
                before_bytes += before
                after_bytes += after
        if change is not None:
            changes.append((row, *change))
    with con:
        con.execute("BEGIN IMMEDIATE")
        if con.execute(f"""UPDATE {state_table}
            SET last_id=?,moved=moved+?,skipped=skipped+?,state=?,processed=processed+?,
                before_bytes=before_bytes+?,after_bytes=after_bytes+?
            WHERE id=1 AND last_id=? AND end_id=? AND state=? AND generation=?""",
            (rows[-1]["id"] if rows else state["end_id"], len(changes), len(skipped),
             expected if rows else "restored" if restore else "complete",
             len(rows), before_bytes, after_bytes, state["last_id"], state["end_id"], expected, state["generation"])).rowcount != 1:
            raise ValueError("PIREP evidence migration state changed")
        con.executemany(f"INSERT OR REPLACE INTO {skip_table} VALUES(?,?,?)", skipped)
        for row, core, encoded in changes:
            identity = row["id"]
            if not restore and document_mode:
                documents.store(con, identity, encoded)
                # The compressor already round-tripped outside the writer lock.
                persisted = {item["component"]: (item["version"], item["encoding"], item["raw_bytes"],
                                                  item["digest"], item["payload"])
                             for item in documents.rows(con, identity)}
                if persisted != encoded:
                    raise ValueError("Stored PIREP documents failed verification")
            elif not restore:
                telemetry.store(con, identity, encoded)
                persisted = con.execute(f"SELECT {telemetry.COLUMNS} FROM pirep_telemetry t WHERE pirep_id=?",
                                        (identity,)).fetchone()
                telemetry.unpack(persisted)
                if persisted["digest"] != encoded[3]:
                    raise ValueError("Stored PIREP telemetry failed verification")
            # A review or deletion could have committed since the batch was read.
            if con.execute("UPDATE pireps SET detail=? WHERE id=? AND detail IS ?",
                           (core, identity, row["detail"])).rowcount != 1:
                raise ValueError("A PIREP changed during preparation. Resume the migration.")
            if restore and document_mode:
                for item in encoded:
                    if con.execute("""DELETE FROM pirep_documents WHERE pirep_id=? AND component=? AND digest=?""",
                                   (identity, item["component"], item["digest"])).rowcount != 1:
                        raise ValueError("PIREP documents changed. Resume the rollback.")
            elif restore:
                if con.execute("DELETE FROM pirep_telemetry WHERE pirep_id=? AND digest=?",
                               (identity, row["digest"])).rowcount != 1:
                    raise ValueError("PIREP telemetry changed. Resume the rollback.")
    return bool(rows)


@contextmanager
def deployment_reader(db):
    """Serialize owner document changes with versioned PAC deployments."""
    configured = os.environ.get("PAC_DEPLOY_ROOT")
    root = Path(configured).resolve() if configured else db.parent.parent.parent
    current = root / "current"
    if not configured and (db.parent.parent.name != "shared" or not current.is_symlink()):
        yield
        return
    import fcntl
    lock = root / ".deploy.lock"
    if not lock.exists():
        lock.touch(mode=0o644)
    with lock.open("rb") as lease:
        try:
            fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise Busy("Another deployment or offline maintenance operation is active.") from exc
        if not (current / "pirep_documents.py").is_file():
            raise ValueError("The current release does not support ADM-03B documents")
        yield


@contextmanager
def document_operation(con, db, actor, action):
    import auth
    import database_maintenance as maintenance

    if not auth.scheduling_administrator(con, auth.pilot_row(actor, con)):
        raise ValueError("An active CEO or Site Administrator is required")
    kind = "documents_" + action
    with closing(maintenance.control(db)) as control:
        with control:
            maintenance.record(control, kind, "running", actor, start=True)
        try:
            yield
        except BaseException:
            with control:
                maintenance.record(control, kind, "interrupted", actor)
            raise
        state = documents.progress(con)["state"]
        result = "paused" if action in ("migrate", "restore-inline") and state in ("migrating", "restoring") else "complete"
        with control:
            maintenance.record(control, kind, result, actor)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("--documents", action="store_true", help="Select ADM-03B documents instead of FIN-03A recorder data")
    parser.add_argument("--action", choices=("status", "preview", "verify", "enable", "disable", "migrate", "restore-inline"),
                        default="status")
    parser.add_argument("--backup", type=Path, help="New private SQLite backup file required for a conversion or activation")
    parser.add_argument("--confirm", action="store_true", help="Explicitly authorize a document conversion or switch change")
    parser.add_argument("--actor", help="Active CEO or Site Administrator pilot ID for an ADM-03B write")
    parser.add_argument("--batch", type=int, choices=range(1, 17), default=4, metavar="1..16")
    parser.add_argument("--batches", type=int, help="Pause after this many committed batches")
    args = parser.parse_args()
    db = args.database.resolve(strict=True)
    identity = db.stat()
    if args.batches is not None and args.batches < 1:
        parser.error("--batches must be positive")
    if not args.documents and args.action in ("preview", "verify", "enable", "disable"):
        parser.error("Use --documents with this action")
    writing = args.action in ("enable", "disable", "migrate", "restore-inline")
    if writing and args.action != "disable" and not args.backup:
        parser.error("--backup is required for activation or conversion")
    if writing and args.documents and not (args.confirm and args.actor):
        parser.error("--confirm and --actor are required for document changes")
    mode = "rw" if writing else "ro"
    release = deployment_reader(db) if writing and args.documents else nullcontext()
    with ExitStack() as contexts:
        contexts.enter_context(release)
        if writing:
            contexts.enter_context(hold(db))
        con = contexts.enter_context(closing(sqlite3.connect(db.as_uri() + f"?mode={mode}", uri=True, timeout=.5)))
        con.row_factory = sqlite3.Row
        if con.execute("SELECT 1 FROM sqlite_schema WHERE name='diagnostic_snapshot'").fetchone():
            parser.error("Open an operational database or an isolated full backup")
        if args.action == "preview":
            con.execute("BEGIN")
            print(json.dumps(preview_documents(con, limit=args.batch)))
            return
        if args.action == "verify":
            con.execute("BEGIN")
            print(json.dumps({"verified_pireps": documents.verify(con)}))
            return
        if writing:
            import database_maintenance as maintenance

            maintenance.require_online(db, exclusive_change=True)
            if args.documents:
                contexts.enter_context(document_operation(con, db, args.actor, args.action))
                with con:
                    con.execute("BEGIN IMMEDIATE")
                    documents.migrate(con)
                if args.action == "restore-inline" and documents.enabled(con):
                    raise ValueError("Disable new document compression before re-inlining archived documents")
            else:
                with con:
                    telemetry.migrate(con)
            if args.action != "disable":
                backup = args.backup.absolute()
                page_size = con.execute("PRAGMA page_size").fetchone()[0]
                estimate = page_size * con.execute("PRAGMA page_count").fetchone()[0]
                verified_backup(con, db, backup, estimate, full_check=args.documents)
            if args.action in ("enable", "disable"):
                if args.action == "enable" and documents.progress(con)["state"] == "restoring":
                    raise ValueError("Complete the interrupted document rollback before enabling compression")
                with con:
                    con.execute("UPDATE pirep_document_control SET enabled=? WHERE id=1", (int(args.action == "enable"),))
            else:
                restore = args.action == "restore-inline"
                if restore:
                    source = TABLES[args.documents][0]
                    expanded = con.execute(f"SELECT COALESCE(SUM(raw_bytes+?),0) FROM {source}", (page_size,)).fetchone()[0]
                    if shutil.disk_usage(db.parent).free < 2 * expanded + RESERVE:
                        raise OSError("Insufficient free space to restore inline PIREP evidence")
                current = db.stat()
                if (current.st_dev, current.st_ino) != (identity.st_dev, identity.st_ino):
                    raise OSError("The database changed during backup")
                begin(con, restore, document_mode=args.documents)
                batches = 0
                while args.batches is None or batches < args.batches:
                    current = db.stat()
                    if (current.st_dev, current.st_ino) != (identity.st_dev, identity.st_ino):
                        raise OSError("The database changed during migration")
                    if shutil.disk_usage(db.parent).free < RESERVE + args.batch * telemetry.MAX_BYTES:
                        raise OSError("Migration paused to preserve its disk reserve")
                    if not step(con, args.batch, restore=restore, document_mode=args.documents):
                        if restore and args.documents and documents.verify(con):
                            raise ValueError("Compressed PIREP documents remain after re-inlining")
                        break
                    batches += 1
        if args.documents:
            result = documents.progress(con)
            print(json.dumps(result | {"enabled": documents.enabled(con), "components": documents.metrics(con)}))
        else:
            print(json.dumps(telemetry.status(con)))


if __name__ == "__main__":
    try:
        main()
    except (Busy, OSError, ValueError, sqlite3.Error) as exc:
        if isinstance(exc, sqlite3.Error):
            sys.exit(f"SQLite stopped the operation ({getattr(exc, 'sqlite_errorname', 'error')}).")
        sys.exit(str(exc))
