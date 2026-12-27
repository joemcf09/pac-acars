"""Read-only evidence for Staff cargo decisions. Operational totals come from retained events."""
from collections import defaultdict
from datetime import datetime, timezone
import json
from math import ceil

import cargo_demand
import cargo_management as management
import cargo_network
import cargo_orders
import cargo_supply
import finance_reporting as finance
from finance_periods import Period
import staff_features

DAY = 86400
WEEK = 7 * DAY
MIN_FLIGHTS = 6
MIN_DAYS = 4
RECENT_CHANGE = 7 * DAY
STEP = 10
MAX_MARKETS = 16


def period_for(now, days):
    start, end = (datetime.fromtimestamp(t, timezone.utc) for t in (now-days*DAY, now))
    return Period(start, end, end, f"Last {days} days")


def warehouse_activity(con, now, start):
    waiting = con.execute(cargo_network.waiting_clocks_sql(unreserved=True) + """
        SELECT station, COUNT(*) AS waiting_awbs,
        COUNT(CASE WHEN customer_deadline<=:now THEN 1 END) overdue_awbs,
        COUNT(CASE WHEN customer_deadline>:now AND customer_deadline<=:soon THEN 1 END) due_awbs,
        SUM(CASE WHEN customer_deadline<=:now THEN gross_weight_lbs ELSE 0 END) overdue_lbs,
        SUM(CASE WHEN customer_deadline>:now AND customer_deadline<=:soon THEN gross_weight_lbs ELSE 0 END) due_lbs,
        COUNT(station_since) AS age_covered, MIN(station_since) AS oldest_waiting, MIN(customer_deadline) AS deadline,
        COUNT(customer_deadline) AS deadline_covered FROM normalized GROUP BY station""", {"now": now, "soon": now+DAY})
    activity = {r["station"]: dict(r) for r in waiting}
    outflow = con.execute("""SELECT m.from_station station,COUNT(*) AS movements,COUNT(DISTINCT CAST(m.event_time/86400 AS INTEGER)) AS days,
        SUM(s.gross_weight_lbs) AS moved_lbs FROM cargo_movements m JOIN cargo_shipments s ON s.id=m.shipment_id
        WHERE m.event_time>=? AND m.event_time<? AND m.event_type='FLIGHT_ARRIVAL'
        AND m.from_station IS NOT m.to_station AND (m.status='AT_STATION' OR m.status LIKE 'DELIVERED%')
        GROUP BY m.from_station""", (start, now))
    for row in outflow:
        activity.setdefault(row["station"], {}).update(dict(row))
    return activity


def known_inbound(con):
    """Committed human manifests are only inbound obligations, with no inferred airborne state."""
    bookings = con.execute("""SELECT pilot_id,json_extract(data,'$.requested_at') AS requested_at,
         json_extract(data,'$.mission.destination.icao') AS station FROM bookings WHERE json_valid(data)""")
    refs = [(cargo_network.booking_cargo_key(dict(row),row["pilot_id"]),row["station"]) for row in bookings
            if row["requested_at"] is not None and cargo_network.station_code(row["station"])]
    return {r["station"]:dict(r) for r in con.execute("""WITH loads AS (
        SELECT json_extract(b.value,'$[1]') AS station,'human' AS source,s.gross_weight_lbs AS lbs FROM json_each(?) b
        JOIN cargo_shipments s ON s.reserved_booking_key=json_extract(b.value,'$[0]') WHERE s.status='BOOKED' AND s.current_station!=json_extract(b.value,'$[1]')
        UNION ALL
        SELECT f.arr,'otto' AS source,s.gross_weight_lbs FROM otto_flights f
        JOIN cargo_shipments s ON s.reserved_booking_key='OTTO:' || f.id WHERE f.status='Committed' AND s.current_station!=f.arr
        AND s.status IN ('AT_STATION','HELD_AT_STATION','BOOKED'))
        SELECT station,SUM(CASE WHEN source='human' THEN lbs ELSE 0 END) human_committed_lbs,
        SUM(CASE WHEN source='otto' THEN lbs ELSE 0 END) otto_committed_lbs FROM loads GROUP BY station""",
        (json.dumps(refs),))}


def traffic(con, now, days):
    """Accepted/completed operation rows, including only retained payload allowance."""
    args = {"start": now-days*DAY, "end": now}
    return con.execute(f"""WITH ops AS ({finance.ops_cte()}), availability AS (
        SELECT 'human' AS source,CAST(id AS TEXT) id,
          CASE WHEN json_valid(detail) THEN json_extract(detail,'$.payload_room_lbs') END room,
          CASE WHEN json_valid(detail) THEN json_extract(detail,'$.soc.service') END service,
          CASE WHEN json_valid(detail) THEN json_extract(detail,'$.economics.costs.handling') END handling
        FROM pireps WHERE demo=0 AND review_status='Accepted' AND category='Scheduled' AND filed_at>=:start AND filed_at<:end
        UNION ALL
        SELECT 'otto',id,CASE WHEN json_valid(detail) THEN json_extract(detail,'$.room_lbs') END,
          CASE WHEN json_valid(detail) THEN COALESCE(json_extract(detail,'$.booking.mission.soc.service'),
               json_extract(detail,'$.booking.mission.soc_basic.service')) END,
          CASE WHEN json_valid(settlement) THEN json_extract(settlement,'$.costs.handling') END
        FROM otto_flights WHERE status='Completed' AND loading_mode='commercial' AND completed_at>=:start AND completed_at<:end
        ) SELECT ops.*,a.room,a.service,a.handling FROM ops LEFT JOIN availability a
          ON a.id=CAST(ops.id AS TEXT) AND a.source=ops.source WHERE category='Scheduled'""", args).fetchall()


def summarize_flights(rows, money):
    covered = [r for r in rows if isinstance(r["room"], (float, int)) and r["room"] > 0 and
               isinstance(r["payload_lbs"], (float, int)) and r["payload_lbs"] >= 0]
    result = dict(flights=len(rows), empty=sum(r["payload_lbs"] == 0 for r in rows),
                  payload_covered=sum(r["payload_lbs"] is not None for r in rows),
                  flown_lbs=round(sum(r["payload_lbs"] or 0 for r in rows)), covered=len(covered),
                  observed_days=len({int(r["ts"]/DAY) for r in rows}),
                  utilization=finance.ratio(sum(r["payload_lbs"] for r in covered), sum(r["room"] for r in covered), 100))
    if money:
        priced = [r for r in rows if r["revenue"] is not None and r["cost"] is not None]
        revenue, cost = sum(r["revenue"] for r in priced), sum(r["cost"] for r in priced)
        hourly = [r for r in priced if r["block_min"] and r["block_min"] > 0]
        result.update(priced=len(priced), revenue=finance.money(revenue) if priced else None,
                      cost=finance.money(cost) if priced else None,
                      contribution=finance.money(revenue-cost) if priced else None,
                      contribution_hour=finance.ratio(sum(r["revenue"]-r["cost"] for r in hourly),
                                                      sum(r["block_min"] for r in hourly), 60))
    return result


def traffic_groups(rows, money):
    groups = {key: defaultdict(list) for key in ("directions", "aircraft", "services", "operators")}
    for row in rows:
        groups["directions"][f"{row['dep']} → {row['arr']}"].append(row)
        groups["aircraft"][row["aircraft"] or "Unknown"].append(row)
        groups["services"][row["service"] or row["mission_id"] or "Unidentified service"].append(row)
        groups["operators"][row["source"]].append(row)
    return {name: [dict(key=key, **summarize_flights(items, money)) for key, items in sorted(
        group.items(), key=lambda pair: (-len(pair[1]), pair[0]))[:MAX_MARKETS]] for name, group in groups.items()}


def market_movements(con, now, days):
    args = {"start": now-days*DAY, "end": now}
    return [dict(r) for r in con.execute("""WITH changes AS (
        SELECT origin,destination,'admitted' AS kind,gross_weight_lbs AS lbs FROM cargo_shipments
        WHERE created_at>=:start AND created_at<:end AND booking_key LIKE 'ORDER:%'
        UNION ALL
        SELECT s.origin,s.destination,CASE WHEN m.event_type='ORDER_WITHDRAWN' THEN 'expired'
             WHEN m.status LIKE 'DELIVERED%' THEN 'delivered' ELSE 'sector' END,s.gross_weight_lbs
        FROM cargo_movements m JOIN cargo_shipments s ON s.id=m.shipment_id
        WHERE m.event_time>=:start AND m.event_time<:end AND s.booking_key LIKE 'ORDER:%'
        AND (m.event_type='ORDER_WITHDRAWN' OR (m.event_type='FLIGHT_ARRIVAL'
        AND m.from_station IS NOT m.to_station AND (m.status='AT_STATION' OR m.status LIKE 'DELIVERED%'))))
        SELECT origin,destination,kind,COUNT(*) awbs,ROUND(SUM(lbs)) lbs FROM changes GROUP BY origin,destination,kind""", args)]


def market_views(rows, config, station=None, region=None):
    groups = {key: {} for key in ("airports", "regions", "markets", "hubs")}
    for row in rows:
        a, b = row["origin"], row["destination"]
        if station and station not in (a, b):
            continue
        if region and all(cargo_demand.market_region(code)!=region for code in (a,b)):
            continue
        for key, label, role in (
              ("airports", a, "origin"), ("airports", b, "final"),
              ("regions", cargo_demand.market_region(a) or "Unknown", "origin"),
              ("regions", cargo_demand.market_region(b) or "Unknown", "final"),
              ("markets", f"{a} → {b}", "OD"), ("hubs", "Hub" if a in cargo_orders.HUBS else "Other station", "origin")):
            result = groups[key].setdefault(label, dict(key=label, metrics={}))
            basis = result["metrics"].setdefault(role, {})
            summary = basis.setdefault(row["kind"], dict(lbs=0, awbs=0))
            summary["lbs"] += row["lbs"] or 0
            summary["awbs"] += row["awbs"]
    for code, group in groups["airports"].items():
        region = cargo_demand.market_region(code)
        group["adjustments"] = dict(region=region, regional_pct=config["participation"].get(region),
            **config["overrides"].get(code, {"origin_pct": 100, "dest_pct": 100}),
            station_pct=config["fields"]["hub_pct" if code in cargo_orders.HUBS else "station_pct"])
    for code, group in groups["regions"].items():
        group["adjustments"] = dict(regional_pct=config["participation"].get(code))
    def volume(group):
        return sum(role.get("admitted", {}).get("lbs", 0) for role in group["metrics"].values())
    return {key: sorted(group.values(), key=lambda r: (-volume(r), r["key"]))[:MAX_MARKETS] for key, group in groups.items()}


def latest_change(con):
    row = con.execute("""SELECT MAX(timestamp) FROM (
        SELECT timestamp FROM staff_role_audit WHERE action=? AND role_id=?
        UNION ALL SELECT timestamp FROM staff_role_audit WHERE action=? AND role_id IN (?,?,?)
        UNION ALL SELECT changed_at FROM soc_operating_mode WHERE id=1)""",
        (management.ACTION,management.KEY,staff_features.AUDIT_ACTION,cargo_orders.SETTING,
         "cargo_intermediate_rollover_enabled","volumetric_loading")).fetchone()
    return row[0]


def operation_groups(metrics, past, stocks, now, changed, load_evidence=None):
    """One advisory per origin. A low load is insufficient by itself."""
    if changed is not None and now-changed < RECENT_CHANGE:
        return [], "Allow seven days after the last saved change before assessing another change."
    result = []
    for (a, b), current in sorted(metrics.items(), key=lambda item: (-item[1]["flights"], item[0])):
        old = past.get((a, b), {})
        if (current["flights"] < MIN_FLIGHTS or current["observed_days"] < MIN_DAYS or
                current["covered"] < ceil(.75*current["flights"]) or old.get("flights", 0) < 3):
            continue
        station = stocks.get(a, {})
        local = station.get("local_lbs", 0)
        transfer = station.get("transfer_lbs", 0)
        loaded, previous = current.get("utilization") or 0, old.get("utilization") or 0
        pressure = station.get("occupancy_pct", 0) >= .85*station.get("admission_pct", 85)
        flow_gap = (current.get("admitted", 0) > 1.10*max(1, current.get("unique_departed", 0))
                    and old.get("admitted", 0) > old.get("unique_departed", 0)
                    and current.get("expired", 0) > old.get("expired", 0))
        if pressure and transfer > local:
            result.append((a,b,"transport", "Transfer-heavy congestion. Review onward service and available recovery aircraft."))
        elif (loaded >= 65 and current.get("priced", 0) >= MIN_FLIGHTS
                and current.get("contribution") is not None and current["contribution"] < 0):
            result.append((a,b,"finance", "Well-loaded flights lose money. Review yield, equipment, frequency and attributable expenses."))
        elif pressure and local > transfer and flow_gap:
            result.append((a,b,"decrease", "Local receipts exceeded uniquely moved local freight in both windows and expirations rose."))
        elif loaded < 45 and previous < 50:
            evidence = (load_evidence or {}).get((a,b), {})
            if pressure or evidence.get("available", 0) > max(10000, evidence.get("room", 0)*.5):
                result.append((a,b,"transport", "Weak loads with a freight queue or congested shed. Inspect aircraft fit, handling and lift."))
            elif (evidence.get("spare", 0)>0 and evidence.get("available", float("inf")) < evidence.get("room", 0)*.35
                    and current.get("admitted", 0) > 0 and current.get("expired", 0) <= .08*current["admitted"]
                    and stocks.get(b, {}).get("occupancy_pct", 0) < .75*stocks.get(b, {}).get("admission_pct", 85)):
                result.append((a,b,"increase", "Recurring underloaded service, little eligible freight, compatible spare space and limited expiry."))
    return result, None if result else "Maintain current settings. More recurring service, inventory or flight finance evidence is needed."
