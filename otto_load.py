"""Otto's view of the shared PAC dispatch manifest and loadsheet."""

import aircraft_performance
import cargo_manifest
import dispatch
import otto_cargo
import uld_load
import volume


class LoadError(ValueError):
    def __init__(self, message, reason, awbs, **limits):
        super().__init__(message)
        self.loading = dict(reason=reason, awbs=awbs, **limits)


def payload_limit(selected, room, message, *, ofp_payload=False):
    running = 0
    affected = []
    for item in selected:
        running += cargo_manifest.weight(item["gross_weight_lbs"])
        if running > room:
            affected.append(item["awb"])
    if affected:
        limits = {"filed_payload_lbs": room} if ofp_payload else {"room_lbs": room}
        raise LoadError(message, "ofp_payload" if ofp_payload else "payload", affected, **limits)


def ofp_payload_limit(ofp, code, profile, selected):
    """Explain a structural OFP rejection without accepting or changing the OFP."""
    weights = list(aircraft_performance.ofp_weights(ofp, code, profile))
    key, value, limit = max(weights, key=lambda row: row[1] - row[2])
    if value > limit:
        name = {"zfw_lbs": "zero-fuel", "tow_lbs": "take-off", "ldw_lbs": "landing"}[key]
        room = max(0, int(ofp["payload_lbs"] + limit - value))
        payload_limit(selected, room, f"The OFP exceeds its {name} weight limit. With this fuel and dry weight, "
                      f"allowable cargo is {room:,} lb. Regenerate the OFP for a feasible load.")


def cube(manifest, usable, enforce):
    total = 0
    affected = []
    for shipment in manifest["shipments"]:
        total += otto_cargo.shipment_volume(shipment, manifest.get("cargo_density"))
        if usable and total > usable + .01:
            affected.append(shipment["awb"])
    if enforce and affected:
        raise LoadError(f"The selected AWBs exceed the {usable:,.1f} m³ usable cargo volume.",
                        "volume", affected)
    return total


def pack(context, booking, selected, payload, room, profile, rules):
    payload_limit(selected, room, f"Selected freight exceeds the {room:,} lb payload limit with planned fuel.")
    # The preliminary builder exposes the exact shared cube calculation. Apply the
    # same release check here so a rejection includes the affected whole AWBs.
    manifest = context["build_dispatch_with_transfers"](
        booking, selected, room_lbs=room, preliminary=True, captain={"name": "Otto", "rank": "System operator"})
    if (len(manifest["shipments"]) != len(selected) or manifest["totals"]["weight_lbs"] != payload
            or any(not s.get("transfer") for s in manifest["shipments"])):
        raise ValueError("The loadsheet does not match the exact selected freight.")
    usable = volume.effective_capacity_m3(profile)
    occupied = cube(manifest, usable, volume.enabled(rules) or bool(manifest.get("usable_cube"))) if usable else None
    if (manifest.get("usable_cube") or {}).get("ok") is False:
        # The shared builder also enforces volume for unified demand even if the
        # extra Otto volume rule is disabled. Use its measured AWB cube here.
        raise LoadError("The manifested load exceeds the usable cargo volume.",
                        "volume", [item["awb"] for item in selected])
    return manifest, occupied, usable


def figures(booking, fuel, block_min, fleet, dry_weight, ofp):
    manifest = booking["dispatch"]
    weight = manifest["weights"]["payload_lbs"]
    weights = dict(manifest["weights"])
    if ofp:
        weights.update({key: ofp[key] for key in ("zfw_lbs", "tow_lbs", "ldw_lbs")})
    plan_fuel = dict(block_fuel_lbs=fuel["block"], trip_fuel_lbs=fuel["trip"],
                     taxi_fuel_lbs=fuel["taxi"], reserve_fuel_lbs=fuel.get("reserve", fuel.get("final_reserve")))
    paper = dispatch.paperwork(dict(manifest, weights=weights, fuel=plan_fuel, block_min=block_min),
                               fleet, booking, dow_override=dry_weight)
    sheet, limits = paper["loadsheet"], paper["limits"]
    if ofp:
        structural = aircraft_performance.ofp_weights(ofp, booking["aircraft"], fleet[booking["aircraft"]])
        limits.update((name, limit) for name, (_, _, limit) in zip(("mzfw", "mtow", "mlw"), structural))
    sheet["payload"] = weight
    profiles = {key: dict(uld=uld, cap_lbs=cap) for key, uld, cap in dispatch.position_profiles(manifest)}
    for pos, position in manifest.get("uld_position_limits", {}).items():
        equipment, envelope = next(iter(position["equipment"].items()))
        profiles[pos] = dict(uld=equipment, cap_lbs=envelope["gross_lbs"], cube_m3=envelope["cube_m3"])
    return dict(position_profiles=profiles,
                main_deck_limit_lbs=dispatch.main_deck_budget(booking["aircraft"]),
                awb_volume={item["awb"]: otto_cargo.shipment_volume(item, manifest.get("cargo_density"))
                            for item in manifest["shipments"]},
                figures=sheet, checks=dispatch.loadsheet_checks(sheet, limits), balance=paper["balance"],
                loading_brief=paper["loading_brief"],
                consolidation=uld_load.consolidation_space(manifest, booking.get("cargo_room_lbs"),
                                                           volume.effective_capacity_m3(fleet[booking["aircraft"]])))


def view(detail):
    booking = detail["booking"]
    manifest, mission = booking["dispatch"], booking["mission"]
    # Older stored manifests may have positions but no saved structural figures
    # or position-specific limits. Display only the data frozen with the flight.
    snapshot = detail.get("loadsheet_figures", {})
    awb_volume = snapshot.get("awb_volume", {})
    unload = (mission.get("soc_rotation") or {}).get("unload") or (mission.get("destination") or {}).get("icao")
    routing = booking.get("otto_cargo_routing") or {}
    return dict(deck=manifest.get("deck"), positions=manifest["positions"], totals=manifest["totals"],
                uld_handling_policy_version=manifest.get("uld_handling_policy_version"),
                retained_buildup=manifest.get("retained_buildup", False),
                shipments=[dict(awb=item["awb"], id=item.get("shipment_id"), contents=item.get("contents"),
                                pieces=item.get("pieces"), weight_lbs=item.get("weight_lbs"),
                                destination=item.get("destination"), shc=item.get("shc"),
                                handling_document=cargo_manifest.handling_document(item),
                                commercial_unload=routing.get(item.get("shipment_id"), {}).get("unload_station", unload),
                                volume_m3=awb_volume.get(item["awb"], (item.get("awb_doc") or {}).get("vol_m3"))) for item in manifest["shipments"]],
                room_lbs=detail["room_lbs"], volume_m3=detail.get("volume_m3"),
                cargo_weights=cargo_manifest.load_weights(manifest, booking.get("cargo_commercial")),
                commercial_unload=unload,
                available_volume_m3=detail.get("available_volume_m3")) | {key: value for key, value in snapshot.items() if key != "awb_volume"}
