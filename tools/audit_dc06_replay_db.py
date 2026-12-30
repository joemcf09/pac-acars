"""Read unique final delivery and treasury evidence from an isolated DC-06 replay database."""
from argparse import ArgumentParser
from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import finance_reporting
from finance_periods import Period
from shipments import airports
from sim_sources import gc_distance_nm
from tools.cargo_sustainability import road_model

SOURCE = """CASE
    WHEN json_extract(s.data,'$.departure_cargo') IS NOT NULL THEN 'departure'
    WHEN json_extract(s.data,'$.organic_export_path') IS NOT NULL THEN 'strategic'
    WHEN COALESCE(json_extract(s.data,'$.interline'),0) THEN 'interline'
    ELSE 'organic' END"""


def airport_distance(origin, destination):
    a, b = airports().get(origin), airports().get(destination)
    if a is None or b is None:
        return None
    return gc_distance_nm(a["lat"], a["lon"], b["lat"], b["lon"])


def transfer_audit(con, begin, end, snapshot_at_end):
    transfers = con.execute("""WITH transfers AS (
        SELECT m.shipment_id,COUNT(*) AS events,COUNT(DISTINCT m.to_station) AS stations
        FROM cargo_movements m JOIN cargo_shipments s ON s.id=m.shipment_id
        WHERE m.event_type='FLIGHT_ARRIVAL' AND m.status='AT_STATION' AND m.event_time>=? AND m.event_time<?
            AND NOT COALESCE(json_extract(s.data,'$.non_commercial'),0)
            AND NOT COALESCE(json_extract(m.details,'$.retained_aboard'),0)
            AND NOT COALESCE(json_extract(m.details,'$.otto_routing.technical_stop'),0)
        GROUP BY m.shipment_id
    )
    SELECT COUNT(*) unique_transferred,COALESCE(SUM(events),0) transfer_arrivals,
        COUNT(CASE WHEN events>1 THEN 1 END) awbs_with_multiple_transfers,
        COUNT(CASE WHEN events>stations THEN 1 END) awbs_revisiting_transfer_station FROM transfers""", (begin,end)).fetchone()
    waiting = None
    if snapshot_at_end:
        waiting = dict(con.execute("""SELECT COUNT(*) awaiting_onward,COALESCE(SUM(gross_weight_lbs),0) awaiting_onward_lbs,
              COUNT(CASE WHEN json_extract(data,'$.deadline')<? THEN 1 END) beyond_customer_deadline
            FROM cargo_shipments WHERE current_station!=origin AND status IN ('AT_STATION','HELD_AT_STATION')
              AND NOT COALESCE(json_extract(data,'$.non_commercial'),0)""", (end,)).fetchone())
    return dict(transfers) | {"end_inventory": waiting}



def departure_expiry_audit(con, begin, end):
    """Find whether an expired through shipment had subsequent observed lift before its promise."""
    return [dict(row) for row in con.execute("""WITH expired AS MATERIALIZED (
        SELECT s.id,s.origin,s.destination,e.from_station AS station,json_extract(s.data,'$.deadline') AS deadline,
            e.from_station=s.origin AS at_origin,MAX(m.event_time) AS unloaded_at
        FROM cargo_movements e JOIN cargo_shipments s ON s.id=e.shipment_id
        LEFT JOIN cargo_movements m ON e.from_station=m.to_station AND m.shipment_id=s.id
            AND m.event_type='FLIGHT_ARRIVAL' AND m.status='AT_STATION' AND m.event_time<=e.event_time
            AND NOT COALESCE(json_extract(m.details,'$.retained_aboard'),0)
            AND NOT COALESCE(json_extract(m.details,'$.otto_routing.technical_stop'),0)
        WHERE e.event_type='ORDER_WITHDRAWN' AND e.event_time>=? AND e.event_time<?
            AND json_extract(s.data,'$.departure_cargo') IS NOT NULL GROUP BY s.id
    ), observable AS (
        SELECT e.*,
            CASE WHEN e.at_origin OR e.unloaded_at IS NULL THEN NULL ELSE
                EXISTS(SELECT 1 FROM pireps p WHERE p.dep=e.station AND p.arr=e.destination
                    AND p.filed_at-p.block_min*60>=e.unloaded_at AND p.filed_at<=e.deadline)
                OR EXISTS(SELECT 1 FROM otto_flights f WHERE f.dep=e.station AND f.arr=e.destination
                    AND f.out_at>=e.unloaded_at AND f.arrived_at<=e.deadline AND f.status='Completed')
            END AS observed_onward_lift
        FROM expired e
    )
    SELECT origin,station,destination,at_origin,observed_onward_lift,COUNT(*) AS awbs
    FROM observable GROUP BY 1,2,3,4,5 ORDER BY awbs DESC,origin,station,destination""", (begin,end))]


def audit(path, period):
    begin, end = period.start.timestamp(), period.end.timestamp()
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=5)) as con, con:
        con.row_factory = sqlite3.Row
        con.execute("BEGIN")
        # Tick stamps are recorded at the beginning of each half-hour slot.
        last = con.execute("SELECT MAX(last) FROM cargo_orders_state").fetchone()[0]
        if last is None or last < end - 1800:
            raise ValueError(f"{path} has not reached the end of the selected audit period.")
        summary = finance_reporting.summary(con, period, None, 0, end)
        delivered = [dict(row) for row in con.execute(f"""WITH delivered AS (
            SELECT shipment_id, MIN(event_time) first_final,
                MIN(CASE WHEN status='DELIVERED' THEN event_time END) on_time
            FROM cargo_movements WHERE event_type='FLIGHT_ARRIVAL'
             AND status IN ('DELIVERED','DELIVERED_LATE') GROUP BY shipment_id
        )
        SELECT {SOURCE} source,s.origin,s.destination,COUNT(*) unique_final_awbs,
            SUM(CASE WHEN d.on_time=d.first_final THEN 1 ELSE 0 END) on_time,
            SUM(s.gross_weight_lbs) net_freight_lbs,AVG((d.first_final-s.created_at)/3600.0) mean_dwell_hours
        FROM delivered d JOIN cargo_shipments s ON s.id=d.shipment_id
        WHERE d.first_final>=? AND d.first_final<? AND NOT COALESCE(json_extract(s.data,'$.non_commercial'),0)
        GROUP BY source,s.origin,s.destination ORDER BY source,s.origin,s.destination""", (begin,end))]
        intake = [dict(row) for row in con.execute(f"""SELECT {SOURCE} source,COUNT(*) awbs,SUM(s.gross_weight_lbs) net_lbs
            FROM cargo_shipments s WHERE s.created_at>=? AND s.created_at<? AND s.booking_key LIKE 'ORDER:%'
              AND NOT COALESCE(json_extract(s.data,'$.non_commercial'),0) GROUP BY source ORDER BY source""", (begin,end))]
        expired = dict(con.execute(f"""SELECT {SOURCE},COUNT(DISTINCT m.shipment_id) FROM cargo_movements m
            JOIN cargo_shipments s ON s.id=m.shipment_id
            WHERE event_type='ORDER_WITHDRAWN' AND event_time>=? AND event_time<?
            AND NOT COALESCE(json_extract(s.data,'$.non_commercial'),0) GROUP BY 1""", (begin,end)).fetchall())
        count = sum(row["unique_final_awbs"] for row in delivered)
        on_time = sum(row["on_time"] for row in delivered)
        keys = ("flights","revenue","operating_expense","operating_result","operating_margin","treasury_movement")
        return dict(delivered_unique=count, delivered_on_time=on_time, on_time_pct=round(100*on_time/count, 3) if count else None,
                    expired_unique=sum(expired.values()), expired_by_source=expired,
                    departure_expiry_lanes=departure_expiry_audit(con, begin, end) if expired.get("departure") else [],
                    origin_intake=intake, delivered_markets=delivered,
                    income={key: summary["metrics"][key] for key in keys}, treasury=summary["treasury"],
                    road_sensitivity=road_model(con, begin, end, distance_between=airport_distance),
                    transfers=transfer_audit(con, begin, end, last < end))


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--start", default="2026-11-10")
    parser.add_argument("--days", required=True, type=int)
    parser.add_argument("database", nargs="+", type=Path)
    args = parser.parse_args()
    if args.days < 1:
        parser.error("Use a positive number of days.")
    start = datetime.fromisoformat(args.start).replace(tzinfo=timezone.utc)
    end = start + timedelta(days=args.days)
    period = Period(start, end, end, "DC-06 isolated financial audit")
    labels = [path.parent.name if path.stem == "logbook" else path.stem for path in args.database]
    if len(set(labels)) != len(labels):
        parser.error("Use uniquely named replay databases or directories.")
    report = {label: audit(path, period) for label, path in zip(labels, args.database)}
    print(json.dumps({"start":start.isoformat(),"end":end.isoformat(),"runs":report}, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
