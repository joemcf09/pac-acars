"""Compare the immediate Otto origin lookup with the same isolated fleet on two revisions.

Run this file with --repo pointing at a checkout, then repeat against the other revision.
The website uses a temporary data directory and never starts a worker or connects to PAC.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shutil
import sqlite3
import statistics
import sys
import tempfile
import threading
import time
from unittest.mock import patch

THIS = Path(__file__).resolve().parents[1]


def timed(call):
    start = time.perf_counter()
    result = call()
    return result, round((time.perf_counter() - start) * 1000, 2)


def exercise(repo, tails):
    sys.path[:0] = [str(repo), str(THIS / "tests")]
    import app
    from otto_fixtures import dispatch_body, stock, submit
    from ux_04_fixtures import OTTO, client_for, fixtures, nonce

    accounts = fixtures(app)
    owner = client_for(app, "PAC0001")
    dispatcher = client_for(app, accounts["dispatcher"])
    contender = client_for(app, accounts["observer_dispatcher"])
    pilot = client_for(app, accounts["pilot"])
    configured = owner.post("/api/settings", json=dict(enforce_ranks=False, enforce_airframes=True,
        enforce_pilot_location=False, require_type_ratings=False, cargo_orders_enabled=False))
    assert configured.status_code == 200, configured.json
    first, second = stock(app, 2, now=time.time(), origin="VHHH", destination="PANC")
    with app.db() as con:
        con.executemany("INSERT INTO airframes(reg,type,location,status) VALUES (?,?,?,'Available')", [
            (f"BENCH-{i:04d}", list(app.FLEET)[i % len(app.FLEET)], ("PANC", "KCVG", "VHHH", "KLAX")[i % 4])
            for i in range(tails)
        ])
        fleet_size = con.execute("SELECT COUNT(*) FROM airframes").fetchone()[0]
    header, other_header = nonce(dispatcher), nonce(contender)
    initial, _ = submit(dispatcher, header["X-Otto-Confirmation"], dispatch_body("PAC7001", first), commit=False)
    launch, _ = submit(contender, other_header["X-Otto-Confirmation"], dispatch_body("PAC7001", second), commit=False)
    local = threading.local()
    connect = sqlite3.connect

    def traced_connect(*args, **kwargs):
        con = connect(*args, **kwargs)
        if hasattr(local, "statements"):
            con.set_trace_callback(local.statements.append)
        return con

    def read(path, extract):
        local.statements = []
        reply, elapsed = timed(lambda: owner.get(OTTO + path))
        assert reply.status_code == 200, reply.json
        count = sum(sql.lstrip().upper().startswith("SELECT") for sql in local.statements)
        del local.statements
        return elapsed, count, extract(reply.json)

    def lookup():
        return read("/options?network=positioning", lambda data: len(data["aircraft"]))

    finished_booking = threading.Event()
    barrier = threading.Barrier(4)

    def human():
        barrier.wait()
        try:
            response, elapsed = timed(lambda: pilot.post("/api/booking", json=dict(
                mission_id="PAC7001", aircraft="B77F", airframe=first[0], cargo_transfer_ids=[first[1]])))
            return response.status_code, elapsed
        finally:
            finished_booking.set()

    def commit(client, body, headers, human_first):
        barrier.wait()
        if human_first:
            assert finished_booking.wait(15)
        response, elapsed = timed(lambda: client.post(OTTO + "/dispatch", json=body, headers=headers))
        return response.status_code, elapsed

    def live_reads():
        barrier.wait()
        return [lookup() for _ in range(10)]

    with patch.object(sqlite3, "connect", traced_connect):
        lookup()
        quiet = [lookup() for _ in range(20)]
        station = [read("/schedules?dep=KCVG&ready=1&sort=flight&size=25", lambda data: data["total"]) for _ in range(8)]
        active = [read("?tab=active&size=25", lambda data: data["total"]) for _ in range(8)]
        with ThreadPoolExecutor(4) as pool:
            reads = pool.submit(live_reads)
            human_result = pool.submit(human)
            rejected = pool.submit(commit, dispatcher, initial, header, True)
            accepted = pool.submit(commit, contender, launch, other_header, False)
            busy = reads.result()
            human_out, rejected_out, accepted_out = human_result.result(), rejected.result(), accepted.result()
    assert (human_out[0], rejected_out[0], accepted_out[0]) == (200, 409, 200), (
        human_out, rejected_out, accepted_out)
    with app.db() as con:
        assert con.execute("SELECT registration FROM otto_flights").fetchone()[0] == second[0]
        assert con.execute("SELECT COUNT(*) FROM otto_flights").fetchone()[0] == 1

    def summarize(samples):
        times, queries, eligible = zip(*samples)
        return dict(median_ms=round(statistics.median(times), 2), max_ms=max(times),
                    selects_min=min(queries), selects_max=max(queries),
                    eligible_min=min(eligible), eligible_max=max(eligible))

    return dict(tails=fleet_size, idle=summarize(quiet), during_contention=summarize(busy),
                selected_origin=summarize(station), active_api=summarize(active),
                pilot_booking=human_out, contested_otto_release=rejected_out, other_otto_release=accepted_out)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=THIS)
    parser.add_argument("--tails", type=int, default=240)
    arguments = parser.parse_args()
    repo = arguments.repo.resolve()
    with tempfile.TemporaryDirectory(prefix="pac-ux04-performance-") as folder:
        shutil.copy2(repo / "data/runways.json", Path(folder) / "runways.json")
        os.environ.update(PAC_DATA_DIR=folder, PAC_STAGING="1")
        print(json.dumps(exercise(repo, arguments.tails), indent=2))


if __name__ == "__main__":
    main()
