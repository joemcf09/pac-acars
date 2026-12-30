"""Bounded filesystem inventory for local PAC backups."""

from itertools import islice
import os
from pathlib import Path
import re
import stat
import time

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
    deadline = time.monotonic() + 4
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



def compare_application_backups(folder, deadline, *, max_bytes=16 * 1024**3):
    """Fingerprint complete private backup sets. Report counts and bytes only."""
    from collections import Counter
    from hashlib import sha256

    found = set()
    duplicate = Counter()
    compared = skipped = read = 0
    for entry in backup_inventory(folder):
        root = folder / entry["name"]
        if not entry["complete"] or not (root / "logbook.db").is_file():
            continue
        if time.monotonic() >= deadline or read + entry["bytes"] > max_bytes:
            skipped += 1
            continue
        fingerprint = sha256()
        total = 0
        try:
            for directory, subdirs, names in os.walk(root, followlinks=False):
                subdirs.sort()
                if any((Path(directory) / name).is_symlink() for name in subdirs):
                    raise ValueError("Backup contains a linked directory.")
                for name in sorted(names):
                    file = Path(directory) / name
                    if file == root / "backup-complete.json":
                        continue
                    record = file.lstat()
                    if not stat.S_ISREG(record.st_mode):
                        raise ValueError("Backup contains a non-regular file.")
                    path = file.relative_to(root).as_posix().encode("utf-8")
                    fingerprint.update(len(path).to_bytes(4, "big") + path)
                    fingerprint.update(record.st_size.to_bytes(8, "big"))
                    fingerprint.update(stat.S_IMODE(record.st_mode).to_bytes(2, "big"))
                    with file.open("rb") as stream:
                        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                            read += len(chunk)
                            if time.monotonic() >= deadline or read > max_bytes:
                                raise TimeoutError("Backup comparison reached its budget.")
                            fingerprint.update(chunk)
                    current = file.stat()
                    if (current.st_ino, current.st_size, current.st_mtime_ns) != (record.st_ino, record.st_size, record.st_mtime_ns):
                        raise ValueError("Backup changed during comparison.")
                    total += record.st_size
        except (OSError, TimeoutError, ValueError):
            skipped += 1
            continue
        compared += 1
        value = fingerprint.digest()
        if value in found:
            duplicate.update(copies=1, bytes=total)
        found.add(value)
    return dict(compared=compared, skipped=skipped, identical_copies=duplicate["copies"],
                identical_bytes=duplicate["bytes"], read_bytes=read)
