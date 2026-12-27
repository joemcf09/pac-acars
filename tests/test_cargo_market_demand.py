"""DC-02 calibration, deterministic scenarios, and isolation of the Staff feature."""
from contextlib import closing
from io import BytesIO
import json
import math
import os
from pathlib import Path
from statistics import median
from time import perf_counter
import shutil
import subprocess
import sys
import tempfile
from unittest.mock import patch
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parent.parent
if len(sys.argv) == 1:
    with tempfile.TemporaryDirectory(prefix="pac-market-tests-") as folder:
        shutil.copy2(ROOT / "data" / "runways.json", folder)
        sys.exit(subprocess.run([sys.executable, __file__, "--isolated"], cwd=ROOT,
                                env=dict(os.environ, PAC_DATA_DIR=folder)).returncode)
sys.path.insert(0, str(ROOT))

import app as A
import auth
import cargo_demand
import cargo_markets as M
import company
from tools import cargo_market_demand as replay

routes = replay.catalogue()
june = M.scenario_date("2027-06-01")
neutral = M.DemandModel(M.NEUTRAL, june)
example = M.DemandModel(M.PAC_EXAMPLE, june)
assert {key: route["id"] for key, route in routes.items()} == {
    key: route["id"] for key, route in M.candidate_routes(A.ROUTES.values()).items()}
assert set(M.REGION_NAMES) == cargo_demand.REGIONS
expected_matrix = {("AS", "NA"): 1.25, ("NA", "AS"): 0.45, ("AS", "EU"): 1.25,
                   ("EU", "AS"): 0.55, ("SA", "NA"): 0.95, ("NA", "SA"): 0.85}
assert all(neutral.policy.multipliers[a][b] == number for (a, b), number in expected_matrix.items())
assert all(neutral.airport(code).sources for code in "VHHH PANC KMIA KCVG KSDF KMEM EDDF EDDP PABE".split())
assert neutral.airport("VHHH").weight > neutral.airport("PANC").weight > neutral.airport("PABE").weight
assert neutral.airport("KMIA").weight > neutral.airport("KSDF").weight
assert neutral.airport("EDDF").weight > neutral.airport("EDDP").weight
assert neutral.airport("KCLT").fallback and neutral.airport("KCLT").weight > 0
assert neutral.airport("ZZZZ").fallback == "missing_airport"
assert neutral.lane("ZZZZ", "PABE").trade_fallback == "unknown_region"
assert neutral.lane("PANC", "PABE").trade_fallback == "same_region"
assert M.comparison(neutral, routes, "VHHH", "KCVG")[0]["route_id"] is None

for a, b in replay.PAIRS:
    for model in (neutral, example, M.DemandModel(replay.PROFILES["europe-example"], june)):
        forward, reverse = M.comparison(model, routes, a, b)
        assert forward["weight"] > 0 and reverse["weight"] > 0
        assert math.isclose(forward["weight"] / reverse["weight"], neutral.lane(a, b).weight / neutral.lane(b, a).weight)
assert math.isclose(example.lane("VHHH", "KCVG").weight / example.lane("KCVG", "VHHH").weight, 2)
assert (1.25 * 0.15) < (0.45 * 0.50)  # origin-only participation would reverse the scheduled matrix
assert M.DemandModel({**M.NEUTRAL, "AS": 0}, june).lane("VHHH", "KCVG").weight == 0
zero = M.DemandModel(dict.fromkeys(M.REGION_NAMES, 0), june)
assert zero.lane("ZZZZ", "XXXX").weight == 0
empty = M.ranked(zero, routes, budget_lbs=10_000, window_days=7)
assert empty["positive_markets"] == 0 and empty["unassigned_lbs"] == 10_000
panc = M.ranked(neutral, routes, origin="PANC", limit=100, budget_lbs=10_000, window_days=7)
assert math.isclose(sum(x["simulated_lbs"] for x in panc["markets"]), 10_000)
assert M.ranked(neutral, routes, origin="PANC", limit=1, budget_lbs=10_000, window_days=7)["markets"][0] == panc["markets"][0]

for origin, dest, day, season_id in (
    ("SCEL", "KMIA", "2026-12-04", "cherries"), ("SCEL", "KMIA", "2027-01-10", "cherries"),
    ("ENGM", "VHHH", "2026-12-04", "salmon"), ("ENGM", "VHHH", "2027-12-04", "salmon"),
    ("VHHH", "EDDP", "2026-11-25", "peak"), ("VHHH", "EDDP", "2026-09-20", "phone-launch"),
    ("SKBO", "KMIA", "2027-02-05", "valentines"),
):
    model = M.DemandModel(M.NEUTRAL, M.scenario_date(day))
    lane, _ = M.comparison(model, routes, origin, dest)
    assert season_id in lane["seasons"] and lane["seasonal_factor"] == M.SEASON_FACTOR, lane
    assert math.isclose(lane["weight"], neutral.lane(origin, dest).weight * M.SEASON_FACTOR)
    assert M.comparison(neutral, routes, origin, dest)[0]["seasonal_factor"] == 1.0
overlap = M.DemandModel(M.NEUTRAL, M.scenario_date("2027-01-24"))
match = overlap.lane("SKBO", "KMIA", routes["SKBO", "KMIA"])
assert match.seasons == ("valentines",)
with patch.object(M.seasons, "active", return_value=[M.seasons.BY_ID["peak"], M.seasons.BY_ID["phone-launch"]]):
    modeled = M.DemandModel(M.NEUTRAL, june).lane("VHHH", "EDDP", routes["VHHH", "EDDP"])
    assert modeled.seasons == ("peak", "phone-launch") and modeled.seasonal_factor == M.SEASON_FACTOR
assert replay.scenarios(routes) == replay.scenarios(routes)

invalid_file = Path(os.environ["PAC_DATA_DIR"]) / "invalid-reference.json"
bad = json.loads(M.REFERENCE_PATH.read_text())
bad["airports"]["KCVG"]["iata"] = "MIA"
invalid_file.write_text(json.dumps(bad))
try:
    M.read_reference(invalid_file)
except ValueError as exc:
    assert "KCVG" in str(exc)
else:
    raise AssertionError("Invalid ICAO/IATA crosswalk accepted")
print("  ok  airport provenance, both trade directions, seasonal recurrence, zero and budget conservation")

URL = "/api/staff/cargo-demand"
Q = URL + "?origin=SCEL&destination=KMIA&date=2027-01-10"
PASSWORD = "Synthetic-Market-2026"
owner = A.app.test_client()
assert owner.post("/api/auth/setup", json={"password": PASSWORD}).status_code == 200
with closing(A.db()) as con, con:
    for pid in ("PAC0002", "PAC0003"):
        con.execute("INSERT INTO pilots(id,name,hub,status,checkride,staff) VALUES(?,'Test pilot','KCVG','Active','Passed',0)", (pid,))
    company.assign(con, "PAC0002", "staff_observer")
for pid in ("PAC0002", "PAC0003"):
    auth._set_password(pid, PASSWORD)


def signed_in(pid):
    client = A.app.test_client()
    assert client.post("/api/auth/login", json={"pilot_id": pid, "password": PASSWORD}).status_code == 200
    return client


observer, pilot = signed_in("PAC0002"), signed_in("PAC0003")
assert A.app.test_client().get(URL).status_code == 401
assert pilot.get(Q).status_code == 403 and pilot.post(URL, json={"reset": True}).status_code == 403
assert observer.get(URL).json["can_edit"] is False and observer.get(Q).status_code == 200
assert observer.post(URL, json={"reset": True}).status_code == 403
assert owner.get(URL).json["participation"] == M.NEUTRAL
assert owner.get(Q).headers["Cache-Control"] == "private, no-store"
samples = []
for _ in range(20):
    t = perf_counter()
    assert owner.get(Q).status_code == 200
    samples.append((perf_counter() - t) * 1000)
print(f"  ok  warm Staff pair request median {median(samples):.2f} ms (test client)")
for headers in ({"Origin": "https://example.invalid"}, {"Sec-Fetch-Site": "cross-site"}):
    assert owner.post(URL, headers=headers, json={"reset": True}).status_code == 403
for values in ({"NA": 10}, {**M.NEUTRAL, "NA": 101}, {**M.NEUTRAL, "AS": True}, {**M.NEUTRAL, "AF": float("nan")}):
    config = owner.get(URL + "/management").json
    assert owner.post(URL, headers={"X-Cargo-Confirmation": config["confirmation"]},
                      json={"action": "save", "revision": config["revision"], "edits": {"participation": values}}).status_code == 400
for q in ("origin=XXXX&destination=KMIA&date=2027-01-10",
          "origin=SCEL&destination=SCEL&date=2027-01-10",
          "origin=SCEL&destination=KMIA&date=2027-02-29"):
    assert owner.get(URL + "?" + q).status_code == 400

# Create actual synthetic cargo once using the standard endpoint before asserting that the explorer and settings
# have no effect on inventory or state. Patch all generator entry points during the Staff requests.
assert owner.get("/api/cargo/overview").status_code == 200


def snapshot():
    with closing(A.db()) as con:
        tables = ("cargo_shipments", "cargo_movements", "cargo_orders_state", "cargo_awb_sequence", "bookings", "pireps")
        return {table: con.execute(f"SELECT * FROM {table} ORDER BY rowid").fetchall() for table in tables}


before = snapshot()
assert before["cargo_shipments"]
assert owner.post("/api/settings", json={M.SETTING: M.PAC_EXAMPLE}).status_code == 403
assert owner.get(URL).json["participation"] == M.NEUTRAL
A.save_json(A.SETTINGS_PATH, {"cargo_orders_hub_target": 6})  # Legacy backup with settings predating DC-02.
old_zip = Path(os.environ["PAC_DATA_DIR"]) / "before.zip"
A.full_backup_zip(old_zip)
def management_save(**command):
    state = owner.get(URL + "/management").json
    return owner.post(URL, headers={"X-Cargo-Confirmation": state["confirmation"]},
                      json=dict(command, revision=state["revision"]))


with (patch.object(A.cargo_orders, "tick", side_effect=AssertionError("stocking was invoked")),
      patch.object(A.cargo_orders, "ensure_route", side_effect=AssertionError("stocking was invoked"))):
    assert management_save(action="save", edits={"participation": zero.values}).json["participation"] == zero.values
    assert observer.get(Q).json["lanes"][0]["weight"] == 0
    assert signed_in("PAC0001").get(URL).json["participation"] == zero.values
    assert management_save(action="save", edits={"participation": zero.values}).status_code == 200
    assert snapshot() == before
    saved_zip = old_zip.with_name("saved.zip")
    A.full_backup_zip(saved_zip)
    with ZipFile(saved_zip) as backup:
        assert "cargo_markets.json" not in backup.namelist()
    assert management_save(action="reset_regions", confirmed=True).json["participation"] == M.NEUTRAL
    assert M.SETTING not in A.settings()
    with closing(A.db()) as con:
        assert [json.loads(row[0])["operation"] for row in con.execute(
            "SELECT after_state FROM staff_role_audit WHERE role_id='cargo_demand_management' ORDER BY audit_id")] == [
            "save", "reset_regions"]
    for data in (invalid_file, invalid_file.with_name("missing.json")):
        with patch.object(M, "reference", side_effect=lambda: M.read_reference(data)):
            assert owner.get(Q).status_code == 503 and owner.get(URL).status_code == 200
    assert snapshot() == before
    for archive, expected in ((saved_zip, zero.values), (old_zip, M.NEUTRAL)):
        restore = owner.post("/api/staff/backup/restore",
                             data={"backup": (BytesIO(archive.read_bytes()), "test.zip")})
        assert restore.status_code == 200, restore.json
        owner = signed_in("PAC0001")
        assert owner.get(URL).json["participation"] == expected
    A.save_json(A.SETTINGS_PATH, {**A.settings(), M.SETTING: {"NA": "broken"}})
    assert owner.get(URL).json["invalid_profile"] and owner.get(URL).json["participation"] == M.NEUTRAL
    assert snapshot() == before
print("  ok  Staff access, same-origin saves, audit, backup/restore and inventory isolation")
