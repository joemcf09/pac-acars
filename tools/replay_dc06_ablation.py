"""Screen the two DC-06 demand mechanisms on an isolated, matched roster."""
from argparse import ArgumentParser
from contextlib import ExitStack, closing, contextmanager, redirect_stdout
from dataclasses import replace
import json
import os
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
ARMS = {
    "A": (False, False),
    "B": (False, True),
    "C": (True, False),
    "D": (True, True),
    "B-proxy": (False, True),
}
KSFO_DUTIES = (
    ("PAC1094", "PAC1093", "B752F", "0246", "02:00", 480),
    ("PAC1094", "PAC1093", "B763F", "135", "03:00", 480),
)
KSFO_CATALOGUE = {"PAC1094", "PAC1093", "PAC1022", "PAC1419", "PAC6059", "PAC1387", "PAC6015"}


@contextmanager
def conditions(arm):
    """Keep inference about road access out of every arm and vary only demand inputs."""
    import cargo_departures
    import cargo_markets
    import cargo_network

    research, departure = ARMS[arm]
    if not hasattr(cargo_markets, "research_enabled"):
        if arm not in ("A", "B-proxy"):
            raise ValueError("Run the FAF treatment arms from the historical ablation checkout.")
        yield departure
        return
    with ExitStack() as stack:
        stack.enter_context(patch.object(cargo_markets, "research_enabled", new=lambda settings: research))
        stack.enter_context(patch.object(cargo_network, "road_feeder_alternative", new=lambda *args: False))
        stack.enter_context(patch.object(cargo_departures, "routing", new=lambda mission, rules: mission))
        if arm == "B-proxy":
            # With research stocking off, only spot capture reads this signal
            # in the replay and dispatch paths.
            stack.enter_context(patch.object(cargo_markets, "potential_market",
                                             new=lambda origin, destination: {"allocated_lbs_day": None}))
        yield departure


def ksfo_timetable(stage):
    def complete_duties(*args, **kwargs):
        rows = stage(*args, **(kwargs | {"basic_only": True}))
        return {time: [row for row in sectors if row[0] in KSFO_DUTIES[0][:2]] for time, sectors in rows.items()}

    return complete_duties


def ksfo_operators(roster):
    def alternate(departures, rotations, begin, end, seed, **kwargs):
        schedule = roster(departures, rotations, begin, end, seed, **kwargs)
        for time, legs in schedule.items():
            # Alternate pairs of days so both aircraft types get human and Otto duties.
            operator = "otto" if (time // 172_800 + seed) % 2 else "human"
            schedule[time] = [replace(leg, operator=operator) for leg in legs]
        return schedule

    return alternate


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--arm", choices=ARMS, required=True)
    parser.add_argument("--roster", choices=("catalogue-basic", "representative", "ksfo-duty"), required=True)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--warmup", type=int, default=3)
    parser.add_argument("--days", type=int, default=8)
    parser.add_argument("--upstream", type=Path, help="Exact upstream checkout for the A control")
    parser.add_argument("--scratch", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    database = args.output.with_suffix(".db")
    if args.output.exists() or database.exists() or not 0 <= args.warmup <= 90 or not 1 <= args.days <= 90:
        parser.error("Choose new output paths and a valid replay window.")
    if args.upstream and args.arm != "A":
        parser.error("Only the A control runs from the upstream checkout.")
    sys.path.insert(0, str((args.upstream or ROOT).resolve()))
    with TemporaryDirectory(prefix="dc06-ablation-", dir=args.scratch) as data, redirect_stdout(sys.stderr):
        os.environ.update(PAC_STAGING="1", PAC_DATA_DIR=data)
        import app
        from tools import cargo_sustainability as replay

        with ExitStack() as stack:
            options = dict(roster_scope=args.roster, soc_rotations=True)
            if args.roster == "ksfo-duty":
                options.update(roster_scope="catalogue-basic", soc_rotations=False)
                stack.enter_context(patch.object(app, "ROUTES", {key: app.ROUTES[key] for key in KSFO_CATALOGUE}))
                stack.enter_context(patch.object(replay.calibration, "ROTATIONS", KSFO_DUTIES))
                stack.enter_context(patch.object(replay.calibration, "stage_timetable",
                                                 new=ksfo_timetable(replay.calibration.stage_timetable)))
                stack.enter_context(patch.object(replay, "roster", new=ksfo_operators(replay.roster)))
                stack.enter_context(patch.object(replay, "EXTRA", ()))
            if not args.upstream:
                departure = stack.enter_context(conditions(args.arm))
                options.update(departure_target=45 if departure else None, road_radius=0)
            report = replay.simulate(app, json.loads(replay.INPUT.read_text()), "balanced", "D",
                                     args.seed, args.warmup, args.days, 0, **options)
        if args.roster == "ksfo-duty" and len(report["flights"]) != args.days * 2:
            raise ValueError("The KSFO fixture did not complete both sectors of each daily duty.")
        with database.open("xb"), closing(sqlite3.connect(database)) as snapshot, \
                closing(sqlite3.connect(app.DB_PATH.resolve().as_uri() + "?mode=ro", uri=True)) as source:
            source.backup(snapshot)
    report["ablation_arm"] = args.arm
    report["ablation_roster"] = args.roster
    with args.output.open("x", encoding="utf-8") as output:
        json.dump(report, output, allow_nan=False, separators=(",", ":"))
        output.write("\n")


if __name__ == "__main__":
    main()
