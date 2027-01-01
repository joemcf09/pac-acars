"""Bounded lifetime and resource ownership for immutable Planning API snapshots."""

from collections import Counter
from contextlib import closing, contextmanager, nullcontext
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from threading import BoundedSemaphore, Lock
import time

from database_maintenance import connect


MAX_RECORDS = 12_000
MAX_RECORD_BYTES = 160 * 1024
MAX_SNAPSHOT_BYTES = 8 * 1024 * 1024
MAX_CACHE_BYTES = 32 * 1024 * 1024
MAX_SNAPSHOTS = 12
MAX_OWNER_SNAPSHOTS = 3
CAPTURE_SECONDS = 4
CAPTURE_SQL_STEPS = 22_000_000


class CaptureLimit(Exception):
    """A resource-bounded read could not be completed."""


class CacheFull(Exception):
    """Wait for active snapshots to expire before requesting another one."""


class ChangedSource(Exception):
    """The separate file-backed configuration changed while the DB was sampled."""


def encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


@dataclass(frozen=True)
class Snapshot:
    id: str
    owner: tuple
    created_at: float
    expires_at: float
    revision: str
    datasets: dict
    metadata: dict
    size: int


class Cache:
    def __init__(self):
        self.slots = BoundedSemaphore(1)
        self._lock = Lock()
        self._snapshots = {}

    def _prune(self, now):
        expired = [key for key, value in self._snapshots.items() if value.expires_at <= now]
        for key in expired:
            del self._snapshots[key]

    def get(self, snapshot_id, now):
        with self._lock:
            self._prune(now)
            return self._snapshots.get(snapshot_id)

    def add(self, value, now):
        with self._lock:
            self._prune(now)
            size = sum(item.size for item in self._snapshots.values())
            owned = sum(item.owner[0] == value.owner[0] for item in self._snapshots.values())
            if (len(self._snapshots) >= MAX_SNAPSHOTS or owned >= MAX_OWNER_SNAPSHOTS
                    or size + value.size > MAX_CACHE_BYTES):
                raise CacheFull
            self._snapshots[value.id] = value

    def discard_owner(self, credential_id):
        with self._lock:
            self._snapshots = {key: value for key, value in self._snapshots.items()
                               if credential_id is not None and value.owner[0] != credential_id}


class RequestLimits:
    """Fixed windows with a bounded number of identities and aggregate counters."""

    def __init__(self):
        self._lock = Lock()
        self._window = None
        self._counts = Counter()
        self._summary = Counter()

    def _tick(self, now):
        minute = int(now) // 60
        if minute != self._window:
            self._window = minute
            self._counts.clear()
        return 60 - int(now) % 60

    def allow(self, bucket, key, maximum, now):
        with self._lock:
            retry = self._tick(now)
            identity = (bucket, key)
            if self._counts[identity] >= maximum or (identity not in self._counts and len(self._counts) >= 4096):
                self._summary["rate_limited"] += 1
                return retry
            self._counts[identity] += 1
            return None

    def blocked(self, bucket, key, maximum, now):
        with self._lock:
            retry = self._tick(now)
            if self._counts[bucket, key] >= maximum:
                self._summary["rate_limited"] += 1
                return retry
            return None

    def count(self, result):
        with self._lock:
            self._summary[result] += 1

    def summary(self):
        with self._lock:
            return dict(self._summary)


def _file_stamp(path):
    try:
        stat = Path(path).stat()
    except FileNotFoundError:
        return None
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns


class CaptureBudget:
    def __init__(self):
        self.deadline = time.monotonic() + CAPTURE_SECONDS
        self.step_limit = CAPTURE_SQL_STEPS
        self.steps = 0

    def _exhausted(self):
        if self.steps >= self.step_limit:
            return "SQLite step budget"
        if time.monotonic() >= self.deadline:
            return "wall-clock budget"
        return None

    def __call__(self):
        if reason := self._exhausted():
            raise CaptureLimit(reason)

    def progress(self):
        self.steps += 1000
        return int(self._exhausted() is not None)

    @contextmanager
    def history(self):
        # History is optional. Leave headroom for another dataset and for closing the capture.
        deadline, step_limit = self.deadline, self.step_limit
        now = time.monotonic()
        self.deadline = now + (deadline - now) * .75
        self.step_limit = self.steps + (step_limit - self.steps) * 3 // 4
        try:
            self()
            yield
        except sqlite3.OperationalError as exc:
            if exc.sqlite_errorcode == sqlite3.SQLITE_INTERRUPT:
                self()
            raise
        finally:
            self.deadline, self.step_limit = deadline, step_limit


def read_transaction(database, monitored_files, collect):
    """Read from one SQLite view and reject a concurrent config-file replacement."""
    stamps = tuple(_file_stamp(path) for path in monitored_files)
    budget = CaptureBudget()

    with closing(connect(database, readonly=True, timeout=.15)) as con:
        con.execute("PRAGMA query_only=ON")
        con.set_progress_handler(budget.progress, 1000)
        con.execute("BEGIN")
        try:
            result = collect(con, budget)
        except sqlite3.OperationalError as exc:
            if exc.sqlite_errorcode == sqlite3.SQLITE_INTERRUPT:
                budget()
            raise
    budget()
    if stamps != tuple(_file_stamp(path) for path in monitored_files):
        raise ChangedSource
    return result


@dataclass(frozen=True)
class FrozenDataset:
    records: tuple
    days: tuple


def freeze(rows, budget, available_bytes):
    records, ids, size = [], set(), 0
    for row in rows:
        budget()
        identity = row["source_id"]
        if identity in ids:
            raise ValueError("Duplicate planning source identity.")
        ids.add(identity)
        item = encoded(row)
        size += len(item) + 128
        if len(item) > MAX_RECORD_BYTES or size > available_bytes or len(records) >= MAX_RECORDS:
            raise CaptureLimit("projected record or snapshot size budget")
        day = row.get("as_of") or row.get("period_start")
        records.append((identity, item, day[:10] if day else None))
    records.sort()
    budget()
    return FrozenDataset(tuple(item for _, item, _ in records), tuple(day for _, _, day in records)), size


def materialize(dataset_rows, budget, revision_data, *, optional_history=()):
    """Serialize projected records in canonical source ID order."""
    revision = sha256(encoded(revision_data))
    size, datasets = 0, {}
    for name, rows in dataset_rows:
        optional = name in optional_history
        try:
            with budget.history() if optional else nullcontext():
                frozen, used = freeze(rows, budget, MAX_SNAPSHOT_BYTES - size)
        except CaptureLimit:
            if not optional:
                raise
            continue
        size += used
        revision.update(encoded(name))
        for item in frozen.records:
            revision.update(item)
        datasets[name] = frozen
    return datasets, revision.hexdigest(), size
