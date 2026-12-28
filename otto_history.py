"""Reporting over durable Otto execution and settlement records."""
import csv
from contextlib import closing
from datetime import datetime, timedelta, timezone
import io

from flask import Response

from finance_api import csv_value
from otto_state import HISTORY_TIME

NET = "CASE WHEN status='Completed' THEN revenue-cost END"
ALLOCATION = "CASE WHEN json_valid(settlement) THEN json_extract(settlement,'$.aircraft_allocation') END"
UNRESOLVED = """CASE WHEN json_valid(settlement) THEN
    COALESCE(json_extract(settlement,'$.cargo_revenue.unresolved_awbs'),0)>0
    OR COALESCE(json_extract(settlement,'$.cargo_revenue.exceptions.unresolved'),0)>0
    OR COALESCE(json_extract(settlement,'$.cargo_revenue.exceptions.external_unresolved'),0)>0 ELSE 0 END"""
FIN03_COMPLETE = f"status='Completed' AND cost IS NOT NULL AND revenue IS NOT NULL AND {ALLOCATION} IS NOT NULL AND NOT ({UNRESOLVED})"
RECOVERY = """EXISTS (SELECT 1 FROM otto_audit WHERE flight_id=otto_flights.id AND event='retry_required')"""
TIMESTAMPS = {"committed_at", "out_at", "in_at", "departed_at", "arrived_at", "completed_at", "expedited_at"}


ACCOUNTING = "CASE WHEN json_valid(settlement) THEN settlement ELSE '{}' END"
LEGACY_UNKNOWN = f"""COALESCE(json_extract({ACCOUNTING},'$.cargo_revenue.exceptions.external_unresolved'),0) +
    COALESCE(json_extract({ACCOUNTING},'$.cargo_revenue.exceptions.unresolved'),0)"""
UNRESOLVED_AWBS = f"""COALESCE(json_extract({ACCOUNTING},'$.cargo_revenue.unresolved_awbs'),
    NULLIF(({LEGACY_UNKNOWN}),0), CASE WHEN json_type({ACCOUNTING},'$.cargo_revenue.shipments')='array' THEN 0 END)"""
UNRESOLVED_LBS = f"json_extract({ACCOUNTING},'$.cargo_revenue.unresolved_lbs')"
DEFERRED_AWBS = f"json_extract({ACCOUNTING},'$.cargo_revenue.deferred_awbs')"


def filters(args, now):
    terms, values = [], []
    period = args.get("period", "custom" if args.get("date_start") or args.get("date_end") else "all")
    today = datetime.fromtimestamp(now, timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    start, end = None, None
    if period == "24h":
        start, end = now - 86400, now
    elif period in ("7", "30", "90"):
        start = (today-timedelta(days=int(period)-1)).timestamp()
        end = (today+timedelta(days=1)).timestamp()
    elif period == "custom":
        def boundary(key, days=0):
            value = args.get(key)
            if not value:
                return None
            return (datetime.strptime(value, "%Y-%m-%d").replace(tzinfo=timezone.utc)
                    + timedelta(days=days)).timestamp()
        start, end = boundary("date_start"), boundary("date_end", 1)
        if start is not None and end is not None and start >= end:
            raise ValueError("Choose a UTC end date on or after the start date.")
    elif period != "all":
        raise ValueError("Choose a valid Flight History period.")
    for value, op in ((start, ">="), (end, "<")):
        if value is not None:
            terms.append(f"{HISTORY_TIME}{op}?")
            values.append(value)
    query = args.get("q", "").strip().upper()[:80]
    for word in query.split():
        terms.append("(instr(flight_number, ?) OR instr(dep, ?) OR instr(arr, ?) OR instr(registration, ?))")
        values.extend([word]*4)
    result = args.get("result")
    if result == "revenue":
        terms.append("status='Completed' AND revenue>0")
    elif result == "empty":
        terms.append("loading_mode='positioning' AND payload_lbs=0")
    elif result == "expedited":
        terms.append("expedited_at IS NOT NULL")
    elif result == "failed":
        terms.append("status='Cancelled' AND " + RECOVERY)
    elif result == "recovery":
        terms.append(RECOVERY)
    return terms, values, {"id": period, "start": start, "end": end}


def summary(con, where, values):
    return dict(con.execute(f"""SELECT COUNT(*) AS matched,
        COUNT(CASE WHEN status='Completed' THEN 1 END) AS completed,
        COALESCE(SUM(CASE WHEN status='Completed' THEN payload_lbs END),0) AS freight_lbs,
        COALESCE(SUM(CASE WHEN status='Completed' THEN block_min END),0) AS block_min,
        COUNT(CASE WHEN status='Completed' AND revenue IS NOT NULL AND cost IS NOT NULL THEN 1 END) AS priced,
        COUNT(CASE WHEN status='Completed' AND {ALLOCATION} IS NOT NULL THEN 1 END) AS fin03_flights,
        COUNT(CASE WHEN status='Completed' AND {ALLOCATION} IS NULL THEN 1 END) AS legacy_flights,
        COUNT(CASE WHEN status='Completed' AND ({UNRESOLVED}) THEN 1 END) AS unresolved_commercial_flights,
        ROUND(SUM(CASE WHEN {FIN03_COMPLETE} THEN revenue-cost END),2) AS direct_contribution,
        ROUND(SUM(CASE WHEN {FIN03_COMPLETE} THEN {ALLOCATION} END),2) AS aircraft_allocation,
        ROUND(SUM(CASE WHEN {FIN03_COMPLETE} THEN revenue-cost-({ALLOCATION}) END),2) AS fully_allocated_profit,
        ROUND(SUM(CASE WHEN status='Completed' THEN revenue END),2) AS revenue,
        ROUND(SUM(CASE WHEN status='Completed' THEN cost END),2) AS cost,
        ROUND(SUM({NET}),2) AS net,
        COUNT(CASE WHEN ({UNRESOLVED_AWBS})>0 THEN 1 END) AS incomplete_commercial_flights,
        COUNT(CASE WHEN ({DEFERRED_AWBS})>0 THEN 1 END) AS deferred_commercial_flights,
        COUNT(CASE WHEN status='Completed' AND loading_mode='commercial' AND ({UNRESOLVED_AWBS}) IS NULL THEN 1 END) AS unknown_commercial_coverage
        FROM otto_flights WHERE {where}""", values).fetchone())


def export(db, listing, order, values):
    with closing(db()) as con:
        cursor = con.execute(f"""SELECT listed.*,
            (SELECT COUNT(*) FROM otto_audit WHERE flight_id=listed.id) AS audit_count,
            (SELECT event FROM otto_audit WHERE flight_id=listed.id ORDER BY id DESC LIMIT 1) AS last_audit_event,
            (SELECT actor FROM otto_audit WHERE flight_id=listed.id ORDER BY id DESC LIMIT 1) AS last_audit_actor,
            (SELECT occurred_at FROM otto_audit WHERE flight_id=listed.id ORDER BY id DESC LIMIT 1) AS last_audit_utc
            FROM ({listing}) listed {order}""", values)
        header = [name for name, *_ in cursor.description]
        rows = cursor.fetchall()

    def chunks():
        out = io.StringIO(newline="")
        writer = csv.writer(out)
        writer.writerow(header)
        yield out.getvalue()
        out.seek(0)
        out.truncate()
        for start in range(0, len(rows), 200):
            for row in rows[start:start + 200]:
                items = [datetime.fromtimestamp(value, timezone.utc).isoformat()
                         if value is not None and (name in TIMESTAMPS or name == "last_audit_utc")
                         else csv_value(value) for name, value in zip(header, row)]
                writer.writerow(items)
            yield out.getvalue()
            out.seek(0)
            out.truncate()
    return Response(chunks(), mimetype="text/csv", headers={
        "Content-Disposition": 'attachment; filename="pac-otto-flight-history.csv"',
        "Cache-Control": "private, no-store"})
