"""Sanity-check real PANC–KORD loads on a matched native/custody fixture."""
from contextlib import closing, redirect_stdout
import json
import os
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory

checkout = Path(sys.argv[1]).resolve()
sys.path[:0] = [str(checkout), str(checkout / "tests")]
with TemporaryDirectory(prefix="uld-partner-") as directory, redirect_stdout(sys.stderr):
    os.environ.update(PAC_DATA_DIR=directory, PAC_STAGING="1", PAC_PUBLIC="0")
    shutil.copy2(checkout / "data/runways.json", directory)
    import app
    import cargo_orders
    from tools.rjaa_uld_comparison import consignment

    route = next(route for route in app.ROUTES.values() if route["origin"]["icao"] == "PANC"
                 and route["destination"]["icao"] == "KORD")
    mission = cargo_orders.empty_offer(route)
    booking = dict(mission=mission, aircraft="B744F", flight_number=route["id"],
                   requested_at=1798512000, manifest_seed="ULD closeout PANC custody")
    items = []
    for index, (kind, final) in enumerate((("native", "KDFW"), ("native", "KMEM"), ("direct", "KORD"),
                                           ("external", "KDFW"), ("sealed", "KDFW")), 1):
        item = consignment(index, "Precision parts", 500, 1, origin="RJAA", destination=final, pieces=2)
        item.update(current_station="PANC", routing=dict(
            classification="direct" if kind == "direct" else "partner", partner=None if kind == "direct" else "SYN",
            route_compatible=True, unload_station="KORD"))
        if kind == "external":
            item["booking_key"] = "INTERLINE:ULD-FIXTURE"
            item["data"]["interline"] = {"partner": "SYN"}
        if kind == "sealed":
            item["data"]["packaging_state"] = "sealed"
        items.append(item)
    captain = {"id": "FIXTURE", "name": "Custody probe"}
    with closing(app.db()):
        sheet = app.build_dispatch_with_transfers(dict(booking), items, room_lbs=237800, captain=captain)
        preview = app.build_dispatch_with_transfers(dict(booking), items, room_lbs=237800, captain=captain,
                                                    preliminary=True)
    assert all(preview[key] == sheet[key] for key in ("positions", "shipments", "dg", "weights", "totals"))
    positions = [{line["awb"] for line in unit["allocations"]} for unit in sheet["positions"]]
    assert {items[3]["awb"]} in positions and {items[4]["awb"]} in positions
    result = {"route": route["id"], "aircraft": booking["aircraft"], "gross_lbs": sheet["totals"]["loaded_payload_lbs"],
              "net_lbs": sheet["totals"]["weight_lbs"], "tare_lbs": sheet["totals"]["uld_tare_lbs"],
              "awb_groups": [sorted(group) for group in positions], "preview_matches": True}
print(json.dumps(result, indent=2, sort_keys=True))
