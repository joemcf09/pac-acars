"""Offline builders for PAC's portable navigation reference database."""
from collections import Counter, defaultdict
from contextlib import closing, contextmanager
import csv
from datetime import date, datetime, timezone
import gzip
import json
from pathlib import Path
import re
import sqlite3

from nav_reference import IDENT, SCHEMA_VERSION, coordinates, distance
import nav_terminal

FORMATS = ("fsbuild", "xplane", "nasr", "ourairports", "pac-csv")
NAV_TYPES = {"NDB", "NDB/DME", "VOR", "VOR/DME", "VORTAC", "TACAN", "DME", "MARINE NDB"}
MAX_EXPANDED = 64 * 1024 * 1024
SCHEMA = """
CREATE TABLE metadata(value TEXT NOT NULL);
CREATE TABLE point(id INTEGER PRIMARY KEY, source TEXT NOT NULL, ident TEXT NOT NULL, lat REAL NOT NULL,
    lon REAL NOT NULL, kind TEXT NOT NULL, scope TEXT NOT NULL, region TEXT NOT NULL, priority INTEGER NOT NULL,
    frequency REAL, classification TEXT NOT NULL, name TEXT NOT NULL);
CREATE INDEX point_identifier ON point(ident,region,kind);
CREATE TABLE edge(id INTEGER PRIMARY KEY, source TEXT NOT NULL,name TEXT NOT NULL,
    a INTEGER NOT NULL REFERENCES point(id),b INTEGER NOT NULL REFERENCES point(id),
    direction TEXT NOT NULL, band INTEGER NOT NULL,bottom INTEGER,top INTEGER, UNIQUE(source,name,a,b,direction,band,bottom,top));
CREATE INDEX edge_name ON edge(name);
CREATE VIRTUAL TABLE spatial_point USING rtree(id,south,north,west,east);
CREATE VIRTUAL TABLE spatial_edge USING rtree(id,south,north,west,east);
CREATE TABLE edge_window(id INTEGER PRIMARY KEY,edge INTEGER NOT NULL REFERENCES edge(id));
CREATE TABLE fir(id INTEGER PRIMARY KEY,source TEXT NOT NULL,ident TEXT NOT NULL,name TEXT NOT NULL,points TEXT NOT NULL);
CREATE VIRTUAL TABLE spatial_fir USING rtree(id,south,north,west,east);
"""


@contextmanager
def read_text(path, encoding="utf-8-sig"):
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rb") as stream:
        size = 0
        def lines():
            nonlocal size
            while raw := stream.readline(8193):
                size += len(raw)
                if size > MAX_EXPANDED or len(raw) > 8192:
                    raise ValueError(f"{path.name} exceeds the expanded size or line limit.")
                yield raw.decode(encoding).lstrip("\ufeff")
        yield lines()


def csv_rows(path, required):
    with read_text(path) as lines:
        reader = csv.DictReader(lines)
        if not reader.fieldnames or not set(required) <= set(reader.fieldnames):
            raise ValueError(f"{path.name} does not have the required columns.")
        for row in reader:
            if None in row or any(value is None for value in row.values()):
                raise ValueError(f"{path.name}, line {reader.line_num}: invalid column count.")
            yield row


def manifest(data):
    if not isinstance(data, dict) or data.get("format") not in FORMATS or data.get("reuse_confirmed") is not True:
        raise ValueError("Choose a supported format and confirm reuse and display rights.")
    output = {key: str(data.get(key) or "").strip() for key in
              ("name", "source", "version", "license", "url", "effective_date", "cycle", "coverage", "attribution", "coverage_summary")}
    if not output["license"]:
        raise ValueError("Enter the dataset license or permission terms.")
    if data["format"] != "fsbuild":
        if not output["source"] or not output["version"]:
            raise ValueError("Enter the data provider and the release date or version.")
        output["name"] = output["name"] or f'{output["source"]} · {output["version"]}'[:1000]
    if any(len(value) > 1000 or value and not value.isprintable() for value in output.values()):
        raise ValueError("Dataset metadata must be printable and at most 1,000 characters per field.")
    if output["effective_date"]:
        output["effective_date"] = date.fromisoformat(output["effective_date"]).isoformat()
    for key in ("valid_through", "rights_reference"):
        value = str(data.get(key) or "").strip()
        if len(value) > 1000 or value and not value.isprintable():
            raise ValueError("Invalid navigation rights or validity metadata.")
        output[key] = value
    if output["valid_through"]:
        output["valid_through"] = date.fromisoformat(output["valid_through"]).isoformat()
    if output["effective_date"] and output["valid_through"] and output["valid_through"] < output["effective_date"]:
        raise ValueError("Dataset validity ends before its effective date.")
    if data["format"] == "fsbuild" and not output["rights_reference"]:
        raise ValueError("FSBuild requires a reference to written authorization for hosted storage, shared access and map display.")
    if len(output["cycle"]) > 12:
        raise ValueError("Navigation cycle exceeds 12 characters.")
    priority = data.get("priority", 0)
    if type(priority) is not int or not 0 <= priority <= 100:
        raise ValueError("Enter a source precedence from 0 to 100.")
    output.update(format=data["format"], reuse_confirmed=True, priority=priority)
    return output


class Builder:
    def __init__(self, db, sources):
        self.db = db
        self.sources = sources
        self.source = None
        self.ids = {}
        self.identities = defaultdict(list)
        self.issue_counts = Counter()
        self.examples = defaultdict(list)

    def issue(self, code, example):
        self.issue_counts[code] += 1
        if len(self.examples[code]) < 12:
            self.examples[code].append(example)

    def add_point(self, key, ident, lat, lon, kind="FIX", scope="enroute", region="", frequency=None,
                  classification="", name=""):
        ident = ident.strip().upper()
        if not IDENT.fullmatch(ident) or scope not in ("enroute", "terminal") or kind not in NAV_TYPES | {"FIX"}:
            raise ValueError(f"Invalid navigation record {ident}.")
        lat, lon = coordinates(lat, lon)
        region = region.strip().upper()
        if not re.fullmatch(r"[A-Z0-9]{0,8}", region):
            raise ValueError(f"Invalid region {region}.")
        frequency = float(frequency) if frequency else None
        if frequency is not None and not 0 < frequency <= 200000:
            raise ValueError(f"Invalid radio frequency for {ident}.")
        if key in self.ids:
            raise ValueError(f"Duplicate source record key {key}.")
        values = (self.source["source"], ident, lat, lon, kind, scope, region, self.source["priority"],
                  frequency, classification, name)
        row_id = self.db.execute("INSERT INTO point VALUES(NULL,?,?,?,?,?,?,?,?,?,?,?)", values).lastrowid
        self.ids[key] = row_id
        if scope == "enroute":
            self.identities[ident].append((row_id, lat, lon, region, kind))
        self.db.execute("INSERT INTO spatial_point VALUES(?,?,?,?,?)", (row_id,lat,lat,lon,lon))

    def add_edge(self, name, a, b, band, direction="N", bottom=None, top=None):
        if not IDENT.fullmatch(name) or band not in (1, 2) or direction not in ("N", "F", "B"):
            raise ValueError(f"Invalid airway {name}, altitude band or direction.")
        if any(v is not None and not 0 <= v <= 100000 for v in (bottom, top)):
            raise ValueError(f"Invalid altitude for {name}.")
        if bottom is not None and top is not None and bottom > top:
            raise ValueError(f"Inverted altitude bounds for {name}.")
        if not a or not b or a == b:
            self.issue("unlinked_airway_record", name)
            return
        cursor = self.db.execute("INSERT OR IGNORE INTO edge VALUES(NULL,?,?,?,?,?,?,?,?)",
                                 (self.source["source"],name,a,b,direction,band,bottom,top))
        return cursor.lastrowid if cursor.rowcount else None

    def endpoint(self, ident, *, region="", kinds=None, location=None):
        matches = [p for p in self.identities.get(ident, ())
                   if (not region or p[3] == region) and (kinds is None or p[4] in kinds)]
        if location:
            matches = sorted((distance(location, p[1:3]), p[0]) for p in matches)
            if matches and matches[0][0] <= 1 and (len(matches) == 1 or matches[1][0] - matches[0][0] > .01):
                return matches[0][1]
            return None
        return matches[0][0] if len(matches) == 1 else None

    def xplane(self, directory):
        versions = {"fix": {600, 1100, 1101, 1200}, "nav": {810, 1100, 1150, 1200}, "awy": {640, 1100}}
        legacy = None
        cycles = set()
        for kind, supported in versions.items():
            paths = [directory / (prefix + kind + suffix) for prefix in ("", "earth_")
                     for suffix in (".dat", ".dat.gz")]
            present = [p for p in paths if p.is_file()]
            if len(present) != 1:
                raise ValueError(f"Supply exactly one {kind}.dat file (plain or gzip).")
            with read_text(present[0], "latin-1") as lines:
                marker, header = (next(lines, "").strip() for _ in range(2))
                match = re.match(r"(\d+)\s+Version\b", header, re.I)
                version = int(match[1]) if match else -1
                if marker not in ("I", "A") and not (kind == "nav" and version == 810 and not marker):
                    raise ValueError(f"Invalid {kind}.dat platform marker.")
                if version not in supported or legacy is not None and legacy != (version < 1000):
                    raise ValueError(f"Incompatible or unsupported {kind}.dat version {version}.")
                legacy = version < 1000
                cycle = re.search(r"data cycle\s+(\d{4}(?:\.\d{2})?)", header, re.I)
                if cycle:
                    cycles.add(cycle[1])
                elif not legacy:
                    raise ValueError(f"Missing AIRAC cycle in {kind}.dat.")
                self.source.setdefault("headers", {})[kind] = header
                ended = False
                for number, line in enumerate(lines, 3):
                    fields = line.strip().split()
                    if not fields:
                        continue
                    if ended:
                        raise ValueError(f"Unexpected record after {kind}.dat terminator.")
                    if fields == ["99"]:
                        ended = True
                        continue
                    try:
                        self.xplane_record(kind, version, fields, number)
                    except (ValueError, IndexError) as error:
                        raise ValueError(f"{present[0].name}, line {number}: {error}") from error
                if not ended:
                    raise ValueError(f"Missing {kind}.dat end marker.")
        if len(cycles) > 1 or cycles and self.source["cycle"] and self.source["cycle"] not in cycles:
            raise ValueError("X-Plane files and declared data cycle must agree.")
        if cycles:
            self.source["cycle"] = next(iter(cycles))

    def xplane_record(self, kind, version, fields, number):
        modern = version >= 1000
        if kind == "fix":
            expected = 7 if version == 1200 else 6 if version == 1101 else 5 if version == 1100 else 3
            if len(fields) < expected or version != 1200 and len(fields) != expected:
                raise ValueError("Invalid fix field count.")
            lat, lon, ident = fields[:3]
            if not modern and not IDENT.fullmatch(ident):
                coordinates(lat, lon)
                self.issue("legacy_non_fpl_identifier", ident)
                return
            scope, region = fields[3:5] if modern else ("ENRT", "")
            if modern and version >= 1101:
                int(fields[5])
            self.add_point((kind,number), ident, lat, lon, scope="enroute" if scope == "ENRT" else "terminal",
                           region=region, classification=fields[5] if len(fields)>5 else "", name=" ".join(fields[6:]))
        elif kind == "nav":
            if len(fields) < (11 if modern else 9) and fields[0] not in {"7","8","9"}:
                raise ValueError("Incomplete navaid record.")
            code = int(fields[0])
            if code not in {2,3,4,5,6,7,8,9,12,13,14,15,16}:
                raise ValueError(f"Unsupported navaid row code {code}.")
            coordinates(*fields[1:3])
            if code not in {2,3,12,13}:
                self.issue("terminal_component_outside_scope", str(code))
                return
            if not modern and not IDENT.fullmatch(fields[7]):
                self.issue("legacy_non_fpl_identifier", fields[7])
                return
            scope, region = fields[8:10] if modern else ("ENRT", "")
            label = " ".join(fields[10:] if modern else fields[8:])
            if code == 12:
                self.issue("paired_dme_component", fields[7])
                return
            navaid = "NDB" if code == 2 else "DME" if code == 13 else "VOR"
            if code == 3 and fields[-1] in {"VORTAC","TACAN","VOR/DME"}:
                navaid = fields[-1]
            frequency = max(0, float(fields[4])) * (1 if code == 2 else 10)
            self.add_point((kind,number), fields[7], *fields[1:3], navaid,
                           "enroute" if scope == "ENRT" else "terminal", region, frequency or None, str(code), label)
        else:
            if (modern and len(fields) != 11) or (not modern and len(fields) < 10):
                raise ValueError("Invalid airway field count.")
            first, second = fields[0], fields[3]
            if modern:
                classes = {"11":{"FIX"}, "2":{"NDB","NDB/DME"}, "3":NAV_TYPES-{"NDB","NDB/DME"}}
                a = self.endpoint(first, region=fields[1], kinds=classes[fields[2]]) if fields[2] in classes else None
                b = self.endpoint(second, region=fields[4], kinds=classes[fields[5]]) if fields[5] in classes else None
                direction, band, low, high, names = fields[6:]
                if not a or not b:
                    raise ValueError(f"Airway endpoint not unique or missing ({first}, {second}).")
            else:
                a = self.endpoint(first, location=coordinates(*fields[1:3]))
                b = self.endpoint(second, location=coordinates(*fields[4:6]))
                direction = "N"
                band, low, high = fields[6:9]
                names = " ".join(fields[9:])
            for name in names.split("-"):
                if not modern and not IDENT.fullmatch(name):
                    self.issue("legacy_non_fpl_airway", name)
                    continue
                self.add_edge(name, a, b, int(band), direction, int(low)*100, int(high)*100)

    def normalized(self, directory):
        for filename, must_have, kind in (("waypoints.csv", True, "FIX"), ("navaids.csv", False, None)):
            path = directory / filename
            if not must_have and not path.is_file():
                continue
            for row in csv_rows(path, {"key","ident","lat","lon","scope","region"} | (set() if kind else {"type"})):
                if not row["key"] or len(row["key"]) > 100:
                    raise ValueError("Enter a source-local point key of up to 100 characters.")
                self.add_point(row["key"], row["ident"], row["lat"], row["lon"], kind or row["type"],
                               row["scope"], row["region"], row.get("frequency_khz"), row.get("classification",""),
                               row.get("name",""))
        path = directory / "airway_segments.csv"
        if path.is_file():
            enroute = {point[0] for points in self.identities.values() for point in points}
            for row in csv_rows(path, {"airway","from_key","to_key","direction","band","bottom_ft","top_ft"}):
                endpoints = [self.ids.get(row[key]) for key in ("from_key","to_key")]
                if not all(endpoint in enroute for endpoint in endpoints) or endpoints[0] == endpoints[1]:
                    raise ValueError(f"Unknown, repeated or terminal endpoint on {row['airway']}.")
                self.add_edge(row["airway"], *endpoints, int(row["band"]), row["direction"],
                              int(row["bottom_ft"]) if row["bottom_ft"] else None,
                              int(row["top_ft"]) if row["top_ft"] else None)

    def fir_boundaries(self, directory):
        path = directory / "fir_boundaries.geojson"
        if not path.is_file():
            return
        if path.stat().st_size > 4*1024*1024:
            raise ValueError("FIR boundary GeoJSON is limited to 4 MiB.")
        collection = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(collection,dict) or collection.get("type") != "FeatureCollection":
            raise ValueError("Supply a GeoJSON FeatureCollection of FIR boundaries.")
        features = collection.get("features")
        if not isinstance(features,list) or len(features)>500:
            raise ValueError("Supply at most 500 FIR features.")
        for feature in features:
            properties = feature["properties"]
            ident, name = properties["ident"], properties.get("name","")
            if not IDENT.fullmatch(ident) or not isinstance(name,str) or len(name)>120:
                raise ValueError("Invalid FIR identifier or name.")
            shape = feature["geometry"]
            lines = [shape["coordinates"]] if shape["type"]=="LineString" else shape["coordinates"]
            if shape["type"] not in {"LineString","MultiLineString"} or len(lines)>32:
                raise ValueError("Use up to 32 simplified LineStrings per FIR.")
            for line in lines:
                if not 2 <= len(line) <= 400:
                    raise ValueError("Use 2–400 coordinates per FIR line.")
                points = [coordinates(lat,lon) for lon,lat in line]
                if any(abs(a[1]-b[1])>180 for a,b in zip(points,points[1:])):
                    raise ValueError("Split FIR boundary lines at the International Date Line.")
                lat,lon = zip(*points)
                key = self.db.execute("INSERT INTO fir VALUES(NULL,?,?,?,?)",
                    (self.source["source"],ident,name,json.dumps(points,separators=(",",":")))).lastrowid
                self.db.execute("INSERT INTO spatial_fir VALUES(?,?,?,?,?)",(key,min(lat),max(lat),min(lon),max(lon)))

    def ourairports(self, directory):
        for row in csv_rows(directory / "navaids.csv", {"id","ident","type","latitude_deg","longitude_deg","name","frequency_khz","iso_country","usageType"}):
            if not IDENT.fullmatch(row["ident"].upper()):
                self.issue("non_fpl_navaid_identifier", row["ident"])
                continue
            if row["type"].replace("-", "/") not in NAV_TYPES:
                self.issue("unsupported_navaid_type", row["type"])
                continue
            self.add_point(row["id"], row["ident"], row["latitude_deg"], row["longitude_deg"], row["type"].replace("-", "/"),
                           "terminal" if row["usageType"] == "TERMINAL" else "enroute", row["iso_country"],
                           row["frequency_khz"] if float(row["frequency_khz"] or 0) > 0 else None, row["usageType"], row["name"])

    def nasr(self, directory):
        dates = set()
        def read(file, columns):
            for row in csv_rows(directory / (file + ".csv"), set(columns.split()) | {"EFF_DATE"}):
                dates.add(date.fromisoformat(row["EFF_DATE"].replace("/", "-")).isoformat())
                yield row
        airway_fixes = {(r["FROM_POINT"], r["ICAO_REGION_CODE"]) for r in
                        read("AWY_SEG_ALT", "FROM_POINT FROM_PT_TYPE ICAO_REGION_CODE")
                        if r["FROM_PT_TYPE"].strip() not in NAV_TYPES}
        for number, r in enumerate(read("FIX_BASE","FIX_ID LAT_DECIMAL LONG_DECIMAL ICAO_REGION_CODE CHARTS FIX_USE_CODE")):
            self.add_point(("fix",number), r["FIX_ID"], r["LAT_DECIMAL"], r["LONG_DECIMAL"], scope=
                           "enroute" if "ENROUTE" in r["CHARTS"] or (r["FIX_ID"],r["ICAO_REGION_CODE"]) in airway_fixes else "terminal", region=r["ICAO_REGION_CODE"],
                           classification=r["FIX_USE_CODE"].strip())
        for number, r in enumerate(read("NAV_BASE","NAV_ID NAV_TYPE LAT_DECIMAL LONG_DECIMAL HIGH_ALT_ARTCC_ID NAV_STATUS FREQ NAME")):
            if r["NAV_TYPE"] not in NAV_TYPES or r["NAV_STATUS"] not in {"OPERATIONAL IFR", "OPERATIONAL RESTRICTED"}:
                self.issue("navaid_outside_ifr_scope", r["NAV_ID"])
                continue
            freq = float(r["FREQ"]) if r["FREQ"] else None
            if freq is not None and freq < 200 and r["NAV_TYPE"] not in {"NDB","NDB/DME","MARINE NDB"}:
                freq *= 1000
            self.add_point(("nav",number), r["NAV_ID"], r["LAT_DECIMAL"], r["LONG_DECIMAL"], r["NAV_TYPE"],
                           "enroute", "", freq, r["HIGH_ALT_ARTCC_ID"], r["NAME"])
        airways = {(r["AWY_ID"],r["AWY_LOCATION"],r["REGULATORY"]):r
                   for r in read("AWY_BASE","AWY_ID AWY_LOCATION REGULATORY AWY_DESIGNATION")}
        groups = defaultdict(list)
        for r in read("AWY_SEG_ALT","AWY_ID AWY_LOCATION REGULATORY POINT_SEQ FROM_POINT FROM_PT_TYPE ICAO_REGION_CODE TO_POINT AWY_SEG_GAP_FLAG MIN_ENROUTE_ALT MIN_ENROUTE_ALT_DIR MAX_AUTH_ALT"):
            groups[r["AWY_ID"],r["AWY_LOCATION"],r["REGULATORY"]].append(r)
        for key, rows in groups.items():
            if key not in airways:
                raise ValueError(f"FAA segment has no base airway {key[0]}.")
            rows.sort(key=lambda r: int(r["POINT_SEQ"]))
            endpoints = {}
            for r in rows:
                kind = r["FROM_PT_TYPE"].strip()
                fix = self.endpoint(r["FROM_POINT"], region=r["ICAO_REGION_CODE"], kinds={"FIX"})
                navaid = self.endpoint(r["FROM_POINT"], kinds=NAV_TYPES)
                endpoints[r["POINT_SEQ"]] = (navaid if kind in NAV_TYPES else fix)
            for a, b in zip(rows, rows[1:]):
                if a["TO_POINT"] != b["FROM_POINT"] or a["AWY_SEG_GAP_FLAG"] == "Y":
                    self.issue("documented_or_disconnected_gap", key[0])
                    continue
                limits = [int(a[k]) if a[k].isdigit() else None for k in ("MIN_ENROUTE_ALT","MAX_AUTH_ALT")]
                if a["MIN_ENROUTE_ALT_DIR"]:
                    self.issue("directional_altitude_not_projected", key[0])
                    limits[0] = None
                band = 2 if re.match(r"^(J|Q|A|B|G|R)\d",key[0]) else 1
                self.add_edge(key[0], endpoints[a["POINT_SEQ"]], endpoints[b["POINT_SEQ"]], band, bottom=limits[0], top=limits[1])
        if len(dates) != 1 or self.source["effective_date"] and self.source["effective_date"] not in dates:
            raise ValueError("FAA tables must share a single effective date.")
        self.source["effective_date"] = next(iter(dates))

    def report(self):
        db = self.db
        if db.execute("PRAGMA foreign_key_check").fetchone() or db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise ValueError("Navigation database integrity check failed.")
        counts = db.execute("""SELECT count(*) FILTER(WHERE kind='FIX'),count(distinct ident) FILTER(WHERE kind='FIX'),
            count(*) FILTER(WHERE kind<>'FIX'),count(*) FILTER(WHERE scope='enroute') FROM point""").fetchone()
        edges = db.execute("SELECT count(distinct name),count(*) FROM edge").fetchone()
        duplicates = db.execute("""SELECT COUNT(*) FROM (SELECT ident FROM point WHERE scope='enroute'
                                     GROUP BY ident HAVING count(*)>1)""").fetchone()[0]
        for ident, in db.execute("""SELECT ident FROM point WHERE scope='enroute' GROUP BY ident
                HAVING max(lat)-min(lat)>.02 OR max(lon)-min(lon)>.02"""):
            self.issue("coordinate_conflict", ident)
        for ident, in db.execute("""SELECT ident FROM point WHERE scope='enroute' AND region<>''
                GROUP BY ident HAVING count(DISTINCT region)>1"""):
            self.issue("multiple_regions", ident)
        distribution = {f"{float(lat)}/{float(lon)}":count for lat,lon,count in db.execute(
            "SELECT CAST((lat+90)/30 AS INTEGER)*30-90,CAST((lon+180)/30 AS INTEGER)*30-180,count(*) FROM point GROUP BY 1,2")}
        components = defaultdict(dict)
        for source, name, a, b in db.execute("SELECT source,name,a,b FROM edge"):
            parents = components[source,name]
            def root(node):
                while parents.setdefault(node,node) != node:
                    node = parents[node]
                return node
            parents[root(b)] = root(a)
        for (source,name), parents in components.items():
            if sum(node == parent for node,parent in parents.items()) > 1:
                self.issue("multi_component_airway", f"{source}/{name}")
        return dict(**nav_terminal.counts(db), fixes=counts[0], unique_fixes=counts[1], navaids=counts[2], enroute=counts[3], airways=edges[0],
                    segments=edges[1], duplicate_identifiers=duplicates, distribution=distribution,
                    fir_lines=db.execute("SELECT count(*) FROM fir").fetchone()[0],
                    issues=dict(self.issue_counts), examples=dict(self.examples))


def build(output, inputs):
    """Build a new SQLite file. Caller owns temporary-file cleanup and activation."""
    sources = [manifest(data) for _, data in inputs]
    if not 1 <= len(sources) <= 8:
        raise ValueError("Supply one to eight sources.")
    from nav_fsbuild import import_package, metadata as fsbuild_metadata
    fsbuild_packages = {i: fsbuild_metadata(Path(directory), source)
                        for i, ((directory, _), source) in enumerate(zip(inputs, sources))
                        if source["format"] == "fsbuild"}
    if len({s["source"] for s in sources}) != len(sources):
        raise ValueError("Each source needs a unique provider name. Set a source label in Optional details.")
    output = Path(output)
    if output.exists() and output.stat().st_size:
        raise ValueError("Choose a new database file.")
    with closing(sqlite3.connect(output)) as db, db:
        db.executescript(SCHEMA + nav_terminal.SCHEMA)
        db.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
        db.execute("PRAGMA foreign_keys=ON")
        builder = Builder(db,sources)
        for i, ((directory, _), source) in enumerate(zip(inputs, sources)):
            builder.source = source
            builder.ids.clear()
            builder.identities.clear()
            directory = Path(directory)
            methods = {"xplane":builder.xplane,"nasr":builder.nasr,"ourairports":builder.ourairports,"pac-csv":builder.normalized}
            terminal = nav_terminal.TerminalBuilder(builder)
            if i in fsbuild_packages:
                import_package(builder, terminal, *fsbuild_packages[i], read_text)
            else:
                methods[source["format"]](directory)
                if source["format"] == "pac-csv":
                    terminal.normalized(directory,csv_rows)
            builder.fir_boundaries(directory)
        if not db.execute("SELECT 1 FROM point LIMIT 1").fetchone():
            raise ValueError("Dataset contains no usable navigation points.")
        for edge, lat1, lon1, lat2, lon2 in db.execute("""SELECT e.id,a.lat,a.lon,b.lat,b.lon
                        FROM edge e JOIN point a ON a.id=e.a JOIN point b ON b.id=e.b"""):
            south,north = sorted((lat1,lat2))
            # Index a conservative envelope for the drawn great-circle segment.
            margin = distance((lat1,lon1),(lat2,lon2)) / 120
            south,north = max(-90,south-margin),min(90,north+margin)
            west,east = sorted((lon1,lon2))
            windows = ((-180,west),(east,180)) if east-west > 180 else ((west,east),)
            for west,east in windows:
                key = db.execute("INSERT INTO edge_window VALUES(NULL,?)",(edge,)).lastrowid
                db.execute("INSERT INTO spatial_edge VALUES(?,?,?,?,?)",(key,south,north,west,east))
        db.execute("ANALYZE")
        report = builder.report()
        metadata = dict(name=" + ".join(s["name"] for s in sources), sources=sources, mixed=len(sources)>1,
                        cycle=sources[0]["cycle"] if len(sources)==1 else "", validated=True, report=report,
                        imported=datetime.now(timezone.utc).isoformat())
        db.execute("INSERT INTO metadata VALUES(?)",(json.dumps(metadata),))
    return metadata
