"""Summarize isolated corridor runs and compare identity-matched AWB outcomes."""
from argparse import ArgumentParser
from collections import Counter, defaultdict
from pathlib import Path
import json


def delivered(item):
    return item["status"].startswith("DELIVERED")


def by_sector(rows):
    groups = defaultdict(Counter)
    for row in rows:
        c = groups[f"{row['origin']}-{row['destination']}"]
        r = row["reconciliation"]
        c.update(flights=1, block_min=row["block_min"], payload_lbs=row["payload"], allowance_lbs=r["achievable_lbs"],
                 through_lbs=r["through_lbs"], revenue=row["revenue"], cost=row["cost"],
                 contribution=row["contribution"], empty_cost=row["cost"] if not row["payload"] else 0)
    return groups


def brief(run):
    keys = ("scenario","seed","days","target_airport","target_na","checked_in_available_b748",
            "isolated_equipment_overrides","planned_tails","daily","daily_missed","flow","tendered",
            "db_bytes","connection_windows","worker_ms","fleet_cash","contribution","revenue","cost",
            "reconciled_awb_cents","treasury","matched_admissions")
    jobs = run["jobs"]
    sectors = run["sectors"]
    onward = [row for row in sectors if row["origin"] == "VHHH"]
    caps = sum(row["reconciliation"]["achievable_lbs"] for row in onward)
    loads = sum(row["payload"] for row in onward)
    return {**{key:run[key] for key in keys if key in run},
            "rotation_states":Counter(row["status"] for row in jobs),
            "release_holds":Counter(run["release_holds"].values()),
            "onward_holds":Counter(row["issue"] or row["flight_issue"] for row in jobs if row["issue"] or row["flight_issue"]),
            "completed_sectors":len(sectors), "actual_outbound":len(onward),
            "outbound_lbs":loads, "outbound_limit_lbs":caps,
            "outbound_payload_pct":round(100*loads/caps,2) if caps else None,
            "sector_summary":by_sector(sectors),
            "background_network":run.get("network")}


def paired(unload, through):
    assert unload["seed"] == through["seed"] and through["matched_admissions"]
    assert unload["flow"]["admitted_lbs"] == through["flow"]["admitted_lbs"]
    moves = ("tail","origin","destination","departed","arrived","block_min")
    left = [tuple(row[k] for k in moves) for row in unload["sectors"]]
    right = [tuple(row[k] for k in moves) for row in through["sectors"]]
    pieces = ("origin","final","pounds","created","deadline")
    flow = Counter()
    airports = defaultdict(Counter)
    missed = Counter()
    changed = []
    a_rows,b_rows = unload["awbs"],through["awbs"]
    eligible = {row["awb"] for attempt in through.get("release_eligibility", [])
                for row in attempt["eligibility"] if row["eligible"]}
    for awb in sorted(a_rows.keys() & b_rows.keys()):
        a, b = a_rows[awb], b_rows[awb]
        if a["origin"] != "VHHH":
            continue
        assert all(a.get(key) == b.get(key) for key in pieces)
        key = ("both_delivered" if delivered(a) and delivered(b) else "unload_only" if delivered(a) else
               "through_only" if delivered(b) else "neither_delivered")
        flow[key+"_lbs"] += a["pounds"]
        airports[a["final"]][key+"_lbs"] += a["pounds"]
        if key not in ("unload_only","through_only"):
            continue
        changed.append(dict(awb=awb, final=a["final"], pounds=a["pounds"],
                            unload=a["events"], through=b["events"]))
        if key == "unload_only":
            had_warehouse = any(e["arr"] == "PANC" and e["event"] == "FLIGHT_ARRIVAL"
                                and e["status"] == "AT_STATION" and not e["retained"] for e in a["events"])
            via_pool = any(e["dep"] == "PANC" and e["event"] == "FLIGHT_ARRIVAL" for e in a["events"]) and had_warehouse
            if via_pool:
                missed["unload_only_uses_pool_lbs"] += a["pounds"]
            if a["final"] not in ("PANC","KCVG","KLAX"):
                missed["unload_only_other_final_lbs"] += a["pounds"]
            if awb in eligible:
                missed["unload_only_once_eligible_through_lbs"] += a["pounds"]
    return dict(seed=unload["seed"], identical_movements=left == right, movements=[len(left),len(right)],
                shared_awb_cohort=flow, changed_awbs=changed, by_final=airports, diagnostics=missed)


def main():
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("folder", type=Path)
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    runs = [(p.stem,json.loads(p.read_text())) for p in sorted(args.folder.glob("*.json"))]
    pairs = []
    for seed in (231,946):
        indexed = dict(runs)
        left,right = f"paired-unload-{seed}",f"paired-D-{seed}"
        if left in indexed and right in indexed:
            pairs.append(paired(indexed[left],indexed[right]))
    result = dict(runs={name:brief(run) for name,run in runs}, controlled_pairs=pairs)
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True, allow_nan=False)+"\n")


if __name__ == "__main__":
    main()
