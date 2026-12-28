"""Validated WGS84 polygons and indexed, Date Line-aware intersection."""

import math

from shapely import affinity
from shapely.geometry import LineString, MultiPolygon, Point, Polygon, box, mapping
from shapely.ops import unary_union
from shapely.strtree import STRtree
from shapely.validation import make_valid


def align(lon, near):
    return lon + 360 * round((near - lon) / 360)


def ring_positions(raw, near=None):
    if not isinstance(raw, (list, tuple)) or len(raw) < 4:
        raise ValueError("Each polygon ring needs at least four positions.")
    result = []
    for position in raw:
        if not isinstance(position, (list, tuple)) or len(position) != 2:
            raise ValueError("Use longitude and latitude pairs.")
        lon, lat = position
        if (type(lon) not in (int, float) or type(lat) not in (int, float)
                or not -180 <= lon <= 180 or not -90 <= lat <= 90):
            raise ValueError("Polygon coordinates are outside the WGS84 range.")
        previous = result[-1][0] if result else near
        result.append((lon if previous is None else align(lon, previous), lat))
    if result[0] != result[-1]:
        raise ValueError("Polygon rings must be closed and cannot wind around a pole.")
    return result


def parts(geometry):
    if geometry.geom_type == "Polygon" and not geometry.is_empty:
        yield geometry
    elif hasattr(geometry, "geoms"):
        for child in geometry.geoms:
            yield from parts(child)


def polygons(document, *, repair=False):
    if not isinstance(document, dict):
        raise ValueError("Provide a GeoJSON object.")
    kind = document.get("type")
    if kind == "Feature":
        yield from polygons(document.get("geometry"), repair=repair)
        return
    if kind == "FeatureCollection":
        features = document.get("features")
        if not isinstance(features, list) or not features:
            raise ValueError("Provide at least one GeoJSON polygon feature.")
        for feature in features:
            yield from polygons(feature, repair=repair)
        return
    if kind not in ("Polygon", "MultiPolygon"):
        raise ValueError("Only GeoJSON Polygon and MultiPolygon geometry is supported.")
    coordinates = document.get("coordinates")
    if not isinstance(coordinates, (list, tuple)) or not coordinates:
        raise ValueError("Polygon coordinates are required.")
    for original in [coordinates] if kind == "Polygon" else coordinates:
        if not isinstance(original, (list, tuple)) or not original:
            raise ValueError("Each polygon needs an exterior ring.")
        shell = ring_positions(original[0])
        center = (min(p[0] for p in shell) + max(p[0] for p in shell)) / 2
        holes = [ring_positions(hole, center) for hole in original[1:]]
        polygon = Polygon(shell, holes)
        if polygon.is_empty or not polygon.is_valid:
            if not repair:
                raise ValueError("Polygon rings must enclose a valid area without crossing.")
            yield from parts(make_valid(polygon))
        else:
            yield polygon


def normalize(documents, *, repair=False, max_positions=250_000):
    """Split at the Date Line and store an RFC 7946 MultiPolygon."""
    wrapped = []
    count = 0
    for document in documents:
        for polygon in polygons(document, repair=repair):
            count += len(polygon.exterior.coords) + sum(len(hole.coords) for hole in polygon.interiors)
            if count > max_positions:
                raise ValueError("The selected boundaries contain too many positions.")
            west, _, east, _ = polygon.bounds
            for world in range(math.floor((west + 180) / 360), math.floor((east + 180) / 360) + 1):
                offset = 360 * world
                piece = polygon.intersection(box(-180 + offset, -90, 180 + offset, 90))
                wrapped.extend(affinity.translate(p, xoff=-offset) for p in parts(piece))
    if not wrapped:
        raise ValueError("No usable polygon geometry was found.")
    return mapping(MultiPolygon(list(parts(unary_union(wrapped)))))


class Index:
    """Query individual islands and FIR components by bounding box and exact intersection."""

    def __init__(self, zones):
        geometries, self.ids = [], []
        for zone in zones:
            if zone.get("geometry"):
                for polygon in polygons(zone["geometry"]):
                    geometries.append(polygon)
                    self.ids.append(zone["id"])
        self.tree = STRtree(geometries)

    def path_hits(self, positions):
        """Intersect an entire unbounded route in one index query per world copy."""
        if not positions:
            return set()
        lon = positions[0][1]
        route = []
        for lat, x in positions:
            lon = align(x, lon)
            route.append((lon, lat))
        line = Point(route[0]) if len(route) == 1 else LineString(route)
        west, _, east, _ = line.bounds
        result = set()
        for world in range(math.floor((west + 180) / 360), math.floor((east + 180) / 360) + 1):
            shifted = affinity.translate(line, xoff=-360*world) if world else line
            result.update(self.ids[i] for i in self.tree.query(shifted, predicate="intersects"))
        if west == -180 or east == 180:
            offset = 360 if west == -180 else -360
            shifted = affinity.translate(line, xoff=offset)
            result.update(self.ids[i] for i in self.tree.query(shifted, predicate="intersects"))
        return result

    def candidates(self, start, end):
        x, y = start[1], start[0]
        next_x, next_y = align(end[1], x), end[0]
        if (x, y) == (next_x, next_y):
            path = Point(x, y)
        else:
            path = LineString(((x, y), (next_x, next_y)))
        hits = {}
        for offset in (-360, 0, 360) if next_x <= -180 or next_x >= 180 or abs(x) == 180 else (0,):
            shifted = affinity.translate(path, xoff=offset) if offset else path
            for i in self.tree.query(shifted, predicate="intersects"):
                hits.setdefault(self.ids[i], []).append((shifted, self.tree.geometries[i]))
        return hits
