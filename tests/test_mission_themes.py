"""Themed missions carry their own freight to places that make sense.

A circus flies its big top, poles and props, never relief tarpaulins picked up because "tent" is a relief word. Every
job-board theme and urgent request has a written manifest (cargo_themes); everything else is matched item by item on
whole words of the cargo description (dispatch.CATALOG). Themes only go where they make sense (mission_places).
Run from the PAC folder: python tests/test_mission_themes.py"""
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
if len(sys.argv) == 1:
    with tempfile.TemporaryDirectory(prefix="pac-themes-") as temp:
        data = Path(temp) / "data"; data.mkdir()
        shutil.copy2(ROOT / "data" / "runways.json", data / "runways.json")
        sys.exit(subprocess.run([sys.executable, __file__, "--isolated"], cwd=ROOT, env=dict(os.environ, PAC_DATA_DIR=str(data))).returncode)
sys.path.insert(0, str(ROOT))
import app as A  # noqa: E402
import cargo_themes as T  # noqa: E402
import companies  # noqa: E402
import dispatch  # noqa: E402
import missiongen  # noqa: E402
import mission_places as MP  # noqa: E402
import shipments  # noqa: E402
import va  # noqa: E402

failures = []
def check(name, cond, detail=""):
    print(("  ok  " if cond else "  FAIL ") + name + ("" if cond else f" · {str(detail)[:600]}"))
    if not cond: failures.append(name)

names = lambda pool: [it[0] for it in pool]

print("Every theme has its own manifest")
kinds, urgent = {t[0] for t in va.JOB_TEMPLATES}, {u["kind"] for u in va.URGENT_KINDS}
check("every job-board theme has one", kinds == set(T.JOB), kinds ^ set(T.JOB))
check("every urgent request has one", urgent == set(T.URGENT), urgent ^ set(T.URGENT))
items = [(k, t, it) for table in (T.JOB, T.URGENT, T.SHORT) for k, t in table.items() for it in t["items"]]
check("handling codes are real", all(c in dispatch.SHC_NAMES for _, _, it in items for c in it[1]),
      [(k, it[1]) for k, _, it in items if any(c not in dispatch.SHC_NAMES for c in it[1])])
check("dangerous goods are on the NOTOC list", all(it[2] is None or it[2] in dispatch.DG for _, _, it in items))
check("the shipper comes from a business PAC knows", all(t["sector"] in companies.SHIPPERS for _, t, _ in items))
check("each theme can fill any aircraft (one item has no unit limit)",
      all(any(not it[3] for it in t["items"]) for table in (T.JOB, T.URGENT) for t in table.values()))
check("an item means one thing wherever it appears", len(T.GOODS) == len({it[0] for _, _, it in items}) and
      all(T.GOODS[it[0]][:4] == tuple(it[4:8]) for _, _, it in items))

print("The load sheet carries the theme, and only the theme")
for k, t in list(T.JOB.items()) + [("urgent:" + k, t) for k, t in T.URGENT.items()]:
    m = {"urgent_kind": k[7:]} if k.startswith("urgent:") else {"job_type": k}
    if names(dispatch.pool_for("anything", "Humanitarian", m)) != [it[0] for it in t["items"]]:
        check(f"{k}: manifest is the theme's", False, names(dispatch.pool_for("anything", "", m)))
check("all themes' manifests are their own", not [f for f in failures if f.endswith("manifest is the theme's")])

route = next(r for r in A.ROUTES.values() if r.get("category") == "Scheduled" and "B752F" in r["aircraft"])
circus = dict(route, id="PAC9698", title="Circus on tour to Los Angeles", category="Sports & events", priority="Standard",
              job=True, job_kind="cargo", job_type="Circus", cargo="A circus tent, rigging and props", payload_lbs=51000)
booking = {"mission": circus, "aircraft": "B752F", "flight_number": "PAC9698", "requested_at": 1_790_000_000, "ofp": None}
d = A.build_dispatch_with_transfers(booking, [])
contents = {p["contents"] for p in d["positions"]}
circus_items = {it[0] for it in T.JOB["Circus"]["items"]}
check("the circus flight carries its big top, rigging, seating and props", contents and contents <= circus_items, contents)
check("and no relief supplies", not any("Relief" in c or "rations" in c or "Satellite phones" in c for c in contents), contents)
check("the load sheet records the theme", d.get("theme") == "job:Circus")
shipments.add(d)
sh = d["shipments"]
check("its shipments are touring freight, from touring companies", all(s["sector"] == "tour" for s in sh), [s["sector"] for s in sh])
shipments.enrich(d)
docs = [s.get("awb_doc") or {} for s in d["shipments"]]
check("the air waybills declare circus goods to customs", any("CIRCUS TENT CANVAS" in json.dumps(x) for x in docs) or
      any("TENT POLES" in json.dumps(x) for x in docs) or any("COSTUMES" in json.dumps(x) for x in docs),
      [x.get("goods") or x.get("nature") for x in docs][:3])

print("Shippers and consignees are the right businesses, in the right city")
check("every short regional widebody story has its own manifest", {sc["key"] for sc in __import__("short_heavy_jobs").SCENARIOS} == set(T.SHORT))
check("every theme company list is for a real theme", all(T.by_key(k) for k in T.COMPANIES), [k for k in T.COMPANIES if not T.by_key(k)])
check("every theme company list has a fallback for anywhere", all(any("*" in w for _, w in rows) for v in T.COMPANIES.values() for rows in v.values()))
SITES = ("tour", "art", "zoo", "racehorses", "space", "semis", "mining", "polar", "valuables", "showcars", "automotive")
NETWORKS = {"Kenya Wildlife Service", "Japan Racing Association"}
loose = [(sec, n) for sec in SITES for n, w in companies.CONSIGNEES[sec]
         if "{city}" not in n and n not in NETWORKS and not all(len(x) == 4 and x.isalpha() and x.isupper() for x in w)]
check("single-site consignees (arenas, museums, zoos, plants, banks...) only appear at their own airports", not loose, loose[:8])
tags = [x for tb in (companies.CONSIGNEES, companies.SHIPPERS) for rows in tb.values() for _, w in rows for x in w] + \
       [x for v in T.COMPANIES.values() for rows in v.values() for _, w in rows for x in w]
bad = sorted({x for x in tags if len(x) == 4 and x.isalpha() and x.isupper() and x not in A.AIRPORTS})
check("every airport a company is tagged with is one PAC knows", not bad, bad)

def paperwork(m, o, de, ac="B752F", lbs=51000):
    mm = dict(route, id="PAC9" + str(abs(hash((o, de, str(m)))) % 999), title="t", payload_lbs=lbs, origin=A.airport_obj(o), destination=A.airport_obj(de), **m)
    dd = A.build_dispatch_with_transfers({"mission": mm, "aircraft": ac, "flight_number": mm["id"], "requested_at": 1_790_000_000, "ofp": None}, [])
    shipments.add(dd)
    return dd["shipments"]
sh = paperwork({"job": True, "job_type": "Circus", "category": "Sports & events", "cargo": "A circus tent, rigging and props"}, "KLAX", "PABR")
check("a circus is shipped by a circus, to a venue in the town it plays", all(s["shipper"]["name"] in ("Ringling Bros. and Barnum & Bailey", "Big Apple Circus", "Cirque du Soleil")
      and "Utqiaġvik" in s["consignee"]["name"] for s in sh), [(s["shipper"]["name"], s["consignee"]["name"]) for s in sh])
sh = paperwork({"job": True, "job_type": "Circus", "category": "Sports & events", "cargo": "x"}, "EDDM", "LSZH")
check("a German circus leaves from Germany", all(s["shipper"]["name"] in ("Circus Krone", "Circus Roncalli", "Cirque du Soleil") for s in sh), [s["shipper"]["name"] for s in sh])
sh = paperwork({"job": True, "job_type": "Short-haul heavies", "short_heavy": True, "scenario": "hatching_eggs", "category": "Special cargo",
                "cargo": "Hatching eggs in ventilated trays"}, "KSLC", "KBOI", "B748F", 50000)
check("hatching eggs come from a poultry breeder and go to a hatchery, as hatching eggs (HEG)",
      all(s["shipper"]["name"] in ("Aviagen", "Cobb-Vantress", "Hy-Line International", "Hendrix Genetics") and "hatchery" in s["consignee"]["name"].lower()
          and "HEG" in s["shc"] for s in sh), [(s["shipper"]["name"], s["consignee"]["name"], s["shc"]) for s in sh])
sh = paperwork({"job": True, "job_type": "Concert", "category": "Express", "cargo": "x"}, "KORD", "KDEN")
check("a concert rig goes to a venue in Denver, not Madison Square Garden", all(s["consignee"]["name"] in ("Empower Field at Mile High",) or "Denver" in s["consignee"]["name"]
      for s in sh), [s["consignee"]["name"] for s in sh])
sh = paperwork({"job": True, "job_type": "Telescope", "category": "Heavy lift", "cargo": "x"}, "KTUS", "PHTO")
check("a telescope mirror goes from a mirror lab to an observatory", all("Mauna Kea" in s["consignee"]["name"] and "Mirror Lab" in s["shipper"]["name"] for s in sh),
      [(s["shipper"]["name"], s["consignee"]["name"]) for s in sh])
general = {n for n, _ in companies.SHIPPERS["general"]} | {n for n, _ in companies.CONSIGNEES["general"]}
leaks = []
for key, v in T.COMPANIES.items():
    kind, _, name = key.partition(":")
    m = {"urgent": {"urgent": True, "urgent_kind": name}, "job": {"job": True, "job_type": name},
         "short": {"job": True, "job_type": "Short-haul heavies", "short_heavy": True, "scenario": name}}[kind]
    for o, de in (("KLAX", "KDEN"), ("EDDF", "LFPG"), ("RJTT", "WSSS")):
        for s in paperwork(dict(m, category="x", cargo="x"), o, de, "B77F", 60000):
            for side in ("shippers", "consignees"):
                who = s["shipper" if side == "shippers" else "consignee"]["name"]
                if v.get(side) and who in general and who not in {n.replace("{city}", "") for n, _ in v[side]}:
                    leaks.append((key, side, o, de))
check("a theme with its own businesses never falls back to the general list", not leaks, leaks[:6])

print("Words, not word fragments")
hit = dispatch.keyword_hit
check("'tent' isn't in 'content'", not hit("tent", "table of contents") and hit("tent", "family tents"))
check("'hospital' isn't in 'hospitality'", not hit("hospital", "hospitality marquees"))
check("'bee' isn't in 'beef'", not hit("bee", "australian beef") and hit("bee", "bees"))
check("a trailing * matches the start of a word", hit("pharma*", "finished pharmaceuticals") and not hit("pharma*", "biopharmacy"))
p = dispatch.pool_for("Thoroughbred racehorses in stalls with grooms", "Express")
check("the mission category is never read (Express racehorses are still racehorses)", p[0][0].startswith("Thoroughbred") and
      "Express parcels" not in names(p), names(p))

print("Item by item: only what the description says")
cases = {
    "Fortified food rations and therapeutic food": (["Emergency food rations"], ["Satellite phones and radios", "Portable generators, fuel drained"]),
    "Emergency shelter kits and solar lanterns": (["Relief supplies: tarpaulins and shelter kits", "Solar equipment"], ["Emergency food rations"]),
    "Chilean cherries for Chinese New Year": (["Fresh produce"], ["Chilled meat and dairy"]),
    "Pregnant dairy heifers in livestock pens": (["Pregnant dairy heifers in livestock pens"], ["Chilled meat and dairy"]),
    "Paintings and sculpture in climate-controlled crates, with a courier": (["Artworks in climate-controlled crates, escorted"],
                                                                             ["Paints and resins", "Express parcels"]),
    "Just-in-time automotive parts": (["Automotive components"], ["Show cars in climate-controlled crates"]),
    "Grand prix motorcycles, spare engines and team garage equipment": (["Race motorcycles in transport crates", "Race engines in transport crates"],
                                                                        ["Race cars in fitted transport cradles", "Spare engine on transport stand"]),
    "Crusher spares and drilling tools for a copper mine": (["Mining machinery spares"], ["Oil and gas equipment"]),
    "A ship's turbocharger and engine spares": (["Marine engine spares"], ["Spare engine on transport stand"]),
    "Beef, wine and leather goods": (["Chilled meat and dairy", "Leather goods"], ["Beef, wine and leather goods"]),
    "Modular field hospital, surgical sets, oxygen concentrators": (["Oxygen concentrators"], ["Oxygen cylinders"]),
    "Automotive components": (["Automotive components"], ["Electronic components"]),
    "Halloumi and pharmaceuticals": (["Halloumi"], []),
    "Alphonso and Sindhri mangoes in cool containers": (["Fresh produce"], ["Alphonso"]),
    "Search and rescue equipment and field hospital kits": (["Search and rescue equipment"], ["Search"]),
}
for cargo, (want, never) in cases.items():
    got = names(dispatch.pool_for(cargo, ""))
    check(f"{cargo[:48]}", all(w in got for w in want) and not any(n in got for n in never), got)
check("the commodity named first leads the load", dispatch.pool_for("Textile inputs and general cargo", "")[0][0].startswith("Apparel inputs"))
check("an unknown cargo still goes on in the mission's own words", names(dispatch.pool_for("Hotel and resort supplies", "")) == ["Hotel and resort supplies"])

print("Every seasonal scenario and scheduled route gets a manifest that matches it")
relief = {"Relief supplies: tarpaulins and shelter kits", "Emergency food rations", "Satellite phones and radios", "Water purification units"}
odd = []
for sc in missiongen.SCENARIOS:
    for c in sc.get("cargo") or []:
        got = set(names(dispatch.pool_for(c, sc.get("category", ""))))
        if got & relief and sc.get("category") not in ("Humanitarian", "Challenge") and not any(w in c.lower() for w in ("relief", "water", "shelter", "food")):
            odd.append((sc["key"], c, got))
        if not got:
            odd.append((sc["key"], c, "empty"))
for r in A.ROUTES.values():
    got = set(names(dispatch.pool_for(r["cargo"], r.get("category"))))
    if got & relief and not any(w in r["cargo"].lower() for w in ("relief", "humanitarian", "water", "shelter", "food")):
        odd.append((r["id"], r["cargo"], got))
check("no relief kit turns up on flights that aren't relief", not odd, odd[:8])

print("Themes go where they make sense")
ap = lambda icao: A.AIRPORTS[icao]
check("no circus tour to Utqiaġvik, but Los Angeles yes", not MP.dest_fits("Circus", ap("PABR")) and MP.dest_fits("Circus", ap("KLAX")))
check("Grand Prix freight goes to a Grand Prix (Milan, not Charlotte)", MP.dest_fits("Motorsport", ap("LIMC")) and not MP.dest_fits("Motorsport", ap("KCLT")))
check("refugee shelter goes to where the camps are, not Zurich", MP.dest_fits("Refugees", ap("HKJK")) and not MP.dest_fits("Refugees", ap("LSZH")))
check("sled dogs go to Anchorage, not Malmö", MP.dest_fits("Dogs", ap("PANC")) and not MP.dest_fits("Dogs", ap("ESMS")))
check("a satellite flies to a launch site", MP.dest_fits("Satellite", ap("SOCA")) and not MP.dest_fits("Satellite", ap("KCVG")))
check("roses leave from Nairobi, not Dubai", MP.origin_fits("Flowers", ap("HKJK")) and not MP.origin_fits("Flowers", ap("OMDB")))
check("an urgent hospital request goes to a real city", not va.urgent_fits({"kind": "Medical"}, A.airport_obj("PABR"))
      and va.urgent_fits({"kind": "Medical"}, A.airport_obj("KLAX")))
unknown = sorted(i for s in (MP.METRO, MP.CAPITALS, MP.FASHION, MP.AUCTION, MP.GRAND_PRIX, MP.RACING, MP.RODEO, MP.MINING, MP.LAUNCH,
                            MP.OBSERVATORY, MP.AEROSPACE, MP.FABS, MP.POLAR, MP.SLED, MP.REMOTE) for i in s if i not in A.AIRPORTS)
check("every place rule names airports PAC knows", not unknown, unknown)
rng = random.Random(11)
stations = sorted(va._stations())
big = [a["icao"] for a in A.AIRPORTS.values() if a["size"] == "L" and (a["rwy_ft"] or 0) >= 8000]
made, wrong, none = 0, [], 0
with va.C["db"]() as con:
    for _ in range(600):
        o = A.airport_obj(rng.choice(stations))
        j = va._cargo_job(rng, o, stations, big, set(), con)
        if not j:
            none += 1
            continue
        made += 1
        if not MP.dest_fits(j["job_type"], A.AIRPORTS[j["destination"]["icao"]]) or not MP.origin_fits(j["job_type"], A.AIRPORTS[o["icao"]]):
            wrong.append((j["job_type"], o["icao"], j["destination"]["icao"]))
check("generated jobs only go where their theme fits", made > 500 and not wrong, (made, wrong[:5]))
check("the board stays full: almost every origin finds a theme", none <= 30, none)

print()
if failures:
    print(f"MISSION THEME TESTS FAILED: {len(failures)}")
    sys.exit(1)
print("Mission theme tests passed.")
