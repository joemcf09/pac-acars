"""Paired, deterministic replay using operator lift assumptions and legacy stock ticks."""

from collections import Counter, defaultdict
from contextlib import contextmanager, closing, redirect_stdout
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timezone
import io
import math
from pathlib import Path
import random
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
from uuid import UUID

import accounts
import aircraft_performance
import cargo_demand
import cargo_markets
import schedule_calendar
from sim_sources import gc_distance_nm
import cargo_network
import cargo_orders
import dispatch
import shipments
import volume
import warehouses
from tools import cargo_capacity_baseline as baseline, cargo_health as health


DAY = health.DAY
WEEK = 7 * DAY
PRODUCERS = {
    "normal_stock_tick": "Replayed at supplied cadence, including the seasonal branch and stale withdrawals.",
    "staff_restock": "Same tick with force=True. Operator-triggered times are outside this replay.",
    "exact_route_top_up": "ensure_route uses its own route and cooldown after a qualifying booking. No bookings are simulated.",
    "seasonal_orders": "stock_seasons uses a network-wide seasonal target inside tick. Separate from proposed ordinary orders.",
    "scheduled_booking_manifests": "Produced at booking. Outside native stocking comparison and a later allocation gate.",
    "campaigns_and_external": "Campaign, interline, recovery and other special receipts are outside proposed ordinary stock.",
}


def utc_time(value):
    if not isinstance(value, str):
        raise ValueError("Use a UTC timestamp with Z or +00:00.")
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.utcoffset() is None or dt.utcoffset().total_seconds() != 0 or not health.stamp(dt.timestamp()):
        raise ValueError("Use a UTC timestamp with Z or +00:00.")
    return dt.timestamp()


def bounded(value, label, low=0, high=1e9):
    if type(value) not in (int, float) or not low <= value <= high:
        raise ValueError(f"{label} must be between {low:g} and {high:g}.")
    return value


def codes(value):
    if not isinstance(value, list) or not all(isinstance(v, str) and v for v in value):
        raise ValueError("Handling permissions must be a list of codes, empty for ordinary freight only.")
    return frozenset(value)


def direction(value):
    origin, marker, dest = value.partition(">")
    if not marker or origin == dest or any(health.code(p) == "unknown" for p in (origin, dest)):
        raise ValueError(f"Expected a directed lane ORIG>DEST, received {value}.")
    return origin, dest


@dataclass
class Slot:
    id: str
    lane: str
    aircraft: str
    departure: float
    arrival: float
    basis: str
    protected: bool
    lb: float
    m3: float
    committed_lb: float
    committed_m3: float
    shc: frozenset
    occupied: dict

    def available(self, factor):
        if self.protected:
            return 0, 0
        return max(0, self.lb * factor - self.committed_lb), max(0, self.m3 * factor - self.committed_m3)


def parse_slots(config, inputs, report, start, end):
    ids, slots = set(), []
    occupied = {x["source_id"] for x in report["forward"]["active_commitments"] if x["source_id"]}
    occupied.update(x["id"] for x in report["forward"]["materialized_soc_next_90d"] or [] if x["protected_contract"])
    for row in config.get("lift", []):
        identifier = row["id"]
        keys = {identifier}
        if source_id := row.get("source_id"):
            keys.add(source_id)
        if not isinstance(identifier, str) or not identifier or keys & ids:
            raise ValueError("Lift identifiers and source flight references must be nonempty and unique.")
        ids.update(keys)
        direction(row["lane"])
        dep, arr = map(utc_time, (row["departure_utc"], row["arrival_utc"]))
        if not start <= dep < arr <= end:
            raise ValueError("Each flight departure and arrival must fit inside the replay horizon.")
        basis = row["basis"]
        if basis not in ("operator_reviewed", "possible_otto"):
            raise ValueError("Lift basis must be operator_reviewed or possible_otto.")
        profile = (inputs.fleet or {}).get(row["aircraft"]) or {}
        lb = bounded(row["usable_lb"], "usable_lb", high=profile.get("max_payload_lbs") or 1e9)
        m3 = bounded(row["usable_m3"], "usable_m3", high=volume.effective_capacity_m3(profile) or 1e9)
        protected = (identifier in occupied or row.get("source_id") in occupied or row.get("protected") is not False
                     or row.get("independent_of_snapshot_commitments") is not True)
        committed_lb = bounded(row["committed_lb"], "committed_lb", high=lb)
        committed_m3 = bounded(row["committed_m3"], "committed_m3", high=m3)
        occupied_positions = row.get("occupied_positions", {})
        if not isinstance(occupied_positions, dict):
            raise ValueError("Occupied positions must map position names to pounds.")
        occupied_positions = {pos: bounded(weight, "occupied position lb", high=lb)
                              for pos, weight in occupied_positions.items()}
        if not protected and abs(sum(occupied_positions.values()) - committed_lb) > .5:
            raise ValueError("Occupied position weights must reconcile to committed lift pounds.")
        slots.append(Slot(identifier, row["lane"], row["aircraft"], dep, arr, basis, protected, lb, m3,
                          committed_lb, committed_m3, codes(row["shc"]), occupied_positions))
    return sorted(slots, key=lambda slot: (slot.departure, slot.arrival, slot.id))


def snapshot_copy(source, directory, name):
    target = sqlite3.connect(Path(directory) / name)
    try:
        source.backup(target)
        target.row_factory = sqlite3.Row
        return target
    except BaseException:
        target.close()
        raise


def seeded_uuid(seed):
    rng = random.Random(seed)
    return SimpleNamespace(uuid4=lambda: UUID(int=rng.getrandbits(128), version=4))


@contextmanager
def packing_context(inputs, seed):
    """Local CLI only. Reset legacy globals and seed its existing UUID-driven packing."""

    def near(a, b):
        # Use the matching airport reference for the legacy road-feeder check.
        p, q = inputs.airports.get(a), inputs.airports.get(b)
        return baseline.gc_distance_nm(p["lat"], p["lon"], q["lat"], q["lon"]) if p and q else None

    with (patch.object(shipments, "_AIRPORTS", inputs.airports),
          patch.object(cargo_orders, "_net", {"routes": [], "airports": []}),
          patch.object(cargo_orders, "uuid", seeded_uuid(seed)),
          patch.object(accounts, "_cache", {"at": 0, "accounts": {}}),
          patch.object(cargo_network, "_ctx", {"near": near, "routes": lambda: inputs.routes}),
          patch.object(cargo_demand, "load_policy", return_value=inputs.policy)):
        cargo_orders.learn(inputs.routes)
        yield


def legacy(source, inputs, weeks, cadence, seed, inventory):
    if any(x is None for x in (inputs.settings, inputs.routes, inputs.fleet, inputs.airports)):
        return {"status": "deferred", "reason": "missing_matching_settings_or_legacy_reference", "weeks": []}
    snapshot_ids = {r["id"] for r in inventory}
    ground_reservations = {r["id"] for r in inventory if r["custody"] == "reserved_on_hand"}
    result = []
    with TemporaryDirectory(prefix="pac-cargo-legacy-") as scratch:
        with closing(snapshot_copy(source, scratch, "legacy.sqlite")) as con, packing_context(inputs, seed):
            next_tick = int(weeks[0][0])
            for start, end in weeks:
                ticks, withdrawals, diagnostics = 0, 0, 0
                while next_tick < end:
                    log = io.StringIO()
                    with con, redirect_stdout(log):
                        run = cargo_orders.tick(con, inputs.routes, inputs.fleet, {"name": "PAC Operations"},
                                                {**inputs.settings, cargo_orders.SETTING: False}, now=next_tick)
                    ticks += 1
                    withdrawals += run["withdrawn"]
                    diagnostics += len(log.getvalue().splitlines())
                    next_tick += cadence
                markets, footprint, ending = defaultdict(baseline.totals), defaultdict(baseline.totals), defaultdict(baseline.totals)
                for r in con.execute("""SELECT id,origin,destination,current_station,status,
                    gross_weight_lbs,pieces,data,created_at,booking_key FROM cargo_shipments ORDER BY awb"""):
                    data = health.obj(r["data"])
                    amounts = baseline.qty(r["gross_weight_lbs"]), baseline.cube(data), baseline.qty(r["pieces"])
                    if start <= r["created_at"] < end and r["booking_key"].startswith("ORDER:"):
                        # Exclude rows already in the snapshot, including same-second cutoff receipts.
                        if r["id"] not in snapshot_ids:
                            baseline.add_cargo(markets[baseline.sector(r["origin"], r["destination"])], *amounts)
                            baseline.add_cargo(footprint[r["origin"]], *amounts)
                    if r["status"] in health.WAITING or r["id"] in ground_reservations:
                        baseline.add_cargo(ending[r["current_station"]], *amounts)
                result.append({"start_utc": health.utc(start), "end_utc": health.utc(end), "ticks_attempted": ticks,
                               "withdrawn": withdrawals, "legacy_diagnostic_lines": diagnostics,
                               "orders_by_commercial_market": dict(markets), "new_orders_by_origin": dict(footprint),
                               "ending_warehouse_cargo": dict(ending)})
    return {"status": "reconstructed", "weeks": result}


def candidates(inputs):
    ordinary, excluded = {}, set()
    for route in inputs.routes or []:
        if route.get("category") != "Scheduled":
            continue
        lane = baseline.mission_sector(route)
        if not route.get("aircraft") or not route.get("payload_lbs") or baseline.protected(route, inputs):
            excluded.add(lane)
        elif lane not in ordinary:
            ordinary[lane] = route
    return ordinary, excluded - ordinary.keys()


def station_limits(config, rows, commitments, origins, end):
    result = {}
    for code in sorted(origins):
        station = config.get("stations", {}).get(code)
        existing = baseline.totals()
        conflict = 0
        for r in rows:
            if r["custody"] == "unresolved" and r["station"] in (code, "unknown"):
                conflict += 1
            if r["station"] == code and r["custody"] in baseline.ON_HAND:
                baseline.add_cargo(existing, r["lb"], r["m3"], r["pieces"])
        limits = {"initial_cargo": existing, "allowed_shc": [], "warehouse_capacity_lb": warehouses.capacity(code),
                  "unresolved_custody_awbs": conflict, "effective_headroom_lb": None, "effective_headroom_m3": None}
        result[code] = limits
        if station is None:
            limits["reason"] = "missing_shared_station_limits"
            continue
        cap = bounded(station.get("max_lb", .85 * warehouses.capacity(code)), "station.max_lb",
                      high=.85 * warehouses.capacity(code))
        vmax = bounded(station["max_m3"], "station.max_m3")
        buffer_lb = bounded(station["transfer_buffer_lb"], "station.transfer_buffer_lb")
        buffer_m3 = bounded(station["transfer_buffer_m3"], "station.transfer_buffer_m3")
        inbound_lb, inbound_m3, incomplete = 0, 0, False
        for c in commitments:
            if c["phase"] == "observed_arrived" or c["sector"].split(">")[1] != code or (c["arrival_utc"] and utc_time(c["arrival_utc"]) > end):
                continue
            m = c["manifest"]
            payload = c["booked_payload_lb"]
            if m is None or m["unknown_weight_awbs"] or m["unknown_volume_awbs"] or payload is None or abs(m["lb"] - payload) > .5:
                incomplete = True
            else:
                inbound_lb += m["lb"]
                inbound_m3 += m["known_m3"]
        reserve = station.get("unknown_volume_reserve_m3_per_awb")
        if reserve is not None:
            reserve = bounded(reserve, "station.unknown_volume_reserve_m3_per_awb", low=.001)
        limits.update(max_lb=cap, max_m3=vmax, transfer_buffer_lb=buffer_lb, transfer_buffer_m3=buffer_m3,
                      inbound_committed_lb=inbound_lb, inbound_committed_m3=inbound_m3,
                      inbound_commitment_incomplete=incomplete, unknown_volume_reserve_m3_per_awb=reserve,
                      allowed_shc=sorted(codes(station["shc"])))
        reason = None
        if conflict or existing["unknown_weight_awbs"]:
            reason = "unresolved_origin_custody_or_weight"
        elif incomplete:
            reason = "incomplete_inbound_commitment"
        elif existing["unknown_volume_awbs"] and reserve is None:
            reason = "unknown_warehouse_volume"
        limits["reason"] = reason
        if reason is None:
            limits["effective_headroom_lb"] = max(0, cap - existing["lb"] - buffer_lb - inbound_lb)
            used_m3 = existing["known_m3"] + existing["unknown_volume_awbs"] * (reserve or 0)
            limits["effective_headroom_m3"] = max(0, vmax - used_m3 - buffer_m3 - inbound_m3)
    return result


def slot_manifest(slot, inputs):
    o, d = direction(slot.lane)
    mission = {"origin": dict(inputs.airports[o], icao=o), "destination": dict(inputs.airports[d], icao=d),
               "id": slot.id, "title": "Shadow lift", "category": "Scheduled", "cargo": "General cargo",
               "payload_lbs": 0, "target_block_min": (slot.arrival - slot.departure) / 60}
    manifest = dispatch.generate({"mission": mission, "aircraft": slot.aircraft,
                                  "flight_number": slot.id, "requested_at": slot.departure},
                                 inputs.fleet, {"name": "PAC Operations"}, now=slot.departure)
    layout = set(manifest["deck"]["main"] + manifest["deck"]["lower"])
    if not slot.occupied.keys() <= layout:
        raise ValueError("An occupied position does not exist on the selected aircraft.")
    manifest["positions"] = [{"pos": pos, "weight_lbs": lb, "pieces": 0} for pos, lb in sorted(slot.occupied.items())]
    return manifest


def pack_awb(manifest, identifier, data, final, lb, pieces):
    units = data.get("unit_details") or []
    if (not units or pieces is None or sum(u.get("weight_lbs") or 0 for u in units) != lb
            or sum(u.get("pieces") or 0 for u in units) != pieces):
        return None
    trial = deepcopy(manifest)
    item = {"id": identifier, "awb": identifier, "data": deepcopy(data), "destination": final}
    try:
        dispatch.attach_transfers(trial, [item], {"manifest_seed": manifest["flight"]})
    except ValueError:
        return None
    return trial


def reserve_backlog(rows, slots, available, routes, manifests):
    """Allocate competing stock once, before any new tenders, across the modeled horizon."""
    remaining = {key: list(value) for key, value in available.items()}
    reservations, pressure = defaultdict(baseline.totals), defaultdict(Counter)
    waiting = (r for r in rows if r["custody"] == "unreserved")
    for row in sorted(waiting, key=lambda r: (r["stock_type"] != "transfer", r["deadline"] or math.inf, r["id"])):
        choices = []
        for slot in slots:
            origin, dest = direction(slot.lane)
            final = row["station_to_final"].split(">")[1]
            if origin != row["station"] or dest == origin:
                continue
            onward = (final == "unknown" or final == dest or row["truck_from"] == dest
                       or cargo_network.reachable(routes, dest, final)[0])
            if onward and any(available[slot.id]):
                choices.append(slot)
        if not choices:
            continue
        lb, m3, shc = row["lb"], row["m3"], row["shc"]
        for slot in choices:
            free_lb, free_m3 = remaining[slot.id]
            if (lb is not None and m3 is not None and shc is not None and set(shc) <= slot.shc
                    and lb <= free_lb and m3 <= free_m3 and slot.id in manifests):
                trial = pack_awb(manifests[slot.id], row["id"], row["packing_data"],
                                 row["station_to_final"].split(">")[1], lb, row["pieces"])
                if trial is None:
                    continue
                manifests[slot.id] = trial
                remaining[slot.id] = [free_lb - lb, free_m3 - m3]
                baseline.add_cargo(reservations[slot.id], lb, m3, row["pieces"])
                break
        else:
            for slot in choices:
                # A competing AWB may need this space. Reserve it conservatively until reviewed.
                if lb is None or m3 is None or shc is None or set(shc) <= slot.shc:
                    remaining[slot.id] = [0, 0]
                    pressure[slot.id]["unallocated_competing_awbs"] += 1
    return remaining, reservations, pressure


def draw(con, route, inputs, start, seed, attempts):
    packing_seed = f"{seed}|{route['id']}|{start}"
    rng = random.Random(packing_seed)
    with patch.object(cargo_orders, "uuid", seeded_uuid(packing_seed + "|uuid")):
        for _ in range(attempts):
            for awb in cargo_orders.make_order(con, route, inputs.fleet, {"name": "PAC Operations"}, rng, start):
                yield con.execute("SELECT id,destination,data,pieces,gross_weight_lbs FROM cargo_shipments WHERE awb=?",
                                  (awb,)).fetchone()


def try_pack(row, lane, start, slots, free, station, headroom, budget, manifests):
    data = health.obj(row["data"])
    lb, m3 = baseline.qty(row["gross_weight_lbs"]), baseline.cube(data)
    origin, dest = direction(lane)
    shc = data.get("shc")
    promise = health.stamp(data.get("deadline"))
    if row["destination"] != dest:
        return "road_or_connection_outside_direct_native_cohort"
    if lb is None or m3 is None or promise is None or not isinstance(shc, list):
        return "missing_order_weight_volume_promise_or_handling"
    if lb > budget:
        return "demand_budget"
    if lb > headroom[origin][0]:
        return "shared_station_weight"
    if m3 > headroom[origin][1]:
        return "shared_station_volume"
    if not set(shc) <= set(station["allowed_shc"]):
        return "station_handling"
    timely = [slot for slot in slots if start <= slot.departure and slot.arrival + data.get("deliver_h", 0) * 3600 <= promise]
    if not timely:
        return "customer_promise"
    compatible = [slot for slot in timely if set(shc) <= slot.shc]
    if not compatible:
        return "lift_handling"
    positions_limited = False
    for slot in compatible:
        if lb <= free[slot.id][0] and m3 <= free[slot.id][1]:
            trial = pack_awb(manifests[slot.id], row["id"], data, dest, lb, row["pieces"])
            if trial is None:
                positions_limited = True
                continue
            manifests[slot.id] = trial
            free[slot.id][0] -= lb
            free[slot.id][1] -= m3
            headroom[origin][0] -= lb
            headroom[origin][1] -= m3
            return None
    return "compatible_lift_positions" if positions_limited else "compatible_lift_weight_or_volume"


def lift_eligible(slot, route, inputs):
    if not route or slot.aircraft not in route.get("aircraft", []):
        return False
    profile = (inputs.fleet or {}).get(slot.aircraft) or {}
    ends = [(inputs.airports or {}).get(code) for code in direction(slot.lane)]
    if not profile or profile.get("retired") or not all(ends):
        return False
    origin, dest = ends
    nm = gc_distance_nm(origin["lat"], origin["lon"], dest["lat"], dest["lon"])
    return (aircraft_performance.can_lift(slot.aircraft, profile, nm, slot.lb) and
            (bool(route.get("gravel_kit")) or schedule_calendar.runways_fit([a.get("rwy_ft") for a in ends], profile)))


def proposed(source, report, inventory, inputs, config, weeks, slots, *, factor=1, possible_otto=False,
             sensitivity_exclusions=()):
    routes, protected_routes = candidates(inputs)
    directions = sorted(config["directions"])
    stations = station_limits(config, inventory, report["forward"]["active_commitments"],
                              {direction(lane)[0] for lane in directions}, weeks[-1][1])
    missing = list(inputs.provenance["missing"])
    if inputs.settings is not None:
        participation, invalid = cargo_markets.configured(inputs.settings)
        if invalid:
            missing.append("valid_market_participation")
    if not report["coverage"]["schema"]["bookings"]:
        missing.append("booking_custody")
    if not report["coverage"]["schema"]["otto"]:
        missing.append("otto_commitment_coverage")
    budget = bounded(config["weekly_demand_budget_lb"], "weekly_demand_budget_lb", high=1e12)
    attempts = config["packing_attempts_per_lane"]
    if type(attempts) is not int or not 1 <= attempts <= 1000:
        raise ValueError("Choose 1–1000 packing attempts per lane and week.")
    exclusions = set(config.get("excluded_directions", [])) | set(sensitivity_exclusions)
    available = {
        s.id: s.available(factor) if lift_eligible(s, routes.get(s.lane), inputs)
        and (s.basis != "possible_otto" or possible_otto) else (0, 0)
        for s in slots
    }

    if missing:
        return {"status": "deferred", "reasons": sorted(missing), "weeks": [], "stations": stations}

    result = []
    headroom = {key: [value["effective_headroom_lb"], value["effective_headroom_m3"]] for key, value in stations.items()}
    with TemporaryDirectory(prefix="pac-cargo-proposed-") as scratch:
        with closing(snapshot_copy(source, scratch, "proposed.sqlite")) as con, packing_context(inputs, config["seed"]):
            # Reference validation uses the same airport identities as the DC-02 score.
            accounts.refresh(con, weeks[0][0])
            manifests = {s.id: slot_manifest(s, inputs) for s in slots if all(available[s.id])}
            free, backlog, pressure = reserve_backlog(inventory, slots, available, inputs.routes, manifests)
            for start, end in weeks:
                day = datetime.fromtimestamp(start, timezone.utc).date()
                window_budget = budget * (end - start) / WEEK
                model = cargo_markets.DemandModel(participation, day, data=inputs.demand)
                scores = {lane: model.lane(*direction(lane), routes.get(lane)) for lane in directions}
                weight = math.fsum(s.weight for lane, s in scores.items()
                                   if lane in routes and lane not in exclusions
                                   and s.origin.region and s.destination.region)
                outcomes = {}
                starting_headroom = {station: list(values) for station, values in headroom.items()}
                for lane in sorted(directions, key=lambda lane: (-scores[lane].weight, lane)):
                    origin, _ = direction(lane)
                    score = scores[lane]
                    route = routes.get(lane)
                    demand = 0
                    if weight and route and lane not in exclusions and score.origin.region and score.destination.region:
                        demand = window_budget * score.weight / weight
                    candidates_in_week = [slot for slot in slots if slot.lane == lane and start <= slot.departure < end]
                    compatible = [slot for slot in candidates_in_week if all(free[slot.id])
                                  and slot.aircraft in ((route or {}).get("aircraft") or [])]
                    station = stations[origin]
                    row = {"dc02": cargo_markets.lane_result(score, route), "demand_budget_lb": demand,
                           "proposed": baseline.totals(), "rejected_packing": {}, "lift": []}
                    outcomes[lane] = row
                    for slot in candidates_in_week:
                        row["lift"].append({
                            "id": slot.id, "basis": slot.basis, "protected_or_committed": slot.protected,
                            "aircraft": slot.aircraft, "departure_utc": health.utc(slot.departure),
                            "arrival_utc": health.utc(slot.arrival), "assumed_usable_lb": slot.lb,
                            "assumed_usable_m3": slot.m3, "committed_lb": slot.committed_lb,
                            "committed_m3": slot.committed_m3,
                            "ordinary_before_backlog_lb": available[slot.id][0],
                            "ordinary_before_backlog_m3": available[slot.id][1],
                            "remaining_before_admissions_lb": free[slot.id][0],
                            "remaining_before_admissions_m3": free[slot.id][1],
                            "matching_route_aircraft": slot.aircraft in ((route or {}).get("aircraft") or []),
                            "handling_permissions": sorted(slot.shc), "occupied_positions_at_start": slot.occupied,
                            "backlog": backlog[slot.id],
                            **pressure[slot.id],
                        })
                    status, limit = "deferred", None
                    if lane in exclusions or score.participation == 0:
                        status, limit = "excluded", "operator_or_regional_demand_exclusion"
                    elif lane in protected_routes:
                        status, limit = "excluded", "protected_or_noncommercial_route"
                    elif not route or not score.origin.region or not score.destination.region:
                        limit = "missing_scheduled_route_or_market_reference"
                    elif station["reason"]:
                        limit = station["reason"]
                    elif not all(headroom[origin]):
                        limit = "shared_station_weight" if not headroom[origin][0] else "shared_station_volume"
                    elif not demand:
                        limit = "demand_budget"
                    elif not compatible:
                        limit = "no_compatible_lift_after_commitments_and_backlog" if candidates_in_week else "no_lift_evidence"
                    else:
                        rejected = Counter()
                        for order in draw(con, route, inputs, start, config["seed"], attempts):
                            reason = try_pack(order, lane, start, compatible, free, station, headroom,
                                              demand - row["proposed"]["lb"], manifests)
                            if reason:
                                rejected[reason] += 1
                            else:
                                baseline.add_cargo(row["proposed"], order["gross_weight_lbs"],
                                                   baseline.cube(health.obj(order["data"])), order["pieces"])
                        row["rejected_packing"] = dict(rejected)
                        if row["proposed"]["awbs"]:
                            status = "admitted"
                        limit = min(rejected, key=lambda key: (-rejected[key], key)) if rejected else (
                            "packing_attempt_limit" if row["proposed"]["awbs"] else "legacy_packing_produced_no_orders")
                    row.update(status=status, limiting_constraint=limit)
                    for item in row["lift"]:
                        item["remaining_after_admissions_lb"], item["remaining_after_admissions_m3"] = free[item["id"]]
                result.append({"start_utc": health.utc(start), "end_utc": health.utc(end),
                               "weekly_budget_input_lb": budget, "window_budget_lb": window_budget, "score_denominator": weight,
                               "unallocated_demand_budget_lb": window_budget if not weight else 0,
                               "dc02_context": model.context(), "lanes": outcomes,
                               "station_pressure": {code: {"starting_headroom_lb": starting_headroom[code][0],
                                                            "starting_headroom_m3": starting_headroom[code][1],
                                                            "ending_headroom_lb": values[0],
                                                            "ending_headroom_m3": values[1]}
                                                    for code, values in headroom.items()}})
    return {"status": "calculated", "lift_factor": factor, "possible_otto_included": possible_otto,
            "excluded_directions": sorted(exclusions), "stations": stations, "weeks": result}


def compare(con, report, inventory, inputs, config, end):
    start = utc_time(report["snapshot"]["capture_utc"])
    if not start < end <= start + 90 * DAY:
        raise ValueError("Use a positive replay horizon within 90 days of the capture.")
    weeks = [(at, min(at + WEEK, end)) for at in range(int(start), int(end), WEEK)]
    lanes = config["directions"]
    if not isinstance(lanes, list) or not lanes or len(lanes) != len(set(lanes)):
        raise ValueError("Supply unique candidate directions.")
    for lane in lanes:
        direction(lane)
    for key in ("excluded_directions", "sensitivity_excluded_directions"):
        if not set(config.get(key, [])) <= set(lanes):
            raise ValueError("Excluded directions must appear in the candidate directions.")
    if not isinstance(config["seed"], str) or not config["seed"]:
        raise ValueError("Supply a nonempty packing seed.")
    interval = config["legacy_tick_minutes"]
    if type(interval) is not int or not 30 <= interval <= 1440:
        raise ValueError("The legacy tick cadence must be 30–1440 minutes.")
    slots = parse_slots(config, inputs, report, start, end)
    loss = bounded(config["reduced_lift_factor"], "reduced_lift_factor", high=1)
    reconstructed = legacy(con, inputs, weeks, interval * 60, config["seed"], inventory)
    args = con, report, inventory, inputs, config, weeks, slots
    primary = proposed(*args)
    return {"format": "pac-dc03-replay-v1", "snapshot": report["snapshot"], "inputs": report["inputs"],
            "horizon_end_utc": health.utc(end), "packing_seed": config["seed"],
            "packing_attempts_per_lane": config["packing_attempts_per_lane"], "candidate_directions": sorted(lanes),
            "producer_coverage": PRODUCERS, "legacy_tick_minutes": interval,
            "measured_historical_native_receipts_prior_7d": report["measured_native_order_receipts_prior_7d_by_market"],
            "historical_evidence_coverage": report["coverage"], "reconstructed_legacy": reconstructed, "proposed": primary,
            "reduced_lift": proposed(*args, factor=loss),
            "excluded_demand": proposed(*args, sensitivity_exclusions=config.get("sensitivity_excluded_directions", [])),
            "including_possible_otto": proposed(*args, possible_otto=True) if any(s.basis == "possible_otto" for s in slots) else None}
