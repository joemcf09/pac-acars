"""Shipper accounts: the customers who remember how PAC handled their freight.

Each shipper's account standing comes from its PAC shipments over the last 90 days: on-time deliveries raise it, late
deliveries and failed shipments lower it, and orders nobody flew in time lower it a little (capped). Like lane
reputation (lanes.py) it starts at 70. Strong accounts keep booking with PAC; an account at risk takes much of its
freight to other carriers, so its new orders become rarer.

The standings are recomputed by the cargo order tick and cached here, so building a manifest never needs the database."""
from __future__ import annotations

import json
import time

WINDOW_S = 90 * 86400
BASE = 70
TIERS = ((85, "Preferred"), (70, "Good"), (50, "Under review"), (0, "At risk"))
ROLLED_EACH, ROLLED_CAP = 2, 15   # points per rolled order, and the most rolled orders can take off in total
KEEP = {"Preferred": 1.0, "Good": 1.0, "Under review": 0.75, "At risk": 0.4}   # chance a new order still goes to PAC
_cache = {"at": 0, "accounts": {}}


def tier(score):
    return next(name for floor, name in TIERS if score >= floor)


def compute(con, now=None, *, prepared=False, shippers=None):
    """{shipper name: {...}} for shippers with at least one finished shipment in the window."""
    now = now or time.time()
    scope = "" if shippers is None else "AND s.shipper IN (SELECT value FROM json_each(?))"
    params = (now - WINDOW_S,) if shippers is None else (now - WINDOW_S, json.dumps(sorted(shippers)))
    rows = con.execute(f"""SELECT s.shipper, s.status, COUNT(*) n, MAX(s.updated_at) last FROM cargo_shipments s
        WHERE s.status IN ('DELIVERED','DELIVERED_LATE','EXCEPTION','WITHDRAWN') AND s.updated_at>=? AND COALESCE(s.shipper,'')!=''
        AND CASE WHEN json_valid(s.data) THEN COALESCE(json_extract(s.data,'$.non_commercial'),0)=0 ELSE 1 END
        AND (s.status!='WITHDRAWN' OR NOT EXISTS (SELECT 1 FROM cargo_movements m
            WHERE m.shipment_id=s.id AND m.event_type='BOOKING_CANCELLED'))
        {scope} GROUP BY s.shipper, s.status""", params).fetchall()
    out = {}
    for r in rows:
        a = out.setdefault(r["shipper"], {"shipper": r["shipper"], "on_time": 0, "late": 0, "failed": 0, "rolled": 0, "last": 0})
        key = {"DELIVERED": "on_time", "DELIVERED_LATE": "late", "EXCEPTION": "failed", "WITHDRAWN": "rolled"}[r["status"]]
        a[key] += r["n"]
        a["last"] = max(a["last"], r["last"] or 0)
    try:
        import ceo
        adj = ceo.adjustments(con, now, prepared=prepared)
    except Exception:
        adj = {}
    for a in out.values():
        a.setdefault("rolled", 0)
        a["shipments"] = a["on_time"] + a["late"] + a["failed"] + a["rolled"]
        a["adjust"] = adj.get(a["shipper"], 0)
        # a rolled consignment (nobody flew tendered freight before its deadline) costs a little: the shipper took that
        # box elsewhere. It's capped, so unflown freight alone can lower an account to Under review but never to At risk:
        # a small crew can't fly everything that's offered, and that isn't a broken promise. Late and failed deliveries are.
        rolled_cost = min(ROLLED_CAP, ROLLED_EACH * a["rolled"])
        a["rolled_cost"] = rolled_cost
        a["score"] = _score(a["on_time"], a["late"], a["failed"], a["rolled"], a["adjust"])
        a["tier"] = tier(a["score"])
    return out


def _score(on_time, late, failed, rolled, adjust=0):
    return int(max(0, min(100, round(BASE + 3 * on_time - 6 * late - 10 * failed - min(ROLLED_CAP, ROLLED_EACH * rolled) + adjust))))


def next_tier(score):
    """(name, on-time deliveries needed) for the tier above this score, or (None, 0) at the top."""
    up = [(floor, name) for floor, name in TIERS if floor > score]
    if not up:
        return None, 0
    floor, name = up[-1]
    return name, -(-(floor - score) // 3)


def flight_effect(con, pirep_id, now=None):
    """What one filed flight did to its shippers' accounts, for the debrief's Accounts section.

    Built from the flight's own arrival records, so it gives the same answer every time it's asked (a filing retry, or
    staff reinstating the flight). Only arrivals that still stand count: a shipment whose current status is the one this
    flight gave it. Cargo left at a station on the way, or held at a diversion airport, hasn't changed the account yet."""
    now = now or time.time()
    rows = con.execute("""SELECT s.shipper, s.awb, s.destination, s.current_station, s.status cur, m.status, m.to_station
        FROM cargo_movements m JOIN cargo_shipments s ON s.id=m.shipment_id
        WHERE m.pirep_id=? AND m.event_type='FLIGHT_ARRIVAL' AND COALESCE(s.shipper,'')!=''
        AND CASE WHEN json_valid(s.data) THEN COALESCE(json_extract(s.data,'$.non_commercial'),0)=0 ELSE 1 END
        ORDER BY s.shipper, s.awb""",
        (pirep_id,)).fetchall()
    if not rows:
        return []
    acc = compute(con, now)
    out = {}
    for r in rows:
        e = out.setdefault(r["shipper"], {"shipper": r["shipper"], "on_time": 0, "late": 0, "failed": 0, "pending": 0, "awbs": []})
        stands = r["cur"] == r["status"]
        key = {"DELIVERED": "on_time", "DELIVERED_LATE": "late", "EXCEPTION": "failed"}.get(r["status"]) if stands else None
        if key:
            e[key] += 1
        else:
            e["pending"] += 1
        result = {"DELIVERED": "On time", "DELIVERED_LATE": "Late", "EXCEPTION": "Not delivered",
                  "HELD_AT_STATION": f"Held at {r['to_station']}",
                  "AT_STATION": f"Left at {r['to_station']} for {r['destination']}"}.get(r["status"], r["status"].title())
        e["awbs"].append({"awb": r["awb"], "destination": r["destination"], "result": result if stands else "Changed since this flight"})
    for e in out.values():
        a = acc.get(e["shipper"])
        if a:
            after = a["score"]
            before = _score(a["on_time"] - e["on_time"], a["late"] - e["late"], a["failed"] - e["failed"], a["rolled"], a["adjust"])
            new_account = (a["shipments"] - e["on_time"] - e["late"] - e["failed"]) <= 0
        else:   # nothing finished yet: the account still sits at the starting score
            after = before = BASE
            new_account = True
        e.update(score_before=before, score_after=after, tier_before=tier(before), tier_after=tier(after), new_account=new_account)
        e["change"] = e["score_after"] - e["score_before"]
        e["next_tier"], e["to_next"] = next_tier(after)
    return sorted(out.values(), key=lambda e: (e["change"], e["shipper"]))


def refresh(con, now=None, *, prepared=False):
    _cache.update(at=time.time(), accounts=compute(con, now, prepared=prepared))
    return _cache["accounts"]


def standing(name):
    return _cache["accounts"].get(name)


def keeps_order(name, rng, observed=None):
    """Whether this shipper still gives PAC a new order (False: it went to another carrier)."""
    a = standing(name)
    rate = KEEP[a["tier"]] if a else None
    if observed is not None:
        observed[name] = rate
    # An established shipper consumes a random draw even at a keep rate of one.
    return rate is None or rng.random() < rate


def retention_rates(con, now, shippers):
    accounts = compute(con, now, prepared=True, shippers=shippers)
    return {name: KEEP[accounts[name]["tier"]] if name in accounts else None for name in shippers}
