"""Audit matched DC-06 screens from the raw replay and adjacent SQLite snapshots."""
from argparse import ArgumentParser
from collections import defaultdict
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from statistics import median

from audit_dc06_replay_db import Period, audit
from cargo_sustainability import INPUT
from summarize_dc06_replay import compact


def summarize(paths):
    start = datetime.fromisoformat(json.loads(INPUT.read_text())["measured_start_utc"]).replace(tzinfo=timezone.utc)
    matched = defaultdict(list)
    for path in paths:
        run = json.loads(path.read_text())
        cohort = run.get("ablation_roster", run["roster_scope"]), run["seed"], run["warmup_days"], run["measured_days"]
        matched[cohort].append((path, run))

    results = []
    for cohort, runs in sorted(matched.items()):
        roster, seed, warmup, days = cohort
        arms = {run["ablation_arm"] for _, run in runs}
        if "A" not in arms or len(arms) != len(runs) or len(arms) < 2:
            raise ValueError(f"Expected a single A control and distinct comparison arms for {cohort}.")
        timetable = runs[0][1]["timetable"]
        if any(run["timetable"] != timetable for _, run in runs):
            raise ValueError(f"Planned work differs in {cohort}.")
        end = start + timedelta(days=days)
        period = Period(start, end, end, "DC-06 corrective ablation")
        cases = {}
        for path, run in runs:
            db = path.with_suffix(".db")
            ledger = audit(db, period)
            new_road_awbs = sum(lane["dc06_awbs"] for lane in ledger["road_sensitivity"]["lanes"])
            if ledger["treasury"]["bridge_difference"] or new_road_awbs:
                raise ValueError(f"Treasury or routing changed unexpectedly for {path}.")
            commercial = [flight for flight in run["flights"] if flight["activity"] != "positioning"]
            eligible = [flight["available_lbs"] for flight in commercial if flight["activity"] != "technical_continue"]
            case = compact(run, db)
            case["eligible_at_planning"] = dict(sectors=len(eligible), total_lbs=sum(eligible),
                                                 median_lbs=median(eligible), with_cargo=sum(x > 0 for x in eligible))
            case["ledger"] = ledger
            cases[run["ablation_arm"]] = case
        results.append(dict(roster=roster, seed=seed, warmup_days=warmup, measured_days=days, arms=cases))
    return results


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("replay", type=Path, nargs="+")
    args = parser.parse_args()
    print(json.dumps(summarize(args.replay), indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
