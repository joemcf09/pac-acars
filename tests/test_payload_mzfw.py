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
A._DOW_CACHE[(CODE, "")] = (9e12, None)
check("without SimBrief history, the mission is unchanged", A.fit_mission(big, CODE).get("weight_cap") is None)

# PAC pilots' plans weigh the 737 at 87,400 lb: 52,800 lb would be ZFW 140,200
A._DOW_CACHE[(CODE, "")] = (9e12, {"dow": 87400, "flights": 25})
m = A.fit_mission(big, CODE)
check("the payload is cut to what fits under MZFW", m["payload_lbs"] == (mzfw - 87400) // 100 * 100 and m["weight_cap"]["from_lbs"] <= 74000, m.get("weight_cap"))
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

# Rayman's PMDG 737-800BCF: about 4,500 lb heavier empty than SimBrief's generic 737-800. Once a pilot has 3 plans on
# a type, the load sheet weighs the aircraft as their own SimBrief airframe does.
import json, time  # noqa: E402
from statistics import median  # noqa: E402
A._DOW_CACHE.clear()
with A.db() as con:
    for i in range(6):   # the fleet: generic airframes at 87,400 lb
        con.execute("INSERT INTO pireps (filed_at, flight_number, aircraft, dep, arr, demo, pilot_id, review_status, detail) VALUES (?,?,?,?,?,0,?,?,?)",
                    (time.time() - 9000 - i, f"F{i}", CODE, "KCVG", "KMIA", f"PAC00{50 + i}", "Accepted", json.dumps({"ofp": {"zfw_lbs": 87400 + 40000, "payload_lbs": 40000}})))
    for i in range(3):   # PAC0001 flies the PMDG: 91,900 lb empty
        con.execute("INSERT INTO pireps (filed_at, flight_number, aircraft, dep, arr, demo, pilot_id, review_status, detail) VALUES (?,?,?,?,?,0,?,?,?)",
                    (time.time() - 100 - i, f"P{i}", CODE, "PANC", "KSEA", "PAC0001", "Accepted", json.dumps({"ofp": {"zfw_lbs": 91900 + 38000, "payload_lbs": 38000}})))
mine, other = A.learned_dow(CODE, "PAC0001"), A.learned_dow(CODE, "PAC0099")
check("a pilot with 3 plans on the type gets their own airframe's empty weight", mine and mine["dow"] == 91900 and mine["mine"], mine)
check("everyone else keeps the fleet figure", other and other["dow"] < 91000 and not other["mine"], other)
check("with 2 plans it's still the fleet figure", A._learned_dow(CODE, "PAC0050") is None and A.learned_dow(CODE, "PAC0050")["mine"] is False)
r2 = c.post("/api/plan/loadsheet", json={"mission_id": route["id"], "aircraft": CODE}).json
z2 = next(x for x in r2["checks"] if x["code"] == "MZFW")
check("the signed-in PMDG pilot's load sheet uses 91,900 lb and stays under MZFW", r2["loadsheet"]["dow"] == 91900 and z2["ok"] and r2["dow_source"].get("mine"), (r2["loadsheet"]["dow"], z2, r2["dow_source"]))
if route.get("payload_lbs", 0) > mzfw - 91900:
    check("so the load is cut to what the PMDG can take", r2["weight_cap"]["lbs"] == (mzfw - 91900) // 100 * 100 and r2["weight_cap"]["mine"], r2.get("weight_cap"))

with A.db() as con:
    con.execute("SAVEPOINT dow_history")
    con.execute("DELETE FROM pireps WHERE aircraft=?", (CODE,))
    for index in range(70):
        weight = 88000 + index * 50 if index < 45 else 0
        con.execute("""INSERT INTO pireps (aircraft, filed_at, demo, review_status, detail) VALUES (?, ?, 0, ?, ?)""",
                    (CODE, index, "Accepted" if index % 2 else "Pending",
                     json.dumps({"ofp": {"zfw_lbs": weight, "payload_lbs": 0}})))
    con.execute("INSERT INTO pireps (aircraft, filed_at, demo, detail) VALUES (?, 80, 1, 'legacy bad JSON')", (CODE,))

    def legacy_weight():
        rows = con.execute("""SELECT json_extract(detail, '$.ofp.zfw_lbs') AS zfw
            FROM pireps WHERE id IN (SELECT id FROM pireps WHERE aircraft=? AND demo=0 AND detail IS NOT NULL
                ORDER BY filed_at DESC LIMIT 60) ORDER BY filed_at DESC""", (CODE,)).fetchall()
        weights = [row["zfw"] for row in rows if row["zfw"]][:25]
        return {"dow": round(median(weights)), "flights": len(weights), "mine": False}

    for case in ("distinct dates", "cutoff tie", "tied valid weights", "null dates"):
        if case == "cutoff tie":
            con.execute("UPDATE pireps SET filed_at=10 WHERE aircraft=? AND filed_at IN (9,10)", (CODE,))
        elif case == "tied valid weights":
            con.execute("UPDATE pireps SET filed_at=30 WHERE aircraft=? AND filed_at BETWEEN 20 AND 34", (CODE,))
        elif case == "null dates":
            con.execute("UPDATE pireps SET filed_at=NULL WHERE aircraft=? AND filed_at>50", (CODE,))
        expected = legacy_weight()
        actual = A._learned_dow(CODE, "", con=con, fresh=True)
        check(f"fleet DOW preserves its historical cutoff with {case}", actual == expected, (actual, expected))
    con.execute("ROLLBACK TO dow_history")
    con.execute("RELEASE dow_history")

# the suggested cruise level comes down with weight (his FL370 at about 163,000 lb gave him the stick shaker)
fl_heavy, why = A.suggest_cruise(CODE, 1305, 120, 162800)
fl_light, _ = A.suggest_cruise(CODE, 1305, 120, 120000)
check("a heavy 737 isn't sent to FL370", fl_heavy <= 330 and "take-off weight" in why, (fl_heavy, why))
check("a light one still is", fl_light == 370, fl_light)
check("no weight known: as before", A.suggest_cruise(CODE, 1305, 120)[0] == 370)
est = A.plan_estimate(dict(route, payload_lbs=50000), CODE)
check("the planning estimate works the take-off weight out", est.get("est_tow_lbs") and est["est_tow_lbs"] > 130000, est.get("est_tow_lbs"))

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
