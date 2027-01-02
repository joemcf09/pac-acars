"""Whole-unit custody evidence for commercial warehouse transfers."""
from collections import defaultdict
from decimal import Decimal

import cargo_manifest


def recorded_onward(item, station):
    data = item["data"]
    path = data.get("organic_export_path") or data.get("strategic_export_path")
    if not isinstance(path, list) or not path or path[-1] != item["destination"]:
        return None
    itinerary = [item["origin"], *path]
    if station in itinerary[:-1]:
        return itinerary[itinerary.index(station) + 1]
    return None


def arrival_units(dispatch, shipments, station):
    """Record each physical unit once in the existing arrival transaction."""
    onward = {row["awb"] for row in shipments if (row.get("destination") or {}).get("icao") != station}
    evidence = {}
    for position in dispatch.get("positions", ()):
        intact = position.get("warehouse_action") == "intact_transfer"
        if (position.get("uld") in ("BULK", "COMPACT") or position.get("protected_equipment") and not intact
                or position.get("commercial_unload") != station
                or position.get("consolidation_restriction") not in (None, "intact_transfer")):
            continue
        units = position.get("allocations") or []
        awbs = {line["awb"] for line in units}
        layout = dispatch.get("uld_position_limits", {}).get(position["pos"])
        if not awbs or not awbs <= onward or not layout or not layout.get("height_in"):
            continue
        for awb in awbs:
            evidence.setdefault(awb, {"units": [], "expected": []})["expected"].append(position["unit"])
        evidence[min(awbs)]["units"].append(dict(
            unit=position["unit"], uld=position["uld"], tare_lbs=position["tare_lbs"],
            height_in=position["max_piece_height_in"] if intact else layout["height_in"],
            contour=layout.get("contour"),
            allocations=[{key: line[key] for key in ("awb", "weight_lbs", "pieces", "volume_m3")}
                         for line in units]))
    return evidence


def arriving_groups(prepared, unload):
    """Find complete connected sets. One AWB can occupy several linked units."""
    by_arrival = defaultdict(dict)
    for item, sources in prepared:
        if prior := item.get("commercial_uld"):
            by_arrival[prior["arrival"]][item["awb"]] = (item, sources)
    for arrived in by_arrival.values():
        units = {}
        for item, _ in arrived.values():
            for unit in item["commercial_uld"]["units"]:
                units[unit["unit"]] = unit
        remaining = dict(arrived)
        while remaining:
            awbs = {next(iter(remaining))}
            pending = list(awbs)
            group = {}
            for awb in pending:
                if awb not in remaining:
                    continue
                item, _ = remaining.pop(awb)
                for identity in item["commercial_uld"]["expected"]:
                    if identity in units and identity not in group:
                        unit = group[identity] = units[identity]
                        linked = {line["awb"] for line in unit["allocations"]} - awbs
                        pending.extend(sorted(linked))
                        awbs.update(linked)
            if awbs <= arrived.keys() and group and group_matches(group, awbs, arrived, unload):
                yield group.values(), awbs


def group_matches(group, awbs, arrived, unload):
    """Preserve only current, complete ordinary freight and one commercial endpoint."""
    allocations = defaultdict(list)
    for identity, unit in group.items():
        for line in unit["allocations"]:
            item, _ = arrived[line["awb"]]
            if identity not in item["commercial_uld"]["expected"]:
                return False
            allocations[line["awb"]].append(line)
    mixed = len({arrived[awb][0]["destination"] for awb in awbs}) > 1
    for awb in awbs:
        item, sources = arrived[awb]
        routing = item.get("routing") or {}
        if (any(source.reason is not None for source in sources) or item.get("truck")
                or routing.get("route_compatible") is False
                or (routing.get("unload_station") or unload) != unload
                or mixed and recorded_onward(item, item.get("current_station")) != unload
                or not set(item["commercial_uld"]["expected"]) <= group.keys()):
            return False
        lines = allocations[awb]
        if (sum(line["pieces"] for line in lines) != item["pieces"]
                or cargo_manifest.total(line["weight_lbs"] for line in lines) != item["gross_weight_lbs"]
                or sum(cargo_manifest.weight(line["volume_m3"]) for line in lines)
                != cargo_manifest.weight(item["data"]["awb_doc"]["vol_m3"])):
            return False
    return True


def quantities(unit):
    return (sum((cargo_manifest.weight(line["weight_lbs"]) for line in unit["allocations"]), Decimal(0)),
            sum((cargo_manifest.weight(line["volume_m3"]) for line in unit["allocations"]), Decimal(0)))
