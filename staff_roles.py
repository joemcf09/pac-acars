"""Persistent role definitions, assignments and transactional management."""
import json
import sqlite3
import time
import uuid
from decimal import Decimal, InvalidOperation

from staff_capabilities import ACMI_DRAFT, ACMI_VIEW, CATALOGUE, DEFAULT_GRANTS_V1, SCHEDULE_VIEW

SCHEDULER = "scheduler"
SCHEDULER_GRANTS = (SCHEDULE_VIEW, ACMI_VIEW, ACMI_DRAFT)
PROTECTED = frozenset({"ceo", "staff_observer"})
SITE_AUTHORITY = "full_staff"
LAST_ADMINISTRATOR = "Establish another eligible CEO with Site Administrator authority first."
FIELDS = {"title": 100, "description": 600, "watch": 1600, "action": 1600}
MAX_STIPEND_CENTS = 100_000_000


class Conflict(ValueError):
    """The current database state no longer permits the requested change."""


def migrate(con, defaults, playbook, stipends, owner):
    # The caller owns the startup transaction. The version record is written last.
    con.execute("CREATE TABLE IF NOT EXISTS staff_role_migrations (version INTEGER PRIMARY KEY)")
    if con.execute("SELECT 1 FROM staff_role_migrations WHERE version=1").fetchone():
        return
    con.execute("""CREATE TABLE staff_role_definitions (
        role_id TEXT PRIMARY KEY, title TEXT NOT NULL, description TEXT NOT NULL,
        watch TEXT NOT NULL, action TEXT NOT NULL, stipend_cents INTEGER NOT NULL,
        protected INTEGER NOT NULL CHECK (protected IN (0,1)), built_in INTEGER NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('active','retired')),
        revision INTEGER NOT NULL, created_at REAL NOT NULL, updated_at REAL NOT NULL,
        activated_at REAL NOT NULL)""")
    con.execute("""CREATE TABLE staff_role_permissions (role_id TEXT NOT NULL, capability_key TEXT NOT NULL,
        PRIMARY KEY (role_id, capability_key))""")
    con.execute("""CREATE TABLE staff_role_rates (role_id TEXT NOT NULL, effective_at REAL NOT NULL,
        stipend_cents INTEGER NOT NULL, PRIMARY KEY (role_id, effective_at))""")
    con.execute("CREATE TABLE staff_role_tombstones (role_id TEXT PRIMARY KEY)")
    con.execute("""CREATE TABLE staff_role_audit (audit_id INTEGER PRIMARY KEY, actor_pilot_id TEXT NOT NULL,
        action TEXT NOT NULL, role_id TEXT NOT NULL, pilot_id TEXT, before_state TEXT, after_state TEXT,
        timestamp REAL NOT NULL)""")
    con.execute("CREATE INDEX staff_role_assignments_by_role ON roles (role, pilot_id)")
    now = time.time()
    for key, (title, description) in defaults.items():
        stipend = stipends.get(key, 0) * 100
        con.execute("""INSERT INTO staff_role_definitions VALUES (?,?,?,?,?,?,?,?, 'active',1,?,?,0)""",
                    (key, title, description, *playbook[key], stipend, int(key in PROTECTED), 1, now, now))
        con.execute("INSERT INTO staff_role_rates VALUES (?,0,?)", (key, stipend))
        con.executemany("INSERT INTO staff_role_permissions VALUES (?,?)",
                        [(key, cap) for cap in DEFAULT_GRANTS_V1.get(key, ())])
    if not con.execute("SELECT 1 FROM roles WHERE role='ceo'").fetchone():
        con.execute("INSERT INTO roles VALUES (?,?,?,?)", (owner, "ceo", "Founder", now))
    con.execute("INSERT INTO staff_role_migrations VALUES (1)")


def migrate_scheduler(con):
    """Seed the Scheduler position once while preserving configured roles."""
    if con.execute("SELECT 1 FROM staff_role_migrations WHERE version=2").fetchone():
        return
    # Titles are used only to avoid presenting a duplicate position. Existing
    # custom roles receive grants only through the CEO's role editor.
    exists = con.execute("""SELECT 1 FROM staff_role_definitions WHERE role_id=? OR lower(trim(title))='scheduler'
                            UNION ALL SELECT 1 FROM staff_role_tombstones WHERE role_id=? LIMIT 1""",
                         (SCHEDULER, SCHEDULER)).fetchone()
    if not exists:
        now = time.time()
        con.execute("""INSERT INTO staff_role_definitions VALUES (?,?,?,?,?,0,0,1,'active',1,?,?,?)""", (
            SCHEDULER, "Scheduler", "Review schedules, inspect commercial entitlements and prepare ACMI drafts.",
            "Review contract routes and tiers when preparing the timetable.",
            "Use ACMI Contracts for proposals and request the applicable SOC grants to edit or publish schedules.",
            now, now, now))
        con.execute("INSERT INTO staff_role_rates VALUES (?,0,0)", (SCHEDULER,))
        con.executemany("INSERT INTO staff_role_permissions VALUES (?,?)",
                        [(SCHEDULER, cap) for cap in SCHEDULER_GRANTS])
    con.execute("INSERT INTO staff_role_migrations VALUES (2)")


def migrate_maintenance(con):
    """Seed operations grants on the built-in Fleet Manager definition once."""
    if con.execute("SELECT 1 FROM staff_role_migrations WHERE version=3").fetchone():
        return
    con.execute("""INSERT OR IGNORE INTO staff_role_permissions
        SELECT role_id,capability FROM staff_role_definitions CROSS JOIN
        (SELECT 'fleet.mx.view' AS capability UNION ALL SELECT 'fleet.mx.program'
         UNION ALL SELECT 'fleet.mx.registry' UNION ALL SELECT 'fleet.mx.plan'
         UNION ALL SELECT 'fleet.mx.work' UNION ALL SELECT 'fleet.mx.approve')
        WHERE role_id='fleet_mgr' AND built_in=1 AND status='active'""")
    con.execute("INSERT INTO staff_role_migrations VALUES (3)")


def assigned_roles(con, pid):
    cursor = con.execute("""SELECT d.*, r.note, r.since FROM roles r JOIN staff_role_definitions d ON d.role_id=r.role
        WHERE r.pilot_id=? AND d.status='active' ORDER BY d.role_id""", (pid,))
    cursor.row_factory = sqlite3.Row
    return cursor.fetchall()


def grant_sources(con, pid):
    rows = con.execute("""SELECT r.role, g.capability_key FROM roles r
        JOIN staff_role_definitions d ON d.role_id=r.role
        JOIN staff_role_permissions g ON g.role_id=d.role_id
        WHERE r.pilot_id=? AND d.status='active' AND d.protected=0 ORDER BY r.role""", (pid,))
    sources = {}
    for role, key in rows:
        if key in CATALOGUE:
            sources.setdefault(key, []).append(role)
    return sources


def assignments(con, *, pid=None, role=None):
    rows = con.execute("""SELECT r.pilot_id, r.role, r.note, r.since, p.name, d.title, d.status, d.stipend_cents,
        t.role_id IS NOT NULL AS deleted FROM roles r LEFT JOIN pilots p ON p.id=r.pilot_id
        LEFT JOIN staff_role_definitions d ON d.role_id=r.role LEFT JOIN staff_role_tombstones t ON t.role_id=r.role
        WHERE (? IS NULL OR r.pilot_id=?) AND (? IS NULL OR r.role=?) ORDER BY r.since, r.pilot_id, r.role""",
                       (pid, pid, role, role))
    return [{**dict(row), "title": row["title"] or row["role"],
             "status": row["status"] or ("deleted" if row["deleted"] else "legacy"),
             "pay": row["stipend_cents"] / 100 if row["status"] == "active" else 0} for row in rows]


def definitions(con):
    grants = {}
    for role, key in con.execute("SELECT role_id, capability_key FROM staff_role_permissions ORDER BY capability_key"):
        if key in CATALOGUE:
            grants.setdefault(role, []).append(key)
    return [{**dict(row), "key": row["role_id"], "does": row["description"], "pay": row["stipend_cents"] / 100,
             "grants": [] if row["protected"] else grants.get(row["role_id"], [])}
            for row in con.execute("SELECT * FROM staff_role_definitions ORDER BY built_in DESC, rowid")]


def has_ceo(con, pid):
    return bool(con.execute("""SELECT 1 FROM roles r JOIN staff_role_definitions d ON d.role_id=r.role
        WHERE r.pilot_id=? AND r.role='ceo' AND d.status='active' AND d.protected=1""", (pid,)).fetchone())


ELIGIBLE_ADMINISTRATORS = """SELECT 1 FROM pilots p JOIN roles r ON r.pilot_id=p.id
        JOIN staff_role_definitions d ON d.role_id=r.role
        WHERE r.role='ceo' AND d.status='active' AND d.protected=1
        AND p.staff=1 AND COALESCE(p.password_hash,'')<>'' AND COALESCE(p.status,'') NOT IN ('Suspended','Removed')"""


def can_administer(con, pid):
    return bool(con.execute(ELIGIBLE_ADMINISTRATORS + " AND p.id=?", (pid,)).fetchone())


def has_administrator(con, *, excluding=None):
    return bool(con.execute(ELIGIBLE_ADMINISTRATORS + " AND (? IS NULL OR p.id<>?) LIMIT 1",
                            (excluding, excluding)).fetchone())


def is_last_administrator(con, pid):
    return can_administer(con, pid) and not has_administrator(con, excluding=pid)


def audit(con, actor, action, role, before, after, *, pilot=None):
    if actor is not None:
        con.execute("""INSERT INTO staff_role_audit (actor_pilot_id,action,role_id,pilot_id,before_state,after_state,timestamp)
            VALUES (?,?,?,?,?,?,?)""", (actor, action, role, pilot,
                                        json.dumps(before) if before is not None else None,
                                        json.dumps(after) if after is not None else None, time.time()))


def history(con, before_id):
    rows = con.execute("""SELECT * FROM staff_role_audit WHERE audit_id < ?
        ORDER BY audit_id DESC LIMIT 51""", (before_id,))
    out = [{**dict(r), "before_state": json.loads(r["before_state"] or "null"),
            "after_state": json.loads(r["after_state"] or "null")} for r in rows]
    return {"entries": out[:50], "next": out[49]["audit_id"] if len(out) > 50 else None}


def text(value, limit, label):
    if not isinstance(value, str) or len(value) > limit or "\x00" in value:
        raise ValueError(f"{label} must be text up to {limit} characters.")
    return value.strip()


def parse_stipend(b):
    raw = b.get("stipend_cents", 0)
    try:
        if isinstance(raw, bool):
            raise InvalidOperation
        cents = Decimal(str(raw))
        if not cents.is_finite() or not 0 <= cents <= MAX_STIPEND_CENTS or cents != cents.to_integral_value():
            raise InvalidOperation
        return int(cents)
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError("Weekly stipend must be between $0 and $1,000,000 in whole cents.") from None


def editor_fields(data):
    result = {key: text(data.get(key, ""), limit, key.capitalize()) for key, limit in FIELDS.items()}
    if not result["title"]:
        raise ValueError("Enter a role title.")
    result["stipend_cents"] = parse_stipend(data)
    grants = data.get("grants", [])
    if (not isinstance(grants, list) or len(grants) > len(CATALOGUE)
            or any(not isinstance(k, str) or k not in CATALOGUE for k in grants)):
        raise ValueError("Choose only capabilities available for delegation.")
    for key in grants:
        if not set(CATALOGUE[key].prerequisites).issubset(grants):
            raise ValueError(f"{CATALOGUE[key].title} requires its listed prerequisites.")
    return {**result, "grants": sorted(set(grants))}


def snapshot(role):
    return {k: role[k] for k in (*FIELDS, "stipend_cents", "grants", "status", "revision")}


def role_change(con, actor, body):
    operation = body.get("operation")
    fields = {*FIELDS, "stipend_cents", "grants"}
    accepted = {"create": fields, "edit": fields | {"role", "revision"},
                "duplicate": {"role", "revision"}, "retire": {"role", "revision", "confirmed"},
                "reactivate": {"role", "revision", "confirmed"}, "delete": {"role", "revision", "confirmed"}}
    if not isinstance(operation, str) or operation not in accepted or body.keys() - accepted[operation] - {"operation", "preview"}:
        raise ValueError("Unexpected role operation or fields.")
    if any(key in body and type(body[key]) is not bool for key in ("preview", "confirmed")):
        raise ValueError("Preview and confirmation flags must be true or false.")
    preview = body.get("preview") is True
    now = time.time()
    before = None
    if operation != "create":
        key = text(body.get("role"), 80, "Role")
        role = next((r for r in definitions(con) if r["key"] == key), None)
        if not role:
            raise ValueError("Unknown role.")
        if role["protected"] or key in PROTECTED:
            raise ValueError("CEO and Staff Observer are protected roles.")
        if type(body.get("revision")) is not int or body["revision"] != role["revision"]:
            raise Conflict("This role changed. Reload it and review the current values.")
        before = snapshot(role)
        holders = assignments(con, role=key)

    if operation in ("create", "duplicate"):
        if preview:
            raise ValueError("Only changes to an assigned role can be previewed.")
        data = editor_fields(body if before is None else {**before, "title": f"{before['title'][:95]} copy"})
        key = "role_" + uuid.uuid4().hex
        # Check the live catalogue, deleted IDs and unresolved legacy assignments.
        if con.execute("""SELECT role_id FROM staff_role_tombstones WHERE role_id=?
            UNION ALL SELECT role FROM roles WHERE role=?""", (key, key)).fetchone():
            raise Conflict("Could not allocate a new role identifier. Try again.")
        after = {**data, "status": "active", "revision": 1}
        con.execute("""INSERT INTO staff_role_definitions VALUES (?,?,?,?,?,?,0,0,'active',1,?,?,?)""",
                    (key, *(data[k] for k in FIELDS), data["stipend_cents"], now, now, now))
        con.execute("INSERT INTO staff_role_rates VALUES (?,?,?)", (key, now, data["stipend_cents"]))
    elif operation == "edit":
        after = {**before, **editor_fields(body), "revision": before["revision"] + 1}
        if preview:
            return impact(con, key, holders, before, after)
        con.execute("""UPDATE staff_role_definitions SET title=?, description=?, watch=?, action=?, stipend_cents=?,
            revision=?, updated_at=? WHERE role_id=?""",
                    (*(after[k] for k in FIELDS), after["stipend_cents"], after["revision"], now, key))
        if before["stipend_cents"] != after["stipend_cents"]:
            con.execute("INSERT INTO staff_role_rates VALUES (?,?,?)", (key, now, after["stipend_cents"]))
    elif operation == "delete":
        if holders:
            raise Conflict("Revoke retained assignments before deleting this role.")
        if preview or body.get("confirmed") is not True:
            raise ValueError("Confirm deletion.")
        after = None
        con.execute("INSERT INTO staff_role_tombstones VALUES (?)", (key,))
        con.execute("DELETE FROM staff_role_definitions WHERE role_id=?", (key,))
        con.execute("DELETE FROM staff_role_rates WHERE role_id=?", (key,))
    else:
        target = "retired" if operation == "retire" else "active"
        if before["status"] == target:
            raise Conflict(f"This role is already {target}.")
        after = {**before, "status": target, "revision": before["revision"] + 1}
        if preview:
            return impact(con, key, holders, before, after)
        if (holders or operation == "reactivate") and body.get("confirmed") is not True:
            raise ValueError("Confirm the effect on retained assignments before continuing.")
        con.execute("""UPDATE staff_role_definitions SET status=?, revision=?, updated_at=?,
            activated_at=CASE WHEN ?='active' THEN ? ELSE activated_at END WHERE role_id=?""",
                    (target, after["revision"], now, target, now, key))

    if operation in ("create", "duplicate", "edit", "delete"):
        con.execute("DELETE FROM staff_role_permissions WHERE role_id=?", (key,))
        if after:
            con.executemany("INSERT INTO staff_role_permissions VALUES (?,?)", [(key, cap) for cap in after["grants"]])
    # A duplicate records the source snapshot and the new definition, with no assignment rows.
    audit(con, actor, operation, key, {**before, "role_id": role["key"]} if operation == "duplicate" else before, after)
    return {"role_id": key, "revision": after["revision"] if after else None}


def impact(con, key, holders, before, after):
    originally = set(before["grants"]) if before["status"] == "active" else set()
    proposed = set(after["grants"]) if after["status"] == "active" else set()
    pay_before = before["stipend_cents"] if before["status"] == "active" else 0
    pay_after = after["stipend_cents"] if after["status"] == "active" else 0
    pilots = []
    for holder in holders:
        sources = grant_sources(con, holder["pilot_id"])
        other = {cap for cap, roles in sources.items() if any(r != key for r in roles)}
        pilots.append({"pilot_id": holder["pilot_id"], "name": holder["name"],
                       "gained": sorted(proposed - originally - other), "lost": sorted(originally - proposed - other),
                       "retained": sorted((originally - proposed) & other),
                       "pay_change_cents": pay_after - pay_before})
    return {"pilots": pilots, "role_gains": sorted(proposed - originally), "role_losses": sorted(originally - proposed)}
