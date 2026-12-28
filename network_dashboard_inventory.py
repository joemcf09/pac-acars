"""Inventory, delivery and fleet projections for the Network Dashboard."""
from collections import Counter, defaultdict
import json
import sqlite3

import acmi_fleet
import cargo_network
import finance_reporting as finance
import maintenance
from otto_state import ACTIVE as OTTO_ACTIVE
import va

station_code = cargo_network.station_code
DELIVERED = "status IN ('DELIVERED','DELIVERED_LATE')"
MAINTENANCE_STATES = {"Maintenance", "Inspection", "A-check due", "Damaged",
                      "MX work order", maintenance.heavy_check.DUE, maintenance.heavy_check.IN_CHECK}
DAY = 86400
MATERIALIZED = "MATERIALIZED" if sqlite3.sqlite_version_info >= (3, 35) else ""


def cargo_stock(con, tables, args):
    if "cargo_shipments" not in tables:
        return None, {}
    if "cargo_movements" not in tables:
        return None, {}
    # Use the same unreserved stock, station-entry and deadline clocks as Cargo Demand.
    rows = con.execute(cargo_network.waiting_clocks_sql(unreserved=True, stock_only=True) + """
        SELECT station, COUNT(*) waiting_shipments, COALESCE(SUM(gross_weight_lbs),0) waiting_lbs,
            COUNT(customer_deadline) deadline_covered,
            COUNT(CASE WHEN customer_deadline<=:end THEN 1 END) overdue,
            COALESCE(SUM(CASE WHEN customer_deadline<=:end THEN gross_weight_lbs END),0) overdue_lbs,
            COUNT(CASE WHEN customer_deadline>:end AND customer_deadline<=:end+86400 THEN 1 END) due,
            COUNT(CASE WHEN station_since>0 AND station_since<=:end THEN 1 END) dwell_covered,
            COALESCE(SUM(CASE WHEN station_since>0 AND station_since<=:end THEN (:end-station_since)/3600.0 END),0) dwell_hours,
            MAX(CASE WHEN station_since>0 AND station_since<=:end THEN (:end-station_since)/3600.0 END) oldest_hours
        FROM normalized GROUP BY station""", args)
    stock = {r["station"]: dict(r) for r in rows}
    sums = {key: sum(r[key] for r in stock.values()) for key in
            ("waiting_shipments", "waiting_lbs", "deadline_covered", "overdue", "overdue_lbs",
             "due", "dwell_covered", "dwell_hours")}
    sums["dwell_hours"] = finance.ratio(sums["dwell_hours"], sums["dwell_covered"])
    sums["waiting_stations"] = sum(station_code(code) for code in stock)
    return sums, stock


def cargo_history(con, tables, args):
    generated = con.execute("""
        SELECT COUNT(*) generated_shipments, COALESCE(SUM(s.gross_weight_lbs),0) generated_lbs
        FROM cargo_movements m JOIN cargo_shipments s ON s.id=m.shipment_id
        WHERE m.event_type='ORDER_RECEIVED' AND m.event_time>=:start AND m.event_time<:end""", args).fetchone()
    return deliveries(con, tables, args) | dict(generated) | {"historical_backlog": None}


def deliveries(con, tables, args):
    # Start from indexed period candidates. Resolve the newest physical arrival
    # only for those candidates, so a later ledger update cannot move a delivery.
    # Legacy rows with no retained arrival still use their existing ledger date.
    human = """AND (m.pirep_id IS NULL OR EXISTS (
        SELECT 1 FROM pireps p WHERE p.id=m.pirep_id AND p.demo=0 AND p.review_status='Accepted'))""" \
        if "pireps" in tables else "AND m.pirep_id IS NULL"
    deadline = """CASE WHEN s.booking_key LIKE 'ORDER:%' THEN (
        SELECT CASE WHEN json_valid(r.details) THEN json_extract(r.details,'$.deadline') END
        FROM cargo_movements r WHERE r.shipment_id=s.id AND r.event_type='ORDER_RECEIVED'
        ORDER BY r.event_time,r.id LIMIT 1) END"""
    query = f"""
        WITH arrivals AS {MATERIALIZED} (
            SELECT m.shipment_id FROM cargo_movements m
            WHERE m.event_type='FLIGHT_ARRIVAL' AND m.{DELIVERED} AND m.event_time>=:start AND m.event_time<:end
                {human}
                AND NOT EXISTS(SELECT 1 FROM cargo_movements newer
                    WHERE newer.shipment_id=m.shipment_id AND newer.event_type='FLIGHT_ARRIVAL' AND newer.id>m.id)
        ), survivors AS {MATERIALIZED} (
            SELECT a.shipment_id id,0 legacy FROM arrivals a
            UNION ALL
            SELECT s.id,1 FROM cargo_shipments s WHERE s.{DELIVERED}
                AND s.updated_at>=:start AND s.updated_at<:end
                AND NOT EXISTS(SELECT 1 FROM cargo_movements a
                               WHERE a.shipment_id=s.id AND a.event_type='FLIGHT_ARRIVAL')
        ), facts AS {MATERIALIZED} (
            SELECT s.gross_weight_lbs lbs,s.pieces,s.status,d.legacy,{deadline} receipt,
                CASE WHEN json_valid(s.data) THEN json_extract(s.data,'$.deadline') END fallback,
                s.booking_key LIKE 'INTERLINE:%' OR CASE WHEN json_valid(s.data)
                    THEN COALESCE(json_extract(s.data,'$.interline') NOT IN (0,'', 'false'),0) ELSE 0 END interline
            FROM survivors d CROSS JOIN cargo_shipments s ON s.id=d.id WHERE s.{DELIVERED}
        ), qualified AS (
            SELECT *, CASE WHEN typeof(receipt) IN ('real','integer') AND receipt>0 AND receipt<253402300800
                       OR typeof(fallback) IN ('real','integer') AND fallback>0 AND fallback<253402300800
                    THEN 1 ELSE 0 END known_deadline
            FROM facts
        ) SELECT COUNT(*) delivered,COALESCE(SUM(lbs),0) delivered_lbs,COALESCE(SUM(pieces),0) delivered_pieces,
            COALESCE(SUM(legacy),0) legacy_deliveries, COALESCE(SUM(known_deadline),0) deadline_deliveries,
            COUNT(CASE WHEN known_deadline=1 AND status='DELIVERED' THEN 1 END) on_time,
            COUNT(CASE WHEN interline THEN 1 END) interline_delivered,
            COALESCE(SUM(CASE WHEN interline THEN lbs END),0) interline_lbs,
            COUNT(CASE WHEN NOT interline THEN 1 END) native_delivered,
            COALESCE(SUM(CASE WHEN NOT interline THEN lbs END),0) native_lbs
        FROM qualified"""
    result = dict(con.execute(query, args).fetchone())
    result["on_time_pct"] = finance.ratio(result.pop("on_time"), result["deadline_deliveries"], 100)
    return result


def fleet_snapshot(con, tables, args, history, assets, source, sessions, live_stale, sections):
    if not {"airframes", "bookings", "maint", "aog_cases"} <= tables:
        return None, {}
    now = args["end"]
    expanded = {"mx_control", "mx_programs", "mx_baselines", "mx_orders"} <= tables and maintenance.enabled(con)
    work_order = """(SELECT state FROM mx_orders o WHERE o.asset_id=f.asset_id
        AND o.state IN ('in_maintenance','awaiting_approval') LIMIT 1)""" if "mx_orders" in tables else "NULL"
    ordinary = acmi_fleet.ordinary_sql("f.asset_id") if "acmi_aircraft_commitments" in tables else "1"
    # Batch booking, AOG and maintenance evidence. The maintenance short-range
    # eligibility checks below reuse the operational policy without a forecast.
    frames = con.execute(f"""
        SELECT f.*,
            EXISTS(SELECT 1 FROM maint m WHERE m.asset_id=f.asset_id AND m.status='open'
                   AND (m.severity='grounding' OR m.due<:end)) writeup,
            EXISTS(SELECT 1 FROM aog_cases g WHERE g.reg=f.reg AND {maintenance.ACTIVE_AOG}) aog,
            {work_order} work_order, NOT ({ordinary}) acmi
        FROM airframes f""", args).fetchall()
    human_booked, human_operating, live_pilots = human_commitments(con, sessions, now, live_stale)
    otto = {r["asset_id"]: r["status"] for r in con.execute(
        f"SELECT asset_id,status FROM otto_flights WHERE {OTTO_ACTIVE}")} if "otto_flights" in tables else {}
    programs, baselines = {}, defaultdict(dict)
    if expanded:
        for row in con.execute("SELECT b.* FROM mx_baselines b JOIN airframes f USING(asset_id)"):
            baselines[row["asset_id"]][row["check_code"]] = row
        programs = {r["selector"]: json.loads(r["data"]) for r in con.execute("SELECT selector,data FROM mx_programs")}

    counts = Counter()
    positioned = defaultdict(Counter)
    used_assets = {asset for asset, _ in assets if asset}
    system_minutes = None
    if source == "all" and "system_flights" in tables:
        system_minutes = 0
        for row in con.execute("""
            SELECT asset_id,SUM(block_min) minutes FROM system_flights
            WHERE status='Completed' AND completed_at>=:start AND completed_at<:end GROUP BY asset_id""", args):
            system_minutes += row["minutes"]
            if row["minutes"] > 0:
                used_assets.add(row["asset_id"])

    for frame in frames:
        reg, code, asset = frame["reg"], frame["type"], frame["asset_id"]
        stored = frame["status"]
        if stored in ("Retired", "On order", "Delivery"):
            counts["retired" if stored == "Retired" else "pending_delivery"] += 1
            continue
        counts["total"] += 1
        counts["used"] += asset in used_assets
        counts["committed_acmi"] += frame["acmi"]
        counts["in_work"] += frame["work_order"] == "in_maintenance"
        counts["awaiting_release"] += frame["work_order"] == "awaiting_approval"
        active_otto = otto.get(asset)
        evidence = (frame["writeup"], frame["aog"], frame["work_order"] is not None)
        checks = []
        if expanded and frame["ownership"] != "wet_lease":
            selected = programs.get(code) or programs.get("family:" + va.rating_family(code)) or programs["*"]
            checks = maintenance.progress(con, frame, now, selected=selected, baselines=baselines[asset])
            counts["approaching"] += any(c["status"] == "Approaching due" for c in checks)
        reasons = maintenance.restrictions(con, frame, now, expanded=expanded, legacy_limits=("A",),
                                           checks=checks, evidence=evidence)
        if frame["aog"]:
            bucket = "aog"
        elif stored in MAINTENANCE_STATES or (reasons and (any(evidence) or stored in ("Available", "Booked"))):
            bucket = "maintenance"
        elif reg in human_operating or active_otto in ("Enroute", "Settling"):
            bucket = "operating"
        elif reg in human_booked or active_otto or stored == "Booked":
            bucket = "assigned"
        elif frame["acmi"]:
            bucket = "acmi_reserved"
        elif stored == "Available" and asset and station_code(frame["location"]):
            bucket = "ready"
        else:
            bucket = "restricted"
        counts[bucket] += 1
        at = positioned[frame["location"]]
        at["aircraft"] += 1
        at["ready"] += bucket == "ready"

    result = {key: counts[key] for key in ("total", "retired", "pending_delivery", "aog", "maintenance",
              "operating", "assigned", "acmi_reserved", "ready", "restricted")}
    hours = history and history["block_hours"]
    if hours is not None and system_minutes is not None:
        hours += system_minutes / 60
    result.update(readiness_pct=finance.ratio(counts["ready"], counts["total"], 100),
                  used=counts["used"] if history is not None else None,
                  unused=counts["total"]-counts["used"] if history is not None else None,
                  hours_per_aircraft_day=finance.ratio(hours, counts["total"]*(now-args["start"])/DAY),
                  automatic_ferry_hours=finance.ratio(system_minutes, 60),
                  human_active=live_pilots,
                  otto_active=len(otto) if "otto_flights" in tables else None)
    if "maintenance" in sections:
        result.update(approaching=counts["approaching"] if expanded else None,
                      in_work=counts["in_work"] if "mx_orders" in tables else None,
                      awaiting_release=counts["awaiting_release"] if "mx_orders" in tables else None)
    if "acmi" in sections:
        result.update(committed_acmi=counts["committed_acmi"] if "acmi_aircraft_commitments" in tables else None)
    else:
        result["restricted"] += result.pop("acmi_reserved")
    return result, positioned


def human_commitments(con, sessions, now, live_stale):
    rows = con.execute("""
        SELECT pilot_id, requested_at, json_extract(data,'$.airframe') reg
        FROM bookings WHERE json_valid(data)""")
    assigned, operating, total = set(), set(), 0
    for row in rows:
        reg = row["reg"]
        if reg:
            assigned.add(reg)
        state = sessions.get(row["pilot_id"]) or {}
        remote = state.get("remote") or {}
        status = state.get("remote_status") or {}
        live = status.get("live") or {}
        if (remote and remote.get("requested_at") == row["requested_at"]
                and now - (state.get("remote_seen") or 0) <= live_stale and live.get("lat") is not None):
            total += 1
            if reg and live.get("on_ground") is False:
                operating.add(reg)
    return assigned, operating, total
