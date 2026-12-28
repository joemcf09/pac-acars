"""Build and benchmark an isolated reference and compare published route coverage."""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
import csv
import hashlib
import json
from pathlib import Path
import re
import resource
import sys
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from nav_import import build
from nav_reference import AIRWAY, distance, open_reference, resolve

HUBS = {"KCVG","PANC","VHHH","LIMC","OMDW","KMIA","KLAX","EDDP"}
CORRIDORS = [
    ("VHHH","PANC","North Pacific"),("PANC","KCVG","North America"),("PANC","KLAX","North America"),
    ("EDDK","KCVG","North Atlantic"),("LIMC","HAAB","Africa/Europe"),("OMDW","VHHH","Middle East/Asia"),
    ("VHHH","YSSY","Asia/Oceania"),("KLAX","YSSY","South Pacific"),("PANC","EDDP","Polar"),
]


def airport_catalogue():
    raw = json.loads((ROOT / "data" / "airports.json").read_text())
    return {row[0]: dict(zip(raw["fields"],row)) for row in raw["rows"]}


def rmt_routes(path, airports, limit):
    # Keep every element including unsupported terminals. Select routes by
    # endpoint and fixed ordering before the resolver sees any input.
    pairs = defaultdict(set)
    rejected = 0
    def icao(code):
        return next((key for key in (code,"K"+code,"P"+code) if key in airports),None)
    for row in csv.DictReader(path.open(encoding="utf-8-sig")):
        a,b = map(icao,(row["Orig"],row["Dest"]))
        tokens = row["Route String"].upper().split()
        if not a or not b or a == b or not tokens:
            rejected += 1
            continue
        if tokens[0] in (row["Orig"],a):
            tokens[0] = a
        if tokens[-1] in (row["Dest"],b):
            tokens[-1] = b
        region = "North Atlantic feeder (FAA NAR)" if row["Type"] == "NAR" else "North America"
        pairs[a,b,region].add(" ".join(tokens))
    sort_key = lambda s: hashlib.sha256(s.encode()).digest()
    ordered = sorted(pairs,key=lambda pair:(not bool(set(pair[:2]) & HUBS),sort_key("/".join(pair))))
    rows = [(a,b,region,route) for a,b,region in ordered for route in sorted(pairs[a,b,region],key=sort_key)[:1]]
    return rows[:limit],rejected


def published_routes(path, airports):
    routes = []
    with path.open(encoding="utf-8-sig") as stream:
        for row in csv.DictReader(stream):
            a,b = row["origin"].upper(),row["destination"].upper()
            if a not in airports or b not in airports or a == b:
                raise ValueError(f"Invalid endpoints in owner-supplied corpus: {a}/{b}")
            routes.append((a,b,row["region"],row["route"]))
    return routes


def trusted_positions(path):
    points = defaultdict(list)
    if path:
        for filename, field in (("FIX_BASE.csv","FIX_ID"),("NAV_BASE.csv","NAV_ID")):
            with (path / filename).open(encoding="utf-8-sig") as stream:
                for row in csv.DictReader(stream):
                    if row.get("COUNTRY_CODE") != "US" or not row["LAT_DECIMAL"] or not row["LONG_DECIMAL"]:
                        continue
                    if filename.startswith("NAV") and row["NAV_STATUS"] not in {"OPERATIONAL IFR","OPERATIONAL RESTRICTED"}:
                        continue
                    points[row[field]].append((float(row["LAT_DECIMAL"]),float(row["LONG_DECIMAL"]),
                                               "navaid" if filename.startswith("NAV") else "fix"))
    return points


def coverage(reference, routes, airports, positions, airway_names):
    totals, missing, unsupported = defaultdict(Counter),Counter(),Counter()
    examples = []
    for a,b,region,route in routes:
        counts = Counter(routes=1)
        try:
            result = resolve(reference,route,airports[a],airports[b])
        except ValueError:
            result = {"elements":[],"complete":False}
            counts["invalid_syntax"] += 1
        verified_wrong = False
        for e in result["elements"]:
            token,kind,status = (e[key] for key in ("token","kind","status"))
            expected = positions.get(token,[])
            if kind == "airway" or token in airway_names:
                counts["airway_segments"] += 1
                counts["airway_match"] += bool(reference.airway(token))
                counts["expanded_airways"] += bool(e.get("expansion"))
                if not e.get("expansion"):
                    unsupported[token] += 1
            elif kind == "coordinate":
                counts["oceanic_coordinates"] += 1
            elif kind == "procedure":
                counts["unsupported_procedures"] += 1
            elif kind == "waypoint":
                counts["named"] += 1
                candidates = e.get("candidates",[])
                counts["named_match"] += bool(candidates)
                counts["resolved_named"] += status == "resolved"
                counts["ambiguous"] += status == "ambiguous"
                if status == "missing":
                    counts["unresolved_named"] += 1
                    missing[token] += 1
                nav_expected = bool(expected) and all(p[2] == "navaid" for p in expected)
                if nav_expected:
                    counts["known_navaids"] += 1
                    counts["resolved_navaids"] += bool(e.get("point") and e["point"]["kind"] != "FIX")
                # Unique-position control only. FAA self-matches are reported
                # separately from comparisons against another provider.
                unique = expected and all(distance(expected[0],p) <= .1 for p in expected)
                counts["reference_positions"] += bool(unique)
                if status == "resolved":
                    point = e["point"]
                    if not unique:
                        counts["unverified_matches"] += 1
                    elif distance((point["lat"],point["lon"]),expected[0]) <= 1:
                        counts["same_source_matches" if point["source"]=="FAA" else "independently_confirmed"] += 1
                    else:
                        counts["incorrect"] += 1
                        verified_wrong = True
                        if len(examples) < 20:
                            examples.append([a,b,token,point["source"]])
        counts["complete_syntax"] += result["complete"]
        counts["complete_without_known_mismatch"] += result["complete"] and not verified_wrong
        counts["manual_required"] += not result["complete"] or verified_wrong
        totals["overall"].update(counts)
        totals[region].update(counts)
    return dict(metrics=dict(totals),missing=missing.most_common(20),unsupported=unsupported.most_common(20),
                mismatches=examples)


def timing(fn, iterations=80):
    times = []
    for _ in range(iterations):
        start = perf_counter()
        fn()
        times.append((perf_counter()-start)*1000)
    times.sort()
    return dict(median_ms=round(times[len(times)//2],4),p95_ms=round(times[int(len(times)*.95)-1],4))


def performance(db, routes, airports):
    with open_reference(db) as ref:
        row = ref.db.execute("SELECT name,a,b FROM edge ORDER BY id LIMIT 1").fetchone()
        airport_pair = routes[0]
        a,b,_,route = airport_pair
        sample = route.upper().split()[:128]
        largest = max(routes,key=lambda row:len(row[3].split()))
        def complete(reference,row):
            a,b,_,route = row
            return resolve(reference,route,airports[a],airports[b])
        resolved_sample = next((row for row in routes if complete(ref,row)["complete"]),None)
        def concurrent(i):
            with open_reference(db) as reader:
                start = perf_counter()
                complete(reader,routes[i%len(routes)])
                return (perf_counter()-start)*1000
        def expansion():
            if row:
                try:
                    ref.expand(*row)
                except ValueError:
                    ref.expand(row[0],row[2],row[1])
        metrics = dict(exact=timing(lambda:ref.exact("DAG")),autocomplete=timing(lambda:ref.autocomplete("DA")),
                       batch=timing(lambda:ref.batch(sample)),expansion=timing(expansion),
                       route=timing(lambda:complete(ref,airport_pair)),
                       longest_route=timing(lambda:complete(ref,largest)),
                       viewport=timing(lambda:ref.viewport_airways(33,-120,40,-112,2)))
        if resolved_sample:
            metrics["fully_resolved_route"] = timing(lambda:complete(ref,resolved_sample))
    start = perf_counter()
    with ThreadPoolExecutor(8) as workers:
        parallel = sorted(workers.map(concurrent,range(160)))
    metrics["concurrent"] = dict(workers=8,requests=160,wall_ms=round((perf_counter()-start)*1000,2),
                                 p95_query_ms=round(parallel[151],4))
    return metrics


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sources",type=Path,required=True,help="JSON list of {directory, ...source metadata} objects")
    parser.add_argument("--database",type=Path,required=True,help="new output database file")
    parser.add_argument("--report",type=Path,required=True,help="output JSON report")
    parser.add_argument("--rmt",type=Path,help="FAA Preferred Routes Database CSV")
    parser.add_argument("--routes",type=Path,help="authorized corpus CSV: origin,destination,region,route")
    parser.add_argument("--faa-verification",type=Path,help="FAA NASR CSV folder")
    parser.add_argument("--sample-size",type=int,default=300)
    args = parser.parse_args()
    airports = airport_catalogue()
    routes,rejected = rmt_routes(args.rmt,airports,args.sample_size) if args.rmt else ([],0)
    if args.routes:
        routes.extend(published_routes(args.routes,airports))
    routes = list(dict.fromkeys(routes))
    if not routes:
        parser.error("Provide --rmt or --routes with at least one usable published route.")
    declarations = json.loads(args.sources.read_text())
    directories = [(entry.pop("directory"),entry) for entry in declarations]
    raw_bytes = 0
    for directory, declaration in directories:
        files = {
            "xplane":r"(?:earth_)?(?:fix|nav|awy)\.dat(?:\.gz)?",
            "nasr":r"(?:FIX_BASE|NAV_BASE|AWY_BASE|AWY_SEG_ALT)\.csv",
            "ourairports":"navaids.csv",
            "pac-csv":r"(?:waypoints|navaids|airway_segments)\.csv",
        }[declaration["format"]]
        raw_bytes += sum(p.stat().st_size for p in Path(directory).iterdir() if re.fullmatch(files,p.name))
    args.database.parent.mkdir(parents=True,exist_ok=True)
    start = perf_counter()
    metadata = build(args.database,directories)
    runtime = round(perf_counter()-start,3)
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    airway_names = set()
    if args.faa_verification:
        with (args.faa_verification/"AWY_BASE.csv").open(encoding="utf-8-sig") as stream:
            airway_names = {row["AWY_ID"] for row in csv.DictReader(stream)}
    with open_reference(args.database) as reference:
        evidence = coverage(reference,routes,airports,trusted_positions(args.faa_verification),airway_names)
    evidence["unavailable_corridors"] = [row for row in CORRIDORS if row[:2] not in {r[:2] for r in routes}]
    evidence["sample"] = dict(routes=len(routes),airport_pairs=len({r[:2] for r in routes}),
                              rmt_non_airport_or_invalid_rows=rejected,
                              sha256=hashlib.sha256(json.dumps(routes,separators=(",",":")).encode()).hexdigest())
    output = dict(metadata=metadata,raw_bytes=raw_bytes,indexed_bytes=args.database.stat().st_size,
                  build_seconds=runtime,linux_peak_rss_kib=peak,performance=performance(args.database,routes,airports),
                  coverage=evidence)
    args.report.write_text(json.dumps(output,indent=2,sort_keys=True)+"\n")


if __name__ == "__main__":
    main()
