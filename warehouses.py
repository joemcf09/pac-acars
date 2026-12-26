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
    inventory = admission_inventory(con) if physical else {
        r["s"]: (r["n"], r["lbs"]) for r in con.execute("""
            SELECT current_station AS s, COUNT(*) AS n, COALESCE(SUM(gross_weight_lbs),0) AS lbs
            FROM cargo_shipments WHERE status IN ('AT_STATION','HELD_AT_STATION') GROUP BY current_station""")}
    for station, (count, pounds) in inventory.items():
        cap = capacity(station)
        pct = round(100 * pounds / cap)
        out[station] = {"station": station, "lbs": round(pounds), "capacity": cap, "pct": pct,
                        "level": level(pct), "shipments": count}
    return out


def embargoed(con, station, extra_lbs=0):
    """True when a new customer order would push this shed to 85% or more."""
    lbs = con.execute("""SELECT COALESCE(SUM(gross_weight_lbs),0) FROM cargo_shipments WHERE current_station=?
        AND status IN ('AT_STATION','HELD_AT_STATION')""", (station,)).fetchone()[0]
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
