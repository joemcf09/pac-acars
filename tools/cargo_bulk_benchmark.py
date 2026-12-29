"""Measure DC-04L against a fresh synthetic PAC database with concurrent operational writers."""

from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import os
from pathlib import Path
import resource
import shutil
from statistics import median
import sys
from tempfile import TemporaryDirectory
from threading import Event
from time import perf_counter, sleep, time

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]


def run(size):
    os.environ.update(PAC_DATA_DIR=os.getcwd(), PAC_STAGING="1")
    shutil.copy2(ROOT / "data" / "runways.json", Path("runways.json"))
    import acars_checkpoints
    import app as A
    import cargo_integrity_bulk as bulk
    import cargo_orders
    import otto
    from otto_fixtures import dispatch_body, stock, submit
    from test_cargo_bulk_reconciliation import BULK, INTEGRITY, provisional
    from test_cargo_intelligence import setup

    staff, token = setup(A)
    now = time()
    A.ROUTES = {"PAC1022": A.ROUTES["PAC1022"]}
    frames = stock(A, 2, now=now, origin="KCVG", destination="KCLT", aircraft="B738F")
    releases = [submit(staff, token, dispatch_body("PAC1022", frame))[2] for frame in frames]
    with closing(A.db()) as con, con:
        assert con.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
        con.execute("INSERT INTO pilots(id,name,status) VALUES ('PAC0150','Synthetic ACARS pilot','Active')")
        con.execute("INSERT INTO bookings(pilot_id,requested_at,data) VALUES ('PAC0150',?,'{}')", (now,))
        for i in range(size):
            provisional(con, i)
        manifests = json.dumps({"dispatch":{"shipments":[{"shipment_id":"unrelated","awb":"unrelated"}]}})
        con.executemany("INSERT INTO pireps(filed_at,status,detail) VALUES (100,'Delivered',?)",
                        [(manifests,)] * 2000)

    headers = {"X-Cargo-Confirmation":staff.get(INTEGRITY).get_json()["confirmation"]}

    def post(path, body):
        response = staff.post(path, headers=headers, json=body)
        assert response.status_code == 200, response.get_json()
        return response.get_json()

    post(INTEGRITY + "/scan", {})
    metrics = {}
    began = Event()
    stop = Event()

    def heartbeat():
        began.wait()
        timings = []
        while not stop.is_set():
            start = perf_counter()
            with closing(A.db()) as con, con:
                assert acars_checkpoints.save(con, "PAC0150", {"requested_at":now,"record":{"phase":"TAXI_OUT"}})
            timings.append(1000 * (perf_counter() - start))
            stop.wait(.025)
        return timings

    def run_workers(started, at):
        started.wait()
        start = perf_counter()
        advanced, failed = otto.advance(A.db, A.app.logger, clock=lambda: at, limit=2)
        otto_ms = 1000 * (perf_counter() - start)
        start = perf_counter()
        result = A.stock_cargo_orders(background=True, force=True, release_reservations=False)
        with closing(A.db()) as con:
            assert cargo_orders._stock_clock(con)[0] > 0
        assert advanced and not failed and result is not None
        return dict(otto_ms=round(otto_ms, 2), otto_transitions=advanced,
                    stock_ms=round(1000 * (perf_counter() - start), 2), stock_created=result["created"])

    with ThreadPoolExecutor(max_workers=3) as pool:
        checkpoints = pool.submit(heartbeat)
        try:
            competing = pool.submit(run_workers, began, max(release["planned_out"] for release in releases) + 1)
            start = perf_counter()
            began.set()
            job = post(BULK + "/verify", {"mode":"filtered", "filters":{"station":"KDFW"}})["operation"]
            metrics["verification_s"] = round(perf_counter() - start, 3)
            metrics["concurrent_verification"] = competing.result()
            endpoint = BULK + "/" + job
            start = perf_counter()
            post(endpoint + "/preview", {"outcome":"A"})
            metrics["preview_s"] = round(perf_counter() - start, 3)
            review = staff.get(endpoint).get_json()["preview"]
            assert review["count"] == size
            start = perf_counter()
            post(endpoint + "/approve", {"token":review["token"], "confirmed":True, "reason":"Isolated benchmark"})
            metrics["approval_s"] = round(perf_counter() - start, 3)
            lock_ms, wait_ms = [], []
            executing = Event()
            competing = pool.submit(run_workers, executing, max(release["planned_in"] for release in releases) + 1)
            start = perf_counter()
            executing.set()
            with closing(A.db()) as con:
                processed = 0
                while processed < size:
                    waiting = perf_counter()
                    con.execute("BEGIN IMMEDIATE")
                    acquired = perf_counter()
                    bulk.step(con, bulk.get_operation(con, job), time(), A.AIRPORTS, processed)
                    processed = bulk.progress(con, job)["processed"]
                    con.commit()
                    lock_ms.append(1000 * (perf_counter() - acquired))
                    wait_ms.append(1000 * (acquired - waiting))
                    if processed < size:
                        sleep(.075)  # Match the Cargo Integrity browser's inter-batch yield.
            metrics["repair_s"] = round(perf_counter() - start, 3)
            metrics["concurrent_repair"] = competing.result()
        finally:
            began.set()
            stop.set()
        acars_ms = checkpoints.result()
    result = staff.get(endpoint).get_json()
    assert result["counts"].get("applied") == size and result["state"] == "complete"
    metrics.update(candidates=size, batches=len(lock_ms), writer_p50_ms=round(median(lock_ms), 2),
                   writer_max_ms=round(max(lock_ms), 2), writer_wait_max_ms=round(max(wait_ms), 2),
                   acars_commits=len(acars_ms), acars_max_ms=round(max(acars_ms), 2),
                   peak_rss_mib=round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1))
    print(json.dumps(metrics), flush=True)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("count", type=int, choices=(507, 1000, 10000))
    args = parser.parse_args()
    with TemporaryDirectory(prefix="pac-cargo-bulk-benchmark-") as directory:
        previous = os.getcwd()
        try:
            os.chdir(directory)
            run(args.count)
        finally:
            os.chdir(previous)


if __name__ == "__main__":
    main()
