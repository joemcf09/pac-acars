"""Verbatim reference functions from upstream va.py at 89880c40f1985ce2d79e1b242a368d84b8cd6538."""

def rotation_progress(pilot_id, con=None):
    """Where each pilot is in each rotation: legs flown on the current lap, the next leg and full laps flown.

    Legs count only in order; a leg flown out of order (which booking prevents) is ignored."""
    own = con is None
    con = con or C["db"]()
    rows = con.execute(
        "SELECT mission_id FROM pireps WHERE pilot_id=? AND demo=0 AND status!='Failed' AND review_status!='Rejected' AND mission_id LIKE 'PAC9%' "
        "AND category='Rotation' ORDER BY filed_at, id", (pilot_id,)).fetchall()
    if own:
        con.close()
    flown = [r["mission_id"] for r in rows]
    out = {}
    for r in ROTATIONS:
        ids = [f"PAC{r['series'] + i + 1}" for i in range(len(r["legs"]) - 1)]
        done, laps = 0, 0
        for mid in flown:
            if mid == ids[done]:
                done += 1
                if done == len(ids):
                    done, laps = 0, laps + 1
        out[r["id"]] = {"completed": done, "total": len(ids), "next": ids[done], "laps": laps}
    return out


def tour_progress(pilot_id, con=None):
    own = con is None
    con = con or C["db"]()
    done = {r["mission_id"] for r in con.execute(
        "SELECT mission_id FROM pireps WHERE pilot_id=? AND demo=0 AND status!='Failed' AND review_status!='Rejected' AND mission_id LIKE 'PAC9%'",
        (pilot_id,))}
    if own:
        con.close()
    out = {}
    for t in TOURS:
        ids = [f"PAC{t['series'] + i + 1}" for i in range(len(t["legs"]) - 1)]
        completed = 0
        for mid in ids:
            if mid in done:
                completed += 1
            else:
                break
        out[t["id"]] = {"completed": completed, "total": len(ids), "next": ids[completed] if completed < len(ids) else None}
    return out


def badges(pilot_id):
    with C["db"]() as con:
        rows = [dict(r) for r in con.execute(
            "SELECT * FROM pireps WHERE pilot_id=? AND demo=0 AND review_status='Accepted' ORDER BY filed_at", (pilot_id,))]
        p = pilot_record(pilot_id, con)
    ok = [r for r in rows if r["status"] != "Failed"]
    hours = sum(r["block_min"] or 0 for r in rows) / 60
    types = {r["aircraft"] for r in ok}
    arrivals = [C["AIRPORTS"].get(r["arr"]) for r in ok]
    continents = {a["continent"] for a in arrivals if a}
    visited = {i for r in ok for i in (r["dep"], r["arr"]) if i in C["AIRPORTS"]}
    countries = {C["AIRPORTS"][i]["country"] for i in visited}
    streak = best = 0
    for r in rows:
        streak = streak + 1 if r["grade"] == "A" else 0
        best = max(best, streak)
    relief = sum(1 for r in ok if r["category"] in ("Humanitarian", "Medical"))
    tours = tour_progress(pilot_id)
    laps = sum(x["laps"] for x in rotation_progress(pilot_id).values())
    have = {
        "rotation": (laps, 1), "rotations_5": (laps, 5),
        "first_flight": (len(ok), 1), "checkride": (1 if p.get("checkride") in ("Passed", "Waived") else 0, 1),
        "flights_10": (len(ok), 10), "flights_50": (len(ok), 50), "flights_100": (len(ok), 100),
        "hours_100": (round(hours, 1), 100), "hours_500": (round(hours, 1), 500),
        "butter": (1 if any(r["landing_rate"] is not None and r["landing_rate"] >= -100 for r in ok) else 0, 1),
        "streak_a": (best, 5), "relief_10": (relief, 10), "heavy": (1 if "B748F" in types else 0, 1),
        "all_types": (len(types & set(C["FLEET"])), len(C["FLEET"])),
        "himalaya": (1 if any(r["arr"] == "VNKT" for r in ok) else 0, 1),
        "arctic": (1 if any(a and a["lat"] >= 60 for a in arrivals) else 0, 1),
        "continents": (len(continents), 6),
        "airports_10": (len(visited), 10), "airports_25": (len(visited), 25), "airports_50": (len(visited), 50),
        "airports_100": (len(visited), 100), "countries_5": (len(countries), 5), "countries_10": (len(countries), 10),
        "countries_25": (len(countries), 25),
        "on_time_25": (sum(1 for r in ok if r["status"] == "Delivered"), 25),
        "event": (1 if any((r["bonus_points"] or 0) > 0 for r in ok) else 0, 1),
    }
    for t in TOURS:
        pr = tours[t["id"]]
        have[f"tour_{t['id']}"] = (pr["completed"], pr["total"])
    return [{"id": b, "name": n, "description": d, "value": have[b][0], "target": have[b][1], "earned": have[b][0] >= have[b][1]}
            for b, n, d in BADGES]
