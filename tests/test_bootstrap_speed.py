"""Signed-in page loads reuse the freight estimates for the 1,000+ scheduled routes and the tour legs, instead of
working each one out again on every load (about a second of server time once volumetric loading came in). The
estimates are redone when a route or the volumetric switch changes.

Run from the PAC folder:   python tests/test_bootstrap_speed.py
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
DATA = Path(__file__).resolve().parent.parent / "data"
for _f in ("logbook.db", "settings.json", "secret_key", "site.json"):
    (DATA / _f).unlink(missing_ok=True)

import app as A  # noqa: E402
import speedup  # noqa: E402
import volume  # noqa: E402

failures = []


def check(name, cond, detail=""):
    print(("  ok  " if cond else "  FAIL ") + name + ("" if cond else f" · {detail}"))
    if not cond:
        failures.append(name)


c = A.app.test_client()
c.post("/api/auth/setup", json={"password": "Speed-Pass-1"})
A.save_json(A.SETTINGS_PATH, dict(A.load_json(A.SETTINGS_PATH, {}), volumetric_loading=True))
calls = [0]
real = volume.with_mission_load_estimate


def counting(m, s):
    calls[0] += 1
    return real(m, s)


volume.with_mission_load_estimate = counting
A._STATIC_ESTIMATES.clear()


def load():
    speedup._store.clear()          # the short start-up cache must not hide the work
    calls[0] = 0
    t = time.time()
    r = c.get("/api/bootstrap")
    return r, calls[0], time.time() - t


r1, n1, t1 = load()
r2, n2, t2 = load()
print(f"  first load {t1:.2f}s ({n1} estimates), second {t2:.2f}s ({n2} estimates)")
check("the first load works out every route", r1.status_code == 200 and n1 >= len(A.ROUTES), n1)
check("later loads reuse them: only the live mission board is worked out", n2 < 50, n2)
check("and send exactly the same routes", r1.json["routes"] == r2.json["routes"] and r1.json["tour_legs"] == r2.json["tour_legs"])
check("with the estimates in them", any("estimated_cargo_m3" in x for x in r2.json["routes"]))
A.save_json(A.SETTINGS_PATH, dict(A.load_json(A.SETTINGS_PATH, {}), volumetric_loading=False))
r3, n3, _ = load()
check("switching volumetric loading off works them out again", n3 >= len(A.ROUTES), n3)
rid = next(iter(A.ROUTES))
old = A.ROUTES[rid].get("payload_lbs")
A.ROUTES[rid]["payload_lbs"] = (old or 10000) + 1000
r4, n4, _ = load()
A.ROUTES[rid]["payload_lbs"] = old
check("a changed route is worked out again", n4 >= len(A.ROUTES), n4)
volume.with_mission_load_estimate = real

print()
if failures:
    print(f"BOOTSTRAP SPEED TESTS FAILED: {len(failures)}")
    sys.exit(1)
print("BOOTSTRAP SPEED TESTS PASSED")
