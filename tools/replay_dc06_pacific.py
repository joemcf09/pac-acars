"""Validate complete daily Pacific 747 duties using the native Otto and maintenance paths."""
from argparse import ArgumentParser
from contextlib import closing, redirect_stdout
from datetime import datetime, timezone
import gzip
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from replay_dc06_validation import ACTOR, CURRENT_RUNTIME, DAY, ORIGINAL_RUNTIME, OperationalReplay


PACIFIC = ("PAC7001", "PAC7008", "PAC1469", "PAC7014")
MEASURED_START = int(datetime(2026, 11, 10, 3, tzinfo=timezone.utc).timestamp())


def replay(args):
    import app
    import cargo_orders
    import cargo_tariffs
    import commodity_catalog
    import otto
    import otto_rotations
    import warehouses
    from test_legacy_otto_rotations import enable, review_body, PROGRAMMES, ROTATIONS
    from test_soc_operations import setup
    from test_staff_schedules import json_ok

    now = start = MEASURED_START - args.warmup * DAY
    end = MEASURED_START + args.days * DAY
    route_catalogue = {flight: app.ROUTES[flight] for flight in PACIFIC}
    with patch.object(app.time, "time", new=lambda: now), patch.object(app, "ROUTES", route_catalogue):
        staff, _, _, _, _ = setup(app)
        headers = enable(app, staff)
        programme = json_ok(staff.get(PROGRAMMES))
        json_ok(staff.post(PROGRAMMES, headers={"X-Programme-CSRF": programme["csrf"]},
                           json=review_body("R1") | {"types": ["B748F"]}))
        settings = app.settings() | {"departure_backed_cargo": args.arm == "B", commodity_catalog.SETTING: True,
                                     cargo_tariffs.SETTING: True, "volumetric_loading": True}
        mx = OperationalReplay(231, omit_human_duties=False)
        with closing(app.db()) as con, con:
            aircraft = [row["reg"] for row in con.execute("SELECT reg FROM airframes WHERE type='B748F' ORDER BY reg")]
            if args.reserve:
                aircraft.append("VAL-B748F-RESERVE")
                con.execute("INSERT INTO airframes (reg,type,location,status,updated) VALUES (?,'B748F','VHHH','Available',?)",
                            (aircraft[-1], now))
            con.executemany("UPDATE airframes SET location='VHHH',status='Available',updated=? WHERE reg=?",
                            [(now, tail) for tail in aircraft])
            mx.initialize(con, app, aircraft, now, settings)

        cycles, duties, misses, recovery, daily_inventory = [], [], [], [], []
        last_retry = {}

        def advance(until):
            nonlocal now
            for _ in range(300):
                with closing(app.db()) as con:
                    due = con.execute("""SELECT MIN(due_at) FROM (
                         SELECT next_at due_at FROM otto_flights WHERE status IN ('Committed','Enroute','Settling')
                         UNION ALL SELECT next_at FROM otto_rotation_dispatch WHERE status='ground')""").fetchone()[0]
                if due is None or due > until:
                    now = until
                    return
                now = max(due, now)
                timing = {}
                count, errors = otto.advance(app.db, app.app.logger, lambda: now, context=vars(app), metrics=timing)
                cycles.append(dict(at=now, count=count, errors=errors, **timing))
                if not count:
                    raise RuntimeError(f"The Otto queue did not advance at {now}.")
            raise RuntimeError("The Otto event loop exceeded its ground/flight step limit.")

        def recover(con):
            for job in list(con.execute("SELECT * FROM otto_rotation_dispatch WHERE status='hold' ORDER BY instance")):
                issue = job["issue"] or "Unresolved duty hold"
                frame = con.execute("""SELECT a.* FROM airframes a JOIN soc_rotation_instance i ON i.asset=a.asset_id
                                        WHERE i.id=?""", (job["instance"],)).fetchone()
                if not frame:
                    continue
                latest = con.execute("SELECT MAX(completed) FROM mx_orders WHERE asset_id=?", (frame["asset_id"],)).fetchone()[0]
                previously = last_retry.get(job["instance"], 0)
                if latest and latest > previously and frame["status"] == "Available":
                    action = "retry"
                    last_retry[job["instance"]] = latest
                elif now - job["updated"] >= DAY and frame["status"] != "MX work order":
                    action = "cancel"
                else:
                    continue
                otto_rotations.recover(con, job, ACTOR, dict(action=action, confirmed=True, reason=issue[:240]), now)
                recovery.append(dict(instance=job["instance"], action=action, at=now, tail=frame["reg"], issue=issue))

        def launch():
            response = json_ok(staff.get(ROTATIONS))
            duty = next((row for row in response["opportunities"] if row["legacy_source"]["id"] == "R1"), None)
            reasons = []
            if duty:
                eligible = {row["reg"] for row in duty["tails"]}
                for reg in aircraft:
                    if reg not in eligible:
                        with closing(app.db()) as con:
                            frame = con.execute("SELECT * FROM airframes WHERE reg=?", (reg,)).fetchone()
                            maintenance = mx.mx.restrictions(con, frame, now)
                        reasons.append(dict(tail=reg, location=frame["location"], status=frame["status"], maintenance=maintenance))
                        continue
                    release = dict(rotation=duty["id"], registration=reg, planning_method="estimated")
                    preview = staff.post(ROTATIONS, headers=headers, json=release | {"action": "review"})
                    if preview.status_code != 200:
                        reasons.append(dict(tail=reg, review=preview.get_json()))
                        continue
                    result = staff.post(ROTATIONS, headers=headers, json=release | {
                        "action": "dispatch", "review": preview.get_json()["review"], "confirmed": True,
                        "request_key": f"dc06-final-747-{int(now)}"})
                    if result.status_code != 200:
                        reasons.append(dict(tail=reg, dispatch=result.get_json()))
                        continue
                    duties.append(dict(departure=now, instance=duty["id"], tail=reg, other_tail_outcomes=reasons))
                    return
            misses.append(dict(departure=now, issue="No published duty" if not duty else "No dispatchable tail", tails=reasons))

        with patch.object(app, "settings", new=lambda: settings):
            for stamp in range(start, end, cargo_orders.TICK_S):
                advance(stamp)
                with closing(app.db()) as con, con:
                    mx.advance(con, app, now)
                    recover(con)
                stocked = app.stock_cargo_orders(background=True)
                if stocked is None:
                    raise RuntimeError(f"Native stocking failed at {stamp}.")
                if (stamp - start) % DAY == 0:
                    launch()
                    with closing(app.db()) as con:
                        daily_inventory.append(dict(at=now, inventory=warehouses.physical_inventory(con),
                                                    stocked=stocked.get("created", 0)))
                    if (stamp - start) % (7 * DAY) == 0:
                        print(f"Pacific {args.arm}: {(stamp-start)//DAY} elapsed days", file=sys.stderr, flush=True)
            advance(end - 1)
            with args.output.with_suffix("").with_suffix(".db").open("xb"), \
                    closing(sqlite3.connect(args.output.with_suffix("").with_suffix(".db"))) as snapshot, \
                    closing(sqlite3.connect(app.DB_PATH.resolve().as_uri() + "?mode=ro", uri=True)) as source:
                source.backup(snapshot)
            # Preserve the measured ledger before following the final departures to closure.
            for stamp in range(end, end + 3 * DAY, cargo_orders.TICK_S):
                advance(stamp)
                with closing(app.db()) as con, con:
                    mx.advance(con, app, now)
                    recover(con)

        with closing(app.db()) as con:
            for duty in duties:
                duty["state"] = con.execute("SELECT status FROM otto_rotation_dispatch WHERE instance=?",
                                             (duty["instance"],)).fetchone()[0]
                sectors = con.execute("""SELECT f.dep,f.arr,f.out_at,f.in_at,f.payload_lbs,f.revenue,f.cost,
                    f.status,f.registration,f.block_min,f.detail,f.settlement FROM soc_rotation_automated_execution e
                    JOIN otto_flights f ON f.id=e.operation WHERE e.instance=? ORDER BY e.sector""", (duty["instance"],))
                duty["legs"] = []
                for row in sectors:
                    detail = json.loads(row["detail"])
                    entry = {key: row[key] for key in row.keys() if key not in ("detail", "settlement")}
                    entry.update(gross_lbs=detail["booking"]["dispatch"]["weights"]["payload_lbs"],
                                 allowance_lbs=detail["room_lbs"], costs=(json.loads(row["settlement"] or "{}").get("costs") or {}))
                    duty["legs"].append(entry)
                assert all(leg["registration"] == duty["tail"] for leg in duty["legs"])
            validation = mx.result(con)
        return dict(arm=args.arm, nominal_fleet=aircraft, reserve=args.reserve, warmup_days=args.warmup,
                    measured_days=args.days, start=MEASURED_START, end=end, routes=PACIFIC, duties=duties,
                    misses=misses, recovery=recovery, worker_cycles=cycles, warehouse_daily=daily_inventory, validation=validation)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--arm", choices=("A", "B"), required=True)
    parser.add_argument("--checkout", type=Path, required=True)
    parser.add_argument("--scratch", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--warmup", type=int, default=14)
    parser.add_argument("--days", type=int, default=90)
    parser.add_argument("--reserve", action="store_true")
    parser.add_argument("--original-comparison", action="store_true", help="Use the original pre-integration runtime commits.")
    args = parser.parse_args()
    commit = subprocess.check_output(["git", "-C", str(args.checkout), "rev-parse", "HEAD"], text=True).strip()
    if commit != (ORIGINAL_RUNTIME if args.original_comparison else CURRENT_RUNTIME)[args.arm] or args.output.exists():
        parser.error("Use the frozen arm checkout and a fresh output path.")
    sys.path[:0] = [str(args.checkout.resolve()), str(args.checkout.resolve() / "tests")]
    with TemporaryDirectory(prefix="dc06-pacific-", dir=args.scratch) as data, redirect_stdout(sys.stderr):
        os.environ.update(PAC_DATA_DIR=data, PAC_STAGING="1")
        report = replay(args)
    with args.output.open("xb") as output, gzip.GzipFile(fileobj=output, mode="wb", mtime=0, compresslevel=4) as compressed:
        compressed.write(json.dumps(report | {"runtime_commit": commit}, allow_nan=False, separators=(",", ":")).encode())


if __name__ == "__main__":
    main()
