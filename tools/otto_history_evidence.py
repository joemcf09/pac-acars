"""Trace retained Otto settlement evidence in an authorized sanitized SQLite snapshot."""
from __future__ import annotations

import argparse
from contextlib import closing
from datetime import date, datetime, time, timezone
import json
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import cargo_revenue


def object_or_empty(value):
    decoded = json.loads(value or "{}")
    return decoded if isinstance(decoded, dict) else {}


def inspect(con, flight, departure, arrival, begin, end):
    flights = con.execute("""SELECT id,status,network,committed_at,completed_at,loading_mode,payload_lbs,revenue,
        cost,detail,settlement FROM otto_flights WHERE flight_number=? AND dep=? AND arr=?
        AND committed_at>=? AND committed_at<? ORDER BY committed_at,id LIMIT 101""",
        (flight, departure, arrival, begin, end)).fetchall()
    if len(flights) > 100:
        raise ValueError("Over 100 candidate releases. Narrow the UTC date range.")
    report = []
    for row in flights:
        result = {field: row[field] for field in row.keys() if field not in ("detail", "settlement")}
        operation = "OTTO:" + row["id"]
        retained = con.execute("SELECT state,result FROM cargo_commercial_operations WHERE operation=?",
                               (operation,)).fetchone()
        detail = object_or_empty(row["detail"])
        settlement = object_or_empty(row["settlement"])
        dispatched = ((detail.get("booking") or {}).get("dispatch") or {}).get("shipments", [])
        result.update(operation=operation, operation_state=retained["state"] if retained else None,
                      settlement_recorded=bool(settlement), revenue=settlement.get("revenue", row["revenue"]),
                      cost=settlement.get("total_cost", row["cost"]), cargo_recognition=(
                          object_or_empty(retained["result"]) if retained else None), manifest=[])
        for item in dispatched:
            sid = item.get("shipment_id")
            if not sid:
                continue
            movements = con.execute("""SELECT event_type,from_station,to_station,event_time,status FROM cargo_movements
                WHERE shipment_id=? ORDER BY event_time,id""", (sid,))
            diagnosis = cargo_revenue.diagnostic(con, sid)
            result["manifest"].append(dict(awb=item.get("awb"), weight_lbs=item.get("weight_lbs"),
                                           shipment=diagnosis, movements=[dict(event) for event in movements]))
        report.append(result)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("flight")
    parser.add_argument("origin")
    parser.add_argument("destination")
    parser.add_argument("--from", dest="begin", required=True, type=date.fromisoformat)
    parser.add_argument("--until", required=True, type=date.fromisoformat, help="Exclusive UTC commitment date")
    args = parser.parse_args()
    if args.begin >= args.until:
        parser.error("The end date must follow the start date.")
    bounds = [datetime.combine(day, time(), timezone.utc).timestamp() for day in (args.begin, args.until)]
    uri = args.snapshot.resolve(strict=True).as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as con, con:
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA query_only=ON")
        con.execute("BEGIN")
        print(json.dumps(inspect(con, args.flight.upper(), args.origin.upper(), args.destination.upper(),
                                 *bounds), indent=2))


if __name__ == "__main__":
    main()
