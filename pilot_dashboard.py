"""Read-only pilot briefing. No mission generation, booking, or database migration."""
from collections import defaultdict
from contextlib import closing
import json
import sqlite3

from flask import jsonify

import acmi_fleet


def recommendations(routes, fleet, frames, here, hub, eligible, strict=True, offer=None):
    """Bounded direct/two-sector suggestions using recommended, qualified aircraft."""
    by_origin = defaultdict(list)
    held_types = {f["type"] for f in frames if f.get("commercially_committed")}
    for r in routes:
        types = [t for t in r.get("aircraft", []) if t in eligible and t in fleet
                 and not fleet[t].get("retired")
                 and fleet[t]["range_nm"] >= r.get("distance_nm", 0) * 1.05
                 and all(not a.get("rwy_ft") or a["rwy_ft"] >= fleet[t]["min_rwy_ft"]
                         for a in (r["origin"], r["destination"]))]
        if not types:
            continue
        r = offer(r) if offer else r
        demand = r.get("scheduled_demand")
        if not demand:
            types = [t for t in types if fleet[t]["max_payload_lbs"] >= r.get("payload_lbs", 0)]
        if not types:
            continue
        available = [f for f in frames if f["type"] in types and f["status"] == "Available"
                     and not f.get("commercially_committed") and (not strict or f["location"] == r["origin"]["icao"])]
        virtual = [t for t in types if t not in held_types] if not strict else []
        item = {"id": r["id"], "flight_number": (r.get("soc") or {}).get("number", r["id"]), "origin": r["origin"], "destination": r["destination"],
                "minutes": r.get("target_block_min", 0), "distance": r.get("distance_nm", 0),
                "types": types, "available": bool(available or virtual),
                "airframe": available[0]["reg"] if available else None,
                "aircraft": available[0]["type"] if available else (virtual or types)[0]}
        if demand:
            item.update(payload_lbs=r["payload_lbs"], offer_id=demand["id"], operating_date=demand["operating_date"])
        if sector := r.get("soc"):
            item.update(departure=sector["dep"], departure_local=sector["dep_local"])
        by_origin[r["origin"]["icao"]].append(item)
    departures = sorted(by_origin[here], key=lambda r: (not r["available"], r["minutes"], r["id"]))
    home = []
    if here != hub:
        home = [[r] for r in departures if r["destination"]["icao"] == hub]
        if not home:
            for first in departures:
                for second in by_origin[first["destination"]["icao"]]:
                    if second["destination"]["icao"] == hub:
                        home.append([first, second])
        home.sort(key=lambda legs: (not legs[0]["available"], sum(r["minutes"] for r in legs)))
    return departures[:6], home[:3], len(departures)


def register(app, context):
    @app.get("/api/pilot/dashboard")
    def briefing():
        import auth
        import shop
        import company
        import training
        import va
        import schedule_operations as dated
        who = auth.current()
        if not who:
            return jsonify({"error": "Please sign in."}), 401
        pid = who["id"]  # Identity always comes from the authenticated session.
        with closing(sqlite3.connect(context["DB_PATH"].resolve().as_uri() + "?mode=ro", uri=True, timeout=2)) as con:
            con.row_factory = sqlite3.Row
            ratings = va.type_ratings(pid, con)
            car = va.career(pid, con, ratings=ratings)
            pilot = car["pilot"]
            here = pilot.get("location") or va.HOME_BASE
            hub = pilot.get("hub") or va.HOME_BASE
            frames = [dict(r) for r in con.execute(f"""SELECT reg,type,location,status,
                NOT ({acmi_fleet.ordinary_sql('airframes.asset_id')}) AS commercially_committed FROM airframes""")]
            held = con.execute("SELECT data FROM bookings WHERE pilot_id=?", (pid,)).fetchone()
            booking = json.loads(held[0]) if held else None
            rated = set(ratings)
            direct_types = set(va.rated_types(pid, ratings=ratings))
            filed = con.execute("SELECT COUNT(*) FROM pireps WHERE pilot_id=? AND COALESCE(demo,0)=0", (pid,)).fetchone()[0]
            fleet_pass = car["rank_index"] > 0 and bool(shop.fleet_pass(pid, con))
            staff_playbook = company.playbook_for(con, pid)
            soc_active = dated.mode(con)["mode"] == "soc"
        settings = context["settings"]()
        fleet = context["FLEET"]
        eligible = {t for t, f in fleet.items() if not f.get("retired")
                    and (not settings.get("enforce_ranks") or ((car["rank_index"] > 0 or t in direct_types) and (t in car["unlocked"] or fleet_pass)))
                    and (not settings.get("require_type_ratings") or fleet_pass or va.rating_family(t) in rated)}
        commercial_routes = (r for r in context["ROUTES"].values() if not training.is_training_mission(r, va.CHECKRIDE_ID))
        demand_context = context["scheduled_context"](settings)
        if soc_active:
            from time import time
            fleet = context["schedule_fleet"]()
            with context["db"]() as con:
                rows, _, _ = dated.browse(con, {"origin": here}, time(), eligible,
                                           config=dated.policy(settings), bookable_only=True,
                                           type_resolver=context["dated_equipment_resolver"](fleet))
            commercial_routes = [m for row in rows if (m := context["dated_mission"](row, fleet, demand_context=demand_context))]
            demand_context = None
        departures, home, count = recommendations(commercial_routes, fleet, frames, here, hub, eligible,
                                                  soc_active or settings.get("enforce_airframes", True),
                                                  offer=lambda route: context["scheduled_offer"](route, demand_context))
        response = jsonify({"pilot": {"id": pid, "name": pilot.get("name", pid), "rank": car["rank"],
                                      "hours": car["hours"], "next": car["next"], "requirements": car["requirements"]},
                            "location": context["airport_obj"](here) or {"icao": here},
                            "hub": context["airport_obj"](hub) or {"icao": hub},
                            "booking": {k: booking.get(k) for k in ("flight_number", "aircraft", "registration", "mission")} if booking else None,
                            "checkride_needed": pilot.get("checkride") not in ("Passed", "Waived") and not direct_types,
                            "checkride_id": va.CHECKRIDE_ID,
                            "eligible_types": sorted(eligible), "departures": departures, "departure_count": count,
                            "home_options": home, "at_home": here == hub, "flights_filed": filed,
                            "staff_playbook": staff_playbook})
        response.headers["Cache-Control"] = "private, no-store"
        return response
