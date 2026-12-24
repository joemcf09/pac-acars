"""Contract number reservations consumed by SOC and ordinary allocation authorities."""
import json
import re
from uuid import uuid4

import schedule_calendar as cal

MAX_BLOCK = 500
MAX_OPEN_BLOCKS = 24
NUMBER = re.compile(r"[A-Z][A-Z0-9 -]{1,15}$")


def migrate(con):
    con.execute("""CREATE TABLE IF NOT EXISTS soc_acmi_block (
        id TEXT PRIMARY KEY, contract_id TEXT NOT NULL REFERENCES acmi_contracts(id),
        customer_id TEXT NOT NULL REFERENCES acmi_customers(id),
        namespace TEXT NOT NULL, first INTEGER NOT NULL, last INTEGER NOT NULL,
        parity TEXT NOT NULL CHECK(parity IN ('any','odd','even')),
        actor TEXT NOT NULL, created INTEGER NOT NULL, reason TEXT NOT NULL,
        previous TEXT UNIQUE REFERENCES soc_acmi_block(id),
        released INTEGER, CHECK(first BETWEEN 1 AND last AND last<=999999)
    ) WITHOUT ROWID""")
    con.execute("""CREATE INDEX IF NOT EXISTS idx_soc_acmi_live_range
        ON soc_acmi_block(namespace,first,last) WHERE released IS NULL""")
    con.execute("CREATE INDEX IF NOT EXISTS idx_soc_acmi_contract_range ON soc_acmi_block(contract_id,created,id)")
    con.execute("""CREATE TRIGGER IF NOT EXISTS soc_acmi_block_collision BEFORE INSERT ON soc_acmi_block
        WHEN EXISTS (SELECT 1 FROM soc_acmi_block WHERE id=NEW.id OR previous=NEW.previous
          OR (namespace=NEW.namespace AND released IS NULL AND first<=NEW.last AND last>=NEW.first))
          OR NOT EXISTS (SELECT 1 FROM acmi_contracts c WHERE c.id=NEW.contract_id AND c.customer_id=NEW.customer_id)
        BEGIN SELECT RAISE(ABORT,'Overlapping allocation or invalid commercial association'); END""")
    con.execute("""CREATE TRIGGER IF NOT EXISTS soc_acmi_block_immutable BEFORE UPDATE ON soc_acmi_block
        WHEN OLD.released IS NOT NULL OR NEW.released IS NULL OR NEW.id IS NOT OLD.id
          OR NEW.contract_id IS NOT OLD.contract_id OR NEW.customer_id IS NOT OLD.customer_id
          OR NEW.namespace IS NOT OLD.namespace OR NEW.first IS NOT OLD.first OR NEW.last IS NOT OLD.last
          OR NEW.parity IS NOT OLD.parity OR NEW.actor IS NOT OLD.actor OR NEW.created IS NOT OLD.created
          OR NEW.reason IS NOT OLD.reason OR NEW.previous IS NOT OLD.previous
        BEGIN SELECT RAISE(ABORT,'ACMI number allocation history is immutable'); END""")
    con.execute("""CREATE TRIGGER IF NOT EXISTS soc_acmi_block_no_delete BEFORE DELETE ON soc_acmi_block
        BEGIN SELECT RAISE(ABORT,'ACMI number allocation history is permanent'); END""")
    con.execute("""CREATE TRIGGER IF NOT EXISTS soc_acmi_programme_guard BEFORE INSERT ON operational_programme_leg
        WHEN substr(NEW.mission_id,1,3)='PAC' AND EXISTS (
            SELECT 1 FROM soc_acmi_block WHERE namespace='PAC' AND released IS NULL
            AND CAST(substr(NEW.mission_id,4) AS INTEGER) BETWEEN first AND last)
        BEGIN SELECT RAISE(ABORT,'PAC mission number is reserved for ACMI'); END""")
    con.execute("""CREATE TRIGGER IF NOT EXISTS soc_acmi_ordinary_number_guard BEFORE INSERT ON soc_revision_number
        WHEN EXISTS (SELECT 1 FROM soc_acmi_block WHERE namespace=NEW.namespace AND released IS NULL
            AND NEW.number BETWEEN first AND last)
        BEGIN SELECT RAISE(ABORT,'SOC number is reserved for ACMI'); END""")


def live(con, contract=None):
    condition = "AND contract_id=?" if contract else ""
    return [dict(r) for r in con.execute(f"""SELECT * FROM soc_acmi_block WHERE released IS NULL
        {condition} ORDER BY namespace,first,id""", (contract,) if contract else ())]


def policy_rows(con, contract=None):
    """Generic reserved ranges for ordinary SOC checks, with no customer data."""
    return [dict(namespace=r["namespace"], first=r["first"], last=r["last"], parity="any",
                 reserved=1, customer="", label="ACMI allocation", id=None)
            for r in live(con) if r["contract_id"] != contract]


def _flight_parts(value):
    flight = str(value or "").strip().upper()
    if not NUMBER.fullmatch(flight):
        return ()
    return [(flight[:i], int(digits)) for i in range(2, min(8, len(flight) - 1) + 1)
            if flight[:i].isalnum() and 1 <= len(digits := flight[i:].lstrip(" -")) <= 6 and digits.isdigit()]


def reserved(con, flight):
    return any(con.execute("""SELECT 1 FROM soc_acmi_block WHERE namespace=? AND released IS NULL
        AND ? BETWEEN first AND last LIMIT 1""", (prefix, number)).fetchone()
        for prefix, number in _flight_parts(flight))


def pac_numbers(con):
    return {f"PAC{number}" for r in con.execute("""SELECT first,last FROM soc_acmi_block
        WHERE namespace='PAC' AND released IS NULL""") for number in range(r[0], r[1] + 1)}


def _known_uses(con, namespace, first, last, context):
    if namespace == "PAC":
        from programme_catalogue import EXCLUSIVE_DYNAMIC_NUMBERS
        if any(first <= end and last >= start for start, end in [
                (6000, 8999), *((r.start, r.stop - 1) for r in EXCLUSIVE_DYNAMIC_NUMBERS)]):
            raise ValueError("This block intersects an existing PAC dynamic allocation range. Choose an uncontested range outside it.")
    numbers = [f"{namespace}{n}" for n in range(first, last + 1)]
    names = set(numbers)
    concrete = sorted(names.intersection(context["routes"].keys() | context["missions"].keys()))
    if concrete:
        raise ValueError("An existing route or mission uses " + concrete[0] + ".")
    for table, column in (("live_missions","id"), ("urgent","id"), ("jobs","id"),
                          ("operational_programme_leg","mission_id"), ("pireps","flight_number"),
                          ("pireps","mission_id")):
        row = con.execute(f"""SELECT {column} FROM {table}
            WHERE {column} IN (SELECT value FROM json_each(?)) LIMIT 1""",
            (json.dumps(numbers),)).fetchone()
        if row:
            raise ValueError(f"An existing {table.replace('_',' ')} record uses {row[0]}.")
    historic = con.execute("""SELECT flight_number FROM pireps
        WHERE upper(substr(flight_number,1,?))=?
          AND ltrim(substr(flight_number,?),' -') NOT GLOB '*[^0-9]*'
          AND CAST(ltrim(substr(flight_number,?),' -') AS INTEGER) BETWEEN ? AND ? LIMIT 1""",
        (len(namespace), namespace, len(namespace)+1, len(namespace)+1, first, last)).fetchone()
    if historic:
        raise ValueError(f"An existing PIREP uses {historic[0]}.")
    for (serialized,) in con.execute("SELECT data FROM bookings WHERE json_valid(data)"):
        booking = json.loads(serialized)
        for flight in (booking.get("flight_number"), (booking.get("mission") or {}).get("id")):
            if any(prefix == namespace and first <= num <= last for prefix, num in _flight_parts(flight)):
                raise ValueError(f"An existing booking uses {flight}.")
    row = con.execute("""SELECT number FROM soc_revision_number WHERE namespace=?
        AND number BETWEEN ? AND ? LIMIT 1""", (namespace, first, last)).fetchone()
    if row:
        raise ValueError(f"An existing published or historical SOC revision uses {namespace}{row[0]}.")


def validate(con, contract, body, context, *, ignore=None):
    import schedules
    namespace = cal.namespace(body.get("namespace"))
    first = cal.bounded(body.get("first"), 1, 999999, "First number")
    last = cal.bounded(body.get("last"), first, min(first + MAX_BLOCK - 1, 999999), "Last number")
    parity = body.get("parity", "any")
    if parity not in ("any", "odd", "even"):
        raise ValueError("Choose any, odd or even number parity.")
    _known_uses(con, namespace, first, last, context)
    overlaps = [r for r in live(con) if r["id"] != ignore and r["namespace"] == namespace
                and r["first"] <= last and r["last"] >= first]
    if overlaps:
        r = overlaps[0]
        raise ValueError(f"An exclusive allocation already holds {namespace}{r['first']}–{namespace}{r['last']}.")
    if len(live(con, contract["id"])) >= MAX_OPEN_BLOCKS and not ignore:
        raise ValueError("Release an unused block before adding another allocation.")
    customer = con.execute("SELECT name FROM acmi_customers WHERE id=?", (contract["customer_id"],)).fetchone()[0]
    terms = dict(namespace=namespace, customer=customer, legs=[])
    ordinary = schedules.policies(con, include_acmi=False)
    choices = range(first, last + 1) if parity == "any" else (
        n for n in range(first, last + 1) if n % 2 == (parity == "odd"))
    checked = 0
    for number in choices:
        checked += 1
        if issue := schedules.number_problem(terms, number, ordinary, set()):
            raise ValueError(f"{namespace}{number} {issue}")
    if not checked:
        raise ValueError("This block has no numbers of the selected parity.")
    return dict(namespace=namespace, first=first, last=last, parity=parity)


def alternative(con, contract, body, context):
    """Return one checked range to review after a rejected allocation."""
    try:
        first = cal.bounded(body.get("first"), 1, 999999, "First number")
        last = cal.bounded(body.get("last"), first, min(first + MAX_BLOCK - 1, 999999), "Last number")
        namespace = cal.namespace(body.get("namespace"))
    except ValueError:
        return None
    width = last - first + 1
    candidate = max(last + 1, 10000) if namespace == "PAC" else last + 1
    for _ in range(4):
        try:
            return validate(con, contract, dict(body, first=candidate, last=candidate + width - 1), context)
        except ValueError:
            candidate += width
    return None


def block_for(blocks, namespace, number):
    for block in blocks:
        if (block["namespace"] == namespace and block["first"] <= number <= block["last"]
                and block["parity"] in ("any", "odd" if number % 2 else "even")):
            return block
    raise ValueError(f"{namespace}{number} is outside the contract's approved number blocks or parity.")


def change(con, contract, body, context, actor, now, reason):
    action = body.get("action")
    old = None
    if action in ("release", "amend"):
        old = next((r for r in live(con, contract["id"]) if r["id"] == body.get("block_id")), None)
        if not old:
            raise cal.Conflict("The current allocation could not be found.")
        if con.execute("SELECT 1 FROM acmi_prepared_sector WHERE block_id=? LIMIT 1", (old["id"],)).fetchone():
            raise ValueError("This allocation has retained plan references. Preserve the numbers for reconciliation.")
    if action not in ("allocate", "amend", "release"):
        raise ValueError("Choose allocate, amend or release.")
    proposed = validate(con, contract, body, context, ignore=old["id"] if old else None) if action != "release" else None
    if old:
        con.execute("UPDATE soc_acmi_block SET released=? WHERE id=?", (now, old["id"]))
    new = None
    if proposed:
        new = uuid4().hex
        con.execute("""INSERT INTO soc_acmi_block
            (id,contract_id,customer_id,namespace,first,last,parity,actor,created,reason,previous)
            VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (new, contract["id"], contract["customer_id"], *proposed.values(), actor, now, reason,
             old["id"] if old else None))
    import schedules
    schedules.changed(con)
    schedules.audit(con, None, actor, now, "acmi_number_" + action,
                    dict(contract_id=contract["id"], previous=old["id"] if old else None, allocation=new, reason=reason))
    return dict(id=new)
