#!/usr/bin/env python3
"""Reprice completed synthetic legs while retaining the acquired manifests and expense inputs."""
from argparse import ArgumentParser
from collections import defaultdict
import csv
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import economics
import fleet_economics


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("existing_replay", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    data = json.loads(args.existing_replay.read_text(encoding="utf-8"))
    if data["experiment"] != "A":
        parser.error("Supply FIN-03's existing-economics replay.")
    fleet = json.loads((ROOT / "data" / "fleet.json").read_text(encoding="utf-8"))
    state = fleet_economics.amend(None, fleet_economics.initial(), {"action":"reference"}, fleet)
    by_type = {k: economics.calibrated_aircraft(k, v, {}) for k, v in fleet.items()}
    totals = defaultdict(lambda: defaultdict(int))
    with args.output.open("x", newline="", encoding="utf-8") as output:
        writer = csv.writer(output, lineterminator="\n")
        writer.writerow(["sector","aircraft","source","category","direction","departure_utc_epoch",
                         "payload_lb","payload_limit_lb","recognized_revenue_usd","fuel_usd","legacy_contribution_usd",
                         "reference_direct_contribution_usd","reference_owned_profit_usd","reference_dry_profit_usd"])
        for leg in data["flights"]:
            ac = by_type[leg["aircraft"]]
            block = leg["block_min"]
            retained = sum(amount for key, amount in leg["expenses"].items() if key not in ("crew","maintenance","ownership"))
            base_terms = [fleet_economics.terms(state, 1, leg["aircraft"], ac, {"ownership": ownership})
                          for ownership in ("owned","leased")]
            # The release retained exact fuel, fees and cargo settlement. Only the calibrated hourly lines are repriced.
            lines = economics.operation_costs(leg["aircraft"], base_terms[0], 0, block, 0, 0, 0)
            direct = leg["revenue"] - retained - round(lines["crew"]) - round(lines["maintenance"])
            owned, dry = [direct - economics.aircraft_allocation(terms, block) for terms in base_terms]
            writer.writerow([leg[k] for k in ("sector","aircraft","source","category","direction","out","payload_lbs",
                                               "payload_limit_lbs","revenue")] +
                            [leg["expenses"].get("fuel",0), leg["profit"], direct, owned, dry])
            for name in ("all", leg["source"], leg["category"]):
                total = totals[name]
                total["flights"] += 1
                total["revenue"] += leg["revenue"]
                for key, profit in (("existing",leg["profit"]), ("direct",direct), ("owned",owned), ("dry",dry)):
                    total[key] += profit
                    total[key + "_profitable"] += profit > 0
    print(json.dumps(totals, indent=2))


if __name__ == "__main__":
    main()
