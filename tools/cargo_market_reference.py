"""Read the DC-06 FAF analytical reference outside the application."""
from functools import lru_cache
import json
from pathlib import Path


REFERENCE = Path(__file__).resolve().parents[1] / "docs" / "dc-06" / "cargo-market-calibration.json"


@lru_cache(maxsize=1)
def calibration():
    return json.loads(REFERENCE.read_text(encoding="utf-8"))


def potential_market(origin, destination):
    """Return observed regional flows and PAC's equal catchment allocation."""
    data = calibration()
    zones = data["station_zones"]
    a, b = zones.get(origin), zones.get(destination)
    row = data["markets"].get(f"{a}-{b}")
    if row is None:
        return dict(coverage="missing_faf_cell" if a and b else "outside_faf",
                    regional_lbs_day=None, allocated_lbs_day=None)
    pounds, annual_value, commodities = row
    regional = pounds / data["period_days"]
    return dict(source=data["version"], coverage="reported" if pounds else "reported_zero",
                regional_lbs_day=round(regional, 2), origin_zone=a, destination_zone=b,
                allocated_lbs_day=regional / (data["station_counts"][a] * data["station_counts"][b]),
                annual_value_usd=annual_value, leading_sctg=commodities)
