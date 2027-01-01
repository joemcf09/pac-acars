"""Staff schedule storage and transactional publication. Operational tables are read-only."""

from collections import defaultdict
from contextlib import closing
from datetime import date, datetime, timedelta
from functools import lru_cache
import hashlib
import json
import sqlite3
import time
from itertools import chain, groupby
from uuid import uuid4

import acmi
import acmi_fleet
import acmi_numbers
import schedule_calendar as cal
import schedule_operations as dated
import worker_health
from programme_catalogue import EXCLUSIVE_DYNAMIC_NUMBERS


SCHEMA_VERSION = 6
HISTORY_LIMIT = 100
PREVIEW_LIMIT = 100
MAX_ROTATION_WARNINGS = 90 * cal.MAX_LEGS
_maintenance_failed = False
TIMETABLE_INTERVAL_S = 300
MAINTENANCE_RETRY_S = 60
OTTO_INTERVAL_S = 15
WORKER_HEALTH = {}


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def signature(value):
    return hashlib.sha256(encode(value).encode("utf-8")).hexdigest()


def migrate(con):
    """The caller owns PAC's startup transaction."""
    con.execute("CREATE TABLE IF NOT EXISTS soc_schema(version INTEGER PRIMARY KEY)")
    if con.execute("SELECT 1 FROM soc_schema WHERE version=?", (SCHEMA_VERSION,)).fetchone():
        return
    if not con.execute("SELECT 1 FROM soc_schema WHERE version=1").fetchone():
        _migrate_v1(con)
    if not con.execute("SELECT 1 FROM soc_schema WHERE version=2").fetchone():
        _migrate_v2(con)
    if not con.execute("SELECT 1 FROM soc_schema WHERE version=3").fetchone():
        _migrate_v3(con)
    con.execute("""CREATE TABLE IF NOT EXISTS soc_legacy_migration(
        source TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, service TEXT NOT NULL,
        actor TEXT NOT NULL, at INTEGER NOT NULL) WITHOUT ROWID""")
    con.execute("""CREATE TABLE IF NOT EXISTS soc_model_policy(id INTEGER PRIMARY KEY CHECK(id=1),
                    default_model TEXT NOT NULL, allow_advanced INTEGER NOT NULL)""")
    con.execute("INSERT OR IGNORE INTO soc_model_policy VALUES(1,'advanced',1)")
    con.execute("INSERT OR IGNORE INTO soc_schema VALUES(4)")
    if "number_source" not in {r[1] for r in con.execute("PRAGMA table_info(soc_legacy_migration)")}:
        con.execute("ALTER TABLE soc_legacy_migration ADD COLUMN number_source INTEGER NOT NULL DEFAULT 0")
        # Earlier mapping confirmations only linked existing publications. They
        # did not establish a migration-origin number exception.
        con.execute("""UPDATE soc_legacy_migration AS m SET number_source=1 WHERE NOT EXISTS (
            SELECT 1 FROM soc_audit a WHERE a.service=m.service AND a.action='legacy_mapping_confirmed'
            AND a.at=m.at AND json_extract(a.detail,'$.source')=m.source)""")
    con.execute("INSERT OR IGNORE INTO soc_schema VALUES(5)")
    import soc_positioning_numbers
    soc_positioning_numbers.migrate(con)
    con.execute("INSERT INTO soc_schema VALUES(6)")


def _migrate_v3(con):
    con.execute("""CREATE TABLE soc_cancellation(
        id TEXT PRIMARY KEY, service TEXT NOT NULL, service_day TEXT NOT NULL, leg INTEGER NOT NULL,
        rev INTEGER NOT NULL, flight TEXT NOT NULL, origin TEXT NOT NULL, destination TEXT NOT NULL,
        dep INTEGER NOT NULL, arr INTEGER NOT NULL, cancelled_at INTEGER NOT NULL, reason TEXT NOT NULL,
        source TEXT NOT NULL, pilot_id TEXT, aircraft TEXT, airframe TEXT) WITHOUT ROWID""")
    con.execute("CREATE INDEX soc_cancellation_departure ON soc_cancellation(dep,id)")
    con.execute("CREATE INDEX soc_cancellation_service ON soc_cancellation(service,dep DESC,id)")
    con.execute("INSERT INTO soc_schema VALUES(3)")


def _migrate_v2(con):
    con.execute("""CREATE TABLE soc_import_source(
        source_key TEXT NOT NULL, service TEXT NOT NULL REFERENCES soc_service(id),
        PRIMARY KEY(source_key,service)) WITHOUT ROWID""")
    con.execute("CREATE INDEX soc_import_service ON soc_import_source(service)")
    con.execute("CREATE TABLE soc_draft_generation(id INTEGER PRIMARY KEY CHECK(id=1), epoch INTEGER NOT NULL)")
    con.execute("INSERT INTO soc_draft_generation VALUES(1,0)")
    for operation in ("INSERT", "UPDATE OF draft", "DELETE"):
        name = operation.split()[0].lower()
        con.execute(f"""CREATE TRIGGER soc_draft_generation_{name} AFTER {operation} ON soc_service
                       BEGIN UPDATE soc_draft_generation SET epoch=epoch+1 WHERE id=1; END""")
    con.execute("INSERT INTO soc_schema VALUES(2)")


def _migrate_v1(con):
    statements = (
        """CREATE TABLE soc_generation(
            id INTEGER PRIMARY KEY CHECK(id=1), epoch INTEGER NOT NULL, covered_through TEXT)""",
        """CREATE TABLE soc_airport_zone(
            airport TEXT PRIMARY KEY NOT NULL, zone TEXT NOT NULL)""",
        """CREATE TABLE soc_number_block(
            id INTEGER PRIMARY KEY, namespace TEXT NOT NULL, first INTEGER NOT NULL,
            last INTEGER NOT NULL CHECK(last>=first), reserved INTEGER NOT NULL CHECK(reserved IN (0,1)),
            parity TEXT NOT NULL CHECK(parity IN ('any','odd','even')), customer TEXT NOT NULL,
            label TEXT NOT NULL)""",
        "CREATE INDEX soc_number_policy ON soc_number_block(namespace, first, last)",
        """CREATE TABLE soc_service(
            id TEXT PRIMARY KEY NOT NULL, version INTEGER NOT NULL, draft TEXT CHECK(json_valid(draft)),
            updated_at INTEGER NOT NULL, updated_by TEXT NOT NULL)""",
        """CREATE TABLE soc_revision(
            service TEXT NOT NULL REFERENCES soc_service(id), rev INTEGER NOT NULL,
            effective TEXT NOT NULL, end_day TEXT NOT NULL,
            state TEXT NOT NULL CHECK(state IN ('published','retired')),
            terms TEXT NOT NULL CHECK(json_valid(terms)), release TEXT NOT NULL CHECK(json_valid(release)),
            actor TEXT NOT NULL, at INTEGER NOT NULL, reason TEXT NOT NULL,
            PRIMARY KEY(service, rev)) WITHOUT ROWID""",
        "CREATE INDEX soc_revision_dates ON soc_revision(effective, end_day, state)",
        """CREATE TABLE soc_revision_number(
            namespace TEXT NOT NULL, number INTEGER NOT NULL, service TEXT NOT NULL, rev INTEGER NOT NULL,
            PRIMARY KEY(namespace, number, service, rev),
            FOREIGN KEY(service, rev) REFERENCES soc_revision(service, rev)) WITHOUT ROWID""",
        """CREATE TABLE soc_sector(
            id TEXT PRIMARY KEY NOT NULL, service TEXT NOT NULL, service_day TEXT NOT NULL, leg INTEGER NOT NULL,
            rev INTEGER NOT NULL, namespace TEXT NOT NULL, number INTEGER NOT NULL,
            origin TEXT NOT NULL, destination TEXT NOT NULL, dep INTEGER NOT NULL, arr INTEGER NOT NULL CHECK(arr>dep),
            dep_local TEXT, arr_local TEXT, types TEXT NOT NULL CHECK(json_valid(types)),
            state TEXT NOT NULL CHECK(state IN ('planned','withdrawn')),
            UNIQUE(service, service_day, leg),
            FOREIGN KEY(service, rev) REFERENCES soc_revision(service, rev))""",
        "CREATE INDEX soc_sector_departures ON soc_sector(dep,id)",
        "CREATE INDEX soc_sector_origin ON soc_sector(origin,dep,id)",
        "CREATE INDEX soc_sector_destination ON soc_sector(destination,arr,id)",
        "CREATE INDEX soc_sector_number ON soc_sector(namespace,number,dep,id)",
        """CREATE TABLE soc_rotation(
            id TEXT PRIMARY KEY NOT NULL, version INTEGER NOT NULL, terms TEXT NOT NULL CHECK(json_valid(terms)),
            updated_by TEXT NOT NULL, updated_at INTEGER NOT NULL)""",
        """CREATE TABLE soc_audit(
            id INTEGER PRIMARY KEY, service TEXT, actor TEXT NOT NULL, at INTEGER NOT NULL,
            action TEXT NOT NULL, detail TEXT NOT NULL CHECK(json_valid(detail)))""",
        "CREATE INDEX soc_audit_service ON soc_audit(service,id DESC)",
        """CREATE TABLE soc_command(
            actor TEXT NOT NULL, command TEXT NOT NULL, result TEXT NOT NULL CHECK(json_valid(result)),
            PRIMARY KEY(actor, command)) WITHOUT ROWID""",
        """CREATE TRIGGER soc_revision_parent BEFORE INSERT ON soc_revision
            WHEN NOT EXISTS(SELECT 1 FROM soc_service WHERE id=NEW.service)
            BEGIN SELECT RAISE(ABORT,'Unknown schedule service'); END""",
        """CREATE TRIGGER soc_number_parent BEFORE INSERT ON soc_revision_number
            WHEN NOT EXISTS(SELECT 1 FROM soc_revision WHERE service=NEW.service AND rev=NEW.rev)
            BEGIN SELECT RAISE(ABORT,'Unknown schedule revision'); END""",
        """CREATE TRIGGER soc_sector_parent BEFORE INSERT ON soc_sector
            WHEN NOT EXISTS(SELECT 1 FROM soc_revision WHERE service=NEW.service AND rev=NEW.rev)
            BEGIN SELECT RAISE(ABORT,'Unknown sector revision'); END""",
        """CREATE TRIGGER soc_sector_identity BEFORE UPDATE ON soc_sector
            WHEN OLD.id!=NEW.id OR OLD.service!=NEW.service OR OLD.service_day!=NEW.service_day OR OLD.leg!=NEW.leg
              OR NOT EXISTS(SELECT 1 FROM soc_revision WHERE service=NEW.service AND rev=NEW.rev)
            BEGIN SELECT RAISE(ABORT,'Invalid change to sector identity or revision'); END""",
        """CREATE TRIGGER soc_service_keep BEFORE DELETE ON soc_service
            WHEN EXISTS(SELECT 1 FROM soc_revision WHERE service=OLD.id)
            BEGIN SELECT RAISE(ABORT,'Published schedule services are retained'); END""",
    )
    for sql in statements:
        con.execute(sql)
    for table in ("soc_revision", "soc_revision_number", "soc_audit", "soc_command"):
        for action in ("UPDATE", "DELETE"):
            con.execute(f"""CREATE TRIGGER {table}_retain_{action} BEFORE {action} ON {table}
                          BEGIN SELECT RAISE(ABORT,'Schedule history is retained'); END""")
    con.execute("""CREATE TRIGGER soc_sector_retain BEFORE DELETE ON soc_sector
                   BEGIN SELECT RAISE(ABORT,'Scheduled sectors are retained'); END""")
    con.execute("INSERT INTO soc_generation VALUES(1,0,NULL)")
    con.executemany("INSERT INTO soc_airport_zone VALUES(?,?)", cal.INITIAL_ZONES.items())
    con.execute("INSERT INTO soc_schema VALUES(1)")


def generation(con):
    row = con.execute("SELECT epoch, covered_through FROM soc_generation WHERE id=1").fetchone()
    return row["epoch"], row["covered_through"]


def changed(con, *, coverage=None):
    con.execute("UPDATE soc_generation SET epoch=epoch+1, covered_through=COALESCE(?,covered_through) WHERE id=1",
                (coverage,))


def audit(con, service, actor, now, action, detail):
    con.execute("INSERT INTO soc_audit(service,actor,at,action,detail) VALUES(?,?,?,?,?)",
                (service, actor, now, action, encode(detail)))


def draft(con, service, expected):
    row = con.execute("SELECT * FROM soc_service WHERE id=?", (service,)).fetchone()
    if row is None or type(expected) is not int or row["version"] != expected:
        raise cal.Conflict("The schedule changed. Reload the schedule before continuing.")
    return row


def model_policy(con):
    row = con.execute("SELECT default_model,allow_advanced FROM soc_model_policy WHERE id=1").fetchone()
    return dict(default_scheduling_model=row[0], allow_new_advanced=bool(row[1]))


def check_model_policy(con, terms, service):
    if cal.model(terms) != "advanced" or model_policy(con)["allow_new_advanced"]:
        return
    previous = con.execute("SELECT terms FROM soc_revision WHERE service=? ORDER BY rev DESC LIMIT 1",
                           (service,)).fetchone() if service else None
    if not previous or cal.model(json.loads(previous[0])) != "advanced":
        raise ValueError("New Advanced services are disabled in Scheduling policy.")


def schedule_labels(con, field):
    if field not in ("group", "category"):
        raise ValueError("Unknown schedule label.")
    values = con.execute(f"""SELECT DISTINCT trim(json_extract(terms,'$.{field}')) FROM (
        SELECT draft AS terms FROM soc_service WHERE draft IS NOT NULL
        UNION ALL
        SELECT r.terms FROM soc_revision r WHERE r.rev=(
            SELECT MAX(p.rev) FROM soc_revision p WHERE p.service=r.service))
        ORDER BY 1 COLLATE NOCASE,1""")
    labels = {}
    for (value,) in values:
        if value:
            labels.setdefault(value.casefold(), value)
    return labels


def save_draft(con, actor, now, terms, service=None, expected=None, *, normalize_group=True, csv_source=None):
    check_model_policy(con, terms, service)
    acmi.validate_soc_association(con, terms)
    terms = dict(terms, scheduling_model=cal.model(terms))
    if normalize_group and (group := terms.get("group")):
        terms["group"] = schedule_labels(con, "group").get(group.casefold(), group)
    if service is None:
        service, version = uuid4().hex, 1
        con.execute("INSERT INTO soc_service VALUES(?,?,?,?,?)", (service, version, encode(terms), now, actor))
    else:
        version = draft(con, service, expected)["version"] + 1
        con.execute("UPDATE soc_service SET draft=?,version=?,updated_at=?,updated_by=? WHERE id=?",
                    (encode(terms), version, now, actor, service))
    detail = dict(version=version)
    if csv_source:
        detail["csv_import"] = dict(csv_source, resolved=_import_signature(terms))
    audit(con, service, actor, now, "draft", detail)
    return dict(id=service, version=version)


def draft_generation(con):
    return con.execute("SELECT epoch FROM soc_draft_generation WHERE id=1").fetchone()[0]


def discard_drafts(con, selected, actor, now):
    records = [(row["id"], draft(con, row["id"], row["version"])) for row in selected]
    if any(row["draft"] is None for _, row in records):
        raise cal.Conflict("Only an unpublished draft or revision can be discarded.")
    discarded = []
    for service, row in records:
        terms = json.loads(row["draft"])
        published = con.execute("SELECT MAX(rev) FROM soc_revision WHERE service=?", (service,)).fetchone()[0]
        if published:
            con.execute("UPDATE soc_service SET draft=NULL,version=version+1,updated_by=?,updated_at=? WHERE id=?",
                        (actor, now, service))
        else:
            con.execute("DELETE FROM soc_import_source WHERE service=?", (service,))
            con.execute("DELETE FROM soc_service WHERE id=?", (service,))
        result = dict(id=service, name=terms["name"], retained_revision=published)
        audit(con, service, actor, now, "discard_draft", dict(result, version=row["version"]))
        discarded.append(result)
    return discarded


def _import_signature(terms):
    # Grouping/row order, line endings and JSON formatting are not service identity.
    exceptions = [dict(item, timings=sorted(item["timings"], key=lambda timing: timing["sector"]))
                  if "timings" in item else item for item in terms["exceptions"]]
    return signature(dict(terms, scheduling_model=cal.model(terms), exceptions=sorted(exceptions, key=lambda item: item["date"]),
                          suspensions=sorted(terms["suspensions"], key=lambda item: (item["start"], item["end"]))))


def import_matches(con, entries):
    """Classify a bounded upload against the current draft and latest release of each service."""
    if not entries:
        return []
    keys = sorted({item["key"] for item in entries})
    sources = defaultdict(set)
    for row in con.execute("SELECT * FROM soc_import_source WHERE source_key IN (SELECT value FROM json_each(?))",
                           (encode(keys),)):
        sources[row["source_key"]].add(row["service"])
    provenance = defaultdict(set)
    for key, service, raw in con.execute("""SELECT f.source_key,f.service,json_extract(a.detail,'$.csv_import')
          FROM soc_import_source f JOIN soc_audit a ON a.service=f.service AND a.action='draft'
          WHERE f.source_key IN (SELECT value FROM json_each(?))
            AND json_extract(a.detail,'$.csv_import.key')=f.source_key""", (encode(keys),)):
        source = json.loads(raw)
        provenance[key, source["requested"]].add((service, source["resolved"]))
    namespaces = sorted({item["terms"]["namespace"] for item in entries})
    records = []
    for row in con.execute("""SELECT s.id,s.draft,r.terms,r.state
              FROM soc_service s LEFT JOIN soc_revision r ON r.service=s.id AND r.rev=(
                  SELECT MAX(p.rev) FROM soc_revision p WHERE p.service=s.id)
              WHERE s.id IN (SELECT value FROM json_each(?))
                 OR s.id IN (SELECT service FROM soc_import_source WHERE source_key IN (SELECT value FROM json_each(?)))
                 OR json_extract(s.draft,'$.namespace') IN (SELECT value FROM json_each(?))
                 OR json_extract(r.terms,'$.namespace') IN (SELECT value FROM json_each(?)) ORDER BY s.id""",
                           (encode(keys), encode(keys), encode(namespaces), encode(namespaces))):
        for field, state in (("draft", "draft"), ("terms", row["state"])):
            if row[field]:
                terms = json.loads(row[field])
                records.append((row["id"], state, terms, _import_signature(terms)))
    matches, seen = [], set()
    for item in entries:
        terms = item["terms"]
        fingerprint = _import_signature(terms)
        key = item["key"]
        with_id = [r for r in records if r[0] == key]
        reviewed = provenance[key, fingerprint]
        prior_services = {service for service, _ in reviewed}
        candidates = with_id or ([r for r in records if r[0] in prior_services] if reviewed else records)
        same = next((r for r in candidates if (r[0], r[3]) in reviewed), None)
        if same is None:
            same = next((r for r in candidates if r[3] == fingerprint), None)
        def same_season(record):
            saved = record[2]
            return saved["namespace"] == terms["namespace"] and cal.overlap(saved, terms)
        associated = next((r for r in records if r[0] in prior_services or (r[0] in sources[key] and same_season(r))), None)
        if same:
            status = {"draft":"identical_draft", "published":"identical_published", "retired":"identical_retired"}[same[1]]
            existing = same[0]
        elif previous := next(iter(with_id), None) or associated:
            status, existing = "modified", previous[0]
        elif fingerprint in seen:
            status, existing = "duplicate_in_file", None
        else:
            status, existing = "new", None
            seen.add(fingerprint)
        matches.append(dict(item, status=status, existing=existing, matched_terms=same[2] if same else None))
    return matches


def replay(con, actor, command):
    row = con.execute("SELECT result FROM soc_command WHERE actor=? AND command=?", (actor, command)).fetchone()
    return json.loads(row[0]) if row else None


def receipt(con, actor, command, result):
    con.execute("INSERT INTO soc_command VALUES(?,?,?)", (actor, command, encode(result)))
    return result


def policies(con, *, include_acmi=True, contract=None):
    rows = [dict(r) for r in con.execute("SELECT * FROM soc_number_block ORDER BY namespace,first,reserved,id")]
    if include_acmi:
        rows.extend(acmi_numbers.policy_rows(con, contract=contract))
    return rows


def zone_map(con, *, overrides_only=False):
    staff = dict(con.execute("SELECT airport,zone FROM soc_airport_zone"))
    return staff if overrides_only else {**cal.catalogue_zones(), **staff}


def number_problem(terms, number, blocks, occupied, *, legacy=False, other_pac=()):
    prefix, customer = terms["namespace"], terms["customer"].casefold()
    if prefix == "PAC":
        linked = any(leg["route"] == f"PAC{number}" for leg in terms["legs"])
        if legacy and f"PAC{number}" in other_pac:
            return "is also used by a distinct PAC mission or programme."
        if f"PAC{number}" in occupied and not linked:
            return "is reserved by an existing PAC route, mission or programme."
        if (6000 <= number < 9000 or any(number in block for block in EXCLUSIVE_DYNAMIC_NUMBERS)) and not linked:
            return "is in an existing dynamic PAC allocation range."
    namespace_blocks = [b for b in blocks if b["namespace"] == prefix]
    containing = [b for b in namespace_blocks if b["first"] <= number <= b["last"]]
    if any(b["reserved"] and b["label"] == "Unscheduled Positioning and Ferry" for b in containing):
        return "is reserved for unscheduled positioning."
    if any(b["reserved"] and b["id"] is None for b in containing):
        return "is reserved by an ACMI allocation."
    if legacy:
        return None
    if any(b["reserved"] for b in containing):
        return "is in a reserved number block."
    allowed = [b for b in namespace_blocks if not b["reserved"]]
    dedicated = [b for b in containing if not b["reserved"] and b["customer"]]
    if dedicated:
        containing = dedicated
    if allowed and not any((not b["customer"] or b["customer"].casefold() == customer)
                           and b["parity"] in ("any", "odd" if number % 2 else "even")
                           for b in containing):
        return "is outside the allowed customer or parity blocks."
    return None


def other_pac_numbers(con, context):
    return set(context["missions"]) | {r[0] for r in con.execute("SELECT mission_id FROM operational_programme_leg")}


def occupied_pac(con, context):
    return set(context["routes"]) | other_pac_numbers(con, context)


def migration_source(con, terms, service, context):
    """Verify the migrated identity independently of the current flight number."""
    if not service or cal.model(terms) != "basic" or not terms["numbers"] or terms.get("contract_id"):
        return None
    leg = terms["legs"][0]
    key = leg["route"]
    source = context["routes"].get(key)
    if (not dated.ordinary_route(source)
            or any(leg[end] != source[end]["icao"] for end in ("origin", "destination"))):
        return None
    if con.execute("""SELECT 1 FROM soc_legacy_migration
        WHERE source=? AND service=? AND fingerprint=? AND number_source=1""",
        (key, service, signature(source))).fetchone():
        return source
    return None


def legacy_number_authority(con, terms, service, context, *, latest=None, verified=False):
    """Only a migrated Basic service retaining its verified number has this exception."""
    if cal.model(terms) != "basic" or terms["legs"][0]["route"] != f"{terms['namespace']}{terms['numbers'].get('basic')}":
        return False
    if not verified and migration_source(con, terms, service, context) is None:
        return False
    if latest is None:
        row = con.execute("SELECT terms FROM soc_revision WHERE service=? ORDER BY rev DESC LIMIT 1", (service,)).fetchone()
        latest = json.loads(row[0]) if row else {}
    if latest and (cal.model(latest) != "basic" or latest["namespace"] != terms["namespace"]
                   or latest["numbers"] != terms["numbers"]):
        return False
    return True


def _revisions(con, ids=None):
    sql = "SELECT * FROM soc_revision"
    args = []
    if ids is not None:
        if not ids:
            return {}
        sql += " WHERE service IN (SELECT value FROM json_each(?))"
        args.append(encode(sorted(ids)))
    groups = defaultdict(list)
    for row in con.execute(sql + " ORDER BY service,rev DESC", args):
        groups[row["service"]].append({**dict(row), "terms": json.loads(row["terms"]), "release": json.loads(row["release"])})
    return groups


def _active(revisions, day):
    return next((r for r in revisions if r["effective"] <= day), None)


@lru_cache(maxsize=2048)
def _open_snapshot_matches(document, snapshot, effective):
    terms, release = json.loads(document), json.loads(snapshot)
    rows, errors = cal.calendar(terms, release["zones"], release["eligible"], first=effective)
    return not errors and signature(rows) == release["calendar"]


def _project(service, revisions, first, last, cache, *, issues=None):
    """Project the winning immutable release on each anchor day."""
    result = []
    if all(cal.model(r["terms"]) == "basic" for r in revisions):
        return result
    iterator = cal.dates(first, last)
    for rev, days in groupby(iterator, lambda day: (_active(revisions, day.isoformat()) or {}).get("rev")):
        if rev is None:
            continue
        revision = next(r for r in revisions if r["rev"] == rev)
        if revision["state"] == "retired" or cal.model(revision["terms"]) == "basic":
            continue
        unbounded = not revision["terms"].get("end")
        key = (service, rev, first, last) if unbounded else (service, rev)
        if key not in cache:
            release = revision["release"]
            initial = cal.local_date(revision["effective"])
            terms = revision["terms"]
            if unbounded:
                matches = _open_snapshot_matches(encode(terms), encode(release), initial)
                sectors, errors = cal.calendar(terms, release["zones"], release["eligible"], first=max(initial, first), last=last)
                if errors and issues is not None:
                    blocked = {row["date"] for row in errors}
                    for problem in errors:
                        if _active(revisions, problem["date"])["rev"] == rev:
                            issues.append(dict(problem, service=service, revision=rev, name=terms["name"]))
                    sectors = [row for row in sectors if row["service_day"] not in blocked]
                elif errors:
                    raise cal.Conflict(f"{terms['name']}: {errors[0]['message']} Publish a dated correction before extending.")
            else:
                sectors, errors = cal.calendar(terms, release["zones"], release["eligible"], first=initial)
                matches = not errors and signature(sectors) == release["calendar"]
            if not matches:
                raise cal.Conflict(f"Airport clock rules changed for {terms['name']}. Validate and publish a successor revision.")
            by_day = defaultdict(list)
            for sector in sectors:
                by_day[sector["service_day"]].append(sector)
            cache[key] = by_day
        for day in days:
            for sector in cache[key].get(day.isoformat(), ()):
                result.append(dict(sector, service=service, rev=rev, state="planned",
                                   id=f"{service}:{sector['service_day']}:{sector['leg']}"))
    return result


def _sector(row):
    return {**dict(row), "types": json.loads(row["types"])}


def _service_rows(con, ids, first):
    return [_sector(r) for r in con.execute("""SELECT * FROM soc_sector
            WHERE service IN (SELECT value FROM json_each(?)) AND service_day>=?""",
                                           (encode(sorted(ids)), first.isoformat()))]


def _candidate_ids(con, terms):
    keys = {(t["namespace"], n) for t in terms for n in t["numbers"].values()}
    return {r[0] for prefix, n in keys for r in con.execute(
        "SELECT DISTINCT service FROM soc_revision_number WHERE namespace=? AND number=?", (prefix, n))}


def groups(rows):
    by_key = defaultdict(list)
    for row in rows:
        by_key[(row["service"], row["service_day"])].append(row)
    return by_key


def _collisions(proposed, existing):
    by_number = defaultdict(list)
    for is_new, all_rows in ((False, existing), (True, proposed)):
        for key, rows in groups(all_rows).items():
            origin = min(rows, key=lambda row: row["dep"])
            by_number[(origin["namespace"], origin["number"])].append(
                (origin["dep"], max(r["arr"] for r in rows), key, origin, is_new))
    errors = []
    for uses in by_number.values():
        active = []
        local_day = {}
        for current in sorted(uses, key=lambda item: item[:3]):
            dep, _, key, row, is_new = current
            active = [old for old in active if old[1] > dep]
            # This additional rule preserves an unambiguous departure listing.
            # Same-day through-flight legs are already inside one occurrence.
            civil_day = (row["dep_local"] or datetime.fromtimestamp(dep, cal.UTC).isoformat())[:10]
            origin_day = (row["origin"], civil_day)
            previous = active + local_day.get(origin_day, [])
            conflict = next((old for old in previous if (old[4] or is_new) and old[2] != key), None)
            if conflict:
                other = conflict[3]
                errors.append(dict(date=row["service_day"], sector=row["leg"],
                                   message=f"{row['namespace']}{row['number']} conflicts with "
                                           f"{other['origin']}–{other['destination']} on {other['service_day']}.",
                                   service=row["service"], other_service=other["service"]))
                if len(errors) == PREVIEW_LIMIT:
                    return errors
            active.append(current)
            local_day.setdefault(origin_day, []).append(current)
    return errors


def _window_conflicts(proposed, releases, cache):
    """Project only each service's window, even when a group spans years."""
    by_service = defaultdict(list)
    for row in proposed:
        by_service[row["service"]].append(row)
    errors = []
    padding = (cal.MAX_OFFSET + 4) * cal.DAY
    for rows in by_service.values():
        first = cal.local_date(min(row["service_day"] for row in rows)) - padding
        last = cal.local_date(max(row["service_day"] for row in rows)) + padding
        keys = {(row["namespace"], row["number"]) for row in rows}
        existing = [row for key, revs in releases.items()
                    if any((rev["terms"]["namespace"], number) in keys
                           for rev in revs for number in rev["terms"]["numbers"].values())
                    for row in _project(key, revs, first, last, cache)]
        errors.extend(_collisions(rows, existing))
        if len(errors) >= PREVIEW_LIMIT:
            break
    return errors[:PREVIEW_LIMIT]


def today(now):
    return datetime.fromtimestamp(now, cal.UTC).date()


def expected_coverage(now):
    return today(now) + (cal.HORIZON_DAYS - 1) * cal.DAY


def coverage_health(through, now, con=None):
    late = not through or through < expected_coverage(now).isoformat()
    needs_revision = con is not None and con.execute("""
        SELECT 1 FROM soc_audit a
        WHERE a.action='extension_issue' AND json_extract(a.detail,'$.date')>=?
          AND NOT EXISTS (
            SELECT 1 FROM soc_revision r WHERE r.service=a.service
              AND r.rev>json_extract(a.detail,'$.revision')
              AND r.effective<=json_extract(a.detail,'$.date'))
        LIMIT 1
    """, (today(now).isoformat(),)).fetchone() is not None
    message = ("Timetable maintenance failed. Check the Operations health page and server log." if _maintenance_failed else
               "Dated timetable coverage is below the rolling target." if late else
               "An invalid local departure needs a dated correction. Check the server log." if needs_revision else "")
    return dict(level="warning" if message else "ok", message=message,
                through=through, target=expected_coverage(now).isoformat(), days=cal.HORIZON_DAYS)


def open_number_conflicts(proposed, existing):
    """Reserve open-ended numbers across effective date intervals without projecting years."""
    indexed = defaultdict(list)
    for service, revisions in existing.items():
        for index, revision in enumerate(revisions):
            if revision["state"] == "retired":
                continue
            terms = revision["terms"]
            first = max(terms["start"], revision["effective"])
            end = terms["end"]
            if index:
                cutoff = (cal.local_date(revisions[index - 1]["effective"]) - cal.DAY).isoformat()
                end = min(end, cutoff) if end else cutoff
            if end and end < first:
                continue
            for number in set(terms["numbers"].values()):
                indexed[terms["namespace"], number].append((service, first, end, (not terms["end"] or cal.model(terms) == "basic"), terms["name"]))
    errors = []
    for service, terms, effective in proposed:
        first = max(terms["start"], effective)
        if terms["end"] and terms["end"] < first:
            continue
        for number in set(terms["numbers"].values()):
            key = terms["namespace"], number
            for other, start, end, open_ended, name in indexed[key]:
                if other != service and (open_ended or not terms["end"] or cal.model(terms) == "basic") and cal.overlap(
                        dict(start=first, end=terms["end"]), dict(start=start, end=end)):
                    errors.append(dict(service=service, other_service=other, date=max(start, first),
                                       message=f"{key[0]}{number} conflicts with {name}. An indefinite use holds this number while their validity overlaps."))
                    if len(errors) >= PREVIEW_LIMIT:
                        return errors
            indexed[key].append((service, first, terms["end"], (not terms["end"] or cal.model(terms) == "basic"), terms["name"]))
    return errors


def _same_sector(a, b):
    return all(a[field] == b[field] for field in (
        "namespace", "number", "origin", "destination", "dep", "arr", "dep_local", "arr_local", "types", "state"))


def _changes(existing, proposed, covered, now, commercial, booked=()):
    old = {r["id"]: r for r in existing}
    new = {r["id"]: r for r in proposed if r["service_day"] <= covered or r["id"] in old}
    protected = {key for key, rows in groups(existing).items() if any(r["dep"] <= now for r in rows)}
    protected.update(key for key, rows in groups(proposed).items() if any(r["dep"] <= now for r in rows))
    protected.update(booked)
    counts = dict(add=0, revise=0, withdraw=0, reinstate=0, unchanged=0, protected=0)
    mutations, sample, errors = [], [], []
    for key in sorted(old.keys() | new.keys()):
        before, after = old.get(key), new.get(key)
        reassigned = before and after and commercial[after["service"], after["rev"]] != commercial[
            before["service"], before["rev"]]
        if after is None:
            after = dict(before, state="withdrawn")
        if before and _same_sector(before, after) and not reassigned:
            counts["unchanged"] += 1
            continue
        if (after["service"], after["service_day"]) in protected:
            counts["protected"] += 1
            if before and before["state"] == "withdrawn" and key not in new:
                continue
            if len(errors) < PREVIEW_LIMIT:
                errors.append(dict(date=after["service_day"], sector=after["leg"],
                                   message=("A booking protects this occurrence. Choose a later effective date."
                                            if (after["service"], after["service_day"]) in booked else
                                            "This occurrence already began. Choose a later effective date.")))
            continue
        if not before:
            kind = "add"
        elif after["state"] == "withdrawn":
            kind = "withdraw"
        elif before["state"] == "withdrawn":
            kind = "reinstate"
        else:
            kind = "revise"
        counts[kind] += 1
        mutations.append((before, after))
        if len(sample) < PREVIEW_LIMIT:
            sample.append(dict(action=kind, before=before, after=after))
    return counts, mutations, sample, errors


def conversion_problem(con, service, terms):
    if con.execute("""SELECT 1 FROM soc_rotation p,json_each(p.terms,'$.legs') l
        WHERE NOT COALESCE(json_extract(p.terms,'$.retired'),0)
        AND COALESCE(json_extract(p.terms,'$.status'),'planning') IN ('planning','published')
        AND json_extract(l.value,'$.service')=? LIMIT 1""", (service,)).fetchone():
        return "Resolve the active planned rotation before converting the scheduling model."
    if cal.model(terms) == "advanced" and (con.execute("""SELECT 1 FROM bookings
        WHERE json_extract(data,'$.mission.soc_basic.service')=? LIMIT 1""", (service,)).fetchone()
        or con.execute("""SELECT 1 FROM otto_flights WHERE status IN ('Committed','Enroute','Settling')
        AND json_extract(detail,'$.booking.mission.soc_basic.service')=? LIMIT 1""", (service,)).fetchone()):
        return "Complete active Basic bookings or Otto commitments before converting to Advanced."
    return None


def operational_number_claims(con):
    """Read active bookings and releases once and index normalized flight numbers."""
    claims = defaultdict(list)
    records = (
        con.execute("""SELECT json_extract(data,'$.flight_number') AS flight, data, 'human' AS kind,
                              '' AS source_id, NULL AS out_at
                       FROM bookings WHERE json_valid(data)"""),
        con.execute("""SELECT flight_number AS flight, json_extract(detail,'$.booking') AS data,
                              network AS kind, source_id, out_at
                       FROM otto_flights WHERE status IN ('Committed','Enroute','Settling')"""),
    )
    for rows in records:
        for row in rows:
            if not row["data"]:
                continue
            mission = json.loads(row["data"]).get("mission", {})
            scheduled = mission.get("soc_basic") or mission.get("soc") or {}
            legacy = (row["source_id"] if row["kind"] == "legacy" else mission.get("id")
                      if row["kind"] == "human" and not scheduled and dated.ordinary_route(mission) else None)
            for number in acmi_numbers._flight_parts(row["flight"]):
                claims[number].append(dict(service=scheduled.get("service"), legacy=legacy,
                                           flight=row["flight"], kind=row["kind"],
                                           dep=scheduled.get("dep") or row["out_at"], arr=scheduled.get("arr"),
                                           origin=(mission.get("origin") or {}).get("icao"),
                                           local_day=(scheduled.get("dep_local") or "")[:10]))
    return claims


def active_number_conflict(con, revision, claims=None, *, sectors=()):
    terms = revision["terms"]
    source = terms["legs"][0]["route"] or None
    basic = cal.model(terms) == "basic"
    if claims is None:
        claims = operational_number_claims(con)
    for number in set(terms["numbers"].values()):
        key = terms["namespace"], number
        for hold in claims.get(key, ()):
            if hold["service"] == revision["service"] or source and hold["legacy"] == source:
                continue
            if not basic and hold["dep"] and hold["arr"]:
                # Existing Advanced reuse is valid where its operating windows and
                # same-origin civil dates remain compatible.
                if not any(r["number"] == number and (
                    r["dep"] < hold["arr"] and r["arr"] > hold["dep"]
                    or r["origin"] == hold["origin"] and
                    (r["dep_local"] or datetime.fromtimestamp(r["dep"], cal.UTC).isoformat())[:10] ==
                    (hold["local_day"] or datetime.fromtimestamp(hold["dep"], cal.UTC).isoformat()[:10])
                ) for r in sectors):
                    continue
            operation = "an active booking" if hold["kind"] == "human" else "an active Otto release"
            return f"{key[0]}{key[1]} is held by {operation} for another service."
    return None


def flight_number_change(previous, successor):
    """Report real number changes independently of the service model and pattern."""
    old, new = previous["numbers"], successor["numbers"]
    moved = (cal.model(previous) == cal.model(successor) == "advanced"
             and any(old[key] != new[key] for key in old.keys() & new.keys()))
    if previous["namespace"] != successor["namespace"] or set(old.values()) != set(new.values()) or moved:
        return dict(previous=dict(namespace=previous["namespace"], numbers=old),
                    new=dict(namespace=successor["namespace"], numbers=new))
    return None


def publication(con, commands, action, effective, now, fleet, context, *, legacy_batch=False, review_errors=False):
    """Validate a bounded change against a single timetable snapshot."""
    if action not in ("publish", "retire", "restore"):
        raise ValueError("Choose publish, retire or restore.")
    begin = cal.local_date(effective, "Effective date")
    if begin < today(now) - cal.DAY:
        raise ValueError("Choose a current or future service date.")
    limit = max(cal.MAX_BATCH, len(context["routes"])) if legacy_batch else cal.MAX_BATCH
    if not isinstance(commands, list) or not 1 <= len(commands) <= limit:
        raise ValueError(f"Select 1–{limit} schedules.")
    ids = {row["id"] for row in commands}
    if len(ids) != len(commands):
        raise ValueError("A schedule was selected twice.")
    con.execute("BEGIN")
    epoch, covered = generation(con)
    target = expected_coverage(now).isoformat()
    covered = min(covered, target) if covered else target
    zones = zone_map(con)
    blocks = policies(con)
    other_pac = other_pac_numbers(con, context)
    occupied = set(context["routes"]) | other_pac
    selected = {row["id"]: dict(draft(con, row["id"], row["version"])) for row in commands}
    bulk_edits = {}
    for row in con.execute("""SELECT a.service,json_extract(a.detail,'$.batch') AS batch,
                              json_extract(a.detail,'$.draft_version') AS version FROM soc_audit a
        WHERE a.action='bulk_edit' AND a.service IN (SELECT value FROM json_each(?))""", (encode(sorted(ids)),)):
        if row["version"] == selected[row["service"]]["version"]:
            bulk_edits[row["service"]] = row["batch"]
    current = _revisions(con, ids)
    if legacy_batch and (action != "publish" or any(current.values()) or not ids <= {r[0] for r in con.execute(
            "SELECT service FROM soc_legacy_migration WHERE number_source=1")}):
        raise ValueError("Bulk publication is limited to unpublished migration drafts.")
    proposed_terms = [json.loads(row["draft"]) if action == "publish" and row["draft"]
                      else current[key][0]["terms"] if current.get(key) else None for key, row in selected.items()]
    if action != "retire":
        for terms in proposed_terms:
            if terms and acmi.managed_reference(con, terms.get("contract_id")):
                raise ValueError("Managed ACMI contracts require operational integration before SOC publication.")
    related = _candidate_ids(con, [t for t in proposed_terms if t]) - ids
    neighbours = _revisions(con, related)
    previous = _service_rows(con, ids, begin)
    booked = {tuple(row) for row in con.execute("""SELECT DISTINCT s.service,s.service_day FROM soc_sector s
        JOIN manual_pirep_booking_snapshots h ON h.soc IS NOT NULL AND json_extract(h.soc,'$.id')=s.id
        WHERE s.service IN (SELECT value FROM json_each(?)) AND s.service_day>=?""",
                                                (encode(sorted(ids)), effective))}
    booked.update(tuple(row) for row in con.execute("""SELECT DISTINCT s.service,s.service_day FROM soc_sector s
        JOIN otto_flights o ON o.source_id=s.id AND o.network='soc' AND o.status!='Cancelled'
        WHERE s.service IN (SELECT value FROM json_each(?)) AND s.service_day>=?""",
                                                   (encode(sorted(ids)), effective)))
    booked.update(tuple(row) for row in con.execute("""SELECT json_extract(l.value,'$.service'),
        json_extract(l.value,'$.service_day') FROM soc_rotation_instance i,json_each(i.plan,'$.sectors') l
        WHERE i.status IN ('active','review') AND json_extract(l.value,'$.service') IN (SELECT value FROM json_each(?))
         AND json_extract(l.value,'$.service_day')>=?""", (encode(sorted(ids)), effective)))
    if action != "retire":
        cal.check_projection_size([terms for terms in proposed_terms if terms], begin)

    revisions, errors, warnings = {}, [], []
    cache = {}
    left = begin - timedelta(days=cal.MAX_OFFSET + 4)
    projected, renumbered, number_only = [], {}, set()
    for service, terms in zip(selected, proposed_terms):
        past = current.get(service, [])
        latest = past[0] if past else None
        if action == "publish" and not selected[service]["draft"]:
            raise ValueError("Save a draft before publishing.")
        if action == "retire" and (not latest or latest["state"] == "retired"):
            raise ValueError("Choose a published service to retire.")
        if action == "restore" and (not latest or latest["state"] != "retired"):
            raise ValueError("Choose a retired service to restore.")
        if action != "retire" and terms["end"] and cal.local_date(terms["end"]) < begin:
            message = "The effective date is after the draft season."
            if not review_errors:
                raise ValueError(message)
            errors.append(dict(message=f"{terms['name']}: {message}", service=service))
            continue
        if latest and ([(r["origin"], r["destination"]) for r in terms["legs"]] !=
                       [(r["origin"], r["destination"]) for r in latest["terms"]["legs"]]):
            raise ValueError("Published sector endpoints and order are fixed. Copy to create a replacement service.")
        release = latest["release"] if latest else {}
        revision = (latest["rev"] if latest else 0) + 1
        if action != "retire":
            basic = cal.model(terms) == "basic"
            if legacy_batch and not basic:
                raise ValueError("Bulk migration publication requires Basic drafts.")
            if latest and (change := flight_number_change(latest["terms"], terms)):
                renumbered[service] = change
                prior_terms = equipment_terms(con, service, latest["terms"])
                prior_terms["scheduling_model"] = cal.model(prior_terms)
                if dict(prior_terms, numbers=terms["numbers"], namespace=terms["namespace"]) == equipment_terms(con, service, terms):
                    number_only.add(service)
            if latest and cal.model(latest["terms"]) != cal.model(terms):
                if begin < today(now):
                    raise ValueError("Choose a current or future conversion effective date.")
                if latest["terms"].get("contract_id") or terms.get("contract_id"):
                    raise ValueError("Resolve the ACMI contract before converting the scheduling model.")
                if problem := conversion_problem(con, service, terms):
                    errors.append(dict(message=problem, service=service))
            if not terms["numbers"] or not basic and any(not leg["departure"] for leg in terms["legs"]):
                message = f"{terms['name']}: Enter departure times and operating-day flight numbers before publication."
                if not review_errors:
                    raise ValueError(message)
                errors.append(dict(message=message, service=service))
                continue
            source = migration_source(con, terms, service, context) if basic else None
            legacy = bool(source) and legacy_number_authority(
                con, terms, service, context, latest=latest["terms"] if latest else {}, verified=True)
            if legacy_batch and not source:
                raise ValueError(f"{terms['name']}: Review its legacy identity before bulk publication.")
            excluded_retired = []
            try:
                if source and not latest:
                    from schedule_basic import migration_eligibility, retired_assignments, with_aircraft
                    leg = terms["legs"][0]
                    excluded_retired = retired_assignments(source["aircraft"] + leg["types"], fleet)
                    eligible, warnings_for_service = migration_eligibility(terms, context, fleet)
                    if leg["types"]:
                        terms = with_aircraft(terms, sorted(set(leg["types"]) & set(eligible[0])))
                else:
                    eligible, warnings_for_service = cal.suitable_types(terms, context["airports"], fleet, context["distance"], context["routes"])
            except ValueError as exc:
                if not review_errors:
                    raise
                errors.append(dict(message=f"{terms['name']}: {exc}", service=service))
                continue
            warnings.extend(f"{terms['name']}: {item}" for item in warnings_for_service)
            snapshots = {code: zones[code] for leg in terms["legs"] for code in (leg["origin"], leg["destination"]) if code in zones}
            for code in sorted({leg["destination"] for leg in terms["legs"]} - snapshots.keys()) if not basic else ():
                warnings.append(f"{code}: Airport-local arrival needs an IANA time zone. UTC is available.")
            for n in sorted(set(terms["numbers"].values())):
                problem = number_problem(terms, n, blocks, occupied, legacy=legacy, other_pac=other_pac)
                if problem:
                    errors.append(dict(message=f"{terms['namespace']}{n} {problem}", service=service))
            expanded, problems = cal.calendar(terms, snapshots, eligible, first=begin)
            errors.extend(dict(problem, service=service) for problem in problems)
            # The immutable release assigns no dates before its effective cutover.
            release = dict(zones=snapshots, eligible=eligible, calendar=signature(expanded))
            if excluded_retired:
                release["excluded_retired_aircraft"] = excluded_retired
            if legacy and any(number_problem(terms, n, blocks, occupied) for n in terms["numbers"].values()):
                release["legacy_number"] = dict(source=terms["legs"][0]["route"],
                                                fingerprint=signature(context["routes"][terms["legs"][0]["route"]]))
            if basic and terms["legs"][0]["route"]:
                from schedule_basic import LEGACY_FIELDS
                source = context["routes"][terms["legs"][0]["route"]]
                release["legacy"] = {key: source[key] for key in LEGACY_FIELDS if key in source}
            projected.extend(dict(row, service=service, rev=revision, state="planned",
                                  id=f"{service}:{row['service_day']}:{row['leg']}") for row in expanded)
        revisions[service] = dict(service=service, rev=revision, effective=effective, end_day=terms["end"] or "",
                                  state="retired" if action == "retire" else "published", terms=terms, release=release)

    basic_successors = {service for service, revision in revisions.items() if cal.model(revision["terms"]) == "basic"}
    started = {(r["service"], r["service_day"]) for r in previous if r["dep"] <= now}
    retained_days = {key for key in booked | started if key[0] in basic_successors | number_only}
    retained = [r for r in previous if (r["service"], r["service_day"]) in retained_days]
    retained_ids = {r["id"] for r in retained}
    projected = [r for r in projected if (r["service"], r["service_day"]) not in retained_days]
    claims = operational_number_claims(con)
    projected_by_service = defaultdict(list)
    for row in projected:
        projected_by_service[row["service"]].append(row)
    for service, revision in revisions.items():
        if revision["state"] == "published":
            if problem := active_number_conflict(con, revision, claims, sectors=projected_by_service[service]):
                errors.append(dict(message=problem, service=service))
    con.commit()
    if len(projected) > cal.MAX_PROJECTION:
        raise ValueError(f"Preview at most {cal.MAX_PROJECTION:,} dated sectors at once.")
    if action != "retire":
        errors.extend(open_number_conflicts(
            [(service, rev["terms"], effective) for service, rev in revisions.items()], neighbours))
    if projected:
        prior = [sector for service, rs in current.items() for sector in _project(
            service, rs, left, begin - cal.DAY, cache)]
        errors.extend(_collisions(projected, prior))
        errors.extend(_window_conflicts(projected, neighbours, cache))
    # A future dated sector follows its release's commercial association even if its times are unchanged.
    commercial = {(row["service"], row["rev"]): (row["terms"].get("customer", ""), row["terms"].get("contract_id", ""))
                  for row in chain.from_iterable([*current.values(), revisions.values()])}
    conversions = {service for service, rev in revisions.items() if current.get(service)
                   and cal.model(current[service][0]["terms"]) != cal.model(rev["terms"])}
    counts, mutations, sample, protection = _changes(
        [r for r in previous if r["id"] not in retained_ids], projected, covered, now, commercial, booked)
    counts["protected"] += len(retained)
    if retained:
        warnings.append(f"{len(retained)} dated sectors retain their original published revision and commitments.")
    affected = {(r["service"], r["service_day"]) for _, r in mutations}
    guard = min((r["dep"] for r in previous + projected
                 if (r["service"], r["service_day"]) in affected), default=None)
    errors.extend(protection)
    if len(mutations) > cal.MAX_DELTA:
        errors.append(dict(message=f"Publication would change {len(mutations)} sectors. Select a smaller group (limit {cal.MAX_DELTA})."))
    previous_days = groups(previous)
    earliest = min((day for (service, day), rows in groups(projected).items()
                    if all(r["dep"] > now for r in rows + previous_days.get((service, day), []))), default=None)
    projection = sorted(projected, key=lambda row: (row["dep"], row["id"]))
    return dict(epoch=epoch, covered=covered, action=action, effective=effective, selected=selected, guard=guard,
                revisions=revisions, mutations=mutations, counts=counts, sample=sample, errors=errors[:PREVIEW_LIMIT],
                warnings=list(dict.fromkeys(warnings))[:PREVIEW_LIMIT], earliest=earliest, conversions=sorted(conversions),
                projected=projection[:PREVIEW_LIMIT], total=len(projected),
                retained=retained[:PREVIEW_LIMIT], renumbered=renumbered,
                number_sectors=projected_by_service, legacy_batch=legacy_batch, bulk_edits=bulk_edits,
                basic_services=[dict(id=r["service"], name=r["terms"]["name"], state=r["state"],
                                     start=r["terms"]["start"], end=r["terms"]["end"])
                                for r in revisions.values() if cal.model(r["terms"]) == "basic"],
                fingerprint=signature([epoch, commands, action, effective, legacy_batch, sorted(occupied), revisions, counts]))


_FIELDS = ("id", "service", "service_day", "leg", "rev", "namespace", "number", "origin", "destination",
           "dep", "arr", "dep_local", "arr_local", "types", "state")


def _sector_values(changes):
    return [tuple(encode(row[k]) if k == "types" else row[k] for k in _FIELDS) for _, row in changes]


def _apply_sectors(con, changes, prepared=None):
    args = _sector_values(changes) if prepared is None else prepared
    fields = ",".join(_FIELDS)
    marks = ",".join("?" for _ in _FIELDS)
    updates = ",".join(f"{k}=excluded.{k}" for k in _FIELDS[4:])
    con.executemany(f"INSERT INTO soc_sector({fields}) VALUES({marks}) ON CONFLICT(id) DO UPDATE SET {updates}", args)


def _recheck(con, plan, now):
    if generation(con)[0] != plan["epoch"]:
        raise cal.Conflict("The timetable changed. Run the preview again.")
    if ((plan.get("guard") is not None and plan["guard"] <= now)
            or any(row["dep"] <= now for _, row in plan["mutations"])):
        raise cal.Conflict("A departure window changed. Run the preview again.")


def stage_publication(plan, reason):
    """Serialize sector and audit data before asking SQLite for the write lock."""
    impacts = defaultdict(list)
    for before, after in plan["mutations"]:
        impacts[after["service"]].append(dict(id=after["id"], previous=before, dep=after["dep"], state=after["state"]))
    plan["prepared_sectors"] = _sector_values(plan["mutations"])
    plan["prepared_revisions"] = {service: (encode(r["terms"]), encode(r["release"]))
                                  for service, r in plan["revisions"].items()}
    plan["prepared_audit"] = {}
    for service, revision in plan["revisions"].items():
        detail = dict(revision=revision["rev"], effective=plan["effective"], reason=reason, impacts=impacts[service],
                      warnings=[] if plan["legacy_batch"] else plan["warnings"], model_conversion=service in plan["conversions"],
                      flight_number_change=plan["renumbered"].get(service))
        if revision["rev"] == 1 and revision["release"].get("excluded_retired_aircraft"):
            detail.update(source=revision["terms"]["legs"][0]["route"],
                          excluded_retired_aircraft=revision["release"]["excluded_retired_aircraft"],
                          eligible_aircraft=revision["release"]["eligible"][0])
        if service in plan["bulk_edits"] and plan["action"] == "publish":
            detail.update(batch=plan["bulk_edits"][service], outcome="published")
        plan["prepared_audit"][service] = encode(detail)


def insert_revision(con, revision, actor, now, reason, documents):
    service, rev, terms = revision["service"], revision["rev"], revision["terms"]
    con.execute("INSERT INTO soc_revision VALUES(?,?,?,?,?,?,?,?,?,?)", (
        service, rev, revision["effective"], revision["end_day"], revision["state"], *documents, actor, now, reason))
    if revision["state"] == "published":
        check_model_policy(con, terms, service)
        con.executemany("INSERT INTO soc_revision_number VALUES(?,?,?,?)",
                        [(terms["namespace"], number, service, rev) for number in sorted(set(terms["numbers"].values()))])


def commit_publication(con, plan, actor, now, reason, command, context):
    """The caller opens a short write transaction and rechecks authorization."""
    if plan["errors"]:
        raise cal.Conflict("Resolve the publication errors before applying the preview.")
    if plan["renumbered"] and not reason:
        raise ValueError("Enter the reason for changing the published flight number.")
    _recheck(con, plan, now)
    if any(r["state"] == "published" and acmi.managed_reference(con, r["terms"].get("contract_id"))
           for r in plan["revisions"].values()):
        raise cal.Conflict("Managed ACMI contracts require operational integration before SOC publication.")
    other_pac, blocks = other_pac_numbers(con, context), policies(con)
    occupied = set(context["routes"]) | other_pac
    claims = operational_number_claims(con)
    for service, revision in plan["revisions"].items():
        terms = revision["terms"]
        if revision["state"] == "published":
            legacy = legacy_number_authority(con, terms, service, context)
            for number in set(terms["numbers"].values()):
                if problem := number_problem(terms, number, blocks, occupied, legacy=legacy, other_pac=other_pac):
                    raise cal.Conflict(f"{terms['namespace']}{number} {problem}")
        if service in plan["conversions"] and (problem := conversion_problem(con, service, revision["terms"])):
            raise cal.Conflict(problem)
        if revision["state"] == "published":
            if problem := active_number_conflict(con, revision, claims, sectors=plan["number_sectors"][service]):
                raise cal.Conflict(problem)
    affected = {(row["service"],row["service_day"]) for _,row in plan["mutations"]}
    if any(dated.protected_day(con, service, day) for service,day in affected):
        raise cal.Conflict("A booking now protects this occurrence. Run the preview again.")
    for service, version in plan["selected"].items():
        draft(con, service, version["version"])
    for service, revision in plan["revisions"].items():
        insert_revision(con, revision, actor, now, reason, plan["prepared_revisions"][service])
        con.execute("""UPDATE soc_service SET draft=CASE WHEN ?='publish' THEN NULL ELSE draft END,
                      version=version+1,updated_by=?,updated_at=? WHERE id=?""", (plan["action"], actor, now, service))
    _apply_sectors(con, plan["mutations"], plan["prepared_sectors"])
    con.executemany("INSERT INTO soc_audit(service,actor,at,action,detail) VALUES(?,?,?,?,?)",
                    [(service, actor, now, plan["action"], detail) for service, detail in plan["prepared_audit"].items()])
    changed(con, coverage=plan["covered"])
    return receipt(con, actor, command, dict(coverage=plan["covered"], counts=plan["counts"],
                                            revisions={k: v["rev"] for k, v in plan["revisions"].items()}))


def extension(con, now):
    con.execute("BEGIN")
    epoch, saved = generation(con)
    finish = expected_coverage(now)
    start = max(today(now) - cal.DAY, cal.local_date(saved) + cal.DAY) if saved else today(now)
    if start > finish:
        con.commit()
        # Older releases may have generated a longer window. Only the rolling
        # coverage marker is capped. The sectors already written stay available.
        return dict(epoch=epoch, covered=finish.isoformat(), mutations=[], errors=[], complete=True)
    revisions = _revisions(con)
    padding = (cal.MAX_OFFSET + 3) * cal.DAY
    low, high = (int(datetime.combine(day, datetime.min.time(), cal.UTC).timestamp())
                 for day in (start - padding, finish + padding))
    existing = {row[0] for row in con.execute("""SELECT id FROM soc_sector
                WHERE dep>=? AND dep<? AND service_day BETWEEN ? AND ?""",
                                             (low, high, start.isoformat(), finish.isoformat()))}
    con.commit()
    cache, issues = {}, []
    per_day = groups([row for service, rs in revisions.items() for row in _project(
        service, rs, start, finish, cache, issues=issues)])
    desired = defaultdict(list)
    for (_, day), occurrence in per_day.items():
        if any(row["dep"] <= now for row in occurrence):
            continue
        desired[day].extend(row for row in occurrence if row["id"] not in existing)
    changes = []
    covered = saved
    for day in cal.dates(start, finish):
        key = day.isoformat()
        pending = desired[key]
        room = cal.MAX_DELTA - len(changes)
        changes.extend((None, row) for row in pending[:room])
        if len(pending) > room:
            break
        covered = key
    guard = min((row["dep"] for _,row in changes), default=None)
    issues = [item for item in issues if covered and item["date"] <= covered]
    return dict(epoch=epoch, covered=covered, mutations=changes, errors=issues[:PREVIEW_LIMIT],
                guard=guard, complete=covered == finish.isoformat())


def commit_extension(con, plan, actor, now):
    _recheck(con, plan, now)
    if plan["mutations"] or generation(con)[1] != plan["covered"]:
        _apply_sectors(con, plan["mutations"], plan.get("prepared"))
        changed(con, coverage=plan["covered"])
        for issue in plan["errors"]:
            audit(con, issue["service"], actor, now, "extension_issue", issue)
        audit(con, None, actor, now, "extend", dict(coverage=plan["covered"], added=len(plan["mutations"])))
    return dict(coverage=plan["covered"], added=len(plan["mutations"]), complete=plan["complete"])


def maintain_timetable(db, clock=time.time, *, batches=6, logger=None):
    """Run a short catch-up pass. Epoch checks let another process safely win."""
    global _maintenance_failed
    for _ in range(batches):
        with closing(db()) as con, con:
            con.execute("PRAGMA busy_timeout=500")
            plan = extension(con, int(clock()))
            if plan["complete"] and not plan["mutations"] and generation(con)[1] == plan["covered"]:
                _maintenance_failed = False
                return True
            plan["prepared"] = _sector_values(plan["mutations"])
            con.execute("BEGIN IMMEDIATE")
            if generation(con)[0] != plan["epoch"] or (plan.get("guard") and plan["guard"] <= int(clock())):
                continue
            result = commit_extension(con, plan, "system:soc", int(clock()))
        if plan["errors"] and logger is not None:
            issue = plan["errors"][0]
            logger.warning("Scheduled timetable skipped %d invalid date/sector entries. %s, %s: %s",
                           len(plan["errors"]), issue["name"], issue["date"], issue["message"])
        if result["complete"]:
            _maintenance_failed = False
            return True
    return False


def timetable_watcher(db, logger, maintain_bookings=None, *,
                      maintain_campaigns=None, maintain_cargo=None, booking_expiration=None,
                      booking_interval=None, monotonic=None, sleep=None):
    """Run each existing task on its own deadline, isolating failures and retries."""
    global _maintenance_failed
    monotonic = monotonic or time.monotonic
    sleep = sleep or time.sleep
    tracker = worker_health.Worker("maintenance", "Timetable and cargo maintenance", monotonic=monotonic, wall=time.time)
    from booking_expiration import TASK as expiry_task
    tasks = {
        name: fn for name, fn in (
            ("Timetable", lambda: maintain_timetable(db, clock=time.time, logger=logger)),
            ("Dated booking", maintain_bookings),
            (expiry_task, booking_expiration),
            ("Cargo campaign", maintain_campaigns),
            ("Cargo stocking", maintain_cargo),
        ) if fn is not None
    }
    deadlines = dict.fromkeys(tasks, monotonic())
    for name, deadline in deadlines.items():
        tracker.schedule(name, deadline, budget=TIMETABLE_INTERVAL_S)
    try:
        while True:
            for name, fn in tasks.items():
                if monotonic() < deadlines[name]:
                    continue
                tracker.begin(name)
                interrupted = False
                try:
                    result = fn()
                    if isinstance(result, worker_health.Outcome):
                        outcome = result
                    elif result is False:
                        outcome = worker_health.Outcome("retry", "Task did not finish this pass")
                    elif name == "Cargo stocking" and result is None:
                        outcome = worker_health.Outcome("retry", "Stocking check failed")
                    else:
                        outcome = None
                except Exception as exc:
                    logger.exception("%s background task failed", name)
                    interrupted = True
                    outcome = worker_health.Outcome("retry", type(exc).__name__)
                if name == "Timetable":
                    _maintenance_failed = interrupted
                delay = MAINTENANCE_RETRY_S if outcome else TIMETABLE_INTERVAL_S
                if name == expiry_task and booking_interval is not None:
                    try:
                        delay = booking_interval()
                    except Exception:
                        logger.exception("Could not read the booking expiration schedule")
                deadlines[name] = monotonic() + delay
                tracker.finish(name, outcome, deadlines[name])
            sleep(max(0, min(deadlines.values())-monotonic()))
    finally:
        tracker.stop()


def otto_watcher(db, logger, *, monotonic=None, sleep=None, context=None):
    """Keep active flights and rotations on the existing independent polling interval."""
    import otto

    monotonic = monotonic or time.monotonic
    sleep = sleep or time.sleep
    scheduled_at = monotonic()
    name = "Otto progression and settlement"
    tracker = worker_health.Worker("otto", name, monotonic=monotonic, wall=time.time)
    tracker.schedule(name, scheduled_at, budget=90)
    try:
        while True:
            started = tracker.begin(name)
            metrics = {}
            try:
                moved, failures = otto.advance(db, logger, clock=time.time, metrics=metrics, context=context)
                error = metrics.get("interruption") or ("An operation needs its recorded retry or review" if failures else None)
            except Exception as exc:
                logger.exception("Otto progression background task failed")
                moved, failures, error = 0, 0, type(exc).__name__
            WORKER_HEALTH.update(otto_checked_at=time.time(), otto_error=bool(error),
                                 otto_last_poll={"processed": moved, "failures": failures, **metrics,
                                                 "schedule_delay_ms": round((started-scheduled_at)*1000)})
            scheduled_at = started + OTTO_INTERVAL_S
            outcome = worker_health.Outcome("retry", error) if error else None if moved else worker_health.IDLE
            tracker.finish(name, outcome, scheduled_at)
            sleep(max(0, scheduled_at-monotonic()))
    finally:
        tracker.stop()


def visible_terms(terms):
    return {key: value for key, value in terms.items() if key not in ("customer", "customer_ref", "contract_id", "notes")}


def summary_query(con, filters, include_draft, now, *, page_size=25, airports=None):
    sort = {"name": "json_extract(doc,'$.name') COLLATE NOCASE",
            "start": "json_extract(doc,'$.start')", "number": "(SELECT MIN(value) FROM json_each(doc,'$.numbers'))",
            "status": "state"}.get(filters.get("sort"), "json_extract(doc,'$.name') COLLATE NOCASE")
    direction = "DESC" if filters.get("direction") == "desc" else "ASC"
    page = cal.bounded(filters.get("page", 1), 1, 1000, "Page")
    where, params = [], []
    for field, path in (("airport", "origin"), ("route", "route"), ("type", "types"), ("division", "divisions")):
        value = cal.text(filters.get(field, ""), 50, field)
        if not value:
            continue
        if field in ("type", "division"):
            where.append(f"""EXISTS (SELECT 1 FROM json_each(doc,'$.legs') l,
                             json_each(l.value,'$.{path}') v WHERE v.value=?)""")
        elif field == "airport":
            where.append("""EXISTS (SELECT 1 FROM json_each(doc,'$.legs') l WHERE
                             json_extract(l.value,'$.origin')=? OR json_extract(l.value,'$.destination')=?)""")
            params.append(value.upper())
        else:
            where.append("EXISTS (SELECT 1 FROM json_each(doc,'$.legs') l WHERE json_extract(l.value,'$.route')=?)")
        params.append(value.upper() if field in ("airport", "type", "route") else value)
    if scheduling_model := filters.get("scheduling_model"):
        if scheduling_model not in ("basic", "advanced"):
            raise ValueError("Choose Basic or Advanced scheduling.")
        where.append("COALESCE(json_extract(doc,'$.scheduling_model'),'advanced')=?")
        params.append(scheduling_model)
    for field in ("origin", "destination"):
        if value := cal.text(filters.get(field, ""), 8, field):
            where.append(f"EXISTS (SELECT 1 FROM json_each(doc,'$.legs') l WHERE json_extract(l.value,'$.{field}')=?)")
            params.append(value.upper())
        if airports is not None and (country := cal.text(filters.get(field + "_country", ""), 80, "Country")):
            codes = [code for code, airport in airports.items()
                     if (airport.get("country") or "").casefold() == country.casefold()]
            where.append(f"""EXISTS (SELECT 1 FROM json_each(doc,'$.legs') l
                         WHERE json_extract(l.value,'$.{field}') IN (SELECT value FROM json_each(?)))""")
            params.append(encode(codes))
    for field in ("category", "group", "customer_ref", "contract_id"):
        if value := cal.text(filters.get(field, ""), 160, field):
            comparison = " COLLATE NOCASE" if field in ("category", "group") else ""
            where.append(f"trim(json_extract(doc,'$.{field}'))=?{comparison}")
            params.append(value)
    if value := cal.text(filters.get("flight", ""), 16, "Flight number"):
        where.append("""EXISTS(SELECT 1 FROM json_each(doc,'$.numbers') n WHERE
                         json_extract(doc,'$.namespace') || n.value=?)""")
        params.append(value.upper())
    first, last = [filters.get(f"number_{end}") for end in ("first", "last")]
    if first or last:
        bounds = [cal.bounded(first or 1, 1, 999999, "First flight number"),
                  cal.bounded(last or 999999, 1, 999999, "Last flight number")]
        if bounds[1] < bounds[0]:
            raise ValueError("The flight number range ends before it starts.")
        where.append("EXISTS(SELECT 1 FROM json_each(doc,'$.numbers') WHERE value BETWEEN ? AND ?)")
        params.extend(bounds)
    if prefix := filters.get("namespace"):
        where.append("json_extract(doc,'$.namespace')=?")
        params.append(cal.namespace(prefix))
    if policy := filters.get("assignment"):
        if policy not in ("flexible", "restricted"):
            raise ValueError("Choose Flexible or Restricted aircraft assignment.")
        where.append("""CASE WHEN COALESCE(json_extract(doc,'$.contract_id'),'')!='' THEN 'restricted'
                     ELSE COALESCE(json_extract(doc,'$.aircraft_assignment'),
                     CASE WHEN migration_origin AND json_extract(doc,'$.scheduling_model')='basic'
                     THEN 'flexible' ELSE 'restricted' END) END=?""")
        params.append(policy)
    if provenance := filters.get("migration"):
        if provenance not in ("migrated", "linked", "standalone", "review"):
            raise ValueError("Choose a legacy migration status.")
        where.append({
            "migrated": "migration_origin AND matching_source",
            "linked": "NOT migration_origin AND route_link",
            "standalone": "NOT route_link AND NOT migration_origin",
            "review": "migration_origin AND (NOT matching_source OR state='retired')",
        }[provenance])
    if grandfathered := filters.get("grandfathered"):
        if grandfathered not in ("yes", "no"):
            raise ValueError("Choose a grandfathered number status.")
        where.append("grandfathered=?" )
        params.append(int(grandfathered == "yes"))
    when = filters.get("date")
    if when:
        when = cal.local_date(when).isoformat()
        where.append("(json_extract(doc,'$.start')<=? AND (json_extract(doc,'$.end') IS NULL OR json_extract(doc,'$.end')>=?))")
        params.extend([when, when])
    for field, path, sign in (("valid_from", "end", ">="), ("valid_through", "start", "<="),
                              ("effective_from", None, ">="), ("effective_through", None, "<=")):
        if bound := filters.get(field):
            column = f"NULLIF(json_extract(doc,'$.{path}'),'')" if path else "effective"
            unbounded = f"{column} IS NULL OR " if path else ""
            where.append(f"({unbounded}{column}{sign}?)")
            params.append(cal.local_date(bound).isoformat())
    weekday = filters.get("weekday", "")
    if weekday != "":
        weekday = cal.bounded(weekday, 0, 6, "Weekday")
        where.append(f"""json_extract(doc,'$.numbers."{weekday}"') IS NOT NULL""")
    if q := cal.text(filters.get("q", ""), 80, "Search").lower():
        where.append("""(instr(lower(json_extract(doc,'$.name')),?) OR
                         instr(lower(json_remove(doc,'$.customer','$.customer_ref','$.contract_id')),?) OR
                         EXISTS(SELECT 1 FROM json_each(doc,'$.numbers') n WHERE
                         instr(lower(json_extract(doc,'$.namespace') || n.value),?)))""")
        params.extend([q] * 3)
    if selected := filters.get("ids", ""):
        ids = selected.split(",")
        if not 1 <= len(ids) <= cal.MAX_BATCH or any(len(key) != 32 for key in ids):
            raise ValueError("Select up to 25 schedules.")
        where.append("id IN (SELECT value FROM json_each(?))")
        params.append(encode(ids))
    if state := filters.get("state", ""):
        if state not in ("published", "draft", "retired"):
            raise ValueError("Unknown schedule status.")
        where.append("state=?")
        params.append(state)
    expiry = filters.get("expiry", "")
    if expiry not in ("", "all", "expired"):
        raise ValueError("Choose current, expired or all service dates.")
    if expiry != "all" and (expiry or not filters.get("ids")):
        where.append("json_extract(doc,'$.end')<?" if expiry == "expired" else
                     "(json_extract(doc,'$.end') IS NULL OR json_extract(doc,'$.end')>=?)")
        params.append(today(now).isoformat())
    show_drafts = include_draft and filters.get("released") != "1"
    query = """WITH entries AS (
        SELECT s.id,s.version,r.rev,r.effective,
           CASE WHEN ? AND s.draft IS NOT NULL THEN s.draft ELSE r.terms END AS doc,
           CASE WHEN ? AND s.draft IS NOT NULL THEN 'draft' ELSE r.state END AS state,
           r.state AS release_state, r.release, EXISTS(
             SELECT 1 FROM soc_legacy_migration m WHERE m.service=s.id AND m.number_source=1
           ) AS migration_origin
        FROM soc_service s LEFT JOIN soc_revision r ON r.service=s.id AND r.rev=(
          SELECT MAX(p.rev) FROM soc_revision p WHERE p.service=s.id)
        WHERE (? AND s.draft IS NOT NULL) OR r.rev IS NOT NULL
    ), associations AS (
        SELECT *, EXISTS(SELECT 1 FROM json_each(doc,'$.legs') leg WHERE
                   COALESCE(json_extract(leg.value,'$.route'),'')!='') AS route_link,
               EXISTS(SELECT 1 FROM soc_legacy_migration m WHERE m.service=entries.id
                   AND m.source=json_extract(doc,'$.legs[0].route') AND m.number_source=1) AS matching_source
        FROM entries
    ), filtered AS (
      SELECT *, CASE WHEN json_extract(doc,'$.namespace') || json_extract(doc,'$.numbers.basic')
           =json_extract(doc,'$.legs[0].route') AND matching_source
           AND (json_type(release,'$.legacy_number') IS NOT NULL OR (
               EXISTS(SELECT 1 FROM soc_number_block b WHERE b.namespace=json_extract(doc,'$.namespace'))
               AND NOT EXISTS(SELECT 1 FROM soc_number_block b
                   WHERE b.namespace=json_extract(doc,'$.namespace') AND NOT b.reserved
                   AND json_extract(doc,'$.numbers.basic') BETWEEN b.first AND b.last
                   AND (b.customer='' OR b.customer=json_extract(doc,'$.customer') COLLATE NOCASE)
                   AND (b.parity='any' OR b.parity=CASE json_extract(doc,'$.numbers.basic')%2
                       WHEN 0 THEN 'even' ELSE 'odd' END)))) THEN 1 ELSE 0 END AS grandfathered
      FROM associations
    ) SELECT *,COUNT(*) OVER () AS matching FROM filtered WHERE """
    query += " AND ".join(where or ["1"])
    records = con.execute(query + f" ORDER BY {sort} {direction},id LIMIT ? OFFSET ?",
                          [show_drafts] * 3 + params + [page_size + 1, (page - 1) * page_size]).fetchall()
    out = []
    for row in records[:page_size]:
        terms = json.loads(row["doc"])
        out.append(dict(id=row["id"], version=row["version"] if include_draft else None,
                        rev=row["rev"], effective=row["effective"], state=row["state"],
                        release_state=row["release_state"], migrated=bool(row["matching_source"]),
                        terms=(terms if include_draft else visible_terms(terms))))
    return dict(services=out, page=page, more=len(records) > page_size, today=today(now).isoformat(),
                matching=records[0]["matching"] if records else 0,
                coverage=generation(con)[1], maintenance=coverage_health(generation(con)[1], now, con))


def equipment_terms(con, service, terms):
    migrated = (not terms.get("aircraft_assignment") and cal.model(terms) == "basic"
                and con.execute("""SELECT 1 FROM soc_legacy_migration
                    WHERE service=? AND source=? AND number_source=1""",
                    (service, terms["legs"][0].get("route"))).fetchone() is not None)
    return dict(terms, aircraft_assignment=cal.assignment_policy(terms, migrated=migrated))


def service_detail(con, service, include_draft):
    row = con.execute("SELECT * FROM soc_service WHERE id=?", (service,)).fetchone()
    versions = _revisions(con, {service}).get(service, [])[:HISTORY_LIMIT] if row else []
    if not row or (not include_draft and not versions):
        return None
    draft_terms = equipment_terms(con, service, json.loads(row["draft"])) if include_draft and row["draft"] else None
    revisions = []
    for recorded in versions:
        summary = {key: recorded[key] for key in ("rev", "effective", "state", "at", "terms")}
        if include_draft:
            summary.update(reason=recorded["reason"], actor=recorded["actor"])
            summary["terms"] = equipment_terms(con, service, summary["terms"])
        else:
            summary["terms"] = visible_terms(summary["terms"])
        revisions.append(summary)
    events = []
    if include_draft:
        # The audit retains the complete delta. Serve only a bounded excerpt in a detail response.
        events = [dict(r) for r in con.execute("""SELECT id,actor,at,action,
                        json_extract(detail,'$.effective') AS effective,
                        json_extract(detail,'$.reason') AS reason,
                        json_extract(detail,'$.flight_number_change') AS flight_number_change,
                        json_extract(detail,'$.excluded_retired_aircraft') AS excluded_retired_aircraft,
                        COALESCE(json_array_length(detail,'$.impacts'),0) AS affected
                        FROM soc_audit WHERE service=? ORDER BY id DESC LIMIT ?""", (service, HISTORY_LIMIT))]
    operations = []
    if include_draft:
        # The stored mission/sector key remains stable through renumbering.
        # Bound Advanced and Otto lookups by their service prefixes.
        basic = "BSC-" + service
        dated_id = dated.PREFIX + service
        operations = [dict(r) for r in con.execute("""SELECT 'human' AS source, flight_number, COUNT(*) AS flights
                        FROM pireps WHERE demo=0 AND review_status='Accepted'
                        AND (mission_id=? OR (mission_id>=? AND mission_id<?)) GROUP BY flight_number
            UNION ALL SELECT 'otto', flight_number, COUNT(*) FROM otto_flights
                        WHERE network='soc' AND status!='Cancelled' AND status='Completed'
                        AND ((source_id>=? AND source_id<?) OR (source_id>=? AND source_id<?))
                        GROUP BY flight_number ORDER BY source, flight_number""",
                    (basic, dated_id + ":", dated_id + ";", basic + ":", basic + ";", service + ":", service + ";"))]
        for event in events:
            if event["flight_number_change"]:
                event["flight_number_change"] = json.loads(event["flight_number_change"])
            if event["excluded_retired_aircraft"]:
                event["excluded_retired_aircraft"] = json.loads(event["excluded_retired_aircraft"])
    return dict(id=service, version=row["version"] if include_draft else None, draft=draft_terms,
                revisions=revisions, history=events, operations=operations, cancellations=[dict(r) for r in con.execute("""
                    SELECT id,flight,dep,arr,origin,destination,rev,leg,cancelled_at,reason,source FROM soc_cancellation
                    WHERE service=? ORDER BY dep DESC,id LIMIT ?""", (service,HISTORY_LIMIT))])


def timetable(con, filters, now, limit=75, *, commercial=False):
    day = cal.local_date(filters.get("start") or today(now).isoformat())
    last = cal.local_date(filters.get("end") or (day + timedelta(days=6)).isoformat())
    if not 0 <= (last - day).days < 31:
        raise ValueError("Choose a timetable range of 1–31 UTC days.")
    low = int(datetime.combine(day, datetime.min.time(), cal.UTC).timestamp())
    high = low + ((last - day).days + 1) * cal.DAY_SECONDS
    where = ["s.dep>=?", "s.dep<?"]
    args = [low, high]
    if origin := cal.text(filters.get("origin", ""), 4, "Origin").upper():
        where.append("s.origin=?")
        args.append(origin)
    if dest := cal.text(filters.get("destination", ""), 4, "Destination").upper():
        where.append("s.destination=?")
        args.append(dest)
    if service := cal.text(filters.get("service", ""), 32, "Service"):
        where.append("s.service=?")
        args.append(service)
    if number := cal.text(filters.get("number", ""), 14, "Flight number").upper():
        where.append("(s.namespace || s.number)=?")
        args.append(number)
    descending = filters.get("order") == "desc"
    if filters.get("after"):
        cursor = filters["after"].split(",", 1)
        if len(cursor) != 2 or len(cursor[1]) > 65:
            raise ValueError("Invalid timetable cursor.")
        where.append(f"(s.dep,s.id){'<' if descending else '>'}(?,?)")
        args.extend([_epoch_value(cursor[0]), cursor[1]])
    direction = "DESC" if descending else "ASC"
    columns = """, json_extract(r.terms,'$.customer') AS customer,
                 json_extract(r.terms,'$.customer_ref') AS customer_ref,
                 json_extract(r.terms,'$.contract_id') AS contract_id""" if commercial else ""
    join = "JOIN soc_revision r ON r.service=s.service AND r.rev=s.rev" if commercial else ""
    rows = [_sector(row) for row in con.execute(f"""SELECT s.*,c.cancelled_at,c.reason AS cancellation_reason,
                        c.source AS cancellation_source,
                        (SELECT p.review_status FROM pireps p WHERE p.mission_id='SOC:' || s.id AND COALESCE(p.demo,0)=0
                         ORDER BY p.id DESC LIMIT 1) AS report_status,
                        (SELECT CASE WHEN json_extract(b.data,'$.soc_started_at') IS NOT NULL THEN 'in progress'
                            ELSE 'booked' END FROM bookings b WHERE
                            CASE WHEN json_valid(b.data) THEN json_extract(b.data,'$.mission.soc.id') END=s.id) AS booking_status
                        ,(SELECT o.status FROM otto_flights o
                          WHERE o.network='soc' AND o.status!='Cancelled' AND o.source_id=s.id) AS otto_status
                        {columns} FROM soc_sector s {join}
                        LEFT JOIN soc_cancellation c ON c.id=s.id
                        WHERE {' AND '.join(where)} ORDER BY s.dep {direction},s.id {direction} LIMIT ?""", args + [limit + 1])]
    for row in rows:
        if row["cancelled_at"] is not None:
            row["state"] = "cancelled"
        elif row["report_status"] in ("Accepted","Pending"):
            row["state"] = "operated" if row["report_status"] == "Accepted" else "pending PIREP review"
        elif row["otto_status"]:
            row["state"] = "operated" if row["otto_status"] == "Completed" else (
                "booked" if row["otto_status"] == "Committed" else "in progress")
        elif row["booking_status"]:
            row["state"] = row["booking_status"]
        elif row["state"] == "planned" and row["dep"] <= now:
            row["state"] = "elapsed"
    cursor = None
    if len(rows) > limit:
        last_row = rows[limit - 1]
        cursor = f"{last_row['dep']},{last_row['id']}"
    coverage = generation(con)[1]
    return dict(sectors=rows[:limit], next=cursor, coverage=coverage, maintenance=coverage_health(coverage, now, con),
                start=day.isoformat(), end=last.isoformat())


def _epoch_value(value):
    if 1 <= len(value) <= 10 and value.isascii() and value.isdigit():
        return int(value)
    raise ValueError("Invalid timetable cursor timestamp.")


def rotation_terms(con, data, fleet, *, operational=False):
    if not isinstance(data, dict):
        raise ValueError("Enter a rotation plan.")
    start, end = (cal.local_date(data.get(key)) for key in ("start", "end"))
    if not 0 <= (end - start).days < cal.ROTATION_DAYS:
        raise ValueError("Choose a rotation window of at most 90 days.")
    days = sorted({cal.bounded(d, 0, 6, "Weekday") for d in cal.entries(data.get("weekdays"), 1, 7, "Weekdays")})
    aircraft = cal.text(data.get("aircraft", ""), 16, "Aircraft type").upper()
    if aircraft and (aircraft not in fleet or fleet[aircraft].get("retired")):
        raise ValueError("Choose an active aircraft type.")
    tail = cal.text(data.get("tail", ""), 24, "Preferred registration").upper()
    asset = con.execute("SELECT asset_id,type FROM airframes WHERE reg=?", (tail,)).fetchone() if tail else None
    if tail and (not asset or aircraft and asset["type"] != aircraft):
        raise ValueError("The preferred tail must exist and match the chosen type.")
    if asset and acmi_fleet.committed(con, asset["asset_id"]):
        raise ValueError(acmi_fleet.RESTRICTED)
    if not isinstance(data.get("legs"), list):
        raise ValueError("Add scheduled sectors.")
    legs = []
    for row in cal.entries(data["legs"], 2, cal.MAX_LEGS, "Rotation sectors"):
        row = cal.record(row, "rotation sector")
        service = cal.text(row.get("service"), 32, "Service", required=True)
        leg = cal.bounded(row.get("leg"), 1, cal.MAX_LEGS, "Sector")
        latest = con.execute("""SELECT COALESCE((SELECT terms FROM soc_revision
                                WHERE service=s.id ORDER BY rev DESC LIMIT 1),s.draft)
                                FROM soc_service s WHERE id=?""", (service,)).fetchone()
        if not latest or not latest[0] or len(json.loads(latest[0])["legs"]) < leg:
            raise ValueError("Choose an existing service and sector.")
        if not operational and cal.model(json.loads(latest[0])) == "basic":
            raise ValueError("Planned rotations require Advanced services.")
        legs.append(dict(service=service, leg=leg, offset=cal.bounded(row.get("offset", 0), -2, 7, "Service-day offset"),
                         turn=cal.bounded(row.get("turn", 0), 0, 1440, "Minimum ground minutes")))
    if operational:
        for reference, row in zip(legs, data["legs"]):
            stop = row.get("stop", "commercial")
            if stop not in ("technical", "commercial"):
                raise ValueError("Choose a technical or commercial stop for each sector.")
            reference["stop"] = stop
        if legs[-1]["stop"] != "commercial":
            raise ValueError("The final arrival must be a commercial stop.")
        legs[0]["turn"] = 0
    return dict(name=cal.text(data.get("name"), 90, "Rotation name", required=True), start=start.isoformat(),
                end=end.isoformat(), weekdays=days, aircraft=aircraft, tail=tail, asset=asset["asset_id"] if asset else None,
                legs=legs, retired=False)


def rotation_preview(con, terms, rid=None):
    related = _revisions(con, {leg["service"] for leg in terms["legs"]})
    start, finish = [cal.local_date(terms[key]) for key in ("start", "end")]
    cache = {}
    rows = {(r["service"], r["service_day"], r["leg"]): r for service, revs in related.items()
            for r in _project(service, revs, start - 2 * cal.DAY, finish + 7 * cal.DAY, cache)}
    tail = con.execute("SELECT reg,type,location,status FROM airframes WHERE asset_id=?", (terms["asset"],)).fetchone() if terms["asset"] else None
    warnings = set()
    if tail and acmi_fleet.committed(con, terms["asset"]):
        warnings.add(tail["reg"] + ": " + acmi_fleet.RESTRICTED)
    dated_sectors = []
    spans = []
    block_seconds = ground_seconds = elapsed_seconds = complete = operating = 0
    first_day, last_day = start, finish
    for date_value in cal.dates(start, finish):
        if date_value.weekday() not in terms["weekdays"]:
            continue
        operating += 1
        key = date_value.isoformat()
        previous, first, common_types = None, None, None
        actual = []
        for leg in terms["legs"]:
            day = (date_value + leg["offset"] * cal.DAY).isoformat()
            row = rows.get((leg["service"], day, leg["leg"]))
            if not row:
                warnings.add(f"{key}: A selected sector does not operate on {day}.")
                previous = None
                continue
            ground = None
            if previous:
                ground = (row["dep"] - previous["arr"]) // 60
                if previous["destination"] != row["origin"]:
                    warnings.add(f"{key}: Positioning gap {previous['destination']}–{row['origin']}.")
                if ground < leg["turn"]:
                    warnings.add(f"{key}: {ground} ground minutes before {row['origin']} departure. Allow {leg['turn']}.")
            common_types = set(row["types"]) if common_types is None else common_types & set(row["types"])
            aircraft = terms["aircraft"] or (tail["type"] if tail else None)
            if aircraft and aircraft not in row["types"]:
                warnings.add(f"{key}: {aircraft} is outside sector eligibility for {row['origin']}–{row['destination']}.")
            if not first:
                first = row
                if not spans and tail and (tail["location"] != row["origin"] or tail["status"] != "Available"):
                    warnings.add(f"{tail['reg']} is currently {tail['status']} at {tail['location']}. Verify positioning and availability.")
            previous = row
            actual.append(row)
            dated_sectors.append(dict(row, ground=ground, rotation_date=key))
            first_day = min(first_day, today(row["dep"]))
            last_day = max(last_day, today(row["arr"]))
        if common_types == set():
            warnings.add(f"{key}: No common aircraft type across the selected sectors.")
        if actual:
            block_seconds += sum(row["arr"] - row["dep"] for row in actual)
            ground_seconds += sum(max(0, b["dep"] - a["arr"]) for a, b in zip(actual, actual[1:]))
            elapsed_seconds += max(row["arr"] for row in actual) - min(row["dep"] for row in actual)
        if len(actual) == len(terms["legs"]):
            complete += 1
            spans.append((min(r["dep"] for r in actual), max(r["arr"] for r in actual), key))
    if terms["asset"]:
        for other in con.execute("SELECT id,terms FROM soc_rotation WHERE json_extract(terms,'$.asset')=?", (terms["asset"],)):
            saved = json.loads(other["terms"])
            if other["id"] == rid or saved["retired"]:
                continue
            # Compare current calendar, including retimes and exceptions after saving the plan.
            other_rows = list(_rotation_spans(con, saved, cache))
            for dep, arr, key in spans:
                if any(dep < b and a < arr for a, b in other_rows):
                    warnings.add(f"{key}: Preferred tail overlaps the rotation {saved['name']}.")
    calendar_days = (last_day - first_day).days + 1
    return dict(sectors=dated_sectors, warnings=sorted(warnings)[:MAX_ROTATION_WARNINGS], warning_count=len(warnings), days=complete,
                metrics=dict(sectors=len(dated_sectors), block=block_seconds//60, ground=ground_seconds//60,
                             elapsed=elapsed_seconds//60, operating_days=operating, calendar_days=calendar_days,
                             from_utc=first_day.isoformat(), through_utc=last_day.isoformat(),
                             block_hours_per_day=round(block_seconds/3600/calendar_days, 2) if dated_sectors else None))


def rotation_releases(con, services):
    return dict(con.execute("""SELECT service,MAX(rev) FROM soc_revision
                               WHERE service IN (SELECT value FROM json_each(?)) GROUP BY service""",
                            (encode(sorted(services)),)))


def recurring(con, filters, include_draft, now):
    data = summary_query(con, dict(filters, released="1", state="published", scheduling_model="advanced"), include_draft, now)
    releases = _revisions(con, {row["id"] for row in data["services"]})
    for row in data["services"]:
        revision = releases[row["id"]][0]
        terms = revision["terms"]
        release = revision["release"]
        first = max(today(now), cal.local_date(revision["effective"]), cal.local_date(terms["start"]))
        sectors, _ = cal.calendar(terms, release["zones"], release["eligible"], first=first,
                                 last=first + timedelta(days=13))
        row["sample"] = sectors[:len(terms["legs"])]
        row["eligible"] = release["eligible"]
    return data


def _rotation_spans(con, terms, cache):
    revs = _revisions(con, {leg["service"] for leg in terms["legs"]})
    first, last = [cal.local_date(terms[key]) for key in ("start", "end")]
    rows = {(r["service"],r["service_day"],r["leg"]): r for service, rs in revs.items()
            for r in _project(service, rs, first - 2 * cal.DAY, last + 7 * cal.DAY, cache)}
    for day in cal.dates(first, last):
        if day.weekday() in terms["weekdays"]:
            chosen = [rows.get((leg["service"], (day + leg["offset"] * cal.DAY).isoformat(), leg["leg"]))
                      for leg in terms["legs"]]
            if all(chosen):
                yield min(r["dep"] for r in chosen), max(r["arr"] for r in chosen)


def suggest_number(con, terms, service, weekday, parity, context, *, weekdays=None, block_id=None, paired_with=None):
    if parity not in ("any", "odd", "even"):
        raise ValueError("Choose any, odd or even outbound numbers.")
    key = terms.get("contract_id")
    managed = acmi.managed_reference(con, key)
    blocks = policies(con, contract=key if managed else None)
    occupied = occupied_pac(con, context)
    prefix = terms["namespace"]
    applicable = [b for b in blocks if b["namespace"] == prefix and not b["reserved"]
                  and (not b["customer"] or b["customer"].casefold() == terms["customer"].casefold())]
    if managed:
        applicable = [b for b in acmi_numbers.live(con, key) if b["namespace"] == prefix]
    if block_id is not None:
        applicable = [b for b in applicable if b["id"] == block_id]
    if not applicable:
        raise ValueError("Add an allowed number block for this namespace in Scheduling policy.")
    basic = cal.model(terms) == "basic"
    selected = dict(terms, numbers={"basic": 1} if basic else {str(day): 1 for day in weekdays or [weekday]})
    eligible = [leg["types"] for leg in terms["legs"]]
    prototype, errors = cal.calendar(selected, zone_map(con), eligible)
    if errors:
        return dict(errors=errors[:PREVIEW_LIMIT])
    cache = {}
    left = cal.local_date(terms["start"]) - timedelta(days=cal.MAX_OFFSET + 4) if not basic else None
    right = cal.last_date(terms, left) + timedelta(days=cal.MAX_OFFSET + 4) if left else None
    draft_numbers = set()
    claims = {}
    if basic:
        draft_numbers = {r[0] for r in con.execute("""SELECT numbers.value FROM soc_service,
            json_each(draft,'$.numbers') numbers WHERE soc_service.id!=? AND json_extract(draft,'$.namespace')=?""",
                                                    (service, prefix))}
        claims = operational_number_claims(con)
    attempts = 0
    for block in applicable:
        preferred = [n for n in (paired_with + 1, paired_with - 1)
                     if block["first"] <= n <= block["last"]] if paired_with else []
        for number in chain(preferred, (n for n in range(block["first"], block["last"] + 1) if n not in preferred)):
            attempts += 1
            if attempts > 2000:
                raise ValueError("No suggestion in the first 2,000 candidates. Choose a smaller allowed number block.")
            actual_parity = "odd" if number % 2 else "even"
            if (parity not in ("any", actual_parity) or block["parity"] not in ("any", actual_parity)
                    or number == paired_with or number in draft_numbers or number_problem(terms, number, blocks, occupied)):
                continue
            if basic and active_number_conflict(con, dict(service=service, terms=dict(terms, numbers={"basic": number})), claims):
                continue
            related = _candidate_ids(con, [dict(terms, numbers={"selected": number})]) - {service}
            releases = _revisions(con, related)
            if open_number_conflicts([(service, dict(selected, numbers={"candidate": number}), (terms["start"] or today(time.time()).isoformat()))], releases):
                continue
            existing = [sector for key, revs in releases.items()
                        for sector in _project(key, revs, left, right, cache)] if not basic else []
            candidate = [dict(row, service=service, number=number) for row in prototype]
            if _collisions(candidate, existing):
                continue
            preferred = 1 if number % 2 else -1
            paired = None
            return_days = {r["service_day"] for r in prototype}
            return_days |= {(cal.local_date(day) + cal.DAY).isoformat() for day in return_days}
            for neighbour in (number + preferred, number - preferred):
                if not 1 <= neighbour <= 999999 or number_problem(terms, neighbour, blocks, occupied):
                    continue
                if (managed or block_id is not None) and not any(
                    b["first"] <= neighbour <= b["last"] and b["parity"] in ("any","odd" if neighbour % 2 else "even")
                    for b in (applicable if managed else [block])
                ):
                    continue
                related_returns = _candidate_ids(con, [dict(terms, numbers={"pair": neighbour})])
                return_releases = _revisions(con, related_returns)
                if open_number_conflicts([("return", dict(selected, numbers={"pair": neighbour}), (terms["start"] or today(time.time()).isoformat()))], return_releases):
                    continue
                occupied_return_days = {sector["service_day"]
                    for key, revs in return_releases.items()
                    for sector in _project(key, revs, left, right, cache)
                    if sector["namespace"] == prefix and sector["number"] == neighbour} if not basic else set()
                if return_days.isdisjoint(occupied_return_days):
                    paired = neighbour
                    break
            return dict(number=number, return_number=paired, namespace=prefix, weekday=weekday)
    raise ValueError("No eligible number in the allowed blocks for this weekday.")

def import_releases(con, entries, *, exclude=()):
    return _revisions(con, _candidate_ids(con, [row["terms"] for row in entries]) - set(exclude))


def import_conflicts(con, entries, sectors, *, exclude=(), releases=None):
    if len(sectors) > cal.MAX_PROJECTION:
        raise ValueError(f"Preview at most {cal.MAX_PROJECTION:,} dated sectors at once.")
    related = import_releases(con, entries, exclude=exclude) if releases is None else releases
    line = {"csv:" + entry["key"]: entry["row"] for entry in entries}
    open_conflicts = open_number_conflicts(
        [("csv:" + entry["key"], entry["terms"], entry.get("effective", entry["terms"]["start"])) for entry in entries], related)
    return [dict(row=line[error["service"]] if error["service"] in line else line[error["other_service"]],
                 field="weekday_numbers", message=error["message"], date=error["date"])
            for error in _collisions(sectors, []) + _window_conflicts(sectors, related, {}) + open_conflicts]
