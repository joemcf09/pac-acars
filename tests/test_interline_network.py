"""Interline beyond PRA: members publish their networks on the Bridge (gateways and the airports they fly on to).
PAC flights into any member's gateway carry a little freight on for that member, and freight members leave at PAC's
stations for airports PAC flies to comes into PAC's warehouses as transfer freight, delivered back to the Bridge.
Run from the PAC folder: python tests/test_interline_network.py"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
if len(sys.argv) == 1:
    with tempfile.TemporaryDirectory(prefix="pac-ilnet-") as temp:
        data = Path(temp) / "data"; data.mkdir()
        shutil.copy2(ROOT / "data" / "runways.json", data / "runways.json")
        sys.exit(subprocess.run([sys.executable, __file__, "--isolated"], cwd=ROOT, env=dict(os.environ, PAC_DATA_DIR=str(data))).returncode)
sys.path.insert(0, str(ROOT))
import app as A  # noqa: E402
import bridge  # noqa: E402
import cargo_network  # noqa: E402
import dispatch  # noqa: E402
import group  # noqa: E402

failures = []
def check(name, cond, detail=""):
    print(("  ok  " if cond else "  FAIL ") + name + ("" if cond else f" · {detail}"))
    if not cond: failures.append(name)

routes = [r for r in A.ROUTES.values() if r.get("category") == "Scheduled"]
into = lambda icao: next(r for r in routes if r["destination"]["icao"] == icao)
group.PARTNERS.update(at=time.time(), members=[
    {"code": "PAC", "name": "Pagani Air Cargo", "gateways": {"KCVG": []}},
    {"code": "PRA", "name": "Pagani Remote Aviation", "gateways": {"PANC": ["PAMC"]}},
    {"code": "FAE", "name": "Florida Air Express", "gateways": {"KMIA": ["MYNN", "TNCM", "MYEH"]}},
    {"code": "ARC", "name": "Arctic Air", "gateways": {"PANC": ["PAYA", "PAOT"], "PAFA": []}},
])

print("Who flies on from where")
check("PAC and PRA aren't partners (PRA has its own village freight)", [p["code"] for p in group.partners_at("PANC")] == ["ARC"])
check("a member that names no airports gets nothing (PAC never guesses its routes)", group.partners_at("PAFA") == [])
check("Miami: Florida", [p["code"] for p in group.partners_at("KMIA")] == ["FAE"])
pcs = [x for i in range(100) for x in group.partner_cargo(f"s{i}", "KMIA")]
check("Miami freight goes only to Florida's airports, 800 lb at most per member and flight",
      pcs and all(x["dest"] in {"MYNN", "TNCM", "MYEH"} and x["partner"] == "FAE" for x in pcs)
      and all(sum(x["lb"] for x in group.partner_cargo(f"s{i}", "KMIA")) <= 800 for i in range(100)))
check("each piece says who flies it on", all(x["partner_name"] == "Florida Air Express" and x["ref"].startswith("IL-FAE-") for x in pcs))

print("On the load sheet")
pilot = {"name": "Bob", "id": "PAC0002", "rank": "First Officer"}
def flight(icao, n):
    r = into(icao); ac = next(a for a in r["aircraft"] if a in A.FLEET)
    return r, ac, dispatch.generate({"mission": dict(r), "aircraft": ac, "flight_number": r["id"], "requested_at": 1767225600 + n}, A.FLEET, pilot)
r_mia, ac_mia, d_mia = flight("KMIA", 1)
on = d_mia.get("onward") or []
check("a PAC flight into Miami carries freight on for Florida", on and all(x.get("partner") == "FAE" for x in on), on)
check("it rides in a loaded unit (weight already in the load)", all(x.get("pos") in {p["pos"] for p in d_mia["positions"]} for x in on))
r_anc, ac_anc, d_anc = flight("PANC", 2)
kinds = {x.get("partner") or "PRA" for x in d_anc.get("onward") or []}
check("a flight into Anchorage carries for PRA's villages and for Arctic Air", kinds == {"PRA", "ARC"}, kinds)
r_x, ac_x, d_x = flight(next(r["destination"]["icao"] for r in routes if r["destination"]["icao"] not in ("KMIA", "PANC", "PAFA") and r["destination"]["icao"] not in group.GATEWAYS), 3)
check("a flight into an airport no member uses carries none", not d_x.get("onward"))

print("Handed to the Bridge, and the PRA feed unchanged")
now = time.time()
with A.db() as con:
    for i, (r, ac, d) in enumerate(((r_mia, ac_mia, d_mia), (r_anc, ac_anc, d_anc))):
        con.execute("""INSERT INTO pireps (filed_at, flight_number, aircraft, registration, dep, arr, block_min, landing_rate, score, demo,
                       pilot_id, review_status, detail) VALUES (?,?,?,?,?,?,?,?,?,0,'PAC0002','Accepted',?)""",
                    (now - 600 * (i + 1), r["id"], ac, "N100PC", r["origin"]["icao"], r["destination"]["icao"], 300, -150, 90, json.dumps({"dispatch": d})))
    todo = bridge.pieces_to_send(con)
    feed = group.gateway_handoffs(con, now - 86400)
got = {t["piece"]["ref"]: t["piece"] for t in todo}
check("every partner piece goes to the Bridge with its gateway and airport name",
      all(x["ref"] in got and got[x["ref"]]["gateway"] == "KMIA" and got[x["ref"]]["dest_name"] for x in on), (list(got), on))
check("PRA's village pieces still go too", any(p["gateway"] == "PANC" and p["ref"].startswith("PRA-") for p in got.values()))
check("PRA's own feed only has PRA's freight", feed and all(not c.get("partner") for h in feed for c in h["cargo"]) and all(h["gateway"] == "PANC" for h in feed), feed)

c = A.app.test_client(); c.post("/api/auth/setup", json={"password": "Ilnet-Test-1"})
with A.db() as con:
    pid = con.execute("SELECT id FROM pireps WHERE arr='KMIA'").fetchone()["id"]
h = c.get(f"/api/logbook/{pid}").json.get("handed_to_pra") or {}
check("the Miami flight report lists the freight for Florida", h.get("partners") == ["Florida Air Express"] and len(h.get("pieces", [])) == len(on)
      and all(x["partner"] == "FAE" for x in h["pieces"]), h)

print("Freight from members into PAC's warehouses")
hop = next(r for r in routes if r["origin"]["icao"] != r["destination"]["icao"] and r["origin"]["icao"] not in group.GATEWAYS)
gw, dest = hop["origin"]["icao"], hop["destination"]["icao"]
iso = lambda t: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))
waiting = [
    {"id": "FAE-T1", "from_va": "FAE", "gateway": gw, "dest": dest, "description": "Seafood, iced", "lb": 300, "pcs": 6, "shc": ["PER"], "handed_at": iso(now), "arrived_flight": "FAE12"},
    {"id": "ARC-V1", "from_va": "ARC", "gateway": "PANC", "dest": "PAMC", "description": "Village freight", "lb": 50, "handed_at": iso(now)},
    {"id": "ARC-X1", "from_va": "ARC", "gateway": "ZZZZ", "dest": dest, "description": "Not a PAC station", "lb": 50, "handed_at": iso(now)},
    {"id": "ARC-N1", "from_va": "ARC", "gateway": "PANC", "dest": "PAYA", "description": "Arctic Air's own airport", "lb": 50, "handed_at": iso(now)},
]
calls = []
def fake_call(method, path, body=None):
    calls.append((method, path, body))
    return {"shipments": waiting} if path.startswith("/api/v1/shipments/waiting") else {"ok": True}
bridge._call = fake_call
with A.db() as con:
    n = bridge.take_inbound(con)
    row = con.execute("SELECT * FROM cargo_shipments WHERE booking_key='INTERLINE:FAE-T1'").fetchone()
    opts = cargo_network.transfer_options(con, gw, dest, list(A.ROUTES.values()))
check("PAC takes the piece it can fly, and only that one", n == 1 and [c_[1] for c_ in calls if c_[1].endswith("/claim")] == ["/api/v1/shipments/FAE-T1/claim"], calls)
check("it waits in PAC's warehouse at the gateway", row and row["current_station"] == gw and row["status"] == "AT_STATION" and row["destination"] == dest, dict(row) if row else None)
check("a PAC pilot flying there sees it as transfer freight", any(o["id"] == row["id"] for o in opts))
data = json.loads(row["data"])
check("its paperwork says who brought it", data["interline"]["from_va"] == "FAE" and "FAE12" in data["story"] and data["unit_details"][0]["weight_lbs"] == 300)
check("village freight is left for PRA, others' airports for them", not any("ARC-V1" in c_[1] or "ARC-N1" in c_[1] for c_ in calls))
calls.clear()
with A.db() as con:
    bridge.take_inbound(con)
check("taken once only", not any(c_[1].endswith("/claim") for c_ in calls))

print("Delivered back, or given back")
with A.db() as con:
    con.execute("UPDATE cargo_shipments SET status='DELIVERED', current_station=? WHERE id=?", (dest, row["id"]))
    con.execute("""INSERT INTO cargo_movements (shipment_id, event_key, event_type, event_time, from_station, to_station, pilot_id, flight_number, status, details)
                   VALUES (?,?,?,?,?,?,?,?,?,?)""", (row["id"], "t:1", "ARRIVED", time.time(), gw, dest, "PAC0002", "PAC123", "DELIVERED", "{}"))
    calls.clear(); bridge.settle_inbound(con)
    st = con.execute("SELECT status, flight FROM bridge_inbound WHERE bridge_id='FAE-T1'").fetchone()
check("PAC tells the Bridge it delivered, with the flight", ("POST", "/api/v1/shipments/FAE-T1/deliver", {"flight": "PAC123", "pilot": "PAC0002"}) in calls, calls)
check("and records it", st["status"] == "delivered" and st["flight"] == "PAC123")
waiting[:] = [dict(waiting[0], id="FAE-T2", handed_at=iso(now - 3 * 86400))]
with A.db() as con:
    bridge.take_inbound(con)
    con.execute("UPDATE bridge_inbound SET taken_at=? WHERE bridge_id='FAE-T2'", (time.time() - 11 * 86400,))
    calls.clear(); bridge.settle_inbound(con)
    st = con.execute("SELECT b.status, s.status AS s FROM bridge_inbound b JOIN cargo_shipments s ON s.id=b.shipment_id WHERE b.bridge_id='FAE-T2'").fetchone()
check("freight PAC never moved goes back to the Bridge after 10 days", ("POST", "/api/v1/shipments/FAE-T2/release", None) in calls and st["status"] == "released" and st["s"] == "WITHDRAWN", (calls, dict(st)))

print("What PAC tells the Bridge")
calls.clear()
bridge._call = lambda m, path, body=None: (calls.append((m, path, body)) or ({"members": []} if path == "/api/public/networks" else {"ok": True}))
with A.db() as con:
    con.execute("DELETE FROM bridge_meta WHERE key='published'") if con.execute("SELECT name FROM sqlite_master WHERE name='bridge_meta'").fetchone() else None
    bridge.refresh_networks(con, force=True)
pub = next((b for m_, p_, b in calls if p_ == "/api/v1/network"), None)
import hubs
sched = [r for r in routes]
want = {h: sorted({r["destination"]["icao"] for r in sched if r["origin"]["icao"] == h} - {h}) for h in hubs.codes()}
check("PAC publishes each hub with the airports its schedule flies to from there", pub and pub["gateways"] == want
      and all(pub["gateways"][h] for h in hubs.codes()), pub and {k: len(v) for k, v in pub["gateways"].items()})
check("never more airports per gateway than the Bridge keeps", pub and all(len(v) <= 300 for v in pub["gateways"].values()))

print("\nINTERLINE NETWORK TESTS " + ("PASSED" if not failures else f"FAILED: {failures}"))
sys.exit(1 if failures else 0)
