"""Dispatch release, cargo manifest and NOTOC for Pagani Air Cargo flights.

The manifest is generated once when a flight is booked (seeded from the flight
number and booking time) so the paperwork never changes between prints.
"""
from __future__ import annotations

from copy import deepcopy
from decimal import Decimal
import datetime as dt
from functools import lru_cache
import math
import random
import re

import cargo_manifest
import electronics_classification
import commodity_catalog
import uld_load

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
    "A332F": {"main": 26, "uld": "PMC", "cap": 12000, "lower": 12, "luld": "AKE", "lcap": 3500},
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
    "PES": "Fish and seafood", "BIG": "Outsized", "LHO": "Living human organs", "RXG": "Explosives 1.4G", "HEG": "Hatching eggs", "ECC": "E-commerce", "RFL": "Flammable liquid", "RRY": "Radioactive material",
    "DGR": "Dangerous-goods classification requires review",
}

# (keywords, contents, SHC codes, dangerous goods entry or None)
DG = {
    "ice": {"un": "UN1845", "name": "Carbon dioxide, solid (dry ice)", "cls": "9", "imp": "ICE", "unit": "kg", "qty": (40, 220)},
    "rli": {"un": "UN3481", "name": "Lithium ion batteries contained in equipment", "cls": "9", "imp": "RLI", "unit": "kg", "qty": (5, 60)},
    "rli_pack": {"un": "UN3481", "name": "Lithium ion batteries packed with equipment", "cls": "9", "imp": "RLI", "unit": "kg", "qty": (5, 60)},
    "eng": {"un": "UN3530", "name": "Engine, internal combustion", "cls": "9", "imp": "RMD", "unit": "pc", "qty": (1, 1)},
    "oxy": {"un": "UN1072", "name": "Oxygen, compressed", "cls": "2.2", "sub": "5.1", "imp": "RNG", "unit": "L", "qty": (400, 1500)},
    "acid": {"un": "UN2794", "name": "Batteries, wet, filled with acid", "cls": "8", "imp": "RCM", "unit": "kg", "qty": (60, 400)},
    "paint": {"un": "UN1263", "name": "Paint", "cls": "3", "imp": "RFL", "unit": "L", "qty": (20, 120)},
    "rli0": {"un": "UN3480", "name": "Lithium ion batteries", "cls": "9", "imp": "RLI", "unit": "kg", "qty": (200, 2400)},
    "gas": {"un": "UN1066", "name": "Nitrogen, compressed", "cls": "2.2", "imp": "RNG", "unit": "L", "qty": (600, 2400)},
    "corr": {"un": "UN1760", "name": "Corrosive liquid, n.o.s.", "cls": "8", "imp": "RCM", "unit": "L", "qty": (60, 400)},
    "rry": {"un": "UN2915", "name": "Radioactive material, Type A package", "cls": "7", "imp": "RRY", "unit": "TI", "qty": (1, 3)},
    "rryb": {"un": "UN2916", "name": "Radioactive material, Type B(U) package", "cls": "7", "imp": "RRY", "unit": "TI", "qty": (1, 5)},
    "fw": {"un": "UN0336", "name": "Fireworks", "cls": "1.4G", "imp": "RXG", "unit": "kg", "qty": (50, 400)},
    "id8000": {"un": "ID8000", "name": "Consumer commodity", "cls": "9", "imp": "RMD", "unit": "kg", "qty": (5, 40)},
}

# The keyword catalog for missions without a written theme (scheduled routes, seasonal scenarios, relief drafts).
# Each item is picked by its own keywords, whole words only ("tent" is not in "content"; a trailing * matches the start of
# a word: "pharma*" finds "pharmaceuticals"). "not": skip it when any of these appear. "needs": only with one of these.
# "with": items that come along with it (a race car's pit equipment). Parts of the description that no item covers go on
# the manifest in the mission's own words, so "shelter kits and solar lanterns" carries both, and nothing else.
CATALOG = [dict(entry, item=tuple(entry["item"])) for entry in commodity_catalog.LEGACY["CATALOG"]]


def _catalog_item(contents):
    return next((c for c in CATALOG if c["item"][0] == contents), None)


# kept for older callers and tests: (keys, items) pairs
POOLS = [(tuple(c["keys"]), [c["item"]]) for c in CATALOG]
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


@lru_cache(maxsize=1024)
def _keyword_pattern(key):
    wildcard = key.endswith("*")
    prefix = key[:-1] if wildcard else key
    return re.compile(r"(?<![a-z])" + re.escape(prefix) + ("" if wildcard else r"(s|es)?(?![a-z])"))


def keyword_hit(key, text):
    """A keyword matches whole words only (plurals allowed): "tent" is not in "content", "hospital" not in "hospitality".
    A trailing * matches the start of a word ("pharma*" finds "pharmaceuticals")."""
    return _keyword_pattern(key).search(text) is not None


_LEAD_IN = re.compile(r"^(with|for|in|on|under|from|to|of|a|an|the|loaded|staged|bound)\b", re.I)


def pool_for(cargo, category, mission=None):
    """What the units on a flight hold. A themed mission (job board, urgent request) carries its own written manifest
    (cargo_themes). Otherwise each catalog item whose keywords are in the cargo description goes on board, plus any part
    of the description no item covers, in the mission's own words; when nothing matches the whole description goes on
    the manifest (never unrelated general freight: racehorses aren't Haier for Costco). The category is never read:
    "Express" or "Humanitarian" says nothing about what's in the hold."""
    import cargo_themes
    t = cargo_themes.theme(mission)
    if t:
        return cargo_themes.pool(t)
    if mission and mission.get("commodity_profile"):
        return [commodity_catalog.item(mission["commodity_profile"])]
    text = str(cargo or "").lower()
    what = str(cargo or "").strip()
    what = (what[0].upper() + what[1:]) if what else "General cargo"
    hit = lambda ks: any(keyword_hit(k, text) for k in ks)
    chosen = [c for c in CATALOG if hit(c["keys"]) and not hit(c.get("not", [])) and (not c.get("needs") or hit(c["needs"]))]
    for c in list(chosen):
        for name in c.get("with", []):
            extra = _catalog_item(name)
            if extra and extra not in chosen:
                chosen.append(extra)
    def first_mention(c):                # the commodity named first leads the load
        at = [m.start() for k in c["keys"] for m in [re.search(r"(?<![a-z])" + re.escape(k.rstrip("*")), text)] if m]
        return min(at) if at else len(text)
    chosen.sort(key=first_mention)
    pool, names, spots = [], set(), []
    for c in chosen:
        it = (c["item"][0].replace("{cargo}", what),) + tuple(c["item"][1:])
        if it[0] not in names:
            names.add(it[0])
            pool.append(it)
            spots.append(first_mention(c))
    if not pool:
        key = commodity_catalog.classify(what) if (mission or {}).get("commodity_catalogue_version") else None
        if key and commodity_catalog.PROFILES[key]["valuation"] != "non_commercial":
            profile = commodity_catalog.PROFILES[key]
            return [(what, profile["handling"], profile.get("dg"))]
        return [(what, ["GEN"], None)] if cargo and str(cargo).strip() else GENERAL
    # parts of the description that nothing above covers ("solar lanterns" in "shelter kits and solar lanterns")
    if not any("{cargo}" in c["item"][0] for c in chosen):
        keys = [k for c in chosen for k in c["keys"]]
        rest = re.sub(r"^[^:]*:", "", str(cargo))   # "Village resupply: food, ..." -- the label isn't freight
        for k in keys:                   # keep "search and rescue" and "oil and gas" in one piece
            if " and " in k:
                rest = re.sub(re.escape(k.rstrip("*")), k.rstrip("*").replace(" and ", " & "), rest, flags=re.I)
        left = []
        bits = [(sep, re.sub(r"\s+", " ", part.replace(" & ", " and ")).strip(" .()"))
                for sep, part in re.findall(r"(^|,|;|\band\b|\bwith\b|\bplus\b)([^,;]*?)(?=,|;|\band\b|\bwith\b|\bplus\b|$)", rest)]
        covered = lambda low: any(keyword_hit(k, low) for k in keys)
        for i, (sep, part) in enumerate(bits):
            low = part.lower()
            if len(low) < 3 or _LEAD_IN.match(low) or covered(low) or "°c" in low:
                continue
            nxt = bits[i + 1] if i + 1 < len(bits) else None
            if (not low.endswith("s") and sep == "" and nxt and nxt[0] == "and" and covered(nxt[1].lower()) and len(low.split()) <= 2
                    and len(nxt[1].split()) >= 2 and not covered(nxt[1].split()[0].lower())):
                continue                 # "Alphonso and Sindhri mangoes": an adjective, not a second commodity
            if re.search(r"\b(cool|chilled|climate-controlled|temperature-controlled|ventilated|insulated|cold-chain|containers?|boxes|"
                         r"crates|stalls|pens|tanks|ice|escort|courier|grooms|stockmen|vet|veterinary|un\d+|class \d|only|aboard)\b", low) \
                    and len(low.split()) <= 3:
                continue                 # packing and escorts, not freight
            left.append(part[0].upper() + part[1:])
        if left:
            at = str(cargo).lower().find(left[0].lower())
            i = next((n for n, sp in enumerate(spots) if at >= 0 and sp > at), len(pool))
            pool.insert(i, (", ".join(left), ["GEN"], None))
    return pool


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
    weights = [cargo_manifest.weight(u["weight_lbs"]) for item in items or [] for u in item["data"]["unit_details"]]
    if not weights:
        return 0
    deck = DECKS.get(code) or {"main": 0, "uld": "PMC", "cap": 13000}
    main = main_positions(code, deck)
    import wb
    caps = wb.position_limits_lbs(code) or {}
    full = [min(int(deck["cap"]), caps.get(p, int(deck["cap"]))) for p in main if _unit_for_position(code, p, deck["uld"]) != "COMPACT"]
    ref = min(full) if full else int(deck.get("cap") or 13000)
    need = sum(int((w / ref).to_integral_value(rounding="ROUND_CEILING")) for w in weights)
    compact = sum(1 for p in main[-need:] if _unit_for_position(code, p, deck["uld"]) == "COMPACT") if need else 0
    return need + compact


def deck_layout(code, pl_max):
    deck = DECKS.get(code) or ({"main": max(8, min(40, round(pl_max / 9000))), "uld": "PMC", "cap": 13000, "lower": 8, "luld": "AKE", "lcap": 3500}
                               if pl_max >= 90000 else
                               {"main": max(4, min(16, round(pl_max / 4500))), "uld": "PAG", "cap": 7500, "lower": 2, "luld": "BULK", "lcap": 4000})
    lower = ([f"L{i + 1}" for i in range(deck["lower"])] if deck["luld"] != "BULK" else ["FWD BULK", "AFT BULK"][:deck["lower"]])
    return dict(deck, main=main_positions(code, deck), lower=lower, main_count=deck["main"])


def generate(booking, fleet, pilot, now=None):
    m, ofp = booking["mission"], booking.get("ofp") or {}
    code = booking["aircraft"]
    ac = fleet.get(code, {})
    pl_max = ac.get("max_payload_lbs", 50000)
    deck = deck_layout(code, pl_max)
    # a preliminary load sheet hands its seed to the booking, so the release keeps the same units, positions and waybills
    seed = booking.get("manifest_seed") or f"{booking['flight_number']}|{booking.get('requested_at')}"
    rng = random.Random(seed)
    ferry = m.get("category") == "Ferry" or str(m.get("cargo", "")).startswith(("Ferry", "Positioning")) or "(no cargo)" in str(m.get("cargo", ""))
    payload_target = min(int(ofp.get("payload_lbs") or m.get("payload_lbs") or 0),
                         int(m.get("payload_lbs") or 0), int(ac.get("max_payload_lbs") or 0))
    unified = m.get("unified_persistent_cargo") is True
    transfer = math.ceil(booking.get("cargo_transfer_weight_lbs") or 0)
    if unified:
        payload = 0
    elif booking.get("cargo_room_lbs") is not None:
        # transfer freight rides on top: the flight keeps its own load as far as the aircraft can lift both. An OFP planned
        # before the freight was added caps the total at its payload (the pilot regenerates it to carry the lot).
        own = min(int(m.get("payload_lbs") or 0), int(ac.get("max_payload_lbs") or 0), int(booking["cargo_room_lbs"]) - transfer)
        if ofp.get("payload_lbs"):
            own = min(own, int(ofp["payload_lbs"]) - transfer)
        payload = 0 if ferry else max(0, own)
    else:
        payload = 0 if ferry else max(0, payload_target - transfer)

    # positions
    main, lower = deck["main"], deck["lower"]
    positions, dgs = [], []
    if payload > 0:
        aog = bool(m.get("aog_case"))
        pool = aog_pool(m.get("cargo")) if aog else pool_for(m.get("cargo", ""), m.get("category", ""), m)
        main_count = deck["main_count"]
        cap_total = main_count * deck["cap"] + len(lower) * deck["lcap"]
        fill = min(1.0, payload / max(1, cap_total) * 1.6 + 0.12)
        reserve_main = min(main_count, int(booking.get("cargo_transfer_unit_count") or 0))
        n_main = max(1, min(main_count - reserve_main, round(main_count * fill)))
        n_low = min(len(lower), round(len(lower) * fill * 0.8))
        empty_uld_lot = m.get("empty_uld_reposition")
        legacy_uld_stack = m.get("empty_uld_stack")
        if empty_uld_lot or legacy_uld_stack:
            n_main, n_low = 1, 0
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
            elif n_main < main_count - reserve_main:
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
        import cargo_themes
        themed = cargo_themes.theme(m) is not None
        def pick(first):
            if aog:                       # the kit, in order: every part of it gets on board
                k = used.get("_aog", 0)
                used["_aog"] = k + 1
                return pool[k % len(pool)]
            if themed:                    # a written manifest: every item gets on board before any repeats
                unused = [it for it in pool if not used.get(it[0])]
                if unused:
                    it = unused[0] if first else rng.choice(unused)
                    used[it[0]] = 1
                    return it
                ok = [it for it in pool if len(it) < 4 or used.get(it[0], 0) < it[3]]
                if ok:                    # then an even mix of whatever has no unit limit left to reach
                    it = rng.choice(ok)
                    used[it[0]] = used.get(it[0], 0) + 1
                    return it
            order = ([pool[0]] if first or rng.random() < 0.6 else []) + rng.sample(pool, len(pool)) + [p for p in pool if len(p) < 4]
            for it in order:
                limit = it[3] if len(it) > 3 else None
                if limit is None or used.get(it[0], 0) < limit:
                    used[it[0]] = used.get(it[0], 0) + 1
                    return it
            return GENERAL[0]
        unit_ids = set()
        for n, ((pos, uld, cap), w) in enumerate(zip(slots, wts)):
            item = pick(n == 0)
            desc, shc, dgkey = item[0], item[1], item[2]
            electronics, shc = electronics_classification.generated(desc, m.get("cargo", ""), seed, shc, dgkey,
                                                                     authored=themed)
            if empty_uld_lot or legacy_uld_stack:
                pcs = 1 if empty_uld_lot else 2
            else:
                pcs = max(1, round(w / rng.uniform(60, 420)))
            if uld == "BULK":
                unit_id = "BULK"
            else:
                unit_id = _unit_id(uld, rng)
                while unit_id in unit_ids:
                    unit_id = _unit_id(uld, rng)
                unit_ids.add(unit_id)
            positions.append({"pos": pos, "uld": uld, "unit": unit_id, "awb": awb(rng), "contents": desc, "shc": list(shc),
                              "pieces": pcs, "weight_lbs": int(w), "dg": None})
            if electronics:
                positions[-1]["electronics_classification"] = electronics
            if dgkey:
                spec = DG[dgkey]
                qty = spec["qty"][0] if spec["qty"][0] == spec["qty"][1] else rng.randint(*spec["qty"])
                entry = {"un": spec["un"], "name": spec["name"], "cls": spec["cls"], "sub": spec.get("sub", ""), "imp": spec["imp"],
                         "pieces": 1 if spec["unit"] == "pc" else rng.randint(1, 12), "net": f"{qty} {spec['unit']}",
                         "pos": pos, "awb": positions[-1]["awb"], "cao": dgkey in ("rli0", "fw")}
                dgs.append(entry)
                positions[-1]["dg"] = spec["imp"]
                if spec["imp"] not in positions[-1]["shc"]:
                    positions[-1]["shc"].append(spec["imp"])

    # load control plans the main deck for balance before the aircraft arrives (types with weight-and-balance data)
    import wb
    load_control = None
    if (positions or unified) and wb.supported(code) and code in LIMITS and ac.get("max_payload_lbs"):
        main_slots = [p for p in main if p != "M12"] if code == "B738F" else main
        dow_est = LIMITS[code][0] - ac["max_payload_lbs"]
        burn = ac.get("fuel_burn_pph") or 5000
        # mission-based fuel estimate (not the OFP), so the preliminary load sheet and the release keep the same positions
        trip_est = burn * max(.3, ((m.get("target_block_min") or 60) - 25) / 60)
        tof_est = trip_est * 1.6
        load_control = {"dow": dow_est, "tof": tof_est, "trip": trip_est, "movable": main_slots}
        plan = wb.auto_assign(code, positions, dow_est, tof_est, trip_est, main_slots) if positions else None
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
    plan = booking.get("performance_plan") or {}
    fuel = plan.get("fuel") or {k: ofp.get(k) for k in ("block_fuel_lbs", "taxi_fuel_lbs", "trip_fuel_lbs", "reserve_fuel_lbs")}
    weights = {"payload_lbs": payload, "zfw_lbs": ofp.get("zfw_lbs"), "tow_lbs": ofp.get("tow_lbs"), "ldw_lbs": ofp.get("ldw_lbs"),
               "mtow_lbs": ac.get("mtow_lbs"), "max_payload_lbs": ac.get("max_payload_lbs")}
    d = {
        "version": 1, "ferry": ferry,
        "flight": booking["flight_number"], "mission_id": m["id"], "mission_title": m["title"], "category": m.get("category"),
        "priority": m.get("priority"), "briefing": m.get("briefing", ""), "cargo": m.get("cargo", ""), "scenario": m.get("scenario"), "theme": __import__("cargo_themes").theme_key(m), "aog_case": m.get("aog_case"),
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
    if m.get("cargo_density"):
        d["cargo_density"] = m["cargo_density"]
    if m.get("commodity_catalogue_version"):
        d["commodity_catalogue_version"] = m["commodity_catalogue_version"]
        d["commodity_profile"] = m.get("commodity_profile")
    shipments.add(d)
    import group  # freight for Pagani Remote Aviation on flights into its gateways (Anchorage, Athens, Port Moresby, Boise, Keflavík)
    return group.add_onward(d, booking)


@lru_cache(maxsize=2048)
def _warehouse_pool(cargo, category, profile, catalogued):
    pool = pool_for(cargo, category, {"commodity_profile": profile, "commodity_catalogue_version": catalogued})
    return tuple((contents, tuple(codes), dg, *other) for contents, codes, dg, *other in pool)


def warehouse_commodity_pool(mission):
    from cargo_themes import theme_key

    cargo, category = mission.get("cargo", ""), mission.get("category", "")
    if theme_key(mission):
        return pool_for(cargo, category, mission)
    return _warehouse_pool(cargo, category, mission.get("commodity_profile"), bool(mission.get("commodity_catalogue_version")))


def warehouse_tender(mission, code, aircraft, weight, seed, now):
    """Build a single warehouse consignment with the normal commodity and AWB inputs."""
    import cargo_themes
    import shipments

    rng = random.Random(seed)
    pool = warehouse_commodity_pool(mission)
    contents, codes, dg, *_ = pool[0] if rng.random() < .65 else rng.choice(pool)
    electronics, codes = electronics_classification.generated(contents, mission.get("cargo", ""), seed, codes, dg,
                                                               authored=cargo_themes.theme_key(mission) is not None)
    if dg or set(codes) - uld_load.LOOSE_CODES or contents in electronics_classification.SIZED_SEPARATELY:
        density = (mission.get("cargo_density") or {}).get("kg_m3") or shipments._goods(contents)[3]
        weight = min(weight, warehouse_dedicated_lbs(code, density))
    header = awb(rng)
    pieces = max(1, round(weight / rng.uniform(60, 420)))
    # Stored package units are unassigned. Dispatch chooses their aircraft positions.
    unit = dict(pos="W1", uld="BULK", unit="BULK", awb=header, contents=contents,
                shc=list(codes), pieces=pieces, weight_lbs=weight, dg=None)
    if electronics:
        unit["electronics_classification"] = electronics
    declarations = []
    if dg:
        spec = DG[dg]
        quantity = rng.randint(*spec["qty"])
        declarations.append(dict(un=spec["un"], name=spec["name"], cls=spec["cls"], sub=spec.get("sub", ""),
            imp=spec["imp"], pieces=1 if spec["unit"] == "pc" else rng.randint(1, 12),
            net=f"{quantity} {spec['unit']}", pos=unit["pos"], awb=header, cao=dg in ("rli0", "fw")))
        unit["dg"] = spec["imp"]
        if spec["imp"] not in unit["shc"]:
            unit["shc"].append(spec["imp"])
    std = dt.datetime.fromtimestamp(now + 45 * 60, dt.timezone.utc)
    paperwork = dict(mission, positions=[unit], dg=declarations, shipment_seed=seed, flight=mission["id"],
        date=std.strftime("%d %b %Y"), std=std.strftime("%H%MZ"), requested_at=now,
        block_min=mission.get("target_block_min"), deck=deck_layout(code, aircraft["max_payload_lbs"]),
        mission_title=mission.get("title"))
    return shipments.add(paperwork, warehouse=True)


@lru_cache(maxsize=128)
def warehouse_dedicated_lbs(code, density):
    """A dedicated source package must fit one calibrated ULD by net weight and cube."""
    layout = uld_load.snapshot(code)
    compartments = uld_load.compartment_limits(code, layout)
    return max((int(min(equipment["gross_lbs"]-equipment["tare_lbs"],
                        compartments[position["compartment"]]["gross_lbs"]-equipment["tare_lbs"],
                        (equipment["cube_m3"] * density * uld_load.KG_TO_LB / 1.2
                         if equipment["cube_m3"] is not None else math.inf)))
                for position in layout.values() for equipment in position["equipment"].values()), default=4000)


def buildup_balance_plan(d):
    """Get a balance assignment that respects the frozen loading envelopes."""
    lc = d.get("load_control")
    if not lc or not d.get("positions"):
        return
    import wb
    if d.get("retained_buildup"):
        return
    plan = wb.auto_assign(d["aircraft"], uld_load.balance_positions(d["positions"]),
                          lc["dow"], lc["tof"], lc["trip"], lc["movable"])
    if not plan or all(k == v for k, v in plan.items()) or len(set(plan.values())) != len(plan):
        return
    if d.get("uld_position_limits") and any(
            not uld_load.position_allows(d, p, plan.get(p["pos"], p["pos"])) for p in d["positions"]):
        return
    return plan


def _rebalance(d):
    """Balance transfer cargo using the same estimates for previews and releases."""
    plan = buildup_balance_plan(d)
    if not plan:
        return
    for p in d["positions"]:
        p["pos"] = plan.get(p["pos"], p["pos"])
        limits = (d.get("uld_position_limits") or {}).get(p["pos"], {}).get("equipment", {}).get(p["uld"])
        if limits and "allocations" in p:
            p.update(gross_limit_lbs=limits["gross_lbs"], volume_limit_m3=limits["cube_m3"])
    d["positions"].sort(key=lambda p: (not p["pos"].startswith("M"), p["pos"]))
    for key in ("dg", "onward"):
        for item in d.get(key) or []:
            if item.get("pos"):
                item["pos"] = plan.get(item["pos"], item["pos"])
    for sh in d.get("shipments") or []:
        if sh.get("units"):
            sh["units"] = [plan.get(x, x) for x in sh["units"]]
        for unit in sh.get("unit_details") or []:
            if not any(unit is p for p in d["positions"]):
                unit["pos"] = plan.get(unit["pos"], unit["pos"])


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
        d.pop("offloaded_cargo", None)
        return d
    gone = {p["pos"] for p in drop}
    keep = [p for p in positions if p["pos"] not in gone]
    d["positions"] = keep
    offloaded_dg = {(g.get("pos"), g.get("awb")): g for g in d.get("dg") or [] if g.get("pos") in gone}
    d["dg"] = [g for g in d.get("dg") or [] if g.get("pos") not in gone]
    if d.get("onward"):
        last = keep[-1]
        for it in d["onward"]:
            if it.get("pos") in gone:
                it["pos"], it["awb"] = last["pos"], last["awb"]
    removed = {p["pos"]: p for p in drop}
    ships, offloaded_cargo = [], []
    for sh in d.get("shipments") or []:
        lost = [removed[u] for u in sh.get("units") or [] if u in removed]
        if lost:
            weight = sum(int(x["weight_lbs"]) for x in lost)
            pieces = sum(int(x["pieces"]) for x in lost)
            units = [{**p, "dg_entry": offloaded_dg.get((p["pos"], p.get("awb")))} for p in lost]
            offloaded_cargo.append(dict(sh, unit_details=units, cargo_source_awb=sh.get("cargo_source_awb") or sh["awb"],
                                       units=[p["pos"] for p in units], weight_lbs=weight, pieces=pieces))
            sh["units"] = [u for u in sh["units"] if u not in removed]
            sh["weight_lbs"] = int(sh.get("weight_lbs") or 0) - weight
            sh["pieces"] = int(sh.get("pieces") or 0) - pieces
        if sh.get("units"):
            ships.append(sh)
    for i, sh in enumerate(ships):
        sh["no"] = i + 1
    d["shipments"] = ships
    d["offloaded_cargo"] = offloaded_cargo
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


class PackingError(ValueError):
    def __init__(self, message, awb, reason):
        super().__init__(message)
        self.awb = awb
        self.reason = reason


def position_profiles(d):
    """The ULD and usable weight limit at each aircraft position."""
    import wb
    deck = d["deck"]
    caps = wb.position_limits_lbs(d["aircraft"]) or {}
    main_cap, lower_cap = int(deck["cap"]), int(deck["lcap"])
    return [(pos, _unit_for_position(d["aircraft"], pos, deck["uld"]), min(main_cap, caps.get(pos, main_cap)))
            for pos in deck["main"]] + [
        (pos, deck["luld"], sim_cap(d["aircraft"], pos, min(lower_cap, caps.get(pos, lower_cap))))
        for pos in deck["lower"]]


def transfer_slots(d):
    """Usable free positions before the main-deck aggregate limit is applied."""
    occupied = {p["pos"] for p in d.get("positions") or []}
    return [slot for slot in position_profiles(d) if slot[0] not in occupied]


def uses_buildup(booking):
    mission = booking.get("mission") or {}
    aircraft = booking.get("aircraft")
    rotation = mission.get("soc_rotation") or {}
    return (mission.get("unified_persistent_cargo") is True and not mission.get("contract")
            and not rotation.get("technical_origin") and aircraft in uld_load.REFERENCE["aircraft"]
            and uld_load.mode.get() != "baseline")


def copy_empty_transfer_sheet(template):
    """Copy the working fields of an empty sheet for an unsaved packing trial."""
    if template["positions"] or template["shipments"] or template["dg"] or template.get("onward"):
        return deepcopy(template)
    result = dict(template, positions=[], shipments=[], dg=[], weights=dict(template["weights"]))
    if template.get("load_control"):
        result["load_control"] = dict(template["load_control"])
    return result


def calibrated_transfer_deck(dispatch):
    positions = uld_load.profile(dispatch["aircraft"])
    main = [name for name in positions if name.startswith("M")]
    lower = [name for name in positions if not name.startswith("M")]
    dispatch["deck"] = dict(dispatch["deck"], main=main, lower=lower, main_count=len(main))
    if dispatch.get("load_control"):
        dispatch["load_control"] = dict(dispatch["load_control"], movable=[pos for pos in main if pos != "M12"])


def transfer_trial(template, booking, selected, packing_state, allocation, net_weight):
    """Fit detached warehouse freight without building pilot-facing paperwork."""
    if allocation.trial_sheet is None:
        allocation.trial_sheet = copy_empty_transfer_sheet(template)
        calibrated_transfer_deck(allocation.trial_sheet)
    buildup = uld_load.choose_buildup(allocation.trial_sheet, booking, selected, _unit_id, packing_state, allocation)
    if uld_load.matches_allocation(buildup, selected, net_weight):
        return cargo_manifest.pounds(buildup.payload)
    return None


def attach_transfers(d, shipments, booking, *, packing_state=None, allocation=None):
    """Put previously manifested warehouse shipments into free positions on this flight."""
    if not shipments:
        return d
    source_problem = allocation.problem if allocation is not None else cargo_manifest.problem
    for item in shipments:
        if problem := source_problem(item):
            raise ValueError(problem)
    rotation = (booking.get("mission") or {}).get("soc_rotation") or {}
    technical = rotation.get("stop") == "technical"
    retained = uld_load.restore_buildup(d, shipments) if rotation.get("technical_origin") else False
    buildup = None
    if (not retained and not d["positions"] and uses_buildup(booking)
            and any(uld_load.buildup_evidence(item) for item in shipments)):
        if uld_load.mode.get() in ("calibrated", "combined"):
            calibrated_transfer_deck(d)
        buildup = uld_load.build_up(d, booking, shipments, _unit_id, packing_state, allocation)
    if (buildup or retained) and technical:
        d["technical_stop"] = True
    deck = d["deck"]
    slots = [] if buildup or retained else transfer_slots(d)
    budget = main_deck_budget(d["aircraft"])
    main_left = None if budget is None else budget - sum(cargo_manifest.weight(p["weight_lbs"])
        for p in d["positions"] if p["pos"] in deck["main"])

    def fits(slot, w):
        return slot[2] >= w and (main_left is None or slot[0] not in deck["main"] or main_left >= w)

    unit_ids = {p["unit"] for p in d["positions"] if p.get("unit") and p["unit"] != "BULK"}
    for item in shipments:
        source_data = item["data"]
        # Manifest units are rebuilt below. Warehouse-only admission evidence
        # is retained on the source AWB and has no role in the flight manifest.
        shipment = deepcopy({key: value for key, value in source_data.items()
                             if key not in ("unit_details", "stock_fit_reference")})
        shipment["shipment_id"] = item["id"]
        shipment["transfer"] = True
        shipment["cargo_source_awb"] = item.get("source_awb") or shipment.get("cargo_source_awb") or item["awb"]
        shipment["awb"] = item["awb"]
        shipment.setdefault("destination", {"icao": item["destination"]})
        if retained:
            loaded_units = list(uld_load.awb_units(d["positions"], item["awb"]))
        elif buildup:
            loaded_units = buildup[item["awb"]]
        else:
            loaded_units = []
            for source in source_data["unit_details"]:
                remaining_weight = cargo_manifest.weight(source["weight_lbs"])
                remaining_pieces = source["pieces"]
                dg_entry = source.get("dg_entry")
                package = {source.get("packaging_state"), shipment.get("packaging_state")}
                sealed = bool(package & uld_load.SEALED_PACKAGING)
                if sealed and (not source.get("unit") or not source.get("uld") or source["unit"] in unit_ids):
                    raise PackingError(f"AWB {item['awb']} has missing or duplicate sealed ULD evidence.",
                                       item["awb"], "sealed_uld")
                while remaining_weight:
                    # Keep the current fore/aft assignment when the remaining unit fits.
                    compatible = next((i for i, slot in enumerate(slots) if fits(slot, remaining_weight)
                                       and (not sealed or slot[1] == source["uld"])), None)
                    if compatible is not None:
                        chunk = remaining_weight
                        unit_pieces = remaining_pieces
                    else:
                        capacities = [max(0, min(slot[2], main_left)) if main_left is not None
                                      and slot[0] in deck["main"] else slot[2] for slot in slots]
                        chunk = Decimal(max(capacities, default=0))
                        if not chunk:
                            if slots:
                                raise PackingError(f"AWB {item['awb']} cannot fit within the main deck weight limit.",
                                                   item["awb"], "main_deck")
                            raise PackingError(f"The {d['aircraft_name']} has no free ULD position for AWB {item['awb']}.",
                                               item["awb"], "positions")
                        if (remaining_pieces <= 1 or source.get("indivisible") or package & uld_load.LOCKED_PACKAGING
                                or dg_entry or source.get("dg") or source.get("verified_piece_dimensions_cm")):
                            raise PackingError(
                                f"AWB {item['awb']} has a unit too heavy for this aircraft's free ULD positions "
                                f"({remaining_weight:,} lb for a unit that cannot be split; {chunk:,} lb available).",
                                item["awb"], "position_weight")
                        compatible = capacities.index(chunk)
                        unit_pieces = max(1, min(remaining_pieces - 1, round(remaining_pieces * chunk / remaining_weight)))
                    pos, uld, _ = slots.pop(compatible)
                    if main_left is not None and pos in deck["main"]:
                        main_left -= chunk
                    remaining_pieces -= unit_pieces
                    remaining_weight -= chunk
                    unit_rng = random.Random("{}|{}|{}".format(booking.get("manifest_seed"), item["awb"], pos))
                    unit_id = source["unit"] if sealed else "BULK" if uld == "BULK" else _unit_id(uld, unit_rng)
                    while unit_id != "BULK" and unit_id in unit_ids:
                        unit_id = _unit_id(uld, unit_rng)
                    unit_ids.add(unit_id)
                    position = {
                        "pos": pos, "uld": uld, "unit": unit_id, "awb": item["awb"],
                        "contents": source.get("contents") or shipment.get("contents") or "Transfer cargo",
                        "shc": list(source.get("shc") or shipment.get("shc") or ["GEN"]),
                        "pieces": unit_pieces, "weight_lbs": cargo_manifest.pounds(chunk), "dg": source.get("dg"),
                    }
                    d["positions"].append(position)
                    if source.get("indivisible"):
                        position["indivisible"] = True
                    if sealed:
                        position["protected_equipment"] = True
                    if dg_entry:
                        entry = dict(dg_entry)
                        entry.update({"pos": pos, "awb": item["awb"]})
                        d["dg"].append(entry)
                        dg_entry = None
                    loaded_units.append(position)
        shipment.setdefault("shc", sorted({code for unit in loaded_units for code in unit["shc"]}))
        shipment["units"] = [p["pos"] for p in loaded_units]
        shipment["unit_details"] = loaded_units
        shipment["pieces"] = sum(p["pieces"] for p in loaded_units)
        shipment["weight_lbs"] = cargo_manifest.total(p["weight_lbs"] for p in loaded_units)
        if problem := cargo_manifest.problem(dict(item, data=shipment)):
            raise ValueError(problem.replace("stored", "packed"))
        shipment["no"] = len(d["shipments"]) + 1
        awb_doc = shipment.get("awb_doc") or {}
        handlers = d.get("handlers") or {}
        if awb_doc.get("vol_m3") is not None:   # a full waybill from an earlier leg: this flight's stations handle it now
            awb_doc["origin_handler"] = (handlers.get("origin") or awb_doc.get("origin_handler") or "").upper()
            awb_doc["dest_handler"] = (handlers.get("destination") or awb_doc.get("dest_handler") or "").upper()
            shipment["awb_doc"] = awb_doc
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
                {"code": "ARR", "what": "ARRIVED · RETAINED ABOARD" if technical else "ARRIVED",
                 "at": stamp(sta), "where": d["destination"]["icao"]},
            ])
            if not technical:
                track.append({"code": "RCF", "what": "RECEIVED FROM FLIGHT", "at": stamp(sta + dt.timedelta(minutes=35)),
                              "where": d["destination"]["icao"]})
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

    if packing_state is not None and not buildup:
        # A new AWB cannot change the deterministic assignments of the fixed
        # prefix. Record capacity before the weight-and-balance reassignment.
        caps_left = [min(slot[2], max(0, main_left)) if main_left is not None
                     and slot[0] in deck["main"] else slot[2] for slot in slots]
        packing_state.update(positions=len(slots), max_unit_lbs=max(caps_left, default=0),
                             physically_available_lbs=sum(caps_left))

    positions = d["positions"]
    d["weights"]["payload_lbs"] = cargo_manifest.total(uld_load.loaded_weight(p) for p in positions)
    d["totals"] = {
        "units": len(positions),
        "pieces": sum(p["pieces"] for p in positions),
        "weight_lbs": cargo_manifest.total(p["weight_lbs"] for p in positions),
        "main_lbs": cargo_manifest.total(p["weight_lbs"] for p in positions if p["pos"].startswith("M")),
        "lower_lbs": cargo_manifest.total(p["weight_lbs"] for p in positions if not p["pos"].startswith("M")),
    }
    if buildup or retained:
        d["totals"].update(loaded_payload_lbs=d["weights"]["payload_lbs"],
                           uld_tare_lbs=cargo_manifest.total(p.get("tare_lbs", 0) for p in positions),
                           loaded_main_lbs=cargo_manifest.total(uld_load.loaded_weight(p) for p in positions if p["pos"].startswith("M")),
                           loaded_lower_lbs=cargo_manifest.total(uld_load.loaded_weight(p) for p in positions if not p["pos"].startswith("M")))
    used = sorted({code for p in positions for code in p.get("shc") or []})
    d["shc"] = [{"code": code, "name": SHC_NAMES.get(code, code)} for code in used]
    _rebalance(d)
    return d


# ---------------------------------------------------------------- the paperwork around the release (authentic figures)
# published structural limits (lb): max zero fuel weight and max landing weight; MTOW comes from the fleet data
LIMITS = {"B732F": (95000, 105000), "B733F": (109600, 116600), "B738F": (131375, 146300), "B722F": (147000, 161000),
          "A306F": (286600, 308600), "MD11F": (451300, 481500), "B752F": (200000, 210000), "B763F": (309000, 326000),
          "B77F": (547000, 575000), "A332F": (385800, 412300), "B742F": (590000, 660000), "B744F": (610000, 666000), "B748F": (721000, 757000)}
# ICAO emergency response drill codes and packing groups for the dangerous goods PAC carries
ERG = {"UN3480": ("12FZ", "—"), "UN1066": ("2L", "—"), "UN1760": ("8L", "II"), "UN1845": ("9A", "—"), "UN3481": ("12FZ", "—"), "UN3530": ("9L", "—"), "UN1072": ("2X", "—"), "UN2794": ("8L", "III"),
       "UN1263": ("3L", "II"), "ID8000": ("9L", "—")}
DISPATCHERS = ["R. MORALES", "K. OYELARAN", "T. BRANDT", "M. CASTELLANO", "J. WHITFIELD", "S. NAKAMURA", "A. DELACROIX", "P. SINGH"]


def loadsheet_checks(ls, lim):
    checks = [
        {"name": "Zero fuel weight", "value": ls["zfw"], "limit": lim["mzfw"], "code": "MZFW"},
        {"name": "Take-off weight", "value": ls["tow"], "limit": lim["mtow"], "code": "MTOW"},
        {"name": "Landing weight", "value": ls["law"], "limit": lim["mlw"], "code": "MLW"},
        {"name": "Payload", "value": ls["payload"], "limit": lim["max_payload"], "code": "MAX PL"},
    ]
    for c in checks:
        c["margin"] = c["limit"] - c["value"]
        c["ok"] = c["margin"] >= 0
    return checks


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
    payload = w.get("payload_lbs") or 0
    zfw = w.get("zfw_lbs") or (dow + payload)
    dow = zfw - payload if w.get("zfw_lbs") else dow  # the OFP's dry operating weight when there is one
    burn = ac.get("fuel_burn_pph") or 5000
    block_min = d.get("block_min") or 60
    trip = int(f.get("trip_fuel_lbs") or round(burn * max(.3, (block_min - 25) / 60) * 1.05, -1))
    taxi = int(f.get("taxi_fuel_lbs") or round(burn * .08, -1))
    reserve = int(f.get("reserve_fuel_lbs") or round(burn * .75, -1))
    contingency = round(trip * .05, -1)
    block = int(f.get("block_fuel_lbs") or (trip + taxi + reserve + contingency + round(burn * .5, -1)))
    tof = block - taxi
    tow = w.get("tow_lbs") or (zfw + tof)
    law = w.get("ldw_lbs") or (tow - trip)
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
    moment = sum(uld_load.loaded_weight(p) * pos_ix.get(p["pos"], .55) for p in d.get("positions", []))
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
    bal = wb.balance(d["aircraft"], uld_load.balance_positions(d.get("positions") or []), dow, tof, trip) if wb.supported(d["aircraft"]) else None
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
        "loading_brief": uld_load.loading_brief(d, (booking or {}).get("cargo_room_lbs")),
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
