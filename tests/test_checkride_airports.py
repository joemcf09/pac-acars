"""Type checkrides go to real airports SimBrief can plan to: medium or large, with an IATA code. A330 from PANC once
drew CRHA, a private reef airfield with a long runway in the data that SimBrief doesn't know."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import app as A  # noqa: E402
import va  # noqa: E402

bad, checked = [], []
for pid in [f"PAC{n:04d}" for n in range(2, 60)]:
    for ac in ("A332F", "B77F", "B738F", "MD11F"):
        code = ac if ac in A.FLEET else next((c for c in A.FLEET if c.startswith(ac[:3])), None)
        if not code:
            continue
        slug = va.rating_slug(va.rating_family(code))
        for origin in ("PANC", "KCVG", "CYVR", "VHHH"):
            for with_type in (code, None):
                m = va.checkride_mission(pid, slug, origin=origin, aircraft=with_type, _career={"unlocked": [code]})
                if not m:
                    continue
                checked.append(m["destination"]["icao"])
                d = A.AIRPORTS[m["destination"]["icao"]]
                if d.get("size") not in ("L", "M") or not d.get("iata"):
                    bad.append((pid, code, origin, d["icao"], d.get("size"), d.get("iata")))
print("checkrides checked:", len(checked), "bad destinations:", bad[:5])
assert len(checked) > 200, len(checked)
assert not bad, bad
print("CHECKRIDE AIRPORT TESTS PASSED")
