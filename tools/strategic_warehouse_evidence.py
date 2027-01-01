"""Reconcile an isolated strategic stock fixture using PAC's live read paths."""
from collections import Counter
import json

SOURCES = ("VHHH", "ZSPD")
GATEWAYS = {"PANC", "KCVG", "KLAX", "KONT", "KMIA", "LIMC"}
PHYSICAL = {"AT_STATION", "HELD_AT_STATION", "BOOKED", "AWAITING_PARTNER"}


def inventory(app, con, stations, config, now):
    import cargo_network
    import warehouses

    onboard = warehouses.onboard_cargo(con)
    snapshot = warehouses.station_inventory(con, config, stations=stations, now=now)
    counts = {station: Counter() for station in stations}
    records = []
    for row in con.execute("""SELECT s.*,(SELECT details FROM cargo_movements m WHERE m.shipment_id=s.id
            AND m.event_type='ORDER_RECEIVED' ORDER BY m.event_time,m.id LIMIT 1) receipt
        FROM cargo_shipments s WHERE s.current_station IN (SELECT value FROM json_each(?))
        ORDER BY s.current_station,s.awb""", (json.dumps(sorted(stations)),)):
        station, state, pounds = row["current_station"], row["status"], row["gross_weight_lbs"]
        data = cargo_network.shipment_data(row["data"])
        path = data.get("organic_export_path") or data.get("strategic_export_path") or []
        next_stop = data.get("connection") or data.get("truck_from") or row["destination"]
        if isinstance(path, list) and path:
            next_stop = (path[path.index(station)+1] if station in path and path.index(station)+1 < len(path)
                         else path[0] if station == row["origin"] else row["destination"])
        elif row["origin"] != station and next_stop == station:
            next_stop = row["destination"]
        if row["id"] in onboard:
            category = "onboard"
        elif state not in PHYSICAL:
            category = "terminal"
        elif cargo_network.external_custody(row["booking_key"], data):
            category = "interline"
        elif any(data.get(key) for key in ("contract", "contract_id", "recovery", "customer_ref")):
            category = "protected"
        elif row["origin"] != station:
            category = "transfer"
        elif path or data.get("generation_source") == "strategic_export":
            category = "strategic_local"
        elif data.get("generation_source") == "daily_scheduled":
            category = "ordinary_local"
        else:
            category = "other_local"
        counts[station][category] += pounds
        reserved = bool(row["reserved_booking_key"] or state == "BOOKED")
        active_claim = bool(row["claimed_by"] and (row["claimed_until"] or 0) >= now)
        records.append(dict(station=station, awb=row["awb"], origin=row["origin"], final=row["destination"],
            next_unload=next_stop, strategic_path=path, source=data.get("generation_source"), category=category,
            status=state, lbs=pounds, reserved=reserved, active_claim=active_claim,
            age_hours=round((now-row["created_at"])/3600, 2), commodity=row["commodity"], handling=row["handling"],
            deadline=cargo_network.retained_deadline(row["receipt"], data)))
    return {code: dict(snapshot[code], source_lbs=counts[code],
                       classified_warehouse_lbs=sum(lbs for kind,lbs in counts[code].items() if kind not in ("onboard","terminal")))
            for code in sorted(stations)}, records


def routes_and_loads(app, con, routes, markets, config, now):
    import cargo_orders
    import cargo_network
    import cargo_supply
    import cargo_daily
    import warehouses

    graph = app.daily_export_graph(routes, app.settings(), config)
    if graph is None:
        return [], []
    payload = app.daily_stock_payload(con)
    occupied = warehouses.admission_inventory(con)
    waiting = cargo_supply.waiting_by_sector(con)
    queue = cargo_daily.queue_reference(markets)
    fields = config["fields"]

    def feasible(route):
        lane = markets.get((route["origin"]["icao"], route["destination"]["icao"]))
        return bool(lane and lane.reference and set(route["aircraft"]).intersection(lane.capacities))

    alternatives = []
    for origin in SOURCES:
        preferred = config["overrides"].get(origin, {}).get("organic_export_gateways", ())
        published_paths = getattr(graph, "export_paths", graph._export_paths)
        for final, choices in published_paths(origin, preferred).items():
            if graph.regions[final] != "NA":
                continue
            seen = set()
            for rank, (_, market) in enumerate(choices, 1):
                tech = [row["destination"]["icao"] for leg in market.legs for row in leg.get("rotation_path", ())[:-1]]
                gateways = tuple(sorted((set(market.path) | set(tech)) & (GATEWAYS | set(preferred))))
                if not gateways or gateways in seen:
                    continue
                seen.add(gateways)
                valid = graph._usable_market(market, feasible, public_only=True)
                legs = valid.legs if valid else market.legs
                sectors = [(leg["origin"]["icao"], leg["destination"]["icao"]) for leg in legs]
                alternatives.append(dict(origin=origin, final=final, published_rank=rank, gateways=gateways,
                    commercial_path=market.path, technical_stops=tech, feasible=bool(valid),
                    intermediate_factors={code:cargo_supply.transfer_pressure(code, occupied, config)[2]
                                          for code in market.path[:-1]},
                    sector_lift=[dict(origin=dep, destination=arr, published_net_lbs=queue(leg),
                        waiting_lbs=waiting.get((dep, arr), 0),
                        queue_factor=cargo_supply.queue_pressure(leg, waiting.get((dep, arr), 0), app.FLEET, 0, fields, queue_load=queue),
                        confirmed_services=[ref for ref in markets[dep, arr].references if ref["rationale"] == "Assigned aircraft"]
                            if (dep, arr) in markets else []) for leg,(dep,arr) in zip(legs, sectors, strict=True)]))

    loads = []
    for origin in SOURCES:
        for final in ("PANC", "KCVG", "KLAX"):
            lane = markets.get((origin, final))
            for equipment in ("B77F", "B748F"):
                if not lane or equipment not in lane.capacities:
                    loads.append(dict(origin=origin, commercial_unload=final, equipment=equipment,
                                      available=False, constraint="No matching eligible published service"))
                    continue
                reference_net, gross, source = lane.capacities[equipment]
                offer = cargo_orders.empty_offer(source)
                physical = source.get("rotation_path", ())
                if physical:
                    offer = dict(offer, destination=physical[0]["destination"], soc_rotation=dict(unload=final,
                        id=source["id"], load_sector=0, stop="technical", technical_origin=False,
                        technical_stops=[leg["destination"]["icao"] for leg in physical[:-1]]))
                offered = cargo_network.waiting_transfers(con, origin, now)
                eligible = cargo_network.transfer_options(con, origin, final, routes, now=now, mission=offer, release_fields=True)
                selected = app.automatic_cargo(con, offer, equipment, room=gross, now=now, eligible=eligible)
                booking = dict(mission=offer,aircraft=equipment,flight_number=source["id"],requested_at=now,manifest_seed="audit")
                manifest = app.build_dispatch_with_transfers(booking, selected, room_lbs=gross)
                loads.append(dict(origin=origin, commercial_unload=final, equipment=equipment, available=True,
                    technical_stops=[leg["destination"]["icao"] for leg in physical[:-1]], reference_net_lbs=reference_net,
                    achievable_gross_lbs=payload(source, equipment), available_unreserved_lbs=sum(item["gross_weight_lbs"] for item in offered),
                    eligible_lbs=sum(item["gross_weight_lbs"] for item in eligible), eligible_awbs=len(eligible),
                    packed_net_lbs=manifest["totals"]["weight_lbs"], packed_gross_lbs=manifest["weights"]["payload_lbs"],
                    packed_awbs=len(selected), packed_cube=manifest.get("usable_cube"),
                    onward_lbs=sum(item["gross_weight_lbs"] for item in selected if item["destination"] != final)))
    return alternatives, loads


def snapshot(app, con, routes, markets, config, now, path_details):
    stations = set(SOURCES) | GATEWAYS | {row["final"] for row in path_details}
    inventory_by_station, records = inventory(app, con, stations, config, now)
    alternatives, loads = routes_and_loads(app, con, routes, markets, config, now)
    return dict(stations=inventory_by_station, inventory=records, selected_paths=path_details,
                gateway_alternatives=alternatives, loads=loads)
