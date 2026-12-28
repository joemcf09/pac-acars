#!/usr/bin/env python3
"""Run the published DC-04 representative replay with FIN-03 owned expenses."""
from pathlib import Path
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import economics
import fleet_economics


def main():
    from tools import cargo_sustainability as study

    original_engine = economics.flight_economics
    original_result = study.flight_result
    reference = {
        "edition": fleet_economics.REFERENCE["edition"],
        "reference": {code: {field: profile[field] for field in fleet_economics.FIELDS}
                      for code, profile in fleet_economics.REFERENCE["profiles"].items()},
        "types": {},
        "tails": {},
    }

    def economic_release(report, booking, fleet, rules, distance):
        if booking.get("asset_id") and booking["mission"].get("category") in ("Scheduled", "Ferry"):
            code = booking["aircraft"]
            booking["operating_terms"] = fleet_economics.terms(reference, 1, code, fleet[code], {"ownership": "owned"})
        return original_engine(report, booking, fleet, rules, distance)

    def flight_result(departure, detail, settled, offered, identity):
        row = original_result(departure, detail, settled, offered, identity)
        for field in ("aircraft_allocation", "direct_contribution", "fully_allocated_profit"):
            if field in settled:
                row[field] = settled[field]
        return row

    with patch.object(economics, "flight_economics", economic_release), patch.object(study, "flight_result", flight_result):
        study.main()


if __name__ == "__main__":
    main()
