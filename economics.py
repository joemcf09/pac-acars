"""Pagani Air Cargo airline economics.

Eligible cargo bookings earn a lane tariff per chargeable kilogram. Older bookings
and operations outside freight pricing use the cost-plus contract. Operating costs
use physical payload, fuel, block hours, fees and any incidents.
"""
from __future__ import annotations

import math

import volume
import fuel_pricing
import cargo_revenue

DEFAULT_FUEL_PRICE = fuel_pricing.DEFAULT_FUEL_PRICE
DEFAULT_CHARTER_RESERVATION_FACTOR = 0.95
DEFAULT_START_CAPITAL = 100_000_000
LB_PER_GAL = 6.7
WIDEBODIES = {"A306F", "A332F", "B763F", "MD11F", "B77F", "B742F", "B744F", "B748F"}
THREE_CREW = {"B722F", "B742F"}
HANDLING_USD_PER_KG = 0.12
PLANNED_ROUTE_FACTOR = 1.05
PLANNED_BLOCK_ALLOWANCE_MIN = 45

# Contract markup over the planned cost of the job, by kind of work
MARKUP = {"Humanitarian": 1.06, "Scheduled": 1.12, "Express": 1.16, "Medical": 1.18, "Heavy lift": 1.20, "Premium": 1.24, "Sports & events": 1.22,
          "Urgent": 1.35, "Charter": 1.15, "Tour": 1.10, "Checkride": 1.03, "Ferry": 0.0}
URGENT_KIND_MARKUP = {"Relief": 1.12, "Humanitarian relief": 1.12}


def markup(mission):
    cat = mission.get("category")
    if cat == "Urgent":
        return URGENT_KIND_MARKUP.get(mission.get("urgent_kind"), MARKUP["Urgent"])
    m = MARKUP.get(cat, 1.2)
    if cat == "Scheduled" and mission.get("priority") == "High":
        m += 0.04  # express, perishable and pharma lanes
    return m


def is_wide(code, ac):
    return code in WIDEBODIES or ac.get("max_payload_lbs", 0) >= 90000


def planned_block(ac, distance_nm):
    return PLANNED_BLOCK_ALLOWANCE_MIN + distance_nm / max(250, ac.get("cruise_ktas", 450)) * 60 * PLANNED_ROUTE_FACTOR


def planned_fuel(ac, block_min):
    burn = ac.get("fuel_burn_pph", 8000)
    return burn * max(0.25, (block_min - 25) / 60) * 1.05 + burn * 0.12


# Phase 0 representative profile: estimated lb/h, maintenance, ownership and crew USD/BH.
# The ownership column is the Phase 0 fixed equivalent divided by target utilization,
# used here as the hourly owned-aircraft allocation.
REPRESENTATIVE = {
    "B732F": (5600, 2200, 267, 950),
    "B733F": (5000, 1900, 450, 950),
    "B738F": (5300, 1600, 840, 950),
    "B722F": (9500, 3300, 367, 1450),
    "B752F": (7200, 2550, 760, 1100),
    "B763F": (11000, 2500, 1400, 1250),
    "B77F": (16700, 3500, 2833, 1500),
    "B742F": (25000, 6100, 875, 1750),
    "B744F": (23600, 4800, 1800, 1500),
    "B748F": (22500, 4300, 3500, 1500),
    "MD11F": (15700, 5300, 909, 1350),
    "A306F": (11400, 3000, 636, 1250),
    "A332F": (13400, 2900, 1491, 1250),
}
TYPE_COST_FIELDS = ("fuel_burn_pph", "maint_per_bh", "ownership_per_bh", "crew_per_bh")
AUGMENTED_CREW_USD_BH = 425


def calibrated_aircraft(code, ac, overrides):
    profile = REPRESENTATIVE.get(code)
    if not profile:
        return ac
    legacy = {key: ac[key] for key in TYPE_COST_FIELDS[:3] if key in ac}
    legacy.update(overrides.get("_legacy_costs", {}))
    defaults = dict(zip(TYPE_COST_FIELDS, profile))
    return {**ac, **{key: value for key, value in defaults.items() if key not in overrides},
            "_legacy_costs": legacy}


def legacy_cost_basis(ac):
    """Inputs retained for historical quotes and the existing cargo price formula."""
    if "_legacy_costs" not in ac:
        return ac
    return {**{key: value for key, value in ac.items() if key != "crew_per_bh"}, **ac["_legacy_costs"]}


def operating_terms(ac, ownership=None):
    return {"version": 1, "ownership": ownership or "owned", "aircraft": {
        key: ac[key] for key in ("max_payload_lbs", "mtow_lbs", "cruise_ktas", "fuel_burn_pph",
                                 "maint_per_bh", "ownership_per_bh", "crew_per_bh") if key in ac}}


def base_crew_rate(code, ac):
    rate = ac.get("crew_per_bh")
    return rate if rate is not None else (1700 if code in THREE_CREW else 1200) * (1.3 if is_wide(code, ac) else 1.0)


def cost_lines(code, ac, distance_nm, block_min, fuel_lbs, payload_kg, fuel_price, *, ownership=None):
    bh = max(0.25, block_min / 60)
    mtow = ac.get("mtow_lbs", 150000)
    crew_rate = base_crew_rate(code, ac)
    if ac.get("crew_per_bh") is not None and bh > 8:
        crew_rate += AUGMENTED_CREW_USD_BH
    costs = {
        "fuel": fuel_lbs / LB_PER_GAL * fuel_price,
        "crew": bh * crew_rate,
        "maintenance": bh * ac.get("maint_per_bh", 1500),
        "ownership": bh * ac.get("ownership_per_bh", 2000),
        "landing_fees": 5.0 * mtow / 1000,
        "navigation": 0.65 * distance_nm * math.sqrt(mtow / 100000),
        "handling": payload_kg * HANDLING_USD_PER_KG,
    }

    if ownership in ("leased", "wet_lease"):
        costs["ownership"] = 0
    if ownership == "wet_lease":
        costs["crew"] = costs["maintenance"] = 0
    return costs


def operation_costs(code, terms, distance_nm, block_min, fuel_lbs, payload_kg, fuel_price):
    costs = cost_lines(code, terms["aircraft"], distance_nm, block_min, fuel_lbs, payload_kg,
                       fuel_price, ownership=terms["ownership"])
    if terms.get("version") == 2:
        costs.pop("ownership")
    return costs


def aircraft_allocation(terms, block_min):
    return round(max(0, block_min / 60) * terms.get("allocation_rate", 0))


def operating_result(economy, *, terms=None, block_min=None):
    """Refresh the allocated result after an AWB or inventory valuation changes."""
    if terms and terms.get("version") == 2:
        economy = {**economy, "aircraft_allocation": aircraft_allocation(terms, block_min),
                   "operating_terms": terms}
    if "aircraft_allocation" not in economy:
        return economy
    return {**economy, "direct_contribution": economy["profit"],
            "fully_allocated_profit": economy["profit"] - economy["aircraft_allocation"],
            "fully_allocated_cost": economy["total_cost"] + economy["aircraft_allocation"]}


def profit_share_basis(economy, fallback=None):
    return economy.get("fully_allocated_profit", economy.get("profit", fallback))


def expense_view(economy, block_min, *, incomplete=False):
    """Present retained economics without changing recorded flight costs or ledger entries."""
    allocation = economy.get("aircraft_allocation")
    cost, revenue = economy["total_cost"], economy.get("revenue")
    legacy_ownership = (economy.get("costs") or {}).get("ownership")
    direct = cost if allocation is not None else cost - legacy_ownership if legacy_ownership is not None else None
    fully = cost + allocation if allocation is not None else None
    incomplete = incomplete or revenue is None
    direct_result = None if incomplete or direct is None else revenue - direct
    allocated_result = None if incomplete or fully is None else revenue - fully
    return dict(basis="fin03" if allocation is not None else "legacy", incomplete=incomplete,
                recognized_revenue=revenue, recorded_cost=cost, direct_expenses=direct,
                direct_contribution=direct_result, aircraft_allocation=allocation, fully_allocated_expenses=fully,
                fully_allocated_contribution=allocated_result, recorded_contribution=None if incomplete else revenue - cost,
                break_even_revenue=fully if fully is not None else cost,
                direct_per_block_hour=round(60 * direct_result / block_min) if block_min and direct_result is not None else None,
                allocated_per_block_hour=round(60 * allocated_result / block_min) if block_min and allocated_result is not None else None)


def combined_expense_view(sectors, block_min):
    """Aggregate measured sector amounts, retaining any missing commercial evidence."""
    fields = ("recognized_revenue", "recorded_cost", "direct_expenses", "direct_contribution", "aircraft_allocation",
              "fully_allocated_expenses", "fully_allocated_contribution", "recorded_contribution", "break_even_revenue")
    result = {}
    for key in fields:
        amounts = [row[key] for row in sectors]
        known = [amount for amount in amounts if amount is not None]
        result[key] = sum(known) if known and (key == "recognized_revenue" or len(known) == len(amounts)) else None
    bases = {row["basis"] for row in sectors}
    result.update(basis=next(iter(bases)) if len(bases) == 1 else "mixed",
                  incomplete=any(row["incomplete"] for row in sectors))
    for key, contribution in (("direct_per_block_hour", "direct_contribution"),
                              ("allocated_per_block_hour", "fully_allocated_contribution")):
        result[key] = round(60 * result[contribution] / block_min) if block_min and result[contribution] is not None else None
    return result


def break_even(economy, *, commercial=False, incomplete=False, shipments=(), room=0):
    """Break-even at the reviewed load. An extra AWB may change both cost and yield."""
    total = economy.get("fully_allocated_cost", economy["total_cost"])
    if "fully_allocated_cost" in economy:
        direct = economy["direct_contribution"]
    else:
        direct = economy["profit"] + economy["costs"].get("ownership", 0)
    payload = utilization = None
    reason = ("Break-even payload requires enough priced whole AWBs that fit. Tariff, volume and recognized "
              "sector revenue vary by shipment.") if commercial else "Positioning has no freight revenue."
    if (commercial and not incomplete and shipments and room and economy["revenue"] >= total
            and economy.get("non_shipment_revenue") == 0):
        items = [(s["weight_lbs"], (s.get("sector_revenue") or {}).get("amount_cents")) for s in shipments]
        if all(lb > 0 and type(cents) is int and cents >= 0 for lb, cents in items):
            weight = cents_total = 0
            fixed = total - economy["costs"].get("handling", 0)
            for lb, cents in sorted(items, key=lambda item: item[1] / item[0], reverse=True):
                weight += lb
                cents_total += cents
                if weight <= room and round(cents_total / 100) >= fixed + round(weight / volume.LB_PER_KG * HANDLING_USD_PER_KG):
                    payload, utilization = weight, round(100 * weight / room, 1)
                    reason = ("One priced subset of the reviewed whole AWBs at the same fuel plan. "
                              "Confirm packing and balance on the final release.")
                    break
    return {"direct_contribution": None if incomplete else direct,
            "fully_allocated_profit": None if incomplete else economy["revenue"] - total,
            "revenue_required": total, "additional_revenue": max(0, total - economy["revenue"])
            if commercial and not incomplete else None,
            "payload_lbs": payload, "utilization_pct": utilization, "payload_reason": reason,
            "allocation_basis": "approved hourly rate" if "aircraft_allocation" in economy else
            "existing flight costs; excludes any separately posted lease rent"}


def freight_rate(mission, ac, settings, distance_nm, *, wet_lease=False):
    """PAC's consolidated line-haul USD per chargeable kg. Save the rate when booking."""
    unified = mission.get("unified_persistent_cargo") is True
    if (not unified and (not volume.enabled(settings) or not volume.capacity_m3(ac) or wet_lease
            or (not mission.get("payload_lbs") and not mission.get("scheduled_demand")))
            or mission.get("contract") or mission.get("training")
            or mission.get("ferry") or mission.get("category") in ("Ferry", "Checkride", "Type checkride")):
        return None
    import shipments

    service = shipments.service_for(shipments.sector_for(mission.get("cargo")), mission.get("priority"))
    return cargo_revenue.service_tariff(service, distance_nm)


_SPECIALIST = None


def specialist(mission):
    """A whole-aircraft job, chartered by the aircraft rather than sold by the kilo: a fixed_consignment scenario (AOG,
    satellite, racehorses, F1 freight, live animals, outsize...) or any job-board, urgent or short-hop job (one
    customer's charter: dolphins, a circus, a field hospital...). Scheduled lines and market scenarios stay per kilo."""
    global _SPECIALIST
    if mission.get("fixed_consignment"):
        return True
    import cargo_themes
    if cargo_themes.theme_key(mission):    # job-board themes, urgent jobs and short-hop stories: one customer's charter
        return True
    if _SPECIALIST is None:
        import missiongen
        _SPECIALIST = {s["key"] for s in missiongen.SCENARIOS if s.get("fixed_consignment")}
    return mission.get("scenario") in _SPECIALIST


def freight_terms(mission, code, fleet, settings, distance_nm, *, wet_lease=False):
    """Quote terms to freeze in booking JSON. The reservation buys a specific aircraft class."""
    ac = fleet.get(code, {})
    rate = freight_rate(mission, ac, settings, distance_nm, wet_lease=wet_lease)
    if rate is None:
        return {}
    terms = {"freight_rate": rate}
    if (mission.get("charter") or {}).get("dedicated_aircraft") is True:
        ac = legacy_cost_basis(ac)
        factor = float(settings.get("charter_reservation_factor", DEFAULT_CHARTER_RESERVATION_FACTOR))
        block = round(planned_block(ac, distance_nm))
        fuel_price = fuel_pricing.departure(settings, mission)["price"]
        aircraft_cost = sum(cost_lines(code, ac, distance_nm, block, planned_fuel(ac, block), 0, fuel_price).values())
        floor = aircraft_cost * factor
        if not math.isfinite(floor) or floor < 0:
            raise ValueError("The charter reservation factor must produce a finite, nonnegative charge.")
        terms.update(reservation_floor_usd=round(floor), charter_reservation_factor=factor)
    elif specialist(mission):
        # the specialist job's old cost-plus price, on the most expensive recommended aircraft (so an oversized
        # choice still eats the margin) with the category markup; per-kilo pricing still wins when it is higher
        floor, _ = _legacy_contract(mission, fleet, settings, distance_nm)
        if math.isfinite(floor) and floor > 0:
            terms.update(reservation_floor_usd=round(floor), reservation_basis="specialist")
    return terms


def booking_freight_terms(mission, code, fleet, settings, distance_nm, *, wet_lease=False):
    """Freeze the configured tariff or existing flight quote at dispatch."""
    terms = freight_terms(mission, code, fleet, settings, distance_nm, wet_lease=wet_lease)
    if "freight_rate" not in terms and not (mission.get("contract") or mission.get("training")
                                            or mission["category"] == "Ferry"):
        terms["legacy_quote"] = _legacy_contract(mission, fleet, settings, distance_nm)
    return terms


def _active_shipments(booking):
    booking = booking or {}
    released = set(booking.get("cargo_released_ids") or [])
    return [s for s in (booking.get("dispatch") or {}).get("shipments") or []
            if s.get("shipment_id") not in released]


def manifested_payload_lbs(booking, fallback):
    """Freight on the release, excluding transport ULD tare and transfers returned to the warehouse."""
    if booking.get("cargo_released_ids"):
        return sum(s.get("weight_lbs") or 0 for s in _active_shipments(booking))
    manifest = booking.get("dispatch") or {}
    return (manifest.get("totals") or {}).get("weight_lbs", fallback)


def _freight_revenue(mission, booking, delivered_lbs, rate):
    """Full quote, earned revenue and carried chargeable kg. A short delivery prorates the manifested mix."""
    billable = chargeable = transferred = 0.0
    for shipment in _active_shipments(booking):
        weight = shipment.get("weight_lbs") or 0
        if weight <= 0:
            continue
        # An existing AWB rides on this leg without another sale of the same freight.
        if shipment.get("transfer"):
            transferred += weight
            continue
        billable += weight
        chargeable += cargo_revenue.chargeable_kg(shipment, mission)
    if not billable and not transferred:
        billable = mission.get("payload_lbs") or 0
        kg = billable / volume.LB_PER_KG
        chargeable = volume.chargeable_kg(kg, kg / volume.mission_density(mission)) if kg else 0.0
    share = min(1.0, max(0.0, delivered_lbs - transferred) / billable) if billable else 0.0
    floor = (booking or {}).get("reservation_floor_usd", 0)
    quoted = max(chargeable * rate, floor) if chargeable else 0.0
    carried = chargeable * share
    earned = max(carried * rate, floor) if carried else 0.0
    return round(quoted), earned, carried


def _freight_details(booking, rate, chargeable):
    notes = [f"Freight rate {rate:.4f} USD per chargeable kg"]
    details = {"freight_rate": rate, "chargeable_weight_kg": round(chargeable, 1)}
    floor = (booking or {}).get("reservation_floor_usd")
    if floor is not None:
        notes.append(f"Specialist charter minimum {floor:,} USD" if (booking or {}).get("reservation_basis") == "specialist"
                     else f"Dedicated aircraft reservation minimum {floor:,} USD")
        details["reservation_floor_usd"] = floor
    return notes, details


def contract(mission, fleet, settings, distance_nm):
    """Unmanifested quote for the whole job, using the lead aircraft for eligibility."""
    lead = next((c for c in mission.get("aircraft", []) if c in fleet and not fleet[c].get("retired")), None)
    terms = freight_terms(mission, lead, fleet, settings, distance_nm)
    rate = terms.get("freight_rate")
    if rate is not None:
        price, _, _ = _freight_revenue(mission, terms, mission["payload_lbs"], rate)
        return price, lead
    return _legacy_contract(mission, fleet, settings, distance_nm)


def _legacy_contract(mission, fleet, settings, distance_nm):
    fuel_price = fuel_pricing.departure(settings, mission)["price"]
    payload = mission.get("payload_lbs") or 0
    live = {k: v for k, v in fleet.items() if not v.get("retired")}
    cands = [c for c in mission.get("aircraft", []) if c in live]
    fits = [c for c in cands if live[c].get("max_payload_lbs", 0) >= payload * 0.95]
    cands = fits or cands or list(live)[:1]
    # Preserve the cost-plus quote for pre-existing bookings, including its handling adjustment.
    fac = (mission.get("volume_cap") or {}).get("chargeable_factor") or (
        volume.chargeable_factor(volume.mission_density(mission)) if volume.enabled(settings) and payload else 1.0)
    best = None
    for c in cands:
        ac = legacy_cost_basis(live[c])
        blk = planned_block(ac, distance_nm)
        carried = min(payload, ac.get("max_payload_lbs", payload))
        cost = sum(cost_lines(c, ac, distance_nm, blk, planned_fuel(ac, blk), carried / volume.LB_PER_KG * fac, fuel_price).values())
        if best is None or cost > best[1]:
            best = (c, cost)
    price = best[1] * markup(mission) if mission.get("category") != "Ferry" else 0.0
    return round(price), best[0]


def _result(revenue, costs, notes, payload_kg, extra=None):
    costs = {k: round(v) for k, v in costs.items() if round(v)}
    total = sum(costs.values())
    revenue = round(revenue)
    out = {"revenue": revenue, "costs": costs, "total_cost": total, "profit": revenue - total,
           "margin": round((revenue - total) / revenue * 100, 1) if revenue else None,
           "yield_per_kg": round(revenue / payload_kg, 2) if payload_kg else None, "notes": notes}
    out.update(extra or {})
    return out


def _commercial_value(booking, mission, delivered, price, old_revenue, multiplier):
    plan = booking.get("cargo_commercial")
    prepaid = sum(int(s.get("recovery_prepaid_lbs") or 0) for s in _active_shipments(booking) if s.get("transfer"))
    tariff = booking.get("freight_rate")
    wanted = mission.get("payload_lbs") or delivered or 1
    if not plan:
        if prepaid and tariff is None:
            old_revenue = price * min(1.0, max(0, delivered - prepaid) / wanted)
        return old_revenue * multiplier, ({} if not prepaid else {"prepaid_weight_lbs": prepaid})
    projected = cargo_revenue.project(plan, multiplier=multiplier, payload_lbs=delivered)
    freight = projected["revenue_cents"] / 100
    if tariff is None:
        eligible = max(0, delivered - cargo_revenue.contract_exclusions(plan))
        remaining = price * min(1.0, eligible / wanted) * multiplier
    else:
        # The booked aircraft guarantee applies to served original booked
        # cargo. Track the difference as a flight charge outside the AWB cap.
        floor = booking.get("reservation_floor_usd") or 0
        own = {line["id"] or line["awb"] for line in plan["lines"]
               if (line["terms"] or {}).get("provenance") == "booking_origin"
               and line["kind"] == "generic"}
        own_freight = sum(item["amount_cents"] for item in projected["items"]
                          if (item["shipment_id"] or item["awb"]) in own) / 100
        remaining = max(0, floor * multiplier - own_freight) if own_freight else 0
    return freight + remaining, dict(cargo_revenue=projected, non_shipment_revenue=remaining,
                                    prepaid_weight_lbs=prepaid, physical_payload_kg=delivered / volume.LB_PER_KG,
                                    chargeable_weight_kg=round(sum(item["chargeable_kg"] for item in projected["items"]), 1))


def flight_economics(p, booking, fleet, settings, distance_nm):
    """Actual economics for a flown PIREP."""
    m = booking["mission"]
    code = booking["aircraft"]
    ac = fleet.get(code, {})
    if m.get("contract"):
        fee = crew_fee(code, ac, p.get("block_min") or 0)
        return _result(fee, {}, [f"Crew contract for {m['operator']['name']}: they pay for the aircraft, fuel and fees. PAC earns a crew placement fee."],
                       0, {"contract_price": fee, "priced_on": code})
    terms = booking.get("operating_terms") or operating_terms(ac)
    ac, ownership = terms["aircraft"], terms["ownership"]
    snapshot = fuel_pricing.departure(settings, m, p.get("dep"))
    fuel_price = snapshot["price"]
    ferry = m.get("category") == "Ferry"
    delivered = 0 if ferry else (p.get("payload_lbs") or 0)
    wanted = m.get("payload_lbs") or delivered or 1
    tariff = booking.get("freight_rate")
    extra = {}
    if tariff is not None and not ferry:
        price, revenue, chargeable = _freight_revenue(m, booking, delivered, tariff)
        basis = code
        notes, extra = _freight_details(booking, tariff, chargeable)
    else:
        price, basis = booking.get("legacy_quote") or _legacy_contract(m, fleet, settings, distance_nm)
        notes = [f"Contract priced on the {fleet.get(basis, {}).get('icao', basis)}"] if not ferry else ["Positioning flight: no revenue"]
        revenue = price * min(1.0, delivered / wanted) if not ferry else 0.0
    status = p.get("status")
    if not ferry:
        multiplier = cargo_revenue.outcome_multiplier(p, m)
        revenue, commercial = _commercial_value(booking, m, delivered, price, revenue, multiplier)
        extra.update(commercial)
        if extra.get("prepaid_weight_lbs"):
            notes.append(f"{extra['prepaid_weight_lbs']:,} lb of split-load recovery freight was paid on its original charter")
        if delivered < wanted * 0.98:
            notes.append(f"Carried {delivered / wanted:.0%} of the contracted load")
        if status == "Failed":
            notes = ["Cargo not delivered: no revenue"]
        elif status == "Diverted":
            notes.append("Diverted: cargo trucked on, 40% of revenue lost")
        elif status == "Delivered late" and m.get("priority") in ("Critical", "High"):
            notes.append("Late delivery: 15% service credit to the customer")
        if m.get("urgent") and p.get("urgent_on_time") is False:
            notes.append("Urgent deadline missed: 50% of revenue refunded")
        if booking.get("cargo_commercial") and tariff is not None:
            price = round(revenue)
    kg = delivered / volume.LB_PER_KG
    block = p.get("block_min") or 0
    costs = operation_costs(code, terms, distance_nm, block, p.get("fuel_used_lbs") or 0, kg, fuel_price)
    rate = p.get("landing_rate")
    wide = is_wide(code, ac)
    if ownership != "wet_lease" and rate is not None and rate < -1000:
        costs["damage_repairs"] = 2_500_000 if wide else 900_000
    elif ownership != "wet_lease" and rate is not None and rate < -600:
        costs["hard_landing_inspection"] = 60_000 if wide else 25_000
    if ownership != "wet_lease" and (p.get("takeoff_analysis") or {}).get("tail_strike"):
        costs["tail_strike_repairs"] = 450_000 if wide else 180_000
    if status == "Diverted":
        costs["diversion"] = 45_000 if wide else 18_000
    import insurance
    insurance.apply(costs, wide, notes)          # repairs above the deductible go to the insurer
    result = _result(revenue, costs, notes, kg, {"contract_price": price, "priced_on": basis, "fuel_price": fuel_price,
                                                "fuel_pricing": snapshot,
                                                "distance_nm": round(distance_nm), "operating_terms": terms, **extra})
    return operating_result(result, terms=terms, block_min=block)


def crew_fee(code, ac, block_min):
    """What a partner pays PAC for lending a captain."""
    return round(max(0.5, block_min / 60) * (1400 if is_wide(code, ac) else 900))


def estimate(mission, code, fleet, settings, distance_nm, payload_lbs=None, block_min=None, trip_fuel_lbs=None, *, booking=None):
    """Planned economics before the flight, for the aircraft the pilot has chosen."""
    ac = fleet.get(code, {})
    if mission.get("contract"):
        blk = block_min or round(planned_block(ac, distance_nm))
        fee = crew_fee(code, ac, blk)
        return _result(fee, {}, [f"Crew contract for {mission['operator']['name']}: they pay for the aircraft, fuel and fees."], 0,
                       {"contract_price": fee, "priced_on": code, "block_min": blk})
    if booking is None:
        booking = freight_terms(mission, code, fleet, settings, distance_nm)
    terms = booking.get("operating_terms") or operating_terms(ac)
    ac = terms["aircraft"]
    snapshot = fuel_pricing.departure(settings, mission)
    fuel_price = snapshot["price"]
    ferry = mission.get("category") == "Ferry"
    wanted = mission.get("payload_lbs") or 0
    carried = 0 if ferry else min(payload_lbs if payload_lbs is not None else wanted, ac.get("max_payload_lbs", wanted), wanted or 10 ** 9)
    block = block_min or round(planned_block(ac, distance_nm))
    fuel = trip_fuel_lbs or planned_fuel(ac, block)
    tariff = booking.get("freight_rate")
    extra = {}
    if booking.get("cargo_commercial") and not ferry:
        carried = manifested_payload_lbs(booking, carried)
    if tariff is not None and not ferry:
        carried = manifested_payload_lbs(booking, carried)
        price, revenue, chargeable = _freight_revenue(mission, booking, carried, tariff)
        basis = code
        notes, extra = _freight_details(booking, tariff, chargeable)
    else:
        price, basis = booking.get("legacy_quote") or _legacy_contract(mission, fleet, settings, distance_nm)
        revenue = 0.0 if ferry else price * (min(1.0, carried / wanted) if wanted else 1.0)
        notes = ["Positioning flight: no revenue"] if ferry else [f"Contract priced on the {fleet.get(basis, {}).get('icao', basis)}"]
    if not ferry and wanted and carried < wanted * 0.98:
        notes.append(f"This aircraft carries {carried / wanted:.0%} of the contracted load")
    if not ferry:
        revenue, commercial = _commercial_value(booking, mission, carried, price, revenue, 1)
        extra.update(commercial)
        if booking.get("cargo_commercial") and tariff is not None:
            price = round(revenue)
    kg = carried / volume.LB_PER_KG
    costs = operation_costs(code, terms, distance_nm, block, fuel, kg, fuel_price)
    result = _result(revenue, costs, notes, kg, {"contract_price": price, "priced_on": basis, "fuel_lbs": round(fuel),
                                               "fuel_pricing": snapshot,
                                               "block_min": block, "payload_lbs": round(carried), **extra})
    return operating_result(result, terms=terms, block_min=block)


def with_inventory_fuel(economy, settlement):
    """Replace fuel consumption expense while preserving the contracted revenue."""
    if settlement["method"] != "weighted_average":
        return {**economy, "fuel_settlement": settlement}
    costs = dict(economy["costs"])
    fuel = settlement["recognized_expense_usd"]
    if fuel:
        costs["fuel"] = fuel
    else:
        costs.pop("fuel", None)
    total = sum(costs.values())
    revenue = economy["revenue"]
    profit = revenue - total
    return operating_result({**economy, "costs": costs, "total_cost": total, "profit": profit,
                             "margin": round(profit / revenue * 100, 1) if revenue else None,
                             "fuel_settlement": settlement})
