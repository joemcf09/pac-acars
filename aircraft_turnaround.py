"""Post-Otto readiness. UTC timestamps are independent of physical aircraft status."""
from datetime import datetime, timezone
import json

DEFAULTS = {
    "B722F": (30, 20), "B732F": (30, 20), "B733F": (30, 20), "B738F": (30, 20),
    "B752F": (35, 20), "B763F": (45, 25), "A306F": (45, 25), "A332F": (45, 25),
    "MD11F": (45, 25), "B77F": (45, 30), "B742F": (60, 30), "B744F": (60, 30),
    "B748F": (60, 30),
}
PROFILES = ("commercial", "positioning")
MINUTE_FIELDS = ("fallback_commercial", "fallback_positioning", "technical")
MAX_MINUTES = 1440


def migrate(con):
    con.execute("""CREATE TABLE IF NOT EXISTS aircraft_turnarounds (
        flight_id TEXT PRIMARY KEY REFERENCES otto_flights(id),
        asset_id TEXT NOT NULL, started_at REAL NOT NULL, minutes INTEGER NOT NULL,
        profile TEXT NOT NULL CHECK(profile IN ('commercial','positioning','technical')),
        scheduled_ready_at REAL NOT NULL, ready_at REAL NOT NULL
    ) WITHOUT ROWID""")
    con.execute("""CREATE INDEX IF NOT EXISTS aircraft_turnaround_tail
        ON aircraft_turnarounds(asset_id,ready_at DESC)""")
    con.execute("""CREATE INDEX IF NOT EXISTS aircraft_turnaround_ready
        ON aircraft_turnarounds(ready_at)""")
    con.execute("""CREATE TABLE IF NOT EXISTS aircraft_turnaround_policy (
        id INTEGER PRIMARY KEY CHECK(id=1), revision INTEGER NOT NULL, data TEXT NOT NULL
    )""")


def defaults(fleet):
    return dict(enabled=True, fallback_commercial=45, fallback_positioning=25, technical=30,
                profiles={code: dict(zip(PROFILES, DEFAULTS[code])) for code in sorted(fleet.keys() & DEFAULTS.keys())})


def policy(con, fleet):
    row = con.execute("SELECT revision,data FROM aircraft_turnaround_policy WHERE id=1").fetchone()
    return dict(defaults(fleet) if not row else json.loads(row["data"]), revision=row["revision"] if row else 0)


def configure(con, fleet, body, actor, now, audit):
    previous = policy(con, fleet)
    if type(body.get("revision")) is not int or body["revision"] != previous["revision"]:
        raise ValueError("Ground Turnaround settings changed. Reload before saving.")
    if body.get("confirmed") is not True:
        raise ValueError("Confirm the Ground Turnaround settings.")
    values = defaults(fleet) if body.get("restore") is True else body.get("policy")

    def valid_minutes(value):
        return type(value) is int and 0 <= value <= MAX_MINUTES

    if (not isinstance(values, dict) or type(values.get("enabled")) is not bool
            or not all(valid_minutes(values.get(key)) for key in MINUTE_FIELDS)):
        raise ValueError("Enter whole turnaround minutes between 0 and 1440.")
    profiles = values.get("profiles")
    if (not isinstance(profiles, dict) or profiles.keys() - fleet.keys()
            or not all(isinstance(pair, dict) and pair.keys() == set(PROFILES)
                       and all(map(valid_minutes, pair.values())) for pair in profiles.values())):
        raise ValueError("Supply commercial and empty turnaround minutes for each configured fleet type.")
    revision = previous["revision"] + 1
    config = {key: values[key] for key in ("enabled", *MINUTE_FIELDS, "profiles")}
    con.execute("""INSERT INTO aircraft_turnaround_policy VALUES (1,?,?)
        ON CONFLICT(id) DO UPDATE SET revision=excluded.revision,data=excluded.data""",
                (revision, json.dumps(config)))
    audit(con, None, actor, "turnaround_policy_changed", now, now, dict(previous=previous, current=config))
    return dict(config, revision=revision)


def minutes(config, code, profile):
    if not config["enabled"]:
        return 0
    if profile == "technical":
        return config["technical"]
    return config["profiles"].get(code, {}).get(profile, config["fallback_" + profile])


def arrival_profile(detail, has_next):
    booking = detail["booking"]
    rotation = booking["mission"].get("soc_rotation") or {}
    if rotation.get("stop") == "technical":
        return "technical"
    if has_next and "positioning" in detail:
        routing = booking.get("otto_cargo_routing") or {}
        if not any(not item.get("technical_stop") for item in routing.values()):
            return "technical"
    return "commercial" if detail["loading_mode"] == "commercial" or detail["report"]["payload_lbs"] else "positioning"


def establish(con, flight, arrival, profile, fleet):
    config = policy(con, fleet)
    if not config["enabled"]:
        return arrival
    duration = minutes(config, flight["aircraft"], profile)
    ready = arrival + duration * 60
    con.execute("""INSERT INTO aircraft_turnarounds VALUES (?,?,?,?,?,?,?)
        ON CONFLICT(flight_id) DO NOTHING""",
                (flight["id"], flight["asset_id"], arrival, duration, profile, ready, ready))
    return con.execute("SELECT ready_at FROM aircraft_turnarounds WHERE flight_id=?",
                       (flight["id"],)).fetchone()[0]


def ready_sql(asset, at):
    return f"""NOT EXISTS (SELECT 1 FROM aircraft_turnarounds t
        WHERE t.asset_id={asset} AND t.ready_at>{at})"""


def active_times(con, at):
    return dict(con.execute("""SELECT asset_id, MAX(ready_at) FROM aircraft_turnarounds
        WHERE ready_at>? GROUP BY asset_id""", (at,)))


def open_turnaround(con, asset, at):
    return con.execute("""SELECT * FROM aircraft_turnarounds WHERE asset_id=? AND ready_at>?
        ORDER BY ready_at DESC LIMIT 1""", (asset, at)).fetchone()


def restriction(turnaround, registration):
    utc = datetime.fromtimestamp(turnaround["ready_at"], timezone.utc)
    return f"{registration} is in ground turnaround until {utc:%Y-%m-%d %H:%M} UTC."


def problem(con, asset, registration, at):
    if turnaround := open_turnaround(con, asset, at):
        return restriction(turnaround, registration)
    return None


def complete(con, flight_id, actor, reason, now, audit):
    row = con.execute("""SELECT t.*,a.reg,a.location FROM aircraft_turnarounds t
        JOIN airframes a USING (asset_id) WHERE t.flight_id=? AND t.ready_at>?""", (flight_id, now)).fetchone()
    if row is None:
        raise ValueError("This aircraft has no active turnaround for that flight.")
    con.execute("UPDATE aircraft_turnarounds SET ready_at=? WHERE flight_id=?", (now, flight_id))
    audit(con, flight_id, actor, "turnaround_completed_now", now, now,
          dict(registration=row["reg"], station=row["location"], reason=reason,
               original_ready_at=row["ready_at"], revised_ready_at=now))
    return row
