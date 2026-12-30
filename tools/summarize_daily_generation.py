"""Export one row per DC-07A market and station from the 24-hour validation snapshots."""
from argparse import ArgumentParser
from collections import Counter, defaultdict
import csv
import gzip
import json
from pathlib import Path
from statistics import median


def read(path):
    with gzip.open(path, "rt") as source:
        return json.load(source)


def summarize(source):
    labels = {key: source[key] for key in ("case", "seed", "network", "fixture", "runtime_commit")}
    expected = {(row["origin"], row["destination"]): row for row in source["expected_markets"]}
    market_rows, airport_rows, day_rows = [], [], []
    for day, state in enumerate(source["days"]):
        actual = {(row["origin"], row["destination"]): row for row in state["markets"]}
        by_airport = defaultdict(Counter)
        reasons = Counter()
        day_label = dict(labels, day=day + 1)
        for (origin, destination), planned in sorted((expected | actual).items()):
            stored = actual.get((origin, destination), {})
            target = stored.get("target_lbs", planned["target_lbs"])
            generated = stored.get("generated_lbs", 0)
            diagnostics = json.loads(stored.get("diagnostics", "{}"))
            committed = diagnostics.get("initial_committed_lbs", 0)
            ready = diagnostics.get("initial_ready_lbs", max(0, target - stored.get("allowance_lbs", target)))
            credited = min(target, ready + committed)
            unmet = max(0, target - ready - committed - generated)
            reason = stored.get("reason", "Market not yet visited")
            ratio = round(min(100, (target-unmet)/target*100), 3) if target else None
            market_rows.append(dict(day_label, origin=origin, destination=destination, target_lbs=target,
                reference_lbs=stored.get("reference_lbs", planned["reference_lbs"]),
                generated_lbs=generated, generated_awbs=stored.get("generated_awbs", 0),
                initial_ready_lbs=ready, initial_committed_lbs=committed, credited_lbs=credited, unfulfilled_lbs=unmet,
                allowance_lbs=stored.get("allowance_lbs"), roll=stored.get("roll"), directional=stored.get("directional"),
                seasonal=stored.get("seasonal"), fulfillment_pct=ratio, visited=bool(stored), reason=reason,
                last_visit=stored.get("last_visit"), schedules=stored.get("schedules"),
                attempts=diagnostics.get("attempts"), headroom_lbs=diagnostics.get("headroom_lbs"),
                occupancy_lbs=diagnostics.get("occupancy_lbs"), rejection_reasons=json.dumps(diagnostics.get("rejection_reasons")),
                references=json.dumps(diagnostics.get("references") or planned.get("references")),
                factors=json.dumps(diagnostics.get("factors") or planned.get("factors"))))
            reasons[reason] += 1
            by_airport[origin].update(markets=1, visited=int(bool(stored)), target_lbs=target,
                generated_lbs=generated, generated_awbs=stored.get("generated_awbs", 0),
                initial_ready_lbs=ready, initial_committed_lbs=committed, credited_lbs=credited,
                unfulfilled_lbs=unmet, under_90=int(ratio is not None and ratio<90 and unmet>=100))
        for row in state["strategic"]:
            by_airport[row["origin"]].update(strategic_lbs=row["pounds"], strategic_awbs=row["awbs"])
        totals = Counter()
        for station, counts in sorted(by_airport.items()):
            counts.setdefault("strategic_lbs", 0)
            counts.setdefault("strategic_awbs", 0)
            totals.update(counts)
            airport_rows.append(dict(day_label, airport=station, **counts))
        windows = [item for item in source["windows"] if item["day"] == day]
        worker_seconds = sum(item["elapsed_s"] for item in windows)
        day_rows.append(dict(day_label, **totals, reasons=reasons, origins=len(by_airport),
            fulfillment_pct=round(100 * (totals["target_lbs"]-totals["unfulfilled_lbs"])/totals["target_lbs"], 3),
            windows=len(windows), worker_wall_s=round(worker_seconds, 3),
            worker_cpu_s=round(sum(item["cpu_s"] for item in windows), 3),
            ordinary_lbs_per_worker_s=round(totals["generated_lbs"]/worker_seconds, 2),
            ordinary_awbs_per_worker_s=round(totals["generated_awbs"]/worker_seconds, 3),
            last_generation_window=max((item["tick"]+1 for item in windows if item["result"]["created"]), default=0),
            peak_markets_deferred=max(item["result"].get("daily_markets_budget_deferred", 0) for item in windows),
            median_window_ms=round(median(item["elapsed_s"] for item in windows)*1000),
            max_window_ms=round(max(item["elapsed_s"] for item in windows)*1000)))
    return market_rows, airport_rows, day_rows


def write_csv(path, rows):
    with path.open("x", newline="") as file:
        csv_writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        csv_writer.writeheader()
        csv_writer.writerows(rows)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, nargs="+")
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    markets, airports, days = [], [], []
    for path in args.source:
        market, airport, day = summarize(read(path))
        markets.extend(market)
        airports.extend(airport)
        days.extend(day)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    write_csv(args.output_dir / "markets.csv", markets)
    write_csv(args.output_dir / "airports.csv", airports)
    with (args.output_dir / "generation-summary.json").open("x") as file:
        json.dump(days, file, indent=2)
        file.write("\n")
