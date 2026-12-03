"""Dispatch release, cargo manifest and NOTOC for Pagani Air Cargo flights.

The manifest is generated once when a flight is booked (seeded from the flight
number and booking time) so the paperwork never changes between prints.
"""
from __future__ import annotations

import datetime as dt
import random
import re

AWB_PREFIX = "901"

# Deck layouts: main-deck positions, unit type, max weight per unit (lb), lower-deck positions and unit
DECKS = {
    "B732F": {"main": 7, "uld": "PAG", "cap": 7000, "lower": 2, "luld": "BULK", "lcap": 3000},
    "B733F": {"main": 9, "uld": "AAY", "cap": 7000, "lower": 2, "luld": "BULK", "lcap": 3500},
    "B738F": {"main": 11, "uld": "AAY", "cap": 8000, "lower": 2, "luld": "BULK", "lcap": 9000},   # holds: W&B and SIM_LIMITS set the real figure
    "B722F": {"main": 12, "uld": "PAG", "cap": 7500, "lower": 2, "luld": "BULK", "lcap": 4000},
    "B752F": {"main": 15, "uld": "PAG", "cap": 8000, "lower": 2, "luld": "BULK", "lcap": 5000},
    "A306F": {"main": 20, "uld": "PMC", "cap": 11000, "lower": 8, "luld": "AKE", "lcap": 3500},
    "B763F": {"main": 24, "uld": "PMC", "cap": 12000, "lower": 8, "luld": "AKE", "lcap": 3500},
    "A332F": {"main": 23, "uld": "PMC", "cap": 12000, "lower": 12, "luld": "AKE", "lcap": 3500},
    "MD11F": {"main": 26, "uld": "PMC", "cap": 13000, "lower": 10, "luld": "AKE", "lcap": 3500},
    "B77F": {"main": 27, "uld": "PMC", "cap": 15000, "lower": 10, "luld": "AKE", "lcap": 3500},
    "B742F": {"main": 29, "uld": "PMC", "cap": 15000, "lower": 9, "luld": "AKE", "lcap": 3500},
    "B744F": {"main": 30, "uld": "PMC", "cap": 15000, "lower": 9, "luld": "PMC", "lcap": 6000},
    "B748F": {"main": 34, "uld": "PMC", "cap": 15000, "lower": 10, "luld": "AKE", "lcap": 3500},
}


def _unit_for_position(code, pos, default_uld):
    # AEI configuration M has ten full-size bays plus a 61.5 x 88 in P12.
    # No certified ULD type has been selected for PAC's compact bay.
    return "COMPACT" if code == "B738F" and pos == "M12" else default_uld


def _unit_id(uld, rng):
    return f"PAC-P12-{rng.randrange(10000, 99999)}" if uld == "COMPACT" else f"{uld}{rng.randrange(10000, 99999)}PC"

SHC_NAMES = {
    "GEN": "General cargo", "PER": "Perishable", "PIL": "Pharmaceuticals", "COL": "Cool goods", "CRT": "Controlled room temperature",
    "ICE": "Dry ice", "ELI": "Lithium ion batteries (Section II)", "RLI": "Lithium ion batteries (fully regulated)", "HEA": "Heavy cargo",
    "VAL": "Valuable cargo", "AVI": "Live animals", "EAT": "Foodstuffs", "MAL": "Mail", "COU": "Courier / express", "RMD": "Miscellaneous dangerous goods",
    "RNG": "Non-flammable gas", "RCM": "Corrosive", "AOG": "Aircraft on ground spares", "HUM": "Human remains", "PEF": "Flowers",
    "PES": "Fish and seafood", "BIG": "Outsized", "ECC": "E-commerce", "RFL": "Flammable liquid", "RRY": "Radioactive material",
}

# (keywords, contents, SHC codes, dangerous goods entry or None)
DG = {
    "ice": {"un": "UN1845", "name": "Carbon dioxide, solid (dry ice)", "cls": "9", "imp": "ICE", "unit": "kg", "qty": (40, 220)},
    "rli": {"un": "UN3481", "name": "Lithium ion batteries contained in equipment", "cls": "9", "imp": "RLI", "unit": "kg", "qty": (5, 60)},
    "eng": {"un": "UN3530", "name": "Engine, internal combustion", "cls": "9", "imp": "RMD", "unit": "pc", "qty": (1, 1)},
    "oxy": {"un": "UN1072", "name": "Oxygen, compressed", "cls": "2.2", "sub": "5.1", "imp": "RNG", "unit": "L", "qty": (400, 1500)},
    "acid": {"un": "UN2794", "name": "Batteries, wet, filled with acid", "cls": "8", "imp": "RCM", "unit": "kg", "qty": (60, 400)},
    "paint": {"un": "UN1263", "name": "Paint", "cls": "3", "imp": "RFL", "unit": "L", "qty": (20, 120)},
    "rli0": {"un": "UN3480", "name": "Lithium ion batteries", "cls": "9", "imp": "RLI", "unit": "kg", "qty": (200, 2400)},
    "gas": {"un": "UN1066", "name": "Nitrogen, compressed", "cls": "2.2", "imp": "RNG", "unit": "L", "qty": (600, 2400)},
    "corr": {"un": "UN1760", "name": "Corrosive liquid, n.o.s.", "cls": "8", "imp": "RCM", "unit": "L", "qty": (60, 400)},
    "rry": {"un": "UN2915", "name": "Radioactive material, Type A package", "cls": "7", "imp": "RRY", "unit": "TI", "qty": (1, 3)},
    "id8000": {"un": "ID8000", "name": "Consumer commodity", "cls": "9", "imp": "RMD", "unit": "kg", "qty": (5, 40)},
}

POOLS = [
    (("vaccine", "pharma", "plasma", "blood", "insulin", "biologic", "clinical"),
     [("Pharmaceuticals, +2/+8 °C active containers", ["PIL", "COL"], "ice"), ("Medical consumables", ["GEN"], None)]),
    (("hospital", "surgical", "oxygen", "medical supplies"),
     [("Field hospital modules", ["BIG"], None), ("Surgical instruments", ["GEN"], None),
      ("Oxygen cylinders", ["GEN"], "oxy", 2)]),
    (("relief", "humanitarian", "tent", "tarp", "shelter", "rescue", "water", "generator", "roofing", "resupply", "food"),
     [("Relief supplies: tarpaulins and shelter kits", ["GEN"], None), ("Water purification units", ["HEA"], None),
      ("Emergency food rations", ["EAT"], None), ("Portable generators, fuel drained", ["GEN"], None),
      ("Satellite phones and radios", ["RLI"], "rli")]),
    (("engine", "aog", "aircraft parts", "aerospace", "spares"),
     [("Spare engine on transport stand", ["AOG", "HEA"], "eng", 1), ("Aircraft spares", ["AOG"], None), ("Engine change tooling", ["AOG"], None)]),
    (("electronic", "semiconductor", "smartphone", "wafer", "hard drive", "components"),
     [("Consumer electronics", ["ELI", "VAL"], "rli"), ("Semiconductor wafers", ["VAL", "CRT"], None), ("Electronic components", ["GEN"], None)]),
    (("e-commerce", "parcel", "express", "mail", "documents", "courier"),
     [("Express parcels", ["COU"], None), ("E-commerce parcels", ["ECC"], "id8000"), ("Mail bags", ["MAL"], None)]),
    (("flower", "rose", "carnation", "bulb"),
     [("Fresh-cut flowers", ["PEF", "PER", "COL"], None)]),
    (("seafood", "salmon", "fish", "shrimp", "perch", "crayfish", "tuna", "crab", "lobster"),
     [("Fresh seafood on ice", ["PES", "PER", "COL"], "ice")]),
    (("fruit", "cherries", "asparagus", "blueberries", "avocados", "kiwifruit", "produce", "perishable", "citrus", "grapes", "meat", "beef", "dairy", "vegetables", "mango", "durian"),
     [("Fresh produce", ["PER", "EAT", "COL"], None), ("Chilled meat and dairy", ["PER", "EAT", "COL"], "ice")]),
    (("transformer", "machinery", "heavy", "oil", "mining", "equipment", "construction", "energy", "industrial"),
     [("Industrial machinery", ["HEA"], None), ("Oil and gas equipment", ["HEA"], None), ("Spare parts", ["GEN"], "paint")]),
    (("automotive", "auto parts", "show car", "car parts"),
     [("Automotive components", ["GEN"], "acid"), ("Show cars in climate-controlled crates", ["VAL", "BIG"], None, 3)]),
    (("fashion", "garment", "apparel", "textile", "luxury", "retail", "designer", "runway"),
     [("Garments on hangers", ["GEN"], None), ("Luxury goods", ["VAL"], None), ("Retail stock", ["GEN"], None)]),
    # live animals: the mission's own words go on the manifest (racehorses, chicks, bees, tortoises...), never generic freight
    (("racehorse", "horse", "thoroughbred", "equine"), [("{cargo}", ["AVI"], None), ("Tack, feed and grooms' equipment", ["GEN"], None, 1)]),
    (("livestock", "cattle", "heifer", "rhino", "zoo", "sheep", "goat", "chick", "bee", "tortoise", "bird", "wildlife", "animal"),
     [("{cargo}", ["AVI"], None)]),
    (("isotope",), [("Medical isotopes in shielded containers", ["RRY"], "rry", 99)]),
    (("artwork", "museum", "painting", "sculpture"), [("Artworks in climate-controlled crates, escorted", ["VAL"], None)]),
    (("satellite in", "communications satellite"), [("Satellite in a clean-room container", ["BIG", "HEA", "VAL"], None, 1),
                                                    ("Satellite ground support equipment", ["GEN"], None)]),
    (("wind turbine", "gearbox", "blade hub"), [("Wind turbine gearbox", ["HEA", "BIG"], None, 1), ("Blade hub assembly", ["HEA", "BIG"], None, 1),
                                                ("Turbine spares", ["GEN"], None)]),
    (("paints and resins", "flammable liquid"), [("Paints and resins", ["RFL"], "paint", 99)]),
    (("laboratory", "reagent"), [("Containerized field laboratory", ["BIG"], None, 1), ("Test reagents", ["PIL", "COL"], "ice")]),
    (("diamond", "jewelry", "precious metal"), [("{cargo}, escorted", ["VAL"], None)]),
    (("lithium", "battery packs", "un3480"), [("Lithium ion batteries", ["RLI"], "rli0", 99)]),
    (("corrosive", "chemicals"), [("Oil-field chemicals", ["RCM"], "corr", 99)]),
    (("industrial gases", "cylinders"), [("Industrial gas cylinders", ["RNG"], "gas", 99)]),
    (("bullion", "banknote"), [("Valuable cargo, escorted", ["VAL"], None)]),
    (("helicopter",), [("Helicopter on skid frame, blades removed", ["BIG", "HEA"], None, 1), ("Rotor blades and spares", ["BIG"], None)]),
    (("tyre", "tire"), [("Mining-truck tires", ["BIG", "HEA"], None)]),
    (("stage", "staging", "lighting", "touring", "concert", "backline"), [("{cargo}", ["GEN"], None)]),
    (("formula 1", "grand prix", "race team", "race cars", "motorsport", "racing", "paddock", "pit crew"),
     [("Race cars in fitted transport cradles", ["BIG", "VAL"], None, 2), ("Pit wall, garage and paddock equipment", ["GEN"], None),
      ("Tyres, drained fuel cells and spares", ["GEN"], None, 2), ("Team hospitality and freight", ["GEN"], None)]),
    (("wine", "beaujolais", "champagne"), [("Beaujolais Nouveau wine, palletized", ["EAT"], None), ("Wine in insulated pallet covers", ["EAT", "CRT"], None)]),
]
GENERAL = [("General cargo", ["GEN"], None), ("Consolidated freight", ["GEN"], None), ("Machinery spares", ["GEN"], None)]



# Per-type adjustments to the generic %MAC estimate, matched to the simulator aircraft PAC pilots fly.
# A306F: iniBuilds A300-600F weight-and-balance page, 100,000 lb payload split evenly over three zones with 26,950 lb fuel:
# ZFW 30.7% MAC, GW 32.65% MAC (fuel moves this type's CG aft). DOW CG and the fuel effect are fitted to that.
# Fitted to the simulator aircraft's own EFB (iniBuilds A300-600F), two loads with cargo split evenly FWD/MID/AFT:
#   100,000 lb: ZFW 30.70 / TOW 32.65 %MAC      34,000 lb: ZFW 27.36 / GW 30.26 %MAC (27,308 lb fuel)
# -> empty aircraft at 24.7 %MAC, the evenly loaded hold's centroid at 41.3 %MAC, fuel's centroid at 52.7 %MAC.
CG_CALIBRATION = {"A306F": {"dow": 24.66, "cargo": 41.35, "fuel": 52.7},
                  # MD11F: fitted to the TFDi MD-11F EFB (PGI8189 KCVG-KBOS, 14 Nov 2026) --
                  #   ZFW 437,466 lb @ 20.2 %MAC, TOW 494,780 lb @ 21.3 %MAC, payload 188,700 lb, take-off fuel 57,314 lb.
                  # Fuel centroid solved exactly (29.7 %MAC, moves CG aft). DOW CG anchored at 24.0 %MAC (the MD-11 sits aft
                  # empty) and the even-load cargo centroid fitted to match (15.2 %MAC: a heavy main deck pulls CG forward).
                  # Single-point anchor -- provisional until a second, differently-loaded EFB pair separates DOW from cargo.
                  "MD11F": {"dow": 24.0, "cargo": 15.2, "fuel": 29.7, "trim_intercept": 9.2}}
# Center-of-gravity limits (%MAC) from the simulator aircraft's own flight model (iniBuilds A300-600: 15% to 34%; MD-11: 9% to 32.5%)
CG_LIMITS = {"A306F": (15.0, 34.0), "MD11F": (9.0, 32.5)}

def awb(rng):
    serial = rng.randrange(1_000_000, 9_999_999)
    return f"{AWB_PREFIX}-{serial}{serial % 7}"


def aog_pool(cargo):
    """An AOG recovery flight carries the repair kit itself: one item per part of the kit on the mission
    ("main landing gear shock strut assemblies, gear change tooling and jacks, structural repair kit")."""
    items = [x.strip() for x in re.split(r",\s*", str(cargo or "")) if x.strip()]
    heavy = ("strut", "engine", "jack", "gear", "apu", "flap", "stabilizer", "rudder")
    return [(x[0].upper() + x[1:], ["AOG", "HEA"] if any(h in x.lower() for h in heavy) else ["AOG"], None) for x in items] or \
        [("Aircraft spares", ["AOG"], None)]


def pool_for(cargo, category):
    """What the units on a flight hold. Keyword pools give realistic items and handling codes; when nothing matches, the
    mission's own cargo goes on the manifest (never unrelated general freight: racehorses aren't Haier for Costco)."""
    text = f"{cargo} {category}".lower()
    what = str(cargo or "").strip()
    what = (what[0].upper() + what[1:]) if what else "General cargo"
    pool = []
    for keys, items in POOLS:
        if any(k in text for k in keys):
            pool += [(it[0].replace("{cargo}", what),) + tuple(it[1:]) for it in items]
    return pool or ([(what, ["GEN"], None)] if cargo and str(cargo).strip() else GENERAL)


# What the simulator aircraft PAC pilots fly will actually load, where it's less than the real aircraft's structural
# limits: a load sheet should never hold more than the pilot can put on board. PMDG 737-800BCF (MSFS) ground services
# loader, tested 1 Dec 2026: "Reduced to capacity" at 34,960 lb on the main deck, 4,156 lb forward hold, 5,189 lb aft
# hold (44,305 lb in all; PAC flies the type to 44,000).
SIM_LIMITS = {"B738F": {"main_total": 34960, "FWD BULK": 4156, "AFT BULK": 5189}}


def sim_cap(code, pos, cap):
    """A position's limit, held to what the simulator's loader takes for that hold."""
    lim = (SIM_LIMITS.get(code) or {}).get(pos)
    return min(cap, lim) if lim else cap


def main_deck_budget(code):
    return (SIM_LIMITS.get(code) or {}).get("main_total")


def main_positions(code, deck):
    if code == "B738F":   # the real 737-800SF/BCF: ten full positions (M1-M10) and the small P12 at the back (PAC's M12)
        return [f"M{i:02d}" for i in range(1, 11)] + ["M12"]
    return [f"M{i + 1:02d}" for i in range(deck["main"])]


def transfer_positions_needed(code, fleet, items):
    """Main-deck positions to keep free for selected warehouse cargo. One per stored unit, more when a unit is heavier
    than this aircraft's positions take (attach_transfers splits it), plus any compact bay at the back of the deck,
    which the load sheet leaves free first but which can't take a full unit."""
    weights = [int(u.get("weight_lbs") or 0) for item in items or [] for u in ((item.get("data") or {}).get("unit_details") or [])]
    weights = [w for w in weights if w > 0]
    if not weights:
        return 0
    deck = DECKS.get(code) or {"main": 0, "uld": "PMC", "cap": 13000}
    main = main_positions(code, deck)
    import wb
    caps = wb.position_limits_lbs(code) or {}
    full = [min(int(deck["cap"]), caps.get(p, int(deck["cap"]))) for p in main if _unit_for_position(code, p, deck["uld"]) != "COMPACT"]
    ref = min(full) if full else int(deck.get("cap") or 13000)
    need = sum(-(-w // ref) for w in weights)
    compact = sum(1 for p in main[-need:] if _unit_for_position(code, p, deck["uld"]) == "COMPACT") if need else 0
    return need + compact


def generate(booking, fleet, pilot, now=None):
    m, ofp = booking["mission"], booking.get("ofp") or {}
    code = booking["aircraft"]
    ac = fleet.get(code, {})
    pl_max = ac.get("max_payload_lbs", 50000)
    deck = DECKS.get(code) or ({"main": max(8, min(40, round(pl_max / 9000))), "uld": "PMC", "cap": 13000, "lower": 8, "luld": "AKE", "lcap": 3500}
                               if pl_max >= 90000 else
                               {"main": max(4, min(16, round(pl_max / 4500))), "uld": "PAG", "cap": 7500, "lower": 2, "luld": "BULK", "lcap": 4000})
    # a preliminary load sheet hands its seed to the booking, so the release keeps the same units, positions and waybills
    seed = booking.get("manifest_seed") or f"{booking['flight_number']}|{booking.get('requested_at')}"
    rng = random.Random(seed)
    ferry = m.get("category") == "Ferry" or str(m.get("cargo", "")).startswith(("Ferry", "Positioning")) or "(no cargo)" in str(m.get("cargo", ""))
    payload_target = min(int(ofp.get("payload_lbs") or m.get("payload_lbs") or 0),
                         int(m.get("payload_lbs") or 0), int(ac.get("max_payload_lbs") or 0))
    transfer = int(booking.get("cargo_transfer_weight_lbs") or 0)
    if transfer and booking.get("cargo_room_lbs"):
        # transfer freight rides on top: the flight keeps its own load as far as the aircraft can lift both. An OFP planned
        # before the freight was added caps the total at its payload (the pilot regenerates it to carry the lot).
        own = min(int(m.get("payload_lbs") or 0), int(ac.get("max_payload_lbs") or 0), int(booking["cargo_room_lbs"]) - transfer)
        if ofp.get("payload_lbs"):
            own = min(own, int(ofp["payload_lbs"]) - transfer)
        payload = 0 if ferry else max(0, own)
    else:
        payload = 0 if ferry else max(0, payload_target - transfer)

    # positions
    main = main_positions(code, deck)
    lower = ([f"L{i + 1}" for i in range(deck["lower"])] if deck["luld"] != "BULK" else ["FWD BULK", "AFT BULK"][:deck["lower"]])
    positions, dgs = [], []
    if payload > 0:
        aog = bool(m.get("aog_case"))
        pool = aog_pool(m.get("cargo")) if aog else pool_for(m.get("cargo", ""), m.get("category", ""))
        words = set(str(m.get("cargo", "")).lower().replace(",", " ").split())
        pool.sort(key=lambda it: -len(words & set(it[0].lower().replace(",", " ").split())))
        cap_total = deck["main"] * deck["cap"] + len(lower) * deck["lcap"]
        fill = min(1.0, payload / max(1, cap_total) * 1.6 + 0.12)
        reserve_main = min(deck["main"], int(booking.get("cargo_transfer_unit_count") or 0))
        n_main = max(1, min(deck["main"] - reserve_main, round(deck["main"] * fill)))
        n_low = min(len(lower), round(len(lower) * fill * 0.8))
        import wb  # documented per-position limits where PAC has the aircraft's weight-and-balance data
        caps = wb.position_limits_lbs(code)
        budget = main_deck_budget(code)
        own_lower = lower
        if budget and transfer > budget:
            # transfer freight heavier than the main deck takes: keep whole holds free for the rest of it, and carry
            # only as much of the flight's own load as still fits
            hold_cap = {p: sim_cap(code, p, min(int(deck["lcap"]), (caps or {}).get(p, int(deck["lcap"])))) for p in lower}
            need, keep = transfer - budget, []
            for p in sorted(lower, key=lambda x: -hold_cap[x]):
                if need <= 0:
                    break
                keep.append(p)
                need -= hold_cap[p]
            own_lower = [p for p in lower if p not in keep]
            payload = min(payload, sum(hold_cap[p] for p in own_lower))
            n_low = min(n_low, len(own_lower))

        def build(n_main, n_low):
            sl = [(p, _unit_for_position(code, p, deck["uld"]), deck["cap"]) for p in main[:n_main]] + [(p, deck["luld"], deck["lcap"]) for p in own_lower[:n_low]]
            if caps:
                sl = [(p, u, min(c, caps.get(p, c))) for p, u, c in sl]
            sl = [(p, u, sim_cap(code, p, c)) for p, u, c in sl]
            if budget:   # the main deck as a whole, less any transfer freight that will ride there
                room = max(0, budget - transfer)
                on_main = sum(c for p, _, c in sl if p in main)
                if on_main > room:
                    k = room / on_main
                    sl = [(p, u, int(c * k) // 10 * 10 if p in main else c) for p, u, c in sl]
            return [x for x in sl if x[2] > 0]      # no empty units where the deck has no room left
        slots = build(n_main, n_low)
        # open more positions until the load fits under every limit (holds first, then the rest of the main deck)
        while sum(c for _, _, c in slots) < payload:
            if n_low < len(own_lower):
                n_low += 1
            elif n_main < deck["main"] - reserve_main:
                n_main += 1
            else:
                break
            slots = build(n_main, n_low)
        # spread weight, then keep every unit under its limit
        raw = [rng.uniform(0.65, 1.35) * cap for _, _, cap in slots]
        scale = payload / sum(raw) if sum(raw) else 0
        wts = [min(cap, round(r * scale / 10) * 10) for r, (_, _, cap) in zip(raw, slots)]
        short = payload - sum(wts)
        for i in range(len(wts)):
            if short <= 0:
                break
            room = slots[i][2] - wts[i]
            add = min(room, short)
            wts[i] += add
            short -= add
        drift = payload - sum(wts)
        if drift and wts[-1] + drift <= slots[-1][2]:
            wts[-1] += drift
        used = {}
        def pick(first):
            if aog:                       # the kit, in order: every part of it gets on board
                k = used.get("_aog", 0)
                used["_aog"] = k + 1
                return pool[k % len(pool)]
            order = ([pool[0]] if first or rng.random() < 0.6 else []) + rng.sample(pool, len(pool)) + [p for p in pool if len(p) < 4]
            for it in order:
                limit = it[3] if len(it) > 3 else None
                if limit is None or used.get(it[0], 0) < limit:
                    used[it[0]] = used.get(it[0], 0) + 1
                    return it
            return GENERAL[0]
        for n, ((pos, uld, cap), w) in enumerate(zip(slots, wts)):
            item = pick(n == 0)
            desc, shc, dgkey = item[0], item[1], item[2]
            pcs = max(1, round(w / rng.uniform(60, 420)))
            if uld == "BULK":
                unit_id = "BULK"
            else:
                unit_id = _unit_id(uld, rng)
            positions.append({"pos": pos, "uld": uld, "unit": unit_id, "awb": awb(rng), "contents": desc, "shc": list(shc),
                              "pieces": pcs, "weight_lbs": int(w), "dg": None})
            if dgkey:
                spec = DG[dgkey]
                qty = spec["qty"][0] if spec["qty"][0] == spec["qty"][1] else rng.randint(*spec["qty"])
                entry = {"un": spec["un"], "name": spec["name"], "cls": spec["cls"], "sub": spec.get("sub", ""), "imp": spec["imp"],
                         "pieces": 1 if spec["unit"] == "pc" else rng.randint(1, 12), "net": f"{qty} {spec['unit']}",
                         "pos": pos, "awb": positions[-1]["awb"], "cao": dgkey == "rli0"}
                dgs.append(entry)
                positions[-1]["dg"] = spec["imp"]
                if spec["imp"] not in positions[-1]["shc"]:
                    positions[-1]["shc"].append(spec["imp"])

    # load control plans the main deck for balance before the aircraft arrives (types with weight-and-balance data)
    import wb
    load_control = None
    if positions and wb.supported(code) and code in LIMITS and ac.get("max_payload_lbs"):
        main_slots = [p for p in main if p != "M12"] if code == "B738F" else main
        dow_est = LIMITS[code][0] - ac["max_payload_lbs"]
        burn = ac.get("fuel_burn_pph") or 5000
        # mission-based fuel estimate (not the OFP), so the preliminary load sheet and the release keep the same positions
        trip_est = burn * max(.3, ((m.get("target_block_min") or 60) - 25) / 60)
        tof_est = trip_est * 1.6
        load_control = {"dow": dow_est, "tof": tof_est, "trip": trip_est, "movable": main_slots}
        plan = wb.auto_assign(code, positions, dow_est, tof_est, trip_est, main_slots)
        if plan:
            for p in positions:
                p["pos"] = plan.get(p["pos"], p["pos"])
            for g in dgs:
                g["pos"] = plan.get(g["pos"], g["pos"])

    # times
    req = booking.get("requested_at") or (now or dt.datetime.now(dt.timezone.utc).timestamp())
    std = dt.datetime.fromtimestamp(req, dt.timezone.utc) + dt.timedelta(minutes=45)
    std = std.replace(minute=(std.minute // 5) * 5, second=0, microsecond=0)
    block = ofp.get("est_block_min") or m.get("target_block_min") or 60
    sta = std + dt.timedelta(minutes=block)

    shc_used = sorted({c for p in positions for c in p["shc"]})
    fuel = {k: ofp.get(k) for k in ("block_fuel_lbs", "taxi_fuel_lbs", "trip_fuel_lbs", "reserve_fuel_lbs")}
    weights = {"payload_lbs": payload, "zfw_lbs": ofp.get("zfw_lbs"), "tow_lbs": ofp.get("tow_lbs"), "ldw_lbs": ofp.get("ldw_lbs"),
               "mtow_lbs": ac.get("mtow_lbs"), "max_payload_lbs": ac.get("max_payload_lbs")}
    d = {
        "version": 1, "ferry": ferry,
        "flight": booking["flight_number"], "mission_id": m["id"], "mission_title": m["title"], "category": m.get("category"),
        "priority": m.get("priority"), "briefing": m.get("briefing", ""), "cargo": m.get("cargo", ""), "scenario": m.get("scenario"), "aog_case": m.get("aog_case"),
        "date": std.strftime("%d %b %Y").upper(), "std": std.strftime("%H%MZ"), "sta": sta.strftime("%H%MZ"), "block_min": block,
        "aircraft": code, "aircraft_name": ac.get("name", code), "icao": ac.get("icao", ""), "tail": booking.get("airframe") or booking.get("partner_reg") or ofp.get("registration") or ("Partner aircraft" if m.get("contract") else "—"),
        "origin": m["origin"], "destination": m["destination"], "alternate": ofp.get("alternate"),
        "route": ofp.get("route") or "", "cruise": f"FL{round((ofp.get('cruise_ft') or 0) / 100):03d}" if ofp.get("cruise_ft") else "",
        "distance_nm": ofp.get("distance_nm") or m.get("distance_nm"), "ofp_id": ofp.get("request_id") or "",
        "captain": pilot, "fuel": fuel, "weights": weights,
        "deck": {"main": main, "lower": lower, "uld": deck["uld"], "luld": deck["luld"], "cap": deck["cap"], "lcap": deck["lcap"]},
        "positions": positions, "dg": dgs, "shc": [{"code": c, "name": SHC_NAMES.get(c, c)} for c in shc_used],
        "totals": {"units": len(positions), "pieces": sum(p["pieces"] for p in positions), "weight_lbs": sum(p["weight_lbs"] for p in positions),
                   "main_lbs": sum(p["weight_lbs"] for p in positions if p["pos"].startswith("M")),
                   "lower_lbs": sum(p["weight_lbs"] for p in positions if not p["pos"].startswith("M"))},
        "release_no": f"{(m.get('operator') or {}).get('code', 'PAC')}-{std.strftime('%y%m%d')}-{rng.randrange(1000, 9999)}",
        "operator": m.get("operator"),
        "charter_customer": (m.get("customer") or {}).get("name", ""),
    }
    if load_control:
        d["load_control"] = load_control   # so transfer cargo added later is balanced with the rest (attach_transfers)
    import shipments  # shippers, consignees and the ground handling timeline
    d["shipment_seed"] = seed
    shipments.add(d)
    import group  # freight for Pagani Remote Aviation on flights into its gateways (Anchorage, Athens, Port Moresby, Boise, Keflavík)
    return group.add_onward(d, booking)


def _rebalance(d):
    """Load control again once transfer cargo is aboard: generate() balanced only its own units, and transfer units went
    into whatever positions were left, which could leave the CG far forward or aft. Same estimates as generate(), so
    the preliminary load sheet and the release agree. Moves positions only; weights and identities stay."""
    lc = d.get("load_control")
    if not lc or not d.get("positions"):
        return
    import wb
    plan = wb.auto_assign(d["aircraft"], d["positions"], lc["dow"], lc["tof"], lc["trip"], lc["movable"])
    if not plan or all(k == v for k, v in plan.items()) or len(set(plan.values())) != len(plan):
        return
    for p in d["positions"]:
        p["pos"] = plan.get(p["pos"], p["pos"])
    d["positions"].sort(key=lambda p: (not p["pos"].startswith("M"), p["pos"]))
    for key in ("dg", "onward"):
        for item in d.get(key) or []:
            if item.get("pos"):
                item["pos"] = plan.get(item["pos"], item["pos"])
    for sh in d.get("shipments") or []:
        if sh.get("units"):
            sh["units"] = [plan.get(x, x) for x in sh["units"]]


def offload(d, unit_ids):
    """Leave chosen units behind: the pilot ticks them on the load sheet when the load is over a limit. Only this
    flight's own cargo (transfer freight is chosen with its own boxes), and at least one unit stays aboard. Shipments,
    the NOTOC and village freight follow; the rest of the load is balanced again. The weight left behind goes to the
    warehouse as waiting freight when the flight is filed (cargo_network.create_volume_recovery). Unknown ids, which
    happen when the load changed since the box was ticked, are ignored."""
    want = {str(u) for u in unit_ids or [] if u}
    positions = d.get("positions") or []
    drop = [p for p in positions if unit_key(p) in want and not p.get("transfer") and not _is_transfer(d, p)]
    if not drop or len(drop) >= len(positions):
        d.pop("offloaded", None)
        return d
    gone = {p["pos"] for p in drop}
    keep = [p for p in positions if p["pos"] not in gone]
    d["positions"] = keep
    d["dg"] = [g for g in d.get("dg") or [] if g.get("pos") not in gone]
    if d.get("onward"):
        last = keep[-1]
        for it in d["onward"]:
            if it.get("pos") in gone:
                it["pos"], it["awb"] = last["pos"], last["awb"]
    removed = {p["pos"]: p for p in drop}
    ships = []
    for sh in d.get("shipments") or []:
        lost = [removed[u] for u in sh.get("units") or [] if u in removed]
        if lost:
            sh["units"] = [u for u in sh["units"] if u not in removed]
            sh["weight_lbs"] = int(sh.get("weight_lbs") or 0) - sum(int(x["weight_lbs"]) for x in lost)
            sh["pieces"] = int(sh.get("pieces") or 0) - sum(int(x["pieces"]) for x in lost)
        if sh.get("units"):
            ships.append(sh)
    for i, sh in enumerate(ships):
        sh["no"] = i + 1
    d["shipments"] = ships
    d["offloaded"] = [{"key": unit_key(p), "unit": p["unit"], "pos": p["pos"], "awb": p.get("awb"), "contents": p.get("contents"),
                       "weight_lbs": int(p["weight_lbs"]), "pieces": int(p["pieces"])} for p in drop]
    lbs = sum(x["weight_lbs"] for x in d["offloaded"])
    w = d.setdefault("weights", {})
    w["payload_lbs"] = sum(p["weight_lbs"] for p in keep)
    for k in ("zfw_lbs", "tow_lbs", "ldw_lbs"):   # an OFP's weights included the cargo now left behind
        if w.get(k):
            w[k] = int(w[k]) - lbs
    d["totals"] = {"units": len(keep), "pieces": sum(p["pieces"] for p in keep), "weight_lbs": sum(p["weight_lbs"] for p in keep),
                   "main_lbs": sum(p["weight_lbs"] for p in keep if p["pos"].startswith("M")),
                   "lower_lbs": sum(p["weight_lbs"] for p in keep if not p["pos"].startswith("M"))}
    _rebalance(d)
    return d


def unit_key(p):
    """How the load sheet names a unit the pilot can leave behind: its ULD number, or for bulk loads (all called
    BULK) the hold they're in, which never moves."""
    unit = str(p.get("unit") or "")
    return f"BULK@{p.get('pos')}" if unit == "BULK" or not unit else unit


def _is_transfer(d, p):
    return any(sh.get("transfer") and p["pos"] in (sh.get("units") or []) for sh in d.get("shipments") or [])


def attach_transfers(d, shipments, booking):
    """Put previously manifested warehouse shipments into free positions on this flight."""
    if not shipments:
        return d
    occupied = {p["pos"] for p in d.get("positions") or []}
    deck = d["deck"]
    import wb
    caps = wb.position_limits_lbs(d["aircraft"]) or {}
    slots = []
    for pos in deck["main"]:
        if pos not in occupied:
            slots.append((pos, _unit_for_position(d["aircraft"], pos, deck["uld"]), min(int(deck["cap"]), caps.get(pos, int(deck["cap"])))))
    for pos in deck["lower"]:
        if pos not in occupied:
            cap = int(deck["lcap"])
            slots.append((pos, deck["luld"], sim_cap(d["aircraft"], pos, min(cap, caps.get(pos, cap)))))
    budget = main_deck_budget(d["aircraft"])
    main_left = None if budget is None else budget - sum(int(p.get("weight_lbs") or 0) for p in d.get("positions") or [] if p["pos"] in deck["main"])

    def fits(slot, w):
        return slot[2] >= w and (main_left is None or slot[0] not in deck["main"] or main_left >= w)

    for item in shipments:
        shipment = dict(item["data"])
        shipment["shipment_id"] = item["id"]
        shipment["transfer"] = True
        shipment["cargo_source_awb"] = shipment.get("cargo_source_awb") or item["awb"]
        shipment["awb"] = item["awb"]
        shipment.setdefault("destination", {"icao": item["destination"]})
        source_units = shipment.get("unit_details") or []
        if not source_units:
            raise ValueError(f"Transfer shipment {item['awb']} has no stored unit manifest and cannot be loaded.")
        loaded_units = []
        for source in source_units:
            weight = int(source.get("weight_lbs") or 0)
            pieces = int(source.get("pieces") or 0)
            if weight <= 0 or pieces <= 0:
                raise ValueError(f"Transfer shipment {item['awb']} has an invalid unit manifest.")
            chunks = []
            while weight:
                cap = max((slot[2] if (main_left is None or slot[0] not in deck["main"]) else min(slot[2], max(0, main_left)) for slot in slots), default=0)
                if cap <= 0:
                    raise ValueError(f"The {d['aircraft_name']} has no free positions for all selected transfer cargo.")
                chunk = min(weight, cap)
                chunks.append(chunk)
                weight -= chunk
            if len(chunks) > pieces:
                raise ValueError(f"AWB {item['awb']} has a unit too heavy for this aircraft's ULD limits.")
            remaining_pieces = pieces
            remaining_weight = sum(chunks)
            for index, chunk in enumerate(chunks):
                compatible = next((i for i, slot in enumerate(slots) if fits(slot, chunk)), None)
                if compatible is None:
                    raise ValueError(f"The {d['aircraft_name']} has no compatible free ULD position for AWB {item['awb']}.")
                pos, uld, _ = slots.pop(compatible)
                if main_left is not None and pos in deck["main"]:
                    main_left -= chunk
                unit_pieces = (remaining_pieces if index == len(chunks) - 1 else
                               max(1, min(remaining_pieces - len(chunks[index + 1:]),
                                          round(pieces * chunk / remaining_weight))))
                remaining_pieces -= unit_pieces
                remaining_weight -= chunk
                unit_rng = random.Random("{}|{}|{}".format(booking.get("manifest_seed"), item["awb"], pos))
                unit_id = "BULK" if uld == "BULK" else _unit_id(uld, unit_rng)
                position = {
                    "pos": pos, "uld": uld, "unit": unit_id, "awb": item["awb"],
                    "contents": source.get("contents") or shipment.get("contents") or "Transfer cargo",
                    "shc": list(source.get("shc") or shipment.get("shc") or ["GEN"]),
                    "pieces": unit_pieces, "weight_lbs": chunk, "dg": source.get("dg"),
                }
                d["positions"].append(position)
                dg_entry = source.get("dg_entry")
                if dg_entry and index == 0:
                    entry = dict(dg_entry)
                    entry.update({"pos": pos, "awb": item["awb"]})
                    d["dg"].append(entry)
                loaded_units.append(position)
        shipment["units"] = [p["pos"] for p in loaded_units]
        shipment["unit_details"] = loaded_units
        shipment["pieces"] = sum(p["pieces"] for p in loaded_units)
        shipment["weight_lbs"] = sum(p["weight_lbs"] for p in loaded_units)
        shipment["no"] = len(d["shipments"]) + 1
        awb_doc = shipment.get("awb_doc") or {}
        track = awb_doc.get("track") or []
        manifest_event = f"MANIFESTED ON {d.get('flight', '')}"
        if not any(event.get("what") == manifest_event for event in track):
            try:
                day = dt.datetime.strptime(d["date"], "%d %b %Y").replace(tzinfo=dt.timezone.utc)
                std = day.replace(hour=int(d["std"][:2]), minute=int(d["std"][2:4]))
            except (KeyError, TypeError, ValueError):
                raise ValueError(f"Transfer shipment {item['awb']} has invalid dispatch times.")
            sta = std + dt.timedelta(minutes=d.get("block_min") or 60)
            stamp = lambda value: value.strftime("%d%b %H%MZ").upper()
            track.extend([
                {"code": "MAN", "what": manifest_event, "at": stamp(std - dt.timedelta(minutes=20)), "where": d["origin"]["icao"]},
                {"code": "DEP", "what": "DEPARTED", "at": stamp(std), "where": d["origin"]["icao"]},
                {"code": "ARR", "what": "ARRIVED", "at": stamp(sta), "where": d["destination"]["icao"]},
                {"code": "RCF", "what": "RECEIVED FROM FLIGHT", "at": stamp(sta + dt.timedelta(minutes=35)),
                 "where": d["destination"]["icao"]},
            ])
            final = (shipment.get("destination") or {}).get("icao") or item["destination"]
            if final == d["destination"]["icao"]:
                track.append({"code": "DLV", "what": "DELIVERED TO CONSIGNEE", "at": stamp(sta + dt.timedelta(hours=6)),
                              "where": d["destination"]["icao"]})
            else:
                track.append({"code": "TRS", "what": f"TRANSFER TO {final}", "at": stamp(sta + dt.timedelta(minutes=50)),
                              "where": d["destination"]["icao"]})
            awb_doc["track"] = track
            shipment["awb_doc"] = awb_doc
        d["shipments"].append(shipment)

    positions = d["positions"]
    d["weights"]["payload_lbs"] = sum(p["weight_lbs"] for p in positions)
    d["totals"] = {
        "units": len(positions),
        "pieces": sum(p["pieces"] for p in positions),
        "weight_lbs": sum(p["weight_lbs"] for p in positions),
        "main_lbs": sum(p["weight_lbs"] for p in positions if p["pos"].startswith("M")),
        "lower_lbs": sum(p["weight_lbs"] for p in positions if not p["pos"].startswith("M")),
    }
    used = sorted({code for p in positions for code in p.get("shc") or []})
    d["shc"] = [{"code": code, "name": SHC_NAMES.get(code, code)} for code in used]
    _rebalance(d)
    return d


# ---------------------------------------------------------------- the paperwork around the release (authentic figures)
# published structural limits (lb): max zero fuel weight and max landing weight; MTOW comes from the fleet data
LIMITS = {"B732F": (95000, 105000), "B733F": (109600, 116600), "B738F": (138300, 146300), "B722F": (147000, 161000),
          "A306F": (286600, 308600), "MD11F": (451300, 481500), "B752F": (200000, 210000), "B763F": (309000, 326000),
          "B77F": (547000, 575000), "A332F": (374800, 401200), "B742F": (590000, 660000), "B744F": (610000, 666000), "B748F": (721000, 757000)}
# ICAO emergency response drill codes and packing groups for the dangerous goods PAC carries
ERG = {"UN3480": ("12FZ", "—"), "UN1066": ("2L", "—"), "UN1760": ("8L", "II"), "UN1845": ("9A", "—"), "UN3481": ("12FZ", "—"), "UN3530": ("9L", "—"), "UN1072": ("2X", "—"), "UN2794": ("8L", "III"),
       "UN1263": ("3L", "II"), "ID8000": ("9L", "—")}
DISPATCHERS = ["R. MORALES", "K. OYELARAN", "T. BRANDT", "M. CASTELLANO", "J. WHITFIELD", "S. NAKAMURA", "A. DELACROIX", "P. SINGH"]


def paperwork(d, fleet, booking=None, notams=None, captain_rank=None, airports=None, dow_override=None):
    """Everything a real release package carries beyond the cargo: limits, the loadsheet figures, dispatcher, SELCAL,
    release validity, minimum fuel and company NOTAMs. Deterministic for a given release, so reprints match."""
    rng = random.Random(d.get("release_no", "") + "|paperwork")
    ac = fleet.get(d["aircraft"], {})
    mtow = ac.get("mtow_lbs") or 150000
    mzfw, mlw = LIMITS.get(d["aircraft"], (round(mtow * .75, -2), round(mtow * .8, -2)))
    max_pl = ac.get("max_payload_lbs") or round(mzfw * .4)
    # dry operating weight: max payload is MZFW less DOW, so a full legal load always fits under the MZFW
    dow = round(mzfw - max_pl, -2) if d["aircraft"] in LIMITS and ac.get("max_payload_lbs") else max(round(mzfw - max_pl, -2), round(mtow * .45, -2))
    if dow_override:   # the dry operating weight PAC has seen in pilots' SimBrief plans for this type
        dow = round(dow_override, -2)
    w, f = d.get("weights") or {}, d.get("fuel") or {}
    payload = int(w.get("payload_lbs") or 0)
    zfw = int(w.get("zfw_lbs") or (dow + payload))
    dow = zfw - payload if w.get("zfw_lbs") else dow  # the OFP's dry operating weight when there is one
    burn = ac.get("fuel_burn_pph") or 5000
    block_min = d.get("block_min") or 60
    trip = int(f.get("trip_fuel_lbs") or round(burn * max(.3, (block_min - 25) / 60) * 1.05, -1))
    taxi = int(f.get("taxi_fuel_lbs") or round(burn * .08, -1))
    reserve = int(f.get("reserve_fuel_lbs") or round(burn * .75, -1))
    contingency = round(trip * .05, -1)
    block = int(f.get("block_fuel_lbs") or (trip + taxi + reserve + contingency + round(burn * .5, -1)))
    tof = block - taxi
    tow = int(w.get("tow_lbs") or (zfw + tof))
    law = int(w.get("ldw_lbs") or (tow - trip))
    # supernumeraries (grooms, attendants, couriers, AOG engineers) fly as extra crew: like real freighter
    # operators, PAC adds their standard weight to the dry operating weight, not to the cargo payload
    import people
    aboard = people.aboard((booking or {}).get("mission"), {c for p in d.get("positions") or [] for c in p.get("shc") or []})
    supy_lbs = people.total(aboard) * people.STANDARD_LBS
    dow, zfw, tow, law = dow + supy_lbs, zfw + supy_lbs, tow + supy_lbs, law + supy_lbs
    min_release = trip + reserve + contingency + round(burn * .25, -1)  # trip, final reserve, contingency, alternate allowance
    # balance: where the cargo sits along the hold sets the center of gravity (%MAC) and the stabilizer trim
    main = d.get("deck", {}).get("main") or []
    pos_ix = {p: (i + .5) / max(1, len(main)) for i, p in enumerate(main)}
    moment = sum(p["weight_lbs"] * pos_ix.get(p["pos"], .55) for p in d.get("positions", []))
    pcg = moment / payload if payload else .5
    cal = CG_CALIBRATION.get(d.get("aircraft"), {})
    if cal.get("cargo"):          # calibrated: weighted moments of the empty aircraft, the cargo and the fuel
        mac_dow = cal["dow"]
        mac_zfw = round((dow * mac_dow + payload * (cal["cargo"] + (pcg - .5) * 22)) / max(1, zfw), 1)
        mac_tow = round((zfw * mac_zfw + tof * cal["fuel"]) / max(1, zfw + tof), 1)
    else:
        mac_dow = cal.get("dow", 22.0) + rng.uniform(-1.5, 1.5) * (0.3 if cal else 1)
        mac_zfw = round((dow * mac_dow + payload * (14 + pcg * 22)) / max(1, zfw), 1)
        mac_tow = round(mac_zfw + (tof / max(1, tow)) * cal.get("fuel", -4.5), 1)
    doi = round(45 + (mac_dow - 22) * 2.4, 1)
    dli = round(doi + (mac_zfw - mac_dow) * 3.1, 1)
    lizfw, litow = dli, round(dli + (mac_tow - mac_zfw) * 3.1, 1)
    airbus = ac.get("icao", "").startswith("A")
    trim = f"{round((26 - mac_tow) * .2, 1):+.1f} THS" if airbus else f"{round(cal.get('trim_intercept', 9.6) - .2 * mac_tow, 1):.1f} UNITS"
    cg_source = "estimate"
    import wb  # real weight and balance where PAC has documented data for the type
    bal = wb.balance(d["aircraft"], d.get("positions") or [], dow, tof, trip) if wb.supported(d["aircraft"]) else None
    if bal and bal.get("available"):
        zf, to, lw = bal["phases"]
        mac_zfw, mac_tow, mac_ldw = zf["pct_mac"], to["pct_mac"], lw["pct_mac"]
        doi, lizfw, litow, lildw = bal["doi"], zf["index"], to["index"], lw["index"]
        dli = lizfw
        trim = f"{bal['trim_units']:.2f} UNITS (FLAPS {bal['trim_flaps']})" if bal.get("trim_units") is not None else "FROM FMC (TAKEOFF REF)"
        cg_source = "provisional" if bal.get("provisional") else "calculated"
    else:
        mac_ldw, lildw = None, None
    underload = min(mzfw - zfw, mtow - tow, mlw + trip - tow)
    issued = (booking or {}).get("requested_at") or 0
    reg = str(d.get("tail") or "")
    sel = "".join(rng.sample("ABCDEFGHJKLMPQRS", 4))
    crew = ("3/0" if d["aircraft"] in ("B722F", "B742F") else "2/0") + (f"/{people.total(aboard)}" if aboard else "")
    dow, zfw, tof, tow, trip, law, taxi, block, underload, min_release, contingency, mzfw, mlw, mtow, max_pl = (
        int(round(v)) for v in (dow, zfw, tof, tow, trip, law, taxi, block, underload, min_release, contingency, mzfw, mlw, mtow, max_pl))
    return {
        "limits": {"mzfw": mzfw, "mtow": mtow, "mlw": mlw, "max_payload": max_pl},
        "min_rwy_ft": ac.get("min_rwy_ft"),
        "loadsheet": {"dow": dow, "payload": payload, "zfw": zfw, "tof": tof, "tow": tow, "trip": trip, "law": law, "taxi": taxi, "block": block,
                      "underload": underload, "doi": doi, "dli": dli, "lizfw": lizfw, "litow": litow, "mac_zfw": mac_zfw, "mac_tow": mac_tow, "cg_limits": CG_LIMITS.get(d.get("aircraft")),
                      "mac_ldw": mac_ldw, "lildw": lildw, "trim": trim, "crew": crew, "edno": "01", "cg_source": cg_source,
                      "supy": people.total(aboard), "supy_text": people.summary(aboard), "supy_lbs": supy_lbs},
        "people": aboard,
        "ops_rules": __import__("ops_rules").rules(d, airports),
        "balance": bal,
        "min_release_fuel": min_release, "contingency": contingency,
        "dispatcher": {"name": rng.choice(DISPATCHERS), "cert": f"ADX {rng.randrange(2000000, 3999999)}"},
        "pic_cert": f"ATP {rng.randrange(2000000, 3999999)}", "captain_rank": captain_rank,
        "selcal": f"{sel[:2]}-{sel[2:]}", "callsign": "PAGANI " + "".join(ch for ch in d["flight"] if ch.isdigit()),
        "issued_at": issued, "fltplan_filed": "YES" if d.get("ofp_id") else "NO",
        "cost_index": ((booking or {}).get("ofp") or {}).get("cost_index"),
        "erg": {k: {"erg": v[0], "pg": v[1]} for k, v in ERG.items()},
        "briefing": __import__("copy").deepcopy(((booking or {}).get("ofp") or {}).get("briefing")),
        "notams": [{"title": n.get("title"), "body": n.get("body"), "id": n.get("id")} for n in (notams or [])],
        "form": {"release": "OCC-121-1 REV 07/26", "loadsheet": "LDS-517 REV 03/26", "manifest": "CGO-210 REV 05/26",
                 "notoc": "DGR-1001 REV 01/26", "weather": "OCC-WX-4 REV 07/26", "awb": "CGO-AWB REV 11/26"},
        "reg_hash": reg,
        "iata": {k: (airports or {}).get(k, {}).get("iata") or k[-3:] for k in
                 [d["origin"]["icao"], d["destination"]["icao"]] + ([d["alternate"]["icao"]] if d.get("alternate") else [])},
    }
