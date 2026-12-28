"""SOC reservations for unscheduled Otto positioning and cargo sectors."""
import re
from secrets import choice
from uuid import uuid4

from programme_catalogue import EXCLUSIVE_DYNAMIC_NUMBERS

PURPOSE = "Unscheduled Positioning and Ferry"
DEFAULT_FIRST, DEFAULT_LAST = 5800, 5899
DRAFT_TTL = 7200


def migrate(con):
    con.execute("""CREATE TABLE IF NOT EXISTS soc_positioning_number(
        number INTEGER PRIMARY KEY, block INTEGER NOT NULL REFERENCES soc_number_block(id),
        draft TEXT NOT NULL, actor TEXT NOT NULL, asset TEXT NOT NULL,
        origin TEXT NOT NULL, destination TEXT NOT NULL, expires REAL,
        UNIQUE(draft,origin,destination))""")
    con.execute("CREATE INDEX IF NOT EXISTS soc_positioning_owner ON soc_positioning_number(actor,asset,expires)")


def occupied(con, context):
    values = set()
    for key in ("ROUTES","MISSIONS","routes","missions"):
        values.update(context.get(key,{}) or ())
    values.update(row[0] for row in con.execute("SELECT mission_id FROM operational_programme_leg"))
    values.update(row[0] for row in con.execute("SELECT 'PAC'||number FROM soc_revision_number WHERE namespace='PAC'"))
    numeric_drafts = {row[0] for row in con.execute("""SELECT CAST(n.value AS INTEGER) FROM soc_service s
        JOIN json_each(json_extract(s.draft,'$.numbers')) n WHERE json_extract(s.draft,'$.namespace')='PAC'""") if row[0]}
    values.update(row[0] for row in con.execute("SELECT flight_number FROM otto_flights WHERE status IN ('Committed','Enroute','Settling')"))
    values.update(row[0] for row in con.execute("SELECT json_extract(data,'$.flight_number') FROM bookings"))
    return numeric_drafts | {int(match[1]) for value in values if isinstance(value,str)
                             and (match:=re.fullmatch(r"PAC(\d+)",value.upper()))}


def describe_blocks(con, blocks, context, now):
    for item in blocks:
        if item["namespace"] != "PAC" or not item["reserved"] or item["label"] != PURPOSE:
            continue
        eligible = eligible_numbers(item)
        reservations = list(con.execute("""SELECT r.number, r.expires, f.status
            FROM soc_positioning_number r LEFT JOIN otto_flights f
                ON f.flight_number='PAC'||r.number AND f.status IN ('Committed','Enroute','Settling')
            WHERE r.block=? AND (r.expires IS NULL OR r.expires>?)""", (item["id"],now)))
        busy = occupied(con,context) | {row["number"] for row in reservations}
        item["positioning_capacity"] = len(eligible)
        item["positioning_available"] = len(eligible - busy)
        item["positioning_drafts"] = sum(row["expires"] is not None for row in reservations)
        item["positioning_upcoming"] = sum(row["status"] == "Committed" for row in reservations)
        item["positioning_active"] = sum(row["status"] in ("Enroute","Settling") for row in reservations)
    return blocks


def eligible_numbers(pool):
    if not 1 <= pool["first"] <= pool["last"] <= 9999 or pool["last"] - pool["first"] >= 500:
        return set()
    return {number for number in range(pool["first"],pool["last"]+1)
            if pool["parity"] in ("any","odd" if number%2 else "even")}


def block(con, context, actor, now):
    import schedules
    blocks = schedules.policies(con)
    found = [b for b in blocks if b["namespace"]=="PAC" and b["reserved"] and b["label"]==PURPOSE]
    if len(found)>1:
        raise ValueError("SOC has multiple positioning blocks. Select one in SOC policy.")
    blocked = occupied(con,context)
    protected = [b for b in blocks if b["namespace"]=="PAC" and b["reserved"] and b not in found]
    if found:
        selected = found[0]
    else:
        selected = dict(id=None,first=DEFAULT_FIRST,last=DEFAULT_LAST,parity="any")
        if any(n in blocked for n in range(DEFAULT_FIRST,DEFAULT_LAST+1)):
            raise ValueError("PAC5800–5899 overlaps an existing assignment. Configure a positioning block in SOC policy.")
    first,last = selected["first"],selected["last"]
    if not 1 <= first <= last <= 9999 or last-first>=500 or any(
            first<=b["last"] and last>=b["first"] for b in protected) or any(
                6000 <= n < 9000 or any(n in span for span in EXCLUSIVE_DYNAMIC_NUMBERS)
                for n in range(first,last+1)):
        raise ValueError("The SOC positioning block conflicts with a protected number range.")
    if selected["id"] is None:
        selected["id"] = con.execute("""INSERT INTO soc_number_block(namespace,first,last,reserved,parity,customer,label)
            VALUES('PAC',?,?,1,'any','',?)""",(first,last,PURPOSE)).lastrowid
        schedules.changed(con)
        schedules.audit(con,None,actor,now,"positioning_number_block",dict(first=first,last=last,label=PURPOSE))
    return selected,blocked


def reserve(con, context, actor, asset, pairs, now):
    """Allocate for one uncommitted itinerary under the caller's writer transaction."""
    import schedules
    if not pairs or len(pairs)!=len(set(pairs)):
        raise ValueError("Positioning sectors must have distinct directional airport pairs.")
    pool,blocked=block(con,context,actor,now)
    con.execute("DELETE FROM soc_positioning_number WHERE expires IS NOT NULL AND expires<=?",(now,))
    existing = list(con.execute("""SELECT * FROM soc_positioning_number WHERE actor=? AND asset=? AND expires IS NOT NULL
                                  ORDER BY draft,number""",(actor,asset)))
    prior = {(row["origin"],row["destination"]):row for row in existing}
    if any(row["block"]!=pool["id"] or row["number"] in blocked or not pool["first"]<=row["number"]<=pool["last"] for row in existing):
        raise ValueError("SOC numbering policy or occupancy changed. Discard the current draft and plan again.")
    draft = existing[0]["draft"] if existing else uuid4().hex
    for pair,row in prior.items():
        if pair not in pairs:
            con.execute("DELETE FROM soc_positioning_number WHERE number=?",(row["number"],))
            schedules.audit(con,None,actor,now,"positioning_number_released",dict(draft=draft,number=row["number"]))
    busy = {row[0] for row in con.execute("SELECT number FROM soc_positioning_number")} | blocked
    available = sorted(eligible_numbers(pool) - busy)
    numbers = []
    for pair in pairs:
        if pair in prior:
            number = prior[pair]["number"]
        else:
            if not available:
                raise ValueError("The SOC positioning number block has no available numbers.")
            number=choice(available)
            available.remove(number)
            con.execute("INSERT INTO soc_positioning_number VALUES(?,?,?,?,?,?,?,?)",
                        (number,pool["id"],draft,actor,asset,*pair,now+DRAFT_TTL))
            schedules.audit(con,None,actor,now,"positioning_number_reserved",dict(draft=draft,number=number))
        numbers.append(number)
    con.execute("UPDATE soc_positioning_number SET expires=? WHERE draft=?",(now+DRAFT_TTL,draft))
    return draft,numbers


def validate(con, route, now):
    rows = list(con.execute("""SELECT * FROM soc_positioning_number
                WHERE draft=? AND actor=? AND asset=? AND expires>?""",(route["id"],route["actor"],route["asset_id"],now)))
    recorded = {(r["origin"],r["destination"],f"PAC{r['number']}") for r in rows}
    expected = {(s["origin"],s["destination"],s["flight_number"]) for s in route["sectors"]}
    if recorded!=expected:
        raise ValueError("The SOC flight number reservation expired or changed. Plan the itinerary again.")


def commit(con, draft, actor, now):
    import schedules
    con.execute("UPDATE soc_positioning_number SET expires=NULL WHERE draft=? AND actor=?",(draft,actor))
    schedules.audit(con,None,actor,now,"positioning_numbers_committed",dict(draft=draft))


def release(con, draft, actor, now, *, number=None, uncommitted=False):
    import schedules
    query = """DELETE FROM soc_positioning_number WHERE draft=? AND (? IS NULL OR number=?)
               AND (?=0 OR (actor=? AND expires IS NOT NULL))"""
    if con.execute(query,(draft,number,number,int(uncommitted),actor)).rowcount:
        schedules.audit(con,None,actor,now,"positioning_numbers_released",dict(draft=draft,number=number))
