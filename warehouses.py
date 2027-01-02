"""Warehouses (cargo sheds) that fill up.

Every station has a shed with room for so much freight. Waiting freight fills it: customer orders, transfers left by
pilots, freight held after a diversion. A busy shed is fine; a congested one (85% or more) stops accepting new customer
orders until pilots fly freight out, and the Missions board flags flights that help clear it.
"""
from __future__ import annotations

import json

import warehouse_pressure

HUBS = {"KCVG": 900_000, "KMIA": 600_000, "LIMC": 600_000, "OMDW": 600_000, "VHHH": 600_000, "PANC": 600_000}
STATION_LBS = 250_000
CAPACITY_MIN_LBS = 1
CAPACITY_MAX_LBS = 20_000_000
LEGACY_ADMISSION = 0.85
LEVELS = ((100, "Full"), (85, "Congested"), (60, "Busy"), (0, "Normal"))
PHYSICAL_STATES = "'AT_STATION','HELD_AT_STATION','BOOKED','AWAITING_PARTNER'"


def migrate(con):
    con.execute(f"""CREATE INDEX IF NOT EXISTS idx_warehouse_physical_stock
        ON cargo_shipments(current_station, reserved_booking_key, gross_weight_lbs)
        WHERE status IN ({PHYSICAL_STATES})""")


def capacity(station, config=None):
    override = config["overrides"].get(station, {}).get("capacity_lbs") if config else None
    return override if override is not None else HUBS.get(station, STATION_LBS)


def admission_fraction(station, config, *, unified=True):
    if not unified or config is None:
        return LEGACY_ADMISSION
    from cargo_management import admission
    return admission(station, config)


def native_ceiling(station, config, curve):
    fraction = curve[-1][0] / 100 if curve else admission_fraction(station, config)
    return capacity(station, config) * fraction


def native_pressure(station, pounds, config, curve):
    return warehouse_pressure.multiplier(100 * pounds / capacity(station, config), curve)


def level(pct):
    return next(name for floor, name in LEVELS if pct >= floor)


def fill(con, *, physical=False, config=None, human_airborne=()):
    """{station: {"lbs", "capacity", "pct", "level", "shipments"}} for every station with freight waiting."""
    out = {}
    inventory = physical_inventory(con, human_airborne=human_airborne) if physical else legacy_shelf_inventory(con)
    for station, (count, pounds) in inventory.items():
        cap = capacity(station, config)
        pct = round(100 * pounds / cap)
        out[station] = {"station": station, "lbs": round(pounds), "capacity": cap, "pct": pct,
                        "level": level(100 * pounds / cap), "shipments": count}
    return out


def legacy_shelf_inventory(con, station=None):
    scope = " AND current_station=?" if station else ""
    return {r["station"]: (r["n"], r["lbs"]) for r in con.execute(f"""
        SELECT current_station AS station, COUNT(*) AS n, SUM(gross_weight_lbs) AS lbs
        FROM cargo_shipments WHERE status IN ('AT_STATION','HELD_AT_STATION'){scope}
        GROUP BY current_station""", (station,) if station else ())}


def embargoed(con, station, extra_lbs=0, *, config=None):
    """True when a new customer order would push this shed to 85% or more."""
    lbs = legacy_shelf_inventory(con, station).get(station, (0, 0))[1]
    return (lbs + extra_lbs) >= LEGACY_ADMISSION * capacity(station, config)


def _conservative_inventory(con, station=None):
    otto = con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='otto_flights'").fetchone()
    if station is not None:
        # Use the station index for stock and the reservation index for incoming
        # Otto freight currently settling, matching the unscoped accounting.
        if otto:
            sql = f"""SELECT COUNT(*) AS n, COALESCE(SUM(lbs),0) AS lbs FROM (
                SELECT s.gross_weight_lbs lbs FROM cargo_shipments s
                LEFT JOIN otto_flights f ON f.id=substr(s.reserved_booking_key,6)
                    AND s.reserved_booking_key LIKE 'OTTO:%'
                WHERE s.current_station=? AND s.status IN ({PHYSICAL_STATES})
                  AND COALESCE(f.status,'') NOT IN ('Enroute','Settling')
                UNION ALL
                SELECT s.gross_weight_lbs FROM otto_flights f
                JOIN cargo_shipments s ON s.reserved_booking_key='OTTO:' || f.id
                WHERE f.arr=? AND f.status='Settling' AND s.status IN ({PHYSICAL_STATES}))"""
            row = con.execute(sql, (station, station)).fetchone()
        else:
            row = con.execute(f"""SELECT COUNT(*) AS n, COALESCE(SUM(gross_weight_lbs),0) AS lbs
                FROM cargo_shipments WHERE current_station=? AND status IN ({PHYSICAL_STATES})""", (station,)).fetchone()
        return {station: (row["n"], row["lbs"])}
    flight = """LEFT JOIN otto_flights f ON f.id=substr(s.reserved_booking_key,6)
                AND s.reserved_booking_key LIKE 'OTTO:%'""" if otto else ""
    destination = "CASE WHEN f.status='Settling' THEN f.arr ELSE s.current_station END" if otto else "s.current_station"
    airborne = "AND COALESCE(f.status,'')!='Enroute'" if otto else ""
    return {r["station"]: (r["n"], r["lbs"]) for r in con.execute(f"""
        SELECT {destination} AS station, COUNT(*) AS n, SUM(s.gross_weight_lbs) AS lbs
        FROM cargo_shipments s {flight} WHERE s.status IN ({PHYSICAL_STATES})
        {airborne}
        GROUP BY station""")}


def onboard_cargo(con):
    """Verified retained cargo by AWB and assigned airframe."""
    tables = {row["name"] for row in con.execute("""SELECT name FROM sqlite_master WHERE type='table'
        AND name IN ('airframes','cargo_shipments','otto_flights','otto_audit','soc_rotation_instance')""")}
    if not {"airframes", "cargo_shipments", "otto_flights", "otto_audit"} <= tables:
        return {}
    if not con.execute("""SELECT 1 FROM cargo_shipments
        WHERE reserved_booking_key IS NOT NULL AND status='BOOKED' LIMIT 1""").fetchone():
        return {}
    onboard = {r["id"]: dict(r) for r in con.execute("""
        SELECT s.id, f.dep AS station, f.registration, f.flight_number, f.arr AS next_station,
               s.gross_weight_lbs AS lbs, 0 AS settling
        FROM otto_flights f
        JOIN otto_audit a ON a.flight_id=f.id AND a.event='positioning_sector_committed'
        JOIN otto_flights p ON p.id=json_extract(a.detail,'$.previous_sector')
            AND p.status='Completed' AND p.asset_id=f.asset_id AND p.arr=f.dep
            AND p.source_id=f.source_id
        JOIN airframes af ON af.asset_id=f.asset_id AND af.reg=f.registration AND af.location=f.dep
        JOIN cargo_shipments s ON s.reserved_booking_key='OTTO:' || f.id
            AND s.status='BOOKED' AND s.current_station=f.dep
        JOIN cargo_movements m ON m.event_key='OTTO:' || p.id || ':arrival:' || s.id
            AND m.shipment_id=s.id AND m.to_station=f.dep AND m.status='AT_STATION'
        WHERE f.status='Committed' AND json_extract(m.details,'$.otto_routing.technical_stop')=1
        UNION ALL
        SELECT s.id, f.arr AS station, f.registration, json_extract(next_sector.value,'$.booking.flight_number'),
               json_extract(next_sector.value,'$.report.arr'), s.gross_weight_lbs, 1
        FROM otto_flights f
        JOIN airframes af ON af.asset_id=f.asset_id AND af.reg=f.registration AND af.location=f.dep
        JOIN cargo_shipments s ON s.reserved_booking_key='OTTO:' || f.id AND s.status='BOOKED'
            AND s.current_station=f.dep
        JOIN json_each(f.detail,'$.remaining') next_sector ON next_sector.key=0
        JOIN json_each(next_sector.value,'$.booking.cargo_transfer_ids') manifest ON manifest.value=s.id
        WHERE f.status='Settling' AND f.arrived_at IS NOT NULL AND f.source_id LIKE 'positioning:%'
            AND json_extract(next_sector.value,'$.booking.asset_id')=f.asset_id
            AND json_extract(next_sector.value,'$.report.dep')=f.arr
            AND json_extract(f.detail,'$.booking.otto_cargo_routing.' || s.id || '.technical_stop')=1
        """)}
    if "soc_rotation_instance" in tables:
        from cargo_network import booking_cargo_key, shipment_data

        booked = []
        for row in con.execute("""SELECT pilot_id,requested_at,data FROM bookings
            WHERE CASE WHEN json_valid(data) THEN json_type(data,'$.rotation_aboard')='object'
                AND json_type(data,'$.mission.soc_rotation.id')='text' END"""):
            booking = shipment_data(row["data"])
            booking.setdefault("requested_at", row["requested_at"])
            booked.append((booking_cargo_key(booking, row["pilot_id"]), booking["mission"]["soc_rotation"]["id"]))
        onboard.update((row["id"], dict(row)) for row in con.execute("""
            WITH owners AS (
                SELECT 'ROT:' || id AS reservation,id AS instance FROM soc_rotation_instance
                UNION ALL
                SELECT 'OTTO:' || f.id,a.instance FROM otto_flights f
                JOIN soc_rotation_automated_execution a ON a.operation=f.id
                WHERE f.status='Committed' AND json_extract(f.detail,'$.booking.mission.soc_rotation.technical_origin')=1
                UNION ALL
                SELECT json_extract(value,'$[0]'),json_extract(value,'$[1]') FROM json_each(?)
            )
            SELECT s.id,s.current_station AS station,f.reg AS registration,
                   json_extract(i.plan,'$.sectors[' || (e.sector+1) || '].number') AS flight_number,
                   json_extract(i.plan,'$.sectors[' || (e.sector+1) || '].destination') AS next_station,
                   s.gross_weight_lbs AS lbs,0 AS settling
            FROM cargo_shipments s
            JOIN owners o ON o.reservation=s.reserved_booking_key
            JOIN soc_rotation_instance i ON i.id=o.instance
            JOIN airframes f ON f.asset_id=i.asset AND f.location=s.current_station
            JOIN soc_rotation_execution e ON e.instance=i.id AND e.status IN ('completed','review')
            LEFT JOIN soc_rotation_automated_execution a ON a.instance=e.instance AND a.sector=e.sector
            JOIN cargo_movements m ON m.shipment_id=s.id AND (m.pirep_id=e.report OR
                m.event_key='OTTO:' || a.operation || ':arrival:' || s.id)
              AND m.to_station=s.current_station AND m.event_type='FLIGHT_ARRIVAL'
            WHERE s.status='BOOKED' AND i.status IN ('active','review')
              AND json_extract(m.details,'$.retained_aboard')=1""", (json.dumps(booked),)))
    return onboard


def without_cargo(inventory, removed):
    remaining = dict(inventory)
    for item in removed:
        station = item["station"]
        if station not in remaining:
            continue
        count, lbs = remaining[station]
        if count <= 1:
            del remaining[station]
        else:
            remaining[station] = (count-1, max(0, lbs-item["lbs"]))
    return remaining


def admission_inventory(con, station=None, *, onboard=None):
    """Exclude only verified through cargo that remains on its assigned aircraft."""
    onboard = onboard_cargo(con) if onboard is None else onboard
    inventory = without_cargo(_conservative_inventory(con, station), onboard.values())
    if station is not None:
        return {station: inventory.get(station, (0, 0))}
    return inventory


def physical_inventory(con, *, conservative=None, onboard=None, human_airborne=()):
    """Show warehouse stock after also removing verified Human cargo in flight."""
    if conservative is None or human_airborne:
        onboard = onboard_cargo(con) if onboard is None else onboard
    admission = admission_inventory(con, onboard=onboard) if conservative is None else conservative
    if not human_airborne:
        return admission
    airborne = set(human_airborne) - onboard.keys()
    removed = con.execute("""SELECT current_station AS station,gross_weight_lbs AS lbs
        FROM cargo_shipments WHERE status='BOOKED' AND id IN (SELECT value FROM json_each(?))""",
        (json.dumps(sorted(airborne)),))
    return without_cargo(admission, removed)


def station_capacity(station, config, physical_lbs, admission_used_lbs, *, unified):
    cap = capacity(station, config)
    ceiling = admission_fraction(station, config, unified=unified)
    result = dict(inherited_capacity_lbs=capacity(station), capacity_lbs=cap,
                physical_lbs=physical_lbs, occupancy_pct=round(100*physical_lbs/cap, 1),
                admission_used_lbs=admission_used_lbs, admission_pct=round(100*ceiling, 1),
                admission_lbs=round(ceiling*cap), admission_headroom_lbs=round(max(0, ceiling*cap-admission_used_lbs)))
    if unified and (curve := warehouse_pressure.active_curve(config, station)):
        limit = native_ceiling(station, config, curve)
        result.update(warehouse_pressure_factor=native_pressure(station, admission_used_lbs, config, curve),
                      pressure_profile=warehouse_pressure.description(config, station),
                      soft_admission_pct=curve[-1][0], soft_admission_lbs=limit,
                      soft_admission_headroom_lbs=max(0, limit-admission_used_lbs),
                      contracted_overflow_used_lbs=max(0, admission_used_lbs-cap),
                      contracted_overflow_headroom_lbs=max(0, limit-max(cap, admission_used_lbs)))
    return result


def airport_capacities(con, config, stations, *, unified, human_airborne=()):
    conservative = admission_inventory(con)
    physical = physical_inventory(con, conservative=conservative, human_airborne=human_airborne)
    admission = conservative if unified else legacy_shelf_inventory(con)
    return {code: station_capacity(code, config, physical.get(code, (0, 0))[1],
                                   admission.get(code, (0, 0))[1], unified=unified) for code in stations}


def capacity_reductions(con, saved, proposed, *, unified):
    airports = saved["overrides"].keys() | proposed["overrides"].keys()
    reduced = sorted(code for code in airports if capacity(code, proposed) < capacity(code, saved))
    if not reduced:
        return []
    conservative = admission_inventory(con)
    physical = physical_inventory(con, conservative=conservative)
    admission = conservative if unified else legacy_shelf_inventory(con)
    return [dict(icao=code, **station_capacity(code, proposed, physical.get(code, (0,0))[1],
                                               admission.get(code, (0,0))[1], unified=unified))
            for code in reduced
            if physical.get(code, (0,0))[1] >= capacity(code, proposed)
            or admission.get(code, (0,0))[1] >= capacity(code, proposed)*admission_fraction(code, proposed, unified=unified)]


def station_inventory(con, config, *, now, unified=True, stations=(), human_airborne=()):
    """Report one snapshot of recorded custody and availability by station.

    An inbound commitment can be on hand at its origin. Count it once per shed
    and keep network physical totals independent of projected arrivals.
    """
    import cargo_intelligence
    import cargo_network

    onboard = onboard_cargo(con)
    conservative = admission_inventory(con, onboard=onboard)
    physical = physical_inventory(con, conservative=conservative, onboard=onboard, human_airborne=human_airborne)
    deck, deck_settling = {}, {}
    for item in onboard.values():
        count, pounds = deck.get(item["station"], (0, 0))
        deck[item["station"]] = count+1, pounds+item["lbs"]
        if item["settling"]:
            deck_settling[item["station"]] = deck_settling.get(item["station"], 0)+item["lbs"]
    waiting = {row["station"]: dict(row) for row in con.execute(
        cargo_network.waiting_clocks_sql(unreserved=True, include_dwell=False) + """
        SELECT station, COUNT(*) AS waiting_awbs, SUM(gross_weight_lbs) AS waiting_lbs,
               COUNT(CASE WHEN booking_key LIKE 'ORDER:%' THEN 1 END) AS native_orders,
               SUM(CASE WHEN claimed_by IS NULL OR COALESCE(claimed_until,0) < :now
                        THEN gross_weight_lbs ELSE 0 END) AS available_lbs,
               COUNT(CASE WHEN claimed_by IS NULL OR COALESCE(claimed_until,0) < :now THEN 1 END) AS available_awbs,
               SUM(CASE WHEN station=origin THEN gross_weight_lbs ELSE 0 END) AS local_lbs,
               SUM(CASE WHEN station!=origin THEN gross_weight_lbs ELSE 0 END) AS transfer_lbs,
               COUNT(CASE WHEN booking_key LIKE 'INTERLINE:%' OR
                   (json_valid(data) AND (json_extract(data,'$.interline') OR
                   json_extract(data,'$.recovery') OR json_extract(data,'$.contract') OR
                   NULLIF(json_extract(data,'$.contract_id'),'') IS NOT NULL)) THEN 1 END) AS protected_awbs,
               COUNT(CASE WHEN customer_deadline < :now THEN 1 END) AS overdue_awbs
        FROM normalized GROUP BY station""", {"now": now})}
    arrivals = {(r["arr"], r["status"]): r["lbs"] for r in con.execute("""
        SELECT f.arr,f.status,SUM(s.gross_weight_lbs) AS lbs
        FROM otto_flights f JOIN cargo_shipments s ON s.reserved_booking_key='OTTO:' || f.id
        WHERE f.status IN ('Enroute','Settling') AND s.status IN ('AT_STATION','HELD_AT_STATION','BOOKED')
        GROUP BY f.arr,f.status""")}
    handoffs = dict(con.execute("""SELECT current_station,SUM(gross_weight_lbs) FROM cargo_shipments
        WHERE status='AWAITING_PARTNER' GROUP BY current_station"""))
    commitments = cargo_intelligence.known_inbound(con)
    admission_stock = conservative if unified else legacy_shelf_inventory(con)
    result = {}
    for code in conservative.keys() | waiting.keys() | commitments.keys() | deck.keys() | {code for code, _ in arrivals} | set(stations):
        count, pounds = physical.get(code, (0, 0))
        available = waiting.get(code, {})
        cap = capacity(code, config)
        onboard_count, onboard_weight = deck.get(code, (0, 0))
        settling = arrivals.get((code, "Settling"), 0)-deck_settling.get(code, 0)
        airborne = arrivals.get((code, "Enroute"), 0)
        human = commitments.get(code, {}).get("human_committed_lbs", 0)
        otto = commitments.get(code, {}).get("otto_committed_lbs", 0)
        inbound = airborne + human + otto
        occupancy = 100 * pounds / cap
        row = dict.fromkeys(("waiting_awbs", "waiting_lbs", "native_orders", "local_lbs", "transfer_lbs",
                            "protected_awbs", "overdue_awbs", "available_awbs", "available_lbs"), 0)
        row.update(available)
        row.update(station_capacity(code, config, pounds, admission_stock.get(code, (0,0))[1], unified=unified),
                   icao=code, physical_awbs=count, level=level(occupancy),
                   onboard_awbs=onboard_count, onboard_lbs=onboard_weight,
                   awaiting_partner_lbs=round(handoffs.get(code, 0)),
                   reserved_lbs=round(max(0, pounds-row["waiting_lbs"]-settling-handoffs.get(code, 0))),
                   settling_lbs=round(settling), airborne_inbound_lbs=round(airborne),
                   human_committed_lbs=round(human), otto_committed_lbs=round(otto),
                   inbound_lbs=inbound, projected_pct=round(100*(pounds+inbound)/cap, 1))
        result[code] = row
    return result


def station_page(rows, airports, args):
    """Filter and sort the complete grouped snapshot before taking a page."""
    query = " ".join(args.get("q", "").casefold().split())[:80]
    scope = args.get("scope", "")
    sort = args.get("sort", "occupancy_pct")
    if sort not in ("icao", "waiting_awbs", "native_orders", "waiting_lbs", "occupancy_pct"):
        sort = "occupancy_pct"
    descending = (args.get("dir") or ("asc" if sort == "icao" else "desc")) == "desc"
    size = args.get("per_page", 25, type=int)
    size = size if size in (10, 25, 50, 100) else 25
    result = []
    for code, row in rows.items():
        airport = airports.get(code, {})
        hub = code in HUBS
        if ((scope == "hub" and not hub) or (scope == "station" and hub)
                or (scope == "waiting" and not row["waiting_awbs"])
                or (scope == "approaching" and row["level"] != "Congested")
                or (scope == "full" and row["level"] != "Full")
                or (scope == "recovery" and not row["overdue_awbs"])):
            continue
        fields = {k: airport.get(k) for k in ("iata", "name", "city")}
        if query and not all(part in " ".join([code, *(val or "" for val in fields.values())]).casefold()
                             for part in query.split()):
            continue
        result.append(dict(row, **fields, hub=hub))
    result.sort(key=lambda row: row["icao"])
    result.sort(key=lambda row: row[sort], reverse=descending)
    total = len(result)
    pages = max(1, (total+size-1)//size)
    page = max(1, min(pages, args.get("page", 1, type=int)))
    return dict(stations=result[(page-1)*size:page*size], total=total, page=page, pages=pages, per_page=size,
                network_stations=len(rows), network_waiting_awbs=sum(r["waiting_awbs"] for r in rows.values()),
                network_waiting_lbs=sum(r["waiting_lbs"] for r in rows.values()),
                network_physical_lbs=sum(r["physical_lbs"] for r in rows.values()))
