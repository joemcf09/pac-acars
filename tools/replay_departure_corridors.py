"""Plan matched cold-market departures with the tracked catalogue and DC-06 capture."""
from argparse import ArgumentParser
from contextlib import closing, nullcontext
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root), str(root / "tests")]
from otto_fixtures import stock
from replay_dc06_ablation import ARMS, conditions

cases = [
    ("PAC1094", "B752F"), ("PAC1094", "B763F"), ("PAC1001", "B763F"), ("PAC1002", "B752F"),
    ("PAC1004", "B763F"), ("PAC1009", "B733F"), ("PAC1017", "B738F"), ("PAC1024", "B763F"),
    ("PAC1022", "B738F"), ("PAC1058", "B732F"), ("PAC7003", "B748F"), ("PAC7005", "B748F"), ("PAC3023", "B77F"),
    ("PAC3022", "B77F"), ("PAC2016", "B763F"), ("PAC2004", "B763F"),
    ("PAC7001", "B748F", "PAC7008"), ("PAC1469", "B748F", "PAC7014"), ("PAC7001", "B748F", "PAC7009"),
    ("PAC7008", "B748F"), ("PAC1469", "B748F"), ("PAC1045", "B763F"), ("PAC1093", "B763F"),
]
now = 1798588800


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--scratch", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--road-radius", type=int, choices=(0, 300), default=300)
    parser.add_argument("--ablation", action="store_true", help="Compare the existing spot signal and its directional fallback with road inference off.")
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Choose a new output file.")
    records = []
    with TemporaryDirectory(prefix="dc06-corridor-", dir=args.scratch) as data:
        os.environ.update(PAC_DATA_DIR=data, PAC_STAGING="1")
        import app as A
        import cargo_departures as D
        import cargo_network as N
        import cargo_orders as O
        import cargo_markets
        import cargo_management
        import cargo_revenue
        import economics
        import cargo_tariffs
        import commodity_catalog

        for index, (route_id, code, *following) in enumerate(cases):
            route = A.ROUTES[route_id]
            origin, arrival = route["origin"]["icao"], route["destination"]["icao"]
            onward = A.ROUTES[following[0]] if following else None
            unload = onward["destination"]["icao"] if onward else arrival
            lacking = bool(onward and code not in onward["aircraft"])
            market_reference = cargo_markets.potential_market(origin, unload)
            road_radius = args.road_radius if not args.ablation else 0
            for arm in ("A", "B", "B-proxy") if args.ablation else (False, True):
                enabled = ARMS[arm][1] if args.ablation else arm
                rules = A.settings() | {O.SETTING: True, D.SETTING: enabled,
                                         commodity_catalog.SETTING: True, cargo_tariffs.SETTING: True}
                db = Path(data) / f"case-{index}-{arm}.db"
                with (patch.object(A, "DB_PATH", db), patch.object(A, "settings", return_value=rules),
                      conditions(arm) if args.ablation else nullcontext()):
                    mission = O.empty_offer(route)
                    room = A.stock_payload_limit(route, code)
                    if onward:
                        if lacking:
                            onward = dict(onward, aircraft=[*onward["aircraft"], code])
                        room = min(room, A.stock_payload_limit(onward, code))
                        mission.update(soc_rotation=dict(id=f"fixture:{index}", stop="technical", technical_origin=False,
                                                          unload=unload, load_sector=0, technical_stops=[arrival]),
                                       rotation_payload_sectors=[dict(onward, ground_before_min=90)])
                    if route_id == "PAC1094":
                        stock(A, 153, now=now, origin="KCVG", destination="KCLT", aircraft=code, weight_lbs=2400)
                        stock(A, 1, now=now, origin=origin, destination=unload, aircraft=code, weight_lbs=2400)
                        _, truck, _ = stock(A, 1, now=now, origin=origin, destination="KLAX", aircraft=code, weight_lbs=2400)[0]
                        with A.db() as con:
                            row = con.execute("SELECT data FROM cargo_shipments WHERE id=?", (truck,)).fetchone()
                            con.execute("UPDATE cargo_shipments SET data=? WHERE id=?", (
                                json.dumps(json.loads(row["data"]) | {O.SETTING: True}), truck))
                    with closing(A.db()) as con:
                        routed = D.routing(mission, rules) if road_radius else mission
                        available = N.transfer_options(con, origin, arrival, A.scheduled_connectivity(con),
                                                      now=now, release_fields=True, mission=routed)
                        selected = A.automatic_cargo(con, routed, code, room=room, now=now, eligible=available)
                        config = cargo_management.current(con, rules, O.policy(rules))[0]
                        spot = D.estimate(con, routed, code, A.FLEET, room, selected, config, now)
                        new = D.capture(con, vars(A), routed, code, room, selected, now,
                                        arrival_at=now+route["target_block_min"]*60) if enabled else []
                        booked = dict(mission=mission, aircraft=code, ofp=None, flight_number=route_id,
                                      requested_at=now, manifest_seed="dc06-fixture")
                        manifest = A.build_dispatch_with_transfers(booked, [*selected, *(new or [])], room_lbs=room,
                            captain={"id": "PAC-OPS", "name": "PAC Operations"})
                        modeled = None
                        if not onward:
                            distance = route["distance_nm"]
                            booked.update(dict(dispatch=manifest, cargo_accounting_version=cargo_revenue.VERSION))
                            booked.update(economics.booking_freight_terms(routed, code, A.FLEET, rules, distance))
                            A.prepare_cargo_commercial(con, booked)
                            fuel = A.plan_estimate(route, code)["fuel"]
                            estimate = economics.estimate(routed, code, A.FLEET, rules, distance,
                                                          manifest["totals"]["weight_lbs"], route["target_block_min"],
                                                          fuel["trip"]+fuel["taxi"], booking=booked)
                            road = sum(N.station_distance(arrival, item["destination"]) * 1.15078 * 1.25 * 2.26
                                       for item in selected if item.get("departure_road_feeder"))
                            modeled = dict(revenue=estimate["revenue"], costs=estimate["costs"],
                                           estimated_road_cost=round(road), contribution=round(estimate["profit"]-road))
                        records.append(dict(route_id=route_id, code=code, origin=origin, unload=unload,
                            next_sector=following[0] if following else None, replay_only_equipment=lacking,
                            target_pct=45 if enabled else None, room_lbs=room, eligible_awbs=len(available),
                            existing_loaded_lbs=sum(x["gross_weight_lbs"] for x in selected),
                            supplemental_awbs=len(new or []), supplemental_destinations=sorted({x["destination"] for x in new or []}),
                            gross_lbs=manifest["weights"]["payload_lbs"], net_lbs=manifest["totals"]["weight_lbs"],
                            tare_lbs=manifest["totals"].get("uld_tare_lbs", 0),
                            market=market_reference, ablation_arm=arm if args.ablation else None,
                            market_strength=D.market_strength(config, origin, unload, mission,
                                                              datetime.fromtimestamp(now, timezone.utc).date()),
                            target_net_lbs=spot["target_lbs"], market_budget_lbs=spot["market_budgets"].get(unload, 0),
                            potential_supplement_lbs=spot["supplemental_lbs"] if enabled else 0,
                            gross_cube=manifest.get("usable_cube"), projected_finance=modeled,
                            road_radius_nm=road_radius,
                            road_feeder_awbs=sum(bool(x.get("departure_road_feeder")) for x in selected)))
            print(records[-1], flush=True)
    args.output.write_text(json.dumps(records,indent=2)+"\n")


if __name__ == "__main__":
    main()
