"""Capture additional public freight once for a verified commercial departure."""
from datetime import datetime, timezone
import json
import math
import random
import sqlite3

from collections import defaultdict

import cargo_demand
import cargo_management
import cargo_markets
import cargo_network
import cargo_orders
import cargo_supply
import cargo_tariffs
import commodity_catalog
import dispatch
import schedule_operations
import uld_load
import volume
import warehouses


SETTING = cargo_markets.DEPARTURE_SETTING
DAY = 86400
PLANNING_HORIZON = 18 * 3600
MIN_SHORTFALL_LBS = 1000
MAX_TENDERS = 18
STATION_DAILY_SHARE = .20


def enabled(rules):
    return cargo_orders.enabled(rules) and rules.get(SETTING) is True


def routing(mission, rules):
    if enabled(rules) and mission.get(cargo_orders.SETTING):
        return dict(mission, departure_road_feeder=True)
    return mission


def migrate(con):
    con.execute("""CREATE TABLE IF NOT EXISTS cargo_departure_opportunities (
        opportunity TEXT PRIMARY KEY, origin TEXT NOT NULL, destination TEXT NOT NULL,
        captured_at REAL NOT NULL, pounds REAL NOT NULL, awbs INTEGER NOT NULL,
        offered_lbs REAL, attempts INTEGER, deferred INTEGER)""")
    existing = {column[1] for column in con.execute("PRAGMA table_info(cargo_departure_opportunities)")}
    for column, kind in (("offered_lbs", "REAL"), ("attempts", "INTEGER"), ("deferred", "INTEGER")):
        if column not in existing:
            con.execute(f"ALTER TABLE cargo_departure_opportunities ADD COLUMN {column} {kind}")
    con.execute("""CREATE INDEX IF NOT EXISTS cargo_departure_recent
        ON cargo_departure_opportunities(origin, captured_at, destination)""")
    con.execute("""CREATE TABLE IF NOT EXISTS cargo_departure_market_awards (
        opportunity TEXT NOT NULL, origin TEXT NOT NULL, destination TEXT NOT NULL,
        captured_at REAL NOT NULL, pounds REAL NOT NULL, PRIMARY KEY(opportunity,destination))""")
    con.execute("""CREATE INDEX IF NOT EXISTS cargo_departure_market_recent
        ON cargo_departure_market_awards(origin,captured_at,destination)""")


def endpoints(mission):
    rotation = mission.get("soc_rotation") or {}
    return mission["origin"]["icao"], rotation.get("unload") or mission["destination"]["icao"]


def opportunity(mission, now):
    sector = mission.get("soc") or mission.get("soc_basic") or {}
    rotation = mission.get("soc_rotation") or {}
    if (not cargo_orders.scheduled(mission) or rotation.get("technical_origin")
            or any(mission.get(key) for key in ("training", "contract", "contract_id", "charter", "tour", "rotation",
                                              "campaign_id", "fixed_consignment", "ferry", "positioning", "customer_ref"))
            or sector.get("customer_ref")):
        return None
    origin, destination = endpoints(mission)
    policy = cargo_demand.load_policy()
    if origin == destination or (policy and (mission["id"] in policy.protected_routes
                                             or sector.get("legacy_route") in policy.protected_routes)):
        return None
    scheduled = sector.get("dep")
    if scheduled is not None and scheduled > now + PLANNING_HORIZON:
        return None
    # A dated occurrence is independent of actor, aircraft and retries. Open
    # schedules have no occurrence, so all planning for that market shares a day.
    key = f"dated:{int(scheduled)}" if scheduled is not None else f"open:{int(now // DAY)}"
    return f"{origin}:{destination}:{key}"


def net_capacity(mission, code, fleet, room):
    """Estimate full-net lift with the configured positions, tare and modeled cube."""
    booking = dict(mission=cargo_orders.empty_offer(mission), aircraft=code)
    if dispatch.uses_buildup(booking):
        layout = uld_load.snapshot(code)
        holds = uld_load.compartment_limits(code, layout)
        gross = {}
        for pos in layout.values():
            item = max(pos["equipment"].values(), key=lambda item: item["gross_lbs"] - item["tare_lbs"])
            weight, tare = gross.get(pos["compartment"], (0, 0))
            gross[pos["compartment"]] = weight + item["gross_lbs"], tare + item["tare_lbs"]
        net = sum(holds[key]["gross_lbs"] * (1 - tare / weight)
                  for key, (weight, tare) in gross.items() if weight)
        gross_room = sum(rule["gross_lbs"] for rule in holds.values())
        net = min(net, room * net / gross_room) if gross_room else 0
    else:
        # Legacy manifests retain their existing modeled loaded-weight convention.
        net = room
    if cube := volume.effective_capacity_m3(fleet[code]):
        net = min(net, cube * volume.mission_density(mission) * uld_load.KG_TO_LB)
    return max(0, math.floor(net))


def market_strength(config, origin, destination, route, day):
    fields = config["fields"]
    demand = cargo_markets.DemandModel(config["participation"], day,
                                      season_factor=1 + fields["season_pct"] / 100).lane(origin, destination, route)
    scale = math.prod(cargo_management.market_adjustments(config, origin, destination, cargo_orders.HUBS).values())
    allocated = cargo_markets.potential_market(origin, destination)["allocated_lbs_day"]
    if allocated is None:
        signal = demand.weight / .25
    else:
        signal = allocated / cargo_markets.calibration()["median_catalogue_lbs_day"]
        signal *= demand.participation * demand.seasonal_factor
    return min(1, math.sqrt(signal) * scale)


def estimate(con, mission, code, fleet, room, selected, config, now, *, onward=()):
    origin, destination = endpoints(mission)
    capacity = net_capacity(mission, code, fleet, room)
    target = math.floor(capacity * config["fields"][cargo_management.DEPARTURE_TARGET] / 100)
    existing = sum(item["gross_weight_lbs"] for item in selected if not item["data"].get("non_commercial"))
    key = opportunity(mission, now)
    result = dict(net_capacity_lbs=capacity, target_lbs=target, existing_loadable_lbs=round(existing),
                  shortage_lbs=max(0, math.floor(target - existing)), supplemental_lbs=0,
                  generated_lbs=0, generated_awbs=0, captured_reference_lbs=0,
                  uncaptured_lbs=0, deferred=False, market_budgets={})
    if not key:
        return result
    recorded = con.execute("SELECT pounds,awbs,offered_lbs,deferred FROM cargo_departure_opportunities WHERE opportunity=?", (key,)).fetchone()
    if recorded:
        return dict(result, generated_lbs=round(recorded["pounds"]), generated_awbs=recorded["awbs"],
                    uncaptured_lbs=round((recorded["offered_lbs"] or recorded["pounds"]) - recorded["pounds"]),
                    deferred=bool(recorded["deferred"]))
    day = datetime.fromtimestamp(now, timezone.utc).date()
    potentials = {destination: target * market_strength(config, origin, destination, mission, day)}
    for route in onward:
        final = route["destination"]["icao"]
        potentials[final] = target * market_strength(config, origin, final, route, day) * config["fields"]["connect_profile_pct"] / 100
    result["captured_reference_lbs"] = round(min(target, sum(potentials.values())))
    used = warehouses.admission_inventory(con, origin).get(origin, (0, 0))[1]
    cap = warehouses.capacity(origin, config)
    admission = cap * warehouses.admission_fraction(origin, config)
    recent = con.execute("""SELECT COALESCE(SUM(pounds),0) station_lbs,
        MAX(CASE WHEN destination=? AND opportunity LIKE '%:open:%' THEN captured_at END) open_at
        FROM cargo_departure_opportunities WHERE origin=? AND captured_at>?""",
        (destination, origin, now - DAY)).fetchone()
    if ":open:" in key and recent["open_at"] is not None:
        return result
    by_final = defaultdict(float)
    for row in con.execute("""SELECT destination,SUM(pounds) pounds FROM cargo_departure_market_awards
        WHERE origin=? AND captured_at>? GROUP BY destination""", (origin, now - DAY)):
        by_final[row["destination"]] += row["pounds"]
    # Orders created before directional awards were available are credited to their saved unload.
    for row in con.execute("""SELECT destination,SUM(pounds) pounds FROM cargo_departure_opportunities
        WHERE origin=? AND captured_at>? AND offered_lbs IS NULL GROUP BY destination""", (origin, now - DAY)):
        by_final[row["destination"]] += row["pounds"]
    for item in selected:
        if not item["data"].get("departure_cargo") and not item["data"].get("non_commercial"):
            by_final[item["destination"]] += item["gross_weight_lbs"]
    pressure = cargo_supply.pressure(origin, used, config)
    budgets = {final: max(0, math.floor(min(potential * pressure, potential * 1.5 - by_final[final])))
               for final, potential in potentials.items()}
    pounds = max(0, math.floor(min(result["shortage_lbs"], sum(budgets.values()), admission - used,
                                  cap * STATION_DAILY_SHARE - recent["station_lbs"])))
    return dict(result, supplemental_lbs=pounds if pounds >= MIN_SHORTFALL_LBS else 0, market_budgets=budgets)


def candidate_row(data, now):
    sid = data["shipment_id"]
    origin, destination = data["origin"]["icao"], data["destination"]["icao"]
    return dict(id=sid, awb=data["awb"], source_awb=data["cargo_source_awb"], origin=origin, destination=destination,
                current_station=origin, status="AT_STATION", booking_key=f"ORDER:{sid}", data=data,
                gross_weight_lbs=data["weight_lbs"], pieces=data["pieces"], customer_deadline=data["deadline"],
                claimed_by_me=False, updated_at=now, handling=json.dumps(data.get("handling") or []),
                truck=False, commodity=data.get("contents") or "", shipper=data["shipper"]["name"],
                consignee=data["consignee"]["name"])


def onward_services(con, context, mission, arrival_at):
    """Find a few public onward services with a published departure after unloading."""
    if arrival_at is None or schedule_operations.mode(con)["mode"] != "soc":
        return []
    origin, unload = endpoints(mission)
    arrival_at += sum((leg["target_block_min"] + leg["ground_before_min"]) * 60
                      for leg in mission.get("rotation_payload_sectors", ()))
    finals = [row["destination"] for row in con.execute(f"""SELECT s.destination, MIN(s.dep) first_departure
        FROM soc_sector s JOIN soc_revision r ON r.service=s.service AND r.rev=s.rev
        WHERE s.origin=? AND s.destination!=? AND s.dep BETWEEN ? AND ?
          AND s.state='planned' AND r.state='published'
          AND COALESCE(json_extract(r.terms,'$.contract_id'),'')=''
          AND COALESCE(json_extract(r.terms,'$.customer_ref'),'')=''
          AND NOT EXISTS (SELECT 1 FROM soc_cancellation c WHERE c.id=s.id)
          AND {schedule_operations.current_advanced_clause()}
        GROUP BY s.destination ORDER BY first_departure, s.destination LIMIT 4""",
        (unload, origin, arrival_at + 2 * 3600, arrival_at + 24 * 3600))]
    if not finals:
        return []
    routes = context["scheduled_connectivity"](con)
    onward = {}
    for route in routes:
        final = route["destination"]["icao"]
        if (route["origin"]["icao"] == unload and final in finals and cargo_orders.scheduled(route)
                and not route.get("customer_ref") and cargo_supply.public_export_route(route)
                and cargo_network.eligible_sector(routes, origin, unload, final,
                    {cargo_orders.SETTING: True, "origin": mission["origin"], "connection": unload})[0]):
            onward.setdefault(final, route)
    return [onward[final] for final in finals if final in onward]


def tenders(con, context, mission, code, room, key, budget, budgets, now, rules, offered):
    """Prepare whole commercial tenders in memory using the normal AWB generator."""
    origin, destination = endpoints(mission)
    commercial = dict(mission, destination=context["AIRPORTS"][destination], aircraft=[code])
    commercial.pop(cargo_orders.SETTING, None)
    pilot = {"id": cargo_orders.ORDER_PILOT, "name": "PAC Operations"}
    profile = (context["ROUTES"].get((mission.get("soc") or mission.get("soc_basic") or {}).get("legacy_route"))
               or mission)
    nominal = cargo_supply.typical_weight(cargo_supply.Market(destination, commercial, None, False, None, profile),
                                          context["FLEET"])
    rng = random.Random(key)
    prepared = []
    remaining = budget
    maximum, deferred = cargo_markets.arrival_attempts(rng, budget / nominal, MAX_TENDERS)
    attempts = 0
    routes = {row["destination"]["icao"]: row for row in offered}
    by_final = defaultdict(float)

    def admit(shipment, units, onward):
        return not shipment.get("non_commercial") and (
            onward is None or cargo_orders.can_load_order(onward, context["FLEET"], pilot, now, shipment, units, None))

    for attempt in range(maximum):
        if remaining < max(500, nominal * .3):
            break
        attempts += 1
        # Vary tender size independently of the exact space left on the aircraft.
        weight = nominal * rng.uniform(.55, 1.65)
        choices = [(final, min(award - by_final[final], remaining)) for final, award in budgets.items()
                   if award - by_final[final] >= max(500, nominal * .3)]
        if not choices:
            break
        # The earliest feasible onward services were selected before sampling.
        # An onward shipment uses its own commercial market budget.
        final, final_budget = (rng.choices(choices, weights=[row[1] for row in choices])[0] if len(choices) > 1
                               else choices[0])
        count = len(prepared)
        cargo_orders.make_order(con, dict(commercial, payload_lbs=round(weight * rng.uniform(1.8, 2.7))),
            context["FLEET"], pilot, rng, now, admission=admit, onward=routes.get(final), target_weight=weight, maximum_lbs=final_budget,
            commodity_mix=commodity_catalog.enabled(rules), revised_tariff=cargo_tariffs.enabled(rules),
            payload_limit=lambda route, kind: room, revised_allocation=True, prepared=prepared, departure=key)
        if len(prepared) > count:
            weight = prepared[-1][0]["weight_lbs"]
            by_final[final] += weight
            remaining -= weight
    return prepared, attempts, deferred and attempts == maximum


def capture(con, context, mission, code, room, selected, now, *, arrival_at=None, check_manifest=None,
            pilot_id=None, validate=None, config=None):
    """Return newly admitted rows. A short writer transaction protects the batch and shed."""
    rules = context["settings"]()
    key = opportunity(mission, now) if enabled(rules) else None
    if not key or room <= 0:
        return []
    if con.in_transaction:
        raise ValueError("Departure freight must be prepared before the flight commitment.")
    override = config

    def configured(settings):
        return override if override is not None else cargo_management.current(con, settings, cargo_orders.policy(settings))[0]

    config = configured(rules)
    offered = onward_services(con, context, mission, arrival_at)
    projection = estimate(con, mission, code, context["FLEET"], room, selected, config, now, onward=offered)
    budget = projection["supplemental_lbs"]
    if not budget:
        if (projection["generated_awbs"] and projection["shortage_lbs"] >= MIN_SHORTFALL_LBS
                and not any(item["data"].get("departure_cargo") == key for item in selected)):
            return None
        return []
    prepared, attempts, deferred = tenders(con, context, mission, code, room, key, budget, projection["market_budgets"],
                                           now, rules, offered)
    if prepared:
        candidates = [candidate_row(data, now) for data, _ in prepared
                      if arrival_at is None or data["deadline"] >= arrival_at]
        packed = context["automatic_cargo"](con, mission, code, room=room, now=now, pilot_id=pilot_id,
            eligible=candidates, initial=selected, max_shipments=cargo_network.TRANSFER_LIMIT, arrival_at=arrival_at,
            check_manifest=check_manifest)
        by_id = {data["shipment_id"]: (data, receipt) for data, receipt in prepared}
        prepared = [by_id[item["id"]] for item in packed[len(selected):]]

    origin, destination = endpoints(mission)
    try:
        with con:
            con.execute("BEGIN IMMEDIATE")
            current = context["settings"]()
            if (not enabled(current) or configured(current) != config or
                    commodity_catalog.enabled(current) != commodity_catalog.enabled(rules) or
                    cargo_tariffs.enabled(current) != cargo_tariffs.enabled(rules) or
                    validate is not None and not validate(con)):
                return []
            if con.execute("SELECT 1 FROM cargo_departure_opportunities WHERE opportunity=?", (key,)).fetchone():
                return None  # another request admitted the batch while this one was packing
            current_projection = estimate(con, mission, code, context["FLEET"], room, selected, config, now, onward=offered)
            budget = current_projection["supplemental_lbs"]
            lbs, admitted, awards = 0, [], defaultdict(float)
            for data, receipt in prepared:
                final = data["destination"]["icao"]
                weight = data["weight_lbs"]
                if lbs + weight > budget or awards[final] + weight > current_projection["market_budgets"].get(final, 0):
                    continue
                cargo_orders.receive_order(con, origin, data, receipt, now, revised_tariff=cargo_tariffs.enabled(rules))
                lbs += weight
                awards[final] += weight
                admitted.append(candidate_row(data, now))
            if budget:
                con.execute("""INSERT INTO cargo_departure_opportunities
                    (opportunity,origin,destination,captured_at,pounds,awbs,offered_lbs,attempts,deferred)
                    VALUES (?,?,?,?,?,?,?,?,?)""",
                    (key, origin, destination, now, lbs, len(admitted), budget, attempts, deferred))
                con.executemany("INSERT INTO cargo_departure_market_awards VALUES (?,?,?,?,?)",
                                ((key, origin, final, now, weight) for final, weight in awards.items() if weight))
            return admitted
    except sqlite3.OperationalError as error:
        if getattr(error, "sqlite_errorcode", 0) & 255 not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            raise
        return []  # use existing freight when another operation holds the writer
