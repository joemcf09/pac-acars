"""Landing headline (thunder175): each pilot picks FPM or G as the number that leads on their landing debriefs.
It's a personal setting, PAC ACARS gets it at sign-in, and Discord shows both numbers in the pilot's order.
Run from the PAC folder: python tests/test_landing_headline.py"""
import os, shutil, subprocess, sys, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
if len(sys.argv) == 1:
    with tempfile.TemporaryDirectory(prefix="pac-lh-") as temp:
        data = Path(temp) / "data"; data.mkdir()
        shutil.copy2(ROOT / "data" / "runways.json", data / "runways.json")
        sys.exit(subprocess.run([sys.executable, __file__, "--isolated"], cwd=ROOT, env=dict(os.environ, PAC_DATA_DIR=str(data))).returncode)
sys.path.insert(0, str(ROOT))
import app as A  # noqa: E402
import discord_post  # noqa: E402

failures = []
def check(name, cond, detail=""):
    print(("  ok  " if cond else "  FAIL ") + name + ("" if cond else f" · {detail}"))
    if not cond: failures.append(name)

c = A.app.test_client()
c.post("/api/auth/setup", json={"password": "Headline-Test-1"})
check("FPM is the default", c.get("/api/bootstrap").json["settings"].get("landing_headline") == "fpm")
r = c.post("/api/settings", json={"landing_headline": "g"}).json
check("a pilot can choose G", r.get("landing_headline") == "g", r.get("landing_headline"))
check("it's their own setting, not the airline's", A.settings().get("landing_headline") == "fpm")
check("PAC ACARS gets it at sign-in", c.get("/api/acars/app/hello").json["settings"].get("landing_headline") == "g")
check("anything else falls back to FPM", c.post("/api/settings", json={"landing_headline": "knots"}).json.get("landing_headline") == "fpm")

check("Discord, FPM pilot: fpm first, G after", discord_post.landing_text(-320, 1.18, "fpm", "Firm") == "-320 fpm · 1.18 G · Firm")
check("Discord, G pilot: G first with its own verdict", discord_post.landing_text(-320, 1.18, "g") == "1.18 G · -320 fpm · Smooth")
check("no G recorded: FPM as before", discord_post.landing_text(-212, None, "g") == "-212 fpm")
check("G bands", [discord_post.g_verdict(g) for g in (1.1, 1.4, 1.8, 2.2, 2.7)] == ["Smooth", "Firm", "Hard", "Very hard", "Inspection"])
e = discord_post.arrival_embed({"flight_number": "PAC7015", "dep": "KSEA", "arr": "PANC", "landing_rate": -320, "landing_g": 1.18,
                                "grade": "A", "score": 92, "block_min": 221, "points": 300}, "thunder175", "g")
land = next(f for f in e["embeds"][0]["fields"] if f["name"] == "Landing")["value"]
check("the arrival post leads with G for a G pilot", land.startswith("1.18 G"), land)
print("\nLANDING HEADLINE TEST " + ("PASSED" if not failures else f"FAILED: {failures}"))
sys.exit(1 if failures else 0)
