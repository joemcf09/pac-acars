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
        mine = {h: sorted({(r.get("destination") or {}).get("icao") for r in sched if (r.get("origin") or {}).get("icao") == h} - {h, None})
                for h in hubs.codes()}
        if mine and (_meta(con, "published", {}) or {}).get("gateways") != mine:
            _call("POST", "/api/v1/network", {"gateways": mine})
            _set_meta(con, "published", {"gateways": mine})
    except RuntimeError:
        pass          # an older Bridge without /api/v1/network: members still see PAC's freight, PAC just isn't listed
    con.commit()


# ---------------------------------------------------------------- freight from other members, into PAC's warehouses
def _pac_can_fly(routes, gateway, dest):
    """PAC flies it there from the gateway: a scheduled route straight there, or one stop on PAC's network."""
    sched = [r for r in routes if r.get("category") == "Scheduled"]
    out = {(r.get("origin") or {}).get("icao") for r in sched if (r.get("destination") or {}).get("icao") == dest}
    if gateway in out:
        return True
    return any((r.get("origin") or {}).get("icao") == gateway and (r.get("destination") or {}).get("icao") in out for r in sched)


def take_inbound(con):
    """Claim pieces other members left at PAC stations for airports PAC flies to, and put each in the warehouse as
    waiting transfer freight. A piece whose airport another member's network names is left to that member for a day."""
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
        shc = list(x.get("shc") or []) or ["GEN"]
        from_name = next((m.get("name") for m in group.PARTNERS.get("members") or [] if m.get("code") == x.get("from_va")), x.get("from_va"))
        city = lambda i: ((C.get("airports") or {}).get(i) or {}).get("city") or i
        data = {"awb": awb, "shipment_id": sid, "cargo_source_awb": x["id"], "contents": x.get("description") or "Interline freight",
                "pieces": pcs, "weight_lbs": lb, "service": "GENERAL", "shc": shc, "handling": [],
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
