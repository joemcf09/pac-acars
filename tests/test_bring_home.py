"""Bring it home: a PAC aircraft left where no PAC flights for its type depart (N740PC at Basel after a charter) gets a
ferry job back to the nearest station that has them, posted each day until someone flies it.
Run from the PAC folder: python tests/test_bring_home.py"""
import json, os, shutil, subprocess, sys, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
if len(sys.argv) == 1:
    with tempfile.TemporaryDirectory(prefix="pac-home-") as temp:
        data = Path(temp) / "data"; data.mkdir()
        shutil.copy2(ROOT / "data" / "runways.json", data / "runways.json")
        sys.exit(subprocess.run([sys.executable, __file__, "--isolated"], cwd=ROOT, env=dict(os.environ, PAC_DATA_DIR=str(data))).returncode)
sys.path.insert(0, str(ROOT))
import app as A  # noqa: E402
import va  # noqa: E402

failures = []
def check(name, cond, detail=""):
    print(("  ok  " if cond else "  FAIL ") + name + ("" if cond else f" · {detail}"))
    if not cond: failures.append(name)

with A.db() as con:
    fr = dict(con.execute("SELECT reg, type, location FROM airframes WHERE status='Available' ORDER BY reg LIMIT 1").fetchone())
    departs = {r["origin"]["icao"] for r in A.ROUTES.values() if fr["type"] in r["aircraft"]}
    check("PAC has scheduled flights for this type somewhere", bool(departs))
    home = fr["location"] if fr["location"] in departs else sorted(departs)[0]
    con.execute("UPDATE airframes SET location=? WHERE reg=?", (home, fr["reg"]))
    before = {f["reg"] for f, _, _ in va.stranded_airframes(con)}
    check("an aircraft at a station with its flights isn't stranded", fr["reg"] not in before)
    con.execute("UPDATE airframes SET location='LFSB' WHERE reg=?", (fr["reg"],))
    found = {f["reg"]: (d, nm) for f, d, nm in va.stranded_airframes(con)}
check("an aircraft at Basel, where PAC doesn't fly its type, is stranded", fr["reg"] in found or "LFSB" in departs, found)
dest, nm = found.get(fr["reg"], (None, 0))
o = A.airport_obj("LFSB")
nearest = min(departs, key=lambda x: A.gc_distance_nm(o["lat"], o["lon"], A.airport_obj(x)["lat"], A.airport_obj(x)["lon"]))
check("it goes to the nearest station with flights for its type", dest == nearest, (dest, nearest))

board = va.refresh_jobs_today()
mine = [j for j in board if j.get("bring_home") and j.get("fixed_airframe") == fr["reg"]]
check("the job board has a Bring it home ferry for it", len(mine) == 1, [j["title"] for j in board if j.get("bring_home")])
j = mine[0] if mine else {}
check("from Basel to that station, no cargo, ferry bonus", j.get("origin", {}).get("icao") == "LFSB" and j.get("destination", {}).get("icao") == dest
      and j.get("payload_lbs") == 0 and j.get("category") == "Ferry" and j.get("ferry_bonus") == va.BRING_HOME_BONUS, j)
check("only for that airframe", j.get("aircraft") == [fr["type"]] and j.get("suggested_airframe") == fr["reg"])
again = va.refresh_jobs_today()
check("it isn't posted twice", sum(1 for x in again if x.get("bring_home") and x.get("fixed_airframe") == fr["reg"]) == 1)
check("no ferry job for it twice on the board", sum(1 for x in again if x.get("fixed_airframe") == fr["reg"] and x.get("job_kind") == "ferry") == 1)
print("\nBRING IT HOME TEST " + ("PASSED" if not failures else f"FAILED: {failures}"))
sys.exit(1 if failures else 0)
