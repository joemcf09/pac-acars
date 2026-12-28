"""Heritage aircraft: a retired type a pilot may fly in place of a modern type (the Felis 747-200F on a 747-400F/-8F
flight, the 737-300SF on a 737-800BCF flight).

The pilot books a real tail of the modern type: it gets the hours, wear and new position. The flight itself is planned,
loaded and logged as the heritage aircraft, within its own weight, fuel and runway limits, so PAC ACARS's weight check
and the learned empty weights stay true to what's loaded in the sim. Only on ordinary line flying.
Run from the PAC folder: python tests/test_heritage_aircraft.py"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
if len(sys.argv) == 1:
    with tempfile.TemporaryDirectory(prefix="pac-heritage-") as temp:
        data = Path(temp) / "data"; data.mkdir()
        shutil.copy2(ROOT / "data" / "runways.json", data / "runways.json")
        sys.exit(subprocess.run([sys.executable, __file__, "--isolated"], cwd=ROOT, env=dict(os.environ, PAC_DATA_DIR=str(data))).returncode)
sys.path.insert(0, str(ROOT))
import analysis  # noqa: E402
import app as A  # noqa: E402
from flightgen import fly  # noqa: E402
from tracker import FlightRecorder  # noqa: E402

fails = []
def check(name, ok, got=None):
    print(("  ok   " if ok else "  FAIL ") + name + ("" if ok else f"  [{got!r}]"))
    if not ok:
        fails.append(name)

staff = A.app.test_client()
staff.post("/api/auth/setup", json={"password": "Admin-Pass-123456"})
staff.post("/api/settings", json={"enforce_ranks": False, "enforce_pilot_location": False, "enforce_airframes": True,
                                 "require_release_signature": False, "require_type_ratings": False})
pub = A.app.test_client()
pub.post("/api/applications", json={"name": "T", "email": "t@x.com", "country": "US", "simulator": "MSFS", "hub": "KCVG",
                                    "experience": "x", "motivation": "c", "handbook": True, "agree": True, "read_handbook": True})
aid = [a for a in staff.get("/api/staff/overview").json["applications"] if a["status"] == "Pending"][0]["id"]
pid = staff.post(f"/api/staff/applications/{aid}", json={"action": "approve"}).json["pilot_id"]
tok = staff.post(f"/api/staff/pilots/{pid}/signin-link").json["link"].split("set-password=")[1]
c = A.app.test_client()
c.post("/api/auth/accept", json={"token": tok, "password": "Pilot-Pass-123456"})

def tail(reg):
    return [f for f in staff.get("/api/staff/airframes").json["airframes"] if f["reg"] == reg][0]

print("Staff make the 737-300SF a heritage aircraft for the 737-800")
r = staff.post("/api/staff/fleet-types/B733F/heritage", json={"heritage_for": ["B738F"]})
check("saved", r.status_code == 200 and r.json["heritage_for"] == ["B738F"], r.get_json())
check("it's retired, with the type it stands in for", A.FLEET["B733F"]["retired"] and A.heritage_types("B733F") == ["B738F"])
check("only active types can be stood in for",
      staff.post("/api/staff/fleet-types/B733F/heritage", json={"heritage_for": ["NOPE1"]}).status_code == 400)
check("not itself", staff.post("/api/staff/fleet-types/B733F/heritage", json={"heritage_for": ["B733F"]}).status_code == 400)
row = [t for t in staff.get("/api/staff/fleet-types").json["types"] if t["code"] == "B733F"][0]
check("the staff list shows it", row["retired"] and row["heritage_for"] == ["B738F"], row)

print("Booking a 737-800 flight as the 737-300SF, on a real 737-800 tail")
STL = {"mission_id": "PAC1029", "aircraft": "B733F", "airframe": "N738PC"}   # KCVG-KSTL, 267 nm, 41,500 lb
r = c.post("/api/booking", json=STL)
check("booked", r.status_code == 200, r.get_json())
b = r.get_json() or {}
check("the flight is the 733 (planned, loaded and logged as one)", b.get("aircraft") == "B733F", b.get("aircraft"))
check("on the 737-800 tail", b.get("airframe") == "N738PC" and b.get("heritage") == {"tail_type": "B738F"}, (b.get("airframe"), b.get("heritage")))
cap = A.FLEET["B733F"]["max_payload_lbs"]
loaded = ((b.get("dispatch") or {}).get("totals") or {}).get("weight_lbs", 99999)
check(f"the load sheet carries only what a 733 lifts (route has 41,500 lb, 733 max {cap:,}): {loaded:,} lb", 0 < loaded <= cap, loaded)
check("the load sheet is laid out for the 733", (b.get("dispatch") or {}).get("aircraft") == "B733F" or
      "737-300" in str((b.get("dispatch") or {}).get("aircraft_name")), {k: (b.get("dispatch") or {}).get(k) for k in ("aircraft", "aircraft_name")})
check("the 737-800 tail is reserved", tail("N738PC")["status"] == "Booked", tail("N738PC")["status"])
check("tail_type() names the real tail's type", A.tail_type(b) == "B738F")
c.delete("/api/booking")
check("cancelling releases the tail", tail("N738PC")["status"] == "Available", tail("N738PC")["status"])

print("Flying and filing it: the 733 is logged, the 737-800 tail does the work")
before = tail("N738PC")
r = c.post("/api/booking", json=STL)
check("booked again", r.status_code == 200, r.get_json())
b = r.get_json() or {}
rw = analysis.runways(A.DATA)
c.post("/api/acars/app/start", json={"source": "MSFS", "requested_at": b["requested_at"]})
rec = FlightRecorder(b)
for smp in fly("KCVG", rw["KCVG"][0][0], "KSTL", rw["KSTL"][0][0], td_fpm=-160):
    rec.update(smp)
c.post("/api/acars/app/complete", json={"record": rec.export(), "requested_at": b["requested_at"], "source": "MSFS"})
filed = c.post("/api/pirep", json={"remarks": "heritage"})
pr = filed.get_json() or {}
check("filed", filed.status_code == 200 and pr.get("id"), (filed.status_code, pr.get("error")))
with A.db() as con:
    row = con.execute("SELECT aircraft, registration, detail FROM pireps WHERE id=?", (pr.get("id"),)).fetchone()
detail = A.json.loads(row["detail"]) if row else {}
check("the PIREP's aircraft is the 733 actually flown (learned weights stay true)", row and row["aircraft"] == "B733F", row and row["aircraft"])
check("it carries the 737-800 tail's registration", row and row["registration"] == "N738PC", row and row["registration"])
check("the saved record keeps both identities",
      (detail.get("heritage") or {}).get("type") == "B733F" and detail["heritage"].get("tail_type") == "B738F"
      and detail["heritage"].get("tail") == "N738PC", detail.get("heritage"))
check("and reads 'Boeing 737-800... (Heritage: Boeing 737-300SF)'",
      (detail.get("aircraft_name") or "").startswith(A.FLEET["B738F"]["name"]) and "(Heritage: Boeing 737-300SF)" in detail["aircraft_name"],
      detail.get("aircraft_name"))
after = tail("N738PC")
check("the 737-800 tail moved to KSTL", after["location"] == "KSTL", after["location"])
check("it logged the flight hours and a cycle", after["hours"] > before["hours"] and after.get("cycles", 1) >= (before.get("cycles") or 0) + 1,
      (before["hours"], after["hours"], before.get("cycles"), after.get("cycles")))
check("and is back in service", after["status"] == "Available", after["status"])
again = c.post("/api/pirep", json={"remarks": "heritage again"})
check("filing twice is refused", again.status_code >= 400, again.status_code)
check("and adds no second set of hours", tail("N738PC")["hours"] == after["hours"], (after["hours"], tail("N738PC")["hours"]))
with A.db() as con:
    con.execute("UPDATE airframes SET location='KCVG' WHERE reg='N738PC'")   # put it back for the checks below

print("A heritage flight always needs a real tail")
staff.post("/api/settings", json={"enforce_airframes": False})
r = c.post("/api/booking", json={"mission_id": "PAC1029", "aircraft": "B733F"})
check("even with the airframe rule off", r.status_code == 400 and "needs a" in r.json["error"], r.get_json())
staff.post("/api/settings", json={"enforce_airframes": True})

print("Where a heritage aircraft can't go")
r = c.post("/api/booking", json={"mission_id": "PAC1001", "aircraft": "B733F", "airframe": "N738PC"})   # KCVG-KLAX
check("a feasible sector beyond nominal range remains bookable", r.status_code == 200 and r.json["performance_plan"]["range_advisory"], r.get_json())
c.delete("/api/booking")
r = c.post("/api/booking", json={"mission_id": "PAC1029", "aircraft": "B733F", "airframe": "N757PC"})
check("only on a tail of a type it stands in for", r.status_code == 400 and "flies in place of" in r.json["error"], r.get_json())
m = dict(A.ROUTES["PAC1029"])
for k, kind in (("tour", "tours"), ("rotation", "rotations"), ("contract", "partner contracts"), ("charter", "charters"),
                ("gravel_kit", "gravel strips"), ("training", "training flights"), ("type_checkride", "checkrides")):
    why = A.heritage_problem(dict(m, **{k: "x"}), "B733F", "B738F")
    check(f"not on {kind}", kind in why, why)
check("fine on ordinary line flying", A.heritage_problem(m, "B733F", "B738F") == "")
short = dict(m, destination=dict(m["destination"], icao="KCVG"))
A.FLEET["B733F"]["min_rwy_ft"], keep = 99000, A.FLEET["B733F"]["min_rwy_ft"]
check("not where the runway is too short", "too short" in A.heritage_problem(short, "B733F", "B738F"))
A.FLEET["B733F"]["min_rwy_ft"] = keep

print("An ordinary retired type still can't be booked")
staff.post("/api/staff/fleet-types/B722F/retire", json={"retired": True})
r = c.post("/api/booking", json={"mission_id": "PAC1029", "aircraft": "B722F", "airframe": "N600PC"})
check("refused", r.status_code == 400 and "retired" in r.json["error"], r.get_json())

print("Undoing it")
staff.post("/api/staff/fleet-types/B733F/heritage", json={"heritage_for": []})
check("an empty list makes it an ordinary retired type", A.FLEET["B733F"]["retired"] and A.heritage_types("B733F") == [])
check("and it can't be booked", c.post("/api/booking", json=STL).status_code == 400)
staff.post("/api/staff/fleet-types/B733F/retire", json={"retired": False})
check("restoring it clears the heritage setting", not A.FLEET["B733F"]["retired"] and A.FLEET["B733F"].get("heritage_for") == [])

print("\n" + ("HERITAGE AIRCRAFT TESTS PASSED" if not fails else f"{len(fails)} FAILED: {fails}"))
sys.exit(1 if fails else 0)
