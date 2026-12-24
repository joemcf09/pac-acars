"""Persistent, revisioned tour and rotation definitions."""
from contextlib import closing
import json
import re
import time


URGENT_NUMBERS = range(9410, 9500)
JOB_NUMBERS = range(9600, 10000)
# AOG and relief share the top of the live allocator's range.
EXCLUSIVE_DYNAMIC_NUMBERS = (range(8800, 9000), URGENT_NUMBERS, JOB_NUMBERS)
SCHEMA_VERSION = 2


class Conflict(ValueError):
    pass


def migrate(con):
    con.execute("CREATE TABLE IF NOT EXISTS operational_programme_schema(version INTEGER PRIMARY KEY)")
    if con.execute("SELECT version FROM operational_programme_schema WHERE version=?", (SCHEMA_VERSION,)).fetchone():
        return
    if not con.execute("SELECT 1 FROM operational_programme_schema WHERE version=1").fetchone():
        _migrate_catalogue(con)
        con.execute("INSERT INTO operational_programme_schema VALUES(1)")
    con.execute("""CREATE TABLE operational_programme_cache(
        singleton INTEGER PRIMARY KEY CHECK(singleton=1),
        generation INTEGER NOT NULL, legacy_pirep_max INTEGER NOT NULL)""")
    con.execute("""INSERT INTO operational_programme_cache
        SELECT 1,0,COALESCE(max(id),0) FROM pireps""")
    con.execute("""CREATE TRIGGER programme_generation AFTER UPDATE OF current_revision ON operational_programme
        WHEN NEW.current_revision IS NOT OLD.current_revision
        BEGIN UPDATE operational_programme_cache SET generation=generation+1 WHERE singleton=1; END""")
    con.execute("INSERT INTO operational_programme_schema VALUES(?)", (SCHEMA_VERSION,))


def _migrate_catalogue(con):
    con.execute("""CREATE TABLE IF NOT EXISTS operational_programme(
        id TEXT PRIMARY KEY, kind TEXT NOT NULL CHECK(kind IN ('tour','rotation')),
        created REAL NOT NULL, created_by TEXT NOT NULL, current_revision INTEGER,
        reserved_series INTEGER NOT NULL)""")
    con.execute("""CREATE TABLE IF NOT EXISTS operational_programme_revision(
        programme_id TEXT NOT NULL REFERENCES operational_programme(id), revision INTEGER NOT NULL,
        state TEXT NOT NULL CHECK(state IN ('draft','published','retired')),
        position INTEGER NOT NULL, terms TEXT NOT NULL CHECK(json_valid(terms)),
        actor TEXT NOT NULL, occurred REAL NOT NULL,
        PRIMARY KEY(programme_id,revision))""")
    columns={r[1] for r in con.execute("PRAGMA table_info(operational_programme)")}
    if 'current_revision' not in columns:
        con.execute("ALTER TABLE operational_programme ADD COLUMN current_revision INTEGER")
        con.execute("""UPDATE operational_programme SET current_revision=(SELECT max(revision)
            FROM operational_programme_revision WHERE programme_id=operational_programme.id AND state!='draft')""")
    con.execute("""CREATE TABLE IF NOT EXISTS operational_programme_audit(
        id INTEGER PRIMARY KEY, programme_id TEXT NOT NULL, revision INTEGER NOT NULL,
        action TEXT NOT NULL, actor TEXT NOT NULL, occurred REAL NOT NULL)""")
    con.execute("CREATE INDEX IF NOT EXISTS operational_programme_state ON operational_programme_revision(programme_id,state,revision)")
    con.execute("""CREATE TRIGGER IF NOT EXISTS programme_revision_immutable_update
        BEFORE UPDATE ON operational_programme_revision WHEN OLD.state!='draft'
        BEGIN SELECT RAISE(ABORT,'Published programme revisions are immutable'); END""")
    con.execute("""CREATE TRIGGER IF NOT EXISTS programme_revision_immutable_delete
        BEFORE DELETE ON operational_programme_revision WHEN OLD.state!='draft'
        BEGIN SELECT RAISE(ABORT,'Published programme revisions are immutable'); END""")
    con.execute("DROP TRIGGER IF EXISTS programme_identity_immutable")
    con.execute("""CREATE TRIGGER programme_identity_immutable
        BEFORE UPDATE OF id,kind,reserved_series ON operational_programme
        BEGIN SELECT RAISE(ABORT,'Programme identity is immutable'); END""")
    con.execute("""CREATE TRIGGER IF NOT EXISTS programme_audit_immutable_update
        BEFORE UPDATE ON operational_programme_audit
        BEGIN SELECT RAISE(ABORT,'Programme audit is immutable'); END""")
    con.execute("""CREATE TRIGGER IF NOT EXISTS programme_audit_immutable_delete
        BEFORE DELETE ON operational_programme_audit
        BEGIN SELECT RAISE(ABORT,'Programme audit is immutable'); END""")
    con.execute("""CREATE TABLE operational_programme_leg(
        mission_id TEXT PRIMARY KEY NOT NULL,
        programme_id TEXT NOT NULL REFERENCES operational_programme(id),
        leg INTEGER NOT NULL, origin TEXT NOT NULL, destination TEXT NOT NULL,
        UNIQUE(programme_id, leg))""")
    for operation in ("UPDATE", "DELETE"):
        con.execute(f"""CREATE TRIGGER programme_leg_no_{operation} BEFORE {operation} ON operational_programme_leg
            BEGIN SELECT RAISE(ABORT,'Reserved programme leg is immutable'); END""")

    if not con.execute("SELECT 1 FROM operational_programme LIMIT 1").fetchone():
        import programme_seed
        now = time.time()
        for kind, items in (("tour", programme_seed.tours()), ("rotation", programme_seed.rotations())):
            for position, item in enumerate(items):
                con.execute("""INSERT INTO operational_programme
                    (id,kind,created,created_by,current_revision,reserved_series) VALUES(?,?,?,?,?,?)""",
                    (item["id"], kind, now, "migration", 1, item["series"]))
                con.execute("INSERT INTO operational_programme_revision VALUES(?,1,'published',?,?,?,?)",
                            (item["id"], position, json.dumps(item, allow_nan=False), "migration", now))
                con.execute("""INSERT INTO operational_programme_audit
                    (programme_id,revision,action,actor,occurred) VALUES(?,1,'seed','migration',?)""",
                    (item["id"], now))
    for item in catalogue(con):
        reserve_legs(con, item, item["legs"])


def mission_ids(series, count):
    return [f"PAC{series + leg}" for leg in range(1, count + 1)]


def reserve_legs(con, item, stops):
    if con.execute("SELECT 1 FROM operational_programme_leg WHERE programme_id=?", (item["id"],)).fetchone():
        return
    con.executemany("INSERT INTO operational_programme_leg VALUES(?,?,?,?,?)", [
        (mid, item["id"], leg, stops[leg - 1], stops[leg])
        for leg, mid in enumerate(mission_ids(item["series"], len(stops) - 1), 1)
    ])


def is_reserved(con, mid):
    return con.execute("SELECT 1 FROM operational_programme_leg WHERE mission_id=?", (mid,)).fetchone() is not None


def require_current_offer(con, mission):
    kind = "tour" if mission.get("tour") else "rotation" if mission.get("rotation") else None
    if not kind:
        return
    current = con.execute("""SELECT p.id,p.kind,r.state,r.revision FROM operational_programme_leg l
        JOIN operational_programme p ON p.id=l.programme_id
        JOIN operational_programme_revision r ON r.programme_id=p.id AND r.revision=p.current_revision
        WHERE l.mission_id=?""", (mission["id"],)).fetchone()
    if current is None or tuple(current) != (mission[kind], kind, "published", mission.get("programme_revision")):
        raise Conflict("This tour or rotation changed while planning. Refresh the mission board.")


def booking_terms(db, mission, kind):
    if "programme_bonus" in mission:
        return mission["programme_name"], mission["programme_bonus"]
    # Bookings from before versioning were always made against the original terms.
    with closing(db()) as con:
        row = con.execute("""SELECT terms FROM operational_programme_revision
            WHERE programme_id=? AND state='published' ORDER BY revision LIMIT 1""", (mission[kind],)).fetchone()
    terms = json.loads(row[0]) if row else {}
    return terms.get("name", mission[kind]), terms.get("bonus", 0)


def catalogue(con, include_drafts=False):
    latest = "(SELECT max(revision) FROM operational_programme_revision WHERE programme_id=p.id)" if include_drafts else "p.current_revision"
    predicate = "" if include_drafts else "AND r.state!='draft'"
    rows = con.execute(f"""SELECT p.id,p.kind,p.reserved_series,r.revision,r.state,r.position,r.terms,seed.terms
        FROM operational_programme p JOIN operational_programme_revision r ON r.programme_id=p.id
        LEFT JOIN operational_programme_revision seed ON seed.programme_id=p.id
            AND seed.revision=1 AND seed.actor='migration' AND p.kind='tour'
        WHERE r.revision={latest}
        {predicate} ORDER BY r.position,p.id""").fetchall()
    result=[]
    for r in rows:
        terms=json.loads(r[6])
        terms.update(id=r[0], kind=r[1], series=r[2], revision=r[3], state=r[4], position=r[5])
        if r[7]:
            # Seed tours used a different runway/range policy. Keep their
            # original permitted types when staff make descriptive edits.
            terms["legacy_aircraft"] = json.loads(r[7])["aircraft"]
        result.append(terms)
    return result


def references(con, item):
    ids = mission_ids(item['series'], len(item['legs']) - 1)
    marks = ','.join('?' for _ in ids)
    return bool(con.execute(f"SELECT 1 FROM bookings WHERE json_extract(data,'$.mission.id') IN ({marks}) LIMIT 1", ids).fetchone() or
                con.execute(f"SELECT 1 FROM pireps WHERE mission_id IN ({marks}) LIMIT 1", ids).fetchone())


def occupied_numbers(con, context, programme_id=None):
    """Sources of permanent or current ownership, excluding this programme's own records."""
    owned = {row[0] for row in con.execute(
        "SELECT mission_id FROM operational_programme_leg WHERE programme_id IS ?", (programme_id,))}
    import acmi_numbers
    busy = set(context["ROUTES"]) | set(context["MISSIONS"]) | acmi_numbers.pac_numbers(con)
    busy.update(f"PAC{n}" for numbers in EXCLUSIVE_DYNAMIC_NUMBERS for n in numbers if f"PAC{n}" not in owned)
    for table in ("live_missions", "jobs", "urgent"):
        busy.update(row[0] for row in con.execute(f"SELECT id FROM {table}"))
    busy.update(row[0] for row in con.execute(
        "SELECT mission_id FROM operational_programme_leg WHERE programme_id IS NOT ?", (programme_id,)))
    busy.update(row[0] for row in con.execute("""SELECT DISTINCT p.mission_id FROM pireps p
        LEFT JOIN operational_programme_leg l ON l.mission_id=p.mission_id AND l.programme_id=?
        LEFT JOIN operational_programme o ON o.id=l.programme_id
        WHERE l.mission_id IS NULL OR p.category IS NOT
            CASE o.kind WHEN 'tour' THEN 'Tour' ELSE 'Rotation' END
            OR (p.dep IS NOT NULL AND p.dep!=l.origin)
            OR COALESCE(NULLIF(p.planned_arr,''),p.arr,l.destination)!=l.destination""", (programme_id,)))
    busy.update(row[0] for row in con.execute("""SELECT json_extract(b.data,'$.mission.id') AS mid
        FROM bookings b LEFT JOIN operational_programme_leg l
            ON l.mission_id=json_extract(b.data,'$.mission.id') AND l.programme_id=?
        LEFT JOIN operational_programme p ON p.id=l.programme_id
        WHERE json_valid(b.data) AND mid IS NOT NULL AND (
            l.mission_id IS NULL OR json_extract(b.data,'$.mission.'||p.kind) IS NOT p.id
            OR json_extract(b.data,'$.mission.origin.icao') IS NOT l.origin
            OR json_extract(b.data,'$.mission.destination.icao') IS NOT l.destination)""", (programme_id,)))
    return busy


def require_available_numbers(con, context, item, stops):
    collisions = set(mission_ids(item["series"], len(stops)-1)) & occupied_numbers(con, context, item["id"])
    if collisions:
        raise ValueError("Mission number collision: " + ", ".join(sorted(collisions)))


def available_series(count, busy):
    for series in range(8000, 10000 - count):
        if busy.isdisjoint(mission_ids(series, count)):
            return series
    return None


def definition_terms(row):
    fields = ("name", "description", "bonus", "legs")
    fields += ("aircraft",) if row["kind"] == "tour" else ("types", "cargo")
    return {field: row[field] for field in fields}


def validate(item, terms, context, con, publishing=False):
    kind = item.get("kind")
    if kind not in ("tour", "rotation"):
        raise ValueError("Choose Tour or Rotation.")
    aircraft_field = "aircraft" if kind == "tour" else "types"
    fields = {"name", "description", "bonus", "legs", aircraft_field}
    if kind == "rotation":
        fields.add("cargo")
    if not isinstance(terms, dict) or terms.keys() != fields:
        raise ValueError("Supply only the required programme definition fields.")
    terms = dict(terms)
    for field, limit in (("name", 100), ("description", 1000)):
        value = terms[field]
        if not isinstance(value, str) or not value.strip() or len(value) > limit:
            raise ValueError(f"Enter a {field} of 1 to {limit} characters.")
        terms[field] = value.strip()
    bonus = terms["bonus"]
    if type(bonus) is not int or not 0 <= bonus <= 100000:
        raise ValueError("Bonus must be a whole number from 0 to 100000.")
    stops = terms["legs"]
    if not isinstance(stops, list) or not 3 <= len(stops) <= 30:
        raise ValueError("Enter 3 to 30 ordered airport stops.")
    if any(not isinstance(code, str) or not re.fullmatch(r"[A-Z0-9]{4}", code)
           or not context["airport_obj"](code) for code in stops):
        raise ValueError("Every stop must be a valid PAC airport ICAO.")
    if any(a == b for a, b in zip(stops, stops[1:])):
        raise ValueError("Consecutive airport stops must be different.")
    series = item.get("series")
    if type(series) is not int or series < 6000 or series + len(stops) - 1 > 9999:
        raise ValueError("The mission-number series must generate PAC6001 through PAC9999.")
    aircraft = terms[aircraft_field]
    fleet = context["programme_fleet"]()
    if (not isinstance(aircraft, list) or not aircraft
            or any(not isinstance(code, str) or code not in fleet for code in aircraft)
            or len(set(aircraft)) != len(aircraft)):
        raise ValueError("Select distinct aircraft types currently in the fleet.")
    if kind == "rotation":
        if stops[0] != stops[-1]:
            raise ValueError("A rotation must end at its starting airport.")
        cargo = terms["cargo"]
        if (not isinstance(cargo, list) or len(cargo) != len(stops)-1
                or any(not isinstance(text, str) or not text.strip() or len(text) > 250
                       or "\n" in text or "\r" in text for text in cargo)):
            raise ValueError("Enter one nonempty cargo description of up to 250 characters per sector.")
        terms["cargo"] = [text.strip() for text in cargo]
    if publishing:
        import va
        if any(fleet[code].get("retired") for code in aircraft):
            raise ValueError("Remove retired aircraft types before publishing.")
        if not va.programme_aircraft(stops, aircraft, legacy_aircraft=item.get("legacy_aircraft", ()), fleet=fleet):
            raise ValueError("At least one active aircraft type must be able to operate every sector.")
        require_available_numbers(con, context, item, stops)
    return terms
