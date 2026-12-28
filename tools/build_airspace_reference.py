"""Build offline airspace releases from pinned Natural Earth and VATSpy files."""

import argparse
from collections import defaultdict
import gzip
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from shapely.geometry import box, mapping, shape
from shapely.validation import make_valid

from airspace_geometry import normalize, parts


def source_geometry(geometries):
    # Both providers publish Date Line-cut WGS84 data. Limit a world-spanning
    # shape's components before unwrapping (for example the Antarctic coast).
    pieces = []
    for geometry in geometries:
        for polygon in parts(make_valid(shape(geometry))):
            if polygon.bounds[2] - polygon.bounds[0] > 180:
                for west in (-180, -90, 0, 90):
                    pieces.extend(parts(polygon.intersection(box(west, -90, west+90, 90))))
            else:
                pieces.append(polygon)
    return normalize([mapping(piece) for piece in pieces], repair=True)


def countries(source):
    entries, groups = [], defaultdict(list)
    for feature in source["features"]:
        properties = feature["properties"]
        iso = properties["ISO_A3"]
        identifier = iso if re.fullmatch("[A-Z]{3}", iso) else properties["GU_A3"]
        groups[identifier].append(feature)
    for key, features in sorted(groups.items()):
        properties = features[0]["properties"]
        entries.append(dict(id="country:" + key, name=properties["GEOUNIT"], kind="country",
                            coverage="Natural Earth cartographic boundaries",
                            aliases=sorted({feature["properties"]["GEOUNIT"] for feature in features}),
                            geometry=source_geometry(feature["geometry"] for feature in features)))
    return entries


def firs(boundaries, dat):
    lookup, geometry = defaultdict(list), defaultdict(list)
    for line in dat.split("[FIRs]", 1)[1].split("[UIRs]", 1)[0].splitlines():
        if line.strip() and not line.startswith(";"):
            code, name, callsign, boundary = line.split("|")[:4]
            lookup[boundary.upper()].append((code.upper(), name, callsign))
    for feature in boundaries["features"]:
        geometry[feature["properties"]["id"].upper()].append(feature)
    entries = []
    for key in sorted(lookup.keys() | geometry.keys()):
        features = geometry[key]
        names = lookup[key]
        self_named = [name for code, name, _ in names if code == key]
        fir_candidate = bool(re.fullmatch("[A-Z]{4}", key) and self_named)
        kind = "fir" if fir_candidate else "sector"
        if not features:
            coverage = "Missing polygon"
        elif key == "MUFH":
            coverage = "Habana FIR identifier verified against FAA A0060/26. VATSpy simulation geometry."
        elif fir_candidate:
            coverage = "VATSpy FIR candidate. Official identifier and coverage unverified."
        else:
            coverage = "VATSpy sector or virtual airspace. Official FIR coverage unverified."
        name = "Habana FIR (Havana)" if key == "MUFH" else next(iter(self_named or [n for _, n, _ in names]), key)
        entries.append(dict(id=kind + ":" + key, name=name, kind=kind, coverage=coverage,
                            aliases=sorted({n for _, n, _ in names} - {name}),
                            source_components=len(features),
                            oceanic=any(f["properties"].get("oceanic") == "1" for f in features),
                            geometry=source_geometry(f["geometry"] for f in features) if features else None))
    return entries


def write(path, metadata, entries):
    contents = json.dumps(dict(metadata=metadata, entries=entries), ensure_ascii=False, separators=(",", ":"))
    path.write_bytes(gzip.compress(contents.encode(), mtime=0))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sources", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--retrieved", required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    natural = args.sources / "countries.geojson"
    write(args.output / "natural-earth.json.gz", dict(
        source="Natural Earth Admin 0 Map Units (1:50m)", version="5.1.2", retrieved=args.retrieved,
        attribution="Made with Natural Earth", license="Public domain",
        license_url="https://www.naturalearthdata.com/about/terms-of-use/",
        url="https://github.com/nvkelso/natural-earth-vector/blob/v5.1.2/geojson/ne_50m_admin_0_map_units.geojson"),
        countries(json.loads(natural.read_text())))
    vatspy = args.sources / "Boundaries.geojson"
    dat = args.sources / "VATSpy.dat"
    write(args.output / "vatspy.json.gz", dict(
        source="VATSIM VATSpy Data Project", version="v2613.1", retrieved=args.retrieved,
        attribution="VATSIM VATSpy Data Project contributors", license="CC BY-SA 4.0",
        license_url="https://creativecommons.org/licenses/by-sa/4.0/",
        url="https://github.com/vatsimnetwork/vatspy-data-project/tree/v2613.1"),
        firs(json.loads(vatspy.read_text()), dat.read_text(encoding="utf-8-sig")))


if __name__ == "__main__":
    main()
