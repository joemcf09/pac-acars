"""Bounded search of eligible technical stops for Shop aircraft ferries."""
from functools import lru_cache
import heapq
from threading import BoundedSemaphore

DEFAULT_LEGS = 4
MAX_LEGS = 6
MAX_STOPS = 120
MAX_EXPANSIONS = 600
SEARCH_SLOTS = BoundedSemaphore(2)


def find(origin, destination, airports, max_distance, max_legs, distance, leg, project, tail, cost_to_go):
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
        lower = distance(origin, airport) + there
        if lower <= budget:
            candidates.append((lower, code, airport))
            to_end[code] = there
    stops = [a for _, _, a in sorted(candidates)[:MAX_STOPS]]
    nodes = {a["icao"]: a for a in [origin, destination, *stops]}

    @lru_cache(maxsize=None)
    def edge(a, b):
        return leg(nodes[a], nodes[b])

    queue = [(0, 0, 0, 0, (start,), (), tail)]
    labels = {}
    expansions = 0
    while queue:
        _, cost, count, block, path, legs, state = heapq.heappop(queue)
        last = path[-1]
        if last == end:
            return legs
        if count == max_legs or expansions >= MAX_EXPANSIONS:
            continue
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
            rank = (next_cost, next_block, next_path)
            hours = result["hours_since_heavy"]
            frontier = labels.setdefault((code, count + 1), [])
            visited = frozenset(next_path)
            if any(old_rank <= rank and old_hours <= hours and old_visited <= visited
                   for old_rank, old_hours, old_visited in frontier):
                continue
            frontier.append((rank, hours, visited))
            # The current ferry cost model is affine in distance with a positive
            # fixed charge per leg. Allow for per-line dollar rounding.
            bound = 0 if code == end else max(0, cost_to_go(to_end[code]) - 8 * remaining)
            heapq.heappush(queue, (next_cost + bound, next_cost, count + 1, next_block, next_path, (*legs, estimate), result))
    return None
