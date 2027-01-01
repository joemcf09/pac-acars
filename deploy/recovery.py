#!/usr/bin/env python3
"""Capture or verify restored PAC data with all application writers stopped."""

import argparse
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import sqlite3
import stat
from tempfile import TemporaryDirectory
import time
from zipfile import ZIP_DEFLATED, ZipFile

MANIFEST = "pac-disaster-recovery.json"
FORMAT = 1
SQLITE_HEADER = b"SQLite format 3\0"


def relative_path(name):
    path = PurePosixPath(name)
    if (not name or path.is_absolute() or name != path.as_posix() or "\\" in name or ":" in name
            or not path.parts or ".." in path.parts):
        raise ValueError("Recovery archive contains an unsupported path.")
    return path


def fail_walk(error):
    raise error


def source_files(source):
    """Include the persistent tree, excluding previous backup generations."""
    files = {}
    for root, dirs, names in os.walk(source, onerror=fail_walk):
        parent = Path(root)
        if parent == source:
            dirs[:] = [name for name in dirs if name != "backups" and not name.startswith(".maintenance-")]
        for directory in dirs:
            if (parent / directory).is_symlink():
                raise ValueError("Recovery data contains a directory link. Capture its resolved data separately.")
        for name in names:
            path = parent / name
            info = path.lstat()
            if not stat.S_ISREG(info.st_mode):
                raise ValueError("Recovery data contains a link or special file. Review the offline data directory.")
            key = path.relative_to(source).as_posix()
            relative_path(key)
            files[key] = (info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
    return files


def sqlite_file(path):
    with path.open("rb") as stream:
        return stream.read(len(SQLITE_HEADER)) == SQLITE_HEADER


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def sqlite_ro(path):
    return sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)


def wal_runtime_supported(version):
    return version >= (3, 51, 3) or version[:2] == (3, 50) and version >= (3, 50, 7) \
        or version[:2] == (3, 44) and version >= (3, 44, 6)


def set_logbook_journal(source, mode):
    """Change journal mode only during an operator-controlled, stopped service window."""
    if mode not in ("wal", "delete"):
        raise ValueError("Choose wal or delete.")
    source = source.resolve()
    if not source.is_file() or source.name != "logbook.db" or not sqlite_file(source):
        raise ValueError("An existing PAC logbook.db is required.")
    if mode == "wal" and not wal_runtime_supported(sqlite3.sqlite_version_info):
        raise ValueError("This SQLite library lacks the supported WAL reset fix. See the staging instructions.")
    uri = source.as_uri() + "?mode=rw"
    with closing(sqlite3.connect(uri, uri=True, timeout=.5)) as con:
        previous = con.execute("PRAGMA journal_mode").fetchone()[0]
        if previous == "wal" and not wal_runtime_supported(sqlite3.sqlite_version_info):
            raise ValueError("Use a patched SQLite runtime before administering an existing WAL logbook.")
        if con.execute("PRAGMA journal_mode=" + mode).fetchone()[0] != mode:
            raise ValueError("The logbook journal mode did not change. Confirm all PAC writers and readers are stopped.")
    return {"previous": previous, "journal_mode": mode, "sqlite": sqlite3.sqlite_version}


def database_evidence(path):
    with closing(sqlite_ro(path)) as con:
        if con.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise ValueError("A recovery database failed SQLite integrity checking.")
        counts = {}
        for name, in con.execute("SELECT name FROM sqlite_schema WHERE type='table' ORDER BY name"):
            table = '"' + name.replace('"', '""') + '"'
            counts[name] = con.execute("SELECT COUNT(*) FROM " + table).fetchone()[0]
        # Record legacy violations explicitly so an existing orphan cannot prevent creation
        # of a backup. Restore must match the captured result.
        foreign_keys = sum(1 for _ in con.execute("PRAGMA foreign_key_check"))
    return {"tables": counts, "foreign_key_violations": foreign_keys}


def capture(source, archive, *, revision=None):
    source, archive = source.resolve(), archive.resolve()
    if source in archive.parents or source == archive:
        raise ValueError("Choose an archive outside the PAC data directory.")
    if not source.is_dir() or not (source / "logbook.db").is_file():
        raise ValueError("An offline PAC data directory with logbook.db is required.")
    started = time.monotonic()
    inventory = source_files(source)
    databases = {key for key in inventory if sqlite_file(source / key)}
    if "logbook.db" not in databases:
        raise ValueError("The PAC logbook has an invalid SQLite file header.")
    sidecars = {key + suffix for key in databases for suffix in ("-journal", "-wal", "-shm")}
    manifest = {"format": FORMAT, "revision": revision, "files": {}, "databases": {}}

    with TemporaryDirectory(prefix=".pac-recovery-", dir=archive.parent) as temp:
        snapshots = Path(temp)
        for key in sorted(set(inventory) - sidecars):
            src = source / key
            path = snapshots / key
            path.parent.mkdir(parents=True, exist_ok=True)
            if key in databases:
                with closing(sqlite_ro(src)) as reader, closing(sqlite3.connect(path)) as writer:
                    reader.backup(writer)
                    if writer.execute("PRAGMA journal_mode=DELETE").fetchone()[0] != "delete":
                        raise ValueError("Could not produce a self-contained SQLite recovery snapshot.")
                manifest["databases"][key] = database_evidence(path)
            else:
                shutil.copyfile(src, path)
            manifest["files"][key] = {"bytes": path.stat().st_size, "sha256": digest(path)}
        # Opening an idle WAL database read-only can initialize empty sidecars.
        # A nonempty WAL or a changed main database still counts as a source change.
        shared_memory = {key + "-shm" for key in databases}
        write_ahead_logs = {key + "-wal" for key in databases}

        def significant(files):
            return {key: info for key, info in files.items()
                    if key not in shared_memory and not (key in write_ahead_logs and info[1] == 0)}
        if significant(source_files(source)) != significant(inventory):
            raise ValueError("PAC writes were detected while capturing data. Stop all writers before retrying.")

        created = False
        try:
            fd = os.open(archive, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            created = True
            with os.fdopen(fd, "wb") as handle:
                with ZipFile(handle, "w", ZIP_DEFLATED) as output:
                    for key in manifest["files"]:
                        output.write(snapshots / key, "data/" + key)
                    output.writestr(MANIFEST, json.dumps(manifest, sort_keys=True))
                handle.flush()
                os.fsync(handle.fileno())
            with ZipFile(archive) as output:
                if output.testzip() is not None:
                    raise ValueError("The recovery ZIP failed its integrity check.")
        except BaseException:
            if created:
                archive.unlink(missing_ok=True)
            raise
    return summarize(manifest, archive, started)


def summarize(manifest, archive, started):
    return {"revision": manifest.get("revision"), "files": len(manifest["files"]),
            "database_files": sorted(manifest["databases"]),
            "foreign_key_violations": {name: info["foreign_key_violations"] for name, info in manifest["databases"].items()},
            "data_bytes": sum(info["bytes"] for info in manifest["files"].values()),
            "archive_bytes": archive.stat().st_size, "seconds": round(time.monotonic() - started, 3)}


def restore(archive, destination):
    """Verify and unpack only into a new directory, with no live cutover."""
    started = time.monotonic()
    with ZipFile(archive) as package:
        names = package.namelist()
        if len(names) != len(set(names)) or MANIFEST not in names:
            raise ValueError("Duplicate paths or missing PAC recovery manifest.")
        manifest = json.loads(package.read(MANIFEST))
        if (not isinstance(manifest, dict) or manifest.get("format") != FORMAT
                or not isinstance(manifest.get("databases"), dict) or not isinstance(manifest.get("files"), dict)
                or "logbook.db" not in manifest["databases"]
                or manifest["databases"].keys() - manifest["files"].keys()
                or set(names) != {MANIFEST} | {"data/" + key for key in manifest["files"]}):
            raise ValueError("Recovery manifest and payload do not match.")
        for key, entry in manifest["files"].items():
            relative_path(key)
            member = package.getinfo("data/" + key)
            if (not isinstance(entry, dict) or member.is_dir() or stat.S_ISLNK(member.external_attr >> 16)
                    or member.file_size != entry.get("bytes") or not isinstance(entry.get("sha256"), str)):
                raise ValueError("Recovery archive has an unexpected file type or size.")

        destination.mkdir(mode=0o700)
        try:
            for key, entry in sorted(manifest["files"].items()):
                target = destination / key
                target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                with package.open("data/" + key) as src:
                    with os.fdopen(os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as dst:
                        shutil.copyfileobj(src, dst)
                if digest(target) != entry["sha256"]:
                    raise ValueError("A restored file did not match its recorded digest.")
            for key, expected in manifest["databases"].items():
                if database_evidence(destination / key) != expected:
                    raise ValueError("Restored database counts or foreign key check did not match the capture.")
        except BaseException:
            shutil.rmtree(destination)
            raise
    return summarize(manifest, archive, started)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    backup = commands.add_parser("capture", help="Capture a quiescent PAC data directory")
    backup.add_argument("source", type=Path)
    backup.add_argument("archive", type=Path)
    backup.add_argument("--writers-stopped", action="store_true", required=True,
                        help="Confirm that the app, scheduled workers and file uploads are stopped")
    backup.add_argument("--revision", help="The application revision to use for the first recovery boot")
    extract = commands.add_parser("restore", help="Verify into a new private directory")
    extract.add_argument("archive", type=Path)
    extract.add_argument("destination", type=Path)
    journal = commands.add_parser("journal", help="Change journal mode with all PAC readers and writers stopped")
    journal.add_argument("database", type=Path)
    journal.add_argument("mode", choices=("wal", "delete"))
    journal.add_argument("--writers-stopped", action="store_true", required=True,
                         help="Confirm that all site processes, workers, backups and other SQLite users are stopped")
    args = parser.parse_args()
    if args.command == "capture":
        result = capture(args.source, args.archive, revision=args.revision)
    elif args.command == "restore":
        result = restore(args.archive, args.destination)
    else:
        result = set_logbook_journal(args.database, args.mode)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
