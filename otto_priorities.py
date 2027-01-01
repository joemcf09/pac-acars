"""Bounded, read-only backlog recovery using the existing Otto release estimate."""
from collections import Counter, defaultdict
from contextlib import contextmanager
import math
import time

import aircraft_turnaround
import cargo_intelligence
import cargo_management
import cargo_network
import cargo_orders
import cargo_supply
import company
import finance_reporting
import otto
import schedule_operations
import scheduled_aircraft
from staff_capabilities import FINANCE_OBSERVER, finance_grant
import warehouses

Unavailable = finance_reporting.Unavailable
MAX_SCHEDULES = 18
MAX_QUOTES = 24
MAX_TAILS = 2
STATION_LIMIT = 16
DUE_SOON = 24 * 3600


@contextmanager
def snapshot(context):
    with finance_reporting.snapshot(context["DB_PATH"]) as (con, _):
        yield con


def can_see_finance(con, pilot, report="network"):
    if not pilot:
        return False
    pid = pilot["id"]
    roles = company.roles_of(con, pid)
    return bool(pilot["staff"] or "ceo" in roles or (report in FINANCE_OBSERVER and "staff_observer" in roles)
                or finance_grant(report) in company.grants_of(con, pid))


def station_stock(con, now, origin):
    return dict(con.execute("""SELECT current_station,SUM(gross_weight_lbs) AS lbs FROM cargo_shipments
        WHERE status IN ('AT_STATION','HELD_AT_STATION') AND reserved_booking_key IS NULL
        AND (claimed_by IS NULL OR claimed_until < ?) AND COALESCE(security_status,'') IN ('','SPX','SCO','SHR')
        AND (?='' OR current_station=?) GROUP BY current_station ORDER BY lbs DESC,current_station LIMIT ?""",
        (now, origin, origin, STATION_LIMIT + 1)).fetchall())


def shed_pressure(code, inventory, config, *, unified):
    row = inventory.get(code)
    if row is None:
        row = warehouses.station_capacity(code, config, 0, 0, unified=unified)
    return dict(occupied_lbs=round(row["physical_lbs"]), capacity_lbs=row["capacity_lbs"],
                admission_pct=row["admission_pct"], admission_used_lbs=round(row["admission_used_lbs"]),
                onboard_lbs=round(row.get("onboard_lbs", 0)), inbound_lbs=round(row.get("inbound_lbs", 0)))

def load_details(selected, eligible, src, dst, now, arrival):
    def weight(items):
        return round(sum(x["gross_weight_lbs"] for x in items))

    deadlines = [x["customer_deadline"] for x in selected if x["customer_deadline"] is not None]
    eligible_lbs = weight(eligible)
    return dict(eligible_lbs=eligible_lbs, unallocated_lbs=eligible_lbs-weight(selected), awbs=len(selected),
                local_lbs=weight(x for x in selected if x["origin"] == src),
                transfer_lbs=weight(x for x in selected if x["origin"] != src),
                final_lbs=weight(x for x in selected if x["destination"] == dst),
                road_lbs=weight(x for x in selected if x.get("truck")),
                connecting_lbs=weight(x for x in selected if x["destination"] != dst and not x.get("truck")),
                oldest_created=min((x.get("created_at") for x in selected if x.get("created_at")), default=None),
                earliest_deadline=min(deadlines, default=None),
                overdue_lbs=weight(x for x in selected if x["customer_deadline"] and x["customer_deadline"] <= now),
                due_soon_lbs=weight(x for x in selected if x["customer_deadline"] and now < x["customer_deadline"] <= now+DUE_SOON),
                direct_late_lbs=weight(x for x in selected if x["destination"] == dst and x["customer_deadline"]
                                       and x["customer_deadline"] < arrival))


def quote(con, context, source, network, frame, eligible, pressure, onward, now, actor, rules):
    mission = source["mission"]
    if cargo_orders.enabled(rules) and cargo_orders.scheduled(mission):
        mission = cargo_orders.empty_offer(mission)
    _, _, _, _, room, _, _ = otto.flight_plan(con, frame, mission, network, context, rules, now, departure=source.get("out"))
    selected = context["automatic_cargo"](con, mission, frame["type"], room=room, now=now, eligible=eligible)
    if not selected:
        raise ValueError("No eligible whole AWB fits the planned payload, volume and handling limits.")
    body = dict(network=network, source_id=source["id"], registration=frame["reg"],
                cargo_ids=[item["id"] for item in selected], planning_method="estimated")
    detail = otto.prepare(con, body, context, now, actor)
    result = otto.projection(detail)
    src, dst = result["origin"], result["destination"]
    load = load_details(selected, eligible, src, dst, now, result["planned_in"])
    waiting = [item for item in selected if item["destination"] != dst and not item.get("truck")]
    covered = [item for item in waiting if onward.covered(dst, item, result["planned_in"])]
    destination = pressure[dst]
    congestion = (destination["occupied_lbs"] + destination["inbound_lbs"] + load["connecting_lbs"] + load["road_lbs"]
                  >= destination["capacity_lbs"] * destination["admission_pct"] / 100)
    qualifications = []
    if congestion and (load["connecting_lbs"] or load["road_lbs"]):
        qualifications.append("Transfer or road freight may add pressure at the destination shed.")
    if len(covered) < len(waiting):
        qualifications.append("Some connecting AWBs lack timely observed or dated onward service evidence.")
    if waiting or load["road_lbs"]:
        qualifications.append("Arrival here does not establish final delivery.")
    interline = (result.get("cargo_revenue") or {}).get("interline_revenue_cents")
    if any((shipment.get("sector_revenue") or {}).get("treatment") == "interline_reciprocal"
           for shipment in result["shipments"]):
        qualifications.append("May carry reciprocal Interline freight without an internal tariff.")
    finance = result["finance"]
    incomplete = finance["incomplete"] or any(
        not isinstance(result[key], (int, float)) or not math.isfinite(result[key])
        for key in ("revenue", "cost", "profit")
    )
    if incomplete:
        qualifications.append("A material commercial or operating estimate is unverified.")
    estimate_profit = result["break_even"]["fully_allocated_profit"]
    status = "uncertain" if incomplete else "positive" if estimate_profit > 0 else "nonpositive"
    return dict(**load, **{key: result[key] for key in ("schedule", "registration", "aircraft", "flight_number",
                "origin", "destination", "planned_out", "planned_in", "block_min", "payload_lbs", "room_lbs", "review",
                "revenue", "cost", "costs", "volume_m3", "available_volume_m3")},
                profit=estimate_profit if not incomplete else None,
                finance=finance, break_even=result["break_even"], unresolved_awbs=result["unresolved_awbs"],
                deferred_awbs=result["deferred_awbs"], unresolved_lbs=result["unresolved_lbs"],
                cargo_ids=body["cargo_ids"], range_advisory=result.get("range_advisory"),
                mode=source.get("scheduling_model", "legacy" if network == "legacy" else "advanced"),
                revenue_reasons=dict(Counter(s["sector_revenue"]["reason"] if s["sector_revenue"] else "unverified"
                                             for s in result["shipments"])),
                contribution_hour=round(60*estimate_profit/result["block_min"]) if not incomplete and result["block_min"] else None,
                utilization=round(100*result["payload_lbs"]/room, 1) if room else None, estimate=status,
                origin_shed=pressure[src], destination_shed=destination, onward_covered_awbs=len(covered),
                onward_awbs=len(waiting), qualifications=qualifications,
                interline_revenue_cents=interline, destination_pressure=congestion and bool(waiting or load["road_lbs"]),
                stranded=len(covered) < len(waiting), estimated_at=now)


class OnwardEvidence:
    def __init__(self, con, context, now, until, origins=None):
        self.scheduled = defaultdict(list)
        for row in otto.schedule_candidates(con, context, schedule_operations.mode(con)["mode"], now, until=until, origins=origins):
            if row.get("out") and row.get("scheduled_in"):
                self.scheduled[row["dep"], row["arr"], cargo_network.service_customer(row["mission"])].append(
                    (row["out"], row["scheduled_in"]))
        history = con.execute(f"""WITH ops AS ({finance_reporting.ops_cte()})
            SELECT dep,arr,COUNT(DISTINCT CAST(ts/86400 AS INTEGER)) AS days,MAX(ts) AS latest,AVG(block_min) AS block
            FROM ops WHERE category='Scheduled' AND block_min>0
            AND (:origins IS NULL OR dep IN (SELECT value FROM json_each(:origins))) GROUP BY dep,arr""",
            {"start": now-14*86400, "end": now, "origins":otto.encode(sorted(origins)) if origins is not None else None})
        self.observed = {(r["dep"], r["arr"]): dict(r) for r in history if r["days"] >= 3 and r["latest"] >= now-4*86400}

    def covered(self, dep, item, ready):
        final = item["destination"]
        deadline = item["customer_deadline"] or ready+3*86400
        earliest = ready+2*3600
        customer = item["data"].get("customer_ref")
        flights = self.scheduled.get((dep, final, None), [])
        if customer:
            flights = flights + self.scheduled.get((dep, final, customer), [])
        if any(earliest <= out < arrival <= deadline for out, arrival in flights):
            return True
        history = self.observed.get((dep, final))
        return bool(history and earliest + 14*86400/history["days"] + 60*history["block"] <= deadline)


def search(con, context, args, now, actor, *, money=True):
    dep, arr, kind = (args.get(key, "").strip().upper()[:12] for key in ("dep", "arr", "type"))
    if (dep and dep not in context["AIRPORTS"]) or (arr and arr not in context["AIRPORTS"]) or (kind and kind not in context["FLEET"]):
        raise ValueError("Choose catalogue ICAO airports and a fleet type.")
    horizon = args.get("hours", "48")
    mode, outcome = args.get("mode", ""), args.get("outcome", "all")
    sort = args.get("sort", "contribution" if money else "weight")
    if (horizon not in ("24", "48", "72", "168") or mode not in ("", "legacy", "basic", "advanced")
            or outcome not in ("positive", "all", "nonpositive", "uncertain") or sort not in (
            "contribution", "direct", "hour", "utilization", "weight", "urgency", "congestion", "relief")):
        raise ValueError("Choose supported dispatch priority filters.")
    if not money:
        outcome, sort = "all", sort if sort in ("utilization", "weight", "urgency", "congestion", "relief") else "weight"
    stock = station_stock(con, now, dep)
    top = dict(list(stock.items())[:STATION_LIMIT])
    network = schedule_operations.mode(con)["mode"]
    until = now+int(horizon)*3600
    source_rows = otto.schedule_candidates(con, context, network, now, origins=set(top), until=until) if top else []
    busy = {r[0] for r in con.execute(f"SELECT source_id FROM otto_flights WHERE {otto.ACTIVE}")}
    source_rows = [r for r in source_rows if (not arr or r["arr"] == arr) and r["id"] not in busy and
                   (not mode or mode == r.get("scheduling_model", "legacy" if network == "legacy" else "advanced"))]
    fleet, rules = context["schedule_fleet"](), context["settings"]()
    estimate = scheduled_aircraft.estimator(context, fleet)
    frames = defaultdict(list)
    turns = aircraft_turnaround.active_times(con, now)
    all_frames = con.execute("""SELECT * FROM airframes WHERE status='Available' AND asset_id IS NOT NULL
        ORDER BY type,reg""").fetchall()
    for f in all_frames:
        if f["location"] in top and (not kind or f["type"] == kind) and not scheduled_aircraft.commitment_problem(
                con, f, now, departure=turns.get(f["asset_id"])):
            frames[f["location"]].append(f)
    queue = cargo_supply.waiting_by_sector(con)
    ready_types = {code: {f["type"] for f in tails} for code,tails in frames.items()}

    def equipment_at_origin(row):
        return any(not scheduled_aircraft.type_problem(row["mission"], code, context, estimate, fleet=fleet)
                   for code in ready_types.get(row["dep"], ()))

    source_rows.sort(key=lambda r: (not equipment_at_origin(r), -queue.get((r["dep"], r["arr"]), 0),
                                   -top[r["dep"]], r.get("out", now), r["id"]))
    trimmed, sector_counts = [], Counter()
    for r in source_rows:
        key = (r["dep"], r["arr"], cargo_network.service_customer(r["mission"]))
        if sector_counts[key] < 2:
            sector_counts[key] += 1
            trimmed.append(r)
    legacy = cargo_orders.policy(rules)
    config = cargo_management.runtime(con, rules, legacy)[0]
    unified = cargo_orders.enabled(rules)
    inventory = warehouses.station_inventory(con, config, now=now, unified=unified)
    evaluated, blocked, quotes = [], [], 0
    coverage = dict(airports=len(top), airports_limited=len(stock) > STATION_LIMIT, in_scope=len(source_rows),
                    max_schedules=MAX_SCHEDULES, max_quotes=MAX_QUOTES, assessed=0, quoted=0, elapsed_limited=False)
    if trimmed:
        onward = OnwardEvidence(con,context,now,now+7*86400,origins={r["arr"] for r in trimmed[:MAX_SCHEDULES]})
        eligible_by_market = {}
        routes = context["scheduled_connectivity"](con)
        deadline = time.monotonic()+1.9
        for r in trimmed[:MAX_SCHEDULES]:
            if time.monotonic() >= deadline or quotes >= MAX_QUOTES:
                coverage["elapsed_limited"] = time.monotonic() >= deadline
                break
            coverage["assessed"] += 1
            src, dst, mission = r["dep"], r["arr"], r["mission"]
            matching = [f for f in frames[src] if not scheduled_aircraft.operating_problem(
                dict(f), mission, context, rules, estimate, fleet=fleet, con=con, now=now, departure=r.get("out") or now)]
            matching.sort(key=lambda f: (f["type"] not in r["types"], f["reg"]))
            if not matching:
                remote = any(f["location"] != src and (not kind or f["type"] == kind)
                    and not scheduled_aircraft.type_problem(mission, f["type"], context, estimate, fleet=fleet)
                    and not scheduled_aircraft.commitment_problem(con, f, now) for f in all_frames)
                blocked.append(dict(flight=r["flight"], dep=src, arr=dst,
                                    reason="No compatible aircraft ready for departure at origin.", positioning_dependent=remote))
                continue
            market = (src,dst,cargo_network.service_customer(mission))
            if market not in eligible_by_market:
                eligible_by_market[market] = cargo_network.transfer_options(con,src,dst,routes,now=now,release_fields=True,mission=mission)
            eligible = eligible_by_market[market]
            if not eligible:
                continue
            pressure = {code: shed_pressure(code, inventory, config, unified=unified) for code in (src, dst)}
            distinct = {f["type"]: f["reg"] for f in reversed(matching)}
            shortlist = sorted(matching, key=lambda f: (f["reg"] != distinct[f["type"]], f["type"] not in r["types"], f["reg"]))
            for frame in shortlist[:min(MAX_TAILS, MAX_QUOTES-quotes)]:
                quotes += 1
                try:
                    item = quote(con, context, r, network, frame, eligible, pressure, onward, now, actor, rules)
                except ValueError as error:
                    blocked.append(dict(flight=r["flight"], dep=src, arr=dst, reason=str(error), positioning_dependent=False))
                    continue
                item["alternatives"] = [{"registration": f["reg"], "aircraft": f["type"]} for f in matching if f["reg"] != frame["reg"]][:5]
                evaluated.append(item)
    coverage["quoted"] = quotes
    cargo_counts = Counter(key for item in evaluated for key in item["cargo_ids"])
    tail_counts = Counter(item["registration"] for item in evaluated)
    for item in evaluated:
        item["competing"] = tail_counts[item["registration"]] > 1 or any(cargo_counts[key] > 1 for key in item["cargo_ids"])
    ranks = {"contribution": lambda x: x["profit"], "hour": lambda x: x["contribution_hour"],
             "direct": lambda x: x["finance"]["direct_contribution"], "utilization": lambda x: x["utilization"],
             "weight": lambda x: x["payload_lbs"], "urgency": lambda x: x["overdue_lbs"] + x["due_soon_lbs"],
             "congestion": lambda x: x["origin_shed"]["occupied_lbs"] / x["origin_shed"]["capacity_lbs"],
             "relief": lambda x: x["payload_lbs"] / x["origin_shed"]["capacity_lbs"]}
    candidates = [r for r in evaluated if outcome == "all" or r["estimate"] == outcome]

    def rank(item):
        value = ranks[sort](item)
        legacy = item["finance"]["basis"] == "legacy" and sort in ("contribution", "hour")
        congested = outcome == "positive" and (item["destination_pressure"] or item["stranded"])
        return congested, value is None, legacy, -(value or 0), item["planned_out"], item["registration"]

    candidates.sort(key=rank)
    if not money:
        for item in candidates:
            for key in ("revenue", "cost", "profit", "contribution_hour", "costs", "estimate", "revenue_reasons", "review",
                        "interline_revenue_cents", "break_even", "finance", "unresolved_awbs", "unresolved_lbs", "deferred_awbs"):
                item.pop(key, None)
            item["qualifications"] = [s for s in item["qualifications"] if not s.startswith("A material commercial")]
    page, size = otto.page_args(args)
    size = min(12, size)
    if args.get("grouped") == "1":
        grouped = {}
        for row in candidates:
            schedule = row["schedule"]
            grouped.setdefault((schedule["network"], schedule["id"]), []).append(row)
        groups = list(grouped.values())
        total = len(groups)
        page = min(page, max(1, math.ceil(total/size)))
        result = dict(groups=groups[(page-1)*size:page*size])
    else:
        total = len(candidates)
        page = min(page, max(1, math.ceil(total/size)))
        result = dict(rows=candidates[(page-1)*size:page*size])
    return dict(**result, blocked=blocked[:12] if args.get("ready")!="1" else [], network=network,
                horizon_hours=int(horizon), as_of=now, coverage=coverage, money=money,
                page=page, size=size, total=total, dispatch_enabled=bool(otto.policy(con)["enabled"]))
