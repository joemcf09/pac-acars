"""PRA's gateways: PAC freight is handed to PRA at Anchorage, Athens, Port Moresby, Boise and Keflavík, each piece bound
for a strip PRA really flies to from there (straight, by truck to McCall, or via Mount Hagen).
Run from the PAC folder: python tests/test_gateways.py"""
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
    with tempfile.TemporaryDirectory(prefix="pac-gw-") as temp:
        data = Path(temp) / "data"; data.mkdir()
        shutil.copy2(ROOT / "data" / "runways.json", data / "runways.json")
        sys.exit(subprocess.run([sys.executable, __file__, "--isolated"], cwd=ROOT, env=dict(os.environ, PAC_DATA_DIR=str(data))).returncode)
sys.path.insert(0, str(ROOT))
import app as A  # noqa: E402
import bridge  # noqa: E402
import dispatch  # noqa: E402
import group  # noqa: E402

failures = []
def check(name, cond, detail=""):
    print(("  ok  " if cond else "  FAIL ") + name + ("" if cond else f" · {detail}"))
    if not cond: failures.append(name)

# where PRA's legs go from each gateway (pra-site src/legs.json, November 2026): straight, by truck to McCall, via Mount Hagen
PRA_FROM = {
    "LGAV": {"LGSO", "LGPL", "LGIK", "LGML", "LGNX", "LGSR", "LGKC", "LGLE"},                  # + LGIR, which PAC flies itself
    "AYPY": {"AYMH", "AYKM", "AYGN"} | {"AYGA", "AYTA", "AYNZ", "AYWK", "AYKI", "AYMD", "AYMN"},  # direct | via Mount Hagen
    "KBOI": {"KSMN", "KSUN"} | {"3U2", "U60", "U79", "2U7", "KMSO"},                          # direct | trucked to McCall
    "BIKF": {"BIIS", "BIGJ", "BIGR", "BIVM", "BIHN", "BIVO"},
}
check("five gateways", set(group.GATEWAYS) == {"PANC", "LGAV", "AYPY", "KBOI", "BIKF"})
for gw, strips in PRA_FROM.items():
    check(f"{gw}: PAC sends freight only where PRA flies on", set(group.GATEWAYS[gw]["strips"]) == strips,
          set(group.GATEWAYS[gw]["strips"]) ^ strips)
    pieces = [x for i in range(200) for x in group.onward_cargo(f"s{i}", gateway=gw)]
    check(f"{gw}: every piece is for one of its strips, 1,000 lb at most per flight",
          pieces and all(x["dest"] in strips for x in pieces)
          and all(sum(x["lb"] for x in group.onward_cargo(f"s{i}", gateway=gw)) <= 1000 for i in range(200)))
    check(f"{gw}: freight reaches most of its strips over time", len({x["dest"] for x in pieces}) >= len(strips) * 0.6,
          strips - {x["dest"] for x in pieces})
    for row in group.REGION_FREIGHT[gw]:
        check(f"{gw}: '{row[0]}' only goes to strips PRA flies to", row[7] is None or set(row[7]) <= strips, row[7])
check("Heraklion freight stays on PAC (PAC flies there itself)", "LGIR" not in group.GATEWAYS["LGAV"]["strips"])
check("Anchorage keeps its pieces exactly as before", group.onward_cargo("seed-1") == group.onward_cargo("seed-1", gateway="PANC"))
check("a non-gateway gets nothing", group.onward_cargo("x", gateway="KCVG") == [])

# PAC flies into every gateway
routes = list(A.ROUTES.values())
for gw in group.GATEWAYS:
    check(f"PAC has scheduled flights into {gw}", any(r["destination"]["icao"] == gw for r in routes))

# a flight into Athens carries Greek island freight; filed and accepted, it goes to the Bridge as LGAV freight
print("Handing freight over at the new gateways")
now = time.time()
sent = {}
with A.db() as con:
    for i, gw in enumerate(["LGAV", "AYPY", "KBOI", "BIKF"]):
        r = next(r for r in routes if r["destination"]["icao"] == gw)
        ac = next(a for a in r["aircraft"] if a in A.FLEET)
        bk = {"mission": dict(r), "aircraft": ac, "flight_number": r["id"], "requested_at": 1767225600 + i}
        d = dispatch.generate(bk, A.FLEET, {"name": "Bob", "id": "PAC0002", "rank": "First Officer"})
        on = d.get("onward") or []
        check(f"a PAC flight into {gw} carries freight for PRA", 1 <= len(on) <= 4 and all(x["dest"] in PRA_FROM[gw] for x in on), on)
        sent[gw] = on
        con.execute("""INSERT INTO pireps (filed_at, flight_number, aircraft, registration, dep, arr, block_min, landing_rate, score, demo,
                       pilot_id, review_status, detail) VALUES (?,?,?,?,?,?,?,?,?,0,'PAC0002','Accepted',?)""",
                    (now - 600 * (i + 1), r["id"], ac, "N100PC", r["origin"]["icao"], gw, 300, -150, 90, json.dumps({"dispatch": d})))
    todo = bridge.pieces_to_send(con)
by_gw = {}
for t in todo:
    by_gw.setdefault(t["piece"]["gateway"], []).append(t["piece"])
for gw, on in sent.items():
    got = by_gw.get(gw, [])
    check(f"{gw}: every piece goes to the Bridge with its gateway and strip name",
          sorted(p["ref"] for p in got) == sorted(x["ref"] for x in on)
          and all(p["dest_name"] == group.GATEWAYS[gw]["strips"][p["dest"]] for p in got), (got, on))

# the PAC pilot's report shows where the freight they flew into the gateway went
print("Handed to PRA on the PAC flight report")
with A.db() as con:
    pid = con.execute("SELECT id FROM pireps WHERE arr='BIKF'").fetchone()["id"]
    first = sent["BIKF"][0]
    con.execute("""INSERT INTO bridge_pieces (id, pirep_id, ref, flight, dest, description, status, carrier_va, carrier_flight, delivered_at)
                   VALUES (?,?,?,?,?,?,'delivered','PRA','PRA240','2026-11-20T12:00:00Z')""",
                (f"PAC-{first['ref']}", pid, first["ref"], "X", first["dest"], first["desc"]))
c = A.app.test_client()
c.post("/api/auth/setup", json={"password": "Gateway-Test-1"})
rep = c.get(f"/api/logbook/{pid}").json
h = rep.get("handed_to_pra") or {}
check("a flight into Keflavík lists every piece it brought for PRA", h.get("gateway") == "BIKF" and len(h.get("pieces", [])) == len(sent["BIKF"]), h)
got = {x["ref"]: x for x in h.get("pieces", [])}
check("a piece PRA delivered shows who flew it", got.get(first["ref"], {}).get("status") == "delivered" and got[first["ref"]]["carrier_flight"] == "PRA240", got)
check("pieces not on the Bridge yet say so", all(x["status"] == "not_sent" for r_, x in got.items() if r_ != first["ref"]), got)
with A.db() as con:
    other = con.execute("SELECT id FROM pireps ORDER BY id LIMIT 1").fetchone()["id"]
    con.execute("UPDATE pireps SET arr='KCVG' WHERE id=?", (other,))
check("a flight that didn't end at a gateway has no such section", c.get(f"/api/logbook/{other}").json.get("handed_to_pra") is None)
print("\nGATEWAY TESTS " + ("PASSED" if not failures else f"FAILED: {failures}"))
sys.exit(1 if failures else 0)
