"""Staff cargo configuration, read-only preview and bounded retained performance."""
from contextlib import closing
from dataclasses import asdict
from datetime import datetime, timezone
from math import ceil, fsum, prod
import sqlite3
from threading import BoundedSemaphore
import time

from flask import jsonify, request, session

import auth
import bridge
import cargo_advice
import cargo_daily
import cargo_departures
import cargo_retention
import cargo_demand
import cargo_intelligence as intelligence
import cargo_management as management
import cargo_markets
import cargo_orders
import cargo_worker
import cargo_station_admin
import cargo_supply
import company
import commodity_reporting
import finance_reporting
import lanes
import otto_priorities
import schedule_operations
import schedule_planning
import schedules
import warehouses
import warehouse_pressure
import worker_health

BASE = "/api/staff/cargo-demand"
CAPABILITY = "cargo.demand.manage"
PRIVATE = {"Cache-Control": "private, no-store"}
INSPECTIONS = BoundedSemaphore(3)


def can_manage(con, pilot):
    return auth.scheduling_administrator(con, pilot) or CAPABILITY in company.grants_of(con, pilot["id"])


def metadata(airport):
    code = airport["icao"]
    return dict(icao=code, iata=airport.get("iata"), name=airport["name"], region=cargo_demand.market_region(code),
                hub=code in cargo_orders.HUBS)


def pressure_preview_rows(con, config, proposed, stations, occupied, now, *, daily):
    """Estimate current ledgers in one read, using independent per-origin headroom."""
    ledgers = {}
    if daily:
        for row in con.execute("""SELECT origin,allowance_lbs,generated_lbs,target_lbs,available_lbs,committed_lbs
                FROM cargo_daily_markets WHERE period=?""", (int(now // cargo_daily.DAY),)):
            ledgers.setdefault(row["origin"], []).append(row)
    rows = []
    for code in stations:
        pounds = occupied.get(code, (0, 0))[1]
        capacity = warehouses.capacity(code, config)

        def estimate(profile):
            curve = warehouse_pressure.active_curve(profile, code)
            factor = warehouses.native_pressure(code, pounds, profile, curve) if curve else None
            ceiling = warehouses.native_ceiling(code, profile, curve)
            headroom = max(0, ceiling - pounds)
            markets = ledgers.get(code, ())
            remaining = sum(max(0, min(
                row["target_lbs"] - row["available_lbs"] - row["committed_lbs"],
                warehouse_pressure.daily_remaining(row["allowance_lbs"], row["generated_lbs"],
                                                   1 if factor is None else factor))) for row in markets)
            return dict(profile=warehouse_pressure.description(profile, code), factor=factor,
                        ceiling_pct=curve[-1][0] if curve else 100 * warehouses.admission_fraction(code, profile),
                        ceiling_lbs=ceiling, overflow_lbs=max(0, ceiling - capacity), headroom_lbs=headroom,
                        remaining_lbs=min(headroom, remaining) if markets else None)

        current, draft = estimate(config), estimate(proposed)
        rows.append(dict(icao=code, capacity_lbs=capacity, admission_used_lbs=pounds, current=current,
                         proposed=draft, affected=current != draft,
                         change_lbs=draft["remaining_lbs"]-current["remaining_lbs"] if current["remaining_lbs"] is not None else None))
    return rows


def stock_clock(con, now, unified):
    last, prior_unified = cargo_orders._stock_clock(con)
    since = last
    if (unified or prior_unified or cargo_orders._recent_mode_change(con, now, last)) and cargo_orders._table(con, "cargo_orders_route"):
        since = max(last, con.execute("SELECT COALESCE(MAX(last),0) FROM cargo_orders_route").fetchone()[0])
    return dict(last_stocked=last or None, next_eligible=since + cargo_orders.TICK_S if since else None)


def stock_status(con, config, legacy, now, unified, attempt):
    clock = stock_clock(con, now, unified)
    health = dict(schedules.WORKER_HEALTH)
    maintenance = worker_health.snapshot("maintenance")
    stock_check = maintenance["tasks"].get("Cargo stocking", {})
    activity = maintenance["state"]
    worker_ready = activity not in ("unavailable", "stopped", "delayed")
    heartbeat = maintenance["heartbeat_at"]
    heartbeat_age = maintenance["heartbeat_age_seconds"]
    current_task = maintenance["current_task"]
    if attempt.get("dedicated"):
        heartbeat = attempt.get("heartbeat")
        heartbeat_age = max(0, now-heartbeat) if heartbeat is not None else None
        worker_ready = heartbeat_age is not None and heartbeat_age <= cargo_worker.STALE_SECONDS
        activity = ("retry" if attempt.get("result") == "error" else "running") if worker_ready else (
            "delayed" if heartbeat else "unavailable")
        current_task = attempt.get("stage")
        stock_check = {"state": activity, "next_at": attempt.get("next_poll_at")}
    next_eligible = clock["next_eligible"]
    last_success = clock["last_stocked"]
    due = next_eligible is None or next_eligible <= now
    attempt_at = attempt.get("at") or 0
    if not unified:
        state = "legacy" if legacy["enabled"] else "disabled"
    elif attempt.get("result") == "error" and attempt_at >= (last_success or 0):
        state = "error"
    elif attempt.get("result") == "running" and worker_ready and unified:
        state = "running"
    elif not config["fields"]["global_pct"]:
        state = "paused"
    elif due and (not worker_ready or stock_check.get("state") == "delayed" or next_eligible and now-next_eligible >
                  schedules.TIMETABLE_INTERVAL_S+worker_health.DEADLINE_GRACE_S):
        state = "overdue"
    elif due:
        state = "ready"
    else:
        state = "waiting"
    return dict(**clock, state=state, last_cycle=cargo_orders.last_stock_result(con), last_attempt=attempt or None,
                worker=dict(heartbeat_at=heartbeat, heartbeat_age_seconds=heartbeat_age,
                            activity=activity, current_task=current_task, stocking=stock_check,
                            state="healthy" if worker_ready else "stale" if activity == "delayed" else "unavailable",
                            otto_checked_at=health.get("otto_checked_at"), otto_error=health.get("otto_error"),
                            otto_activity=worker_health.snapshot("otto")["state"]),
                interline=dict(last_sync=bridge.STATUS.get("last_ok"), last_attempt=bridge.STATUS.get("last_try"),
                               error=bool(bridge.STATUS.get("last_error")),
                               activity=worker_health.snapshot("interline")["state"]))


def measure_od(con, context, config, routes, origin, destination, day, now, occupied, waiting, fit, *, physical,
               payload_limit=None, revised_allocation=False):
    fields = config["fields"]
    model = cargo_markets.DemandModel(config["participation"], day, season_factor=1 + fields["season_pct"] / 100)
    history = lanes.compute(con, now, include_otto=True, service_days=fields["history_days"])
    published = (cargo_supply.published_frequencies(con, now, fields["history_days"], routes=routes)
                 if schedule_operations.mode(con)["mode"] != "legacy" else {})
    graph = cargo_supply.network(routes, recurring=cargo_supply.recurring_legs(history, published, now, fields),
                                 revised_allocation=revised_allocation)
    queue_load = cargo_supply.achievable_queue_load(graph, context["FLEET"], payload_limit, history, published, now, fields)
    factors = management.market_adjustments(config, origin, destination, cargo_orders.HUBS)
    scale = prod(factors.values())
    shed = cargo_supply.pressure(origin, occupied.get(origin, (0, 0))[1], config)
    choices = cargo_supply.tender_choices(graph, model, origin, history, occupied, now,
                                          context["FLEET"], published, waiting, config, cargo_orders.HUBS,
                                          queue_load=queue_load, feasible=fit)
    included = {(market.path, market.customer_ref) for market, _, _, _ in choices}
    per_day = fsum(cargo_supply.shared_frequencies(choices)) * shed
    visit_days = len(graph.edges) / max(1, min(cargo_orders.STATIONS_PER_TICK, len(graph.edges))) * cargo_orders.TICK_S / 86400
    expected_per_visit = per_day * visit_days
    limit = min(1, cargo_orders.TENDERS_PER_ORIGIN / expected_per_visit) if expected_per_visit else 1
    rows = []
    selected_markets = {(market.final, market.customer_ref): market for market, _, _, _ in choices}
    for proposed in graph.markets(origin):
        market = selected_markets.get((proposed.final, proposed.customer_ref), proposed)
        if market.final != destination:
            continue
        queued = waiting.get((origin, market.path[0]), 0)
        demand, rate, inputs = cargo_supply.tender_rate(model, market, history, occupied, now, scale,
            context["FLEET"], published, queued, config, explain=True, daily=graph.daily, queue_load=queue_load)
        compatible = all(fit(route) for route in (market.first, market.onward) if route)
        customer = schedule_planning.customer(con, market.customer_ref) if market.customer_ref else None
        if market.customer_ref and not customer:
            compatible = False
        selected = (market.path, market.customer_ref) in included
        stop = inputs["intermediate"]
        stop_stock = warehouses.station_capacity(stop, config, physical.get(stop, (0,0))[1],
                                                  occupied.get(stop, (0,0))[1], unified=True) if stop else None
        causes = []
        if shed < 1:
            causes.append("Origin warehouse pressure")
        if inputs["transfer_shed_factor"] < 1:
            causes.append("Intermediate warehouse pressure")
        if inputs["profiled_lbs_day"] == 0 and any(sector["effective_per_day"] == 0 for sector in inputs["evidence"]):
            causes.append("Missing established service on at least one sector")
        if factors["origin"] == 0 or factors["destination"] == 0 or inputs["local_endpoint_factor"] == 0:
            causes.append("Zero commercial endpoint participation")
        if not demand.participation:
            causes.append("Regional exclusion")
        if inputs["queue_factor"] < 1:
            causes.append("Outbound queue congestion")
        if not selected:
            causes.append("Outside the worker tender portfolio")
        if not compatible:
            causes.append("No compatible equipment, payload room or eligible customer service")
        if limit < 1:
            causes.append("Worker tender limit")
        rows.append((rate if selected else 0, compatible, dict(inputs, path=[origin, *market.path], demand=asdict(demand),
                     intermediate_inventory=stop_stock, constraints=causes,
                     in_worker_portfolio=selected,
                     customer=customer["name"] if customer else None, commodity=market.profile.get("cargo"),
                     catalogue_priority=market.profile.get("priority"), rate_lbs_day=rate)))
    total = sum(rate for rate, _, _ in rows)
    budget = max((rate for rate, _, _ in rows), default=0)
    share = budget / total if total else 0
    for rate, compatible, row in rows:
        row.update(weight_ceiling_available=compatible, shared_lbs_day=rate * share * shed * limit if compatible else 0)
    after = sum(row["shared_lbs_day"] for _, _, row in rows)
    origin_stock = warehouses.station_capacity(origin, config, physical.get(origin, (0,0))[1],
                                                occupied.get(origin, (0,0))[1], unified=True)
    strategic = None
    strategy = config["overrides"].get(origin, {})
    if strategy.get("organic_export_distribution"):
        strategic = dict(enabled=bool(management.organic_export_target(strategy)),
                         configured_lbs_day=strategy["organic_export_lbs_day"],
                         distribution={region: dict(configured_pct=pct) for region, pct in strategy["organic_export_distribution"].items()})
        target = cargo_supply.export_target(config, origin, cargo_orders.HUBS)
        if target:
            reference = cargo_supply.tender_choices(graph, model, origin, history, {}, now,
                                                     context["FLEET"], published, {}, config, cargo_orders.HUBS,
                                                     queue_load=queue_load, feasible=fit)
            credit = None
            if graph.schedule_independent:
                rates = cargo_supply.standard_export_rates(graph, choices, reference, strategy, fit)[0]
                credit = cargo_supply.ordinary_export_credit(choices, rates, {}, visit_days=visit_days,
                    visit_limit=cargo_orders.TENDERS_PER_ORIGIN, shed=shed, remaining=1, feasible=fit)
            plan = cargo_supply.strategic_plan(graph, model, origin, occupied, waiting, config, context["FLEET"],
                                                target, choices, reference, fit, ordinary_credit=credit, queue_load=queue_load)
            strategic.update(plan.report)
            strategic["expected_admitted_lbs_day"] = plan.report["standard_after_pressure_lbs_day"] + sum(
                row["expected_supplemental_lbs_day"] for row in plan.report["distribution"].values())
    return dict(origin=origin, destination=destination, model=model.context(), factors=factors,
                origin_inventory=origin_stock, strategic_export=strategic,
                schedule_independent=graph.schedule_independent, combined_adjustment=scale, origin_shed_factor=shed, worker_limit_factor=limit, origin_admission_pct=100*management.admission(origin, config),
                origin_occupied_lbs=occupied.get(origin, (0, 0))[1], before_lbs_day=max(
                    (r["baseline_lbs_day"] + r["profiled_lbs_day"] for _, _, r in rows), default=0),
                tender_lbs_day=after, tender_lbs_week=7*after, routes=[r for _, _, r in rows],
                dc02=asdict(model.lane(origin, destination)))


def inventory(con, config, *, now=None, days=7, unified=True, human_airborne=()):
    rows = warehouses.station_inventory(con, config, now=now if now is not None else time.time(), unified=unified,
                                         human_airborne=human_airborne)
    activity = intelligence.warehouse_activity(con, now, now-days*86400) if now is not None else {}
    for code, row in rows.items():
        turnaround = activity.get(code, {})
        row.update({k: v for k, v in turnaround.items() if k != "station"})
        row["turnover_days"] = round(days*row["waiting_lbs"]/turnaround["moved_lbs"], 1) if (
            days >= 7 and turnaround.get("days", 0) >= 4 and turnaround.get("moved_lbs", 0) > 0) else None
    return sorted(rows.values(), key=lambda row: (-row["physical_lbs"], row["icao"]))


def strategic_export_performance(con, config, start, end, *, station=None, region=None):
    """Follow each accepted export AWB once, using its original commercial endpoints."""
    configured = {code: strategy for code, strategy in config["overrides"].items()
                  if strategy.get("organic_export_distribution") and (station is None or code == station)}
    compacted = con.execute("""SELECT origin,destination,SUM(pounds) generated_lbs,SUM(pounds) supplemental_lbs,
        0 transported_lbs,0 delivered_lbs,SUM(pounds) expired_lbs,0 administrative_withdrawn_lbs,0 outstanding_lbs
        FROM cargo_unused_native_daily WHERE source='strategic_export' AND generated_day>=:first AND generated_day<:last
        AND (:station IS NULL OR origin=:station) GROUP BY origin,destination""", dict(
            first=ceil(start/86400), last=int(end//86400), station=station)).fetchall()
    if not configured and station is None and not compacted:
        # Retain evidence after the last strategy is removed.
        receipt = con.execute("""SELECT 1 FROM cargo_movements WHERE event_type='ORDER_RECEIVED'
            AND event_time>=? AND event_time<? AND
            CASE WHEN json_valid(details) THEN json_type(details,'$.organic_export_lbs') IS NOT NULL
                OR json_extract(details,'$.strategic_native')=1 END
            LIMIT 1""", (start, end)).fetchone()
        if not receipt:
            return []
    rows = con.execute("""WITH cohort AS (
        SELECT s.origin,s.destination,s.id,s.status,s.gross_weight_lbs,
               CASE WHEN json_valid(a.details) THEN json_type(a.details,'$.organic_export_lbs') IS NOT NULL END supplement
        FROM cargo_movements a JOIN cargo_shipments s ON s.id=a.shipment_id
        WHERE a.event_type='ORDER_RECEIVED' AND a.event_time>=:start AND a.event_time<:end
        AND (:station IS NULL OR s.origin=:station)
        AND CASE WHEN json_valid(a.details) THEN json_type(a.details,'$.organic_export_lbs') IS NOT NULL
            OR json_extract(a.details,'$.strategic_native')=1 END
    )
    SELECT c.origin,c.destination,SUM(c.gross_weight_lbs) generated_lbs,
           SUM(c.gross_weight_lbs*c.supplement) supplemental_lbs,
           SUM(c.gross_weight_lbs*EXISTS(SELECT 1 FROM cargo_movements m WHERE m.shipment_id=c.id
               AND m.event_type='FLIGHT_ARRIVAL' AND m.event_time<:end AND (
                   EXISTS(SELECT 1 FROM pireps p WHERE p.id=m.pirep_id AND p.review_status='Accepted' AND p.demo=0)
                   OR (m.event_key LIKE 'OTTO:%' AND EXISTS(SELECT 1 FROM otto_flights o
                       WHERE o.id=substr(m.event_key,6,instr(substr(m.event_key,6),':')-1) AND o.status='Completed')))
               )) transported_lbs,
           SUM(c.gross_weight_lbs*(c.status LIKE 'DELIVERED%')) delivered_lbs,
           SUM(c.gross_weight_lbs*EXISTS(SELECT 1 FROM cargo_movements m WHERE m.shipment_id=c.id
               AND m.event_type='ORDER_WITHDRAWN' AND m.event_time<:end)) expired_lbs,
           SUM(c.gross_weight_lbs*EXISTS(SELECT 1 FROM cargo_movements m WHERE m.shipment_id=c.id
               AND m.event_type='ORDER_ADMIN_WITHDRAWN' AND m.event_time<:end)) administrative_withdrawn_lbs,
           SUM(c.gross_weight_lbs*(c.status NOT LIKE 'DELIVERED%' AND c.status!='WITHDRAWN')) outstanding_lbs
    FROM cohort c GROUP BY c.origin,c.destination""", dict(start=start,end=end,station=station))
    fields = ("generated_lbs", "supplemental_lbs", "transported_lbs", "delivered_lbs", "expired_lbs",
              "administrative_withdrawn_lbs", "outstanding_lbs")
    history, totals = {}, {}
    for row in (*rows, *compacted):
        final_region = cargo_demand.market_region(row["destination"])
        if final_region is None:
            continue
        values = history.setdefault((row["origin"], final_region), dict.fromkeys(fields, 0))
        totals[row["origin"]] = totals.get(row["origin"], 0) + row["generated_lbs"]
        for key in fields:
            values[key] += row[key]
    sources = sorted(configured.keys() | totals.keys(), key=lambda source: (-totals.get(source, 0), source))
    result = []
    for source in sources:
        strategy = configured.get(source, {})
        distribution = strategy.get("organic_export_distribution", {})
        if region and region != cargo_demand.market_region(source) and not (
                distribution.get(region) or (source, region) in history):
            continue
        metrics = []
        for code in cargo_markets.REGION_NAMES:
            if region and region not in (code, cargo_demand.market_region(source)):
                continue
            values = history.get((source, code), dict.fromkeys(fields, 0))
            metrics.append(dict(region=code, configured_pct=distribution.get(code),
                realized_pct=finance_reporting.ratio(values["generated_lbs"], totals.get(source, 0), 100), **values))
        result.append(dict(source=source, target_lbs_day=management.organic_export_target(strategy), regions=metrics))
        if len(result) == 25:
            break
    return result


def retained(con, airports, config, now, days, *, money=True, executive=False, detail=False, station=None, region=None,
             unified=True, human_airborne=()):
    args = dict(start=now-days*86400, end=now)
    endpoint = con.execute("""SELECT origin,destination,COUNT(*) awbs,SUM(gross_weight_lbs) lbs
        FROM cargo_shipments WHERE booking_key LIKE 'ORDER:%' AND created_at>=:start AND created_at<:end
        GROUP BY origin,destination""", args).fetchall()
    compact_at = dict(first=ceil(args["start"] / 86400), last=int(now // 86400))
    compact_origin = con.execute("""SELECT origin,destination,SUM(shipments) awbs,SUM(pounds) lbs
        FROM cargo_unused_native_daily WHERE generated_day>=:first AND generated_day<:last
        GROUP BY origin,destination""", compact_at).fetchall()
    endpoint = [*endpoint, *compact_origin]
    cities, regions = {}, {}
    for row in endpoint:
        for role in ("origin", "destination"):
            code = row[role]
            area = cargo_demand.market_region(code) or "Unknown"
            for values, key in ((cities, code), (regions, area)):
                group = values.setdefault(key, dict(origin_lbs=0, destination_lbs=0, transfer_lbs=0))
                group[role+"_lbs"] += round(row["lbs"])
    movement = con.execute("""SELECT m.event_type,m.to_station,m.status,SUM(s.gross_weight_lbs) lbs,
        COUNT(*) awbs,COALESCE(SUM(CASE WHEN m.event_type='ORDER_WITHDRAWN' AND json_valid(m.details)
        THEN json_extract(m.details,'$.lost_revenue') END),0) forfeited
        FROM cargo_movements m JOIN cargo_shipments s ON s.id=m.shipment_id
        WHERE m.event_time>=:start AND m.event_time<:end AND s.booking_key LIKE 'ORDER:%'
        AND (m.event_type IN ('FLIGHT_ARRIVAL','ORDER_WITHDRAWN','ORDER_ADMIN_WITHDRAWN')
            OR m.event_type='ORDER_RECEIVED' AND CASE WHEN json_valid(m.details)
                THEN json_type(m.details,'$.manual_stock')='object' END)
        GROUP BY m.event_type,m.to_station,m.status""", args).fetchall()
    deliveries = [r for r in movement if r["event_type"] == "FLIGHT_ARRIVAL" and (r["status"] or "").startswith("DELIVERED")]
    expiries = [r for r in movement if r["event_type"] == "ORDER_WITHDRAWN"]
    expiries.extend(con.execute("""SELECT SUM(pounds) lbs,SUM(shipments) awbs,SUM(foregone_cents)/100.0 forfeited
        FROM cargo_unused_native_daily WHERE withdrawn_day>=:first AND withdrawn_day<:last
        GROUP BY withdrawn_day""", compact_at))
    administrative = [r for r in movement if r["event_type"] == "ORDER_ADMIN_WITHDRAWN"]
    manual = [r for r in movement if r["event_type"] == "ORDER_RECEIVED"]
    for row in movement:
        if row["event_type"] == "FLIGHT_ARRIVAL" and row["status"] == "AT_STATION" and row["to_station"]:
            code = row["to_station"]
            for values, key in ((cities, code), (regions, cargo_demand.market_region(code) or "Unknown")):
                values.setdefault(key, dict(origin_lbs=0, destination_lbs=0, transfer_lbs=0))["transfer_lbs"] += round(row["lbs"])
    ops = finance_reporting.expense_summary(con, args, scheduled=True)
    capacity = con.execute("""WITH retained AS (
        SELECT p.payload_lbs, CASE WHEN json_valid(p.detail) THEN json_extract(p.detail,'$.payload_room_lbs') END room
        FROM pireps p WHERE p.demo=0 AND p.review_status='Accepted' AND p.category='Scheduled'
        AND p.filed_at>=:start AND p.filed_at<:end UNION ALL
        SELECT o.payload_lbs, CASE WHEN json_valid(o.detail) THEN json_extract(o.detail,'$.room_lbs') END
        FROM otto_flights o WHERE o.status='Completed' AND o.loading_mode='commercial'
        AND o.completed_at>=:start AND o.completed_at<:end)
        SELECT COUNT(*) flights, SUM(CASE WHEN room>0 AND payload_lbs>=0 THEN 1 ELSE 0 END) covered,
        SUM(CASE WHEN room>0 AND payload_lbs>=0 THEN payload_lbs END) weight,
        SUM(CASE WHEN room>0 AND payload_lbs>=0 THEN room END) room FROM retained""", args).fetchone()
    recognized = con.execute("""WITH accepted AS (
        SELECT 'PIREP:' || p.id AS operation FROM pireps p WHERE p.demo=0 AND p.review_status='Accepted'
        AND p.category='Scheduled' AND p.filed_at>=:start AND p.filed_at<:end
        UNION ALL SELECT 'OTTO:' || o.id FROM otto_flights o WHERE o.status='Completed'
        AND o.loading_mode='commercial' AND o.completed_at>=:start AND o.completed_at<:end)
        SELECT SUM(e.amount_cents) FROM accepted a JOIN cargo_commercial_effects e ON e.operation=a.operation
        WHERE e.voided_at IS NULL""", args).fetchone()[0]
    payroll = con.execute("""SELECT w.kind,SUM(w.amount) amount
        FROM pireps p JOIN wallet w ON w.pirep_id=p.id WHERE p.demo=0 AND p.review_status='Accepted'
        AND p.category='Scheduled' AND p.filed_at>=:start AND p.filed_at<:end
        AND w.kind IN ('flight_pay','profit_share') GROUP BY w.kind""", args).fetchall()
    financial = {**finance_reporting.report_metrics(ops), **finance_reporting.allocation_metrics(ops)}
    financial["recognized_awb_usd"] = finance_reporting.money(recognized / 100) if recognized is not None else None
    financial["recorded_pay"] = {row["kind"]: finance_reporting.money(row["amount"]) for row in payroll}
    financial["flown_lbs"] = round(sum(row["flown"] or 0 for row in ops))
    weights = lambda rows: dict(lbs=round(sum(r["lbs"] for r in rows)), awbs=sum(r["awbs"] for r in rows))
    report = dict(days=days, as_of=now, from_at=args["start"], admitted=weights(endpoint), delivered=weights(deliveries), expired=weights(expiries),
                forfeited_quote_usd=round(sum(r["forfeited"] for r in expiries), 2), scheduled=financial,
                utilization=finance_reporting.ratio(capacity["weight"], capacity["room"], 100),
                utilization_covered=capacity["covered"] or 0, utilization_total=capacity["flights"],
                regions=regions, airports=[dict(metadata(airports[code]), **stats)
                    for code, stats in sorted(cities.items(), key=lambda item: -sum(item[1].values()))[:25] if code in airports],
                inventory=inventory(con, config, now=now if detail else None, days=days, unified=unified,
                                    human_airborne=human_airborne))
    if not money:
        report["scheduled"] = {"flights": financial["flights"], "flown_lbs": financial["flown_lbs"]}
        report.pop("forfeited_quote_usd")
    report.update(financial_access=money, administrative_withdrawn=weights(administrative), manual_admitted=weights(manual))
    if detail:
        rows = intelligence.traffic(con, now, days)
        def match(codes):
            return ((station is None or station in codes) and
                    (region is None or any(cargo_demand.market_region(code)==region for code in codes)))

        report.update(traffic=intelligence.summarize_flights(rows,money),
            breakdown=intelligence.traffic_groups([r for r in rows if match((r["dep"],r["arr"]))],money),
            markets=intelligence.market_views(intelligence.market_movements(con,now,days),config,station,region),
            outbound_queue=[dict(origin=a,next_station=b,lbs=round(lbs)) for (a,b),lbs in sorted(
                cargo_supply.waiting_by_sector(con).items(),key=lambda row:-row[1]) if match((a,))][:25],
            rollover=cargo_orders.intermediate_rollover_report(con,now),
            warehouse_history_available=False)
        report["inventory_totals"] = {key: round(sum(r.get(key) or 0 for r in report["inventory"])) for key in (
            "physical_awbs","physical_lbs","local_lbs","transfer_lbs","reserved_lbs","settling_lbs","airborne_inbound_lbs",
            "human_committed_lbs","otto_committed_lbs","overdue_awbs","due_awbs","protected_awbs")}
        totals, all_stations = report["inventory_totals"], report["inventory"]
        totals["near_admission"] = sum(r["occupancy_pct"] >= .9*r["admission_pct"] for r in all_stations)
        totals["network_known_lbs"] = totals["physical_lbs"]+totals["airborne_inbound_lbs"]
        scope = [r for r in all_stations if match((r["icao"],))]
        total_stations = {r["icao"]:r for r in scope[:25]}
        total_stations.update({r["icao"]:r for r in sorted(scope,key=lambda row:-row["occupancy_pct"])[:25]})
        report["inventory"] = list(total_stations.values())
        if executive:
            period = intelligence.period_for(now,days)
            ledger, wallet = finance_reporting.posted(con,period)
            report["operating_result"] = finance_reporting.company_metrics(finance_reporting.flight_summary(con,period),
                                                                              ledger,wallet,period)["operating_result"]
    return report


def register(app, context):
    database, load = context["db"], context["settings"]

    def read(con, *, effective=True):
        st = load()
        load_profile = management.runtime if effective else management.current
        version = load_profile(con, st, cargo_orders.policy(st))
        return st, cargo_orders.policy(st, version[0]), version

    cargo_station_admin.register(app, context, BASE, read, PRIVATE)

    def warehouse_mode(st, config):
        active = cargo_orders.enabled(st) and warehouse_pressure.active_curve(config) is not None
        configured = st.get(warehouse_pressure.SETTING) is True
        return dict(configured=configured, active=active, experimental=active and not configured)

    def airport_metadata(con, config, codes, unified):
        capacities = warehouses.airport_capacities(con, config, codes, unified=unified,
            human_airborne=context["cargo_airborne_shipments"](con, time.time()))
        return {code: metadata(context["AIRPORTS"][code]) | values for code, values in capacities.items()
                if code in context["AIRPORTS"]}

    def body():
        if (request.content_length or 0) > 160_000:
            raise ValueError("The cargo demand request exceeds the configuration size limit.")
        value = request.get_json(silent=True)
        if not isinstance(value, dict):
            raise ValueError("Supply a cargo demand request.")
        return value

    @app.get(BASE + "/management")
    def cargo_management_state():
        with closing(database()) as con, con:
            con.execute("BEGIN")
            pilot = auth.session_pilot(con)
            if not pilot:
                return jsonify(error="Sign in on the PAC website."), 403
            st, legacy, (config, revision, invalid) = read(con, effective=False)
            live = warehouse_pressure.effective_config(config, st, con)
            can_edit = can_manage(con, pilot)
            modes = dict(unified=cargo_orders.enabled(st), daily=cargo_daily.enabled(st),
                         ordinary=st.get(cargo_daily.ORDINARY, True), strategic=st.get(cargo_daily.STRATEGIC, True),
                         departure=cargo_departures.enabled(st), retention=st.get(cargo_retention.SETTING) is True, rollover=st.get("cargo_intermediate_rollover_enabled") is True)
            airport_rows = airport_metadata(con, live, config["overrides"], modes["unified"]) if config["overrides"] else {}
            return jsonify(configuration=config, revision=revision, invalid_profile=invalid, can_edit=can_edit,
                           can_manage_features=auth.scheduling_administrator(con,pilot), can_edit_legacy=can_edit,
                           confirmation=auth.ensure_website_csrf_scope() if can_edit else None,
                           modes=modes, legacy=legacy, airports=airport_rows,
                           warehouse_mode=warehouse_mode(st, live),
                           pressure_profiles=dict(presets=warehouse_pressure.PRESETS, groups=warehouse_pressure.GROUPS,
                               max_custom=warehouse_pressure.MAX_PROFILES, min_points=warehouse_pressure.MIN_POINTS,
                               max_points=warehouse_pressure.MAX_POINTS),
                           warehouse_experiment={"available": warehouse_pressure.experiment_available(st),
                               "active": bool(warehouse_pressure.active_curve(config)) and warehouse_pressure.experiment_available(st),
                               "default_curve": warehouse_pressure.DEFAULT_CURVE}, **management.metadata(),
                           **stock_clock(con, time.time(), modes["unified"])), 200, PRIVATE

    @app.get(BASE + "/status")
    def cargo_stock_status():
        with closing(database()) as con, con:
            con.execute("BEGIN")
            if not auth.session_pilot(con):
                return jsonify(error="Sign in on the PAC website."), 403
            st, legacy, (config, _, _) = read(con)
            return jsonify(stock_status(con, config, legacy, time.time(), cargo_orders.enabled(st),
                                        context["stock_attempt"]())), 200, PRIVATE

    @app.get(BASE + "/airport/<code>")
    def cargo_management_airport(code):
        airport = context["AIRPORTS"].get(code)
        if not airport:
            return jsonify(error="Choose a catalogue airport."), 404
        with closing(database()) as con, con:
            con.execute("BEGIN")
            if not auth.session_pilot(con):
                return jsonify(error="Sign in on the PAC website."), 403
            st, _, (config, _, _) = read(con)
            return jsonify(airport_metadata(con, config, (code,), cargo_orders.enabled(st))[code]), 200, PRIVATE

    @app.post(BASE + "/management")
    @app.post(BASE)
    def save_cargo_management():
        if not auth.same_origin_browser_request(app) or not session.get("hoppie_csrf_scope") or (
                request.headers.get("X-Cargo-Confirmation") != session.get("hoppie_csrf_scope")):
            return jsonify(error="Reload Cargo Demand Management on the PAC website."), 403
        try:
            with closing(database()) as con, con:
                con.execute("BEGIN IMMEDIATE")
                pilot = auth.session_pilot(con)
                if not pilot or not can_manage(con, pilot):
                    return jsonify(error="Cargo demand management authority is required."), 403
                st, _, (saved, revision, invalid) = read(con, effective=False)
                request_data = body()
                if request_data.get("action") == "legacy" and cargo_orders.enabled(st):
                    return jsonify(error="Switch to Legacy stock mode to edit shipment-count targets."), 409
                if request_data.get("revision") != revision:
                    return jsonify(error="Cargo demand changed. Reload the saved profile before applying changes."), 409
                if (isinstance(request_data.get("edits"), dict) and warehouse_pressure.KEY in request_data["edits"]
                        and not warehouse_pressure.experiment_available(st)):
                    raise ValueError("Use Feature Management to change warehouse admission mode.")
                updated, reason = management.change(saved, request_data, context["AIRPORTS"])
                if not auth.scheduling_administrator(con, pilot) and management.export_activation_changed(saved, updated):
                    return jsonify(error="A Site Administrator or CEO must approve enabling or changing an active export strategy."), 403
                if request_data.get("confirm_capacity") is not True:
                    live = warehouse_pressure.effective_config(updated, st, con)
                    warnings = warehouses.capacity_reductions(con, saved, live, unified=cargo_orders.enabled(st))
                    if warnings:
                        return jsonify(error="Confirm the warehouse capacity reduction against current inventory.",
                                       capacity_warnings=warnings), 409
                if saved != updated or invalid:
                    management.persist(con, pilot["id"], saved, updated, request_data["action"], reason)
                _, legacy, (config, new_revision, _) = read(con, effective=False)
                return jsonify(ok=True, configuration=config, revision=new_revision, legacy=legacy,
                               warehouse_mode=warehouse_mode(st, warehouse_pressure.effective_config(config, st)),
                               participation=config["participation"]), 200, PRIVATE
        except ValueError as error:
            return jsonify(error=str(error)), 400

    @app.post(BASE + "/warehouse-pressure/preview")
    def preview_warehouse_pressure():
        try:
            with closing(database()) as con, con:
                con.execute("PRAGMA query_only=ON")
                con.execute("BEGIN")
                pilot = auth.session_pilot(con)
                if not pilot or not can_manage(con, pilot) or not auth.same_origin_browser_request(app):
                    return jsonify(error="Cargo demand management authority is required."), 403
                st, _, (saved, revision, _) = read(con, effective=False)
                data = body()
                if data.get("revision") != revision:
                    return jsonify(error="Cargo demand changed. Reload the saved profile before previewing."), 409
                airports = context["AIRPORTS"]
                draft = warehouse_pressure.clean_profiles(data.get("profiles"), airports)
                query = data.get("airport", "")
                page = data.get("page", 1)
                if (not isinstance(query, str) or len(query) > 80 or type(page) is not int or not 1 <= page <= 10_000
                        or type(data.get("affected_only", False)) is not bool):
                    raise ValueError("Enter an airport filter and a valid preview page.")
                known_hubs = warehouse_pressure.hub_codes(con)
                live = dict(warehouse_pressure.effective_config(saved, st),
                            **{warehouse_pressure.EFFECTIVE_HUBS: known_hubs})
                proposed = dict(saved, **{warehouse_pressure.PROFILES: draft,
                    warehouse_pressure.EFFECTIVE_CURVE: warehouse_pressure.DEFAULT_CURVE,
                    warehouse_pressure.EFFECTIVE_HUBS: known_hubs})
                now = time.time()
                con.set_progress_handler(lambda deadline=time.monotonic()+2.8: int(time.monotonic()>deadline), 2000)
                routes = context["daily_stock_routes"](con, now, st, context["database_identity"](context["DB_PATH"]))
                occupied = warehouses.admission_inventory(con)
                stations = (context["cargo_warehouse_stations"](routes) | known_hubs | occupied.keys()
                    | saved["overrides"].keys() | draft["airports"].keys()
                    | saved.get(warehouse_pressure.PROFILES, {}).get("airports", {}).keys())
                query = query.strip()
                if query.upper() in airports:
                    stations.add(query.upper())
                rows = pressure_preview_rows(con, live, proposed, sorted(stations & airports.keys()), occupied, now,
                                             daily=cargo_daily.enabled(st))
                affected = sum(row["affected"] for row in rows)
                query = query.casefold()
                filtered = [row for row in rows
                            if (not data.get("affected_only") or row["affected"])
                            and query in " ".join(str(airports[row["icao"]].get(key) or "")
                                                  for key in ("icao", "iata", "name", "city")).casefold()]
                size = 25
                pages = max(1, ceil(len(filtered) / size))
                page = min(page, pages)
                return jsonify(affected=affected, stations=len(rows), total=len(filtered), page=page, pages=pages,
                    rows=filtered[(page-1)*size:page*size], active_production=warehouse_pressure.enabled(st)), 200, PRIVATE
        except ValueError as error:
            return jsonify(error=str(error)), 400
        except sqlite3.OperationalError as error:
            if getattr(error, "sqlite_errorcode", None) != sqlite3.SQLITE_INTERRUPT:
                raise
            return jsonify(error="The warehouse snapshot timed out. Try the preview again."), 503

    @app.get(BASE + "/preview")
    @app.post(BASE + "/preview")
    def preview_cargo_management():
        try:
            with closing(database()) as con, con:
                con.execute("BEGIN")
                if not auth.session_pilot(con) or not auth.same_origin_browser_request(app):
                    return jsonify(error="Open Cargo Demand Management on the PAC website."), 403
                st, _, (config, revision, _) = read(con)
                data = body() if request.method == "POST" else request.args
                if any(not isinstance(data.get(key), str) for key in ("origin","destination","date")):
                    raise ValueError("Enter an origin, destination and UTC date.")
                origin, destination = (cargo_markets.airport_code(data[key]) for key in ("origin","destination"))
                if origin == destination:
                    raise ValueError("Choose two different airports.")
                day = cargo_markets.scenario_date(data.get("date", ""))
                draft = management.proposed(config, data.get("edits", {}), context["AIRPORTS"])
                if request.method == "POST" and data.get("preset") is not None:
                    draft["fields"] = management.preset_fields(data["preset"])
                now = time.time()
                con.set_progress_handler(lambda deadline=time.monotonic()+2.8: int(time.monotonic()>deadline), 2000)
                if cargo_daily.enabled(st):
                    record = cargo_daily.market_state(con, origin, destination, now)
                    curve = warehouse_pressure.active_curve(config, origin)
                    if record and not curve:
                        for key in ("warehouse_pressure_factor", "effective_admission_remaining_lbs",
                                    "warehouse_withheld_lbs"):
                            record["diagnostics"].pop(key, None)
                    published = context["daily_stock_routes"](con, now, st, context["database_identity"](context["DB_PATH"]))
                    routes = [route for route in published
                              if (route["origin"]["icao"], route["destination"]["icao"]) == (origin, destination)]
                    ready, committed = cargo_daily.stock(con, origin, routes, now, destinations={destination})
                    period = int(now//cargo_daily.DAY)
                    model = cargo_markets.DemandModel(draft["participation"], datetime.fromtimestamp(now, timezone.utc).date(),
                        season_factor=1 + draft["fields"]["season_pct"] / 100)
                    proposed = None
                    if routes:
                        route = routes[0]
                        if record is None:
                            def operations(route):
                                return {(row["id"], sector) for row in route.get("rotation_opportunities", ())
                                        for sector in row["sectors"]}

                            shared = set().union(*(operations(route) for route in routes))
                            scope = [route for route in published if route in routes or shared & operations(route)] if shared else routes
                            lane = cargo_daily.build(con, scope, context["FLEET"], config, now,
                                context["daily_stock_payload"](con)).get((origin, destination))
                            if lane is not None:
                                record = dict(reference_lbs=lane.reference, roll=lane.roll,
                                    directional=lane.directional, seasonal=lane.seasonal, target_lbs=lane.target,
                                    generated_lbs=0, allowance_lbs=max(0,lane.target-ready[destination]-committed[destination]),
                                    remaining_lbs=max(0,lane.target-ready[destination]-committed[destination]),
                                    schedules=lane.schedule, reason="Market not yet visited", completion="unvisited",
                                    diagnostics=dict(factors=lane.factors, references=lane.references, attempts=0))
                        if record:
                            roll, direction, season, factors, target = cargo_daily.target_for(draft, period, route,
                                model.lane(origin, destination, route), record["reference_lbs"])
                            proposed = dict(roll=roll, directional=direction, seasonal=season, factors=factors, target_lbs=target)
                    onboard = warehouses.onboard_cargo(con)
                    counted = warehouses.admission_inventory(con, origin, onboard=onboard)
                    occupied = counted[origin][1]
                    physical = warehouses.physical_inventory(con, conservative=counted, onboard=onboard,
                        human_airborne=context["cargo_airborne_shipments"](con, now)).get(origin, (0, 0))[1]
                    inbound = intelligence.known_inbound(con).get(origin, {})
                    enroute = con.execute("""SELECT COALESCE(SUM(s.gross_weight_lbs),0) FROM otto_flights f
                        JOIN cargo_shipments s ON s.reserved_booking_key='OTTO:' || f.id
                        WHERE f.arr=? AND f.status='Enroute' AND s.status IN ('AT_STATION','HELD_AT_STATION','BOOKED')""",
                        (origin,)).fetchone()[0]
                    intake = dict(con.execute("""SELECT COALESCE(json_extract(m.details,'$.generation_source'),
                            'historic_native') source, SUM(s.gross_weight_lbs) pounds
                        FROM cargo_movements m JOIN cargo_shipments s ON s.id=m.shipment_id
                        WHERE m.event_type='ORDER_RECEIVED' AND m.event_time>=? AND s.origin=? AND s.destination=?
                        GROUP BY source""", (int(now // 86400) * 86400, origin, destination)))
                    warehouse = warehouses.station_capacity(origin, config, physical, occupied, unified=True)
                    capacity = warehouse["capacity_lbs"]
                    ceiling = warehouses.native_ceiling(origin, config, curve)
                    factor = warehouse.get("warehouse_pressure_factor")
                    projected = physical + enroute + sum(inbound.get(key, 0) for key in ("human_committed_lbs", "otto_committed_lbs"))
                    headroom = max(0, ceiling - occupied)
                    warehouse.update(mode="soft" if curve else "hard", overflow_lbs=max(0, ceiling-capacity),
                                     generation_factor=factor, projected_pct=round(100 * projected / capacity, 1))
                    allowance = None
                    if record:
                        daily = record["allowance_lbs"]
                        admitted = record["generated_lbs"]
                        remaining = max(0, min(daily-admitted, record["target_lbs"]-ready[destination]-committed[destination]))
                        after_pressure = daily * (1 if factor is None else factor)
                        after_daily_credit = min(remaining, max(0, after_pressure-admitted))
                        admissible = min(after_daily_credit, headroom)
                        allowance = dict(before_pressure_lbs=daily, after_pressure_lbs=after_pressure, admitted_lbs=admitted,
                            remaining_lbs=remaining, admissible_lbs=admissible,
                            pressure_withheld_lbs=remaining-after_daily_credit, headroom_withheld_lbs=after_daily_credit-admissible)
                    return jsonify(revision=revision, daily=dict(origin=origin, destination=destination, market=record, proposed=proposed,
                        available_lbs=ready[destination], reserved_lbs=committed[destination], intake=intake,
                        admission_headroom_lbs=headroom, warehouse=warehouse, allowance=allowance)), 200, PRIVATE
                routes = context["commercial_connectivity"](con, now)
                occupied, waiting = warehouses.admission_inventory(con), cargo_supply.waiting_by_sector(con)
                physical = warehouses.physical_inventory(con, conservative=occupied,
                    human_airborne=context["cargo_airborne_shipments"](con, now))
                fit_cache = {}

                def payload_limit(route, code):
                    key = (id(route), code)
                    if key not in fit_cache:
                        fit_cache[key] = context["stock_payload_limit"](route, code)
                    return fit_cache[key]

                def fit(route):
                    return any(cargo_orders.order_capacity(route, code, context["FLEET"], payload_limit) > 0 for code in route["aircraft"])

                revised_allocation = cargo_supply.allocation_enabled(st)
                return jsonify(revision=revision,
                    current=measure_od(con, context, config, routes, origin, destination, day, now, occupied, waiting, fit,
                                       physical=physical, payload_limit=payload_limit, revised_allocation=revised_allocation),
                    proposed=measure_od(con, context, draft, routes, origin, destination, day, now, occupied, waiting, fit,
                                        physical=physical, payload_limit=payload_limit, revised_allocation=revised_allocation)), 200, PRIVATE
        except (TypeError, ValueError) as error:
            return jsonify(error=str(error)), 400
        except (sqlite3.Error, OSError):
            return jsonify(error="The cargo preview could not read the current network. Try again."), 503

    @app.get(BASE + "/recommendations")
    @app.get(BASE + "/recommendations/forecast")
    def cargo_recommendations():
        if not INSPECTIONS.acquire(blocking=False):
            return jsonify(error="Cargo analysis is busy. Try again shortly."), 429
        try:
            with finance_reporting.snapshot(context["DB_PATH"]) as (con, _):
                pilot = auth.session_pilot(con)
                if not pilot or not auth.same_origin_browser_request(app):
                    return jsonify(error="Open Cargo Demand Management from an authorized Staff session."), 403
                st, _, (config, revision, _) = read(con)
                now = time.time()
                money = otto_priorities.can_see_finance(con,pilot)
                forecast = request.path.endswith("/forecast")
                if forecast and not money:
                    return jsonify(error="A Staff Finance network report grant is required for projected finances."), 403
                if not cargo_orders.enabled(st):
                    if forecast:
                        return jsonify(error="Unified cargo is off. Refresh the saved mode and recommendation."), 409
                    return jsonify(revision=revision, cards=[], message="Unified native cargo is off. Review demand adjustments after the mode has operating evidence.",
                                   as_of=now, forecast_access=money), 200, PRIVATE
                data = request.args
                if forecast and (set(data)!={"revision","id"} or len(data.get("id",""))>60):
                    raise ValueError("Choose a saved recommendation to preview.")
                if forecast and data["revision"] != revision:
                    return jsonify(error="Saved settings changed. Refresh the recommendation."), 409
                airborne = context["cargo_airborne_shipments"](con, now)
                cards, message = cargo_advice.advisory(con,context,config,inventory(con,config,human_airborne=airborne),now,pilot["id"],money)
                if not forecast:
                    return jsonify(revision=revision,cards=cards,message=message,as_of=now,forecast_access=money), 200, PRIVATE
                card = next((r for r in cards if r["id"]==data["id"] and "setting" in r),None)
                if not card:
                    return jsonify(error="The recommendation changed. Refresh the evidence before editing settings."), 409
                routes = context["commercial_connectivity"](con,now)
                occupied, waiting = warehouses.admission_inventory(con), cargo_supply.waiting_by_sector(con)
                physical = warehouses.physical_inventory(con, conservative=occupied, human_airborne=airborne)
                day = cargo_markets.scenario_date(time.strftime("%Y-%m-%d",time.gmtime(now)))
                fit_cache = {}

                def payload_limit(route, code):
                    key = (id(route), code)
                    if key not in fit_cache:
                        fit_cache[key] = context["stock_payload_limit"](route, code)
                    return fit_cache[key]

                def fit(route):
                    return any(cargo_orders.order_capacity(route, code, context["FLEET"], payload_limit) > 0 for code in route["aircraft"])

                def measure(draft, origin, final):
                    return measure_od(con,context,draft,routes,origin,final,day,now,occupied,waiting,fit,
                                      physical=physical, payload_limit=payload_limit,
                                      revised_allocation=cargo_supply.allocation_enabled(st))

                return jsonify(revision=revision,card=card,
                    forecast=cargo_advice.forecast(con,context,config,card,now,pilot["id"],measure)), 200, PRIVATE
        except ValueError as error:
            return jsonify(error=str(error)), 400
        except (finance_reporting.Unavailable, sqlite3.Error, OSError):
            return jsonify(error="The advisory snapshot is temporarily unavailable. Refresh to try again."), 503
        finally:
            INSPECTIONS.release()

    @app.get(BASE + "/performance")
    def cargo_management_performance():
        days = request.args.get("days", "7")
        if days not in ("1", "7", "30"):
            return jsonify(error="Choose a 24-hour, 7-day or 30-day window."), 400
        station = request.args.get("airport", "").strip().upper()
        region = request.args.get("region", "").strip().upper()
        if station and station not in context["AIRPORTS"]:
            return jsonify(error="Choose a catalogue ICAO airport."), 400
        if region and region not in cargo_markets.REGION_NAMES:
            return jsonify(error="Choose a PAC commercial region."), 400
        if not INSPECTIONS.acquire(blocking=False):
            return jsonify(error="Cargo analysis is busy. Try again shortly."), 429
        try:
            with finance_reporting.snapshot(context["DB_PATH"]) as (con, _):
                pilot = auth.session_pilot(con)
                if not pilot:
                    return jsonify(error="Sign in on the PAC website."), 403
                settings, _, (config, _, _) = read(con)
                now = time.time()
                money = otto_priorities.can_see_finance(con, pilot)
                detail = request.args.get("detail") == "1"
                result = retained(con, context["AIRPORTS"], config, now, int(days), money=money,
                    executive=otto_priorities.can_see_finance(con, pilot, "overview"),
                    detail=detail, station=station or None, region=region or None,
                    unified=cargo_orders.enabled(settings), human_airborne=context["cargo_airborne_shipments"](con, now))
                if detail and (money or can_manage(con, pilot)):
                    result["commodities"] = commodity_reporting.report(
                        con, now-int(days)*86400, now, station=station or None, region=region or None, money=money)
                    result["commodity_reference"] = commodity_reporting.reference()
                    result["strategic_exports"] = strategic_export_performance(
                        con, config, now-int(days)*86400, now, station=station or None, region=region or None)
                return jsonify(result), 200, PRIVATE
        except (finance_reporting.Unavailable, sqlite3.Error, OSError):
            return jsonify(error="The retained report is temporarily unavailable. Try again."), 503

        finally:
            INSPECTIONS.release()
