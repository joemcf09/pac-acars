"""Deterministic station assessment using completed movement evidence."""
from contextlib import closing
from datetime import date, timedelta
import json
import threading
import time

import enterprise_expenses as expenses
import worker_health
from finance_periods import shift_month

WIDEBODY = ("A306", "A306F", "B742F", "A332F", "B744F", "B748F", "B762F", "B763F", "B77LF", "B777F", "B77F", "MD11F")
OBSERVATION_DAYS = 90


def migrate(con):
    con.execute("""CREATE TABLE IF NOT EXISTS enterprise_activity (
        day VARCHAR(10) NOT NULL, airport VARCHAR(4) NOT NULL, source VARCHAR(8) NOT NULL,
        aircraft VARCHAR(12) NOT NULL, direction VARCHAR(3) NOT NULL, movements INTEGER NOT NULL,
        PRIMARY KEY(day,airport,source,aircraft,direction))""")
    con.execute("""CREATE TABLE IF NOT EXISTS enterprise_cargo_activity (
        day VARCHAR(10) NOT NULL, airport VARCHAR(4) NOT NULL,
        custody_arrivals INTEGER NOT NULL, through_shipments INTEGER NOT NULL,
        retained_uld_arrivals INTEGER NOT NULL, PRIMARY KEY(day,airport))""")
    con.execute("""CREATE TABLE IF NOT EXISTS enterprise_observed_days (
        day VARCHAR(10) PRIMARY KEY)""")
    con.execute("""CREATE TABLE IF NOT EXISTS enterprise_director_policies (
        center VARCHAR(32) NOT NULL, revision INTEGER NOT NULL, data TEXT NOT NULL,
        actor TEXT NOT NULL, changed_at REAL NOT NULL, PRIMARY KEY(center,revision))""")
    con.execute("""CREATE TABLE IF NOT EXISTS enterprise_decisions (
        id VARCHAR(32) PRIMARY KEY, contract VARCHAR(32) NOT NULL, center VARCHAR(32) NOT NULL,
        assessed REAL NOT NULL, fingerprint TEXT NOT NULL, status VARCHAR(24) NOT NULL,
        data TEXT NOT NULL, actor TEXT, resolved REAL)""")
    con.execute("""CREATE INDEX IF NOT EXISTS idx_enterprise_decisions_contract
        ON enterprise_decisions(contract,assessed)""")
    con.execute("""CREATE TABLE IF NOT EXISTS enterprise_assessments (
        utc_day VARCHAR(10) PRIMARY KEY, performed_at REAL NOT NULL, decisions INTEGER NOT NULL)""")
    con.execute("""CREATE TABLE IF NOT EXISTS enterprise_worker_retries (
        requested REAL PRIMARY KEY, actor TEXT NOT NULL, reason TEXT NOT NULL, attempted REAL)""")


SOURCES = (
    ("human", "pireps", "filed_at", "demo=0 AND review_status='Accepted' AND status IN ('Delivered','Delivered late')"),
    ("otto", "otto_flights", "completed_at", "status='Completed'"),
    ("system", "system_flights", "completed_at", "status='Completed'"),
)


def movements(con, start, end):
    """One pass over each date-indexed source. Human counts are dated by filing."""
    for source, table, ts, scope in SOURCES:
        for dep, arr, aircraft, count in con.execute(f"""SELECT dep,arr,aircraft,COUNT(*)
            FROM {table} WHERE {ts}>=? AND {ts}<? AND {scope} GROUP BY dep,arr,aircraft""",
            (expenses.stamp(start), expenses.stamp(end))):
            if dep:
                yield dep, source, aircraft or "", "dep", count
            if arr:
                yield arr, source, aircraft or "", "arr", count


def cargo_custody(con, start, end):
    """Count retained operational custody events. Do not infer physical handled weight."""
    return list(con.execute("""WITH arrivals AS (
        SELECT to_station airport,
            CASE WHEN json_valid(details) THEN json_extract(details,'$.retained_aboard') END through,
            CASE WHEN json_valid(details) THEN json_array_length(details,'$.commercial_uld.units') END retained_units
        FROM cargo_movements
        WHERE event_time>=? AND event_time<? AND event_type='FLIGHT_ARRIVAL'
          AND from_station<>to_station AND to_station IS NOT NULL
          AND status IN ('AT_STATION','AWAITING_PARTNER','DELIVERED','DELIVERED_LATE'))
        SELECT airport, SUM(CASE WHEN through=1 THEN 0 ELSE 1 END),
            SUM(CASE WHEN through=1 THEN 1 ELSE 0 END),
            COALESCE(SUM(CASE WHEN COALESCE(through,0)=0 THEN retained_units END),0)
        FROM arrivals GROUP BY airport""", (expenses.stamp(start), expenses.stamp(end))))


def observations(con, today):
    start = today - timedelta(days=OBSERVATION_DAYS)
    seen = {date.fromisoformat(r[0]) for r in con.execute(
        "SELECT day FROM enterprise_observed_days WHERE day>=?", (start.isoformat(),))}
    # Re-read yesterday and the latest reviewed days without walking all history.
    recent = [today-timedelta(days=i) for i in range(1, 4)]
    missing = [start+timedelta(days=i) for i in range(OBSERVATION_DAYS-3)
               if start+timedelta(days=i) not in seen][:4]
    intervals = [(value, value+timedelta(days=1)) for value in [*recent, *missing]]
    return [(start.isoformat(), list(movements(con, start, end)), cargo_custody(con, start, end))
            for start, end in intervals]


def store_observations(con, results, today):
    from collections import Counter
    for key, rows, cargo in results:
        counts = Counter()
        for airport, source, aircraft, direction, count in rows:
            counts[airport, source, aircraft, direction] += count
        con.execute("DELETE FROM enterprise_activity WHERE day=?", (key,))
        con.executemany("INSERT INTO enterprise_activity VALUES (?,?,?,?,?,?)",
                        ((key, *group, count) for group, count in counts.items()))
        con.execute("DELETE FROM enterprise_cargo_activity WHERE day=?", (key,))
        con.executemany("INSERT INTO enterprise_cargo_activity VALUES (?,?,?,?,?)",
                        ((key, *group) for group in cargo))
        if not con.execute("SELECT 1 FROM enterprise_observed_days WHERE day=?", (key,)).fetchone():
            con.execute("INSERT INTO enterprise_observed_days VALUES (?)", (key,))
    cutoff = (today-timedelta(days=100)).isoformat()
    con.execute("DELETE FROM enterprise_activity WHERE day<?", (cutoff,))
    con.execute("DELETE FROM enterprise_cargo_activity WHERE day<?", (cutoff,))
    con.execute("DELETE FROM enterprise_observed_days WHERE day<?", (cutoff,))


def director_policy(con, center):
    row = con.execute("""SELECT revision,data FROM enterprise_director_policies
        WHERE center=? ORDER BY revision DESC LIMIT 1""", (center,)).fetchone()
    return (row[0], json.loads(row[1])) if row else (0, None)


def save_policy(con, body, actor, now):
    center_id = body.get("center")
    expenses.center(con, center_id)
    revision, _ = director_policy(con, center_id)
    if body.get("revision", 0) != revision:
        raise expenses.Conflict("The director policy changed. Reload it first.")
    defaults = dict(minimum=0, maximum=10, step=1, productive_hours=130, narrow_minutes=120,
                    wide_minutes=240, minimum_movements=30, cooldown_days=45, hire_load_pct=85, reduction_load_pct=45,
                    actual_days=90, trend_days=30, trend_weight_pct=50, movements_per_loader_day=8,
                    ulds_per_forklift_day=30, contractor_hour_cents=0, overtime_multiplier_pct=150,
                    manual_override=False)
    limits = dict(minimum=500, maximum=500, step=25, productive_hours=300, narrow_minutes=1440,
                  wide_minutes=1440, minimum_movements=10000, cooldown_days=365, hire_load_pct=200, reduction_load_pct=100,
                  actual_days=90, trend_days=60, trend_weight_pct=100, movements_per_loader_day=60,
                  ulds_per_forklift_day=300, contractor_hour_cents=1_000_000, overtime_multiplier_pct=400)
    data = {k: expenses.integer(body.get(k, defaults[k]), k.replace("_", " "), cap)
            for k, cap in limits.items()}
    data["manual_override"] = expenses.flag(body.get("manual_override", False), "Manual override")
    if (data["minimum"] > data["maximum"] or any(not data[k] for k in limits if k not in ("minimum", "trend_weight_pct", "contractor_hour_cents"))
            or data["minimum_movements"] < 10 or data["cooldown_days"] < 30
            or data["reduction_load_pct"] >= data["hire_load_pct"]
            or data["actual_days"] < 30 or not 7 <= data["trend_days"] <= data["actual_days"]
            or data["overtime_multiplier_pct"] < 100):
        raise ValueError("Review policy limits, utilization thresholds, and the configured observation windows.")
    con.execute("INSERT INTO enterprise_director_policies VALUES (?,?,?,?,?)",
                (center_id, revision+1, expenses.canonical(data), actor, now))
    return dict(revision=revision+1, **data)


def workload(con, airport, today, policy):
    actual_days = policy.get("actual_days", OBSERVATION_DAYS)
    trend_days = policy.get("trend_days", 30)
    trend_weight = policy.get("trend_weight_pct", 50)
    beginning = today-timedelta(days=actual_days)
    recent = today-timedelta(days=trend_days)
    covered = con.execute("SELECT COUNT(*) FROM enterprise_observed_days WHERE day>=? AND day<?",
                          (beginning.isoformat(), today.isoformat())).fetchone()[0]
    movement_count = 0
    actual_minutes = trend_minutes = 0
    for aircraft, total, last in con.execute("""SELECT aircraft,SUM(movements),
        SUM(CASE WHEN day>=? THEN movements ELSE 0 END) FROM enterprise_activity
        WHERE day>=? AND day<? AND airport=? GROUP BY aircraft""",
        (recent.isoformat(), beginning.isoformat(), today.isoformat(), airport)):
        rate = policy["wide_minutes"] if aircraft in WIDEBODY else policy["narrow_minutes"]
        movement_count += total
        actual_minutes += total * rate
        trend_minutes += last * rate
    monthly = 30 * (actual_minutes * trend_days * (100-trend_weight) + trend_minutes * actual_days * trend_weight)
    divisor = actual_days * trend_days * 100 * 60 * policy["productive_hours"]
    fte = (monthly + divisor - 1) // divisor
    enough = covered == actual_days and movement_count >= policy["minimum_movements"]

    # The schedule is a forecast and is never represented as an attained movement.
    scheduled = con.execute("""SELECT COUNT(*) FROM soc_sector WHERE state='planned'
        AND dep>=? AND dep<? AND origin=?""",
        (expenses.stamp(today), expenses.stamp(today+timedelta(days=30)), airport)).fetchone()[0]
    cargo = station_cargo(con, airport, beginning)
    peaks = equipment_recommendation(con, airport, recent, policy)
    return dict(scheduled_departures_30=scheduled, cargo_custody=cargo, covered_days=covered,
                actual_days=actual_days, trend_days=trend_days, movements=movement_count,
                actual_minutes=actual_minutes, trend_minutes=trend_minutes, equipment=peaks,
                estimated_monthly_hours=(monthly*policy["productive_hours"] + divisor-1)//divisor,
                fte=min(policy["maximum"], max(policy["minimum"], fte)),
                confidence="moderate" if enough else "limited")


def equipment_recommendation(con, airport, start, policy):
    """Illustrative advisory quantities. Source counts measure days, not simultaneous turns."""
    aircraft = ",".join("?" for _ in WIDEBODY)
    peak_wide = con.execute(f"""SELECT MAX(wide) FROM (
        SELECT day,SUM(movements) wide FROM enterprise_activity
        WHERE day>=? AND airport=? AND aircraft IN ({aircraft}) GROUP BY day)""",
        (start.isoformat(), airport, *WIDEBODY)).fetchone()[0]
    peak_units = con.execute("""SELECT MAX(retained_uld_arrivals) FROM enterprise_cargo_activity
        WHERE day>=? AND airport=?""", (start.isoformat(), airport)).fetchone()[0]
    loader_rate = policy.get("movements_per_loader_day", 8)
    forklift_rate = policy.get("ulds_per_forklift_day", 30)
    return dict(peak_widebody_movements=peak_wide, peak_identified_uld_arrivals=peak_units,
                high_loaders=(peak_wide+loader_rate-1)//loader_rate if peak_wide else None,
                forklifts=(peak_units+forklift_rate-1)//forklift_rate if peak_units else None,
                confidence="limited")


def station_cargo(con, airport, beginning):
    row = con.execute("""SELECT SUM(custody_arrivals),SUM(through_shipments),SUM(retained_uld_arrivals)
        FROM enterprise_cargo_activity WHERE day>=? AND airport=?""", (beginning.isoformat(), airport)).fetchone()
    return dict(zip(("custody_arrivals", "retained_through_shipments", "identified_uld_arrivals"), row))


def assess(con, now):
    from uuid import uuid4
    today = expenses.utc_day(now)
    global_rev, global_policy = expenses.settings(con)
    if global_policy["mode"] in ("disabled", "observation") or global_policy["autonomy"] == "manual":
        return 0
    count = 0
    for contract in expenses.commitments(con):
        if (contract["service"] != "specialist_staff" or contract["basis"] != "annual_salary"
                or contract.get("workforce_group", "ramp") != "ramp" or not contract["next_day"]
                or contract["effective"] > today.isoformat()):
            continue
        center_rev, site = expenses.center(con, contract["center"])
        policy_rev, policy = director_policy(con, contract["center"])
        if (not policy or not site["active"] or site["model"] not in ("self_handled", "hybrid")
                or expenses.day(site["effective"]) > today):
            continue
        mode = global_policy["autonomy"] if site["autonomy"] == "inherit" else site["autonomy"]
        if mode == "manual":
            continue
        # Global mode caps local delegation.
        mode = expenses.AUTONOMY[min(expenses.AUTONOMY.index(mode),
                                     expenses.AUTONOMY.index(global_policy["autonomy"]))]
        evidence = workload(con, site["airport"], today, policy)
        proposed = min(contract["units"]+policy["step"],
                       max(contract["units"]-policy["step"], evidence["fte"]))
        productive = 60 * policy["productive_hours"] * max(1, contract["units"])
        hire_threshold = policy.get("hire_load_pct", 85)
        reduction_threshold = policy.get("reduction_load_pct", 45)
        actual_rate = evidence["actual_minutes"] * 30 * 100
        trend_rate = evidence["trend_minutes"] * 30 * 100
        if (proposed > contract["units"] > 0 and
                (actual_rate < productive * evidence["actual_days"] * hire_threshold
                 or trend_rate < productive * evidence["trend_days"] * hire_threshold)):
            proposed = contract["units"]
        if (proposed < contract["units"] and
                (actual_rate >= productive * evidence["actual_days"] * reduction_threshold
                 or trend_rate >= productive * evidence["trend_days"] * reduction_threshold)):
            proposed = contract["units"]
        if proposed == contract["units"] and evidence["confidence"] != "limited":
            continue
        effective = max(shift_month(today.replace(day=1), 1), date.fromisoformat(contract["effective"]))
        last = con.execute("""SELECT MAX(resolved) FROM enterprise_decisions
            WHERE contract=? AND status='implemented'""", (contract["id"],)).fetchone()[0]
        reason = ""
        if policy["manual_override"]:
            reason = "Manual override"
        elif evidence["confidence"] == "limited":
            reason = "Insufficient retained movement evidence"
        elif last and expenses.utc_day(last)+timedelta(days=policy["cooldown_days"]) > today:
            reason = "Workforce adjustment cooldown"
        elif contract["end"] and effective.isoformat() >= contract["end"]:
            reason = "Commitment ends before the proposed adjustment"
        elif proposed < contract["units"] and mode == "managed":
            mode = "assisted"  # Movement-only evidence cannot authorize an unattended reduction.
        surge_hours = max(0, evidence["estimated_monthly_hours"] - contract["units"]*policy["productive_hours"])
        contractor_rate = policy.get("contractor_hour_cents", 0)
        # Derive an overtime estimate from a single FTE's monthly fully burdened cost.
        monthly_personnel = expenses.amount({**contract, "units": 1})
        overtime_hours_cost = (monthly_personnel*surge_hours*policy.get("overtime_multiplier_pct", 150) +
                               50*policy["productive_hours"]) // (100*policy["productive_hours"])
        data = dict(evidence=evidence, mode=mode, surge_hours=surge_hours,
                    contractor_estimate_cents=surge_hours*contractor_rate if contractor_rate else None,
                    overtime_estimate_cents=overtime_hours_cost, previous=contract["units"], proposed=proposed,
                    effective=effective.isoformat(), center_revision=center_rev, policy_revision=policy_rev,
                    global_revision=global_rev, contract_revision=contract["revision"], reason=reason)
        fingerprint = expenses.canonical([mode, reason, proposed, contract["units"], center_rev, policy_rev,
                                          global_rev, contract["revision"]])
        last = con.execute("""SELECT fingerprint FROM enterprise_decisions WHERE contract=?
            ORDER BY assessed DESC,id DESC LIMIT 1""", (contract["id"],)).fetchone()
        if last and last[0] == fingerprint:
            continue
        key = uuid4().hex
        con.execute("""UPDATE enterprise_decisions SET status='superseded',resolved=?
            WHERE contract=? AND status='proposed'""", (now, contract["id"]))
        con.execute("INSERT INTO enterprise_decisions VALUES (?,?,?,?,?,?,?,?,?)",
                    (key, contract["id"], contract["center"], now, fingerprint,
                     "deferred" if reason else "proposed", expenses.canonical(data), None, None))
        count += 1
        if not reason and mode == "managed" and not global_policy["suspended"] and global_policy["effective"] and today >= date.fromisoformat(global_policy["effective"]):
            try:
                resolve(con, key, "approve", "FIN-04 Director", now, automatic=True)
            except ValueError as exc:
                data["reason"] = str(exc)
                con.execute("UPDATE enterprise_decisions SET status='deferred',data=? WHERE id=?",
                            (expenses.canonical(data), key))
    return count


def resolve(con, key, action, actor, now, *, automatic=False):
    row = con.execute("""SELECT contract,center,status,data FROM enterprise_decisions WHERE id=?""",
                      (key,)).fetchone()
    if not row or row[2] != "proposed":
        raise expenses.Conflict("This decision is no longer pending.")
    data = json.loads(row[3])
    if action == "reject":
        con.execute("UPDATE enterprise_decisions SET status='rejected',actor=?,resolved=? WHERE id=?",
                    (actor, now, key))
        return
    if action != "approve" or data["mode"] not in ("assisted", "managed"):
        raise ValueError("This decision requires an Assisted or Managed policy to implement.")
    actual = next(c for c in expenses.commitments(con) if c["id"] == row[0])
    global_rev, global_policy = expenses.settings(con)
    center_rev, site = expenses.center(con, row[1])
    policy_rev, _ = director_policy(con, row[1])
    if (actual["revision"], global_rev, center_rev, policy_rev) != (
        data["contract_revision"], data["global_revision"], data["center_revision"], data["policy_revision"]
    ) or expenses.day(data["effective"]) <= expenses.utc_day(now):
        raise expenses.Conflict("The decision is stale. Reassess the station.")
    effective = expenses.day(data["effective"])
    revised = {**actual, "units": data["proposed"], "effective": data["effective"]}
    increase = expenses.amount(revised) - actual["cents"]
    revised["end"] = actual["end"]
    data["monthly_increase_cents"] = increase
    con.execute("SAVEPOINT director_decision")
    try:
        expenses.save_contract(con, revised, actor, now, decision=key)
        month_start = effective.replace(day=1)
        year_start = effective.replace(month=1, day=1)
        months = expenses.forecast(con, month_start, (shift_month(month_start, 1)-month_start).days)
        years = expenses.forecast(con, year_start, (shift_month(year_start, 12)-year_start).days)
        data["budget_evaluation"] = dict(center_month=months.get(row[1], 0),
            enterprise_month=sum(months.values()), center_year=years.get(row[1], 0), enterprise_year=sum(years.values()))
        if (months.get(row[1], 0) > site["monthly_budget"] or sum(months.values()) > global_policy["monthly_budget"]
                or years.get(row[1], 0) > site["annual_budget"] or sum(years.values()) > global_policy["annual_budget"]):
            raise ValueError("Projected commitments exceed the center or enterprise budget.")
        for period, start in (("monthly", month_start), ("annual", year_start)):
            limits = {key: global_policy.get(f"{key}_{period}_budget") for key in expenses.LEDGER_LABELS}
            if any(value is not None for value in limits.values()):
                days = (shift_month(start, 1 if period == "monthly" else 12)-start).days
                projected = expenses.forecast(con, start, days, by_category=True)
                data["budget_evaluation"][f"category_{period}"] = projected
                if any(limit is not None and projected.get(key, 0) > limit for key, limit in limits.items()):
                    raise ValueError(f"Projected commitments exceed a {period} category budget.")
        committed = 0
        if automatic:
            for prior, in con.execute("""SELECT data FROM enterprise_decisions WHERE status='implemented'
                AND actor='FIN-04 Director' AND resolved>=?""", (expenses.stamp(shift_month(month_start, -1)),)):
                details = json.loads(prior)
                if details["effective"][:7] == data["effective"][:7]:
                    committed += max(0, details["monthly_increase_cents"])
            if committed+max(0, increase) > global_policy["authority"]:
                raise ValueError("Combined adjustments exceed delegated monthly authority.")
        data["delegated_prior_cents"] = committed
        con.execute("UPDATE enterprise_decisions SET status='implemented',actor=?,resolved=?,data=? WHERE id=?",
                    (actor, now, expenses.canonical(data), key))
    except Exception:
        con.execute("ROLLBACK TO director_decision")
        raise
    finally:
        con.execute("RELEASE director_decision")


def request_retry(con, reason, actor, now):
    if expenses.settings(con)[1]["mode"] == "disabled":
        raise ValueError("Select a rollout stage before requesting a worker retry.")
    if con.execute("SELECT 1 FROM enterprise_worker_retries WHERE attempted IS NULL LIMIT 1").fetchone():
        raise expenses.Conflict("The worker already has a pending retry.")
    con.execute("INSERT INTO enterprise_worker_retries VALUES (?,?,?,NULL)",
                (now, actor, expenses.label(reason, "Retry reason", 500)))


def tick(db, logger, now=None):
    now = time.time() if now is None else now
    today = expenses.utc_day(now)
    with closing(db()) as con:
        revision, policy = expenses.settings(con)
        interval = policy.get("poll_minutes", 15)*60
        if policy["mode"] == "disabled":
            return worker_health.IDLE, interval
        health = con.execute("SELECT last_ok FROM enterprise_health WHERE id=1").fetchone()
        last = expenses.utc_day(health[0]) if health and health[0] else None
        retry = con.execute("SELECT requested FROM enterprise_worker_retries WHERE attempted IS NULL LIMIT 1").fetchone()
        if last == today and not retry:
            # Allow bounded catch-up settlement even after today's observation.
            if policy["mode"] != "active" or policy["suspended"] or not expenses.due_contracts(con, today.isoformat(), policy["effective"], limit=1):
                return worker_health.IDLE, interval
        try:
            result = observations(con, today) if last != today or retry else []
            with con:
                con.execute("BEGIN IMMEDIATE")
                if expenses.settings(con)[0] != revision:
                    return worker_health.IDLE, interval
                if result:
                    store_observations(con, result, today)
                    last_assessed = con.execute("SELECT MAX(utc_day) FROM enterprise_assessments").fetchone()[0]
                    if policy["mode"] != "observation" and (retry or not last_assessed
                            or (today-date.fromisoformat(last_assessed)).days >= policy.get("assessment_days", 7)):
                        count = assess(con, now)
                        con.execute("""INSERT INTO enterprise_assessments VALUES (?,?,?)
                            ON CONFLICT(utc_day) DO UPDATE SET performed_at=excluded.performed_at,
                            decisions=enterprise_assessments.decisions+excluded.decisions""", (today.isoformat(), now, count))
                count = expenses.settle(con, now)
                if retry:
                    con.execute("UPDATE enterprise_worker_retries SET attempted=? WHERE requested=?", (now, retry[0]))
                con.execute("""INSERT INTO enterprise_health VALUES (1,?,?,NULL,?)
                    ON CONFLICT(id) DO UPDATE SET last_ok=excluded.last_ok,last_attempt=excluded.last_attempt,
                    error=NULL,processed=enterprise_health.processed+excluded.processed""", (now, now, count))
            return None, interval
        except Exception:
            logger.exception("Enterprise operating expenses worker failed")
            with con:
                con.execute("""INSERT INTO enterprise_health VALUES (1,NULL,?,'Enterprise worker failed',0)
                    ON CONFLICT(id) DO UPDATE SET last_attempt=excluded.last_attempt,error=excluded.error""", (now,))
            return worker_health.Outcome("retry", "enterprise_tick_failed"), interval


def stop_event():
    return threading.Event()


def watch(db, logger, stop=None):
    stop = stop or stop_event()
    tracker = worker_health.Worker("enterprise_director", "Enterprise ground operations")
    task = "Assessment and settlement"
    interval = 900
    tracker.schedule(task, time.monotonic(), 15)
    try:
        while not stop.is_set():
            tracker.begin(task)
            try:
                result, interval = tick(db, logger)
            except Exception:
                logger.exception("Could not open the enterprise worker database")
                result = worker_health.Outcome("retry", "enterprise_database_unavailable")
            tracker.finish(task, result, time.monotonic()+interval)
            stop.wait(interval)
    finally:
        tracker.stop()



def allocate(con, cents, start, end):
    """Assign integer cents by station movement, retaining the undistributed residual."""
    totals = dict(con.execute("""SELECT airport,SUM(movements) FROM enterprise_activity
        WHERE day>=? AND day<? GROUP BY airport ORDER BY airport""", (str(start), str(end))))
    covered = con.execute("""SELECT COUNT(*) FROM enterprise_observed_days
        WHERE day>=? AND day<?""", (str(start), str(end))).fetchone()[0]
    denominator = sum(totals.values())
    if not denominator or covered != (end-start).days:
        return dict(driver="observed station movements", covered_days=covered,
                    stations={}, unallocated_cents=cents)
    sign = -1 if cents < 0 else 1
    shares = {}
    for airport, movements_count in totals.items():
        shares[airport] = divmod(abs(cents)*movements_count, denominator)
    leftovers = abs(cents)-sum(quotient for quotient, remainder in shares.values())
    extras = set(sorted(shares, key=lambda key: (-shares[key][1], key))[:leftovers])
    return dict(driver="observed station movements", covered_days=covered,
                stations={key: sign*(quote+int(key in extras)) for key, (quote, _) in shares.items()},
                unallocated_cents=0)
