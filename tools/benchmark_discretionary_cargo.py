"""Measure query work and index size with synthetic retained and live stock."""
from argparse import ArgumentParser
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import statistics
import sys
from tempfile import TemporaryDirectory
import time
import tracemalloc

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import cargo_network
import cargo_recovery


def fixture(con, count, active, now):
    cargo_network.migrate(con)
    sql = """INSERT INTO cargo_shipments(id,awb,booking_key,source_awb,origin,destination,current_station,
        status,shipper,consignee,commodity,pieces,gross_weight_lbs,handling,data,created_at,updated_at)
        VALUES (?,?,?,?,'KCVG','KSEA',?,?,'Sender','Recipient','General',2,625,'[]',?,?,?)"""
    def rows():
        for i in range(count):
            sid = f"{i:032x}"
            awb = f"901-{i:08d}"
            yield (sid, awb, f"ORDER:{sid}", awb, "KCLE" if i < active else "KSEA",
                   "AT_STATION" if i < active else "DELIVERED", json.dumps({"deadline": now + i % 200 * 3600,
                       "pieces": 2, "weight_lbs": 625, "unit_details": [{"pieces": 2, "weight_lbs": 625}]}),
                   now-72*3600, now-60*3600)
    con.executemany(sql, rows())
    con.execute("""INSERT INTO cargo_movements(shipment_id,event_key,event_type,event_time,from_station,to_station,status,details)
        SELECT id,'synthetic:'||id,'FLIGHT_ARRIVAL',updated_at,'KCVG',current_station,status,'{}' FROM cargo_shipments""")
    con.commit()


def benchmark(root, count, active):
    path = root / "cargo.sqlite"
    now = 1_800_000_000
    with closing(sqlite3.connect(path)) as con:
        con.row_factory = sqlite3.Row
        fixture(con, count, active, now)
        initial_bytes = path.stat().st_size
        con.executemany("""INSERT INTO cargo_discretionary_movements(shipment_id,booking_key,flight_number,actor,channel,
            origin,unloading,destination,classification,reason,acknowledged_at,policy_version,state,completed_at)
            VALUES (?,?,'PAC1001','CAL','human','KCVG','KCLE','KSEA','discretionary_transfer',
            'Synthetic benchmark',?,1,'completed',?)""",
            ((f"{i:032x}", f"CAL:{i}", now-61*3600, now-60*3600) for i in range(0,active,10)))
        con.commit()
        queries = []
        con.set_trace_callback(queries.append)
        durations, statements = [], []
        routes = [dict(origin={"icao":"KCLE"},destination={"icao":"KSEA"},category="Scheduled")]
        tracemalloc.start()
        for _ in range(5):
            queries.clear()
            tick = time.perf_counter()
            sql, params = cargo_recovery.cte(con, routes, {}, now)
            summary = con.execute(sql + """SELECT current_station,COUNT(*),SUM(gross_weight_lbs)
                FROM recovery_rows WHERE selectable GROUP BY current_station""", params).fetchall()
            sample = con.execute(sql + """SELECT id FROM recovery_rows WHERE selectable
                ORDER BY urgency DESC,deadline IS NULL,deadline,id LIMIT 25""", params).fetchall()
            durations.append(round((time.perf_counter()-tick)*1000, 2))
            statements.append(len(queries))
            assert sum(row[1] for row in summary) == active and len(sample) == min(active,25)
        _, memory = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        write_count = sum(sql.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE", "BEGIN IMMEDIATE")) for sql in queries)
        con.set_trace_callback(None)
        try:
            indexes = dict(con.execute("""SELECT name,SUM(pgsize) FROM dbstat WHERE
                name LIKE 'idx_discretionary%' OR name='idx_cargo_recovery_arrival' GROUP BY name"""))
        except sqlite3.OperationalError:
            indexes = None
        return dict(awbs=count, active=active, latency_ms=durations, median_ms=statistics.median(durations),
                    statements=statements, reader_writer_transactions=write_count, python_peak_bytes=memory,
                    database_bytes=path.stat().st_size, discretionary_history_growth_bytes=path.stat().st_size-initial_bytes,
                    index_bytes=indexes)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--sizes", type=int, nargs="+", default=[10_000, 50_000, 100_000])
    parser.add_argument("--all-active", action="store_true")
    args = parser.parse_args()
    for size in args.sizes:
        with TemporaryDirectory() as folder:
            print(json.dumps(benchmark(Path(folder), size, size if args.all_active else size//10)), flush=True)
