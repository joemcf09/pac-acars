"""Issue #155: deleting an aircraft type that a tour lists stopped PAC from starting (KeyError in build_tour_legs).
Startup must survive deleted and retired types; a tour flies with the types it has left, or pauses with none."""
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
data = Path(os.environ.get("PAC_DATA_DIR") or tempfile.mkdtemp())
os.environ["PAC_DATA_DIR"] = str(data)
data.mkdir(parents=True, exist_ok=True)

# Before startup: delete the 727-200F (on a tour), and retire the 727 Raisbeck too.
base = json.loads((ROOT / "data" / "fleet.json").read_text(encoding="utf-8"))
codes = set(base["fleet"] if isinstance(base, dict) and "fleet" in base else base)
assert "B722F" in codes, "B722F is expected in the default fleet"
custom = {"B722F": {"deleted": True}}
if "R722F" in codes:
    custom["R722F"] = {"retired": True}
(data / "fleet_custom.json").write_text(json.dumps(custom), encoding="utf-8")

sys.path.insert(0, str(ROOT))
import app as A  # noqa: E402  (this is the startup that used to crash)
import va  # noqa: E402

assert "B722F" not in A.FLEET
hit = [t for t in va.TOURS if "B722F" in t["aircraft"]]
assert hit, "expected at least one tour that lists the B722F"
for t in hit:
    assert "B722F" not in t["flyable"], t["id"]
    legs = [l for l in va.TOUR_LEGS.values() if l.get("tour") == t["id"]]
    if t["flyable"]:
        assert legs and all(set(l["aircraft"]) <= set(t["flyable"]) for l in legs), t["id"]
        assert all("727-200" not in l["briefing"] or "Raisbeck" in l["briefing"] for l in legs), t["id"]
    else:
        assert not legs, f"{t['id']} has no aircraft left, so it should be paused"
    print(f"  ok  {t['id']}: flies with {t['flyable'] or 'nothing (paused)'}")

# Tour progress and badges still work with a paused tour.
prog = va.tour_progress("PAC0001")
assert all(t["id"] in prog for t in va.TOURS)

# Every type deleted from a tour at runtime (as Staff › Fleet types does): rebuilding must not crash either.
for t in va.TOURS:
    for a in t["aircraft"]:
        A.FLEET.pop(a, None)
legs = va.build_tour_legs()
assert not [l for l in legs.values() if l.get("tour")], "tours with no aircraft left have no legs"
assert all(t["flyable"] == [] for t in va.TOURS)
print("FLEET DELETED TYPE TESTS PASSED")
