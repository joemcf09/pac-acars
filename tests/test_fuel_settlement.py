"""Exercise inventory orders and settlement on verified fleet types."""
import json
import os
import shutil
import subprocess
import sys
import tempfile

from test_aircraft_fuel import ROOT, run


VERIFIED_CAPACITIES = {
    "B722F": 54200,
    "A306F": 117958,
    "B738F": 46062,
    "B77F": 320863,
    "B748F": 400217,
    "MD11F": 258720,
    "A332F": 168787,
    "B732F": 34572,
    "B733F": 35584,
    "B752F": 75549,
    "B763F": 161738,
    "B742F": 351150,
    "B744F": 361699,
}


if __name__ == "__main__":
    if len(sys.argv) == 1:
        fleet = json.loads((ROOT / "data/fleet.json").read_text())
        for code, expected in VERIFIED_CAPACITIES.items():
            assert fleet[code]["usable_fuel_lbs"] == expected, code
            assert fleet[code]["fuel_capacity_source"].strip(), code
        for code in ("B738F", "B752F", "B763F"):
            subprocess.run([sys.executable, __file__, code], check=True)
    else:
        with tempfile.TemporaryDirectory(prefix="pac-fuel-settlement-") as data:
            os.environ.update(PAC_DATA_DIR=data, PAC_STAGING="1", EIA_API_KEY="")
            shutil.copy(ROOT / "data/runways.json", data)
            run(settle=True, aircraft=sys.argv[1])
