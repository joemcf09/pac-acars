"""Who is shipping what, to whom, and how it moves through the airport.

The cargo manifest says what sits in each position. This module groups those units into
shipments (one air waybill each), with a real shipper near the departure airport and a real
consignee near the arrival airport that fit the cargo (companies.py), a short note on why it
is flying, and how to handle it. It also builds the ground handling timeline around the
flight: acceptance, build-up, weighing, loading, doors closed, and offload, customs and
delivery at the other end.

The shipments themselves are invented for flight simulation: the paperwork says so, and
nothing here claims a real business relationship with PAC.

Everything is seeded from the release number, so reprints of the same release match.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal
import json
import random
import re
from pathlib import Path
from functools import lru_cache

import cargo_manifest
import commodity_catalog
import companies

DATA = Path(__file__).resolve().parent / "data"
_AIRPORTS = None

ME = {"AE", "QA", "SA", "BH", "KW", "OM", "IL", "JO", "TR", "IQ", "IR", "LB", "YE"}
PAC_HUBS = {"KCVG", "LIMC", "KMIA", "OMDW", "VHHH", "PANC"}


def airports():
    global _AIRPORTS
    if _AIRPORTS is None:
        try:
            raw = json.loads((DATA / "airports.json").read_text(encoding="utf-8"))
            f = raw["fields"]
            _AIRPORTS = {r[0]: dict(zip(f, r)) for r in raw["rows"]}
        except Exception:
            _AIRPORTS = {}
    return _AIRPORTS


def region(icao, *, default="NA"):
    a = airports().get(icao) or {}
    c, cont = a.get("country", ""), a.get("continent", "")
    if c in ME:
        return "ME"
    return cont or default


CITY = {"KCVG": "Cincinnati", "LIMC": "Milan", "OMDW": "Dubai", "EBLG": "Liège", "EGSS": "London", "LFPG": "Paris", "RJAA": "Tokyo",
        "EDDP": "Leipzig", "RCTP": "Taipei", "ZSPD": "Shanghai", "ZGGG": "Guangzhou", "YSSY": "Sydney", "SAEZ": "Buenos Aires",
        "EBBR": "Brussels", "ENGM": "Oslo", "EDDF": "Frankfurt", "KONT": "Ontario, California", "EGLL": "London", "LIRF": "Rome",
        "SKBO": "Bogotá", "KPAE": "Everett", "KBFI": "Seattle", "TNCM": "St. Maarten", "NTGJ": "the Gambier Islands", "EINN": "Shannon",
        "ZULS": "Lhasa"}


def place(icao):
    a = airports().get(icao) or {}
    city = CITY.get(icao) or a.get("city") or a.get("name") or icao
    city = city.split(" (")[0].split("(")[0].split(" / ")[0].strip()
    return city, a.get("country", "")


# ------------------------------------------------------------------ companies
# Each list is (name, regions it fits). "*" fits anywhere.
KEYS = commodity_catalog.LEGACY["KEYS"]

# the mission board's scenarios (missiongen) and what they carry
SCENARIO = {"hurricane": "humanitarian", "typhoon": "humanitarian", "monsoon": "humanitarian", "earthquake": "humanitarian",
            "food_aid": "humanitarian", "wildfire_north": "fire", "wildfire_south": "fire", "outbreak": "pharma", "vaccines": "pharma",
            "isotopes": "isotope", "plasma": "plasma", "valentine": "flowers", "mothers_day": "flowers", "cherries": "produce",
            "kenya_veg": "produce", "asparagus": "produce", "salmon": "seafood", "lobster": "seafood", "beaujolais": "wine",
            "aog_engine": "aog", "aog_parts": "aog", "semiconductor": "semis", "automotive": "automotive", "satellite": "space",
            "oil_gas": "energy", "power": "energy", "dg_chemicals": "energy", "antarctic": "polar", "racehorses": "racehorses",
            "supercars": "showcars", "art": "art", "ecommerce_peak": "ecommerce", "mail": "mail", "pharma": "pharma",
            "dg_batteries": "batteries", "live_cattle": "livestock", "zoo_transfer": "zoo", "valuables": "valuables", "tour_gear": "tour"}

ONE_CUSTOMER = {"aog", "space", "showcars", "art", "racehorses", "zoo", "helicopter", "tour", "polar"}
COMPATIBLE = [{"express", "ecommerce", "mail"}, {"humanitarian", "pharma", "nutrition"}]

SERVICE = commodity_catalog.LEGACY["SERVICE"]

# hours after on-block that the consignee gets the freight
DELIVER_H = {"AOG": 1.5, "CRITICAL": 1.5, "EMERGENCY": 2, "EXPRESS": 2, "TEMP CONTROLLED": 3, "TEMP CONTROLLED FROZEN": 3,
             "PERISHABLE": 3, "LIVE ANIMALS": 1.5, "HUMANITARIAN": 4, "MAIL": 4, "HIGH VALUE ESCORTED": 3}

HANDLING = {
    "PIL": "KEEP +2 TO +8 C. MAX 30 MIN ON RAMP. ACTIVE CONTAINERS: DO NOT SWITCH OFF.",
    "COL": "COOL GOODS. KEEP OUT OF SUN, STORE IN COLD ROOM ON ARRIVAL.",
    "CRT": "CONTROLLED ROOM TEMPERATURE +15 TO +25 C.",
    "ICE": "DRY ICE ON BOARD. VENTILATE HOLD BEFORE ENTRY. SEE NOTOC.",
    "AVI": "LIVE ANIMALS. LOAD LAST, OFFLOAD FIRST. CHECK HOLD TEMPERATURE AND VENTILATION.",
    "VAL": "VALUABLE CARGO. ESCORT FROM ACCEPTANCE TO AIRCRAFT. SEALS CHECKED AT EACH HANDOVER.",
    "HEA": "HEAVY PIECES. USE SPREADER FLOOR. CHECK FLOOR LOADING LIMITS.",
    "BIG": "OUTSIZE. CHECK DOOR CLEARANCE AND CONTOUR BEFORE BUILD-UP.",
    "PER": "PERISHABLE. LOAD LAST, OFFLOAD FIRST.",
    "PEF": "FLOWERS. KEEP COOL, DO NOT STACK.",
    "PES": "FISH AND SEAFOOD. KEEP CHILLED, LEAK-PROOF PACKAGING CHECKED.",
    "AOG": "AOG. HIGHEST HANDLING PRIORITY. COURIER MEETS AIRCRAFT.",
    "RRY": "RADIOACTIVE MATERIAL. KEEP CLEAR OF LIVE ANIMALS AND FILM. TRANSPORT INDEX ON THE NOTOC.",
    "HUM": "HUMAN REMAINS. HANDLE WITH DIGNITY. KEEP APART FROM FOODSTUFFS AND LIVE ANIMALS.",
    "RLI": "LITHIUM BATTERIES. CARGO AIRCRAFT ONLY. SEE NOTOC.",
    "ELI": "LITHIUM BATTERIES IN EQUIPMENT (SECTION II). HANDLE WITH CARE.",
    "MAL": "MAIL. KEEP IN SECURE AREA. HAND TO POSTAL OPERATOR ONLY.",
    "COU": "COURIER. PRIORITY BREAKDOWN ON ARRIVAL.",
    "LHO": "LIVING HUMAN ORGAN. LOAD LAST, OFFLOAD FIRST. MEDICAL TEAM ACCOMPANIES. DO NOT X-RAY.",
    "RXG": "EXPLOSIVES 1.4G. CARGO AIRCRAFT ONLY. KEEP AWAY FROM HEAT. SEE NOTOC.",
    "HEG": "HATCHING EGGS. KEEP +15 TO +20 C. NO JOLTS, DO NOT STACK ABOVE MARKED HEIGHT. LOAD LAST, OFFLOAD FIRST.",
}

FAKE_NAMES = ["A. RAMIREZ", "D. MBEKI", "L. JOHANSSON", "H. TANAKA", "P. O'BRIEN", "M. ROSSI", "S. KAPOOR", "C. NGUYEN", "F. HADDAD",
              "J. SCHMIDT", "R. ALVES", "K. NOWAK", "T. OKAFOR", "E. MARTIN", "Y. CHEN", "B. KOWALCZYK"]


def sector_for(text):
    import cargo_themes
    from dispatch import keyword_hit
    g = cargo_themes.goods(text)
    if g:
        return g[4]                      # a themed mission's own item: its sector is written down
    t = (text or "").lower()
    for key, words in KEYS:
        if any(keyword_hit(w, t) for w in words):
            return key
    return "general"


def service_for(sector, priority):
    if sector == "general" and priority in ("Urgent", "High"):
        return "PRIORITY"
    return SERVICE.get(sector, "GENERAL")


def handler(icao, rng):
    return companies.handler(icao, (airports().get(icao) or {}).get("name"))


WAREHOUSE_CLASSIFICATION = "uld-01b4"
HEAVY_PIECE_KG = 150
TEMPERATURE_REVIEW = "CONFIRM PRODUCT-SPECIFIC TEMPERATURE, PACKAGING AND EQUIPMENT BEFORE LOADING."
DRY_ICE_WORDING = re.compile(r"\b(?:dry[-\s]+ice|un[\s-]*1845)\b", re.IGNORECASE)
LEGACY_REFRIGERANT_TEMPLATES = {
    "Pharmaceuticals, +2/+8 °C active containers": ("Pharmaceuticals", "PHARMACEUTICAL PRODUCTS"),
    "Test kits and reagents": ("Test kits and reagents", "TEST KITS AND REAGENTS"),
    "Human plasma and blood products, frozen": ("Human plasma and blood products, frozen", None),
    "Fresh seafood on ice": ("Fresh chilled seafood", None),
    "Chilled meat and dairy": ("Chilled meat and dairy", None),
}


def classify_warehouse_order(shipment, units, mission, *, authored):
    """Refine newly generated orders after physical assortment and sizing."""
    contents = shipment["contents"]
    codes = set(shipment["shc"])
    review, packaging, description = False, None, None
    reference = dict(version=WAREHOUSE_CLASSIFICATION, contents=contents, handling=shipment["shc"])
    if contents in ("Luxury goods", "Luxury leather goods") and codes == {"VAL"} and not authored:
        codes = {"GEN"}
        packaging = "Retail cartons"
    if contents == "Industrial machinery" and codes == {"HEA"} and not authored and all(
            u["pieces"] > 0 and not (u.get("indivisible") or u.get("verified_piece_dimensions_cm"))
            and cargo_manifest.weight(u["weight_lbs"]) * Decimal("0.45359237") < HEAVY_PIECE_KG * u["pieces"]
            for u in units):
        # Generated source groups use proportional, equally weighted pieces.
        codes = {"GEN"}
    if (not authored and contents in LEGACY_REFRIGERANT_TEMPLATES
            and not mission.get("commodity_profile") and not DRY_ICE_WORDING.search(mission.get("cargo") or "")
            and all((u.get("dg_entry") or {}).get("un") == "UN1845" for u in units)):
        shipment["contents"], description = LEGACY_REFRIGERANT_TEMPLATES[contents]
        if isinstance(shipment.get("story"), str) and shipment["contents"] != contents:
            current = shipment["contents"]
            shipment["story"] = shipment["story"].replace(contents[0].lower() + contents[1:],
                                                           current[0].lower() + current[1:], 1)
        packaging = "Refrigeration and packaging to be confirmed"
        for unit in units:
            unit.update(contents=shipment["contents"], dg=None, dg_entry=None)
            unit["shc"] = [code for code in unit["shc"] if code != "ICE"]
        codes -= {"ICE"}
        codes.add("DGR")
        review = True
    profile = commodity_catalog.PROFILES.get(shipment.get("commodity_id"))
    if profile and profile["temperature"] == "Product specific":
        review = True
    if contents == "Fresh produce" and not authored:
        review = True
    packaged_food = mission.get("commodity_profile") in {"specialty_food", "beverages"} and not authored
    if not (review or packaging or packaged_food or codes != set(reference["handling"])):
        return False
    if codes != set(reference["handling"]):
        if not review:
            for unit in units:
                unit["shc"] = sorted(codes)
        else:
            for unit in units:
                unit["shc"] = sorted(set(unit["shc"]) | {"DGR"})
    shipment.update(shc=sorted(codes), handling=[HANDLING[c] for c in sorted(codes) if c in HANDLING],
                    warehouse_classification=dict(reference, packaging=packaging, description=description,
                                                  packaged_food=packaged_food))
    if review:
        shipment["temperature_review"] = True
        shipment["handling"] = [instruction for instruction in shipment["handling"] if instruction not in (
            HANDLING["PIL"], HANDLING["COL"], HANDLING["CRT"])] + [TEMPERATURE_REVIEW]
    return True


def add(d, *, warehouse=False):
    """Group the manifest into shipments and add the ground handling timeline. Changes d in place and returns it."""
    positions = d.get("positions") or []
    rng = random.Random(f"{d.get('shipment_seed', d.get('release_no', ''))}|shipments")
    o, de = d["origin"]["icao"], d["destination"]["icao"]
    oreg, dreg = region(o), region(de)
    ocity, octry = place(o)
    dcity, dctry = place(de)
    owhere, dwhere = {oreg, "c:" + octry}, {dreg, "c:" + dctry}
    scen = d.get("scenario") or ""
    import cargo_themes
    th = cargo_themes.by_key(d.get("theme"))
    ms = (th or {}).get("sector") or SCENARIO.get(scen) or sector_for(f"{d.get('cargo', '')} {d.get('mission_title', '')}")
    if scen.startswith("challenge_") and ms not in ("pharma", "humanitarian", "mining", "energy", "polar"):
        ms = "resupply"
    cat = d.get("category") or ""
    if th:
        pass                             # a themed mission's customer is written down: the category doesn't override it
    elif cat == "Humanitarian" and ms not in ("nutrition", "fire", "pharma"):
        ms = "humanitarian"
    elif cat == "Medical" and ms not in ("plasma", "isotope"):
        ms = "pharma"
    if d.get("category") == "Challenge" and ms in ("mail", "express", "produce", "ecommerce", "general"):
        ms = "resupply"      # remote strips: the community's supply run

    # group the units: same contents together, split big groups so a full freighter carries several shippers' freight
    groups = {}
    for p in positions:
        groups.setdefault(p["contents"], []).append(p)
    chunks = []
    for contents, units in groups.items():
        size = rng.randint(2, 6) if len(units) > 6 else len(units)
        for i in range(0, len(units), size):
            chunks.append((contents, units[i:i + size]))
    used_shippers, customer = set(), {}
    shipments = []
    for n, (contents, units) in enumerate(chunks):
        key = (d.get("commodity_profile") or commodity_catalog.classify(contents)
               if d.get("commodity_catalogue_version") and not th else None)
        profile = commodity_catalog.PROFILES.get(key)
        equipment = bool(profile and profile["valuation"] == "non_commercial")
        sec = profile["sector"] if profile else "aog" if d.get("aog_case") else sector_for(contents)
        if sec == "general" and ms in ("humanitarian", "pharma", "resupply", "polar", "energy", "mining"):
            sec = ms                     # a plain description on a relief or supply flight still belongs to that customer
        elif ms in ("humanitarian", "nutrition") and sec in ("electronics", "general", "energy", "resupply"):
            sec = "humanitarian"         # satellite phones, generators and the like on a relief flight are relief stock
        # Real companies that do this business where the flight starts and ends (companies.py); the shipment is fictional.
        if equipment:
            shipper, consignee = f"PAC Equipment Control {ocity}", f"PAC Equipment Control {dcity}"
        elif d.get("aog_case"):            # PAC's own grounded aircraft: PAC Engineering ships its own kit to its own team
            shipper, consignee = "PAC Engineering Stores", f"PAC AOG Team {dcity}"
        elif sec in ONE_CUSTOMER and sec in customer:
            shipper, consignee = customer[sec]
        else:
            ship_table, cons_table = companies.SHIPPERS, companies.CONSIGNEES
            if th:                       # a theme's own businesses: circuses ship circuses, observatories receive mirrors
                own_s = cargo_themes.companies_for(d.get("theme"), "shippers")
                own_c = cargo_themes.companies_for(d.get("theme"), "consignees")
                if own_s:
                    ship_table = {**companies.SHIPPERS, sec: own_s}
                if own_c:
                    cons_table = {**companies.CONSIGNEES, sec: own_c}
            shipper = companies.pick(ship_table, sec, octry, oreg, rng, used_shippers, ocity, o)
            if sec == "express":         # an express network flies its own freight: the same company receives it
                consignee = companies.express_consignee(shipper, dcity, bool(octry and dctry and octry != dctry))
            else:
                consignee = companies.pick(cons_table, sec, dctry, dreg, rng, (), dcity, de)
                if consignee == shipper and sec not in ("mail", "ecommerce", "automotive", "semis", "zoo", "valuables"):
                    consignee = companies.pick(cons_table, sec, dctry, dreg, rng, (shipper,), dcity, de)
            customer[sec] = (shipper, consignee)
        used_shippers.add(shipper)
        fwd = None if equipment else companies.forwarder(sec, rng, (oreg, dreg))
        story = f"{shipper} is shipping {contents[0].lower() + contents[1:]} from {ocity} to {consignee} in {dcity}."
        if d.get("aog_case"):
            reg = (re.search(r"\b(N\d{3}[A-Z]{2})\b", d.get("mission_title") or "") or [None, "PAC's aircraft"])[1]
            story = f"PAC Engineering is flying {contents[0].lower() + contents[1:]} from {ocity} to the AOG team in {dcity} to get {reg} back in service."
        elif sec == "aog":
            story = f"{shipper} is rushing {contents[0].lower() + contents[1:]} to {consignee} in {dcity} to get a grounded aircraft back in service."
        elif sec in ("humanitarian", "nutrition"):
            story = f"{shipper} is moving {contents[0].lower() + contents[1:]} from {ocity} to {consignee} for distribution in and around {dcity}."
        shc = sorted({c for u in units for c in u.get("shc", [])})
        service = profile["service"] if profile else service_for(sec, d.get("priority"))
        if key == "medicines" and "PIL" in shc:
            service = "TEMP CONTROLLED"
        handling = [HANDLING[c] for c in shc if c in HANDLING]
        awb = units[0]["awb"]
        for u in units:            # one air waybill per shipment
            u["awb"] = awb
            u["ship"] = n + 1
        shipments.append({
            "no": n + 1, "awb": awb, "sector": sec, "service": service, "contents": contents,
            "shipper": {"name": shipper, "city": ocity, "country": octry},
            "consignee": {"name": consignee, "city": dcity, "country": dctry},
            "agent": None if (not fwd or shipper.startswith(fwd)) else fwd, "notify": rng.choice(FAKE_NAMES),
            "units": [u["pos"] for u in units], "pieces": sum(u["pieces"] for u in units),
            "weight_lbs": sum(u["weight_lbs"] for u in units), "shc": shc, "handling": handling, "story": story,
            "deliver_h": DELIVER_H.get(service, 6),
            **({"electronics_classification": units[0]["electronics_classification"]}
               if units[0].get("electronics_classification") else {}),
            **({"commodity_id": key, "commodity_group": profile["group"],
                "commodity_version": d["commodity_catalogue_version"],
                "valuation_method": profile["valuation"]} if profile else {}),
            **({"non_commercial": True} if equipment else {}),
        })
    for g in d.get("dg") or []:     # the NOTOC follows the waybill of the unit it sits in
        u = next((p for p in positions if p["pos"] == g.get("pos")), None)
        if u:
            g["awb"] = u["awb"]
    d["shipments"] = shipments
    d["international"] = bool(octry and dctry and octry != dctry)
    if not warehouse:
        d["handling"] = timeline(d, rng)
    d["handlers"] = {"origin": handler(o, rng), "destination": handler(de, rng)}
    d["version"] = max(2, d.get("version", 1))
    return d


def route_through(d, routes, seed):
    """Give some consignments a scheduled onward destination through this flight's arrival station."""
    if d.get("ferry") or not d.get("shipments"):
        return d
    arrival = (d.get("destination") or {}).get("icao")
    onward = sorted({
        route["destination"]["icao"]: route["destination"]
        for route in routes
        if route.get("category") == "Scheduled"
        and (route.get("origin") or {}).get("icao") == arrival
        and (route.get("destination") or {}).get("icao") != arrival
        and (route.get("destination") or {}).get("icao") != (d.get("origin") or {}).get("icao")   # never back where it came from
    }.values(), key=lambda a: a["icao"])
    if not onward:
        return d
    rng = random.Random(f"{seed}|through")
    used = set()
    through = [shipment for shipment in d["shipments"] if rng.random() < 0.3]
    if not through:
        through = [rng.choice(d["shipments"])]
    for shipment in through:
        dest = rng.choice(onward)
        reroute_consignment(shipment, dest, arrival, rng, used)
        used.add(shipment["consignee"]["name"])
    return d


def reroute_consignment(shipment, dest, arrival, rng, used=()):
    dcity, dctry = place(dest["icao"])
    shipment["destination"] = {"icao": dest["icao"], "city": dcity, "country": dctry}
    sector = shipment.get("sector") or "general"
    if sector == "express":
        consignee = companies.express_consignee(
            shipment["shipper"]["name"], dcity,
            bool(shipment["shipper"].get("country") and dctry
                 and shipment["shipper"]["country"] != dctry))
    else:
        avoid = set(used) | {shipment["shipper"]["name"]}
        consignee = companies.pick(companies.CONSIGNEES, sector, dctry,
                                   region(dest["icao"]), rng, avoid, dcity, dest["icao"])
    shipment["consignee"] = {"name": consignee, "city": dcity, "country": dctry}
    shipment["story"] = (f"{shipment['shipper']['name']} is shipping {shipment['contents'][0].lower()}"
                         f"{shipment['contents'][1:]} from {shipment['shipper']['city']} to {consignee} in {dcity}, "
                         f"via {arrival}.")


def _t(base, minutes):
    return (base + dt.timedelta(minutes=minutes)).strftime("%d%b %H%MZ").upper()


def timeline(d, rng):
    """The ground handling milestones around the flight, from cargo acceptance to delivery."""
    try:
        day = dt.datetime.strptime(d["date"], "%d %b %Y")
        std = day.replace(hour=int(d["std"][:2]), minute=int(d["std"][2:4]), tzinfo=dt.timezone.utc)
    except Exception:
        return []
    sta = std + dt.timedelta(minutes=d.get("block_min") or 60)
    wide = len((d.get("deck") or {}).get("main") or []) >= 20
    ferry = d.get("ferry") or not d.get("positions")
    express = (d.get("category") or "") == "Express" or any(s["service"] in ("EXPRESS", "MAIL") for s in d.get("shipments") or [])
    o, de = d["origin"]["icao"], d["destination"]["icao"]
    dep, arr = [], []
    through = d.get("retained_buildup") is True
    if not ferry and not through:
        cut = -180 if express else (-240 if wide else -180)
        dep.append((_t(std, cut), "LATEST ACCEPTANCE", "CARGO TERMINAL CLOSES FOR THIS FLIGHT"))
        if d.get("dg"):
            dep.append((_t(std, cut + 30), "DG ACCEPTANCE CHECK", "DANGEROUS GOODS CHECKED AGAINST SHIPPERS DECLARATIONS"))
        if any("AVI" in s["shc"] for s in d["shipments"]):
            dep.append((_t(std, cut + 30), "LIVE ANIMAL CHECK", "ANIMALS INSPECTED, WATER AND DOCUMENTS CHECKED"))
        dep.append((_t(std, -150 if wide else -120), "BUILD-UP COMPLETE", f"{len(d['positions'])} UNITS BUILT, CONTOURED AND NETTED"))
        dep.append((_t(std, -105 if wide else -80), "ULDS WEIGHED", "UNIT WEIGHTS SENT TO LOAD CONTROL"))
        dep.append((_t(std, -90 if wide else -60), "SECURITY SCREENING", "ALL UNITS SCREENED OR FROM A KNOWN CONSIGNOR"))
    if through:
        dep.append((_t(std, -90), "THROUGH CARGO CUSTODY CHECK", "CHECK RETAINED ULDS AND RESTRAINTS ABOARD"))
    dep.append((_t(std, -75 if wide else -60), "CREW REPORT", "CAPTAIN SIGNS THE DISPATCH RELEASE" + (" AND NOTOC" if d.get("dg") else "")))
    if not ferry and not through:
        dep.append((_t(std, -70 if wide else -50), "LOADING STARTS", "SIMULATED LOAD PLAN; AIRCRAFT-SPECIFIC PROCEDURES APPLY"))
        if any(s["service"] in ("PERISHABLE", "LIVE ANIMALS", "AOG", "CRITICAL") for s in d["shipments"]):
            dep.append((_t(std, -30), "LAST-MINUTE LOAD", "PERISHABLES, AOG AND LIVE ANIMALS LOADED LAST"))
    if not ferry:
        dep.append((_t(std, -20), "FINAL LOADSHEET", "SENT TO THE FLIGHT DECK BY ACARS"))
    dep.append((_t(std, -10), "DOORS CLOSED", ""))
    dep.append((_t(std, 0), "OFF BLOCK", "PUSHBACK"))
    arr.append((0, "ON BLOCK", ""))
    if d.get("technical_stop") and not ferry:
        arr.append((10, "THROUGH CARGO RETAINED ABOARD", "ULDS REMAIN IN THEIR COMMITTED POSITIONS"))
    elif not ferry:
        arr.append((10, "OFFLOAD STARTS", "PRIORITY UNITS FIRST"))
        arr.append((45 if wide else 30, "OFFLOAD COMPLETE", "UNITS TO THE CARGO TERMINAL"))
        arr.append((75 if wide else 55, "BREAKDOWN", "UNITS BROKEN DOWN AND CHECKED AGAINST THE MANIFEST"))
        if d.get("international"):
            arr.append((60, "CUSTOMS", "PLANNED CUSTOMS PROCESSING; RELEASE SUBJECT TO CLEARANCE"))
        for s in sorted(d["shipments"], key=lambda s: s.get("deliver_h") or 6)[:6]:
            final = (s.get("destination") or {}).get("icao") or de
            if final != de:
                arr.append((45 if wide else 30, "TRANSFER " + s["awb"], f"SECURE FOR ONWARD FLIGHT TO {final}"))
            else:
                arr.append((round((s.get("deliver_h") or 6) * 60), "PLANNED RELEASE " + s["awb"], f"TO {s['consignee']['name']}".upper()))
    arr.sort(key=lambda x: x[0])
    return {"dep": [{"t": a, "what": b, "note": c} for a, b, c in dep], "arr": [{"t": _t(sta, a), "what": b, "note": c} for a, b, c in arr],
            "dep_station": o, "arr_station": de}


# ------------------------------------------------------------------ the full air waybill for each shipment
# Everything below fills in what a real air waybill (contract of carriage), the warehouse acceptance record and the
# shipment tracking history carry. The figures follow real practice (IATA volumetric divisor, rate classes, status codes,
# HS headings, security methods); the companies, references and values are fictional and deterministic per release.

# (keywords in the contents, HS code, customs description, packaging, density kg/m3)
GOODS = commodity_catalog.LEGACY["GOODS"]
GENERAL_GOODS = tuple(commodity_catalog.LEGACY["GENERAL_GOODS"])

# typical declared value for customs, USD per kg, by sector
VALUE_KG = commodity_catalog.LEGACY["VALUE_KG"]
# rate per chargeable kg, USD, and the IATA rate class (Q quantity, C specific commodity, S surcharged class, R reduced)
RATE = {"AOG": (9.5, 16.0, "S"), "CRITICAL": (11.0, 18.0, "S"), "EMERGENCY": (3.0, 5.0, "R"), "EXPRESS": (5.5, 8.5, "Q"),
        "DEFERRED EXPRESS": (3.6, 5.2, "Q"), "MAIL": (2.2, 3.4, "C"), "TEMP CONTROLLED": (6.5, 10.5, "C"),
        "TEMP CONTROLLED FROZEN": (7.0, 11.0, "C"), "PERISHABLE": (2.8, 4.6, "C"), "HUMANITARIAN": (1.4, 2.4, "R"),
        "TIME DEFINITE": (3.8, 5.6, "Q"), "HIGH VALUE": (6.0, 9.5, "S"), "HIGH VALUE ESCORTED": (9.0, 15.0, "S"),
        "LIVE ANIMALS": (7.5, 12.0, "S"), "OUTSIZE / HIGH VALUE": (8.0, 13.0, "S"), "HEAVY / OUTSIZE": (4.2, 6.8, "Q"),
        "OUTSIZE": (4.5, 7.2, "Q"), "DANGEROUS GOODS": (5.0, 7.8, "S"), "PRIORITY": (3.6, 5.4, "Q")}
DEFAULT_RATE = (2.6, 4.2, "Q")

TEMPS = [("HEG", "+15 C TO +20 C (HATCHING EGGS)"), ("PIL", "+2 C TO +8 C (ACTIVE CONTROL)"), ("PES", "0 C TO +4 C (CHILLED)"),
         ("PEF", "+1 C TO +4 C (PRE-COOLED)"), ("COL", "+2 C TO +8 C"), ("CRT", "+15 C TO +25 C"), ("AVI", "+10 C TO +24 C HOLD, VENTILATED")]

# who screens what: real methods in the electronic consignment security declaration (e-CSD)
SCREEN = [("AVI", "VCK", "VISUAL CHECK OF CONTAINERS (LIVE ANIMALS EXEMPT FROM X-RAY)"),
          ("VAL", "PHS", "PHYSICAL SEARCH UNDER ESCORT, SEALS APPLIED"),
          ("BIG", "ETD", "EXPLOSIVE TRACE DETECTION (TOO LARGE FOR X-RAY)"),
          ("HEA", "ETD", "EXPLOSIVE TRACE DETECTION (TOO LARGE FOR X-RAY)"),
          ("PIL", "KC", "SECURED BY KNOWN CONSIGNOR, SEALED AT SOURCE"),
          ("AOG", "XRY", "X-RAY SCREENING")]


def _goods(contents):
    import cargo_themes
    from dispatch import keyword_hit
    g = cargo_themes.goods(contents)
    if g:
        return g[:4]
    t = (contents or "").lower()
    for keys, hs, desc, pack, dens in GOODS:
        if any(keyword_hit(k, t) for k in keys):
            return hs, desc, pack, dens
    return GENERAL_GOODS


PACKAGED_ALIASES = commodity_catalog.LEGACY["PACKAGED_ALIASES"]


@lru_cache(maxsize=4096)
def _pack_spec(contents, text):
    from dispatch import keyword_hit

    classification = PACKAGED_ALIASES.get(contents, contents)
    if contents == "Servers and storage arrays" and keyword_hit("rack*", text):
        classification = "Replacement servers in racks"
    if (contents == "Valuable cargo, escorted" and keyword_hit("banknote*", text)
            and not any(keyword_hit(k, text) for k in ("gold", "bullion"))):
        classification = "Banknotes in sealed cages, under escort"
    goods = _goods(classification)
    hs, desc, pack, nominal = goods
    low, high = (nominal, nominal) if goods is GENERAL_GOODS else (nominal * 0.9, nominal * 1.1)
    if contents == "Bottled drinking water":
        hs, desc = "2201.10", "BOTTLED DRINKING WATER"
        # Deeside 24 × 500 mL PET cases and full pallets, plus the NHS bottled-water case specification.
        pallet = re.search(r"pallet(?:i[sz]ed|s of)?\s+(?:bottled )?(?:drinking )?water|water\s+(?:on|in)\s+pallets", text)
        pack, low, high = ("LOADED PET WATER PALLETS", 477, 482) if pallet else ("PET BOTTLES IN SHIPPING CASES", 565, 587)
    elif contents in ("Fresh-cut flowers", "Fresh-cut roses") and any(keyword_hit(k, text) for k in ("rose", "carnation")):
        # Eagle-Link's two export box formats, measured at the carton boundary.
        low, high = 150, 167
    elif contents == "Fresh seafood on ice":
        # The cited Australian 20 kg salmon carton is about 326 kg/m³ at its nominal load.
        low, high = 300, 340
    return hs, desc, pack, low, high


def packaged_goods(contents, cargo, rng=None):
    """Resolve a pack for new volume plans. Freeze the result with the mission."""
    hs, desc, pack, low, high = _pack_spec(contents, (cargo or "").lower())
    density = rng.uniform(low, high) if rng and low != high else (low + high) / 2
    return {"kg_m3": round(density, 2), "hs": hs, "description": desc, "packaging": pack}


def _dims(rng, pieces, vol_m3, big, *, preserve_volume=False):
    """Piece dimensions in cm: up to three size groups that add up to the shipment's volume."""
    pieces = max(1, pieces)
    groups = [pieces] if pieces < 4 else [pieces - pieces // 3 - pieces // 6, pieces // 3, pieces // 6]
    groups = [g for g in groups if g > 0]
    shares = [1.0] if len(groups) == 1 else [g / pieces for g in groups]
    out = []
    for g, share in zip(groups, shares):
        v = max(0.004, vol_m3 * share / g)          # volume of one piece, m3
        if big:                                       # long, flat or tall single items
            l, w = rng.uniform(1.8, 3.2), rng.uniform(0.8, 1.2)
        else:
            l, w = rng.uniform(0.9, 1.5), rng.uniform(0.7, 1.1)
        h = v / (l * w)
        if h < 0.12:                                  # small parcels: scale every side down together
            k = (v / (l * w * 0.5)) ** (1 / 3)
            l, w, h = l * k, w * k, 0.5 * k
        ceiling = 2.95 if big else 1.6
        if h > ceiling and preserve_volume:
            scale = (h / ceiling) ** 0.5
            l, w = l * scale, w * scale
        h = min(h, ceiling)
        out.append({"n": g, "l": max(15, round(l * 100)), "w": max(10, round(w * 100)), "h": max(8, round(h * 100))})
    return out


def _ref(rng, kind, octry, day):
    if kind == "US":
        return "AES ITN X" + day.strftime("%Y%m%d") + f"{rng.randrange(0, 999999):06d}"
    if kind == "EU":
        return "MRN " + day.strftime("%y") + octry + "".join(rng.choice("ABCDEFGHJKLMNPRSTUVWXYZ0123456789") for _ in range(14))
    return f"EXPORT DECL {octry}{rng.randrange(10**9, 10**10)}"


EU = {"AT", "BE", "BG", "HR", "CY", "CZ", "DK", "EE", "FI", "FR", "DE", "GR", "HU", "IE", "IT", "LV", "LT", "LU", "MT", "NL", "PL",
      "PT", "RO", "SK", "SI", "ES", "SE"}


def _plain(t):
    """Capitals without accents, as cargo messaging and printed waybills carry them."""
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFD", str(t or "")) if not unicodedata.combining(c)).upper()


def enrich(d):
    """Add the air waybill, acceptance record and tracking history to every shipment. Safe to call again."""
    sh = d.get("shipments") or []
    full = lambda s: (s.get("awb_doc") or {}).get("vol_m3") is not None     # a stub (interline freight's terms only) is filled in
    if not sh or all(full(s) for s in sh):
        return d
    try:
        day = dt.datetime.strptime(d["date"], "%d %b %Y").replace(tzinfo=dt.timezone.utc)
        std = day.replace(hour=int(d["std"][:2]), minute=int(d["std"][2:4]))
    except Exception:
        day = std = dt.datetime.now(dt.timezone.utc)
    sta = std + dt.timedelta(minutes=d.get("block_min") or 60)
    booked = dt.datetime.fromtimestamp(d["requested_at"], dt.timezone.utc) if d.get("requested_at") else std - dt.timedelta(minutes=45)
    booked = min(booked, std - dt.timedelta(minutes=45))
    wide = len((d.get("deck") or {}).get("main") or []) >= 20
    o, de = d["origin"]["icao"], d["destination"]["icao"]
    ocity, octry = place(o)
    hd = d.get("handlers") or {}
    op = d.get("operator") or {}
    carrier = (op.get("name") or "Pagani Air Cargo").upper()
    code = (op.get("code") or "PAC").upper()
    stamp = lambda t: t.strftime("%d%b %H%MZ").upper()  # noqa: E731
    for s in sh:
        if full(s):
            continue
        stub = dict(s.get("awb_doc") or {})
        final = (s.get("destination") or {}).get("icao") or de
        dcity, dctry = place(final)
        intl = bool(octry and dctry and octry != dctry)
        rng = random.Random(f"{d.get('shipment_seed', d.get('release_no', ''))}|awb|{s['awb']}")
        profile = commodity_catalog.PROFILES.get(s.get("commodity_id")) if not s.get("transfer") else None
        evidence = s.get("warehouse_classification") or {}
        reference_contents = evidence.get("contents", s["contents"])
        cargo_pack = (d.get("cargo_density") or {}).get("items", {}).get(reference_contents) if not s.get("transfer") else None
        if profile and not cargo_pack:
            cargo_pack = commodity_catalog.pack(s["commodity_id"],
                random.Random(f"{d.get('shipment_seed')}|pack|{reference_contents}"))
        if cargo_pack:
            hs, desc, pack, dens = (cargo_pack[key] for key in ("hs", "description", "packaging", "kg_m3"))
        else:
            hs, desc, pack, dens = _goods(reference_contents)
        pack = evidence.get("packaging") or pack
        if evidence.get("description"):
            hs, desc = "", evidence["description"]
        kg = round(s["weight_lbs"] * 0.45359237, 1)
        big = bool({"BIG", "HEA"} & set(s.get("shc") or []))
        jitter = rng.uniform(0.9, 1.15)
        vol = round(s["weight_lbs"] * 0.45359237 / dens, 3) if cargo_pack else round(kg / dens * jitter, 3)
        reference_big = bool({"BIG", "HEA"} & set(evidence.get("handling", s.get("shc") or ())))
        dims = _dims(rng, s["pieces"], vol, reference_big, preserve_volume=bool(cargo_pack))
        # New quotes use the frozen pack cube. Rounded illustrative dimensions cannot shrink a consignment.
        if not cargo_pack:
            vol = round(sum(g["n"] * g["l"] * g["w"] * g["h"] for g in dims) / 1e6, 3)
        vol_kg = round(vol * 1e6 / 6000, 1)                         # IATA volumetric divisor 6,000 cm3 per kg
        chg = max(kg, vol_kg)
        chg = float(int(chg * 2 + (1 if (chg * 2) % 1 else 0))) / 2  # rounded up to the next half kilo
        chg = stub.get("chg_kg") or chg
        lo, hi, rclass = RATE.get(s["service"], DEFAULT_RATE)
        rate = round(rng.uniform(lo, hi), 2)
        freight = round(rate * chg, 2)
        fuel = round(rng.uniform(0.85, 1.25), 2)
        others = [("MYC", "FUEL SURCHARGE", round(fuel * chg, 2)), ("SCC", "SECURITY SURCHARGE", round(0.15 * chg, 2)), ("AWC", "AWB FEE", 50.0)]
        if "PIL" in (s.get("shc") or []) or "ICE" in (s.get("shc") or []):
            others.append(("TCC", "TEMPERATURE CONTROL", round(0.65 * chg, 2)))
        if set(s.get("shc") or []) & {"RLI", "RCM", "RNG", "RFL", "RMD", "ICE"}:
            others.append(("RAC", "DANGEROUS GOODS CHECK", 175.0))
        sec = s.get("sector", "general")
        vlo, vhi = VALUE_KG.get(sec, (10, 45))
        value = round(kg * rng.uniform(vlo, vhi), 2)
        humanitarian = s["service"] == "HUMANITARIAN" or sec in ("humanitarian", "nutrition", "resupply")
        valuation_source = None
        if profile:
            value, valuation_source = commodity_catalog.declaration(s["commodity_id"], kg,
                random.Random(f"{d.get('shipment_seed')}|value|{s['awb']}"), o, final,
                evidence=s.get("valuation_evidence"))
        documentary = {"non_commercial": "COMPANY EQUIPMENT. PRO FORMA VALUE REQUIRED FOR CUSTOMS WHERE APPLICABLE.",
                       "postal": "POSTAL DISPATCH. REFER TO POSTAL DOCUMENTATION.",
                       "pro_forma": "HUMANITARIAN SUPPLIES. REFER TO PRO FORMA CUSTOMS DOCUMENTATION."}
        treatment = documentary.get(valuation_source)
        if intl:
            customs_value = ("REFER TO SUPPORTING DOCUMENTS" if treatment else
                             f"USD {value:,.2f}" if value is not None else "DECLARATION REQUIRED")
            if not profile and humanitarian:
                customs_value = "NCV"
        else:
            customs_value = "NOT REQUIRED (DOMESTIC)"
        temp = next((t for c, t in TEMPS if c in (s.get("shc") or [])), "AMBIENT")
        if profile and "PIL" not in (s.get("shc") or []) and profile["temperature"] not in (None, "Product specific"):
            temp = profile["temperature"].upper()
        if s["service"] == "TEMP CONTROLLED FROZEN" or ("ICE" in (s.get("shc") or []) and temp == "AMBIENT"):
            temp = "FROZEN -20 C OR BELOW"
        if s.get("temperature_review"):
            temp = ("FROZEN. " if s["service"] == "TEMP CONTROLLED FROZEN" else "") + (
                "PRODUCT-SPECIFIC REQUIREMENTS PENDING VERIFICATION")
        method = next(((m, why) for c, m, why in SCREEN if c in (s.get("shc") or [])), None)
        if not method:
            method = ("XRY", "X-RAY SCREENING") if not big else ("ETD", "EXPLOSIVE TRACE DETECTION (TOO LARGE FOR X-RAY)")
        handling_info = "; ".join(h.strip().rstrip(".;") for h in (s.get("handling") or []) if h.strip())
        handling_info = (handling_info + ".") if handling_info else "NO SPECIAL HANDLING. STACKABLE."
        if big and "NO STACKING" not in handling_info:
            handling_info += " DO NOT STACK."
        accept_t = std - dt.timedelta(minutes=(240 if wide else 180) + rng.randint(15, 140))
        # the warehouse acceptance checks, in the order a cargo agent does them
        checks = [
            ("AIR WAYBILL AND PARTIES", f"AWB {s['awb']} MATCHES SHIPPER, CONSIGNEE AND ROUTING {o}-{final}."),
            ("PIECE COUNT", f"{s['pieces']} PIECES COUNTED AGAINST THE AIR WAYBILL AND DELIVERY RECEIPT."),
            ("SCALE WEIGHT", f"GROSS {kg:,.1f} KG ON CERTIFIED SCALE. CHARGEABLE {chg:,.1f} KG."),
            ("PACKAGING AND DIMENSIONS", f"{pack}. NO DAMAGE OR LEAKS."),
            ("SECURITY SCREENING", f"{method[0]}: {method[1]}. STATUS SCO (SECURE FOR CARGO AIRCRAFT ONLY)."),
        ]
        if intl:
            if treatment:
                checks.append(("SUPPORTING DOCUMENTATION", treatment))
            elif value is None:
                checks.append(("COMMERCIAL INVOICE", "USE THE SHIPPER'S COMMODITY AND VALUE DECLARATION."))
            else:
                checks.append(("COMMERCIAL INVOICE", f"HS {hs or 'PER SHIPPER'}, DECLARED VALUE USD {value:,.2f}."
                               if not humanitarian or profile else "PRO FORMA INVOICE, NO COMMERCIAL VALUE (HUMANITARIAN)."))
            if not treatment and value is not None:
                checks.append(("EXPORT CUSTOMS", f"EXPORT DECLARATION FILED. ROUTING {o}-{de} TO {s['consignee']['name'].upper()}."))
        else:
            checks.append(("DOMESTIC MOVEMENT", "NO EXPORT DECLARATION REQUIRED."))
        if set(s.get("shc") or []) & {"RLI", "RCM", "RNG", "RFL", "RMD", "ICE"}:
            checks.append(("DANGEROUS GOODS ACCEPTANCE", "SHIPPER'S DECLARATION CHECKED, MARKS AND LABELS VERIFIED. SEE NOTOC."))
        if "AVI" in (s.get("shc") or []):
            checks.append(("LIVE ANIMAL CHECK", "ANIMALS HEALTHY, WATER AVAILABLE, VETERINARY CERTIFICATE ATTACHED."))
        step = max(4, (std - dt.timedelta(minutes=95 if wide else 70) - accept_t).seconds // 60 // (len(checks) + 1))
        deliver = sta + dt.timedelta(hours=s.get("deliver_h") or 6)
        track = [
            {"code": "BKD", "what": "BOOKED", "at": stamp(booked), "where": o},
            {"code": "RCS", "what": "RECEIVED FROM SHIPPER", "at": stamp(accept_t), "where": o},
            {"code": "MAN", "what": f"MANIFESTED ON {d.get('flight', '')}", "at": stamp(std - dt.timedelta(minutes=20)), "where": o},
            {"code": "DEP", "what": "DEPARTED", "at": stamp(std), "where": o},
            {"code": "ARR", "what": "ARRIVED", "at": stamp(sta), "where": de},
            {"code": "RCF", "what": "RECEIVED FROM FLIGHT", "at": stamp(sta + dt.timedelta(minutes=55 if wide else 35)), "where": de},
        ]
        if final != de:
            track.append({"code": "TRS", "what": f"TRANSFER TO {final}", "at": stamp(sta + dt.timedelta(minutes=70 if wide else 50)), "where": de})
        else:
            track.extend([
                {"code": "NFD", "what": "CONSIGNEE NOTIFIED", "at": stamp(sta + dt.timedelta(minutes=70 if wide else 50)), "where": de},
                {"code": "DLV", "what": "DELIVERED TO CONSIGNEE", "at": stamp(deliver), "where": de},
            ])
        s["awb_doc"] = {
            "carrier": carrier, "code": code, "issued": stamp(booked), "issued_at": _plain(ocity),
            "charter_customer": _plain(d.get("charter_customer")),
            "shipper_addr": _plain(f"CARGO TERMINAL, {ocity}, {octry}"), "consignee_addr": _plain(f"IMPORT CENTER, {dcity}, {dctry}"),
            "kg": kg, "vol_m3": vol, "vol_kg": vol_kg, "chg_kg": chg, "dims": dims, "rate_class": rclass, "rate": rate,
            "freight": freight, "others": [{"code": c, "what": w, "amt": a} for c, w, a in others],
            "total": round(freight + sum(a for _, _, a in others), 2), "currency": "USD", "terms": "PP",
            "dv_carriage": f"USD {value:,.0f}" if value is not None and "VAL" in (s.get("shc") or []) else "NVD",
            "dv_customs": customs_value,
            "value": value, "insurance": "XXX", "hs": hs, "hs_desc": desc, "packaging": pack, "temp": temp, "handling_info": handling_info,
            "origin_handler": (hd.get("origin") or "").upper(), "dest_handler": (hd.get("destination") or "").upper(),
            "screen": {"method": method[0], "why": method[1], "status": "SCO", "by": (hd.get("origin") or "").upper(),
                       "at": stamp(accept_t + dt.timedelta(minutes=step * 5)), "ecsd": f"{code}-RA-{rng.randrange(10000, 99999)}"},
            "export": (_ref(rng, "US" if octry == "US" else "EU" if octry in EU else "OTHER", octry, day)
                       if intl and not treatment and value is not None and (not humanitarian or profile)
                       else "HUMANITARIAN EXEMPTION" if intl and humanitarian and not profile else ""),
            **({"valuation_source": valuation_source} if valuation_source else {}),
            "checks": [{"what": a, "note": b, "at": stamp(accept_t + dt.timedelta(minutes=step * i))} for i, (a, b) in enumerate(checks)],
            "release_at": stamp(accept_t + dt.timedelta(minutes=step * len(checks))),
            # IATA Cargo-IMP status codes, planned against the schedule; the debrief shows what happened
            "track": track,
        }
        if stub.get("terms"):          # interline freight keeps its partner's charges terms
            s["awb_doc"]["terms"] = "PP"
            s["awb_doc"]["charges_note"] = _plain(stub["terms"])
        if cargo_pack:
            s["awb_doc"]["density_kg_m3"] = dens
    return d
