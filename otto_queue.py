"""Durable admission for Otto's existing release engine."""

from contextlib import closing
import json
import os
import sqlite3
import time
from uuid import uuid4

from flask import jsonify, request

from otto_state import ACTIVE

PENDING = "state IN ('queued','planning','ready','committing','retry')"
POLL_SECONDS = 0.5
STALE_SECONDS = 30
MAX_ATTEMPTS = 6
MAX_PACKET_BYTES = 64 * 1024


def mode():
    value = os.environ.get("PAC_OTTO_EXECUTION", "inline")
    if value not in ("inline", "queued", "drain"):
        raise ValueError("PAC_OTTO_EXECUTION must be inline, queued or drain.")
    return value


def enabled():
    return mode() in ("queued", "drain")


def limits():
    def number(name, default, maximum):
        value = int(os.environ.get("PAC_OTTO_" + name, default))
        if not 1 <= value <= maximum:
            raise ValueError(f"PAC_OTTO_{name} must be between 1 and {maximum}.")
        return value

    return dict(queue=number("QUEUE_LIMIT", 40, 100), planning=number("PLANNERS", 1, 4),
                commits=number("COMMITTERS", 1, 4))


def migrate(con):
    con.execute("""CREATE TABLE IF NOT EXISTS otto_dispatch_queue(
        id TEXT PRIMARY KEY, kind TEXT NOT NULL CHECK(kind IN ('dispatch','rotation','continuation')),
        occurrence TEXT NOT NULL, actor TEXT NOT NULL, request_key TEXT NOT NULL,
        packet TEXT NOT NULL CHECK(json_valid(packet)), state TEXT NOT NULL
            CHECK(state IN ('queued','planning','ready','committing','retry','released','cancelled','failed')),
        enqueued_at REAL NOT NULL, requested_at REAL NOT NULL, scheduled_at REAL,
        available_at REAL NOT NULL, updated_at REAL NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
        owner TEXT, finished_at REAL, result TEXT, issue TEXT, planning_ms REAL NOT NULL DEFAULT 0,
        commit_ms REAL NOT NULL DEFAULT 0, first_planned_at REAL,
        UNIQUE(kind,actor,request_key))""")
    con.execute(f"""CREATE UNIQUE INDEX IF NOT EXISTS otto_queue_occurrence
        ON otto_dispatch_queue(occurrence) WHERE {PENDING}""")
    con.execute(f"""CREATE INDEX IF NOT EXISTS otto_queue_pending
        ON otto_dispatch_queue(state,available_at,enqueued_at,id) WHERE {PENDING}""")
    con.execute("""CREATE INDEX IF NOT EXISTS otto_queue_occurrence_history
        ON otto_dispatch_queue(occurrence,updated_at DESC)""")
    con.execute("""CREATE INDEX IF NOT EXISTS otto_queue_recent
        ON otto_dispatch_queue(updated_at DESC,id)""")
    con.execute("""CREATE TABLE IF NOT EXISTS otto_queue_control (
        id INTEGER PRIMARY KEY CHECK(id=1), sealed INTEGER NOT NULL CHECK(sealed IN (0,1)))""")
    con.execute("INSERT OR IGNORE INTO otto_queue_control VALUES(1,0)")


def pending(con):
    return con.execute(f"SELECT COUNT(*) FROM otto_dispatch_queue WHERE {PENDING}").fetchone()[0]


def sealed(con):
    return con.execute("SELECT sealed FROM otto_queue_control WHERE id=1").fetchone()[0]


def event(con, row, actor, action, now, **detail):
    import otto

    otto.audit(con, None, actor, "queue_" + action, now, now, dict(queue_id=row, **detail))


def enqueue(con, kind, body, actor, now):
    """Called in an immediate transaction. A queue row claims neither the aircraft nor the freight."""
    import otto
    import schedule_basic
    import otto_positioning
    from itsdangerous import BadData

    key = otto.bounded_text(body.get("request_key"), "dispatch request identifier", 80)
    rotation = kind == "rotation"
    if rotation and body.get("confirmed") is not True:
        raise ValueError("Explicitly confirm dispatch of this rotation.")
    review = otto.bounded_text(body.get("review"), "release review", 64)
    if len(review) != 64 or any(ch not in "0123456789abcdef" for ch in review):
        raise ValueError("Review the release before placing it in the queue.")
    reg = otto.bounded_text(body.get("registration"), "aircraft registration", 24).upper()
    feature = "rotation" if rotation else "source_id"
    existing = con.execute("SELECT * FROM otto_dispatch_queue WHERE kind=? AND actor=? AND request_key=?",
                           (kind, actor, key)).fetchone()
    if existing:
        original = json.loads(existing["packet"])
        if original.get("review") != review or original.get(feature) != body.get(feature):
            raise ValueError("This request identifier was used for a different release.")
        return existing

    planned = None
    if rotation:
        source = otto.bounded_text(body.get("rotation"), "rotation occurrence", 64)
        prior = con.execute("SELECT instance FROM otto_rotation_dispatch WHERE actor=? AND request_key=?",
                            (actor, key)).fetchone()
        if prior:
            if prior["instance"] != source:
                raise ValueError("This request identifier was used for a different rotation.")
            return dict(id=None, state="released", result=source, kind=kind)
        if con.execute("SELECT 1 FROM soc_rotation_instance WHERE id=?", (source,)).fetchone():
            raise ValueError("This rotation occurrence has already been assigned.")
        occurrence = otto.encode([kind, source])
    else:
        prior = con.execute("SELECT id,detail FROM otto_flights WHERE actor=? AND request_key=?",
                            (actor, key)).fetchone()
        if prior:
            if json.loads(prior["detail"])["review"] != review:
                raise ValueError("This request identifier was used for a different dispatch.")
            return dict(id=None, state="released", result=prior["id"], kind=kind)
        network = body.get("network")
        if network not in ("legacy", "soc", "positioning"):
            raise ValueError("Choose a valid dispatch network.")
        if network == "positioning":
            token = otto.bounded_text(body.get("route_token"), "positioning route", 12_000)
            try:
                route = otto_positioning.serializer().loads(token, max_age=7200)
                if route["actor"] != actor or route["registration"] != reg:
                    raise ValueError()
                planned = route["departure"]
                occurrence = otto.encode([network, route["id"]])
            except (BadData, KeyError, ValueError):
                raise ValueError("The positioning itinerary expired or belongs to another session.") from None
        else:
            source = otto.bounded_text(body.get("source_id"), "schedule identifier", 128)
            if network == "soc" and not source.startswith(schedule_basic.PREFIX):
                sector = con.execute("SELECT dep FROM soc_sector WHERE id=?", (source,)).fetchone()
                if not sector or body.get("departure") not in (None, ""):
                    raise ValueError("Choose an eligible dated departure.")
                planned = sector["dep"]
                occurrence = otto.encode([network, source])
            else:
                planned = otto.legacy_time(body.get("departure"), now)
                occurrence = otto.encode([network, source, reg, planned])

    prior = con.execute(f"SELECT * FROM otto_dispatch_queue WHERE occurrence=? AND {PENDING}",
                        (occurrence,)).fetchone()
    if prior:
        if prior["actor"] != actor or json.loads(prior["packet"])["review"] != review:
            raise ValueError("A dispatch for this occurrence is already pending.")
        return prior
    prior = con.execute("""SELECT * FROM otto_dispatch_queue WHERE occurrence=? AND actor=?
        AND state='released' AND json_extract(packet,'$.review')=? ORDER BY updated_at DESC LIMIT 1""",
        (occurrence, actor, review)).fetchone()
    if prior:
        return prior

    policy = otto.policy(con)
    if mode() != "queued" or sealed(con):
        raise ValueError("The Otto queue is draining. New operations are paused.")
    if not policy["enabled"]:
        raise ValueError("Otto is disabled in Feature Management.")
    if pending(con) >= limits()["queue"]:
        raise ValueError("The configured Otto dispatch queue limit has been reached.")
    new_intentions = con.execute(f"""SELECT COUNT(*) FROM otto_dispatch_queue
        WHERE kind!='continuation' AND {PENDING}""").fetchone()[0]
    if otto.commitment_count(con) + new_intentions >= policy["maximum"]:
        raise ValueError("The configured Otto commitment limit has been reached.")
    frame = con.execute("SELECT status FROM airframes WHERE reg=?", (reg,)).fetchone()
    if not frame or frame["status"] != "Available":
        raise ValueError("Choose an available company aircraft.")

    packet = otto.encode(body)
    if len(packet.encode()) > MAX_PACKET_BYTES:
        raise ValueError("The dispatch request is too large.")
    identity = uuid4().hex
    con.execute("""INSERT INTO otto_dispatch_queue(id,kind,occurrence,actor,request_key,packet,state,
        enqueued_at,requested_at,scheduled_at,available_at,updated_at) VALUES(?,?,?,?,?,?,'queued',?,?,?,?,?)""",
        (identity, kind, occurrence, actor, key, packet, now, now, planned, now, now))
    event(con, identity, actor, "accepted", now, kind=kind, registration=reg)
    return con.execute("SELECT * FROM otto_dispatch_queue WHERE id=?", (identity,)).fetchone()


def continuation(con, job, now):
    """Persist the due ground turn. The rotation retains custody and its existing fleet slot."""
    import otto

    if pending(con) >= limits()["queue"]:
        return False
    identity = uuid4().hex
    occurrence = otto.encode(["continuation", job["instance"], job["sector"]])
    packet = otto.encode(dict(rotation=job["instance"], sector=job["sector"]))
    inserted = con.execute("""INSERT OR IGNORE INTO otto_dispatch_queue
        (id,kind,occurrence,actor,request_key,packet,state,enqueued_at,requested_at,scheduled_at,available_at,updated_at)
        VALUES (?,'continuation',?,?,?,?,'queued',?,?,?,?,?)""",
        (identity, occurrence, job["actor"], occurrence, packet, now, job["next_at"], job["next_at"], now, now))
    if inserted.rowcount:
        event(con, identity, job["actor"], "accepted", now, kind="continuation")
    return bool(inserted.rowcount)


def reset_continuation(con, instance, sector, now):
    import otto

    occurrence = otto.encode(["continuation", instance, sector])
    con.execute("""UPDATE otto_dispatch_queue SET state='queued',attempts=0,owner=NULL,finished_at=NULL,
        issue=NULL,available_at=?,updated_at=?,enqueued_at=?,first_planned_at=NULL,planning_ms=0,commit_ms=0
        WHERE kind='continuation' AND occurrence=? AND state IN ('failed','cancelled')""",
        (now, now, now, occurrence))


def cancel(con, row, actor, now, reason):
    import otto

    if row["state"] not in ("queued", "planning", "ready", "retry", "committing"):
        raise ValueError("This request is closed. Use flight recovery for a committed release.")
    con.execute("""UPDATE otto_dispatch_queue SET state='cancelled', owner=NULL, finished_at=?, updated_at=?, issue=?
                   WHERE id=?""", (now, now, reason, row["id"]))
    if row["kind"] == "continuation":
        packet = json.loads(row["packet"])
        con.execute("""UPDATE otto_rotation_dispatch SET status='hold',issue=?,next_at=NULL,updated=?
            WHERE instance=? AND sector=? AND status='ground'""",
            ("Queued sector cancelled. Use rotation recovery to resume.", now, packet["rotation"], packet["sector"]))
    event(con, row["id"], actor, "cancelled", now, reason=reason)


def cancel_continuation(con, instance, sector, actor, now, reason):
    import otto

    occurrence = otto.encode(["continuation", instance, sector])
    row = con.execute(f"SELECT * FROM otto_dispatch_queue WHERE occurrence=? AND {PENDING}",
                      (occurrence,)).fetchone()
    if row:
        cancel(con, row, actor, now, reason)


def acknowledgment(row):
    if row["state"] == "released" and row["id"] is None:
        field = "instance" if row["kind"] == "rotation" else "id"
        return jsonify(**{field: row["result"]})
    return jsonify(queue_id=row["id"], state=row["state"], result=row["result"], issue=row["issue"]), 202


def busy(exc):
    return ((getattr(exc, "sqlite_errorcode", 0) or 0) & 255) in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)


def status(con, context, now):
    from otto_worker import health

    counts = {row[0]: row[1] for row in con.execute(f"""SELECT state,COUNT(*) FROM otto_dispatch_queue
        WHERE {PENDING} GROUP BY state""")}
    oldest = con.execute(f"SELECT MIN(enqueued_at) FROM otto_dispatch_queue WHERE {PENDING}").fetchone()[0]
    rows = con.execute(f"""WITH requests AS (
            SELECT * FROM otto_dispatch_queue WHERE {PENDING}
            UNION ALL SELECT * FROM (SELECT * FROM otto_dispatch_queue WHERE NOT ({PENDING})
                       ORDER BY updated_at DESC,id LIMIT 20))
        SELECT q.id AS id,q.kind,q.state,q.enqueued_at,q.requested_at,q.scheduled_at,q.available_at,
        q.updated_at,q.attempts,q.issue,q.result,q.finished_at,q.first_planned_at,q.planning_ms,q.commit_ms,
        json_extract(q.packet,'$.registration') AS registration,
        COALESCE(json_extract(q.packet,'$.rotation'),json_extract(q.packet,'$.source_id')) AS occurrence,
        f.status AS flight_status,f.committed_at,f.departed_at,f.in_at
        FROM requests q LEFT JOIN soc_rotation_automated_execution e
            ON q.kind='rotation' AND e.instance=q.result AND e.sector=0
        LEFT JOIN otto_flights f ON f.id=CASE WHEN q.kind='rotation' THEN e.operation ELSE q.result END
        ORDER BY q.enqueued_at,q.id""").fetchall()
    worker = health(context)
    return dict(mode=mode(), sealed=bool(sealed(con)), limits=limits(), counts=counts,
                available=bool(worker and time.time() - worker["heartbeat"] <= STALE_SECONDS),
                oldest=oldest, active=con.execute(
                    f"SELECT COUNT(*) FROM otto_flights WHERE {ACTIVE}").fetchone()[0], now=now,
                active_limit=con.execute("SELECT maximum FROM otto_policy WHERE id=1").fetchone()[0],
                rows=[dict(row) for row in rows])


def register(app, context, access, clock):
    import otto
    from staff_capabilities import OTTO_DISPATCH

    @app.route("/api/staff/otto/queue", methods=["GET", "POST"])
    def staff_otto_queue():
        try:
            with closing(context["db"]()) as con, con:
                if request.method == "POST":
                    con.execute("PRAGMA busy_timeout=250")
                    con.execute("BEGIN IMMEDIATE")
                actor, _ = access(con, OTTO_DISPATCH)
                if not actor:
                    return jsonify(error="Otto dispatch permission and confirmation are required."), 403
                if request.method == "GET":
                    return jsonify(status(con, context, clock()))
                body = request.get_json(silent=True)
                if not isinstance(body, dict) or body.get("action") != "cancel":
                    raise ValueError("Choose a queued operation to cancel.")
                row = con.execute("SELECT * FROM otto_dispatch_queue WHERE id=?", (body.get("id"),)).fetchone()
                if not row:
                    raise ValueError("This queued operation could not be found.")
                reason = otto.bounded_text(body.get("reason"), "cancellation reason", 240)
                cancel(con, row, actor, clock(), reason)
                return jsonify(id=row["id"], state="cancelled")
        except ValueError as exc:
            return jsonify(error=str(exc)), 409
        except sqlite3.OperationalError as exc:
            if not busy(exc):
                raise
            return jsonify(error="Otto queue is temporarily busy. Try again."), 503
