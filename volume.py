"""Aircraft cargo capacity, planned commodity density, and manifested load factors.

Fleet volumes cover the main deck and lower holds. Manifested volume comes from the air waybills or, before
they are written, from the same commodity densities used to plan the consignment.
"""
from __future__ import annotations

FT3_PER_M3 = 35.3147
LB_PER_KG = 2.20462


def capacity_m3(ac):
    ft3 = (ac or {}).get("cargo_volume_ft3")
    try:
        return float(ft3) / FT3_PER_M3 if ft3 and float(ft3) > 0 else None
    except (TypeError, ValueError):
        return None


def consignment(d):
    """(weight_lbs, volume_m3) of everything manifested on a dispatch, or (0, 0) when nothing is."""
    import shipments
    from cargo_manifest import total

    d = d or {}
    shipments_with_cube = [s for s in d.get("shipments") or [] if (s.get("awb_doc") or {}).get("vol_m3")]
    known = {s.get("awb") for s in shipments_with_cube}
    weights = [s.get("weight_lbs") or 0 for s in shipments_with_cube]
    vol = sum(s["awb_doc"]["vol_m3"] for s in shipments_with_cube)
    if len(shipments_with_cube) == len(d.get("shipments") or []) and shipments_with_cube:
        return total(weights), float(vol)
    for p in d.get("positions") or []:
        if p.get("awb") in known:
            continue
        lbs = p.get("weight_lbs") or 0
        kg = lbs / LB_PER_KG
        item = (d.get("cargo_density") or {}).get("items", {}).get(p.get("contents")) or {}
        dens = item.get("kg_m3") or shipments._goods(p.get("contents"))[3] or 167
        weights.append(lbs)
        vol += kg / dens
    return total(weights), float(vol)


def load_factors(d, ac):
    """Weight and volume load factor for a dispatch on aircraft data `ac`, or None when either can't be worked out.
    Percentages are not capped: a volume factor over 100% means the load as planned would not physically fit."""
    cap = capacity_m3(ac)
    max_lbs = (ac or {}).get("max_payload_lbs")
    if not cap or not max_lbs:
        return None
    weight, vol = consignment(d)
    if not weight or not vol:
        return None
    loaded = ((d or {}).get("totals") or {}).get("loaded_payload_lbs") or weight
    wlf, vlf = loaded / max_lbs, vol / cap
    return {"informational": True,
            "weight_pct": round(wlf * 100, 1), "volume_pct": round(vlf * 100, 1),
            "limited_by": "volume" if vlf > wlf else "weight",
            "over_volume": vlf > 1.0,
            "payload_lbs": int(loaded), "net_freight_lbs": int(weight), "max_payload_lbs": int(max_lbs),
            "volume_ft3": round(vol * FT3_PER_M3), "capacity_ft3": round(cap * FT3_PER_M3),
            # kg per cubic metre: how dense this load is, and the density at which the aircraft fills by weight and
            # volume at the same moment (lighter freight than that cubes out first)
            "load_density": round(weight / LB_PER_KG / vol), "design_density": round(max_lbs / LB_PER_KG / cap),
            "provisional": bool((ac or {}).get("volume_provisional"))}


UTILISATION = 0.90             # aircraft-level space allowance beyond the measured package or pallet envelope
CHARGEABLE_KG_PER_M3 = 166.67  # IATA volumetric divisor, 6,000 cm3 per kg


def enabled(settings):
    return bool((settings or {}).get("volumetric_loading"))


def mission_density(m, *, pool=None):
    """Typical density of a mission's freight, kg per m3, from the same commodity pool the load sheet draws from.
    The leading commodity weighs most (the load sheet picks it about six times in ten)."""
    if m.get("cargo_density"):
        return m["cargo_density"]["kg_m3"]
    import dispatch, shipments
    if pool is None:
        pool = dispatch.pool_for(m.get("cargo", ""), m.get("category", ""), m)
    if not pool:
        return CHARGEABLE_KG_PER_M3
    dens = [shipments._goods(it[0])[3] or CHARGEABLE_KG_PER_M3 for it in pool]
    return round(_mixed_density(dens))


def _mixed_density(dens):
    inv = 0.6 / dens[0] + 0.4 * sum(1 / d for d in dens) / len(dens)   # volume per kg, mixed by weight
    return 1 / inv


def density_plan(mission, rng=None, *, pool=None):
    """Freeze packaged cargo characteristics across planning, dispatch and billing."""
    import dispatch, shipments

    cargo = mission.get("cargo", "")
    if pool is None:
        pool = (dispatch.aog_pool(cargo) if mission.get("aog_case")
                else dispatch.pool_for(cargo, mission.get("category", ""), mission))
    items = {name: shipments.packaged_goods(name, cargo, rng)
             for name in dict.fromkeys(it[0] for it in pool)}
    if "General cargo" not in items:
        items["General cargo"] = shipments.packaged_goods("General cargo", cargo)
    dens = [items[it[0]]["kg_m3"] for it in pool] or [shipments.GENERAL_GOODS[3]]
    return {"kg_m3": round(_mixed_density(dens), 2), "items": items}


def with_mission_load_estimate(mission, settings):
    """Copy an offer for display with the estimated cube of the full consignment."""
    payload = mission.get("payload_lbs") or 0
    if (payload <= 0 or mission.get("ferry") or mission.get("training")
            or mission.get("category") in ("Ferry", "Checkride", "Type checkride")):
        return mission
    if enabled(settings) and not mission.get("cargo_density") and not mission.get("contract"):
        density = density_plan(mission)["kg_m3"]
    else:
        density = mission_density(mission)
    return dict(mission, estimated_cargo_m3=payload / LB_PER_KG / density)


def prepare_mission(m, ac, settings, *, wet_lease=False):
    """Use new pack profiles only for newly planned commercial freight under the switch."""
    if not m:
        return m
    if m.get("scheduled_demand") and enabled(settings) and not wet_lease:
        return m   # the verified daily consignment already carries its package profile
    if (not enabled(settings) or not capacity_m3(ac) or wet_lease or not m.get("payload_lbs")
            or m.get("training") or m.get("contract") or m.get("ferry")
            or m.get("category") in ("Ferry", "Checkride", "Type checkride")):
        return {key: value for key, value in m.items() if key != "cargo_density"} if m.get("cargo_density") else m
    return m if m.get("cargo_density") else dict(m, cargo_density=density_plan(m))


def effective_capacity_m3(ac):
    cap = capacity_m3(ac)
    return cap * UTILISATION if cap else None


def volume_cap_lbs(ac, density):
    cap = effective_capacity_m3(ac)
    return int(cap * density * LB_PER_KG // 500 * 500) if cap and density else None


def chargeable_kg(actual_kg, volume_m3):
    return max(actual_kg, volume_m3 * CHARGEABLE_KG_PER_M3)


def chargeable_factor(density):
    """Chargeable weight over actual weight for freight of this density: 1.0 for dense freight, more for bulky."""
    return max(1.0, CHARGEABLE_KG_PER_M3 / density) if density else 1.0


def booking_mission(m, code, fleet, settings):
    """The mission as this aircraft can carry it. Returns `m` itself when nothing changes (setting off, no volume for the
    type, a positioning or training flight, or freight dense enough to weigh out first); otherwise a copy with the
    payload cut to what fits and the reason under "volume_cap"."""
    if not enabled(settings) or not m or m.get("training") or m.get("contract") or m.get("category") in ("Ferry", "Checkride"):
        return m
    ac = (fleet or {}).get(code) or {}
    want = min(int(m.get("payload_lbs") or 0), int(ac.get("max_payload_lbs") or 0))
    if want <= 0 or m.get("volume_cap"):
        return m
    density = mission_density(m)
    cap = volume_cap_lbs(ac, density)
    if not cap or cap >= want:
        return m
    out = dict(m)
    out["payload_lbs"] = cap
    out["volume_cap"] = {"from_lbs": int(m.get("payload_lbs") or 0), "lbs": cap, "aircraft": code, "density_kg_m3": density,
                         "volume_ft3": round((capacity_m3(ac) or 0) * UTILISATION * FT3_PER_M3),
                         "chargeable_factor": round(chargeable_factor(density), 3)}
    return out
