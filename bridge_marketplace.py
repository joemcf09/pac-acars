"""Read-only PAC marketplace over the existing Bridge cache and cargo ledger."""
import calendar
import math
import time

import bridge
import cargo_network


RECENT = 45 * 86400
OWNED = """(s.reserved_booking_key IS NOT NULL AND substr(s.reserved_booking_key,1,length(:owner))=:owner)"""
INBOUND = f"""WITH inbound AS (
    SELECT s.id,s.awb,s.origin,COALESCE(s.current_station,i.gateway) AS station,i.dest,i.gateway,
           i.bridge_id,i.from_va AS partner,i.taken_at,i.status AS bridge_status,i.delivered_at,
           s.commodity,s.pieces,s.gross_weight_lbs AS pounds,s.data,s.status AS shipment_status,
           s.reserved_booking_key,s.claimed_until,
           CASE WHEN json_valid(s.data) THEN json_extract(s.data,'$.deadline') END AS deadline,
           ({OWNED} OR (s.claimed_by=:pilot AND s.claimed_until>=:now AND s.reserved_booking_key IS NULL
             AND s.status IN ('AT_STATION','HELD_AT_STATION'))) AS mine,
           (s.claimed_by=:pilot AND s.claimed_until>=:now) AS own_hold,
           CASE WHEN i.status='delivered' THEN 'delivered'
             WHEN i.status='released' THEN 'released'
             WHEN o.status='Settling' THEN 'awaiting_delivery'
             WHEN o.status='Enroute' OR c.booking_at IS NOT NULL THEN 'in_transit'
             WHEN s.reserved_booking_key IS NOT NULL OR s.status='BOOKED' THEN 'reserved'
             WHEN i.status='taken' AND s.status IN ('AT_STATION','HELD_AT_STATION')
                  AND s.pieces>0 AND s.gross_weight_lbs>0
                  AND NOT EXISTS (SELECT 1 FROM bridge_inbound d WHERE d.shipment_id=s.id AND d.rowid<>i.rowid)
                  AND COALESCE(s.security_status,'') IN ('','SPX','SCO','SHR') THEN
               CASE WHEN s.claimed_until>=:now AND s.claimed_by IS NOT NULL THEN 'held'
                 WHEN COALESCE(s.current_station,i.gateway)=i.gateway THEN 'available' ELSE 'intermediate' END
             ELSE 'sync_pending' END AS phase,
           CASE WHEN {OWNED} AND json_valid(b.data) THEN json_extract(b.data,'$.flight_number') END AS flight
    FROM bridge_inbound i JOIN cargo_shipments s ON s.id=i.shipment_id
    LEFT JOIN otto_flights o ON s.reserved_booking_key=('OTTO:' || o.id)
    LEFT JOIN acars_checkpoints c ON c.pilot_id=substr(s.reserved_booking_key,1,instr(s.reserved_booking_key,':')-1)
         AND ABS(c.booking_at-CAST(substr(s.reserved_booking_key,instr(s.reserved_booking_key,':')+1) AS REAL))<0.001
    LEFT JOIN bookings b ON b.pilot_id=:pilot AND {OWNED}
         AND ABS(b.requested_at-CAST(substr(s.reserved_booking_key,length(:owner)+1) AS REAL))<0.001
    WHERE i.rowid=(SELECT MIN(j.rowid) FROM bridge_inbound j WHERE j.shipment_id=s.id)
) """
VISIBLE = "(bridge_status IN ('taken','releasing') OR (bridge_status='delivered' AND delivered_at>=:recent))"
READY = "(phase IN ('available','intermediate') OR (phase='held' AND own_hold))"
PERSONAL = "mine AND phase IN ('reserved','held','in_transit','awaiting_delivery')"
MOVEMENTS = """'FLIGHT_ARRIVAL','INTERLINE_RECEIVED','INTERLINE_PARTNER_ACCEPTED','INTERLINE_PARTNER_DELIVERED',
    'INTERLINE_PARTNER_RELEASED','TRANSFER_BOOKED','TRANSFER_RELEASED','TRANSFER_CANCELLED','BOOKING_REINSTATED','CLAIMED'"""
HISTORY_MOVEMENTS = "'FLIGHT_ARRIVAL','TRANSFER_RELEASED','TRANSFER_CANCELLED','BOOKING_REINSTATED'"
SORTS = {"deadline":"CASE WHEN typeof(deadline) IN ('real','integer') AND deadline>0 AND deadline<253402300800 THEN deadline END ASC NULLS LAST",
         "weight":"pounds DESC", "station":"station ASC", "recent":"taken_at DESC"}


def positive_number(value, default):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) and number >= 0 else default


def page_settings(args, total):
    size = args.get("size", 25, type=int)
    size = size if size in (25, 50, 100) else 25
    pages = max(1, math.ceil(total / size))
    page = max(1, min(pages, args.get("page", 1, type=int)))
    return dict(size=size, page=page, pages=pages, total=total)


def inbound_card(row, now, names):
    row = dict(row)
    data = cargo_network.shipment_data(row.pop("data"))
    bridge_id = row.pop("bridge_id")
    own_hold = row.pop("own_hold")
    mine = row.pop("mine")
    row.pop("reserved_booking_key", None)
    status = row.pop("bridge_status")
    ready = row["phase"] in ("available", "intermediate") or (row["phase"] == "held" and own_hold)
    code = row["partner"]
    row.update(ready=bool(ready), can_hold=bool(ready and not own_hold), can_release=bool(own_hold and row["phase"] == "held"),
               mine=bool(mine), partner_name=names.get(code) or code, description=row.pop("commodity") or bridge_id,
               handling=[code for code in data.get("shc") or [] if code != "GEN"],
               deadline=row["deadline"] if cargo_network.valid_deadline(row["deadline"]) else None,
               arrived_flight=(data.get("interline") or {}).get("arrived_flight"),
               giveback_s=max(0, bridge.INBOUND_MAX_DAYS * 86400 - (now - (row["taken_at"] or now)))
               if ready and row["station"] == row["gateway"] and status == "taken" else None)
    if not mine:
        row.pop("claimed_until", None)
    return row


def suggest(routes, row):
    mission, via = bridge._onward_route(routes, row["station"], row["dest"], row["pounds"] or 0)
    if mission:
        return dict(id=mission["id"], station=mission["destination"]["icao"], via=via,
                    aircraft=mission.get("aircraft") or [])
    return None


def inventory_filter(args):
    where = []
    binds = {}
    for key, column in (("destination", "dest"), ("partner", "partner")):
        if value := args.get(key, "").strip().upper()[:12]:
            binds[key] = value
            where.append(f"UPPER({column})=:{key}")
    if value := args.get("q", "").strip()[:80]:
        binds["search"] = f"%{value}%"
        where.append("(awb LIKE :search OR commodity LIKE :search OR bridge_id LIKE :search)")
    minimum = positive_number(args.get("minimum"), 0)
    maximum = positive_number(args.get("maximum"), None)
    if minimum:
        binds["minimum"] = minimum
        where.append("pounds>=:minimum")
    if maximum is not None:
        binds["maximum"] = maximum
        where.append("pounds<=:maximum")
    return where, binds


def filter_sql(terms):
    return " WHERE " + " AND ".join(terms) if terms else ""


def inventory(con, args, binds, now, names, tab):
    where, filtered = inventory_filter(args)
    binds = {**binds, **filtered}
    if tab == "reservations":
        base = [VISIBLE, PERSONAL]
    else:
        status = args.get("availability")
        base = [VISIBLE]
        if status == "intermediate":
            base.append("phase='intermediate'")
        elif status != "network":
            base.append(READY)
    options = []
    if tab == "available":
        stations = con.execute(INBOUND + "SELECT station,COUNT(*) AS shipments FROM inbound" +
                               filter_sql(base + where + ["station <> ''"]) + " GROUP BY station ORDER BY station", binds)
        options = [dict(row) for row in stations]
    partner_filter = base + [item for item in where if item != "UPPER(partner)=:partner"]
    partners = [row[0] for row in con.execute(INBOUND + "SELECT DISTINCT partner FROM inbound" +
                                            filter_sql(partner_filter + ["partner <> ''"]) + " ORDER BY partner", binds)]
    station = args.get("station", "").strip().upper()[:4]
    if station and tab == "available":
        binds["station"] = station
        where.append("station=:station")
    clause = filter_sql(base + where)
    total = con.execute(INBOUND + "SELECT COUNT(*) FROM inbound" + clause, binds).fetchone()[0]
    paging = page_settings(args, total)
    rows = con.execute(INBOUND + "SELECT * FROM inbound" + clause +
                       f" ORDER BY {SORTS.get(args.get('sort'), SORTS['deadline'])},id LIMIT :size OFFSET :offset",
                       {**binds, **paging, "offset": (paging["page"] - 1) * paging["size"]})
    return {**paging, "rows":[inbound_card(row, now, names) for row in rows],
            "stations":options, "partners":[dict(code=code, name=names.get(code) or code) for code in partners]}


def history(con, args, binds, now, names):
    scope = args.get("scope")
    if scope == "network":
        rows = bridge.outbound_view(con, binds["pilot"], now, names)
        for row in rows:
            row.update(id=row["ref"], partner=row.get("partner") or row["carrier"], phase=row["status"], event_time=row["flown_at"],
                       station=row["gateway"], pounds=row["lb"], awb=row["ref"])
        return filtered_history(rows, args, names)

    events = con.execute(INBOUND + f"""
        SELECT i.id,i.awb,i.partner,i.dest,i.commodity AS description,i.pieces,i.pounds,
               m.event_type,m.event_time,m.to_station AS station,m.flight_number AS flight,m.status,
               CASE WHEN json_valid(m.details) THEN json_extract(m.details,'$.action') END AS release_action
        FROM cargo_movements m JOIN inbound i ON i.id=m.shipment_id
        WHERE m.pilot_id=:pilot AND m.event_time>=:recent AND m.event_type IN ({HISTORY_MOVEMENTS})
        ORDER BY m.event_time DESC,m.id DESC LIMIT 500""", binds)
    rows = []
    for record in events:
        row = dict(record)
        event = row.pop("event_type")
        action = row.pop("release_action")
        phase = {"TRANSFER_RELEASED": "expired" if action == "idle" else "released",
                 "TRANSFER_CANCELLED": "expired" if action == "expired" else "cancelled",
                 "BOOKING_REINSTATED": "reinstated"}.get(event)
        row["phase"] = phase or ("delivered" if row["status"] in ("DELIVERED","DELIVERED_LATE") else "movement")
        rows.append(row)
    own = [row for row in bridge.outbound_view(con, binds["pilot"], now, names) if row.get("mine")]
    for row in own:
        row.update(id=row["ref"], partner=row.get("partner") or row["carrier"], phase=row["status"], event_time=row["flown_at"],
                   station=row["gateway"], pounds=row["lb"], awb=row["ref"])
    return filtered_history(rows + own, args, names)


def filtered_history(rows, args, names):
    partner = args.get("partner", "")
    status = args.get("status", "")
    start = args.get("from", "")
    end = args.get("to", "")
    partners = sorted({row["partner"] for row in rows if row["partner"]})
    result = []
    for row in rows:
        date = time.strftime("%Y-%m-%d", time.gmtime(row["event_time"] or 0))
        if (not partner or row["partner"] == partner) and (not status or row["phase"] == status) and (
                not start or date >= start) and (not end or date <= end):
            row["partner_name"] = names.get(row["partner"]) or row["partner"]
            result.append(row)
    result.sort(key=lambda row: row["event_time"] or 0, reverse=True)
    paging = page_settings(args, len(result))
    offset = (paging["page"] - 1) * paging["size"]
    return {**paging, "rows":result[offset:offset + paging["size"]],
            "partners":[dict(code=code, name=names.get(code) or code) for code in partners]}


def shipment(con, binds, identity, now, names, *, handoff=False):
    if not 1 <= len(identity) <= 100:
        return None
    binds = {**binds, "id":identity}
    if handoff:
        result = next((item for item in bridge.outbound_view(con, binds["pilot"], now, names)
                       if item["ref"] == identity), None)
        return dict(handoff=result) if result else None
    row = con.execute(INBOUND + """SELECT * FROM inbound WHERE id=:id AND (""" + VISIBLE + f"""
        OR (EXISTS (SELECT 1 FROM cargo_movements m WHERE m.shipment_id=inbound.id AND m.pilot_id=:pilot
                    AND m.event_time>=:recent AND m.event_type IN ({HISTORY_MOVEMENTS}))))""", binds).fetchone()
    if not row:
        return None
    record = inbound_card(row, now, names)
    if record["ready"]:
        record["route"] = suggest(bridge.C["routes"](), record)
    events = con.execute(f"""SELECT event_type,event_time,from_station,to_station,status,
        CASE WHEN pilot_id=:pilot OR event_type IN ('FLIGHT_ARRIVAL','INTERLINE_RECEIVED',
            'INTERLINE_PARTNER_ACCEPTED','INTERLINE_PARTNER_DELIVERED') THEN flight_number END AS flight
        FROM cargo_movements WHERE shipment_id=:id AND event_type IN ({MOVEMENTS})
        AND (pilot_id=:pilot OR event_type IN ('FLIGHT_ARRIVAL','INTERLINE_RECEIVED','INTERLINE_PARTNER_ACCEPTED',
                                              'INTERLINE_PARTNER_DELIVERED','INTERLINE_PARTNER_RELEASED'))
        ORDER BY event_time DESC,id DESC LIMIT 50""", binds)
    return dict(shipment=record, movements=[dict(event) for event in events])


def marketplace(con, pilot, args, now):
    binds = dict(pilot=pilot, owner=pilot + ":", now=now, recent=now-RECENT)
    names = bridge.partner_names()
    if identity := args.get("shipment"):
        return shipment(con, binds, identity, now, names, handoff=args.get("kind") == "handoff")
    tab = args.get("tab", "available")
    result = history(con, args, binds, now, names) if tab == "history" else inventory(con, args, binds, now, names, tab)
    if args.get("summary") != "1":
        return result
    stats = dict(con.execute(INBOUND + f"""SELECT COUNT(*) FILTER (WHERE {READY}) AS available,
        COALESCE(SUM(pounds) FILTER (WHERE {READY}),0) AS available_lbs,
        COUNT(*) FILTER (WHERE {PERSONAL}) AS reservations,
        COUNT(*) FILTER (WHERE phase='in_transit') AS in_transit,
        COUNT(*) FILTER (WHERE phase<>'delivered') AS inbound_current
        FROM inbound WHERE {VISIBLE}""", binds).fetchone())
    month = time.strftime("%Y-%m", time.gmtime(now))
    month_start = calendar.timegm(time.strptime(month + "-01", "%Y-%m-%d"))
    stats["delivered_month"] = con.execute("SELECT COUNT(*) FROM bridge_pieces WHERE status='delivered' AND delivered_at LIKE ?",
                                           (month + "%",)).fetchone()[0] + con.execute(
        "SELECT COUNT(*) FROM bridge_inbound WHERE status='delivered' AND delivered_at>=?", (month_start,)).fetchone()[0]
    stats["moving"] = stats.pop("inbound_current") + con.execute(
        "SELECT COUNT(*) FROM bridge_pieces WHERE status NOT IN ('delivered','released')").fetchone()[0] + len(bridge.interline_handoffs.pending(con))
    members = bridge.member_view()
    stats["members"] = len(members) + 1
    location = con.execute("SELECT location FROM pilots WHERE id=?", (pilot,)).fetchone()
    on, url, _ = bridge._cfg()
    state = bridge.STATUS.copy()
    return dict(result, stats=stats, members=members, location=location[0] if location else None, enabled=on,
                bridge_url=url, updated=state["last_ok"], sync_problem=bool(state["last_error"]))
