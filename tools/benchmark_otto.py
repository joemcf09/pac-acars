"""Run isolated Otto endpoint and shared-worker measurements using synthetic cargo."""

from collections import Counter
from contextlib import closing
from pathlib import Path
import json
import os
import shutil
from statistics import median
import sys
import tempfile
import time
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]


def sample(call, repeats=12):
    measurements = []
    for n in range(repeats + 1):
        started = time.perf_counter()
        result = call()
        if hasattr(result, "status_code"):
            assert result.status_code == 200, result.get_json()
        if n:
            measurements.append(round((time.perf_counter() - started) * 1000, 3))
    return median(measurements)


def run(with_ofp=False, tariff=False):
    import app
    import otto
    from otto_fixtures import dispatch_body, policy, simbrief_document, stock, submit

    client = app.app.test_client()
    assert client.post("/api/auth/setup", json={"password": "Synthetic-Otto-Benchmark-23"}).status_code == 200
    assert client.post("/api/settings", json={"cargo_orders_enabled": False, "volumetric_loading": tariff}).status_code == 200
    now = int(time.time())
    frames = stock(app, 21, now=now)
    path = "/api/staff/otto"
    routes = {"bootstrap": "/api/bootstrap", "staff_otto": path, "acars_reporting": "/api/acars/app/hello",
              "communications": "/api/staff/hoppie", "live_map": "/api/live"}

    def endpoints():
        values = {key: sample(lambda: client.get(value)) for key, value in routes.items()}
        values["human_loadsheet"] = sample(lambda: client.post(
            "/api/plan/loadsheet", json={"mission_id": "PAC7001", "aircraft": "B77F"}))
        return values
    assert otto.advance(app.db, app.app.logger) == (0, 0)
    before = endpoints()
    idle = sample(lambda: otto.advance(app.db, app.app.logger))
    confirmation = policy(client, True, 20)
    test_out = now + 900
    departure = datetime.fromtimestamp(test_out, timezone.utc).isoformat()
    previews = dispatch_body("PAC7001", frames[-1], departure=departure)
    request = lambda: client.post(path + "/dispatch", json=dict(previews, action="preview"),
                                  headers={"X-Otto-Confirmation": confirmation})
    preview_before = sample(request)
    schedule_lookup = sample(lambda: client.get(path + "/schedules?ready=1&freight=1"))
    # The synthetic navlog crosses the Date Line and has 39 interior fixes.
    route = [(22.31,113.91),(33,142),(42.5,164),(48,179),(54,195),(61.17,210)]
    points = [[a+(c-a)*i/8, (b+(d-b)*i/8+180)%360-180]
              for (a,b),(c,d) in zip(route,route[1:]) for i in range(8)][1:]
    ids = []
    for frame in frames[:20]:
        body = dispatch_body("PAC7001", frame, departure=departure)
        if with_ofp:
            raw = simbrief_document(app, "PAC7001", frame[0], "B77F", 4000, now, test_out, points)
            imported = client.post(path+"/plan", json=dict(body, action="import", raw=json.dumps(raw)),
                                   headers={"X-Otto-Confirmation": confirmation})
            assert imported.status_code == 200, imported.get_json()
            body.update(planning_method="simbrief", plan_token=imported.json["plan_token"])
        ids.append(submit(client, confirmation, body)[0])
    active = endpoints()
    preview_after = sample(request)
    writes = Counter()

    def traced():
        con = app.db()

        def trace(sql):
            parts = sql.strip().split()
            if parts and parts[0].upper() in ("UPDATE", "INSERT", "DELETE"):
                writes[parts[0].upper()] += 1
        con.set_trace_callback(trace)
        return con

    started = time.perf_counter()
    launched = otto.advance(traced, app.app.logger, lambda: test_out)
    assert launched == (20, 0), launched
    departure_ms = (time.perf_counter() - started) * 1000
    map_response = client.get("/api/live")
    assert len(map_response.get_json()["automated"]) == 20
    map_ms = sample(lambda: client.get("/api/live"))
    path_metrics = {}
    if with_ofp:
        plan_path = "/api/live?otto_plans=" + ",".join(ids)
        geometry = client.get(plan_path)
        assert all(len(plan["points"]) == 41 for plan in geometry.json.values()) and len(geometry.json) == 20
        path_metrics = {"20_route_geometry_bytes":len(geometry.data),
                        "median_20_route_geometry_ms":sample(lambda:client.get(plan_path))}
    started = time.perf_counter()
    results = [otto.advance(traced, app.app.logger, lambda: test_out + 86400) for _ in range(3)]
    duration = (time.perf_counter() - started) * 1000
    assert sum(count for count, _ in results) == 40 and sum(failed for _, failed in results) == 0, results
    with closing(app.db()) as con:
        assert con.execute("SELECT COUNT(*) FROM otto_flights WHERE status='Completed'").fetchone()[0] == 20
        if tariff:
            assert con.execute("SELECT COUNT(*) FROM cargo_commercial_effects").fetchone()[0] == 20
    print(json.dumps({"median_http_ms": {"disabled": before, "20_committed": active},
                      "median_cargo_review_ms": {"no_releases": preview_before, "20_committed": preview_after},
                      "median_idle_worker_ms": idle, "catch_up_ms": round(duration + departure_ms, 2),
                      "median_20_enroute_map_ms": map_ms, "20_enroute_map_bytes": len(map_response.data),
                      "median_filtered_schedule_ms": schedule_lookup, **path_metrics,
                      "worker_statement_trace_including_triggers": dict(writes),
                      "successful_transitions": launched[0] + sum(count for count, _ in results)}, indent=2))


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="pac-otto-benchmark-") as directory:
        os.environ["PAC_DATA_DIR"] = directory
        shutil.copyfile(ROOT / "data/runways.json", Path(directory) / "runways.json")
        run("--ofp" in sys.argv[1:], "--tariff" in sys.argv[1:])
