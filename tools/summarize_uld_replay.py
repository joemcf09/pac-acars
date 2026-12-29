"""Condense matched corridor replay evidence without treating listed AWBs as delivered cargo."""
from argparse import ArgumentParser
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path


def ratio(total, divisor):
    return total / divisor if divisor else None


def sector_totals(flights):
    weight = sum(sector["payload"] for sector in flights)
    revenue = sum(sector["cents"] for sector in flights) / 100
    cost = sum(sector["cost"] for sector in flights)
    volume = sum(sector.get("volume_m3") or 0 for sector in flights)
    room = sum(sector["room_lbs"] for sector in flights)
    tonne_km = sum(sector["payload"] * .00045359237 * sector["distance_nm"] * 1.852 for sector in flights)
    short_ton_miles = sum(sector["payload"] / 2000 * sector["distance_nm"] * 1.150779448 for sector in flights)
    handling = sum(sector["costs"].get("handling", 0) for sector in flights)
    contribution = sum(sector["contribution"] for sector in flights)
    allocated = [sector["allocated"] for sector in flights if sector["allocated"] is not None]
    parts = [sector["packing"] for sector in flights]
    position_weights = [percent for part in parts for percent in part["position_weight_pct"]]
    position_volumes = [percent for part in parts for percent in part["position_cube_pct"]]
    flight_volumes = [sector["reconciliation"]["volume_pct"] for sector in flights
                      if sector["reconciliation"].get("volume_pct") is not None]
    positions = sum(p["positions"] for p in parts)
    slots = sum(p["available_positions"] for p in parts)
    break_even = (ratio((cost - handling) * weight, (revenue - handling) * len(flights))
                  if revenue > handling else None)
    return dict(sectors=len(flights), freight_usd=revenue, cost=cost, contribution=contribution,
                fully_allocated_contribution=sum(allocated) if len(allocated) == len(flights) else None,
                fully_allocated_cost=revenue - sum(allocated) if len(allocated) == len(flights) else None,
                margin_pct=ratio(100 * contribution, revenue), carried_sector_lbs=weight,
                feasible_gross_room_lbs=room, equipment_tare_lbs=sum(p["tare_lbs"] for p in parts),
                loaded_payload_lbs=sum(p["loaded_lbs"] for p in parts), cargo_m3=volume, tonne_km=tonne_km,
                net_payload_utilization_pct=ratio(100 * weight, room),
                loaded_payload_utilization_pct=ratio(100 * sum(p["loaded_lbs"] for p in parts), room),
                average_flight_cube_utilization_pct=ratio(sum(flight_volumes), len(flight_volumes)),
                occupied_positions=positions, position_utilization_pct=ratio(100 * positions, slots),
                average_position_gross_utilization_pct=ratio(sum(position_weights), len(position_weights)),
                average_position_cube_utilization_pct=ratio(sum(position_volumes), len(position_volumes)),
                awbs_per_uld=ratio(sum(p["awb_allocations"] for p in parts), positions),
                realized_revenue_per_lbs=ratio(revenue, weight), direct_cost_per_carried_lb=ratio(cost, weight),
                realized_revenue_per_tonne_km=ratio(revenue, tonne_km), direct_cost_per_tonne_km=ratio(cost, tonne_km),
                realized_revenue_per_short_ton_mile=ratio(revenue, short_ton_miles),
                direct_cost_per_short_ton_mile=ratio(cost, short_ton_miles),
                revenue_per_completed_sector=ratio(revenue, len(flights)),
                estimated_break_even_lbs_per_sector=break_even,
                estimated_break_even_payload_utilization_pct=ratio(100 * break_even * len(flights), room)
                if break_even is not None else None,
                binding_constraints=Counter(s["reconciliation"].get("constraint") or "unrecorded" for s in flights),
                empty_sectors=sum(not s["payload"] for s in flights),
                sectors_under_twenty_pct=sum(s["payload"] < .2 * s["room_lbs"] for s in flights))


def release_rejections(releases):
    # This is exposure across release reviews. A shipment can appear on more than one review.
    totals = defaultdict(lambda: {"awbs_offered": 0, "pounds_offered": 0})
    for release in releases:
        for candidate in release["eligibility"]:
            if candidate["eligible"]:
                continue
            reason = candidate["reason"] or "unrecorded"
            totals[reason]["awbs_offered"] += 1
            totals[reason]["pounds_offered"] += candidate["pounds"]
    return dict(totals)


def observed_origin_outcomes(awbs):
    # Arrival includes the first flight's block time. The records do not isolate warehouse dwell.
    status = defaultdict(lambda: {"awbs": 0, "lbs": 0})
    collected_hours = []
    for awb in awbs:
        if awb["origin"] != "VHHH":
            continue
        status[awb["status"]]["awbs"] += 1
        status[awb["status"]]["lbs"] += awb["pounds"]
        first_departure = next((event for event in awb["events"]
                                if event["event"] == "FLIGHT_ARRIVAL" and event["dep"] == "VHHH"), None)
        if first_departure:
            collected_hours.append((first_departure["time"] - awb["created"]) / 3600)
    return dict(by_status=dict(status), awbs_with_observed_first_arrival=len(collected_hours),
                mean_hours_creation_to_first_sector_arrival=ratio(sum(collected_hours), len(collected_hours)))


def outcome(data, source):
    sectors = [row for row in data["sectors"] if row["departed"] is not None and row["arrived"] is not None]
    groups = defaultdict(list)
    rotations = defaultdict(list)
    for sector in sectors:
        groups[(sector["origin"], sector["destination"])].append(sector)
        rotations[sector["instance"]].append(sector)
    complete = {name for name, legs in rotations.items() if len(legs) == 4 and legs[-1]["destination"] == "VHHH"}
    corridor = {key: sector_totals(legs) for key, legs in sorted(rotations.items()) if key in complete}
    path_sectors = defaultdict(list)
    path_rotations = Counter()
    for name in sorted(complete):
        legs = rotations[name]
        endpoint = legs[1]["destination"]
        path = f"VHHH–PANC–{endpoint}–PANC–VHHH"
        path_rotations[path] += 1
        path_sectors[path].extend(legs)
    statuses = data["cargo_accounting"]["network_native"]
    expiry = {key: value for key, value in statuses.items() if key.endswith(("EXPIRED", "WITHDRAWN"))}
    reasons = Counter(data["release_holds"].values())
    total = dict(fixture=data["fixture"], scenario=data["scenario"], packing=data["packing"], input_hash=source,
                 loading_priority=data["loading_priority"], matched_admissions=data["matched_admissions"],
                 network_background=data["network"], by_aircraft=data["network_by_aircraft"],
                 by_operator=data["network_by_operator"], treasury=data["treasury"], fleet_cash=data["fleet_cash"],
                 warehouse=data["warehouse_reconciliation"], daily_intake=data["daily_intake"],
                 intake_by_status=statuses, expiry_or_withdrawal=expiry,
                 return_to_service=len(data["maintenance_returns"]), days_flown=len(data["daily"]),
                 scheduled_dedicated_departures=sum(data["daily"].values()) + data["daily_missed"],
                 dedicated_actual_outbound=sum(data["daily"].values()), holds_by_reason=reasons,
                 dedicated_all=sector_totals(sectors), dedicated_flow=data["flow"], final_destinations=data["by_endpoint"],
                 dedicated_rejection_exposures=release_rejections(data["release_eligibility"]),
                 observed_vhhh_awbs=observed_origin_outcomes(data["awbs"].values()),
                 all_vhhh_destinations=data["all_destination_balance"],
                 reverse_cargo=data["cargo_accounting"]["north_america_to_asia"],
                 connections=data["connection_windows"], otto_due_worker_ms=data["worker_ms"],
                 dedicated_by_sector={f"{a}–{b}": sector_totals(rows) for (a, b), rows in sorted(groups.items())},
                 complete_rotations=len(complete), unfinished_rotations=len(rotations) - len(complete),
                 complete_by_corridor={path: dict(rotations=path_rotations[path], **sector_totals(legs))
                                       for path, legs in path_sectors.items()},
                 complete_rotation_totals=sector_totals([s for s in sectors if s["instance"] in complete]),
                 positive_complete_rotations=sum(row["contribution"] > 0 for row in corridor.values()))
    assert not data["treasury"]["bridge_difference"]
    assert sum(s["cents"] for s in sectors) == data["reconciled_awb_cents"]
    total["dedicated_recognized_cents"] = data["reconciled_awb_cents"]
    return total


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("inputs", nargs="+", type=Path)
    args = parser.parse_args()
    runs = []
    for path in args.inputs:
        raw = path.read_bytes()
        runs.append(outcome(json.loads(raw), sha256(raw).hexdigest()))
    print(json.dumps({"runs": runs}, sort_keys=True, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
