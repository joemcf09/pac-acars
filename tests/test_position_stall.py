"""A sim that stalls for a few seconds on a long flight (the position repeats, then catches up in one step) is not a
position jump; a real teleport still is. captaincrazy's PANC-VHHH flights were flagged for 0.6 and 0.7 nm "jumps".
Run from the PAC folder: python tests/test_position_stall.py"""
import dataclasses, math, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "tests"))
from sim_sources import Telemetry  # noqa: E402
from tracker import FlightRecorder  # noqa: E402

failures = []
def check(name, cond, detail=""):
    print(("  ok  " if cond else "  FAIL ") + name + ("" if cond else f" · {detail}"))
    if not cond: failures.append(name)

bk = {"flight_number": "PAC7014", "aircraft": "B77L", "mission": {"origin": {"icao": "PANC", "lat": 61.17, "lon": -150.0},
      "destination": {"icao": "VHHH", "lat": 22.31, "lon": 113.91}}}
def cruise(stall_at=None, stall_s=0, teleport_at=None):
    rec = FlightRecorder(bk)
    rec.oooi["out"] = rec.oooi["off"] = 1.0
    rec.phase = "CRUISE"
    lat, lon, gs = 25.87, 122.05, 425.0
    frozen = None
    for i in range(240):
        t = 1000.0 + i
        step = gs / 3600 / 60          # degrees of latitude per second, heading south
        lat -= step
        if teleport_at is not None and i == teleport_at:
            lat -= 20 / 60             # a real 20 nm jump
        rep = (lat, lon)
        if stall_at is not None and stall_at <= i < stall_at + stall_s:
            frozen = frozen or (lat, lon)
            rep = frozen               # the sim stalls: the same position comes back
        else:
            frozen = None
        rec.update(Telemetry(t=t, lat=rep[0], lon=rep[1], alt_ft=34000, ias=280, gs=gs, vs_fpm=0, hdg=180, on_ground=False,
                             engines_running=True, parking_brake=False, fuel_lbs=60000, weight_lbs=500000, agl_ft=34000, gear_down=False, flaps=0.0, g=1.0))
    return rec
check("a steady cruise has no jumps", cruise().position_jumps == 0)
r = cruise(stall_at=100, stall_s=5)
check("a 5-second stall that catches up (0.6 nm in one sample) is not a jump", r.position_jumps == 0, r.position_jumps)
r = cruise(stall_at=100, stall_s=9)
check("nor a 9-second one", r.position_jumps == 0, r.position_jumps)
r = cruise(teleport_at=100)
check("a real 20 nm jump is still flagged", r.position_jumps == 1, r.position_jumps)
print("\nPOSITION STALL TEST " + ("PASSED" if not failures else f"FAILED: {failures}"))
sys.exit(1 if failures else 0)
