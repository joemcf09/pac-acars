"""Daily public-market demand. Existing reservation and intake code owns the freight."""
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import math
from random import Random
from statistics import median
import time

import cargo_departures
import cargo_demand
import cargo_manifest
import cargo_management
import cargo_markets
import cargo_network
import cargo_supply
import cargo_tariffs
import commodity_catalog
import dispatch
import schedule_operations
import cargo_orders
import volume
import warehouses
import warehouse_pressure

SETTING = "simplified_daily_cargo"
ORDINARY = "ordinary_cargo_enabled"
STRATEGIC = "strategic_cargo_enabled"
DAY = 86_400
MIN_WHOLE_AWB_LBS = 100
PLAN_CPU_S = 10
PLAN_ELAPSED_S = 20
WRITER_S = 2.5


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
    factors: dict
    references: tuple
    next_departure: int | None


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
    if "diagnostics" not in {row[1] for row in con.execute("PRAGMA table_info(cargo_daily_markets)")}:
        con.execute("ALTER TABLE cargo_daily_markets ADD COLUMN diagnostics TEXT NOT NULL DEFAULT '{}'")


def publication_revision(con):
    return tuple(con.execute("""SELECT (SELECT MAX(id) FROM operational_programme_audit),
        (SELECT MAX(id) FROM soc_audit),(SELECT MAX(updated_at) FROM soc_rotation),
        (SELECT MAX(cancelled_at) FROM soc_cancellation),(SELECT changed_at FROM soc_operating_mode WHERE id=1)""").fetchone())


def publication(con, day):
    rows = con.execute(f"""SELECT s.id,s.service,s.leg,s.dep,s.origin,s.destination,
        COALESCE(json_extract(b.data,'$.aircraft'),o.aircraft) assigned
        FROM soc_sector s JOIN soc_revision r ON r.service=s.service AND r.rev=s.rev
        LEFT JOIN bookings b ON {schedule_operations.BOOKED_SECTOR}=s.id
        LEFT JOIN otto_flights o ON o.network='soc' AND o.source_id=s.id AND o.status IN ('Committed','Enroute','Settling')
        WHERE s.service_day=? AND s.state='planned' AND r.state='published'
          AND NOT EXISTS (SELECT 1 FROM soc_cancellation c WHERE c.id=s.id)
          AND {schedule_operations.current_advanced_clause()}""", (day,))
    services = defaultdict(list)
    for row in rows:
        services[row["service"], row["leg"]].append(row)
    return services


def flexible_assignments(con, period, sources=None):
    start, end = period*DAY, (period+1)*DAY
    assigned = defaultdict(list)
    query = """SELECT 'human:'||pilot_id||':'||requested_at AS id,
        COALESCE(json_extract(data,'$.mission.soc_basic.service'),json_extract(data,'$.mission.id')) source,
        json_extract(data,'$.aircraft') aircraft,NULL dep FROM bookings
        WHERE requested_at>=? AND requested_at<? AND json_extract(data,'$.airframe') IS NOT NULL
          AND json_extract(data,'$.mission.soc') IS NULL AND json_extract(data,'$.mission.soc_rotation') IS NULL
        UNION ALL SELECT 'otto:'||id,source_id,aircraft,out_at FROM otto_flights
        WHERE out_at>=? AND out_at<? AND loading_mode='commercial' AND network='legacy'
          AND status IN ('Committed','Enroute','Settling','Completed')"""
    args = (start, end, start, end)
    if sources is not None:
        query = f"SELECT * FROM ({query}) WHERE source IN (SELECT value FROM json_each(?))"
        args += (json.dumps(sorted(sources)),)
    for row in con.execute(query, args):
        assigned[row["source"]].append(row)
    return assigned


def opportunities(route, day, services, assignments):
    """Equivalent flexible services and distinct timed flights share physical leg keys."""
    path = route.get("rotation_path") or (route,)
    if "rotation_opportunities" in route:
        variants = {}
        for variant in route.get("rotation_paths", (path,)):
            variants.setdefault(tuple(leg["destination"]["icao"] for leg in variant), []).append(variant)
        for row in route["rotation_opportunities"]:
            if row["day"] != day or not (row["published"] or row.get("assigned")):
                continue
            codes = set(row["types"])
            matching = variants.get(tuple(row["path"]), ())
            for variant in matching:
                if not codes.intersection(variant[0]["aircraft"]):
                    continue
                # An explicit rotation and its physical sector identify one operation. A
                # distinct rotation using the same airway, clock or source can carry its own freight.
                keys = tuple((leg["origin"]["icao"], leg["destination"]["icao"], (row["id"], sector))
                             for leg, sector in zip(variant, row["sectors"], strict=True))
                yield keys, row["id"], codes, variant, row.get("assigned"), row["departure"]
        return
    if route.get("soc_basic") or route.get("cargo_legacy_available"):
        origin, destination = route["origin"]["icao"], route["destination"]["icao"]
        source = (route.get("soc_basic") or {}).get("service") or route["id"]
        committed = assignments.get(source, ())
        if not committed:
            yield ((origin, destination, None),), route["id"], set(route["aircraft"]), path, None, None
        for row in committed:
            yield ((origin, destination, row["id"]),), route["id"], set(route["aircraft"]), path, row["aircraft"], row["dep"]
        return
    for row in services.get(tuple(route.get("soc_ref") or ()), ()):
        yield ((row["origin"], row["destination"], row["id"]),), row["id"], set(route["aircraft"]), path, row["assigned"], row["dep"]


def build(con, routes, fleet, config, now, payload_limit):
    """Plan a bounded market ledger from current publications, outside the SQLite writer."""
    period = int(now // DAY)
    date = datetime.fromtimestamp(period * DAY, timezone.utc).date()
    day = date.isoformat()
    sources = {(route.get("soc_basic") or {}).get("service") or route["id"] for route in routes
               if (route.get("soc_basic") or route.get("cargo_legacy_available"))
               and "rotation_opportunities" not in route and cargo_orders.scheduled(route)
               and not route.get("customer_ref") and not route.get("contract_id")
               and cargo_supply.public_export_route(route)}
    services, assignments = publication(con, day), flexible_assignments(con, period, sources)
    fields = config["fields"]
    model = cargo_markets.DemandModel(config["participation"], date, season_factor=1 + fields["season_pct"] / 100)
    groups = defaultdict(dict)
    for route in sorted(routes, key=lambda item: item["id"]):
        if not cargo_orders.scheduled(route) or route.get("customer_ref") or route.get("contract_id") or not cargo_supply.public_export_route(route):
            continue
        origin, destination = (route[key]["icao"] for key in ("origin", "destination"))
        if origin == destination:
            continue
        lane = model.lane(origin, destination, route)
        for key, identity, codes, physical, assigned, departure in opportunities(route, day, services, assignments):
            info = groups[origin, destination].setdefault(key, (route, lane, {}, set(), assigned, departure))
            reference_route = dict(route, rotation_path=physical, rotation_paths=[physical]) if "rotation_path" in route else route
            densities = [(leg, volume.mission_density(leg, pool=dispatch.warehouse_commodity_pool(leg))) for leg in physical]
            for code in sorted(codes & set(physical[0]["aircraft"])):
                if code in fleet and not fleet[code].get("retired"):
                    gross = cargo_orders.order_capacity(reference_route, code, fleet, payload_limit)
                    if gross > 0:
                        net = min(cargo_departures.net_capacity(leg, code, fleet, gross, density=density)
                                  for leg, density in densities)
                        if net > 0:
                            previous = info[2].get(code)
                            if previous is None or net > previous[0]:
                                info[2][code] = (net, gross, reference_route)
            info[3].add(identity)

    usage, ceilings, unique = defaultdict(float), defaultdict(float), {}
    for lane, offers in groups.items():
        unique[lane] = []
        for key, (route, demand, capacity, schedule, assigned, departure) in sorted(offers.items(), key=lambda item: repr(item[0])):
            rationale, code = "No feasible aircraft", None
            if assigned:
                code = assigned if assigned in capacity else None
                rationale = "Assigned aircraft" if code else "Assigned aircraft has no feasible lift"
            elif len(capacity) == 1:
                code, = capacity
                rationale = "Published type" if len(route["aircraft"]) == 1 else "Only feasible type"
            elif capacity:
                midpoint = median(value[0] for value in capacity.values())
                code = min(capacity, key=lambda code: (abs(capacity[code][0] - midpoint), -capacity[code][0], code))
                rationale = "Feasible type nearest median; higher lift breaks ties"
            lift, gross, _ = capacity[code] if code else (0, 0, None)
            choice = dict(aircraft=code, net_lbs=lift, gross_lbs=gross, rationale=rationale,
                          path=[list(leg[:2]) for leg in key], schedules=sorted(schedule), departure=departure)
            unique[lane].append((key, route, demand, capacity if code else {}, schedule, lift, choice))
            for leg in key:
                usage[leg] += lift
                ceilings[leg] = max(ceilings[leg], lift)
    markets = {}
    for (origin, destination), offers in unique.items():
        if not offers:
            continue
        _, route, demand, _, _, _, _ = offers[0]
        ref = math.floor(sum(lift * min(ceilings[leg] / usage[leg] for leg in key)
                             for key, _, _, _, _, lift, _ in offers if lift))
        best = {}
        for _, _, _, capacity, _, _, choice in offers:
            for code, data in capacity.items():
                if choice["rationale"] == "Assigned aircraft" and code != choice["aircraft"]:
                    continue
                if code not in best or data[0] > best[code][0]:
                    best[code] = data
        roll, direction, seasonal, factors, target = target_for(config, period, route, demand, ref)
        identities = sorted(set().union(*(item[4] for item in offers)))
        references = tuple(item[-1] for item in offers)
        departure = min((item["departure"] for item in references if item["departure"] and item["departure"] >= now), default=None)
        markets[origin, destination] = Market(origin, destination, route, best, ref, tuple(identities), roll, direction,
                                              seasonal, target, factors, references, departure)
    return markets


def target_for(config, period, route, lane, reference):
    fields = config["fields"]
    origin, destination = (route[key]["icao"] for key in ("origin", "destination"))
    domestic = route["origin"].get("country") and route["origin"]["country"] == route["destination"].get("country")
    base = fields["daily_domestic_pct" if domestic else "daily_international_pct"]
    variation = fields["daily_variation_pct"]
    roll = Random(f"PAC daily cargo v1|{period}|{origin}|{destination}").uniform(-variation, variation) + base
    direction = min(1.5, max(.5, lane.trade_factor)) if fields["daily_directional"] else 1
    seasonal = lane.seasonal_factor if fields["daily_seasonal"] else 1
    factors = cargo_management.market_adjustments(config, origin, destination, cargo_orders.HUBS)
    factors["region"] = lane.participation
    target = math.floor(reference * min(1, max(0, roll / 100 * direction * seasonal * math.prod(factors.values()))))
    return roll, direction, seasonal, factors, target


def stock(con, origin, routes, now, *, destinations=None, accept=None, separate_strategic=False):
    """Credit a shipment only to its final market at its current station."""
    ready, committed = defaultdict(float), defaultdict(float)
    destination_filter = "" if destinations is None else "AND destination IN (SELECT value FROM json_each(?))"
    args = (origin,) if destinations is None else (origin, json.dumps(sorted(destinations)))
    rows = con.execute(f"""SELECT id,awb,booking_key,origin,destination,status,gross_weight_lbs,pieces,data,
        claimed_by,claimed_until,reserved_booking_key,security_status FROM cargo_shipments
        WHERE current_station=? AND status IN ('AT_STATION','HELD_AT_STATION','BOOKED')
        {destination_filter}""", args)
    for row in rows:
        item = dict(row)
        data = item["data"] = cargo_network.shipment_data(row["data"])
        if separate_strategic and (data.get("origin") or {}).get("icao") == origin and (
                data.get("generation_source") == "strategic_export" or isinstance(data.get("organic_export_path"), list)):
            continue
        if data.get("non_commercial") or data.get("customer_ref") or cargo_manifest.problem(item):
            continue
        if not cargo_network.eligible_sector(routes, origin, row["destination"], row["destination"], data)[0]:
            continue
        if cargo_network.allocation_problem(con, item, {}):
            continue
        if (row["reserved_booking_key"] or "").startswith("ROT:") and (data.get("origin") or {}).get("icao") != origin:
            continue
        held = row["status"] == "BOOKED" or row["reserved_booking_key"] or (
            row["claimed_by"] and (row["claimed_until"] or 0) >= now)
        if not held and accept and not accept(item):
            continue
        (committed if held else ready)[row["destination"]] += row["gross_weight_lbs"]
    return ready, committed


def eligible_rows(con, markets, period):
    existing = {(row["origin"], row["destination"]): row for row in con.execute(
        "SELECT * FROM cargo_daily_markets WHERE period=?", (period,))}
    candidates = [key for key, market in markets.items() if key not in existing or
                  existing[key]["allowance_lbs"] - existing[key]["generated_lbs"] >= MIN_WHOLE_AWB_LBS or
                  existing[key]["reference_lbs"] != market.reference or existing[key]["target_lbs"] != market.target]
    return [(markets[key], existing.get(key)) for key in sorted(candidates, key=lambda key:
            (existing[key]["last_visit"] if key in existing else -1,
             markets[key].next_departure or (period+1)*DAY, key))]


def queue_reference(markets):
    """Use the same feasible scheduled lift for the strategic queue and tender budget."""
    def load(route):
        market = markets.get((route["origin"]["icao"], route["destination"]["icao"]))
        return market.reference if market else 0

    return load


def plan_batch(con, markets, routes, fleet, pilot, settings, config, now, *, snapshot=None, requirements=None, selected=None):
    """Prepare whole tenders; a shared snapshot plans the complete bounded market window."""
    period = int(now // DAY)
    inventory, templates, batch = {}, {}, []
    selected = eligible_rows(con, markets, period) if selected is None else selected
    occupied = dict(snapshot) if snapshot is not None else warehouses.admission_inventory(con) if selected else {}
    opening_pressure = {}
    remaining_by_origin = defaultdict(set)
    for market, _ in selected:
        remaining_by_origin[market.origin].add(market.destination)
    curves = {origin: warehouse_pressure.active_curve(config, origin) for origin in remaining_by_origin}
    start, cpu = time.monotonic(), time.thread_time()

    def time_left():
        if snapshot is not None:
            return True  # Market count, outstanding pounds and whole-tender attempts bound the work.
        # Foreground loadsheets and settlement must not consume the stocker's CPU budget.
        return time.monotonic()-start < PLAN_ELAPSED_S and time.thread_time()-cpu < PLAN_CPU_S

    for market, previous in selected:
        if not time_left():
            break
        origin, destination = market.origin, market.destination
        if origin not in inventory:
            def usable(item):
                lane = markets[origin, item["destination"]]
                data = item["data"]
                if (code := data.get("daily_feasible_type")) in lane.capacities:
                    net, gross, _ = lane.capacities[code]
                    if data["weight_lbs"] <= net and data.get("daily_feasible_gross_lbs", gross+1) <= gross:
                        return True
                return any(cargo_orders.can_load_order(dict(source, aircraft=[code]), fleet, pilot, now, data,
                    data["unit_details"], lambda *_: gross, templates=templates, stored_item=item)
                    for code, (net, gross, source) in lane.capacities.items() if data["weight_lbs"] <= net)

            separate_strategic = (settings.get(STRATEGIC, True) and config["overrides"].get(origin, {}).get("organic_export_additional")
                                  and cargo_supply.export_target(config, origin, cargo_orders.HUBS))
            inventory[origin] = stock(con, origin, routes, now, destinations=remaining_by_origin[origin],
                                     accept=usable, separate_strategic=separate_strategic)
        ready, committed = inventory[origin]
        ready_lbs, committed_lbs = ready[destination], committed[destination]
        credited = ready_lbs + committed_lbs
        consumed = previous["generated_lbs"] if previous is not None else 0
        target = market.target
        if previous is None:
            allowance = max(0, target - credited)
        else:
            original = json.loads(previous["diagnostics"])
            old_credit = (original.get("initial_ready_lbs", 0) + original.get("initial_committed_lbs", 0)
                          if original else max(0, previous["target_lbs"]-previous["allowance_lbs"]))
            allowance = max(consumed, target - old_credit) if target != previous["target_lbs"] else previous["allowance_lbs"]
        curve = curves[origin]
        ceiling = warehouses.native_ceiling(origin, config, curve)
        available = min(allowance - consumed, target - credited)
        station_lbs = occupied.get(origin, (0, 0))[1]
        if curve:
            if origin not in opening_pressure:
                opening_pressure[origin] = warehouses.native_pressure(origin, station_lbs, config, curve)
            pressured = warehouse_pressure.daily_remaining(allowance, consumed, opening_pressure[origin])
        else:
            pressured = available
        room = min(available, pressured, ceiling - station_lbs)
        if requirements is not None and market.capacities and math.prod(market.factors.values()):
            eligible = min(available, pressured)
            if eligible >= MIN_WHOLE_AWB_LBS:
                requirements[origin] += eligible
        admitted, planned, attempts, rejects = 0, [], 0, Counter()
        if not market.capacities:
            reason = "No feasible aircraft"
        elif not math.prod(market.factors.values()):
            reason = "Disabled commercial participation"
        elif credited >= target:
            reason = "Committed stock meets target" if committed_lbs and ready_lbs < target else "Eligible stock meets target"
        elif available < MIN_WHOLE_AWB_LBS:
            reason = "Allowance complete" if available <= 0 else "Whole-AWB rounding"
        elif room < MIN_WHOLE_AWB_LBS:
            reason = "Warehouse pressure budget" if curve and pressured < MIN_WHOLE_AWB_LBS else "Warehouse admission limit"
        else:
            gross_expectation = median(gross for _, gross, _ in market.capacities.values())
            nominal = min(9000, max(MIN_WHOLE_AWB_LBS, gross_expectation * .10))
            rng = Random(f"PAC daily tenders v1|{period}|{origin}|{destination}|{int(now // cargo_orders.TICK_S)}")
            # The work allowance scales with pounds required. A second expected
            # set of tenders absorbs rejected cargo and normal weight variation.
            preferred = [item["aircraft"] for item in market.references if item["aircraft"] in market.capacities]
            failures, failure_budget, size_scale = 0, 2 + math.ceil(room / nominal), 1.0
            while (room-admitted >= MIN_WHOLE_AWB_LBS and time_left() and failures < failure_budget):
                attempts += 1
                size = min(room - admitted, max(MIN_WHOLE_AWB_LBS, size_scale * nominal * rng.uniform(.75, 1.25)))
                code = rng.choice(preferred)
                net, gross, source = market.capacities[code]
                route = dict(source, title=source.get("title") or f"{origin} to {destination}", aircraft=[code])

                def admit(shipment, units, _onward):
                    if shipment.get("non_commercial"):
                        rejects["Non-commercial equipment"] += 1
                        return False
                    if not cargo_orders.can_load_order(route, fleet, pilot, now, shipment, units,
                                                       lambda *_: gross, templates=templates):
                        rejects["Aircraft packing incompatibility"] += 1
                        rejects["measured_rejected_lbs"] += shipment["weight_lbs"]
                        return False
                    return True

                prepared = []
                rejected = sum(rejects.values())
                cargo_orders.make_order(con, route, fleet, pilot, rng, now, admission=admit, individual=True,
                    config=config, target_weight=size, maximum_lbs=min(room - admitted, net),
                    commodity_mix=commodity_catalog.enabled(settings), revised_tariff=cargo_tariffs.enabled(settings),
                    payload_limit=lambda _route, _code: gross, revised_allocation=True, prepared=prepared,
                    deterministic=snapshot is not None)
                if not prepared and rejected == sum(rejects.values()):
                    rejects["Tender failed before admission"] += 1
                if not prepared:
                    failures += 1
                    size_scale *= .7
                else:
                    size_scale = min(1.0, size_scale * 1.15)
                for data, receipt in prepared:
                    data["generation_source"] = receipt["generation_source"] = "daily_scheduled"
                    data["generation_period"] = receipt["generation_period"] = period
                    data.update(daily_feasible_type=code, daily_feasible_gross_lbs=gross)
                    admitted += data["weight_lbs"]
                    planned.append((data, receipt))
            if available <= admitted:
                reason = "Allowance complete"
            elif room-admitted < MIN_WHOLE_AWB_LBS:
                if curve and pressured == room and available-room >= MIN_WHOLE_AWB_LBS:
                    reason = "Warehouse pressure budget"
                else:
                    reason = "Warehouse admission limit" if available-room >= MIN_WHOLE_AWB_LBS else "Whole-AWB rounding"
            elif not time_left():
                reason = "Worker processing budget exhausted"
            else:
                reason = "AWB attempt failures"
        occupied[origin] = (0, station_lbs+admitted)
        batch.append((market, ready_lbs, committed_lbs, allowance, planned, attempts, rejects, reason))
    return batch, len(selected)


def replenish(con, markets, routes, fleet, pilot, settings, config, now, *, work=None, snapshot=None, check_writer=None, awbs=None):
    period = int(now // DAY)
    batch, queued = work if work is not None else plan_batch(con, markets, routes, fleet, pilot, settings, config, now)
    start = time.monotonic()
    occupancy, created, visited = {}, 0, 0
    curves = {}
    opening_pressure = {}
    airport_allowed = cargo_orders.stock_airport_filter(con, settings, now)
    onboard = warehouses.onboard_cargo(con) if batch and snapshot is None else {}
    for market, ready, committed, allowance, planned, attempts, rejects, reason in batch:
        if check_writer is not None:
            check_writer()
        elif time.monotonic()-start >= WRITER_S:
            break
        origin, destination = market.origin, market.destination
        key = period, origin, destination
        if origin not in occupancy:
            curve = curves[origin] = warehouse_pressure.active_curve(config, origin)
            occupancy[origin] = (snapshot.get(origin, (0, 0)) if snapshot is not None
                                 else warehouses.admission_inventory(con, origin, onboard=onboard)[origin])[1]
            if curve:
                opening_pressure[origin] = warehouses.native_pressure(origin, occupancy[origin], config, curve)
        curve = curves[origin]
        ceiling = warehouses.native_ceiling(origin, config, curve)
        if airport_allowed and any(not airport_allowed(code) for reference in market.references
                                   for leg in reference["path"] for code in leg):
            planned, reason = (), "Airspace restriction at a physical sector"
        con.execute("""INSERT INTO cargo_daily_markets (period,origin,destination,reference_lbs,roll,directional,
            seasonal,target_lbs,schedules,allowance_lbs,available_lbs,committed_lbs,last_visit,reason)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(period,origin,destination) DO UPDATE SET
            reference_lbs=excluded.reference_lbs,target_lbs=excluded.target_lbs,
            schedules=excluded.schedules,allowance_lbs=MAX(generated_lbs,excluded.allowance_lbs),
            directional=excluded.directional,seasonal=excluded.seasonal""",
            (*key, market.reference, market.roll, market.directional, market.seasonal, market.target,
             json.dumps(market.schedule), allowance, ready, committed, now, reason))
        current = con.execute("""SELECT allowance_lbs,generated_lbs,diagnostics FROM cargo_daily_markets
            WHERE period=? AND origin=? AND destination=?""", key).fetchone()
        left = current["allowance_lbs"] - current["generated_lbs"]
        admissible = warehouse_pressure.daily_remaining(current["allowance_lbs"], current["generated_lbs"],
                                                        opening_pressure[origin]) if curve else left
        admitted, count = 0, 0
        for data, receipt in planned:
            if check_writer is not None:
                check_writer()
            elif time.monotonic()-start >= WRITER_S:
                reason = "Writer budget exhausted"
                break
            weight = data["weight_lbs"]
            if weight > left-admitted:
                reason = "Allowance already consumed"
                continue
            if curve and weight > admissible-admitted:
                reason = "Warehouse pressure budget"
                continue
            if occupancy[origin]+weight > ceiling:
                reason = "Warehouse admission limit"
                continue
            cargo_orders.receive_order(con, origin, data, receipt, now, revised_tariff=cargo_tariffs.enabled(settings),
                                       **({"awb": next(awbs)} if awbs is not None else {}))
            occupancy[origin] += weight
            admitted += weight
            count += 1
        diagnostics = json.loads(current["diagnostics"])
        rejected = Counter(diagnostics.get("rejection_reasons", {})) + rejects
        diagnostics.update(references=market.references, factors=market.factors, next_departure=market.next_departure,
            attempts=diagnostics.get("attempts", 0)+attempts, rejection_reasons=dict(rejected),
            initial_ready_lbs=diagnostics.get("initial_ready_lbs", ready),
            initial_committed_lbs=diagnostics.get("initial_committed_lbs", committed),
            occupancy_lbs=occupancy[origin], headroom_lbs=max(0, ceiling-occupancy[origin]))
        if curve:
            unpressured = max(0, min(left-admitted, market.target-ready-committed-admitted))
            remaining = max(0, min(unpressured, admissible-admitted, ceiling-occupancy[origin]))
            diagnostics.update(warehouse_pressure_factor=opening_pressure[origin],
                outstanding_allowance_lbs=unpressured, effective_admission_remaining_lbs=remaining,
                warehouse_withheld_lbs=unpressured-remaining,
                emergency_ceiling_lbs=ceiling)
        else:
            for field in ("warehouse_pressure_factor", "outstanding_allowance_lbs", "effective_admission_remaining_lbs",
                          "warehouse_withheld_lbs", "emergency_ceiling_lbs"):
                diagnostics.pop(field, None)
        con.execute("""UPDATE cargo_daily_markets SET generated_lbs=generated_lbs+?, generated_awbs=generated_awbs+?,
            available_lbs=?, committed_lbs=?, last_visit=?, reason=?,diagnostics=? WHERE period=? AND origin=? AND destination=?""",
            (admitted, count, ready+admitted, committed, now, reason, json.dumps(diagnostics), *key))
        created += count
        visited += 1
    return {"created": created, "markets_visited": visited, "markets_budget_deferred": max(0, queued-visited)}


def market_state(con, origin, destination, now):
    row = con.execute("""SELECT * FROM cargo_daily_markets WHERE period=? AND origin=? AND destination=?""",
                      (int(now // DAY), origin, destination)).fetchone()
    if not row:
        return None
    state = dict(row)
    state["schedules"] = json.loads(state["schedules"])
    state["diagnostics"] = json.loads(state["diagnostics"])
    state["remaining_lbs"] = max(0, state["allowance_lbs"] - state["generated_lbs"])
    state["completion"] = ("complete" if state["remaining_lbs"] < MIN_WHOLE_AWB_LBS or
        state["reason"] in ("Eligible stock meets target", "Committed stock meets target") else "unfinished")
    return state
