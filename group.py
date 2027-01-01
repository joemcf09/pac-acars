"""Pagani Aviation Group: the link between PAC and Pagani Remote Aviation (PRA).

* A private, read-only feed for the group hub: pilots, PAC hours and recent flights, and the PAC flights that
  landed at Anchorage carrying freight for PRA's village strips ("handoffs").
* The PRA division: staff tick it on a pilot in Staff › Roster.
* Village freight: PAC flights into Anchorage carry a few pieces bound onward to PRA strips. They're picked when
  the flight is booked, printed on the cargo manifest, and handed to PRA through the feed once the PIREP is accepted.

The feed is off until staff switch it on, and it needs the group key (Staff › Site and rules › Pagani Aviation
Group). Names are shown to whoever holds the key, nothing else private ever is: no email, Discord, network IDs,
wallet or settings.
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar

import datetime as dt
import hmac
import json
import random
import secrets
import time

from flask import Blueprint, jsonify, request

bp = Blueprint("group", __name__)
C = {}  # shared context from app.py: db, settings, save_settings, FLEET, career

GATEWAY = "PANC"                 # the first gateway (Anchorage); GATEWAYS below lists them all
HANDOFF_DAYS = 14                # how far back the feed looks for handoffs
FEED_CACHE_S = 60
RECENT_N = 10
FEED_PATH = "/api/group/v1/summary"
METAR_PATH = "/api/group/v1/metar"
METAR_MAX = 20

# The strips PRA flies to from Anchorage (PANC legs in the PRA site's src/legs.json, checked November 2026).
# Village freight only goes where a PRA pilot can actually take it onward.
PRA_STRIPS = {
    "PASW": "Skwentna", "PALJ": "Port Alsworth", "PAMC": "McGrath", "PAGA": "Galena", "PATK": "Talkeetna",
    "PABE": "Bethel", "PADL": "Dillingham", "PAKN": "King Salmon", "PADQ": "Kodiak", "PAHO": "Homer",
    "PAVD": "Valdez", "PAWD": "Seward",
}
# Strips PAC sent freight to before November 2026; PRA has no leg to them, so old pieces are never handed on.
RETIRED_STRIPS = {"TYE": "Tyonek", "PANO": "Nondalton", "PAIL": "Iliamna", "4K0": "Pedro Bay", "PFKK": "Kokhanok", "PAFS": "Nikolai"}
VILLAGES = ["PASW", "PALJ", "PAMC", "PAGA"]                                  # small places: a school, a clinic, a store
HUBS = ["PABE", "PADL", "PAKN", "PADQ", "PATK"]                             # towns with a power plant, boat yard, election board
FISHING = ["PADL", "PAKN", "PADQ", "PAHO", "PAVD", "PAWD"]                  # boat harbours

# (description, lb range, pcs range, shipper, consignee pattern, why, SHC, where it can go)
VILLAGE_FREIGHT = [
    ("Clinic restock: wound care and IV supplies", (90, 180), (2, 4), "Medical distributor, Louisville", "{v} clinic",
     "Quarterly order, too bulky for bypass mail.", ["PIL"], VILLAGES),
    ("Vaccines, insulated shipper", (20, 45), (1, 1), "Pharmaceutical wholesaler, Memphis", "{v} clinic",
     "Must stay 2–8 °C. Hand to the health aide.", ["PIL", "COL"], VILLAGES),
    ("Water-plant control board", (25, 45), (1, 1), "Controls manufacturer, Ohio", "{v} water plant",
     "The plant is running on manual control until it arrives.", ["AOG"], VILLAGES),
    ("School science lab kits", (120, 240), (2, 5), "Education supplier, Cincinnati", "{v} school",
     "Next term's science units.", [], VILLAGES),
    ("Boiler circulator pump", (40, 70), (1, 1), "HVAC supplier, Chicago", "{v} school",
     "The school is running on one pump going into winter.", ["AOG"], VILLAGES),
    ("Store restock: dry goods", (200, 420), (4, 8), "Grocery wholesaler, Seattle", "{v} store",
     "The last barge has gone; anything else comes by air.", [], VILLAGES),
    ("Snowmachine track and parts", (90, 160), (1, 3), "Powersports dealer, Minneapolis", "{v} resident (store will call)",
     "Freeze-up is coming and this is how people travel all winter.", [], VILLAGES + ["PABE"]),
    ("Generator alternator", (180, 260), (1, 1), "Engine parts distributor", "{v} power plant",
     "A spare for the winter so one failure doesn't put the town in the dark.", ["HEA"], HUBS),
    ("Marine diesel injectors", (40, 80), (1, 2), "Engine parts distributor", "{v} boat yard",
     "Gets a tender back in the water before freeze-up.", ["AOG"], FISHING),
    ("Election equipment, sealed", (30, 50), (1, 1), "Division of Elections", "{v} election board",
     "Replacement tabulator. Chain of custody: hand to the named official only.", ["SEC"], ["PAMC", "PADL", "PABE", "PAGA"]),
    ("Radio-collar telemetry kit", (35, 70), (1, 2), "Wildlife electronics maker, Minnesota", "Wildlife survey team, {v}",
     "For the caribou count before the snow.", [], ["PAMC", "PALJ", "PAGA", "PABE"]),
]


# ---------------------------------------------------------------- the other gateways (November 2026)
# PAC lands at each of these; PRA takes the freight on to its strips in that region. The strips are where PRA's legs
# go (pra-site src/legs.json): straight from the gateway, by truck to PRA's base first (Boise to McCall), or with a
# PRA hop on the way (Port Moresby to Mount Hagen, then on). Strips PAC flies to itself are left out (Heraklion).
GREEK = {"LGSO": "Syros", "LGPL": "Astypalaia", "LGIK": "Ikaria", "LGML": "Milos", "LGNX": "Naxos", "LGSR": "Santorini",
         "LGKC": "Kythira", "LGLE": "Leros"}
PNG = {"AYMH": "Mount Hagen", "AYKM": "Kerema", "AYGN": "Alotau", "AYGA": "Goroka", "AYTA": "Tari", "AYNZ": "Nadzab (Lae)",
       "AYWK": "Wewak", "AYKI": "Kiunga", "AYMD": "Madang", "AYMN": "Mendi"}
IDAHO = {"KSMN": "Salmon", "KSUN": "Hailey (Sun Valley)", "3U2": "Johnson Creek", "U60": "Big Creek", "U79": "Chamberlain Basin",
         "2U7": "Stanley", "KMSO": "Missoula"}
ICELAND = {"BIIS": "Ísafjörður", "BIGJ": "Gjögur", "BIGR": "Grímsey", "BIVM": "Vestmannaeyjar", "BIHN": "Höfn", "BIVO": "Vopnafjörður"}

REGION_FREIGHT = {
    "LGAV": [
        ("Pharmacy order, between ferries", (30, 70), (1, 3), "Pharmaceutical wholesaler, Athens", "{v} pharmacy",
         "The ferry was cancelled in the meltemi; this can't wait for the next one.", ["PIL"], None),
        ("Desalination plant membranes", (120, 220), (2, 4), "Water treatment supplier, Milan", "{v} water plant",
         "Summer visitors double the water demand. The plant is down to one line.", ["AOG"], ["LGPL", "LGIK", "LGKC", "LGLE", "LGSO"]),
        ("Health-centre supplies", (60, 140), (2, 4), "Medical distributor, Liège", "{v} health centre",
         "Monthly order for the island doctor.", ["PIL"], None),
        ("Fishing boat engine parts", (40, 90), (1, 2), "Marine engine dealer, Piraeus", "{v} harbour",
         "The boat is tied up until the injectors arrive.", ["AOG"], ["LGPL", "LGIK", "LGKC", "LGLE"]),
        ("School tablets and books", (80, 160), (2, 4), "Education supplier, Liège", "{v} school", "For the new term.", [], None),
    ],
    "AYPY": [
        ("Malaria test kits and medicines", (40, 110), (1, 3), "Medical supplies wholesaler, Brisbane", "{v} health centre",
         "The rainy season is starting and the clinic is almost out.", ["PIL"], None),
        ("Vaccines, cold-chain box", (20, 45), (1, 1), "Pharmaceutical distributor, Brisbane", "{v} health centre",
         "Must stay 2–8 °C. Hand to the nurse in charge.", ["PIL", "COL"], None),
        ("Coffee pulper spare parts", (60, 140), (1, 3), "Agricultural machinery, Cairns", "{v} coffee growers' cooperative",
         "The harvest is coming in and the pulper is down.", ["AOG"], ["AYMH", "AYGA", "AYMN", "AYTA"]),
        ("Solar power kit", (120, 220), (2, 4), "Solar supplier, Brisbane", "{v} school",
         "Lights and a fridge for the school's science room.", [], None),
        ("School exercise books", (100, 200), (3, 6), "Education supplier, Cairns", "{v} school", "Next term's books.", [], None),
    ],
    "KBOI": [
        ("Ranger station radio repeater", (30, 60), (1, 2), "Radio supplier, Cincinnati", "{v} ranger station",
         "The station's repeater failed; the trail crews have no radio cover.", ["AOG"], ["U60", "U79", "3U2", "2U7"]),
        ("Trail crew chainsaw parts", (40, 90), (1, 3), "Outdoor power dealer, Cincinnati", "Trail crew, {v}",
         "Spring blowdown has closed the trails.", [], ["U60", "U79", "3U2", "2U7"]),
        ("Raft repair kits and pumps", (60, 140), (2, 4), "River gear maker, Ohio", "{v} outfitters",
         "Season opens next week.", [], ["KSMN", "3U2", "2U7"]),
        ("Wildfire pump parts", (50, 120), (1, 3), "Fire equipment supplier, Cincinnati", "{v} fire crew",
         "Fire season: the crew's pump is down to one engine.", ["AOG"], ["KSMN", "KMSO", "U79"]),
        ("Lodge groceries", (150, 300), (3, 6), "Grocery wholesaler, Boise", "{v} lodge", "For the season's first guests.", [], ["3U2", "U60", "KSUN"]),
    ],
    "BIKF": [
        ("Fish-plant conveyor parts", (60, 160), (1, 3), "Food machinery maker, Copenhagen", "{v} fish plant",
         "The line is running slow until the parts arrive.", ["AOG"], ["BIIS", "BIVM", "BIHN", "BIVO", "BIGR"]),
        ("Hospital supplies", (60, 140), (2, 4), "Medical distributor, Boston", "{v} health centre",
         "Monthly order: the mountain road is closed.", ["PIL"], None),
        ("Harbour crane hydraulic seals", (30, 70), (1, 2), "Hydraulics supplier, London", "{v} harbour",
         "The crane can't lift until it's fixed.", ["AOG"], ["BIIS", "BIVM", "BIHN", "BIGR", "BIVO"]),
        ("Store restock: dry goods", (150, 320), (3, 6), "Grocery wholesaler, New York", "{v} store",
         "The road has been closed by snow all week.", [], ["BIGJ", "BIGR", "BIVO", "BIIS"]),
        ("Seabird research tags", (15, 35), (1, 1), "Research supplier, Boston", "Seabird survey team, {v}",
         "For the summer puffin count.", [], ["BIGR", "BIVM"]),
    ],
}
for _rows in REGION_FREIGHT.values():
    assert all(len(r) == 8 for r in _rows)

GATEWAYS = {
    "PANC": {"name": "Anchorage", "region": "Alaska", "strips": PRA_STRIPS},
    "LGAV": {"name": "Athens", "region": "Greek Islands", "strips": GREEK},
    "AYPY": {"name": "Port Moresby", "region": "Papua New Guinea", "strips": PNG},
    "KBOI": {"name": "Boise", "region": "Idaho Backcountry", "strips": IDAHO},
    "BIKF": {"name": "Keflavík", "region": "Iceland", "strips": ICELAND},
}


def strip_name(dest):
    return next((g["strips"][dest] for g in GATEWAYS.values() if dest in g["strips"]), dest)


def init(ctx):
    C.update(ctx)


def migrate(con):
    cols = {r[1] for r in con.execute("PRAGMA table_info(pilots)")}
    if cols and "pra" not in cols:
        con.execute("ALTER TABLE pilots ADD COLUMN pra INTEGER DEFAULT 0")  # cleared to fly for Pagani Remote Aviation


# ---------------------------------------------------------------- village freight on flights into Anchorage
def onward_cargo(seed, payload_lbs=None, gateway=GATEWAY):
    """2–5 pieces, about 150–1,000 lb in all, for PRA strips beyond this gateway. Deterministic for a seed so
    reprints match (Anchorage keeps the seed it always had)."""
    if gateway not in GATEWAYS:
        return []
    rng = random.Random(f"{seed}|pra-onward" if gateway == GATEWAY else f"{seed}|pra-onward|{gateway}")
    strips = GATEWAYS[gateway]["strips"]
    catalog = VILLAGE_FREIGHT if gateway == GATEWAY else [r[:7] + (r[7] or sorted(strips),) for r in REGION_FREIGHT[gateway]]
    picks = rng.sample(catalog, rng.randint(2, min(4, len(catalog))))
    out, total = [], 0
    for i, (desc, lb, pcs, shipper, consignee, why, shc, where) in enumerate(picks):
        w = rng.randint(*lb) // 5 * 5
        if total + w > 1000:
            continue
        dest = rng.choice(where)
        total += w
        out.append({"ref": f"PRA-{rng.randrange(10000, 99999)}-{i + 1}", "desc": desc, "lb": w, "pcs": rng.randint(*pcs),
                    "dest": dest, "dest_name": strips[dest], "shipper": shipper, "consignee": consignee.format(v=strips[dest]),
                    "why": why, "shc": list(shc)})
    return out


# ---------------------------------------------------------------- freight for other Interline members
# Members publish on the Bridge where they take freight on from (gateways) and to (their airports). PAC flights into
# one of those gateways carry a little freight for that member's airports, handed over like PRA's (bridge.py).
PARTNERS = {"members": [], "at": 0}       # filled by bridge.py from the Bridge's /api/public/networks
PARTNER_SNAPSHOT = ContextVar("partner_snapshot", default=None)
NOT_PARTNERS = {"PAC", "PRA"}             # PAC itself, and PRA (its freight is the village freight above)

PARTNER_FREIGHT = [   # (contents, lb range, pieces, shipper, consignee, note, shc)
    ("Medical supplies, boxed", (40, 220), (2, 8), "Regional medical distributor", "{v} clinic", "Restock for the clinic's next month.", ("GEN",)),
    ("Vaccines, insulated shipper", (20, 60), (1, 2), "Pharmaceutical wholesaler", "{v} health center", "Must stay 2–8 °C.", ("PIL", "COL")),
    ("Aircraft spares, crated", (60, 400), (1, 3), "Parts distributor", "Maintenance shop, {v}", "An aircraft is waiting on these.", ("AOG",)),
    ("E-commerce parcels", (150, 600), (6, 30), "Online retailer fulfilment center", "Delivery depot, {v}", "Next-day promise to the customer.", ("GEN",)),
    ("Mail sacks", (100, 500), (4, 20), "Postal sorting center", "Post office, {v}", "Regular mail run.", ("MAL",)),
    ("Machine parts, palletized", (200, 800), (1, 4), "Industrial supplier", "Plant engineering, {v}", "Scheduled maintenance part.", ("GEN",)),
    ("Fresh seafood, iced", (150, 500), (4, 12), "Seafood exporter", "Fish market, {v}", "Perishable: fly it today.", ("PER", "PES")),
    ("Electronics, high value", (40, 200), (2, 6), "Electronics distributor", "Retail store, {v}", "Keep secure and signed for.", ("VAL",)),
    ("Spare tires and wheel assemblies", (120, 450), (2, 8), "Tire distributor", "Ground equipment shop, {v}", "Ground equipment is down without them.", ("GEN",)),
    ("Lab samples, chilled", (10, 40), (1, 3), "Hospital laboratory", "Reference lab, {v}", "Results are waiting on these.", ("PIL", "COL")),
]


@contextmanager
def partner_snapshot(members):
    token = PARTNER_SNAPSHOT.set(members)
    try:
        yield
    finally:
        PARTNER_SNAPSHOT.reset(token)


def partners_at(gateway):
    """Members (not PAC or PRA) that take freight on from this gateway, with the airports they fly on to."""
    out = []
    snapshot = PARTNER_SNAPSHOT.get()
    for m in (PARTNERS["members"] if snapshot is None else snapshot):
        if m.get("code") in NOT_PARTNERS:
            continue
        dests = ((m.get("gateways") or {}).get(gateway))
        if dests:          # a member must name its airports: PAC never guesses another airline's routes
            out.append({"code": m["code"], "name": m.get("name") or m["code"], "dests": [x for x in dests if x != gateway]})
    return [p for p in out if p["dests"]]


def partner_cargo(seed, gateway, airport_name=None):
    """1–2 pieces (up to about 800 lb) for each member that flies on from this gateway, to that member's airports."""
    out = []
    for p in partners_at(gateway):
        rng = random.Random(f"{seed}|interline|{gateway}|{p['code']}")
        total = 0
        for i, (desc, lb, pcs, shipper, consignee, why, shc) in enumerate(rng.sample(PARTNER_FREIGHT, rng.randint(1, 2))):
            w = rng.randint(*lb) // 5 * 5
            if total + w > 800:
                continue
            total += w
            dest = rng.choice(p["dests"])
            name = (airport_name(dest) if airport_name else None) or dest
            out.append({"ref": f"IL-{p['code']}-{rng.randrange(10000, 99999)}-{i + 1}", "desc": desc, "lb": w, "pcs": rng.randint(*pcs),
                        "dest": dest, "dest_name": name, "shipper": shipper, "consignee": consignee.format(v=name), "why": why,
                        "shc": list(shc), "partner": p["code"], "partner_name": p["name"]})
    return out


def add_onward(d, booking):
    """Called from dispatch.generate: PAC flights into a gateway carry freight for PRA's strips beyond it, and for any
    other Interline member that flies on from there."""
    m = booking.get("mission") or {}
    gw = (d.get("destination") or {}).get("icao")
    if d.get("ferry") or m.get("contract") or not d.get("positions") or m.get("training"):
        return d
    if not PARTNERS.get("at"):
        try:
            import bridge
            bridge.load_partners()      # first dispatch since start: members' networks from the last Bridge sync
        except Exception:
            pass
    # the load sheet's own seed when there is one, so the pieces on the preliminary load sheet are the ones the release carries
    seed = f"{d['flight']}|{booking.get('manifest_seed') or booking.get('requested_at')}"
    items = (onward_cargo(seed, gateway=gw) if gw in GATEWAYS else []) + partner_cargo(seed, gw, C.get("airport_name"))
    if not items:
        return d
    pos = d["positions"][-1]
    for it in items:
        it["pos"], it["awb"] = pos["pos"], pos["awb"]   # consolidated in the last unit loaded
    d["onward"] = items
    return d


# ---------------------------------------------------------------- the feed
_cache = {"t": 0, "data": None}


def _key():
    s = C["settings"]()
    k = (s.get("group_feed_key") or "").strip()
    if not k:
        k = secrets.token_urlsafe(24)
        s["group_feed_key"] = k
        C["save_settings"](s)
    return k


def _cors(resp):
    resp.headers["Access-Control-Allow-Origin"] = "*"
    resp.headers["Access-Control-Allow-Headers"] = "X-Group-Key"
    resp.headers["Access-Control-Allow-Methods"] = "GET, OPTIONS"
    resp.headers["Access-Control-Max-Age"] = "600"
    resp.headers["Cache-Control"] = "no-store"
    return resp


def _date(ts):
    return dt.datetime.fromtimestamp(ts or 0, dt.timezone.utc).strftime("%Y-%m-%d") if ts else None


def _fleet_name(code):
    f = C["FLEET"].get(code) or {}
    return f.get("short") or f.get("name") or code


def _base_url():
    """This site's address as the outside world sees it (Caddy terminates HTTPS in front of waitress)."""
    url = ((C["site"]().get("public_url") if C.get("site") else "") or request.host_url).rstrip("/")
    host = request.host.split(":")[0]
    if url.startswith("http://") and host not in ("localhost", "127.0.0.1"):
        url = "https://" + url[len("http://"):]
    return url


CLASSIC_DIVISIONS = ("PAC Heritage", "PAC Regional")   # the classics' division; "PAC Regional" was its name before November 2026


def _divisions(row, flown_types):
    divs = ["PAC"]
    classics = {k for k, v in C["FLEET"].items() if (v.get("division") or "") in CLASSIC_DIVISIONS}
    if flown_types & classics:
        divs.append("PAC Heritage")
    if row.get("pra"):
        divs.append("PRA")
    return divs


def gateway_handoffs(con, since, partners=False):
    """Accepted PAC flights into a gateway since `since` and the freight each carried on for PRA. With partners=True
    (the Bridge), also flights into other members' gateways and the freight for those members."""
    out = []
    gws = set(GATEWAYS) | ({g for m in PARTNERS.get("members") or [] if m.get("code") not in NOT_PARTNERS for g in (m.get("gateways") or {})} if partners else set())
    marks = ",".join("?" * len(gws))
    for r in con.execute(f"""SELECT id, filed_at, flight_number, aircraft, registration, airframe, dep, arr, pilot_id, detail FROM pireps
                            WHERE demo=0 AND review_status='Accepted' AND arr IN ({marks}) AND filed_at>=? ORDER BY filed_at DESC""",
                         (*gws, since)):
        d = json.loads(r["detail"] or "{}")
        disp = d.get("dispatch") or {}
        if disp.get("operator") or disp.get("ferry"):
            continue  # partner crew hires and ferries carry nothing for PRA
        cargo = disp.get("onward")
        if cargo is None:  # booked before village freight existed (Anchorage only): same pieces every time for this PIREP
            cargo = onward_cargo(f"pirep-{r['id']}") if r["arr"] == GATEWAY else []
        if not partners:
            cargo = [c for c in cargo if not c.get("partner")]     # PRA's feed: only PRA's freight
        if not cargo:
            continue
        out.append({
            "id": f"PAC-PIREP-{r['id']}", "pirep_id": r["id"], "gateway": r["arr"], "flight": r["flight_number"], "pilot": r["pilot_id"],
            "aircraft": _fleet_name(r["aircraft"]), "reg": r["airframe"] or r["registration"] or "", "from": r["dep"],
            "arrived": dt.datetime.fromtimestamp(r["filed_at"], dt.timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
            "cargo": [{k: c.get(k) for k in ("ref", "desc", "lb", "pcs", "dest", "dest_name", "shipper", "consignee", "why", "shc", "partner", "partner_name")
                       if k not in ("dest_name", "partner", "partner_name") or (partners and c.get(k))} for c in cargo],
        })
    if not partners:
        rows = con.execute("""SELECT h.*,p.pilot_id,COALESCE(p.dep,o.dep) AS dep,COALESCE(p.aircraft,o.aircraft) AS type,
                    COALESCE(p.airframe,p.registration,o.registration) AS tail
            FROM bridge_handoffs h LEFT JOIN pireps p ON p.id=h.pirep_id LEFT JOIN otto_flights o ON o.id=h.otto_id
            WHERE h.partner='PRA' AND h.state='published' AND h.arrived_at>=? ORDER BY h.arrived_at DESC""", (since,))
        for row in rows:
            piece = json.loads(row["piece"])
            out.append({"id": "PAC-" + row["ref"], "pirep_id": row["pirep_id"], "gateway": piece["gateway"],
                        "flight": piece["arrived_flight"], "pilot": "PAC OTTO" if row["otto_id"] else row["pilot_id"],
                        "aircraft": _fleet_name(row["type"]), "reg": row["tail"] or "", "from": row["dep"],
                        "arrived": dt.datetime.fromtimestamp(row["arrived_at"], dt.timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
                        "cargo": [{**{key: piece.get(key) for key in ("ref", "lb", "pcs", "dest", "shipper", "consignee", "shc")},
                                   "desc": piece["description"], "why": piece["note"]}]})
        out.sort(key=lambda row: row["arrived"], reverse=True)
    return out


def build_feed():
    con = C["db"]()
    try:
        pilots = [dict(r) for r in con.execute("SELECT id, name, hub, status, joined, pra FROM pilots ORDER BY id")]
        out_pilots = []
        for p in pilots:
            if (p.get("status") or "Active") in ("Inactive", "Removed", "Suspended"):
                continue
            rows = [dict(r) for r in con.execute(
                """SELECT filed_at, flight_number, dep, arr, aircraft, block_min, landing_rate FROM pireps
                   WHERE pilot_id=? AND demo=0 AND review_status='Accepted' ORDER BY filed_at DESC""", (p["id"],))]
            car = C["career"](p["id"], con)
            types = {r["aircraft"] for r in rows if r["aircraft"]}
            rates = [r["landing_rate"] for r in rows if r["landing_rate"] is not None]
            out_pilots.append({
                "callsign": p["id"], "name": p["name"], "rank": car["rank"], "base": p.get("hub") or "",
                "status": "leave" if p.get("status") == "On leave" else "active", "joined": _date(p.get("joined")),
                "hours": car["pac_hours"], "flights": car["flights"],
                "landing_avg": round(sum(rates) / len(rates)) if rates else None,
                "divisions": _divisions(p, types),
                "types": sorted({_fleet_name(t) for t in types}),
                "recent": [{"date": _date(r["filed_at"]), "flight": r["flight_number"], "from": r["dep"], "to": r["arr"],
                            "aircraft": _fleet_name(r["aircraft"]), "block_min": round(r["block_min"] or 0),
                            "landing": round(r["landing_rate"]) if r["landing_rate"] is not None else None} for r in rows[:RECENT_N]],
            })
        handoffs = gateway_handoffs(con, time.time() - HANDOFF_DAYS * 86400)
    finally:
        con.close()
    return {"airline": {"code": "PAC", "name": "Pagani Air Cargo", "site": _base_url()},
            "generated": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
            "version": 1, "pilots": out_pilots, "handoffs": [{k: v for k, v in h.items() if k != "pirep_id"} for h in handoffs]}


def _refuse():
    """None when the caller may read the group feeds, otherwise the refusal to send."""
    s = C["settings"]()
    if not s.get("group_feed_enabled"):
        return _cors(jsonify({"error": "The group feed is switched off (Staff › Site and rules › Pagani Aviation Group)."})), 404
    given = request.headers.get("X-Group-Key") or ""
    if not given or not hmac.compare_digest(given.encode(), _key().encode()):
        return _cors(jsonify({"error": "Wrong or missing group key."})), 403
    return None


@bp.route(FEED_PATH, methods=["GET", "OPTIONS"])
def feed():
    if request.method == "OPTIONS":
        return _cors(jsonify({}))
    if (no := _refuse()):
        return no
    now = time.time()
    if not _cache["data"] or now - _cache["t"] > FEED_CACHE_S:
        _cache.update(t=now, data=build_feed())
    return _cors(jsonify(_cache["data"]))


@bp.route(METAR_PATH, methods=["GET", "OPTIONS"])
def metar():
    """Current METARs for PRA's go/no-go. aviationweather.gov can't be read from a browser on another site (no CORS),
    so PRA asks through PAC, which already reads it for its own briefings (cached for a few minutes in weather.py)."""
    if request.method == "OPTIONS":
        return _cors(jsonify({}))
    if (no := _refuse()):
        return no
    import weather
    ids = [i for i in (request.args.get("ids") or "").upper().split(",") if i][:METAR_MAX]
    if not ids:
        return _cors(jsonify({"error": "Ask for at least one station, e.g. ?ids=PAMR,PATK"})), 400
    try:
        got = weather.metars(ids)
    except weather.WeatherError as e:
        return _cors(jsonify({"error": str(e)})), 502
    return _cors(jsonify({"metars": {k: v["raw"] for k, v in got.items()},
                          "fetched": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")}))


# ---------------------------------------------------------------- staff
@bp.get("/api/staff/group")
def staff_group():
    import auth
    s = C["settings"]()
    # _key() creates and saves a new credential. Observation must leave the
    # airline configuration untouched when no key has been provisioned.
    key = _key() if auth.is_staff() else ""
    return jsonify({"enabled": bool(s.get("group_feed_enabled")), "key": key,
                    "key_configured": bool(s.get("group_feed_key") or key), "url": _base_url() + FEED_PATH,
                    "hub_url": s.get("group_hub_url") or ""})


@bp.post("/api/staff/group")
def staff_group_save():
    b = request.json or {}
    s = C["settings"]()
    if "enabled" in b:
        s["group_feed_enabled"] = bool(b["enabled"])
    if "hub_url" in b:
        s["group_hub_url"] = str(b["hub_url"] or "").strip()[:200]
    if b.get("new_key"):
        s["group_feed_key"] = secrets.token_urlsafe(24)
    C["save_settings"](s)
    _cache.update(t=0, data=None)
    return staff_group()


def clear_cache():
    _cache.update(t=0, data=None)


# ---------------------------------------------------------------- "Fly for PRA": a signed pass for current PAC pilots
# A PAC pilot presses the button on their Career page and lands on PRA already vouched for, without applying.
# The pass is short-lived and signed with a secret PAC and PRA share (PRA keeps it as the Worker secret
# PAC_PASS_SECRET). It travels in the address's #fragment, which browsers never send to a server's logs.
PASS_TTL_S = 600
PASS_OK_STATUS = ("Active", "On leave")


def _b64(b):
    import base64
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _pass_secret():
    s = C["settings"]()
    k = (s.get("pra_pass_secret") or "").strip()
    if not k:
        k = secrets.token_urlsafe(32)
        s["pra_pass_secret"] = k
        C["save_settings"](s)
    return k


def _pra_url():
    return ((C["settings"]().get("pra_url") or "").strip() or "https://pra.pac-va.com").rstrip("/")


def pass_eligibility(pid):
    """(eligible, reason) for a PAC pilot asking for a PRA pass."""
    con = C["db"]()
    try:
        row = con.execute("SELECT status, checkride FROM pilots WHERE id=?", (pid,)).fetchone()
    finally:
        con.close()
    if not row:
        return False, "Sign in with your PAC pilot account first."
    if (row["status"] or "Active") not in PASS_OK_STATUS:
        return False, "Only current PAC pilots can fly for PRA this way."
    if (row["checkride"] or "") != "Passed":
        return False, "Pass your PAC checkride first, then you can fly for PRA too."
    return True, ""


def make_pass(pid, now=None):
    now = int(now or time.time())
    car = C["career"](pid, None) if C.get("career") else {}
    con = C["db"]()
    try:
        name = (con.execute("SELECT name FROM pilots WHERE id=?", (pid,)).fetchone() or {"name": ""})["name"]
    finally:
        con.close()
    body = {"v": 1, "iss": "PAC", "sub": pid, "name": name, "rank": car.get("rank", ""), "hours": car.get("pac_hours", 0),
            "iat": now, "exp": now + PASS_TTL_S, "jti": secrets.token_urlsafe(12)}
    payload = _b64(json.dumps(body, separators=(",", ":")).encode())
    sig = _b64(hmac.new(_pass_secret().encode(), payload.encode(), "sha256").digest())
    return f"{payload}.{sig}", body


@bp.get("/api/pra/pass")
def pra_pass_info():
    s = C["settings"]()
    if not s.get("pra_pass_enabled"):
        return jsonify({"enabled": False})
    import auth
    me = auth.current() or {}
    ok, why = pass_eligibility(me.get("id"))
    return jsonify({"enabled": True, "pra_url": _pra_url(), "eligible": ok, "why": why})


@bp.post("/api/pra/pass")
def pra_pass_issue():
    if not C["settings"]().get("pra_pass_enabled"):
        return jsonify({"error": "Flying for PRA isn't open yet."}), 404
    import auth
    me = auth.current() or {}
    ok, why = pass_eligibility(me.get("id"))
    if not ok:
        return jsonify({"error": why}), 403
    token, body = make_pass(me["id"])
    return jsonify({"link": f"{_pra_url()}/join#pass={token}", "expires": body["exp"]})


@bp.get("/api/staff/pra-pass")
def staff_pra_pass():
    import auth
    s = C["settings"]()
    secret = _pass_secret() if auth.is_staff() else ""
    return jsonify({"enabled": bool(s.get("pra_pass_enabled")), "pra_url": _pra_url(), "secret": secret,
                    "secret_configured": bool(s.get("pra_pass_secret") or secret)})


@bp.post("/api/staff/pra-pass")
def staff_pra_pass_save():
    b = request.json or {}
    s = C["settings"]()
    if "enabled" in b:
        s["pra_pass_enabled"] = bool(b["enabled"])
    if "pra_url" in b:
        u = str(b["pra_url"] or "").strip().rstrip("/")[:200]
        if u and not u.startswith("https://"):
            return jsonify({"error": "PRA's address must start with https://"}), 400
        s["pra_url"] = u
    if b.get("new_secret"):
        s["pra_pass_secret"] = secrets.token_urlsafe(32)
    C["save_settings"](s)
    return staff_pra_pass()
