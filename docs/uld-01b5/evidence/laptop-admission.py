"""Compare a protected over-envelope laptop lot to normal stock admission."""
from contextlib import redirect_stdout
from copy import deepcopy
import json
import os
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

root = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(root))
with TemporaryDirectory(prefix="uld-laptop-admission-") as folder, redirect_stdout(sys.stderr):
    os.environ.update(PAC_DATA_DIR=folder, PAC_STAGING="1", PAC_PUBLIC="0")
    shutil.copy2(root / "data/runways.json", folder)
    import app
    import cargo_orders
    import dispatch
    import shipments

    mission = {**app.ROUTES["PAC6043"], "aircraft": ["B752F"]}
    aircraft, now, requested = "B752F", 1798633800, 8314
    pilot = {"id": cargo_orders.ORDER_PILOT, "name": "Laptop tender control"}
    def admission_result():
        load = dispatch.warehouse_tender(mission, aircraft, app.FLEET[aircraft], requested,
                                         "order-639443564cae9c20", now)
        awb = load["shipments"][0]
        awb["destination"] = mission["destination"]
        shipments.enrich(load)
        units = deepcopy(load["positions"])
        fits = cargo_orders.can_load_order(mission, app.FLEET, pilot, now, awb, units,
                                           lambda *_: 44000, templates={})
        return {"contents": awb["contents"], "codes": awb["shc"], "requested_lbs": requested,
                "tender_lbs": awb["weight_lbs"], "pieces": awb["pieces"], "passes_existing_admission": fits}

    ordinary = admission_result()
    with patch.object(dispatch, "warehouse_dedicated_lbs", return_value=requested):
        unbounded = admission_result()
    assert ordinary["passes_existing_admission"] and not unbounded["passes_existing_admission"], (ordinary, unbounded)
    assert "DGR" in ordinary["codes"] and "DGR" in unbounded["codes"]
print(json.dumps({"ordinary": ordinary, "uncapped_control": unbounded}, indent=2))
