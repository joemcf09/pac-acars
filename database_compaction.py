"""Check, execute or recover an approved compaction during a PAC service outage."""

from argparse import ArgumentParser
from contextlib import closing, nullcontext
from hashlib import sha256
import os
import json
from pathlib import Path
import sqlite3
import sys
import time
from uuid import uuid4
from zipfile import BadZipFile, ZipFile

import database_maintenance as maintenance
import pirep_documents as documents
from maintenance_lock import Busy, hold, workspace


def validate(control, live, db):
    import auth

    plan = maintenance.job(control, "compaction")
    now = time.time()
    if not plan or plan["state"] != "approved" or not plan["details"]["starts"] <= now < plan["details"]["ends"]:
        raise maintenance.Rejected("There is no approved compaction window open.")
    details = plan["details"]
    if details["identity"] != maintenance.identity(db):
        raise maintenance.Rejected("The database changed. Obtain a new backup and approval.")
    pilot = auth.pilot_row(plan["actor"], live)
    if not auth.scheduling_administrator(live, pilot):
        raise maintenance.Rejected("The approving administrator no longer has maintenance authority.")
    receipt = maintenance.fresh_backup(control, db)
    if maintenance.migration(live)["state"] in ("migrating", "restoring"):
        raise maintenance.Rejected("Complete the active telemetry operation first.")
    if documents.conversion_pending(live):
        raise maintenance.Rejected("Finish the PIREP document conversion or re-inline before compaction.")
    sizes = maintenance.storage(live, db)
    if not sizes["recoverable"]:
        raise maintenance.Rejected("SQLite no longer reports recoverable pages.")
    maintenance.headroom(db, sizes["compact_required"])
    return plan, receipt


def verify_archive(path, expected):
    digest = sha256()
    try:
        with ZipFile(path) as archive, archive.open("logbook.db") as member:
            for chunk in iter(lambda: member.read(maintenance.COPY_CHUNK), b""):
                digest.update(chunk)
    except (BadZipFile, KeyError) as exc:
        raise maintenance.Rejected("The approved backup archive is unreadable.") from exc
    if digest.hexdigest() != expected:
        raise maintenance.Rejected("The approved backup failed verification.")


def exclusive(live):
    # In WAL mode BEGIN EXCLUSIVE alone admits WAL readers. Switching to the
    # rollback journal requires SQLite's exclusive file lock. Keep that lock
    # across VACUUM, integrity checks, and any recovery write.
    live.execute("PRAGMA locking_mode=EXCLUSIVE")
    if live.execute("PRAGMA journal_mode=DELETE").fetchone()[0] != "delete":
        raise maintenance.Rejected("SQLite could not obtain exclusive rollback-journal access.")
    live.execute("BEGIN EXCLUSIVE")
    live.commit()


def restore_journal(live, mode):
    if mode not in ("delete", "wal", "truncate", "persist"):
        raise maintenance.Rejected("Unsupported original journal mode.")
    if live.execute("PRAGMA journal_mode=" + mode).fetchone()[0] != mode:
        raise maintenance.Rejected("The original SQLite journal mode could not be restored.")


def compact(control, live, db):
    plan, receipt = validate(control, live, db)
    actor = plan["actor"]
    details = plan["details"]
    verify_archive(workspace(db) / receipt["name"], receipt["digest"])
    if time.time() >= details["ends"]:
        raise maintenance.Rejected("The approved window closed during backup verification.")
    details["journal"] = live.execute("PRAGMA journal_mode").fetchone()[0]
    if details["journal"] not in ("delete", "wal", "truncate", "persist"):
        raise maintenance.Rejected("Unsupported SQLite journal mode for compaction.")
    live.execute("PRAGMA synchronous=FULL")
    # SQLite puts the VACUUM rebuild on the database filesystem with this
    # setting, so the headroom calculation covers the rebuild and journal.
    live.execute("PRAGMA temp_store=FILE")
    with control:
        maintenance.record(control, "compaction", "offline", actor, details)
    try:
        exclusive(live)
    except (sqlite3.Error, maintenance.Rejected):
        if live.execute("PRAGMA journal_mode").fetchone()[0] == details["journal"]:
            with control:
                maintenance.record(control, "compaction", "failed", actor,
                                   details | {"message": "SQLite still had an active reader or writer."})
        raise
    # From here a crash leaves a durable boot barrier. Record the rollback
    # image only after integrity verification and fsync, before VACUUM.
    before = maintenance.storage(live, db)
    rollback = workspace(db) / f"rollback-{uuid4().hex}.sqlite"
    try:
        maintenance.engine.verified_backup(live, db, rollback, before["allocated"],
                                           full_check=True, space_check=False)
        maintenance.flush_file(rollback)
        maintenance.flush_directory(rollback.parent)
        details.update(rollback=rollback.name, before=maintenance.physical_bytes(db))
        with control:
            maintenance.record(control, "compaction", "offline", actor, details, audit=False)
        if time.time() >= details["ends"]:
            raise maintenance.Rejected("The approved window closed before compaction.")
        maintenance.headroom(db, 2 * before["allocated"] + maintenance.RESERVE)
        live.set_progress_handler(lambda: time.time() >= details["ends"], 10000)
        try:
            live.execute("VACUUM")
        finally:
            live.set_progress_handler(None, 0)
        maintenance.check_integrity(live)
        details["after"] = maintenance.physical_bytes(db)
        restore_journal(live, details["journal"])
        with control:
            maintenance.record(control, "compaction", "complete", actor, details)
    except Exception:
        with control:
            maintenance.record(control, "compaction", "recovery", actor, details)
        raise
    return details


def recover(control, live, db):
    plan = maintenance.job(control, "compaction")
    if not plan or plan["state"] not in maintenance.OFFLINE:
        raise maintenance.Rejected("No interrupted compaction requires offline recovery.")
    details = plan["details"]
    if maintenance.identity(db) != details["identity"]:
        raise maintenance.Rejected("The database identity changed. Use the disaster recovery procedure.")
    live.execute("PRAGMA synchronous=FULL")
    exclusive(live)
    if details.get("rollback"):
        # This is the exact offline image, including writes committed since the
        # website backup. SQLite's backup API restores it transactionally.
        with closing(maintenance.connect(workspace(db) / details["rollback"], readonly=True)) as copy:
            maintenance.check_integrity(copy)
            maintenance.headroom(db, maintenance.storage(copy, db)["allocated"] + maintenance.RESERVE)
            copy.backup(live, pages=256)
    # Without a published offline image, VACUUM could not have started.
    maintenance.check_integrity(live)
    restore_journal(live, details["journal"])
    with control:
        maintenance.record(control, "compaction", "recovered", plan["actor"], details)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("action", choices=("check", "compact", "recover", "boot-check"))
    parser.add_argument("--writers-stopped", action="store_true")
    args = parser.parse_args()
    db = args.database.resolve(strict=True)
    os.environ["SQLITE_TMPDIR"] = str(db.parent)
    if args.action == "boot-check":
        maintenance.require_online(db)
        return
    if args.action in ("compact", "recover") and not args.writers_stopped:
        parser.error("Stop and verify all PAC database users before running an offline action.")
    lease = hold(db, service=True) if args.action != "check" else nullcontext()
    with lease, hold(db), closing(maintenance.control(db)) as control, closing(
            maintenance.connect(db, readonly=args.action == "check", timeout=2)) as live:
        if args.action == "check":
            validate(control, live, db)
        elif args.action == "compact":
            result = compact(control, live, db)
            print(json.dumps({key: result[key] for key in ("before", "after")}))
        else:
            recover(control, live, db)


if __name__ == "__main__":
    try:
        main()
    except (Busy, sqlite3.Error, ValueError, OSError) as exc:
        sys.exit(str(exc))
