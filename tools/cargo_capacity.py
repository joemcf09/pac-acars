#!/usr/bin/env python3
"""Build a PAC inventory and lift baseline or compare native stock in shadow."""

import argparse
import json
import os
from pathlib import Path
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import cargo_demand
from tools import cargo_capacity_baseline as baseline, cargo_capacity_replay as replay, cargo_health as health


FORMAT = "pac-dc03-baseline-v1"


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=cargo_demand._unique_pairs)


def write_json(path, data):
    # Serialize first so invalid data cannot leave an empty output. Refuse to overwrite any file.
    serialized = json.dumps(data, sort_keys=True, indent=2, allow_nan=False)
    def private_file(name, flags):
        return os.open(name, flags, 0o600)
    with open(path, "x", encoding="utf-8", opener=private_file) as output:
        output.write(serialized + "\n")


def timestamp(raw):
    try:
        at = replay.utc_time(raw)
        if at != int(at):
            raise ValueError
        return at
    except (TypeError, ValueError, OverflowError):
        raise argparse.ArgumentTypeError("Use a UTC timestamp with whole seconds and a Z or +00:00 offset.") from None


def build_report(con, checksum, capture, revision, inputs, history):
    effective, mode, connectivity = baseline.connectivity(con, inputs, capture)
    data, inventory = baseline.build(con, capture, effective, history)
    data["coverage"].update(schedule_mode=mode, connectivity_basis=connectivity)
    return {"format": FORMAT, "snapshot": {"capture_utc": health.utc(capture), "source_revision": revision,
                                            "sha256": checksum},
            "inputs": inputs.provenance, **data}, inventory, effective


def display_inventory(report):
    print(f'# DC-03 inventory and lift at {report["snapshot"]["capture_utc"]}')
    custody = report["inventory"]["custody"]
    for key, value in sorted(custody.items()):
        print(f'- {key.replace("_", " ").capitalize()} · {cargo_text(value)}')
    print()
    print("| Station | Physical lb | Cargo Stock waiting lb | Capacity lb | Late / unknown promise AWBs |")
    print("| --- | ---: | ---: | ---: | ---: |")
    for key, row in sorted(report["inventory"]["stations"].items()):
        cap = row["capacity_lb"]
        print(f'| {key} | {row["physical"]["lb"]:,.0f} | {row["cargo_stock_waiting"]["lb"]:,.0f} | '
              f'{f"{cap:,}" if cap else "unknown"} | {row["promise_late"]["awbs"]} / {row["promise_unknown"]["awbs"]} |')
    print()
    for days, window in sorted(report["historical_lift"]["windows"].items(), key=lambda item: int(item[0])):
        groups = [r for sector in window["by_actual_sector"].values() for r in sector.values()]
        confirmed = "operator attested" if window["operator_attested_full_window"] else "coverage incomplete or unconfirmed"
        print(f'- {days} days · {sum(r["flights"] for r in groups)} observed movements ({confirmed})')
    print()
    print("| Commercial market | Physical AWBs | Known lb | Known m³ | Unknown volume AWBs |")
    print("| --- | ---: | ---: | ---: | ---: |")
    for lane, group in sorted(report["inventory"]["physical_by_commercial_market"].items()):
        r = group["physical"]
        print(f'| {lane} | {r["awbs"]} | {r["lb"]:,.0f} | {r["known_m3"]:,.1f} | {r["unknown_volume_awbs"]} |')
    print()
    print("Historical freight is recorded payload. Spare compatible lift remains unknown. "
          "The JSON export includes directional totals, commitments, manifest coverage and reconciliation gaps.")
    for k, v in sorted(report["coverage"]["schema"].items()):
        if not v:
            print(f'- Missing backup evidence for {k}.')
    for key in report["inputs"]["missing"]:
        print(f'- Missing matching input {key}.')


def cargo_text(r):
    return f'{r["awbs"]} AWB, {r["lb"]:,.0f} known lb, {r["known_m3"]:,.1f} known m³ ({r["unknown_volume_awbs"]} AWB of unknown volume)'


def display_replay(report):
    print(f'# DC-03 shadow comparison through {report["horizon_end_utc"]}')
    for key, label in (("proposed", "Operator-reviewed lift"), ("reduced_lift", "Reduced lift"),
                       ("excluded_demand", "Excluded demand"), ("including_possible_otto", "Including possible Otto")):
        arm = report[key]
        if arm is None:
            continue
        print(f'\n## {label}')
        if arm["status"] == "deferred":
            print("\nDeferred due to missing " + ", ".join(arm["reasons"]) + ".")
            continue
        for index, week in enumerate(arm["weeks"]):
            legacy_weeks = report["reconstructed_legacy"]["weeks"]
            legacy = legacy_weeks[index]["orders_by_commercial_market"] if legacy_weeks else None
            print(f'\n{week["start_utc"]} to {week["end_utc"]}\n')
            print("| Lane | Proposed AWBs / lb / m³ | Reconstructed legacy AWBs / lb / known m³ | Lift before admissions lb | Result |")
            print("| --- | ---: | ---: | ---: | --- |")
            for lane, row in sorted(week["lanes"].items()):
                measured = legacy.get(lane, baseline.totals()) if legacy is not None else None
                text = (f'{measured["awbs"]} / {measured["lb"]:,.0f} / {measured["known_m3"]:,.1f}'
                        if measured is not None else "unknown")
                if measured and measured["unknown_volume_awbs"]:
                    text += f' ({measured["unknown_volume_awbs"]} unknown)'
                proposed = row["proposed"]
                lift = [item["remaining_before_admissions_lb"] for item in row["lift"] if item["matching_route_aircraft"]]
                print(f'| {lane} | {proposed["awbs"]} / {proposed["lb"]:,.0f} / {proposed["known_m3"]:,.1f} | {text} | '
                      f'{f"{sum(lift):,.0f}" if lift else "unknown"} | '
                      f'{row["status"]} · {row["limiting_constraint"].replace("_", " ")} |')
            if key == "proposed":
                print()
                for code, station in sorted(week["station_pressure"].items()):
                    lb, m3 = station["ending_headroom_lb"], station["ending_headroom_m3"]
                    remaining = f"{lb:,.0f} lb and {m3:,.1f} m³ left" if lb is not None else "headroom unknown"
                    print(f"- {code} admission envelope · {remaining}")
    print("\nThe JSON export includes warehouse pressure, compatible lift, volume coverage, and measured receipts "
          "from the seven days before capture.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    build = commands.add_parser("baseline")
    shadow = commands.add_parser("replay")
    for command in (build, shadow):
        command.add_argument("snapshot", type=Path, help="locally approved consistent SQLite backup")
        command.add_argument("--reference-dir", type=Path, help="matching routes, fleet, airports and demand JSON directory")
        command.add_argument("--settings", type=Path)
        command.add_argument("--json", required=True, type=Path, help="create a new private JSON report")
    build.add_argument("--snapshot-at", required=True, type=timestamp)
    build.add_argument("--source-revision", required=True, help="site build commit or operator record of unknown revision")
    build.add_argument("--history-from", type=timestamp, help="operator-attested retained history coverage start")
    shadow.add_argument("--baseline", required=True, type=Path)
    shadow.add_argument("--until", required=True, type=timestamp, help="explicit UTC end; half-open weekly windows")
    shadow.add_argument("--assumptions", required=True, type=Path)
    args = parser.parse_args()
    try:
        inputs = baseline.Inputs.load(args.settings, args.reference_dir)
        checksum = baseline.digest(args.snapshot)
        with baseline.read_backup(args.snapshot) as con:
            if args.command == "baseline":
                if args.history_from is not None and args.history_from > args.snapshot_at:
                    raise ValueError("History coverage must begin by the capture time.")
                report, _, _ = build_report(con, checksum, args.snapshot_at,
                                         args.source_revision, inputs, args.history_from)
            else:
                prior = read_json(args.baseline)
                if prior["format"] != FORMAT or prior["snapshot"]["sha256"] != checksum or prior["inputs"] != inputs.provenance:
                    raise ValueError("Use the exact backup and matching inputs recorded by the baseline.")
                at = timestamp(prior["snapshot"]["capture_utc"])
                first = prior["coverage"]["history_attested_from_utc"]
                report, inventory, effective = build_report(con, checksum, at,
                                                 prior["snapshot"]["source_revision"], inputs, timestamp(first) if first else None)
                if prior != report:
                    raise ValueError("Baseline evidence differs from the backup or current tooling. Rebuild the baseline.")
                assumptions = read_json(args.assumptions)
                report = replay.compare(con, report, inventory, effective, assumptions, args.until)
                report["assumptions_revision"] = cargo_demand.revision(assumptions)
        if baseline.digest(args.snapshot) != checksum:
            raise ValueError("The backup changed during execution. Use a stable approved copy.")
        write_json(args.json, report)
    except (OSError, sqlite3.Error, KeyError, TypeError, AttributeError, argparse.ArgumentTypeError):
        parser.exit(2, "Could not read the snapshot and inputs or create a new report. Check schema, paths and permissions.\n")
    except ValueError as exc:
        parser.exit(2, f"Cargo capacity analysis failed. {exc}\n")
    if args.command == "baseline":
        display_inventory(report)
    else:
        display_replay(report)


if __name__ == "__main__":
    main()
