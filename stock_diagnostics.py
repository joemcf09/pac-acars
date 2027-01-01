"""Bounded, staff-safe metadata for one cargo stocking attempt."""
from collections import Counter
import sqlite3
import time


PLANNING = {"market_discovery", "market_calculation", "ordinary_planning", "strategic_planning"}
ADMISSION = {"revalidation", "admission", "checkpoint"}


class StockAttempt:
    def __init__(self, dedicated_owner):
        self.mode = "dedicated" if dedicated_owner else "integrated"
        self.admission_mode = "compatibility"
        self.stage = "eligibility"
        self.cycle = self.origin = None
        self.completed = self.remaining = self.awbs = None
        self.started = time.monotonic()
        self.elapsed = Counter()

    def reach(self, stage, cycle=None, origin=None):
        now = time.monotonic()
        self.elapsed[self.stage] += now - self.started
        self.started, self.stage, self.origin = now, stage, origin
        if cycle is not None:
            self.cycle = cycle

    def batches(self, saved, remaining=None):
        self.completed = len(saved)
        self.awbs = sum(row["ordinary_awbs"] + row["strategic_awbs"] for row in saved)
        self.remaining = remaining

    def commit(self, awbs):
        self.completed += 1
        self.awbs += awbs
        self.remaining -= 1

    def failure(self, error):
        self.elapsed[self.stage] += time.monotonic() - self.started
        return dict(mode=self.mode, admission_mode=self.admission_mode, stage=self.stage, cycle=self.cycle,
                    origin=self.origin, category=category(error), failed_at=time.time(), completed_batches=self.completed,
                    remaining_batches=self.remaining, committed_awbs=self.awbs,
                    planning_ms=round(sum(self.elapsed[phase] for phase in PLANNING)*1000),
                    admission_ms=round(sum(self.elapsed[phase] for phase in ADMISSION)*1000))


def category(error):
    # Only labels are sent to Staff. The original exception stays in the journal.
    from cargo_admission import StalePlan, WriterBudget

    if isinstance(error, WriterBudget):
        return "writer_budget"
    if isinstance(error, StalePlan):
        return category(error.__cause__) if isinstance(error.__cause__, sqlite3.Error) else "inputs_changed"
    if isinstance(error, sqlite3.Error):
        code = (getattr(error, "sqlite_errorcode", 0) or 0) & 255
        if code in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            return "database_busy"
        if code == sqlite3.SQLITE_SCHEMA or str(error).startswith(("no such table:", "no such column:")):
            return "database_schema"
        if code in (sqlite3.SQLITE_FULL, sqlite3.SQLITE_IOERR, sqlite3.SQLITE_READONLY):
            return "database_storage"
        return "database_error"
    if isinstance(error, (ImportError, FileNotFoundError)):
        return "missing_dependency"
    if isinstance(error, (KeyError, TypeError, ValueError)):
        return "invalid_input"
    if isinstance(error, OSError):
        return "system_error"
    return "unexpected"
