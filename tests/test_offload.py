"""Leave units behind (load sheet › Cargo manifest › Leave). Asked for by Rayman: "just make it so we can click a box
and delete it". The units come off the load sheet and the release, the rest is balanced again, and the weight left
behind waits in the warehouse at the origin when the flight is filed.
Run from the PAC folder: python tests/test_offload.py"""
import copy, json, os, shutil, subprocess, sys, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
if len(sys.argv) == 1:
    with tempfile.TemporaryDirectory(prefix="pac-offload-") as temp:
        data = Path(temp) / "data"; data.mkdir()
        shutil.copy2(ROOT / "data" / "runways.json", data / "runways.json")
        sys.exit(subprocess.run([sys.executable, __file__, "--isolated"], cwd=ROOT, env=dict(os.environ, PAC_DATA_DIR=str(data))).returncode)
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "tests"))
import dispatch  # noqa: E402

failures = []
def check(name, cond, detail=""):
    print(("  ok  " if cond else "  FAIL ") + name + ("" if cond else f" · {detail}"))
    if not cond: failures.append(name)

# ------------------------------------------------------------------ unit: dispatch.offload
import app as A  # noqa: E402
CODE = "B738F"
route = next(r for r in A.ROUTES.values() if CODE in r.get("aircraft", []) and r.get("category") == "Scheduled")
bk = {"mission": dict(route, payload_lbs=40000), "aircraft": CODE, "flight_number": "T1", "requested_at": 1, "manifest_seed": "PRE|off"}
d = dispatch.generate(bk, A.FLEET, {"name": "T"})
units = [dispatch.unit_key(p) for p in d["positions"]]
before_w = d["totals"]["weight_lbs"]
pick = units[:2]
lost_w = sum(p["weight_lbs"] for p in d["positions"] if dispatch.unit_key(p) in pick)
o = dispatch.offload(copy.deepcopy(d), pick + ["NOT-A-UNIT"])
check("the ticked units come off", not any(dispatch.unit_key(p) in pick for p in o["positions"]) and len(o["positions"]) == len(units) - 2)
check("weights follow", o["totals"]["weight_lbs"] == before_w - lost_w and o["weights"]["payload_lbs"] == before_w - lost_w, (o["totals"], lost_w))
check("they're listed as left behind", sorted(x["key"] for x in o["offloaded"]) == sorted(pick))
check("shipments lose those units and their weight", sum(s["weight_lbs"] for s in o["shipments"]) == o["totals"]["weight_lbs"]
      and all(set(s["units"]) <= {p["pos"] for p in o["positions"]} for s in o["shipments"]))
check("no position is used twice after rebalancing", len({p["pos"] for p in o["positions"]}) == len(o["positions"]))
check("the NOTOC only lists units still aboard", all(g["pos"] in {p["pos"] for p in o["positions"]} for g in o.get("dg") or []))
check("everything can't be left behind", len(dispatch.offload(copy.deepcopy(d), units)["positions"]) == len(units))
check("nothing ticked, nothing changes", dispatch.offload(copy.deepcopy(d), [])["positions"] == d["positions"])
ofp_d = copy.deepcopy(d); ofp_d["weights"].update(zfw_lbs=130000, tow_lbs=150000, ldw_lbs=140000)
o2 = dispatch.offload(ofp_d, pick)
check("an OFP's weights drop by what was left", o2["weights"]["zfw_lbs"] == 130000 - lost_w and o2["weights"]["tow_lbs"] == 150000 - lost_w)

bulk = [p for p in d["positions"] if p["unit"] == "BULK"]
if len(bulk) > 1:
    ob = dispatch.offload(copy.deepcopy(d), [dispatch.unit_key(bulk[0])])
    check("bulk loads (all called BULK) are told apart by their hold", len(ob["positions"]) == len(units) - 1)

# ------------------------------------------------------------------ the app: load sheet, booking, filing
import analysis  # noqa: E402
from flightgen import fly  # noqa: E402
from tracker import FlightRecorder  # noqa: E402
c = A.app.test_client()
c.post("/api/auth/setup", json={"password": "Offload-Test-1"})
c.post("/api/settings", json={"enforce_pilot_location": False, "enforce_airframes": False, "enforce_ranks": False,
                              "require_type_ratings": False, "require_release_signature": False, "cargo_orders_enabled": False})
ls = c.post("/api/plan/loadsheet", json={"mission_id": route["id"], "aircraft": CODE}).json
own = [p for p in ls["positions"] if not p["transfer"]]
check("the load sheet marks which units can be left", len(own) >= 2, ls["positions"][:2])
leave = [own[0]["key"], own[-1]["key"]]
left_w = own[0]["weight_lbs"] + own[-1]["weight_lbs"]
ls2 = c.post("/api/plan/loadsheet", json={"mission_id": route["id"], "aircraft": CODE, "seed": ls["seed"], "offload_units": leave}).json
check("same seed, units left: lighter by exactly those units", ls2["totals"]["weight_lbs"] == ls["totals"]["weight_lbs"] - left_w
      and sorted(x["key"] for x in ls2["offloaded"]) == sorted(leave), (ls["totals"], ls2["totals"]))
zfw1 = next(x for x in ls["checks"] if x["code"] == "MZFW")["value"]; zfw2 = next(x for x in ls2["checks"] if x["code"] == "MZFW")["value"]
check("zero fuel weight drops with it", zfw1 - zfw2 == left_w, (zfw1, zfw2, left_w))

c.delete("/api/booking")
b = c.post("/api/booking", json={"mission_id": route["id"], "aircraft": CODE, "manifest_seed": ls["seed"], "zone_ack": True, "offload_units": leave}).json
rel = c.get("/api/dispatch").json
check("the release leaves the same units behind", not any(dispatch.unit_key(p) in leave for p in rel["positions"])
      and rel["totals"]["weight_lbs"] == ls2["totals"]["weight_lbs"], (rel.get("totals"), ls2["totals"]))

rw = analysis.runways(A.DATA)
o_, d_ = route["origin"]["icao"], route["destination"]["icao"]
c.post("/api/acars/app/start", json={"source": "MSFS", "requested_at": b["requested_at"]})
rec = FlightRecorder(b)
for s_ in fly(o_, rw[o_][0][0], d_, rw[d_][0][0], td_fpm=-150):
    rec.update(s_)
c.post("/api/acars/app/complete", json={"record": rec.export(), "requested_at": b["requested_at"], "source": "MSFS"})
filed = c.post("/api/pirep", json={"remarks": "offload"})
check("the flight files", filed.status_code == 200, filed.json)
with A.db() as con:
    rows = con.execute("SELECT gross_weight_lbs, pieces, current_station, status, data FROM cargo_shipments WHERE booking_key LIKE 'RECOVERY:%'").fetchall()
waiting = sum(r["gross_weight_lbs"] for r in rows if r["status"] == "AT_STATION" and r["current_station"] == o_)
cap = (b.get("mission") or {}).get("volume_cap") or (b.get("mission") or {}).get("weight_cap")
expect = left_w if not cap else None
print(f"   left behind {left_w} lb · waiting at {o_}: {waiting} lb in {len(rows)} AWB(s)" + (f" · cap {cap}" if cap else ""))
check("what was left behind waits in the warehouse at the origin", waiting >= left_w if cap else waiting == expect, (waiting, left_w))
check("and it's tagged as split from this flight", rows and all(json.loads(r["data"]).get("recovery_for") for r in rows))
exact = [r for r in rows if json.loads(r["data"]).get("recovery_source_ref", "").startswith("OFFLOAD:")]
check("offloaded physical pieces and units are conserved in the recovery AWBs",
      sum(r["pieces"] for r in exact) == sum(p["pieces"] for p in ls2["offloaded"])
      and sum(r["gross_weight_lbs"] for r in exact) == left_w
      and {p["unit"] for r in exact for p in json.loads(r["data"])["unit_details"]} ==
          {p["unit"] for p in ls2["offloaded"]})
print("\nOFFLOAD TEST " + ("PASSED" if not failures else f"FAILED: {failures}"))
sys.exit(1 if failures else 0)
