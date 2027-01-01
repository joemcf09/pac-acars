"""Measure the Planning API alongside isolated Otto, cargo and ordinary writes."""

import argparse
from collections import Counter
from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import resource
from statistics import median
from tempfile import TemporaryDirectory
from threading import Event, Thread, get_ident
from time import monotonic
from unittest.mock import patch

from planning_fixture import initialize, seed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", required=True, type=Path)
    parser.add_argument("--airframes", type=int, choices=(300, 500), required=True)
    parser.add_argument("--routes", type=int, choices=(1000, 3000), required=True)
    parser.add_argument("--flights-per-population", type=int, default=2000)
    parser.add_argument("--cargo", type=int, default=25000)
    args = parser.parse_args()
    args.data_root.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=args.data_root, prefix="synthetic-planning-") as folder:
        execute(args, Path(folder))


def execute(args, folder):
    A = initialize(folder)
    seed(A, tails=args.airframes, routes=args.routes,
         flights=args.flights_per_population, cargo=args.cargo, services=120)
    from planning_api import BASE
    import planning_api
    import planning_snapshots
    import planning_history

    admin, service = A.app.test_client(), A.app.test_client()
    admin.post("/api/auth/setup", json={"password": "Synthetic-Planning-Only-2701"})
    path = "/api/staff/planning-api"
    assert admin.patch(path + "/config", json={"enabled": True}).status_code == 200
    scope = sorted({item["scope"] for item in A.planning_api_service.catalogue.values()})
    headers = {"Authorization": "Bearer " + admin.post(path, json={"name": "Synthetic benchmark", "description": "",
               "scopes": scope, "enabled": True, "expires_at": None}).json["token"]}
    today = datetime.now(timezone.utc).date()
    dates = {"from": (today - timedelta(days=89)).isoformat(), "to": (today+timedelta(days=1)).isoformat()}
    with closing(A.db()) as con:
        assert con.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
        con.execute("CREATE TABLE benchmark_ordinary_activity(count INTEGER)")
        con.execute("INSERT INTO benchmark_ordinary_activity VALUES (0)")
        con.commit()

    timings, query_counts, request_bytes = {}, {}, {}
    worker_times, writer_times = [], []
    failures = []
    finished, measure = Event(), Event()
    main_id = get_ident()

    def writers():
        while not finished.is_set():
            start = monotonic()
            try:
                with closing(A.db()) as con, con:
                    con.execute("UPDATE benchmark_ordinary_activity SET count=count+1")
            except Exception as exc:
                failures.append(type(exc).__name__)
            writer_times.append((measure.is_set(), (monotonic() - start) * 1000))
            finished.wait(.025)

    def workers():
        while not finished.is_set():
            start = monotonic()
            try:
                _, failed = A.otto.advance(A.db, A.app.logger, context=vars(A))
                stocked = A.stock_cargo_orders(background=A.cargo_orders.enabled(A.settings()))
                if failed or stocked is None:
                    failures.append("PAC worker")
            except Exception as exc:
                failures.append(type(exc).__name__)
            worker_times.append((measure.is_set(), (monotonic() - start) * 1000))
            finished.wait(.20)

    counter = Counter()
    original = planning_api.connect
    capture = A.planning_api_service.capture

    def sample_capture(*pos):
        try:
            return capture(*pos)
        except planning_snapshots.CaptureLimit as exc:
            print("Benchmark snapshot exceeded its capture budget:", exc, flush=True)
            raise

    def traced(*pos, **kw):
        con = original(*pos, **kw)
        if get_ident() == main_id:
            con.set_trace_callback(lambda statement: counter.update([statement.split(maxsplit=1)[0]]))
        return con

    def request(label, dataset, query=None):
        start, statements = monotonic(), sum(counter.values())
        response = service.get(BASE + dataset, headers=headers, query_string=query)
        timings[label] = round((monotonic() - start) * 1000, 2)
        query_counts[label] = sum(counter.values()) - statements
        request_bytes[label] = len(response.data)
        assert response.status_code == 200, (label, response.status_code, response.json)
        return response.json

    aggregate_times = {}

    def measured(name, fn):
        def query(*pos, **kw):
            started = monotonic()
            yield from fn(*pos, **kw)
            aggregate_times[name] = round((monotonic() - started) * 1000, 2)
        return query

    writer_thread = Thread(target=writers)
    worker_thread = Thread(target=workers)
    writer_thread.start()
    worker_thread.start()
    try:
        finished.wait(1.6)
        measure.set()
        with (patch.object(planning_api, "connect", traced), patch.object(planning_snapshots, "connect", traced),
              patch.object(A.planning_api_service, "capture", sample_capture),
              patch.object(planning_history, "cargo", measured("cargo", planning_history.cargo)),
              patch.object(planning_history, "operations", measured("operations", planning_history.operations))):
            manifest = request("manifest_and_snapshot", "/manifest")
            query = {"snapshot_id": manifest["snapshot_id"], "limit": 200}
            fleet = request("fleet_first_page", "/fleet/airframes", query)
            request("fleet_second_page", "/fleet/airframes", dict(query, cursor=fleet["pagination"]["next_cursor"]))
            request("route_first_page", "/routes", query)
            request("schedule_first_page", "/schedules", query)
            request("cargo_first_page", "/cargo-aggregates", query | dates)
            request("operations_first_page", "/operations-aggregates", query | dates)
            finished.wait(.35)
    finally:
        finished.set()
        writer_thread.join()
        worker_thread.join()

    def phases(samples):
        return {label: {"samples": len(values), "median_ms": round(median(values), 2) if values else None,
                        "max_ms": round(max(values), 2) if values else None}
                for active, label in ((False, "baseline"), (True, "with_api"))
                if (values := [duration for present, duration in samples if present == active])}

    snapshot = A.planning_api_service.store.get(manifest["snapshot_id"], float("-inf"))
    print(json.dumps({"airframes": args.airframes, "routes": args.routes, "human_pireps": args.flights_per_population,
                      "otto_flights": args.flights_per_population, "cargo_records": args.cargo,
                      "request_latency_ms": timings, "aggregate_materialization_ms": aggregate_times,
                      "database_statement_counts": query_counts, "response_bytes": request_bytes,
                      "snapshot_cached_record_bytes": snapshot.size, "peak_process_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                      "writer": phases(writer_times), "otto_and_cargo_worker": phases(worker_times), "worker_errors": failures},
                     indent=2))
    assert not failures


if __name__ == "__main__":
    main()
