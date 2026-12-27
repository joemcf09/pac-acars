"""Warehouses (cargo sheds) that fill up.

Every station has a shed with room for so much freight. Waiting freight fills it: customer orders, transfers left by
pilots, freight held after a diversion. A busy shed is fine; a congested one (85% or more) stops accepting new customer
orders until pilots fly freight out, and the Missions board flags flights that help clear it.
"""
from __future__ import annotations

HUBS = {"KCVG": 900_000, "KMIA": 600_000, "LIMC": 600_000, "OMDW": 600_000, "VHHH": 600_000, "PANC": 600_000}
STATION_LBS = 250_000
LEVELS = ((100, "Full"), (85, "Congested"), (60, "Busy"), (0, "Normal"))


def capacity(station):
    return HUBS.get(station, STATION_LBS)


def level(pct):
    return next(name for floor, name in LEVELS if pct >= floor)


def fill(con, *, physical=False):
    """{station: {"lbs", "capacity", "pct", "level", "shipments"}} for every station with freight waiting."""
    out = {}
    inventory = admission_inventory(con) if physical else legacy_shelf_inventory(con)
    for station, (count, pounds) in inventory.items():
        cap = capacity(station)
        pct = round(100 * pounds / cap)
        out[station] = {"station": station, "lbs": round(pounds), "capacity": cap, "pct": pct,
                        "level": level(pct), "shipments": count}
    return out


def legacy_shelf_inventory(con, station=None):
    scope = " AND current_station=?" if station else ""
    return {r["station"]: (r["n"], r["lbs"]) for r in con.execute(f"""
        SELECT current_station AS station, COUNT(*) AS n, SUM(gross_weight_lbs) AS lbs
        FROM cargo_shipments WHERE status IN ('AT_STATION','HELD_AT_STATION'){scope}
        GROUP BY current_station""", (station,) if station else ())}


def embargoed(con, station, extra_lbs=0):
    """True when a new customer order would push this shed to 85% or more."""
    lbs = legacy_shelf_inventory(con, station).get(station, (0, 0))[1]
    return (lbs + extra_lbs) >= 0.85 * capacity(station)


def admission_inventory(con):
    """Count on-hand and committed cargo conservatively until carriage is observed."""
    otto = con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='otto_flights'").fetchone()
    flight = """LEFT JOIN otto_flights f ON f.id=substr(s.reserved_booking_key,6)
                AND s.reserved_booking_key LIKE 'OTTO:%'""" if otto else ""
    destination = "CASE WHEN f.status='Settling' THEN f.arr ELSE s.current_station END" if otto else "s.current_station"
    airborne = "AND COALESCE(f.status,'')!='Enroute'" if otto else ""
    return {r["station"]: (r["n"], r["lbs"]) for r in con.execute(f"""
        SELECT {destination} AS station, COUNT(*) AS n, SUM(s.gross_weight_lbs) AS lbs
        FROM cargo_shipments s {flight} WHERE s.status IN ('AT_STATION','HELD_AT_STATION','BOOKED')
        {airborne}
        GROUP BY station""")}


def station_inventory(con, config, *, now, unified=True, stations=()):
    """Report one snapshot of recorded custody and availability by station.

    An inbound commitment can be on hand at its origin. Count it once per shed
    and keep network physical totals independent of projected arrivals.
    """
    import cargo_intelligence
    import cargo_management
    import cargo_network

    physical = admission_inventory(con)
    waiting = {row["station"]: dict(row) for row in con.execute(
        cargo_network.waiting_clocks_sql(unreserved=True) + """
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
    commitments = cargo_intelligence.known_inbound(con)
    legacy = legacy_shelf_inventory(con) if not unified else {}
    result = {}
    for code in physical.keys() | waiting.keys() | commitments.keys() | {code for code, _ in arrivals} | set(stations):
        count, pounds = physical.get(code, (0, 0))
        available = waiting.get(code, {})
        cap = capacity(code)
        settling = arrivals.get((code, "Settling"), 0)
        airborne = arrivals.get((code, "Enroute"), 0)
        human = commitments.get(code, {}).get("human_committed_lbs", 0)
        otto = commitments.get(code, {}).get("otto_committed_lbs", 0)
        inbound = airborne + human + otto
        occupancy = 100 * pounds / cap
        admission = cargo_management.admission(code, config) if unified else 0.85
        admission_base = pounds if unified else legacy.get(code, (0, 0))[1]
        row = dict.fromkeys(("waiting_awbs", "waiting_lbs", "native_orders", "local_lbs", "transfer_lbs",
                            "protected_awbs", "overdue_awbs", "available_awbs", "available_lbs"), 0)
        row.update(available)
        row.update(icao=code, physical_awbs=count, physical_lbs=pounds, capacity_lbs=cap,
                   occupancy_pct=round(occupancy, 1), level=level(occupancy),
                   reserved_lbs=round(max(0, pounds-row["waiting_lbs"]-settling)),
                   settling_lbs=round(settling), airborne_inbound_lbs=round(airborne),
                   human_committed_lbs=round(human), otto_committed_lbs=round(otto),
                   inbound_lbs=inbound, projected_pct=round(100*(pounds+inbound)/cap, 1),
                   admission_pct=round(100*admission, 1), admission_lbs=round(admission*cap),
                   admission_headroom_lbs=round(max(0, admission*cap-admission_base)))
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
