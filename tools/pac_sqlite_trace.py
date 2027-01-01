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
from threading import Lock, get_ident
import time

_actor = ContextVar("pac_benchmark_actor", default="background")
_operation = ContextVar("pac_benchmark_operation", default=None)
_CONNECTION = sqlite3.connect
_MUTATIONS = {"INSERT", "UPDATE", "DELETE", "REPLACE", "CREATE", "ALTER", "DROP"}


@contextmanager
def actor(label, correlation=None):
    token = _actor.set(label)
    operation = _operation.set(correlation)
    try:
        yield
    finally:
        _operation.reset(operation)
        _actor.reset(token)


class Recorder:
    def __init__(self, event_limit=2500, *, transaction_limit=0):
        self.start = time.monotonic()
        self.lock = Lock()
        self.totals = defaultdict(Counter)
        self.events = []
        self.error_events = []
        self.sequence = 0
        self.event_limit = event_limit
        self.omitted = 0
        self.errors_omitted = 0
        self.transaction_limit = transaction_limit
        self.transactions = []
        self.transactions_omitted = 0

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
        con.detail = None
        return con

    def record_transaction(self, detail):
        with self.lock:
            if len(self.transactions) < self.transaction_limit:
                self.transactions.append(detail)
            else:
                self.transactions_omitted += 1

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
            if action in ("http", "request", "worker_attempt") or error or duration >= 35:
                failures = error and self.transaction_limit
                events = self.error_events if failures else self.events
                limit = min(self.event_limit, 500) if failures else self.event_limit
                if len(events) == limit:
                    if failures:
                        self.errors_omitted += 1
                        return
                    self.omitted += 1
                else:
                    events.append({"at_ms": round((started-self.start)*1000, 3), "ms": duration,
                                   "actor": label, "phase": action, "connection": connection,
                                   "site": site, "error": error,
                                   **({"correlation": _operation.get(), "pid": os.getpid(), "thread": get_ident()}
                                      if self.transaction_limit else {}), **fields})

    def result(self):
        return {"operations": [{"actor": actor, "phase": phase, **{k: round(v, 3) for k, v in row.items()}}
                               for (actor, phase), row in sorted(self.totals.items())],
                "timeline": sorted(self.events + self.error_events, key=lambda row: row["at_ms"]),
                "omitted": self.omitted, "errors_omitted": self.errors_omitted,
                "clock_start_monotonic": self.start,
                "transactions": sorted(self.transactions, key=lambda row: row["transaction_start_ms"]),
                "transactions_omitted": self.transactions_omitted}


def location():
    frame = sys._getframe(2)
    return f"{os.path.basename(frame.f_code.co_filename)}:{frame.f_lineno}:{frame.f_code.co_name}"


def timed_call(trace, connection, phase, fn, *, site=None, transaction=None, **fields):
    started = time.monotonic()
    cpu = time.thread_time() if transaction is not None else None
    error = None
    try:
        return fn()
    except sqlite3.Error as exc:
        error = getattr(exc, "sqlite_errorname", type(exc).__name__)
        raise
    finally:
        if transaction is not None:
            wall = (time.monotonic() - started) * 1000
            used = (time.thread_time() - cpu) * 1000
            transaction["sql_ms"] += wall
            transaction["sql_cpu_ms"] += used
            transaction["sites"][phase, site] += wall
            transaction["counts"][phase, site] += 1
            if phase in ("commit", "rollback"):
                transaction["finish_sql_ms"] += wall
            if error:
                transaction["exception"] = error
        trace.mark(phase, started, connection=connection, error=error, site=site, **fields)


class MeasuredCursor(sqlite3.Cursor):
    def fetchall(self):
        con = self.connection
        return timed_call(con.trace, con.number, "fetchall", super().fetchall, site=location(), transaction=con.detail)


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
        started = time.monotonic() if self.trace.transaction_limit else None
        result = timed_call(self.trace, self.number, phase, lambda: cur.execute(sql, parameters), site=source,
                            transaction=self.detail)
        if not was_in_transaction and self.in_transaction:
            kind = "write" if phase == "writer_acquire" or command in _MUTATIONS else "read"
            self.transaction = time.monotonic(), kind, source
            if started is not None:
                self.detail = dict(started=started, cpu=time.thread_time(), owner=_actor.get(),
                                   correlation=_operation.get(), pid=os.getpid(), thread=get_ident(),
                                   sql_ms=0., sql_cpu_ms=0., finish_sql_ms=0., exception=None,
                                   sites=Counter(), counts=Counter(), acquisition=(
                                       (started, self.transaction[0]) if phase == "writer_acquire" else None),
                                   implicit_writer=kind == "write" and phase != "writer_acquire")
        elif self.in_transaction and command in _MUTATIONS and self.transaction and self.transaction[1] == "read":
            self.transaction = self.transaction[0], "read_then_write", self.transaction[2]
            if self.detail is not None:
                self.detail["implicit_writer"] = True
        elif was_in_transaction and not self.in_transaction:
            self.end_transaction(phase)
        return result

    def end_transaction(self, outcome):
        if self.transaction:
            started, kind, site = self.transaction
            self.trace.mark(kind + "_transaction", started, connection=self.number, site=site)
            self.transaction = None
            if (detail := self.detail) is not None:
                self.detail = None
                finished = time.monotonic()
                acquired = detail.pop("acquisition")
                sql = detail.pop("sites")
                counts = detail.pop("counts")
                beginning = detail.pop("started")
                cpu = (time.thread_time() - detail.pop("cpu")) * 1000
                wall = (finished - started) * 1000
                if kind == "read" and wall < 100:
                    return
                # The first implicit write includes any lock wait and statement
                # execution. SQLite exposes no exact acquisition time for it.
                self.trace.record_transaction(dict(
                    detail, kind=kind, outcome=outcome, connection=self.number, site=site,
                    transaction_start_ms=(beginning - self.trace.start) * 1000,
                    finish_ms=(finished - self.trace.start) * 1000,
                    acquisition_start_ms=(acquired[0] - self.trace.start) * 1000 if acquired else None,
                    acquisition_end_ms=(acquired[1] - self.trace.start) * 1000 if acquired else None,
                    writer_hold_ms=wall if acquired else None,
                    post_begin_ms=wall, thread_cpu_ms=cpu, non_sql_ms=max(0., wall - detail["sql_ms"]),
                    statement_count=sum(counts.values()),
                    top_sql=[dict(phase=p, site=where, ms=cost, count=counts[p, where])
                             for (p, where), cost in sql.most_common(12)]))

    def close(self):
        result = timed_call(self.trace, self.number, "close", super().close, site=location(), transaction=self.detail)
        self.end_transaction("close")
        return result

    def __exit__(self, *args):
        if not self.in_transaction:
            return super().__exit__(*args)
        phase = "commit" if args[0] is None and (not self.transaction or self.transaction[1] != "read") else "transaction_exit"
        if args[0] is not None and self.detail is not None:
            self.detail["exception"] = self.detail["exception"] or args[0].__name__
        outcome = "rollback" if args[0] is not None else phase
        try:
            return timed_call(self.trace, self.number, phase, lambda: super(MeasuredConnection, self).__exit__(*args),
                              site=location(), transaction=self.detail)
        except sqlite3.Error:
            outcome = "rollback"
            raise
        finally:
            if not self.in_transaction:
                self.end_transaction(outcome)

    def commit(self):
        try:
            return timed_call(self.trace, self.number, "commit", super().commit, site=location(), transaction=self.detail)
        finally:
            if not self.in_transaction:
                self.end_transaction("commit")

    def rollback(self):
        try:
            return timed_call(self.trace, self.number, "rollback", super().rollback, site=location(), transaction=self.detail)
        finally:
            if not self.in_transaction:
                self.end_transaction("rollback")
