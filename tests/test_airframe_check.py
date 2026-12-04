"""SimBrief trims freight to the airframe's Max Cargo Weight without saying so. Airframes built from a passenger 737
template stop at 39,985 lb, so a 48,622 lb load sheet came back as a 39,985 lb OFP (the founder's N738BS, 30 Nov 2026).
Each imported OFP is checked: a short plan with room left under the airframe's max ZFW is a cargo cap (with the
fix), one at its max ZFW is a weight limit. The latest check is kept for My SimBrief setup on the profile.
Run from the PAC folder: python tests/test_airframe_check.py"""
import json, os, shutil, subprocess, sys, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
if len(sys.argv) == 1:
    with tempfile.TemporaryDirectory(prefix="pac-afcheck-") as temp:
        data = Path(temp) / "data"; data.mkdir()
        shutil.copy2(ROOT / "data" / "runways.json", data / "runways.json")
        sys.exit(subprocess.run([sys.executable, __file__, "--isolated"], cwd=ROOT, env=dict(os.environ, PAC_DATA_DIR=str(data))).returncode)
sys.path.insert(0, str(ROOT))
import app as A  # noqa: E402

failures = []
def check(name, cond, detail=""):
    print(("  ok  " if cond else "  FAIL ") + name + ("" if cond else f" · {detail}"))
    if not cond: failures.append(name)

CODE = "B738F"
LIM = A.FLEET[CODE]["max_payload_lbs"]      # PAC's official limit: Boeing's 47,300 lb max structural payload (Dec 2026)
want = 42000

# --- the check itself
def ofp(payload, zfw, max_zfw=138300, oew=87375):
    return {"payload_lbs": payload, "zfw_lbs": zfw, "max_zfw_lbs": max_zfw, "oew_lbs": oew, "registration": "N738BS", "airframe_id": "277074_1793928552652"}
mission = {"payload_lbs": want}
check("the 737's official limit is what the PMDG loader takes", LIM == 44000, LIM)
c = A.airframe_check(ofp(39985, 127360), mission, CODE)
check("a 39,985 lb plan for a 45,000 lb load sheet is a cargo cap", c["status"] == "capped", c)
check("it says how much was left behind", c["short"] == want - 39985 and c["room"] == 10940, c)
check("the fix is the type's limit when that's below max ZFW minus empty weight", c["suggest_max_cargo"] == LIM, c)
check("and the full load fits once it's raised", c["fits"] == want and c["still_short"] == 0, c)
# Rayman, 1 Dec 2026: the box said "set 52,800 (138,300 - 87,375)". It never suggests more than either limit.
r = A.airframe_check(ofp(39985, 127360), {"payload_lbs": 52800}, CODE)
check("the load is held to the type's limit", r["requested"] == LIM and r["suggest_max_cargo"] == LIM and r["still_short"] == 0, r)
r = A.airframe_check(ofp(39985, 96000 + 39985, oew=96000), {"payload_lbs": 52800}, CODE)
check("a heavier airframe gets max ZFW minus its empty weight", r["status"] == "capped" and r["suggest_max_cargo"] == 42300, r)
check("and is told how much fits and how much still won't", r["fits"] == 42300 and r["still_short"] == 1700, r)
check("the full load is ok", A.airframe_check(ofp(want, 87375 + want), mission, CODE)["status"] == "ok")
check("a few pounds short is still ok", A.airframe_check(ofp(want - 200, 87375 + want - 200), mission, CODE)["status"] == "ok")
h = A.airframe_check(ofp(40000, 138000, oew=98000), mission, CODE)
check("short at the airframe's max ZFW is a weight limit, not a cap", h["status"] == "heavy" and h["suggest_max_cargo"] is None, h)
check("without the airframe's limits it only says short", A.airframe_check(ofp(39985, 127360, max_zfw=0), mission, CODE)["status"] == "short")
check("a ferry (no cargo) isn't checked", A.airframe_check(ofp(0, 87375), {"payload_lbs": 0}, CODE) is None)
over = A.airframe_check(ofp(A.FLEET[CODE]["max_payload_lbs"], 87375 + A.FLEET[CODE]["max_payload_lbs"]), {"payload_lbs": 90000}, CODE)
check("a load over the type's max payload is checked against the max payload", over["status"] == "ok" and over["requested"] == A.FLEET[CODE]["max_payload_lbs"], over)

# --- through the import, signed in
cl = A.app.test_client()
cl.post("/api/auth/setup", json={"password": "Afcheck-Test-1"})
cl.post("/api/settings", json={"enforce_pilot_location": False, "enforce_airframes": False, "enforce_ranks": False,
                               "require_type_ratings": False, "cargo_orders_enabled": False})
A._DOW_CACHE[(CODE, "")] = (9e12, None)
route_id, route = next((k, r) for k, r in A.ROUTES.items() if CODE in r.get("aircraft", []) and r.get("category") == "Scheduled"
                       and 30000 < r.get("payload_lbs", 0) <= A.FLEET[CODE]["max_payload_lbs"] - 6000)
need = A.fit_mission(route, CODE)["payload_lbs"]
cap = need - 8000
raw = {"params": {"units": "lbs", "request_id": "1"}, "general": {"route": "DCT", "initial_altitude": "34000", "route_distance": "500"},
       "origin": {"icao_code": route["origin"]["icao"]}, "destination": {"icao_code": route["destination"]["icao"]},
       "aircraft": {"icaocode": "B738", "reg": "N738BS", "name": "PAC B737-800 MSFS", "internal_id": "277074_1793928552652"},
       "weights": {"payload": str(cap), "cargo": str(cap), "oew": "87375", "est_zfw": str(87375 + cap), "max_zfw": "138300",
                   "est_tow": str(87375 + cap + 15000), "max_tow": "174700", "max_ldw": "146300"},
       "fuel": {"plan_ramp": "15000"}, "times": {}}
r = cl.post("/api/ofp/import", json={"mission_id": route_id, "aircraft": CODE, "sim": "MSFS", "raw": json.dumps(raw)}).get_json()
o = r.get("ofp") or {}
check("the OFP keeps the airframe's limits", o.get("max_zfw_lbs") == 138300 and o.get("oew_lbs") == 87375 and o.get("airframe_id") == "277074_1793928552652", o)
check("the import flags the cap", (o.get("airframe_check") or {}).get("status") == "capped", o.get("airframe_check"))
check("the vague warning gives way to the explained one", not any(w.startswith("OFP payload ") for w in r.get("warnings", [])), r.get("warnings"))

s = cl.get("/api/my/simbrief-setup").get_json()
row = next((x for x in s.get("rows", []) if x["code"] == CODE), None)
check("the type shows on My SimBrief setup", row is not None, s)
check("with the check from the last plan", row and row["check"]["status"] == "capped" and row["check"]["sim"] == "MSFS" and row["check"]["reg"] == "N738BS", row)
check("needing a look sorts first", s["rows"][0]["code"] == CODE)

cl.post("/api/my/airframes", json={"type": CODE, "airframes": {"MSFS": "277074_1799999999999"}})
row = next(x for x in cl.get("/api/my/simbrief-setup").get_json()["rows"] if x["code"] == CODE)
check("a replaced airframe asks to be checked again", row["check"].get("stale") is True, row["check"])

raw["weights"].update(payload=str(need), cargo=str(need), est_zfw=str(87375 + need))
raw["aircraft"]["internal_id"] = "277074_1799999999999"
r = cl.post("/api/ofp/import", json={"mission_id": route_id, "aircraft": CODE, "sim": "MSFS", "raw": json.dumps(raw)}).get_json()
row = next(x for x in cl.get("/api/my/simbrief-setup").get_json()["rows"] if x["code"] == CODE)
check("after the fix the row turns good", row["check"]["status"] == "ok" and not row["check"].get("stale"), row["check"])

# ticked transfer freight rides on top, so the plan should carry it too (captaincrazy, 30 Nov: the OFP only had the own load)
real = A.cargo_transfer_selection
A.cargo_transfer_selection = lambda body, m, ac, ofp=None, booking_key=None: ([{"id": "x"}], 5000)
raw["weights"].update(payload=str(need + 5000), cargo=str(need + 5000), est_zfw=str(87375 + need + 5000))
r = cl.post("/api/ofp/import", json={"mission_id": route_id, "aircraft": CODE, "sim": "MSFS", "raw": json.dumps(raw), "cargo_transfer_ids": ["x" * 32]}).get_json()
check("own load plus transfer freight is a full plan", r["ofp"]["airframe_check"]["status"] == "ok" and r["ofp"]["airframe_check"]["requested"] == need + 5000, r["ofp"].get("airframe_check"))
raw["weights"].update(payload=str(need), cargo=str(need), est_zfw=str(87375 + need))
r = cl.post("/api/ofp/import", json={"mission_id": route_id, "aircraft": CODE, "sim": "MSFS", "raw": json.dumps(raw), "cargo_transfer_ids": ["x" * 32]}).get_json()
c2 = r["ofp"]["airframe_check"]
check("a plan without the transfer freight says so, not blaming the airframe", c2["status"] == "no_transfer" and c2["transfer"] == 5000 and c2["short"] == 5000, c2)
row = next(x for x in cl.get("/api/my/simbrief-setup").get_json()["rows"] if x["code"] == CODE)
check("and doesn't mark the airframe on the profile", row["check"]["status"] == "ok", row["check"])
A.cargo_transfer_selection = real

# the check compares against the pilot's real load sheet, not the mission's headline load (Rayman, 1 Dec 2026)
raw["weights"].update(payload=str(cap), cargo=str(cap), est_zfw=str(87375 + cap))
r = cl.post("/api/ofp/import", json={"mission_id": route_id, "aircraft": CODE, "sim": "MSFS", "raw": json.dumps(raw), "loadsheet_lbs": cap + 1500}).get_json()
c3 = r["ofp"]["airframe_check"]
check("a short plan is measured against the load sheet the pilot has", c3["requested"] == cap + 1500 and c3["short"] == 1500 and c3["status"] == "capped", c3)
r = cl.post("/api/ofp/import", json={"mission_id": route_id, "aircraft": CODE, "sim": "MSFS", "raw": json.dumps(raw), "loadsheet_lbs": cap}).get_json()
check("a plan that matches the load sheet is fine, whatever the mission's headline load", r["ofp"]["airframe_check"]["status"] == "ok", r["ofp"]["airframe_check"])
r = cl.post("/api/ofp/import", json={"mission_id": route_id, "aircraft": CODE, "sim": "MSFS", "raw": json.dumps(raw), "loadsheet_lbs": need + 9000}).get_json()
check("a load sheet heavier than the flight allows isn't trusted", r["ofp"]["airframe_check"]["requested"] == need, r["ofp"]["airframe_check"])

# the 737 is flown in both sims: PAC has an official airframe for each (PMDG for MSFS, LevelUp BCF for X-Plane)
row = next(x for x in cl.get("/api/my/simbrief-setup").get_json()["rows"] if x["code"] == CODE)
check("the 737 shows both sims, each with PAC's airframe", row["sims"] == ["MSFS", "X-Plane"] and row["pac_airframe"] == "277074_1796357001463"
      and row["pac_airframe_xp"] == "277074_1796357069427", row)
sheet = cl.get(f"/api/downloads/simbrief/{CODE}.txt").get_data(as_text=True)
check("the downloads sheet lists both airframes", "277074_1796357001463" in sheet and "X-Plane airframe ID      277074_1796357069427" in sheet, sheet[:600])
import app_bundle
js = app_bundle.plain_source()
check("plans pick PAC's airframe for the sim being planned", "pacAirframe(ac) || fl.simbrief_type" in js and 'f.simbrief_airframe_xp) || f.simbrief_airframe' in js)

check("signed out, the setup isn't shown", A.app.test_client().get("/api/my/simbrief-setup").status_code == 401)

print("\nFAILED: " + ", ".join(failures) if failures else "\nAll airframe check tests passed.")
sys.exit(1 if failures else 0)
