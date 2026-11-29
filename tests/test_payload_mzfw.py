"""A full max payload must not put the flight over its max zero fuel weight. The published max payload assumes a light
aircraft; the load sheet weighs it as PAC pilots' SimBrief plans do, so the payload is cut to fit MZFW.
(Reported by Rayman: a 737-800BCF loaded 52,800 lb of seafood over a 87,400 lb aircraft, ZFW 140,200 / MZFW 138,300.)
Run from the PAC folder: python tests/test_payload_mzfw.py"""
import os, shutil, subprocess, sys, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
if len(sys.argv) == 1:
    with tempfile.TemporaryDirectory(prefix="pac-mzfw-") as temp:
        data = Path(temp) / "data"; data.mkdir()
        shutil.copy2(ROOT / "data" / "runways.json", data / "runways.json")
        sys.exit(subprocess.run([sys.executable, __file__, "--isolated"], cwd=ROOT, env=dict(os.environ, PAC_DATA_DIR=str(data))).returncode)
sys.path.insert(0, str(ROOT))
import app as A, dispatch  # noqa: E402

failures = []
def check(name, cond, detail=""):
    print(("  ok  " if cond else "  FAIL ") + name + ("" if cond else f" · {detail}"))
    if not cond: failures.append(name)

c = A.app.test_client()
c.post("/api/auth/setup", json={"password": "Mzfw-Test-1"})
c.post("/api/settings", json={"enforce_pilot_location": False, "enforce_airframes": False, "enforce_ranks": False,
                              "require_type_ratings": False, "require_release_signature": False, "cargo_orders_enabled": False})
CODE = "B738F"
mzfw, maxpl = dispatch.LIMITS[CODE][0], A.FLEET[CODE]["max_payload_lbs"]
route = next(r for r in A.ROUTES.values() if CODE in r.get("aircraft", []) and r.get("category") == "Scheduled")
big = dict(route, payload_lbs=74000)

# no learned weight yet: published figures, nothing changes
A._DOW_CACHE[CODE] = (9e12, None)
check("without SimBrief history, the mission is unchanged", A.fit_mission(big, CODE).get("weight_cap") is None)

# PAC pilots' plans weigh the 737 at 87,400 lb: 52,800 lb would be ZFW 140,200
A._DOW_CACHE[CODE] = (9e12, {"dow": 87400, "flights": 25})
m = A.fit_mission(big, CODE)
check("the payload is cut to what fits under MZFW", m["payload_lbs"] == mzfw - 87400 and m["weight_cap"]["from_lbs"] <= 74000, m.get("weight_cap"))
check("the original mission isn't changed", big["payload_lbs"] == 74000)
small = dict(route, payload_lbs=20000)
check("a light load is left alone", A.fit_mission(small, CODE) is small or A.fit_mission(small, CODE).get("weight_cap") is None)
check("ferries are left alone", A.fit_mission(dict(big, category="Ferry"), CODE).get("weight_cap") is None)

r = c.post("/api/plan/loadsheet", json={"mission_id": route["id"], "aircraft": CODE}).json
zfw = next(x for x in r["checks"] if x["code"] == "MZFW")
print("   loadsheet:", r["loadsheet"]["dow"], "+", r["loadsheet"]["payload"], "=", zfw["value"], "/", zfw["limit"], "| requested", r["payload_requested"], "| cap", r.get("weight_cap"))
check("the load sheet stays under MZFW", zfw["ok"], zfw)
if route.get("payload_lbs", 0) > mzfw - 87400:
    check("and says why the load was cut", r.get("weight_cap") and r["weight_cap"]["mzfw_lbs"] == mzfw, r.get("weight_cap"))

# transfer cargo goes into leftover positions; the whole load is then balanced again (Rayman's forward-heavy 737)
import copy, wb  # noqa: E402
bk = {"mission": dict(route, payload_lbs=30000), "aircraft": CODE, "flight_number": "T1", "requested_at": 1, "manifest_seed": "PRE|t"}
d = dispatch.generate(bk, A.FLEET, {"name": "T"})
check("generate records the load-control figures", bool(d.get("load_control")), d.keys())
lc = d["load_control"]
mains = sorted(p["pos"] for p in d["positions"] if p["pos"] in lc["movable"])
fwd = [s for s in lc["movable"]][:len(mains)]
bad = copy.deepcopy(d); remap = dict(zip(mains, fwd))
for p in bad["positions"]: p["pos"] = remap.get(p["pos"], p["pos"])
for sh in bad.get("shipments") or []: sh["units"] = [remap.get(u, u) for u in sh.get("units") or []]
cg = lambda x: wb.balance(CODE, x["positions"], lc["dow"], lc["tof"], lc["trip"])["phases"][1]["pct_mac"]
before = cg(bad); dispatch._rebalance(bad); after = cg(bad)
print(f"   takeoff CG: everything forward {before}% MAC -> rebalanced {after}% MAC")
check("rebalancing moves a forward-heavy load toward the target", abs(after - 24) < abs(before - 24) or abs(after - 24) < 3, (before, after))
check("no unit is lost or doubled up", sorted(p["weight_lbs"] for p in bad["positions"]) == sorted(p["weight_lbs"] for p in d["positions"])
      and len({p["pos"] for p in bad["positions"]}) == len(bad["positions"]))
check("shipments follow their units", all(set(sh.get("units") or []) <= {p["pos"] for p in bad["positions"]} for sh in bad.get("shipments") or []))
print("\nPAYLOAD MZFW TEST " + ("PASSED" if not failures else f"FAILED: {failures}"))
sys.exit(1 if failures else 0)
