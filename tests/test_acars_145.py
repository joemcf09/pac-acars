"""PAC ACARS 1.4.5: gear read from each leg (no false GEAR UP on the PMDG 737), speed only judged at 500 ft, the
weight check before take-off, fuel checks against the OFP's own fuel at the nearest fix, and a
quieter printer (no repeated loadsheet summary, no "no last-minute changes" in cruise).

Run from the PAC folder:   python tests/test_acars_145.py
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import acars_core  # noqa: E402
import dispatch  # noqa: E402
import sim_sources  # noqa: E402
import tracker  # noqa: E402
from sim_sources import Telemetry, msfs_gear_down  # noqa: E402

failures = []


def check(name, cond, detail=""):
    print(("  ok   " if cond else "  FAIL ") + name + ("" if cond else f" · {detail}"))
    if not cond:
        failures.append(name)


print("Gear")
check("PMDG: handle and total extension read up, every leg down: down", msfs_gear_down(0.0, 0.0, (1.0, 1.0, 1.0)))
check("standard aircraft: handle down", msfs_gear_down(1.0, None))
check("total extension down", msfs_gear_down(0.0, 100.0))
check("all up: up", not msfs_gear_down(0.0, 0.0, (0.0, 0.0, 0.0)))
check("a leg still travelling: not yet down by the legs", not msfs_gear_down(0.0, 0.0, (1.0, 0.6, 1.0)))
check("no gear data at all: never a gear-up warning", msfs_gear_down(None, None, (None, None, None)))
check("each leg is read in MSFS", all(k in sim_sources.MSFSSource.VARS for k in ("gear_c", "gear_l", "gear_r"))
      if hasattr(sim_sources, "MSFSSource") else any("GEAR LEFT POSITION" in str(v) for v in vars(sim_sources).values()))

print("Approach gates")
apt = {"icao": "KCVG", "lat": 39.0488, "lon": -84.6678}
r = tracker.FlightRecorder({"practice": True, "flight_number": "PRACTICE", "aircraft": "", "mission": {"origin": apt, "destination": apt}})
clock, lat = [1000.0], [39.03]


def step(rec, agl, ias, vs, ground, gear=True, brake=False, gs=None, flaps=0.5):
    clock[0] += 0.5
    lat[0] += 0.0001
    rec.update(Telemetry(t=clock[0], lat=lat[0], lon=-84.66, alt_ft=900 + agl, agl_ft=agl, ias=ias, gs=ias if gs is None else gs, vs_fpm=vs,
                         hdg=0, on_ground=ground, engines_running=True, parking_brake=brake, fuel_lbs=20000, weight_lbs=150000,
                         gear_down=gear, flaps=flaps, g=1.0, beacon=True, landing_lights=True, strobe=True, bank=0))


for _ in range(10):
    step(r, 0, 0, 0, True, brake=True, gs=0)
for i in range(40):
    step(r, 0, 60 + i * 3, 0, True)
for i in range(60):
    step(r, 5 + i * 20, 160, 1500, False)
for i in range(120):
    step(r, 1200, 160, 0, False)
# a normal final: slowing steadily from 160 to 140 kt through 1,000 ft, 700 fpm, gear and flaps out
for i in range(80):
    step(r, 1200 - i * 15, max(140, 160 - i * 0.6), -700, False)
texts = [m["text"] for m in r.messages]
check("slowing to approach speed through 1,000 ft is stable", "STABLE AT 1000FT" in texts and not any("UNSTABLE" in t for t in texts), texts[-12:])

print("Weight check before take-off")
O = {"icao": "PANC", "lat": 61.17, "lon": -149.99, "elevation": 150}
D = {"icao": "CYEG", "lat": 53.31, "lon": -113.58, "elevation": 2373}
bk = {"flight_number": "PAC2202", "aircraft": "B738F", "requested_at": 1,
      "aircraft_info": {"icao": "B738", "mtow_lbs": 174200, "mzfw_lbs": 131375},
      "ofp": {"zfw_lbs": 131375, "trip_fuel_lbs": 15958, "block_fuel_lbs": 23700, "taxi_fuel_lbs": 500, "distance_nm": 1289, "origin": O, "destination": D},
      "mission": {"origin": O, "destination": D, "payload_lbs": 44000}}
w = tracker.FlightRecorder(bk)
c2 = [2000.0]


def ramp(rec, weight, fuel=23700, secs=40, *, weights_available=True):
    for _ in range(int(secs * 2)):
        c2[0] += 0.5
        rec.update(Telemetry(t=c2[0], lat=61.17, lon=-149.99, alt_ft=150, agl_ft=0, ias=0, gs=0, vs_fpm=0, hdg=70, on_ground=True,
                             engines_running=False, parking_brake=True, fuel_lbs=fuel, weight_lbs=weight, gear_down=True, flaps=0, g=1.0,
                             weights_available=weights_available))


def passed(rec):
    return [m for m in rec.messages if m["text"] == "PAC LOAD CONTROL  Weight check passed"]


ramp(w, 131375 + 23700)
check("loaded as planned: no alarm or pass message", not w.status()["weight_alarm"] and not passed(w)
      and not any("WEIGHT CHECK" in m["text"] for m in w.messages))
w2 = tracker.FlightRecorder(dict(bk))
ramp(w2, 131375 + 23700 + 6000, fuel=29700)
check("extra fuel alone never sets it off", not w2.status()["weight_alarm"])
w3 = tracker.FlightRecorder(dict(bk))
ramp(w3, 131375 + 39000 + 23700, secs=10)
check("not before the reading has held 30 s (the loader is still working)", not w3.status()["weight_alarm"])
ramp(w3, 131375 + 39000 + 23700, secs=30)
wa = w3.status()["weight_alarm"]
check("a duplicate load that exceeds MZFW gets a structural warning", wa and wa["kind"] == "mzfw" and wa["over"] == 39000, wa)
msgs = [m for m in w3.messages if "WEIGHT CHECK" in m["text"]]
check("and once in the printer, as an uplink", len(msgs) == 1 and msgs[0]["kind"] == "ul" and "MAX ZERO FUEL WEIGHT" in msgs[0]["text"], msgs)
ramp(w3, 131375, fuel=0, secs=5, weights_available=False)
check("unavailable fuel cannot confirm a pass", not w3.status()["weight_alarm"] and not passed(w3))
w3 = tracker.FlightRecorder.from_export(w3.booking, w3.export())
ramp(w3, 131375 + 23700, secs=5)
passes = passed(w3)
check("the recovered check prints one company uplink", not w3.status()["weight_alarm"] and len(passes) == 1
      and passes[0]["kind"] == "ul" and passes[0]["id"] == w3.communications_pending[-1]["id"], passes)
ramp(w3, 131375 + 23700, secs=5)
check("continuing good samples leave the pass message alone", passed(w3) == passes)
ramp(w3, 131375 + 39000 + 23700)
check("a new active warning does not print an early pass", w3.status()["weight_alarm"] and passed(w3) == passes)
ramp(w3, 131375 + 23700, secs=5)
check("a later warning can be resolved once on its own", len(passed(w3)) == 2)
w4 = tracker.FlightRecorder({**bk, "ofp": {**bk["ofp"], "zfw_lbs": None}})
ramp(w4, 134000 + 23700)
check("without a loadsheet ZFW, the max zero fuel weight still guards", (w4.status()["weight_alarm"] or {}).get("kind") == "mzfw", w4.status()["weight_alarm"])
w4._weight_check(w4.last, w4.last.t, "TAKEOFF")
ramp(w4, 131375 + 23700, secs=5)
check("leaving the weight check phases cannot confirm a pass", not w4.status()["weight_alarm"] and not passed(w4))
w5 = tracker.FlightRecorder({**bk, "ofp": {**bk["ofp"], "zfw_lbs": 112154}})
ramp(w5, 125000 + 23700)
ramp(w5, 125000 + 23700, fuel=125000 + 23700, secs=5)
check("invalid telemetry clears the banner silently", not w5.status()["weight_alarm"] and not passed(w5))
plan = w5.booking.pop("ofp")
ramp(w5, 112154 + 23700, secs=5)
check("removing the plan cannot resolve a plan warning", not passed(w5))
w5.booking["ofp"] = plan
ramp(w5, 112154 + 23700, secs=5)
check("agreeing with the restored plan confirms the pass", len(passed(w5)) == 1)
check("the 737's max zero fuel weight is PMDG's", dispatch.LIMITS["B738F"][0] == 131375)

print("Fuel check against the plan's own fuel")
plan = [[61.0, -148.0, 21500], [60.4, -146.1, 19800], [55.0, -117.5, 9000]]
check("nearest fix's planned fuel", tracker.fuel_plan_at(plan, 60.42, -146.07) == 19800)
check("no fuel plan: none", tracker.fuel_plan_at(None, 60, -146) is None and tracker.fuel_plan_at([], 60, -146) is None)
f = tracker.FlightRecorder({**bk, "ofp": {**bk["ofp"], "fuel_plan": plan}})
f.phase = "CLIMB"
c2[0] += 1
f.update(Telemetry(t=c2[0], lat=60.42, lon=-146.07, alt_ft=32900, agl_ft=32800, ias=270, gs=468, vs_fpm=500, hdg=110, on_ground=False,
                   engines_running=True, parking_brake=False, fuel_lbs=19632, weight_lbs=151000, gear_down=False, flaps=0, g=1.0))
f.phase = "CRUISE"
c2[0] += 1
f.update(Telemetry(t=c2[0], lat=60.42, lon=-146.07, alt_ft=33000, agl_ft=32900, ias=270, gs=468, vs_fpm=0, hdg=110, on_ground=False,
                   engines_running=True, parking_brake=False, fuel_lbs=19632, weight_lbs=151000, gear_down=False, flaps=0, g=1.0))
fc = [m["text"] for m in f.messages if m["text"].startswith("FUEL CHECK TOC")]
check("top of climb on plan reads on plan (not 1,700 lb short)", fc and "ON PLAN" in fc[0], fc)

print("Printer")
src = (ROOT / "acars_core.py").read_text(encoding="utf-8") + (ROOT / "tracker.py").read_text(encoding="utf-8")
check("no one-line loadsheet summary at pushback", "PAC OCC  LOADSHEET FINAL" not in src)
check("no 'final load figures confirmed' in cruise", "FINAL LOAD FIGURES CONFIRMED" not in src)

print("Logbook: planned versus actual")
import debrief  # noqa: E402
ofp = {"ldw_lbs": 138617, "reserve_fuel_lbs": 2332, "block_fuel_lbs": 23700, "trip_fuel_lbs": 15958, "taxi_fuel_lbs": 500}


class Rec:
    fuel = {"on": 7604}


pirep = {"status": "Delivered", "block_min": 191, "target_block_min": 199, "planned_trip_lbs": 15958, "trip_burn_lbs": 15572,
         "payload_lbs": 42000, "mission_payload_lbs": 42000, "landing_weight_lbs": 137212, "mlw_lbs": 146300, "oooi": {}}
rows = {r["what"]: r for r in debrief.build(pirep, {"mission": {"payload_lbs": 42000}, "ofp": ofp, "aircraft": "B738F"}, Rec())["planned_actual"]}
lw = rows.get("Landing weight (max 146,300)") or {}
check("landing weight against the planned 138,617, within the 146,300 max", lw.get("planned") == "138,617" and lw.get("variance") == "-1,405" and lw.get("ok"), rows)
fa = rows.get("Fuel at touchdown (min. reserve 2,332)") or {}
check("fuel at touchdown against the planned 7,242 arrival fuel", fa.get("planned") == "7,242" and fa.get("variance") == "+362" and fa.get("ok"), fa)

print()
if failures:
    print(f"ACARS 1.4.5 TESTS FAILED: {len(failures)}")
    sys.exit(1)
print("ACARS 1.4.5 TESTS PASSED")
