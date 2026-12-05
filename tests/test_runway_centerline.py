"""The two X-Plane landings that exposed stale PAC runway coordinates."""
import json
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import analysis  # noqa: E402

runways = json.loads((ROOT / "data" / "runways.json").read_text(encoding="utf-8"))
assert (ROOT / "acars_client" / "assets" / "runways.json").read_bytes() == (ROOT / "data" / "runways.json").read_bytes()


def touchdown_from_scenery(start, end, distance_m, cross_m):
    """Reconstruct the plugin's touchdown point from its runway coordinates."""
    lat, lon = start
    end_lat, end_lon = end
    heading = math.degrees(math.atan2((end_lon - lon) * math.cos(math.radians(lat)), end_lat - lat)) % 360
    h = math.radians(heading)
    return (lat + (distance_m * math.cos(h) - cross_m * math.sin(h)) / 111_320,
            lon + (distance_m * math.sin(h) + cross_m * math.cos(h)) / (111_320 * math.cos(math.radians(lat))),
            heading)


cases = [
    ("NFTF", "11", (-21.2344675, -175.1609178), (-21.2472465, -175.1390756), 480.68, 1.24),
    ("NZAA", "23L", (-37.0066293, 174.8057608), (-37.0170350, 174.7681715), 442.53, -1.55),
]
for airport, runway, start, end, distance, cross in cases:
    lat, lon, heading = touchdown_from_scenery(start, end, distance, cross)
    match = analysis.match_runway(runways[airport], lat, lon, heading)
    assert match and match["runway"] == runway, (airport, match)
    assert abs(match["cross_m"] - cross) < 1.5, (airport, match["cross_m"], cross)
    assert abs(match["along_m"] - distance) < 3, (airport, match["along_m"], distance)
    print("ok", airport, runway, "centerline", round(match["cross_m"] * analysis.FT_PER_M), "ft")

# If the recorded position falls beyond the mapped pavement, show a data
# quality warning instead of coaching the pilot to use rudder.
import acars_core  # noqa: E402
lat, lon, heading = touchdown_from_scenery(cases[0][2], cases[0][3], 480.68, 31.0)
sample = [0, 0, -200, 130, 1.3, lat, lon, heading, 1, 125]
landing = analysis.analyze_landing([sample], 0, -200, 1.3, ["NFTF"], ROOT / "data", lambda *args: 0)
assert landing["centerline_outside_runway"] is True, landing
assert any("Check the airport scenery" in tip for tip in acars_core.landing_tips(landing))
assert not any("Small rudder inputs" in tip for tip in acars_core.landing_tips(landing))

print("X-PLANE RUNWAY CENTERLINES PASSED")
