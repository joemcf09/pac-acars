"""Derived recovery availability shared by pilots, cargo management and Otto."""

import json

import cargo_discretionary
import cargo_network

HOUR = 3600
DAY = 24 * HOUR
LABELS = {
    "standard": "Standard freight",
    "onward": "Onward service available",
    "awaiting": "Awaiting onward service",
    "no_onward": "No known onward service",
    "due": "Approaching deadline",
    "overdue": "Overdue",
    "repeated": "Repeated discretionary transfers",
    "recovered": "Recovered",
    "delivered": "Delivered",
    "investigate": "Staff investigation",
}
REASONS = {
    "onward": "An onward route is published for this shipment.",
    "awaiting": "Freight is waiting at an intermediate station.",
    "no_onward": "No eligible onward route is published from this station.",
    "due": "The customer delivery deadline is approaching.",
    "overdue": "The original customer deadline has passed.",
    "repeated": "The waybill has undergone repeated discretionary transfers.",
    "recovered": "A verified onward movement followed the last discretionary transfer.",
    "delivered": "The waybill reached its final destination.",
    "investigate": "Review the operational movement and current custody.",
}
CATEGORIES = {"": "1", "recovery": "recovery_class <> 'standard'", "urgent": "urgency >= 2",
              "overdue": "deadline_status='overdue'", "standard": "recovery_class='standard'"}


def available(con, settings):
    return settings.get("unified_persistent_cargo") is True or con.execute(
        "SELECT 1 FROM cargo_discretionary_movements LIMIT 1").fetchone() is not None


def threshold(settings, key):
    value = settings.get(key)
    lo, hi = LIMITS[key]
    return value if type(value) is int and lo <= value <= hi else cargo_discretionary.DEFAULTS[key]


LIMITS = {
    "cargo_discretionary_repeat_count": (2, 50),
    "cargo_discretionary_aging_hours": (1, 720),
    "cargo_discretionary_deadline_hours": (1, 168),
}


def route_evidence(routes):
    return json.dumps(sorted({
        (r["origin"]["icao"], r["destination"]["icao"], r.get("customer_ref") or "")
        for r in routes if r.get("category") == "Scheduled" and not (r.get("contract") or r.get("contract_id"))
    }), separators=(",", ":"))


def cte(con, routes, settings, now, *, pilot=None, station=None, selected=None, discretionary_only=False):
    """Select from recovery_rows. The first CTE is restricted to live stock or indexed DC-05 history."""
    ids, awbs = cargo_network.current_manifest_refs(con, include_otto=True)
    params = [route_evidence(routes), now, now + threshold(settings, "cargo_discretionary_deadline_hours") * HOUR,
              now - threshold(settings, "cargo_discretionary_aging_hours") * HOUR,
              threshold(settings, "cargo_discretionary_repeat_count"), pilot or "",
              json.dumps(sorted(ids)), json.dumps(sorted(awbs))]
    scope = """SELECT s.id FROM cargo_shipments s WHERE s.status IN ('AT_STATION','HELD_AT_STATION')"""
    if discretionary_only:
        scope = """SELECT DISTINCT shipment_id AS id FROM cargo_discretionary_movements
            WHERE state IN ('completed','diverted','released','pending_review')"""
    limits = []
    if station:
        limits.append("s.current_station=?")
        params.append(station)
    if selected is not None:
        limits.append("s.id IN (SELECT value FROM json_each(?))")
        params.append(json.dumps(selected))
    filters = (" WHERE " + " AND ".join(limits)) if limits else ""
    local_partner = "0"
    if cargo_network.bridge_inbound_exists(con):
        local_partner = """(SELECT COUNT(*)=1 AND MIN(b.status)='taken' FROM bridge_inbound b WHERE b.shipment_id=s.id)"""
    return f"""WITH
    lanes AS MATERIALIZED (
        SELECT json_extract(value,'$[0]') AS dep,json_extract(value,'$[1]') AS arr,
            json_extract(value,'$[2]') AS customer FROM json_each(?)
    ), rules(now,warning,aging,repeats,pilot) AS (VALUES(?,?,?,?,?)),
    protected_ids AS MATERIALIZED (SELECT value AS id FROM json_each(?)),
    protected_awbs AS MATERIALIZED (SELECT value AS awb FROM json_each(?)),
    scope AS ({scope}),
    clocks AS MATERIALIZED (
        SELECT s.id,s.status,s.origin,s.current_station,s.destination,s.created_at,s.gross_weight_lbs,
            CASE WHEN s.booking_key LIKE 'INTERLINE:%' OR json_type(document0.value,'$.interline')='object'
                 THEN 'interline' WHEN s.booking_key LIKE 'ORDER:%' THEN 'order'
                 WHEN s.booking_key LIKE 'RECOVERY:%' THEN 'split' ELSE 'legacy' END AS source,
            (s.status IN ('AT_STATION','HELD_AT_STATION') AND s.reserved_booking_key IS NULL
             AND (s.claimed_by IS NULL OR s.claimed_until < rules.now OR s.claimed_by=rules.pilot)
             AND COALESCE(s.security_status,'') IN ('','SPX','SCO','SHR')
             AND s.gross_weight_lbs>0 AND s.pieces>0 AND json_valid(s.data)
             AND json_extract(document0.value,'$.pieces')=s.pieces
             AND json_extract(document0.value,'$.weight_lbs')=s.gross_weight_lbs
             AND json_array_length(document0.value,'$.unit_details')>0
             AND json_extract(document0.value,'$.contract') IS NULL AND json_extract(document0.value,'$.contract_id') IS NULL
             AND (s.booking_key NOT LIKE 'INTERLINE:%' AND COALESCE(json_type(document0.value,'$.interline'),'')<>'object'
                  OR {local_partner})
             AND s.id NOT IN (SELECT id FROM protected_ids)
             AND s.awb NOT IN (SELECT awb FROM protected_awbs)) AS selectable,
            (SELECT CASE WHEN json_valid(details) THEN json_extract(details,'$.deadline') END
             FROM cargo_movements WHERE shipment_id=s.id AND event_type='ORDER_RECEIVED'
             AND s.booking_key LIKE 'ORDER:%' ORDER BY event_time,id LIMIT 1) AS receipt_due,
            json_extract(document0.value,'$.deadline') AS data_due,
            COALESCE((SELECT m.event_time FROM cargo_movements m WHERE m.shipment_id=s.id
                      AND m.event_type IN ('FLIGHT_ARRIVAL','FLIGHT_REJECTED','FLIGHT_REINSTATED','FLIGHT_NOT_CREDITED',
                          'ORDER_RECEIVED','INTERLINE_RECEIVED','SPLIT_LOAD_WAITING')
                      AND m.to_station=s.current_station ORDER BY m.event_time DESC,m.id DESC LIMIT 1),s.created_at) AS since,
            (SELECT COUNT(*) FROM cargo_discretionary_movements x WHERE x.shipment_id=s.id
             AND x.state IN ('completed','diverted')) AS transfers,
            (SELECT MAX(x.completed_at) FROM cargo_discretionary_movements x WHERE x.shipment_id=s.id
             AND x.state IN ('completed','diverted')) AS last_transfer,
            (SELECT x.actor FROM cargo_discretionary_movements x WHERE x.shipment_id=s.id
             AND x.state IN ('completed','diverted','released','pending_review') ORDER BY x.id LIMIT 1) AS actor,
            (SELECT x.channel FROM cargo_discretionary_movements x WHERE x.shipment_id=s.id
             AND x.state IN ('completed','diverted','released','pending_review') ORDER BY x.id LIMIT 1) AS channel,
            (SELECT x.state FROM cargo_discretionary_movements x WHERE x.shipment_id=s.id
             ORDER BY x.id DESC LIMIT 1) AS release_state,
            COALESCE(json_extract(document0.value,'$.customer_ref'),'') AS customer,
            CASE WHEN json_extract(document0.value,'$.truck_from')=s.current_station THEN 1 ELSE 0 END AS road
        FROM scope JOIN cargo_shipments s ON s.id=scope.id
        JOIN json_each(json_array(CASE WHEN json_valid(s.data) THEN s.data ELSE '{{}}' END)) document0
        CROSS JOIN rules
        {filters}
    ), markets AS MATERIALIZED (
        SELECT DISTINCT current_station,destination,origin,customer FROM clocks
    ), evidence AS MATERIALIZED (
        SELECT m.*, EXISTS(SELECT 1 FROM lanes WHERE dep=m.current_station AND arr=m.destination
               AND customer IN ('',m.customer)) AS direct,
            (SELECT a.arr FROM lanes a JOIN lanes b ON b.dep=a.arr AND b.arr=m.destination
             WHERE a.dep=m.current_station AND a.arr NOT IN (m.origin,m.current_station,m.destination)
             AND a.customer IN ('',m.customer) AND b.customer IN ('',m.customer)
             ORDER BY a.arr LIMIT 1) AS via
        FROM markets m
    ), normalized AS (
        SELECT clocks.*,evidence.direct,evidence.via,
            CASE WHEN typeof(receipt_due) IN ('integer','real') AND receipt_due>0 AND receipt_due<253402300800
                THEN receipt_due WHEN typeof(data_due) IN ('integer','real') AND data_due>0 AND data_due<253402300800
                THEN data_due END AS deadline FROM clocks JOIN evidence USING(current_station,destination,origin,customer)
    ), derived AS (
        SELECT n.*, CASE WHEN deadline IS NULL THEN 'unknown' WHEN deadline<rules.now THEN 'overdue'
                   WHEN deadline<=rules.warning THEN 'due' ELSE 'current' END AS deadline_status,
            CASE WHEN status IN ('DELIVERED','DELIVERED_LATE') THEN 'delivered'
                 WHEN status IN ('EXCEPTION','WITHDRAWN') OR release_state='pending_review'
                      OR release_state='diverted' AND since<=last_transfer THEN 'investigate'
                 WHEN deadline<rules.now THEN 'overdue'
                 WHEN deadline<=rules.warning THEN 'due'
                 WHEN transfers>=rules.repeats THEN 'repeated'
                 WHEN NOT (direct OR via IS NOT NULL OR road) AND
                      (since<=rules.aging OR status='HELD_AT_STATION') THEN 'no_onward'
                 WHEN last_transfer IS NOT NULL AND since>last_transfer AND (direct OR via IS NOT NULL OR road) THEN 'recovered'
                 WHEN transfers>0 AND (direct OR via IS NOT NULL OR road) THEN 'onward'
                 WHEN transfers>0 OR since<=rules.aging OR status='HELD_AT_STATION' THEN 'awaiting'
                 ELSE 'standard' END AS recovery_class
        FROM normalized n CROSS JOIN rules
    ), recovery_rows AS MATERIALIZED (
        SELECT *, CASE deadline_status WHEN 'overdue' THEN 3 WHEN 'due' THEN 2 ELSE
            CASE WHEN recovery_class IN ('repeated','no_onward','investigate') THEN 1 ELSE 0 END END AS urgency
        FROM derived
    ) """, params


def public(row, now):
    kind = row["recovery_class"]
    return dict(classification=kind, label=LABELS[kind], reason=REASONS.get(kind),
                hours_since_movement=round(max(0, now-row["since"])/HOUR, 1), urgency=row["urgency"],
                onward="scheduled" if row["direct"] else "connection" if row["via"] else "ground" if row["road"] else None,
                next_station=row["destination"] if row["direct"] or row["road"] else row["via"])


def tag_release(con, booking, routes, settings, now, *, pilot=None):
    ids = booking.get("cargo_transfer_ids")
    if not ids or booking.get("rotation_aboard") or not available(con, settings):
        return
    sql, params = cte(con, routes, settings, now, pilot=pilot,
                      station=booking["mission"]["origin"]["icao"], selected=ids)
    rows = con.execute(sql + """SELECT id,recovery_class FROM recovery_rows
        WHERE selectable AND recovery_class NOT IN ('standard','delivered')""", params)
    if tags := {row["id"]: row["recovery_class"] for row in rows}:
        booking["cargo_recovery"] = tags


def performance(con, now):
    """Use verified PIREPs and completed Otto operations, counting flight costs once."""
    rows = con.execute("""WITH arrived AS MATERIALIZED (
        SELECT m.shipment_id,m.event_time,m.status,m.pirep_id,
               json_extract(details,'$.otto_id') AS otto_id,
               json_extract(details,'$.customer_deadline') AS deadline,s.gross_weight_lbs
        FROM cargo_movements m JOIN cargo_shipments s ON s.id=m.shipment_id
        WHERE m.event_time>=? AND m.event_type='FLIGHT_ARRIVAL'
          AND CASE WHEN json_valid(details) THEN json_type(details,'$.recovery_class')='text' ELSE 0 END
          AND m.status IN ('AT_STATION','DELIVERED','DELIVERED_LATE')
    ), verified AS MATERIALIZED (
        SELECT a.*,'human' AS channel,'PIREP:'||p.id AS flight,p.cost AS cost
        FROM arrived a JOIN pireps p ON p.id=a.pirep_id AND p.review_status='Accepted' AND p.demo=0
        UNION ALL
        SELECT a.*,'otto','OTTO:'||f.id,f.cost FROM arrived a JOIN otto_flights f ON f.id=a.otto_id
        WHERE f.status='Completed'
    )
    SELECT v.channel,COUNT(DISTINCT v.flight) AS flights,
           (SELECT SUM(c.cost) FROM (SELECT DISTINCT flight,cost FROM verified WHERE channel=v.channel) c) AS costs,
           (SELECT SUM(q.gross_weight_lbs) FROM (SELECT DISTINCT shipment_id,gross_weight_lbs
                FROM verified WHERE channel=v.channel) q) AS net_lbs,
           COUNT(DISTINCT v.shipment_id) AS recovered_awbs,
           COUNT(DISTINCT CASE WHEN v.event_time>=? THEN v.shipment_id END) AS recovered_24h,
           COUNT(DISTINCT CASE WHEN v.status IN ('DELIVERED','DELIVERED_LATE') THEN v.shipment_id END) AS final_awbs,
           COUNT(DISTINCT CASE WHEN v.deadline IS NOT NULL AND v.status='DELIVERED' THEN v.shipment_id END) AS on_time,
           COUNT(DISTINCT CASE WHEN v.deadline IS NOT NULL AND v.status='DELIVERED_LATE' THEN v.shipment_id END) AS delivered_overdue
    FROM verified v GROUP BY v.channel""", (now-7*DAY, now-DAY))
    return [dict(row) for row in rows]


def staff_report(con, routes, settings, args, now):
    match, values = [], []
    for key, column in (("station", "current_station"), ("destination", "destination"),
                        ("deadline", "deadline_status"), ("classification", "recovery_class"),
                        ("actor", "actor"), ("source", "source")):
        if value := args.get(key, "").strip()[:80]:
            match.append(f"r.{column}=?")
            values.append(value.upper() if key in ("station", "destination", "actor") else value)
    if args.get("onward") in ("yes", "no"):
        match.append(("" if args["onward"] == "yes" else "NOT ") + "(r.direct OR r.via IS NOT NULL OR r.road)")
    for key, sql in (("age", "r.since<=?"), ("transfers", "r.transfers>=?")):
        if value := args.get(key, ""):
            if len(value) > 5 or not value.isascii() or not value.isdigit():
                raise ValueError("Enter a whole number for minimum age and transfers.")
            match.append(sql)
            values.append(now - int(value)*HOUR if key == "age" else int(value))
    prefix, params = cte(con, routes, settings, now, station=args.get("station", "").strip().upper() or None,
                         discretionary_only=True)
    where = " WHERE " + " AND ".join(match) if match else ""
    waiting = "r.status IN ('AT_STATION','HELD_AT_STATION')"
    summary = dict(con.execute(prefix + f"""SELECT COUNT(*) AS total,
        COUNT(*) FILTER(WHERE {waiting}) AS on_hand,
        COALESCE(SUM(r.gross_weight_lbs) FILTER(WHERE {waiting}),0) AS net_lbs,
        COUNT(DISTINCT r.current_station) FILTER(WHERE {waiting}) AS stations,
        COUNT(*) FILTER(WHERE {waiting} AND NOT (r.direct OR r.via IS NOT NULL OR r.road)) AS no_onward,
        COUNT(*) FILTER(WHERE {waiting} AND r.deadline_status='due') AS due,
        COUNT(*) FILTER(WHERE {waiting} AND r.deadline_status='overdue') AS overdue,
        COUNT(*) FILTER(WHERE {waiting} AND r.transfers>=?) AS repeated
        FROM recovery_rows r""" + where, (*params, threshold(settings, "cargo_discretionary_repeat_count"), *values)).fetchone())
    page = max(1, args.get("page", 1, type=int))
    size = 25
    pages = max(1, (summary["total"] + size - 1)//size)
    page = min(page, pages)
    rows = con.execute(prefix + """SELECT r.*,s.awb,s.commodity,s.pieces FROM recovery_rows r
        JOIN cargo_shipments s ON s.id=r.id""" + where +
        " ORDER BY r.urgency DESC,r.deadline IS NULL,r.deadline,r.since,s.awb LIMIT ? OFFSET ?",
        (*params, *values, size, (page-1)*size))
    shipments = [{key: row[key] for key in ("id","awb","commodity","pieces","current_station","destination",
                 "gross_weight_lbs","transfers","deadline","actor","channel","status","source")}
                 | {"recovery": public(row, now)} for row in rows]
    contributions = performance(con, now)
    periods = con.execute("""SELECT COUNT(DISTINCT CASE WHEN m.event_time>=? THEN m.shipment_id END),
        COUNT(DISTINCT m.shipment_id) FROM cargo_movements m WHERE m.event_time>=?
        AND m.event_type='FLIGHT_ARRIVAL' AND m.status IN ('AT_STATION','DELIVERED','DELIVERED_LATE')
        AND CASE WHEN json_valid(m.details) THEN json_type(m.details,'$.recovery_class')='text' ELSE 0 END
        AND (EXISTS(SELECT 1 FROM pireps p WHERE p.id=m.pirep_id AND p.demo=0 AND p.review_status='Accepted')
        OR EXISTS(SELECT 1 FROM otto_flights f WHERE f.id=json_extract(m.details,'$.otto_id') AND f.status='Completed'))""",
        (now-DAY, now-7*DAY)).fetchone()
    summary.update(recovered_24h=periods[0], recovered_7d=periods[1])
    return dict(shipments=shipments, summary=summary, contributions=contributions, page=page, pages=pages,
                thresholds={key: threshold(settings, key) for key in LIMITS})
