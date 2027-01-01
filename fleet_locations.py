"""Read-model for physical fleet position and immediate Otto origin choices."""
from collections import Counter, defaultdict
import json

import acmi_fleet
import aircraft_turnaround
import schedule_calendar
import schedules
import maintenance
import otto_positioning
from otto_state import ACTIVE
from shop import reposition_assignment
import va

NOT_IN_SERVICE = ("Retired", "Stored", "Delivery", "On order")
MAINTENANCE = {"Maintenance", "Inspection", "A-check due", "Heavy check due", "Heavy check",
               "Damaged", "MX work order", "Grounded"}


def active_counts(con):
    """Count in-service airframes independently of their dispatch availability."""
    return dict(con.execute("""SELECT type, COUNT(*) FROM airframes
        WHERE status NOT IN (?, ?, ?, ?) GROUP BY type""", NOT_IN_SERVICE))


def availability_counts(con, now):
    turns = con.execute("""SELECT COUNT(DISTINCT t.asset_id) FROM aircraft_turnarounds t
        JOIN airframes a USING(asset_id) WHERE t.ready_at>? AND a.status!='Retired'""", (now,)).fetchone()[0]
    ready = con.execute(f"""SELECT COUNT(*) FROM airframes f WHERE f.status='Available'
        AND {aircraft_turnaround.ready_sql('f.asset_id', '?')}
        AND {acmi_fleet.ordinary_sql('f.asset_id')}
        AND NOT EXISTS (SELECT 1 FROM soc_rotation_instance i WHERE i.asset=f.asset_id AND i.status IN ('active','review'))
        AND NOT EXISTS (SELECT 1 FROM otto_flights o WHERE o.asset_id=f.asset_id AND {ACTIVE})
        AND NOT EXISTS (SELECT 1 FROM bookings b WHERE json_valid(b.data) AND json_extract(b.data,'$.airframe')=f.reg)
        AND NOT EXISTS (SELECT 1 FROM maint m WHERE m.asset_id=f.asset_id AND m.status='open'
                        AND (m.severity='grounding' OR m.due<?))
        AND NOT EXISTS (SELECT 1 FROM aog_cases g WHERE g.reg=f.reg AND {maintenance.ACTIVE_AOG})
        AND NOT EXISTS (SELECT 1 FROM mx_orders m WHERE m.asset_id=f.asset_id
                        AND m.state IN ('in_maintenance','awaiting_approval'))""", (now, now)).fetchone()[0]
    return dict(Turnaround=turns, Available=ready)


def maintenance_evidence(con, frames, now, *, planning=False):
    programs = {}
    baselines = defaultdict(dict)
    expanded = maintenance.enabled(con)
    if expanded:
        for row in con.execute("SELECT * FROM mx_programs"):
            programs[row["selector"]] = json.loads(row["data"])
        for row in con.execute("SELECT * FROM mx_baselines"):
            baselines[row["asset_id"]][row["check_code"]] = row
    grounding = set(r[0] for r in con.execute("""SELECT DISTINCT asset_id FROM maint
        WHERE status='open' AND (severity='grounding' OR due<?)""", (now,)))
    aog = set(r[0] for r in con.execute(f"SELECT reg FROM aog_cases WHERE {maintenance.ACTIVE_AOG}"))
    work_orders = set(r[0] for r in con.execute("""SELECT asset_id FROM mx_orders
        WHERE state IN ('in_maintenance','awaiting_approval')"""))
    result, checks_by_tail = {}, {}
    for f in frames:
        asset, code = f["asset_id"], f["type"]
        checks = None
        if expanded and f["ownership"] != "wet_lease":
            program = programs.get(code) or programs.get("family:" + va.rating_family(code)) or programs["*"]
            checks = maintenance.progress(con, f, now, selected=program, baselines=baselines[asset])
        evidence = (asset in grounding, f["reg"] in aog, asset in work_orders)
        result[f["reg"]] = maintenance.restrictions(con, f, now, expanded=expanded,
            legacy_limits=("A",) if planning else ("A", "C"), checks=checks, evidence=evidence)
        if planning and not result[f["reg"]]:
            checks_by_tail[f["reg"]] = (expanded, checks, evidence)
    return result, checks_by_tail


def booking_evidence(con, context, now):
    held, position, missions = {}, {}, set()
    trackers = context.get("SESSIONS", {}).copy()
    for row in con.execute("SELECT pilot_id, requested_at, data FROM bookings WHERE json_valid(data)"):
        booking = json.loads(row["data"])
        mission = booking.get("mission") or {}
        missions.add(mission.get("id"))
        for reg in (booking.get("airframe"), mission.get("fixed_airframe")):
            if reg:
                held[reg] = booking
        tracker = trackers.get(row["pilot_id"]) or {}
        remote = tracker.get("remote") or {}
        if not remote or remote.get("requested_at") != row["requested_at"]:
            continue
        status = tracker.get("remote_status") or {}
        oooi = status.get("oooi") or {}
        live = status.get("live") or {}
        fresh = now - (tracker.get("remote_seen") or 0) <= context.get("LIVE_STALE_S", 120)
        if reg := booking.get("airframe"):
            if fresh and live.get("on_ground") is False or oooi.get("off") and not oooi.get("on"):
                position[reg] = "airborne" if fresh else "unknown"
            elif oooi.get("on"):
                # A pilot's last recorded station changes when PAC accepts the movement.
                position[reg] = "unknown"
    return held, position, missions


def snapshot(con, context, now, *, code=None, staff=False, scheduled=False):
    fleet = context["schedule_fleet"]()
    tail_filter = va.NOT_RETIRED_TAIL_SQL + (" AND type=?" if code else "")
    frames = list(con.execute(f"SELECT * FROM airframes WHERE {tail_filter} ORDER BY reg", (code,) if code else ()))
    mx, _ = maintenance_evidence(con, frames, now, planning=scheduled)
    bookings, observed, missions = booking_evidence(con, context, now)
    commitments = acmi_fleet.fleet_projection(con, staff=False)
    rotations = {r["asset"]: json.loads(r["plan"]).get("name") or "Active rotation" for r in con.execute(
        "SELECT asset,plan FROM soc_rotation_instance WHERE status IN ('active','review')")}
    flights = {r["asset_id"]: r for r in con.execute(f"""SELECT asset_id,flight_number,dep,arr,status
        FROM otto_flights WHERE {ACTIVE}""")}
    offers = defaultdict(list)
    for row in con.execute("""SELECT *,json_extract(data,'$.fixed_airframe') AS fixed
        FROM jobs WHERE status IN ('open','booked') AND json_valid(data)
          AND json_extract(data,'$.fixed_airframe') IS NOT NULL
          AND (status='booked' OR COALESCE(json_extract(data,'$.expires'),?)>=?)""", (now, now)):
        offers[row["fixed"]].append(row)
    turns = {r["asset_id"]: r for r in con.execute("""SELECT asset_id,flight_id,ready_at FROM aircraft_turnarounds
        WHERE ready_at>? ORDER BY ready_at""", (now,))}
    zone_overrides = schedules.zone_map(con, overrides_only=True) if turns else {}
    zones = schedule_calendar.catalogue_zones() if turns else {}
    stations, rows = {}, []
    for frame in frames:
        reg, asset, status = frame["reg"], frame["asset_id"], frame["status"]
        flight, booking, rotation = flights.get(asset), bookings.get(reg), rotations.get(asset)
        position = observed.get(reg)
        station = frame["location"]
        if flight and flight["status"] == "Enroute":
            position = "airborne"
        elif flight and flight["status"] == "Settling":
            station = flight["arr"]
        elif status in ("Delivery", "On order"):
            position = "unknown"
        airport = context["airport_obj"](station) if not position else None
        position = position or ("ground" if airport else "unknown")
        assignment = None
        if flight:
            assignment = f'{flight["flight_number"]} · {flight["dep"]} → {flight["arr"]}'
        elif rotation:
            assignment = rotation
        elif booking is not None:
            assignment = booking.get("flight_number") or "Pilot booking"
        elif asset in commitments:
            assignment = "Commercial assignment"
        reserved = bool(assignment or status == "Booked")
        reason = None
        if position == "airborne":
            availability = "airborne"
        elif status in MAINTENANCE or (mx[reg] and status not in NOT_IN_SERVICE):
            availability, reason = "maintenance", next(iter(mx[reg]), status)
        elif reserved:
            availability, reason = "reserved", "Aircraft has a current reservation or commitment."
        elif status != "Available":
            availability, reason = "unavailable", status
        else:
            try:
                offer = reposition_assignment(frame, None, offers[reg], missions.__contains__)
                if offer:
                    assignment = f'Ferry offer {offer["id"]} · {offer["from"]} → {offer["to"]}'
            except ValueError as error:
                reason = str(error)
            availability = "reserved" if reason else "available" if airport else "unavailable"

        turn = turns.get(asset) if position == "ground" else None
        if turn and availability == "available":
            availability, reason = "turnaround", aircraft_turnaround.restriction(turn, reg)
        dispatchable = False
        eligible_later = False
        if staff and availability in ("available", "turnaround"):
            try:
                if not asset:
                    raise ValueError("The airframe has no fleet asset identity.")
                if scheduled:
                    profile = fleet.get(frame["type"], {})
                    if profile.get("retired") or not profile.get("min_rwy_ft") or not profile.get("usable_fuel_lbs"):
                        raise ValueError("The type needs to be in service with verified runway and fuel data.")
                else:
                    profile = otto_positioning.positioning_profile(frame, fleet)
                    otto_positioning.airport(context, station, profile)
            except ValueError as error:
                reason = str(error)
            else:
                dispatchable = availability == "available"
                eligible_later = availability == "turnaround"
        if airport:
            icao = airport["icao"]
            stations[icao] = dict(icao=icao, name=airport["name"], city=airport["city"],
                                  iata=context["AIRPORTS"][icao].get("iata"))
        row = dict(reg=reg, type=frame["type"], location=airport["icao"] if airport else None,
                   position=position, availability=availability)
        if turn:
            row.update(ready_at=turn["ready_at"], time_zone=zone_overrides.get(station) or zones.get(station))
        if staff:
            row.update(status=status, dispatchable=dispatchable, restriction=reason, assignment=assignment,
                       eligible_later=eligible_later, turnaround_flight=turn["flight_id"] if turn else None,
                       ready_at=row.get("ready_at"))
        rows.append(row)

    return dict(aircraft=rows, airports=stations, refreshed_at=now)


def origins(snapshot):
    aircraft = [row for row in snapshot["aircraft"] if row["dispatchable"] or row["eligible_later"]]
    counts = Counter(row["location"] for row in aircraft if row["dispatchable"])
    upcoming = Counter(row["location"] for row in aircraft if row["eligible_later"])
    return [dict(snapshot["airports"][code], available=counts[code], upcoming=upcoming[code])
            for code in sorted(counts.keys() | upcoming.keys())], aircraft
