"""Lane reputation: shippers remember how PAC performs on each route.

A lane is an airport pair flown by PAC (origin to destination). Its score starts at 70 and moves with every accepted
flight that carried customer freight on it over the last 90 days: on-time deliveries raise it, late ones, cold-chain
excursions, distressed animals, damaged freight and failed flights lower it. Recent flights count double.

A strong lane brings more customer orders; a weak one fewer. Reputation is the pilots' shared work: nobody is
penalized personally.
"""
from __future__ import annotations

from functools import lru_cache
from itertools import chain
import json
import time

WINDOW_S = 90 * 86400
SERVICE_WINDOW_S = 14 * 86400
BASE = 70
TIERS = ((85, "Preferred"), (70, "Good"), (50, "Under review"), (0, "At risk"))
ORDER_WEIGHT = {"Preferred": 2.0, "Good": 1.0, "Under review": 0.7, "At risk": 0.4}


def tier(score):
    return next(name for floor, name in TIERS if score >= floor)


def compute(con, now=None, *, include_otto=False, service_days=SERVICE_WINDOW_S // 86400, rotation_history=None):
    """{(origin, destination): {...}} for lanes with at least one recent accepted cargo flight."""
    now = now or time.time()
    if rotation_history is None:
        rotation_history = include_otto
    rotation_history = rotation_history and con.execute(
        "SELECT 1 FROM sqlite_master WHERE name='soc_rotation_execution'").fetchone()
    if rotation_history:
        from schedule_rotations import commercial_completions, commercial_reports

    reports = commercial_reports(con, now - WINDOW_S, now) if rotation_history else {}
    rows = con.execute("""SELECT m.pirep_id AS flight, m.from_station, m.to_station, m.status, m.details, m.event_time
        FROM cargo_movements m JOIN pireps p ON p.id=m.pirep_id
        WHERE m.event_type='FLIGHT_ARRIVAL' AND m.event_time>=? AND COALESCE(p.demo,0)=0
          AND COALESCE(p.review_status,'') != 'Rejected'""", (now - WINDOW_S,))
    has_otto = include_otto and con.execute("SELECT 1 FROM sqlite_master WHERE name='otto_flights'").fetchone()
    if has_otto:
        rows = chain(rows, con.execute("""SELECT 'OTTO:' || o.id AS flight, m.from_station, m.to_station,
                m.status, m.details, m.event_time
            FROM cargo_movements m JOIN otto_flights o ON o.id=substr(m.event_key,6,instr(substr(m.event_key,6),':')-1)
            WHERE m.event_type='FLIGHT_ARRIVAL' AND m.event_time>=? AND m.pirep_id IS NULL
              AND m.event_key LIKE 'OTTO:%' AND o.status='Completed'""", (now - WINDOW_S,)))

    @lru_cache(maxsize=256)
    def care_status(raw):
        try:
            data = json.loads(raw or "{}")
        except (TypeError, ValueError):
            return None
        care = data.get("care") if isinstance(data, dict) else None
        return care.get("status") if isinstance(care, dict) else None

    flights = {}
    for r in rows:
        key = r["flight"]
        f = flights.get(key)
        if f is None:
            f = flights[key] = {"lane": reports.get(key, (r["from_station"], r["to_station"])), "t": r["event_time"],
                                "late": False, "delivered": False, "exception": False, "bad": 0, "watch": 0}
        st = r["status"] or ""
        f["late"] |= st == "DELIVERED_LATE"
        f["delivered"] |= st.startswith("DELIVERED") or st == "AT_STATION"
        f["exception"] |= st == "EXCEPTION"
        status = care_status(r["details"])
        f["bad"] += status == "excursion"
        f["watch"] += status == "watch"
    lanes = {}
    for f in flights.values():
        a, b = f["lane"]
        if not a or not b or a == b:
            continue
        L = lanes.setdefault((a, b), {"origin": a, "destination": b, "flights": 0, "on_time": 0, "late": 0, "care_issues": 0,
                                       "failed": 0, "points": 0.0, "last": 0})
        w = 2.0 if now - f["t"] < 30 * 86400 else 1.0
        L["flights"] += 1
        L["last"] = max(L["last"], f["t"])
        if f["exception"]:
            L["failed"] += 1
            L["points"] -= 10 * w
        elif f["late"]:
            L["late"] += 1
            L["points"] -= 6 * w
        elif f["delivered"]:
            L["on_time"] += 1
            L["points"] += 4 * w
        if f["bad"]:
            L["care_issues"] += 1
            L["points"] -= 8 * w
        elif f["watch"]:
            L["points"] -= 2 * w
    for L in lanes.values():
        L["score"] = int(max(0, min(100, round(BASE + L.pop("points")))))
        L["tier"] = tier(L["score"])
    if include_otto:
        service = """SELECT dep,arr,filed_at AS arrived FROM pireps
            WHERE demo=0 AND review_status='Accepted' AND category='Scheduled'
              AND status IN ('Delivered','Delivered late') AND filed_at BETWEEN ? AND ?"""
        start = now - service_days * 86400
        if rotation_history:
            service += " AND NOT EXISTS (SELECT 1 FROM soc_rotation_execution e WHERE e.report=pireps.id)"
        params = [start, now]
        if has_otto:
            service += """ UNION ALL SELECT dep,arr,completed_at FROM otto_flights
                WHERE status='Completed' AND loading_mode='commercial'
                  AND completed_at BETWEEN ? AND ?"""
            if rotation_history:
                service += " AND NOT EXISTS (SELECT 1 FROM soc_rotation_automated_execution e WHERE e.operation=otto_flights.id)"
            params.extend((start, now))
        for row in con.execute(f"""SELECT dep,arr,COUNT(*) AS flights,MAX(arrived) AS last
                FROM ({service}) WHERE dep!=arr GROUP BY dep,arr""", params):
            lane = lanes.setdefault((row["dep"], row["arr"]), {"score": BASE, "flights": 0})
            lane.update(service_flights=row["flights"], service_last=row["last"])
        if rotation_history:
            for row in commercial_completions(con, start, now):
                lane = lanes.setdefault((row["dep"], row["arr"]), {"score": BASE, "flights": 0})
                lane["service_flights"] = lane.get("service_flights", 0)+row["flights"]
                lane["service_last"] = max(lane.get("service_last", 0), row["last"])
    return lanes


def weight(lanes, origin, destination):
    L = lanes.get((origin, destination))
    return ORDER_WEIGHT[L["tier"]] if L else 1.0
