"""Interline Bridge: PAC's side.

When a PAC flight into Anchorage is accepted, the village freight it carried is handed to the Interline Bridge
(a small Cloudflare site shared by member VAs). PRA picks the pieces up there, flies them to the village with its
own pilots and ACARS, and marks them delivered; PAC reads the status back. Interline is only a bridge: no shared
pilots, database or ACARS.

Off until staff paste the Bridge address and PAC's member key (Staff › Site and rules › Interline Bridge) and
switch it on. A background check runs every few minutes; staff can also press "Sync now".
"""
from __future__ import annotations

import json
import threading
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


def migrate(con):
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
    """Village freight from recently accepted Anchorage flights that hasn't been handed to the Bridge yet."""
    have = {r[0] for r in con.execute("SELECT id FROM bridge_pieces")}
    out = []
    for h in group.gateway_handoffs(con, time.time() - LOOKBACK_DAYS * 86400):
        for c in h["cargo"]:
            gw = h.get("gateway") or group.GATEWAY
            strips = (group.GATEWAYS.get(gw) or {}).get("strips") or {}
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
        STATUS.update(last_ok=time.time(), last_error=None, sent=STATUS["sent"] + sent)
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
    finally:
        con.close()
    return {"enabled": on, "url": url, "has_key": bool(key), "key_hint": (key[:7] + "…" + key[-4:]) if len(key) > 14 else "",
            "counts": counts, "recent": recent, "status": STATUS, "strips": {k: v for g in group.GATEWAYS.values() for k, v in g["strips"].items()},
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
