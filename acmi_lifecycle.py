"""Administrative decisions and linked successor agreements."""
import json

import acmi_fleet
import acmi_operations as operations
import schedule_calendar as cal
import schedules as soc

TRANSITIONS = {
    "suspend": (acmi_fleet.OPEN_STATES, "suspended"),
    "resume": (("suspended",), "awarded"),
    "expire": (acmi_fleet.OPEN_STATES + ("suspended",), "draining"),
    "terminate": (acmi_fleet.OPEN_STATES + ("suspended", "draining"), "terminated"),
    "close": (("draining", "terminated"), "completed"),
}
SUCCESSORS = ("renewal", "extension", "amendment")


def migrate(con):
    con.execute("""CREATE TABLE IF NOT EXISTS acmi_successor (
        successor TEXT PRIMARY KEY REFERENCES acmi_contracts(id),
        predecessor TEXT NOT NULL REFERENCES acmi_contracts(id),
        kind TEXT NOT NULL CHECK(kind IN ('renewal','extension','amendment')),
        CHECK(successor<>predecessor)
    ) WITHOUT ROWID""")
    con.execute("CREATE INDEX IF NOT EXISTS idx_acmi_successor_predecessor ON acmi_successor(predecessor,successor)")


def protected(con, key):
    # Current operational holders are authoritative. Historical accepted
    # reports are read through Finance and PIREP, not scanned for readiness.
    for data, in con.execute("SELECT data FROM bookings WHERE json_valid(data)"):
        booking = json.loads(data)
        mission = booking.get("mission") or {}
        if key in (booking.get("contract_id"), mission.get("contract_id"),
                   (mission.get("soc") or {}).get("contract_id"), (mission.get("soc_basic") or {}).get("contract_id")):
            return True
    return bool(con.execute("""SELECT 1 FROM pireps WHERE review_status='Pending' AND json_valid(detail)
        AND (? IN (json_extract(detail,'$.contract_id'),json_extract(detail,'$.mission.contract_id'),
                  json_extract(detail,'$.job.contract_id'),json_extract(detail,'$.soc.contract_id'))) LIMIT 1""", (key,)).fetchone())


def dependencies(con, key, now):
    return dict(
        aircraft=con.execute("""SELECT count(*) FROM acmi_aircraft_commitments
            WHERE contract_id=? AND released_at IS NULL""", (key,)).fetchone()[0],
        numbers=con.execute("SELECT count(*) FROM soc_acmi_block WHERE contract_id=? AND released IS NULL", (key,)).fetchone()[0],
        approved=con.execute("""SELECT count(*) FROM acmi_operational_plan p JOIN acmi_plan_approval a ON a.plan_id=p.id
            WHERE p.contract_id=? AND p.window_end>?
            AND NOT EXISTS (SELECT 1 FROM acmi_plan_approval WHERE replaces=p.id)
            AND NOT EXISTS (SELECT 1 FROM acmi_plan_withdrawal WHERE plan_id=p.id)""", (key, now)).fetchone()[0],
        protected=protected(con, key),
    )


def transition(con, row, action, actor, now, reason):
    if action not in TRANSITIONS or row["status"] not in TRANSITIONS[action][0]:
        raise ValueError("This lifecycle action is unavailable in the current status.")
    if action == "expire" and now < row["ends_at"]:
        raise ValueError("Expiration can be recorded once the exclusive contract end has passed.")
    if action == "resume" and row["ends_at"] <= now:
        raise ValueError("An expired agreement requires a linked successor.")
    if action == "resume" and con.execute("""SELECT 1 FROM acmi_successor s
        JOIN acmi_contracts c ON c.id=s.successor WHERE s.predecessor=? AND s.kind='amendment'
        AND c.status NOT IN ('draft','completed','terminated')""", (row["id"],)).fetchone():
        raise ValueError("An awarded amendment already supersedes this agreement.")
    if action == "close" and any(dependencies(con, row["id"], now).values()):
        raise ValueError("Review and resolve retained aircraft, numbers, approvals and protected operations before closure.")
    target = TRANSITIONS[action][1]
    if action in ("expire", "terminate") and not protected(con, row["id"]):
        operations.withdraw(con, row["id"], actor, now, reason)
    con.execute("UPDATE acmi_contracts SET status=?,revision=revision+1 WHERE id=?", (target, row["id"]))
    return target


def validate_successor(con, key, proposal):
    link = con.execute("""SELECT s.kind,s.predecessor,c.status,c.customer_id,c.starts_at,c.ends_at
        FROM acmi_successor s JOIN acmi_contracts c ON c.id=s.predecessor WHERE s.successor=?""",
        (key,)).fetchone()
    if not link:
        return None
    if proposal["customer_id"] != link["customer_id"]:
        raise ValueError("A successor must use the predecessor's registered customer.")
    if link["kind"] == "extension" and proposal["starts_at"] != link["ends_at"]:
        raise ValueError("An extension starts at the predecessor's exclusive end.")
    if link["kind"] == "renewal" and proposal["starts_at"] < link["ends_at"]:
        raise ValueError("A renewal must start at or after the predecessor's exclusive end.")
    if link["kind"] == "amendment" and not link["starts_at"] <= proposal["starts_at"] < link["ends_at"]:
        raise ValueError("An amendment starts within the original contract validity.")
    return link


def approve_successor(con, link, row, actor, now, reason):
    if not link:
        return
    predecessor = link["predecessor"]
    if con.execute("""SELECT 1 FROM acmi_successor s JOIN acmi_contracts c ON c.id=s.successor
        WHERE s.predecessor=? AND c.id<>? AND c.status NOT IN ('draft','terminated','completed')""",
        (predecessor, row["id"])).fetchone():
        raise cal.Conflict("A different successor is already awarded for this agreement.")
    if link["kind"] == "amendment":
        if link["status"] not in ("suspended", "draining", "terminated") or protected(con, predecessor):
            raise cal.Conflict("Suspend the predecessor and resolve any protected operations before awarding its amendment.")
        operations.withdraw(con, predecessor, actor, now, reason)
    soc.audit(con, None, actor, now, "acmi_successor_award",
              dict(predecessor=predecessor, successor=row["id"], kind=link["kind"], reason=reason))


def links(con, key):
    return [dict(row) for row in con.execute("""SELECT s.kind,c.id,c.name,c.status,'predecessor' AS relation
        FROM acmi_successor s JOIN acmi_contracts c ON c.id=s.predecessor WHERE s.successor=?
        UNION ALL SELECT s.kind,c.id,c.name,c.status,'successor' FROM acmi_successor s
        JOIN acmi_contracts c ON c.id=s.successor WHERE s.predecessor=? LIMIT 25""", (key, key))]
