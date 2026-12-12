"""Bounded search of eligible technical stops for Shop aircraft ferries."""
from functools import lru_cache
import heapq
from math import ceil
from threading import BoundedSemaphore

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


def find(origin, destination, airports, max_distance, max_legs, distance, leg, project, tail, cost_to_go, screen=None):
    """Return the lowest modeled cost found in a bounded geographical corridor.

    Each label carries projected utilization and its visited airports. Keep separate
    labels when a cheaper arrival uses more maintenance hours.
    """
    start, end = origin["icao"], destination["icao"]
    budget = max_distance * max_legs
    if distance(origin, destination) > budget:
        return None
    candidates = []
    to_end = {end: 0}
    for airport in airports:
        code = airport["icao"]
        if code in (start, end):
            continue
        there = distance(airport, destination)
        traveled = distance(origin, airport)
        lower = traveled + there
        # Each side needs a whole number of legs. The combined mileage alone
        # gives scarce stop slots to airports that can never fit an itinerary.
        if ceil(traveled / max_distance) + ceil(there / max_distance) <= max_legs:
            candidates.append((lower, code, airport))
            to_end[code] = there
    stops = _ranked_stops(candidates, diversify=screen is not None)
    nodes = {a["icao"]: a for a in [origin, destination, *stops]}

    @lru_cache(maxsize=None)
    def edge(a, b):
        return leg(nodes[a], nodes[b])

    @lru_cache(maxsize=None)
    def restrictions(a, b):
        if restrictions.cache_info().currsize >= MAX_SCREENED_EDGES:
            raise SearchLimit
        return screen(nodes[a], nodes[b])

    queue = [(0, 0, 0, 0, (start,), (), tail)]
    labels = {}
    expansions = 0
    limited = len(candidates) > MAX_STOPS
    fixed_leg_cost = cost_to_go(0)
    while queue:
        _, cost, count, block, path, legs, state = heapq.heappop(queue)
        last = path[-1]
        # Assess airspace only when the route reaches the head of the cost queue.
        # A rejected prefix must never suppress a competing eligible route.
        if screen is not None and count:
            cautions = restrictions(path[-2], last)
            if cautions is None:
                continue
            legs = (*legs[:-1], {**legs[-1], "cautions": cautions})
        if last == end:
            return legs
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
            heapq.heappush(queue, (next_cost + bound, next_cost, count + 1, next_block, next_path, (*legs, estimate), result))
    if limited:
        raise SearchLimit
    return None
