"""Summarize isolated corridor runs and compare identity-matched AWB outcomes."""
from argparse import ArgumentParser
from collections import Counter, defaultdict
from datetime import datetime, timezone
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



def tails_and_cycles(rows):
    tails, cycles = defaultdict(Counter), defaultdict(list)
    for row in rows:
        tails[row["tail"]].update(flights=1, block_min=row["block_min"], pounds=row["payload"],
                                   revenue=row["revenue"], operating_cost=row["cost"])
        cycles[row["instance"]].append(row)
    result = {}
    for identity, flights in cycles.items():
        flights.sort(key=lambda row: row["sector"])
        revenue = sum(s["revenue"] for s in flights)
        cost = sum(s["cost"] for s in flights)
        handling = sum(s["costs"].get("handling",0) for s in flights)
        pounds = sum(s["payload"] for s in flights)
        block = sum(s["block_min"] for s in flights)
        span = (flights[-1]["arrived"]-flights[0]["departed"])/60
        margin = (revenue-cost)/revenue if revenue else None
        # With the observed cargo mix, keep recorded handling as a variable
        # expense and all other recorded expenses fixed for this estimate.
        floor = (cost-handling)*pounds/(revenue-handling) if pounds and revenue>handling else None
        result[identity] = dict(tail=flights[0]["tail"], completed_sectors=len(flights),
            path=[flights[0]["origin"],*(s["destination"] for s in flights)],
            out=flights[0]["departed"], arrival=flights[-1]["arrived"], block_min=block,
            ground_min=max(0,span-block), gross_sector_lbs=pounds, operating_contribution=revenue-cost,
            operating_margin=margin, estimated_break_even_sector_lbs=round(floor,1) if floor is not None else None)
    return tails, result


def inventory(run):
    """End-of-day custody of issued VHHH-origin AWBs, excluding new runout receipts."""
    native = [awb for awb in run["awbs"].values() if awb["origin"] == "VHHH" and awb["events"]]
    if not native:
        return {}
    first = int(min(awb["created"] for awb in native)//86400)*86400
    end = first + run["days"]*86400
    calendar = {}
    for hour in range(first+86400, end+1, 86400):
        banks = Counter()
        for awb in native:
            if awb["created"] >= hour:
                continue
            last = max((row for row in awb["events"] if row["time"] < hour), key=lambda row:row["time"], default=None)
            if not last:
                continue
            status = last["status"] or "unclassified"
            if last["retained"]:
                key = "aboard_through"
            elif status in ("AT_STATION","HELD_AT_STATION"):
                key = (last["arr"] or last["dep"] or "unknown") + "_warehouse"
            elif status.startswith("DELIVERED"):
                key = "delivered"
            else:
                key = status.lower()
            banks[key] += awb["pounds"]
        calendar[datetime.fromtimestamp(hour-1,timezone.utc).date().isoformat()] = banks
    return calendar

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
    tails, cycles = tails_and_cycles(sectors)
    return {**{key:run[key] for key in keys if key in run},
            "rotation_states":Counter(row["status"] for row in jobs),
            "release_holds":Counter(run["release_holds"].values()),
            "onward_holds":Counter(row["issue"] or row["flight_issue"] for row in jobs if row["issue"] or row["flight_issue"]),
            "completed_sectors":len(sectors), "actual_outbound":len(onward),
            "outbound_lbs":loads, "outbound_limit_lbs":caps,
            "outbound_payload_pct":round(100*loads/caps,2) if caps else None,
            "sector_summary":by_sector(sectors), "airframe_summary":tails, "cycles":cycles,
            "daily_vhhh_cohort_custody":inventory(run),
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
