"""Find their freight (Warehouses & lanes › Accounts that need you) and the debrief's Accounts section.
- /api/accounts/freight lists one shipper's freight waiting at a station and which board destinations can carry it,
  using the same rules as the load sheet's transfer cargo, so what it points at can really be loaded.
- Filing a flight stores how it moved each shipper's account: score before → after, tier, and the next tier.
Run from the PAC folder: python tests/test_account_freight.py"""
import json, os, shutil, sqlite3, subprocess, sys, tempfile, time
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
if len(sys.argv) == 1:
    with tempfile.TemporaryDirectory(prefix="pac-acctfreight-") as temp:
        data = Path(temp) / "data"; data.mkdir()
        shutil.copy2(ROOT / "data" / "runways.json", data / "runways.json")
        sys.exit(subprocess.run([sys.executable, __file__, "--isolated"], cwd=ROOT, env=dict(os.environ, PAC_DATA_DIR=str(data))).returncode)
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "tests"))
import accounts, cargo_network  # noqa: E402

failures = []
def check(name, cond, detail=""):
    print(("  ok  " if cond else "  FAIL ") + name + ("" if cond else f" · {detail}"))
    if not cond: failures.append(name)

# ------------------------------------------------------------------ unit: flight_effect and next_tier
con = sqlite3.connect(":memory:"); con.row_factory = sqlite3.Row
cargo_network.migrate(con)
now = time.time()
def ship(i, shipper, status, station="KMIA", dest="KMIA", ago=1, data="{}"):
    con.execute("""INSERT INTO cargo_shipments (id, awb, booking_key, source_awb, origin, destination, current_station, status, shipper,
        consignee, commodity, pieces, gross_weight_lbs, chargeable_weight_kg, priority, handling, security_status, data, created_at, updated_at)
        VALUES (?,?,?,?,'KCVG',?,?,?,?,'C','x',1,1000,450,'P','[]','S',?,?,?)""",
        (f"s{i:030d}", f"901-{i:08d}", f"k{i}", f"x{i}", dest, station, status, shipper, data, now, now - ago * 3600))
def arrive(i, pirep, status, to="KMIA"):
    con.execute("""INSERT INTO cargo_movements (shipment_id, event_key, event_type, event_time, from_station, to_station, pilot_id,
        flight_number, pirep_id, status, details) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
        (f"s{i:030d}", f"pirep:{pirep}:{i}", "FLIGHT_ARRIVAL", now, "KCVG", to, "PAC0001", "PAC100", pirep, status, "{}"))
for i in range(3): ship(i, "Embraer", "DELIVERED_LATE", ago=48)            # earlier history: 70 - 18 = 52, Under review
ship(10, "Embraer", "DELIVERED"); arrive(10, 7, "DELIVERED")               # this flight: one on time
ship(11, "Embraer", "DELIVERED"); arrive(11, 7, "DELIVERED")
ship(12, "Newco", "DELIVERED_LATE"); arrive(12, 7, "DELIVERED_LATE")        # first ever shipment, late
ship(13, "Waypoint", "AT_STATION", station="KMIA", dest="MMMX"); arrive(13, 7, "AT_STATION")   # left on the way
ship(14, "Moved On", "BOOKED", station="KMIA"); arrive(14, 7, "DELIVERED")   # since rebooked: this flight's result no longer stands
eff = {e["shipper"]: e for e in accounts.flight_effect(con, 7, now)}
e = eff["Embraer"]
check("an account's score before and after this flight", (e["score_before"], e["score_after"], e["change"]) == (52, 58, 6), e)
check("its tier and what it needs next", e["tier_before"] == "Under review" and e["tier_after"] == "Under review"
      and e["next_tier"] == "Good" and e["to_next"] == 4, e)
n = eff["Newco"]
check("a brand-new account starts at 70 and the late delivery shows", (n["score_before"], n["score_after"], n["new_account"]) == (70, 64, True)
      and n["tier_after"] == "Under review", n)
w = eff["Waypoint"]
check("freight left on the way doesn't change the account yet", w["change"] == 0 and w["pending"] == 1
      and "Left at KMIA for MMMX" in w["awbs"][0]["result"], w)
check("a result that no longer stands isn't counted", eff["Moved On"]["change"] == 0 and eff["Moved On"]["awbs"][0]["result"] == "Changed since this flight", eff["Moved On"])
check("losses are listed first", accounts.flight_effect(con, 7, now)[0]["shipper"] == "Newco")
check("asking again gives the same answer (filing retry)", accounts.flight_effect(con, 7, now) == accounts.flight_effect(con, 7, now))
check("next tier at the top is none", accounts.next_tier(90) == (None, 0) and accounts.next_tier(84) == ("Preferred", 1)
      and accounts.next_tier(49) == ("Under review", 1) and accounts.next_tier(70) == ("Preferred", 5))
check("a flight with no shipper freight has no section", accounts.flight_effect(con, 999, now) == [])

# shipper_freight: claims, other stations, and which destinations can carry it
ship(20, "Embraer", "AT_STATION", station="SBGR", dest="KMIA", data=json.dumps({"deadline": now + 86400}))
ship(21, "Embraer", "AT_STATION", station="SBGR", dest="KFLL")
ship(22, "Embraer", "AT_STATION", station="SBGR", dest="KMIA")
ship(23, "Embraer", "AT_STATION", station="SBKP", dest="KMIA")             # another station
ship(24, "Other Co", "AT_STATION", station="SBGR", dest="KMIA")            # another shipper
con.execute("UPDATE cargo_shipments SET claimed_by='PAC0099', claimed_until=? WHERE id=?", (now + 3600, f"s{22:030d}"))
routes = [{"category": "Scheduled", "origin": {"icao": "KMIA"}, "destination": {"icao": "KFLL"}}]
cargo_network.set_context(near=lambda a, b: 20 if {a, b} == {"KMIA", "KFLL"} else 2000, routes=lambda: routes)
f = cargo_network.shipper_freight(con, "Embraer", "sbgr", ["KMIA", "KJFK", "KMIA"], routes, "PAC0001", now)
by = {x["awb"]: x for x in f["shipments"]}
check("only that shipper's freight at that station, not claimed by another pilot",
      sorted(by) == ["901-00000020", "901-00000021"] and f["held_by_others"] == 1, f)
check("a flight to its destination carries it, with its deadline", by["901-00000020"]["carry_to"] == ["KMIA"]
      and by["901-00000020"]["deadline"] and by["901-00000020"]["truck_from"] == [], by["901-00000020"])
check("PAC flies on from KMIA to KFLL, so a KMIA flight carries KFLL freight too", by["901-00000021"]["carry_to"] == ["KMIA"]
      and by["901-00000021"]["truck_from"] == [], by["901-00000021"])
f2 = cargo_network.shipper_freight(con, "Embraer", "SBGR", ["KJFK"], routes, "PAC0001", now)
check("no board flight that goes there: nothing to carry it", all(not x["carry_to"] for x in f2["shipments"]), f2)
f3 = cargo_network.shipper_freight(con, "Embraer", "SBGR", ["KMIA"], routes, "PAC0099", now)
check("the pilot who claimed it sees it as theirs", any(x["claimed_by_me"] for x in f3["shipments"]) and f3["held_by_others"] == 0, f3)
routes.clear()
f4 = cargo_network.shipper_freight(con, "Embraer", "SBGR", ["KFLL"], routes, "PAC0001", now)
check("within 300 nm with no onward flight: by truck", next(x for x in f4["shipments"] if x["destination"] == "KMIA")["truck_from"] == ["KFLL"], f4)

# ------------------------------------------------------------------ the app: fly, file, debrief, find their freight
import analysis  # noqa: E402
import app as A  # noqa: E402
from flightgen import fly  # noqa: E402
from tracker import FlightRecorder  # noqa: E402
c = A.app.test_client()
c.post("/api/auth/setup", json={"password": "Acct-Test-1"})
c.post("/api/settings", json={"enforce_pilot_location": False, "enforce_airframes": False, "enforce_ranks": False,
                              "require_type_ratings": False, "require_release_signature": False, "cargo_orders_enabled": False})
check("signed out: no freight lookup", A.app.test_client().post("/api/accounts/freight", json={"shipper": "x", "station": "KCVG"}).status_code == 401)
check("a shipper and a station are needed", c.post("/api/accounts/freight", json={"shipper": "", "station": "KCVG"}).status_code == 400)
rw = analysis.runways(A.DATA)
onward = None
for route in [r for r in A.ROUTES.values() if r.get("category") == "Scheduled"][:60]:
    ac = next(a for a in route["aircraft"] if a in A.FLEET)
    ls = c.post("/api/plan/loadsheet", json={"mission_id": route["id"], "aircraft": ac}).json
    if any((s.get("destination") or {}).get("icao") not in (None, route["destination"]["icao"]) for s in ls.get("shipments", [])):
        onward = (route, ac, ls); break
route, ac, ls = onward
c.delete("/api/booking")
b = c.post("/api/booking", json={"mission_id": route["id"], "aircraft": ac, "manifest_seed": ls["seed"], "zone_ack": True}).json
o, d = route["origin"]["icao"], route["destination"]["icao"]
c.post("/api/acars/app/start", json={"source": "MSFS", "requested_at": b["requested_at"]})
rec = FlightRecorder(b)
for s_ in fly(o, rw[o][0][0], d, rw[d][0][0], td_fpm=-150):
    rec.update(s_)
c.post("/api/acars/app/complete", json={"record": rec.export(), "requested_at": b["requested_at"], "source": "MSFS"})
filed = c.post("/api/pirep", json={"remarks": "accounts"})
acc_list = ((filed.json or {}).get("debrief") or {}).get("accounts")
check("filing returns the debrief's Accounts section", filed.status_code == 200 and isinstance(acc_list, list) and acc_list, filed.json and filed.json.get("debrief"))
with A.db() as con2:
    row = con2.execute("SELECT id, status, detail FROM pireps ORDER BY id DESC LIMIT 1").fetchone()
    stored = json.loads(row["detail"])["debrief"].get("accounts")
    shippers = {r[0] for r in con2.execute("""SELECT DISTINCT s.shipper FROM cargo_movements m JOIN cargo_shipments s ON s.id=m.shipment_id
        WHERE m.pirep_id=? AND m.event_type='FLIGHT_ARRIVAL'""", (row["id"],))}
    sid, shipper = con2.execute("SELECT id, shipper FROM cargo_shipments WHERE status='AT_STATION' AND current_station=? AND shipper!=''", (d,)).fetchone()
check("it's stored with the PIREP, so the report shows it later", stored == acc_list, (stored, acc_list))
check("every shipper on the flight is in it", {a["shipper"] for a in acc_list} == shippers, ({a["shipper"] for a in acc_list}, shippers))
delivered = [a for a in acc_list if a["on_time"] or a["late"]]
check("delivered accounts moved by +3 on time / -6 late", all(a["change"] == 3 * a["on_time"] - 6 * a["late"] or a["score_after"] in (0, 100) for a in delivered), delivered)
pend = [x for a in acc_list for x in a["awbs"] if x["result"].startswith("Left at")]
check("onward freight is shown as still on its way, without changing the account", pend
      and all(a["change"] == 3 * a["on_time"] - 6 * a["late"] - 10 * a["failed"] for a in acc_list if a["score_after"] not in (0, 100)), acc_list)
report = c.get(f"/api/pireps/{row['id']}")
if report.status_code == 200:
    check("the PIREP report carries the section", json.dumps(report.json).count('"score_before"') >= len(acc_list))

# Find their freight from the onward station: same answer as the load sheet's transfer cargo
outs = [r2 for r2 in A.ROUTES.values() if r2["origin"]["icao"] == d and r2.get("category") == "Scheduled"]
dests = sorted({r2["destination"]["icao"] for r2 in outs})
r = c.post("/api/accounts/freight", json={"shipper": shipper, "station": d, "destinations": dests}).json
mine = next((x for x in r["shipments"] if x["id"] == sid), None)
check("the onward freight is listed for its shipper at that station", mine is not None, r)
agree, tried = True, 0
for r2 in outs[:25]:
    ac2 = next(a for a in r2["aircraft"] if a in A.FLEET)
    opts = c.post("/api/plan/loadsheet", json={"mission_id": r2["id"], "aircraft": ac2}).json.get("transfer_options") or []
    on_sheet = any(t["id"] == sid for t in opts)
    if on_sheet != (r2["destination"]["icao"] in mine["carry_to"]):
        agree = False
    tried += 1
    if on_sheet:
        ls2 = c.post("/api/plan/loadsheet", json={"mission_id": r2["id"], "aircraft": ac2, "cargo_transfer_ids": [sid]})
        check(f"a flight it points at ({r2['id']}) takes it on the load sheet", ls2.status_code == 200 and sid in (ls2.json.get("cargo_transfer_ids") or []), ls2.json)
check(f"its flights match the load sheet's transfer cargo on {tried} departures", agree)
print("\nACCOUNT FREIGHT TEST " + ("PASSED" if not failures else f"FAILED: {failures}"))
sys.exit(1 if failures else 0)
