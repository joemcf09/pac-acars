"""Transfer freight on top (captaincrazy's idea): freight picked up from the station's warehouse rides on top of the
flight's own load while the aircraft can lift both, instead of replacing it. Past the aircraft's limit on that leg
(max payload, MZFW, MTOW/MLW with the fuel planned) the own load is trimmed, and more than that can't be chosen.
Run from the PAC folder: python tests/test_transfer_on_top.py"""
import os, shutil, subprocess, sys, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
if len(sys.argv) == 1:
    with tempfile.TemporaryDirectory(prefix="pac-ontop-") as temp:
        data = Path(temp) / "data"; data.mkdir()
        shutil.copy2(ROOT / "data" / "runways.json", data / "runways.json")
        sys.exit(subprocess.run([sys.executable, __file__, "--isolated"], cwd=ROOT, env=dict(os.environ, PAC_DATA_DIR=str(data))).returncode)
sys.path.insert(0, str(ROOT))
import app as A  # noqa: E402
import dispatch  # noqa: E402

failures = []
def check(name, cond, detail=""):
    print(("  ok  " if cond else "  FAIL ") + name + ("" if cond else f" · {detail}"))
    if not cond: failures.append(name)

CODE = "B738F"
route = next(r for r in A.ROUTES.values() if CODE in r.get("aircraft", []) and r.get("category") == "Scheduled")
room = A.transfer_room(route, CODE)
max_pl = A.FLEET[CODE]["max_payload_lbs"]
check("the room is a real limit, never above max payload", 0 < room <= max_pl, (room, max_pl))
heavy_fuel = A.transfer_room(route, CODE, {"block_fuel_lbs": 60000, "taxi_fuel_lbs": 500, "trip_fuel_lbs": 30000})
check("planning a lot more fuel leaves less room (MTOW)", heavy_fuel < room, (heavy_fuel, room))

def load(own, transfer, ofp=None):
    m = dict(route, payload_lbs=own)
    bk = {"mission": m, "aircraft": CODE, "flight_number": "T1", "requested_at": 1, "manifest_seed": "PRE|ontop",
          "cargo_transfer_weight_lbs": transfer, "cargo_room_lbs": A.transfer_room(m, CODE, ofp), "ofp": ofp}
    return dispatch.generate(bk, A.FLEET, {"name": "T"})["totals"]["weight_lbs"]

light = room // 2
check("with spare room the flight keeps all its own freight", abs(load(light, 3000) - light) <= 50, load(light, 3000))
check("near the limit the own freight is trimmed so the total stays inside it",
      abs(load(room - 1000, 3000) - (room - 3000)) <= 50, (load(room - 1000, 3000), room - 3000))
check("an OFP planned before the freight was added caps the total at its payload",
      abs(load(light, 3000, {"payload_lbs": light}) - (light - 3000)) <= 50, load(light, 3000, {"payload_lbs": light}))
old = {"mission": dict(route, payload_lbs=light), "aircraft": CODE, "flight_number": "T1", "requested_at": 1,
       "manifest_seed": "PRE|ontop", "cargo_transfer_weight_lbs": 3000}
check("a booking from before this change still subtracts (no room recorded)",
      abs(dispatch.generate(old, A.FLEET, {"name": "T"})["totals"]["weight_lbs"] - (light - 3000)) <= 50)

c = A.app.test_client()
c.post("/api/auth/setup", json={"password": "On-Top-Test-1"})
ls = c.post("/api/plan/loadsheet", json={"mission_id": route["id"], "aircraft": CODE}).json
check("the load sheet tells the browser how much the aircraft can lift", ls.get("cargo_room_lbs") and ls["cargo_room_lbs"] <= max_pl, ls.get("cargo_room_lbs"))
print("\nTRANSFER ON TOP TEST " + ("PASSED" if not failures else f"FAILED: {failures}"))
sys.exit(1 if failures else 0)
