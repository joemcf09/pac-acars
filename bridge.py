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
from contextlib import closing
import json
import logging
import re
import threading
import uuid
import time
import urllib.error
import urllib.request
from urllib.parse import quote

from flask import Blueprint, current_app, jsonify, request, session

import cargo_manifest
import cargo_network
import cargo_revenue
import dispatch
import group
import interline_commercial
import interline_handoffs
import worker_health

bp = Blueprint("bridge", __name__)
C = {}  # db, settings, save_settings

SYNC_EVERY_S = 300
LOOKBACK_DAYS = 14         # pieces from PIREPs accepted in the last two weeks are handed over
BATCH = 50
TIMEOUT_S = 15
OTTO_OPERATOR = "PAC OTTO"


class BridgeError(RuntimeError):
    def __init__(self, code, message):
        self.code = code
        super().__init__(f"The Bridge said {code}: {message}")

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
    con.execute("CREATE INDEX IF NOT EXISTS idx_bridge_inbound_shipment ON bridge_inbound(shipment_id)")
    con.execute("CREATE TABLE IF NOT EXISTS bridge_intake (id TEXT PRIMARY KEY, payload TEXT NOT NULL)")
    interline_handoffs.migrate(con)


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
        raise BridgeError(e.code, msg or e.reason) from None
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


def network_snapshot(con):
    return _meta(con, "networks", {}) or {}


def load_partners(con=None):
    """Members' networks as last read from the Bridge, for group.partner_cargo (also on start, before any sync)."""
    own = con is None
    con = con or C["db"]()
    try:
        net = network_snapshot(con)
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
    pulled_at = time.time()
    # Route discovery can open a second SQLite connection. Publish the cache
    # before reading the schedule or waiting for a partner acknowledgement.
    with con:
        _set_meta(con, "networks", {"members": members, "at": pulled_at})
    group.PARTNERS.update(members=members, at=pulled_at)
    try:
        import hubs
        sched = [r for r in C["routes"]() if r.get("category") == "Scheduled"]
        mine = {g: sorted({(r.get("destination") or {}).get("icao") for r in sched if (r.get("origin") or {}).get("icao") == g} - {g, None})
                for g in publish_gateways(sched, hubs.codes(), members)}
        if mine and (_meta(con, "published", {}) or {}).get("gateways") != mine:
            _call("POST", "/api/v1/network", {"gateways": mine})
            with con:
                _set_meta(con, "published", {"gateways": mine})
    except RuntimeError:
        pass          # an older Bridge without /api/v1/network: members still see PAC's freight, PAC just isn't listed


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


def _intake_lanes(routes):
    lanes = {}
    for route in routes:
        if route.get("category") == "Scheduled":
            origin, destination = (route[key]["icao"] for key in ("origin", "destination"))
            lanes.setdefault(origin, {}).setdefault(destination, set()).update(route.get("aircraft") or ())
    return lanes


INBOUND_PIECE_LB = 2000
LEGACY_PACKAGED_FREIGHT = {"express parcels", "consolidated express parcels", "parcel consolidation", "consolidated parcels"}
OUTSIZED = re.compile(r"\b(?:oversize[d]?|outsize[d]?|out[- ]of[- ]gauge)\b", re.I)
KEEP_INTACT = re.compile(r"\b(?:indivisible|do not (?:split|break|open)|single (?:crate|unit|engine))\b", re.I)


def handling_pieces(lb, pcs):
    """The pieces PAC handles a member's consignment as. Members often send a whole load as 1 piece; one piece can't be
    split between positions, so a 33,069 lb "piece" fits no PAC aircraft. Broken into pieces of at most 2,000 lb it
    loads like PAC's own freight."""
    return max(pcs, int((cargo_manifest.weight(lb) / INBOUND_PIECE_LB).to_integral_value(rounding="ROUND_CEILING")))


def _intake_quantities(piece):
    lb, pcs = cargo_manifest.positive(piece.get("lb")), piece.get("pcs")
    if lb is None or not cargo_manifest.piece_count(pcs):
        raise ValueError(f"Interline shipment {piece.get('id')} has invalid weight or piece count.")
    return cargo_manifest.pounds(lb), pcs


def _intake_handling(piece, lb, pcs):
    form = piece.get("handling_form")
    codes = piece.get("shc") or []
    if not isinstance(codes, list) or any(not isinstance(code, str) for code in codes):
        raise ValueError("Confirm the partner's handling codes before claiming.")
    codes = {code.strip().upper() for code in codes}
    if codes & ({entry["imp"] for entry in dispatch.DG.values()} | {"ELI"}):
        raise ValueError("Obtain dangerous-goods documentation and arrange carriage before claiming.")
    description = " ".join(str(piece.get("description") or "").casefold().split())
    note = str(piece.get("note") or "").strip()
    if "BIG" in codes or OUTSIZED.search(f"{description} {note}"):
        raise ValueError("Confirm the outsized consignment's dimensions and arrange compatible equipment before claiming.")
    if form == "indivisible" or codes - {"GEN", "COU", "ECC"} or KEEP_INTACT.search(f"{description} {note}"):
        return pcs, "intact"
    if form == "aggregate":
        return handling_pieces(lb, pcs), "declared_aggregate"
    if form is None and not note and description in LEGACY_PACKAGED_FREIGHT:
        return handling_pieces(lb, pcs), "legacy_packaged_freight"
    return pcs, "declared_pieces"


def _can_carry(code, lb, pieces, layouts):
    if code not in layouts:
        ceiling = (C.get("fleet") or {}).get(code, {}).get("max_payload_lbs") or 0
        positions = []
        if ceiling > 0:
            deck = dispatch.deck_layout(code, ceiling)
            positions = sorted(((capacity, pos in deck["main"]) for pos, _, capacity in
                dispatch.transfer_slots(dict(aircraft=code, deck=deck))), reverse=True)
        layouts[code] = ceiling, positions
    ceiling, positions = layouts[code]
    main_left = dispatch.main_deck_budget(code) or ceiling
    carried = 0
    free = list(positions)
    for _ in range(min(pieces, len(free))):
        index = max(range(len(free)), key=lambda i: min(main_left, free[i][0]) if free[i][1] else free[i][0])
        capacity, main = free.pop(index)
        if main:
            capacity = min(main_left, capacity)
            main_left -= capacity
        carried += capacity
        if lb <= min(ceiling, carried):
            return True
    return lb <= min(ceiling, carried)


def _transportable(piece, lanes, layouts):
    lb, declared = _intake_quantities(piece)
    pcs, method = _intake_handling(piece, lb, declared)
    departures, dest = lanes.get(piece["gateway"], {}), piece["dest"]
    for onward, types in departures.items():
        if onward != dest and dest not in lanes.get(onward, {}):
            continue
        slots = 1 if method == "intact" else pcs
        if any(_can_carry(code, lb, slots, layouts) for code in types) and (
                onward == dest or any(_can_carry(code, lb, slots, layouts) for code in lanes[onward][dest])):
            return pcs, method
    raise ValueError("No scheduled aircraft can carry the retained handling units end to end. Confirm packed weights and dimensions or arrange compatible equipment.")


def _record_intake(con, x, now, *, handling=None):
    gw, dest = x["gateway"], x["dest"]
    lb, original_pieces = _intake_quantities(x)
    sid, awb = uuid.uuid4().hex, cargo_network._next_awb(con, set())
    if handling is None:
        # Direct receipt imports keep declared pieces unless the sender documented an aggregate.
        handling = (handling_pieces(lb, original_pieces), "declared_aggregate") if x.get("handling_form") == "aggregate" else (
            original_pieces, "declared_pieces")
    pcs, method = handling
    shc = list(x.get("shc") or []) or ["GEN"]
    source = x.get("from_va")
    from_name = next((m.get("name") for m in group.PARTNERS.get("members") or [] if m.get("code") == source), source)
    city = lambda i: ((C.get("airports") or {}).get(i) or {}).get("city") or i
    data = {"awb": awb, "shipment_id": sid, "cargo_source_awb": x["id"], "contents": x.get("description") or "Interline freight",
            "pieces": pcs, "weight_lbs": lb, "service": "GENERAL", "shc": shc, "handling": [], "deliver_h": 6,
            "shipper": {"name": x.get("shipper") or f"{from_name} (interline)", "city": city(gw)},
            "consignee": {"name": x.get("consignee") or f"Consignee, {x.get('dest_name') or city(dest)}",
                          "city": x.get("dest_name") or city(dest)},
            "destination": {"icao": dest, "city": x.get("dest_name") or city(dest)},
             "story": f"{from_name} brought this to {gw}" + (f" on {x['arrived_flight']}" if x.get("arrived_flight") else "")
                    + f" and handed it to PAC for transport to {dest}.",
            "unit_details": [{"weight_lbs": lb, "pieces": pcs, "contents": x.get("description") or "Interline freight", "shc": shc}],
            "awb_doc": {"terms": "PREPAID BY INTERLINE PARTNER", "track": []},
            "interline": {"bridge_id": x["id"], "from_va": source, "from_name": from_name,
                          "arrived_flight": x.get("arrived_flight") or "", "original_pieces": original_pieces,
                          "handling_method": method, "partner_reference": x.get("ref")}}
    if method == "intact":
        data["unit_details"][0]["indivisible"] = True
    for key in ("deadline", "due_at", "delivery_due"):
        raw = x.get(key)
        due = raw if cargo_network.valid_deadline(raw) else _iso(raw, None)
        if cargo_network.valid_deadline(due):
            data["deadline"] = due
            break
    config = interline_commercial.policy(con)
    frozen = interline_commercial.terms(data, x["id"], gw, dest, cargo_network.station_distance, config)
    chargeable = frozen["chargeable_kg"] if frozen else cargo_revenue.chargeable_kg(data, {})
    data["awb_doc"]["chg_kg"] = chargeable
    con.execute("""INSERT INTO cargo_shipments (id,awb,booking_key,source_awb,origin,destination,current_station,status,
        shipper,consignee,commodity,pieces,gross_weight_lbs,chargeable_weight_kg,priority,handling,data,created_at,updated_at)
        VALUES (?,?,?,?,?,?,?,'AT_STATION',?,?,?,?,?,?,'GENERAL','[]',?,?,?)""",
        (sid, awb, f"INTERLINE:{x['id']}", x["id"], gw, dest, gw, data["shipper"]["name"],
         data["consignee"]["name"], data["contents"], pcs, lb, chargeable, json.dumps(data), now, now))
    con.execute("""INSERT INTO cargo_movements (shipment_id,event_key,event_type,event_time,to_station,flight_number,status,details)
        VALUES (?,?,'INTERLINE_RECEIVED',?,?,?,'AT_STATION',?)""",
        (sid, f"interline:{x['id']}", now, gw, x.get("arrived_flight") or None,
         json.dumps({"bridge_id": x["id"], "from_va": source, "deadline": data.get("deadline"),
                     "weight_lbs": lb, "original_pieces": original_pieces, "pieces": pcs,
                     "handling_form": x.get("handling_form"), "handling_method": method, "partner_reference": x.get("ref"),
                     "intake_policy": config})))
    con.execute("""INSERT INTO bridge_inbound (bridge_id,shipment_id,awb,from_va,gateway,dest,description,lb,status,taken_at)
        VALUES (?,?,?,?,?,?,?,?,'taken',?)""", (x["id"], sid, awb, source, gw, dest, data["contents"], lb, now))
    cargo_revenue.remember(con, frozen)


def take_inbound(con):
    """Persist eligible intake before contacting the Bridge so a successful claim can be retried."""
    routes = C["routes"]()
    lanes, layouts, blocked = _intake_lanes(routes), {}, {}
    village = {k for g in group.GATEWAYS.values() for k in g["strips"]}
    try:
        waiting = _call("GET", "/api/v1/shipments/waiting").get("shipments") or []
    except RuntimeError as exc:
        if " 404" not in str(exc):
            raise
        waiting = []
    now = time.time()
    def explain(piece, exc):
        blocked[piece["id"]] = dict(id=piece["id"], gateway=piece["gateway"], dest=piece["dest"], reason=str(exc))

    admitted, refused = [], []
    for piece in waiting:
        gw, dest = piece.get("gateway"), piece.get("dest")
        hops = lanes.get(gw, {})
        if (not isinstance(piece.get("id"), str) or dest in village
                or dest not in hops and not any(dest in lanes.get(hop, {}) for hop in hops)):
            continue
        if _members_for(gw, dest) and now - _iso(piece.get("handed_at")) < INBOUND_TAKE_AFTER_H * 3600:
            continue
        try:
            _transportable(piece, lanes, layouts)
        except ValueError as exc:
            explain(piece, exc)
            refused.append((piece["id"],))
        else:
            admitted.append((piece["id"], json.dumps(piece), piece["id"]))
    if refused or admitted:
        with con:
            if refused:
                con.executemany("DELETE FROM bridge_intake WHERE id=?", refused)
            if admitted:
                con.executemany("""INSERT INTO bridge_intake SELECT ?,? WHERE NOT EXISTS
                    (SELECT 1 FROM bridge_inbound WHERE bridge_id=?)
                    ON CONFLICT(id) DO UPDATE SET payload=excluded.payload WHERE payload!=excluded.payload""", admitted)
    taken = attempted = 0
    for row in con.execute("""SELECT * FROM bridge_intake WHERE CASE WHEN json_valid(payload) THEN
        json_type(payload,'$.lb') IN ('integer','real') AND json_extract(payload,'$.lb')>0
        AND json_type(payload,'$.pcs')='integer' AND json_extract(payload,'$.pcs')>0 END
        ORDER BY rowid""").fetchall():
        if attempted >= BATCH:
            break
        piece = cargo_network.shipment_data(row["payload"])
        try:
            handling = _transportable(piece, lanes, layouts)
        except (ValueError, KeyError) as exc:
            if all(key in piece for key in ("id", "gateway", "dest")):
                explain(piece, exc)
            continue
        try:
            attempted += 1
            confirmed = _call("POST", f"/api/v1/shipments/{quote(row['id'], safe='')}/claim", {"pilot": "PAC OCC", "flight": ""})
        except BridgeError as exc:
            if exc.code in (404, 409):
                with con:
                    con.execute("DELETE FROM bridge_intake WHERE id=?", (row["id"],))
                continue
            raise
        if isinstance(confirmed.get("shipment"), dict):
            actual = confirmed["shipment"]
            if actual.get("id") != row["id"]:
                explain(piece, ValueError("The Bridge claim returned a different reference. Verify custody before retrying."))
                continue
            piece = actual
            try:
                handling = _transportable(piece, lanes, layouts)
            except ValueError as exc:
                explain(piece, exc)
                with con:
                    con.execute("UPDATE bridge_intake SET payload=? WHERE id=?", (json.dumps(piece), row["id"]))
                continue
        with con:
            con.execute("BEGIN IMMEDIATE")
            if not con.execute("SELECT 1 FROM bridge_inbound WHERE bridge_id=?", (row["id"],)).fetchone():
                _record_intake(con, piece, time.time(), handling=handling)
                taken += 1
            con.execute("DELETE FROM bridge_intake WHERE id=?", (row["id"],))
    notices = list(blocked.values())
    with con:
        report = dict(count=len(notices), shipments=notices[:12])
        if report != _meta(con, "intake_handling", {"count": 0, "shipments": []}):
            _set_meta(con, "intake_handling", report)
    return taken


def settle_inbound(con):
    """Synchronize final delivery evidence or a durable return of uncarried freight."""
    con.commit()
    done = 0
    rows = con.execute("""SELECT b.*,s.status AS cargo_status FROM bridge_inbound b JOIN cargo_shipments s ON s.id=b.shipment_id
        WHERE b.status='releasing' OR (b.status='taken' AND (s.status IN ('DELIVERED','DELIVERED_LATE')
         OR (s.status IN ('AT_STATION','HELD_AT_STATION') AND s.current_station=b.gateway
            AND s.reserved_booking_key IS NULL AND b.taken_at<?))) ORDER BY b.taken_at""",
        (time.time() - INBOUND_MAX_DAYS * 86400,)).fetchall()
    for b in rows:
        booking_path = f"/api/v1/shipments/{quote(b['bridge_id'], safe='')}"
        if b["cargo_status"] in ("DELIVERED", "DELIVERED_LATE"):
            flight = con.execute("""SELECT m.flight_number,m.pilot_id,o.id AS otto_id
                FROM cargo_movements m LEFT JOIN pireps p ON p.id=m.pirep_id
                LEFT JOIN otto_flights o ON m.pirep_id IS NULL AND o.id=substr(m.event_key,6,32)
                  AND m.event_key='OTTO:'||o.id||':arrival:'||m.shipment_id
                WHERE m.shipment_id=? AND m.event_type='FLIGHT_ARRIVAL' AND m.status IN ('DELIVERED','DELIVERED_LATE')
                    AND ((p.review_status='Accepted' AND p.demo=0) OR o.status='Completed')
                ORDER BY m.id DESC LIMIT 1""", (b["shipment_id"],)).fetchone()
            if not flight:
                continue
            _call("POST", booking_path + "/deliver", {"flight": flight["flight_number"] or "",
                                                      "pilot": OTTO_OPERATOR if flight["otto_id"] else flight["pilot_id"] or ""})
            with con:
                con.execute("UPDATE bridge_inbound SET status='delivered',delivered_at=?,flight=? WHERE bridge_id=?",
                            (time.time(), flight["flight_number"] or "", b["bridge_id"]))
        else:
            with con:
                con.execute("BEGIN IMMEDIATE")
                if b["status"] != "releasing":
                    held_ids, held_awbs = cargo_network.current_manifest_refs(con)
                    if b["shipment_id"] in held_ids or b["awb"] in held_awbs:
                        continue
                    changed = con.execute("""UPDATE cargo_shipments SET status='WITHDRAWAL_PENDING',updated_at=?
                        WHERE id=? AND current_station=? AND status IN ('AT_STATION','HELD_AT_STATION')
                        AND reserved_booking_key IS NULL AND (claimed_by IS NULL OR claimed_until<?)
                        AND NOT EXISTS(SELECT 1 FROM cargo_movements WHERE shipment_id=? AND event_type='FLIGHT_ARRIVAL')""",
                        (time.time(), b["shipment_id"], b["gateway"], time.time(), b["shipment_id"])).rowcount
                    if not changed:
                        continue
                    con.execute("UPDATE bridge_inbound SET status='releasing' WHERE bridge_id=?", (b["bridge_id"],))
            try:
                _call("POST", booking_path + "/release")
            except BridgeError as exc:
                if exc.code != 409:
                    raise
                observed = _call("GET", booking_path).get("shipment") or {}
                if observed.get("status") not in ("waiting", "claimed", "delivered") or observed.get("carrier_va") == "PAC":
                    raise
            with con:
                con.execute("UPDATE cargo_shipments SET status='WITHDRAWN',updated_at=? WHERE id=?",
                            (time.time(), b["shipment_id"]))
                con.execute("UPDATE bridge_inbound SET status='released' WHERE bridge_id=?", (b["bridge_id"],))
        done += 1
    return done


def _iso(t, fallback=True):
    try:
        return calendar.timegm(time.strptime(str(t)[:19], "%Y-%m-%dT%H:%M:%S"))
    except (TypeError, ValueError):
        return time.time() if fallback is True else fallback


def send_handoffs(con):
    sent = 0
    for _ in range(2):
        if not interline_handoffs.pending(con, limit=1):
            break
        with con:
            con.execute("BEGIN IMMEDIATE")
            pending = interline_handoffs.pending(con, limit=BATCH)
            con.executemany("UPDATE bridge_handoffs SET state='sending' WHERE shipment_id=?",
                            ((row["shipment_id"],) for row in pending))
        if not pending:
            break
        pieces = [json.loads(row["piece"]) for row in pending]
        try:
            response = _call("POST", "/api/v1/shipments", {"shipments": pieces})
        except RuntimeError:
            with con:
                con.executemany("UPDATE bridge_handoffs SET last_error='Bridge synchronization will retry' WHERE shipment_id=?",
                                ((row["shipment_id"],) for row in pending))
            raise
        acknowledged = set(response.get("accepted") or []) | set(response.get("unchanged") or [])
        with con:
            for row, piece in zip(pending, pieces):
                bridge_id = "PAC-" + piece["ref"]
                if bridge_id not in acknowledged:
                    con.execute("UPDATE bridge_handoffs SET last_error='Bridge shipment needs reconciliation' WHERE shipment_id=?",
                                (row["shipment_id"],))
                    continue
                now = time.time()
                sent += con.execute("""INSERT OR IGNORE INTO bridge_pieces
                    (id,pirep_id,ref,flight,dest,description,status,sent_at,updated)
                    VALUES (?,?,?,?,?,?,'waiting',?,?)""",
                    (bridge_id, row["pirep_id"], piece["ref"], piece["arrived_flight"], piece["dest"], piece["description"], now, now)).rowcount
                con.execute("UPDATE bridge_handoffs SET state='published',last_error=NULL WHERE shipment_id=?", (row["shipment_id"],))
    return sent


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
                    con.rollback()
                    step_err = f"{step.__name__}: {e}"
            todo = pieces_to_send(con)
            sent = send_handoffs(con)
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
        STATUS.update(last_ok=STATUS["last_ok"] if step_err else time.time(), last_error=step_err,
                      sent=STATUS["sent"] + sent)
        return {"sent": sent}
    except Exception as e:  # a Bridge outage must never touch PAC itself
        STATUS["last_error"] = str(e)
        return {"error": str(e)}
    finally:
        _lock.release()


def watcher(*, sleep=None):
    def poll():
        try:
            result = sync()
        except Exception:
            STATUS.update(last_try=time.time(), last_error="Interline synchronization could not start.")
            raise
        if result.get("skipped") or result.get("busy"):
            return worker_health.IDLE
        if result.get("error") or STATUS["last_error"]:
            return worker_health.Outcome("retry", "Interline synchronization needs a retry. See the Interline status.")

    worker_health.periodic("interline", "Interline synchronization", poll, SYNC_EVERY_S, SYNC_EVERY_S,
                           logging.getLogger(__name__), clock=time, sleep=sleep, first_delay=SYNC_EVERY_S)


def piece_status(con, pirep_id):
    """For a PIREP page: where each piece of its village freight is now."""
    return [dict(r) for r in con.execute(
        "SELECT ref, dest, description, status, carrier_va, carrier_flight, delivered_at FROM bridge_pieces WHERE pirep_id=? ORDER BY ref",
        (pirep_id,))]


# ---------------------------------------------------------------- staff
def _commercial_administrator(con):
    import auth
    import staff_roles

    pilot = auth.session_pilot(con)
    if not pilot or not auth.same_origin_browser_request(current_app):
        return None
    return pilot["id"] if pilot["staff"] or staff_roles.has_ceo(con, pilot["id"]) else None


def _commercial_view(con):
    import auth

    if not _commercial_administrator(con):
        return {}
    saved = _meta(con, "commercial_inventory_v1", {})
    ids = con.execute("""SELECT b.shipment_id,b.from_va FROM bridge_inbound b
        JOIN cargo_shipments s ON s.id=b.shipment_id ORDER BY b.taken_at DESC LIMIT 12""").fetchall()
    return {"commercial": interline_commercial.policy(con), "commercial_backfill": saved,
            "commercial_awbs": [{**cargo_revenue.diagnostic(con, row["shipment_id"]), "partner": row["from_va"]} for row in ids],
            "commercial_confirmation": auth.ensure_website_csrf_scope()}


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
        commercial = _commercial_view(con)
        intake_handling = _meta(con, "intake_handling", {"count": 0, "shipments": []})
        pending = con.execute("SELECT COUNT(*) FROM bridge_handoffs WHERE state IN ('pending','sending')").fetchone()[0]
    finally:
        con.close()
    return {**commercial, "pending_handoffs": pending, "enabled": on, "url": url, "has_key": bool(key), "key_hint": (key[:7] + "…" + key[-4:]) if len(key) > 14 else "",
            "counts": counts, "recent": recent, "status": STATUS, "inbound": inbound, "inbound_recent": inbound_recent,
            "intake_handling": intake_handling,
            "partners": [{"code": m.get("code"), "name": m.get("name"), "gateways": sorted((m.get("gateways") or {}).keys())}
                         for m in group.PARTNERS.get("members") or [] if m.get("code") not in group.NOT_PARTNERS], "strips": {k: v for g in group.GATEWAYS.values() for k, v in g["strips"].items()},
            "gateway": group.GATEWAY, "gateways": {k: {"name": g["name"], "region": g["region"], "strips": len(g["strips"])} for k, g in group.GATEWAYS.items()}}


@bp.get("/api/staff/bridge")
def staff_bridge():
    return jsonify(_staff_view())


@bp.post("/api/staff/bridge")
def staff_bridge_save():
    b = request.json or {}
    if "commercial" in b:
        cfg = b["commercial"]
        with closing(C["db"]()) as con, con:
            con.execute("BEGIN IMMEDIATE")
            actor = _commercial_administrator(con)
            scope = session.get("hoppie_csrf_scope")
            if not actor or not scope or request.headers.get("X-Interline-Confirmation") != scope:
                return jsonify(error="An authorized administrator must confirm the Interline commercial policy."), 403
            if not isinstance(cfg, dict) or len(b) != 1:
                return jsonify(error="Save the commercial policy separately."), 400
            try:
                interline_commercial.change(con, cfg, actor)
            except ValueError as exc:
                return jsonify(error=str(exc)), 400
        return jsonify(_staff_view())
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


def partner_names():
    names = {m.get("code"): m.get("name") for m in group.PARTNERS.get("members") or []}
    names.setdefault("PRA", "Pagani Remote Aviation")
    return names


def outbound_view(con, me_id, now, names):
    pieces = con.execute("""SELECT b.*, p.flight_number, p.filed_at, p.dep, p.arr, p.pilot_id,
                                json_extract(p.detail, '$.dispatch.onward') AS onward,h.piece,h.otto_id,h.partner,h.arrived_at
                            FROM bridge_pieces b LEFT JOIN pireps p ON p.id = b.pirep_id
                            LEFT JOIN bridge_handoffs h ON b.ref=h.ref
                            WHERE b.sent_at > ? ORDER BY b.sent_at DESC LIMIT 60""", (now - 45 * 86400,)).fetchall()
    pids = {r["pilot_id"] for r in pieces if r["pilot_id"]}
    pilot_names = {r["id"]: r["name"] for r in con.execute(
        f"SELECT id, name FROM pilots WHERE id IN ({','.join('?' * len(pids))})", tuple(pids))} if pids else {}
    outbound = []
    for r in pieces:
        try:
            info = (json.loads(r["piece"]) if r["piece"] else
                    next((c for c in json.loads(r["onward"] or "[]") if c.get("ref") == r["ref"]), {}))
        except (TypeError, ValueError):
            info = {}
        status = r["status"] or "waiting"
        gw = info.get("gateway") or r["arr"] or ""
        partner = r["partner"] or info.get("partner") or ("PRA" if r["dest"] in (group.GATEWAYS.get(gw) or {}).get("strips", {}) else "")
        outbound.append({"ref": r["ref"], "description": r["description"] or info.get("desc") or "Freight", "pcs": info.get("pcs"), "lb": info.get("lb"),
                         "shc": [x for x in info.get("shc") or [] if x != "GEN"], "gateway": gw, "dest": r["dest"],
                         "dest_name": info.get("dest_name") or group.strip_name(r["dest"]), "flight": r["flight_number"] or r["flight"],
                         "flown_at": r["arrived_at"] or r["filed_at"] or r["sent_at"],
                         "pilot": OTTO_OPERATOR if r["otto_id"] else _short_name(pilot_names.get(r["pilot_id"]), r["pilot_id"]),
                         "mine": bool(me_id and r["pilot_id"] == me_id),
                         "status": "delivered" if status == "delivered" else "on_way" if status == "claimed" else "waiting",
                         "carrier": r["carrier_va"] or "", "carrier_name": names.get(r["carrier_va"]) or r["carrier_va"] or "",
                         "carrier_flight": r["carrier_flight"] or "", "delivered_at": r["delivered_at"] or "",
                         "updated": r["updated"] or r["sent_at"],
                         "partner": partner, "fly_there": _members_for(gw, r["dest"]) or ([partner] if partner else [])})

    for row in interline_handoffs.pending(con):
        piece = json.loads(row["piece"])
        outbound.append({"ref": row["ref"], "description": piece["description"], "gateway": piece["gateway"],
                         "dest": piece["dest"], "dest_name": piece["dest_name"], "flight": piece["arrived_flight"],
                         "flown_at": row["arrived_at"], "pilot": OTTO_OPERATOR if row["otto_id"] else "",
                         "status": "sync_pending" if row["last_error"] else "handoff_pending",
                         "lb": piece["lb"], "pcs": piece["pcs"], "shc": piece["shc"], "partner": row["partner"], "fly_there": [row["partner"]]})
    outbound.sort(key=lambda item: item["flown_at"] or 0, reverse=True)
    return outbound


def member_view():
    city = lambda i: ((C.get("airports") or {}).get(i) or {}).get("city") or group.strip_name(i)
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
    return members


def interline_view(con, me_id=None, now=None):
    now = now or time.time()
    routes = C["routes"]()
    city = lambda i: ((C.get("airports") or {}).get(i) or {}).get("city") or group.strip_name(i)
    names = partner_names()

    waiting = []
    for b in con.execute("""SELECT i.bridge_id,i.shipment_id,i.from_va,i.gateway,i.dest,i.taken_at,i.status AS sync_status,
                               s.current_station,s.status AS ship_status,s.reserved_booking_key,s.awb,
                               s.commodity,s.pieces,s.gross_weight_lbs,s.data,o.status AS otto_status,
                               c.data IS NOT NULL AS human_in_transit
        FROM bridge_inbound i JOIN cargo_shipments s ON s.id=i.shipment_id
        LEFT JOIN otto_flights o ON s.reserved_booking_key LIKE 'OTTO:%' AND o.id=substr(s.reserved_booking_key,6)
        LEFT JOIN acars_checkpoints c ON c.pilot_id=substr(s.reserved_booking_key,1,instr(s.reserved_booking_key,':')-1)
             AND c.booking_at=CAST(substr(s.reserved_booking_key,instr(s.reserved_booking_key,':')+1) AS REAL)
        WHERE i.status IN ('taken','releasing') OR (i.status='delivered' AND i.delivered_at>?)
        ORDER BY i.taken_at DESC LIMIT 500""", (now - 45 * 86400,)).fetchall():
        try:
            data = json.loads(b["data"] or "{}")
        except (TypeError, ValueError):
            data = {}
        at = b["current_station"] or b["gateway"]
        warehouse = b["ship_status"] in ("AT_STATION", "HELD_AT_STATION") and not b["reserved_booking_key"]
        route, via = _onward_route(routes, at, b["dest"], b["gross_weight_lbs"] or 0) if warehouse else (None, None)
        left = INBOUND_MAX_DAYS * 86400 - (now - (b["taken_at"] or now)) if warehouse and at == b["gateway"] else None
        phase = (("awaiting" if at == b["gateway"] else "intermediate") if warehouse else
                 "in_transit" if b["human_in_transit"] or b["otto_status"] in ("Enroute", "Settling") else
                 "reserved" if b["ship_status"] == "BOOKED" else
                 "delivered" if b["sync_status"] == "delivered" else "sync_pending")
        waiting.append({"id": b["shipment_id"], "awb": b["awb"], "phase": phase, "description": b["commodity"] or b["bridge_id"], "pcs": b["pieces"], "lb": round(b["gross_weight_lbs"] or 0),
                        "shc": [x for x in data.get("shc") or [] if x != "GEN"], "at": at, "at_name": city(at), "dest": b["dest"],
                        "dest_name": (data.get("destination") or {}).get("city") or city(b["dest"]), "from_va": b["from_va"],
                        "from_name": names.get(b["from_va"]) or b["from_va"], "arrived_flight": (data.get("interline") or {}).get("arrived_flight") or "",
                        "waiting_s": max(0, now - (b["taken_at"] or now)), "giveback_s": max(0, left) if left is not None else None,
                        "booked": bool(b["reserved_booking_key"]),
                        "route": {"id": route["id"], "from": at, "to": route["destination"]["icao"], "via": via} if route else None})

    outbound = outbound_view(con, me_id, now, names)
    for item in outbound:
        item.pop("partner", None)
    month = time.strftime("%Y-%m", time.gmtime(now))
    month_start = calendar.timegm(time.strptime(month + "-01", "%Y-%m-%d"))
    delivered = con.execute("SELECT COUNT(*) FROM bridge_pieces WHERE status='delivered' AND delivered_at LIKE ?", (month + "%",)).fetchone()[0] \
        + con.execute("SELECT COUNT(*) FROM bridge_inbound WHERE status='delivered' AND delivered_at >= ?", (month_start,)).fetchone()[0]
    moving = con.execute("SELECT COUNT(*) FROM bridge_pieces WHERE status != 'delivered' AND status != 'released'").fetchone()[0] + sum(row["phase"] != "delivered" for row in waiting) + sum(
        row["status"] in ("sync_pending", "handoff_pending") for row in outbound)

    members = member_view()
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
        if request.args.get("workspace") == "marketplace":
            from bridge_marketplace import marketplace

            con.execute("BEGIN")
            data = marketplace(con, me["id"], request.args, time.time())
            if data is None:
                return jsonify(error="Interline shipment not found."), 404
            return jsonify(data), 200, {"Cache-Control": "private, no-store"}
        return jsonify(interline_view(con, me.get("id")))
    finally:
        con.close()
