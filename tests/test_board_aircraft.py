"""Mission cards say which recommended types have an aircraft parked at the departure, and where the nearest one is when none
does; the campaign panel says how many campaign flights have an aircraft ready (PDG17, 1 Dec 2026: Operation Pacific Christmas
listed flights from airports with no PAC aircraft near them, and nothing on the board said so).
Run from the PAC folder: python tests/test_board_aircraft.py"""
import json, shutil, subprocess, sys, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import app_bundle  # noqa: E402

js = app_bundle.plain_source()
failures = []
def check(name, cond, detail=""):
    print(("  ok  " if cond else "  FAIL ") + name + ("" if cond else f" · {detail}"))
    if not cond: failures.append(name)

def grab(name):
    i = js.index(f"function {name}(")
    depth, j = 0, js.index("{", i)
    for k in range(j, len(js)):
        depth += {"{": 1, "}": -1}.get(js[k], 0)
        if depth == 0:
            return js[i:k + 1]

harness = "\n".join([
    "const esc = s => String(s), fmt = n => Number(n).toLocaleString('en-US');",
    grab("gcnm") if "function gcnm(" in js else "",
    "let S = {}; const boardQualified = (m, a) => S.rated.includes(a);",
    "const boardTypes = m => m.aircraft;",
    grab("boardAvailable"), grab("boardNearest"), grab("boardNearestText"), grab("boardTypeList"),
    """
S = { rated: ['B738F'], settings: {}, fleet: { B738F: { icao: 'B738' }, B752F: { icao: 'B752' } }, airframes: [
  { reg: 'N1', type: 'B738F', status: 'Available', location: 'KLAX', lat: 33.94, lon: -118.41 },
  { reg: 'N2', type: 'B738F', status: 'Available', location: 'KCVG', lat: 39.05, lon: -84.66 },
  { reg: 'N3', type: 'B752F', status: 'Available', location: 'PHOG', lat: 20.9, lon: -156.43 },
  { reg: 'N4', type: 'B738F', status: 'Booked', location: 'PHNL', lat: 21.32, lon: -157.92 }] };
const m = { id: 'X', aircraft: ['B738F', 'B752F'], origin: { icao: 'PHNL', lat: 21.32, lon: -157.92 } };
const out = { list: boardTypeList(m), nearest: boardNearest(m)[0], text: boardNearestText(m) };
S.airframes.push({ reg: 'N5', type: 'B752F', status: 'Available', location: 'PHNL', lat: 21.32, lon: -157.92 });
out.list2 = boardTypeList(m); out.partner = boardTypeList({ ...m, contract: true });
S.rated = []; out.anyType = boardNearest({ ...m }, 3).map(f => f.reg);
console.log(JSON.stringify(out));
"""])
tmp = Path(tempfile.mkdtemp()); (tmp / "h.js").write_text(harness)
r = subprocess.run(["node", str(tmp / "h.js")], capture_output=True, text=True); shutil.rmtree(tmp)
out = json.loads(r.stdout or "{}") if r.returncode == 0 else {}
check("the harness runs", r.returncode == 0, r.stderr[-400:])
check("no aircraft at the departure: no type is ticked", out and "✓" not in out["list"], out)
check("the nearest is a type the pilot is rated on, not a booked one", out and out["nearest"]["reg"] == "N1", out.get("nearest"))
check("and the card says where it is and how far", out and out["text"].startswith("Nearest: B738 N1 at KLAX,") and "nm away" in out["text"], out.get("text"))
check("a type parked at the departure is ticked", out and "✓ B752" in out["list2"] and "✓ B738" not in out["list2"], out.get("list2"))
check("partner flights bring their own aircraft (no ticks)", out and "✓" not in out["partner"], out.get("partner"))
check("with no rating, any recommended type counts, nearest first", out and out["anyType"][:2] == ["N5", "N3"], out.get("anyType"))
check("the campaign panel reports aircraft at its departures", "function campaignAircraftNote" in js and "campaignAircraftNote(campaign)" in js)

print("\nBOARD AIRCRAFT TEST", "PASSED" if not failures else f"FAILED: {failures}")
sys.exit(1 if failures else 0)
