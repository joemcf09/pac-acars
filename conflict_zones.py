"""Shared airspace assessment for pilot advisories, adjudication and dispatch.

The legacy defaults seed the versioned operational catalogue. Legacy airports use
their original ICAO prefixes for human-flight adjudication. New rules can also
classify airport locations by polygon, airport group or explicit airport codes.
"""
from __future__ import annotations

import json
import time
from functools import lru_cache
import math
from pathlib import Path

import airspace_geometry
import airspace_policy

from shapely.geometry import Point
from shapely.ops import substring

# id: (name, ICAO airport prefixes, default level, default hazard pay %, note)
DEFAULT_ZONES = {
    "russia": ("Russia", ("UU", "UL", "UR", "US", "UW", "UN", "UI", "UH", "UE", "UO"), "restricted", 15,
               "Closed to US airlines since 2022: the US banned Russian aircraft, and Russia closed its airspace to US carriers in return. Includes Kaliningrad and occupied Crimea."),
    "ukraine": ("Ukraine", ("UK",), "restricted", 15, "Active war zone since 2022. Civil flights are banned over the whole country, with risk from missiles, drones and air defense."),
    "belarus": ("Belarus", ("UM",), "restricted", 15, "US carriers are banned from Belarusian airspace, partly over its support for the war in Ukraine."),
    "syria": ("Syria", ("OS",), "restricted", 15, "Ongoing conflict and military activity, with a risk of misidentification by air defense. US carriers are prohibited."),
    "libya": ("Libya", ("HL",), "restricted", 15, "Unstable, with armed groups and anti-aircraft weapons. US carriers are prohibited."),
    "yemen": ("Yemen", ("OY",), "restricted", 15, "Civil war, with missiles and drones launched across the region. US carriers are prohibited."),
    "iran": ("Iran", ("OI",), "restricted", 15, "US carriers are prohibited after regional military escalation and the risk of misidentification, as in the 2020 shoot-down of a passenger jet near Tehran."),
    "afghanistan": ("Afghanistan", ("OA",), "restricted", 15, "Taliban control, no reliable air traffic services and anti-aircraft weapons. US carriers are prohibited."),
    "north_korea": ("North Korea", ("ZK",), "restricted", 15, "Unannounced missile launches with no warning to aircraft. US carriers are prohibited."),
    "sudan": ("Sudan", ("HS",), "restricted", 15, "Civil war since 2023. Khartoum airport was heavily damaged in the fighting. US carriers are prohibited."),
    "somalia": ("Somalia", ("HC",), "caution", 15, "Armed groups with weapons that can reach low-flying aircraft. US carriers are restricted at lower levels."),
    "iraq": ("Iraq", ("OR",), "restricted", 15, "Regional conflict advisories warn of missile and drone activity and the risk of misidentification. PAC treats it as restricted."),
    "israel": ("Israel and the Palestinian territories", ("LL", "LV"), "caution", 15, "Rockets and drones in the area. Flights operate, but airlines regularly suspend service at short notice."),
    "lebanon": ("Lebanon", ("OL",), "restricted", 15, "Rocket, drone and air-strike activity near the Israel border. PAC treats it as restricted."),
    "persian_gulf": ("Persian Gulf waters", (), "caution", 10, "Gulf and Strait of Hormuz. Our Dubai hub stays fully open."),
    "saudi_south": ("Southern Saudi Arabia", (), "caution", 10, "Near the Yemen border (missile and drone activity)."),
    "mali": ("Mali", ("GA",), "caution", 10, "Armed groups with weapons that can reach low-flying aircraft. US carriers are restricted at lower levels."),
    "south_sudan": ("South Sudan", ("HJ",), "caution", 10, "Armed conflict and unreliable air traffic services. US carriers are restricted at lower levels."),
    "pakistan": ("Pakistan", ("OP",), "caution", 10, "Security advisory for US carriers: tension and military activity can close airspace at short notice."),
    "venezuela": ("Venezuela", ("SV",), "caution", 10, "Security advisory for US carriers: tension and military activity can close airspace at short notice."),
    "haiti": ("Haiti", ("MT",), "caution", 15, "Gang violence: aircraft have been hit by gunfire at Port-au-Prince. Relief flights still operate with care."),
}
LEVELS = ("restricted", "caution", "off")
SAMPLE_NM = 25            # how often a planned great-circle route is checked

_shapes = None


# areas that aren't a whole country, drawn by hand as [lon, lat] rings
CUSTOM_SHAPES = {
    # the Persian Gulf and the Strait of Hormuz, over water (Dubai, Doha and Bahrain airports sit just outside)
    "persian_gulf": [[[48.0, 30.0], [49.6, 30.1], [50.6, 29.4], [51.4, 27.9], [53.6, 26.8], [55.2, 26.6], [56.3, 27.2],
                      [56.9, 26.6], [56.5, 26.1], [56.2, 25.7], [55.9, 25.6], [55.3, 25.3], [54.4, 24.6], [53.0, 24.3],
                      [51.9, 25.0], [51.75, 26.2], [51.0, 26.35], [50.2, 26.45], [49.4, 27.3], [48.6, 28.2], [48.0, 30.0]]],
    # southern Saudi Arabia along the Yemen border
    "saudi_south": [[[41.6, 19.5], [52.0, 19.5], [55.0, 19.9], [55.6, 18.9], [52.0, 18.9], [47.0, 17.2], [44.0, 17.3],
                     [42.8, 16.4], [41.6, 19.5]]],
}


def _prep(ring):
    """Precompute a ring for point-in-polygon tests, as (bbox, ring, wrapped). A ring that straddles the
    antimeridian (eastern Russia's Chukotka) is unwrapped to a continuous span east of 0 degrees, so the test
    isn't smeared back across the Pacific and over Alaska. Rings that don't cross the date line are left alone."""
    xs = [p[0] for p in ring]
    wrapped = max(xs) - min(xs) > 180
    r = _unwrap(ring) if wrapped else ring
    return (_bbox(r), r, wrapped)


def load_shapes(data_dir):
    global _shapes
    if _shapes is None:
        try:
            raw = json.loads((Path(data_dir) / "conflict_zones_shapes.json").read_text(encoding="utf-8"))
            shapes = {k: [_prep(r) for r in rings] for k, rings in raw["shapes"].items()}
        except (OSError, ValueError, KeyError) as e:
            # without the outlines only the two hand-drawn areas would show: say so, and try again next time
            print(f"conflict zones: country outlines not loaded from {data_dir} ({e})", flush=True)
            shapes = None
        out = dict(shapes or {})
        for k, rings in CUSTOM_SHAPES.items():
            out[k] = [_prep(r) for r in rings]
        if shapes is None:
            return out
        _shapes = out
    return _shapes


def _bbox(ring):
    xs, ys = [p[0] for p in ring], [p[1] for p in ring]
    return min(xs), min(ys), max(xs), max(ys)


def legacy_zones(settings):
    """Every zone with its current level and hazard pay, after staff changes."""
    over = (settings or {}).get("conflict_zone_overrides") or {}
    out = []
    for zid, (name, pref, level, pct, note) in DEFAULT_ZONES.items():
        o = over.get(zid) or {}
        lv = o.get("level") if o.get("level") in LEVELS else level
        try:
            p = max(0, min(50, int(o.get("pct", pct))))
        except (TypeError, ValueError):
            p = pct
        out.append({"id": zid, "name": name, "prefixes": list(pref), "level": lv, "pct": p, "note": note,
                    "default_level": level, "default_pct": pct})
    return out


def enabled(settings):
    return bool((settings or {}).get("conflict_zones_enabled"))


_db = None
_airport = None


def configure(db, airport):
    global _db, _airport
    _db, _airport = db, airport


def revisions(con=None):
    return airspace_policy.revisions(_db, con)


def zones(settings, *, at=None, con=None, persistent=False):
    if not persistent and con is None:
        return legacy_zones(settings)
    moment = time.time() if at is None else at
    return [zone for zone, _, _ in airspace_policy.intervals(revisions(con), moment, moment)]


def airport_matches(airport, zlist, index=None):
    icao = (airport.get("icao") or "").upper()
    coords = airport.get("lat"), airport.get("lon")
    matched = index.candidates(coords, coords) if index and None not in coords else {}
    elevation = airport.get("elev_ft")

    def at_surface(zone):
        if elevation is None:
            return True
        lower, upper = zone.get("lower_ft"), zone.get("upper_ft")
        return (lower is None or lower <= elevation) and (upper is None or elevation <= upper)

    return [z for z in zlist if z["level"] != "off" and at_surface(z) and (
        icao in z.get("airports", ()) or any(icao.startswith(p) for p in z["prefixes"])
        or (not z.get("legacy") and z["id"] in matched))]


def airport_zone(icao, zlist):
    airport = (_airport(icao) if _airport and icao else None) or {"icao": icao}
    hits = airport_matches(airport, zlist, index_for(zlist))
    return min(hits, key=lambda z: (z["level"] != "restricted", -z.get("pct", 0), z.get("id", "")), default=None)


def restricted_airport(icao, settings, *, at=None, con=None, persistent=False):
    if not enabled(settings):
        return False
    zone = airport_zone(icao, zones(settings, at=at, con=con, persistent=persistent))
    return bool(zone and zone["level"] == "restricted")


def _gc_points(lat1, lon1, lat2, lon2, step_nm=SAMPLE_NM):
    p1, l1, p2, l2 = map(math.radians, (lat1, lon1, lat2, lon2))
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin((l2 - l1) / 2) ** 2
    d = 2 * math.asin(math.sqrt(min(1.0, h)))
    n = max(1, int(d * 3440.065 / step_nm))
    for i in range(n + 1):
        f = i / n
        if d < 1e-9:
            yield lat1, lon1
            continue
        a, b = math.sin((1 - f) * d) / math.sin(d), math.sin(f * d) / math.sin(d)
        x = a * math.cos(p1) * math.cos(l1) + b * math.cos(p2) * math.cos(l2)
        y = a * math.cos(p1) * math.sin(l1) + b * math.cos(p2) * math.sin(l2)
        z = a * math.sin(p1) + b * math.sin(p2)
        yield math.degrees(math.atan2(z, math.hypot(x, y))), math.degrees(math.atan2(y, x))


@lru_cache(maxsize=32)
def _revision_index(keys):
    return airspace_geometry.Index([{"id": key, "geometry": json.loads(geometry)} for key, geometry in keys])


def index_for(zlist):
    return _revision_index(tuple((z["id"], z.get("_shape_key") or json.dumps(z["geometry"], separators=(",", ":")))
                                 for z in zlist if z.get("geometry")))


@lru_cache(maxsize=8)
def legacy_geometry(data_dir):
    return {key: airspace_geometry.normalize([
        {"type": "MultiPolygon", "coordinates": [[[[((x+180)%360)-180, y] for x, y in ring]]
                                                   for _, ring, _ in rings]}], repair=True)
            for key, rings in load_shapes(data_dir).items() if rings}


def _route_hits(route, windows, index, start, end, step_nm, *, recorded=False, altitude_ft=None,
                stop_at_restriction=False):
    points = [point for point in route if len(point) >= 2 and all(
        type(value) in (int, float) and math.isfinite(value) for value in point[:2])]
    if not points or not len(index.ids):
        return {}
    if all(zone.get("lower_ft") is None and zone.get("upper_ft") is None
           and effective <= start and until >= end
           for revisions in windows.values() for zone, effective, until in revisions):
        path = [tuple(points[0][:2])]
        for a, b in zip(points, points[1:]):
            path.extend(list(_gc_points(*a[:2], *b[:2], step_nm=step_nm))[1:])
        return {key: False for key in sorted(index.path_hits(path))}

    if len(points) == 1:
        points *= 2
    legs = list(zip(points, points[1:]))
    distances = [sum(1 for _ in _gc_points(*a[:2], *b[:2], step_nm=step_nm)) - 1 for a, b in legs]
    total = sum(distances)
    elapsed = 0
    hits = {}
    for (a, b), count in zip(legs, distances):
        samples = list(_gc_points(*a[:2], *b[:2], step_nm=step_nm))
        leg_start, leg_end = start + (end-start)*elapsed/total, start + (end-start)*(elapsed+count)/total
        if recorded and len(a) >= 4 and len(b) >= 4 and type(a[3]) in (int, float) and type(b[3]) in (int, float) and start <= a[3] <= b[3] <= end:
            leg_start, leg_end = a[3], b[3]
        elapsed += count
        for idx, (p, q) in enumerate(zip(samples, samples[1:])):
            begin = leg_start + (leg_end-leg_start)*idx/count
            finish = leg_start + (leg_end-leg_start)*(idx+1)/count
            for key, touches in index.candidates(p, q).items():
                if key in hits and not hits[key]:
                    continue
                for zone, effective, until in windows[key]:
                    if finish < effective or begin > until:
                        continue
                    # Intersect only the part of the segment flown inside both time and altitude limits.
                    low = max(0, (effective-begin)/(finish-begin)) if finish > begin else 0
                    high = min(1, (until-begin)/(finish-begin)) if finish > begin else 1
                    bounded = zone.get("lower_ft") is not None or zone.get("upper_ft") is not None
                    unknown = bounded and altitude_ft is None
                    if bounded:
                        minimum = zone["lower_ft"] if zone.get("lower_ft") is not None else -math.inf
                        maximum = zone["upper_ft"] if zone.get("upper_ft") is not None else math.inf
                        first = a[2] if recorded and len(a) >= 3 else altitude_ft
                        last = b[2] if recorded and len(b) >= 3 else altitude_ft
                        unknown = first is None or last is None
                        if not unknown:
                            bottom = first + (last-first)*idx/count
                            top = first + (last-first)*(idx+1)/count
                            if top == bottom:
                                if not minimum <= bottom <= maximum:
                                    continue
                            else:
                                limits = sorted(((minimum-bottom)/(top-bottom), (maximum-bottom)/(top-bottom)))
                                low, high = max(low, limits[0]), min(high, limits[1])
                    if low > high:
                        continue
                    for line, polygon in touches:
                        clipped = line if isinstance(line, Point) or (low == 0 and high == 1) else substring(
                            line, low, high, normalized=True)
                        if clipped.intersects(polygon):
                            hits[key] = unknown
                            if stop_at_restriction and zone["level"] == "restricted":
                                return hits
                            break
    return hits


def assess(dep, arr, points, settings, data_dir, step_nm=SAMPLE_NM, *, stop_at_restriction=False,
           at=None, end_at=None, altitude_ft=None, recorded=False, con=None, persistent=False, catalogue=None):
    """Assess planned or flown geometry through the shared airspace policy."""
    if not enabled(settings):
        return None
    start = time.time() if at is None else at
    end = max(start, end_at) if end_at is not None else start
    if catalogue is not None:
        active = list(airspace_policy.intervals(catalogue, start, end))
    elif persistent or con is not None:
        active = list(airspace_policy.intervals(revisions(con), start, end))
    else:
        shapes = legacy_geometry(str(data_dir))
        active = [(dict(zone, geometry=shapes.get(zone["id"]), legacy=True), start, end)
                  for zone in legacy_zones(settings) if zone["level"] != "off"]
    if not active:
        return None
    # A flight can encounter two revisions of a restriction. Index each snapshot independently.
    windows = {}
    for zone, begin, finish in active:
        key = (zone["id"], zone.get("revision"))
        windows[key] = [(zone, begin, finish)]
    indexed = [dict(window[0][0], id=key) for key, window in windows.items()]
    index = index_for(indexed)
    ends, uncertainty = [], set()
    for airport, moment in ((dep, start), (arr, end)):
        if not airport:
            continue
        candidates = [zone for zone, begin, finish in active if begin <= moment <= finish]
        for zone in airport_matches(airport, [dict(z, id=(z["id"], z.get("revision"))) for z in candidates], index):
            zone = windows[zone["id"]][0][0]
            # An airport's location describes surface exposure. An unknown
            # elevation leaves altitude-limited restrictions indeterminate.
            elevation = airport.get("elev_ft")
            lo, hi = zone.get("lower_ft"), zone.get("upper_ft")
            if elevation is None and (lo is not None or hi is not None):
                uncertainty.add(zone["id"])
            ends.append(zone)
    route = list(points or [])
    if not recorded or not route:
        if dep and None not in (dep.get("lat"), dep.get("lon")) and (
                not route or list(route[0][:2]) != [dep["lat"], dep["lon"]]):
            route.insert(0, [dep["lat"], dep["lon"]])
        if arr and None not in (arr.get("lat"), arr.get("lon")) and (
                not route or list(route[-1][:2]) != [arr["lat"], arr["lon"]]):
            route.append([arr["lat"], arr["lon"]])
    restricted_endpoint = stop_at_restriction and any(z["level"] == "restricted" for z in ends)
    hits = {} if restricted_endpoint else _route_hits(route, windows, index, start, end, step_nm,
                                                     recorded=recorded, altitude_ft=altitude_ft,
                                                     stop_at_restriction=stop_at_restriction)
    crossing = [windows[key][0][0] for key in hits]
    uncertainty.update(windows[key][0][0]["id"] for key, unknown in hits.items() if unknown)
    over = [z for z in crossing if (z["id"], z.get("revision")) not in
            {(e["id"], e.get("revision")) for e in ends}]
    involved = ends + over
    if not involved:
        return None
    restricted_end = [z for z in ends if z["level"] == "restricted"]
    restricted_over = [z for z in over if z["level"] == "restricted"]
    caution = [z for z in involved if z["level"] == "caution"]
    level = "restricted" if (restricted_end or restricted_over) else "caution"
    names = lambda zs: ", ".join(dict.fromkeys(z["name"] for z in zs))  # noqa: E731
    if restricted_end:
        text = f"Not authorized: {names(restricted_end)} is restricted airspace for PAC."
    elif restricted_over:
        text = f"Route crosses restricted airspace ({names(restricted_over)}). Plan around it."
    else:
        text = f"Caution area ({names(caution)}): hazard pay applies."
    return {"level": level, "airports": [z["id"] for z in ends], "crossings": [z["id"] for z in over],
            "restricted_airport": bool(restricted_end), "restricted_crossing": bool(restricted_over),
            "zones": [{"id": z["id"], "name": z["name"], "level": z["level"]} for z in involved],
            "pct": max((z["pct"] for z in caution), default=0) if level == "caution" else 0, "text": text,
            **({"altitude_uncertain": sorted(uncertainty)} if uncertainty else {})}


def public(settings, *, persistent=False):
    """What the website needs to tag flights: the switch and each active zone's prefixes."""
    return {"enabled": enabled(settings),
            "zones": [{k: z[k] for k in ("id", "name", "prefixes", "level", "pct", "note")} for z in zones(settings, persistent=persistent) if z["level"] != "off"]}


def _unwrap(ring):
    """A ring that crosses the date line (eastern Russia) is drawn as one piece east of 180 degrees, not as a band
    across the whole map."""
    xs = [p[0] for p in ring]
    if max(xs) - min(xs) <= 180:
        return ring
    return [[x + 360 if x < 0 else x, y] for x, y in ring]


def geojson(settings, data_dir, *, persistent=False, airports=None):
    if not enabled(settings):
        return {"type": "FeatureCollection", "features": []}
    legacy = {} if persistent else legacy_geometry(str(data_dir))
    features = []
    for zone in zones(settings, persistent=persistent):
        if zone["level"] == "off":
            continue
        properties = {key: zone[key] for key in ("id", "name", "level", "pct", "note")}
        geometry = zone.get("geometry") or legacy.get(zone["id"])
        if geometry:
            features.append({"type": "Feature", "properties": properties, "geometry": geometry})
        if airports and not zone.get("legacy"):
            exact = set(zone.get("airports", ()))
            prefixes = tuple(zone.get("prefixes", ()))
            codes = sorted(exact | ({key for key in airports if key.startswith(prefixes)} if prefixes else set()))
            for key in codes:
                airport = airports.get(key) or {}
                if airport.get("lat") is not None and airport.get("lon") is not None:
                    features.append({"type": "Feature", "properties": dict(properties, airport=key),
                                     "geometry": {"type": "Point", "coordinates": [airport["lon"], airport["lat"]]}})
    return {"type": "FeatureCollection", "features": features}
