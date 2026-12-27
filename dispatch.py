"""Dispatch release, cargo manifest and NOTOC for Pagani Air Cargo flights.

The manifest is generated once when a flight is booked (seeded from the flight
number and booking time) so the paperwork never changes between prints.
"""
from __future__ import annotations

from copy import deepcopy
from decimal import Decimal
import datetime as dt
import math
import random
import re

import cargo_manifest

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
    "rryb": {"un": "UN2916", "name": "Radioactive material, Type B(U) package", "cls": "7", "imp": "RRY", "unit": "TI", "qty": (1, 5)},
    "fw": {"un": "UN0336", "name": "Fireworks", "cls": "1.4G", "imp": "RXG", "unit": "kg", "qty": (50, 400)},
    "id8000": {"un": "ID8000", "name": "Consumer commodity", "cls": "9", "imp": "RMD", "unit": "kg", "qty": (5, 40)},
}

# The keyword catalog for missions without a written theme (scheduled routes, seasonal scenarios, relief drafts).
# Each item is picked by its own keywords, whole words only ("tent" is not in "content"; a trailing * matches the start of
# a word: "pharma*" finds "pharmaceuticals"). "not": skip it when any of these appear. "needs": only with one of these.
# "with": items that come along with it (a race car's pit equipment). Parts of the description that no item covers go on
# the manifest in the mission's own words, so "shelter kits and solar lanterns" carries both, and nothing else.
CATALOG = [
    # medical
    {"keys": ["vaccine*", "pharma*", "insulin", "biologic*", "clinical trial*", "cold-chain medicine*", "medicines"],
     "item": ("Pharmaceuticals, +2/+8 °C active containers", ["PIL", "COL"], "ice")},
    {"keys": ["plasma", "blood product*", "blood"], "item": ("Human plasma and blood products, frozen", ["PIL"], "ice")},
    {"keys": ["medical supplies", "medical stock", "medical consumables", "medicine", "clinic", "hospital supplies"],
     "item": ("Medical consumables", ["GEN"], None)},
    {"keys": ["field hospital*"], "item": ("Field hospital modules", ["BIG"], None)},
    {"keys": ["surgical"], "item": ("Surgical instruments", ["GEN"], None)},
    {"keys": ["oxygen"], "not": ["concentrator*"], "item": ("Oxygen cylinders", ["GEN"], "oxy", 2)},
    {"keys": ["oxygen concentrator*"], "item": ("Oxygen concentrators", ["GEN"], None)},
    {"keys": ["isotope*"], "item": ("Medical isotopes in shielded containers", ["RRY"], "rry", 99)},
    {"keys": ["laboratory", "field lab*", "mobile lab*"], "item": ("Containerized field laboratory", ["BIG"], None, 1)},
    {"keys": ["reagent*", "test kit*", "testing equipment"], "item": ("Test kits and reagents", ["PIL", "COL"], "ice")},
    {"keys": ["rehydration"], "item": ("Oral rehydration salts", ["GEN"], None)},
    {"keys": ["protective equipment", "protective gear", "respirator*"], "item": ("Protective equipment", ["GEN"], None)},
    # relief
    {"keys": ["tarpaulin*", "tarps", "shelter kit*", "emergency shelter", "shelter", "relief stock", "relief supplies", "relief"],
     "not": ["firefighting"], "item": ("Relief supplies: tarpaulins and shelter kits", ["GEN"], None)},
    {"keys": ["tent*"], "item": ("Family tents", ["GEN"], None)},
    {"keys": ["blanket*"], "item": ("Blankets and sleeping mats", ["GEN"], None)},
    {"keys": ["water purification", "water treatment", "purification unit*"], "item": ("Water purification units", ["HEA"], None)},
    {"keys": ["food ration*", "emergency food", "rations", "rice", "fortified food", "therapeutic food", "food kit*", "food aid"],
     "item": ("Emergency food rations", ["EAT"], None)},
    {"keys": ["generator*"], "item": ("Portable generators, fuel drained", ["GEN"], None)},
    {"keys": ["satellite phone*", "radios"], "item": ("Satellite phones and radios", ["RLI"], "rli")},
    {"keys": ["hygiene kit*", "jerrycan*"], "item": ("Hygiene kits and jerrycans", ["GEN"], None)},
    {"keys": ["search and rescue", "search-and-rescue", "rescue equipment", "rescue kit"], "item": ("Search and rescue equipment", ["HEA"], None)},
    {"keys": ["fire retardant*"], "item": ("Fire retardant concentrate", ["HEA"], None)},
    {"keys": ["firefighting", "fire pump*", "hoses", "pump*"], "needs": ["fire*"], "item": ("Firefighting pumps and hoses", ["GEN"], None)},
    {"keys": ["pump*"], "not": ["fire*"], "item": ("Pumps", ["GEN"], None)},
    {"keys": ["boats"], "item": ("Rescue boats", ["BIG"], None)},
    {"keys": ["water"], "not": ["purification", "treatment", "tanks", "seafood"], "item": ("Bottled drinking water", ["EAT"], None)},
    # aviation and marine
    {"keys": ["spare engine*", "replacement engine*", "aircraft engine*"], "not": ["race", "motorsport", "stock car*", "motorcycle*", "ship*", "marine"],
     "item": ("Spare engine on transport stand", ["AOG", "HEA"], "eng", 1), "with": ["Engine change tooling"]},
    {"keys": ["aircraft spare*", "aircraft part*", "aog", "landing gear", "avionics", "actuator*"], "item": ("Aircraft spares", ["AOG"], None)},
    {"keys": ["engine change"], "item": ("Engine change tooling", ["AOG"], None)},
    {"keys": ["turbocharger*", "marine engine*", "propeller", "ship's"], "item": ("Marine engine spares", ["HEA"], None)},
    # electronics and semiconductors
    {"keys": ["consumer electronics", "smartphone*", "electronics", "power bank*", "game console*"], "item": ("Consumer electronics", ["ELI", "VAL"], "rli")},
    {"keys": ["wafer*", "semiconductors", "chips", "microchip*"], "not": ["fab tool*", "wafer-fab", "tooling", "equipment"], "item": ("Semiconductor wafers", ["VAL", "CRT"], None)},
    {"keys": ["wafer-fab", "fab tool*", "semiconductor production", "semiconductor equipment", "lithography", "chip-fab"],
     "item": ("Semiconductor production equipment", ["VAL", "BIG", "CRT"], None)},
    {"keys": ["electronic components", "electronics components"], "item": ("Electronic components", ["GEN"], None)},
    {"keys": ["aerospace*"], "item": ("Aerospace components", ["GEN"], None)},
    {"keys": ["server*", "storage array*", "gpu*", "data-center", "data center"], "item": ("Servers and storage arrays", ["ELI", "VAL"], None)},
    # parcels and mail
    {"keys": ["express parcel*", "express freight", "overnight express", "express", "courier parcel*", "documents", "parcel*"],
     "not": ["e-commerce"], "item": ("Express parcels", ["COU"], None)},
    {"keys": ["e-commerce", "online order*", "cross-border"], "item": ("E-commerce parcels", ["ECC"], "id8000")},
    {"keys": ["mail"], "item": ("Mail bags", ["MAL"], None)},
    # perishables
    {"keys": ["flower*", "rose*", "carnation*", "tulip*", "bulbs"], "item": ("Fresh-cut flowers", ["PEF", "PER", "COL"], None)},
    {"keys": ["seafood", "salmon", "fish", "tuna", "shrimp", "perch", "crayfish", "prawn*"], "item": ("Fresh seafood on ice", ["PES", "PER", "COL"], "ice")},
    {"keys": ["lobster*"], "item": ("Live lobsters in chilled boxes", ["PES", "PER", "COL"], None)},
    {"keys": ["crab*"], "item": ("Live crab in chilled tanks", ["PES", "PER", "COL"], None)},
    {"keys": ["fruit*", "cherries", "asparagus", "blueberr*", "berries", "avocado*", "kiwifruit", "produce", "citrus", "grapes",
              "vegetable*", "mango*", "durian*", "mangosteen*", "perishables", "bananas", "pineapple*"], "not": ["dried"], "item": ("Fresh produce", ["PER", "EAT", "COL"], None)},
    {"keys": ["meat", "beef", "lamb", "dairy", "chilled meat"], "not": ["heifer*", "cattle", "cow*", "livestock"], "item": ("Chilled meat and dairy", ["PER", "EAT", "COL"], "ice")},
    {"keys": ["wine*", "champagne"], "not": ["beaujolais"], "item": ("Wine in insulated pallet covers", ["EAT", "CRT"], None)},
    {"keys": ["beaujolais"], "item": ("Beaujolais Nouveau wine, palletized", ["EAT"], None)},
    {"keys": ["food", "groceries"], "not": ["ration*", "emergency", "fortified", "therapeutic", "seafood", "aid"], "item": ("Foodstuffs", ["EAT"], None)},
    # industry and energy
    {"keys": ["machinery", "industrial equipment", "construction equipment"], "item": ("Industrial machinery", ["HEA"], None)},
    {"keys": ["crusher*", "drilling tool*", "mine", "mining"], "not": ["truck tire*", "mining-truck"], "item": ("Mining machinery spares", ["HEA"], None)},
    {"keys": ["oil and gas", "oilfield", "oil-field", "wellhead*", "drilling", "offshore platform"], "not": ["chemical*", "mine", "mining", "copper"],
     "item": ("Oil and gas equipment", ["HEA"], None)},
    {"keys": ["spare parts", "spares"], "not": ["aircraft", "race", "team", "motorsport"], "item": ("Spare parts", ["GEN"], None)},
    {"keys": ["transformer*"], "item": ("Power transformer on a transport frame", ["HEA", "BIG"], None, 1)},
    {"keys": ["turbine component*", "turbine section*", "industrial turbine*"], "item": ("Turbine components", ["HEA", "BIG"], None)},
    {"keys": ["wind turbine*", "gearbox*"], "item": ("Wind turbine gearbox", ["HEA", "BIG"], None, 1), "with": ["Blade hub assembly", "Turbine spares"]},
    {"keys": ["blade hub*"], "item": ("Blade hub assembly", ["HEA", "BIG"], None, 1)},
    {"keys": ["turbine spares"], "item": ("Turbine spares", ["GEN"], None)},
    {"keys": ["solar panel*", "solar lantern*"], "item": ("Solar equipment", ["GEN"], None)},
    {"keys": ["building material*"], "item": ("Building materials", ["GEN"], None)},
    # vehicles
    {"keys": ["automotive", "auto parts", "car parts", "wiring harness*", "engine control unit*"], "item": ("Automotive components", ["GEN"], "acid")},
    {"keys": ["show car*", "motor show", "concept car*"], "item": ("Show cars in climate-controlled crates", ["VAL", "BIG"], None, 3)},
    # fashion and retail
    {"keys": ["garment*", "fashion", "apparel", "collection*", "hanging rail*"], "not": ["apparel inputs"], "item": ("Garments on hangers", ["GEN"], None)},
    {"keys": ["luxury", "designer", "accessories"], "item": ("Luxury goods", ["VAL"], None)},
    {"keys": ["retail", "consumer goods"], "item": ("Retail stock", ["GEN"], None)},
    {"keys": ["textile input*", "apparel input*"], "item": ("Apparel inputs: cut panels, trims and packaging", ["GEN"], None)},
    {"keys": ["textile*", "fabric*"], "not": ["textile input*"], "item": ("Textiles and fabric", ["GEN"], None)},
    # live animals: the mission's own words go on the manifest (racehorses, chicks, bees, tortoises...), never generic freight
    {"keys": ["racehorse*", "horse*", "thoroughbred*", "equine"], "item": ("{cargo}", ["AVI"], None), "with": ["Tack, feed and grooms' equipment"]},
    {"keys": ["tack"], "item": ("Tack, feed and grooms' equipment", ["GEN"], None, 1)},
    {"keys": ["livestock", "cattle", "heifer*", "rhino*", "zoo", "sheep", "goat*", "chick*", "honeybee*", "bee", "tortoise*", "bird*",
              "wildlife", "animal*", "dogs"], "not": ["horse*", "racehorse*"], "item": ("{cargo}", ["AVI"], None)},
    # special and valuable
    {"keys": ["artwork*", "museum", "painting*", "sculpture*"], "item": ("Artworks in climate-controlled crates, escorted", ["VAL"], None)},
    {"keys": ["communications satellite", "a satellite", "satellite in"], "item": ("Satellite in a clean-room container", ["BIG", "HEA", "VAL"], None, 1),
     "with": ["Satellite ground support equipment"]},
    {"keys": ["ground support equipment"], "item": ("Satellite ground support equipment", ["GEN"], None)},
    {"keys": ["paints", "resin*", "flammable liquid*"], "item": ("Paints and resins", ["RFL"], "paint", 99)},
    {"keys": ["diamond*", "jewelry", "jewellery", "precious metal*"], "not": ["mine", "mining"], "item": ("{cargo}, escorted", ["VAL"], None)},
    {"keys": ["bullion", "banknote*", "gold"], "item": ("Valuable cargo, escorted", ["VAL"], None)},
    {"keys": ["lithium*", "battery pack*", "un3480"], "item": ("Lithium ion batteries", ["RLI"], "rli0", 99)},
    {"keys": ["corrosive*", "chemicals"], "item": ("Oil-field chemicals", ["RCM"], "corr", 99)},
    {"keys": ["industrial gas*", "gas cylinder*", "cylinders"], "not": ["oxygen"], "item": ("Industrial gas cylinders", ["RNG"], "gas", 99)},
    {"keys": ["helicopter*"], "item": ("Helicopter on skid frame, blades removed", ["BIG", "HEA"], None, 1), "with": ["Rotor blades and spares"]},
    {"keys": ["rotor blade*"], "item": ("Rotor blades and spares", ["BIG"], None)},
    {"keys": ["tyre*", "tire*"], "not": ["race", "motorsport"], "item": ("Mining-truck tires", ["BIG", "HEA"], None)},
    # touring, sport and motorsport
    {"keys": ["stage", "staging", "lighting", "touring production", "concert", "backline", "sound rig", "video screen*"], "not": ["motorsport"],
     "item": ("{cargo}", ["GEN"], None)},
    {"keys": ["formula 1", "formula team", "grand prix", "race team*", "race car*", "motorsport", "paddock", "pit crew", "stock car*",
              "pit equipment", "racing freight"], "not": ["motorcycle*"],
     "item": ("Race cars in fitted transport cradles", ["BIG", "VAL"], None, 2),
     "with": ["Pit wall, garage and paddock equipment", "Tyres, drained fuel cells and spares", "Team hospitality and freight"]},
    {"keys": ["motorcycle*"], "needs": ["race", "racing", "grand prix", "team*", "paddock"], "item": ("Race motorcycles in transport crates", ["VAL"], None),
     "with": ["Pit wall, garage and paddock equipment", "Team hospitality and freight"]},
    {"keys": ["garage equipment", "pit wall"], "item": ("Pit wall, garage and paddock equipment", ["GEN"], None)},
    {"keys": ["drained fuel cells"], "item": ("Tyres, drained fuel cells and spares", ["GEN"], None, 2)},
    {"keys": ["hospitality"], "item": ("Team hospitality and freight", ["GEN"], None)},
    {"keys": ["spare engine*", "race engine*"], "needs": ["race", "motorsport", "stock car*", "motorcycle*", "grand prix"],
     "item": ("Race engines in transport crates", ["VAL"], None)},
]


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


def keyword_hit(key, text):
    """A keyword matches whole words only (plurals allowed): "tent" is not in "content", "hospital" not in "hospitality".
    A trailing * matches the start of a word ("pharma*" finds "pharmaceuticals")."""
    if key.endswith("*"):
        return re.search(r"(?<![a-z])" + re.escape(key[:-1]), text) is not None
    return re.search(r"(?<![a-z])" + re.escape(key) + r"(s|es)?(?![a-z])", text) is not None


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
    elif transfer and booking.get("cargo_room_lbs"):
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
    fuel = {k: ofp.get(k) for k in ("block_fuel_lbs", "taxi_fuel_lbs", "trip_fuel_lbs", "reserve_fuel_lbs")}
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


def transfer_slots(d):
    """Usable free positions before the main-deck aggregate limit is applied."""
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
    return slots


def attach_transfers(d, shipments, booking, *, packing_state=None):
    """Put previously manifested warehouse shipments into free positions on this flight."""
    if not shipments:
        return d
    for item in shipments:
        if problem := cargo_manifest.problem(item):
            raise ValueError(problem)
    deck = d["deck"]
    slots = transfer_slots(d)
    budget = main_deck_budget(d["aircraft"])
    main_left = None if budget is None else budget - sum(cargo_manifest.weight(p["weight_lbs"])
        for p in d["positions"] if p["pos"] in deck["main"])

    def fits(slot, w):
        return slot[2] >= w and (main_left is None or slot[0] not in deck["main"] or main_left >= w)

    unit_ids = {p["unit"] for p in d["positions"] if p.get("unit") and p["unit"] != "BULK"}
    for item in shipments:
        shipment = deepcopy(item["data"])
        shipment["shipment_id"] = item["id"]
        shipment["transfer"] = True
        shipment["cargo_source_awb"] = item.get("source_awb") or shipment.get("cargo_source_awb") or item["awb"]
        shipment["awb"] = item["awb"]
        shipment.setdefault("destination", {"icao": item["destination"]})
        loaded_units = []
        for source in shipment["unit_details"]:
            remaining_weight = cargo_manifest.weight(source["weight_lbs"])
            remaining_pieces = source["pieces"]
            dg_entry = source.get("dg_entry")
            while remaining_weight:
                # Keep the current fore/aft assignment when the remaining unit fits.
                compatible = next((i for i, slot in enumerate(slots) if fits(slot, remaining_weight)), None)
                if compatible is not None:
                    chunk = remaining_weight
                    unit_pieces = remaining_pieces
                else:
                    capacities = [max(0, min(slot[2], main_left)) if main_left is not None
                                  and slot[0] in deck["main"] else slot[2] for slot in slots]
                    chunk = Decimal(max(capacities, default=0))
                    if not chunk:
                        raise ValueError(f"The {d['aircraft_name']} has no free ULD position for AWB {item['awb']}.")
                    if remaining_pieces <= 1 or source.get("indivisible"):
                        raise ValueError(f"AWB {item['awb']} has a unit too heavy for this aircraft's free ULD positions.")
                    compatible = capacities.index(chunk)
                    unit_pieces = max(1, min(remaining_pieces - 1, round(remaining_pieces * chunk / remaining_weight)))
                pos, uld, _ = slots.pop(compatible)
                if main_left is not None and pos in deck["main"]:
                    main_left -= chunk
                remaining_pieces -= unit_pieces
                remaining_weight -= chunk
                unit_rng = random.Random("{}|{}|{}".format(booking.get("manifest_seed"), item["awb"], pos))
                unit_id = "BULK" if uld == "BULK" else _unit_id(uld, unit_rng)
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

    if packing_state is not None:
        # A new AWB cannot change the deterministic assignments of the fixed
        # prefix. Record capacity before the weight-and-balance reassignment.
        caps_left = [min(slot[2], max(0, main_left)) if main_left is not None
                     and slot[0] in deck["main"] else slot[2] for slot in slots]
        packing_state.update(positions=len(slots), max_unit_lbs=max(caps_left, default=0),
                             physically_available_lbs=sum(caps_left))

    positions = d["positions"]
    d["weights"]["payload_lbs"] = cargo_manifest.total(p["weight_lbs"] for p in positions)
    d["totals"] = {
        "units": len(positions),
        "pieces": sum(p["pieces"] for p in positions),
        "weight_lbs": d["weights"]["payload_lbs"],
        "main_lbs": cargo_manifest.total(p["weight_lbs"] for p in positions if p["pos"].startswith("M")),
        "lower_lbs": cargo_manifest.total(p["weight_lbs"] for p in positions if not p["pos"].startswith("M")),
    }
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
