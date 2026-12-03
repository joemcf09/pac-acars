"""Interline Bridge: PAC's side.

Both directions (December 2026): PAC flights into any member's gateway carry freight on for that member (the member
publishes its gateways and airports on the Bridge; group.partner_cargo), and freight other members leave at PAC's
stations for places PAC flies is taken into PAC's warehouses as transfer freight, then marked delivered on the
Bridge when a PAC flight brings it to its final airport.

When a PAC flight into Anchorage is accepted, the village freight it carried is handed to the Interline Bridge
(a small Cloudflare site shared by member VAs). PRA picks the pieces up there, flies them to the village with its
own pilots and ACARS, and marks them delivered; PAC reads the status back. Interline is only a bridge: no shared
pilots, database or ACARS.

Off until staff paste the Bridge address and PAC's member key (Staff › Site and rules › Interline Bridge) and
switch it on. A background check runs every few minutes; staff can also press "Sync now".
"""
from __future__ import annotations

import calendar
import json
import threading
import uuid
import time
import urllib.error
import urllib.request

from flask import Blueprint, jsonify, request

import group

bp = Blueprint("bridge", __name__)
C = {}  # db, settings, save_settings

SYNC_EVERY_S = 300
LOOKBACK_DAYS = 14         # pieces from PIREPs accepted in the last two weeks are handed over
BATCH = 50
TIMEOUT_S = 15
STATUS = {"last_ok": None, "last_error": None, "last_try": None, "sent": 0}
_lock = threading.Lock()


def init(ctx):
    C.update(ctx)


INBOUND_TAKE_AFTER_H = 24      # freight another member's network names is left to that member for a day first
INBOUND_MAX_DAYS = 10          # taken freight PAC hasn't moved in this long goes back on the Bridge
NETWORK_EVERY_S = 3600


def migrate(con):
    con.execute("""CREATE TABLE IF NOT EXISTS bridge_inbound (
        bridge_id TEXT PRIMARY KEY,   -- the Bridge's id (e.g. ARC-ARC-48213-1)
        shipment_id TEXT, awb TEXT, from_va TEXT, gateway TEXT, dest TEXT, description TEXT, lb INTEGER,
        status TEXT DEFAULT 'taken',  -- taken | delivered | released
        taken_at REAL, delivered_at REAL, flight TEXT DEFAULT '')""")
    con.execute("CREATE TABLE IF NOT EXISTS bridge_meta (key TEXT PRIMARY KEY, value TEXT)")
    con.execute("""CREATE TABLE IF NOT EXISTS bridge_pieces (
        id TEXT PRIMARY KEY,          -- the Bridge's id, PAC-<ref>
        pirep_id INTEGER, ref TEXT, flight TEXT, dest TEXT, description TEXT,
        status TEXT DEFAULT 'waiting', carrier_va TEXT DEFAULT '', carrier_flight TEXT DEFAULT '',
        sent_at REAL, delivered_at TEXT DEFAULT '', updated REAL)""")


def _cfg():
    s = C["settings"]()
    return bool(s.get("bridge_enabled")), (s.get("bridge_url") or "").strip().rstrip("/"), (s.get("bridge_key") or "").strip()


def _call(method, path, body=None):
    on, url, key = _cfg()
    req = urllib.request.Request(url + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": "Bearer " + key, "Content-Type": "application/json",
                                          "User-Agent": "PAC-Interline/1"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read() or b"{}").get("error")
        except Exception:
            msg = None
        raise RuntimeError(f"The Bridge said {e.code}: {msg or e.reason}") from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise RuntimeError(f"Couldn't reach the Bridge ({getattr(e, 'reason', e)}).") from None


def pieces_to_send(con):
    """Onward freight from recently accepted gateway flights (PRA's strips, and other members' airports) that hasn't
    been handed to the Bridge yet."""
    have = {r[0] for r in con.execute("SELECT id FROM bridge_pieces")}
    out = []
    for h in group.gateway_handoffs(con, time.time() - LOOKBACK_DAYS * 86400, partners=True):
        for c in h["cargo"]:
            gw = h.get("gateway") or group.GATEWAY
            strips = dict((group.GATEWAYS.get(gw) or {}).get("strips") or {})
            if c.get("partner"):
                strips = {c.get("dest"): c.get("dest_name") or c.get("dest")}
            if c.get("dest") not in strips or not c.get("ref"):
                continue      # bound for a strip PRA no longer flies to (booked before November 2026)
            bid = f"PAC-{c['ref']}"
            if bid in have:
                continue
            out.append({"pirep_id": h["pirep_id"], "piece": {
                "ref": c["ref"], "gateway": gw, "dest": c["dest"], "dest_name": strips[c["dest"]],
                "description": c.get("desc") or "Village freight", "lb": c.get("lb") or 0, "pcs": c.get("pcs") or 1,
                "shc": c.get("shc") or [], "shipper": c.get("shipper") or "", "consignee": c.get("consignee") or "",
                "note": c.get("why") or "", "arrived_flight": h["flight"]}})
    return out


# ---------------------------------------------------------------- networks
def _meta(con, key, default=None):
    r = con.execute("SELECT value FROM bridge_meta WHERE key=?", (key,)).fetchone()
    try:
        return json.loads(r[0]) if r else default
    except (TypeError, ValueError):
        return default


def _set_meta(con, key, value):
    con.execute("INSERT OR REPLACE INTO bridge_meta (key, value) VALUES (?,?)", (key, json.dumps(value)))


def load_partners(con=None):
    """Members' networks as last read from the Bridge, for group.partner_cargo (also on start, before any sync)."""
    own = con is None
    con = con or C["db"]()
    try:
        net = _meta(con, "networks", {}) or {}
        group.PARTNERS.update(members=net.get("members") or [], at=net.get("at") or 0)
    except Exception:
        pass
    finally:
        if own:
            con.close()


def refresh_networks(con, force=False):
    """Read every member's gateways and airports (public), and publish PAC's: each hub with the airports PAC's schedule
    flies to from it, so other members' automatic freight and alerts know where PAC takes freight on to."""
    last = (_meta(con, "networks", {}) or {}).get("at") or 0
    if not force and time.time() - last < NETWORK_EVERY_S:
        return
    try:
        members = (_call("GET", "/api/public/networks").get("members") or [])[:100]
    except RuntimeError as e:
        if " 404" not in str(e):
            raise
        members = []       # a Bridge from before networks (December 2026): nothing to read yet, and nothing wrong
    _set_meta(con, "networks", {"members": members, "at": time.time()})
    group.PARTNERS.update(members=members, at=time.time())
    try:
        import hubs
        sched = [r for r in C["routes"]() if r.get("category") == "Scheduled"]
        mine = {g: sorted({(r.get("destination") or {}).get("icao") for r in sched if (r.get("origin") or {}).get("icao") == g} - {g, None})
                for g in publish_gateways(sched, hubs.codes(), members)}
        if mine and (_meta(con, "published", {}) or {}).get("gateways") != mine:
            _call("POST", "/api/v1/network", {"gateways": mine})
            _set_meta(con, "published", {"gateways": mine})
    except RuntimeError:
        pass          # an older Bridge without /api/v1/network: members still see PAC's freight, PAC just isn't listed
    con.commit()


# ---------------------------------------------------------------- freight from other members, into PAC's warehouses
GATEWAY_LIMIT = 20     # the Bridge keeps 20 gateways per member


def publish_gateways(sched, hub_codes, members):
    """Where PAC tells the Bridge it takes freight on from: every hub, then the PAC stations other members fly to or
    from (their gateways and onward airports, where their landings can leave freight for PAC), busiest first."""
    count = {}
    for r in sched:
        o = (r.get("origin") or {}).get("icao")
        if o:
            count[o] = count.get(o, 0) + 1
    theirs = set()
    for m in members or []:
        if m.get("code") == "PAC":
            continue
        for gw, dests in (m.get("gateways") or {}).items():
            theirs.add(gw)
            theirs.update(dests or [])
    out = [h for h in hub_codes if count.get(h)]
    out += sorted((s for s in theirs if count.get(s) and s not in out), key=lambda s: (-count[s], s))
    return out[:GATEWAY_LIMIT]


def _pac_can_fly(routes, gateway, dest):
    """PAC flies it there from the gateway: a scheduled route straight there, or one stop on PAC's network."""
    sched = [r for r in routes if r.get("category") == "Scheduled"]
    out = {(r.get("origin") or {}).get("icao") for r in sched if (r.get("destination") or {}).get("icao") == dest}
    if gateway in out:
        return True
    return any((r.get("origin") or {}).get("icao") == gateway and (r.get("destination") or {}).get("icao") in out for r in sched)


INBOUND_PIECE_LB = 2000    # a member's "1 piece, 33,069 lb" is a consolidation: PAC handles it as pieces of at most this


def handling_pieces(lb, pcs):
    """The pieces PAC handles a member's consignment as. Members often send a whole load as 1 piece; one piece can't be
    split between positions, so a 33,069 lb "piece" fits no PAC aircraft. Broken into pieces of at most 2,000 lb it
    loads like PAC's own freight."""
    return max(int(pcs or 1), -(-int(lb or 0) // INBOUND_PIECE_LB), 1)


def fix_inbound_pieces(con):
    """Partner freight already in PAC's warehouses as one huge piece (taken before handling_pieces): break it down."""
    for r in con.execute("""SELECT s.id, s.pieces, s.gross_weight_lbs, s.data FROM bridge_inbound i JOIN cargo_shipments s ON s.id = i.shipment_id
                            WHERE i.status='taken' AND s.status IN ('AT_STATION','HELD_AT_STATION')""").fetchall():
        want = handling_pieces(r["gross_weight_lbs"], r["pieces"])
        if want == int(r["pieces"] or 0):
            continue
        try:
            data = json.loads(r["data"] or "{}")
        except (TypeError, ValueError):
            continue
        data["pieces"] = want
        for u in data.get("unit_details") or []:
            u["pieces"] = max(int(u.get("pieces") or 1), handling_pieces(u.get("weight_lbs"), u.get("pieces")))
        con.execute("UPDATE cargo_shipments SET pieces=?, data=?, updated_at=? WHERE id=?", (want, json.dumps(data), time.time(), r["id"]))


def take_inbound(con):
    """Claim pieces other members left at PAC stations for airports PAC flies to, and put each in the warehouse as
    waiting transfer freight. A piece whose airport another member's network names is left to that member for a day."""
    fix_inbound_pieces(con)
    import cargo_network
    routes = C["routes"]()
    stations = {(r.get("origin") or {}).get("icao") for r in routes if r.get("category") == "Scheduled"}
    village = {k for g in group.GATEWAYS.values() for k in g["strips"]}
    named = {}
    for m in group.PARTNERS.get("members") or []:
        if m.get("code") == "PAC":
            continue
        for gw, dests in (m.get("gateways") or {}).items():
            for d_ in dests or []:
                named.setdefault((gw, d_), set()).add(m.get("code"))
    have = {r[0] for r in con.execute("SELECT bridge_id FROM bridge_inbound")}
    taken = 0
    try:
        waiting = _call("GET", "/api/v1/shipments/waiting").get("shipments") or []
    except RuntimeError as e:
        if " 404" in str(e):
            return 0       # an older Bridge without the waiting list
        raise
    for x in waiting:
        gw, dest = x.get("gateway"), x.get("dest")
        if x["id"] in have or gw not in stations or dest in village or not _pac_can_fly(routes, gw, dest):
            continue
        age_h = (time.time() - _iso(x.get("handed_at"))) / 3600
        if named.get((gw, dest)) and age_h < INBOUND_TAKE_AFTER_H:
            continue
        try:
            _call("POST", f"/api/v1/shipments/{x['id']}/claim", {"pilot": "PAC OCC", "flight": ""})
        except RuntimeError:
            continue           # someone else just took it
        sid, awb, now = uuid.uuid4().hex, cargo_network._next_awb(con, set()), time.time()
        lb, pcs = max(1, int(x.get("lb") or 1)), max(1, int(x.get("pcs") or 1))
        pcs = handling_pieces(lb, pcs)
        shc = list(x.get("shc") or []) or ["GEN"]
        from_name = next((m.get("name") for m in group.PARTNERS.get("members") or [] if m.get("code") == x.get("from_va")), x.get("from_va"))
        city = lambda i: ((C.get("airports") or {}).get(i) or {}).get("city") or i
        data = {"awb": awb, "shipment_id": sid, "cargo_source_awb": x["id"], "contents": x.get("description") or "Interline freight",
                "pieces": pcs, "weight_lbs": lb, "service": "GENERAL", "shc": shc, "handling": [], "deliver_h": 6,
                "shipper": {"name": x.get("shipper") or f"{from_name} (interline)", "city": city(gw)},
                "consignee": {"name": x.get("consignee") or f"Consignee, {x.get('dest_name') or city(dest)}", "city": x.get("dest_name") or city(dest)},
                "destination": {"icao": dest, "city": x.get("dest_name") or city(dest)},
                "story": f"{from_name} brought this to {gw}{' on ' + x['arrived_flight'] if x.get('arrived_flight') else ''} and handed it to PAC for the leg to {dest}."
                         + (f" {x['note']}" if x.get("note") else ""),
                "unit_details": [{"weight_lbs": lb, "pieces": pcs, "contents": x.get("description") or "Interline freight", "shc": shc}],
                "awb_doc": {"terms": "PREPAID BY INTERLINE PARTNER", "track": []},
                "interline": {"bridge_id": x["id"], "from_va": x.get("from_va"), "from_name": from_name, "arrived_flight": x.get("arrived_flight") or ""}}
        con.execute("""INSERT INTO cargo_shipments (id, awb, booking_key, source_awb, origin, destination, current_station, status,
            shipper, consignee, commodity, pieces, gross_weight_lbs, chargeable_weight_kg, priority, handling, security_status,
            reserved_booking_key, reserved_previous_status, data, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (sid, awb, f"INTERLINE:{x['id']}", x["id"], gw, dest, gw, "AT_STATION", data["shipper"]["name"], data["consignee"]["name"],
             data["contents"], pcs, float(lb), round(lb / 2.20462, 1), "GENERAL", "[]", None, None, None,
             json.dumps(data, separators=(",", ":"), ensure_ascii=False), now, now))
        con.execute("""INSERT OR IGNORE INTO cargo_movements (shipment_id, event_key, event_type, event_time, from_station, to_station,
            pilot_id, flight_number, status, details) VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (sid, f"interline:{x['id']}", "INTERLINE_RECEIVED", now, None, gw, None, x.get("arrived_flight") or None, "AT_STATION",
             json.dumps({"bridge_id": x["id"], "from_va": x.get("from_va")})))
        con.execute("""INSERT INTO bridge_inbound (bridge_id, shipment_id, awb, from_va, gateway, dest, description, lb, status, taken_at)
                       VALUES (?,?,?,?,?,?,?,?,'taken',?)""", (x["id"], sid, awb, x.get("from_va"), gw, dest, x.get("description"), lb, now))
        con.commit()
        taken += 1
    return taken


def settle_inbound(con):
    """Tell the Bridge about freight PAC delivered, and give back what it never moved."""
    done = 0
    for b in con.execute("SELECT * FROM bridge_inbound WHERE status='taken'").fetchall():
        s = con.execute("SELECT status, current_station, reserved_booking_key FROM cargo_shipments WHERE id=?", (b["shipment_id"],)).fetchone()
        if s and s["status"] in ("DELIVERED", "DELIVERED_LATE"):
            f = con.execute("""SELECT flight_number, pilot_id FROM cargo_movements WHERE shipment_id=? AND flight_number IS NOT NULL
                               ORDER BY event_time DESC LIMIT 1""", (b["shipment_id"],)).fetchone()
            try:
                _call("POST", f"/api/v1/shipments/{b['bridge_id']}/deliver", {"flight": (f["flight_number"] if f else "") or "", "pilot": (f["pilot_id"] if f else "") or ""})
            except RuntimeError as e:
                if "Already delivered" not in str(e):
                    continue
            con.execute("UPDATE bridge_inbound SET status='delivered', delivered_at=?, flight=? WHERE bridge_id=?",
                        (time.time(), (f["flight_number"] if f else "") or "", b["bridge_id"]))
            done += 1
        elif s and s["status"] in ("AT_STATION", "HELD_AT_STATION") and not s["reserved_booking_key"] and s["current_station"] == b["gateway"] \
                and time.time() - (b["taken_at"] or 0) > INBOUND_MAX_DAYS * 86400:
            try:
                _call("POST", f"/api/v1/shipments/{b['bridge_id']}/release")
            except RuntimeError:
                pass
            con.execute("UPDATE cargo_shipments SET status='WITHDRAWN', updated_at=? WHERE id=?", (time.time(), b["shipment_id"]))
            con.execute("UPDATE bridge_inbound SET status='released' WHERE bridge_id=?", (b["bridge_id"],))
            done += 1
    con.commit()
    return done


def _iso(t):
    try:
        return calendar.timegm(time.strptime(str(t)[:19], "%Y-%m-%dT%H:%M:%S"))
    except (TypeError, ValueError):
        return time.time()


def sync():
    """Hand new pieces over and read back what happened to the old ones. Never raises; the result is in STATUS."""
    on, url, key = _cfg()
    if not (on and url and key):
        return {"skipped": True}
    if not _lock.acquire(blocking=False):
        return {"busy": True}
    STATUS["last_try"] = time.time()
    try:
        con = C["db"]()
        try:
            step_err = None
            for step in (refresh_networks, take_inbound, settle_inbound):
                try:
                    step(con)
                except Exception as e:      # one direction failing never stops the other
                    step_err = f"{step.__name__}: {e}"
            todo = pieces_to_send(con)
            sent = 0
            for i in range(0, len(todo), BATCH):
                chunk = todo[i:i + BATCH]
                res = _call("POST", "/api/v1/shipments", {"shipments": [t["piece"] for t in chunk]})
                ok = set(res.get("accepted") or []) | set(res.get("unchanged") or [])
                now = time.time()
                for t in chunk:
                    bid = f"PAC-{t['piece']['ref']}"
                    if bid in ok:
                        con.execute("""INSERT OR IGNORE INTO bridge_pieces (id, pirep_id, ref, flight, dest, description, status, sent_at, updated)
                                       VALUES (?,?,?,?,?,?,'waiting',?,?)""",
                                    (bid, t["pirep_id"], t["piece"]["ref"], t["piece"]["arrived_flight"], t["piece"]["dest"],
                                     t["piece"]["description"], now, now))
                        sent += 1
                con.commit()
            open_ = con.execute("SELECT MIN(sent_at) FROM bridge_pieces WHERE status != 'delivered'").fetchone()[0]
            if open_:
                since = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(open_ - 86400))
                for s in (_call("GET", "/api/v1/shipments/sent?since=" + since).get("shipments") or []):
                    con.execute("""UPDATE bridge_pieces SET status=?, carrier_va=?, carrier_flight=?, delivered_at=?, updated=?
                                   WHERE id=? AND (status!=? OR carrier_flight!=?)""",
                                (s.get("status") or "waiting", s.get("carrier_va") or "", s.get("carrier_flight") or "",
                                 s.get("delivered_at") or "", time.time(), s.get("id"), s.get("status") or "waiting",
                                 s.get("carrier_flight") or ""))
                con.commit()
        finally:
            con.close()
        STATUS.update(last_ok=time.time(), last_error=step_err, sent=STATUS["sent"] + sent)
        return {"sent": sent}
    except Exception as e:  # a Bridge outage must never touch PAC itself
        STATUS["last_error"] = str(e)
        return {"error": str(e)}
    finally:
        _lock.release()


def watcher():
    while True:
        time.sleep(SYNC_EVERY_S)
        sync()


def piece_status(con, pirep_id):
    """For a PIREP page: where each piece of its village freight is now."""
    return [dict(r) for r in con.execute(
        "SELECT ref, dest, description, status, carrier_va, carrier_flight, delivered_at FROM bridge_pieces WHERE pirep_id=? ORDER BY ref",
        (pirep_id,))]


# ---------------------------------------------------------------- staff
def _staff_view():
    on, url, key = _cfg()
    con = C["db"]()
    try:
        counts = {r[0]: r[1] for r in con.execute("SELECT status, COUNT(*) FROM bridge_pieces GROUP BY status")}
        recent = [dict(r) for r in con.execute(
            "SELECT id, flight, dest, description, status, carrier_va, carrier_flight, delivered_at FROM bridge_pieces ORDER BY sent_at DESC LIMIT 12")]
        inbound = {r[0]: r[1] for r in con.execute("SELECT status, COUNT(*) FROM bridge_inbound GROUP BY status")}
        inbound_recent = [dict(r) for r in con.execute(
            "SELECT bridge_id, awb, from_va, gateway, dest, description, lb, status, flight FROM bridge_inbound ORDER BY taken_at DESC LIMIT 8")]
    finally:
        con.close()
    return {"enabled": on, "url": url, "has_key": bool(key), "key_hint": (key[:7] + "…" + key[-4:]) if len(key) > 14 else "",
            "counts": counts, "recent": recent, "status": STATUS, "inbound": inbound, "inbound_recent": inbound_recent,
            "partners": [{"code": m.get("code"), "name": m.get("name"), "gateways": sorted((m.get("gateways") or {}).keys())}
                         for m in group.PARTNERS.get("members") or [] if m.get("code") not in group.NOT_PARTNERS], "strips": {k: v for g in group.GATEWAYS.values() for k, v in g["strips"].items()},
            "gateway": group.GATEWAY, "gateways": {k: {"name": g["name"], "region": g["region"], "strips": len(g["strips"])} for k, g in group.GATEWAYS.items()}}


@bp.get("/api/staff/bridge")
def staff_bridge():
    return jsonify(_staff_view())


@bp.post("/api/staff/bridge")
def staff_bridge_save():
    b = request.json or {}
    s = C["settings"]()
    if "url" in b:
        u = str(b["url"] or "").strip().rstrip("/")[:200]
        if u and not u.startswith("https://") and not u.startswith("http://127.0.0.1") and not u.startswith("http://localhost"):
            return jsonify({"error": "The Bridge address must start with https://"}), 400
        s["bridge_url"] = u
    if b.get("key"):
        s["bridge_key"] = str(b["key"]).strip()[:200]
    if b.get("forget_key"):
        s["bridge_key"] = ""
    if "enabled" in b:
        if b["enabled"] and not ((s.get("bridge_url") or "").strip() and (s.get("bridge_key") or "").strip()):
            return jsonify({"error": "Paste the Bridge address and PAC's member key first."}), 400
        s["bridge_enabled"] = bool(b["enabled"])
    C["save_settings"](s)
    return jsonify(_staff_view())


@bp.post("/api/staff/bridge/sync")
def staff_bridge_sync():
    on, url, key = _cfg()
    if not (on and url and key):
        return jsonify({"error": "Switch the Bridge on first."}), 400
    try:
        me = _call("GET", "/api/v1/me").get("member") or {}
    except RuntimeError as e:
        STATUS["last_error"] = str(e)
        return jsonify({**_staff_view(), "error": str(e)}), 502
    res = sync()
    return jsonify({**_staff_view(), "result": res, "member": me})


# ---------------------------------------------------------------- the pilots' Interline page
def _short_name(name, pid):
    parts = str(name or "").split()
    return f"{parts[0][0]}. {' '.join(parts[1:])}" if len(parts) > 1 else (name or pid or "")


def _members_for(gateway, dest):
    """Which Interline members fly on from `gateway` to `dest` (PRA for its strips)."""
    out = ["PRA"] if dest in (group.GATEWAYS.get(gateway) or {}).get("strips", {}) else []
    for m in group.PARTNERS.get("members") or []:
        if m.get("code") not in ("PAC", "PRA") and dest in ((m.get("gateways") or {}).get(gateway) or []):
            out.append(m.get("code"))
    return out


def _onward_route(routes, station, dest, lb=0):
    """A scheduled PAC flight from `station` that takes freight toward `dest`: straight there, or to an airport PAC
    flies on from. Prefers a flight whose aircraft can lift the piece (a 55,000 lb piece doesn't go on a 737 leg).
    (route, via) or (None, None)."""
    fleet = C.get("fleet") or {}
    lift = lambda r: max([(fleet.get(a) or {}).get("max_payload_lbs") or 0 for a in r.get("aircraft") or []] or [0])
    fits = lambda r: not lb or not fleet or lift(r) >= lb
    sched = [r for r in routes if r.get("category") == "Scheduled" and (r.get("origin") or {}).get("icao") == station]
    into = {}
    for r in routes:
        if r.get("category") == "Scheduled" and (r.get("destination") or {}).get("icao") == dest:
            o = (r.get("origin") or {}).get("icao")
            into[o] = max(into.get(o, 0), lift(r))
    direct = [r for r in sched if (r.get("destination") or {}).get("icao") == dest]
    hops = [r for r in sched if (r.get("destination") or {}).get("icao") in into]
    hop_fits = lambda r: fits(r) and (not lb or not fleet or into[r["destination"]["icao"]] >= lb)
    for pick in ([r for r in direct if fits(r)], [r for r in hops if hop_fits(r)], direct, hops):
        if pick:
            r = min(pick, key=lambda r: (r.get("distance_nm") or 0, r["id"]))
            return r, (None if r in direct else r["destination"]["icao"])
    return None, None


def interline_view(con, me_id=None, now=None):
    now = now or time.time()
    routes = C["routes"]()
    city = lambda i: ((C.get("airports") or {}).get(i) or {}).get("city") or group.strip_name(i)
    names = {m.get("code"): m.get("name") for m in group.PARTNERS.get("members") or []}
    names.setdefault("PRA", "Pagani Remote Aviation")

    waiting = []
    for b in con.execute("""SELECT i.bridge_id, i.shipment_id, i.from_va, i.gateway, i.dest, i.taken_at, s.current_station, s.status AS ship_status,
                               s.reserved_booking_key, s.commodity, s.pieces, s.gross_weight_lbs, s.data
                            FROM bridge_inbound i JOIN cargo_shipments s ON s.id = i.shipment_id
                            WHERE i.status='taken' AND s.status IN ('AT_STATION','HELD_AT_STATION') ORDER BY i.taken_at""").fetchall():
        try:
            data = json.loads(b["data"] or "{}")
        except (TypeError, ValueError):
            data = {}
        at = b["current_station"] or b["gateway"]
        route, via = _onward_route(routes, at, b["dest"], b["gross_weight_lbs"] or 0)
        left = INBOUND_MAX_DAYS * 86400 - (now - (b["taken_at"] or now)) if at == b["gateway"] else None
        waiting.append({"id": b["shipment_id"], "description": b["commodity"] or b["bridge_id"], "pcs": b["pieces"], "lb": round(b["gross_weight_lbs"] or 0),
                        "shc": [x for x in data.get("shc") or [] if x != "GEN"], "at": at, "at_name": city(at), "dest": b["dest"],
                        "dest_name": (data.get("destination") or {}).get("city") or city(b["dest"]), "from_va": b["from_va"],
                        "from_name": names.get(b["from_va"]) or b["from_va"], "arrived_flight": (data.get("interline") or {}).get("arrived_flight") or "",
                        "waiting_s": max(0, now - (b["taken_at"] or now)), "giveback_s": max(0, left) if left is not None else None,
                        "booked": bool(b["reserved_booking_key"]),
                        "route": {"id": route["id"], "from": at, "to": route["destination"]["icao"], "via": via} if route else None})

    pieces = con.execute("""SELECT b.*, p.flight_number, p.filed_at, p.dep, p.arr, p.pilot_id,
                                json_extract(p.detail, '$.dispatch.onward') AS onward
                            FROM bridge_pieces b LEFT JOIN pireps p ON p.id = b.pirep_id
                            WHERE b.sent_at > ? ORDER BY b.sent_at DESC LIMIT 60""", (now - 45 * 86400,)).fetchall()
    pids = {r["pilot_id"] for r in pieces if r["pilot_id"]}
    pilot_names = {r["id"]: r["name"] for r in con.execute(
        f"SELECT id, name FROM pilots WHERE id IN ({','.join('?' * len(pids))})", tuple(pids))} if pids else {}
    outbound = []
    for r in pieces:
        try:
            info = next((c for c in json.loads(r["onward"] or "[]") if c.get("ref") == r["ref"]), {})
        except (TypeError, ValueError):
            info = {}
        status = r["status"] or "waiting"
        gw = r["arr"] or ""
        partner = info.get("partner") or ("PRA" if r["dest"] in (group.GATEWAYS.get(gw) or {}).get("strips", {}) else "")
        outbound.append({"ref": r["ref"], "description": r["description"] or info.get("desc") or "Freight", "pcs": info.get("pcs"), "lb": info.get("lb"),
                         "shc": [x for x in info.get("shc") or [] if x != "GEN"], "gateway": gw, "dest": r["dest"],
                         "dest_name": info.get("dest_name") or group.strip_name(r["dest"]), "flight": r["flight_number"] or r["flight"],
                         "flown_at": r["filed_at"] or r["sent_at"], "pilot": _short_name(pilot_names.get(r["pilot_id"]), r["pilot_id"]),
                         "mine": bool(me_id and r["pilot_id"] == me_id),
                         "status": "delivered" if status == "delivered" else "on_way" if status == "claimed" else "waiting",
                         "carrier": r["carrier_va"] or "", "carrier_name": names.get(r["carrier_va"]) or r["carrier_va"] or "",
                         "carrier_flight": r["carrier_flight"] or "", "delivered_at": r["delivered_at"] or "",
                         "updated": r["updated"] or r["sent_at"],
                         "fly_there": _members_for(gw, r["dest"]) or ([partner] if partner else [])})

    month = time.strftime("%Y-%m", time.gmtime(now))
    month_start = calendar.timegm(time.strptime(month + "-01", "%Y-%m-%d"))
    delivered = con.execute("SELECT COUNT(*) FROM bridge_pieces WHERE status='delivered' AND delivered_at LIKE ?", (month + "%",)).fetchone()[0] \
        + con.execute("SELECT COUNT(*) FROM bridge_inbound WHERE status='delivered' AND delivered_at >= ?", (month_start,)).fetchone()[0]
    moving = con.execute("SELECT COUNT(*) FROM bridge_pieces WHERE status != 'delivered' AND status != 'released'").fetchone()[0] + len(waiting)

    members = []
    for m in group.PARTNERS.get("members") or []:
        gws = m.get("gateways") or {}
        if m.get("code") == "PAC":
            continue
        members.append({"code": m.get("code"), "name": m.get("name") or m.get("code"), "site": m.get("site") or "",
                        "gateways": [{"icao": g, "name": city(g), "dests": list(d or [])[:12], "more": max(0, len(d or []) - 12)}
                                     for g, d in sorted(gws.items(), key=lambda kv: -len(kv[1] or []))][:6]})
    members = [m for m in members if not (m["code"] == "PRA" and not m["gateways"])]   # PRA without a Bridge network: its strips below
    if not any(m["code"] == "PRA" for m in members):
        members.insert(0, {"code": "PRA", "name": "Pagani Remote Aviation", "site": "",
                           "gateways": [{"icao": g, "name": x["region"], "dests": [], "more": 0} for g, x in group.GATEWAYS.items()]})
    on, url, _ = _cfg()
    return {"enabled": on, "bridge_url": url, "stats": {"delivered_month": delivered, "moving": moving, "members": len(members) + 1},
            "waiting": waiting, "outbound": outbound, "members": members, "updated": STATUS.get("last_ok")}


@bp.get("/api/interline")
def interline_page():
    import auth
    me = auth.current()
    if not me:
        return jsonify({"error": "Sign in to see Interline freight."}), 401
    con = C["db"]()
    try:
        return jsonify(interline_view(con, me.get("id")))
    finally:
        con.close()
