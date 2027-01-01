"""Run the frozen DC-06 operational fixture with one DC-07A demand arm."""
from argparse import ArgumentParser
from contextlib import closing, redirect_stdout
import gzip
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
DC06 = "1753d30b71152575cbe519228842c76f21a1ea1c"
BASELINE = "a494a22bb4ad70fde1e4d939e24161356eb25b90"


def run(args):
    path = args.dc06_checkout.resolve()
    ref = subprocess.check_output(["git", "-C", str(path), "rev-parse", "HEAD"], text=True).strip()
    if ref != DC06:
        raise ValueError("Use the pinned DC-06 validation checkout.")
    if args.arm == "A" and args.baseline_checkout is None:
        raise ValueError("Arm A requires the pinned upstream checkout.")
    runtime = args.baseline_checkout.resolve() if args.arm == "A" else ROOT
    commit = subprocess.check_output(["git", "-C", str(runtime), "rev-parse", "HEAD"], text=True).strip()
    if args.arm == "A" and commit != BASELINE:
        raise ValueError("Use the pinned upstream runtime for arm A.")
    if subprocess.check_output(["git", "-C", str(runtime), "status", "--porcelain", "--untracked-files=no"]):
        raise ValueError("Commit the runtime changes before recording comparison evidence.")
    sys.path[:0] = [str(runtime), str(path / "tools")]
    spec = spec_from_file_location("dc06_validation", path / "tools/replay_dc06_validation.py")
    upstream = module_from_spec(spec)
    spec.loader.exec_module(upstream)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=args.output.parent, prefix="dc07a-data-") as folder, redirect_stdout(sys.stderr):
        os.environ.update(PAC_DATA_DIR=folder, PAC_STAGING="1")
        import app
        import cargo_orders

        if args.arm in "CD":
            import cargo_daily

        if Path(app.__file__).resolve().parent != runtime:
            raise ValueError("The selected replay runtime was not loaded.")
        harness = upstream.harness()
        validation = upstream.OperationalReplay(args.seed, mixed=args.roster == "catalogue")
        tick = cargo_orders.tick
        plan_day, markets = None, None

        def stocking(con, routes, fleet, pilot, settings, now=None, **kw):
            nonlocal plan_day, markets
            if args.arm in "CD":
                settings[cargo_daily.SETTING] = True
                day = int(now // cargo_daily.DAY)
                if day != plan_day:
                    published = app.commercial_connectivity(con, now, days=1)
                    markets = cargo_daily.build(con, published, fleet, kw["config"], now, kw["payload_limit"])
                    plan_day = day
                kw["daily_markets"] = markets
            return tick(con, routes, fleet, pilot, settings, now=now, **kw)

        with patch.object(cargo_orders, "tick", stocking):
            report = harness.simulate(app, json.loads(harness.INPUT.read_text()), "balanced", "D", args.seed,
                args.warmup, args.days, 0, roster_scope=args.roster, soc_rotations=True,
                departure_target=45 if args.arm in "BD" else None, road_radius=0, validation=validation)
        report["arm"] = args.arm
        report["runtime_commit"] = commit
        report["ledger_fixture_commit"] = ref
        database = args.output.with_suffix("").with_suffix(".db")
        with database.open("xb"), closing(sqlite3.connect(database)) as snapshot, \
                closing(sqlite3.connect(app.DB_PATH.resolve().as_uri() + "?mode=ro", uri=True)) as source:
            source.backup(snapshot)
    with args.output.open("xb") as output, gzip.GzipFile(fileobj=output, mode="wb", mtime=0) as archive:
        archive.write(json.dumps(report, allow_nan=False, separators=(",", ":")).encode())


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--arm", required=True, choices=tuple("ABCD"))
    parser.add_argument("--dc06-checkout", required=True, type=Path)
    parser.add_argument("--baseline-checkout", type=Path)
    parser.add_argument("--roster", choices=("catalogue-basic", "catalogue"), required=True)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--warmup", type=int, default=14)
    parser.add_argument("--days", type=int, default=90)
    parser.add_argument("--output", required=True, type=Path)
    run(parser.parse_args())
