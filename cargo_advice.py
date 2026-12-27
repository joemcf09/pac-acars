"""Deterministic Staff advice and a bounded, matched seven-day commercial sensitivity."""
from collections import Counter, defaultdict
from datetime import datetime, timezone
from statistics import median

import cargo_demand
import cargo_intelligence as ci
import cargo_management as management
import cargo_network
import cargo_orders
import cargo_supply
import economics
import otto
import otto_priorities as priorities
import schedule_operations
import scheduled_aircraft
import va
import volume
import warehouses

RECOMMENDATION_LIMIT = 6
FIT_MARKETS = 4
MIN_YIELD_FLIGHTS = 4


def market_flows(con, now):
    """True native commercial OD with distinct first departures and withdrawals by week."""
    return con.execute("""WITH activity AS (
        SELECT origin,destination,'admitted' AS kind,created_at ts,gross_weight_lbs lbs FROM cargo_shipments
        WHERE booking_key LIKE 'ORDER:%' AND created_at>=:start AND created_at<:now
        UNION ALL
        SELECT s.origin,s.destination,'expired',m.event_time,s.gross_weight_lbs FROM cargo_movements m
        JOIN cargo_shipments s ON s.id=m.shipment_id WHERE m.event_time>=:start AND m.event_time<:now
        AND m.event_type='ORDER_WITHDRAWN' AND m.from_station=s.origin AND s.booking_key LIKE 'ORDER:%'
        UNION ALL
        SELECT s.origin,s.destination,'unique_departed',MIN(m.event_time),s.gross_weight_lbs FROM cargo_movements m
        JOIN cargo_shipments s ON s.id=m.shipment_id WHERE m.event_time>=:start AND m.event_time<:now
        AND m.event_type='FLIGHT_ARRIVAL' AND m.from_station=s.origin AND m.to_station IS NOT s.origin
        AND (m.status='AT_STATION' OR m.status LIKE 'DELIVERED%') AND s.booking_key LIKE 'ORDER:%'
        GROUP BY s.id)
        SELECT origin,destination,kind,ts>=:week recent,SUM(lbs) lbs FROM activity GROUP BY origin,destination,kind,recent""",
        {"start": now-2*ci.WEEK, "week": now-ci.WEEK, "now": now}).fetchall()


def evidence(con, context, now, origin, destination, actor, *, want_quote=False, preferred=()):
    """One current, ready PAC flight per physical sector. No remote or assumed nominal tail."""
    network = schedule_operations.mode(con)["mode"]
    rules, fleet = context["settings"](), context["schedule_fleet"]()
    busy = {r[0] for r in con.execute(f"SELECT source_id FROM otto_flights WHERE {otto.ACTIVE}")}
    schedules = [r for r in otto.schedule_candidates(con, context, network, now, origins={origin}, until=now+ci.WEEK)
                 if r["arr"] == destination and r["id"] not in busy]
    schedules.sort(key=lambda r: (r.get("out", now), r["id"]))
    if not schedules:
        return {"reason": "No eligible current schedule for this sector."}
    frames = con.execute("SELECT * FROM airframes WHERE location=? AND status='Available' AND asset_id IS NOT NULL ORDER BY reg",
                         (origin,)).fetchall()
    preference = {code: index for index, code in enumerate(preferred)}
    frames = sorted((f for f in frames if not scheduled_aircraft.commitment_problem(con, f, now)),
                    key=lambda f: (preference.get(f["type"],len(preference)), f["reg"]))
    estimate = scheduled_aircraft.estimator(context, fleet)
    for service in schedules[:3]:
        mission = service["mission"]
        if cargo_orders.enabled(rules) and cargo_orders.scheduled(mission):
            mission = cargo_orders.empty_offer(mission)
        eligible = cargo_network.transfer_options(
            con, mission["origin"]["icao"], mission["destination"]["icao"],
            context["scheduled_connectivity"](con), now=now, release_fields=True, mission=mission)
        eligible = [item for item in eligible if not cargo_network.allocation_problem(con, item, mission)]
        waiting = sum(x["gross_weight_lbs"] for x in eligible)
        for f in frames[:12]:
            if scheduled_aircraft.operating_problem(dict(f), mission, context, rules, estimate, fleet=fleet,
                                                    enforce_nominal_range=not context.get("otto_cargo_consolidation"), con=con):
                continue
            try:
                zone = context["flight_zone"](mission)
                if zone and zone.get("level") in ("caution", "restricted"):
                    continue
                profile, _, _, _, room, _, _ = otto.flight_plan(con, f, mission, network, context, rules, now)
                selected = context["automatic_cargo"](con, mission, f["type"], room=room, now=now, eligible=eligible)
                loaded = sum(item["gross_weight_lbs"] for item in selected)
                # Only the retained planning volume plus comparable actual load evidence can support an assumed increment.
                physical_volume = volume.effective_capacity_m3(profile) if volume.enabled(rules) else None
                remaining_volume = physical_volume
                if selected and physical_volume:
                    empty = cargo_orders.empty_offer(mission)
                    booking = dict(mission=empty, aircraft=f["type"], ofp=None, flight_number=service["flight"],
                                   requested_at=now, manifest_seed="allocation")
                    _, packed = volume.consignment(context["build_dispatch_with_transfers"](booking, selected, room_lbs=room,
                                                                          captain={"id": cargo_orders.ORDER_PILOT, "name": "PAC Operations"}))
                    remaining_volume = max(0, physical_volume-packed)
            except ValueError:
                continue
            result = dict(available=waiting, packed=loaded, room=room, spare=max(0, room-loaded), volume=remaining_volume,
                          aircraft=f["type"], registration=f["reg"], network=network, matched=selected,
                          published=sum(r.get("out") is not None for r in schedules),
                          source=service["flight"], next_out=service.get("out"))
            if want_quote and selected and otto.policy(con)["enabled"]:
                body = dict(network=network, source_id=service["id"], registration=f["reg"], cargo_ids=[s["id"] for s in selected])
                try:
                    review = otto.projection(otto.prepare(con, body, context, now, actor))
                except ValueError as error:
                    result["conditional_reason"] = str(error)
                else:
                    verified = review["pricing"] == "Tariff" and all(s["sector_revenue"] and s["sector_revenue"]["reason"]
                        not in {"unresolved", "external_unresolved"} for s in review["shipments"])
                    result["conditional"] = dict(flight=review["flight_number"], aircraft=review["aircraft"],
                        revenue=review["revenue"], cost=review["cost"], contribution=review["profit"],
                        payload_lbs=review["payload_lbs"], costs=review["costs"], verified=verified)
            return result
    return {"reason": "No ready aircraft with verified planning limits and fit at the sector origin."}


def advisory(con, context, config, inventory, now, actor, money):
    changed = ci.latest_change(con)
    if changed is not None and now-changed < ci.RECENT_CHANGE:
        return [], "Allow seven days after the last saved change before assessing another change."
    groups = [defaultdict(list), defaultdict(list)]
    for row in ci.traffic(con, now, 14):
        groups[int(row["ts"] >= now-ci.WEEK)][row["dep"],row["arr"]].append(row)
    past, current = ({key: ci.summarize_flights(rows, money) for key, rows in group.items()} for group in groups)
    for row in market_flows(con, now):
        sample = (current if row["recent"] else past).get((row["origin"],row["destination"]))
        if sample is not None:
            sample[row["kind"]] = round(row["lbs"] or 0)
    stations = {r["icao"]: r for r in inventory}
    fit = {}
    ranked = sorted(current, key=lambda pair: (-current[pair]["flights"], pair))
    for a, b in ranked:
        m, old = current[a,b], past.get((a,b), {})
        if a not in context["AIRPORTS"] or b not in context["AIRPORTS"]:
            continue
        if m["flights"] >= ci.MIN_FLIGHTS and m.get("admitted", 0) > 0 and (
                m.get("utilization") is not None and m["utilization"] < 45 and old.get("utilization") is not None
                and old["utilization"] < 50 and len(fit) < FIT_MARKETS):
            fit[a,b] = evidence(con, context, now, a, b, actor, preferred=[
                code for code,_ in Counter(r["aircraft"] for r in groups[1][a,b]).most_common()])
    raw, message = ci.operation_groups(current, past, stations, now, changed, fit)
    cards, used = [], set()
    for a, b, action, reason in raw:
        if a not in context["AIRPORTS"] or b not in context["AIRPORTS"] or a in used or b in used:
            continue
        used.update((a,b))
        metrics = current[a,b]
        card = dict(id=f"{a}:{b}:{action}", origin=a, destination=b, action=action, reason=reason,
                    evidence=metrics, previous=past[a,b], inventory=stations.get(a),
                    fit={k:v for k,v in fit.get((a,b),{}).items() if k not in {"matched","registration"}}, start=now-ci.WEEK)
        if action in ("increase", "decrease"):
            code, field = (b, "dest_pct") if action == "increase" else (a, "origin_pct")
            old = config["overrides"].get(code, {}).get(field, 100)
            enabled = (config["fields"]["global_pct"] > 0 and config["participation"].get(cargo_demand.market_region(a),100) > 0
                       and config["participation"].get(cargo_demand.market_region(b),100) > 0)
            new = (min(management.AIRPORT_MAX,old+ci.STEP) if action=="increase" else min(old,max(5,old-ci.STEP)))
            if not enabled or not old or new == old:
                continue
            card.update(setting=field, scope=code, current=old, proposed=new, difference=new-old,
                        relative_pct=100*(new-old)/old)
        cards.append(card)
        if len(cards) == RECOMMENDATION_LIMIT:
            break
    for action, profile in (("decrease","conservative"), ("increase","aggressive")):
        matched = [c for c in cards if c["action"] == action]
        if any(c["action"] in {"increase", "decrease"} and c["action"] != action for c in cards):
            continue
        regions = {cargo_demand.market_region(c["origin"]) for c in matched}
        if len(matched) >= 4 and len(regions) >= 3 and config["fields"] == management.preset_fields("balanced"):
            base = matched[0]
            cards.append(dict(base, id="preset:"+profile, action="preset", preset=profile, setting="global_pct", scope="Network alternative",
                current=100, proposed=management.PRESETS[profile]["global_pct"],
                difference=management.PRESETS[profile]["global_pct"]-100, relative_pct=management.PRESETS[profile]["global_pct"]-100,
                reason="Several distinct regions show the same constraint. Review this network alternative separately from local adjustments."))
    local_reductions = defaultdict(list)
    for card in cards:
        if card["action"] == "decrease":
            local_reductions[cargo_demand.market_region(card["origin"])].append(card)
    for region, matched in sorted(local_reductions.items(),key=lambda item:len(item[1]),reverse=True):
        if region in config["participation"] and len(matched)>=3 and config["participation"][region]>5 and not any(
                card["action"]=="increase" and cargo_demand.market_region(card["origin"])==region for card in cards):
            old = config["participation"][region]
            new = max(5,old-ci.STEP)
            cards.append(dict(matched[0],id="region:"+region,action="region",setting="participation",scope=region,
                current=old,proposed=new,difference=new-old,relative_pct=100*(new-old)/old,
                reason="Multiple distinct local origins in this region show sustained excess. Review regional participation as an alternative to individual reductions."))
            break
    if not cards and config["profile"] in ("conservative","aggressive") and money:
        normal = [(a,b) for a,b in ranked if current[a,b]["flights"]>=ci.MIN_FLIGHTS and current[a,b]["observed_days"]>=ci.MIN_DAYS
                  and current[a,b]["covered"]>=.75*current[a,b]["flights"] and current[a,b].get("priced",0)>=ci.MIN_FLIGHTS
                  and 45<=(current[a,b].get("utilization") or 0)<=70 and (current[a,b].get("contribution") or 0)>0
                  and 45<=(past.get((a,b),{}).get("utilization") or 0)<=70 and current[a,b].get("admitted",0)>0
                  and current[a,b].get("expired",0)<=.08*current[a,b]["admitted"]
                  and stations.get(a,{}).get("occupancy_pct",0)<.75*stations.get(a,{}).get("admission_pct",85)]
        if len({cargo_demand.market_region(a) for a,_ in normal})>=3:
            a,b = normal[0]
            old = config["fields"]["global_pct"]
            cards.append(dict(id="preset:balanced",action="preset",preset="balanced",setting="global_pct",scope="Network alternative",
                origin=a,destination=b,current=old,proposed=100,difference=100-old,relative_pct=100*(100-old)/old,
                evidence=current[a,b],previous=past[a,b],reason="Recent recurring services in several regions support the standard profile."))
    if not cards and config["fields"] == management.preset_fields("balanced"):
        message = message or "Maintain Balanced. A profile change needs a sustained, documented constraint or lift opportunity."
    return cards, message


def comparable(con, origin, destination, sector, aircraft, now):
    """Observed per-shipment sector effects only, grouped before computing mixed yield."""
    return [dict(r) for r in con.execute("""WITH ops AS (
        SELECT 'PIREP:' || id AS operation,'human' AS source,revenue,cost,profit,payload_lbs,
            CASE WHEN json_valid(detail) THEN json_extract(detail,'$.economics.costs.handling') END AS handling
        FROM pireps WHERE dep=:origin AND arr=:sector AND aircraft=:type AND filed_at>=:start AND filed_at<:now
        AND category='Scheduled' AND demo=0 AND review_status='Accepted'
        UNION ALL
        SELECT 'OTTO:' || id,'otto',revenue,cost,revenue-cost,payload_lbs,
            CASE WHEN json_valid(settlement) THEN json_extract(settlement,'$.costs.handling') END
        FROM otto_flights WHERE dep=:origin AND arr=:sector AND aircraft=:type AND completed_at>=:start AND completed_at<:now
        AND status='Completed' AND loading_mode='commercial'
        ), awards AS (
        SELECT o.operation,e.shipment_id,SUM(e.amount_cents) AS cents,MAX(s.gross_weight_lbs) AS lbs,
            MAX(CASE WHEN json_valid(s.data) AND typeof(json_extract(s.data,'$.awb_doc.vol_m3')) IN ('integer','real')
                THEN json_extract(s.data,'$.awb_doc.vol_m3') END) AS m3
        FROM ops o JOIN cargo_commercial_effects e ON e.operation=o.operation AND e.voided_at IS NULL
        JOIN cargo_shipments s ON s.id=e.shipment_id
        WHERE s.origin=:origin AND s.destination=:destination AND s.booking_key LIKE 'ORDER:%'
        GROUP BY o.operation,e.shipment_id)
        SELECT o.operation,o.source,o.revenue,o.cost,o.profit,o.payload_lbs,o.handling,
            SUM(a.cents) AS cents,SUM(a.lbs) AS lbs,
            MIN(CASE WHEN a.m3>0 THEN a.lbs/a.m3 END) AS low_density,COUNT(a.m3) AS volume_n,COUNT(*) AS awbs
        FROM ops o JOIN awards a ON a.operation=o.operation GROUP BY o.operation""",
        {"origin":origin, "destination":destination, "sector":sector, "type":aircraft, "start":now-30*ci.DAY, "now": now})]


def proposed_config(config, card):
    if card.get("preset"):
        return dict(config, fields=management.preset_fields(card["preset"]))
    if card["setting"] == "participation":
        return dict(config,participation=config["participation"] | {card["scope"]: card["proposed"]})
    code, field = card["scope"], card["setting"]
    row = {"origin_pct":100, "dest_pct":100, "reason":"", "admission_pct":None, **config["overrides"].get(code,{})}
    row[field] = card["proposed"]
    return dict(config, overrides=config["overrides"] | {code:row})


def quantity(demand, existing, admission_room, lift, *, loadable_existing=None):
    admitted = min(demand, admission_room)
    loadable = existing if loadable_existing is None else loadable_existing
    transported = min(lift,loadable+admitted) if lift is not None else None
    return dict(demand=round(demand), admitted=round(admitted), transported=round(transported) if transported is not None else None,
                warehouse_lbs=round(max(0,existing+admitted-transported)) if transported is not None else None,
                revenue=None, expense=None, contribution=None)


def modeled_finance(current, proposed, sample, aircraft, planned_count, context):
    """Price only feasible same-sector pounds. Existing flight costs stay in both cases."""
    if len(sample) < MIN_YIELD_FLIGHTS or any(r[k] is None for r in sample for k in ("cost","revenue","profit","handling")):
        return None
    if any(not r["lbs"] or not r["payload_lbs"] for r in sample):
        return None
    yields = [r["cents"]/100/r["lbs"] for r in sample]
    yield_lb = sum(r["cents"] for r in sample)/100/sum(r["lbs"] for r in sample)
    fixed_revenue = planned_count*sum(r["revenue"]-r["cents"]/100 for r in sample)/len(sample)
    # Fleet expense service uses the same cargo handling line as settlement. Known modeled block fuel is payload independent.
    profile = context["FLEET"][aircraft]
    handle = economics.cost_lines(aircraft, profile, 0, 0, 0, 1 / volume.LB_PER_KG, 0)["handling"]
    fixed = planned_count*sum(r["cost"]-r["lbs"]*handle for r in sample)/len(sample)
    human_share = sum(r["source"] == "human" for r in sample)/len(sample)
    base_profit = median(r["profit"] for r in sample)*planned_count
    baseline_pay = max(0,base_profit)*va.PROFIT_SHARE*human_share
    for row in (current, proposed):
        pounds = row["transported"]
        revenue = fixed_revenue+pounds*yield_lb
        incremental = (pounds-current["transported"])*(yield_lb-handle)
        payroll = max(0,base_profit+incremental)*va.PROFIT_SHARE*human_share
        expense = fixed + pounds*handle + payroll
        row.update(revenue=round(revenue),expense=round(expense),contribution=round(revenue-expense))
    delta = proposed["transported"]-current["transported"]
    payroll_delta = max(0,base_profit+delta*(yield_lb-handle))*va.PROFIT_SHARE*human_share-baseline_pay
    bounds = sorted(round(delta*(y-handle)-payroll_delta) for y in (min(yields),max(yields)))
    return dict(sample_flights=len(sample), yield_lbs=round(yield_lb,2), contribution_range=bounds)


def forecast(con, context, config, card, now, actor, measure):
    origin, final = card["origin"], card["destination"]
    current_od = measure(config, origin, final)
    proposed_od = measure(proposed_config(config,card),origin,final)
    path = max(current_od["routes"], key=lambda r: r["shared_lbs_day"], default={}).get("path",[])
    alt = max(proposed_od["routes"], key=lambda r: r["shared_lbs_day"], default={}).get("path",[])
    sector = path[1] if len(path)>1 else None
    reasons, caveats = [], ["One representative market and first flown sector. Shared capacity and alternatives cannot be added.",
        "Same inventory and departures in both cases. A shed snapshot provides conservative admission headroom with no future turnover credit.",
        "Observed revenue and cost for other freight on matched flights remain fixed.",
        "PAC estimated planning keeps modeled block fuel and fixed transportation costs constant. Actual fuel and pilot mix may vary."]
    current_day, proposed_day = current_od["tender_lbs_day"], proposed_od["tender_lbs_day"]
    if not sector or path != alt:
        reasons.append("No stable compatible DC-03 routing in both scenarios.")
    known = ci.known_inbound(con).get(origin,{})
    airborne = con.execute("SELECT COALESCE(SUM(payload_lbs),0) FROM otto_flights WHERE arr=? AND status='Enroute'",(origin,)).fetchone()[0]
    incoming = known.get("human_committed_lbs",0)+known.get("otto_committed_lbs",0)+airborne
    room = max(0,warehouses.capacity(origin, config)*management.admission(origin,config)-current_od["origin_occupied_lbs"]-incoming)
    backlog = con.execute("""SELECT COALESCE(SUM(gross_weight_lbs),0) FROM cargo_shipments
        WHERE origin=? AND current_station=? AND destination=? AND booking_key LIKE 'ORDER:%'
        AND status IN ('AT_STATION','HELD_AT_STATION') AND reserved_booking_key IS NULL
        AND (claimed_by IS NULL OR claimed_until<?)""", (origin,origin,final,now)).fetchone()[0]
    observations = [r for r in ci.traffic(con,now,14) if r["dep"]==origin and r["arr"]==sector]
    preferred = [code for code,_ in Counter(r["aircraft"] for r in observations).most_common()]
    fit = evidence(con,context,now,origin,sector,actor,want_quote=True,preferred=preferred) if sector else {}
    rows = [r for r in observations if r["aircraft"]==fit.get("aircraft")]
    retained = [r for r in rows if r["room"] and r["payload_lbs"] is not None]
    sample = comparable(con, origin, final, sector, fit["aircraft"], now) if fit.get("aircraft") else []
    actual_fit = [r["low_density"] for r in sample if r["awbs"]==r["volume_n"] and r["low_density"]]
    frequency = min(sum(r["ts"]>=now-ci.WEEK for r in retained),sum(r["ts"]<now-ci.WEEK for r in retained))
    if fit.get("network") == "soc" and fit.get("published"):
        frequency = min(frequency,fit["published"])
    lift = None
    loadable = sum(r["gross_weight_lbs"] for r in fit.get("matched",[]) if r["origin"]==origin
                   and r["destination"]==final and r["booking_key"].startswith("ORDER:") and
                   (r["customer_deadline"] is None or r["customer_deadline"]+cargo_orders.ROLLOVER_GRACE_S>=(fit.get("next_out") or now)))
    if any(r["customer_deadline"] is not None and r["customer_deadline"]+cargo_orders.ROLLOVER_GRACE_S < (fit.get("next_out") or now)
           for r in fit.get("matched",[])):
        caveats.append("Current freight projected past its withdrawal grace before departure is excluded from modeled carriage.")
    if len(path)>2:
        onward = priorities.OnwardEvidence(con,context,now,now+ci.WEEK,origins={sector})
        item = dict(destination=final, customer_deadline=now+ci.WEEK, data={})
        if not sector or not onward.covered(sector,item,now+ci.DAY):
            reasons.append("Onward service for this connecting market is unverified.")
        caveats.append("The revenue basis is actual recognized first-sector yield. Final delivery and additional sector revenue are excluded.")
    if not fit.get("aircraft") or len(retained)<ci.MIN_FLIGHTS or frequency<2:
        reasons.append(fit.get("reason") or "At least six comparable payload records and two flights in each recent week are needed.")
    elif fit["available"] <= fit["packed"] and fit.get("volume") is not None and actual_fit and not reasons:
        observed_spare = min(max(0,r["room"]-r["payload_lbs"]) for r in retained)
        spare = min(fit["spare"],fit["volume"]*min(actual_fit),observed_spare)
        lift = loadable+spare*frequency
    elif not reasons and fit["available"] > fit["packed"]:
        # Existing candidates outrank hypothetical units. Do not monetize nominal spare capacity.
        lift = loadable
        caveats.append("Existing eligible freight did not all pack. No unproven additional compatible capacity was credited.")
    elif not reasons:
        reasons.append("Retained shipment volume or compatible spare packing evidence is missing.")
    current, proposed = (quantity(day*7,backlog,room,lift,loadable_existing=loadable) for day in (current_day,proposed_day))
    financial = None
    if lift is not None:
        financial = modeled_finance(current,proposed,sample,fit["aircraft"],frequency,context)
        if not financial:
            reasons.append("At least four comparable DC-FIN sector records with recognized AWB yield and attributable costs are needed.")
    difference = {key: (proposed[key]-current[key]) if proposed[key] is not None and current[key] is not None else None for key in current}
    return dict(as_of=now, evidence_start=now-30*ci.DAY, days=7, origin=origin, destination=final, path=path,
                current=current, proposed=proposed, difference=difference, finance=financial, missing=reasons,
                modeled_departures=frequency, capacity_source="Retained recurring human/Otto operations and current dispatch fit",
                offered_lbs=fit.get("available"), packed_lbs=fit.get("packed"), limitations=caveats, conditional=fit.get("conditional"),
                stage_room_lbs=round(room), expiry_risk="Additional uncarried freight may increase expiry." if
                difference["warehouse_lbs"] is not None and difference["warehouse_lbs"]>0 else None)
