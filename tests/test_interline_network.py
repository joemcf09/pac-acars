"""Interline beyond PRA: members publish their networks on the Bridge (gateways and the airports they fly on to).
PAC flights into any member's gateway carry a little freight on for that member, and freight members leave at PAC's
stations for airports PAC flies to comes into PAC's warehouses as transfer freight, delivered back to the Bridge.
Run from the PAC folder: python tests/test_interline_network.py"""
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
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

print("A member's whole load sent as one piece")
check("one 33,069 lb piece is handled as pieces of at most 2,000 lb", bridge.handling_pieces(33069, 1) == 17 and bridge.handling_pieces(300, 6) == 6)
b738_hop = next((r for r in routes if "B738F" in r["aircraft"] and r["origin"]["icao"] not in group.GATEWAYS), None)
saved_waiting = list(waiting)
waiting[:] = [{"id": "FAE-H1", "from_va": "FAE", "gateway": b738_hop["origin"]["icao"], "dest": b738_hop["destination"]["icao"],
               "description": "Express Parcels", "lb": 11023, "pcs": 1, "handed_at": iso(time.time())}]
with A.db() as con:
    bridge.take_inbound(con)
    heavy = con.execute("SELECT * FROM cargo_shipments WHERE booking_key='INTERLINE:FAE-H1'").fetchone()
check("taken in as 6 pieces, not one", heavy and heavy["pieces"] == 6 and json.loads(heavy["data"])["unit_details"][0]["pieces"] == 6, heavy and heavy["pieces"])
with A.db() as con:
    sel = [o for o in cargo_network.transfer_options(con, b738_hop["origin"]["icao"], b738_hop["destination"]["icao"], list(A.ROUTES.values())) if o["id"] == heavy["id"]]
bk = {"mission": dict(b738_hop, payload_lbs=20000), "aircraft": "B738F", "flight_number": b738_hop["id"], "requested_at": time.time(), "ofp": None}
try:
    man = A.build_dispatch_with_transfers(bk, sel)
    loaded = sum(int(p_["weight_lbs"]) for p_ in man["positions"] if p_.get("awb") == heavy["awb"])
    check("it loads on a 737 as transfer cargo, split across positions", sel and loaded == 11023, loaded)
    import shipments
    shipments.enrich(man)
    il = next(x for x in man["shipments"] if x.get("awb") == heavy["awb"])
    check("its air waybill is filled in for the release (volume, dimensions), keeping the partner's terms",
          il["awb_doc"].get("vol_m3") is not None and il["awb_doc"].get("dims") and "INTERLINE" in il["awb_doc"].get("charges_note", ""), il.get("awb_doc"))
except ValueError as e:
    check("it loads on a 737 as transfer cargo, split across positions", False, str(e))
waiting[:] = saved_waiting

print("Delivered back, or given back")
with A.db() as con:
    con.execute("UPDATE cargo_shipments SET status='DELIVERED', current_station=? WHERE id=?", (dest, row["id"]))
    pid = con.execute("""INSERT INTO pireps(filed_at,dep,arr,pilot_id,flight_number,review_status,demo,detail)
        VALUES (?,?,?,'PAC0002','PAC123','Accepted',0,'{}')""", (time.time(), gw, dest)).lastrowid
    con.execute("""INSERT INTO cargo_movements(shipment_id,event_key,event_type,event_time,from_station,to_station,
         pilot_id,flight_number,status,details,pirep_id) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
        (row["id"], "t:1", "FLIGHT_ARRIVAL", time.time(), gw, dest, "PAC0002", "PAC123", "DELIVERED", "{}", pid))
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
writer_available = []


def check_writer(label):
    with closing(sqlite3.connect(A.DB_PATH, timeout=.02)) as peer, peer:
        peer.execute("BEGIN IMMEDIATE")
    writer_available.append(label)


def refresh_call(method, path, body=None):
    calls.append((method, path, body))
    check_writer(path)
    return {"members": []} if path == "/api/public/networks" else {"ok": True}


def refresh_routes():
    check_writer("routes")
    return routes


bridge._call = refresh_call
with A.db() as con:
    con.execute("DELETE FROM bridge_meta WHERE key='published'") if con.execute("SELECT name FROM sqlite_master WHERE name='bridge_meta'").fetchone() else None
with closing(A.db()) as con, patch.dict(bridge.C, routes=refresh_routes):
    bridge.refresh_networks(con, force=True)
check("network refresh releases the writer before route discovery and publication",
      writer_available == ["/api/public/networks", "routes", "/api/v1/network"], writer_available)
pub = next((b for m_, p_, b in calls if p_ == "/api/v1/network"), None)
import hubs
sched = [r for r in routes]
want = {h: sorted({r["destination"]["icao"] for r in sched if r["origin"]["icao"] == h} - {h}) for h in hubs.codes()}
check("PAC publishes each hub with the airports its schedule flies to from there", pub and all(pub["gateways"].get(h) == v for h, v in want.items())
      and all(pub["gateways"][h] for h in hubs.codes()), pub and {k: len(v) for k, v in pub["gateways"].items()})
check("never more airports per gateway than the Bridge keeps", pub and all(len(v) <= 300 for v in pub["gateways"].values()))
check("with no other members, only the hubs", pub and set(pub["gateways"]) == set(hubs.codes()), pub and list(pub["gateways"]))
other = next(r["origin"]["icao"] for r in routes if r["origin"]["icao"] not in hubs.codes())
gws = bridge.publish_gateways(routes, hubs.codes(), [{"code": "FAE", "gateways": {other: ["KLAL"], "KJAX": []}}, {"code": "PAC", "gateways": {"ZZZZ": []}}])
check("a PAC station another member lands at is published too, after the hubs", gws[:len(hubs.codes())] == hubs.codes() and other in gws and "KJAX" not in gws, gws)
many = [{"code": "X", "gateways": {r["origin"]["icao"]: [] for r in routes}}]
check("never more gateways than the Bridge keeps", len(bridge.publish_gateways(routes, hubs.codes(), many)) <= 20)

print("The pilots' Interline page")
group.PARTNERS.update(at=time.time(), members=[
    {"code": "PAC", "name": "Pagani Air Cargo", "gateways": {"KCVG": [dest]}},
    {"code": "FAE", "name": "Florida Air Express", "gateways": {"KMIA": ["MYNN", "TNCM", "MYEH"]}},
    {"code": "ARC", "name": "Arctic Air", "gateways": {"PANC": ["PAYA", "PAOT"]}},
])
waiting[:] = [dict(waiting[0], id="FAE-T3", handed_at=iso(now))]
bridge._call = fake_call
with A.db() as con:
    bridge.take_inbound(con)
    mia = con.execute("SELECT id FROM pireps WHERE arr='KMIA'").fetchone()["id"]
    for i, x in enumerate(on):
        st_, va_, when_ = (("delivered", "FAE", time.strftime("%Y-%m-%dT%H:%M:%SZ")), ("claimed", "FAE", ""), ("waiting", "", ""))[min(i, 2)]
        con.execute("""INSERT OR REPLACE INTO bridge_pieces (id, pirep_id, ref, flight, dest, description, status, carrier_va, carrier_flight, sent_at, delivered_at, updated)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""", (f"PAC-{x['ref']}", mia, x["ref"], r_mia["id"], x["dest"], x["desc"], st_, va_, "FAE7" if va_ else "", now, when_, now))
    v = bridge.interline_view(con, "PAC0002")
    other = bridge.interline_view(con, "PAC0009")
w = next((x for x in v["waiting"] if x["from_va"] == "FAE" and x["description"] == "Seafood, iced"), None)
check("partner freight in PAC's warehouse is listed with where it is and where it goes", w and w["at"] == gw and w["dest"] == dest and w["lb"] == 300 and w["shc"] == ["PER"], w)
check("it names the PAC flight that carries it there", w and w["route"] and w["route"]["from"] == gw and w["route"]["to"] == dest and w["route"]["id"] in A.ROUTES, w and w["route"])
check("and how long before it goes back to the Bridge", w and 9 * 86400 < w["giveback_s"] <= 10 * 86400, w and w["giveback_s"])
mine = [x for x in v["outbound"] if x["flight"] == r_mia["id"]]
check("freight PAC handed on is listed with its PAC flight and pilot", len(mine) == len(on) and all(x["gateway"] == "KMIA" and x["lb"] for x in mine), mine)
check("the pilot who flew it sees it as theirs; others don't", all(x["mine"] for x in mine) and not any(x["mine"] for x in other["outbound"]))
check("status reads Delivered / On its way / Waiting", [x["status"] for x in sorted(mine, key=lambda x: x["ref"])][:1] and {x["status"] for x in mine} <= {"delivered", "on_way", "waiting"}
      and any(x["status"] == "delivered" and x["carrier"] == "FAE" and x["carrier_name"] == "Florida Air Express" for x in mine))
check("a waiting piece says who flies there", all(x["fly_there"] == ["FAE"] for x in mine if x["status"] == "waiting"), [x["fly_there"] for x in mine])
check("stats count this month's deliveries and what's moving", v["stats"]["delivered_month"] >= 1 and v["stats"]["moving"] >= 1 and v["stats"]["members"] == 4, v["stats"])
check("the network shows the other members, not PAC, and PRA's gateways", [m["code"] for m in v["members"]] == ["PRA", "FAE", "ARC"]
      and v["members"][1]["gateways"][0]["dests"] == ["MYNN", "TNCM", "MYEH"], [m["code"] for m in v["members"]])
heavy = [r for r in A.ROUTES.values() if r.get("category") == "Scheduled"]
big_from = next(r["origin"]["icao"] for r in heavy if any(A.FLEET[a]["max_payload_lbs"] < 60000 for a in r["aircraft"])
                and any(A.FLEET[a]["max_payload_lbs"] >= 100000 for a in r["aircraft"]))
rt, _ = bridge._onward_route(heavy, big_from, next(r["destination"]["icao"] for r in heavy if r["origin"]["icao"] == big_from), 0)
check("a light piece gets the nearest PAC flight", rt is not None)
for r0 in [r for r in heavy if r["origin"]["icao"] == big_from][:6]:
    pick, via = bridge._onward_route(heavy, big_from, r0["destination"]["icao"], 90000)
    if pick:
        check(f"a 90,000 lb piece from {big_from} goes on a flight whose aircraft lift it ({pick['id']})",
              max(A.FLEET[a]["max_payload_lbs"] for a in pick["aircraft"]) >= 90000 or not any(
                  max(A.FLEET[a]["max_payload_lbs"] for a in r["aircraft"]) >= 90000 for r in heavy if r["origin"]["icao"] == big_from))
check("the page is for signed-in pilots", A.app.test_client().get("/api/interline").status_code == 401)
check("a signed-in pilot gets it", c.get("/api/interline").status_code == 200 and "waiting" in c.get("/api/interline").json)

print("\nINTERLINE NETWORK TESTS " + ("PASSED" if not failures else f"FAILED: {failures}"))
sys.exit(1 if failures else 0)
