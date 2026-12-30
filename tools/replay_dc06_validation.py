"""Replay the frozen DC-06 arms in isolated databases with native maintenance enabled."""
from argparse import ArgumentParser
from collections import defaultdict
from contextlib import closing, redirect_stdout
import gzip
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path
from random import Random
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = "dc06-final-v1"
MIXED_FIXTURE = "dc06-final-v2-mixed"
# Keep both legs of representative regional, domestic trunk and international
# duties flexible. Preserve their intended departure clocks and aircraft.
MIXED_FLEXIBLE_OUTBOUND = frozenset(("PAC1022", "PAC1021", "PAC1469", "PAC3023", "PAC2016",
                                     "PAC1143", "PAC6002", "PAC1251"))
UPSTREAM = "a494a22bb4ad70fde1e4d939e24161356eb25b90"
CANDIDATE = "366b832082e02cf38e2d5b04a6ece64b5e41bd3d"
ORIGINAL_RUNTIME = {"A": "35b7c43132968253a05f2667192aef1ad59b3480",
                    "B": "a9e9be2eb1d9a422b98acc610c114884320401a1"}
CURRENT_RUNTIME = {"A": UPSTREAM, "B": CANDIDATE}
DAY = 86_400
ACTOR = "PAC Validation Maintenance"


def inventory_age(con, now):
    rows = list(con.execute("""SELECT created_at, json_extract(data,'$.deadline') due
        FROM cargo_shipments WHERE status IN ('AT_STATION','HELD_AT_STATION')
        AND COALESCE(json_extract(data,'$.non_commercial'),0)=0 ORDER BY created_at"""))
    return dict(inventory_age_hours=round((now - rows[len(rows)//2][0]) / 3600, 2) if rows else None,
                overdue_awbs=sum(due is not None and due < now for _, due in rows))


class OperationalReplay:
    def __init__(self, seed, *, omit_human_duties=True, mixed=False):
        self.seed = seed
        self.omit_human_duties = omit_human_duties
        self.fixture = MIXED_FIXTURE if mixed else FIXTURE
        self.starting_fleet = []
        self.demands_skipped = []
        self.order_errors = []

    def flexible_services(self, rotations):
        if self.fixture == MIXED_FIXTURE:
            return frozenset((route, code) for forward, reverse, code, *_ in rotations if forward in MIXED_FLEXIBLE_OUTBOUND
                             for route in (forward, reverse))
        return frozenset()

    def intentions(self, schedule, catalogue):
        """Vary whole pilot duties by seed while keeping both sectors and tail continuity."""
        duties = defaultdict(list)
        for operations in schedule.values():
            for flight in operations:
                duties[flight.rotation].append(flight)
        rng = Random(f"{FIXTURE}/{self.seed}/pilot-intentions")
        omitted = set()
        for identity, legs in sorted(duties.items()):
            legs.sort(key=lambda flight: flight.time)
            if (self.omit_human_duties and len(legs) == 2 and all(f.activity == "commercial" and not f.customer for f in legs)
                    and legs[0].operator == "human" and catalogue[legs[0].route]["origin"]["icao"] ==
                    catalogue[legs[1].route]["destination"]["icao"] and rng.random() < .12):
                omitted.add(identity)
        self.demands_skipped = sorted(omitted)
        return {stamp: [flight for flight in operations if flight.rotation not in omitted]
                for stamp, operations in schedule.items()}

    def initialize(self, con, app, tails, now, rules, *, age=True):
        import maintenance
        import maintenance_planning

        self.mx, self.planner, self.rules = maintenance, maintenance_planning, rules
        self.tails = tuple(sorted(tails))
        con.execute("UPDATE mx_control SET enabled=1 WHERE id=1")
        for tail in self.tails:
            frame = con.execute("SELECT * FROM airframes WHERE reg=?", (tail,)).fetchone()
            if not frame["asset_id"]:
                raise ValueError(f"The fixture aircraft {tail} has no persistent asset identity.")
            rng = Random(f"{FIXTURE}/{self.seed}/starting-maintenance/{tail}")
            recent = rng.randrange(0, 471) if age else 0
            earlier = recent + rng.randrange(100, 501) if age else 0
            total = earlier + (7_000 if age else 0)
            b_age = rng.randrange(25, 166) if age else 0
            con.execute("UPDATE airframes SET hours=?,hours_since_check=?,hours_since_heavy=? WHERE reg=?",
                        (total, recent, earlier, tail))
            maintenance.initialize(con, frame, now)
            for code, since, days in (("A", recent, 0), ("B", earlier, b_age), ("C", earlier, 0), ("D", earlier, 0)):
                con.execute("UPDATE mx_baselines SET hours=?,calendar_start=?,basis=? WHERE asset_id=? AND check_code=?",
                            (total-since, now-days*DAY, "synthetic validation starting condition", frame["asset_id"], code))
            self.starting_fleet.append(dict(tail=tail, aircraft=frame["type"], location=frame["location"],
                                            total_hours=total, hours_since_a=recent, hours_since_b=earlier, days_since_b=b_age))
        self.starting_inventory = dict(con.execute("SELECT COUNT(*) awbs,COALESCE(SUM(gross_weight_lbs),0) pounds FROM cargo_shipments").fetchone())

    def advance(self, con, app, now, *, inspect_locals=None):
        """Advance existing work orders and use native transitions for local maintenance visits."""
        context = vars(app)
        for order in list(con.execute("""SELECT o.* FROM mx_orders o JOIN airframes a ON a.asset_id=o.asset_id
             WHERE o.state='in_maintenance' AND o.ends<=? AND a.reg IN (SELECT value FROM json_each(?))
             ORDER BY o.ends,o.id""", (now, json.dumps(self.tails)))):
            checks = json.loads(order["data"])["planned_checks"]
            self.planner.transition(con, order["id"], "record_scope", {"checks": checks, "notes": "Fixture work completed"}, context, ACTOR, now)
            self.planner.transition(con, order["id"], "approve", {"notes": "Fixture release to service"}, context, ACTOR, now)
        inspect_locals = int(now) % DAY == 6 * 3600 if inspect_locals is None else inspect_locals
        if not inspect_locals:
            return
        facilities = self.planner.facilities(con)
        for tail in self.tails:
            frame = dict(con.execute("SELECT * FROM airframes WHERE reg=?", (tail,)).fetchone())
            if frame["status"] != "Available" or self.planner.commitments(con, frame, now):
                continue
            for check in reversed(self.mx.progress(con, frame, now)):
                if check["status"] not in (*self.mx.DUE, "Approaching due") or check["code"] == "UNSCHEDULED":
                    continue
                local = next((f for f in facilities if f["airport"] == frame["location"] and
                              not self.planner.fits(f, frame, [check], context)), None)
                if local is None:
                    continue
                con.execute("SAVEPOINT mx_validation_visit")
                try:
                    order = self.planner.create_order(con, dict(asset_id=frame["asset_id"], check_code=check["code"],
                                                               facility_id=local["id"]), context, ACTOR, now)
                    self.planner.transition(con, order["id"], "reserve", {"starts": now}, context, ACTOR, now)
                    self.planner.transition(con, order["id"], "induct", {}, context, ACTOR, now)
                except ValueError as issue:
                    con.execute("ROLLBACK TO mx_validation_visit")
                    self.order_errors.append(dict(time=now, tail=tail, check=check["code"], issue=str(issue)))
                finally:
                    con.execute("RELEASE mx_validation_visit")
                break

    def hold(self, con, app, tail, mission, now):
        if tail["location"] != mission["origin"]["icao"] or tail["status"] not in ("Available", "MX work order", "Maintenance"):
            return None
        reason = self.planner.dispatch_problem(con, dict(tail), mission, vars(app), self.rules, now)
        return f"Maintenance: {reason}" if reason else None

    def checkpoint(self, con, record, now, day):
        record.update(inventory_age(con, now))
        if day in (1, 30, 60, 90):
            print(f"measured day {day}: {record['waiting_awbs']} AWBs on hand", file=sys.stderr, flush=True)

    def result(self, con):
        return dict(fixture=self.fixture, starting_inventory=self.starting_inventory, starting_fleet=self.starting_fleet,
                    omitted_pilot_duties=self.demands_skipped, maintenance_enabled=self.mx.enabled(con),
                    maintenance_program=self.mx.defaults(), facility_denials=self.order_errors,
                    work_orders=[dict(row) | {"data": json.loads(row["data"])} for row in con.execute(
                        "SELECT o.*, a.reg FROM mx_orders o JOIN airframes a ON a.asset_id=o.asset_id ORDER BY o.updated,o.id")],
                    final_fleet=[dict(row) for row in con.execute("""SELECT reg, type, location, status, hours, cycles
                        FROM airframes WHERE reg IN (SELECT value FROM json_each(?)) ORDER BY reg""", (json.dumps(self.tails),))])


def load_tool(name, filename):
    spec = spec_from_file_location(name, ROOT / "tools" / filename)
    module = module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def harness():
    # Both arms share this instrumentation while importing the selected checkout's application modules.
    replay = load_tool("dc06_validation_harness", "cargo_sustainability.py")
    replay.calibration = load_tool("dc06_validation_calendar", "cargo_calibrate.py")
    return replay


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--arm", choices=("A", "B"), required=True)
    parser.add_argument("--checkout", type=Path, required=True)
    parser.add_argument("--roster", choices=("catalogue-basic", "catalogue"), required=True)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--warmup", type=int, default=14)
    parser.add_argument("--days", type=int, default=90)
    parser.add_argument("--dated-heavy", action="store_true", help="Reproduce the original mostly dated sensitivity.")
    parser.add_argument("--original-comparison", action="store_true", help="Use the original pre-integration runtime commits.")
    parser.add_argument("--scratch", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    commit = subprocess.check_output(["git", "-C", str(args.checkout), "rev-parse", "HEAD"], text=True).strip()
    if commit != (ORIGINAL_RUNTIME if args.original_comparison else CURRENT_RUNTIME)[args.arm]:
        parser.error(f"Unexpected runtime commit {commit} for arm {args.arm}.")
    database = args.output.with_suffix("").with_suffix(".db")
    if args.output.exists() or database.exists():
        parser.error("Choose fresh result and database paths.")
    sys.path.insert(0, str(args.checkout.resolve()))
    with TemporaryDirectory(prefix="dc06-final-", dir=args.scratch) as data, redirect_stdout(sys.stderr):
        os.environ.update(PAC_DATA_DIR=data, PAC_STAGING="1")
        import app

        assert Path(app.__file__).resolve().parent == args.checkout.resolve()
        replay = harness()
        case = OperationalReplay(args.seed, mixed=args.roster == "catalogue" and not args.dated_heavy)
        report = replay.simulate(app, json.loads(replay.INPUT.read_text()), "balanced", "D", args.seed, args.warmup,
                                 args.days, 0, roster_scope=args.roster, soc_rotations=True,
                                 departure_target=45 if args.arm == "B" else None, road_radius=0, validation=case)
        with database.open("xb"), closing(sqlite3.connect(database)) as snapshot, \
                closing(sqlite3.connect(app.DB_PATH.resolve().as_uri() + "?mode=ro", uri=True)) as source:
            source.backup(snapshot)
    report.update(arm=args.arm, runtime_commit=commit)
    with args.output.open("xb") as output, gzip.GzipFile(fileobj=output, mode="wb", mtime=0, compresslevel=4) as compressed:
        compressed.write(json.dumps(report, allow_nan=False, separators=(",", ":")).encode())


if __name__ == "__main__":
    main()
