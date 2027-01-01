"""Use published sectors as offers for PAC's existing pilot booking lifecycle."""

from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
import json
import os
import re
import time

import acmi_fleet
import aircraft_turnaround
from otto_state import SOC_HELD, migrate as migrate_otto
import schedule_calendar as cal

PREFIX = "SOC:"
DIVISIONS = cal.ADVANCED_DIVISIONS
POLICY_SETTING = "scheduled_operations_policy"
BOOKING_ENV = "PAC_SOC_BOOKING_HOURS"
MAX_BOOKING_HOURS = cal.HORIZON_DAYS * 24
MAX_DEPARTURE_HOURS = 72


@dataclass(frozen=True)
class DeparturePolicy:
    advance_hours: int = 24
    early_hours: int | None = 12
    late_hours: int = 12
    expire_at_next: bool = True

    def booking_limit(self, now):
        return now + self.advance_hours * 3600

    def earliest(self, departure):
        return None if self.early_hours is None else departure - self.early_hours * 3600


DEFAULT_POLICY = DeparturePolicy()
LEDGER = "soc_cancellation"


def policy(rules=None):
    stored = (rules or {}).get(POLICY_SETTING)
    stored = stored if isinstance(stored, dict) else {}
    values = asdict(DEFAULT_POLICY)
    override = environment_advance()
    if override is not None:
        values["advance_hours"] = override
    for key in values:
        if key in stored:
            try:
                values[key] = policy_value(key, stored[key])
            except ValueError:
                continue
    return DeparturePolicy(**values)


def environment_advance():
    try:
        hours = int(os.environ[BOOKING_ENV])
    except (KeyError, ValueError):
        return None
    return min(MAX_BOOKING_HOURS, max(1, hours))


def policy_value(key, value):
    if key == "expire_at_next":
        if type(value) is not bool:
            raise ValueError("Choose whether the next departure ends an unstarted booking.")
        return value
    if key == "early_hours" and value is None:
        return None
    minimum, maximum = (1,MAX_BOOKING_HOURS) if key == "advance_hours" else (0,MAX_DEPARTURE_HOURS)
    if type(value) is not int or not minimum <= value <= maximum:
        label = {"advance_hours":"Advance booking", "early_hours":"Early departure", "late_hours":"Late departure"}[key]
        raise ValueError(f"{label} must be a whole number of hours from {minimum} to {maximum}.")
    return value


def validate_policy(values):
    if not isinstance(values, dict) or set(values) - set(asdict(DEFAULT_POLICY)):
        raise ValueError("Choose valid scheduled operations settings.")
    return {key: policy_value(key, value) for key,value in values.items()}


def expiry_expression(config, alias="s"):
    base = f"{alias}.dep+{config.late_hours * 3600}"
    if not config.expire_at_next:
        return base
    return f"""MIN({base},COALESCE((SELECT n.dep FROM soc_sector n
        WHERE n.service={alias}.service AND n.leg={alias}.leg AND n.state='planned'
          AND n.dep>{alias}.dep ORDER BY n.dep LIMIT 1),{base}))"""


def departure_window(con, sector, config, now, *, started=False):
    row = con.execute(f"""SELECT {expiry_expression(config)} AS expires,
        EXISTS (SELECT 1 FROM {LEDGER} c WHERE c.id=s.id) AS cancelled FROM soc_sector s WHERE s.id=?""",
                      (sector["id"],)).fetchone()
    expires = row["expires"] if row else sector["dep"] + config.late_hours * 3600
    return window_status(sector["dep"], expires, config, now, started=started, cancelled=bool(row and row["cancelled"]))


def window_status(departure, expires, config, now, *, started=False, cancelled=False):
    earliest = config.earliest(departure)
    if started:
        state = "in_progress"
    elif cancelled or now >= expires:
        state = "expired"
    elif earliest is not None and now < earliest:
        state = "too_early"
    else:
        state = "early" if now < departure else "overdue" if now > departure else "available"
    return dict(earliest=earliest, expires=expires, state=state)


def departure_error(sector, window):
    if window["state"] == "expired":
        return "This dated departure expired unstarted. Choose another departure."
    if window["state"] == "pending_review":
        return "This dated flight already has a PIREP awaiting Staff review."
    if window["state"] == "too_early":
        at = datetime.fromtimestamp(window["earliest"], timezone.utc).strftime("%H%MZ on %d %b %Y")
        return f"{sector['number']} can start tracking from {at}. You can continue preparing in the meantime."
    return None


RETENTION_SECONDS = 30 * cal.DAY_SECONDS
PAGE_SIZE = 48
BOOKED_SECTOR = "CASE WHEN json_valid(data) THEN json_extract(data,'$.mission.soc.id') END"
BOOKED_DEPARTURE = "CASE WHEN json_valid(data) THEN json_extract(data,'$.mission.soc.dep') END"
BOOKED_ROUTE = "CASE WHEN json_valid(data) THEN json_extract(data,'$.mission.soc.route_key') END"
SELECT = """SELECT s.*, json_extract(r.terms,'$.name') AS title,
    json_extract(r.terms,'$.customer') AS customer, json_extract(r.terms,'$.customer_ref') AS customer_ref,
    json_extract(r.terms,'$.contract_id') AS contract_id, json_array_length(r.terms,'$.legs') AS leg_count,
    json_extract(r.terms,'$.aircraft_assignment') AS aircraft_assignment,
    json_extract(r.terms,'$.legs[' || (s.leg-1) || ']') AS leg_terms
    FROM soc_sector s JOIN soc_revision r ON r.service=s.service AND r.rev=s.rev"""
AVAILABLE_TAIL = """f.status='Available' AND NOT EXISTS (
    SELECT 1 FROM maint m WHERE m.asset_id=f.asset_id AND m.status='open'
    AND (m.severity='grounding' OR m.due<?))
    AND NOT EXISTS (SELECT 1 FROM soc_rotation_instance i WHERE i.asset=f.asset_id AND i.status IN ('active','review'))"""
ORDINARY_AVAILABLE_TAIL = AVAILABLE_TAIL + " AND " + acmi_fleet.ordinary_sql("f.asset_id")
DATED_AVAILABLE_TAIL = ORDINARY_AVAILABLE_TAIL + " AND " + aircraft_turnaround.ready_sql("f.asset_id", "s.dep")


def migrate(con):
    migrate_otto(con)
    if not con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='soc_sector'").fetchone():
        return
    con.execute("""CREATE TABLE IF NOT EXISTS soc_operating_mode (
        id INTEGER PRIMARY KEY CHECK(id=1), mode TEXT NOT NULL CHECK(mode IN ('legacy','soc')),
        changed_at INTEGER, actor TEXT)""")
    con.execute("INSERT OR IGNORE INTO soc_operating_mode(id,mode) VALUES(1,'legacy')")
    if "lifecycle_since" not in {row[1] for row in con.execute("PRAGMA table_info(soc_operating_mode)")}:
        con.execute("ALTER TABLE soc_operating_mode ADD COLUMN lifecycle_since INTEGER")
        con.execute("UPDATE soc_operating_mode SET lifecycle_since=? WHERE id=1", (int(time.time()),))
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
    con.execute("""CREATE INDEX IF NOT EXISTS soc_sector_recurrence
                   ON soc_sector(service,leg,dep) WHERE state='planned'""")
    con.execute("DROP TRIGGER IF EXISTS soc_sector_retain")
    con.execute("""CREATE TRIGGER IF NOT EXISTS soc_sector_protected_delete BEFORE DELETE ON soc_sector
                   WHEN NOT EXISTS (SELECT 1 FROM soc_retention WHERE service=OLD.service
                                    AND departure_day=date(OLD.dep,'unixepoch') AND state=
                                        CASE WHEN EXISTS (SELECT 1 FROM soc_cancellation WHERE id=OLD.id)
                                             THEN 'cancelled' ELSE OLD.state END)
                     OR EXISTS (SELECT 1 FROM manual_pirep_booking_snapshots h WHERE h.soc IS NOT NULL
                                AND json_extract(h.soc,'$.id')=OLD.id)
                     OR EXISTS (SELECT 1 FROM pireps p WHERE p.mission_id='SOC:' || OLD.id)
                     OR EXISTS (SELECT 1 FROM otto_flights o WHERE o.source_id=OLD.id AND o.network='soc' AND o.status!='Cancelled')
                   BEGIN SELECT RAISE(ABORT,'Scheduled sector must be retained'); END""")
    con.execute("""CREATE TRIGGER IF NOT EXISTS soc_otto_protected_update BEFORE UPDATE OF rev,state,dep,arr ON soc_sector
        WHEN (OLD.rev!=NEW.rev OR OLD.state!=NEW.state OR OLD.dep!=NEW.dep OR OLD.arr!=NEW.arr)
         AND EXISTS (SELECT 1 FROM otto_flights o WHERE o.source_id=OLD.id AND o.network='soc' AND o.status!='Cancelled')
        BEGIN SELECT RAISE(ABORT,'An Otto release protects this published departure'); END""")


def mode(con):
    return dict(con.execute("SELECT mode,changed_at,actor FROM soc_operating_mode WHERE id=1").fetchone())


def ordinary_route(route):
    return bool(route and route.get("category") == "Scheduled"
                and not any(route.get(k) for k in ("training", "type_checkride", "contract", "charter", "tour", "rotation")))


def route_key(number, origin, destination):
    return f"{number}:{origin}:{destination}"


def protected_day(con, service, day):
    return con.execute("""SELECT 1 FROM soc_rotation_instance i,json_each(i.plan,'$.sectors') leg
        WHERE i.status IN ('active','review') AND json_extract(leg.value,'$.service')=?
          AND json_extract(leg.value,'$.service_day')=?
        UNION ALL
        SELECT 1 FROM soc_sector s
        JOIN manual_pirep_booking_snapshots h ON h.soc IS NOT NULL AND json_extract(h.soc,'$.id')=s.id
        WHERE s.service=? AND s.service_day=?
        UNION ALL
        SELECT 1 FROM soc_sector s JOIN otto_flights o ON o.source_id=s.id
        WHERE s.service=? AND s.service_day=? AND o.network='soc' AND o.status!='Cancelled'
        LIMIT 1""", (service, day, service, day, service, day)).fetchone() is not None


def remember(con, pid, booking):
    sector = booking["mission"].get("soc") or booking["mission"].get("soc_basic")
    if sector:
        con.execute("""UPDATE manual_pirep_booking_snapshots SET soc=?
                       WHERE pilot_id=? AND booking_key=?""",
                    (json.dumps(sector), pid, str(booking["requested_at"])))


def cancellation_candidates(con, now, config, limit=24, *, include_booked=True):
    """Scan due departures and include unbooked sectors only from active SOC periods."""
    expiry = expiry_expression(config)
    activation = con.execute("""SELECT MIN(at) FROM soc_audit
        WHERE action='operating_mode' AND json_extract(detail,'$.mode')='soc'""").fetchone()[0]
    if activation is not None:
        since = con.execute("SELECT lifecycle_since FROM soc_operating_mode WHERE id=1").fetchone()[0]
        activation = max(activation,since or 0)
    booked_sector = BOOKED_SECTOR.replace("data","b.data")
    return con.execute(f"""SELECT s.*,b.pilot_id,b.data AS booking_data,b.requested_at,c.data AS checkpoint
        FROM soc_sector s
        LEFT JOIN bookings b ON {booked_sector}=s.id
        LEFT JOIN acars_checkpoints c ON c.pilot_id=b.pilot_id AND c.booking_at=b.requested_at
        WHERE s.state='planned' AND s.dep<=? AND {expiry}<=?
          AND NOT EXISTS (SELECT 1 FROM {LEDGER} x WHERE x.id=s.id)
          AND NOT EXISTS (SELECT 1 FROM soc_rotation_accounted_sector x WHERE x.id=s.id)
          AND NOT EXISTS (SELECT 1 FROM otto_flights WHERE source_id=s.id AND {SOC_HELD})
          AND NOT EXISTS (SELECT 1 FROM pireps p WHERE p.mission_id=? || s.id AND COALESCE(p.demo,0)=0)
          AND (? OR b.pilot_id IS NULL)
          AND (b.pilot_id IS NOT NULL OR (s.dep>=? AND (
              SELECT json_extract(detail,'$.mode') FROM soc_audit
              WHERE action='operating_mode' AND at<=s.dep ORDER BY id DESC LIMIT 1
          )='soc'))
          AND (b.pilot_id IS NULL OR (json_extract(b.data,'$.soc_started_at') IS NULL
            AND (COALESCE(json_extract(c.data,'$.record.demo'),0)=1
                 OR COALESCE(json_extract(b.data,'$.soc_session_demo'),0)=1 OR (
                COALESCE(CAST(json_extract(c.data,'$.record.oooi.out') AS REAL),0)<=0
                AND COALESCE(CAST(json_extract(c.data,'$.record.oooi.off') AS REAL),0)<=0))))
        ORDER BY s.dep,s.id LIMIT ?""",
                       (now,now,PREFIX,include_booked,activation,limit)).fetchall()


def record_cancellation(con, row, now, booking=None):
    booking = booking or {}
    reason = "BOOKING_EXPIRED" if row["pilot_id"] else "NO_PILOT_ASSIGNED"
    previous = None if booking else con.execute("""SELECT pilot_id,aircraft,tail
        FROM manual_pirep_booking_snapshots WHERE soc IS NOT NULL AND json_extract(soc,'$.id')=?
        ORDER BY booked_at DESC LIMIT 1""", (row["id"],)).fetchone()
    con.execute(f"""INSERT INTO {LEDGER}
        (id,service,service_day,leg,rev,flight,origin,destination,dep,arr,cancelled_at,reason,source,pilot_id,aircraft,airframe)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,'automatic_expiry',?,?,?) ON CONFLICT(id) DO NOTHING""",
                (*(row[key] for key in ("id","service","service_day","leg","rev")),
                 f"{row['namespace']}{row['number']}", row["origin"], row["destination"], row["dep"], row["arr"],
                 int(now), reason, previous["pilot_id"] if previous else row["pilot_id"],
                 previous["aircraft"] if previous else booking.get("aircraft"),
                 previous["tail"] if previous else booking.get("airframe")))


def movement_evidence(record):
    """OOOI comes from the recorder's off-block or airborne event, not opening ACARS."""
    clock = record.get("oooi") if isinstance(record, dict) else None
    if not isinstance(clock, dict) or record.get("demo"):
        return None
    return next((clock[key] for key in ("out","off") if type(clock.get(key)) in (int,float)
                 and 0 < clock[key] < 10**10), None)


def current_advanced_clause():
    """A retained dated row can outlive the revision which offered it."""
    return """EXISTS (SELECT 1 FROM soc_revision current
        WHERE current.service=s.service AND current.state='published'
        AND COALESCE(json_extract(current.terms,'$.scheduling_model'),'advanced')='advanced'
        AND json_extract(current.terms,'$.namespace')=s.namespace
        AND json_extract(current.terms,'$.numbers."' ||
            ((CAST(strftime('%w',s.service_day) AS INTEGER)+6)%7) || '"')=s.number
        AND current.rev=(SELECT MAX(p.rev) FROM soc_revision p
                         WHERE p.service=s.service AND p.effective<=s.service_day))"""


def available_clause():
    return f"""s.state='planned' AND {current_advanced_clause()}
        AND NOT EXISTS (SELECT 1 FROM {LEDGER} c WHERE c.id=s.id)
        AND NOT EXISTS (SELECT 1 FROM otto_flights WHERE source_id=s.id AND {SOC_HELD})
        AND NOT EXISTS (SELECT 1 FROM bookings b WHERE {BOOKED_SECTOR}=s.id)
        AND NOT EXISTS (SELECT 1 FROM pireps p WHERE p.mission_id=? || s.id AND COALESCE(p.demo,0)=0)
        AND NOT EXISTS (SELECT 1 FROM bookings b WHERE CASE WHEN json_valid(data) THEN
            {BOOKED_SECTOR} IS NULL AND json_extract(b.data,'$.mission.category')='Scheduled' AND (
                json_extract(b.data,'$.mission.id')=json_extract(r.terms,'$.legs[' || (s.leg-1) || '].route')
                OR (json_extract(b.data,'$.mission.id')=s.namespace || s.number
                    AND json_extract(b.data,'$.mission.origin.icao')=s.origin
                    AND json_extract(b.data,'$.mission.destination.icao')=s.destination))
            ELSE 0 END)"""


def find(con, identity, now, config, *, bookable=True):
    booking = " AND s.dep<=?" if bookable else ""
    args = [identity, now, PREFIX]
    if bookable:
        args.append(config.booking_limit(now))
    return con.execute(SELECT + f" WHERE s.id=? AND {expiry_expression(config)}>? AND {available_clause()}" + booking,
                       args).fetchone()


def active_types(row, fleet):
    published = json.loads(row["types"])
    leg = json.loads(row["leg_terms"])
    return [code for code in published if code in fleet and not fleet[code].get("retired")
            and fleet[code].get("division") in DIVISIONS
            and (not leg["divisions"] or fleet[code]["division"] in leg["divisions"])]


def operating_types_sql(con, resolve):
    if resolve is None:
        return "s.types"
    con.create_function("soc_operating_types", 4, resolve, deterministic=True)
    return """soc_operating_types(s.types, json_extract(r.terms,'$.legs[' || (s.leg-1) || ']'),
              json_extract(r.terms,'$.aircraft_assignment'), json_extract(r.terms,'$.contract_id'))"""


def discovery_dates(args, now):
    """Explicit calendar windows are UTC, while the original date option stays compatible."""
    today = datetime.fromtimestamp(now, timezone.utc).date()
    horizon = today + timedelta(days=cal.HORIZON_DAYS - 1)
    if preset := args.get("range"):
        ranges = {"today": (0,0), "tomorrow": (1,1), "next3": (0,2), "next7": (0,6)}
        if preset not in ranges:
            raise ValueError("Choose a timetable date preset.")
        first, last = ranges[preset]
        return today + timedelta(days=first), today + timedelta(days=last)
    if args.get("start") or args.get("end"):
        start = cal.local_date(args.get("start"), "First departure date")
        end = cal.local_date(args.get("end"), "Last departure date")
        if not today - timedelta(days=1) <= start <= end <= horizon:
            raise ValueError("Choose an ordered UTC date range within the published timetable horizon.")
        return start, end
    return None


def discovery_destinations(args):
    value = cal.text(args.get("destinations", ""), 1000, "Destinations")
    return [cal.text(code, 4, "Destination").upper() for code in value.split(",")] if value else []


def browse(con, args, now, types, *, at_departure=False, ready_origin=None, fleet=None, qualified=(),
           station="", search_airports=(), search_routes=(), rewards=None, account_ranks=None,
           restricted=(), cargo_routes=None, config=None, bookable_only=False, type_resolver=None):
    limit = cal.bounded(args.get("limit", PAGE_SIZE),1,PAGE_SIZE,"Flights per page")
    config = config or policy()
    expiry = expiry_expression(config)
    hi = config.booking_limit(now)
    end_of_day = (int(now)//cal.DAY_SECONDS+1)*cal.DAY_SECONDS
    horizon = end_of_day + (cal.HORIZON_DAYS-1)*cal.DAY_SECONDS
    filters = ["s.dep>?", "s.dep<?", expiry+">?", available_clause()]
    values = [now-config.late_hours*3600, horizon, now, PREFIX]
    dates = discovery_dates(args, now)
    if args.get("operational") == "1":
        early = config.early_hours if config.early_hours is not None else config.advance_hours
        filters.append("(s.dep<? OR s.dep<=?)")
        values.extend((end_of_day, now+early*3600))
    elif dates:
        low, high = (datetime.combine(day, datetime.min.time(), timezone.utc).timestamp() for day in dates)
        values[1] = high + cal.DAY_SECONDS
        filters.append("s.dep>=?")
        values.append(low)
    elif args.get("date"):
        date = cal.local_date(args["date"], "Departure date")
        midnight = datetime.combine(date, datetime.min.time(), timezone.utc).timestamp()
        values[1] = now + cal.HORIZON_DAYS * cal.DAY_SECONDS
        filters.extend(("s.dep>=?", "s.dep<?"))
        values.extend((midnight, midnight+cal.DAY_SECONDS))
    if ready_origin is not None:
        filters.append("s.origin=?")
        values.append(ready_origin)
    if bookable_only or ready_origin is not None:
        filters.append("s.dep<=?")
        values.append(hi)
    if restricted:
        filters.append("NOT EXISTS (SELECT 1 FROM json_each(?) WHERE instr(s.origin,value)=1 OR instr(s.destination,value)=1)")
        values.append(json.dumps(restricted))
    for key in ("origin", "destination"):
        if args.get(key):
            filters.append(f"s.{key}=?")
            values.append(cal.text(args[key], 4, key).upper())
    if args.get("number"):
        filters.append("s.namespace || s.number=?")
        values.append(cal.text(args["number"], 12, "Flight number").upper())
    if args.get("station"):
        filters.append("s.origin=?")
        values.append(cal.text(args["station"],4,"Departure station").upper())
    # Keep the legacy API values (including medium's inclusive 300-minute limit).
    legacy_lengths = {"short":"(s.arr-s.dep)<7200", "medium":"(s.arr-s.dep) BETWEEN 7200 AND 18000", "long":"(s.arr-s.dep)>18000"}
    length = args.get("length")
    ranges = {"under-2h":(1,120), "2-4h":(120,240), "4-7h":(240,420),
              "7-10h":(420,600), "10h-plus":(600,None)}
    if legacy_filter := legacy_lengths.get(length):
        filters.append(legacy_filter)
    elif bounds := ranges.get(length):
        block_minutes = "CAST((s.arr-s.dep)/60 AS INTEGER)"
        minimum, maximum = bounds
        filters.append(f"{block_minutes}>=?")
        values.append(minimum)
        if maximum is not None:
            filters.append(f"{block_minutes}<?")
            values.append(maximum)
    legacy_route = "json_extract(r.terms,'$.legs[' || (s.leg-1) || '].route')"
    if cargo_routes is not None:
        filters.append(f"{legacy_route} IN (SELECT value FROM json_each(?))")
        values.append(json.dumps(cargo_routes))
    if q := cal.text(args.get("q", ""), 100, "Flight search").casefold():
        airports = json.dumps(sorted(search_airports))
        filters.append(f"""(instr(lower(s.namespace || s.number),?) OR instr(lower(s.origin),?) OR
            instr(lower(s.destination),?) OR instr(lower(json_extract(r.terms,'$.name')),?) OR
            s.origin IN (SELECT value FROM json_each(?)) OR s.destination IN (SELECT value FROM json_each(?))
            OR {legacy_route} IN (SELECT value FROM json_each(?))
            OR ({legacy_route}='' AND instr('general cargo',?)) OR instr('scheduled',?))""")
        values.extend((q,q,q,q,airports,airports,json.dumps(sorted(search_routes)),q,q))
    if destinations := discovery_destinations(args):
        filters.append("s.destination IN (SELECT value FROM json_each(?))")
        values.append(json.dumps(destinations))
    matching_types = "t.value IN (SELECT value FROM json_each(?))"
    values.append(json.dumps(sorted(types)))
    active_division = """(COALESCE(json_array_length(r.terms,'$.legs[' || (s.leg-1) || '].divisions'),0)=0 OR
        json_extract(?, '$.' || t.value) IN (SELECT value FROM json_each(r.terms,'$.legs[' || (s.leg-1) || '].divisions')))"""
    divisions = json.dumps({code: info["division"] for code,info in (fleet or {}).items() if info.get("division")})
    choices = operating_types_sql(con, type_resolver)
    if type_resolver is None and fleet is not None:
        matching_types += " AND " + active_division
        values.append(divisions)
    if at_departure:
        matching_types += f""" AND EXISTS (SELECT 1 FROM airframes f
            WHERE f.location=s.origin AND f.type=t.value AND {DATED_AVAILABLE_TAIL})"""
        values.append(now)
    filters.append(f"EXISTS (SELECT 1 FROM json_each({choices}) t WHERE {matching_types})")
    sorts = {"earliest":"s.dep", "latest":"-s.dep", "number":"soc_flight_order(s.namespace || s.number)",
             "origin":"s.origin", "destination":"s.destination", "short":"s.arr-s.dep", "long":"s.dep-s.arr",
             "pay":"s.dep-s.arr", "points":f"-COALESCE(json_extract(?, '$.' || json_quote({legacy_route})),0)"}
    sort = args.get("sort") or "earliest"
    sort_values = []
    if sort == "suggested":
        division_filter = "" if type_resolver else " AND " + active_division
        expression = f"""-(CASE WHEN s.origin=? THEN 4 ELSE 0 END + 2 * EXISTS (
             SELECT 1 FROM json_each({choices}) t JOIN airframes f ON f.type=t.value AND f.location=s.origin
             WHERE t.value IN (SELECT value FROM json_each(?)){division_filter} AND {DATED_AVAILABLE_TAIL}))"""
        sort_values = [station, json.dumps(sorted(set(qualified) & set(types))), *([] if type_resolver else [divisions]), now]
    else:
        if sort not in sorts:
            raise ValueError("Choose a supported timetable sort.")
        expression = sorts[sort]
        if sort == "points":
            sort_values = [json.dumps(rewards or {})]
        if sort == "number":
            con.create_function("soc_flight_order", 1, flight_order, deterministic=True)
    rank = "COALESCE(json_extract(?,'$.' || s.destination),3)" if account_ranks else "0"
    if account_ranks:
        sort_values.append(json.dumps(account_ranks))
    after = args.get("after")
    cursor = []
    legacy_cursor = not args.get("sort") and not account_ranks
    if after:
        try:
            if legacy_cursor:
                timestamp, identity = after.split(",",1)
                key, when, priority = int(timestamp), int(timestamp), 0
            else:
                priority, key, when, identity = json.loads(after)
            key_type = str if sort in {"number","origin","destination"} else int
            if (type(key) is not key_type or type(when) is not int or not 0 <= when < 10**10 or
                    type(priority) is not int or not 0 <= priority <= 3 or not isinstance(identity,str) or len(identity)>65):
                raise ValueError
            cursor = [priority,key,when,identity]
        except (ValueError, TypeError, OverflowError):
            raise ValueError("Invalid timetable cursor.") from None
    if not types:
        return [], None, 0
    where = " WHERE " + " AND ".join(filters)
    total = (con.execute("SELECT COUNT(*) FROM ("+SELECT+where+")",values).fetchone()[0]
             if args.get("limit") else None)
    selected = SELECT.replace("SELECT s.*,",f"SELECT s.*, {expression} AS sort_key, {rank} AS sort_rank, {expiry} AS effective_expiry,",1)
    boundary = "WHERE (sort_rank,sort_key,dep,id)>(?,?,?,?)" if cursor else ""
    rows = con.execute(f"""WITH offered AS ({selected}{where})
                        SELECT * FROM offered {boundary} ORDER BY sort_rank,sort_key,dep,id LIMIT ?""",
                       sort_values+values+cursor+[limit+1]).fetchall()
    next_cursor = None
    if len(rows)>limit:
        last = rows[limit-1]
        next_cursor = (f"{last['dep']},{last['id']}" if legacy_cursor else
                       json.dumps([last[k] for k in ("sort_rank","sort_key","dep","id")], separators=(",",":")))
    return rows[:limit], next_cursor, total


def flight_order(value):
    return re.sub(r"[0-9]+", lambda match: match[0].zfill(12), value.upper())


def automatic_dispatch_candidate(con, identity, now, config):
    """Return a current, ordinary Advanced departure for a future dispatch policy."""
    if mode(con)["mode"] != "soc" or not isinstance(identity, str):
        return None
    row = find(con, identity, now, config)
    return row if row and not row["contract_id"] else None


def snapshot(row, leg, baseline):
    result = {key: row[key] for key in ("id", "service", "rev", "leg", "leg_count", "service_day", "dep", "arr",
                                       "dep_local", "arr_local", "customer", "customer_ref", "contract_id")}
    number = f"{row['namespace']}{row['number']}"
    return dict(result, number=number, origin=row["origin"], destination=row["destination"],
                legacy_route=leg["route"], route_key=route_key(number, row["origin"], row["destination"]),
                divisions=leg["divisions"], baseline_payload=baseline)


def require_mode(con, mission, route):
    sector = mission.get("soc") or mission.get("soc_basic")
    active = mode(con)["mode"]
    if sector:
        if active != "soc":
            raise ValueError("SOC scheduled booking is unavailable in legacy mode.")
        return
    if ordinary_route(route) and not any(mission.get(k) for k in ("tour", "rotation", "charter", "trip", "urgent", "job", "live")):
        if active != "legacy":
            raise ValueError("Legacy scheduled booking has closed. Choose a dated flight on the Scheduled network board.")
        key = route_key(route["id"], route["origin"]["icao"], route["destination"]["icao"])
        if con.execute(f"""SELECT 1 FROM bookings WHERE {BOOKED_ROUTE}=?
            OR ({BOOKED_SECTOR} IS NOT NULL AND json_extract(data,'$.mission.soc.legacy_route')=?) LIMIT 1""",
                       (key, route["id"])).fetchone():
            raise ValueError("A dated booking still holds this scheduled service. Choose another flight.")
        if con.execute("""SELECT 1 FROM otto_flights WHERE network='soc' AND status IN ('Committed','Enroute','Settling')
            AND json_extract(detail,'$.booking.mission.soc.legacy_route')=? LIMIT 1""", (route["id"],)).fetchone():
            raise ValueError("A dated Otto commitment still holds this scheduled service. Choose another flight.")


def validate_booking(con, mission, now, config):
    sector = mission["soc"]
    row = find(con, sector["id"], now, config)
    if not row or row["rev"] != sector["rev"] or row["dep"] != sector["dep"]:
        raise ValueError("This dated sector changed or is no longer available. Refresh the Scheduled network board.")
    return row


def has_prune_candidates(con, now):
    cutoff = now - RETENTION_SECONDS
    return con.execute("SELECT 1 FROM soc_sector WHERE dep<? AND arr<? LIMIT 1", (cutoff, cutoff)).fetchone() is not None


def prune(con, now):
    # Remove entire unused occurrences together, keeping service/day/state totals.
    # Publication and extension both reject projection of a service day that has started.
    cutoff = now-RETENTION_SECONDS
    candidates = con.execute(f"""SELECT s.id,s.service,s.service_day FROM soc_sector s
        WHERE s.dep<? AND s.arr<? AND NOT EXISTS(SELECT 1 FROM soc_sector x
          WHERE x.service=s.service AND x.service_day=s.service_day AND (
            x.arr>=? OR EXISTS (SELECT 1 FROM bookings WHERE {BOOKED_SECTOR}=x.id)
            OR EXISTS (SELECT 1 FROM otto_flights WHERE source_id=x.id AND {SOC_HELD})
            OR EXISTS (SELECT 1 FROM pireps p WHERE p.mission_id=? || x.id)
            OR EXISTS (SELECT 1 FROM manual_pirep_booking_snapshots h
                       WHERE h.soc IS NOT NULL AND json_extract(h.soc,'$.id')=x.id)))
        ORDER BY s.dep,s.id LIMIT 256""", (cutoff,cutoff,cutoff,PREFIX)).fetchall()
    groups = {(r["service"],r["service_day"]) for r in candidates}
    totals = defaultdict(int)
    for service, day in groups:
        for row in con.execute("""SELECT date(s.dep,'unixepoch'),
            CASE WHEN c.id IS NULL THEN s.state ELSE 'cancelled' END
            FROM soc_sector s LEFT JOIN soc_cancellation c ON c.id=s.id
            WHERE s.service=? AND s.service_day=?""", (service,day)):
            totals[service,row[0],row[1]] += 1
    con.executemany("""INSERT INTO soc_retention VALUES(?,?,?,?)
        ON CONFLICT(service,departure_day,state) DO UPDATE SET sectors=sectors+excluded.sectors""",
                    [(*k,v) for k,v in totals.items()])
    con.executemany("DELETE FROM soc_sector WHERE service=? AND service_day=?", sorted(groups))
    return sum(totals.values())
