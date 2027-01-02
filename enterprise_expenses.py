"""Prospective enterprise commitments backed by the existing company ledger."""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
import hashlib
import json
from pathlib import Path
import re
import time
from uuid import uuid4

from finance_periods import midnight, shift_month

MODES = ("disabled", "observation", "shadow", "active")
AUTONOMY = ("manual", "advisory", "assisted", "managed")
MODELS = ("self_handled", "hybrid", "contracted", "ad_hoc", "inactive")
# Service codes define the initial additive coverage contract. Generic
# handling, flight crew, fleet costs and basic hub services are excluded.
SERVICES = {
    "corporate_personnel": "enterprise_corporate",
    "corporate_technology": "enterprise_corporate",
    "corporate_professional": "enterprise_corporate",
    "specialist_screening": "enterprise_ground",
    "temperature_control": "enterprise_ground",
    "overflow_storage": "enterprise_ground",
    "specialist_equipment": "enterprise_ground",
    "specialist_staff": "enterprise_ground",
    "specialist_facility": "enterprise_ground",
    "specialist_contract_labor": "enterprise_ground",
    "separate_security_service": "enterprise_ground",
}
LEDGER_LABELS = {
    "enterprise_corporate": "Enterprise corporate overhead",
    "enterprise_ground": "Enterprise ground operations",
}
WORKFORCE_GROUPS = ("ramp", "warehouse", "uld", "cargo_administration", "supervision",
                    "station_administration", "station_management", "commercial", "equipment",
                    "corporate_administration", "other")
CADENCES = ("daily", "monthly", "annual", "once")
DEFAULT = dict(mode="disabled", effective=None, suspended=False, autonomy="advisory",
               monthly_budget=0, annual_budget=0, authority=0, poll_minutes=15, assessment_days=7, allocate_overhead=False)
BATCH = 40
PRESETS = Path(__file__).with_name("enterprise_expense_presets.json")


class Conflict(ValueError):
    pass


def migrate(con):
    con.execute("CREATE TABLE IF NOT EXISTS enterprise_schema (version INTEGER PRIMARY KEY)")
    if not con.execute("SELECT 1 FROM enterprise_schema").fetchone():
        con.execute("INSERT INTO enterprise_schema VALUES (1)")
    con.execute("""CREATE TABLE IF NOT EXISTS enterprise_settings (
        revision INTEGER PRIMARY KEY, data TEXT NOT NULL, actor TEXT NOT NULL, changed_at REAL NOT NULL)""")
    con.execute("""CREATE TABLE IF NOT EXISTS enterprise_centers (
        id VARCHAR(32) PRIMARY KEY, revision INTEGER NOT NULL)""")
    con.execute("""CREATE TABLE IF NOT EXISTS enterprise_center_versions (
        center VARCHAR(32) NOT NULL, revision INTEGER NOT NULL, data TEXT NOT NULL,
        actor TEXT NOT NULL, changed_at REAL NOT NULL, PRIMARY KEY(center,revision))""")
    con.execute("""CREATE TABLE IF NOT EXISTS enterprise_contracts (
        id VARCHAR(32) PRIMARY KEY, center VARCHAR(32) NOT NULL, revision INTEGER NOT NULL,
        cadence VARCHAR(8) NOT NULL, service VARCHAR(40) NOT NULL, next_day VARCHAR(10),
        start_day VARCHAR(10) NOT NULL, end_day VARCHAR(10))""")
    con.execute("""CREATE INDEX IF NOT EXISTS idx_enterprise_due
        ON enterprise_contracts(next_day,id)""")
    con.execute("""CREATE INDEX IF NOT EXISTS idx_enterprise_center_contracts
        ON enterprise_contracts(center,service)""")
    con.execute("""CREATE TABLE IF NOT EXISTS enterprise_contract_versions (
        contract VARCHAR(32) NOT NULL, revision INTEGER NOT NULL, effective VARCHAR(10) NOT NULL,
        data TEXT NOT NULL, actor TEXT NOT NULL, changed_at REAL NOT NULL, decision VARCHAR(32),
        PRIMARY KEY(contract,revision))""")
    con.execute("""CREATE TABLE IF NOT EXISTS enterprise_postings (
        id VARCHAR(100) PRIMARY KEY, contract VARCHAR(32) NOT NULL, center VARCHAR(32) NOT NULL,
        billing_day VARCHAR(10) NOT NULL, revision INTEGER NOT NULL, cents INTEGER NOT NULL,
        ledger_id INTEGER NOT NULL UNIQUE, created REAL NOT NULL, actor TEXT, reason TEXT,
        reversal_of VARCHAR(100) UNIQUE)""")
    con.execute("""CREATE INDEX IF NOT EXISTS idx_enterprise_posted_period
        ON enterprise_postings(billing_day,center)""")
    con.execute("""CREATE TABLE IF NOT EXISTS enterprise_preset_applications (
        token VARCHAR(64) PRIMARY KEY, preset VARCHAR(20) NOT NULL, revision INTEGER NOT NULL,
        corporate VARCHAR(32) NOT NULL, station VARCHAR(32), effective VARCHAR(10) NOT NULL,
        data TEXT NOT NULL, actor TEXT NOT NULL, approved_at REAL NOT NULL)""")
    con.execute("""CREATE TABLE IF NOT EXISTS enterprise_station_access (
        center VARCHAR(32) NOT NULL, subject VARCHAR(60) NOT NULL, revision INTEGER NOT NULL,
        active INTEGER NOT NULL, actor TEXT NOT NULL, changed_at REAL NOT NULL,
        PRIMARY KEY(center,subject,revision))""")
    con.execute("""CREATE TABLE IF NOT EXISTS enterprise_usage (
        contract VARCHAR(32) NOT NULL, billing_day VARCHAR(10) NOT NULL,
        units INTEGER NOT NULL, evidence TEXT NOT NULL, actor TEXT NOT NULL, recorded_at REAL NOT NULL,
        PRIMARY KEY(contract,billing_day))""")
    con.execute("""CREATE TABLE IF NOT EXISTS enterprise_health (
        id INTEGER PRIMARY KEY, last_ok REAL, last_attempt REAL NOT NULL, error TEXT, processed INTEGER NOT NULL)""")


def utc_day(now=None):
    return datetime.fromtimestamp(time.time() if now is None else now, timezone.utc).date()


def stamp(value):
    return midnight(value).timestamp()


def canonical(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False)


def integer(value, label, maximum=10_000_000_000):
    if type(value) is not int or not 0 <= value <= maximum:
        raise ValueError(f"{label} must be a whole number from 0 to {maximum}.")
    return value


def label(value, field, limit=120):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= limit:
        raise ValueError(f"{field} must contain 1 to {limit} characters.")
    return value.strip()


def choice(value, choices, field):
    if value not in choices:
        raise ValueError(f"Choose a valid {field}.")
    return value


def day(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError("Enter a UTC calendar date.")
    result = date.fromisoformat(value)
    if not 2000 <= result.year <= 2199:
        raise ValueError("Enter a UTC date from 2000 through 2199.")
    return result


def flag(value, field):
    if type(value) is not bool:
        raise ValueError(f"{field} must be true or false.")
    return value


def settings(con):
    row = con.execute("SELECT revision,data FROM enterprise_settings ORDER BY revision DESC LIMIT 1").fetchone()
    return (row[0], json.loads(row[1])) if row else (0, DEFAULT.copy())


def center(con, key):
    row = con.execute("""SELECT c.revision,v.data FROM enterprise_centers c
        JOIN enterprise_center_versions v ON v.center=c.id AND v.revision=c.revision WHERE c.id=?""",
                      (key,)).fetchone()
    if not row:
        raise ValueError("Cost center is unavailable.")
    return row[0], json.loads(row[1])


def save_center(con, body, actor, now):
    key = body.get("id") or uuid4().hex
    previous = center(con, key) if body.get("id") else (0, {})
    revision, old = previous
    if body.get("revision", 0) != revision:
        raise Conflict("The cost center changed. Reload it first.")
    airport = body.get("airport", "")
    if not isinstance(airport, str) or airport and not re.fullmatch(r"[A-Z0-9]{4}", airport):
        raise ValueError("Enter a four-character airport code.")
    if old and airport != old["airport"]:
        raise ValueError("Create a new cost center to change its airport.")
    effective = (day(old["effective"]) if old else
                 day(body["effective"]) if body.get("effective") else utc_day(now))
    if not old and effective < utc_day(now):
        raise ValueError("A new cost center cannot take effect before today.")
    data = dict(name=label(body.get("name"), "Name"), airport=airport,
                description=label(body.get("description"), "Description", 400),
                model=choice(body.get("model"), MODELS, "station model"),
                department=label(body.get("department"), "Department"),
                manager=label(body.get("manager"), "Responsible management role"),
                region=label(body.get("region"), "Regional cost profile"),
                effective=effective.isoformat(),
                autonomy=choice(body.get("autonomy", "inherit"), (*AUTONOMY, "inherit"), "autonomy mode"),
                monthly_budget=integer(body.get("monthly_budget", 0), "Monthly budget"),
                annual_budget=integer(body.get("annual_budget", 0), "Annual budget"),
                active=flag(body.get("active", True), "Active"))
    if revision:
        con.execute("UPDATE enterprise_centers SET revision=? WHERE id=?", (revision+1, key))
    else:
        con.execute("INSERT INTO enterprise_centers VALUES (?,1)", (key,))
    con.execute("INSERT INTO enterprise_center_versions VALUES (?,?,?,?,?)",
                (key, revision+1, canonical(data), actor, now))
    return dict(id=key, revision=revision+1, **data)


def amount(data):
    raw = (Decimal(data["rate_cents"]) * data["units"] * (10_000 + data["burden_bps"])
           * data["regional_bps"] / 100_000_000)
    raw *= Decimal(10_000 + data.get("maintenance_bps", 0)) / 10_000
    if data["basis"] == "annual_salary":
        raw /= 12
    return int(raw.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def boundary(value, cadence):
    if cadence == "monthly" and value.day != 1 or cadence == "annual" and (value.month, value.day) != (1, 1):
        raise ValueError("Use the first UTC day of the billing month or year.")


def following(value, cadence):
    if cadence == "once":
        return None
    if cadence == "daily":
        return value + timedelta(days=1)
    return shift_month(value, 1 if cadence == "monthly" else 12)


def contract_version(con, key, effective):
    row = con.execute("""SELECT revision,data,actor,decision FROM enterprise_contract_versions
        WHERE contract=? AND effective<=? ORDER BY revision DESC LIMIT 1""", (key, effective)).fetchone()
    if row is None:
        raise Conflict("No approved terms for this billing period.")
    return row[0], json.loads(row[1]), row[2], row[3]


def save_contract(con, body, actor, now, decision=None):
    key = body.get("id") or uuid4().hex
    existing = con.execute("""SELECT center,revision,cadence,service,next_day,start_day,end_day
        FROM enterprise_contracts WHERE id=?""", (key,)).fetchone()
    if body.get("id") and not existing:
        raise ValueError("Commitment is unavailable.")
    revision = existing[1] if existing else 0
    if body.get("revision", 0) != revision:
        raise Conflict("The commitment changed. Reload it first.")
    center_id = body.get("center")
    _, site = center(con, center_id)
    if not existing and (not site["active"] or site["model"] == "inactive"):
        raise ValueError("Activate this cost center before approving a new commitment.")
    service = choice(body.get("service"), SERVICES, "distinct service")
    cadence = choice(body.get("cadence"), CADENCES, "billing cadence")
    effective = day(body.get("effective"))
    boundary(effective, cadence)
    if effective <= utc_day(now):
        raise ValueError("The effective day must be in the future.")
    if effective < day(site["effective"]):
        raise ValueError("The commitment cannot start before its cost center takes effect.")
    if existing and (center_id, cadence, service) != (existing[0], existing[2], existing[3]):
        raise ValueError("Cost center, cadence and service are fixed for an existing commitment.")
    if existing:
        saved_basis = contract_version(con, key, "2199-12-31")[1]["basis"]
        if body.get("basis", "quantity") != saved_basis:
            raise ValueError("Expense basis is fixed for an existing commitment.")
        latest = con.execute("SELECT effective FROM enterprise_contract_versions WHERE contract=? AND revision=?",
                             (key, revision)).fetchone()[0]
        if effective.isoformat() < latest or existing[4] is None:
            raise ValueError("Choose a date on or after the last revision of an unsettled commitment.")
    end = day(body["end"]) if body.get("end") else None
    if end:
        boundary(end, cadence)
        if end < effective or end == effective and not existing:
            raise ValueError("The end boundary must follow the initial effective date and can coincide with a revision.")
    coverage = label(body.get("coverage"), "Evidence that the service is distinct from legacy charges", 500)
    basis = choice(body.get("basis", "quantity"), ("quantity", "annual_salary", "verified_usage"), "expense basis")
    if basis == "annual_salary" and (cadence != "monthly" or service not in ("corporate_personnel", "specialist_staff")):
        raise ValueError("Annual salary requires monthly personnel billing.")
    group = ""
    if basis == "annual_salary":
        default_group = "ramp" if service == "specialist_staff" else "corporate_administration"
        group = choice(body.get("workforce_group") or default_group, WORKFORCE_GROUPS, "workforce group")
        if existing and group != (contract_version(con, key, "2199-12-31")[1].get("workforce_group") or default_group):
            raise ValueError("The workforce group is fixed for an existing commitment.")
    if not site["airport"] and SERVICES[service] == "enterprise_ground":
        raise ValueError("Ground commitments require an airport cost center.")
    maintenance = integer(body.get("maintenance_bps", 0), "Equipment maintenance allowance", 20000)
    if maintenance and service != "specialist_equipment":
        raise ValueError("Use the equipment maintenance allowance for a distinct equipment service.")
    terms = dict(name=label(body.get("name"), "Commitment name"), coverage=coverage, basis=basis, workforce_group=group,
                 maintenance_bps=maintenance,
                 units=integer(body.get("units", 1), "Units", 10000),
                 rate_cents=integer(body.get("rate_cents"), "Rate in cents"),
                 burden_bps=integer(body.get("burden_bps", 0), "Employer burden", 20000),
                 regional_bps=integer(body.get("regional_bps", 10000), "Regional multiplier", 50000),
                 end=end.isoformat() if end else None)
    terms["cents"] = amount(terms)
    if terms["cents"] > 10_000_000_000:
        raise ValueError("Commitment exceeds the maximum charge per period.")
    first = existing[5] if existing else effective.isoformat()
    overlap = con.execute("""SELECT 1 FROM enterprise_contracts other
        JOIN enterprise_centers c ON c.id=other.center
        JOIN enterprise_center_versions v ON v.center=c.id AND v.revision=c.revision
        JOIN enterprise_contract_versions terms ON terms.contract=other.id AND terms.revision=other.revision
        WHERE (other.center=? OR (?<>'' AND json_extract(v.data,'$.airport')=?))
          AND other.service=? AND other.id<>?
          AND COALESCE(json_extract(terms.data,'$.workforce_group'),
              CASE WHEN json_extract(terms.data,'$.basis')='annual_salary' AND other.service='specialist_staff' THEN 'ramp'
                   WHEN json_extract(terms.data,'$.basis')='annual_salary' THEN 'corporate_administration' ELSE '' END)=?
          AND (other.end_day IS NULL OR other.end_day>?)
          AND (? IS NULL OR other.start_day<?)""",
                          (center_id, site["airport"], site["airport"], service, key, group, first,
                           terms["end"], terms["end"])).fetchone()
    if overlap:
        raise ValueError("An overlapping commitment already covers this service at this station or cost center.")
    if existing:
        con.execute("UPDATE enterprise_contracts SET revision=?,end_day=? WHERE id=?",
                    (revision+1, terms["end"], key))
    else:
        con.execute("INSERT INTO enterprise_contracts VALUES (?,?,1,?,?,?,?,?)",
                    (key, center_id, cadence, service, first, first, terms["end"]))
    con.execute("INSERT INTO enterprise_contract_versions VALUES (?,?,?,?,?,?,?)",
                (key, revision+1, effective.isoformat(), canonical(terms), actor, now, decision))
    return key


def commitments(con):
    return [dict(id=r[0], center=r[1], revision=r[2], cadence=r[3], service=r[4],
                 next_day=r[5], start=r[6], effective=r[7], **json.loads(r[8])) for r in con.execute("""
        SELECT c.id,c.center,c.revision,c.cadence,c.service,c.next_day,c.start_day,v.effective,v.data
        FROM enterprise_contracts c JOIN enterprise_contract_versions v
        ON v.contract=c.id AND v.revision=c.revision ORDER BY c.center,c.service,c.id""")]


def forecast(con, start, days, *, center_id=None, include_usage_limits=True, by_category=False, future_only=False):
    end = start + timedelta(days=days)
    totals = {}
    for key, center_key, cadence, first, service, next_day in con.execute("""SELECT id,center,cadence,start_day,
        service,next_day FROM enterprise_contracts
        WHERE (end_day IS NULL OR end_day>?) AND start_day<? AND (? IS NULL OR center=?)""",
        (start.isoformat(), end.isoformat(), center_id, center_id)):
        points = [(date.fromisoformat(row[0]), json.loads(row[1])) for row in con.execute(
            """SELECT effective,data FROM enterprise_contract_versions WHERE contract=?
            ORDER BY effective,revision""", (key,))]
        if future_only and next_day is None:
            continue
        due = max(start, date.fromisoformat(next_day if future_only else first))
        if cadence == "once" and due.isoformat() != first:
            continue
        if cadence == "monthly" and due.day != 1:
            due = shift_month(due.replace(day=1), 1)
        if cadence == "annual" and (due.month, due.day) != (1, 1):
            due = date(due.year+1, 1, 1)
        prepared = iter(points)
        pending = next(prepared, None)
        while due and due < end:
            while pending and pending[0] <= due:
                _, terms = pending
                pending = next(prepared, None)
            if terms["end"] and due.isoformat() >= terms["end"]:
                break
            if include_usage_limits or terms["basis"] != "verified_usage":
                bucket = SERVICES[service] if by_category else center_key
                totals[bucket] = totals.get(bucket, 0) + terms["cents"]
            due = following(due, cadence)
    return totals


def preview(con, body, now):
    revision, old = settings(con)
    if body.get("revision", 0) != revision:
        raise Conflict("Settings changed. Refresh the preview.")
    mode = choice(body.get("mode"), MODES, "rollout stage")
    if old["mode"] == "active" and mode != "active":
        raise ValueError("Suspend posting to pause an active policy while retaining existing commitments.")
    effective = day(body.get("effective")) if mode == "active" else None
    if old["mode"] == "active" and str(effective) != old["effective"]:
        raise ValueError("The initial activation date is retained. Use suspension to pause posting.")
    unchanged_activation = old["mode"] == "active" and str(effective) == old["effective"]
    if effective and not unchanged_activation and effective <= utc_day(now):
        raise ValueError("Activation must start on a future UTC day.")
    autonomy = choice(body.get("autonomy"), AUTONOMY, "autonomy mode")
    if autonomy == "managed" and mode != "active":
        raise ValueError("Managed autonomy requires an active enterprise policy.")
    suspended = flag(body.get("suspended", False), "Posting suspension")
    data = dict(mode=mode, effective=str(effective) if effective else None, suspended=suspended,
                autonomy=autonomy, monthly_budget=integer(body.get("monthly_budget", 0), "Monthly budget"),
                annual_budget=integer(body.get("annual_budget", 0), "Annual budget"),
                authority=integer(body.get("authority", 0), "Delegated spending authority"))
    data["allocate_overhead"] = flag(body.get("allocate_overhead", False), "Management overhead allocation")
    data["poll_minutes"] = integer(body.get("poll_minutes") or 15, "Worker polling interval (minutes)", 120)
    data["assessment_days"] = integer(body.get("assessment_days") or 7, "Assessment interval (days)", 31)
    if data["poll_minutes"] < 5 or not data["assessment_days"]:
        raise ValueError("Use at least five minutes between polls and one day between assessments.")
    for category in LEDGER_LABELS:
        for period in ("monthly", "annual"):
            key = f"{category}_{period}_budget"
            if body.get(key) is not None:
                data[key] = integer(body[key], f"{LEDGER_LABELS[category]} {period} budget")
    start = max(effective or utc_day(now), utc_day(now))
    projections = {days: sum(forecast(con, start, days, future_only=True).values()) for days in (30, 90, 365)}
    committed = {days: sum(forecast(con, start, days, include_usage_limits=False, future_only=True).values())
                 for days in projections}
    arrears = 0
    if effective and effective < utc_day(now):
        overdue = (utc_day(now)-effective).days
        due = sum(forecast(con, effective, overdue, include_usage_limits=False).values())
        settled = con.execute("""SELECT COALESCE(SUM(p.cents),0) FROM enterprise_postings p
            JOIN enterprise_contract_versions v ON v.contract=p.contract AND v.revision=p.revision
            WHERE p.reversal_of IS NULL AND p.billing_day>=? AND p.billing_day<?
              AND json_extract(v.data,'$.basis')<>'verified_usage'""", (str(effective), str(utc_day(now)))).fetchone()[0]
        arrears = max(0, due-settled)
    token = hashlib.sha256(canonical([revision, data, commitments(con), projections, arrears]).encode()).hexdigest()
    return dict(revision=revision, data=data, forecast=projections, committed=committed,
                arrears_cents=arrears, token=token)


def save_settings(con, body, actor, now):
    result = preview(con, body, now)
    if body.get("token") != result["token"]:
        raise Conflict("Confirm a fresh financial impact preview.")
    con.execute("INSERT INTO enterprise_settings VALUES (?,?,?,?)",
                (result["revision"]+1, canonical(result["data"]), actor, now))
    return result


def approve_usage(con, body, actor, now):
    key = body.get("id")
    billing = day(body.get("billing_day"))
    if billing > utc_day(now):
        raise ValueError("Usage evidence requires an elapsed service period.")
    row = con.execute("SELECT cadence,start_day,end_day FROM enterprise_contracts WHERE id=?", (key,)).fetchone()
    if not row or billing.isoformat() < row[1] or row[2] and billing.isoformat() >= row[2]:
        raise ValueError("This billing day is outside the approved commitment.")
    boundary(billing, row[0])
    if row[0] == "once" and billing.isoformat() != row[1]:
        raise ValueError("Use the initial billing date for a one-time commitment.")
    if row[0] != "once" and following(billing, row[0]) > utc_day(now):
        raise ValueError("Usage can only be approved after the billing period ends.")
    revision, data, _, _ = contract_version(con, key, billing.isoformat())
    if data["basis"] != "verified_usage":
        raise ValueError("This commitment uses fixed quantities.")
    units = integer(body.get("units"), "Verified quantity", data["units"])
    if amount({**data, "units": units}) > 10_000_000_000:
        raise ValueError("Verified usage exceeds the maximum charge per period.")
    if con.execute("SELECT 1 FROM enterprise_usage WHERE contract=? AND billing_day=?",
                   (key, billing.isoformat())).fetchone():
        raise Conflict("Usage was already approved for this period.")
    con.execute("INSERT INTO enterprise_usage VALUES (?,?,?,?,?,?)",
                (key, billing.isoformat(), units, label(body.get("evidence"), "Usage evidence", 500), actor, now))


def post(con, key, contract, center_id, billing, revision, cents, service, now,
         actor=None, reason=None, reversal=None):
    ref = f"fin04:{key}"
    ledger = con.execute("""INSERT INTO company_ledger (time,kind,amount,description,ref,by_pilot)
        VALUES (?,?,?,?,?,?)""", (now, SERVICES[service], cents / -100,
                                   reason or f"FIN-04 {service} for {billing}", ref, actor)).lastrowid
    con.execute("INSERT INTO enterprise_postings VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (key, contract, center_id, billing, revision, cents, ledger, now, actor, reason, reversal))
    return ledger


def reverse(con, key, reason, actor, now):
    row = con.execute("""SELECT p.contract,p.center,p.billing_day,p.revision,p.cents,c.service
        FROM enterprise_postings p JOIN enterprise_contracts c ON c.id=p.contract
        JOIN company_ledger l ON l.id=p.ledger_id
        WHERE p.id=? AND p.reversal_of IS NULL AND l.ref=? AND ROUND(l.amount*100)=-p.cents""",
                      (key, f"fin04:{key}")).fetchone()
    if not row:
        raise ValueError("Original posting is unavailable.")
    if con.execute("SELECT 1 FROM enterprise_postings WHERE reversal_of=?", (key,)).fetchone():
        raise Conflict("This charge was already reversed.")
    return post(con, f"reversal:{key}", *row[:4], -row[4], row[5], now,
                actor=actor, reason=label(reason, "Correction reason", 500), reversal=key)


def due_contracts(con, today, activation, limit=BATCH):
    return con.execute("""SELECT id,center,cadence,service,next_day FROM enterprise_contracts
        WHERE next_day<=? AND (next_day<? OR (end_day IS NOT NULL AND next_day>=end_day) OR
          NOT EXISTS (SELECT 1 FROM enterprise_contract_versions v
             WHERE v.contract=enterprise_contracts.id AND v.revision=enterprise_contracts.revision
             AND json_extract(v.data,'$.basis')='verified_usage') OR
          EXISTS (SELECT 1 FROM enterprise_usage u
             WHERE u.contract=enterprise_contracts.id AND u.billing_day=enterprise_contracts.next_day))
        ORDER BY next_day,id LIMIT ?""", (today, activation, limit)).fetchall()


def settle(con, now):
    """Caller holds the write transaction across evidence, postings and checkpoints."""
    _, policy = settings(con)
    today = utc_day(now).isoformat()
    if policy["mode"] != "active" or policy["suspended"] or today < policy["effective"]:
        return 0
    due = due_contracts(con, today, policy["effective"])
    count = 0
    for key, center_id, cadence, service, billing in due:
        if billing < policy["effective"]:
            candidate = day(policy["effective"])
            if cadence == "monthly" and candidate.day != 1:
                candidate = shift_month(candidate.replace(day=1), 1)
            if cadence == "annual" and (candidate.month, candidate.day) != (1, 1):
                candidate = date(candidate.year+1, 1, 1)
            next_day = candidate if cadence != "once" else None
        else:
            rev, terms, actor, _ = contract_version(con, key, billing)
            expired = terms["end"] and billing >= terms["end"]
            next_day = None if expired else following(day(billing), cadence)
            cents = terms["cents"]
            reason = None
            if not expired and terms["basis"] == "verified_usage":
                units, reason, actor = con.execute("""SELECT units,evidence,actor FROM enterprise_usage
                    WHERE contract=? AND billing_day=?""", (key, billing)).fetchone()
                cents = amount({**terms, "units": units})
            if not expired and cents:
                post(con, f"{key}:{billing}", key, center_id, billing, rev, cents,
                     service, now, actor=actor, reason=reason)
                count += 1
        con.execute("UPDATE enterprise_contracts SET next_day=? WHERE id=?",
                    (next_day.isoformat() if next_day else None, key))
    return count


def presets():
    return json.loads(PRESETS.read_text(encoding="utf-8"))


def preset_components(catalog, selected):
    lineage = []
    while selected:
        definition = catalog[selected]
        lineage.extend(definition["expenses"])
        selected = definition.get("includes")
    return lineage


def preset_preview(con, body, now):
    source = presets()
    definitions = {row["id"]: row for row in source["presets"]}
    selected = choice(body.get("preset"), definitions, "preset")
    effective = day(body.get("effective"))
    boundary(effective, "monthly")
    if effective <= utc_day(now):
        raise ValueError("Use a future monthly boundary for the preset.")
    corporate = body.get("corporate")
    corporate_rev, organization = center(con, corporate)
    if organization["airport"] or not organization["active"] or organization["model"] == "inactive":
        raise ValueError("Select an active corporate cost center.")
    components = preset_components(definitions, selected)
    station = body.get("station") or None
    station_rev = None
    if any(c["scope"] == "station" for c in components):
        station_rev, location = center(con, station)
        if not location["airport"] or not location["active"] or location["model"] == "inactive":
            raise ValueError("Select an active station cost center.")
    else:
        station = None
    cost_centers = {"corporate": corporate, "station": station}
    entries = [
        {**item, "center": cost_centers[item["scope"]], "cadence": "monthly", "effective": effective.isoformat(),
         "coverage": label(body.get("evidence"), "Owner-reviewed service coverage", 250) + " " + item["coverage"]}
        for item in components
    ]
    monthly = sum(amount({"burden_bps": 0, "regional_bps": 10_000, "basis": "quantity", **item}) for item in entries)
    settings_rev, _ = settings(con)
    fingerprint = [settings_rev, source["version"], selected, corporate_rev, station_rev, entries, commitments(con)]
    token = hashlib.sha256(canonical(fingerprint).encode()).hexdigest()
    return dict(preset=selected, version=source["version"], corporate=corporate, station=station,
                effective=effective.isoformat(), monthly=monthly, annual=12*monthly, expenses=entries, token=token)


def apply_preset(con, body, actor, now):
    if con.execute("SELECT 1 FROM enterprise_preset_applications WHERE token=?", (body.get("token"),)).fetchone():
        raise Conflict("This preview has already been applied.")
    preview = preset_preview(con, body, now)
    if body.get("token") != preview["token"]:
        raise Conflict("Confirm a fresh preset preview.")
    ids = [save_contract(con, item, actor, now) for item in preview["expenses"]]
    con.execute("INSERT INTO enterprise_preset_applications VALUES (?,?,?,?,?,?,?,?,?)",
                (preview["token"], preview["preset"], preview["version"], preview["corporate"], preview["station"],
                 preview["effective"], canonical(ids), actor, now))
    return dict(contracts=ids)
