"""Read-only PAC navigation reference lookups and enroute route resolution."""
from collections import defaultdict, deque
from contextlib import contextmanager
import json
import math
from pathlib import Path
import re
import sqlite3

SCHEMA_VERSION = 2
IDENT = re.compile(r"[A-Z0-9]{1,10}")
AIRWAY = re.compile(r"[A-Z]{1,2}[0-9]{1,4}[A-Z]?")
COORDINATE = re.compile(r"(\d{2})(\d{2})?([NS])/?(\d{3})(\d{2})?([EW])")
HALF_GRID = re.compile(r"(\d{2})([NSEW])(\d{2})")
FULL_GRID = re.compile(r"(\d{2})(\d{2})([NSEW])")
RADIUS_NM = 3440.065


def distance(a, b):
    lat1, lon1, lat2, lon2 = map(math.radians, (*a[:2], *b[:2]))
    chord = math.sin((lat2-lat1)/2)**2 + math.cos(lat1)*math.cos(lat2)*math.sin((lon2-lon1)/2)**2
    return 2 * RADIUS_NM * math.asin(math.sqrt(min(1, chord)))


def coordinates(lat, lon):
    lat, lon = float(lat), float(lon)
    if not -90 <= lat <= 90 or not -180 <= lon <= 180:
        raise ValueError("Coordinates must be within ±90 latitude and ±180 longitude.")
    return lat, lon


def oceanic(token):
    """ICAO whole degrees/degrees and minutes, and ARINC oceanic grid shorthand."""
    if match := COORDINATE.fullmatch(token):
        lat, lm, ns, lon, om, ew = match.groups()
        if bool(lm) != bool(om) or int(lm or 0) >= 60 or int(om or 0) >= 60:
            raise ValueError("Invalid coordinate minutes.")
        return coordinates((int(lat) + int(lm or 0)/60) * (-1 if ns == "S" else 1),
                           (int(lon) + int(om or 0)/60) * (-1 if ew == "W" else 1))
    if match := re.fullmatch(r"H([0-9]{2})([0-9]{2})", token):
        lat, lon = map(int, match.groups())
        return coordinates(lat + .5, -lon)
    middle = HALF_GRID.fullmatch(token)
    end = FULL_GRID.fullmatch(token)
    if middle or end:
        lat, lon, quadrant = (end[1], end[2], end[3]) if end else (middle[1], middle[3], middle[2])
        return coordinates(int(lat) * (-1 if quadrant in "SW" else 1),
                           (int(lon) + (100 if middle else 0)) * (-1 if quadrant in "NW" else 1))
    return None


def route_tokens(route, origin, destination):
    if not isinstance(route, str) or not 0 < len(route) <= 2048:
        raise ValueError("Enter a route string of up to 2,048 characters.")
    tokens = route.upper().split()
    if tokens and tokens[0] == origin:
        tokens.pop(0)
    if tokens and tokens[-1] == destination:
        tokens.pop()
    if not 1 <= len(tokens) <= 128:
        raise ValueError("Enter 1–128 enroute elements.")
    return tokens


def geometry(origin, destination, fixes, **meta):
    points = [[origin["lat"], origin["lon"], origin["icao"], None, 0]]
    for lat, lon, name, *_ in [*fixes, [destination["lat"], destination["lon"], destination["icao"]]]:
        points.append([lat, lon, name, None, round(points[-1][4] + distance(points[-1], (lat, lon)), 4)])
    return dict(meta, points=points, distance_nm=points[-1][4])


@contextmanager
def open_reference(path):
    with_db = sqlite3.connect(Path(path).absolute().as_uri() + "?mode=ro&immutable=1", uri=True)
    try:
        with_db.row_factory = sqlite3.Row
        if with_db.execute("PRAGMA user_version").fetchone()[0] not in (1, SCHEMA_VERSION):
            raise ValueError("Unsupported navigation database schema.")
        yield Reference(with_db)
    finally:
        with_db.close()


def point(row):
    return dict(row)


def xy(row):
    return row["lat"], row["lon"]


class Reference:
    def __init__(self, db):
        self.db = db
        self.terminal = db.execute("PRAGMA user_version").fetchone()[0] >= 2

    def metadata(self):
        return json.loads(self.db.execute("SELECT value FROM metadata").fetchone()[0])

    def exact(self, ident, region=None, kind=None):
        return self.batch([ident], region=region, kind=kind).get(ident.upper(), [])

    def batch(self, identifiers, *, region=None, kind=None):
        ids = sorted({s.upper() for s in identifiers if IDENT.fullmatch(s.upper())})
        if len(ids) > 128:
            raise ValueError("A lookup supports up to 128 identifiers.")
        result = defaultdict(list)
        if not ids:
            return result
        for row in self.db.execute(
            f"""SELECT * FROM point WHERE ident IN ({','.join('?' for _ in ids)})
                AND (? IS NULL OR region=?) AND (? IS NULL OR kind=?)
                ORDER BY ident,source,id""", (*ids, region, region, kind, kind)
        ):
            bucket = result[row["ident"]]
            if len(bucket) >= 64:
                raise ValueError(f"Too many reference records for {row['ident']}; narrow the lookup by region.")
            bucket.append(point(row))
        return result

    def autocomplete(self, prefix):
        prefix = prefix.upper()
        if not IDENT.fullmatch(prefix):
            return []
        return [point(r) for r in self.db.execute(
            """SELECT * FROM point WHERE ident>=? AND ident<? AND scope='enroute'
            ORDER BY ident,source,id LIMIT 20""", (prefix, prefix + "["))]

    def region_points(self, south, west, north, east, kind):
        coordinates(south, west)
        coordinates(north, east)
        if south > north:
            raise ValueError("Invalid viewport latitude range.")
        query = """SELECT p.* FROM spatial_point s JOIN point p ON p.id=s.id
                   WHERE s.north>=? AND s.south<=? AND s.east>=? AND s.west<=?
                   AND p.scope='enroute' AND (p.kind='FIX')=? LIMIT 151"""
        windows = [(west, east)] if west <= east else [(west, 180), (-180, east)]
        found = {}
        for left, right in windows:
            for r in self.db.execute(query, (south, north, left, right, kind == "fix")):
                found[r["id"]] = point(r)
        return list(found.values())[:150]

    def viewport_airways(self, south, west, north, east, band):
        coordinates(south, west)
        coordinates(north, east)
        if south > north or band not in (1, 2):
            raise ValueError("Invalid airway viewport.")
        windows = [(west, east)] if west <= east else [(west, 180), (-180, east)]
        result = {}
        for left, right in windows:
            for r in self.db.execute("""SELECT e.id,e.name,e.band,e.direction,e.bottom,e.top,e.source,
                    a.ident AS entry,a.lat AS lat1,a.lon AS lon1,b.ident AS exit,b.lat AS lat2,b.lon AS lon2
                    FROM spatial_edge s JOIN edge_window w ON w.id=s.id JOIN edge e ON e.id=w.edge
                    JOIN point a ON a.id=e.a JOIN point b ON b.id=e.b WHERE s.north>=? AND s.south<=?
                    AND s.east>=? AND s.west<=? AND e.band=? LIMIT 151""", (south,north,left,right,band)):
                result[r["id"]] = point(r)
        return list(result.values())[:150]

    def viewport_fir(self, south, west, north, east):
        coordinates(south,west)
        coordinates(north,east)
        if south > north:
            raise ValueError("Invalid FIR viewport.")
        windows = [(west,east)] if west <= east else [(west,180),(-180,east)]
        result = {}
        for left,right in windows:
            for row in self.db.execute("""SELECT f.* FROM spatial_fir s JOIN fir f ON f.id=s.id
                    WHERE s.north>=? AND s.south<=? AND s.east>=? AND s.west<=? LIMIT 12""",
                    (south,north,left,right)):
                result[row["id"]] = dict(row,points=json.loads(row["points"]))
        return list(result.values())[:12]

    def airway(self, name, identifier=None):
        return [dict(r) for r in self.db.execute("""SELECT e.*,a.ident AS entry,b.ident AS exit
            FROM edge e JOIN point a ON a.id=e.a JOIN point b ON b.id=e.b WHERE e.name=?
            AND (? IS NULL OR a.ident=? OR b.ident=?) ORDER BY e.id LIMIT 3001""",
            (name, identifier, identifier, identifier))]

    def airport_search(self, prefix, offset=0):
        prefix = prefix.upper()
        if not self.terminal or not IDENT.fullmatch(prefix):
            return []
        return [dict(row) for row in self.db.execute("""SELECT airport,name,source FROM nav_airport
            WHERE airport>=? AND airport<? ORDER BY airport,source LIMIT 26 OFFSET ?""",
            (prefix,prefix+"[", max(0,min(500,int(offset)))))]

    def procedures(self, airport, kind=None, name="", *, exact=False, offset=0):
        name = name.upper()
        if not self.terminal or not re.fullmatch(r"[A-Z0-9]{2,5}",airport) or not re.fullmatch(r"[A-Z0-9-]{0,15}",name):
            return []
        return [dict(row) for row in self.db.execute("""SELECT p.* FROM nav_procedure p
            WHERE airport=? AND (? IS NULL OR kind=?) AND name>=? AND name<?
            ORDER BY name,kind,runway,transition,source,id LIMIT 51 OFFSET ?""",
            (airport,kind,kind,name,name+("\0" if exact else "["),max(0,min(500,int(offset)))))]

    def procedure_legs(self, variant):
        if not self.terminal:
            return []
        return [dict(row) for row in self.db.execute("""SELECT l.*,p.region,p.priority,p.kind AS point_kind,
             p.lat AS anchor_lat,p.lon AS anchor_lon FROM nav_procedure_leg l LEFT JOIN point p ON p.id=l.point
             WHERE l.variant=? ORDER BY l.sequence LIMIT 128""",(variant,))]

    def airport_reference(self, ident, offset=0):
        if not IDENT.fullmatch(ident):
            raise ValueError("Enter a valid airport identifier.")
        if not self.terminal:
            return {key:[] for key in ("airports","runways","communications","msa","procedures")}
        offset = max(0,min(500,int(offset)))
        groups = {}
        for key,table in (("airports","nav_airport"),("runways","nav_runway"),("communications","nav_frequency"),
                          ("msa","nav_sector_altitude")):
            field = "reference" if key=="msa" else "airport"
            groups[key] = [dict(row) for row in self.db.execute(
                f"SELECT * FROM {table} WHERE {field}=? ORDER BY rowid LIMIT 51 OFFSET ?",(ident,offset))]
        groups["procedures"] = self.procedures(ident,offset=offset)
        return groups

    def airway_autocomplete(self, prefix):
        if not IDENT.fullmatch(prefix):
            return []
        return [row[0] for row in self.db.execute("""SELECT DISTINCT name FROM edge
            WHERE name>=? AND name<? ORDER BY name LIMIT 20""",(prefix,prefix+"["))]

    def expand(self, name, start, end, band=None):
        if start == end:
            raise ValueError("Airway entry and exit must be different fixes.")
        rows = self.airway(name)
        if len(rows) > 3000:
            raise ValueError("Airway exceeds the search limit.")
        graph = defaultdict(set)
        for row in rows:
            if band is not None and row["band"] != band:
                continue
            a, b = row["a"], row["b"]
            if row["direction"] != "B":
                graph[a].add(b)
            if row["direction"] != "F":
                graph[b].add(a)
        # Require a unique simple path. A second path is sufficient to report ambiguity.
        paths = []
        queue = deque([(start,)])
        for _ in range(10000):
            if not queue:
                break
            path = queue.popleft()
            if path[-1] == end:
                paths.append(path)
                if len(paths) > 1:
                    raise ValueError("More than one airway path connects these fixes.")
            elif len(path) < 129:
                queue.extend((*path, nxt) for nxt in sorted(graph[path[-1]]) if nxt not in path)
            else:
                raise ValueError("Airway path exceeds the waypoint limit.")
            if len(queue) > 10000:
                raise ValueError("Airway path search exceeded its limit.")
        if queue:
            raise ValueError("Airway path search exceeded its limit.")
        if not paths:
            raise ValueError("No permitted connected path between the selected fixes.")
        ids = paths[0]
        records = {r["id"]: point(r) for r in self.db.execute(
            f"SELECT * FROM point WHERE id IN ({','.join('?' for _ in ids)})", ids)}
        return [records[i] for i in ids]


def terminal_element(reference, token, airport, kind, selected, runway=None):
    pieces = token.split(".")
    if len(pieces)>2:
        return None
    designator = pieces[0 if kind == "SID" else -1]
    transition = pieces[-1 if kind == "SID" else 0] if len(pieces)==2 else None
    choices = reference.procedures(airport,kind,designator,exact=True)
    if not choices:
        return None
    if len(choices)>50:
        return dict(kind="procedure",stage=kind,status="missing",
                    message="Too many variants. Specify the terminal transition in the route.")
    choices = [p for p in choices if (transition is None or p["transition"]==transition)
               and (not runway or not p["runway"] or p["runway"]==runway)]
    item = dict(kind="procedure",stage=kind,status="ambiguous",candidates=choices[:20],
                message=f"Select the {kind} runway and transition.")
    if not choices:
        item.update(status="missing",message=f"No {kind} matches the specified runway or transition.")
        return item
    entry = next((p for p in choices if p["id"]==selected),None)
    if entry is None and len(choices)==1:
        entry = choices[0]
    if entry is None:
        return item
    legs = reference.procedure_legs(entry["id"])
    segments, current, fixes = [], [], []
    incomplete = False
    for leg in legs:
        if leg["lat"] is None or not leg["ident"] or leg["directive"]:
            incomplete = True
            if current:
                segments.append(current)
            current = []
            continue
        coordinates_pair = [leg["lat"],leg["lon"]]
        current.append(coordinates_pair)
        fix = dict(ident=leg["ident"],lat=leg["lat"],lon=leg["lon"],kind="PROCEDURE",
                   stage=kind,source=entry["source"])
        if leg["point"] and distance(coordinates_pair,(leg["anchor_lat"],leg["anchor_lon"])) <= .05:
            fix.update(id=leg["point"],region=leg["region"],priority=leg["priority"])
        fixes.append(fix)
    if current:
        segments.append(current)
    item.update(procedure=entry, segments=segments, legs=legs, fixes=fixes if not incomplete else [],
                status="partial" if incomplete else "resolved",
                message="Procedure contains legs without a supported path. Only connected known fixes are shown." if incomplete else "")
    return item


def resolve(reference, route, origin, destination, *, selections=None, manual=None, runways=None):
    """Resolve enroute syntax while retaining a status for every significant token."""
    tokens = route_tokens(route, origin["icao"], destination["icao"])
    selections, manual = selections or {}, manual or {}
    runways = runways or {}
    named = [re.sub(r"/(?:[NMK]\d{3,4})(?:[FAMS]\d{3,4})$","",token) for token in tokens]
    known = reference.batch(named)
    actual = [index for index,token in enumerate(named) if token!="DCT"]
    procedure_stages = {actual[0]:[("SID",origin)]} if actual else {}
    if actual:
        procedure_stages.setdefault(actual[-1],[]).append(("STAR",destination))
    elements = []
    points = {}
    for index, token in enumerate(named):
        item = dict(index=index, token=tokens[index], status="missing", kind="waypoint")
        if token != tokens[index]:
            item["amendment"] = tokens[index][len(token)+1:]
        elements.append(item)
        if token == "DCT":
            item.update(kind="separator", status="resolved")
            continue
        terminal = None
        for kind, airport in procedure_stages.get(index,[]):
            terminal = terminal_element(reference,token,airport["icao"],kind,selections.get(str(index)),runways.get(kind))
            if terminal:
                break
        if terminal and str(index) not in manual:
            item.update(terminal)
            if terminal.get("fixes"):
                points[index] = terminal["fixes"][-1 if terminal["stage"]=="SID" else 0]
            continue
        is_airway = bool(AIRWAY.fullmatch(token)) and (not known.get(token) or reference.airway(token))
        if is_airway:
            item.update(kind="airway")
            continue
        if str(index) in manual:
            try:
                if not IDENT.fullmatch(token) or token in (origin["icao"], destination["icao"]):
                    raise ValueError("Use an enroute identifier for manual coordinates.")
                lat, lon = coordinates(*manual[str(index)])
                points[index] = dict(ident=token, lat=lat, lon=lon, kind="MANUAL")
                item.update(status="resolved", kind="manual")
            except (TypeError, ValueError):
                item["message"] = "Enter valid decimal-degree coordinates for this fix."
            continue
        try:
            geo = oceanic(token)
        except ValueError as error:
            item["message"] = str(error)
            continue
        if geo is not None:
            points[index] = dict(ident=token.replace("/", ""), lat=geo[0], lon=geo[1], kind="COORDINATE")
            item.update(status="resolved", kind="coordinate")
            continue
        records = known.get(token, ())
        candidates = [p for p in records if p["scope"] == "enroute"]
        if not candidates:
            if re.fullmatch(r"[A-Z]{3,7}\d[A-Z]?", token) or "." in token:
                item.update(kind="procedure", message="No airport-scoped procedure matches this token.")
            else:
                item["message"] = "Waypoint unavailable. Supply an authorized manual fix or correct the route."
            continue
        membership = []
        for offset in (-1, 1):
            pos = index + offset
            if 0 <= pos < len(tokens) and AIRWAY.fullmatch(tokens[pos]):
                edges = reference.airway(tokens[pos], token)
                if edges:
                    membership.append({edge[key] for edge in edges for key in ("a", "b")})
        item["candidates"] = candidates
        selected = selections.get(str(index))
        matches = [p for p in candidates if p["id"] == selected]
        if selected is None:
            compatible = candidates
            if membership:
                connected = [p for p in candidates if all(p["id"] in members for members in membership)]
                if connected:
                    compatible = connected
            best = min(compatible, key=lambda p: (-p["priority"],p["source"],p["id"]))
            # A duplicate at the same position can describe the same published point.
            # Preserve both records and select a stable source without joining their graphs.
            if all(p["kind"] == best["kind"] and (not p["region"] or not best["region"] or p["region"] == best["region"])
                   and distance(xy(p),xy(best)) <= .05 for p in compatible):
                matches = [best]
        if matches:
            points[index] = matches[0]
            item.update(status="resolved",point=matches[0])
            if selected is None and any(p["scope"] == "terminal" and p["priority"] > matches[0]["priority"]
                    and 1 < distance(xy(p),xy(matches[0])) < 150 for p in records):
                points.pop(index)
                item.pop("point")
                item.update(status="ambiguous",
                            message="A higher-priority source places this identifier at a different terminal fix. Confirm the enroute match or revise the route.")
        else:
            item.update(status="ambiguous", message="Select the intended waypoint.", membership=membership)

    for index, item in enumerate(elements):
        if item["kind"] != "waypoint" or "candidates" not in item:
            continue
        before = next((points[i] for i in sorted(points, reverse=True) if i < index), origin)
        after = next((points[i] for i in sorted(points) if i > index), destination)
        direct = distance(xy(before), xy(after))
        def detour(p):
            return distance(xy(before), xy(p)) + distance(xy(p), xy(after)) - direct
        if item["status"] == "ambiguous":
            membership = item.pop("membership",[])
            regions = {p.get("region") for p in (before,after)} - {None,""}
            item["candidates"] = sorted(item["candidates"], key=lambda p: (
                -sum(p["id"] in members for members in membership), round(detour(p)/10), p["region"] not in regions,
                -p["priority"], p["kind"] != "FIX", detour(p), p["id"]
            ))[:20]
        if index in points and selections.get(str(index)) is None and detour(points[index]) > max(400, direct * .6):
            del points[index]
            item.pop("point",None)
            item.update(status="ambiguous", message="Confirm this match. It makes a large detour.")
    fixes, resolved = [], []
    for index, item in enumerate(elements):
        if item["kind"] == "procedure":
            fixes.extend(item.get("fixes",[]))
        elif item["kind"] == "airway":
            entry, exit = points.get(index - 1), points.get(index + 1)
            try:
                if not entry or not exit or "id" not in entry or "id" not in exit:
                    raise ValueError("Choose reference fixes immediately before and after the airway.")
                path = reference.expand(item["token"], entry["id"], exit["id"])
                fixes.extend(path[1:-1])
                item.update(status="resolved", expansion=[p["ident"] for p in path])
            except ValueError as error:
                item["message"] = str(error)
        elif index in points:
            fixes.append(points[index])
        if item["status"] == "resolved":
            resolved.append(item)
    # Avoid duplicate junctions where a procedure and the enroute section name the same fix.
    joined = []
    for fix in fixes:
        if fix["ident"] in (origin["icao"],destination["icao"]):
            continue
        if not joined or fix["ident"] != joined[-1]["ident"] or distance(xy(fix),xy(joined[-1])) > .05:
            joined.append(fix)
    complete = len(resolved) == len(elements) and 0 < len(joined) <= 128
    remaining = [item for item in elements if item["status"]!="resolved"]
    partial = (bool(remaining) and 0 < len(joined) <= 128
               and all(item["kind"]=="procedure" and item["index"] in procedure_stages for item in remaining)
               and any(fix["kind"]!="PROCEDURE" for fix in joined))
    return dict(elements=elements,complete=complete,partial=partial,fixes=joined if complete or partial else [],
                message="Use 1–128 resolved waypoints." if len(resolved)==len(elements) and not complete else None)
