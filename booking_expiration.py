"""Human booking deadlines and safe expiration, using the existing booking writer."""
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
import json
import time

from flask import jsonify, request, session

import acars_checkpoints
import auth
import cargo_network
import paperwork_release as releases
import site_mode
import staff_roles
import worker_health

HOUR = 3600
PREFLIGHT_FRESH = 10 * 60
RECHECK = HOUR
BATCH = 96
TASK = "Human booking expiration"
SYSTEM = "SYSTEM"
DEFAULTS = dict(enabled=False, validity_hours=48, reminder_hours=24, final_hours=2,
                interval_minutes=5, grace_hours=24, extensions=True, notifications=True, discord=False)
RANGES = dict(validity_hours=(3, 720), reminder_hours=(1, 719), final_hours=(1, 718),
              interval_minutes=(1, 60), grace_hours=(1, 168))
SELECT = """SELECT b.*, p.name, p.id AS known_pilot, e.expiry_at,e.expiry_next,e.expiry_extension,
                   e.expiry_grace,e.expiry_notices,e.unknown_at,e.deferred_at,e.deferral FROM bookings b
            LEFT JOIN pilots p ON p.id=b.pilot_id LEFT JOIN booking_expiry e ON e.pilot_id=b.pilot_id"""


def migrate(con):
    con.execute("""CREATE TABLE IF NOT EXISTS booking_expiry (
                   pilot_id TEXT PRIMARY KEY, expiry_at REAL, expiry_next REAL, expiry_extension REAL,
                   expiry_grace REAL, expiry_notices INTEGER, unknown_at INTEGER DEFAULT 0,
                   deferred_at REAL, deferral TEXT)""")
    con.execute("""CREATE TRIGGER IF NOT EXISTS booking_expiry_deleted AFTER DELETE ON bookings
                   BEGIN DELETE FROM booking_expiry WHERE pilot_id=old.pilot_id; END""")
    con.execute("""CREATE TRIGGER IF NOT EXISTS booking_expiry_replaced AFTER UPDATE OF requested_at ON bookings
                   WHEN old.requested_at IS NOT new.requested_at
                   BEGIN DELETE FROM booking_expiry WHERE pilot_id=old.pilot_id; END""")
    con.execute("""CREATE INDEX IF NOT EXISTS booking_expiry_due ON booking_expiry(expiry_next, pilot_id)
                   WHERE expiry_next IS NOT NULL""")
    con.execute("""CREATE TABLE IF NOT EXISTS booking_expiry_policy (
                   id INTEGER PRIMARY KEY CHECK(id=1), config TEXT NOT NULL, revision INTEGER NOT NULL)""")
    con.execute("""CREATE TABLE IF NOT EXISTS booking_expiry_run (
                   id INTEGER PRIMARY KEY CHECK(id=1), evaluated_at REAL, last_success REAL, duration_ms REAL,
                   counts TEXT NOT NULL, failures TEXT NOT NULL)""")
    con.execute("""CREATE TABLE IF NOT EXISTS booking_expiry_discord (
                   event_id INTEGER PRIMARY KEY, at REAL NOT NULL)""")
    if "detail" not in {row[1] for row in con.execute("PRAGMA table_info(flight_interventions)")}:
        con.execute("ALTER TABLE flight_interventions ADD COLUMN detail TEXT")
    con.execute("""CREATE INDEX IF NOT EXISTS flight_interventions_expiry
                   ON flight_interventions(action, at DESC)""")
    con.execute("""CREATE INDEX IF NOT EXISTS flight_interventions_pilot
                   ON flight_interventions(pilot_id, action, at DESC)""")
    con.execute("""CREATE INDEX IF NOT EXISTS pending_manual_booking_pirep
                   ON pireps(pilot_id, json_extract(detail,'$.manual.booking_at'))
                   WHERE source='Manual' AND review_status='Pending' AND json_valid(detail)""")


def policy(con):
    row = con.execute("SELECT config,revision FROM booking_expiry_policy WHERE id=1").fetchone()
    return ({**DEFAULTS, **json.loads(row["config"])}, row["revision"]) if row else (dict(DEFAULTS), 0)


def validate(before, changes):
    if not isinstance(changes, dict) or changes.keys() - DEFAULTS.keys():
        raise ValueError("Choose valid Human Booking Expiration settings.")
    config = {**before, **changes}
    for key, default in DEFAULTS.items():
        value = config[key]
        if type(value) is not type(default) or (key in RANGES and not RANGES[key][0] <= value <= RANGES[key][1]):
            raise ValueError(f"Invalid value for {key.replace('_', ' ')}.")
    if not config["final_hours"] < config["reminder_hours"] < config["validity_hours"]:
        raise ValueError("Final warning must be shorter than the first warning, which must be shorter than booking validity.")
    return config


def timestamp(value):
    return type(value) in (int, float) and 0 < value < 253402300800


def booked_at(row, booking):
    # Older migrations sometimes supplied the current time to fill the identity column.
    # Only trust the original timestamp retained in the confirmed booking document.
    at = booking.get("requested_at")
    return at if not dict(row).get("unknown_at") and timestamp(at) and at == row["requested_at"] else None


def initial_deadline(row, booking, config, C):
    at = booked_at(row, booking)
    if not at:
        return None
    deadline = at + config["validity_hours"] * HOUR
    if C["has_dated_departure"](booking):
        dep = (booking["mission"].get("soc") or {}).get("dep")
        if not timestamp(dep):
            return None
        # The latest configured SOC start window can be shorter than this floor.
        # Leave the scheduled departure independently visible in PAC.
        deadline = max(deadline, dep + C["dated"].policy(C["settings"]()).late_hours * HOUR)
    return deadline


def effective_deadline(row, config, C, booking):
    base = row["expiry_at"] or initial_deadline(row, booking, config, C)
    return max(base, row["expiry_extension"] or 0, row["expiry_grace"] or 0) if base else None


def grace_notice_flags(config):
    if config["grace_hours"] <= config["final_hours"]:
        return 3
    return int(config["grace_hours"] <= config["reminder_hours"])


def first_check(deadline, config):
    return deadline - config["reminder_hours"] * HOUR if deadline is not None else None


def initialize(con, pid, booking, C):
    config, _ = policy(con)
    deadline = initial_deadline(booking, booking, config, C)
    con.execute("""INSERT INTO booking_expiry(pilot_id,expiry_at,expiry_next) VALUES(?,?,?)""",
                (pid, deadline, first_check(deadline, config)))


def movement(record):
    clock = record.get("oooi")
    phase = record.get("phase")
    return bool((isinstance(clock, dict) and any(clock.get(k) for k in ("out", "off", "on", "in")))
                or record.get("distance_nm", 0) or (phase and phase != "PREFLIGHT")
                or any(isinstance(entry, dict) and entry.get("phase") not in (None, "PREFLIGHT")
                       for entry in (record.get("timeline") or [])))


def pending_manual_report(con, pid, booking):
    key = booking["requested_at"]
    if con.execute("""SELECT 1 FROM pireps WHERE pilot_id=? AND source='Manual' AND review_status='Pending'
                      AND json_valid(detail) AND json_extract(detail,'$.manual.booking_at')=? LIMIT 1""",
                   (pid, key)).fetchone():
        return True
    # Legacy submissions could lack a booking key. A pending report for the
    # same booked route and aircraft needs review before the booking is released.
    mission = booking.get("mission") or {}
    return con.execute("""SELECT 1 FROM pireps WHERE pilot_id=? AND demo=0 AND review_status='Pending'
        AND filed_at>=? AND source='Manual' AND booking_key IS NULL AND flight_number=? AND dep=? AND arr=?
        AND aircraft=? AND (? IS NULL OR airframe=? OR registration=?)
        AND CASE WHEN json_valid(detail) THEN json_extract(detail,'$.manual.booking_at') IS NULL ELSE 1 END LIMIT 1""",
        (pid, key, booking.get("flight_number"), (mission.get("origin") or {}).get("icao"),
         (mission.get("destination") or {}).get("icao"), booking.get("aircraft"),
         booking.get("airframe"), booking.get("airframe"), booking.get("airframe"))).fetchone() is not None


def flight_evidence(con, pid, booking, C, now, *, inspect_file=True):
    """A heartbeat can distinguish live from interrupted. It cannot clear a start."""
    key = booking["requested_at"]
    sess = C["SESSIONS"].get(pid) or {}
    remote = sess.get("remote") or {}
    matching = bool(remote and remote.get("requested_at") == key)
    status = (sess.get("remote_status") or {}) if matching else {}
    seen = sess.get("remote_seen") if matching else None
    live = timestamp(seen) and seen <= now + 120 and now - seen <= C["REMOTE_TIMEOUT"]
    recorder = sess.get("recorder")
    same_record = bool(recorder and (getattr(recorder, "booking", {}) or {}).get("requested_at") == key)
    cp = None
    state, reason = "booked", "No flight activity or pending PIREP found."
    try:
        cp = acars_checkpoints.load(con, pid, key)
        record = cp.get("record") if cp else {}
        if cp and (not isinstance(cp, dict) or cp.get("requested_at") != key
                   or not isinstance(record, dict) or not record
                   or not timestamp(cp.get("saved_at")) or cp["saved_at"] > now + 120):
            raise ValueError("Invalid checkpoint")
        if cp and (not seen or cp["saved_at"] > seen):
            seen = cp["saved_at"]
    except (AttributeError, ValueError, TypeError):
        record = {}
        state, reason = "deferred", "The saved ACARS checkpoint needs review."
    start = booking.get("release_start")
    if isinstance(start, dict) and start.get("requested_at") == key and timestamp(start.get("at")):
        seen = max(seen or 0, start["at"])
    phase = status.get("phase") or (getattr(recorder, "phase", None) if same_record else None)
    phase = phase or (cp.get("phase") if isinstance(cp, dict) else None)
    saved_state = inspect_file and C["flight_state_path"](pid, create=False).exists()
    draft = bool(recorder and getattr(recorder, "complete", False))
    if (con.execute("SELECT 1 FROM pireps WHERE pilot_id=? AND booking_key=?", (pid, str(key))).fetchone()
            or pending_manual_report(con, pid, booking)):
        state, reason = "pirep", "A PIREP or settlement is linked to this booking."
    elif status.get("complete") or record.get("complete") or (draft and (same_record or saved_state)):
        state, reason = "pirep", "ACARS has a flight record awaiting PIREP submission."
    elif state != "deferred":
        started = (releases.started(booking) or booking.get("soc_started_at") or booking.get("ops01_recovery")
                   or any((booking.get("ops_sent") or {}).get(event) for event in ("off", "in", "discord_departure"))
                   or any((booking.get("ops_issued") or {}).get(event) for event in ("off", "in")))
        clock = record.get("oooi")
        record_phase = record.get("phase")
        moved = movement(record)
        if started or moved or same_record or saved_state:
            if live and phase in (None, "PREFLIGHT") and not moved:
                state, reason = "preflight", "ACARS has accepted tracking and is active in preflight."
            elif live:
                state, reason = "active", "Flight activity is confirmed by PAC ACARS."
            else:
                state, reason = "recovery", "A started flight or saved flight record requires recovery or staff review."
        elif booking.get("release_start") or (remote and not matching):
            state, reason = "deferred", "ACARS booking identity or start evidence is inconsistent."
        elif matching and live:
            state, reason = "preflight", "Recent ACARS activity is associated with this booking."
        elif matching:
            state, reason = "deferred", "ACARS recorded a session without a matching durable start."
        elif cp:
            last = record.get("last")
            telemetry = last.get("__telemetry__") if isinstance(last, dict) else None
            idle = (record_phase == "PREFLIGHT" and cp.get("phase") == "PREFLIGHT"
                    and isinstance(clock, dict) and all(k in clock and clock[k] is None for k in ("out", "off", "on", "in"))
                    and (last is None or (isinstance(telemetry, dict) and telemetry.get("on_ground") is True
                                         and type(telemetry.get("gs")) in (float, int) and 0 <= telemetry["gs"] <= 1)))
            if not idle:
                state, reason = "deferred", "ACARS checkpoint cannot be confirmed as an unflown preflight draft."
            elif now - cp["saved_at"] < PREFLIGHT_FRESH:
                state, reason = "preflight", "A recent never-started ACARS draft is active in preflight."
            else:
                reason = "The never-started ACARS draft is stale."
    return dict(state=state, reason=reason, phase=phase, last_activity=seen, live=bool(live),
                checkpoint={k: cp.get(k) for k in ("phase", "saved_at", "source")} if isinstance(cp, dict) else None,
                accepted_start=bool(releases.started(booking)), pending_pirep=state == "pirep",
                saved_state=bool(saved_state), draft=draft, remote=matching, remote_seen=seen)


def manual_release_allowed(booking, evidence):
    # A pilot's explicit abort closes tracking. Staff may then release the
    # reservation manually; the worker continues to treat the record as protected.
    return evidence["state"] == "booked" or (
        evidence["state"] == "recovery" and booking.get("ops01_recovery") == "aborted"
        and not any(evidence[key] for key in ("live", "accepted_start", "checkpoint", "saved_state", "remote")))


def rotation_problem(con, rotation, pid, booking):
    if not rotation:
        return bool(booking.get("rotation_aboard"))
    key = cargo_network.booking_cargo_key(booking, pid)
    return not con.execute("""SELECT 1 FROM soc_rotation_execution e
        JOIN soc_rotation_instance i ON i.id=e.instance JOIN airframes a ON a.asset_id=i.asset
        WHERE e.instance=? AND e.sector=? AND e.booking=? AND e.status='booked' AND e.report IS NULL
          AND i.status='active' AND a.reg=? AND (e.sector>0 OR NOT EXISTS (
              SELECT 1 FROM soc_rotation_execution prev WHERE prev.instance=e.instance AND prev.report IS NOT NULL))
        """, (rotation["id"], rotation["index"], key, booking.get("airframe"))).fetchone()


def evaluate(con, row, config, C, now, *, transition=False):
    try:
        booking = json.loads(row["data"])
        if not isinstance(booking, dict):
            raise ValueError("Invalid booking document")
        pid, key = row["pilot_id"], row["requested_at"]
        mission = booking.get("mission") or {}
        at = booked_at(row, booking)
        deadline = effective_deadline(row, config, C, booking)
        verdict = dict(state="deferred", reason="The original booking time or identity needs staff review.")
        if pid.startswith(("OTTO", "SYSTEM")) or booking.get("otto") or mission.get("otto"):
            verdict.update(state="excluded", reason="This reservation is controlled by automation.")
        elif at and row["known_pilot"] and deadline:
            verdict = flight_evidence(con, pid, booking, C, now)
            if verdict["state"] == "booked":
                if mission.get("contract") or mission.get("acmi") or booking.get("acmi"):
                    verdict.update(state="deferred", reason="Contract aircraft require the ACMI release workflow.")
                elif rotation_problem(con, mission.get("soc_rotation"), pid, booking):
                    verdict.update(state="deferred", reason="The rotation allocation requires review.")
                elif cargo_reason := cargo_network.expiration_problem(con, booking, pid):
                    verdict.update(state="deferred", reason=cargo_reason)
                else:
                    frame = con.execute("SELECT asset_id,location,status FROM airframes WHERE reg=?", (booking.get("airframe"),)).fetchone()
                    origin = (mission.get("origin") or {}).get("icao")
                    if booking.get("airframe") and (not frame or not origin or origin != frame["location"]
                            or booking.get("asset_id") not in (None, frame["asset_id"])
                            or con.execute("""SELECT 1 FROM bookings WHERE pilot_id<>? AND json_valid(data)
                                            AND json_extract(data,'$.airframe')=? LIMIT 1""", (pid, booking["airframe"])).fetchone()
                            or con.execute(f"""SELECT 1 FROM otto_flights WHERE asset_id=? AND {C["va"].OTTO_ACTIVE}""",
                                           (frame["asset_id"],)).fetchone()):
                        verdict.update(state="deferred", reason="Aircraft reservation, location or custody needs reconciliation.")
                    elif not booking.get("airframe") and not mission.get("training"):
                        verdict.update(state="deferred", reason="No authoritative aircraft reservation was found.")
                    elif deadline <= now:
                        verdict.update(state="eligible", reason="Booking deadline passed with no protected activity.")
                    elif deadline <= now + config["reminder_hours"] * HOUR:
                        verdict["state"] = "soon"
        grace = transition and verdict["state"] == "eligible"
        return {**verdict, "pilot_id": pid, "pilot": row["name"] or pid, "booking_key": key,
                "booked_at": at, "deadline": deadline,
                "base_deadline": row["expiry_at"] or initial_deadline(row, booking, config, C), "extended": row["expiry_extension"] is not None,
                "transition_deadline": now + config["grace_hours"] * HOUR if grace else None,
                "flight": booking.get("flight_number"), "aircraft": booking.get("aircraft"),
                "airframe": booking.get("airframe"), "dep": (mission.get("origin") or {}).get("icao"),
                "arr": (mission.get("destination") or {}).get("icao")}
    except (AttributeError, TypeError, ValueError, KeyError):
        return dict(pilot_id=row["pilot_id"], pilot=row["name"] or row["pilot_id"],
                    booking_key=row["requested_at"], state="deferred", reason="Booking data needs reconciliation.",
                    booked_at=None, deadline=None, extended=False, transition_deadline=None)


def utc(at):
    return datetime.fromtimestamp(at, timezone.utc).strftime("%d %b %Y %H:%M UTC")


def notice(con, config, verdict, kind, now, *, reason=None):
    name = f"{verdict.get('flight') or 'your flight'}, {verdict.get('dep') or '?'}–{verdict.get('arr') or '?'}"
    if verdict.get("airframe"):
        name += f", using {verdict['airframe']}"
    copy = {
        "reminder": ("Booking expiration reminder", "Your booking for {name} can expire at {deadline} if the flight has not started. Active and recoverable flights are protected."),
        "final": ("Final booking expiration warning", "Your booking for {name} can expire at {deadline} if the flight has not started. Active and recoverable flights are protected."),
        "grace": ("Booking expiration policy begins", "Your booking for {name} has a transition grace period through {deadline}. Active and recoverable flights are protected."),
        "expired": ("Booking automatically released", "Your booking for {name} expired before the flight started. Its aircraft and unflown cargo reservations were released. You can book another available flight."),
        "extended": ("Booking extended by staff", "Your booking for {name} was extended through {deadline}."),
        "manual": ("Booking released by staff", "Staff released your booking for {name}."),
    }
    subject, body = copy[kind]
    body = body.format(name=name, deadline=utc(verdict["deadline"]) if verdict.get("deadline") else "")
    if reason:
        body += f" Staff reason: {reason}"
    body += " Open My bids for your current booking."
    sent = False
    if config["notifications"]:
        con.execute("INSERT INTO messages(sender,recipient,subject,body,time) VALUES(?,?,?,?,?)",
                    (SYSTEM, verdict["pilot_id"], subject, body, now))
        sent = True
    if config["discord"] and not site_mode.staging():
        linked = con.execute("SELECT discord_id FROM pilots WHERE id=?", (verdict["pilot_id"],)).fetchone()
        if linked and linked["discord_id"]:
            con.execute("INSERT INTO bot_events(time,kind,data) VALUES(?,?,?)",
                        (now, "booking_expiry_dm", json.dumps(dict(pilot_id=verdict["pilot_id"], subject=subject, text=body))))
            sent = True
    return int(sent)


def audit(con, action, actor, verdict, reason, now, **detail):
    con.execute("""INSERT INTO flight_interventions(at,actor,pilot_id,flight,action,reason,detail)
                   VALUES(?,?,?,?,?,?,?)""",
                (now, actor, verdict["pilot_id"], verdict.get("flight"), action, reason,
                 json.dumps({k: verdict.get(k) for k in ("booking_key", "airframe", "aircraft", "booked_at", "deadline",
                             "state", "phase", "last_activity", "reason")} | detail)))


def run(C, *, clock=time.time):
    start = time.monotonic()
    now = clock()
    counts = Counter()
    failures = []
    with closing(C["db"]()) as con:
        config, _ = policy(con)
        if not config["enabled"]:
            return worker_health.IDLE
        rows = con.execute("""SELECT e.pilot_id,b.requested_at FROM booking_expiry e
                              JOIN bookings b ON b.pilot_id=e.pilot_id WHERE e.expiry_next<=?
                              ORDER BY e.expiry_next,e.pilot_id LIMIT ?""", (now, BATCH)).fetchall()
    for candidate in rows:
        pid, key = candidate
        try:
            with closing(C["db"]()) as con, con:
                con.execute("PRAGMA busy_timeout=500")
                con.execute("BEGIN IMMEDIATE")
                config, _ = policy(con)
                if not config["enabled"]:
                    break
                row = con.execute(SELECT + " WHERE b.pilot_id=? AND b.requested_at=? AND e.expiry_next<=?",
                                  (pid, key, now)).fetchone()
                if not row:
                    continue
                counts["evaluated"] += 1
                verdict = evaluate(con, row, config, C, clock())
                outcome = verdict["state"]
                if outcome == "eligible":
                    booking = C["BookingSnapshot"](row)
                    con.execute("SAVEPOINT human_expiration")
                    try:
                        summary = C["remove_booking"](con, pid, booking, canceled=True, actor=SYSTEM,
                                                      human_expiration=True)
                    except C["BookingConflict"] as exc:
                        con.execute("ROLLBACK TO human_expiration")
                        verdict.update(state="deferred", reason=str(exc))
                        outcome = "deferred"
                    finally:
                        con.execute("RELEASE human_expiration")
                    if outcome == "eligible":
                        audit(con, "automatically_expired", SYSTEM, verdict, verdict["reason"], now,
                              resources=summary, reconciliation=[])
                        counts["notifications"] += notice(con, config, verdict, "expired", now)
                        counts["expired"] += 1
                if outcome == "eligible":
                    continue
                previous = int(row["expiry_notices"] or 0)
                deadline = verdict["deadline"]
                next_at = now + RECHECK if outcome != "excluded" and deadline else None
                if outcome == "preflight" and not verdict.get("accepted_start"):
                    next_at = max(now + config["interval_minutes"] * 60,
                                  (verdict.get("last_activity") or now) + PREFLIGHT_FRESH)
                if outcome in ("booked", "soon"):
                    final_at = deadline - config["final_hours"] * HOUR
                    if final_at <= now:
                        if not previous & 2:
                            counts["notifications"] += notice(con, config, verdict, "final", now)
                            previous |= 3
                        next_at = deadline
                    elif outcome == "soon":
                        if not previous & 1:
                            counts["notifications"] += notice(con, config, verdict, "reminder", now)
                            previous |= 1
                        next_at = final_at
                    else:
                        next_at = first_check(deadline, config)
                elif outcome == "deferred":
                    counts["deferred"] += 1
                elif outcome != "excluded":
                    counts["protected"] += 1
                con.execute("""UPDATE booking_expiry SET expiry_next=?,expiry_notices=?,deferred_at=?,deferral=?
                               WHERE pilot_id=?""", (next_at, previous, now if outcome == "deferred" else None,
                               verdict["reason"] if outcome == "deferred" else None, pid))
        except Exception as exc:
            C["app"].logger.exception("Human booking expiration failed for %s", pid)
            failures.append(dict(pilot_id=pid, error=type(exc).__name__))
            # Keep malformed/unavailable bookings from repeatedly occupying the front of the queue.
            try:
                with closing(C["db"]()) as con, con:
                    con.execute("UPDATE booking_expiry SET expiry_next=? WHERE pilot_id=? AND expiry_next<=? "
                                "AND EXISTS (SELECT 1 FROM bookings WHERE pilot_id=? AND requested_at=?)",
                                (now + RECHECK, pid, now, pid, key))
            except Exception:
                C["app"].logger.exception("Human booking expiration retry could not be scheduled")
    with closing(C["db"]()) as con, con:
        con.execute("""INSERT INTO booking_expiry_run VALUES (1,?,?,?,?,?)
                       ON CONFLICT(id) DO UPDATE SET evaluated_at=excluded.evaluated_at,
                         last_success=COALESCE(excluded.last_success,booking_expiry_run.last_success),
                         duration_ms=excluded.duration_ms,counts=excluded.counts,failures=excluded.failures
                       WHERE excluded.evaluated_at>=booking_expiry_run.evaluated_at""",
                    (now, None if failures else now, (time.monotonic()-start)*1000,
                     json.dumps(counts), json.dumps(failures[-10:])))
    return worker_health.Outcome("retry", f"{len(failures)} booking evaluations failed.") if failures else None


def health(con):
    config, _ = policy(con)
    row = con.execute("SELECT * FROM booking_expiry_run WHERE id=1").fetchone()
    worker = worker_health.snapshot("maintenance")["tasks"].get(TASK, {})
    return dict(enabled=config["enabled"], validity_hours=config["validity_hours"],
                interval_minutes=config["interval_minutes"], next_at=worker.get("next_at"),
                state=worker.get("state", "unavailable") if config["enabled"] else "disabled",
                last_evaluation=row["evaluated_at"] if row else None, last_success=row["last_success"] if row else None,
                duration_ms=row["duration_ms"] if row else None, counts=json.loads(row["counts"]) if row else {},
                failures=json.loads(row["failures"]) if row else [], last_error=worker.get("last_error"))


def workspace(con, C, now):
    config, _ = policy(con)
    flights = [evaluate(con, row, config, C, now) for row in con.execute(SELECT)]
    flights = [flight for flight in flights if flight["state"] != "excluded"]
    order = dict(deferred=0, recovery=0, eligible=1, soon=1, booked=2, preflight=3, active=3, pirep=3)
    flights.sort(key=lambda f: (order[f["state"]], f["deadline"] or float("inf"), f["pilot_id"]))
    start_of_day = int(now) // 86400 * 86400
    counts = dict(active=len(flights), soon=sum(f["state"] in ("eligible", "soon") and
                  (f["deadline"] or 0) <= now + 24 * HOUR for f in flights) if config["enabled"] else 0,
                  protected=sum(f["state"] in ("preflight", "active", "recovery", "pirep") for f in flights),
                  review=sum(f["state"] in ("recovery", "deferred") for f in flights),
                  expired=con.execute("""SELECT COUNT(*) FROM flight_interventions WHERE action='automatically_expired'
                                         AND at>=?""", (start_of_day,)).fetchone()[0])
    return flights, counts


def details(con, row, config, C, now):
    value = evaluate(con, row, config, C, now)
    if value["state"] == "excluded":
        return None
    aircraft = con.execute("SELECT location,status FROM airframes WHERE reg=?", (value.get("airframe"),)).fetchone()
    key = cargo_network.booking_cargo_key({"requested_at": row["requested_at"]}, row["pilot_id"])
    cargo = cargo_network.booking_release_rows(con, key)
    extensions = [dict(r) for r in con.execute("""SELECT at,actor,reason,detail FROM flight_interventions
                   WHERE pilot_id=? AND action='booking_extended' AND json_valid(detail)
                   AND json_extract(detail,'$.booking_key')=? ORDER BY at DESC""",
                   (row["pilot_id"], row["requested_at"]))]
    for extension in extensions:
        extension.update(json.loads(extension.pop("detail")))
    try:
        booking = C["BookingSnapshot"](row)
        evidence = flight_evidence(con, row["pilot_id"], booking, C, now)
        may_release = manual_release_allowed(booking, evidence)
    except (AttributeError, KeyError, TypeError, ValueError):
        evidence, may_release = {}, False
    return {**value, "live": evidence.get("live"), "may_release": may_release, "deferred_at": row["deferred_at"],
            "last_deferral": row["deferral"], "location": aircraft["location"] if aircraft else None, "cargo_awbs": len(cargo),
            "cargo_pieces": sum(r["pieces"] or 0 for r in cargo),
            "cargo_lbs": sum(r["gross_weight_lbs"] or 0 for r in cargo), "extensions": extensions}


def authorized_mutation(con, app, *, policy_admin=False):
    pilot = auth.session_pilot(con)
    if not pilot or not auth.same_origin_browser_request(app):
        return None
    if session.get("hoppie_csrf_scope") != request.headers.get("X-Booking-Expiration-Confirmation"):
        return None
    if not session.get("hoppie_csrf_scope"):
        return None
    return pilot if (auth.scheduling_administrator(con, pilot) if policy_admin else pilot["staff"]) else None


def activation_preview(con, config, C, now, revision, transition):
    flights = [evaluate(con, row, config, C, now, transition=transition)
               for row in con.execute(SELECT + " ORDER BY b.pilot_id")]
    # Require staff to preview again when the affected reservations or grace set changes.
    basis = [(f["pilot_id"], f["booking_key"], f["deadline"], bool(f["transition_deadline"])) for f in flights]
    token = sha256(json.dumps((revision, config, basis), sort_keys=True).encode()).hexdigest()
    return flights, token


def pilot_status(C, pid):
    with closing(C["db"]()) as con, con:
        con.execute("BEGIN")
        config, _ = policy(con)
        row = con.execute(SELECT + " WHERE b.pilot_id=?", (pid,)).fetchone()
        now = time.time()
        view = evaluate(con, row, config, C, now) if row else None
    fields = ("booking_key", "booked_at", "deadline", "state", "extended")
    return dict(enabled=config["enabled"], validity_hours=config["validity_hours"],
                reminder_hours=config["reminder_hours"], final_hours=config["final_hours"], server_time=now,
                booking={k: view[k] for k in fields} if view else None)


def register(app, C):
    @app.get("/api/booking/lifecycle")
    def own_booking_lifecycle():
        return jsonify(pilot_status(C, auth.current_id())), 200, {"Cache-Control": "private, no-store"}

    @app.route("/api/staff/booking-expiration", methods=["GET", "POST"])
    def staff_booking_expiration():
        with closing(C["db"]()) as con, con:
            changing = request.method == "POST"
            body = (request.get_json(silent=True) or {}) if changing else {}
            if not isinstance(body, dict):
                return jsonify(error="Choose valid policy settings."), 400
            con.execute("BEGIN IMMEDIATE" if changing and body.get("action") != "preview" else "BEGIN")
            pilot = auth.session_pilot(con)
            if not pilot or not auth.same_origin_browser_request(app) or not auth.scheduling_administrator(con, pilot):
                return jsonify(error="CEO or Site Administrator access is required."), 403
            before, revision = policy(con)
            if not changing:
                return jsonify(config=before, revision=revision, confirmation=auth.ensure_website_csrf_scope(),
                               health=health(con))
            if not authorized_mutation(con, app, policy_admin=True):
                return jsonify(error="Reload the policy and confirm the change."), 403
            if body.get("revision") != revision:
                return jsonify(error="The policy changed. Reload and review its current settings."), 409
            try:
                config = validate(before, body.get("config", {}))
            except ValueError as exc:
                return jsonify(error=str(exc)), 400
            now = time.time()
            activating = config["enabled"] and not before["enabled"]
            command = body.get("action")
            if command == "preview" or activating:
                flights, token = activation_preview(con, config, C, now, revision, activating)
                if command == "preview":
                    return jsonify(flights=flights, token=token, counts=dict(Counter(f["state"] for f in flights)))
                if body.get("confirm") is not True or token != body.get("preview"):
                    return jsonify(error="Preview this activation and confirm it again. Affected bookings or settings may have changed."), 409
            if command != "save":
                return jsonify(error="Choose preview or save."), 400
            if config != before:
                con.execute("""INSERT INTO booking_expiry_policy VALUES(1,?,?)
                            ON CONFLICT(id) DO UPDATE SET config=excluded.config, revision=excluded.revision""",
                            (json.dumps(config), revision + 1))
                staff_roles.audit(con, pilot["id"], "booking_expiration_policy",
                                       "human_booking_expiration", before, config)
                if activating:
                    for f in flights:
                        if f["state"] == "excluded" or not f["deadline"]:
                            continue
                        grace = f["transition_deadline"]
                        if grace:
                            notice(con, config, {**f, "deadline": grace}, "grace", now)
                        con.execute("""INSERT INTO booking_expiry(pilot_id,expiry_at,expiry_next,expiry_grace,expiry_notices)
                                       VALUES(?,?,?,?,?) ON CONFLICT(pilot_id) DO UPDATE SET
                                       expiry_at=COALESCE(booking_expiry.expiry_at,excluded.expiry_at),
                                       expiry_grace=COALESCE(excluded.expiry_grace,booking_expiry.expiry_grace),
                                       expiry_next=excluded.expiry_next, expiry_notices=COALESCE(excluded.expiry_notices,
                                         booking_expiry.expiry_notices)""",
                                    (f["pilot_id"], f["base_deadline"], first_check(grace or f["deadline"], config), grace,
                                     grace_notice_flags(config) if grace else None))
                elif config["enabled"] and any(config[k] != before[k] for k in ("reminder_hours", "final_hours")):
                    con.execute("""UPDATE booking_expiry SET expiry_next=MAX(expiry_at,COALESCE(expiry_extension,0),
                                   COALESCE(expiry_grace,0))-? WHERE expiry_next IS NOT NULL""",
                                (config["reminder_hours"] * HOUR,))
            return jsonify(ok=True, config=config, revision=revision + int(config != before))

    @app.get("/api/staff/flight-ops/<pid>/booking")
    def staff_booking_details(pid):
        with closing(C["db"]()) as con, con:
            con.execute("BEGIN")
            row = con.execute(SELECT + " WHERE b.pilot_id=?", (pid.upper(),)).fetchone()
            value = details(con, row, policy(con)[0], C, time.time()) if row else None
        return jsonify(value) if value else (jsonify(error="Booking unavailable."), 404)

    @app.post("/api/staff/flight-ops/<pid>/extend")
    def staff_booking_extend(pid):
        pid = pid.upper()
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            return jsonify(error="Enter a valid extension."), 400
        reason = str(body.get("reason") or "").strip()
        with closing(C["db"]()) as con, con:
            con.execute("BEGIN IMMEDIATE")
            pilot = authorized_mutation(con, app)
            config, _ = policy(con)
            if not pilot or not config["extensions"]:
                return jsonify(error="Booking extensions require an authorized administrator and an enabled extension policy."), 403
            row = con.execute(SELECT + " WHERE b.pilot_id=? AND b.requested_at=?", (pid, body.get("booking_key"))).fetchone()
            if not row:
                return jsonify(error="This booking is no longer held. Refresh the desk."), 409
            now = time.time()
            f = evaluate(con, row, config, C, now)
            previous = f["deadline"]
            if not previous or previous != body.get("previous_deadline") or f["state"] == "excluded":
                return jsonify(error="The booking deadline changed or needs review. Refresh the desk."), 409
            hours = body.get("hours")
            revised = max(previous, now) + hours * HOUR if type(hours) is int and hours in (12, 24, 48) else body.get("deadline")
            if not 10 <= len(reason) <= 500 or not timestamp(revised) or not max(previous, now) < revised <= max(previous, now) + 30*86400:
                return jsonify(error="Give a reason of 10–500 characters and a later UTC deadline within 30 days."), 400
            if body.get("confirm") is not True:
                return jsonify(deadline=revised, previous_deadline=previous, reason=reason)
            # Confirm the exact UTC deadline shown by the preview.
            if revised != body.get("deadline"):
                return jsonify(error="Confirm the revised UTC deadline from the extension preview."), 409
            con.execute("""INSERT INTO booking_expiry(pilot_id,expiry_at,expiry_extension,expiry_next)
                           VALUES(?,?,?,?) ON CONFLICT(pilot_id) DO UPDATE SET
                           expiry_at=COALESCE(booking_expiry.expiry_at,excluded.expiry_at),
                           expiry_extension=excluded.expiry_extension,expiry_next=excluded.expiry_next,expiry_notices=NULL""",
                        (pid, f["base_deadline"], revised, first_check(revised, config)))
            f["deadline"] = revised
            audit(con, "booking_extended", pilot["id"], f, reason, now, previous_deadline=previous)
            notice(con, config, f, "extended", now, reason=reason)
        return jsonify(ok=True, deadline=revised)
