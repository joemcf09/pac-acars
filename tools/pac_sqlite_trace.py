"""Opt-in, bounded SQLite timings for disposable PAC benchmarks.

Only record operation types, synthetic actor labels and code locations. SQL,
bound parameters, URLs and row data are deliberately absent.
"""
from collections import Counter, defaultdict
from contextlib import contextmanager
from contextvars import ContextVar
import os
import sqlite3
import sys
from threading import Lock
import time

_actor = ContextVar("pac_benchmark_actor", default="background")
_CONNECTION = sqlite3.connect
_MUTATIONS = {"INSERT", "UPDATE", "DELETE", "REPLACE", "CREATE", "ALTER", "DROP"}


@contextmanager
def actor(label):
    token = _actor.set(label)
    try:
        yield
    finally:
        _actor.reset(token)


class Recorder:
    def __init__(self, event_limit=2500):
        self.start = time.monotonic()
        self.lock = Lock()
        self.totals = defaultdict(Counter)
        self.events = []
        self.sequence = 0
        self.event_limit = event_limit
        self.omitted = 0

    def connect(self, *args, **kwargs):
        # Keep explicit connection subclasses intact, including snapshot workers.
        if "factory" in kwargs or len(args) > 5:
            return _CONNECTION(*args, **kwargs)
        con = _CONNECTION(*args, **kwargs, factory=MeasuredConnection)
        with self.lock:
            self.sequence += 1
            con.number = self.sequence
        con.trace = self
        con.transaction = None
        return con

    def mark(self, action, started, *, connection=None, error=None, site=None, **fields):
        duration = round((time.monotonic()-started)*1000, 3)
        label = _actor.get()
        with self.lock:
            totals = self.totals[(label, action)]
            totals["calls"] += 1
            totals["total_ms"] += duration
            totals["max_ms"] = max(totals["max_ms"], duration)
            if error:
                totals[error] += 1
            if action == "http" or error or duration >= 35:
                if len(self.events) == self.event_limit:
                    self.omitted += 1
                else:
                    self.events.append({"at_ms": round((started-self.start)*1000, 3), "ms": duration,
                                        "actor": label, "phase": action, "connection": connection,
                                        "site": site, "error": error, **fields})

    def result(self):
        return {"operations": [{"actor": actor, "phase": phase, **{k: round(v, 3) for k, v in row.items()}}
                               for (actor, phase), row in sorted(self.totals.items())],
                "timeline": sorted(self.events, key=lambda row: row["at_ms"]), "omitted": self.omitted}


def location():
    frame = sys._getframe(2)
    return f"{os.path.basename(frame.f_code.co_filename)}:{frame.f_lineno}:{frame.f_code.co_name}"


def timed_call(trace, connection, phase, fn, *, site=None, **fields):
    started = time.monotonic()
    error = None
    try:
        return fn()
    except sqlite3.Error as exc:
        error = getattr(exc, "sqlite_errorname", type(exc).__name__)
        raise
    finally:
        trace.mark(phase, started, connection=connection, error=error, site=site, **fields)


class MeasuredCursor(sqlite3.Cursor):
    def fetchall(self):
        con = self.connection
        return timed_call(con.trace, con.number, "fetchall", super().fetchall, site=location())


class MeasuredConnection(sqlite3.Connection):
    def execute(self, sql, parameters=()):
        words = sql.strip().split(None, 2)
        command = words[0].upper() if words else "UNKNOWN"
        phase = command.lower()
        if command == "BEGIN" and len(words) > 1 and words[1].upper() == "IMMEDIATE":
            phase = "writer_acquire"
        was_in_transaction = self.in_transaction
        source = location()
        cur = self.cursor(factory=MeasuredCursor)
        result = timed_call(self.trace, self.number, phase, lambda: cur.execute(sql, parameters), site=source)
        if not was_in_transaction and self.in_transaction:
            kind = "write" if phase == "writer_acquire" or command in _MUTATIONS else "read"
            self.transaction = time.monotonic(), kind, source
        elif self.in_transaction and command in _MUTATIONS and self.transaction and self.transaction[1] == "read":
            self.transaction = self.transaction[0], "read_then_write", self.transaction[2]
        elif was_in_transaction and not self.in_transaction:
            self.end_transaction()
        return result

    def end_transaction(self):
        if self.transaction:
            started, kind, site = self.transaction
            self.trace.mark(kind + "_transaction", started, connection=self.number, site=site)
            self.transaction = None

    def close(self):
        self.end_transaction()
        return super().close()

    def __exit__(self, *args):
        if not self.in_transaction:
            return super().__exit__(*args)
        phase = "commit" if args[0] is None and (not self.transaction or self.transaction[1] != "read") else "transaction_exit"
        try:
            return timed_call(self.trace, self.number, phase, lambda: super(MeasuredConnection, self).__exit__(*args),
                              site=location())
        finally:
            self.end_transaction()

    def commit(self):
        try:
            return timed_call(self.trace, self.number, "commit", super().commit, site=location())
        finally:
            if not self.in_transaction:
                self.end_transaction()

    def rollback(self):
        try:
            return timed_call(self.trace, self.number, "rollback", super().rollback, site=location())
        finally:
            if not self.in_transaction:
                self.end_transaction()
