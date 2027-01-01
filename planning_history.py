"""Date-indexed historical aggregates over PAC's retained operational records."""

from datetime import date, datetime, time, timezone
from hashlib import sha256
import json

import finance_reporting
from planning_credentials import iso


def group_id(*values):
    return sha256(json.dumps(values, separators=(",", ":")).encode()).hexdigest()


def day_bounds(value, start, end):
    if value is None:
        return start, end
    first = datetime.combine(date.fromisoformat(value), time.min, timezone.utc).timestamp()
    return first, first + 86400


def operations(con, start, end, *, daily=False):
    fields = ("source", "aircraft", "dep", "arr", "category", "block_min", "fuel_used_lbs", "ts", "revenue", "cost")
    sql = finance_reporting.operations_sql(fields, indexed=True)
    day = "date(ts,'unixepoch')" if daily else "NULL"
    split = "UNION ALL SELECT *, 'combined' FROM flights WHERE source IN ('human','otto')" if daily else ""
    population = "CASE WHEN source='system' THEN 'unknown' ELSE source END" if daily else "'combined'"
    rows = con.execute(f"""WITH flights AS ({sql}), completed AS (
          SELECT *, {population} AS population FROM flights {split})
        SELECT dep AS origin,arr AS destination,aircraft AS type_id,{day} AS day,population,
            COUNT(*) AS completed_count, COUNT(CASE WHEN source='human' THEN 1 END) AS human_count,
            COUNT(CASE WHEN source='otto' THEN 1 END) AS otto_count,
            COUNT(CASE WHEN category IN ('Ferry','Automatic ferry','Otto positioning') THEN 1 END) AS positioning_count,
            SUM(CASE WHEN block_min>=0 THEN block_min END) AS block_minutes,
            COUNT(CASE WHEN block_min>=0 THEN 1 END) AS block_sample_count,
            SUM(CASE WHEN fuel_used_lbs>=0 THEN fuel_used_lbs END) AS fuel_used_lbs,
            COUNT(CASE WHEN fuel_used_lbs>=0 THEN 1 END) AS fuel_sample_count,
            SUM(CASE WHEN revenue>=0 THEN revenue END) AS revenue_total,
            SUM(CASE WHEN cost>=0 THEN cost END) AS operating_cost_total,
            COUNT(CASE WHEN revenue>0 THEN 1 END) AS revenue_count,
            COUNT(CASE WHEN revenue>=0 THEN 1 END) AS revenue_sample_count,
            COUNT(CASE WHEN cost>=0 THEN 1 END) AS cost_sample_count
        FROM completed GROUP BY dep,arr,aircraft,day,population ORDER BY day,dep,arr,aircraft,population""",
                       {"start": start, "end": end})
    for row in rows:
        first, last = day_bounds(row["day"], start, end)
        yield dict(row, id=group_id("operations", first, last, row["origin"], row["destination"], row["type_id"], row["population"]),
                   period_start=iso(first), period_end=iso(last))


# The retained-flight checks match finance_reporting.retained_deliveries.
ACCEPTED_FLIGHT = """(
    EXISTS (SELECT 1 FROM pireps p WHERE p.id=m.pirep_id AND p.demo=0 AND p.review_status='Accepted')
    OR (m.pirep_id IS NULL AND m.event_key LIKE 'OTTO:%' AND EXISTS (
        SELECT 1 FROM otto_flights f WHERE f.status='Completed'
            AND f.id=json_extract(CASE WHEN json_valid(m.details) THEN m.details END,'$.otto_id')
            AND m.event_key='OTTO:' || f.id || ':arrival:' || m.shipment_id)))"""
DELIVERY_STATE = "IN ('DELIVERED','DELIVERED_LATE')"


def cargo(con, start, end, *, daily=False):
    period = {"start": start, "end": end}
    event_day = "date(m.event_time,'unixepoch')" if daily else "NULL"
    queries = (
        ("generated_orders", f"""SELECT s.origin,s.destination,NULL AS station,{event_day} AS day,
            COUNT(*) AS shipment_count,SUM(s.gross_weight_lbs) AS recorded_shipment_weight_lbs
            FROM cargo_movements m JOIN cargo_shipments s ON s.id=m.shipment_id
            WHERE m.event_type='ORDER_RECEIVED' AND m.event_time>=:start AND m.event_time<:end
                AND m.event_key='order:' || s.id
            GROUP BY s.origin,s.destination,day"""),
        ("current_backlog_for_creation_period", """SELECT origin,destination,current_station AS station,NULL AS day,
            COUNT(*) AS shipment_count,SUM(gross_weight_lbs) AS recorded_shipment_weight_lbs
            FROM cargo_shipments WHERE created_at>=:start AND created_at<:end
                AND status IN ('AT_STATION','HELD_AT_STATION')
            GROUP BY origin,destination,current_station"""),
        ("delivered_shipment_records", f"""SELECT s.origin,s.destination,NULL AS station,{event_day} AS day,
            COUNT(*) AS shipment_count,SUM(s.gross_weight_lbs) AS recorded_shipment_weight_lbs
            FROM cargo_movements m JOIN cargo_shipments s ON s.id=m.shipment_id
            WHERE m.event_type='FLIGHT_ARRIVAL' AND m.event_time>=:start AND m.event_time<:end
                AND m.status {DELIVERY_STATE} AND s.status {DELIVERY_STATE} AND {ACCEPTED_FLIGHT}
                AND NOT EXISTS (SELECT 1 FROM cargo_movements prior WHERE prior.shipment_id=m.shipment_id
                    AND prior.event_type='FLIGHT_ARRIVAL' AND prior.status {DELIVERY_STATE}
                    AND (prior.event_time,prior.id)<(m.event_time,m.id)
                    AND {ACCEPTED_FLIGHT.replace("m.", "prior.")})
            GROUP BY s.origin,s.destination,day"""),
        ("sector_shipment_movements", f"""WITH flights AS (
            SELECT DISTINCT m.from_station,m.to_station,m.shipment_id,{event_day} AS day,
                COALESCE('human:' || CAST(m.pirep_id AS TEXT),m.event_key) AS operation
            FROM cargo_movements m WHERE m.event_type='FLIGHT_ARRIVAL'
                AND m.event_time>=:start AND m.event_time<:end AND {ACCEPTED_FLIGHT})
            SELECT f.from_station AS origin,f.to_station AS destination,NULL AS station,f.day,
                COUNT(*) AS shipment_count,SUM(s.gross_weight_lbs) AS recorded_shipment_weight_lbs
            FROM flights f JOIN cargo_shipments s ON s.id=f.shipment_id
            WHERE f.from_station IS NOT NULL AND f.to_station IS NOT NULL
            GROUP BY f.from_station,f.to_station,f.day"""),
    )
    for measure, query in queries:
        for row in con.execute(query + " ORDER BY day,origin,destination,station", period):
            first, last = day_bounds(row["day"], start, end)
            yield dict(row, id=group_id(measure, first, last, row["origin"], row["destination"], row["station"]),
                       measure=measure, period_start=iso(first), period_end=iso(last))
