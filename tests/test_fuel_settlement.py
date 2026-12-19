"""Inventory settlement through the real filing endpoint on a verified type."""
import os
import shutil
import tempfile

from test_aircraft_fuel import ROOT, run

if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="pac-fuel-settlement-") as data:
        os.environ.update(PAC_DATA_DIR=data, PAC_STAGING="1", EIA_API_KEY="")
        shutil.copy(ROOT / "data/runways.json", data)
        run(settle=True)
