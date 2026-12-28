"""Compare Otto and Hoppie using fresh isolated SQLite fixtures and no provider traffic."""

import argparse
from collections import Counter
from contextlib import closing, contextmanager
import json
import os
from pathlib import Path
import resource
import shutil
import sys
from tempfile import TemporaryDirectory
import time
from unittest.mock import patch


@contextmanager
def measure(database):
    counts = Counter()
    result = {"sql": counts}

    def traced():
        con = database()
        con.set_trace_callback(lambda stmt: counts.update([stmt.split()[0].upper()]))
        return con

    cpu, start = time.process_time(), time.monotonic()
    yield traced, result
    result.update(cpu_ms=round((time.process_time()-cpu)*1000, 2),
                  elapsed_ms=round((time.monotonic()-start)*1000, 2),
                  peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)


def otto_fixture(app):
    import otto
    from otto_fixtures import dispatch_body, stock, submit
    from test_cargo_intelligence import setup

    def polls(count, wall):
        records, completed, errors = [], 0, 0
        with measure(app.db) as (database, result):
            for _ in range(count):
                metrics = {}
                moved, failures = otto.advance(database, app.app.logger, clock=lambda: wall, metrics=metrics)
                completed += moved
                errors += failures
                records.append(metrics)
        result.update(polls=count, transitions=completed, failures=errors,
                      writer_wait_ms=sum(item["writer_wait_ms"] for item in records),
                      interruptions=dict(Counter(item["interruption"] for item in records if item.get("interruption"))))
        return result

    staff, token = setup(app)
    now = time.time()
    idle = polls(240, now)
    frames = stock(app, 3, now=now, origin="KCVG", destination="KCLT", aircraft="B738F")
    releases = [submit(staff, token, dispatch_body("PAC1022", frame))[2] for frame in frames]
    out = max(release["planned_out"] for release in releases) + 5
    with closing(app.db()) as writer:
        writer.execute("BEGIN IMMEDIATE")
        contention = polls(1, out)
    departures = polls(1, out)
    arrivals = polls(1, max(release["planned_in"] for release in releases) + 5)
    with closing(app.db()) as con:
        completed = con.execute("SELECT COUNT(*) FROM otto_flights WHERE status='Completed'").fetchone()[0]
        settlements = con.execute("SELECT COUNT(*) FROM cargo_commercial_operations WHERE operation LIKE 'OTTO:%'").fetchone()[0]
    assert completed == settlements == departures["transitions"] == 3 and arrivals["transitions"] == 6
    return dict(idle=idle, contention=contention, departures=departures, arrivals=arrivals, settlements=settlements)


def hoppie_fixture(app):
    station = app.hoppie.STATION
    with closing(app.db()) as con, con:
        con.execute("UPDATE hoppie_station_policy SET enabled=1 WHERE station=?", (station,))
        con.execute("UPDATE hoppie_station SET next_poll_at=? WHERE station=?", (time.time()+3600, station))
    with measure(app.db) as (database, result),             patch.object(app, "db", database), patch.object(app.hoppie, "logon", return_value="fixture"),             patch.object(app.hoppie, "poll", side_effect=AssertionError("A closed poll gate sent traffic")) as poll:
        for _ in range(30):
            app._hoppie_poll_cycle("fixture", station)
        result["provider_calls"] = poll.call_count
    assert result["provider_calls"] == 0
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="PAC source checkout to measure")
    parser.add_argument("case", choices=("otto", "hoppie"))
    args = parser.parse_args()
    source = args.source.resolve(strict=True)
    sys.path[:0] = [str(source), str(source / "tests")]
    with TemporaryDirectory(prefix="pac-worker-probe-") as directory:
        shutil.copy(source / "data" / "runways.json", directory)
        with patch.dict(os.environ, {"PAC_DATA_DIR": directory}):
            import app

            measure_case = otto_fixture if args.case == "otto" else hoppie_fixture
            result = measure_case(app)
            print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
