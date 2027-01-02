"""Commercial market selection and tender rates for the existing cargo-order tick."""
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from functools import lru_cache
import json
import math

import cargo_demand
import cargo_management
import warehouse_pressure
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
MAX_EXPORT_MARKETS_PER_REGION = 16
EXPORT_GATEWAYS = {"PANC", "KLAX", "KCVG", "KMIA"}
ROAD_FACTOR = .12
MAX_DETOUR = cargo_network.MAX_DETOUR
SERVICE_DAYS = 14
AVAILABILITY_SETTING = "cargo_schedule_availability_enabled"
ALLOCATION_SETTING = "cargo_revised_allocation_enabled"
DAY = 86_400
# The DC-02 Anchorage weight includes transit and Alaska distribution. Discount
# its local commercial endpoint only on markets outside Alaska.
ANCHORAGE_LOCAL_FACTOR = .35


def allocation_enabled(settings):
    return bool(settings and settings.get("unified_persistent_cargo") is True and settings.get(ALLOCATION_SETTING) is True)


def availability_enabled(settings):
    return settings.get(AVAILABILITY_SETTING) is True


@dataclass(frozen=True)
class Market:
    final: str
    first: dict
    onward: dict | None
    truck: bool
    customer_ref: str | None
    profile: dict
    distribution: dict | None = None

    @property
    def legs(self):
        return tuple(route for route in (self.first, self.onward, self.distribution) if route is not None)

    @property
    def path(self):
        if self.distribution:
            return tuple(route["destination"]["icao"] for route in self.legs)
        via = self.first["destination"]["icao"]
        return (via, self.final) if via != self.final else (via,)

    @property
    def transport_factor(self):
        return ROAD_FACTOR if self.truck else CONNECTION_FACTOR if self.onward else 1.0


def commercial_profile(cargo):
    return cargo and cargo.lower() not in {"general cargo", "general freight", "general cargo and empty ulds"}


def _route_key(route):
    # Prefer configured lane profiles over projected services without one.
    return (not bool(route.get("rotation_opportunities")), not route.get("payload_lbs"), route["id"],
            route.get("cargo") or "", tuple(route["aircraft"]))


def public_export_route(route):
    return not any(route.get(tag) for tag in ("contract", "campaign_id", "fixed_consignment"))


class Network:
    """One commercial edge per sector and customer, with feasible equipment alternatives."""
    def __init__(self, routes, recurring, revised_allocation=False):
        lookup = cargo_demand.load_policy()
        self.edges = defaultdict(dict)
        self.alternatives = defaultdict(list)
        daily = set()
        self.schedule_independent = any(route.get(AVAILABILITY_SETTING) is True for route in routes)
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
            lane = origin, *key
            self.alternatives[lane].append(route)
            if route.get("rotation_daily_available", route.get("soc_basic")) or route.get("cargo_legacy_available"):
                daily.add(lane)
            previous = self.edges[origin].get(key)
            if not previous or _route_key(route) < _route_key(previous):
                self.edges[origin][key] = route
        for alternatives in self.alternatives.values():
            alternatives.sort(key=_route_key)
        self.daily = frozenset(daily)
        self.recurring = recurring
        self.revised_allocation = revised_allocation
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
        self._export_markets = {}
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

    def markets(self, origin, *, feasible=None):
        if origin not in self._markets:
            self._markets[origin] = self._market_paths(origin)
        chosen = []
        for options in self._markets[origin].values():
            usable = [(rank, candidate) for rank, market in options
                      if (candidate := self._usable_market(market, feasible)) is not None]
            if not usable:
                continue
            through = [market for _, market in usable if len(market.first.get("rotation_path", ())) > 1 and not market.onward and not market.truck]
            def preference(choice):
                rank, market = choice
                return (any(market.onward and market.path == tuple(leg["destination"]["icao"] for leg in direct.first["rotation_path"])
                            for direct in through), rank)
            chosen.append(min(usable, key=preference)[1])
        return tuple(chosen)

    def _usable_market(self, market, feasible, *, public_only=False):
        if feasible is None:
            return market
        legs = []
        for route in market.legs:
            lane = (route["origin"]["icao"], route["destination"]["icao"], route.get("customer_ref"))
            selected = next((option for option in self.alternatives[lane]
                             if (not public_only or public_export_route(option)) and feasible(option)), None)
            if selected is None:
                return None
            legs.append(selected)
        first, onward, distribution = (*legs, None, None)[:3]
        return replace(market, first=first, onward=onward, distribution=distribution)

    def _market_paths(self, origin):
        candidates = defaultdict(list)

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
            candidates[final, ref].append((order, Market(final, first, onward, truck, ref,
                                                           self._profile(origin, final, first, ref))))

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
        return dict(sorted(candidates.items(), key=lambda item: (item[0][0], item[0][1] or "")))

    def export_paths(self, origin, preferred=()):
        """Get the ranked published topology before checking effective lift."""
        key = origin, tuple(preferred)
        if key not in self._export_markets:
            self._export_markets[key] = self._export_paths(origin, preferred)
        return self._export_markets[key]

    def export_markets(self, origin, *, preferred=(), regions=None, feasible=None):
        """Choose a public, feasible path per commercial final destination."""
        available = []
        for final, options in self.export_paths(origin, preferred).items():
            if regions is not None and self.regions[final] not in regions:
                continue
            for _, market in options:
                if candidate := self._usable_market(market, feasible, public_only=True):
                    available.append(candidate)
                    break
        return tuple(available)

    def _export_paths(self, origin, preferred):
        options = defaultdict(list)
        gateways = self.export_gateways(preferred)
        origin_region = self.regions.get(origin)
        origin_country = self.airports.get(origin, {}).get("country")
        priorities = {code: index for index, code in enumerate(preferred)}

        def follow(station, legs, visited, distance, stops):
            for (final, customer), route in self.edges.get(station, {}).items():
                if customer or final in visited:
                    continue
                if not public_export_route(route):
                    route = next((option for option in self.alternatives[station, final, customer]
                                  if public_export_route(option)), None)
                    if route is None:
                        continue
                path = (*legs, route)
                cost = distance + route["distance_nm"]
                region = self.regions.get(final)
                overseas = region and (region != origin_region or self.airports[final].get("country") != origin_country)
                if overseas and (not legs or cost <= self.distance(origin, final)*MAX_DETOUR):
                    technical = tuple(sector["destination"]["icao"] for leg in path for sector in leg.get("rotation_path", ())[:-1])
                    preference = min((priorities.get(stop, len(preferred)) for stop in (*stops, *technical)), default=len(preferred))
                    rank = preference, len(path), cost, tuple(leg["id"] for leg in path)
                    first, onward, distribution = (*path, None, None)[:3]
                    options[final].append((rank, Market(final, first, onward, False, None,
                                                       self._profile(origin, final, first, None), distribution)))
                if len(path) < 3 and final in gateways:
                    follow(final, path, visited | {final}, cost, (*stops, final))

        if origin_region:
            follow(origin, (), {origin}, 0, ())
        return {final: sorted(options[final], key=lambda pair: pair[0]) for final in sorted(options)}

    def export_gateways(self, preferred):
        return self.gateways | EXPORT_GATEWAYS | set(preferred)


@lru_cache(maxsize=6)
def _network(fingerprint, reference_revision, recurring, revised_allocation):
    return Network(json.loads(fingerprint), recurring, revised_allocation)


def network(routes, *, recurring=frozenset(), revised_allocation=False):
    policy = cargo_demand.load_policy()
    return _network(json.dumps(routes, sort_keys=True, separators=(",", ":")), policy.revision if policy else None,
                    recurring, revised_allocation)


def score(model, market):
    """Only origin and final delivery point contribute to the commercial score."""
    origin = market.first["origin"]["icao"]
    last = market.distribution or market.onward
    final = last["destination"] if last else {"icao": market.final}
    return model.lane(origin, market.final, None if market.customer_ref else dict(market.profile, destination=final))


def local_factor(origin, final, factor=ANCHORAGE_LOCAL_FACTOR):
    other = final if origin == "PANC" else origin if final == "PANC" else None
    return factor if other and not other.startswith("PA") else 1.0


def published_frequencies(con, now, days=SERVICE_DAYS, *, routes=()):
    """Dated commercial departures per day, including distinct rotation occurrences."""
    covered = set()
    scheduled = defaultdict(set)
    end = now + days * DAY
    for route in routes:
        if not (opportunities := route.get("rotation_opportunities")):
            continue
        lane = route["origin"]["icao"], route["destination"]["icao"], route.get("customer_ref")
        for opportunity in opportunities:
            covered.update(opportunity["sectors"])
            departure = opportunity["departure"]
            if opportunity["published"] and departure is not None and now <= departure < end:
                scheduled[lane].add(opportunity["id"])
    rows = con.execute(f"""SELECT s.origin,s.destination,json_extract(r.terms,'$.customer_ref') AS customer,
            COUNT(DISTINCT s.dep) AS departures
        FROM soc_sector s JOIN soc_revision r ON r.service=s.service AND r.rev=s.rev
        WHERE s.dep>=? AND s.dep<? AND s.state='planned' AND r.state='published'
        AND COALESCE(json_extract(r.terms,'$.contract_id'),'')=''
        AND NOT EXISTS (SELECT 1 FROM soc_cancellation c WHERE c.id=s.id)
        AND s.id NOT IN (SELECT value FROM json_each(?))
        AND {schedule_operations.current_advanced_clause()}
        GROUP BY s.origin,s.destination,customer""", (now, end, json.dumps(sorted(covered))))
    counts = {(row["origin"], row["destination"], row["customer"]): row["departures"] for row in rows}
    for lane, identities in scheduled.items():
        counts[lane] = counts.get(lane, 0) + len(identities)
    return {lane: count / days for lane, count in counts.items()}


def service_frequency(reputation, published, now, fields=None):
    # Published dates establish a prior. Completed flights establish observed
    # frequency, including empty flights. Count the strongest evidence once.
    flights = reputation.get("service_flights", 0)
    age = max(0, (now - reputation.get("service_last", now)) / DAY)
    history = fields["history_days"] if fields else SERVICE_DAYS
    grace = fields["grace_days"] if fields else 2
    decay = fields["decay_days"] if fields else 12
    observed = flights / history * max(0, 1 - max(0, age - grace) / decay)
    if fields:
        return min(fields["service_ceiling"], max(fields["published_pct"] / 100 * published,
                                                  observed * fields["observed_pct"] / 100))
    return min(3, max(.55 * published, observed))


def service_quality(reputation, influence=1):
    quality = min(1.15, max(.55, reputation.get("score", 70) / 70))
    return 1 + (quality - 1) * influence if influence != 1 else quality


def recurring_legs(reputations, published, now, fields=None):
    """A regularly offered or flown path outranks an occasional catalogue path."""
    recurring = {(a, b, None) for (a, b), record in reputations.items()
                 if service_frequency(record, 0, now, fields) >= .20}
    return frozenset(recurring | {leg for leg, frequency in published.items() if frequency >= 2/7})


def pressure(station, pounds, config=None, *, native=False):
    if curve := warehouse_pressure.active_curve(config, station if native else None):
        return warehouses.native_pressure(station, pounds, config, curve)
    # Keep routine staging space usable while tapering tenders more sharply
    # as the shed approaches the existing 85% embargo.
    ceiling = warehouses.admission_fraction(station, config)
    power = config["fields"]["shed_power"] if config else 1.6
    fraction = max(0, pounds) / (warehouses.capacity(station, config) * ceiling)
    return max(0, 1 - fraction ** power)


def typical_weight(market, fleet):
    def capacity(route):
        return min(fleet[code]["max_payload_lbs"] for code in route["aircraft"])

    ceiling = capacity(market.first)
    if market.onward:
        ceiling = min(ceiling, capacity(market.onward))
    if market.distribution:
        ceiling = min(ceiling, capacity(market.distribution))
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


def waiting_by_sector(con, *, stations=None):
    """Count native orders waiting for the same physical outbound sector."""
    station_filter = "" if stations is None else " AND current_station IN (SELECT value FROM json_each(?))"
    params = () if stations is None else (json.dumps(sorted(stations)),)
    rows = con.execute("""SELECT current_station AS origin,
            CASE WHEN json_valid(data) THEN CASE
                WHEN current_station=origin THEN COALESCE(
                    json_extract(data,'$.connection'),json_extract(data,'$.truck_from'),destination)
                WHEN json_type(data,'$.organic_export_path')='array' OR json_type(data,'$.strategic_export_path')='array' THEN COALESCE((
                    SELECT json_extract(previous.json,'$[' || (previous.key+1) || ']')
                    FROM json_each(COALESCE(json_extract(data,'$.organic_export_path'),
                        json_extract(data,'$.strategic_export_path'))) previous
                    WHERE previous.value=current_station LIMIT 1
                ),destination)
                ELSE destination END
            ELSE destination END AS onward,
            SUM(gross_weight_lbs) AS pounds
        FROM cargo_shipments WHERE status IN ('AT_STATION','HELD_AT_STATION')
            AND reserved_booking_key IS NULL AND booking_key LIKE 'ORDER:%'""" + station_filter + """
        GROUP BY current_station,onward""", params)
    return {(row["origin"], row["onward"]): row["pounds"] for row in rows}


def achievable_queue_load(graph, fleet, payload_limit, reputations, published, now, fields):
    """Use one conservative dispatchable load and the existing service evidence."""
    if not getattr(graph, "schedule_independent", False) or payload_limit is None:
        return None

    @lru_cache(maxsize=None)
    def by_lane(origin, destination, customer):
        offers = graph.alternatives.get((origin, destination, customer), ())
        rooms = (payload_limit(offer, code) for offer in offers if customer or public_export_route(offer)
                 for code in offer["aircraft"] if code in fleet and not fleet[code].get("retired"))
        room = min((room for room in rooms if room > 0), default=0)
        # A flexible route can stage one feasible load. Only dated departures
        # and completed service add service evidence, using the strongest once.
        planned = published.get((origin, destination, customer), 0)
        frequency = service_frequency(reputations.get((origin, destination), {}), planned, now, fields)
        committed = {}
        for offer in offers:
            for asset, allocation in offer.get("rotation_commitments", {}).items():
                code = allocation["aircraft"]
                if code in fleet and not fleet[code].get("retired"):
                    lift = min(payload_limit(leg, code) for leg in allocation["sectors"])
                    committed[asset] = max(committed.get(asset, 0), lift)
        return max(room * max(1, frequency), sum(committed.values()))

    def queue_load(route):
        return by_lane(route["origin"]["icao"], route["destination"]["icao"], route.get("customer_ref"))

    return queue_load


def queue_pressure(route, waiting, fleet, frequency, fields=None, *, queue_load=None):
    # A queue of about one commercial departure is normal. When the same lane
    # has accumulated more, incoming orders should leave room for other markets.
    if not waiting:
        return 1.0
    reference = (queue_load(route) if queue_load else 0) or nominal_weight(route, fleet) * max(1, frequency)
    if fields:
        reference *= fields["queue_tolerance"]
    return (reference / max(reference, waiting)) ** (fields["queue_power"] if fields else 2)


def transfer_pressure(station, occupied, config):
    original = pressure(station, occupied.get(station, (0, 0))[1], config)
    influence = cargo_management.intermediate_influence(station, config)
    adjusted = original if influence == 100 else 1 - influence / 100 * (1-original)
    return original, influence, adjusted


def tender_rate(model, market, reputations, occupied, now, scale, fleet, published, waiting=0, config=None, *,
                explain=False, daily=frozenset(), queue_load=None):
    """Expected local pounds/day. Optionally explain the exact inputs and factors."""
    demand = score(model, market)
    origin = demand.origin.icao
    fields = config["fields"] if config else None
    frequency, quality = (fields["service_ceiling"] if fields else 3), 1.15
    first_frequency = frequency
    influence = fields["reputation_pct"] / 100 if fields else 1
    evidence = [] if explain else None
    dep = origin
    for destination in (market.path[:1] if market.truck else market.path):
        observed = reputations.get((dep, destination), {})
        lane = dep, destination, market.customer_ref
        planned = published.get(lane, 0)
        opportunity = service_frequency(observed, planned, now, fields)
        if dep == origin:
            first_frequency = opportunity
        frequency = min(frequency, opportunity)
        sector_quality = service_quality(observed, influence)
        quality = min(quality, sector_quality)
        if explain:
            evidence.append(dict(origin=dep, destination=destination, published_per_day=planned,
                                 completed=observed.get("service_flights", 0), last_completion=observed.get("service_last"),
                                 daily_available=lane in daily,
                                 effective_per_day=opportunity, reputation=observed.get("score"),
                                 reputation_factor=sector_quality))
        dep = destination
    intermediate = market.path[0] if market.onward else None
    original_handling, pressure_pct, handling = (
        transfer_pressure(intermediate, occupied, config) if intermediate else (1, 100, 1))
    significance = math.sqrt(demand.origin.weight * demand.destination.weight / .45)
    commercial = significance * demand.trade_factor * demand.participation * demand.seasonal_factor
    baseline_rate = fields["baseline"] if fields else LB_PER_SCORE_DAY
    profile_scale = fields["profile"] if fields else PROFILE_TENDER_SCALE
    baseline_transport = market.transport_factor
    profile_transport = RECURRING_CONNECTION_FACTOR if market.onward else baseline_transport
    if fields:
        if market.truck:
            profile_transport = baseline_transport = fields["road_pct"] / 100
        elif market.onward:
            baseline_transport, profile_transport = fields["connect_baseline_pct"] / 100, fields["connect_profile_pct"] / 100
    baseline = baseline_rate * demand.weight * baseline_transport
    profiled = profile_scale * profile_weight(market, fleet) * frequency * commercial
    profiled *= profile_transport
    queue = queue_pressure(market.first, waiting, fleet, first_frequency, fields, queue_load=queue_load)
    local = local_factor(origin, market.final, fields["anchorage_pct"] / 100 if fields else ANCHORAGE_LOCAL_FACTOR)
    rate = (baseline + profiled) * local * quality * handling * queue * scale
    if explain:
        return demand, rate, dict(baseline_lbs_day=baseline, profiled_lbs_day=profiled,
                                  queue_factor=queue, queue_lbs=waiting, transfer_shed_factor=handling,
                                  intermediate=intermediate, intermediate_pressure_pct=pressure_pct,
                                  original_transfer_shed_factor=original_handling,
                                  reputation_factor=quality, local_endpoint_factor=local, evidence=evidence,
                                  baseline_transport=baseline_transport, profile_transport=profile_transport)
    return demand, rate


def tender_choices(graph, model, origin, reputations, occupied, now, fleet, published, waiting, config, hubs, *,
                   queue_load=None, feasible=None):
    """The worker and preview use the same bounded origin portfolio."""
    choices, span_demand, span_capacity = [], defaultdict(float), {}
    for market in graph.markets(origin, feasible=feasible):
        queued = waiting.get((origin, market.path[0]), 0)
        scale = math.prod(cargo_management.market_adjustments(config, origin, market.final, hubs).values())
        through = bool(graph.revised_allocation and queue_load and len(market.first.get("rotation_path", ())) > 1)
        result = tender_rate(model, market, reputations, occupied, now, scale, fleet, published, queued, config,
                             daily=graph.daily, queue_load=queue_load, explain=through)
        demand, rate = result[:2]
        if rate > 0:
            span, uplift = None, 0
            if through:
                detail = result[2]
                span = market.path[0], market.customer_ref
                profile = detail["profiled_lbs_day"]
                uplift = rate * profile / (detail["baseline_lbs_day"] + profile)
                span_demand[span] += uplift
                span_capacity[span] = queue_load(market.first) * min(1, detail["evidence"][0]["effective_per_day"])
            choices.append((market, demand, typical_weight(market, fleet), rate, span, uplift))
    direct, connecting = [], []
    for market, demand, target, rate, span, uplift in choices:
        # A through dispatch offers one load shared by the commercial unload
        # market and its feeders. Retain incidental demand and relative weights.
        if uplift and span_demand[span] > span_capacity[span]:
            rate -= uplift * (1 - span_capacity[span] / span_demand[span])
        if rate > 0:
            (connecting if market.onward else direct).append((market, demand, target, rate))
    connecting.sort(key=lambda item: (-item[3], item[0].final))
    return direct + connecting[:MAX_CONNECTING_MARKETS]


def export_target(config, origin, hubs):
    row = config["overrides"].get(origin, {})
    fields = config["fields"]
    group = fields["hub_pct"] if origin in hubs else fields["station_pct"]
    # Pounds entered in Staff already represent the airport-wide target.
    return cargo_management.organic_export_target(row) * min(100, fields["global_pct"], group, row.get("origin_pct", 100)) / 100


def regional_budgets(total, shares, eligible, redistribute):
    """Keep unused shares uncaptured unless explicitly reassigned within this pool."""
    active = {region for region in eligible if shares.get(region, 0) > 0}
    if redistribute and active:
        denominator = sum(shares[region] for region in active)
        return {region: total * share / denominator if region in active else 0 for region, share in shares.items()}
    return {region: total * share / 100 for region, share in shares.items()}


def public_native_market(market):
    return not (market.customer_ref or any(market.profile.get(key) for key in (
        "contract", "contract_id", "campaign_id", "fixed_consignment")))


def standard_export_rates(graph, ordinary, reference, strategy, feasible):
    """Return ordinary pounds by choice and the comparable open-market opportunity."""
    unpressured = defaultdict(float)
    for (market, _, weight, _), frequency in zip(reference, shared_frequencies(reference)):
        if public_native_market(market) and all(feasible(leg) for leg in market.legs):
            unpressured[market.final, market.path] += frequency * weight
    by_region = defaultdict(float)
    for (final, _), rate in unpressured.items():
        by_region[graph.regions.get(final)] += rate
    standard = math.fsum(by_region.values())
    current = [frequency * row[2] for row, frequency in zip(ordinary, shared_frequencies(ordinary))]
    if strategy.get("organic_export_apply_standard"):
        budgets = regional_budgets(standard, strategy["organic_export_distribution"], by_region,
                                   strategy.get("organic_export_redistribute"))
        factors = {region: budgets.get(region, 0) / rate for region, rate in by_region.items() if rate}
        for index, (market, _, _, _) in enumerate(ordinary):
            if public_native_market(market):
                cap = unpressured.get((market.final, market.path), 0)
                current[index] = min(current[index], cap)*factors.get(graph.regions.get(market.final), 0)
        unpressured = {key: rate*factors.get(graph.regions.get(key[0]), 0) for key, rate in unpressured.items()}
    existing = defaultdict(float)
    for (final, _), rate in unpressured.items():
        existing[final] += rate
    return [rate / row[2] for row, rate in zip(ordinary, current)], existing, standard


def ordinary_export_credit(choices, rates, actual, *, visit_days, visit_limit, shed, remaining, feasible):
    """Credit admitted native pounds and the worker's feasible remaining ordinary intake."""
    expected_per_visit = math.fsum(rates) * visit_days
    share = min(shed, visit_limit/expected_per_visit) if expected_per_visit else 0
    credit = defaultdict(float, actual)
    for (market, _, weight, _), rate in zip(choices, rates):
        if rate and public_native_market(market) and all(feasible(leg) for leg in market.legs):
            credit[market.final] += weight * rate * share * remaining
    return credit


@dataclass
class StrategicPlan:
    choices: list
    supplemental_lbs_by_region: dict
    report: dict


def strategic_plan(graph, model, origin, occupied, waiting, config, fleet, target, ordinary, reference, feasible, *,
                   ordinary_credit=None, queue_load=None, path_details=None, opening_lbs=None):
    """Allocate gross-weight targets by commercial final region and market."""
    strategy = config["overrides"][origin]
    shares = strategy["organic_export_distribution"]
    preferred = strategy.get("organic_export_gateways", [])
    standard_rates, existing, standard = standard_export_rates(graph, ordinary, reference, strategy, feasible)
    if ordinary_credit is not None:
        existing = ordinary_credit
    candidates = defaultdict(list)
    fields = config["fields"]
    active_regions = {region for region, pct in shares.items() if pct and model.values[region]}
    for market in graph.export_markets(origin, preferred=preferred, regions=active_regions, feasible=feasible):
        demand = score(model, market)
        final_pct = config["overrides"].get(market.final, {}).get("dest_pct", 100)
        local = local_factor(origin, market.final, fields["anchorage_pct"] / 100)
        if not demand.participation or not final_pct or not local:
            continue
        routing = 1.4 if market.onward and not market.distribution else .8 if market.distribution else 1
        weight = demand.destination.weight * demand.trade_factor * demand.seasonal_factor * routing
        # An uplift can favor one endpoint within the region. It cannot enlarge the regional allocation.
        weight *= max(1, final_pct / 100)
        participation = min(1, final_pct / 100) * min(1, demand.participation) * local
        candidates[demand.destination.region].append((market, demand, weight, participation))

    nominal = regional_budgets(target, shares, candidates, False)
    budgets = regional_budgets(target, shares, candidates, strategy.get("organic_export_redistribute"))
    normal_by_region = defaultdict(float)
    for final, rate in existing.items():
        normal_by_region[graph.regions.get(final)] += rate
    choices, details, shortfall = [], {}, {}
    gateways = set()
    shed = pressure(origin, occupied.get(origin, (0, 0))[1] if opening_lbs is None else opening_lbs, config, native=True)
    for region, pct in shares.items():
        portfolio = sorted(candidates[region], key=lambda row: (-row[2], row[0].final))[:MAX_EXPORT_MARKETS_PER_REGION]
        denominator = math.fsum(weight for _, _, weight, _ in portfolio)
        allocated = [(market, demand, budgets[region]*weight/denominator*participation)
                     for market, demand, weight, participation in portfolio] if denominator else []
        gaps = [(market, demand, max(0, opportunity-existing[market.final])) for market,demand,opportunity in allocated]
        missing = math.fsum(gap for _, _, gap in gaps)
        offered = math.fsum(opportunity for _, _, opportunity in allocated)
        region_gap = max(0, offered - normal_by_region[region])
        share = min(region_gap, missing) / missing if missing else 0
        supplement, expected, before_origin = missing * share, 0, 0
        blocked_at_transfer, blocked_in_queue = 0, 0
        shortfall[region] = supplement
        for market,demand,gap in gaps:
            if market.onward:
                gateways.update(market.path[:-1])
            if not share or not gap:
                continue
            transfers = [(stop, transfer_pressure(stop, occupied, config)) for stop in market.path[:-1]]
            handling = math.prod(item[2] for _, item in transfers)
            queues = []
            for leg in market.legs:
                sector = leg["origin"]["icao"], leg["destination"]["icao"]
                waiting_lbs = waiting.get(sector, 0)
                queues.append((sector, waiting_lbs, queue_pressure(leg, waiting_lbs, fleet, 0, fields, queue_load=queue_load)))
            queue = math.prod(factor for _, _, factor in queues)
            offered_rate = gap * share
            after_transfer = offered_rate * handling
            rate = after_transfer * queue
            blocked_at_transfer += offered_rate - after_transfer
            blocked_in_queue += after_transfer - rate
            if path_details is not None:
                previous = offered_rate
                stops, sectors = [], []
                for stop, (original, influence, factor) in transfers:
                    stops.append(dict(station=stop, occupancy_lbs=occupied.get(stop, (0, 0))[1],
                                      unadjusted_factor=original, influence_pct=influence, factor=factor,
                                      restricted_lbs_day=previous*(1-factor)))
                    previous *= factor
                previous = after_transfer
                for sector, waiting_lbs, factor in queues:
                    sectors.append(dict(sector=sector, waiting_lbs=waiting_lbs, factor=factor,
                                        restricted_lbs_day=previous*(1-factor)))
                    previous *= factor
                path_details.append(dict(origin=origin, final=market.final, region=region, commercial_path=market.path,
                    technical_stops=[item["destination"]["icao"] for leg in market.legs
                                     for item in leg.get("rotation_path", ())[:-1]], first_equipment=market.first["aircraft"],
                    potential_lbs_day=offered_rate, after_transfers_lbs_day=after_transfer, after_queue_lbs_day=rate,
                    estimated_lbs_day=rate*shed, transfers=stops, queues=sectors))
            if rate:
                choices.append((market, demand, typical_weight(market, fleet), rate))
                before_origin += rate
                expected += rate * shed
        details[region] = dict(configured_pct=pct, nominal_lbs_day=nominal[region], allocated_lbs_day=budgets[region],
                               eligible_target_lbs_day=offered, eligible_existing_lbs_day=normal_by_region[region],
                               supplemental_lbs_day=supplement,
                               combined_lbs_day=normal_by_region[region]+supplement,
                               expected_supplemental_lbs_day=expected,
                               **({"origin_pressure_lbs_day": before_origin-expected}
                                  if warehouse_pressure.active_curve(config, origin) else {}),
                               queue_and_transfer_lbs_day=max(0, supplement-before_origin),
                               transfer_pressure_lbs_day=blocked_at_transfer, queue_pressure_lbs_day=blocked_in_queue,
                               uncaptured_lbs_day=max(0, budgets[region]-normal_by_region[region]-expected))
    return StrategicPlan(choices, shortfall, dict(
        configured_lbs_day=strategy["organic_export_lbs_day"], airport_lbs_day=target, standard_lbs_day=standard,
        standard_after_pressure_lbs_day=sum(rate*row[2]*shed for rate,row in zip(standard_rates, ordinary)),
        origin_shed_factor=shed, distribution=details, feasible_gateways=sorted(gateways), preferred_gateways=preferred))


def shared_frequencies(choices):
    """Dedicated and pooled service share the strongest available OD tender budget."""
    total = defaultdict(float)
    ceiling = defaultdict(float)
    for market, _, _, rate in choices:
        total[market.final] += rate
        ceiling[market.final] = max(ceiling[market.final], rate)
    return [rate / target * ceiling[market.final] / total[market.final]
            for market, _, target, rate in choices]
