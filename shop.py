"""The PAC shop: pilots spend their wallet earnings on patches, crew-badge frames, jumpseat passes, aircraft
repositions and naming rights for an airframe. Every purchase is a wallet transaction of kind 'shop'."""
from contextlib import closing
from functools import lru_cache
import hashlib
import json
import logging
import math
from pathlib import Path
import re
import sqlite3
import time

import acmi_fleet
import aircraft_turnaround

from flask import Blueprint, current_app, jsonify, request
from itsdangerous import BadData, URLSafeSerializer
from uuid import uuid4

import auth
import airspace_policy
import conflict_zones
import heavy_check
import maintenance as mx
import maintenance_planning
import economics
import aircraft_performance
import ferry_routes
import fuel_pricing
import technical_stops
import system_flights

import va
import shop_catalogue as store
import shop_art

bp = Blueprint("shop", __name__)
log = logging.getLogger(__name__)

# Patches show on the pilot's profile and crew badge. Prices are in wallet dollars: a typical flight pays a few
# hundred to a few thousand, so a patch is a few flights and gold is a real goal.
PATCHES = {
    "night_cargo": {"name": "Night Cargo", "price": 3000, "colour": "#1d2a4a", "accent": "#f2c94c", "mark": "moon",
                    "blurb": "For the pilots who fly while the world sleeps."},
    "relief_wings": {"name": "Relief Wings", "price": 3000, "colour": "#0f5132", "accent": "#ffffff", "mark": "cross",
                     "blurb": "Humanitarian flying: medicine, shelter and relief, on time."},
    "heavy_metal": {"name": "Heavy Metal", "price": 5000, "colour": "#3a3a3a", "accent": "#c0c0c0", "mark": "jet",
                    "blurb": "Widebody freighters and the people who fly them."},
    "polar_route": {"name": "Polar Route", "price": 5000, "colour": "#0b4f6c", "accent": "#bfe9ff", "mark": "star",
                    "blurb": "Over the top: Anchorage and the long way round."},
    "cincinnati_hub": {"name": "CVG Hub Crew", "price": 4000, "colour": "#c80000", "accent": "#ffffff", "mark": "hub",
                       "blurb": "Home base pride: Cincinnati/Northern Kentucky."},
    "founders_era": {"name": "Founders' Era 2026", "price": 10000, "colour": "#111111", "accent": "#d4af37", "mark": "crown",
                     "until": "2026-12-31", "blurb": "Only on sale during PAC's first year. Never sold again."},
}
PATCHES.update({'miami_ramp': {'name': 'Miami Ramp Crew', 'price': 1500, 'colour': '#087e8b', 'accent': '#ffe7a8', 'mark': 'palm', 'blurb': 'Sunshine, salt air and cargo out of Miami.'}, 'anchorage_crew': {'name': 'Anchorage Crew', 'price': 2000, 'colour': '#173c50', 'accent': '#c5f6ec', 'mark': 'mountain', 'blurb': 'Northern skies and the Anchorage cargo crossroads.'}, 'milan_cargo': {'name': 'Milan Cargo Club', 'price': 2000, 'colour': '#174b36', 'accent': '#f1e6ce', 'mark': 'hub', 'blurb': 'Italian roots and freight through Malpensa.'}, 'island_hopper': {'name': 'Island Hopper', 'price': 1800, 'colour': '#164d83', 'accent': '#ffe087', 'mark': 'palm', 'blurb': 'A little Caribbean color for your crew badge.'}, 'classic_trijet': {'name': 'Classic Trijet', 'price': 2500, 'colour': '#73372e', 'accent': '#f4d49a', 'mark': 'jet', 'blurb': 'Three engines and a soft spot for classic freighters.'}, 'cargo_express': {'name': 'Cargo Express', 'price': 2200, 'colour': '#3c295d', 'accent': '#eacfff', 'mark': 'box', 'blurb': 'For the crew who keep freight moving.'}, 'ocean_crossing': {'name': 'Ocean Crossing', 'price': 3000, 'colour': '#172f50', 'accent': '#91d5ef', 'mark': 'waves', 'blurb': 'Open water, distant shores and long-haul cargo.'}, 'dawn_patrol': {'name': 'Dawn Patrol', 'price': 1800, 'colour': '#682c4e', 'accent': '#ffce82', 'mark': 'sun', 'blurb': 'First light on the ramp. Another day carrying cargo.'}})

# Frames go round the profile photo and the crew badge. A pilot owns any number and wears one.
FRAMES = {
    "red_stripe": {"name": "PAC Red Stripe", "price": 4000, "blurb": "The livery cheatline, round your crew badge."},
    "carbon": {"name": "Carbon", "price": 6000, "blurb": "Dark, woven and understated."},
    "silver": {"name": "Silver", "price": 12000, "blurb": "Brushed metal for the seasoned crew member."},
    "gold": {"name": "Gold", "price": 25000, "blurb": "For the pilots who've flown a lot of freight."},
}
# Passes: things that bend PAC's rules a little, priced so they stay special.
PERKS = {
    "ferry_discount_pass": {"name": "Ferry discount pass", "price": 20, "max": 3, "icon": "🎟️", "blurb": "25% off one paid aircraft reposition. Applied automatically; used only on success. No expiry. Hold up to three. Example: a $300 ferry becomes $225; including this $20 pass, you save $55. Free checkride travel needs no pass."},
    "jumpseat_pass": {"name": "Jumpseat pass", "price": 300, "max": 5, "icon": "🎫",
                      "blurb": "One free trip to any airport, used from the Jumpseat window. Hold up to five."},
    "hard_landing_pass": {"name": "Hard landing pass", "price": 10000, "max": 3, "icon": "🛬",
                          "blurb": "Turns one of your PIREPs held or rejected only for its landing (hard, bounced, high G or a low "
                                   "score) into an accepted, paid flight. Within 14 days of filing. Hold up to three."},
}
# Timed passes: active for a number of days from purchase; buying again adds the days on.
TIMED = {
    "fleet_pass_7": {"name": "Fleet pass · 7 days", "price": 1500, "days": 7, "icon": "🗝️",
                     "blurb": "Fly any PAC aircraft for a week, whatever your rank or type ratings. Your line checkride still comes first."},
    "fleet_pass_30": {"name": "Fleet pass · 30 days", "price": 5000, "days": 30, "icon": "🗝️",
                      "blurb": "A month of any aircraft in the fleet, from the 727 to the 747-8F, without the type ratings."},
}
# Pilot gear: each piece adds a percentage to the pay of every flight you file while it lasts (all gear together tops out at
# GEAR_CAP). Prices are a few flights for the small things and a real goal for the big ones.
GEAR = {
    "logbook_set": {"name": "Leather logbook & pen", "price": 1000, "bonus": 1, "days": 90, "icon": "📔",
                    "blurb": "Every hour in neat ink. +1% flight pay for 90 days."},
    "flight_bag": {"name": "Captain's flight bag", "price": 2500, "bonus": 1, "days": 180, "icon": "💼",
                   "blurb": "Charts, headset, snacks and the spare pen. +1% flight pay for 180 days."},
    "efb_tablet": {"name": "EFB tablet", "price": 6000, "bonus": 2, "days": 180, "icon": "📱",
                   "blurb": "Charts, performance and the OFP on your kneeboard. +2% flight pay for 180 days."},
    "anr_headset": {"name": "ANR headset", "price": 8000, "bonus": 2, "days": 180, "icon": "🎧",
                    "blurb": "Active noise reduction for the long freight legs. +2% flight pay for 180 days."},
    "chronograph": {"name": "Pilot's chronograph", "price": 20000, "bonus": 3, "days": 230, "icon": "⌚",
                    "blurb": "Block out, block in, to the second. +3% flight pay for 230 days."},
    "crew_motorbike": {"name": "Crew motorbike", "price": 25000, "bonus": 3, "days": 180, "icon": "🏍️",
                       "blurb": "From the crew car park to the ramp in style. +3% flight pay for 180 days."},
    "hypercar": {"name": "Hypercar", "price": 250000, "bonus": 5, "days": 365, "icon": "🏎️",
                 "blurb": "Hand-built in Italy, much like the airline's name. +5% flight pay for a year."},
}
COLLECTIBLES = {'mug': {'name': 'Night shift mug', 'price': 250, 'art': 'mug', 'blurb': 'A little company for those early departures.'}, 'tag': {'name': 'PAC flight bag tag', 'price': 400, 'art': 'tag', 'blurb': 'A small piece of the ramp, wherever you go.'}, 'uld': {'name': 'Mini cargo container', 'price': 1200, 'art': 'uld', 'blurb': 'Your favorite freight, scaled down for the shelf.'}, 'model737': {'name': '737 freighter desk model', 'price': 3500, 'art': 'plane', 'blurb': 'The everyday workhorse in PAC red.'}, 'model727': {'name': '727 classics desk model', 'price': 3500, 'art': 'plane', 'blurb': 'Three engines. Plenty of character. A tribute to the classics.'}, 'pennant': {'name': 'CVG home base pennant', 'price': 750, 'art': 'pennant', 'blurb': 'A little hometown pride for your crew corner.'}, 'miami': {'name': 'Miami crew pennant', 'price': 750, 'art': 'pennant', 'blurb': 'Sunshine, palm trees and another load ready to go.'}, 'plaque': {'name': 'Cargo crew desk plaque', 'price': 2000, 'art': 'plaque', 'blurb': 'For the crew who keep things moving.'}}

GEAR_CAP = 10                                   # most extra pay all gear together can add, in per cent
REPOSITION = {"base": 100, "per_nm": 0.20}      # have a PAC aircraft ferried to you, no flying needed
NAMING_PRICE = 40000                            # name an airframe: shown wherever its registration is
NAME_RE = re.compile(r"^[A-Za-z0-9 '.\-&]{3,24}$")


def _db():
    return va.C["db"]()


def _enabled():
    return bool(va.C["settings"]().get("shop_enabled", True))


def init_db(con):
    con.execute("""CREATE TABLE IF NOT EXISTS shop_owned (pilot_id TEXT, item TEXT, qty INTEGER DEFAULT 1, bought REAL,
        PRIMARY KEY (pilot_id, item))""")
    if "expires" not in {r[1] for r in con.execute("PRAGMA table_info(shop_owned)")}:
        con.execute("ALTER TABLE shop_owned ADD COLUMN expires REAL")          # timed passes and gear
    cols = {r[1] for r in con.execute("PRAGMA table_info(airframes)")}
    if "name" not in cols:
        con.execute("ALTER TABLE airframes ADD COLUMN name TEXT")
        con.execute("ALTER TABLE airframes ADD COLUMN named_by TEXT")

    store.migrate(con, {
        "patch": PATCHES, "frame": FRAMES, "perk": PERKS, "timed": TIMED,
        "gear": GEAR, "collectible": COLLECTIBLES,
        "service": {
            "reposition": dict(REPOSITION, name="Aircraft reposition", icon="🛫",
                               blurb="Have a PAC aircraft ferried to you"),
            "naming": dict(price=NAMING_PRICE, name="Name a PAC aircraft", icon="🏷️",
                           blurb="It shows wherever the registration does, with your name beside it. "
                                 "Renaming one you named is free; staff can remove unsuitable names."),
        },
    })


def owned(pid, con=None):
    """What the pilot has: one-off items and passes by count, timed items only while they last."""
    con = con or _db()
    now = time.time()
    return {r["item"]: r["qty"] for r in con.execute("SELECT item, qty, expires FROM shop_owned WHERE pilot_id=? AND qty>0", (pid,))
            if not r["expires"] or r["expires"] > now}


def expiries(pid, con=None):
    con = con or _db()
    return {r["item"]: r["expires"] for r in con.execute("SELECT item, expires FROM shop_owned WHERE pilot_id=? AND expires>?",
                                                          (pid, time.time()))}


def gear_rates(pid, con):
    # Each renewal starts when the previous interval ends. The stock row
    # still gates expiry and permits old canonical fixture/import rows.
    now = time.time()
    return dict(con.execute("""
        SELECT o.item,json_extract(r.terms,'$.bonus')
        FROM shop_owned o JOIN shop_product d ON d.id=o.item AND d.kind='gear'
        JOIN shop_subject s ON s.pilot_id=o.pilot_id
        JOIN shop_revision r ON r.item=o.item AND r.revision=COALESCE((
            SELECT g.revision FROM shop_purchase g WHERE g.subject=s.subject AND g.item=o.item
            AND g.starts<=? AND (g.expires IS NULL OR g.expires>?)
            ORDER BY g.starts DESC LIMIT 1),1)
        WHERE o.pilot_id=? AND o.qty>0 AND (COALESCE(o.expires,0)=0 OR o.expires>?)""", (now, now, pid, now)))


def gear_bonus(pid):
    with closing(_db()) as con:
        return min(GEAR_CAP, sum(gear_rates(pid, con).values()))


def fleet_pass(pid, con=None):
    if con is None:
        with closing(_db()) as db:
            return fleet_pass(pid, db)
    return con.execute("""SELECT max(o.expires) FROM shop_owned o
        JOIN shop_product p ON p.id=o.item AND p.kind='timed'
        WHERE o.pilot_id=? AND o.qty>0 AND o.expires>?""", (pid, time.time())).fetchone()[0]


def pay_gear_bonus(pirep_id):
    """Called once a PIREP is paid: add the pilot's gear bonus on top of their flight pay and profit share."""
    with _db() as con:
        con.execute("BEGIN IMMEDIATE")
        r = con.execute("SELECT pilot_id, flight_number FROM pireps WHERE id=?", (pirep_id,)).fetchone()
        if not r or con.execute("SELECT 1 FROM wallet WHERE pirep_id=? AND kind='gear_bonus'", (pirep_id,)).fetchone():
            return
        pct = min(GEAR_CAP, sum(gear_rates(r["pilot_id"], con).values()))
        if not pct:
            return
        base = con.execute("SELECT COALESCE(SUM(amount),0) FROM wallet WHERE pirep_id=? AND kind IN ('flight_pay','profit_share')",
                           (pirep_id,)).fetchone()[0]
        extra = round(base * pct / 100, 2)
        if extra > 0:
            va.add_tx(r["pilot_id"], "gear_bonus", extra, f"Pilot gear bonus +{pct}% on {r['flight_number']}", pirep_id, con)


LANDING_FLAG = re.compile(r"^(Hard landing|Landing load|\d+ bounces|Score \d+ below)", re.I)
PASS_WINDOW_S = 14 * 86400


def landing_pass_eligible(pid, con=None):
    """The pilot's own recent PIREPs held or rejected only because of the landing."""
    con = con or _db()
    out = []
    for r in con.execute("""SELECT id, flight_number, dep, arr, filed_at, landing_rate, score, flags, review_status FROM pireps
            WHERE pilot_id=? AND demo=0 AND review_status IN ('Pending','Rejected') AND filed_at>? ORDER BY filed_at DESC""",
                         (pid, time.time() - PASS_WINDOW_S)):
        try:
            flags = json.loads(r["flags"] or "[]")
        except ValueError:
            flags = []
        if flags and all(LANDING_FLAG.match(str(f)) for f in flags):
            out.append({k: r[k] for k in ("id", "flight_number", "dep", "arr", "filed_at", "landing_rate", "score", "review_status")})
    return out


def use_landing_pass(pid, pirep_id):
    with _db() as con:
        con.execute("BEGIN IMMEDIATE")
        ok = {p["id"] for p in landing_pass_eligible(pid, con)}
        if pirep_id not in ok:
            raise ValueError("A hard landing pass works on your own PIREPs from the last 14 days that were held or rejected "
                             "only because of the landing.")
        if not consume_pass(con, pid, "hard_landing_pass"):
            raise ValueError("You don't have a hard landing pass. They're in the PAC shop.")
        con.execute("UPDATE pireps SET review_status='Accepted', review_note=?, reviewed_at=? WHERE id=?",
                    ("Accepted with a hard landing pass from the PAC shop.", time.time(), pirep_id))
    va.pay_pirep(pirep_id)
    return catalogue(pid)


def _prefs(pid, con):
    r = con.execute("SELECT prefs FROM pilots WHERE id=?", (pid,)).fetchone()
    try:
        p = json.loads((r and r["prefs"]) or "{}")
    except (ValueError, TypeError):
        p = {}
    return p if isinstance(p, dict) else {}


def flair(pid):
    """What a pilot wears: their patches and the frame they've chosen. Shown on their profile and crew badge."""
    try:
        with _db() as con:
            products = store.resolve(con)
            have = owned(pid, con)
            frame = _prefs(pid, con).get("frame")
            shelf = _shelf(pid, con, have, products["collectible"])
            import relief
            relief_patches = relief.patches(con, pid)
            featured = _featured_patches(pid, con, have, products["patch"], relief_patches)
    except Exception:
        return {"patches": [], "frame": None}
    frame_style = products["frame"][frame].get("style", frame) if frame in products["frame"] and frame in have else None
    patches = [{"id": k, **{x: v[x] for x in ("name", "colour", "accent", "mark", "blurb")}, **shop_art.projections(v)} for k, v in products["patch"].items() if k in have]
    available = {p["id"]: p for p in patches + relief_patches}
    return {"patches": [available[k] for k in featured], "patch_count": len(patches), "relief_patches": relief_patches,
            "frame": frame if frame_style else None, "frame_style": frame_style,
            "frame_art": shop_art.projections(products["frame"][frame]) if frame_style else {},
            "shelf": [{"id": k, **{x: products["collectible"][k][x] for x in ("name", "art", "price", "blurb")}, **shop_art.projections(products["collectible"][k])} for k in shelf]}


def catalogue(pid):
    import relief

    with closing(_db()) as con:
        con.execute("BEGIN")
        products = store.resolve(con)
        rates = gear_rates(pid, con)
        pass_counts = {effect: pass_count(con, pid, effect) for effect in store.PASS_LIMITS}
        fleet = fleet_pass(pid, con)
        have = owned(pid, con)
        frame = _prefs(pid, con).get("frame")
        shelf = _shelf(pid, con, have, products["collectible"])
        relief_patches = relief.patches(con, pid)
        featured = _featured_patches(pid, con, have, products["patch"], relief_patches)
        named = [dict(r) for r in con.execute("SELECT reg, type, name FROM airframes WHERE named_by=? AND name IS NOT NULL", (pid,))]
        balance = va.balance(pid, con)
        exp = expiries(pid, con)
        eligible = landing_pass_eligible(pid, con)
    now = time.time()
    for kind, group in products.items():
        for key, row in list(group.items()):
            if row["state"] != "active" and key not in have and kind != "service":
                del group[key]
    ferry = products["service"]["reposition"]
    naming = products["service"]["naming"]

    def entry(kind, k, v, **extra):
        return {"id": k, "kind": kind, "name": v["name"], "price": v["price"], "blurb": v["blurb"], "owned": have.get(k, 0),
                "revision": v["revision"], "on_sale": store.available(v, now), "start": v.get("start"), "end": v.get("end"), "until": v.get("until"), "icon": v.get("icon"), "expires": exp.get(k), **shop_art.projections(v), **extra}
    return {"enabled": _enabled(), "automatic_repositioning": va.C["settings"]().get("auto_ferry_enabled", True), "balance": balance,
            "collectibles": [entry("collectible", k, v, art=v["art"], displayed=k in shelf) for k,v in products["collectible"].items()],
            "shelf": shelf, "featured_patches": featured, "relief_patches": relief_patches,
            "patches": [entry("patch", k, v, colour=v["colour"], accent=v["accent"], mark=v["mark"]) for k, v in products["patch"].items()],
            "frames": [entry("frame", k, v, worn=frame == k, style=v.get("style", k)) for k, v in products["frame"].items()],
            "perks": [entry("perk", k, v, max=v["max"], effect=v.get("effect", k),
                            effect_full=pass_counts[v.get("effect", k)] >= store.PASS_LIMITS[v.get("effect", k)])
                      for k, v in products["perk"].items()],
            "timed": [entry("timed", k, v, days=v["days"]) for k, v in products["timed"].items()],
            "gear": [entry("gear", k, v, bonus=v["bonus"], active_bonus=rates.get(k), days=v["days"]) for k, v in products["gear"].items()],
            "gear_bonus": min(GEAR_CAP, sum(rates.values())), "gear_cap": GEAR_CAP, "fleet_pass": fleet, "landing_eligible": eligible,
            "reposition": {k: ferry[k] for k in ("base", "per_nm")}, "naming_price": naming["price"],
            "services": {key: {"name": row["name"], "blurb": row["blurb"], **shop_art.projections(row)}
                         for key, row in products["service"].items()},
            "naming_revision": naming["revision"], "naming_available": store.available(naming, now),
            "ferry_available": store.available(ferry, now), "named": named, "location": va.pilot_location(pid)}


def _charge(con, pid, price, what):
    bal = va.balance(pid, con)
    if bal < price:
        raise ValueError(f"{what} costs ${price:,} and your wallet has ${bal:,.0f}. A few more flights and it's yours.")
    va.add_tx(pid, "shop", -price, what, None, con)
    return con.execute("SELECT last_insert_rowid()").fetchone()[0]


def buy(pid, item_id, body=None):
    body = body or {}
    with closing(_db()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        owner, key, revision, done = store.confirmation(con, pid, item_id, body)
        if done:
            con.rollback()
            return catalogue(pid)
        if not _enabled():
            raise ValueError("The PAC shop is closed at the moment.")
        products = store.resolve(con, item_id)
        kind = next((k for k, rows in products.items() if item_id in rows), None)
        if not kind or kind == "service":
            raise ValueError("That isn't in the PAC shop.")
        item = products[kind][item_id]
        store.check(item, revision, body)
        now = time.time()
        start = end = None
        if kind in ("timed", "gear"):
            cur = con.execute("SELECT expires FROM shop_owned WHERE pilot_id=? AND item=?", (pid, item_id)).fetchone()
            start = max(now, (cur and cur[0]) or 0)
            end = start + item["days"] * 86400
        elif owned(pid, con).get(item_id, 0) >= item.get("max", 1):
            raise ValueError(f"You already hold the maximum quantity of {item['name']}.")
        if kind == "perk":
            effect = item.get("effect", item_id)
            if pass_count(con, pid, effect) >= store.PASS_LIMITS[effect]:
                raise ValueError("You already hold the maximum quantity of this pass effect.")
        wallet = _charge(con, pid, item["price"], f"PAC shop: {item['name']}")
        con.execute("""INSERT INTO shop_owned(pilot_id,item,qty,bought,expires) VALUES(?,?,1,?,?)
            ON CONFLICT(pilot_id,item) DO UPDATE SET
            qty=CASE WHEN excluded.expires IS NULL THEN qty+1 ELSE 1 END,
            bought=excluded.bought, expires=excluded.expires""", (pid, item_id, now, end))
        store.record(con, owner, key, item_id, revision, item["price"], wallet, start=start, end=end)
        if kind == "frame" and not _prefs(pid, con).get("frame"):
            _wear(con, pid, item_id)
    if kind in ("patch", "frame", "gear"):
        _announce(pid, item["name"], kind)
    return catalogue(pid)


def _announce(pid, name, kind, extra=""):
    try:
        import botlink
        botlink.shop_purchase(pid, name, kind, extra)
    except Exception as e:
        print(f"Discord shop announcement skipped: {e}")


def _wear(con, pid, frame):
    p = _prefs(pid, con)
    if frame:
        p["frame"] = frame
    else:
        p.pop("frame", None)
    con.execute("UPDATE pilots SET prefs=? WHERE id=?", (json.dumps(p), pid))


def wear(pid, frame):
    with _db() as con:
        con.execute("BEGIN IMMEDIATE")
        if frame and (not isinstance(frame, str) or frame not in store.resolve(con, frame)["frame"] or not owned(pid, con).get(frame)):
            raise ValueError("Buy that frame first.")
        _wear(con, pid, frame or None)
    return catalogue(pid)


def pass_stock(con, pid, effect):
    """Resolve held consumables by their immutable effect, including retired SKUs."""
    return con.execute("""SELECT o.item,o.qty FROM shop_owned o
        JOIN shop_product p ON p.id=o.item AND p.kind='perk'
        JOIN shop_revision r ON r.item=o.item AND r.revision=1
        WHERE o.pilot_id=? AND o.qty>0 AND COALESCE(json_extract(r.terms,'$.effect'),o.item)=?
        ORDER BY o.bought,o.item""", (pid, effect)).fetchall()


def pass_count(con, pid, effect):
    return sum(row["qty"] for row in pass_stock(con, pid, effect))


def consume_pass(con, pid, effect):
    stock = pass_stock(con, pid, effect)
    return bool(stock and con.execute("UPDATE shop_owned SET qty=qty-1 WHERE pilot_id=? AND item=? AND qty>0",
                                      (pid, stock[0]["item"])).rowcount)


def use_pass(con, pid):
    return consume_pass(con, pid, "jumpseat_pass")


REPOSITION_QUOTE_SECONDS = 600
QUOTE_CHANGED = "Your ferry quote has changed or expired. Request a new quote before paying."


def _quote_signer():
    return URLSafeSerializer(current_app.secret_key, salt="pac-aircraft-reposition-v1")


class FerryAuthorizationError(ValueError):
    pass


def _ferry_destination(con, pid, requested):
    pilot = auth.pilot_row(pid, con)
    if not auth.active_pilot(pilot):
        raise FerryAuthorizationError("An active pilot account is required to reposition an aircraft.")
    location = pilot["location"] or va.HOME_BASE
    if requested and requested != location and not pilot["staff"]:
        raise FerryAuthorizationError("Aircraft may only be repositioned to your current station.")
    return requested or location, location


def _assignment_label(mission, fallback=None):
    soc = mission.get("soc") if isinstance(mission.get("soc"), dict) else {}
    # Dated mission IDs identify database sectors, not the published flight.
    number = soc.get("number") or (mission.get("id") if mission.get("job") else None) or fallback or mission.get("id")
    origin, destination = (mission.get(k) for k in ("origin", "destination"))
    route = (f" ({origin['icao']} to {destination['icao']})"
             if isinstance(origin, dict) and isinstance(destination, dict)
             and origin.get("icao") and destination.get("icao") else "")
    return f" {number or ''}{route}".rstrip()


def _assignment_problem(reg, mission, *, booked=False, fallback=None):
    label = _assignment_label(mission, fallback)
    soc = mission.get("soc") if isinstance(mission.get("soc"), dict) else {}
    if mission.get("heavy_check") or mission.get("maintenance_ferry"):
        return f"{reg} has a required maintenance ferry{label}. Contact Maintenance before repositioning it."
    if mission.get("contract") or mission.get("acmi") or soc.get("contract_id") or mission.get("job_kind") == "contract":
        return f"{reg} has a contract commitment{label}. Contact Staff to resolve it."
    if booked:
        assignment = "a booked ferry mission" if mission.get("job_kind") == "ferry" else "an active aircraft booking"
        return f"{reg} has {assignment}{label}. The assignment must be completed or released before repositioning."
    return f"{reg} has a protected aircraft assignment{label}. Contact Staff to resolve it."


def _reposition_mission(con, tail, now):
    """Return the single unclaimed discretionary ferry that may be replaced."""
    reg = tail["reg"]
    booking = con.execute("""SELECT data FROM bookings WHERE json_valid(data)
                             AND (json_extract(data,'$.airframe')=?
                                  OR json_extract(data,'$.mission.fixed_airframe')=?) LIMIT 1""", (reg, reg)).fetchone()
    rows = con.execute("""SELECT * FROM jobs WHERE status IN ('open','booked') AND json_valid(data)
                          AND json_extract(data,'$.fixed_airframe')=?
                          AND (status='booked' OR COALESCE(json_extract(data,'$.expires'),?)>=?)""",
                       (reg, now, now))
    return reposition_assignment(tail, json.loads(booking["data"]) if booking else None, rows,
        lambda job_id: con.execute("""SELECT 1 FROM bookings WHERE json_valid(data)
            AND json_extract(data,'$.mission.id')=? LIMIT 1""", (job_id,)).fetchone() is not None)


def reposition_assignment(tail, booking, offers, mission_booked):
    """Apply the same protected-assignment rules to direct and fleet-wide lookups."""
    reg = tail["reg"]
    if booking is not None:
        raise ValueError(_assignment_problem(reg, booking.get("mission") or {}, booked=True,
                                             fallback=booking.get("flight_number")))
    withdrawals = []
    for row in offers:
        job = json.loads(row["data"])
        booked = row["status"] != "open" or row["pilot_id"] is not None or mission_booked(row["id"])
        kind = va.reposition_ferry_kind(job)
        if (booked or row["kind"] != "ferry" or not kind or job.get("id") != row["id"]
                or job["origin"]["icao"] != tail["location"] or job["aircraft"] != [tail["type"]]):
            raise ValueError(_assignment_problem(reg, job, booked=bool(booked), fallback=row["id"]))
        # Board numbers are recycled. Include creation time and stored content in the revision.
        revision = hashlib.sha256(json.dumps([row["day"], row["created"], job], sort_keys=True).encode()).hexdigest()
        withdrawals.append({"id": row["id"], "from": job["origin"]["icao"], "to": job["destination"]["icao"],
                            "revision": revision, "kind": kind})
    if len(withdrawals) > 1:
        labels = ", ".join(f"{m['id']} ({m['from']} to {m['to']})" for m in withdrawals)
        raise ValueError(f"{reg} has multiple aircraft assignments: {labels}. Contact Staff to resolve them.")
    return withdrawals[0] if withdrawals else None


def reposition_terms(con, reg, pid, now, destination, itinerary=None, *, reference=None, locked_fuel=None, locked_costing=None, legacy_costing=False):
    rules = va.C["settings"]()
    if not rules.get("shop_enabled", True):
        raise ValueError("The PAC shop is closed at the moment.")
    if not rules.get("auto_ferry_enabled", True):
        raise ValueError("Automatic aircraft repositioning is disabled.")
    service = store.resolve(con, "reposition")["service"]["reposition"]
    if not store.available(service, now):
        raise ValueError("Aircraft repositioning is unavailable.")
    tail = con.execute("SELECT * FROM airframes WHERE reg=?", (reg,)).fetchone()
    if not tail:
        raise ValueError("That aircraft isn't in the PAC fleet.")
    tail = dict(tail)
    if acmi_fleet.committed(con, tail["asset_id"]):
        raise ValueError(acmi_fleet.RESTRICTED)
    ac = va.C["FLEET"].get(tail["type"])
    if not ac or ac.get("retired") or tail.get("ownership") == "wet_lease":
        raise ValueError(f"{reg} is ineligible for company ferry operations.")
    performance = ac
    ownership = tail.get("ownership") or "owned"
    if legacy_costing:
        ac, ownership = economics.legacy_cost_basis(ac), None
    elif locked_costing is not None:
        if locked_costing["ownership"] != ownership:
            raise ValueError(QUOTE_CHANGED)
        ac = {**ac, **locked_costing["aircraft"]}
    costing = locked_costing
    if itinerary is None and not legacy_costing and locked_costing is None:
        costing = va.C["fleet_operating_terms"](con, tail["type"], ac, tail)
    withdrawal = _reposition_mission(con, tail, now)
    restrictions = mx.restrictions(con, tail, now, legacy_limits=("A", "C"))
    if restrictions:
        if "Active AOG case." in restrictions:
            raise ValueError(f"{reg} has an open AOG case. Contact Maintenance before repositioning it.")
        if "Grounding or overdue maintenance write-up." in restrictions:
            raise ValueError(f"{reg} has a grounding or overdue maintenance item.")
        raise ValueError(f"{reg}: {restrictions[0]}")
    if tail["status"] != "Available":
        raise ValueError(f"{reg} is not available to move ({tail['status']}). Contact Staff if this status is unexpected.")
    if problem := aircraft_turnaround.problem(con, tail["asset_id"], reg, now):
        raise ValueError(problem)
    if tail["location"] == destination:
        raise ValueError(f"{reg} is already at {destination}.")
    origin = va.C["airport_obj"](tail["location"])
    arrival = va.C["airport_obj"](destination)
    if not origin or not arrival:
        raise ValueError("Unknown airport.")
    for field in ("usable_fuel_lbs", "min_rwy_ft", "cruise_ktas", "fuel_burn_pph", "mtow_lbs"):
        value = performance.get(field)
        if not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
            raise ValueError(f"The {tail['type']} lacks the performance data needed for an automatic ferry.")
    for airport in (origin, arrival):
        if (airport.get("rwy_ft") or 0) < ac["min_rwy_ft"]:
            raise ValueError(f"{airport['icao']} has no known runway long enough for this aircraft.")
    def airport_distance(a, b):
        return va.C["gc_distance_nm"](a["lat"], a["lon"], b["lat"], b["lon"])

    zone_policy = {key: rules.get(key) for key in ("conflict_zones_enabled", "conflict_zone_overrides")}

    catalogue = conflict_zones.revisions(con) if conflict_zones.enabled(zone_policy) else ()
    zones = [zone for zone, _, _ in airspace_policy.intervals(catalogue, now, now)]
    airport_index = conflict_zones.index_for(zones)

    pricing = fuel_pricing.context(rules, va.C["AIRPORTS"], _db) if itinerary is None else None

    @lru_cache(maxsize=None)
    def station_price(code):
        if pricing:
            return pricing.at(code)
        if locked_fuel is None:  # Prior-release quote: reproduce its manual inputs and revision exactly.
            return None
        if code not in locked_fuel:
            raise ValueError(QUOTE_CHANGED)
        return locked_fuel[code]

    def leg(a, b, check_airspace=True):
        nm = airport_distance(a, b)
        alternate = va.C["scheduled_alternate_nm"](b["icao"], b["lat"], b["lon"], performance["min_rwy_ft"])
        if aircraft_performance.estimated_payload(tail["type"], performance, nm, alternate) is None:
            raise ValueError(f"The {tail['type']} has no feasible nonstop fuel and weight plan for this ferry leg.")
        estimate = system_flights.estimate_reposition(tail["type"], ac, nm, rules, fuel=station_price(a["icao"]),
                                                      ownership=ownership, terms=costing)
        return {"from": a["icao"], "to": b["icao"], "estimate": estimate,
                "cautions": ferry_cautions(a, b, zone_policy, catalogue=catalogue, at=now) if check_airspace else []}

    def project(state, airport, candidate):
        estimate = candidate["estimate"]
        problem = maintenance_planning.dispatch_problem(con, state, {"destination": airport,
                                                        "target_block_min": estimate["block_min"]}, va.C, rules, now)
        if problem:
            raise ValueError(problem)
        return va.projected_airframe(state, airport["icao"], estimate["flight_min"], now, expanded=mx.enabled(con))

    max_legs = rules.get("auto_ferry_max_legs", ferry_routes.DEFAULT_LEGS)
    stop_policy = rules["technical_stop_policy"]
    if itinerary == ():
        legs = [leg(origin, arrival)]
        state = project(tail, arrival, legs[0])
    elif itinerary is not None:
        if not 2 <= len(itinerary) <= max_legs + 1 or itinerary[0] != origin["icao"] or itinerary[-1] != destination:
            raise ValueError(QUOTE_CHANGED)
        if len(set(itinerary)) != len(itinerary):
            raise ValueError(QUOTE_CHANGED)
        path = [va.C["airport_obj"](code) for code in itinerary]
        legs = []
        state = tail
        for a, b in zip(path, path[1:]):
            if (not b or (b.get("rwy_ft") or 0) < ac["min_rwy_ft"] or state["status"] != "Available"
                    or (b["icao"] != destination and va.C["AIRPORTS"][b["icao"]].get("fuel_available") is False)):
                raise ValueError(QUOTE_CHANGED)
            candidate = leg(a, b)
            state = project(state, b, candidate)
            legs.append(candidate)
    else:
        try:
            legs = [leg(origin, arrival)]
        except ValueError as direct_error:
            if max_legs == 1:
                raise
            maintenance_blocked = False

            def eligible_leg(a, b):
                try:
                    return leg(a, b, check_airspace=False)
                except ValueError:
                    return None

            def screen(a, b):
                try:
                    return ferry_cautions(a, b, zone_policy, catalogue=catalogue, at=now)
                except ValueError:
                    return None

            def eligible_projection(state, airport, candidate):
                nonlocal maintenance_blocked
                try:
                    projected = project(state, airport, candidate)
                except ValueError:
                    maintenance_blocked = True
                    return None
                if airport["icao"] != destination and projected["status"] != "Available":
                    maintenance_blocked = True
                return projected

            airports = (a for a in va.C["AIRPORTS"].values()
                        if (a.get("rwy_ft") or 0) >= ac["min_rwy_ft"]
                        and a.get("fuel_available") is not False
                        and not any(z["level"] == "restricted" for z in
                                    conflict_zones.airport_matches(a, zones, airport_index)))
            distance_limit = aircraft_performance.estimated_distance_bound(tail["type"], performance)

            minimum = {"price": pricing.minimum()}

            @lru_cache(maxsize=None)
            def cost_to_go(nm):
                return system_flights.estimate_reposition(tail["type"], ac, nm, rules, fuel=minimum,
                                                          ownership=ownership, terms=costing)["cost"]

            if not ferry_routes.SEARCH_SLOTS.acquire(blocking=False):
                raise ValueError("Ferry route planning is busy. Request a new quote in a moment.") from None
            limit_note = ""
            reference = {}
            try:
                legs = ferry_routes.find(origin, arrival, airports, distance_limit, max_legs, airport_distance,
                                         eligible_leg, eligible_projection, tail, cost_to_go,
                                         screen if conflict_zones.enabled(zone_policy) else None,
                                         policy=stop_policy, reference=reference)
            except ferry_routes.SearchLimit:
                log.debug("Ferry planning limit reached for %s %s–%s (up to %d legs)",
                          tail["type"], origin["icao"], destination, max_legs)
                legs = None
                limit_note = " The search reached its planning limits, so other routes may exist."
            finally:
                ferry_routes.SEARCH_SLOTS.release()
            if not legs:
                note = " Maintenance also limits the available itineraries." if maintenance_blocked else ""
                raise ValueError(f"{direct_error} No eligible itinerary was found within {max_legs} legs.{note}{limit_note}") from None
        state = tail
        for candidate in legs:
            state = project(state, va.C["airport_obj"](candidate["to"]), candidate)

    distance = airport_distance(origin, arrival)
    estimate = dict(legs[0]["estimate"])
    if len(legs) > 1:
        for key in ("distance_nm", "modeled_nm", "block_min", "flight_min", "fuel_used_lbs", "cost"):
            estimate[key] = sum(candidate["estimate"][key] for candidate in legs)
        estimate["costs"] = {key: sum(candidate["estimate"]["costs"][key] for candidate in legs)
                             for key in estimate["costs"]}
        if "aircraft_allocation" in estimate:
            estimate["aircraft_allocation"] = sum(leg["estimate"]["aircraft_allocation"] for leg in legs)
    regular = round(service["base"] + service["per_nm"] * distance)
    use = bool(pass_count(con, pid, "ferry_discount_pass"))
    cost = round(regular * .75) if use else regular
    terms = {"reg": reg, "type": tail["type"], "from": origin["icao"], "to": destination,
             "distance_nm": round(estimate["distance_nm"]), "regular_cost": regular, "cost": cost, "savings": regular - cost,
             "use_pass": use, "estimate": estimate, "arrival_status": state["status"], "arrival_note": state["note"]}
    if withdrawal:
        terms["withdrawn_mission"] = withdrawal
    if service["revision"] != 1:
        terms["service_revision"] = service["revision"]
    stops = [item["to"] for item in legs[:-1]]
    snapshot = technical_stops.snapshot(stop_policy, stops, va.C["AIRPORTS"])
    terms["technical_stop_policy"] = snapshot
    if reference:
        max_nm, max_cost = technical_stops.ceilings(stop_policy, reference["distance_nm"], reference["cost"])
        if estimate["distance_nm"] > max_nm or estimate["cost"] > max_cost:
            raise ValueError(QUOTE_CHANGED)
        snapshot["reference"] = reference
    if len(legs) > 1:
        terms.update(legs=legs, leg_count=len(legs), max_legs=max_legs)
    return terms, tail, zone_policy, legs


def _reposition_revision(con, terms, tail, zone_policy):
    file = con.execute("SELECT file FROM pragma_database_list WHERE name='main'").fetchone()[0]
    stat = Path(file).stat() if file else None
    generation = (stat.st_dev, stat.st_ino) if stat else None
    return hashlib.sha256(json.dumps([terms, tail["asset_id"], tail["updated"], tail["hours_since_check"],
                                      tail["hours_since_heavy"], zone_policy, generation],
                                     sort_keys=True, allow_nan=False).encode()).hexdigest()


def ferry_cautions(origin, arrival, policy, *, catalogue=None, at=None):
    zone = conflict_zones.assess(origin, arrival, None, policy, Path(__file__).resolve().parent / "data",
                                 stop_at_restriction=True, catalogue=catalogue, at=at, persistent=True)
    if zone and zone["level"] == "restricted":
        raise ValueError(zone["text"])
    return [item["name"] for item in zone["zones"]] if zone else []


def reposition_quote(reg, pid, destination=None):
    now = time.time()
    with closing(_db()) as con:
        target, location = _ferry_destination(con, pid, destination)
        terms, tail, policy, legs = reposition_terms(con, reg, pid, now, target)
        owner = store.subject(con, pid)
        revision = _reposition_revision(con, terms, tail, policy)
    cautions = sorted({name for leg in legs for name in leg["cautions"]})
    profile = va.C["FLEET"][tail["type"]]
    range_advisories = [f"{leg['from']}–{leg['to']}: {notice}" for leg in legs if
                        (notice := aircraft_performance.range_notice(tail["type"], profile, leg["estimate"]["distance_nm"]))]
    return {**terms, "cautions": cautions, "range_advisories": range_advisories, "token": _quote_signer().dumps({
        "key": uuid4().hex, "reg": reg, "requester": pid, "subject": owner, "issued": now, "cautions": cautions,
        "revision": revision, "destination": target, "pilot_location": location,
        "fuel": {leg["from"]: leg["estimate"]["inputs"]["fuel_pricing"] for leg in legs},
        "reference": terms["technical_stop_policy"].get("reference"),
        "withdrawal": terms.get("withdrawn_mission"),
        "operating_terms": terms["estimate"].get("operating_terms") or economics.operating_terms(
            va.C["FLEET"][tail["type"]], tail.get("ownership")),
        "itinerary": [terms["from"], *(leg["to"] for leg in legs)] if len(legs) > 1 else None,
    })}


def reposition(pid, reg, expected=None, *, withdraw_mission=None):
    token = expected.get("token") if isinstance(expected, dict) else expected
    try:
        quote = _quote_signer().loads(token)
        if isinstance(expected, dict):
            # Some older clients return the whole quote instead of just its token.
            path = quote.get("itinerary") or []
            if expected.keys() & {"itinerary", "stops", "fuel", "reference"}:
                raise ValueError(QUOTE_CHANGED)
            if "legs" in expected and [(item["from"], item["to"]) for item in expected["legs"]] != list(zip(path, path[1:])):
                raise ValueError(QUOTE_CHANGED)
        if quote["reg"] != reg or quote["requester"] != pid:
            raise ValueError(QUOTE_CHANGED)
    except (BadData, TypeError, AttributeError, KeyError):
        raise ValueError(QUOTE_CHANGED) from None
    with closing(_db()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        owner = store.subject(con, pid)
        if quote.get("subject", owner) != owner:
            raise ValueError(QUOTE_CHANGED)
        done = con.execute("SELECT receipt FROM system_flight_operations WHERE request_key=? AND requester=?",
                           (quote["key"], pid)).fetchone()
        if done:
            return json.loads(done["receipt"])
        # Receipts issued before operation grouping remain idempotent.
        done = con.execute("SELECT detail FROM system_flights WHERE request_key=? AND requester=?", (quote["key"], pid)).fetchone()
        if done:
            return json.loads(done["detail"])["receipt"]
        now = time.time()
        if not 0 <= now - quote["issued"] <= REPOSITION_QUOTE_SECONDS:
            raise ValueError(QUOTE_CHANGED)
        try:
            target, location = _ferry_destination(con, pid, quote.get("destination"))
        except FerryAuthorizationError as exc:
            raise FerryAuthorizationError(f"{exc} {QUOTE_CHANGED}") from None
        if quote.get("pilot_location", location) != location:
            raise ValueError(QUOTE_CHANGED)
        path = quote.get("itinerary")
        try:
            q, tail, policy, legs = reposition_terms(
                con, reg, pid, now, target, itinerary=path or (),
                reference=quote.get("reference"), locked_fuel=quote.get("fuel"),
                locked_costing=quote.get("operating_terms"), legacy_costing="operating_terms" not in quote)
        except ValueError as exc:
            if str(exc) == QUOTE_CHANGED:
                raise
            raise ValueError(f"{exc} {QUOTE_CHANGED}") from None
        # Pre-#175 tokens lack even a null reference. They signed no stop policy.
        # Only reproduce that schema where no intermediate policy decision applies.
        if "reference" not in quote:
            if path and q["technical_stop_policy"]["enabled"]:
                raise ValueError(QUOTE_CHANGED)
            del q["technical_stop_policy"]
        if "withdrawal" in quote and quote["withdrawal"] != q.get("withdrawn_mission"):
            old = quote["withdrawal"] or q.get("withdrawn_mission")
            raise ValueError(f"{reg}'s aircraft assignment {old['id']} ({old['from']} to {old['to']}) changed. {QUOTE_CHANGED}")
        # Pre-follow-up Bring It Home quotes signed the same withdrawal without
        # its type. Reproduce that schema only for a still-eligible recovery job.
        if "withdrawal" not in quote and (q.get("withdrawn_mission") or {}).get("kind") == "bring_home":
            del q["withdrawn_mission"]["kind"]
        if (_reposition_revision(con, q, tail, policy) != quote["revision"]
                or sorted({name for leg in legs for name in leg["cautions"]}) != sorted(quote["cautions"])):
            raise ValueError(QUOTE_CHANGED)
        withdrawal = q.get("withdrawn_mission")
        if withdrawal:
            if withdraw_mission != withdrawal["id"]:
                raise ValueError(f"Confirm withdrawal of mission {withdrawal['id']} to purchase this ferry.")
            con.execute("UPDATE jobs SET status='expired' WHERE id=?", (withdrawal["id"],))
        operation_id = "AFR-" + uuid4().hex.upper()
        con.execute("""INSERT INTO system_flight_operations
            (id,request_key,requester,asset_id,origin,destination,leg_count,wallet_fee,wallet_discount,
             requested_at,completed_at,quote_snapshot,receipt)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (operation_id, quote["key"], pid, tail["asset_id"], q["from"], q["to"], len(legs), q["cost"], q["savings"],
             quote["issued"], now, json.dumps(q, allow_nan=False), "{}"))
        note = f"PAC shop: {reg} ferried {q['from']} to {q['to']} ({q['distance_nm']:,} nm)"
        if q["use_pass"]:
            note += f" · ferry pass saved USD {q['savings']}"
        wallet = _charge(con, pid, q["cost"], note)
        store.record(con, owner, "ferry:" + quote["key"], "reposition",
                     q.get("service_revision", 1), q["cost"], wallet, operation_id)
        if q["use_pass"] and not consume_pass(con, pid, "ferry_discount_pass"):
            raise ValueError(QUOTE_CHANGED)
        completed = []
        for seq, candidate in enumerate(legs, 1):
            estimate = candidate["estimate"]
            a, b = (va.C["airport_obj"](candidate[key]) for key in ("from", "to"))
            detail = {"costs": estimate["costs"], "assumptions": estimate["inputs"], "status_before": tail["status"],
                      "hours_since_check_before": tail["hours_since_check"], "hours_since_heavy_before": tail["hours_since_heavy"],
                      "cautions": candidate["cautions"], "route": [[airport["lat"], airport["lon"]] for airport in (a, b)],
                      "conflict_policy": policy, "operation_id": operation_id, "leg_sequence": seq, "leg_count": len(legs)}
            if "aircraft_allocation" in estimate:
                detail.update(aircraft_allocation=estimate["aircraft_allocation"], operating_terms=estimate["operating_terms"])
            flight_id, number = system_flights.insert(con, dict(
                estimate, request_key=f"{quote['key']}:{seq}" if len(legs) > 1 else quote["key"],
                asset_id=tail["asset_id"], registration=reg, aircraft=q["type"], operator=estimate["inputs"]["division"] or "PAC",
                requester=pid, dep=a["icao"], arr=b["icao"], wallet_fee=q["cost"] if seq == 1 else 0,
                wallet_discount=q["savings"] if seq == 1 else 0, requested_at=quote["issued"], completed_at=now,
                operation_id=operation_id, leg_sequence=seq, detail=detail))
            movement = va.apply_airframe_movement(con, tail, b["icao"], estimate["flight_min"], number, now,
                                                   system_flight_id=flight_id)
            detail.update(movement=movement, status_after=movement["status"])
            tail = {**tail, **movement, "location": b["icao"]}
            completed.append(dict(candidate, flight_id=flight_id, flight_number=number))
            con.execute("UPDATE system_flights SET detail=? WHERE id=?", (json.dumps(detail, allow_nan=False), flight_id))
        receipt = dict(q, flight_id=flight_id, flight_number=number, operation_id=operation_id, balance=va.balance(pid, con))
        if len(legs) > 1:
            receipt["legs"] = completed
        else:
            detail["receipt"] = receipt
            con.execute("UPDATE system_flights SET detail=? WHERE id=?", (json.dumps(detail, allow_nan=False), flight_id))
        con.execute("UPDATE system_flight_operations SET receipt=? WHERE id=?", (json.dumps(receipt, allow_nan=False), operation_id))
    return receipt


def name_airframe(pid, reg, name, body=None):
    body = body or {}
    name = " ".join(str(name or "").split())
    if not NAME_RE.match(name):
        raise ValueError("Names are 3 to 24 letters, numbers, spaces and simple punctuation.")
    with closing(_db()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        detail = json.dumps([reg, name])
        owner, key, revision, done = store.confirmation(con, pid, "naming", body, detail)
        if done:
            con.rollback()
            return catalogue(pid)
        if not _enabled():
            raise ValueError("The PAC shop is closed at the moment.")
        service = store.resolve(con, "naming")["service"]["naming"]
        store.check(service, revision, body)
        a = con.execute("SELECT reg, name, named_by FROM airframes WHERE reg=?", (reg,)).fetchone()
        if not a:
            raise ValueError("That aircraft isn't in the PAC fleet.")
        if a["name"] and a["named_by"] != pid:
            raise ValueError(f"{reg} is already named “{a['name']}”.")
        if con.execute("SELECT 1 FROM airframes WHERE lower(name)=lower(?) AND reg!=?", (name, reg)).fetchone():
            raise ValueError("Another PAC aircraft already has that name.")
        renaming = a["name"] and a["named_by"] == pid
        price = 0 if renaming else service["price"]
        if "renaming" in body and body["renaming"] is not bool(renaming):
            raise store.Conflict("Naming rights changed. Refresh and confirm again.")
        wallet = _charge(con, pid, price, f"PAC shop: naming rights to {reg} (“{name}”)")
        store.record(con, owner, key, "naming", revision, price, wallet, detail)
        con.execute("UPDATE airframes SET name=?, named_by=? WHERE reg=?", (name, pid, reg))
    if not renaming:
        _announce(pid, name, "naming", reg)
    return catalogue(pid)


# ---------------------------------------------------------------- routes
def _err(e, code=400):
    return jsonify({"error": str(e)}), code


@bp.get("/api/shop")
def shop_get():
    return jsonify(catalogue(va.current_pilot_id()))


@bp.post("/api/shop/buy")
def shop_buy():
    try:
        b = request.json or {}
        if not isinstance(b, dict):
            raise ValueError("Invalid purchase.")
        return jsonify(buy(va.current_pilot_id(), str(b.get("item") or ""), b))
    except sqlite3.OperationalError as e:
        if "locked" in str(e).lower() or "busy" in str(e).lower():
            return _err("The shop is busy. Retry the same confirmation.", 503)
        raise
    except store.Conflict as e:
        return _err(e, 409)
    except ValueError as e:
        return _err(e)


@bp.post("/api/shop/use")
def shop_use():
    b = request.json or {}
    if b.get("item") != "hard_landing_pass":
        return _err("That item is used elsewhere: jumpseat passes in the Jumpseat window, fleet passes and gear work by themselves.")
    try:
        return jsonify(use_landing_pass(va.current_pilot_id(), int(b.get("pirep_id") or 0)))
    except ValueError as e:
        return _err(e)


@bp.post("/api/shop/wear")
def shop_wear():
    try:
        return jsonify(wear(va.current_pilot_id(), (request.json or {}).get("frame")))
    except ValueError as e:
        return _err(e)


@bp.post("/api/shop/reposition/quote")
def shop_reposition_quote():
    try:
        body = request.json or {}
        if not isinstance(body, dict):
            raise ValueError("Enter an aircraft and destination.")
        if body.keys() & {"itinerary", "legs", "technical_stop_policy", "stops", "airports", "fuel", "reference"}:
            raise ValueError("Technical stops are selected by PAC.")
        destination = body.get("destination")
        if destination is not None:
            if not isinstance(destination, str) or not re.fullmatch(r"[A-Z0-9]{4}", destination.strip().upper()):
                raise ValueError("Enter a four-character destination ICAO.")
            destination = destination.strip().upper()
        return jsonify(reposition_quote(str(body.get("reg") or "").upper(), auth.current_id(), destination))
    except FerryAuthorizationError as e:
        return _err(e, 403)
    except ValueError as e:
        return _err(e)


@bp.post("/api/shop/reposition")
def shop_reposition():
    try:
        body = request.json or {}
        if not isinstance(body, dict):
            raise ValueError("Enter an aircraft and quote.")
        if body.keys() & {"itinerary", "legs", "technical_stop_policy", "stops", "airports", "fuel", "reference"}:
            raise ValueError(QUOTE_CHANGED)
        return jsonify(reposition(auth.current_id(), str(body.get("reg") or "").upper(), body.get("quote"),
                                  withdraw_mission=body.get("withdraw_mission")))
    except FerryAuthorizationError as e:
        return _err(e, 403)
    except sqlite3.OperationalError as e:
        if "locked" in str(e).lower() or "busy" in str(e).lower():
            return _err("The fleet is busy. Retry the same quote in a moment.", 503)
        raise
    except ValueError as e:
        return _err(e)


@bp.post("/api/shop/name")
def shop_name():
    b = request.json or {}
    try:
        if not isinstance(b, dict):
            raise ValueError("Invalid naming request.")
        return jsonify(name_airframe(va.current_pilot_id(), str(b.get("reg") or "").upper(), b.get("name"), b))
    except sqlite3.OperationalError as e:
        if "locked" in str(e).lower() or "busy" in str(e).lower():
            return _err("The shop is busy. Retry the same confirmation.", 503)
        raise
    except store.Conflict as e:
        return _err(e, 409)
    except ValueError as e:
        return _err(e)


@bp.post("/api/staff/shop/name")
def staff_clear_name():
    """Staff remove an airframe's name (no refund), e.g. if it isn't suitable."""
    reg = str((request.json or {}).get("reg") or "").upper()
    with _db() as con:
        con.execute("UPDATE airframes SET name=NULL, named_by=NULL WHERE reg=?", (reg,))
    return jsonify({"ok": True})


def _shelf(pid, con, have, collectibles):
    saved = _prefs(pid, con).get("shelf", [])
    if not isinstance(saved, list):
        return []
    result = []
    for k in saved:
        if isinstance(k, str) and k in collectibles and have.get(k) and k not in result:
            result.append(k)
    return result[:3]


def set_shelf(pid, items):
    if not isinstance(items, list) or len(items) > 3 or any(not isinstance(k, str) for k in items):
        raise ValueError("Choose up to three owned collectibles.")
    if len(set(items)) != len(items):
        raise ValueError("Each collectible can appear only once.")
    with _db() as con:
        con.execute("BEGIN IMMEDIATE")
        have = owned(pid, con)
        definitions = store.resolve(con)["collectible"]
        if any(k not in definitions or not have.get(k) for k in items):
            raise ValueError("Buy each collectible before displaying it.")
        prefs = _prefs(pid, con)
        prefs["shelf"] = items
        con.execute("UPDATE pilots SET prefs=? WHERE id=?", (json.dumps(prefs), pid))
    return catalogue(pid)


@bp.post("/api/shop/shelf")
def shop_shelf():
    body = request.get_json(silent=True)
    try:
        return jsonify(set_shelf(va.current_pilot_id(), body.get("items") if isinstance(body, dict) else None))
    except ValueError as e:
        return _err(e)




def _featured_patches(pid, con, have, patches, relief_patches):
    saved = _prefs(pid, con).get("featured_patches")
    if saved is None:
        return [k for k in sorted(patches, key=lambda k: patches[k]["seed_order"]) if have.get(k)][:3]
    if not isinstance(saved, list):
        return []
    available = featured_patch_ids(have, patches, relief_patches)
    result = []
    for k in saved:
        if isinstance(k, str) and k in available and k not in result:
            result.append(k)
    return result[:3]


def featured_patch_ids(have, patches, relief_patches):
    return {k for k in patches if have.get(k)} | {p["id"] for p in relief_patches}


def set_featured_patches(pid, items):
    import relief

    if not isinstance(items, list) or len(items) > 3 or any(not isinstance(k, str) for k in items):
        raise ValueError("Choose up to three purchased or earned patches.")
    if len(set(items)) != len(items):
        raise ValueError("Each patch can appear only once.")
    with _db() as con:
        con.execute("BEGIN IMMEDIATE")
        have = owned(pid, con)
        definitions = store.resolve(con)["patch"]
        available = featured_patch_ids(have, definitions, relief.patches(con, pid, include_art=False))
        if not set(items) <= available:
            raise ValueError("You can only feature patches you purchased or earned.")
        prefs = _prefs(pid, con)
        prefs["featured_patches"] = items
        con.execute("UPDATE pilots SET prefs=? WHERE id=?", (json.dumps(prefs), pid))
    return catalogue(pid)


@bp.post("/api/shop/featured-patches")
def shop_featured_patches():
    body = request.get_json(silent=True)
    try:
        return jsonify(set_featured_patches(va.current_pilot_id(), body.get("items") if isinstance(body, dict) else None))
    except ValueError as e:
        return _err(e)
