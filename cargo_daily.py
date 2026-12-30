"""Daily public-market demand. Existing reservation and intake code owns the freight."""
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import math
from random import Random
from statistics import median_low

import cargo_departures
import cargo_demand
import cargo_manifest
import cargo_markets
import cargo_network
import cargo_supply
import cargo_tariffs
import commodity_catalog
import schedule_operations
import cargo_orders
import warehouses

SETTING = "simplified_daily_cargo"
ORDINARY = "ordinary_cargo_enabled"
STRATEGIC = "strategic_cargo_enabled"
DAY = 86_400
MARKETS_PER_TICK = 24
TENDERS_PER_MARKET = 6
MIN_TENDER = 500


@dataclass(frozen=True)
class Market:
    origin: str
    destination: str
    route: dict
    capacities: dict
    reference: int
    schedule: tuple
    roll: float
    directional: float
    seasonal: float
    target: int


def enabled(settings):
    return settings.get("unified_persistent_cargo") is True and settings.get(SETTING) is True


def migrate(con):
    con.execute("""CREATE TABLE IF NOT EXISTS cargo_daily_markets (
        period INTEGER NOT NULL, origin TEXT NOT NULL, destination TEXT NOT NULL,
        reference_lbs INTEGER NOT NULL, roll REAL NOT NULL, directional REAL NOT NULL,
        seasonal REAL NOT NULL, target_lbs INTEGER NOT NULL, schedules TEXT NOT NULL,
        allowance_lbs REAL NOT NULL, generated_lbs REAL NOT NULL DEFAULT 0,
        generated_awbs INTEGER NOT NULL DEFAULT 0, available_lbs REAL NOT NULL,
        committed_lbs REAL NOT NULL, last_visit REAL NOT NULL, reason TEXT NOT NULL,
        PRIMARY KEY(period,origin,destination))""")
    con.execute("""CREATE INDEX IF NOT EXISTS cargo_daily_origin
        ON cargo_daily_markets(origin,destination,period DESC)""")


def publication(con, day):
    rows = con.execute(f"""SELECT s.id,s.service,s.leg,s.dep,s.origin,s.destination
        FROM soc_sector s JOIN soc_revision r ON r.service=s.service AND r.rev=s.rev
        WHERE s.service_day=? AND s.state='planned' AND r.state='published'
          AND NOT EXISTS (SELECT 1 FROM soc_cancellation c WHERE c.id=s.id)
          AND {schedule_operations.current_advanced_clause()}""", (day,))
    sectors, services = {}, defaultdict(list)
    for row in rows:
        sectors[row["id"]] = row
        services[row["service"], row["leg"]].append(row)
    return sectors, services


def opportunities(route, day, sectors, services):
    """Equivalent flexible services and distinct timed flights share physical leg keys."""
    path = route.get("rotation_path") or (route,)
    if "rotation_opportunities" in route:
        variants = {}
        for variant in route.get("rotation_paths", (path,)):
            variants.setdefault(tuple(leg["destination"]["icao"] for leg in variant), []).append(variant)
        for row in route["rotation_opportunities"]:
            if row["day"] != day or not row["published"]:
                continue
            codes = set(row["types"])
            matching = variants.get(tuple(row["path"]), ())
            for variant in matching:
                if not codes.intersection(variant[0]["aircraft"]):
                    continue
                stamps = []
                for index, key in enumerate(row["sectors"]):
                    actual = sectors.get(key)
                    stamps.append(actual["dep"] if actual else row["departure"] if index == 0 else None)
                yield tuple((leg["origin"]["icao"], leg["destination"]["icao"], stamp)
                            for leg, stamp in zip(variant, stamps, strict=True)), row["id"], codes, variant
        return
    if route.get("soc_basic") or route.get("cargo_legacy_available"):
        yield ((route["origin"]["icao"], route["destination"]["icao"], None),), route["id"], set(route["aircraft"]), path
        return
    for row in services.get(tuple(route.get("soc_ref") or ()), ()):
        yield ((row["origin"], row["destination"], row["dep"]),), row["id"], set(route["aircraft"]), path


def build(con, routes, fleet, config, now, payload_limit):
    """Plan a bounded market ledger from current publications, outside the SQLite writer."""
    period = int(now // DAY)
    date = datetime.fromtimestamp(period * DAY, timezone.utc).date()
    day = date.isoformat()
    sectors, services = publication(con, day)
    fields, overrides = config["fields"], config["overrides"]
    model = cargo_markets.DemandModel(config["participation"], date, season_factor=1 + fields["season_pct"] / 100)
    groups = defaultdict(dict)
    if fields["global_pct"] == 0 or model.excluded:
        return {}
    for route in sorted(routes, key=lambda item: item["id"]):
        if not cargo_orders.scheduled(route) or route.get("customer_ref") or route.get("contract_id") or not cargo_supply.public_export_route(route):
            continue
        origin, destination = (route[key]["icao"] for key in ("origin", "destination"))
        if origin == destination or not overrides.get(origin, {}).get("origin_pct", 100) or not overrides.get(destination, {}).get("dest_pct", 100):
            continue
        lane = model.lane(origin, destination, route)
        if not lane.participation:
            continue
        for key, identity, codes, physical in opportunities(route, day, sectors, services):
            info = groups[origin, destination].setdefault(key, (route, lane, {}, set()))
            reference_route = dict(route, rotation_path=physical, rotation_paths=[physical]) if "rotation_path" in route else route
            for code in sorted(codes & set(physical[0]["aircraft"])):
                if code in fleet and not fleet[code].get("retired"):
                    gross = cargo_orders.order_capacity(reference_route, code, fleet, payload_limit)
                    if gross > 0:
                        net = cargo_departures.net_capacity(reference_route, code, fleet, gross)
                        if net > 0:
                            previous = info[2].get(code)
                            if previous is None or net > previous[0]:
                                info[2][code] = (net, gross, reference_route)
            info[3].add(identity)

    # Count an overlapping Basic and timed publication once for the same
    # physical routing, while distinct timed departures add capacity.
    usage, ceilings, unique = defaultdict(float), defaultdict(float), {}
    for lane, offers in groups.items():
        timed = {tuple(leg[:2] for leg in key) for key in offers if key[0][2] is not None and offers[key][2]}
        unique[lane] = []
        for key, (route, demand, capacity, schedule) in sorted(offers.items(), key=lambda item: repr(item[0])):
            if not capacity or (key[0][2] is None and tuple(leg[:2] for leg in key) in timed):
                continue
            lift = median_low(sorted(value[0] for value in capacity.values()))
            unique[lane].append((key, route, demand, capacity, schedule, lift))
            for leg in key:
                usage[leg] += lift
                ceilings[leg] = max(ceilings[leg], lift)
    markets = {}
    for (origin, destination), offers in unique.items():
        if not offers:
            continue
        _, route, demand, _, _, _ = offers[0]
        ref = math.floor(sum(lift * min(ceilings[leg] / usage[leg] for leg in key)
                             for key, _, _, _, _, lift in offers))
        best = {}
        for _, _, _, capacity, _, _ in offers:
            for code, data in capacity.items():
                if code not in best or data[0] > best[code][0]:
                    best[code] = data
        domestic = route["origin"].get("country") and route["origin"]["country"] == route["destination"].get("country")
        base = fields["daily_domestic_pct" if domestic else "daily_international_pct"]
        variation = fields["daily_variation_pct"]
        roll = Random(f"PAC daily cargo v1|{period}|{origin}|{destination}").uniform(-variation, variation) + base
        direction = min(1.5, max(.5, demand.trade_factor)) if fields["daily_directional"] else 1
        seasonal = demand.seasonal_factor if fields["daily_seasonal"] else 1
        target = math.floor(ref * min(1, max(0, roll / 100 * direction * seasonal)))
        identities = sorted(set().union(*(item[4] for item in offers)))
        markets[origin, destination] = Market(origin, destination, route, best, ref, tuple(identities), roll, direction, seasonal, target)
    return markets


def stock(con, origin, routes, now):
    """Credit a shipment only to its final market at its current station."""
    ready, committed = defaultdict(float), defaultdict(float)
    rows = con.execute("""SELECT id,awb,booking_key,destination,status,gross_weight_lbs,pieces,data,
        claimed_by,claimed_until,reserved_booking_key,security_status FROM cargo_shipments
        WHERE current_station=? AND status IN ('AT_STATION','HELD_AT_STATION','BOOKED')""", (origin,))
    for row in rows:
        item = dict(row)
        data = item["data"] = cargo_network.shipment_data(row["data"])
        if data.get("non_commercial") or data.get("customer_ref") or cargo_manifest.problem(item):
            continue
        if not cargo_network.eligible_sector(routes, origin, row["destination"], row["destination"], data)[0]:
            continue
        if cargo_network.allocation_problem(con, item, {}):
            continue
        held = row["status"] == "BOOKED" or row["reserved_booking_key"] or (
            row["claimed_by"] and (row["claimed_until"] or 0) >= now)
        (committed if held else ready)[row["destination"]] += row["gross_weight_lbs"]
    return ready, committed


def eligible_rows(con, markets, period):
    existing = {(row["origin"], row["destination"]): row for row in con.execute(
        "SELECT * FROM cargo_daily_markets WHERE period=?", (period,))}
    candidates = [key for key in markets if key not in existing or
                  existing[key]["allowance_lbs"] - existing[key]["generated_lbs"] >= MIN_TENDER]
    return [(markets[key], existing.get(key)) for key in sorted(candidates, key=lambda key:
            (existing[key]["last_visit"] if key in existing else -1, key))[:MARKETS_PER_TICK]]


def replenish(con, markets, routes, fleet, pilot, settings, config, now):
    period = int(now // DAY)
    inventory, occupancy, created = {}, {}, 0
    selected = eligible_rows(con, markets, period)
    for market, previous in selected:
        origin, destination = market.origin, market.destination
        if origin not in inventory:
            inventory[origin] = stock(con, origin, routes, now)
            occupancy[origin] = warehouses.admission_inventory(con, origin)[origin][1]
        ready, committed = inventory[origin]
        credited = ready[destination] + committed[destination]
        key = period, origin, destination
        if previous is None:
            allowance = max(0, market.target - credited)
            con.execute("""INSERT INTO cargo_daily_markets VALUES
                (?,?,?,?,?,?,?,?,?,?,0,0,?,?,?,?)""",
                (*key, market.reference, market.roll, market.directional, market.seasonal, market.target,
                 json.dumps(market.schedule), allowance, ready[destination], committed[destination], now, "Pending"))
            consumed, target = 0, market.target
        else:
            allowance, consumed, target = (previous[key] for key in ("allowance_lbs", "generated_lbs", "target_lbs"))
        ceiling = warehouses.capacity(origin, config) * warehouses.admission_fraction(origin, config)
        available = min(allowance - consumed, target - credited)
        room = min(available, ceiling - occupancy[origin])
        admitted, count = 0, 0
        if available < MIN_TENDER:
            reason = "Daily allowance used or eligible stock meets target"
        elif room < MIN_TENDER:
            reason = "Warehouse admission limit"
        else:
            nominal = cargo_supply.typical_weight(
                cargo_supply.Market(destination, market.route, None, False, None, market.route), fleet)
            rng = Random(f"PAC daily tenders v1|{period}|{origin}|{destination}|{int(now // 60)}")
            reason = "No additional feasible whole AWB"
            for _ in range(TENDERS_PER_MARKET):
                if room - admitted < MIN_TENDER:
                    reason = "Daily allowance or warehouse headroom used"
                    break
                size = min(room - admitted, max(MIN_TENDER, nominal * rng.uniform(.55, 1.65)))
                code = rng.choice(sorted(market.capacities))
                _, gross, source = market.capacities[code]
                route = dict(source, aircraft=[code], payload_lbs=round(size * 2.2))

                def admit(shipment, units, _onward):
                    return (not shipment.get("non_commercial") and
                            shipment["weight_lbs"] <= room - admitted and
                            cargo_orders.can_load_order(source, fleet, pilot, now, shipment, units,
                                lambda _route, _code: gross))

                prepared = []
                cargo_orders.make_order(con, route, fleet, pilot, rng, now, admission=admit,
                    config=config, target_weight=size, maximum_lbs=room - admitted,
                    commodity_mix=commodity_catalog.enabled(settings), revised_tariff=cargo_tariffs.enabled(settings),
                    payload_limit=lambda _route, _code: gross, revised_allocation=True, prepared=prepared)
                for data, receipt in prepared:
                    source_label = "daily_scheduled"
                    data["generation_source"] = receipt["generation_source"] = source_label
                    data["generation_period"] = receipt["generation_period"] = period
                    cargo_orders.receive_order(con, origin, data, receipt, now, revised_tariff=cargo_tariffs.enabled(settings))
                    admitted += data["weight_lbs"]
                    count += 1
            if count and reason == "No additional feasible whole AWB":
                reason = "Bounded tender visit completed"
        occupancy[origin] += admitted
        ready[destination] += admitted
        con.execute("""UPDATE cargo_daily_markets SET generated_lbs=generated_lbs+?, generated_awbs=generated_awbs+?,
            available_lbs=?, committed_lbs=?, last_visit=?, reason=? WHERE period=? AND origin=? AND destination=?""",
            (admitted, count, ready[destination], committed[destination], now, reason, *key))
        created += count
    return {"created": created, "markets_visited": len(selected)}


def market_state(con, origin, destination, now):
    row = con.execute("""SELECT * FROM cargo_daily_markets WHERE period=? AND origin=? AND destination=?""",
                      (int(now // DAY), origin, destination)).fetchone()
    if not row:
        return None
    state = dict(row)
    state["schedules"] = json.loads(state["schedules"])
    state["remaining_lbs"] = max(0, state["allowance_lbs"] - state["generated_lbs"])
    return state
