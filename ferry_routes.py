"""Bounded search of eligible technical stops for Shop aircraft ferries."""
from functools import lru_cache
import heapq
from math import acos, atan2, ceil, cos, hypot, pi, sin
from threading import BoundedSemaphore

import technical_stops

DEFAULT_LEGS = 4
MAX_LEGS = 6
MAX_STOPS = 120
MAX_EXPANSIONS = 600
MAX_SCREENED_EDGES = 600
SEARCH_SLOTS = BoundedSemaphore(2)


class SearchLimit(Exception):
    """No itinerary was found before the stop or expansion budget was reached."""


def _ranked_stops(candidates, diversify):
    ranked = sorted(candidates)
    if not diversify or len(ranked) <= MAX_STOPS:
        return [airport for _, _, airport in ranked[:MAX_STOPS]]

    def region(airport):
        return int((airport["lat"] + 90) // 8), int((airport["lon"] + 180) // 12)

    # Screenings can block a whole corridor. Keep half of the nearest-detour
    # choices and save remaining slots for airports in other regions.
    nearest = ranked[:MAX_STOPS // 2]
    regions = {region(a) for _, _, a in nearest}
    diverse, other = [], []
    for entry in ranked[len(nearest):]:
        cell = region(entry[2])
        if cell in regions:
            other.append(entry)
        else:
            regions.add(cell)
            diverse.append(entry)
    return [airport for _, _, airport in (nearest + diverse + other)[:MAX_STOPS]]


def _shortlist(candidates, diversify, classes):
    """Protect a small number of geographically ranked policy choices inside the existing cap."""
    if not classes or len(candidates) <= MAX_STOPS:
        return _ranked_stops(candidates, diversify)
    normal, fallback, preferred = [], [], []
    for entry in candidates:
        kind = classes.get(entry[1])
        if kind == "last_resort":
            fallback.append(entry)
        else:
            normal.append(entry)
            if kind == "preferred":
                preferred.append(entry)
    # Keep the normal search's nearest and diverse regions. Only reserve as
    # many slots as needed, returning unused capacity to the geographic list.
    reserved = sorted(preferred)[:MAX_STOPS // 6] + sorted(fallback)[:MAX_STOPS // 12]
    selected = {code: airport for _, code, airport in reserved}
    for group in (normal, fallback):
        for airport in _ranked_stops(group, diversify):
            if len(selected) == MAX_STOPS:
                break
            selected[airport["icao"]] = airport
    return list(selected.values())


def _segment_nm(point, start, end, distance):
    """Distance to a finite shorter great-circle arc, using PAC's spherical NM distances."""
    radius = 3440.065
    a, b, length = (distance(start, point) / radius, distance(end, point) / radius,
                    distance(start, end) / radius)
    # In the plane of the arc use start as the first axis and its forward
    # tangent as the second. Longitude never needs unwrapping, even at a pole.
    if 1e-10 < length < pi - 1e-10:
        x = cos(a)
        y = (cos(b) - x * cos(length)) / sin(length)
        if 0 <= atan2(y, x) <= length:
            return radius * acos(min(1, hypot(x, y)))
    return radius * min(a, b)


def _preferred_route(path, legs, stops, nodes, policy, distance, evaluate):
    """Replace one necessary stop. Never buy extra legs to accumulate preferences."""
    classes = policy["airports"]
    if any(classes.get(code) == "preferred" for code in path[1:-1]):
        return legs
    options = []
    for airport in stops:
        code = airport["icao"]
        if classes.get(code) != "preferred" or code in path:
            continue
        for i in range(1, len(path) - 1):
            proximity = min(_segment_nm(airport, nodes[path[j]], nodes[path[j + 1]], distance)
                            for j in (i - 1, i))
            if proximity <= policy["corridor_nm"] + 1e-4:  # spherical roundoff at zero cross-track distance
                options.append((proximity, path[:i] + (code,) + path[i + 1:]))

    def total(route, field):
        return sum(leg["estimate"][field] for leg in route)

    if not options:
        return legs
    max_nm, max_cost = technical_stops.ceilings(policy, total(legs, "distance_nm"), total(legs, "cost"))
    best, best_rank = legs, None
    for _, alternative in sorted(options):
        try:
            route = evaluate(alternative, max_nm, max_cost)
        except SearchLimit:
            break  # Retain a fully screened result even if optional work hits the shared cap.
        if route:
            rank = (total(route, "cost"), total(route, "block_min"), alternative)
            if best_rank is None or rank < best_rank:
                best, best_rank = route, rank
    return best


def find(origin, destination, airports, max_distance, max_legs, distance, leg, project, tail, cost_to_go,
         screen=None, policy=None, reference=None):
    """Find the cost reference in the bounded search and optionally substitute a stop.

    Each label carries projected utilization and its visited airports. Keep separate
    labels when a cheaper arrival uses more maintenance hours.
    """
    start, end = origin["icao"], destination["icao"]
    budget = max_distance * max_legs
    if distance(origin, destination) > budget:
        return None
    classes = policy["airports"] if policy and policy["enabled"] else {}
    candidates = []
    to_end = {end: 0}
    for airport in airports:
        code = airport["icao"]
        if code in (start, end):
            continue
        kind = classes.get(code)
        if kind == "prohibited" or (kind == "last_resort" and not policy["allow_last_resort"]):
            continue
        there = distance(airport, destination)
        traveled = distance(origin, airport)
        lower = traveled + there
        # Each side needs a whole number of legs. The combined mileage alone
        # gives scarce stop slots to airports that can never fit an itinerary.
        if ceil(traveled / max_distance) + ceil(there / max_distance) <= max_legs:
            candidates.append((lower, code, airport))
            to_end[code] = there
    stops = _shortlist(candidates, screen is not None, classes)
    nodes = {a["icao"]: a for a in [origin, destination, *stops]}

    @lru_cache(maxsize=None)
    def edge(a, b):
        return leg(nodes[a], nodes[b])

    @lru_cache(maxsize=None)
    def restrictions(a, b):
        if restrictions.cache_info().currsize >= MAX_SCREENED_EDGES:
            raise SearchLimit
        return screen(nodes[a], nodes[b])

    def evaluate(path, max_nm, max_cost):
        nonlocal expansions
        if expansions >= MAX_EXPANSIONS:
            raise SearchLimit
        expansions += 1
        pairs = list(zip(path, path[1:]))
        route = [edge(a, b) for a, b in pairs]
        if any(item is None for item in route):
            return None
        if (sum(item["estimate"]["distance_nm"] for item in route) > max_nm
                or sum(item["estimate"]["cost"] for item in route) > max_cost):
            return None
        state = tail
        for index, (a, b) in enumerate(pairs):
            state = project(state, nodes[b], route[index])
            if state is None or (b != end and state["status"] != "Available"):
                return None
            if screen is not None:
                cautions = restrictions(a, b)
                if cautions is None:
                    return None
                route[index] = {**route[index], "cautions": cautions}
        return tuple(route)

    # Defer every prefix containing a last-resort airport until all normal
    # prefixes have been processed. Reuse the entire normal prefix search.
    queue = [(False, 0, 0, 0, 0, (start,), (), tail)]
    labels = {}
    expansions = 0
    limited = len(candidates) > MAX_STOPS
    fixed_leg_cost = cost_to_go(0)
    while queue:
        fallback, _, cost, count, block, path, legs, state = heapq.heappop(queue)
        last = path[-1]
        # Assess airspace only when the route reaches the head of the cost queue.
        # A rejected prefix must never suppress a competing eligible route.
        if screen is not None and count:
            cautions = restrictions(path[-2], last)
            if cautions is None:
                continue
            legs = (*legs[:-1], {**legs[-1], "cautions": cautions})
        if last == end:
            if not classes:
                return legs
            if reference is not None:
                reference.update(itinerary=path, cost=cost,
                                 distance_nm=sum(item["estimate"]["distance_nm"] for item in legs))
            return _preferred_route(path, legs, stops, nodes, policy, distance, evaluate)
        if count == max_legs:
            continue
        if expansions >= MAX_EXPANSIONS:
            limited = True
            continue
        rank = (cost, block, path)
        hours = state["hours_since_heavy"]
        frontier = labels.setdefault((last, count), [])
        visited = frozenset(path)
        if any(old_rank <= rank and old_hours <= hours and old_visited <= visited
               for old_rank, old_hours, old_visited in frontier):
            continue
        frontier.append((rank, hours, visited))
        expansions += 1
        remaining = max_legs - count - 1
        for next_airport in [destination, *(stops if remaining else ())]:
            code = next_airport["icao"]
            if code in path or to_end[code] > remaining * max_distance:
                continue
            estimate = edge(last, code)
            if estimate is None:
                continue
            result = project(state, next_airport, estimate)
            if result is None or (code != end and result["status"] != "Available"):
                continue
            next_path = (*path, code)
            next_cost, next_block = cost + estimate["estimate"]["cost"], block + estimate["estimate"]["block_min"]
            # The current ferry cost model is affine in distance. Include the
            # minimum fixed charges imposed by range, allowing for rounding.
            hops = ceil(to_end[code] / max_distance)
            bound = max(0, cost_to_go(to_end[code]) + (hops - 1) * fixed_leg_cost - 8 * hops) if hops else 0
            deferred = fallback or (code != end and classes.get(code) == "last_resort")
            heapq.heappush(queue, (deferred, next_cost + bound, next_cost, count + 1,
                                   next_block, next_path, (*legs, estimate), result))
    if limited:
        raise SearchLimit
    return None
