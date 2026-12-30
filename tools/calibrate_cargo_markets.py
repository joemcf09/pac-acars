"""Build DC-06 references from offline 2022 FAF6 and BTS TranStats downloads."""
from argparse import ArgumentParser
from collections import Counter, defaultdict
from hashlib import sha256
from io import TextIOWrapper
from itertools import product
from pathlib import Path
from statistics import median
import csv
import json
import math
import random
import re
import sys
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import cargo_markets
from datetime import date

FAF = "https://faf.ornl.gov/faf6/data/Download_Files/ZIP/FAF6.0.zip"
ZONES = "https://faf.ornl.gov/faf6/data/FAF6.zip"
TRANSTATS = "https://www.transtats.bts.gov/"
SEGMENT = TRANSTATS + "DL_SelectFields.aspx?gnoyr_VQ=FIM&QO_fu146_anzr=Nv4%20Pn44vr45"
MARKET = TRANSTATS + "DL_SelectFields.aspx?gnoyr_VQ=FIL&QO_fu146_anzr=Nv4%20Pn44vr45"
TYPES = TRANSTATS + "Download_Lookup.asp?Y11x72=Y_NVePeNSg_glcR"
DAYS = 365
POUNDS_PER_ROW_TON = 2_000_000
# A conservative diagnostic crosswalk from the FAF6 metadata descriptions.
# Mixed and ambiguous classifications remain unmapped for shipment generation.
SCTG_PAC_GROUP = {
    "05": "perishables",
    "06": "food_beverage",
    "07": "food_beverage",
    "08": "food_beverage",
    "21": "life_sciences",
    "30": "consumer",
    "34": "industrial",
    "35": "technology",
}


def csv_archive(path):
    with ZipFile(path) as archive:
        name, = (name for name in archive.namelist() if name.lower().endswith(".csv"))
        with archive.open(name) as file:
            yield from csv.DictReader(TextIOWrapper(file, encoding="utf-8-sig", newline=""))


def catchments(path, airports):
    import shapefile
    from shapely.geometry import Point, shape
    from shapely.strtree import STRtree

    with ZipFile(path) as archive:
        features = list(shapefile.Reader(shp=archive.open("FAF6.shp"), dbf=archive.open("FAF6.dbf")).iterShapeRecords())
    polygons = [shape(feature.shape.__geo_interface__) for feature in features]
    codes = [feature.record["FAF6"] for feature in features]
    names = {feature.record["FAF6"]: feature.record["FAF6_SHORT"] for feature in features}
    index = STRtree(polygons)
    mapped = {}
    for code, airport in sorted(airports.items()):
        point = Point(airport["lon"], airport["lat"])
        matches = sorted({codes[i] for i in index.query(point, predicate="covered_by")})
        if len(matches) == 1:
            mapped[code] = matches[0]
    return mapped, names


def flows(path):
    # Mode 4 includes truck-air. Domestic trade excludes the domestic components of foreign trade.
    weights, values, commodities = defaultdict(list), defaultdict(list), defaultdict(Counter)
    for row in csv_archive(path):
        if (row["trade_type"], row["dms_mode"]) != ("1", "4"):
            continue
        key = row["dms_orig"], row["dms_dest"]
        if row["tons_2022"] in ("", "NA", "."):
            continue
        weight = float(row["tons_2022"])
        weights[key].append(weight)
        if row["value_2022"] not in ("", "NA", "."):
            values[key].append(float(row["value_2022"]))
        commodities[key][row["sctg2"]] += weight
    return {key: (round(math.fsum(rows) * POUNDS_PER_ROW_TON),
                  round(math.fsum(values[key]) * 1_000_000) if key in values else None,
                  {code: mass for code, mass in commodities[key].items() if mass > 0})
            for key, rows in weights.items()}


def gravity_check(weights, concentrations):
    """PPML on reported positive and explicit zero cells, with directed OD held out."""
    import numpy as np
    from scipy.optimize import minimize

    zones, center = concentrations
    train, held = [], []
    exports, imports = Counter(), Counter()
    for (origin, dest), weight in sorted(weights.items()):
        if origin not in zones or dest not in zones or origin == dest:
            continue
        held_out = int.from_bytes(sha256(f"{origin}-{dest}".encode()).digest()[:2], "big") % 5 == 0
        (held if held_out else train).append((origin, dest, weight / 2_000))
        if not held_out:
            exports[origin] += weight / 2_000
            imports[dest] += weight / 2_000

    def arrays(rows):
        matrix, response = [], []
        for a, b, tons in rows:
            distance = center[a].distance(center[b])
            matrix.append([1, math.log1p(exports[a]), math.log1p(imports[b]), math.log(max(.1, distance))])
            response.append(tons)
        return np.array(matrix), np.array(response)

    X, y = arrays(train)
    valid, observed = arrays(held)
    report = dict(training_pairs=len(train), heldout_pairs=len(held), regressors=["intercept", "log1p_training_origin_tons",
                  "log1p_training_destination_tons", "log_centroid_distance_degrees"])
    for label, ncols in (("mass_only", 3), ("with_distance", 4)):
        x = X[:, :ncols]
        def loss(beta):
            log_mean = x @ beta
            mean = np.exp(log_mean)
            return (np.mean(mean - y * log_mean), x.T @ (mean - y) / len(y))

        fit = minimize(loss, np.zeros(ncols), jac=True, method="L-BFGS-B", bounds=[(-20, 20)] * ncols)
        if not fit.success:
            raise RuntimeError(fit.message)
        estimate = np.exp(valid[:, :ncols] @ fit.x)
        report[label] = dict(coefficients=fit.x.round(6).tolist(),
                             heldout_wape=round(float(np.sum(abs(estimate - observed)) / sum(observed)), 4),
                             heldout_predicted_tons=round(float(sum(estimate))),
                             heldout_observed_tons=round(float(sum(observed))))
    return report


def family(description):
    for pattern, name in ((r"Cessna (?:C208|208|Skycourier)|ATR-[47]2|Saab-Fairchild 340|Beech.*1900|Embraer EMB-120", "Feeder"),
                          (r"757-", "B757"), (r"767-", "B767"), (r"MD-11", "MD-11"), (r"777", "B777"),
                          (r"747", "B747"), (r"A300|A-300|A310|A-310", "A300/A310"),
                          (r"737-", "B737"), (r"DC-10", "DC-10")):
        if re.search(pattern, description, re.I):
            return name
    return "Other"


def summarize(rows):
    dep, freight, payload, mail = map(sum, zip(*((n, w, p, m) for n, w, p, m in rows)))
    ratios = sorted((w / p, n) for n, w, p, _ in rows)
    percentiles, index, total = {}, 0, ratios[0][1]
    for pct in (10, 50, 90):
        while total * 100 < pct * dep:
            index += 1
            total += ratios[index][1]
        percentiles[f"p{pct}"] = round(ratios[index][0], 4)
    return dict(rows=len(rows), departures=dep, freight_lbs=freight, mail_lbs=mail, payload_lbs=payload,
                freight_lbs_per_departure=round(freight / dep), freight_payload_ratio=round(freight / payload, 4),
                weighted_row_ratio_percentiles=percentiles)


def t100(segment, market, types, airports, lanes):
    with types.open(encoding="utf-8-sig", newline="") as file:
        descriptions = {row["Code"]: row["Description"] for row in csv.DictReader(file)}
    iata = {code: airport["iata"] for code, airport in airports.items() if airport.get("iata")}
    wanted = {(iata[a], iata[b]): f"{a}-{b}" for a, b in lanes if a in iata and b in iata}
    groups, directional = defaultdict(list), defaultdict(list)
    rejected = Counter()
    months = set()
    for row in csv_archive(segment):
        if row["YEAR"] != "2022":
            raise ValueError("Expected only 2022 in the segment export")
        month = int(row["MONTH"])
        months.add(month)
        if row["CLASS"] not in ("G", "P") or float(row["PASSENGERS"] or 0) != 0:
            continue
        dep, freight, payload, mail = (int(float(row[key] or 0)) for key in
                                      ("DEPARTURES_PERFORMED", "FREIGHT", "PAYLOAD", "MAIL"))
        if dep <= 0 or payload <= 0 or not 0 <= freight <= payload or mail < 0:
            rejected["rows"] += 1
            rejected["departures"] += max(dep, 0)
            continue
        phase = "Jan-Sep" if month <= 9 else "Oct-Dec"
        group = family(descriptions.get(row["AIRCRAFT_TYPE"].zfill(3), ""))
        values = (dep, freight, payload, mail)
        groups[group, phase].append(values)
        key = wanted.get((row["ORIGIN"], row["DEST"]))
        if key:
            directional[key].append(values)
    if months != set(range(1, 13)):
        raise ValueError("The segment archive must cover all twelve months")
    enplaned = Counter()
    months = set()
    for row in csv_archive(market):
        if row["YEAR"] != "2022":
            raise ValueError("Expected only 2022 in the market export")
        months.add(int(row["MONTH"]))
        key = wanted.get((row["ORIGIN"], row["DEST"]))
        if key and row["CLASS"] in ("G", "P") and float(row["PASSENGERS"] or 0) == 0:
            enplaned[key] += int(float(row["FREIGHT"] or 0))
    if months != set(range(1, 13)):
        raise ValueError("The market archive must cover all twelve months")
    return dict(
        excluded_invalid_segment=dict(rejected),
        aircraft={group: {phase: summarize(groups[group, phase]) for phase in ("Jan-Sep", "Oct-Dec") if groups[group, phase]}
                  for group in sorted({key[0] for key in groups})},
        sectors={key: summarize(rows) for key, rows in sorted(directional.items())},
        enplaned_lbs=dict(sorted(enplaned.items())))


def count_sensitivity(seed=231, samples=40_000):
    """Compare two hypothetical arrival laws with the same mean intensity."""
    report = {}
    for expected in (1, 5, 12):
        options = {}
        for label in ("poisson", "gamma_poisson"):
            rng = random.Random(seed)
            counts = Counter()
            for _ in range(samples):
                intensity = rng.gammavariate(2, expected / 2) if label == "gamma_poisson" else expected
                waiting, count = rng.expovariate(1), 0
                while waiting <= intensity:
                    count += 1
                    waiting += rng.expovariate(1)
                counts[count] += 1
            mean = sum(n * f for n, f in counts.items()) / samples
            options[label] = dict(mean=round(mean, 4),
                                  variance=round(sum((n-mean)**2 * f for n, f in counts.items()) / samples, 4),
                                  zero_rate=round(counts[0] / samples, 4),
                                  probability_above_18=round(sum(f for n, f in counts.items() if n > 18) / samples, 4))
        report[expected] = options
    return dict(seed=seed, samples_per_case=samples, gamma_shape=2, rates=report)


def digest(path):
    with path.open("rb") as file:
        return sha256(file.read()).hexdigest()


def main():
    parser = ArgumentParser(description=__doc__)
    for name in ("faf", "zones", "segment", "market", "aircraft", "reference", "report"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    args = parser.parse_args()

    from shapely.geometry import Point
    airport_data = json.loads((ROOT / "data/airports.json").read_text())
    airports = {row[0]: dict(zip(airport_data["fields"], row)) for row in airport_data["rows"]}
    rows = json.loads((ROOT / "data/routes.json").read_text())
    lanes = sorted({(row["origin"]["icao"], row["destination"]["icao"]) for row in rows
                    if row["category"] == "Scheduled" and row.get("payload_lbs", 0) > 0})
    served = {code: airports[code] for lane in lanes for code in lane if airports[code]["country"] == "US"}
    mapped, zone_names = catchments(args.zones, served)
    # CFS disallows zones crossing state lines. Pool the official state
    # components of the same named metro before allocating among stations.
    metros = {zone: name.split(" (", 1)[0] for zone, name in zone_names.items()}
    canonical = {name: min(zone for zone in metros if metros[zone] == name) for name in set(metros.values())}
    pooled = {zone: canonical[name] for zone, name in metros.items()}
    mapped = {airport: pooled[zone] for airport, zone in mapped.items()}
    counts = Counter(mapped.values())
    raw_flows = flows(args.faf)
    metro_flows = defaultdict(list)
    for (origin, dest), values in raw_flows.items():
        metro_flows[pooled[origin], pooled[dest]].append(values)
    # Retain leading commodities by actual mass, including across state components.
    zone_flows = {}
    for key, values in metro_flows.items():
        commodity = Counter()
        for _, _, detail in values:
            commodity.update(detail)
        dollars = [value for _, value, _ in values if value is not None]
        zone_flows[key] = (sum(weight for weight, _, _ in values), sum(dollars) if dollars else None,
                           [code for code, _ in commodity.most_common(3)])
    selected = {(mapped[a], mapped[b]) for a, b in product(mapped, repeat=2)} & zone_flows.keys()
    model = cargo_markets.DemandModel(cargo_markets.NEUTRAL, date(2022, 1, 1))
    legacy, available, lane_daily = 0, 0, []
    for a, b in lanes:
        key = mapped.get(a), mapped.get(b)
        if key in selected:
            legacy += model.lane(a, b).weight
            lane_daily.append(zone_flows[key][0] / (DAYS * counts[key[0]] * counts[key[1]]))
    available = sum(lane_daily)
    rate = legacy / available
    reference = dict(version="faf6.0-2022-dc06-1", sources=[FAF, ZONES], geometry="FAF6/CFS 2022 NAD83",
                     period_days=DAYS, station_zones=mapped, station_counts=dict(counts),
                     organic_share_per_baseline_lb=round(rate, 14),
                     median_catalogue_lbs_day=round(median(value for value in lane_daily if value), 4),
                     markets={"-".join(key): zone_flows[key] for key in sorted(selected)})
    coords = defaultdict(list)
    for code, zone in mapped.items():
        coords[zone].append((airports[code]["lon"], airports[code]["lat"]))
    center = {zone: Point(*(sum(axis) / len(points) for axis in zip(*points))) for zone, points in coords.items()}
    gravity = gravity_check({k: v[0] for k, v in zone_flows.items()}, (set(mapped.values()), center))
    benchmarks = t100(args.segment, args.market, args.aircraft, airports, lanes)
    routes = {"-".join((a, b)): {
        "faf_zone_pair": f"{mapped[a]}-{mapped[b]}", "faf_zonal_lbs": zone_flows[mapped[a], mapped[b]][0],
        "allocated_lbs_day": round(zone_flows[mapped[a], mapped[b]][0] / (DAYS * counts[mapped[a]] * counts[mapped[b]]))}
        for a, b in lanes if (mapped.get(a), mapped.get(b)) in selected}
    report = dict(inputs={name: dict(url=url, sha256=digest(getattr(args, name))) for name, url in
                         (("faf", FAF), ("zones", ZONES), ("segment", SEGMENT), ("market", MARKET), ("aircraft", TYPES))},
                  zones={zone: metros[zone] for zone in sorted(counts)}, mapped_airports=len(mapped),
                  unmapped_airports=sorted(set(served) - set(mapped)), matched_lanes=len(lane_daily), modeled_lbs_day=available,
                  baseline_weight_sum=legacy, ppml=gravity, t100=benchmarks, catalogue_markets=routes,
                  count_sensitivity=count_sensitivity(), sctg_to_pac_diagnostic_groups=SCTG_PAC_GROUP)
    for path, data in ((args.reference, reference), (args.report, report)):
        if path == args.reference:
            markets = data.pop("markets")
            encoded = json.dumps(data, sort_keys=True, indent=2)[:-2] + ',\n  "markets": {\n'
            encoded += ",\n".join(f'    "{key}": {json.dumps(value, separators=(",", ":"))}'
                                  for key, value in markets.items())
            encoded += "\n  }\n}"
        else:
            encoded = json.dumps(data, indent=2, sort_keys=True)
        path.write_text(encoded + "\n")


if __name__ == "__main__":
    main()
