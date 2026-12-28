#!/usr/bin/env python3
"""Calibrate from locally downloaded Census merchandise archives or API snapshots."""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import sys
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import commodity_catalog as catalogue

# Census Schedule C for the selected named partners, excluding country aggregates.
PARTNERS = {
    **dict.fromkeys(("1220", "2010"), "NA"),
    **dict.fromkeys(("3010", "3310", "3330", "3370", "3510"), "SA"),
    **dict.fromkeys(("4120", "4190", "4210", "4231", "4279", "4280", "4419", "4759"), "EU"),
    **dict.fromkeys(("5330", "5520", "5700", "5800", "5820", "5830", "5880"), "AS"),
    "6021": "OC",
}
ARCHIVE_FIELDS = {"MO": (223, 238, 253), "YR": (553, 568, 583)}
IMPORT_LAYOUT = "https://www.census.gov/foreign-trade/reference/products/layouts/imdb.html"
API_ROOT = "https://api.census.gov/data/timeseries/intltrade"
BUCKETS = {"MO": "monthly", "YR": "annual"}
HS_MAPPING = {key: p["hs_group"] for key, p in catalogue.PROFILES.items()
              if p["valuation"] == "per_kg" and p["hs_group"]}


def digest(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def archives(paths, observations, basis):
    """Aggregate disjoint HTS10/district/rate rows to HS x country x period."""
    codes = {code.encode("ascii"): code for code in HS_MAPPING.values()}
    lengths = sorted({len(code) for code in codes})
    seen = set()
    for path in paths:
        with ZipFile(path) as zipfile, zipfile.open("IMP_DETL.txt") as records:
            first = records.peek(28)[:28]
            period = first[22:28]
            if not (len(period) == 6 and period.isdigit()) or period in seen:
                raise ValueError(f"Missing or repeated archive period in {path.name}")
            seen.add(period)
            for line in records:
                if len(line) not in (688, 689, 690):
                    raise ValueError(f"Unexpected IMP_DETL record layout in {path.name}")
                partner = line[10:14].decode("ascii")
                if partner not in PARTNERS:
                    continue
                matched = [codes[line[:length]] for length in lengths if line[:length] in codes]
                if not matched:
                    continue
                if line[22:28] != period:
                    raise ValueError(f"Mixed archive periods in {path.name}")
                year, month = period[:4].decode(), period[4:].decode()
                if basis == "YR" and month != "12":
                    raise ValueError("Annual observations require December year-to-date archives")
                values = [int(line[offset:offset+15]) for offset in ARCHIVE_FIELDS[basis]]
                if not values[0] and not values[1] and not values[2]:
                    continue
                for code in matched:
                    key = ("import", year if basis == "YR" else f"{year}-{month}", partner, code)
                    sums = observations[key]
                    for index, value in enumerate(values):
                        sums[index] += value


def api_snapshots(paths, observations, basis, flow):
    """Accept country x HS4/HS6 detail snapshots, with no district dimensions."""
    commodity = "I_COMMODITY" if flow == "import" else "E_COMMODITY"
    for path in paths:
        header, *rows = json.loads(path.read_text(encoding="utf-8"))
        required = {commodity, "CTY_CODE", f"AIR_VAL_{basis}", f"AIR_WGT_{basis}"}
        if not required.issubset(header) or len(header) != len(set(header)) or (
                {"PORT", "DISTRICT", "DIST_ENTRY", "DIST_UNLAD", "DF", "RATE_PROV", "CTY_SUBCO"} & set(header)):
            raise ValueError(f"{path.name} must contain unique national-by-partner air-mode records")
        for row in rows:
            data = dict(zip(header, row, strict=True))
            partner, code = data["CTY_CODE"], data[commodity]
            if partner not in PARTNERS or code not in HS_MAPPING.values():
                continue
            stamp = data.get("time") or f"{data['YEAR']}-{data['MONTH']}"
            year, month = stamp.split("-")
            if len(year) != 4 or not year.isdigit() or not month.isdigit() or int(month) not in range(1, 13):
                raise ValueError(f"Invalid Census period {stamp}")
            if basis == "YR" and int(month) != 12:
                raise ValueError("Use December snapshots for year-to-date measures")
            key = (flow, year if basis == "YR" else f"{year}-{int(month):02d}", partner, code)
            if key in observations:
                raise ValueError(f"Overlapping Census observations: {key}")
            amounts = [data.get(f"AIR_{field}_{basis}") for field in ("VAL", "WGT", "CHA")]
            observations[key] = [int(value) if value and value.isascii() and value.isdecimal() else None for value in amounts]


def summarize(rows, metric):
    """Gross-kg weighted unit value and central weighted observation range."""
    cap = 1_000_000 if metric == 0 else 250
    pairs = [(measures[metric] / measures[1], measures[1], key) for key, measures in rows
             if measures[1] is not None and measures[1] >= 1_000 and measures[metric] is not None
             and .01 <= measures[metric] / measures[1] <= cap]
    kg = sum(w for _, w, _ in pairs)
    periods = sorted({key[1] for _, _, key in pairs})
    partners = sorted({key[2] for _, _, key in pairs})
    if kg < 10_000 or len(pairs) < 3 or len(periods) < 2:
        return None
    ordered = sorted(pairs)

    def percentile(share):
        so_far = 0
        for rate, weight, _ in ordered:
            so_far += weight
            if so_far >= kg * share:
                return round(rate, 3)

    return dict(weighted_usd_kg=round(sum(rate * w for rate, w, _ in pairs) / kg, 3),
                range_usd_kg=[percentile(.2), percentile(.8)],
                observations=len(pairs), rejected=len(rows)-len(pairs), periods=periods,
                partners=partners, gross_kg=kg,
                confidence="moderate" if len(partners) >= 3 and len(pairs) >= 6 and kg >= 100_000 else "limited")


def calibrate(observations, sources, basis):
    version = "census-air-" + "-".join(sorted({key[1] for key in observations}))
    estimates, charges = {}, {}
    for profile_id, code in sorted(HS_MAPPING.items()):
        data = {flow: [(key, stat) for key, stat in observations.items()
                       if key[0] == flow and key[-1] == code] for flow in ("import", "export")}
        # Keep customs import and FAS export values separate.
        results = {flow: summarize(rows, 0) for flow, rows in data.items()}
        if results["import"]:
            estimates[profile_id] = dict(hs=code, **results["import"], regions={
                area: regional for area in sorted(set(PARTNERS.values()))
                if (regional := summarize([(k,v) for k,v in data["import"] if PARTNERS[k[2]] == area], 0))})
        if results["export"]:
            estimates.setdefault(profile_id, dict(hs=code))["export_fas_reference"] = results["export"]
        by_region = {}
        for area in sorted(set(PARTNERS.values())):
            market = [(k,v) for k,v in data["import"] if PARTNERS[k[2]] == area]
            if summary := summarize(market, 2):
                by_region[f"{area}:US"] = summary
                by_region[f"{area}:US"]["gross_kg_by_period"] = {
                    period: sum(v[1] for k,v in market if k[1] == period and v[1]) for period in summary["periods"]}
        if by_region:
            charges[profile_id] = dict(hs=code, reported_import_expenses=by_region)
    evidence = dict(version=version, frequency=BUCKETS[basis], sources=sources)
    return (dict(**evidence, units="USD merchandise customs value per gross air shipping kg",
                 profiles=estimates, manual=sorted(set(catalogue.PROFILES) - {
                     key for key, row in estimates.items() if "range_usd_kg" in row})),
            dict(**evidence, units="USD reported import transportation expenses per gross air shipping kg",
                 profiles=charges))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, action="append", default=[])
    parser.add_argument("--import-api", type=Path, action="append", default=[])
    parser.add_argument("--export-api", type=Path, action="append", default=[])
    parser.add_argument("--period", choices=BUCKETS, default="YR")
    parser.add_argument("--values", type=Path, required=True)
    parser.add_argument("--charges", type=Path, required=True)
    args = parser.parse_args()
    if not (args.archive or args.import_api or args.export_api) or (args.archive and args.import_api):
        parser.error("Select bulk archives or nonoverlapping Census API snapshot inputs")
    if len(set(args.archive)) != len(args.archive):
        parser.error("Provide each archive at most once")
    observations = defaultdict(lambda: [0, 0, 0])
    archives(args.archive, observations, args.period)
    api_snapshots(args.import_api, observations, args.period, "import")
    api_snapshots(args.export_api, observations, args.period, "export")
    if not observations:
        parser.error("No compatible air observations found")
    sources = [{"file": file.name, "sha256": digest(file),
                "url": (f"https://www.census.gov/trade/downloads/20{file.stem[4:6]}/Merch/im_m/{file.name}"
                        if file in args.archive else f"{API_ROOT}/{kind}s/hs"),
                "layout": IMPORT_LAYOUT if file in args.archive else f"{API_ROOT}/{kind}s/hs/variables.html"}
               for kind, files in (("import", args.archive + args.import_api), ("export", args.export_api))
               for file in sorted(files)]
    for path, dataset in zip((args.values, args.charges), calibrate(observations, sources, args.period)):
        path.write_text(json.dumps(dataset, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
