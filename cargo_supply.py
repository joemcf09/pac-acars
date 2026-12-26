"""Commercial market selection and tender rates for the existing cargo-order tick."""
from collections import Counter, defaultdict
from dataclasses import dataclass
from functools import lru_cache
import json
import math

import cargo_demand
import cargo_network
import schedule_operations
from sim_sources import gc_distance_nm
import shipments
import warehouses

# Incidental tenders remain available on commercial lanes with no dated or
# recently completed service. Established lanes use the route's freight profile.
LB_PER_SCORE_DAY = 1_200
PROFILE_TENDER_SCALE = 2.60
CONNECTION_FACTOR = .25
RECURRING_CONNECTION_FACTOR = .60
MAX_CONNECTING_MARKETS = 24
ROAD_FACTOR = .12
MAX_DETOUR = 1.45
SERVICE_DAYS = 14
DAY = 86_400
# The DC-02 Anchorage weight includes transit and Alaska distribution. Discount
# its local commercial endpoint only on markets outside Alaska.
ANCHORAGE_LOCAL_FACTOR = .35


@dataclass(frozen=True)
class Market:
    final: str
    first: dict
    onward: dict | None
    truck: bool
    customer_ref: str | None
    profile: dict

    @property
    def path(self):
        via = self.first["destination"]["icao"]
        return (via, self.final) if via != self.final else (via,)

    @property
    def transport_factor(self):
        return ROAD_FACTOR if self.truck else CONNECTION_FACTOR if self.onward else 1.0


def commercial_profile(cargo):
    return cargo and cargo.lower() not in {"general cargo", "general freight", "general cargo and empty ulds"}


def _route_key(route):
    # Prefer configured lane profiles over projected services without one.
    return (not route.get("payload_lbs"), route["id"],
            route.get("cargo") or "", tuple(route["aircraft"]))


class Network:
    """One scheduled edge per sector and customer. Inspect at most one extra leg."""
    def __init__(self, routes, recurring):
        lookup = cargo_demand.load_policy()
        self.recurring = recurring
        self.edges = defaultdict(dict)
        self.airports = {}
        regional = defaultdict(Counter)
        for route in sorted(routes, key=lambda r: r["id"]):
            if not (route.get("category") == "Scheduled" and route.get("aircraft") and not route.get("contract_id")
                    and cargo_demand.market_freight(route)) or (lookup and route["id"] in lookup.protected_routes):
                continue
            a, b = route["origin"], route["destination"]
            origin, dest = a["icao"], b["icao"]
            if origin == dest:
                continue
            self.airports.update({origin: a, dest: b})
            key = (dest, route.get("customer_ref"))
            previous = self.edges[origin].get(key)
            if not previous or _route_key(route) < _route_key(previous):
                self.edges[origin][key] = route
        self.regions = {code: cargo_demand.market_region(code) for code in self.airports}
        for origin, edges in self.edges.items():
            for (dest, ref), route in edges.items():
                if not ref and route.get("payload_lbs") and commercial_profile(route.get("cargo")):
                    regional[self.regions[origin], self.regions[dest]][route["cargo"]] += 1
        self.regional = {pair: min(counts, key=lambda cargo: (-counts[cargo], cargo))
                         for pair, counts in regional.items()}
        self.road = defaultdict(list)
        # Limit new road tenders to short domestic corridors on the contiguous
        # US mainland. Existing explicit RFS consignments retain their routing.
        mainland = [code for code in sorted(self.airports) if code.startswith("K")
                    and code not in {"KACK", "KMVY", "KAVX", "KORS", "KFHR"}]
        for i, a in enumerate(mainland):
            for b in mainland[i+1:]:
                if self.distance(a, b) <= cargo_network.NEAR_NM:
                    self.road[a].append(b)
                    self.road[b].append(a)
        self._markets = {}
        self.gateways = shipments.PAC_HUBS | {
            code for code in self.airports if len(self.edges.get(code, ())) >= 12
        }

    def distance(self, a, b):
        start, finish = self.airports[a], self.airports[b]
        return gc_distance_nm(start["lat"], start["lon"], finish["lat"], finish["lon"])

    def _profile(self, origin, final, first, ref):
        if not ref and origin == "PANC" and final.startswith(("K", "C")):
            # Existing southbound trunk profiles often describe inbound Asia
            # freight continuing via ANC. Its local mainland market is distinct.
            return dict(first, cargo="Alaska seafood and general freight", priority="Standard")
        if ref or (commercial_profile(first.get("cargo")) and
                   self.regions[first["destination"]["icao"]] == self.regions[final]):
            return first
        exports = [r for (dest, customer), r in self.edges[origin].items() if not customer
                   and self.regions[dest] == self.regions[final] and r.get("payload_lbs")
                   and commercial_profile(r.get("cargo"))]
        if exports:
            final_country = self.airports[final].get("country")
            return min(exports, key=lambda r: (r["destination"].get("country") != final_country, _route_key(r)))
        cargo = self.regional.get((self.regions[origin], self.regions[final]), "General freight")
        return dict(first, cargo=cargo, priority="Standard")

    def markets(self, origin):
        if origin in self._markets:
            return self._markets[origin]
        candidates = {}

        def offer(final, ref, first, onward=None, *, truck=False):
            if final == origin:
                return
            via = first["destination"]["icao"]
            cost = first["distance_nm"]
            if final != via:
                cost += onward["distance_nm"] if onward else self.distance(via, final)
                if cost > self.distance(origin, final) * MAX_DETOUR:
                    return
            supported = (origin, via, ref) in self.recurring and (not onward or (via, final, None) in self.recurring)
            order = (not supported, final != via, truck, cost, via, first["id"])
            previous = candidates.get((final, ref))
            if not previous or order < previous[0]:
                candidates[final, ref] = (order, Market(final, first, onward, truck, ref,
                                                        self._profile(origin, final, first, ref)))

        for (via, ref), first in self.edges.get(origin, {}).items():
            offer(via, ref, first)
            # A dedicated service originates its customer's orders on the
            # advertised market. Its inventory can still use pooled lift.
            if ref:
                continue
            if via in self.gateways:
                for (final, next_ref), onward in self.edges.get(via, {}).items():
                    if not next_ref:
                        offer(final, ref, first, onward)
            for final in self.road.get(via, ()):
                offer(final, ref, first, truck=True)
        result = tuple(value[1] for _, value in sorted(candidates.items(), key=lambda item: (item[0][0], item[0][1] or "")))
        self._markets[origin] = result
        return result


@lru_cache(maxsize=6)
def _network(fingerprint, reference_revision, recurring):
    return Network(json.loads(fingerprint), recurring)


def network(routes, *, recurring=frozenset()):
    policy = cargo_demand.load_policy()
    return _network(json.dumps(routes, sort_keys=True, separators=(",", ":")), policy.revision if policy else None,
                    recurring)


def score(model, market):
    """Only origin and final delivery point contribute to the commercial score."""
    origin = market.first["origin"]["icao"]
    final = market.onward["destination"] if market.onward else {"icao": market.final}
    return model.lane(origin, market.final, None if market.customer_ref else dict(market.profile, destination=final))


def local_factor(origin, final):
    other = final if origin == "PANC" else origin if final == "PANC" else None
    return ANCHORAGE_LOCAL_FACTOR if other and not other.startswith("PA") else 1.0


def published_frequencies(con, now):
    """Scheduled departures per day, without considering bookings or freight."""
    rows = con.execute(f"""SELECT s.origin,s.destination,json_extract(r.terms,'$.customer_ref') AS customer,
            COUNT(DISTINCT s.dep) AS departures
        FROM soc_sector s JOIN soc_revision r ON r.service=s.service AND r.rev=s.rev
        WHERE s.dep>=? AND s.dep<? AND s.state='planned' AND r.state='published'
        AND COALESCE(json_extract(r.terms,'$.contract_id'),'')=''
        AND NOT EXISTS (SELECT 1 FROM soc_cancellation c WHERE c.id=s.id)
        AND {schedule_operations.current_advanced_clause()}
        GROUP BY s.origin,s.destination,customer""", (now, now + SERVICE_DAYS * DAY))
    return {(row['origin'], row['destination'], row['customer']): row['departures'] / SERVICE_DAYS for row in rows}


def service_frequency(reputation, published, now):
    # Published dates establish a prior. Completed flights establish observed
    # frequency, including empty flights. Count the strongest evidence once.
    flights = reputation.get("service_flights", 0)
    age = max(0, (now - reputation.get("service_last", now)) / DAY)
    observed = flights / SERVICE_DAYS * max(0, 1 - max(0, age - 2) / 12)
    return min(3, max(.55 * published, observed))


def service_quality(reputation):
    return min(1.15, max(.55, reputation.get("score", 70) / 70))


def recurring_legs(reputations, published, now):
    """A regularly offered or flown path outranks an occasional catalogue path."""
    recurring = {(a, b, None) for (a, b), record in reputations.items()
                 if service_frequency(record, 0, now) >= .20}
    return frozenset(recurring | {leg for leg, frequency in published.items() if frequency >= 2/7})


def pressure(station, pounds):
    # Keep routine staging space usable while tapering tenders more sharply
    # as the shed approaches the existing 85% embargo.
    fraction = max(0, pounds) / (warehouses.capacity(station) * .85)
    return max(0, 1 - fraction ** 1.6)


def typical_weight(market, fleet):
    def capacity(route):
        return min(fleet[code]["max_payload_lbs"] for code in route["aircraft"])

    ceiling = capacity(market.first)
    if market.onward:
        ceiling = min(ceiling, capacity(market.onward))
    nominal = market.profile.get("payload_lbs") or ceiling * .4
    return min(9_000, ceiling * .25, max(650, nominal * .085))


def nominal_weight(route, fleet):
    if route.get("payload_lbs"):
        return route["payload_lbs"]
    return .45 * min(fleet[code]["max_payload_lbs"] for code in route["aircraft"])


def profile_weight(market, fleet):
    profile = nominal_weight(market.profile, fleet)
    if market.onward:
        return min(profile, nominal_weight(market.first, fleet), nominal_weight(market.onward, fleet))
    return profile


def waiting_by_sector(con):
    """Count native orders waiting for the same physical outbound sector."""
    rows = con.execute("""SELECT current_station AS origin,
            CASE WHEN current_station=origin AND json_valid(data) THEN COALESCE(
                json_extract(data,'$.connection'),json_extract(data,'$.truck_from'),destination)
            ELSE destination END AS onward,
            SUM(gross_weight_lbs) AS pounds
        FROM cargo_shipments WHERE status IN ('AT_STATION','HELD_AT_STATION')
            AND reserved_booking_key IS NULL AND booking_key LIKE 'ORDER:%'
        GROUP BY current_station,onward""")
    return {(row["origin"], row["onward"]): row["pounds"] for row in rows}


def queue_pressure(route, waiting, fleet, frequency):
    # A queue of about one commercial departure is normal. When the same lane
    # has accumulated more, incoming orders should leave room for other markets.
    reference = nominal_weight(route, fleet) * max(1, frequency)
    return (reference / max(reference, waiting)) ** 2


def tender_rate(model, market, reputations, occupied, now, scale, fleet, published, waiting=0):
    """Expected local pounds/day. A transfer airport contributes only lift and warehouse pressure."""
    demand = score(model, market)
    origin = demand.origin.icao
    dep = origin
    first_frequency = frequency = 3
    quality = 1.15
    for destination in market.path[:1] if market.truck else market.path:
        observed = reputations.get((dep, destination), {})
        planned = published.get((dep, destination, market.customer_ref), 0)
        observed_frequency = service_frequency(observed, planned, now)
        if dep == origin:
            first_frequency = observed_frequency
        frequency = min(frequency, observed_frequency)
        quality = min(quality, service_quality(observed))
        dep = destination
    handling = pressure(market.path[0], occupied.get(market.path[0], (0, 0))[1]) if market.onward else 1
    # DC-02's directional trade and participation apply in full. Square-root
    # airport significance moderates the spread when the route has already
    # been sized for its commercial market by the catalogue.
    significance = math.sqrt(demand.origin.weight * demand.destination.weight / .45)
    commercial = significance * demand.trade_factor * demand.participation * demand.seasonal_factor
    profiled = PROFILE_TENDER_SCALE * profile_weight(market, fleet) * frequency * commercial
    profiled *= RECURRING_CONNECTION_FACTOR if market.onward else market.transport_factor
    baseline = LB_PER_SCORE_DAY * demand.weight * market.transport_factor
    queue = queue_pressure(market.first, waiting, fleet, first_frequency)
    rate = (baseline + profiled) * local_factor(origin, market.final) * quality * handling * queue * scale
    return demand, rate


def shared_frequencies(choices):
    """Dedicated and pooled service share the strongest available OD tender budget."""
    total = defaultdict(float)
    ceiling = defaultdict(float)
    for market, _, _, rate in choices:
        total[market.final] += rate
        ceiling[market.final] = max(ceiling[market.final], rate)
    return [rate / target * ceiling[market.final] / total[market.final]
            for market, _, target, rate in choices]
