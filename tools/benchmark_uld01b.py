"""Compare authoritative ULD allocation and concurrent dispatch on disposable databases."""
from argparse import ArgumentParser
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing, contextmanager, nullcontext
import cProfile
from datetime import datetime, timezone
from hashlib import sha256
from itertools import count as sequence
import json
import os
from pathlib import Path
import platform
import random
import resource
import shutil
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Barrier, Lock
import time
from unittest.mock import patch

from benchmark_pac_opt import distribution
from pac_sqlite_trace import Recorder, actor
from verify_uld_trials import profile_functions


SIZES = (25, 100, 250, 640, 1_000)
EPOCH = datetime(2026, 12, 30, 12, tzinfo=timezone.utc).timestamp()
AIRCRAFT = "B77F"
ROUTE = "PAC7001"


def seed(con, origin, final, *, offset=0):
    from tools.uld_packing_comparison import awb_item

    rng = random.Random(231)
    ids = []
    for index in range(max(SIZES)):
        weights = [rng.randrange(600, 1_800) for _ in range(1 + index % 3)]
        cube = round(sum(weights) * 0.45359237 / rng.randrange(185, 525), 3)
        shc = ("PIL",) if index % 13 == 0 else ("ECC", "RMD") if index % 17 == 0 else ("GEN",)
        item = awb_item(index + offset, weights, cube, origin=origin, destination=final, shc=shc)
        sid = f"{index + offset + 1:032x}"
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


def measured(samples, name, call, correlation=None, trace=None):
    started = time.perf_counter()
    with actor(name, correlation):
        error = None
        try:
            return call()
        except Exception as exc:
            error = type(exc).__name__
            raise
        finally:
            samples[name].append((time.perf_counter() - started) * 1_000)
            if trace is not None:
                trace.mark("request", started, error=error)


def resident_kib():
    status = Path("/proc/self/status")
    if status.exists():
        for line in status.read_text().splitlines():
            if line.startswith("VmRSS:"):
                return int(line.split()[1])
    return None


def file_size(path):
    try:
        return path.stat().st_size
    except FileNotFoundError:
        return 0


def stock_accounting(con):
    markets = [tuple(row) for row in con.execute("""SELECT period,origin,destination,target_lbs,allowance_lbs,
            generated_lbs,generated_awbs FROM cargo_daily_markets ORDER BY period,origin,destination""")]
    pending = con.execute("SELECT COUNT(*) FROM cargo_stock_batches").fetchone()[0]
    return dict(market_count=len(markets), market_digest=sha256(json.dumps(markets).encode()).hexdigest(),
                target_lbs=sum(row[3] for row in markets), allowance_lbs=sum(row[4] for row in markets),
                generated_lbs=sum(row[5] for row in markets), generated_awbs=sum(row[6] for row in markets),
                pending_batches=pending)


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
            checkpoints.append(json.loads(json.dumps([recorder.status(), recorder.export()])))
            if len(checkpoints) == 4:
                return checkpoints
    raise ValueError("The ACARS checkpoint fixture did not take off.")


@contextmanager
def worker_process(checkout, program, *arguments, ready_path, read_results=False):
    process = subprocess.Popen([sys.executable, "-c", program, *map(str, arguments)], cwd=checkout,
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE if read_results else None,
                               text=read_results)
    try:
        deadline = time.monotonic() + 30
        while not ready_path.exists():
            if process.poll() is not None or time.monotonic() >= deadline:
                raise RuntimeError("Isolated benchmark worker did not finish startup.")
            time.sleep(.05)
        yield process
    finally:
        process.stdin.close()
        timed_out = False
        try:
            code = process.wait(timeout=20)
        except subprocess.TimeoutExpired:
            timed_out = True
            process.kill()
            code = process.wait()
        finally:
            if process.stdout is not None:
                process.stdout.close()
        # Preserve the observed workload even if the isolated worker does not
        # drain at teardown. The caller records this as a failed worker check.
        process.benchmark_exit = {"code": code, "timed_out": timed_out}


def release_worker(checkout, clock_file, report_file, detailed=False):
    child = """
from contextlib import ExitStack, redirect_stdout
from functools import wraps
import json
import os
from pathlib import Path
import resource
import sqlite3
import sys
from threading import Event, Thread
import time
from unittest.mock import patch

clock_file, report_file, tools_dir = map(Path, sys.argv[1:4])
sys.path.append(str(tools_dir))
from pac_sqlite_trace import Recorder, actor
import app
import otto_worker
app.db().close()

def clock():
    at, started = map(float, clock_file.read_text().split())
    return at + time.monotonic() - started

def stop_on_eof():
    sys.stdin.buffer.read(1)
    stop.set()

if hasattr(os, 'nice'):
    os.nice(7)
detailed = sys.argv[4] == "1"
trace = Recorder(event_limit=1500 if detailed else 0, transaction_limit=500 if detailed else 0)
stop = Event()
Thread(target=stop_on_eof, daemon=True).start()

process = otto_worker.process
def observe(con, row, *args, **kwargs):
    started = time.monotonic()
    cpu = time.thread_time()
    with actor("otto_worker", row["id"]):
        try:
            return process(con, row, *args, **kwargs)
        finally:
            trace.mark("worker_attempt", started, attempt=row["attempts"] + 1,
                       cpu_ms=(time.thread_time() - cpu) * 1000)

def phase(name, operation):
    @wraps(operation)
    def call(*args, **kwargs):
        started = time.monotonic()
        cpu = time.thread_time()
        error = None
        try:
            return operation(*args, **kwargs)
        except Exception as exc:
            error = getattr(exc, 'sqlite_errorname', type(exc).__name__)
            raise
        finally:
            trace.mark(name, started, error=error, cpu_ms=(time.thread_time() - cpu) * 1000)
    return call

with ExitStack() as stack:
    stack.enter_context(redirect_stdout(sys.stderr))
    stack.enter_context(patch.object(sqlite3, 'connect', trace.connect))
    stack.enter_context(patch.object(time, 'time', clock))
    if detailed:
        stack.enter_context(patch.object(otto_worker, 'process', observe))
        for name in ('prepare', 'authoritative', 'record_failure'):
            stack.enter_context(patch.object(otto_worker, name, phase('worker_' + name, getattr(otto_worker, name))))
        stack.enter_context(patch.object(otto_worker.ObservedReads, 'current',
                                        phase('worker_revalidation', otto_worker.ObservedReads.current)))
    Path(sys.argv[5]).touch()
    otto_worker.serve(app, stop, clock=clock)
report_file.write_text(json.dumps(dict(sqlite=trace.result()['operations'], cpu_s=time.process_time(),
                                      transaction_profile=trace.result() if detailed else None,
                                      peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)))
"""
    ready = report_file.with_suffix(".ready")
    return worker_process(checkout, child, clock_file, report_file, Path(__file__).resolve().parent,
                          int(detailed), ready, ready_path=ready)


def dedicated_stock_worker(checkout, report_file, detailed=False):
    child = """
from contextlib import redirect_stdout
import json
import os
from pathlib import Path
import resource
import sqlite3
import sys
from threading import Event
import time
from unittest.mock import patch

report, tools_dir = map(Path, sys.argv[1:3])
sys.path.append(str(tools_dir))
from pac_sqlite_trace import Recorder, actor
if hasattr(os, 'nice'):
    os.nice(5)
with redirect_stdout(sys.stderr):
    import app
    import cargo_worker
    app.db().close()

detailed = sys.argv[3] == '1'
trace = Recorder(transaction_limit=500 if detailed else 0)
with patch.object(sqlite3, 'connect', trace.connect), actor('stock'):
    Path(sys.argv[4]).touch()
    cargo_worker.serve(app, Event(), clocked=True)
report.write_text(json.dumps(dict(sqlite=trace.result()['operations'], cpu_s=time.process_time(),
                                  transaction_profile=trace.result() if detailed else None,
                                  peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)))
"""
    ready = report_file.with_suffix(".ready")
    return worker_process(checkout, child, report_file, Path(__file__).resolve().parent,
                          int(detailed), ready, ready_path=ready, read_results=True)


def run(args, data):
    sys.path[:0] = [str(args.checkout), str(args.checkout / "tests")]
    os.environ.update(PAC_DATA_DIR=str(data), PAC_STAGING="1", PAC_PUBLIC="0", PAC_OTTO_EXECUTION="queued")
    use_stock_process = getattr(args, "stock_worker_process", False)
    if use_stock_process:
        os.environ["PAC_CARGO_WORKER"] = "dedicated"
    if getattr(args, "planned_stock", False):
        os.environ["PAC_CARGO_ADMISSION"] = "planned"
    shutil.copyfile(args.checkout / "data/runways.json", data / "runways.json")
    import app
    import auth
    import cargo_orders
    import cargo_admission
    import cargo_worker
    import otto_queue
    from otto_fixtures import dispatch_body, policy, stock, submit
    from test_otto_loadsheet import enable_unified_cargo
    from test_otto_queue import find, run_one
    from test_soc_operations import setup
    from test_staff_schedules import PASSWORD, json_ok

    if Path(app.__file__).resolve().parent != args.checkout.resolve():
        raise RuntimeError("The benchmark imported an application outside its selected checkout.")

    with closing(app.db()) as con:
        journal = getattr(args, "journal", None) or ("wal" if getattr(args, "wal", False) else None)
        journal_mode = con.execute("PRAGMA journal_mode=" + journal if journal else "PRAGMA journal_mode").fetchone()[0]
        if journal and journal_mode != journal:
            raise ValueError(f"The disposable database did not switch to {journal}.")
        database_profile = {name: con.execute(f"PRAGMA {name}").fetchone()[0]
                            for name in ("journal_mode", "synchronous", "busy_timeout", "wal_autocheckpoint", "page_size")}
    staff, pilot, acars, _, narrow_frames = setup(app)
    enable_unified_cargo(staff)
    if getattr(args, "planned_stock", False):
        features = json_ok(staff.get("/api/staff/features"))
        flag = next(item for item in features["features"] if item["id"] == "simplified_daily_cargo")
        json_ok(staff.post("/api/staff/features", headers={"X-Staff-Feature-Confirmation": features["confirmation"]},
                           json=dict(id=flag["id"], revision=flag["revision"], enabled=True, confirmed=True,
                                     reason="Isolated planned stock benchmark")))
        if not cargo_admission.enabled(app.settings()):
            raise RuntimeError("The isolated fixture did not enable planned stock admission.")
    route = app.ROUTES[ROUTE]
    origin, final = (route[key]["icao"] for key in ("origin", "destination"))
    queue_automatic = getattr(args, "queue_automatic", False)
    otto_route = "PAC7002" if queue_automatic else ROUTE
    otto_origin = app.ROUTES[otto_route]["origin"]["icao"]
    active = getattr(args, "active", 0)
    terminal = getattr(args, "terminal_awbs", 0)
    if active > max(SIZES) or terminal:
        import pac_opt_fixture

        with patch.object(pac_opt_fixture, "EPOCH", EPOCH):
            pac_opt_fixture.seed(app, terminal, max(0, active - max(SIZES)))
    with closing(app.db()) as con, con:
        ids = seed(con, origin, final)
        if queue_automatic:
            seed(con, otto_origin, final, offset=10_000)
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
    queue_frame = stock(app, 1, now=EPOCH, origin=otto_origin, destination=final, aircraft=AIRCRAFT)[0] if queue_automatic else frame
    booking_route = "PAC7003" if queue_automatic else "PAC7002"
    booking_origin = app.ROUTES[booking_route]["origin"]["icao"]
    booking_frame = stock(app, 1, now=EPOCH, origin=booking_origin, destination=final, aircraft=AIRCRAFT)[0]
    window_count = getattr(args, "windows", 2)
    interline = None
    if getattr(args, "bridge_probe", False):
        from uld01c_interline_probe import InterlineProbe

        interline = InterlineProbe(app, stock(app, window_count, now=EPOCH, origin="PANC", destination="PAMC"),
                                    EPOCH)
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
    packing_calls = defaultdict(list)
    builds = 0
    build_dispatch = app.build_dispatch_with_transfers
    count_packing = getattr(args, "http_matrix", False)
    manual_only = getattr(args, "manual_http", False)
    profilers = defaultdict(cProfile.Profile) if getattr(args, "profile_http", False) else None
    detailed = getattr(args, "transaction_profile", False)
    correlation_ids = sequence(1)
    active_trace = None

    def count_build(*args, **kwargs):
        nonlocal builds
        builds += 1
        return build_dispatch(*args, **kwargs)

    def measure(samples, name, action):
        starting_cpu = time.thread_time()
        starting_builds = builds
        correlation = next(correlation_ids) if detailed else None
        try:
            if profilers is not None:
                return profilers[name].runcall(measured, samples, name, action, correlation, active_trace)
            return measured(samples, name, action, correlation, active_trace)
        finally:
            request_cpu[name].append((time.thread_time() - starting_cpu) * 1000)
            if count_packing:
                packing_calls[name].append(builds - starting_builds)

    for count in (() if args.mixed_only else SIZES):
        with closing(app.db()) as con, con:
            con.execute("""UPDATE cargo_shipments SET current_station=CASE WHEN id<=? THEN origin ELSE 'ZZZZ' END
                WHERE id>=? AND id<=? AND reserved_booking_key IS NULL""", (ids[count-1], ids[0], ids[-1]))
        samples = defaultdict(list)
        request_cpu.clear()
        packing_calls.clear()
        if profilers is not None:
            profilers.clear()
        single_trace = Recorder(event_limit=0)
        trace_context = patch.object(sqlite3, "connect", single_trace.connect) if count_packing else nullcontext()
        build_context = patch.object(app, "build_dispatch_with_transfers", count_build) if count_packing else nullcontext()
        repeats = getattr(args, "stress_repeats", args.repeats) if count >= 1000 else args.repeats
        with trace_context, build_context:
            for _ in range(repeats):
                if count_packing:
                    measure(samples, "initial", lambda: preview(pilot, []))
                for selected in (ids[:4], ids[:5], ids[:6]):
                    sheet = measure(samples, "manual_increment", lambda: preview(pilot, selected))
                if count_packing:
                    measure(samples, "deselection", lambda: preview(pilot, ids[:4]))
                    otto_cases = [("otto_manual", ids[:5])]
                    if not manual_only:
                        measure(samples, "fill", lambda: preview(pilot, ids[:4], fill=True))
                        otto_cases.append(("otto_auto", None))
                    for label, chosen in otto_cases:
                        measure(samples, label, lambda: json_ok(staff.post("/api/staff/otto/loadsheet",
                            json=dict(dispatch_body(ROUTE, frame), cargo_ids=chosen),
                            headers={"X-Otto-Confirmation": nonce})))
                    measure(samples, "booking", lambda: json_ok(pilot.post("/api/booking", json=requested(ids[:5]))))
                    json_ok(pilot.delete("/api/booking"))
                if not manual_only:
                    sheet = measure(samples, "automatic", lambda: preview(pilot))
        results.append(dict(inventory=count, timing={name: distribution(values) for name, values in samples.items()},
                            raw_ms=dict(samples), cpu_ms=dict(request_cpu), packing_calls=dict(packing_calls),
                            sqlite=single_trace.result()["operations"], rss_kib=resident_kib(), allocation=load_metrics(sheet),
                            profiles={name: profile_functions(p) for name, p in (profilers or {}).items()}))
        print(f"Completed {AIRCRAFT} HTTP probes for {count:,} candidates", file=sys.stderr, flush=True)

    count_packing = False
    mixed = defaultdict(list)
    request_cpu.clear()
    trace = Recorder(transaction_limit=1500 if detailed else 0)
    active_trace = trace if detailed else None
    state = {"now": EPOCH}
    errors = Counter()
    request_errors = []
    request_error_lock = Lock()
    windows = []
    window_results = []
    stock_profiles = []
    scenario = getattr(args, "scenario", "stock")
    pace = getattr(args, "pace_seconds", 0)
    continue_http_errors = getattr(args, "continue_http_errors", False)
    positions_seen = set()
    use_process = getattr(args, "otto_worker_process", False)
    clock_file, worker_report = data / "benchmark-clock", data / "benchmark-otto.json"
    stock_worker_report = data / "benchmark-stock.json"
    booking_to_release = None

    def set_clock(at):
        temporary = clock_file.with_suffix(".new")
        temporary.write_text(f"{at} {time.monotonic()}")
        temporary.replace(clock_file)

    def work(barrier, operation):
        barrier.wait(15)
        operation()

    def record_request_error(error):
        with request_error_lock:
            errors["request_assertion"] += 1
            request_errors.append(str(error))

    def recurring_http(name, call):
        try:
            return measure(mixed, name, call)
        except AssertionError as error:
            if not continue_http_errors:
                raise
            record_request_error(error)
            return None

    with ExitStack() as stack:
        worker = None
        stock_process = None
        if use_stock_process:
            stock_process = stack.enter_context(dedicated_stock_worker(args.checkout, stock_worker_report, detailed))
        if use_process:
            set_clock(state["now"])
            worker = stack.enter_context(release_worker(args.checkout, clock_file, worker_report, detailed=detailed))
        if interline:
            stack.enter_context(patch.object(app.bridge, "_call", interline.relay))
        stack.enter_context(patch.object(sqlite3, "connect", trace.connect))
        stack.enter_context(patch.object(time, "time", lambda: state["now"]))
        for index in range(0 if getattr(args, "single_only", False) else window_count):
            state["now"] += cargo_orders.TICK_S
            if worker is not None:
                set_clock(state["now"])
            release = {}
            stock_recovery_attempts = []
            if interline:
                interline.start(index)
            hold_until = time.monotonic() + getattr(args, "seconds_per_window", 0)

            def loads(client):
                n = 0
                while n < args.repeats or time.monotonic() < hold_until:
                    recurring_http("human_preview", lambda: preview(client, ids[:4 + n % 3]))
                    if scenario != "human" and n % 4 == 0:
                        recurring_http("human_auto", lambda: preview(client))
                    n += 1
                    if pace:
                        time.sleep(min(pace, max(0, hold_until - time.monotonic())))

            def live():
                n = 0
                while n < args.repeats * 2 or time.monotonic() < hold_until:
                    telemetry, checkpoint = checkpoints[min(index * args.repeats * 2 + n, len(checkpoints) - 1)]
                    recurring_http("acars_live", lambda: json_ok(acars.post(
                        "/api/acars/app/live", json={"requested_at": at, "status": telemetry, "communications": []})))
                    visible = recurring_http("live_position", lambda: json_ok(acars.get("/api/live")))
                    expected = telemetry["live"]
                    if visible is not None:
                        if any(flight["flight"] == acars_book["flight_number"] and
                               abs(flight["lat"] - expected["lat"]) < .0001 and
                               abs(flight["lon"] - expected["lon"]) < .0001 for flight in visible["flights"]):
                            positions_seen.add((expected["lat"], expected["lon"]))
                        else:
                            errors["missing_live_position"] += 1
                    recurring_http("acars_checkpoint", lambda: json_ok(acars.post("/api/acars/app/checkpoint", json={
                        "requested_at": at, "source": "X-Plane", "record": checkpoint,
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
                body = dispatch_body(otto_route, queue_frame, departure=departure)
                if queue_automatic:
                    body["cargo_ids"] = None
                if getattr(args, "operational_mix", False):
                    measure(mixed, "otto_opportunities", lambda: json_ok(staff.get(
                        f"/api/staff/otto/schedules?dep={origin}&ready=1&opportunities=1")))
                    measure(mixed, "otto_auto", lambda: json_ok(staff.post(
                        "/api/staff/otto/loadsheet", json=dict(body, cargo_ids=None),
                        headers={"X-Otto-Confirmation": nonce})))
                review, reviewed = measure(mixed, "otto_plan", lambda: submit(staff, nonce, body, commit=False))
                submitted = time.monotonic()
                for attempt in range(otto_queue.MAX_ATTEMPTS):
                    response = measure(mixed, "otto_queue", lambda: staff.post(
                        "/api/staff/otto/dispatch", json=review, headers={"X-Otto-Confirmation": nonce}))
                    if response.status_code != 503:
                        break
                    release["admission_busy"] = attempt + 1
                    time.sleep(otto_queue.POLL_SECONDS)
                release["submission_to_ack_ms"] = (time.monotonic() - submitted) * 1_000
                if response.status_code != 202:
                    errors[f"otto_http_{response.status_code}"] += 1
                    release.update(response.json or {})
                    return
                queued = time.monotonic()
                queue_id = response.json["queue_id"]
                if detailed:
                    release["queue_correlation"] = queue_id
                while True:
                    job = find(app, queue_id)
                    if job["state"] in ("released", "failed", "cancelled"):
                        break
                    if worker is not None:
                        if worker.poll() is not None or time.monotonic() - queued > 240:
                            raise AssertionError("The benchmark did not observe an Otto worker completion within four minutes.")
                        time.sleep(.2)
                        continue
                    worker_now = state["now"] + (time.monotonic() - queued)
                    if job["available_at"] > worker_now:
                        time.sleep(job["available_at"] - worker_now)
                    measure(mixed, "otto_commit", lambda: run_one(app, state["now"] + time.monotonic() - queued))
                release.update({key: job[key] for key in ("state", "issue", "planning_ms", "commit_ms")})
                release["expected_awbs"] = sorted(item["awb"] for item in reviewed["shipments"])
                if queue_automatic and len(release["expected_awbs"]) < 2:
                    errors["unexercised_otto_auto_fixture"] += 1
                release["flight_id"] = job["result"]
                release["retries"] = job["attempts"]
                release["ack_to_completion_ms"] = (time.monotonic() - queued) * 1_000
                if job["state"] != "released":
                    errors[f"otto_{job['state']}"] += 1

            def booking():
                nonlocal booking_to_release
                client = app.app.test_client()
                json_ok(client.post("/api/auth/login", json={"pilot_id": "PAC0001", "password": PASSWORD}))
                body = dict(mission_id=booking_route, aircraft=AIRCRAFT, airframe=booking_frame[0],
                            cargo_transfer_ids=[booking_frame[1]])
                for _ in range(2):
                    if continue_http_errors and booking_to_release is not None:
                        cleared = recurring_http("human_release_retry", lambda: json_ok(client.delete(
                            "/api/booking", json={"requested_at": booking_to_release})))
                        if cleared is None:
                            continue
                        booking_to_release = None
                    booked = recurring_http("human_booking", lambda: json_ok(client.post("/api/booking", json=body)))
                    if booked is not None:
                        booking_to_release = booked["requested_at"]
                        release_body = {"requested_at": booking_to_release} if continue_http_errors else None
                        cleared = recurring_http("human_release", lambda: json_ok(client.delete(
                            "/api/booking", json=release_body)))
                        if cleared is not None:
                            booking_to_release = None

            def stock_window():
                engine = cProfile.Profile() if getattr(args, "profile_stock", False) else None

                def stock(at):
                    if stock_process is not None:
                        stock_process.stdin.write(f"{at}\n")
                        stock_process.stdin.flush()
                        return json.loads(stock_process.stdout.readline())
                    if engine is None:
                        return app.stock_cargo_orders(background=True)
                    return engine.runcall(app.stock_cargo_orders, background=True)

                started = time.monotonic()
                outcome = measure(mixed, "stock", lambda: stock(state["now"]))
                recovery_budget = getattr(args, "stock_recovery_seconds", 0)
                retry_interval = cargo_worker.POLL_SECONDS if stock_process is not None else app.schedules.MAINTENANCE_RETRY_S
                attempt_at = time.monotonic() + retry_interval
                while outcome is None and attempt_at <= started + recovery_budget:
                    time.sleep(max(0, attempt_at - time.monotonic()))
                    offset = time.monotonic() - started
                    outcome = measure(mixed, "stock_recovery", lambda: stock(state["now"] + offset))
                    stock_recovery_attempts.append(dict(offset_s=offset, completed=outcome is not None))
                    attempt_at = time.monotonic() + retry_interval
                if outcome is None:
                    errors["incomplete_stock_window"] += 1
                    outcome = {"error": "stocking did not complete"}
                windows.append(outcome)
                if engine is not None:
                    stock_profiles.append(profile_functions(engine))

            tasks = [] if scenario == "stock-only" else [lambda client=client: loads(client) for client in humans]
            if scenario == "otto-auto":
                tasks.append(auto_preview)
            if scenario in ("queued", "acars", "stock"):
                tasks.extend((releases, booking))
            if scenario in ("acars", "stock"):
                tasks.append(live)
            if scenario in ("stock", "stock-only", "stock-human"):
                tasks.append(stock_window)
            bridge_finished = False
            if interline:
                def bridge_work():
                    nonlocal bridge_finished
                    measure(mixed, "bridge_intake", interline.intake)
                    measure(mixed, "bridge_handoff", interline.handoff)
                    # Repeating the same peer messages must be harmless.
                    assert measure(mixed, "bridge_intake_retry", interline.intake) == 0
                    assert measure(mixed, "bridge_handoff_retry", interline.handoff) == 0
                    bridge_finished = True

                tasks.append(bridge_work)
            barrier = Barrier(len(tasks))
            with ThreadPoolExecutor(len(tasks)) as pool:
                futures = [pool.submit(work, barrier, task) for task in tasks]
                for future in futures:
                    try:
                        future.result()
                    except (AssertionError, sqlite3.Error) as error:
                        record_request_error(error)
            if interline and not bridge_finished:
                try:
                    measure(mixed, "bridge_recovery", bridge_work)
                except (AssertionError, sqlite3.Error) as error:
                    record_request_error(error)
            # A queued departure owns its aircraft and freight. The next
            # window uses another tail and another AWB.
            queue_frame = stock(app, 1, now=state["now"], origin=otto_origin, destination=final, aircraft=AIRCRAFT)[0]
            with closing(app.db()) as con:
                expected = release.pop("expected_awbs", [])
                flight_id = release.pop("flight_id", None)
                owned = [] if not flight_id else [row[0] for row in con.execute(
                    "SELECT awb FROM cargo_shipments WHERE reserved_booking_key=? ORDER BY awb", (f"OTTO:{flight_id}",))]
                reserved = release.get("state") == "released" and owned == expected
                if scenario in ("queued", "acars", "stock") and not reserved:
                    errors["missing_otto_reservation"] += 1
                window_results.append(dict(clock=state["now"], otto_reserved=reserved, release=release, rss_kib=resident_kib(),
                                           reviewed_awbs=len(expected), reserved_awbs=len(owned),
                                           wal_bytes=file_size(Path(str(app.DB_PATH) + "-wal")),
                                           stock_recovery_attempts=stock_recovery_attempts,
                                           attempts={name: len(values) for name, values in mixed.items()}))
                print(f"Benchmark window {index + 1}/{window_count}: "
                      f"Otto {release.get('state', 'no release')}, {len(owned)}/{len(expected)} reviewed AWBs reserved",
                      file=sys.stderr, flush=True)
    wall = time.perf_counter() - elapsed
    worker_exits = {}
    for name, process in (("otto", worker), ("stock", stock_process)):
        if process is not None:
            worker_exits[name] = process.benchmark_exit
            if process.benchmark_exit["code"]:
                errors[f"{name}_worker_exit"] += 1
    with closing(app.db()) as con:
        remaining = con.execute("SELECT COUNT(*) FROM cargo_shipments").fetchone()[0]
        duplicates = con.execute("SELECT COUNT(*)-COUNT(DISTINCT awb) FROM cargo_shipments").fetchone()[0]
        original_route_awbs = 0
        for start in range(0, len(ids), 500):
            batch = ids[start:start + 500]
            parameters = ",".join("?" for _ in batch)
            original_route_awbs += con.execute(
                f"SELECT COUNT(*) FROM cargo_shipments WHERE id IN ({parameters})", batch).fetchone()[0]
        pending = con.execute("SELECT COUNT(*) FROM otto_dispatch_queue WHERE state NOT IN ('released','failed','cancelled')").fetchone()[0]
        if duplicates or original_route_awbs != len(ids) or pending:
            errors.update({key: count for key, count in {"duplicate_awbs": duplicates,
                          "missing_fixture_awbs": len(ids) - original_route_awbs, "unresolved_queue": pending}.items() if count})
        integrity = dict(inventory_final=remaining, original_route_awbs=original_route_awbs,
                         duplicate_awbs=duplicates, unresolved_queue=pending)
        if continue_http_errors:
            booking_left = con.execute("SELECT COUNT(*) FROM bookings WHERE pilot_id='PAC0001'").fetchone()[0]
            integrity["outstanding_test_bookings"] = booking_left
            if booking_left:
                errors["outstanding_test_bookings"] += booking_left
        if getattr(args, "planned_stock", False):
            integrity["stock_accounting"] = stock_accounting(con)
        if interline:
            result = integrity["bridge"] = interline.terminal(con)
            if result["received"] != window_count or result["published"] != window_count:
                errors["incomplete_bridge_work"] += 1
    return dict(revision=subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=args.checkout, text=True).strip(),
                environment=dict(python=platform.python_version(), sqlite=sqlite3.sqlite_version,
                                 linux=platform.release(), affinity=sorted(os.sched_getaffinity(0))
                                 if hasattr(os, "sched_getaffinity") else None),
                inventory=inventory, terminal_awbs=terminal, journal=journal_mode,
                database_profile=database_profile, planned_stock=cargo_admission.enabled(app.settings()),
                transaction_profile=trace.result() if detailed else None, stock_profiles=stock_profiles,
                samples=results, mixed={name: distribution(values) for name, values in mixed.items()},
                windows=windows, errors=errors, request_errors=request_errors, sqlite=trace.result()["operations"],
                raw_ms=dict(mixed), raw_mixed_ms=dict(mixed), humans=args.humans, mixed_cpu_ms=dict(request_cpu), acars_positions_seen=len(positions_seen),
                window_results=window_results, integrity=integrity, wall_s=wall,
                worker_exits=worker_exits,
                otto_worker=json.loads(worker_report.read_text()) if worker_report.exists() else None,
                stock_worker=json.loads(stock_worker_report.read_text()) if stock_worker_report.exists() else None,
                peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                cpu_percent=round(100 * (time.process_time() - cpu) / wall, 2))


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--checkout", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--repeats", type=int, default=12)
    parser.add_argument("--mixed-only", action="store_true", help="Repeat the mixed workload at full fixture size.")
    parser.add_argument("--humans", type=int, default=1, choices=(1, 5, 10, 20), help="Concurrent authenticated planning users.")
    parser.add_argument("--operational-mix", action="store_true", help="Include Human and Otto automatic allocation and Otto opportunity reads.")
    parser.add_argument("--wal", action="store_true", help="Use WAL on the isolated benchmark logbook.")
    args = parser.parse_args()
    args.checkout = args.checkout.resolve()
    if args.repeats < 1 or args.output.exists():
        parser.error("Choose a positive sample count and a fresh output path.")
    with (TemporaryDirectory(dir=args.output.parent, prefix="uld01b-benchmark-") as directory,
          patch.object(time, "time", return_value=EPOCH)):
        args.output.write_text(json.dumps(run(args, Path(directory)), indent=2) + "\n")
