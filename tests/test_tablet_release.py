"""The cockpit tablet's dispatch release JSON (tablet.py, release_view.py): personal keys, one pilot can't read another
pilot's release, the JSON matches the printed release, unit weights add up to the payload, and the NOTOC lists every
special load (and no general freight).

Run from the PAC folder:   python tests/test_tablet_release.py
"""
import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if len(sys.argv) == 1:
    with tempfile.TemporaryDirectory(prefix="pac-tablet-release-") as temp:
        data = Path(temp) / "data"
        data.mkdir()
        shutil.copy2(ROOT / "data" / "runways.json", data / "runways.json")
        env = os.environ.copy()
        env["PAC_DATA_DIR"] = str(data)
        result = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--isolated"], cwd=ROOT, env=env, check=False)
        sys.exit(result.returncode)

if len(sys.argv) != 2 or sys.argv[1] != "--isolated" or not os.environ.get("PAC_DATA_DIR"):
    raise SystemExit("Run this test without arguments; it creates and removes an isolated data directory.")
isolated = Path(os.environ["PAC_DATA_DIR"]).resolve()
if isolated.name != "data" or not isolated.parent.name.startswith("pac-tablet-release-") \
        or isolated.parent.parent != Path(tempfile.gettempdir()).resolve():
    raise SystemExit("Refusing to run outside the temporary tablet-test data directory.")

sys.path.insert(0, str(ROOT))

import app as A  # noqa: E402
import dispatch  # noqa: E402
import pirep_documents  # noqa: E402
import release_view  # noqa: E402
import tablet  # noqa: E402

failures = []


def check(name, cond, detail=""):
    print(("  ok  " if cond else "  FAIL ") + name + ("" if cond else f" · {detail}"))
    if not cond:
        failures.append(name)


def bearer(key):
    return {"Authorization": "Bearer " + key}


# ---------------------------------------------------------------- the NOTOC rules, on a made-up 747-400F load
print("NOTOC: every special load, no general freight")
main = [f"M{i:02d}" for i in range(1, 31)]
lower = [f"L{i}" for i in range(1, 10)]


def unit(pos, shc, contents, dg=None, awb=None):
    return {"pos": pos, "uld": "PMC", "unit": f"PMC{pos}", "awb": awb or f"901-{pos}", "contents": contents, "shc": shc,
            "pieces": 10, "weight_lbs": 4000, "dg": dg}


positions = [unit("M01", ["GEN"], "General cargo"), unit("M02", ["ECC"], "E-commerce parcels"),
             unit("M08", ["EAT"], "Packaged food and groceries"),
             unit("M11", ["ECC", "RMD"], "E-commerce parcels", dg="RMD"),
             unit("M21", ["EAT", "RMD"], "Packaged food with aerosol samples", dg="RMD"),
             unit("L3", ["GEN"], "General cargo")]
positions += [unit(f"M{n:02d}", ["PER"], "Fresh produce") for n in range(12, 21)]       # 9 more special units
positions += [unit(f"M{n:02d}", ["PER", "EAT"], "Fresh produce and groceries") for n in range(22, 27)]
positions += [unit(f"M{n:02d}", ["GEN"], "General cargo") for n in range(27, 31)]
expected = ["M08"] + [f"M{n:02d}" for n in range(12, 21)] + ["M21"] + [f"M{n:02d}" for n in range(22, 27)] + ["L3"]
synthetic = {"deck": {"main": main, "lower": lower}, "positions": list(reversed(positions)),
             "dg": [{"un": "ID8000", "name": "Consumer commodity", "cls": "9", "imp": "RMD", "pieces": 10, "net": "28 kg",
                     "pos": "M21", "awb": "901-M21", "cao": False},
                    {"un": "ID8000", "name": "Consumer commodity", "cls": "9", "imp": "RMD", "pieces": 10, "net": "28 kg",
                     "pos": "M11", "awb": "901-M11", "cao": False}],
             "onward": [{"ref": "IL-PNW-68047-1", "dest": "KAFW", "pcs": 4, "lb": 415, "shc": ["PER", "PES"],
                         "desc": "Fresh seafood, iced", "pos": "L3", "awb": "901-L3"},
                        {"ref": "IL-PNW-68047-2", "dest": "KAFW", "pcs": 2, "lb": 120, "shc": ["GEN"],
                         "desc": "Spare parts", "pos": "L3", "awb": "901-L3"}]}
n = release_view.notoc(synthetic)
other = [(x["pos"], x["awb"]) for x in n["other"]]
check("general freight alone is not a special load", ("M01", "901-M01") not in other and ("M27", "901-M27") not in other, other)
check("e-commerce alone is not a special load", ("M02", "901-M02") not in other, other)
check("M21 (EAT) is listed even though it also holds dangerous goods", ("M21", "901-M21") in other, other)
check("iced seafood (PER PES) carried for transfer inside L3 is listed", ("L3", "IL-PNW-68047-1") in other, other)
check("general transfer freight inside L3 is not", ("L3", "IL-PNW-68047-2") not in other, other)
check("no row limit: all 17 special loads are listed (the printed NOTOC used to stop at 12)",
      [x["pos"] for x in n["other"]] == expected, [x["pos"] for x in n["other"]])
check("rows run front to back, main deck before the lower holds",
      [x["pos"] for x in n["other"]] == sorted([x["pos"] for x in n["other"]], key=lambda p: (main + lower).index(p)))
check("dangerous goods rows run front to back too", [g["pos"] for g in n["dg"]] == ["M11", "M21"], n["dg"])
check("dangerous goods carry their emergency response code", n["dg"][0]["erg"] == dispatch.ERG["ID8000"][0], n["dg"][0])

print("Handlers: freight from inventory is handled at this flight's stations")
stock = {"deck": {"main": [], "lower": []}, "handlers": {"origin": "Alliance Ground KLAX", "destination": "Swissport Oakland"},
         "shipments": [{"awb": "901-87355166", "awb_doc": {"vol_m3": 1.0, "origin_handler": "YVR CARGO",
                                                         "dest_handler": "VANCOUVER CARGO TERMINAL"}}]}
release_view.align_handlers(stock)
doc = stock["shipments"][0]["awb_doc"]
check("destination handler is this flight's destination", doc["dest_handler"] == "SWISSPORT OAKLAND", doc)
check("origin handler is this flight's origin", doc["origin_handler"] == "ALLIANCE GROUND KLAX", doc)

# ---------------------------------------------------------------- two pilots, two bookings
print("Keys")
c1 = A.app.test_client()
c1.post("/api/auth/setup", json={"password": "Tablet-Test-1"})
c1.post("/api/settings", json={"enforce_pilot_location": False, "enforce_airframes": False, "enforce_ranks": False,
                               "require_type_ratings": False, "require_release_signature": True, "cargo_orders_enabled": False})
pub = A.app.test_client()
pub.post("/api/applications", json={"name": "Second Pilot", "email": "second@example.com", "country": "US", "simulator": "MSFS",
                                    "experience": "Some", "why": "Testing the cockpit tablet", "agree": True})
aid = c1.get("/api/staff/overview").json["applications"][0]["id"]
pid2 = c1.post(f"/api/staff/applications/{aid}", json={"action": "approve"}).json["pilot_id"]
tok = c1.post(f"/api/staff/pilots/{pid2}/signin-link").json["link"].split("set-password=")[1]
c2 = A.app.test_client()
c2.post("/api/auth/accept", json={"token": tok, "password": "Tablet-Test-2"})

tab = A.app.test_client()     # the tablet: no session, only its key
check("no key: 401 with a JSON error", tab.get("/api/tablet/release/current").status_code == 401
      and tab.get("/api/tablet/release/current").json.get("error"))
k1 = c1.post("/api/profile/tablet-key").json
key1 = k1["new_key"]
check("a new key is shown once, with its last four characters as a hint", key1.startswith("pactab_") and k1["key"]["hint"] == key1[-4:])
status = c1.get("/api/profile/tablet-key").json
check("afterwards the profile shows only the hint, never the key", "new_key" not in status and key1 not in json.dumps(status))
with A.db() as con:
    rows = [dict(r) for r in con.execute("SELECT * FROM tablet_keys")]
check("only a hash of the key is stored", rows and key1 not in json.dumps(rows) and rows[0]["key_hash"] == tablet._hash(key1), rows)
check("a pilot with no booking gets 404 with a JSON error",
      tab.get("/api/tablet/release/current", headers=bearer(key1)).status_code == 404)

b1 = c1.post("/api/booking", json={"mission_id": "PAC266", "aircraft": "B748F", "airframe": None, "zone_ack": True}).json
b2 = c2.post("/api/booking", json={"mission_id": "PAC712", "aircraft": "B77F", "airframe": None, "zone_ack": True}).json
check("both pilots hold a booking", b1.get("flight_number") and b2.get("flight_number"), (b1.get("error"), b2.get("error")))
d1 = c1.get("/api/dispatch").json
key2 = c2.post("/api/profile/tablet-key").json["new_key"]

print("The JSON is the printed release")
r = tab.get("/api/tablet/release/current", headers=bearer(key1))
j = r.json
check("current release loads", r.status_code == 200, r.status_code)
check("it is this pilot's flight", j["flight"]["number"] == b1["flight_number"], j["flight"])
check("schema 1 and the release number printed on the paperwork", j["schema"] == 1 and j["release"] == d1["release_no"])
check("cache disabled and readable by a browser-based EFB",
      r.headers.get("Cache-Control") == "no-store" and r.headers.get("Access-Control-Allow-Origin") == "*")
ls = d1["paper"]["loadsheet"]
check("weights are the loadsheet's figures", j["weights"] == {
    "dryOperating": ls["dow"], "payload": ls["payload"], "zeroFuel": ls["zfw"], "takeoff": ls["tow"], "landing": ls["law"],
    "blockFuel": ls["block"], "taxiFuel": ls["taxi"], "takeoffFuel": ls["tof"], "tripFuel": ls["trip"]}, (j["weights"], ls))
check("unit weights add up to the payload", sum(u["weight"] for u in j["units"]) == j["weights"]["payload"],
      (sum(u["weight"] for u in j["units"]), j["weights"]["payload"]))
check("unit weights add up to the release's cargo total", sum(u["weight"] for u in j["units"]) == d1["totals"]["weight_lbs"])
check("zero fuel weight is dry operating weight plus payload",
      j["weights"]["zeroFuel"] == j["weights"]["dryOperating"] + j["weights"]["payload"], j["weights"])
check("takeoff fuel is block less taxi", j["weights"]["takeoffFuel"] == j["weights"]["blockFuel"] - j["weights"]["taxiFuel"])
printed_units = [(p["pos"], p["unit"], p["awb"], p["pieces"], p["weight_lbs"], p["shc"]) for p in release_view.loaded_positions(d1)]
check("every loaded unit, in manifest order", [(u["position"], u["uld"], u["awb"], u["pieces"], u["weight"], u["shc"])
                                               for u in j["units"]] == printed_units)
check("units are listed only once each and all are loaded", len({u["position"] for u in j["units"]}) == len(j["units"]) == len(d1["positions"]))
check("contents are not shortened", all(u["contents"] == release_view._plain(p["contents"])
                                        for u, p in zip(j["units"], release_view.loaded_positions(d1))))
check("deck follows the position", all(u["deck"] == ("main" if u["position"].startswith("M") else "lower") for u in j["units"]))
check("NOTOC dangerous goods match the printed NOTOC",
      [(g["position"], g["awb"], g["unId"], g["class"], g["imp"], g["erg"], g["cargoAircraftOnly"]) for g in j["notoc"]["dangerousGoods"]]
      == [(g["pos"], g["awb"], g["un"], g["cls"], g["imp"], g["erg"] or None, g["cao"]) for g in d1["notoc"]["dg"]])
check("NOTOC other special load matches the printed NOTOC",
      [(x["position"], x["awb"], x["shc"]) for x in j["notoc"]["otherSpecialLoad"]]
      == [(x["pos"], x["awb"], x["shc"]) for x in d1["notoc"]["other"]])
check("no general-freight-only unit on the NOTOC", all(release_view.special_codes(x["shc"]) for x in j["notoc"]["otherSpecialLoad"]))
special_onward = [it for it in d1.get("onward") or [] if release_view.special_codes(it.get("shc"))]
check("special transfer freight inside a unit is on the NOTOC",
      all(any(x["awb"] == it["ref"] and x.get("transfer") for x in j["notoc"]["otherSpecialLoad"]) for it in special_onward))
check("transfers match the release's onward freight", [(t["reference"], t["unit"], t["destination"], t["weight"]) for t in j["transfers"]]
      == [(it["ref"], it["pos"], it["dest"], it["lb"]) for it in d1.get("onward") or []])
check("shipments match the release", [(s["awb"], s["weight"], s["units"]) for s in j["shipments"]]
      == [(s["awb"], s["weight_lbs"], s["units"]) for s in d1["shipments"]])
check("staff are the paperwork's dispatcher and loading supervisor",
      j["staff"] == {"dispatcher": d1["paper"]["dispatcher"]["name"], "loadingSupervisor": release_view.LOADING_SUPERVISOR})
check("every waybill's handlers are this flight's", all(s["awb_doc"]["dest_handler"] == d1["handlers"]["destination"].upper()
                                                       and s["awb_doc"]["origin_handler"] == d1["handlers"]["origin"].upper()
                                                       for s in d1["shipments"]))
check("times are ISO 8601 UTC and the arrival is after the departure",
      j["flight"]["std"].endswith("Z") and j["flight"]["sta"].endswith("Z") and j["flight"]["sta"] > j["flight"]["std"], j["flight"])
check("numbers are numbers", all(isinstance(v, int) for v in j["weights"].values()) and all(isinstance(u["weight"], int) for u in j["units"]))
check("missing values are null, not empty strings", j["flight"]["ofpNumber"] is None and j["flight"]["registration"] is None, j["flight"])
by_number = tab.get(f"/api/tablet/release/{b1['flight_number']}", headers=bearer(key1))
check("the booked flight loads by its flight number too", by_number.status_code == 200 and by_number.json["release"] == j["release"])
check("flight numbers are not case sensitive", tab.get(f"/api/tablet/release/{b1['flight_number'].lower()}", headers=bearer(key1)).status_code == 200)

print("One pilot's key cannot read another pilot's release")
check("pilot 2's key does not read pilot 1's booked flight",
      tab.get(f"/api/tablet/release/{b1['flight_number']}", headers=bearer(key2)).status_code == 404)
check("pilot 2's current release is pilot 2's own", tab.get("/api/tablet/release/current", headers=bearer(key2)).json["flight"]["number"]
      == b2["flight_number"])
with A.db() as con:
    raw1 = json.loads(con.execute("SELECT data FROM bookings WHERE pilot_id='PAC0001'").fetchone()["data"])
    con.execute("INSERT INTO pireps (filed_at, mission_id, flight_number, aircraft, dep, arr, status, demo, pilot_id, detail) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)", (1, "PAC266", "PAC4242", "B748F", "RCTP", "PANC", "Accepted", 0, "PAC0001",
                                                 json.dumps({"dispatch": raw1["dispatch"], "pilot_rank": "Captain"})))
check("a filed flight's release loads by flight number for its own pilot",
      tab.get("/api/tablet/release/PAC4242", headers=bearer(key1)).json.get("release") == raw1["dispatch"]["release_no"])
check("but not for another pilot", tab.get("/api/tablet/release/PAC4242", headers=bearer(key2)).status_code == 404)
check("an unknown flight number is 404", tab.get("/api/tablet/release/PAC0000", headers=bearer(key1)).status_code == 404)

print("A tablet key opens nothing else, and nothing else opens the tablet")
check("a tablet key does not sign in to the website", tab.get("/api/booking", headers=bearer(key1)).status_code == 401)
check("a tablet key cannot make a new tablet key", tab.post("/api/profile/tablet-key", headers=bearer(key1)).status_code == 401)
app_key = A.app.test_client().post("/api/auth/token", json={"pilot_id": "PAC0001", "password": "Tablet-Test-1"}).json["token"]
check("a PAC ACARS app key does not read the tablet release", tab.get("/api/tablet/release/current", headers=bearer(app_key)).status_code == 401)
check("a signed-in browser without the key gets 401", c1.get("/api/tablet/release/current").status_code == 401)
check("the key in the address is not accepted", tab.get(f"/api/tablet/release/current?key={key1}").status_code == 401)
pre = tab.open("/api/tablet/release/current", method="OPTIONS")
check("a browser EFB's preflight is answered", pre.status_code == 200 and "Authorization" in pre.headers.get("Access-Control-Allow-Headers", ""))

print("Editions")
check("a new release is edition 1", j["edition"] == 1)
sign = c1.post("/api/dispatch/sign", json={"requested_at": d1["requested_at"], "revision": d1["revision"], "reviewed": True,
                                          "notoc": bool(d1.get("dg"))})
check("the captain signs the release", sign.status_code == 200, sign.json)
signed = tab.get("/api/tablet/release/current", headers=bearer(key1)).json
check("a signed release is still edition 1, with the same figures", signed["edition"] == 1 and signed["weights"] == j["weights"])
with A.db() as con:
    signed_booking = json.loads(con.execute("SELECT data FROM bookings WHERE pilot_id='PAC0001'").fetchone()["data"])
    archived = {"dispatch": signed_booking["dispatch"], "ofp": signed_booking.get("ofp"), "pilot_rank": "Captain"}
    projection, payloads = pirep_documents.prepare_filing(archived)
    check("archived signed release is eligible for compression", "dispatch" in payloads)
    report_id = con.execute("""INSERT INTO pireps(flight_number,detail,pilot_id,filed_at) VALUES('PAC7979',?,'PAC0001',2)""",
                            (json.dumps(archived | projection),)).lastrowid
    pirep_documents.store(con, report_id, payloads)
historical = tab.get("/api/tablet/release/PAC7979", headers=bearer(key1))
check("the archived compressed release retains the signed loadsheet and units", historical.status_code == 200
      and historical.json["weights"] == signed["weights"] and historical.json["units"] == signed["units"])
check("the website reconstructs the original frozen dispatch paperwork",
      c1.get(f"/api/dispatch/pirep/{report_id}").json["paper"] == archived["dispatch"]["signed_snapshot"]["paper"])
c1.post("/api/dispatch/reissue")
again = tab.get("/api/tablet/release/current", headers=bearer(key1)).json
check("Request new edition makes edition 2", again["edition"] == 2, again["edition"])
check("and moves its time on", again["updatedAt"] >= j["updatedAt"], (again["updatedAt"], j["updatedAt"]))
check("the printed release shows the same edition", c1.get("/api/dispatch").json["edition"] == 2)

print("Rate limits")
tablet._hits.clear()
tablet.PER_KEY = (3, 60)
codes = [tab.get("/api/tablet/release/current", headers=bearer(key2)).status_code for _ in range(4)]
check("a key is slowed down after its allowance", codes == [200, 200, 200, 429], codes)
slow = tab.get("/api/tablet/release/current", headers=bearer(key2))
check("with a JSON error and Retry-After", slow.json.get("error") and int(slow.headers.get("Retry-After", 0)) > 0)
tablet.BAD_KEY = (3, 600)
bad = [tab.get("/api/tablet/release/current", headers=bearer("pactab_" + "x" * 43)).status_code for _ in range(4)]
check("wrong keys from one address are slowed down", bad == [401, 401, 401, 429], bad)
tablet._hits.clear()
tablet.PER_KEY, tablet.BAD_KEY = (60, 60), (20, 600)

print("Replacing and revoking")
key1b = c1.post("/api/profile/tablet-key").json["new_key"]
check("a new key replaces the old one", tab.get("/api/tablet/release/current", headers=bearer(key1)).status_code == 401
      and tab.get("/api/tablet/release/current", headers=bearer(key1b)).status_code == 200)
c1.delete("/api/profile/tablet-key")
check("a revoked key stops working", tab.get("/api/tablet/release/current", headers=bearer(key1b)).status_code == 401)
check("revoking leaves the profile with no key", c1.get("/api/profile/tablet-key").json["key"] is None)
check("pilot 2's key is untouched", tab.get("/api/tablet/release/current", headers=bearer(key2)).status_code == 200)

print("Freight from inventory keeps this flight's handlers on its waybill")
raw2 = None
with A.db() as con:
    raw2 = json.loads(con.execute("SELECT data FROM bookings WHERE pilot_id=?", (pid2,)).fetchone()["data"])
manifest = copy.deepcopy(raw2["dispatch"])
item = {"id": "stock-1", "awb": "901-87355166", "destination": "KCVG",
        "data": {"awb": "901-87355166", "contents": "E-commerce parcels", "shc": ["ECC"], "pieces": 5, "weight_lbs": 500,
                 "shipper": {"name": "Amazon"}, "consignee": {"name": "Amazon fulfillment center Cincinnati"},
                 "unit_details": [{"weight_lbs": 500, "pieces": 5, "contents": "E-commerce parcels", "shc": ["ECC"]}],
                 "awb_doc": {"vol_m3": 2.0, "origin_handler": "YVR CARGO", "dest_handler": "VANCOUVER CARGO TERMINAL", "track": []}}}
try:
    dispatch.attach_transfers(manifest, [item], raw2)
    loaded = next(s for s in manifest["shipments"] if s["awb"] == "901-87355166")
    check("inventory freight's waybill names this flight's destination handler",
          loaded["awb_doc"]["dest_handler"] == manifest["handlers"]["destination"].upper(), loaded["awb_doc"])
except ValueError as e:
    check("inventory freight loads onto the test flight", False, e)

if failures:
    print(f"\n{len(failures)} FAILED")
    sys.exit(1)
print("\nAll tablet release checks passed")
