"""Run isolated, paired commercial scenarios with PAC warehouse and settlement code."""
from argparse import ArgumentParser
from collections import Counter, defaultdict
from contextlib import closing, redirect_stdout
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from functools import lru_cache
import heapq
import json
import math
import os
from pathlib import Path
import random
import sys
import time
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

import bridge
import cargo_demand
import cargo_management
import cargo_network
import cargo_orders
import cargo_revenue
import cargo_supply
import cargo_tariffs
import commodity_catalog
import dispatch
import economics
import otto
import otto_positioning
import schedule_basic
import schedule_calendar
import va
import volume
import warehouses
from tools import cargo_calibrate as calibration
from tools import cargo_demand_study, cargo_export_study, soc_rotation_replay
import schedule_rotations
from tools.cargo_capacity_replay import seeded_uuid

INPUT = ROOT / "docs/dc-04/sustainability-inputs.json"
DAY = 86_400
UTC = timezone.utc
CONTROLS = {"A": (False, False), "B": (True, False), "C": (False, True), "D": (True, True)}
# A separately rostered tail crosses Anchorage with through cargo, returns to
# Anchorage commercially, then positions empty to the start of its next duty.
TECH = ("PAC7001", "PAC7008", "PAC1469", "PAC7014")
UNRESOLVED = {"unresolved", "external_unresolved", "unpaid", "unpaid_legacy_onward", "unverified_progress"}
EXTRA = (
    (TECH[0], "B77F", [2], "00:30"),
    (TECH[1], "B77F", [2], "13:00"),
    (TECH[2], "B77F", [2], "22:00"),
    (TECH[3], "B77F", [3], "07:00"),
)


DORMANT = (
    "PAC1409","PAC6014","PAC7006","PAC7003","PAC7005","PAC1055","PAC1039",
    "PAC2005","PAC6110","PAC7035","PAC1487","PAC4024","PAC1309","PAC5048",
    "PAC5035","PAC5034","PAC2071",
)
REUSABLE = ("PAC1419", "PAC6059", "PAC1058", "PAC1121", "PAC1057", "PAC1120")
PROBE_ORIGINS = {"VHHH","ZSPD","ZGSZ","ZGGG","ZHCC","RKSI","PANC","KCVG","KMIA","LIMC","OMDW",
                 "EDDP","PHNL","KLAX","KDFW","SCEL","SPJC","NZAA","EBLG","FAOR","HAAB","PABE"}
RECOVERY = ("PAC7035","PAC1487")


def study_roster(schedule, start, seed, environment):
    if environment!="mixed":
        return schedule
    by_rotation=defaultdict(list)
    for rows in schedule.values():
        for row in rows:
            by_rotation[row.rotation].append(row)
    filtered=defaultdict(list)
    for rotation, rows in by_rotation.items():
        day=(rows[0].time-start)//DAY
        if (8<=day<20 and any(d.operator=="human" for d in rows)
                and not rotation.startswith("CALTECH") and random.Random(f"{seed}/{rotation}").random()<.72):
            continue
        for row in rows:
            filtered[row.time].append(row)
    for day in (21,25,28):
        when=start+day*DAY+4*3600
        for index, key in enumerate(RECOVERY):
            actual=when+index*15*3600
            filtered[actual].append(Departure(actual,key,"B77F",None,"CALREC",f"CALREC/{day}","human"))
    return filtered


def availability(con, app, routes, fixed, at, payload_limit, rotation_by_tail):
    records = []
    seen = set()
    for route in routes:
        origin, destination = market(route)
        if origin not in PROBE_ORIGINS or route.get("customer_ref") or (origin,destination) in seen:
            continue
        seen.add((origin,destination))
        code = next((code for code in route["aircraft"] if payload_limit(route,code)>0),None)
        if not code:
            continue
        room=payload_limit(route,code)
        freight, offered=options(con,app,route,code,room,at,fixed)
        pounds=sum(item["gross_weight_lbs"] for item in freight)
        booking=dict(mission=cargo_orders.empty_offer(route),aircraft=code,flight_number=route["id"],
                      requested_at=at,manifest_seed="availability",cargo_accounting_version=cargo_revenue.VERSION)
        booking["dispatch"]=app.build_dispatch_with_transfers(booking,freight,room_lbs=room,captain=calibration.PILOT)
        booking.update(economics.booking_freight_terms(booking["mission"],code,app.FLEET,app.settings(),route["distance_nm"]))
        app.prepare_cargo_commercial(con,booking)
        block=route["target_block_min"]
        trip=app.FLEET[code].get("fuel_burn_pph",8000)*(max(.25,(block-25)/60)*1.05+.08)
        report=dict(dep=origin,arr=destination,status="Delivered",payload_lbs=pounds,block_min=block,fuel_used_lbs=trip)
        estimate=economics.flight_economics(report,booking,app.FLEET,app.settings(),route["distance_nm"])
        covered=estimate.get("cargo_revenue") or {}
        unknown=covered.get("unresolved_awbs")
        if unknown is None:
            unknown=sum(count for reason,count in covered.get("exceptions",{}).items() if reason in UNRESOLVED)
        complete=not unknown
        ready=[item for item in rotation_by_tail.values() if item==(origin,code)]
        records.append(dict(origin=origin,destination=destination,code=code,available_lbs=offered,
                            feasible_lbs=pounds,room_lbs=room,meaningful=pounds>=.30*room,
                            estimated_profit=estimate["profit"] if complete else None,
                            ready_tails=len(ready),candidate_profit=complete and estimate["profit"]>0 and pounds>=.30*room))
    return records


@dataclass(frozen=True)
class Departure:
    time: int
    route: str
    code: str
    customer: str | None
    tail: str
    rotation: str
    operator: str
    activity: str = "commercial"


def market(route):
    return route["origin"]["icao"], route["destination"]["icao"]


def stamp(day, clock):
    return int(schedule_calendar.resolve_clock(day, clock, "UTC"))


def roster(departures, rotation_pairs, begin, end, seed, *, export_trial=None):
    """Bind occurrences to repeatable tails before any cargo exists."""
    planned = {}
    first = datetime.fromtimestamp(begin, UTC).date()
    last = datetime.fromtimestamp(end-1, UTC).date()
    for index, (forward, back, code, weekdays, clock, turn) in enumerate(rotation_pairs):
        for day in schedule_calendar.dates(first-timedelta(days=1), last):
            if str(day.weekday()) not in weekdays:
                continue
            out = stamp(day, clock)
            tail = f"CAL{index:02d}{day.toordinal()%2}"
            rotation = f"{tail}/{day}"
            for number, (route, when) in enumerate(((forward, out), (back, out+turn*60))):
                trunk = export_trial and route in export_trial.trunks
                operator = "otto" if trunk or (day.toordinal()+index+number+seed) % 5 == 0 else "human"
                if begin <= when < end:
                    planned[when, route, code, None] = (tail, rotation, operator, "commercial")
    for day in schedule_calendar.dates(first-timedelta(days=1), last):
        if day.weekday() != 2:
            continue
        for index, (route, code, weekdays, clock) in enumerate(EXTRA):
            date = day + timedelta(days=weekdays[0]-2)
            when = stamp(date, clock)
            if begin <= when < end:
                planned[when, route, code, None] = (
                    "CALTECH", f"CALTECH/{day}", "otto",
                    ("technical_start", "technical_continue", "commercial", "positioning")[index])
    output = defaultdict(list)
    for when, specs in sorted(departures.items()):
        if not begin <= when < end:
            continue
        for route, code, customer in specs:
            if route in TECH and code == "B77F" and (when, route, code, customer) not in planned:
                continue
            default_tail = ("CALDHL" + str(int(when//DAY)%2) if customer else "CALTHIN")
            default_rotation = f"{default_tail}/{datetime.fromtimestamp(when,UTC).date()}"
            tail, rotation, operator, activity = planned.get(
                (when, route, code, customer), (default_tail, default_rotation, "human", "commercial"))
            output[when].append(Departure(when, route, code, customer, tail, rotation, operator, activity))
    return output


def plan_limits(app, route, code):
    return app.stock_payload_limit(route, code), app.plan_estimate(route, code)["fuel"]


def options(con, app, route, code, room, now, routes, *, final=None, next_room=None, onward_exports=False):
    dep, arr = market(route)
    mission = cargo_orders.empty_offer(route)
    if route.get("customer_ref"):
        mission["soc_basic"] = {"customer_ref": route["customer_ref"]}
    eligible = cargo_network.transfer_options(con, dep, arr, routes, now=now,
                                              release_fields=True, mission=mission)
    if final:
        eligible = [item for item in eligible if item["destination"] == final or (onward_exports
            and item["data"].get("organic_export_path")
            and cargo_network.eligible_sector(routes, dep, final, item["destination"], item["data"])[0])]
    selected = app.automatic_cargo(con, mission, code, room=min(room, next_room) if final else room,
                                   now=now, eligible=eligible)
    return selected, sum(item["gross_weight_lbs"] for item in eligible)


def observe_admission(original, counters, is_measured, observe=None):
    def make_order(con, route, *args, admission=None, **kwargs):
        if admission is None or not is_measured():
            return original(con, route, *args, admission=admission, **kwargs)

        def observed(shipment, units, onward):
            accepted = admission(shipment, units, onward)
            if not shipment.get("non_commercial"):
                counters["candidate_awbs"] += 1
                counters["candidate_lbs"] += shipment["weight_lbs"]
                if accepted:
                    counters["accepted_commercial_awbs"] += 1
                    counters["accepted_commercial_lbs"] += shipment["weight_lbs"]
                if observe is not None:
                    observe(route, shipment, accepted)
            return accepted

        return original(con, route, *args, admission=observed, **kwargs)
    return make_order


def release(con, app, departure, route, frame, room, fuel, selected, settings, *,
            technical=None, previous=None, export_trial=None):
    code, now = departure.code, departure.time
    ferry = departure.activity == "positioning"
    dep, arr = market(route)
    mission = dict(route, category="Ferry", payload_lbs=0) if ferry else cargo_orders.empty_offer(route)
    if technical and not getattr(export_trial, "diagnostic_original", False):
        # The replay models a through release with existing Otto positioning
        # custody, independent of the source lane's Basic scheduling offer.
        mission.pop("soc_basic", None)
    if route.get("customer_ref"):
        mission["soc_basic"] = {"customer_ref": route["customer_ref"]}
    booking = dict(mission=mission, aircraft=code, airframe=frame["reg"], asset_id=frame["asset_id"],
                   flight_number=route["id"], requested_at=now,
                   manifest_seed=f"sustainability-{departure.tail}-{now}", cargo_accounting_version=cargo_revenue.VERSION)
    booking["dispatch"] = app.build_dispatch_with_transfers(booking, selected, room_lbs=room, captain=calibration.PILOT)
    booking.update(economics.booking_freight_terms(mission, code, app.FLEET, settings, route["distance_nm"]))
    if export_trial:
        export_trial.operating_terms(app, booking, frame)
    if technical:
        final, remains = technical
        itinerary_origin = previous["positioning"]["origin"] if previous else dep
        booking["otto_cargo_routing"] = {item["id"]: dict(
            classification="onward" if remains or item["destination"] != final else "direct", unload_station=final,
            itinerary_origin=itinerary_origin, technical_stop=remains) for item in selected}
    cargo_network.prepare_rotation_routing(booking)
    app.prepare_cargo_commercial(con, booking)
    if previous:
        intervals = cargo_revenue.project(previous["booking"]["cargo_commercial"])["items"]
        for line in booking["cargo_commercial"]["lines"]:
            line.setdefault("coverage", []).extend((item["start"], item["end"]) for item in intervals
                                                    if item["shipment_id"] == line["id"])
    minutes = route["target_block_min"]
    report = dict(dep=dep, arr=arr, status="Delivered", payload_lbs=booking["dispatch"]["totals"]["weight_lbs"],
                  block_min=minutes, fuel_used_lbs=round(fuel["trip"]+fuel["taxi"]), flight_min=max(1, minutes-25))
    report["economics"] = economics.flight_economics(report, booking, app.FLEET, settings, route["distance_nm"])
    detail = dict(booking=booking, report=report, estimates=report["economics"], fuel=fuel,
                  capacity=app.FLEET[code]["usable_fuel_lbs"], inventory=False,
                  loading_mode="positioning" if ferry else "commercial",
                  room_lbs=room, distance_nm=route["distance_nm"], ofp=None, zone_ack=None,
                  schedule=dict(network=otto_positioning.MODE if technical else "legacy",
                                id=(otto_positioning.PREFIX+departure.rotation if technical
                                    else f"CAL:{departure.tail}:{departure.time}"),
                                out=now, **{"in": now+minutes*60}))
    if technical:
        detail["positioning"] = dict(
            id=departure.rotation,origin=itinerary_origin,destination=final,
            loading_mode="commercial",sequence=2 if previous else 1)
    return detail


def finish(con, app, operation):
    departure, owner, detail, offered = operation
    booking, report = detail["booking"], detail["report"]
    when = int(detail["schedule"]["in"])
    if departure.operator == "otto":
        result = con.execute("SELECT status,settlement FROM otto_flights WHERE id=?", (owner,)).fetchone()
        if result["status"] == "Enroute":
            calibration.step_otto(con, owner, when, "Enroute")
        if result["status"] in ("Enroute", "Settling"):
            calibration.step_otto(con, owner, when, "Settling")
            result = con.execute("SELECT status,settlement FROM otto_flights WHERE id=?", (owner,)).fetchone()
        if result["status"] != "Completed":
            raise ValueError(f"Otto did not settle {owner}")
        identity, settled = None, json.loads(result["settlement"])
    else:
        flight = (when, owner, booking, report, detail["room_lbs"], offered, False, departure.time)
        identity, settled = calibration.land(con, app, flight)
        frame = con.execute("SELECT * FROM airframes WHERE reg=?", (departure.tail,)).fetchone()
        va.apply_airframe_movement(con, frame, report["arr"], report["flight_min"],
                                   booking["flight_number"], when, pilot_id="CAL", pirep_id=identity)
    if (binding := booking["mission"].get("soc_rotation")):
        schedule_rotations.settle(con, binding["id"], binding["index"], identity, "completed", when,
                                  payload=round(report["payload_lbs"]),
                                  automated_operation=owner if departure.operator == "otto" else None)
    return identity, flight_result(departure, detail, settled, offered, identity)


def buildup_metrics(dispatch):
    positions = dispatch["positions"]
    occupied = [position for position in positions if position.get("gross_limit_lbs")]
    return dict(positions=len(positions), available_positions=len(dispatch["deck"]["main"] + dispatch["deck"]["lower"]),
                awb_allocations=sum(len(p.get("allocations", [p])) for p in positions),
                loaded_lbs=dispatch["weights"]["payload_lbs"],
                tare_lbs=dispatch["totals"].get("uld_tare_lbs", 0),
                position_weight_pct=([100 * p["loaded_weight_lbs"] / p["gross_limit_lbs"] for p in occupied]),
                position_cube_pct=([100 * p["volume_m3"] / p["volume_limit_m3"] for p in occupied if p["volume_limit_m3"]]))


def flight_result(departure, detail, settled, offered, identity):
    booking, report = detail["booking"], detail["report"]
    plan = (booking.get("cargo_commercial") or {}).get("lines") or []
    by_id = {line["id"]: line for line in plan}
    result = settled.get("cargo_revenue") or {}
    effects = result.get("items", [])
    actual = {row["shipment_id"]: row for row in result.get("shipments", [])}
    covered_kg = defaultdict(float)
    for effect in effects:
        covered_kg[effect["shipment_id"]] += effect["chargeable_kg"]
    carried = []
    for shipment in booking["dispatch"]["shipments"]:
        sid = shipment["shipment_id"]
        retained = actual.get(sid) or {}
        line = by_id.get(sid) or {}
        terms = line.get("terms") or {}
        declared_quote = (shipment.get("awb_doc") or {}).get("total")
        reason = retained.get("reason", "unresolved")
        key = shipment.get("commodity_id") or commodity_catalog.classify(shipment["contents"])
        profile = commodity_catalog.PROFILES.get(key) or {}
        carried.append(dict(awb=shipment["awb"], origin=terms.get("origin") or (shipment.get("origin") or {}).get("icao"),
                            destination=terms.get("destination") or (shipment.get("destination") or {}).get("icao"),
                            commodity=key or "unclassified", group=profile.get("group", "unclassified"),
                            service=shipment.get("service"), kind="interline" if shipment.get("interline") else
                            "equipment" if shipment.get("non_commercial") else "native",
                            gross_lbs=shipment["weight_lbs"], pieces=shipment["pieces"],
                            cube_m3=(shipment.get("awb_doc") or {}).get("vol_m3"),
                            recognized_cents=None if reason in UNRESOLVED else retained.get("amount_cents", 0),
                            chargeable_kg=cargo_revenue.chargeable_kg(shipment, booking["mission"]),
                            recognized_interval_kg=covered_kg[sid], entitlement=reason, document_quote_usd=declared_quote))
    unresolved=result.get("unresolved_awbs",sum(line["entitlement"] in UNRESOLVED for line in carried))
    settled_cost = settled["total_cost"]
    payload = report["payload_lbs"]
    block = report["block_min"]
    expense_view = getattr(economics, "expense_view", None)
    allocated = expense_view(settled, block, incomplete=bool(unresolved)) if expense_view else None
    return dict(**asdict(departure), arrived_at=detail["schedule"]["in"], origin=report["dep"], destination=report["arr"],
                allocated_economics=allocated,
                pirep_id=identity, payload_lbs=payload, available_lbs=offered, room_lbs=detail["room_lbs"],
                distance_nm=detail["distance_nm"], cost=settled_cost, block_min=block, costs=settled["costs"],
                revenue=settled["revenue"], contribution=settled["profit"],
                known_awb_cents=result.get("revenue_cents", 0), shipments=carried, unresolved_awbs=unresolved,
                deferred_awbs=result.get("deferred_awbs",0),
                volume_room=volume.effective_capacity_m3(va.C["FLEET"][departure.code]),
                cube=sum(row["cube_m3"] or 0 for row in carried), complete=unresolved==0,
                buildup=buildup_metrics(booking["dispatch"]))


def patch_replay(app, routes, rng, stack):
    """Memoize immutable reference computations. Apply floors only in this process."""
    network = cargo_supply.network
    score = cargo_supply.score
    scheduled = app.scheduled_connectivity
    static_connectivity = {}

    graphs = {}
    source_snapshot = list(routes)

    def fixed_network(source, *, recurring=frozenset(), **options):
        nonlocal source_snapshot
        if len(source) != len(source_snapshot) or any(a is not b for a, b in zip(source, source_snapshot)):
            source_snapshot = list(source)
            graphs.clear()
        key = recurring, tuple(options.items())
        if key not in graphs:
            graphs[key] = network(source, recurring=recurring, **options)
        return graphs[key]

    scores = {}
    def fixed_score(model, shipment_market):
        if len(scores) >= 32768:
            scores.clear()
        key = model.day, shipment_market.first["id"], shipment_market.path, shipment_market.customer_ref, shipment_market.profile["id"]
        if key not in scores:
            scores[key] = score(model, shipment_market)
        return scores[key]

    def fixed_connectivity(con, *args, **kwargs):
        if args or kwargs:
            return scheduled(con, *args, **kwargs)
        if "routes" not in static_connectivity:
            static_connectivity["routes"] = scheduled(con)
        return static_connectivity["routes"]

    stack.enter_context(patch.object(cargo_supply, "network", fixed_network))
    stack.enter_context(patch.object(cargo_supply, "score", fixed_score))
    stack.enter_context(patch.object(app, "scheduled_connectivity", fixed_connectivity))
    stack.enter_context(patch.object(dispatch, "keyword_hit", lru_cache(maxsize=65536)(dispatch.keyword_hit)))
    # This replay stores one fixed Bridge network and never refreshes it.
    bridge.load_partners()
    stack.enter_context(patch.object(bridge, "load_partners", lambda con=None: None))
    stack.enter_context(patch.object(cargo_orders, "uuid", seeded_uuid(f"{rng}|orders")))
    stack.enter_context(patch.object(bridge, "uuid", seeded_uuid(f"{rng}|partners")))
    stack.enter_context(patch.object(otto, "uuid4", seeded_uuid(f"{rng}|otto").uuid4))


def receipt(con, now, day):
    """Synthetic intake through the existing Bridge path, with a fixed agreement."""
    if day % 7 == 0:
        for index, dest in enumerate(("KCLT", "KLAX")):
            item = dict(id=f"SIM-IN-{day}-{index}", gateway="KCVG", dest=dest, from_va="SIM",
                        description="Consolidated partner freight", lb=2500, pcs=18,
                        deadline=now+48*3600)
            if index:
                with patch.object(bridge.interline_commercial, "terms", return_value=None):
                    bridge._record_intake(con, item, now)
            else:
                bridge._record_intake(con, item, now)


def availability_floor(con, app, by_route, departures, config, amount):
    """Restrict synthetic evidence to rostered, feasible reusable Basic sectors."""
    seen = {(item.route, item.code) for rows in departures.values() for item in rows
            if item.route in REUSABLE}
    result = {}
    confidence = config["fields"]["published_pct"]/100
    for key, code in sorted(seen):
        route = by_route[key, None]
        if amount and confidence and app.stock_payload_limit(route, code) > 0:
            result[(*market(route), None)] = amount / (7*confidence)
    return result


def warehouse_day(con, config, start, end, supported_origins):
    physical = warehouses.physical_inventory(con)
    dwell = con.execute("""SELECT a.event_time-s.created_at seconds
        FROM cargo_movements a JOIN cargo_shipments s ON s.id=a.shipment_id
        WHERE a.event_type='FLIGHT_ARRIVAL' AND a.status LIKE 'DELIVERED%' AND a.event_time>=? AND a.event_time<?
        AND a.event_time>=s.created_at""", (start, end)).fetchall()
    withdrawals = con.execute("""SELECT COUNT(*) AS expired,
        COUNT(CASE WHEN json_extract(m.details,'$.disposition')='intermediate' THEN 1 END) AS expired_onward
        FROM cargo_movements m
        JOIN cargo_shipments s ON s.id=m.shipment_id
        WHERE m.event_type='ORDER_WITHDRAWN' AND m.event_time>=? AND m.event_time<?
        AND COALESCE(json_extract(s.data,'$.non_commercial'),0)=0""", (start, end)).fetchone()
    available_stations = {row[0] for row in con.execute("""SELECT DISTINCT current_station FROM cargo_shipments
        WHERE status IN ('AT_STATION','HELD_AT_STATION') AND reserved_booking_key IS NULL
        AND (claimed_by IS NULL OR COALESCE(claimed_until,0)<?)
        AND COALESCE(json_extract(data,'$.non_commercial'),0)=0""", (end-cargo_orders.TICK_S,))}
    traffic = con.execute("""SELECT
        SUM(CASE WHEN s.created_at>=:start AND s.created_at<:end THEN s.gross_weight_lbs END) admitted_lbs,
        SUM(CASE WHEN s.created_at>=:start AND s.created_at<:end THEN s.pieces END) admitted_pieces,
        SUM(CASE WHEN s.created_at>=:start AND s.created_at<:end THEN s.chargeable_weight_kg END) admitted_kg,
        SUM(CASE WHEN s.created_at>=:start AND s.created_at<:end THEN json_extract(s.data,'$.awb_doc.vol_m3') END) admitted_cube,
        SUM(CASE WHEN s.status IN ('HELD_AT_STATION','AT_STATION') AND s.current_station<>s.origin THEN 1 END) waiting_onward
        FROM cargo_shipments s
        WHERE COALESCE(json_extract(s.data,'$.non_commercial'),0)=0""", dict(start=start,end=end)).fetchone()
    delivered_lbs = con.execute("""SELECT SUM(s.gross_weight_lbs) FROM cargo_movements m
        JOIN cargo_shipments s ON m.shipment_id=s.id WHERE m.event_type='FLIGHT_ARRIVAL'
        AND m.status LIKE 'DELIVERED%' AND m.event_time>=? AND m.event_time<?
        AND COALESCE(json_extract(s.data,'$.non_commercial'),0)=0""", (start,end)).fetchone()[0]
    ordered = sorted(r["seconds"] / 3600 for r in dwell)
    return dict(start=int(start), delivered=len(ordered), expired=withdrawals["expired"],
                expired_onward=withdrawals["expired_onward"], eligible_stock_origins=len(supported_origins),
                origins_with_unreserved_commercial_stock=len(available_stations & supported_origins),
                delivered_lbs=delivered_lbs or 0, **{key:traffic[key] or 0 for key in traffic.keys()},
                median_delivery_hours=ordered[len(ordered)//2] if ordered else None,
                waiting_lbs=sum(lbs for _, lbs in physical.values()), waiting_awbs=sum(n for n, _ in physical.values()),
                stations={code: dict(awbs=n,lbs=lbs,occupancy=lbs/warehouses.capacity(code,config))
                          for code,(n,lbs) in sorted(physical.items())})


def rollup(flights):
    revenue = sum(r["revenue"] for r in flights)
    expense = sum(r["cost"] for r in flights)
    equipment_tonne_km = sum(s["gross_lbs"] / volume.LB_PER_KG / 1000 * r["distance_nm"] * 1.852
                             for r in flights for s in r["shipments"] if s["kind"]=="equipment")
    tonnes_km = sum(r["payload_lbs"] / volume.LB_PER_KG / 1000 * r["distance_nm"] * 1.852 for r in flights)
    physical = sum(r["payload_lbs"] for r in flights)
    handled = sum(r["costs"].get("handling", 0) for r in flights)
    capacity = sum(r["room_lbs"] for r in flights)
    moved_cube = sum(r["cube"] for r in flights if r["volume_room"])
    cube_capacity = sum(r["volume_room"] or 0 for r in flights)
    shipments = [line for r in flights for line in r["shipments"]]
    complete = [r for r in flights if r["complete"]]
    commercial = [r for r in flights if r["activity"] != "positioning"]
    commercial_complete = [r for r in commercial if r["complete"]]
    known_interval = sum(s["recognized_interval_kg"] for s in shipments if s["kind"]!="equipment")
    freight_tonne_km = max(0,tonnes_km-equipment_tonne_km)
    awb_revenue = sum(r["known_awb_cents"] for r in flights)/100
    builds = [r["buildup"] for r in flights if "buildup" in r]
    positions = sum(b["positions"] for b in builds)
    available = sum(b["available_positions"] for b in builds)
    mean = lambda values: sum(values) / len(values) if values else None
    packing = dict(occupied_positions=positions, available_positions=available,
                   occupancy_pct=100 * positions / available if available else None,
                   awbs_per_uld=sum(b["awb_allocations"] for b in builds) / positions if positions else None,
                   loaded_lbs=sum(b["loaded_lbs"] for b in builds), tare_lbs=sum(b["tare_lbs"] for b in builds),
                   weight_pct=mean([pct for b in builds for pct in b["position_weight_pct"]]),
                   cube_pct=mean([pct for b in builds for pct in b["position_cube_pct"]]))
    return dict(packing=packing,flights=len(flights), complete_flights=len(complete), profitable_complete=sum(r["contribution"]>0 for r in complete),
                commercial_flights=len(commercial), complete_commercial=len(commercial_complete),
                profitable_commercial_complete=sum(r["contribution"]>0 for r in commercial_complete),
                known_freight_usd=awb_revenue, recorded_revenue=revenue,
                total_cost=expense, known_contribution=revenue-expense, known_margin_pct=100*(revenue-expense)/revenue if revenue else None,
                chargeable_kg=sum(s["chargeable_kg"] for s in shipments), recognized_interval_kg=known_interval,
                usd_per_recognized_chargeable_kg=awb_revenue/known_interval if known_interval else None,
                freight_usd_per_tonne_km=awb_revenue/freight_tonne_km if freight_tonne_km>0 else None,
                physical_tonne_km=tonnes_km, commercial_tonne_km=freight_tonne_km,
                payload_lbs=physical, allowance_lbs=capacity, utilization_pct=100*physical/capacity if capacity else None,
                loaded_cube=moved_cube, volume_room=cube_capacity,
                volume_utilization_pct=100*moved_cube/cube_capacity if cube_capacity else None,
                break_even_revenue=expense, estimated_break_even_lbs=(
                    (expense-handled)*physical/(revenue-handled)/len(flights)
                    if len(complete)==len(flights) and physical and revenue>handled else None),
                unresolved_awb_legs=sum(r.get("unresolved_awbs",sum(s["entitlement"] in UNRESOLVED
                                      for s in r["shipments"])) for r in flights),
                deferred_awb_legs=sum(r.get("deferred_awbs",0) for r in flights),
                zero_cargo_flights=sum(not r["payload_lbs"] for r in flights),
                light_flights=sum(r["payload_lbs"] < .2*r["room_lbs"] for r in flights),
                empty_positioning_cost=sum(r["cost"] for r in flights if r["activity"]=="positioning"),
                human_pay=sum((r.get("pay") or {}).get("total", 0) for r in flights),
                human_profit_share=sum((r.get("pay") or {}).get("profit_share", 0) for r in flights))


def expense_case(flights, factors):
    total_cost, revenue, profitable, human_share, human_pay, otto_profit = 0, 0, 0, 0, 0, 0
    for row in flights:
        cost=sum(value*factors.get(key,1)*factors.get("all",1) for key,value in row["costs"].items())
        profit=row["revenue"]-cost
        total_cost += cost
        revenue += row["revenue"]
        profitable += row["complete"] and profit>0
        if row["operator"]=="otto":
            otto_profit += profit
        elif row.get("pay"):
            share=va.flight_pay(row["block_min"],"Captain",profit)["profit_share"]
            human_share += share
            human_pay += row["pay"]["total"]-row["pay"]["profit_share"]+share
    contribution=revenue-total_cost
    return dict(cost=total_cost,known_contribution=contribution,known_margin_pct=100*contribution/revenue if revenue else None,
                profitable_complete=profitable,modeled_human_profit_share=human_share,modeled_human_pay=human_pay,
                otto_known_contribution=otto_profit,known_after_treasury_share=contribution-human_share)


def analysis(con, flights, inputs, begin, end, daily, missed, roster_manifest, expected_rotation):
    for row in flights:
        row["region"] = ">".join(cargo_demand.market_region(row[key]) or "unknown"
                                  for key in ("origin", "destination"))
        row["sector"] = f"{row['origin']}>{row['destination']}"
        row["hub_origin"] = row["origin"] in cargo_orders.HUBS
    sector_counts = Counter(row["sector"] for row in flights if row["activity"] != "positioning")
    for row in flights:
        row["service_density"] = "established" if sector_counts[row["sector"]] >= (end-begin)/DAY*2/7 else "thin"
    groups = {}
    for field in ("origin", "destination", "sector", "region", "operator", "tail", "code", "service_density", "hub_origin"):
        table = defaultdict(list)
        for row in flights:
            table[str(row[field])].append(row)
        groups[field] = {key: rollup(rows) for key, rows in sorted(table.items())}
    rotations = defaultdict(list)
    cargo = {field: defaultdict(list) for field in ("group", "commodity", "service", "kind", "commercial_lane")}
    for row in flights:
        rotations[row["rotation"]].append(row)
        manifest_lbs=sum(item["gross_lbs"] for item in row["shipments"])
        for item in row["shipments"]:
            allocation=row["cost"]*item["gross_lbs"]/manifest_lbs if manifest_lbs else 0
            for field, table in cargo.items():
                label = f"{item['origin']}>{item['destination']}" if field=="commercial_lane" else item[field]
                table[label].append(dict(item,allocated_flight_cost=allocation))
    cargo_groups = {field: {key: dict(awb_legs=len(lines), awbs=len({r["awb"] for r in lines}),
                     unresolved=sum(r["recognized_cents"] is None for r in lines),
                     gross_lbs=sum(r["gross_lbs"] for r in lines),
                     allocated_flight_cost=sum(r["allocated_flight_cost"] for r in lines),
                     kg=sum(r["recognized_interval_kg"] for r in lines),
                     known_revenue_usd=sum(r["recognized_cents"] or 0 for r in lines)/100)
                   for key, lines in sorted(table.items())} for field,table in cargo.items()}
    rotation_rows = []
    for key, rows in sorted(rotations.items()):
        ordered = sorted(rows, key=lambda r:r["time"])
        full = (len(rows)==expected_rotation[key] and ordered[0]["origin"]==ordered[-1]["destination"]
                and all(a["destination"]==b["origin"] for a,b in zip(ordered,ordered[1:])))
        rotation_rows.append(dict(id=key, sectors=[r["sector"] for r in ordered], completed=full,
                                  start_at=ordered[0]["time"], **rollup(rows)))
    sensitivities = {name:expense_case(flights,factors) for name,factors in inputs["expense_sensitivity"].items()}
    excerpt = con.execute("""SELECT COUNT(*) n FROM cargo_movements WHERE event_time>=? AND event_time<?
        AND event_type='FLIGHT_ARRIVAL' AND json_valid(details) AND json_extract(details,'$.otto_routing.technical_stop')=1""",
                          (begin,end)).fetchone()["n"]
    # Whole-window recognized AWB effects reconcile to the exact operation identities.
    recognized = 0
    for row in flights:
        operation = f"PIREP:{row['pirep_id']}" if row["pirep_id"] else f"OTTO:{row['tail']}-{row['time']}"
        if row["operator"] == "otto" and row["activity"] == "technical_continue":
            operation = row["database_operation"]
        recognized += con.execute("""SELECT COALESCE(SUM(amount_cents),0) FROM cargo_commercial_effects
                                      WHERE operation=? AND voided_at IS NULL""", (operation,)).fetchone()[0]
    totals = rollup(flights)
    assert recognized == round(totals["known_freight_usd"]*100)
    assert not con.execute("""SELECT 1 FROM cargo_commercial_terms t WHERE t.maximum_cents <
        (SELECT SUM(e.amount_cents) FROM cargo_commercial_effects e WHERE e.shipment_id=t.shipment_id
        AND e.voided_at IS NULL) LIMIT 1""").fetchone()
    unsettled = con.execute("""SELECT COUNT(*) n,COALESCE(SUM(t.maximum_cents-COALESCE((
        SELECT SUM(e.amount_cents) FROM cargo_commercial_effects e WHERE e.shipment_id=t.shipment_id
        AND e.voided_at IS NULL),0)),0) cents FROM cargo_commercial_terms t JOIN cargo_shipments s ON s.id=t.shipment_id
        WHERE s.created_at>=? AND s.created_at<? AND s.status IN ('AT_STATION','HELD_AT_STATION','BOOKED')""",
        (begin,end)).fetchone()
    document_quotes = con.execute("""SELECT COUNT(json_extract(s.data,'$.awb_doc.total')) n,
        SUM(json_extract(s.data,'$.awb_doc.total')) usd FROM cargo_shipments s
        LEFT JOIN cargo_commercial_terms t ON t.shipment_id=s.id
        WHERE s.created_at>=? AND s.created_at<? AND s.status IN ('AT_STATION','HELD_AT_STATION','BOOKED')
        AND t.shipment_id IS NULL AND COALESCE(json_extract(s.data,'$.non_commercial'),0)=0""",
        (begin,end)).fetchone()
    stock = dict(delivered=sum(d["delivered"] for d in daily),expired=sum(d["expired"] for d in daily),
                 pending_frozen_awbs=unsettled["n"],pending_frozen_usd=unsettled["cents"]/100,
                 pending_document_estimates_awbs=document_quotes["n"],pending_document_estimates_usd=document_quotes["usd"],
                 verified_technical_awb_legs=excerpt, daily=daily,
                 peak_shed=max((s["occupancy"] for d in daily for s in d["stations"].values()), default=0),
                 average_daily_waiting_awbs=sum(d["waiting_awbs"] for d in daily)/len(daily))
    stock["daily_turnover_pct"] = 100 * stock["delivered"] / max(1,sum(d["waiting_awbs"] for d in daily))
    return dict(totals=totals, groups=groups, cargo_groups=cargo_groups, rotations=rotation_rows,
                rotation_summary=dict(closed=sum(r["completed"] for r in rotation_rows),
                    complete_finance=sum(r["completed"] and r["complete_flights"]==r["flights"] for r in rotation_rows),
                    profitable_closed=sum(r["completed"] and r["complete_flights"]==r["flights"]
                                          and r["known_contribution"]>0 for r in rotation_rows)),
                expense_sensitivity=sensitivities, flights=flights, stock=stock,
                missed_departures=missed, timetable=roster_manifest)


def road_model(con, begin, end, *, distance_between=cargo_network.station_distance):
    """Sensitivity cost for consolidated road freight, separate from the cash ledger."""
    groups = {}
    for row in con.execute("""SELECT m.event_time,m.to_station unload,s.destination,m.pirep_id,
        COALESCE(m.pirep_id,json_extract(m.details,'$.otto_id'),m.flight_number) operation,
        COUNT(*) awbs,SUM(s.gross_weight_lbs) pounds,
        SUM(json_extract(m.details,'$.modeled_road_delivery_at') IS NOT NULL) dc06_awbs
        FROM cargo_movements m JOIN cargo_shipments s ON s.id=m.shipment_id
        WHERE m.event_type='FLIGHT_ARRIVAL' AND m.event_time>=? AND m.event_time<?
              AND json_extract(m.details,'$.trucked_from') IS NOT NULL
        GROUP BY m.event_time,m.to_station,s.destination,operation""", (begin, end)):
        distance = distance_between(row["unload"], row["destination"])
        if distance is None:
            continue
        key = row["unload"], row["destination"]
        result = groups.setdefault(key, dict(unload=key[0], destination=key[1], awbs=0, dc06_awbs=0, estimated_cost_usd=0))
        road_miles = distance * 1.15078 * 1.25
        trucks = max(1, math.ceil(row["pounds"] / 40_000))
        result["awbs"] += row["awbs"]
        result["dc06_awbs"] += row["dc06_awbs"]
        result["estimated_cost_usd"] += road_miles * 2.26 * trucks
    return dict(lanes=list(groups.values()), modeled_cost_usd=round(sum(row["estimated_cost_usd"] for row in groups.values()), 2))


def simulate(app, inputs, demand, control, seed, warmup, measure, floor, *,
             experiment=None, parameter=1, environment="recurring", roster_scope="broad", export_trial=None,
             soc_rotations=False, autonomy=None, departure_target=None, research_only=False, road_radius=None,
             validation=None):
    from contextlib import ExitStack
    if research_only or road_radius:
        raise ValueError("Run the historical calibration or inferred road experiments from the ablation checkout.")
    mix, tariff = CONTROLS[control]
    full_catalogue = roster_scope in ("catalogue", "catalogue-basic")
    start = int(datetime.fromisoformat(inputs["measured_start_utc"]).replace(tzinfo=UTC).timestamp())
    begin, end = start-warmup*DAY, start+measure*DAY
    settings = dict(app.DEFAULT_SETTINGS, unified_persistent_cargo=True, volumetric_loading=True,
                    departure_backed_cargo=bool(departure_target),
                    fuel_price_gal=inputs["fuel_usd_per_gallon"],
                    **{commodity_catalog.SETTING:mix,cargo_tariffs.SETTING:tariff,
                       cargo_supply.AVAILABILITY_SETTING:full_catalogue or autonomy is not None})
    config, _ = cargo_management.inherited(settings, cargo_orders.policy(settings))
    overrides = export_trial.overrides(inputs["overrides"]) if export_trial else inputs["overrides"]
    edits = {"fields":inputs["demand"][demand],"overrides":overrides}
    if experiment and environment=="mixed":
        edits = {"fields":edits["fields"] | {"admission_pct":72},
                 "overrides":edits["overrides"] | {"SCEL":{"capacity_lbs":55_000},
                   "NZAA":{"capacity_lbs":55_000},"EBLG":{"capacity_lbs":65_000}}}
    if departure_target:
        edits["fields"] = edits["fields"] | {cargo_management.DEPARTURE_TARGET: departure_target}
    config = cargo_management.proposed(config,edits,app.AIRPORTS)
    now = begin
    active_rotations = (*calibration.ROTATIONS, ("PAC1387","PAC6015","B77F","03","06:30",960))
    if roster_scope == "representative":
        selected = {"PAC1001","PAC1022","PAC1017","PAC1014","PAC1469","PAC7001","PAC1058",
                    "PAC3019","PAC2016","PAC5001","PAC6005","PAC1387"}
        active_rotations = tuple(row for row in active_rotations if row[0] in selected)
    if demand == "sparse":
        active_rotations = tuple((a,b,c,days[:2 if i%3==0 else 1],time,turn)
                                 for i,(a,b,c,days,time,turn) in enumerate(active_rotations))
    extra_basic = DORMANT if experiment else ()
    if export_trial:
        extra_basic = (*extra_basic, *cargo_export_study.CONNECTIONS)
    with closing(app.db()) as con, ExitStack() as stack:
        stack.enter_context(patch.object(app.time,"time",lambda: now))
        stack.enter_context(patch.object(app,"settings",return_value=settings))
        stack.enter_context(patch.dict(cargo_network._ctx,partner=None,handoff=None))
        settings = app.economic_rules(settings)
        if export_trial:
            active_rotations = export_trial.rotations(app, con, active_rotations, begin)
        timetable_options = {"flexible_services": validation.flexible_services(active_rotations)} if validation else {}
        with con:
            published = calibration.stage_timetable(con,app,datetime.fromtimestamp(begin,UTC),
                         datetime.fromtimestamp(end+14*DAY,UTC),random.Random(seed),rotations=active_rotations,
                         extra=(*EXTRA, *soc_rotation_replay.EXTRA) if soc_rotations else EXTRA,
                         extra_basic=extra_basic,
                         sampled_basic=None if full_catalogue else 12 if roster_scope=="representative" else 80,
                         basic_only=roster_scope=="catalogue-basic", **timetable_options)
            con.execute("INSERT INTO pilots (id,name,status) VALUES ('CAL','Calibration Captain','Active')")
            if autonomy:
                autonomy.publish(con, begin, end)
        schedule = roster(published,active_rotations,begin,end,seed,export_trial=export_trial)
        bindings, publications = {}, []
        if soc_rotations:
            soc_rotation_replay.with_shared_sector(schedule)
        if validation:
            schedule = validation.intentions(schedule, app.ROUTES)
        if soc_rotations:
            with con:
                bindings, publications = soc_rotation_replay.publish(con, app, schedule, begin)
        if export_trial:
            schedule = export_trial.operational(schedule, start, seed)
            if export_trial.stress == "lower-yield":
                stack.enter_context(patch.object(cargo_tariffs, "quote", export_trial.quote(cargo_tariffs.quote)))
        routes = app.commercial_connectivity(con,begin)
        physical = schedule_basic.connectivity(con, app.schedules.today(begin).isoformat(),
            app.ROUTES, app.schedule_fleet(), app.AIRPORTS, app.gc_distance_nm) if soc_rotations or autonomy else ()
        by_route = {(row["id"],row.get("customer_ref")):row for row in (*physical, *routes)}
        if full_catalogue:
            for row in routes:
                key = row["id"], row.get("customer_ref")
                if row.get("soc_basic") and len(row["aircraft"]) > len(by_route[key]["aircraft"]):
                    by_route[key] = row
        if experiment:
            schedule=study_roster(schedule,start,seed,environment)
        fixed_routes = tuple(app.scheduled_connectivity(con))
        patch_replay(app,routes,seed,stack)
        supported_origins = set(cargo_supply.network(routes).edges)
        stack.enter_context(patch.dict(cargo_network._ctx,routes=lambda:fixed_routes))
        floor_map = availability_floor(con,app,by_route,schedule,config,floor)
        telemetry=Counter()
        if experiment:
            reusable={(*market(by_route[key,None]),None) for key in (*DORMANT,*REUSABLE) if (key,None) in by_route}
            stack.enter_context(patch.object(cargo_supply,"tender_choices",cargo_demand_study.alternative_choices(
                cargo_supply.tender_choices,experiment,parameter,reusable,telemetry)))
        @lru_cache(maxsize=None)
        def performance(key,customer,code):
            return plan_limits(app,by_route[key,customer],code)

        @lru_cache(maxsize=2048)
        def path_limit(encoded, code):
            return app.stock_payload_limit(json.loads(encoded), code)

        def payload_limit(route,code):
            if path := route.get("rotation_path"):
                return path_limit(json.dumps({"rotation_path": path, "rotation_paths": route.get("rotation_paths")}, sort_keys=True), code)
            if (route["id"],route.get("customer_ref")) not in by_route:
                return app.stock_payload_limit(route,code)
            return performance(route["id"],route.get("customer_ref"),code)[0]

        @lru_cache(maxsize=None)
        def fuel(key,customer,code):
            return performance(key,customer,code)[1]
        queue, flights, daily, missed = [], [], [], []
        probes=[]
        timings=[]
        planning_timings=[]
        accepted=Counter()
        stack.enter_context(patch.object(cargo_orders,"make_order",observe_admission(
            cargo_orders.make_order,accepted,lambda: now >= start, getattr(export_trial, "observe", None))))
        rotation_count = Counter(d.rotation for values in schedule.values() for d in values)
        binding_step = {(name, sector["route"], sector["dep"]): (plan, step)
                        for name, plan in bindings.items() for step, sector in enumerate(plan["sectors"])
                        if sector["dep"] is not None}
        for name, plan in bindings.items():
            legs = sorted((d for values in schedule.values() for d in values if d.rotation==name), key=lambda d: d.time)
            for step, d in enumerate(legs):
                binding_step[name, d.route, d.time] = (plan, step)
        tail_types = {}
        expected = defaultdict(list)
        for values in schedule.values():
            for item in values:
                route = by_route[item.route,item.customer]
                expected[item.tail].append(item)
                tail_types.setdefault(item.tail,(item.code,market(route)[0]))
        if autonomy:
            tail_types.update(autonomy.tails)

        def set_clock(at):
            nonlocal now
            now = at

        with con:
            con.executemany("INSERT INTO airframes(reg,type,location,status,updated) VALUES(?,?,?,'Available',?)",
                            [(tail,code,dep,begin) for tail,(code,dep) in sorted(tail_types.items())])
            if validation:
                validation.initialize(con, app, sorted(tail_types), begin, settings)
            if export_trial:
                export_trial.initialize_finance(con, app, tail_types, begin)
        for day in range(warmup+measure):
            lo = begin+day*DAY
            if soc_rotations:
                routes = app.commercial_connectivity(con, lo)
                fixed_routes = tuple(routes)
            for tick in range(DAY//cargo_orders.TICK_S):
                slot = lo+tick*cargo_orders.TICK_S
                if autonomy:
                    autonomy.advance(con, set_clock, slot)
                now = slot
                paid = []
                with con:
                    while queue and queue[0][0] <= now:
                        _, _, operation = heapq.heappop(queue)
                        departure, operation_id, detail, offered = operation
                        identity, result = finish(con,app,operation)
                        if identity:
                            paid.append((identity,result))
                        if departure.activity == "technical_continue":
                            result["database_operation"] = "OTTO:"+operation_id
                        if start <= result["arrived_at"] < end:
                            flights.append(result)
                    if validation:
                        validation.advance(con, app, now)
                    if tick==0:
                        receipt(con,now,day)
                        if export_trial:
                            export_trial.start_day(con, now)
                    ahead=({} if experiment and environment=="cold" else
                           cargo_supply.published_frequencies(con, now, config["fields"]["history_days"], routes=routes))
                    # Convert an effective frequency into its equivalent published
                    # signal and retain stronger real published and observed evidence.
                    for lane, synthetic in floor_map.items():
                        ahead[lane] = max(ahead.get(lane,0),synthetic)
                    started=time.perf_counter()
                    tick_result=cargo_orders.tick(con,routes,app.FLEET,calibration.PILOT,settings,now=now,
                                      payload_limit=payload_limit,published=ahead,config=config)
                    if now>=start:
                        timings.append(time.perf_counter()-started)
                        accepted["created"]+=tick_result["created"]
                        accepted["withdrawn"]+=tick_result["withdrawn"]
                        accepted["station_visits"]+=tick_result.get("stations_visited",0)
                    for item in schedule.get(now,()):
                        route = by_route[item.route,item.customer]
                        room,burn = performance(item.route,item.customer,item.code)
                        tail = con.execute("SELECT * FROM airframes WHERE reg=?", (item.tail,)).fetchone()
                        binding = binding_step.get((item.rotation, item.route, item.time))
                        if binding:
                            plan, step = binding
                            route = soc_rotation_replay.mission(route, plan, step)
                            if item.tail.startswith("CALTECH"):
                                item = Departure(**(asdict(item)|{"operator":"human"}))
                        if item.activity == "technical_continue" and not binding:
                            if getattr(export_trial, "diagnostic_original", False):
                                row = con.execute("""SELECT * FROM otto_flights WHERE source_id=? AND status='Committed'""",
                                                  (otto_positioning.PREFIX+item.rotation,)).fetchone()
                            else:
                                row = con.execute("""SELECT f.* FROM otto_flights f
                                    JOIN otto_audit a ON a.flight_id=f.id AND a.event='positioning_sector_committed'
                                    WHERE f.registration=? AND f.dep=? AND f.arr=? AND f.status='Committed'
                                    AND json_extract(f.detail,'$.positioning.id')=?""",
                                    (item.tail, *market(route), item.rotation)).fetchone()
                            if row:
                                if row["issue"] or row["out_at"] > now:
                                    missed.append(dict(**asdict(item), reason=row["issue"] or "Protected turnaround extends past the roster"))
                                    continue
                                owner, detail = row["id"], json.loads(row["detail"])
                                calibration.step_otto(con,owner,now,"Committed")
                                heapq.heappush(queue,(row["in_at"],owner,(item,owner,detail,0)))
                                continue
                            if tail["location"] != market(route)[0]:
                                missed.append(dict(**asdict(item), reason="Through rotation did not reach the stop"))
                                continue
                            item = Departure(**(asdict(item)|{"activity":"commercial"}))
                        if binding and step and not con.execute("""SELECT 1 FROM soc_rotation_execution
                             WHERE instance=? AND sector=? AND status='completed'""", (plan["id"], step-1)).fetchone():
                            missed.append(dict(**asdict(item), reason="SOC predecessor did not complete"))
                            continue
                        if validation and (reason := validation.hold(con, app, tail, route, now)):
                            missed.append(dict(**asdict(item), reason=reason, maintenance=True))
                            continue
                        if item.code not in route["aircraft"] or room <= 0 or not va.claim_airframe(
                                con,item.tail,item.code,market(route)[0],mission=route):
                            missed.append(dict(**asdict(item), reason="Unavailable tail or no payload allowance"))
                            continue
                        planning_started = time.perf_counter()
                        selected, offered, future = [],0,None
                        if binding and item.activity != "positioning" and not (
                                export_trial and export_trial.stress == "empty-return" and item.route in export_trial.returns):
                            if item.activity == "technical_start":
                                future = next(d for d in expected[item.tail] if d.rotation==item.rotation and
                                              d.activity=="technical_continue")
                                room = min(room, payload_limit(by_route[future.route,None], future.code))
                            selected, offered = soc_rotation_replay.cargo(con, app, route, item.code, room, now, fixed_routes)
                        elif not binding and item.activity=="technical_start":
                            future = next(d for d in expected[item.tail] if d.rotation==item.rotation and
                                          d.activity=="technical_continue")
                            next_route=by_route[future.route,None]
                            next_room=payload_limit(next_route,future.code)
                            selected,offered = options(con,app,route,item.code,room,now,fixed_routes,
                                                       final=market(next_route)[1],next_room=next_room,
                                                       onward_exports=bool(export_trial))
                        elif not binding and item.activity!="positioning" and not (
                                export_trial and export_trial.stress == "empty-return" and item.route in export_trial.returns):
                            selected,offered=options(con,app,route,item.code,room,now,fixed_routes)
                        if departure_target and item.activity not in ("positioning", "technical_continue"):
                            from cargo_departures import capture

                            mission = cargo_orders.empty_offer(route)
                            if future and not binding:
                                mission["soc_rotation"] = dict(unload=market(next_route)[1], technical_origin=False,
                                                               id=item.rotation, load_sector=0, stop="technical")
                                room = min(room, next_room)
                            departure = mission.get("soc")
                            if departure and departure.get("dep") is None:
                                mission["soc"] = dict(departure, dep=now)
                            # The isolated replay already holds the modeled aircraft.
                            # Candidate preparation uses the same short admission transaction as live planning.
                            con.commit()
                            added = capture(con, vars(app), mission, item.code, room, selected, now,
                                            arrival_at=now + route["target_block_min"] * 60, config=config)
                            selected.extend(added or ())
                            offered += sum(row["gross_weight_lbs"] for row in added or ())
                        if now >= start:
                            planning_timings.append(time.perf_counter() - planning_started)
                        first_technical=(market(next_route)[1],True) if not binding and future and selected else None
                        owner=f"{item.tail}-{now}"
                        try:
                            detail=release(con,app,item,route,tail,room,burn,selected,settings,technical=first_technical,
                                           export_trial=export_trial)
                        except dispatch.PackingError as error:
                            # A previous unrelated change can make a stored
                            # legacy through load incompatible with this type.
                            if not departure_target:
                                raise
                            raise ValueError(f"{item.route} {item.code} {item.activity} at {now}: {error}") from error
                        if first_technical:
                            following=release(con,app,future,next_route,tail,next_room,fuel(future.route,None,future.code),
                                              selected,settings,technical=(first_technical[0],False),previous=detail,
                                              export_trial=export_trial)
                            detail["remaining"]=[following]
                        if binding:
                            schedule_rotations.reserve(con, plan, step, tail["asset_id"], item.code, "CAL", owner, now, whole=True)
                            cargo_network.claim_rotation_cargo(con, detail["booking"], "CAL", owner_key=owner)
                        if item.operator=="otto":
                            otto.save_sector(con,detail,owner,owner,"CAL",now)
                            calibration.step_otto(con,owner,now,"Committed")
                        else:
                            cargo_network.register_booking(con,detail["booking"],None,owner_key=owner,now=now)
                        heapq.heappush(queue,(detail["schedule"]["in"],owner,(item,owner,detail,offered)))
                if autonomy:
                    autonomy.launch(con, now)
                for identity,result in paid:
                    result["pay"]=va._pay_pirep(identity)
            if day>=warmup:
                daily.append(warehouse_day(con,config,lo,lo+DAY,supported_origins))
                measured_day=day-warmup+1
                if validation:
                    validation.checkpoint(con, daily[-1], lo+DAY, measured_day)
                if experiment and measured_day in (1,3,7,14,30):
                    ready={row["reg"]:(row["location"],row["type"]) for row in con.execute(
                        "SELECT reg,location,type FROM airframes WHERE status='Available'")}
                    records=availability(con,app,routes,fixed_routes,now,payload_limit,ready)
                    probes.append(dict(day=measured_day,sectors=records))
            if (day+1)%7==0:
                print(f"{demand}/{seed}/{control}: {day+1} simulated days",file=sys.stderr,flush=True)
        if autonomy:
            autonomy.advance(con, set_clock, end)
        paid = []
        with con:
            while queue and queue[0][0]<end:
                actual_arrival,_,operation=heapq.heappop(queue)
                now=actual_arrival
                identity,row=finish(con,app,operation)
                if identity:
                    paid.append((identity,row))
                if row["activity"]=="technical_continue":
                    row["database_operation"]="OTTO:"+operation[1]
                if now>=start:
                    flights.append(row)
        for identity,row in paid:
            row["pay"] = va._pay_pirep(identity)
        if daily:
            daily[-1] = warehouse_day(con,config,end-DAY,end,supported_origins)
        sizing=con.execute("SELECT COUNT(*) FROM cargo_shipments").fetchone()[0]
        result = dict(scenario=demand,control=control,seed=seed,warmup_days=warmup,measured_days=measure,
                    configuration=config,roster_scope=roster_scope,experiment=dict(effective_published_floor_per_week=floor,
                    bounded_lanes=sorted(f"{a}>{b}" for a,b,_ in floor_map), model=experiment,
                    parameter=parameter, environment=environment, telemetry=dict(telemetry)),
                    probes=probes,timing=dict(stock_seconds=timings,retained_awbs=sizing,
                                              measured_ticks=len(timings),admitted=dict(accepted)),
                    **analysis(con,flights,inputs,start,end,daily,missed,
                               [asdict(d) for rows in schedule.values() for d in rows],rotation_count))
        if departure_target or research_only or road_radius is not None:
            result["departure_target"] = departure_target
            result["dc06_research_only"] = research_only
            result["dc06_road_radius_nm"] = road_radius
            if departure_target:
                result["departure_market_awards"] = [dict(row) for row in con.execute("""SELECT origin,destination,
                    COUNT(*) opportunities,SUM(offered_lbs) offered_lbs,SUM(pounds) accepted_lbs, SUM(awbs) awbs,
                    SUM(offered_lbs-pounds) uncaptured_lbs,SUM(attempts) attempts,SUM(deferred) limited_batches
                    FROM cargo_departure_opportunities WHERE captured_at>=? AND captured_at<?
                    GROUP BY origin,destination ORDER BY origin,destination""", (start,end))]
            result["dc06_road"] = road_model(con, start, end)
            result["timing"]["planning_seconds"] = planning_timings
            result["intake_by_source"] = {row["source"]: dict(
                awbs=row["awbs"], lbs=row["lbs"], delivered=row["delivered"], expired=row["expired"])
                for row in con.execute("""SELECT CASE
                    WHEN json_extract(data,'$.departure_cargo') IS NOT NULL THEN 'departure'
                    WHEN json_extract(data,'$.organic_export_path') IS NOT NULL THEN 'strategic'
                    ELSE 'organic' END source, COUNT(*) awbs, SUM(gross_weight_lbs) lbs,
                    SUM(status IN ('DELIVERED','DELIVERED_LATE')) delivered,
                    SUM(status IN ('EXPIRED','WITHDRAWN','ROLLED_OVER')) expired
                    FROM cargo_shipments WHERE booking_key LIKE 'ORDER:%' AND created_at>=? AND created_at<?
                    GROUP BY source""", (start, end))}
        if soc_rotations:
            shared = [row for row in con.execute("""SELECT i.id,i.asset,i.plan,e.report FROM soc_rotation_instance i
                JOIN soc_rotation_execution e ON i.id=e.instance AND e.sector=0
                WHERE json_extract(i.plan,'$.routing[0]')='VHHH'
                  AND json_extract(i.plan,'$.sectors[0].stop')='technical' ORDER BY i.service_day,i.id""")]
            samples = defaultdict(list)
            for row in shared:
                plan = json.loads(row["plan"])
                samples[plan["sectors"][0]["id"]].append(dict(instance=row["id"], asset=row["asset"], report=row["report"],
                                                               commercial_final=plan["sectors"][0]["unload"]))
            evidence = {source: rows for source, rows in samples.items() if {r["commercial_final"] for r in rows} == {"KLAX", "KCVG"}}
            if not validation:
                assert evidence and all(len({r["asset"] for r in rows}) == 2 for rows in evidence.values())
            result["soc_rotations"] = dict(publications=publications, bindings=len(bindings), shared_departures=evidence,
                instances=dict(con.execute("SELECT status,COUNT(*) FROM soc_rotation_instance GROUP BY status")),
                sectors=dict(con.execute("SELECT status,COUNT(*) FROM soc_rotation_execution GROUP BY status")),
                retained_legs=con.execute("SELECT COUNT(*) FROM cargo_movements WHERE json_extract(details,'$.retained_aboard')=1").fetchone()[0])
        if validation:
            result["validation"] = validation.result(con)
        if export_trial:
            result["strategic_export"] = export_trial.result(con, flights, start, end)
            if hasattr(export_trial, "network_result"):
                result["network_capacity"] = export_trial.network_result(con, app, config, by_route, schedule, flights,
                                                                          start, end, daily, missed)
        return result


def main():
    parser=ArgumentParser(description=__doc__)
    parser.add_argument("--input",type=Path,default=INPUT)
    parser.add_argument("--demand",default="balanced")
    parser.add_argument("--control",choices=CONTROLS,default="A")
    parser.add_argument("--seed",type=int,required=True)
    parser.add_argument("--warmup-days",type=int)
    parser.add_argument("--measured-days",type=int)
    parser.add_argument("--floor",type=float,choices=(0,.5,1),default=0)
    parser.add_argument("--experiment",choices=("A","B","C","D","E"))
    parser.add_argument("--parameter",type=float,default=1)
    parser.add_argument("--environment",choices=("recurring","mixed","cold"),default="recurring")
    parser.add_argument("--roster",choices=("broad","representative","catalogue","catalogue-basic"),default="broad")
    parser.add_argument("--soc-rotations", action="store_true")
    parser.add_argument("--departure-target", choices=(0, 35, 45, 55), type=int)
    parser.add_argument("--research-only", action="store_true")
    parser.add_argument("--road-radius", choices=(0, 300), type=int)
    parser.add_argument("--strategic-export", choices=cargo_export_study.BANDS)
    parser.add_argument("--export-distribution", choices=cargo_export_study.DISTRIBUTION, default="diversified")
    parser.add_argument("--export-frequency", type=int, choices=(1, 2), default=1)
    parser.add_argument("--export-stress", choices=cargo_export_study.STRESSES, default="reference")
    parser.add_argument("--require-fin03", action="store_true")
    parser.add_argument("--scratch",type=Path,default=ROOT)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    inputs=json.loads(args.input.read_text())
    if args.output.exists() or args.demand not in inputs["demand"]:
        parser.error("Choose a new result path and a configured demand scenario.")
    warmup=inputs["warmup_days"] if args.warmup_days is None else args.warmup_days
    if args.environment=="cold":
        warmup=0
    measure=inputs["measured_days"] if args.measured_days is None else args.measured_days
    if not 0<=warmup<=90 or not 0<measure<=90:
        parser.error("Choose a supported warm-up and measurement window.")
    export_trial = None
    if args.strategic_export:
        if args.experiment or args.floor:
            parser.error("Strategic export trials use the integrated worker without an alternative pool or service floor.")
        export_trial = cargo_export_study.Trial(args.strategic_export, args.export_distribution,
                                                args.export_frequency, args.export_stress, args.require_fin03)
    elif args.require_fin03:
        parser.error("Choose a strategic export study with --require-fin03.")
    alternatives={"B":cargo_demand_study.THIN_BASELINES,"C":cargo_demand_study.FREQUENCY_FLOORS,
                  "D":cargo_demand_study.POOL_SCALES,"E":cargo_demand_study.POOL_SCALES}
    if args.experiment in alternatives and args.parameter not in alternatives[args.experiment]:
        parser.error(f"Set --parameter to a documented value for Model {args.experiment}.")
    with TemporaryDirectory(prefix="cargo-sustainability-",dir=args.scratch) as directory:
        os.environ.update(PAC_DATA_DIR=directory,PAC_STAGING="1")
        with redirect_stdout(sys.stderr):
            import app
            result=simulate(app,inputs,args.demand,args.control,args.seed,warmup,measure,args.floor,
                            experiment=args.experiment,parameter=args.parameter,environment=args.environment,
                            roster_scope=args.roster,export_trial=export_trial,soc_rotations=args.soc_rotations,
                            departure_target=args.departure_target, research_only=args.research_only,
                            road_radius=args.road_radius)
    with TemporaryDirectory(prefix="cargo-result-",dir=args.output.resolve().parent) as staging:
        complete=Path(staging)/"result.json"
        with complete.open("w",encoding="utf-8") as file:
            json.dump(result,file,indent=2,allow_nan=False)
            file.write("\n")
        os.link(complete,args.output)


if __name__=="__main__":
    main()
