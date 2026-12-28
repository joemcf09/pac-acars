"""Humanitarian relief missions based on real disasters.

GDACS (the UN and European Commission's Global Disaster Alert and Coordination System) publishes alerts for earthquakes,
tropical cyclones, floods and volcanoes. When an Orange or Red alert appears, PAC drafts a relief mission: supplies from
the nearest UN Humanitarian Response Depot city to the nearest usable airport. Nothing is posted automatically. A staff
member reviews each draft, ticks four checks (facts, tone, help links, timing) and posts it, posts it later, or
dismisses it.

Respect comes first: relief missions carry an "About this mission" notice and the real sources, pay like a normal flight,
earn no bonus points, use calm styling instead of urgent red and countdowns, and are never drafted for events in PAC's
conflict zones (those drafts are held)."""
from __future__ import annotations

import calendar
import json
import re
import time
import urllib.parse
import urllib.request

import aircraft_performance

GDACS_URL = "https://www.gdacs.org/gdacsapi/api/events/geteventlist/SEARCH"
EVENT_TYPES = {"EQ": "Earthquake", "TC": "Tropical cyclone", "FL": "Flood", "VO": "Volcanic eruption"}
FETCH_EVERY_S = 3600                 # ask GDACS at most once an hour
RECENT_DAYS = 14                     # only events that began in the last two weeks
ENDED_GRACE_DAYS = 3                 # ...and are still current, or ended at most this many days ago
SEARCH_NM = 350                      # how far from the event to look for an airport
MIN_RWY_FT = 7000
OPEN_DAYS = 7                        # a posted mission stays open this long unless staff close it sooner
RELIEF_IDS = range(8900, 9000)       # PAC8900-8999: clear of AOG recoveries (8800-8899) and the PAC9xxx specials
KIND = "Humanitarian relief"
CHECKS = ("facts", "help", "tone", "links", "timing")
EVENT_ID = re.compile(r"gdacs:(?:EQ|TC|FL|VO):[1-9][0-9]{0,29}")
PATCH_PREFIX = "relief:"
PAGE_SIZE = 60

# The six UN Humanitarian Response Depot (UNHRD) locations and the airport PAC uses for each.
DEPOTS = [("MPTO", "Panama"), ("GCLP", "Las Palmas"), ("LIBR", "Brindisi"), ("DGAA", "Accra"), ("OMDB", "Dubai"),
          ("WMKK", "Kuala Lumpur")]
# Freighters in order of preference for a relief airlift: a mid-size widebody first.
PREFERRED = ["B763F", "A332F", "A306F", "B752F", "MD11F", "B77F", "B748F", "B744F", "B742F", "B738F", "B722F", "B733F", "B732F"]

# What each kind of disaster needs, as shares of the payload: (item, why it's needed, share, kg per piece, unit, code)
CARGO = {
    "TC": [("Family tents", "Shelter for families who lost their homes", .38, 45, "", "GEN"),
           ("Hygiene kits", "Soap, toothbrushes, sanitary items, water containers", .22, 5, "", "GEN"),
           ("Plastic sheeting and tarpaulins", "Emergency roof repairs", .15, 5, " rolls", "GEN"),
           ("Water purification units", "Portable units for clean drinking water", .13, 800, "", "HEA"),
           ("Emergency health kits", "Basic medicines and supplies for clinics", .12, 210, " modules", "GEN")],
    "FL": [("Water purification units", "Floodwater contaminates drinking water", .22, 800, "", "HEA"),
           ("Hygiene kits", "Soap, water containers and sanitary items to prevent disease", .25, 5, "", "GEN"),
           ("Family tents", "Shelter for displaced families", .25, 45, "", "GEN"),
           ("Inflatable rescue boats", "For reaching cut-off communities", .10, 120, "", "BIG"),
           ("Emergency health kits", "Basic medicines and supplies for clinics", .18, 210, " modules", "GEN")],
    "EQ": [("Family tents", "Shelter for families whose homes are unsafe", .35, 45, "", "GEN"),
           ("Emergency health kits", "Medicines and trauma supplies for clinics", .20, 210, " modules", "GEN"),
           ("Field hospital modules", "Surgical and ward modules for the injured", .20, 1200, "", "BIG"),
           ("Blankets", "Nights outdoors after the quake", .10, 2, "", "GEN"),
           ("Water purification units", "Portable units for clean drinking water", .15, 800, "", "HEA")],
    "VO": [("Respiratory masks", "Protection from volcanic ash", .15, 8, " cartons", "GEN"),
           ("Family tents", "Shelter for evacuated families", .35, 45, "", "GEN"),
           ("Water purification units", "Ash contaminates water supplies", .20, 800, "", "HEA"),
           ("Hygiene kits", "Soap, water containers and sanitary items", .15, 5, "", "GEN"),
           ("Emergency health kits", "Basic medicines and supplies for clinics", .15, 210, " modules", "GEN")],
}

NOTICE = ("This flight is based on a real disaster: {event}. Real people have lost their lives, homes and livelihoods, and many "
          "are still suffering. PAC creates this mission as a tribute to the aid workers, flight crews and volunteers carrying "
          "out the real relief effort, not as entertainment. It earns no bonus points.")


def migrate(con):
    con.execute("""CREATE TABLE IF NOT EXISTS relief_drafts (
        id TEXT PRIMARY KEY, data TEXT NOT NULL, status TEXT NOT NULL, created REAL NOT NULL, updated REAL NOT NULL,
        post_after REAL, mission_id TEXT)""")
    con.execute("CREATE TABLE IF NOT EXISTS relief_meta (k TEXT PRIMARY KEY, v TEXT)")


def migrate_recognition(con):
    """Register published events and recover only reports still tied to their exact saved booking."""
    con.execute("""CREATE TABLE IF NOT EXISTS relief_events (
        id TEXT PRIMARY KEY, name TEXT NOT NULL, region TEXT NOT NULL, operation_date REAL NOT NULL,
        recognition_enabled INTEGER NOT NULL CHECK (recognition_enabled IN (0,1)))""")
    con.execute("""CREATE TABLE IF NOT EXISTS relief_patch_earned (
        pilot_id TEXT NOT NULL, event_id TEXT NOT NULL REFERENCES relief_events(id), first_earned REAL NOT NULL,
        PRIMARY KEY(pilot_id, event_id))""")
    con.execute("CREATE INDEX IF NOT EXISTS idx_relief_earned_event ON relief_patch_earned(event_id)")
    if not any(row[1] == "relief_event_id" for row in con.execute("PRAGMA table_info(pireps)")):
        con.execute("ALTER TABLE pireps ADD COLUMN relief_event_id TEXT REFERENCES relief_events(id)")
    con.execute("""CREATE INDEX IF NOT EXISTS idx_relief_pireps_event ON pireps(relief_event_id, pilot_id)
        WHERE relief_event_id IS NOT NULL""")
    con.execute("""CREATE INDEX IF NOT EXISTS idx_relief_pireps_pilot ON pireps(pilot_id, relief_event_id)
        WHERE relief_event_id IS NOT NULL""")
    con.execute("""CREATE VIEW IF NOT EXISTS relief_qualifying_flights AS
        SELECT id, relief_event_id AS event_id, pilot_id, category, MAX(0, COALESCE(payload_lbs, 0)) AS cargo_lbs
        FROM pireps WHERE relief_event_id IS NOT NULL AND pilot_id IS NOT NULL AND pilot_id!=''
        AND pilot_id NOT LIKE 'OTTO%' AND demo=0 AND review_status='Accepted'
        AND LOWER(COALESCE(source,'')) NOT IN ('otto','demo') AND arr=planned_arr
        AND (status IN ('Delivered','Delivered late') OR (source='Manual' AND status='Manual'))""")
    # The live view handles corrections and deletions. Keep the first grant date
    # separately so that retries or a restored report cannot issue another patch.
    for name, action in (
        ("insert", "INSERT"),
        ("update", "UPDATE OF relief_event_id,pilot_id,source,demo,review_status,status,arr,planned_arr"),
    ):
        con.execute(f"""CREATE TRIGGER IF NOT EXISTS relief_grant_{name} AFTER {action} ON pireps
            WHEN NEW.relief_event_id IS NOT NULL
            BEGIN
                INSERT OR IGNORE INTO relief_patch_earned(pilot_id,event_id,first_earned)
                SELECT q.pilot_id,q.event_id,COALESCE(NEW.reviewed_at,NEW.filed_at,strftime('%s','now'))
                FROM relief_qualifying_flights q JOIN relief_events e ON e.id=q.event_id
                WHERE q.id=NEW.id AND e.recognition_enabled=1;
            END""")
    for row in con.execute("""SELECT id,data,created FROM relief_drafts
            WHERE status IN ('posted','closed','archived') AND mission_id IS NOT NULL AND json_valid(data)
            AND NOT EXISTS(SELECT 1 FROM relief_events WHERE id=relief_drafts.id)"""):
        record_event(con, row["id"], json.loads(row["data"]), row["created"])
    for row in con.execute("""SELECT pilot_id,requested_at,data FROM bookings
            WHERE CASE WHEN json_valid(data) THEN json_extract(data,'$.mission.relief.draft') END IS NOT NULL"""):
        booking = json.loads(row["data"])
        mission = booking["mission"]
        booking_key = str(booking.get("requested_at") or row["requested_at"] or "")
        report = con.execute("""SELECT id FROM pireps WHERE pilot_id=? AND booking_key=? AND mission_id=?
            AND relief_event_id IS NULL AND COALESCE(source,'')!='Manual'""",
                             (row["pilot_id"], booking_key, mission["id"])).fetchone()
        if report:
            record_flight(con, report["id"], mission)


def record_event(con, event_id, info, when):
    if not EVENT_ID.fullmatch(event_id):
        return
    region = ", ".join(info.get("countries") or []) or info.get("country") or "Affected area"
    name = info.get("name") or info.get("title") or info.get("label") or "Humanitarian relief operation"
    con.execute("""INSERT OR IGNORE INTO relief_events(id,name,region,operation_date,recognition_enabled)
        VALUES(?,?,?,?,?)""", (event_id, name, region, info.get("start") or when,
                               int(info.get("recognition_enabled", True))))


def event_key(mission):
    """Read PAC's disaster key from a saved server-side mission snapshot."""
    if mission.get("urgent_kind") != KIND:
        return None
    event_id = (mission.get("relief") or {}).get("draft")
    return event_id if isinstance(event_id, str) and EVENT_ID.fullmatch(event_id) else None


def record_flight(con, pirep_id, mission):
    event_id = event_key(mission)
    if event_id:
        con.execute("""UPDATE pireps SET relief_event_id=? WHERE id=? AND relief_event_id IS NULL
            AND EXISTS(SELECT 1 FROM relief_events WHERE id=?)""", (event_id, pirep_id, event_id))


def legacy_badge_credit(con, pilot_id):
    return con.execute("""SELECT COUNT(*) FROM relief_qualifying_flights WHERE pilot_id=?
        AND COALESCE(category,'') NOT IN ('Humanitarian','Medical')""", (pilot_id,)).fetchone()[0]


def patches(con, pilot_id, *, include_art=True):
    from achievement_art import image_url

    rows = con.execute("""SELECT e.id,e.name,e.region,e.operation_date,a.first_earned,
            COUNT(*) AS flights,SUM(q.cargo_lbs) AS cargo_lbs
        FROM relief_qualifying_flights q
        JOIN relief_patch_earned a ON a.pilot_id=q.pilot_id AND a.event_id=q.event_id
        JOIN relief_events e ON e.id=q.event_id
        WHERE q.pilot_id=? GROUP BY e.id ORDER BY a.first_earned DESC,e.id""", (pilot_id,))
    return [{**dict(row), "id": PATCH_PREFIX + row["id"], "kind": "relief",
             **({"artwork": image_url("relief", row["id"])} if include_art else {})} for row in rows]


def participation(con, event_ids):
    if not event_ids:
        return {}
    marks = ",".join("?" for _ in event_ids)
    rows = con.execute(f"""SELECT e.id,e.recognition_enabled,
            COUNT(DISTINCT q.pilot_id) AS pilots,COUNT(q.id) AS flights,
            COALESCE(SUM(q.cargo_lbs),0) AS cargo_lbs,COUNT(DISTINCT a.pilot_id) AS patches
        FROM relief_events e LEFT JOIN relief_qualifying_flights q ON q.event_id=e.id
        LEFT JOIN relief_patch_earned a ON a.event_id=q.event_id AND a.pilot_id=q.pilot_id
        WHERE e.id IN ({marks}) GROUP BY e.id""", event_ids)
    return {row["id"]: dict(row) for row in rows}


# ---------------------------------------------------------------- GDACS
def fetch_gdacs(now=None, opener=None):
    """Recent Orange and Red alerts from GDACS, as plain dicts. `opener` lets tests supply the JSON."""
    now = now or time.time()
    q = {"eventlist": ";".join(EVENT_TYPES), "alertlevel": "Orange;Red",
         "fromdate": time.strftime("%Y-%m-%d", time.gmtime(now - RECENT_DAYS * 86400)),
         "todate": time.strftime("%Y-%m-%d", time.gmtime(now + 86400))}
    if opener:
        raw = opener(q)
    else:
        req = urllib.request.Request(GDACS_URL + "?" + urllib.parse.urlencode(q), headers={"User-Agent": "PAC-VA relief drafts (pac-va.com)"})
        with urllib.request.urlopen(req, timeout=20) as r:
            # GDACS answers an empty search with HTTP 204 and no JSON body.
            if r.status == 204:
                return []
            raw = json.loads(r.read().decode("utf-8"))
    return parse_gdacs(raw, now)


def parse_gdacs(raw, now):
    out = []
    for f in (raw or {}).get("features", []):
        p = f.get("properties") or {}
        kind = p.get("eventtype")
        key = f"gdacs:{kind}:{p.get('eventid')}"
        if not EVENT_ID.fullmatch(key) or p.get("alertlevel") not in ("Orange", "Red"):
            continue
        try:
            lon, lat = (f.get("geometry") or {}).get("coordinates")[:2]
            start = calendar.timegm(time.strptime(p.get("fromdate", "")[:19], "%Y-%m-%dT%H:%M:%S"))
        except (TypeError, ValueError):
            continue
        if start < now - RECENT_DAYS * 86400:
            continue
        try:
            end = calendar.timegm(time.strptime(p.get("todate", "")[:19], "%Y-%m-%dT%H:%M:%S"))
        except (TypeError, ValueError):
            end = None
        if str(p.get("iscurrent")).lower() != "true" and end and end < now - ENDED_GRACE_DAYS * 86400:
            continue   # over for days already: too late for a relief airlift
        countries = [c.get("countryname") for c in p.get("affectedcountries") or [] if c.get("countryname")]
        out.append({"key": key, "type": kind, "type_name": EVENT_TYPES[kind],
                    "name": p.get("eventname") or "", "title": p.get("name") or "", "alert": p.get("alertlevel"),
                    "country": countries[0] if countries else (p.get("country") or ""), "countries": countries,
                    "iso2": [c.get("iso2") for c in p.get("affectedcountries") or [] if c.get("iso2")],
                    "lat": float(lat), "lon": float(lon), "start": start,
                    "severity": (p.get("severitydata") or {}).get("severitytext") or "",
                    "report_url": (p.get("url") or {}).get("report") or "https://www.gdacs.org/"})
    return out


# ---------------------------------------------------------------- drafting
def _event_label(e):
    when = time.strftime("%B %Y", time.gmtime(e["start"]))
    name = e["name"] if e["type"] == "TC" and e["name"] else e["type_name"]
    return f"{name}, {e['country'] or 'the affected area'}, {when}"


def plan(e, ctx):
    """The draft for one event: route, aircraft, cargo and links, or a held draft with the reason."""
    dist = ctx["gc_distance_nm"]
    zones = ctx["zones"]
    near = []
    for a in ctx["airports"].values():
        if (a.get("rwy_ft") or 0) < MIN_RWY_FT or a.get("lat") is None:
            continue
        nm = dist(e["lat"], e["lon"], a["lat"], a["lon"])
        if nm <= SEARCH_NM:
            near.append((nm, a))
    near.sort(key=lambda x: x[0])
    d = dict(e)
    d["label"] = _event_label(e)
    d["help"] = [["International Federation of Red Cross and Red Crescent Societies (IFRC) appeals", "https://www.ifrc.org/appeals"],
                 ["UN OCHA and partners on ReliefWeb", "https://reliefweb.int/disasters"]]
    if any(ctx["airport_zone"](a["icao"], zones) for _, a in near[:3]):
        d.update(held=True, reason="The area is in one of PAC's conflict zones. Relief missions are never drafted for these.")
        return d
    in_country = [x for x in near if not e["iso2"] or x[1].get("country") in e["iso2"]]
    if not in_country:
        d.update(held=True, reason=f"No airport with a runway of {MIN_RWY_FT:,} ft or more within {SEARCH_NM} nm of the event.")
        return d
    dnm, dest = in_country[0]
    if ctx["airport_zone"](dest["icao"], zones):
        d.update(held=True, reason="The selected relief airport is in an airspace restriction.")
        return d
    depots = sorted(((dist(dest["lat"], dest["lon"], ctx["airports"][i]["lat"], ctx["airports"][i]["lon"]), i, city)
                     for i, city in DEPOTS if i in ctx["airports"] and i != dest["icao"]), key=lambda x: x[0])
    for leg, origin, depot_city in depots:
        if ctx["airport_zone"](origin, zones):
            continue
        airspace = ctx.get("assess_route")
        if airspace:
            risk = airspace({"origin": ctx["airports"][origin], "destination": dest})
            if risk and risk["level"] == "restricted":
                continue
        runway = min(ctx["airports"][origin].get("rwy_ft") or 99999, dest["rwy_ft"])
        capacities = {t: room for t in PREFERRED if t in ctx["fleet"] and not ctx["fleet"][t].get("retired")
                      and (ctx["fleet"][t].get("min_rwy_ft") or 0) <= runway
                      and (room := aircraft_performance.estimated_payload(t, ctx["fleet"][t], leg)) and room >= 1103}
        if capacities:
            break
    else:
        d.update(held=True, reason="No PAC freighter can reach the nearest airport from a humanitarian depot.")
        return d
    types = list(capacities)
    ac = ctx["fleet"][types[0]]
    payload_kg = int(min(min(ac["max_payload_lbs"] * 0.7, capacities[types[0]]) / 2.20462, 50000) // 500 * 500)
    types = [t for t in types if capacities[t] >= payload_kg * 2.20462]
    items = []
    for name, why, share, per, unit, code in CARGO[e["type"]]:
        kg = int(payload_kg * share // 100 * 100)
        items.append({"item": name, "why": why, "pieces": f"{max(1, round(kg / per)):,}{unit}", "kg": kg, "code": code})
    d.update(held=False, origin=origin, depot_city=depot_city, destination=dest["icao"], dest_city=dest.get("city") or dest["icao"],
             dest_name=dest.get("name") or "", event_to_airport_nm=round(dnm), distance_nm=round(leg), aircraft=types[0],
             aircraft_options=types[:4], payload_kg=sum(i["kg"] for i in items), cargo=items)
    return d


def refresh(con, ctx, now=None, events=None):
    """Fetches GDACS at most once an hour and drafts any new events. Returns how many drafts were added."""
    now = now or time.time()
    migrate(con)
    if events is None:
        last = con.execute("SELECT v FROM relief_meta WHERE k='fetched'").fetchone()
        if last and now - float(last[0]) < FETCH_EVERY_S:
            return 0
        con.execute("INSERT OR REPLACE INTO relief_meta (k, v) VALUES ('fetched', ?)", (str(now),))
        try:
            events = fetch_gdacs(now)
        except (OSError, ValueError) as exc:
            con.execute("INSERT OR REPLACE INTO relief_meta (k, v) VALUES ('error', ?)", (f"{type(exc).__name__}: {exc}"[:300],))
            return 0
        con.execute("DELETE FROM relief_meta WHERE k='error'")
    added = 0
    for e in events:
        if con.execute("SELECT 1 FROM relief_drafts WHERE id=?", (e["key"],)).fetchone():
            continue   # one draft per event, ever: a dismissed draft never comes back
        d = plan(e, ctx)
        con.execute("INSERT INTO relief_drafts (id, data, status, created, updated) VALUES (?,?,?,?,?)",
                    (e["key"], json.dumps(d), "held" if d.get("held") else "draft", now, now))
        added += 1
    return added


def listing(con, now=None, page=1):
    migrate(con)
    rows = con.execute("SELECT * FROM relief_drafts ORDER BY CASE status WHEN 'draft' THEN 0 WHEN 'later' THEN 1 WHEN 'posted' THEN 2 "
                       "WHEN 'held' THEN 3 ELSE 4 END, created DESC,id LIMIT ? OFFSET ?",
                       (PAGE_SIZE + 1, (page - 1) * PAGE_SIZE)).fetchall()
    summaries = participation(con, [r["id"] for r in rows[:PAGE_SIZE]])
    meta = dict(con.execute("SELECT k, v FROM relief_meta").fetchall())
    out = []
    for r in rows[:PAGE_SIZE]:
        d = json.loads(r["data"])
        d.update(id=r["id"], status=r["status"], created=r["created"], post_after=r["post_after"], mission_id=r["mission_id"])
        d["participation"] = summaries.get(r["id"], {"pilots": 0, "flights": 0, "cargo_lbs": 0, "patches": 0})
        out.append(d)
    return {"drafts": out, "fetched": float(meta["fetched"]) if meta.get("fetched") else None, "error": meta.get("error"),
            "waiting": con.execute("SELECT COUNT(*) FROM relief_drafts WHERE status='draft'").fetchone()[0],
            "page": page, "has_more": len(rows) > PAGE_SIZE}


def edit(con, did, body):
    r = con.execute("SELECT data, status FROM relief_drafts WHERE id=?", (did,)).fetchone()
    if not r or r["status"] not in ("draft", "later"):
        raise ValueError("Only drafts waiting for review can be edited.")
    d = json.loads(r["data"])
    if "help" in body:
        links = [[str(t).strip()[:140], str(u).strip()[:400]] for t, u in body["help"] if str(t).strip() and str(u).strip().startswith("https://")]
        if not links:
            raise ValueError("Give at least one help link, starting with https://.")
        d["help"] = links[:5]
    if body.get("aircraft") in (d.get("aircraft_options") or []):
        d["aircraft"] = body["aircraft"]
    if "note" in body:
        d["note"] = str(body["note"]).strip()[:600]
    if "recognition_enabled" in body:
        if not isinstance(body["recognition_enabled"], bool):
            raise ValueError("Choose whether participants can earn an operation patch.")
        d["recognition_enabled"] = body["recognition_enabled"]
    con.execute("UPDATE relief_drafts SET data=?, updated=? WHERE id=?", (json.dumps(d), time.time(), did))
    return d


def dismiss(con, did):
    con.execute("UPDATE relief_drafts SET status='dismissed', updated=? WHERE id=? AND status IN ('draft','later','held')", (time.time(), did))


def later(con, did, hours):
    hours = max(1, min(int(hours), 7 * 24))
    con.execute("UPDATE relief_drafts SET status='later', post_after=?, updated=? WHERE id=? AND status IN ('draft','later')",
                (time.time() + hours * 3600, time.time(), did))


def post(con, did, checks, ctx, now=None):
    """Posts a reviewed draft as a relief mission. All five checks must be ticked."""
    now = now or time.time()
    if not all((checks or {}).get(c) for c in CHECKS):
        raise ValueError("Tick all five checks before posting.")
    if not EVENT_ID.fullmatch(did):
        raise ValueError("This draft has no valid GDACS event ID.")
    r = con.execute("SELECT data, status FROM relief_drafts WHERE id=?", (did,)).fetchone()
    if not r or r["status"] not in ("draft", "later"):
        raise ValueError("This draft can't be posted.")
    d = json.loads(r["data"])
    o, dest = ctx["airport_obj"](d["origin"]), ctx["airport_obj"](d["destination"])
    ac = ctx["fleet"][d["aircraft"]]
    busy = {x[0] for x in con.execute("SELECT id FROM urgent WHERE status IN ('open','booked') OR created > ?", (now - 2 * 86400,))}
    from programme_catalogue import is_reserved
    n = next((n for n in RELIEF_IDS if f"PAC{n}" not in busy and not is_reserved(con, f"PAC{n}")), None)
    if n is None:
        raise ValueError("No free relief flight number. Close an older relief mission first.")
    block = round(45 + d["distance_nm"] / (ac.get("cruise_ktas") or 450) * 60 * 1.05)
    expires = now + OPEN_DAYS * 86400
    payload_lbs = int(round(d["payload_kg"] * 2.20462 / 100) * 100)
    cargo = "; ".join(f"{i['item']} ({i['pieces']})" for i in d["cargo"])
    m = {"id": f"PAC{n}", "title": f"Relief supplies to {d['dest_city']}", "category": "Urgent", "priority": "High",
         "urgent": True, "urgent_kind": KIND, "origin": o, "destination": dest, "aircraft": [d["aircraft"]], "suggested_airframe": None,
         "cargo": cargo, "payload_lbs": payload_lbs, "distance_nm": d["distance_nm"], "target_block_min": block,
         "reward": int(round((d["distance_nm"] * 0.14 + payload_lbs / 1000 * 1.2) / 10) * 10), "yield_mult": 1.0,
         "expires": expires, "deliver_by": expires + 2 * 86400,
         "briefing": (f"Relief supplies from the humanitarian depot at {d['depot_city']} to {d['dest_city']}, after the "
                      f"{d['label']}. " + (d.get("note") or "")).strip(),
         "relief": {"draft": did, "event": d["label"], "type": d["type_name"], "alert": d["alert"], "start": d["start"],
                    "country": d["country"], "severity": d["severity"], "source": d["report_url"], "help": d["help"],
                    "items": d["cargo"], "depot_city": d["depot_city"], "notice": NOTICE.format(event=d["label"]),
                    "ops": [["Fuel", f"Fuel at {d['destination']} may be limited. Carry enough to return to {d['origin']} or reach an alternate without refueling."],
                            ["Arrival", "The relief apron may be busy. Expect delays, and keep ground time short."],
                            ["Weather", "Check the latest METAR and forecast before departure."],
                            ["Online", "Flying on VATSIM or IVAO? File with your PGI callsign and fly normally. Relief flights get no special priority."]]}}
    con.execute("DELETE FROM urgent WHERE id=?", (m["id"],))
    con.execute("INSERT INTO urgent (id, data, created, expires, status) VALUES (?,?,?,?, 'open')", (m["id"], json.dumps(m), now, expires))
    con.execute("UPDATE relief_drafts SET status='posted', mission_id=?, updated=? WHERE id=?", (m["id"], now, did))
    record_event(con, did, d, now)
    return m


def close(con, did):
    r = con.execute("SELECT mission_id FROM relief_drafts WHERE id=? AND status='posted'", (did,)).fetchone()
    if r and r["mission_id"]:
        con.execute("""UPDATE urgent SET status='expired' WHERE id=? AND status IN ('open','booked')
            AND json_extract(data,'$.relief.draft')=?""", (r["mission_id"], did))
    con.execute("UPDATE relief_drafts SET status='closed', updated=? WHERE id=? AND status='posted'", (time.time(), did))


def register(app, g):
    """Staff API. Everything under /api/staff/ is staff-only (auth.py)."""
    from flask import jsonify, request

    def ctx():
        s = g["settings"]()
        import conflict_zones
        return {"airports": g["AIRPORTS"], "fleet": g["FLEET"], "gc_distance_nm": g["gc_distance_nm"], "airport_obj": g["airport_obj"],
                "zones": conflict_zones.zones(s, persistent=True), "airport_zone": conflict_zones.airport_zone,
                "assess_route": g.get("flight_zone")}

    @app.get("/api/staff/relief")
    def relief_list():
        import auth
        import company
        with g["db"]() as con:
            migrate(con)
            if auth.is_staff() or "cargo.relief.manage" in company.grants_of(con, auth.current_id()):
                refresh(con, ctx())
            page = max(1, min(request.args.get("page", 1, type=int), 1_000_000))
            return jsonify(listing(con, page=page))

    @app.post("/api/staff/relief/<path:did>/<action>")
    def relief_action(did, action):
        b = request.get_json(silent=True) or {}
        try:
            with g["db"]() as con:
                con.execute("BEGIN IMMEDIATE")
                migrate(con)
                if action == "post":
                    return jsonify({"mission": post(con, did, b.get("checks"), ctx())})
                if action == "edit":
                    return jsonify({"draft": edit(con, did, b)})
                if action == "later":
                    later(con, did, b.get("hours", 24))
                elif action == "dismiss":
                    dismiss(con, did)
                elif action == "close":
                    close(con, did)
                else:
                    return jsonify({"error": "Unknown action."}), 404
                return jsonify({"ok": True})
        except (ValueError, KeyError) as e:
            return jsonify({"error": str(e)}), 400
