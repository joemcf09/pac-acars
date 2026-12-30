"""Measure human and Otto planning against a synthetic active-AWB inventory."""
from argparse import ArgumentParser
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, ExitStack, nullcontext
from datetime import datetime, timezone
import json
from math import ceil
import os
from pathlib import Path
import resource
import sqlite3
from statistics import median
import sys
from tempfile import TemporaryDirectory
import time
import threading
from unittest.mock import patch

from replay_dc06_ablation import ARMS, conditions

ROOT = Path(__file__).resolve().parents[1]


def metrics(samples):
    def sample(values):
        ordered = sorted(values)
        summary = {"median": round(median(ordered), 2), "p95": round(ordered[ceil(.95 * len(ordered)) - 1], 2)}
        if len(ordered) >= 100:
            summary["p99"] = round(ordered[ceil(.99 * len(ordered)) - 1], 2)
        return summary

    return {key: sample([row[key] for row in samples]) for key in samples[0]}


def warehouse(app, count, aircraft, fixed_load):
    now = time.time()
    route = app.ROUTES["PAC1094"]
    airports = sorted({r["origin"]["icao"] for r in app.ROUTES.values()} - {"KCVG"})
    doc = dict(contents="Fixture freight", service="GENERAL", order=True, pieces=10, weight_lbs=2400, deadline=now + 86400 * 4,
               shipper={"name": "Fixture shipper"}, consignee={"name": "Fixture consignee"},
               unit_details=[dict(weight_lbs=2400, pieces=10, contents="Fixture freight", shc=["GEN"])],
               awb_doc={"vol_m3": 6, "chg_kg": 1089}, shc=["GEN"], handling=["GEN"],
               unified_persistent_cargo=True)
    with closing(app.db()) as con, con:
        rows = []
        for i in range(count):
            fixed_awb = fixed_load and 155 <= i < 158
            origin = "KCVG" if i < 155 or fixed_awb else airports[i % len(airports)]
            final = "KCLT" if i < 153 else "KSFO" if i == 153 or fixed_awb else "KLAX"
            sid, awb = f"{i:032x}", f"998-{i:08d}"
            data = doc | dict(shipment_id=sid, awb=awb, origin={"icao": origin}, destination={"icao": final})
            if fixed_awb:
                data |= dict(weight_lbs=6700, unit_details=[doc["unit_details"][0] | {"weight_lbs": 6700}],
                             awb_doc={"vol_m3": 17, "chg_kg": 3039})
            rows.append((sid, awb, f"ORDER:{sid}", awb, origin, final, origin, json.dumps(data), now, now, data["weight_lbs"]))
        con.executemany("""INSERT INTO cargo_shipments(id,awb,booking_key,source_awb,origin,destination,current_station,
            data,created_at,updated_at,status,shipper,consignee,commodity,pieces,gross_weight_lbs,handling,security_status)
            VALUES (?,?,?,?,?,?,?,?,?,?,'AT_STATION','Fixture shipper','Fixture consignee','Fixture freight',10,?,'["GEN"]','SCO')""", rows)
        frame = con.execute("SELECT reg FROM airframes WHERE type=? ORDER BY reg LIMIT 1", (aircraft,)).fetchone()["reg"]
        con.execute("UPDATE airframes SET location='KCVG',status='Available' WHERE reg=?", (frame,))
    return route["id"], frame


def run(app, args):
    from test_soc_operations import setup
    from test_staff_schedules import PASSWORD
    from otto_fixtures import dispatch_body, policy, stock, submit
    import cargo_network
    import cargo_orders

    staff, pilot, telemetry_pilot, booking_pilot, frames = setup(app)
    confirm = policy(staff, True, 20 if args.operational_mix else 10)
    rules = app.settings() | dict(unified_persistent_cargo=True, departure_backed_cargo=args.enabled)
    app.save_json(app.SETTINGS_PATH, rules)
    route, frame = warehouse(app, args.active, args.aircraft, args.fixed_load)
    plan = dict(mission_id=route, aircraft=args.aircraft, airframe=frame)
    otto_plan = dict(network="legacy", source_id=route, registration=frame, cargo_ids=None)
    if args.fixed_load:
        saved_ids = [f"{index:032x}" for index in (153, 155, 156, 157)]
        plan["cargo_transfer_ids"] = saved_ids
        otto_plan["cargo_ids"] = saved_ids
    groups = defaultdict(list)
    busy_responses = defaultdict(list)
    opener = sqlite3.connect

    def request(client, method, path, *, body=None, headers=None, busy_group=None):
        thread = threading.get_ident()
        statements, writer, writer_phase, writer_entry = [], [], [], []
        work = {"automatic_selection_ms": 0, "departure_capture_ms": 0}
        start = time.perf_counter()
        cpu = time.thread_time()

        def trace(sql):
            if threading.get_ident() != thread:
                return
            previous = statements[-1] if statements else None
            statements.append(sql)
            if sql == "BEGIN IMMEDIATE":
                writer.append(time.perf_counter())
            elif previous == "BEGIN IMMEDIATE":
                writer_entry.append((time.perf_counter() - writer[-1]) * 1000)
            if sql in ("COMMIT", "ROLLBACK") and len(writer) > len(writer_phase):
                writer_phase.append((time.perf_counter() - writer[-1]) * 1000)

        def measured(function, name):
            def measure(*args, **kwargs):
                started = time.perf_counter()
                try:
                    return function(*args, **kwargs)
                finally:
                    work[name] += (time.perf_counter() - started) * 1000

            return measure

        # Instrument one group at a time so concurrent samples measure latency
        # without swapping the process-wide DB opener under another request.
        if args.trace:
            def connect(*args, **kwargs):
                con = opener(*args, **kwargs)
                con.set_trace_callback(trace)
                return con

            with ExitStack() as stack:
                stack.enter_context(patch.object(sqlite3, "connect", connect))
                stack.enter_context(patch.object(app, "automatic_cargo",
                    measured(app.automatic_cargo, "automatic_selection_ms")))
                if hasattr(app, "cargo_departures"):
                    stack.enter_context(patch.object(app.cargo_departures, "capture",
                        measured(app.cargo_departures.capture, "departure_capture_ms")))
                response = client.open(path, method=method, json=body, headers=headers)
        else:
            response = client.open(path, method=method, json=body, headers=headers)
        elapsed = (time.perf_counter() - start) * 1000
        row = dict(ms=elapsed, cpu_ms=(time.thread_time()-cpu)*1000, statements=len(statements),
                   writer_transactions=len(writer), writer_phase_ms=sum(writer_phase),
                   writer_entry_ms=sum(writer_entry), **work)
        payload = response.get_json()
        if response.status_code != 200:
            busy = payload and ((response.status_code == 503 and payload.get("state") == "database_busy") or
                                (response.status_code == 500 and "OperationalError: database is locked" in payload.get("error", "")))
            assert busy_group and busy, (response.status_code, payload)
            busy_responses[busy_group].append(dict(status=response.status_code, ms=round(elapsed, 2)))
            return None, row
        return payload, row

    def human():
        return request(pilot, "POST", "/api/plan/loadsheet", body=plan)

    def otto():
        return request(staff, "POST", "/api/staff/otto/loadsheet", body=otto_plan,
                       headers={"X-Otto-Confirmation": confirm})

    def eligible():
        with closing(app.db()) as con:
            offer = cargo_orders.empty_offer(app.ROUTES[route])
            freight = cargo_network.transfer_options(con, "KCVG", "KSFO", app.scheduled_connectivity(con),
                                                      now=time.time(), release_fields=True, mission=offer)
            return dict(awbs=len(freight), lbs=sum(item["gross_weight_lbs"] for item in freight))

    before = eligible()
    if args.otto_first:
        otto_sheet, first_otto = otto()
    first, fresh = human()
    if not args.otto_first:
        otto_sheet, first_otto = otto()
    after = eligible()
    for _ in range(args.samples):
        sheet, stats = human()
        groups["human_loadsheet"].append(stats)
        _, stats = otto()
        groups["otto_loadsheet"].append(stats)
        body = plan | dict(cargo_transfer_ids=sheet["cargo_transfer_ids"], manifest_seed=sheet["seed"])
        booking, stats = request(pilot, "POST", "/api/booking", body=body)
        groups["booking"].append(stats)
        request(pilot, "DELETE", "/api/booking", body={"requested_at": booking["requested_at"]})
    if not args.trace:
        with ThreadPoolExecutor(max_workers=2) as pool:
            for _ in range(args.samples):
                h, o = pool.submit(human), pool.submit(otto)
                groups["concurrent_human"].append(h.result()[1])
                groups["concurrent_otto"].append(o.result()[1])
    # Fly a separate booked aircraft while the first pilot and Otto plan freight.
    second_plan = dict(mission_id="PAC1022", aircraft="B733F", airframe=frames[1],
                       cargo_transfer_ids=[], zone_ack=True)
    second, _ = request(telemetry_pilot, "POST", "/api/booking", body=second_plan)
    requested = second["requested_at"]
    request(telemetry_pilot, "POST", "/api/dispatch/sign", body=dict(
        requested_at=requested, revision=app.releases.revision(second), reviewed=True, notoc=True))
    client = app.app.test_client()
    token, _ = request(client, "POST", "/api/auth/token", body={"pilot_id": "PAC0003", "password": PASSWORD})
    authorization = {"Authorization": "Bearer " + token["token"]}
    request(client, "POST", "/api/acars/app/start", body=dict(requested_at=requested, source="X-Plane"),
            headers=authorization)

    def telemetry(checkpoint_group=None):
        _, live = request(client, "POST", "/api/acars/app/live", headers=authorization,
                          body=dict(requested_at=requested, status=dict(phase="PREFLIGHT")))
        _, checkpoint = request(client, "POST", "/api/acars/app/checkpoint", headers=authorization,
                                body=dict(requested_at=requested, record=dict(phase="PREFLIGHT"), source="X-Plane"),
                                busy_group=checkpoint_group)
        return live, checkpoint

    def timed(call):
        start, cpu = time.perf_counter(), time.thread_time()
        value = call()
        return value, dict(ms=(time.perf_counter()-start)*1000, cpu_ms=(time.thread_time()-cpu)*1000)

    if args.trace:
        for _ in range(args.samples):
            live, checkpoint = telemetry()
            groups["acars_live"].append(live)
            groups["acars_checkpoint"].append(checkpoint)
    else:
        with ThreadPoolExecutor(max_workers=3) as pool:
            for _ in range(args.samples):
                h, o, a = (pool.submit(human), pool.submit(otto),
                           pool.submit(telemetry, "acars_checkpoint_concurrent"))
                h.result()
                o.result()
                live, checkpoint = a.result()
                groups["acars_live_concurrent"].append(live)
                groups["acars_checkpoint_concurrent"].append(checkpoint)
    workload = None
    if args.operational_mix:
        import otto as worker

        # Approve real commercial releases in a separate lane before the worker exposure.
        now = int(time.time())
        depart_at = now + 900
        depart = datetime.fromtimestamp(depart_at, timezone.utc).isoformat()
        releases = stock(app, 20, now=now)
        for frame in releases:
            submit(staff, confirm, dispatch_body("PAC7001", frame, departure=depart))
        with closing(app.db()) as con, con:
            con.execute("UPDATE airframes SET location='KCVG' WHERE reg=?", (frames[2],))

        def booking_operation():
            body = dict(mission_id="PAC1022", aircraft="B733F", airframe=frames[2], zone_ack=True,
                        cargo_transfer_ids=[f"{0:032x}"])
            return request(booking_pilot, "POST", "/api/booking", body=body, busy_group="mixed_booking")

        def automated_operation():
            values = {}
            result, time_usage = timed(lambda: worker.advance(app.db, app.app.logger,
                lambda: depart_at + 86400, limit=1, context=vars(app), metrics=values))
            return result, time_usage | {k: values.get(k, 0) for k in ("writer_wait_ms", "commit_ms", "max_transition_ms")}

        applied, failures, stocked, stock_ticks = 0, 0, 0, 0
        wall_time = time.time
        clock_offset = 0
        # Sample multiple real stocking windows while retaining the application's normal cadence.
        with patch.object(time, "time", lambda: wall_time() + clock_offset), ThreadPoolExecutor(max_workers=6) as pool:
            for index in range(args.samples):
                clock_offset = (index // 10) * cargo_orders.TICK_S
                barrier = threading.Barrier(6)

                def together(operation):
                    barrier.wait()
                    return operation()

                requests = (human, otto, lambda: telemetry("mixed_checkpoint"), booking_operation, automated_operation,
                            lambda: timed(lambda: app.stock_cargo_orders(background=True)))
                h, o, a, b, w, s = [pool.submit(together, operation) for operation in requests]
                human_time, otto_time = h.result()[1], o.result()[1]
                groups["mixed_human"].append(human_time)
                groups["mixed_otto"].append(otto_time)
                live, checkpoint = a.result()
                groups["mixed_live"].append(live)
                groups["mixed_checkpoint"].append(checkpoint)
                booked, booking_time = b.result()
                groups["mixed_booking"].append(booking_time)
                (count, errors), worker_time = w.result()
                groups["mixed_otto_worker"].append(worker_time)
                if count:
                    groups["mixed_otto_worker_active"].append(worker_time)
                applied += count
                failures += errors
                stock_result, stock_time = s.result()
                groups["mixed_stock_worker"].append(stock_time)
                stocked += stock_result is not None
                if stock_result is not None and "stations_visited" in stock_result:
                    stock_ticks += 1
                    for name, result in (("human", human_time), ("otto", otto_time), ("live", live),
                                         ("checkpoint", checkpoint), ("booking", booking_time), ("stock_worker", stock_time)):
                        groups[f"mixed_active_stock_{name}"].append(result)
                if booked:
                    # Reset this isolated pilot after the timed operations have finished.
                    request(booking_pilot, "DELETE", "/api/booking", body={"requested_at": booked["requested_at"]})
        workload = dict(approved_releases=len(releases), applied_otto_transitions=applied,
                        otto_failures=failures, stock_completed=stocked, stock_attempts=args.samples,
                        active_stock_ticks=stock_ticks)
    with closing(app.db()) as con:
        supplemental = con.execute("""SELECT COUNT(*),COALESCE(SUM(gross_weight_lbs),0)
            FROM cargo_shipments WHERE json_extract(data,'$.departure_cargo') IS NOT NULL""").fetchone()
    if args.fixed_load and not args.operational_mix:
        assert set(first["cargo_transfer_ids"]) == set(otto_sheet["cargo_ids"]) == set(saved_ids)
        assert not supplemental[0]
    return dict(active_awbs=args.active, at_origin=min(args.active, 158 if args.fixed_load else 155), samples=args.samples,
                fixed_load=args.fixed_load, workload=workload,
                enabled=args.enabled, ablation_arm=args.ablation_arm, aircraft=args.aircraft,
                capture_first="otto" if args.otto_first else "human", trace=args.trace, first_human=fresh,
                first_net_lbs=first["totals"]["weight_lbs"], first_gross_lbs=first["loadsheet"]["payload"],
                eligible_before=before, eligible_after=after, first_otto=first_otto,
                otto_net_lbs=otto_sheet["loadsheet"]["totals"]["weight_lbs"],
                otto_gross_lbs=otto_sheet["loadsheet"]["figures"]["payload"],
                supplemental_awbs=supplemental[0], supplemental_lbs=supplemental[1],
                process_peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                database_busy_responses=dict(busy_responses),
                timings={name: metrics(samples) for name, samples in groups.items()})


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=ROOT)
    parser.add_argument("--active", type=int, default=100000)
    parser.add_argument("--samples", type=int, default=12)
    parser.add_argument("--enabled", action="store_true")
    parser.add_argument("--ablation-arm", choices=ARMS)
    parser.add_argument("--aircraft", choices=("B752F", "B763F"), default="B752F")
    parser.add_argument("--otto-first", action="store_true")
    parser.add_argument("--fixed-load", action="store_true", help="Book the same four explicitly selected AWBs in both arms.")
    parser.add_argument("--trace", action="store_true")
    parser.add_argument("--operational-mix", action="store_true", help="Exercise concurrent bookings and native worker activity.")
    parser.add_argument("--scratch", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.samples < 1 or args.active < 0 or args.output.exists():
        parser.error("Choose positive samples, nonnegative inventory and a new output path.")
    if args.fixed_load and (args.active < 158 or args.aircraft != "B752F"):
        parser.error("The fixed-load comparison needs a B757F and at least 158 AWBs.")
    if args.operational_mix and (args.trace or args.active < 158):
        parser.error("Run operational concurrency separately from query tracing and with at least 158 AWBs.")
    sys.path[:0] = [str(args.repo), str(args.repo / "tests")]
    with TemporaryDirectory(dir=args.scratch, prefix="dc06-benchmark-") as data:
        os.environ.update(PAC_DATA_DIR=data, PAC_STAGING="1")
        import app

        mode = conditions(args.ablation_arm) if args.ablation_arm else nullcontext(args.enabled)
        with mode as enabled:
            args.enabled = enabled
            results = run(app, args)
    args.output.write_text(json.dumps(results, indent=2) + "\n")


if __name__ == "__main__":
    main()
