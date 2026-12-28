#!/usr/bin/env python3
"""Run DC-04's identical-route/aircraft/load cases with each FIN-03 ownership basis.

Run on a disposable checkout carrying the DC-04 comparison tool and FIN-03.
Both commercial entitlement views are produced by DC-04's model_flight.
"""
from argparse import ArgumentParser
from collections import defaultdict
from contextlib import redirect_stdout
import json
import os
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import economics
import fleet_economics


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--scratch", type=Path, default=ROOT)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Choose a new output path.")
    if not (ROOT / "tools" / "compare_commodity_markets.py").is_file():
        parser.error("Use a disposable comparison checkout containing DC-04 and FIN-03.")
    from tools.compare_commodity_markets import model_flight, aggregate
    from cargo_demand import market_freight

    with TemporaryDirectory(prefix="fin03-dc04-", dir=args.scratch) as directory:
        os.environ.update(PAC_DATA_DIR=directory, PAC_STAGING="1")
        shutil.copyfile(ROOT / "data" / "runways.json", Path(directory) / "runways.json")
        with redirect_stdout(sys.stderr):
            import app

        routes = [r for r in app.ROUTES.values() if r["category"] == "Scheduled" and market_freight(r)]
        fleet = app.FLEET
        state = fleet_economics.amend(None, fleet_economics.initial(), {"action":"reference"}, fleet)
        engine = economics.flight_economics
        result = {}
        for ownership in ("existing", "owned", "leased"):
            def comparison(flight, booking, fleet, settings, distance):
                code = booking["aircraft"]
                if ownership != "existing":
                    booking = {**booking, "operating_terms": fleet_economics.terms(
                        state, 1, code, fleet[code], {"ownership":ownership})}
                x = engine(flight, booking, fleet, settings, distance)
                if "fully_allocated_profit" in x:
                    # The published comparison consumes a single trip result for both pay and cost.
                    x = {**x, "profit": x["fully_allocated_profit"], "total_cost": x["fully_allocated_cost"],
                         "margin": round(100*x["fully_allocated_profit"]/x["revenue"], 1) if x["revenue"] else None}
                return x

            with patch.object(economics, "flight_economics", comparison):
                rows = [report for route in routes for code in route["aircraft"]
                        if code in fleet and not fleet[code].get("retired")
                        and (report := model_flight(route,code,fleet[code],fleet,app.stock_payload_limit))]
            grouped = {}
            for field in ("direction", "aircraft", "commodity_group"):
                groups = defaultdict(list)
                for row in rows:
                    groups[row[field]].append(row)
                grouped[field] = {k: aggregate(v) for k, v in sorted(groups.items())}
            result[ownership] = {"network":aggregate(rows), "groups":grouped, "routes":rows}
    for original, owned, leased in zip(*(result[k]["routes"] for k in ("existing","owned","leased")), strict=True):
        for tariff in ("baseline","calibrated"):
            assert original[tariff]["revenue"] == owned[tariff]["revenue"] == leased[tariff]["revenue"]
            assert original["chargeable_kg"] == owned["chargeable_kg"] == leased["chargeable_kg"]
    with args.output.open("x", encoding="utf-8") as out:
        json.dump(result, out, indent=2, sort_keys=True)
        out.write("\n")


if __name__ == "__main__":
    main()
