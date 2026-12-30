"""Otto's station inventory and release routing. Human transfer rules live in cargo_network."""

from functools import cache
import json

import cargo_discretionary
import cargo_manifest
import cargo_network
import cargo_revenue
import uld_load
import volume


ROUTE_COMPATIBLE = "route_compatible"
ALL_AVAILABLE = "all_available"


def scope(inputs):
    value = inputs.get("cargo_scope", ROUTE_COMPATIBLE)
    if value not in (ROUTE_COMPATIBLE, ALL_AVAILABLE):
        raise ValueError("Choose route-compatible cargo or all available cargo.")
    return value


def classifier(routes, origin, arrival):
    onward = {(r.get("destination") or {}).get("icao") for r in routes
              if r.get("category") == "Scheduled" and (r.get("origin") or {}).get("icao") == arrival}

    @cache
    def classify(final, allow_partner=True):
        partner = cargo_network.gateway_partner(arrival, final) if allow_partner and final != arrival and final not in onward else None
        if final == arrival:
            kind = "direct"
        elif final in onward:
            kind = "onward"
        elif partner:
            kind = "partner"
        elif cargo_network.nearby(arrival, final):
            kind = "ground"
        else:
            kind = "consolidation"
        before = cargo_network.station_distance(origin, final)
        after = cargo_network.station_distance(arrival, final)
        result = dict(classification=kind, route_compatible=kind != "consolidation",
                      farther_from_destination=before is not None and after is not None and after > before)
        if partner:
            result["partner"] = partner
        return result

    return classify


def classification(routes, origin, arrival, final, data, *, classify=None, allow_partner=True, dispatch_policy=None, exclusion=None):
    baseline = (classify or classifier(routes, origin, arrival))(final, allow_partner)
    if not data.get("unified_persistent_cargo"):
        return baseline
    compatible, truck = cargo_network.eligible_sector(routes, origin, arrival, final, data,
                                                       dispatch_policy=dispatch_policy, exclusion=exclusion)
    if baseline.get("partner") and (not compatible or truck and data.get("truck_from") != arrival):
        return baseline
    kind = "direct" if final == arrival else "ground" if truck else "onward" if compatible else "consolidation"
    return dict({key: value for key, value in baseline.items() if key != "partner"},
                classification=kind, route_compatible=compatible)


def cargo_problem(con, item, held, mission, confirmed_custody):
    if item["id"] in held[0] or item["awb"] in held[1]:
        return f"AWB {item['awb']} is reserved on another manifest."
    return cargo_network.allocation_problem(con, item, mission, confirmed_custody=confirmed_custody)


def available_stock(con, origin, now, held):
    return (cargo_network.waiting_transfers(con, origin, now, release_fields=True), held,
            cargo_network.station_bridge_custody(con, origin))


def shipments(con, origin, arrival, routes, now, cargo_scope, *, shipment_ids=None, mission=None, blocked=None, stock=None,
              discretionary_settings=None):
    """List available freight or reread the exact requested IDs in caller order."""
    if shipment_ids is not None:
        cargo_network.validate_transfer_ids(shipment_ids)
    if stock is None:
        rows = cargo_network.waiting_transfers(con, origin, now, shipment_ids=shipment_ids, release_fields=True)
        controlled = discretionary_settings is not None and discretionary_settings.get("unified_persistent_cargo") is True
        held = cargo_network.current_manifest_refs(con, include_otto=controlled) if rows else (set(), set())
        confirmed_custody = cargo_network.station_bridge_custody(con, origin) if rows and shipment_ids is None else None
    else:
        rows, held, confirmed_custody = stock
    if not rows and shipment_ids is None:
        return []
    classify = classifier(routes, origin, arrival)
    mission = mission or {}
    available = {}
    dispatch_policy = cargo_network.revised_dispatch()
    for row in rows:
        item = dict(row)
        data = item["data"] = cargo_network.shipment_data(item["data"])
        if problem := cargo_manifest.problem(item):
            if shipment_ids is not None:
                raise ValueError(problem)
            if blocked is not None:
                blocked.append(cargo_network.transfer_exclusion(row, "integrity", problem))
            continue
        exclusion = [] if blocked is not None else None
        routing = classification(routes, origin, arrival, row["destination"], data, classify=classify,
                                 allow_partner=not cargo_network.external_custody(row["booking_key"], data),
                                 dispatch_policy=dispatch_policy, exclusion=exclusion)
        incompatible = not routing["route_compatible"]
        route_exclusion = None
        category = exclusion[0] if exclusion else "connection"
        if incompatible and blocked is not None:
            route_exclusion = cargo_network.transfer_exclusion(row, "route", cargo_network.EXCLUSION_REASONS[category], category)
        if incompatible and cargo_scope == ROUTE_COMPATIBLE:
            if route_exclusion:
                blocked.append(route_exclusion)
            continue
        problem = cargo_problem(con, item, held, mission, confirmed_custody)
        if problem:
            if shipment_ids is not None:
                raise ValueError(problem)
            if blocked is not None:
                blocked.append(cargo_network.transfer_exclusion(row, "restriction", problem, cargo_network.exclusion_category(problem)))
            continue
        if cargo_discretionary.controlled_warehouse(discretionary_settings, data):
            allow = (cargo_scope == ALL_AVAILABLE and cargo_discretionary.eligible_mission(mission)
                     and cargo_discretionary.enabled(discretionary_settings, cargo_discretionary.STAFF))
            evidence = cargo_network.commercial_routing(routes, origin, arrival, item, routing["route_compatible"],
                routing["classification"] == "ground", routing.get("partner"), allow=allow)
            evidence["staff_authorization_required"] = evidence["discretionary"]
            if not evidence["manual_allowed"]:
                if blocked is not None:
                    blocked.append(dict(cargo_network.transfer_exclusion(row, "route", evidence["reason"], category), routing=evidence))
                continue
            routing = {**routing, **evidence}
        elif route_exclusion:
            blocked.append(route_exclusion)
        receipt = item.pop("receipt")
        item.update(routing=routing, truck=routing["classification"] == "ground",
                    customer_deadline=cargo_network.retained_deadline(
                        receipt if item["booking_key"].startswith("ORDER:") else None, data))
        available[item["id"]] = item
    if shipment_ids is None:
        return list(available.values())
    if any(sid not in available for sid in shipment_ids):
        raise ValueError("A selected shipment is no longer available for this route. Refresh the load sheet.")
    return [available[sid] for sid in shipment_ids]


def cargo_rows(con, items, dep, arr):
    commercial = cargo_revenue.interline_estimates(con, items, dep, arr, cargo_network.station_distance)
    return [{**{key: item[key] for key in ("id", "awb", "destination", "commodity", "gross_weight_lbs",
                                          "truck", "pieces", "customer_deadline", "routing", "current_station")},
             "volume_m3": shipment_volume(item["data"]), "shc": uld_load.handling_codes(item),
             "consolidation": uld_load.consolidation_status(item), "interline": ({key: item["data"]["interline"].get(key) for key in ("from_va", "from_name")}
                                                               if isinstance(item["data"].get("interline"), dict) else None),
             "commercial": commercial.get(item["id"])} for item in items]


def shipment_volume(shipment, cargo_density=None):
    _, cubic = volume.consignment(dict(shipments=[shipment], positions=shipment["unit_details"],
                                       cargo_density=cargo_density or {}))
    return cubic


def versions(items):
    return [[item["id"], item["updated_at"], item["handling"], item["gross_weight_lbs"], item["routing"]]
            for item in items]
