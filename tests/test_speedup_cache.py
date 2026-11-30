"""The start-up cache (speedup.py) survives page-view counts but not real changes. Every page change sends an
anonymous POST /api/usage; it used to clear the cache for everyone, so the home page and start-up data were almost
always rebuilt (about a second each on the live site).
Run from the PAC folder: python tests/test_speedup_cache.py"""
import os, shutil, subprocess, sys, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
if len(sys.argv) == 1:
    with tempfile.TemporaryDirectory(prefix="pac-speed-") as temp:
        data = Path(temp) / "data"; data.mkdir()
        shutil.copy2(ROOT / "data" / "runways.json", data / "runways.json")
        sys.exit(subprocess.run([sys.executable, __file__, "--isolated"], cwd=ROOT, env=dict(os.environ, PAC_DATA_DIR=str(data), PAC_SPEEDUP="1")).returncode)
sys.path.insert(0, str(ROOT))
import app as A  # noqa: E402

failures = []
def check(name, cond, detail=""):
    print(("  ok  " if cond else "  FAIL ") + name + ("" if cond else f" · {detail}"))
    if not cond: failures.append(name)

c = A.app.test_client()
state = lambda u: c.get(u).headers.get("X-PAC-Cache")
for u in ("/api/bootstrap", "/api/va/home"):
    first, second = state(u), state(u)
    check(f"{u}: built once, then served from the cache", first == "miss" and second == "hit", (first, second))
c.post("/api/usage", data='{"kind":"guest","device":"desktop","view":"home"}', content_type="text/plain")
check("a page-view count doesn't clear it", state("/api/bootstrap") == "hit" and state("/api/va/home") == "hit")
c.post("/api/auth/setup", json={"password": "Speed-Test-1"})
check("a real change still does", state("/api/va/home") == "miss")
print("\nSPEEDUP CACHE TEST " + ("PASSED" if not failures else f"FAILED: {failures}"))
sys.exit(1 if failures else 0)
