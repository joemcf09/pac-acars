"""Aircraft maintenance programs and shared operational restrictions."""
from calendar import monthrange
from datetime import datetime, timezone
import json
import math
import re
import time

import heavy_check

DAY = 86400
CATEGORIES = ("LINE", "A", "B", "C", "D", "UNSCHEDULED")
DUE = frozenset({"Due", "Overdue"})
OCCUPIED = ("in_maintenance", "awaiting_approval")
LIVE = ("reserved", *OCCUPIED)
ACTIVE_AOG = "status IN ('awaiting_parts','repairing')"
DEFAULT_PROGRAM = "pac-default"


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def defaults():
    return dict(name="PAC simulation program", selector="*", compression=1, checks=[
        dict(code=code, name=name, description="", enabled=code != "LINE",
             hours=hours, cycles=0, months=months, days=1 if code == "LINE" else 0, warning_hours=warning, warning_cycles=0,
             warning_days=30, downtime_hours=downtime, capability=cap, types=[], includes=includes)
        for code, name, hours, months, warning, downtime, cap, includes in (
            ("LINE", "Line maintenance", 0, 0, 0, 1, "LINE", []),
            ("A", "A-check", 500, 0, 50, 4, "LINE", []),
            ("B", "B-check", 1500, 6, 150, 18, "B", []),
            ("C", "C-check", 6000, 24, 300, 96, "C", ["A"]),
            ("D", "Heavy Maintenance Visit", 24000, 72, 600, 360, "D", []),
            ("UNSCHEDULED", "Unscheduled maintenance", 0, 0, 0, 4, "LINE", []),
        )])


def migrate(con, now=None):
    now = time.time() if now is None else now
    if "mx_legacy_ferry" not in {row[1] for row in con.execute("PRAGMA table_info(airframes)")}:
        con.execute("ALTER TABLE airframes ADD COLUMN mx_legacy_ferry INTEGER NOT NULL DEFAULT 0")
    con.execute("""CREATE TABLE IF NOT EXISTS mx_control (
        id INTEGER PRIMARY KEY CHECK(id=1), enabled INTEGER NOT NULL, revision INTEGER NOT NULL, initialized REAL NOT NULL)""")
    con.execute("INSERT OR IGNORE INTO mx_control VALUES (1,0,1,?)", (now,))
    con.execute("""CREATE TABLE IF NOT EXISTS mx_programs (
        id TEXT PRIMARY KEY, selector TEXT NOT NULL UNIQUE, revision INTEGER NOT NULL, data TEXT NOT NULL)""")
    con.execute("INSERT OR IGNORE INTO mx_programs VALUES (?,?,1,?)", (DEFAULT_PROGRAM, "*", encode(defaults())))
    con.execute("""CREATE TABLE IF NOT EXISTS mx_baselines (
        asset_id TEXT NOT NULL, check_code TEXT NOT NULL, hours REAL NOT NULL, cycles INTEGER NOT NULL,
        calendar_start REAL NOT NULL, basis TEXT NOT NULL, event_id TEXT,
        PRIMARY KEY(asset_id,check_code))""")
    con.execute("""CREATE TABLE IF NOT EXISTS mx_events (
        id TEXT PRIMARY KEY, asset_id TEXT, registration TEXT, aircraft_type TEXT,
        kind TEXT NOT NULL, recorded REAL NOT NULL, actor TEXT NOT NULL, data TEXT NOT NULL)""")
    con.execute("CREATE INDEX IF NOT EXISTS mx_events_asset ON mx_events(asset_id,recorded DESC)")
    con.execute("""CREATE TABLE IF NOT EXISTS mx_movements (
        source TEXT NOT NULL, flight_id TEXT NOT NULL, asset_id TEXT NOT NULL,
        arrived REAL NOT NULL, hours REAL NOT NULL, result TEXT NOT NULL,
        PRIMARY KEY(source,flight_id))""")
    con.execute("CREATE INDEX IF NOT EXISTS mx_movements_recent ON mx_movements(asset_id,arrived)")
    con.execute("""CREATE TABLE IF NOT EXISTS mx_providers (
        id TEXT PRIMARY KEY, name TEXT NOT NULL, active INTEGER NOT NULL, data TEXT NOT NULL)""")
    con.execute("""CREATE TABLE IF NOT EXISTS mx_facilities (
        id TEXT PRIMARY KEY, provider_id TEXT NOT NULL, airport TEXT NOT NULL, name TEXT NOT NULL,
        active INTEGER NOT NULL, data TEXT NOT NULL)""")
    con.execute("""CREATE TABLE IF NOT EXISTS mx_orders (
        id TEXT PRIMARY KEY, asset_id TEXT NOT NULL, check_code TEXT NOT NULL,
        facility_id TEXT NOT NULL, state TEXT NOT NULL, starts REAL, ends REAL, inducted REAL,
        completed REAL, updated REAL NOT NULL, data TEXT NOT NULL)""")
    con.execute("CREATE INDEX IF NOT EXISTS mx_orders_asset ON mx_orders(asset_id,state)")
    con.execute("CREATE INDEX IF NOT EXISTS mx_orders_slots ON mx_orders(facility_id,state,starts,ends)")
    con.execute("""CREATE UNIQUE INDEX IF NOT EXISTS mx_orders_occupied ON mx_orders(asset_id)
        WHERE state IN ('in_maintenance','awaiting_approval')""")
    con.execute("""CREATE UNIQUE INDEX IF NOT EXISTS mx_orders_open_check ON mx_orders(asset_id,check_code)
        WHERE state NOT IN ('completed','cancelled')""")
    for action, condition in (("INSERT", "NEW.asset_id IS NOT NULL"),
                              ("UPDATE OF asset_id", "OLD.asset_id IS NULL AND NEW.asset_id IS NOT NULL")):
        name = action.split()[0].lower()
        sql = "".join(f"""INSERT OR IGNORE INTO mx_baselines VALUES
            (NEW.asset_id,'{code}',COALESCE(NEW.hours,0),COALESCE(NEW.cycles,0),
             CAST(strftime('%s','now') AS REAL),'simulated initialization',NULL);""" for code in CATEGORIES)
        con.execute(f"""CREATE TRIGGER IF NOT EXISTS mx_initialize_{name} AFTER {action} ON airframes
            WHEN {condition} BEGIN {sql} END""")
    for frame in con.execute("SELECT * FROM airframes WHERE asset_id IS NOT NULL"):
        initialize(con, frame, now)

    con.execute("INSERT OR IGNORE INTO mx_providers VALUES ('pac', 'PAC Technical Services', 1, ?)",
                (encode(dict(kind="PAC", relationship="Internal", contact="", notes="Simulated PAC provider")),))
    for airport, checks, bays in (
        ("KCVG", ["LINE", "B", "C", "D"], 2), ("LIMC", ["LINE", "B", "C", "D"], 1),
        ("VHHH", ["LINE", "B", "C", "D"], 1), ("KMIA", ["LINE", "B"], 1), ("PANC", ["LINE"], 1),
    ):
        con.execute("INSERT OR IGNORE INTO mx_facilities VALUES (?,?,?,?,1,?)",
                    ("pac-" + airport.lower(), "pac", airport, "PAC Technical Services " + airport,
                     encode(dict(checks=checks, types=["*"], families=[], sizes=["narrowbody", "widebody"],
                                 bays=bays, lead_hours=0, turnaround=1, turnaround_hours=0,
                                 cost_multiplier=1, hourly_cost=0, aog=True, notes="Simulated PAC facility and capacity"))))


def control(con):
    return dict(con.execute("SELECT enabled,revision,initialized FROM mx_control WHERE id=1").fetchone())


def enabled(con):
    return bool(con.execute("SELECT enabled FROM mx_control WHERE id=1").fetchone()[0])


def initialize(con, frame, now):
    if not frame["asset_id"]:
        return
    for code in CATEGORIES:
        con.execute("""INSERT OR IGNORE INTO mx_baselines VALUES (?,?,?,?,?,'simulated initialization',NULL)""",
                    (frame["asset_id"], code, frame["hours"] or 0, frame["cycles"] or 0, now))


def program(con, aircraft):
    from va import rating_family
    family = "family:" + rating_family(aircraft)
    row = con.execute("""SELECT * FROM mx_programs WHERE selector IN (?,?,'*')
        ORDER BY CASE selector WHEN ? THEN 0 WHEN ? THEN 1 ELSE 2 END LIMIT 1""",
                      (aircraft, family, aircraft, family)).fetchone()
    return dict(json.loads(row["data"]), id=row["id"], revision=row["revision"])


def number(value, label, minimum=0, maximum=1_000_000, integer=False):
    if type(value) not in (int, float) or not math.isfinite(value) or not minimum <= value <= maximum:
        raise ValueError(f"Enter a valid {label} from {minimum} to {maximum}.")
    if integer and int(value) != value:
        raise ValueError(f"{label.capitalize()} must be a whole number.")
    return int(value) if integer else value


def text(value, label, limit=300, *, required=False):
    if not isinstance(value, str) or len(value) > limit or (required and not value.strip()):
        raise ValueError(f"Enter a valid {label} (up to {limit} characters).")
    return value.strip()


def choices(value, permitted, label, *, required=False):
    if (not isinstance(value, list) or (required and not value)
            or any(not isinstance(item, str) or item not in permitted for item in value)):
        raise ValueError(f"Choose valid {label}.")
    return list(dict.fromkeys(value))


def flag(value, label):
    if type(value) is not bool:
        raise ValueError(f"Choose whether {label}.")
    return value


def calendar_end(start, months, days):
    instant = datetime.fromtimestamp(start, timezone.utc)
    year, month = divmod(instant.year * 12 + instant.month - 1 + months, 12)
    return instant.replace(year=year, month=month + 1,
                           day=min(instant.day, monthrange(year, month + 1)[1])).timestamp() + days * DAY


def status(remaining, warnings):
    values = [value for value in remaining if value is not None]
    if any(value < 0 for value in values):
        return "Overdue"
    if any(value == 0 for value in values):
        return "Due"
    if any(value is not None and value <= limit for value, limit in zip(remaining, warnings)):
        return "Approaching due"
    return "Current"


def progress(con, frame, now, *, forecast=False, selected=None, baselines=None):
    selected = selected or program(con, frame["type"])
    if baselines is None:
        baselines = {r["check_code"]: r for r in con.execute(
            "SELECT * FROM mx_baselines WHERE asset_id=?", (frame["asset_id"],))}
    usage = (0, 0)
    if forecast:
        load = con.execute("""SELECT COUNT(*) AS cycles, SUM(hours) AS hours, MIN(arrived) AS first
            FROM mx_movements WHERE asset_id=? AND arrived BETWEEN ? AND ?""",
                           (frame["asset_id"], now - 30 * DAY, now)).fetchone()
        if load["cycles"] >= 3:
            days = max(7, (now - load["first"]) / DAY)
            usage = ((load["hours"] or 0) / days, load["cycles"] / days)
    result = []
    for check in selected["checks"]:
        if not check["enabled"] or (check["types"] and frame["type"] not in check["types"]):
            continue
        code = check["code"]
        baseline = baselines.get(code)
        start = baseline["calendar_start"] if baseline else now
        hours = ((frame["hours"] or 0) - baseline["hours"]) if baseline else 0
        cycles = ((frame["cycles"] or 0) - baseline["cycles"]) if baseline else 0
        if code in ("A", "C"):
            hours = frame["hours_since_check" if code == "A" else "hours_since_heavy"] or 0
        hours = max(0, hours)
        cycles = max(0, cycles)
        deadline = calendar_end(start, check["months"], check["days"]) if check["months"] or check["days"] else None
        remaining = (round(check["hours"] - hours, 8) if check["hours"] else None,
                     check["cycles"] - cycles if check["cycles"] else None,
                     (deadline - now) / DAY if deadline is not None else None)
        dates = [("Calendar", deadline)] if deadline is not None else []
        for label, rate, value in zip(("Hours", "Cycles"), usage, remaining[:2]):
            if value is not None and value <= 0:
                dates.append(("Limit reached", now))
            elif rate and value is not None:
                dates.append((label, now + value / rate * DAY))
        basis, due = min(dates, key=lambda date: date[1]) if dates else (None, None)
        result.append(dict(check, hours_since=round(hours, 4), cycles_since=cycles,
                           calendar_since_days=round(max(0, now - start) / DAY, 3),
                           hours_left=remaining[0], cycles_left=remaining[1], calendar_due=deadline,
                           calendar_left_days=remaining[2], forecast_due=due, forecast_basis=basis,
                           status=status(remaining, (check["warning_hours"], check["warning_cycles"], check["warning_days"])),
                           last_event=baseline["event_id"] if baseline else None,
                           basis=baseline["basis"] if baseline else "simulated initialization"))
    return result


def aog_open(con, frame):
    return con.execute(f"SELECT 1 FROM aog_cases WHERE reg=? AND {ACTIVE_AOG} LIMIT 1",
                       (frame["reg"],)).fetchone() is not None


def occupied(con, asset):
    return con.execute("""SELECT 1 FROM mx_orders WHERE asset_id=?
        AND state IN ('in_maintenance','awaiting_approval') LIMIT 1""", (asset,)).fetchone() is not None


def restrictions(con, frame, now=None, *, expanded=None, legacy_ferry=False, legacy_limits=None,
                 checks=None, evidence=None):
    """Reasons independent of the displayed availability or current booking state."""
    from va import A_CHECK_HOURS, blocking_airframe_writeup
    now = time.time() if now is None else now
    expanded = enabled(con) if expanded is None else expanded
    reasons = []
    if evidence is None:
        evidence = (blocking_airframe_writeup(con, frame["asset_id"], now),
                    aog_open(con, frame), occupied(con, frame["asset_id"]))
    blocking, in_aog, held = evidence
    if blocking:
        reasons.append("Grounding or overdue maintenance write-up.")
    if in_aog:
        reasons.append("Active AOG case.")
    if held:
        reasons.append("Aircraft is inducted on a maintenance work order.")
    if frame["status"] in ("Stored", "Retired", "Delivery", "On order", heavy_check.IN_CHECK, "A-check due"):
        reasons.append(frame["status"] + ".")
    if frame["status"] == heavy_check.DUE and not legacy_ferry:
        reasons.append("Legacy heavy check due.")
    if expanded and dict(frame).get("ownership") != "wet_lease":
        for check in checks if checks is not None else progress(con, frame, now):
            if check["status"] in DUE and (not legacy_ferry or check["code"] != "C"
                                          or check["cycles_left"] is not None and check["cycles_left"] <= 0
                                          or check["calendar_due"] is not None and check["calendar_due"] <= now):
                reasons.append(f"{check['name']} {check['status'].lower()}.")
    elif legacy_limits is not None:
        if "A" in legacy_limits and (frame["hours_since_check"] or 0) >= A_CHECK_HOURS:
            reasons.append("A-check due.")
        if "C" in legacy_limits and not legacy_ferry and (frame["hours_since_heavy"] or 0) >= heavy_check.HEAVY_CHECK_HOURS:
            reasons.append("Heavy check due.")
    return reasons


def available_status(con, frame, now):
    flags = restrictions(con, frame, now)
    if not flags:
        return "Available", None
    if any("work order" in reason for reason in flags):
        return "MX work order", " ".join(flags)
    # Configured limits are evaluated at dispatch. Keep the underlying physical/operational state.
    if not (aog_open(con, frame) or flags[0].startswith("Grounding")):
        return "Available", " ".join(flags)
    return "Maintenance", " ".join(flags)


def event(con, event_id, kind, actor, now, data, frame=None):
    con.execute("INSERT INTO mx_events VALUES (?,?,?,?,?,?,?,?)",
                (event_id, frame["asset_id"] if frame else None, frame["reg"] if frame else None,
                 frame["type"] if frame else None, kind, now, actor, encode(data)))


def reset(con, frame, codes, now, event_id):
    initialize(con, frame, now)
    con.executemany("""UPDATE mx_baselines SET hours=?,cycles=?,calendar_start=?,basis='recorded completion',event_id=?
        WHERE asset_id=? AND check_code=?""", [(frame["hours"] or 0, frame["cycles"] or 0, now, event_id,
                                               frame["asset_id"], code) for code in codes])
    for code, column in (("A", "hours_since_check"), ("C", "hours_since_heavy")):
        if code in codes:
            con.execute(f"UPDATE airframes SET {column}=0 WHERE asset_id=?", (frame["asset_id"],))


def legacy_complete(con, frame, codes, now, actor, note, *, reference, started=None):
    identity = "legacy:" + reference
    event(con, identity, "completed", actor, now,
          dict(checks=codes, legacy=True, hours=frame["hours"], cycles=frame["cycles"],
               started=started, finished=now, facility=frame["location"], notes=note), frame)
    reset(con, frame, codes, now, identity)


def normalize_program(body, fleet):
    from va import rating_family
    selector = body.get("selector")
    permitted = {"*", *fleet, *("family:" + rating_family(code) for code in fleet)}
    if not isinstance(selector, str) or selector not in permitted:
        raise ValueError("Choose a fleet type, family or the PAC default.")
    entries = body.get("checks")
    if not isinstance(entries, list) or not entries or len(entries) > len(CATEGORIES):
        raise ValueError("Supply the program's check definitions.")
    checks = {}
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError("Supply valid check definitions.")
        code = entry.get("code")
        if code not in CATEGORIES or code in checks:
            raise ValueError("Each maintenance category can occur once in a program.")
        cap = entry.get("capability", code)
        if not isinstance(cap, str) or not re.fullmatch(r"[A-Z0-9_-]{1,24}", cap):
            raise ValueError("Use a valid facility capability code.")
        check = dict(code=code, name=text(entry.get("name"), "check name", 80, required=True),
                     description=text(entry.get("description", ""), "description"),
                     enabled=flag(entry.get("enabled", True), "the check is enabled"), capability=cap,
                     types=choices(entry.get("types", []), fleet, "applicable types"),
                     includes=choices(entry.get("includes", []), CATEGORIES[:CATEGORIES.index(code)],
                                      "subordinate checks"))
        for key, bound in (("hours", 100000), ("cycles", 100000), ("months", 240), ("days", 3650),
                           ("warning_hours", 10000), ("warning_cycles", 10000), ("warning_days", 3650),
                           ("downtime_hours", 8760)):
            check[key] = number(entry.get(key, 0), key.replace("_", " "), 0, bound,
                                integer=key in ("cycles", "months", "days", "warning_cycles"))
        if check["enabled"] and (not check["downtime_hours"] or (code != "UNSCHEDULED" and not any(
                check[key] for key in ("hours", "cycles", "months", "days")))):
            raise ValueError("Enabled checks need downtime and scheduled checks need at least one interval.")
        checks[code] = check
    if any(code not in checks for check in checks.values() for code in check["includes"]):
        raise ValueError("Included checks must appear in this program.")
    return dict(name=text(body.get("name"), "program name", 80, required=True), selector=selector,
                compression=number(body.get("compression", 1), "downtime compression", .05, 5),
                checks=list(checks.values()))
