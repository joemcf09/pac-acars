"""Compare authoritative ULD allocation and concurrent dispatch on disposable databases."""
from argparse import ArgumentParser
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, nullcontext
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import random
import resource
import shutil
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Barrier
import time
from unittest.mock import patch

from benchmark_pac_opt import distribution
from pac_sqlite_trace import Recorder, actor


SIZES = (25, 100, 250, 640, 1_000)
EPOCH = datetime(2026, 12, 30, 12, tzinfo=timezone.utc).timestamp()
AIRCRAFT = "B77F"
ROUTE = "PAC7001"


def seed(con, origin, final):
    from tools.uld_packing_comparison import awb_item

    rng = random.Random(231)
    ids = []
    for index in range(max(SIZES)):
        weights = [rng.randrange(600, 1_800) for _ in range(1 + index % 3)]
        cube = round(sum(weights) * 0.45359237 / rng.randrange(185, 525), 3)
        shc = ("PIL",) if index % 13 == 0 else ("ECC", "RMD") if index % 17 == 0 else ("GEN",)
        item = awb_item(index, weights, cube, origin=origin, destination=final, shc=shc)
        sid = f"{index + 1:032x}"
        ids.append(sid)
        data = dict(item["data"], shipment_id=sid, deadline=EPOCH + 86400 * (2 + index % 3), order=True)
        if "RMD" in shc:
            for source in data["unit_details"]:
                source["dg_entry"] = {"un": "ID8000", "cls": "9", "imp": "RMD"}
        con.execute("""INSERT INTO cargo_shipments
            (id,awb,booking_key,source_awb,origin,destination,current_station,status,shipper,consignee,
             commodity,pieces,gross_weight_lbs,handling,security_status,data,created_at,updated_at)
            VALUES(?,?,?,?,?,?,?,?,'Test shipper','Test consignee','Controlled cargo',?,? ,?,'SPX',?,?,?)""",
            (sid, item["awb"], item["booking_key"], item["awb"], origin, final, origin,
             "HELD_AT_STATION" if index % 5 == 0 else "AT_STATION", item["pieces"],
             item["gross_weight_lbs"], json.dumps(shc), json.dumps(data), EPOCH, EPOCH))
    return ids


def measured(samples, name, call):
    started = time.perf_counter()
    with actor(name):
        result = call()
    samples[name].append((time.perf_counter() - started) * 1_000)
    return result


def resident_kib():
    status = Path("/proc/self/status")
    if status.exists():
        for line in status.read_text().splitlines():
            if line.startswith("VmRSS:"):
                return int(line.split()[1])
    return None


def preview(client, ids=None, *, fill=False):
    response = client.post("/api/plan/loadsheet", json={
        "mission_id": ROUTE, "aircraft": AIRCRAFT, "cargo_transfer_ids": ids, "fill_available": fill,
    })
    assert response.status_code == 200, (response.status_code, response.json)
    return response.json


def load_metrics(sheet):
    positions = sheet["positions"]
    totals = sheet["totals"]
    finals = {item["awb"]: item["destination"]["icao"] for item in sheet["shipments"]}
    return dict(awbs=len(finals), net_lbs=totals["weight_lbs"], gross_lbs=totals["loaded_payload_lbs"],
                positions=len(positions), lower_positions=sum(not p["pos"].startswith("M") for p in positions),
                tare_lbs=totals["uld_tare_lbs"], cube=sheet["usable_cube"],
                homogeneous=sum(len({finals[a["awb"]] for a in p["allocations"]}) == 1 for p in positions),
                intact=sum(p.get("warehouse_action") == "intact_transfer" for p in positions),
                rebuilt=sum(p.get("warehouse_action") == "rebuilt" for p in positions),
                weight_utilization=totals["loaded_payload_lbs"] / sheet["cargo_room_lbs"])


def airborne_checkpoints(app, booking):
    import analysis
    from flightgen import fly
    from tracker import FlightRecorder

    runways = analysis.runways(app.DATA)
    dep, arr = (booking["mission"][end]["icao"] for end in ("origin", "destination"))
    recorder = FlightRecorder(booking)
    checkpoints = []
    for sample in fly(dep, runways[dep][0][0], arr, runways[arr][0][0], cruise_ft=20_000):
        recorder.update(sample)
        if not sample.on_ground and sample.alt_ft > (len(checkpoints) + 1) * 2_000:
            checkpoints.append(json.loads(json.dumps(recorder.export())))
            if len(checkpoints) == 4:
                return checkpoints
    raise ValueError("The ACARS checkpoint fixture did not take off.")


def run(args, data):
    sys.path[:0] = [str(args.checkout), str(args.checkout / "tests")]
    os.environ.update(PAC_DATA_DIR=str(data), PAC_STAGING="1", PAC_PUBLIC="0", PAC_OTTO_EXECUTION="queued")
    shutil.copyfile(args.checkout / "data/runways.json", data / "runways.json")
    import app
    import auth
    import cargo_orders
    from otto_fixtures import dispatch_body, policy, stock, submit
    from test_otto_loadsheet import enable_unified_cargo
    from test_otto_queue import find, run_one
    from test_soc_operations import setup
    from test_staff_schedules import PASSWORD, json_ok

    staff, pilot, acars, _, narrow_frames = setup(app)
    enable_unified_cargo(staff)
    route = app.ROUTES[ROUTE]
    origin, final = (route[key]["icao"] for key in ("origin", "destination"))
    active = getattr(args, "active", 0)
    if active > max(SIZES):
        import pac_opt_fixture

        with patch.object(pac_opt_fixture, "EPOCH", EPOCH):
            pac_opt_fixture.seed(app, 0, active - max(SIZES))
    with closing(app.db()) as con, con:
        ids = seed(con, origin, final)
        inventory = con.execute("SELECT COUNT(*) FROM cargo_shipments WHERE status IN ('AT_STATION','HELD_AT_STATION')").fetchone()[0]
    humans = [pilot]
    for index in range(1, getattr(args, "humans", 1)):
        pid = f"PAC{400 + index:04d}"
        with closing(app.db()) as con, con:
            con.execute("INSERT INTO pilots(id,name,status,location) VALUES (?,?,'Active',?)", (pid, pid, origin))
        auth._set_password(pid, PASSWORD)
        client = app.app.test_client()
        json_ok(client.post("/api/auth/login", json=dict(pilot_id=pid, password=PASSWORD)))
        humans.append(client)
    frame = stock(app, 1, now=EPOCH, origin=origin, destination=final, aircraft=AIRCRAFT)[0]
    window_count = getattr(args, "windows", 2)
    nonce = policy(staff, True, max(2, window_count))
    requested = lambda items: {"mission_id": ROUTE, "aircraft": AIRCRAFT, "cargo_transfer_ids": items}
    acars_book = json_ok(acars.post("/api/booking", json={
        "mission_id": "PAC1022", "aircraft": "B733F", "airframe": narrow_frames[0], "cargo_transfer_ids": [],
    }))
    at = acars_book["requested_at"]
    json_ok(acars.post("/api/acars/app/start", json={"requested_at": at, "source": "X-Plane"}))
    checkpoints = airborne_checkpoints(app, acars_book)

    results = []
    cpu, elapsed = time.process_time(), time.perf_counter()
    request_cpu = defaultdict(list)

    def measure(samples, name, action):
        starting_cpu = time.thread_time()
        result = measured(samples, name, action)
        request_cpu[name].append((time.thread_time() - starting_cpu) * 1000)
        return result

    http_matrix = getattr(args, "http_matrix", False)
    single_trace = Recorder(event_limit=0)
    for count in (() if args.mixed_only else SIZES):
        with closing(app.db()) as con, con:
            con.execute("""UPDATE cargo_shipments SET current_station=CASE WHEN id<=? THEN origin ELSE 'ZZZZ' END
                WHERE id>=? AND id<=? AND reserved_booking_key IS NULL""", (ids[count-1], ids[0], ids[-1]))
        samples = defaultdict(list)
        request_cpu.clear()
        trace_context = patch.object(sqlite3, "connect", single_trace.connect) if http_matrix else nullcontext()
        with trace_context:
            for _ in range(args.repeats):
                if http_matrix:
                    measure(samples, "initial", lambda: preview(pilot, []))
                for selected in (ids[:4], ids[:5], ids[:6]):
                    measure(samples, "manual_increment", lambda: preview(pilot, selected))
                if http_matrix:
                    measure(samples, "deselection", lambda: preview(pilot, ids[:4]))
                    measure(samples, "fill", lambda: preview(pilot, ids[:4], fill=True))
                    for label, chosen in (("otto_manual", ids[:5]), ("otto_auto", None)):
                        measure(samples, label, lambda: json_ok(staff.post("/api/staff/otto/loadsheet",
                            json=dict(dispatch_body(ROUTE, frame), cargo_ids=chosen),
                            headers={"X-Otto-Confirmation": nonce})))
                    measure(samples, "booking", lambda: json_ok(pilot.post("/api/booking", json=requested(ids[:5]))))
                    json_ok(pilot.delete("/api/booking"))
                automatic = measure(samples, "automatic", lambda: preview(pilot))
        results.append(dict(inventory=count, timing={name: distribution(values) for name, values in samples.items()},
                            raw_ms=dict(samples), cpu_ms=dict(request_cpu), allocation=load_metrics(automatic)))

    mixed = defaultdict(list)
    request_cpu.clear()
    trace = Recorder()
    state = {"now": EPOCH}
    errors = Counter()
    windows = []
    window_results = []
    scenario = getattr(args, "scenario", "stock")
    pace = getattr(args, "pace_seconds", 0)

    def work(barrier, operation):
        barrier.wait(15)
        operation()

    with patch.object(sqlite3, "connect", trace.connect), patch.object(time, "time", lambda: state["now"]):
        for index in range(window_count):
            state["now"] += cargo_orders.TICK_S
            frame_id = frame[1]
            release = {}
            hold_until = time.monotonic() + getattr(args, "seconds_per_window", 0)

            def loads(client):
                n = 0
                while n < args.repeats or time.monotonic() < hold_until:
                    measure(mixed, "human_preview", lambda: preview(client, ids[:4 + n % 3]))
                    if scenario != "human" and n % 4 == 0:
                        measure(mixed, "human_auto", lambda: preview(client))
                    n += 1
                    if pace:
                        time.sleep(min(pace, max(0, hold_until - time.monotonic())))

            def live():
                n = 0
                while n < args.repeats * 2 or time.monotonic() < hold_until:
                    measure(mixed, "acars_live", lambda: json_ok(acars.post(
                        "/api/acars/app/live", json={"requested_at": at, "status": {"phase": "PREFLIGHT"}})))
                    measure(mixed, "live_position", lambda: json_ok(acars.get("/api/live")))
                    measure(mixed, "acars_checkpoint", lambda: json_ok(acars.post("/api/acars/app/checkpoint", json={
                        "requested_at": at, "source": "X-Plane", "record": checkpoints[n % len(checkpoints)],
                    })))
                    n += 1
                    if pace:
                        time.sleep(min(pace, max(0, hold_until - time.monotonic())))

            def auto_preview():
                for _ in range(args.repeats):
                    measure(mixed, "otto_auto", lambda: json_ok(staff.post("/api/staff/otto/loadsheet",
                        json=dict(dispatch_body(ROUTE, frame), cargo_ids=None), headers={"X-Otto-Confirmation": nonce})))

            def releases():
                departure = datetime.fromtimestamp(state["now"] + 1_200, timezone.utc).isoformat()
                review, *_ = measure(mixed, "otto_plan", lambda: submit(
                    staff, nonce, dict(dispatch_body(ROUTE, frame, departure=departure), cargo_ids=[frame_id]), commit=False))
                response = measure(mixed, "otto_queue", lambda: staff.post("/api/staff/otto/dispatch", json=review,
                                                                            headers={"X-Otto-Confirmation": nonce}))
                if response.status_code != 202:
                    errors[f"otto_http_{response.status_code}"] += 1
                    release.update(response.json or {})
                    return
                queued = time.monotonic()
                measure(mixed, "otto_commit", lambda: run_one(app, state["now"]))
                job = find(app, response.json["queue_id"])
                release.update({key: job[key] for key in ("state", "issue", "planning_ms", "commit_ms")})
                release["ack_to_completion_ms"] = (time.monotonic() - queued) * 1_000
                if job["state"] != "released":
                    errors[f"otto_{job['state']}"] += 1

            def booking():
                client = app.app.test_client()
                json_ok(client.post("/api/auth/login", json={"pilot_id": "PAC0001", "password": PASSWORD}))
                for _ in range(2):
                    measure(mixed, "human_booking", lambda: json_ok(client.post("/api/booking", json=requested([ids[7]]))))
                    measure(mixed, "human_release", lambda: json_ok(client.delete("/api/booking")))

            def stock_window():
                outcome = measure(mixed, "stock", lambda: app.stock_cargo_orders(background=True))
                windows.append(outcome if outcome is not None else {"error": "stocking did not complete"})

            tasks = [lambda client=client: loads(client) for client in humans]
            if scenario == "otto-auto":
                tasks.append(auto_preview)
            if scenario in ("queued", "acars", "stock"):
                tasks.extend((releases, booking))
            if scenario in ("acars", "stock"):
                tasks.append(live)
            if scenario == "stock":
                tasks.append(stock_window)
            barrier = Barrier(len(tasks))
            with ThreadPoolExecutor(len(tasks)) as pool:
                futures = [pool.submit(work, barrier, task) for task in tasks]
                for future in futures:
                    future.result()
            # A queued departure owns its aircraft and freight. The next
            # window uses another tail and another AWB.
            frame = stock(app, 1, now=state["now"], origin=origin, destination=final, aircraft=AIRCRAFT)[0]
            with closing(app.db()) as con:
                owner = con.execute("SELECT reserved_booking_key FROM cargo_shipments WHERE id=?", (frame_id,)).fetchone()[0]
                reserved = str(owner).startswith("OTTO:")
                if scenario in ("queued", "acars", "stock") and not reserved:
                    errors["missing_otto_reservation"] += 1
                window_results.append(dict(clock=state["now"], otto_reserved=reserved, release=release, rss_kib=resident_kib(),
                                           attempts={name: len(values) for name, values in mixed.items()}))
    wall = time.perf_counter() - elapsed
    return dict(revision=subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=args.checkout, text=True).strip(),
                inventory=inventory, samples=results, mixed={name: distribution(values) for name, values in mixed.items()},
                windows=windows, errors=errors, sqlite=trace.result()["operations"],
                raw_ms=dict(mixed), mixed_cpu_ms=dict(request_cpu), single_sqlite=single_trace.result()["operations"],
                window_results=window_results, wall_s=wall,
                peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                cpu_percent=round(100 * (time.process_time() - cpu) / wall, 2))


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--checkout", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--repeats", type=int, default=12)
    parser.add_argument("--mixed-only", action="store_true", help="Repeat the mixed workload at full fixture size.")
    args = parser.parse_args()
    args.checkout = args.checkout.resolve()
    if args.repeats < 1 or args.output.exists():
        parser.error("Choose a positive sample count and a fresh output path.")
    with (TemporaryDirectory(dir=args.output.parent, prefix="uld01b-benchmark-") as directory,
          patch.object(time, "time", return_value=EPOCH)):
        args.output.write_text(json.dumps(run(args, Path(directory)), indent=2) + "\n")
