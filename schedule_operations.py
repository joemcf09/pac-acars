"""Use published sectors as offers for PAC's existing pilot booking lifecycle."""

from collections import defaultdict
from datetime import datetime, timedelta, timezone
import json
import os

import schedule_calendar as cal

PREFIX = "SOC:"
DIVISIONS = frozenset({"PAC Mainline", "PAC Feeder"})
def booking_hours():
    try:
        hours = int(os.environ.get("PAC_SOC_BOOKING_HOURS", "72"))
    except ValueError:
        hours = 72
    return min(cal.HORIZON_DAYS * 24, max(1, hours))


GRACE_SECONDS = 6 * 3600
RETENTION_SECONDS = 30 * cal.DAY_SECONDS
PAGE_SIZE = 48
BOOKED_SECTOR = "CASE WHEN json_valid(data) THEN json_extract(data,'$.mission.soc.id') END"
BOOKED_DEPARTURE = "CASE WHEN json_valid(data) THEN json_extract(data,'$.mission.soc.dep') END"
BOOKED_ROUTE = "CASE WHEN json_valid(data) THEN json_extract(data,'$.mission.soc.route_key') END"
SELECT = """SELECT s.*, json_extract(r.terms,'$.name') AS title,
    json_extract(r.terms,'$.customer') AS customer, json_extract(r.terms,'$.customer_ref') AS customer_ref,
    json_extract(r.terms,'$.contract_id') AS contract_id, json_array_length(r.terms,'$.legs') AS leg_count,
    json_extract(r.terms,'$.legs[' || (s.leg-1) || ']') AS leg_terms
    FROM soc_sector s JOIN soc_revision r ON r.service=s.service AND r.rev=s.rev"""
AVAILABLE_TAIL = """f.status='Available' AND NOT EXISTS (
    SELECT 1 FROM maint m WHERE m.asset_id=f.asset_id AND m.status='open'
    AND (m.severity='grounding' OR m.due<?))"""


def migrate(con):
    if not con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='soc_sector'").fetchone():
        return
    con.execute("""CREATE TABLE IF NOT EXISTS soc_operating_mode (
        id INTEGER PRIMARY KEY CHECK(id=1), mode TEXT NOT NULL CHECK(mode IN ('legacy','soc')),
        changed_at INTEGER, actor TEXT)""")
    con.execute("INSERT OR IGNORE INTO soc_operating_mode(id,mode) VALUES(1,'legacy')")
    con.execute(f"CREATE UNIQUE INDEX IF NOT EXISTS soc_held_sector ON bookings({BOOKED_SECTOR})")
    con.execute(f"CREATE INDEX IF NOT EXISTS soc_held_departure ON bookings({BOOKED_DEPARTURE})")
    con.execute(f"CREATE INDEX IF NOT EXISTS soc_held_route ON bookings({BOOKED_ROUTE})")
    con.execute("CREATE INDEX IF NOT EXISTS soc_sector_reports ON pireps(mission_id)")
    if "soc" not in {row[1] for row in con.execute("PRAGMA table_info(manual_pirep_booking_snapshots)")}:
        con.execute("ALTER TABLE manual_pirep_booking_snapshots ADD COLUMN soc TEXT")
    con.execute("""CREATE INDEX IF NOT EXISTS soc_booked_history ON manual_pirep_booking_snapshots(json_extract(soc,'$.id'))
                   WHERE soc IS NOT NULL""")
    con.execute("""CREATE TABLE IF NOT EXISTS soc_retention (
        service TEXT NOT NULL, departure_day TEXT NOT NULL, state TEXT NOT NULL, sectors INTEGER NOT NULL,
        PRIMARY KEY(service,departure_day,state)) WITHOUT ROWID""")
    con.execute("DROP TRIGGER IF EXISTS soc_sector_retain")
    con.execute("""CREATE TRIGGER IF NOT EXISTS soc_sector_protected_delete BEFORE DELETE ON soc_sector
                   WHEN NOT EXISTS (SELECT 1 FROM soc_retention WHERE service=OLD.service
                                    AND departure_day=date(OLD.dep,'unixepoch') AND state=OLD.state)
                     OR EXISTS (SELECT 1 FROM manual_pirep_booking_snapshots h WHERE h.soc IS NOT NULL
                                AND json_extract(h.soc,'$.id')=OLD.id)
                     OR EXISTS (SELECT 1 FROM pireps p WHERE p.mission_id='SOC:' || OLD.id)
                   BEGIN SELECT RAISE(ABORT,'Scheduled sector must be retained'); END""")


def mode(con):
    return dict(con.execute("SELECT mode,changed_at,actor FROM soc_operating_mode WHERE id=1").fetchone())


def ordinary_route(route):
    return bool(route and route.get("category") == "Scheduled"
                and not any(route.get(k) for k in ("training", "type_checkride", "contract", "charter", "tour", "rotation")))


def route_key(number, origin, destination):
    return f"{number}:{origin}:{destination}"


def protected_day(con, service, day):
    return con.execute("""SELECT 1 FROM soc_sector s
        JOIN manual_pirep_booking_snapshots h ON h.soc IS NOT NULL AND json_extract(h.soc,'$.id')=s.id
        WHERE s.service=? AND s.service_day=? LIMIT 1""", (service, day)).fetchone() is not None


def remember(con, pid, booking):
    sector = booking["mission"].get("soc")
    if sector:
        con.execute("""UPDATE manual_pirep_booking_snapshots SET soc=?
                       WHERE pilot_id=? AND booking_key=?""",
                    (json.dumps(sector), pid, str(booking["requested_at"])))


def available_clause():
    return f"""s.state='planned'
        AND NOT EXISTS (SELECT 1 FROM bookings b WHERE {BOOKED_SECTOR}=s.id)
        AND NOT EXISTS (SELECT 1 FROM pireps p WHERE p.mission_id=? || s.id AND COALESCE(p.demo,0)=0)
        AND NOT EXISTS (SELECT 1 FROM bookings b WHERE CASE WHEN json_valid(data) THEN
            {BOOKED_SECTOR} IS NULL AND json_extract(b.data,'$.mission.category')='Scheduled' AND (
                json_extract(b.data,'$.mission.id')=json_extract(r.terms,'$.legs[' || (s.leg-1) || '].route')
                OR (json_extract(b.data,'$.mission.id')=s.namespace || s.number
                    AND json_extract(b.data,'$.mission.origin.icao')=s.origin
                    AND json_extract(b.data,'$.mission.destination.icao')=s.destination))
            ELSE 0 END)"""


def find(con, identity, now):
    return con.execute(SELECT + f" WHERE s.id=? AND s.dep>? AND s.dep<? AND {available_clause()}",
                       (identity, now-GRACE_SECONDS, booking_limit(now), PREFIX)).fetchone()


def booking_limit(now):
    return now + booking_hours() * 3600


def active_types(row, fleet):
    published = json.loads(row["types"])
    leg = json.loads(row["leg_terms"])
    return [code for code in published if code in fleet and not fleet[code].get("retired")
            and fleet[code].get("division") in DIVISIONS
            and (not leg["divisions"] or fleet[code]["division"] in leg["divisions"])]


def browse(con, args, now, types, *, at_departure=False, ready_origin=None):
    if not types:
        return [], None
    lo, hi = now-GRACE_SECONDS, booking_limit(now)
    filters, values = ["s.dep>?", "s.dep<?", available_clause()], [lo, hi, PREFIX]
    if args.get("date"):
        date = cal.local_date(args["date"], "Departure date")
        midnight = datetime.combine(date, datetime.min.time(), timezone.utc).timestamp()
        values[1] = now + cal.HORIZON_DAYS * cal.DAY_SECONDS
        filters.extend(("s.dep>=?", "s.dep<?"))
        values.extend((midnight, midnight+cal.DAY_SECONDS))
    if ready_origin is not None:
        filters.extend(("s.origin=?", "s.dep<?"))
        values.extend((ready_origin, hi))
    for key in ("origin", "destination"):
        if args.get(key):
            filters.append(f"s.{key}=?")
            values.append(cal.text(args[key], 4, key).upper())
    if args.get("number"):
        filters.append("s.namespace || s.number=?")
        values.append(cal.text(args["number"], 12, "Flight number").upper())
    if args.get("after"):
        when, sep, identity = args["after"].partition(",")
        if not sep or not when.isascii() or not when.isdigit() or len(when)>10 or len(identity)>65:
            raise ValueError("Invalid timetable cursor.")
        filters.append("(s.dep,s.id)>(?,?)")
        values.extend((int(when), identity))
    matching_types = "t.value IN (SELECT value FROM json_each(?))"
    values.append(json.dumps(sorted(types)))
    if at_departure:
        matching_types += f""" AND EXISTS (SELECT 1 FROM airframes f
            WHERE f.location=s.origin AND f.type=t.value AND {AVAILABLE_TAIL})"""
        values.append(now)
    filters.append(f"EXISTS (SELECT 1 FROM json_each(s.types) t WHERE {matching_types})")
    rows = con.execute(SELECT + f" WHERE {' AND '.join(filters)} ORDER BY s.dep,s.id LIMIT ?", values+[PAGE_SIZE+1]).fetchall()
    last = rows[PAGE_SIZE-1] if len(rows)>PAGE_SIZE else None
    return rows[:PAGE_SIZE], f"{last['dep']},{last['id']}" if last else None


def snapshot(row, leg, baseline):
    result = {key: row[key] for key in ("id", "service", "rev", "leg", "leg_count", "service_day", "dep", "arr",
                                       "dep_local", "arr_local", "customer", "customer_ref", "contract_id")}
    number = f"{row['namespace']}{row['number']}"
    return dict(result, number=number, origin=row["origin"], destination=row["destination"],
                legacy_route=leg["route"], route_key=route_key(number, row["origin"], row["destination"]),
                divisions=leg["divisions"], baseline_payload=baseline)


def require_mode(con, mission, route):
    sector = mission.get("soc")
    active = mode(con)["mode"]
    if sector:
        if active != "soc":
            raise ValueError("Dated scheduled booking is unavailable in legacy mode.")
        return
    if ordinary_route(route) and not any(mission.get(k) for k in ("tour", "rotation", "charter", "trip", "urgent", "job", "live")):
        if active != "legacy":
            raise ValueError("Legacy scheduled booking has closed. Choose a dated flight on the Scheduled network board.")
        key = route_key(route["id"], route["origin"]["icao"], route["destination"]["icao"])
        if con.execute(f"""SELECT 1 FROM bookings WHERE {BOOKED_ROUTE}=?
            OR ({BOOKED_SECTOR} IS NOT NULL AND json_extract(data,'$.mission.soc.legacy_route')=?) LIMIT 1""",
                       (key, route["id"])).fetchone():
            raise ValueError("A dated booking still holds this scheduled service. Choose another flight.")


def validate_booking(con, mission, aircraft, fleet, now):
    sector = mission["soc"]
    row = find(con, sector["id"], now)
    if not row or row["rev"] != sector["rev"] or row["dep"] != sector["dep"]:
        raise ValueError("This dated sector changed or is no longer available. Refresh the Scheduled network board.")
    if aircraft not in active_types(row, fleet):
        raise ValueError("The aircraft is no longer eligible for this dated sector.")


def prune(con, now):
    # Remove entire unused occurrences together, keeping service/day/state totals.
    # Publication and extension both reject projection of a service day that has started.
    cutoff = now-RETENTION_SECONDS
    candidates = con.execute(f"""SELECT s.id,s.service,s.service_day FROM soc_sector s
        WHERE s.dep<? AND s.arr<? AND NOT EXISTS(SELECT 1 FROM soc_sector x
          WHERE x.service=s.service AND x.service_day=s.service_day AND (
            x.arr>=? OR EXISTS (SELECT 1 FROM bookings WHERE {BOOKED_SECTOR}=x.id)
            OR EXISTS (SELECT 1 FROM pireps p WHERE p.mission_id=? || x.id)
            OR EXISTS (SELECT 1 FROM manual_pirep_booking_snapshots h
                       WHERE h.soc IS NOT NULL AND json_extract(h.soc,'$.id')=x.id)))
        ORDER BY s.dep,s.id LIMIT 256""", (cutoff,cutoff,cutoff,PREFIX)).fetchall()
    groups = {(r["service"],r["service_day"]) for r in candidates}
    totals = defaultdict(int)
    for service, day in groups:
        for row in con.execute("""SELECT date(dep,'unixepoch'), state FROM soc_sector
                                  WHERE service=? AND service_day=?""", (service,day)):
            totals[service,row[0],row[1]] += 1
    con.executemany("""INSERT INTO soc_retention VALUES(?,?,?,?)
        ON CONFLICT(service,departure_day,state) DO UPDATE SET sectors=sectors+excluded.sectors""",
                    [(*k,v) for k,v in totals.items()])
    con.executemany("DELETE FROM soc_sector WHERE service=? AND service_day=?", sorted(groups))
    return sum(totals.values())
