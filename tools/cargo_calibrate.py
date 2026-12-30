"""Measure the live freight stock policy in disposable, simulated PAC datasets."""
from argparse import ArgumentParser
from collections import Counter, defaultdict
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
import json
import os
from pathlib import Path
import random
from statistics import mean, median
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

import cargo_management
import cargo_markets
import cargo_network
import cargo_orders
import cargo_revenue
import cargo_supply
import economics
import finance_reporting
from finance_periods import Period
import otto
import va
import schedule_basic
import schedule_calendar
import schedules
import warehouses
from tools.cargo_capacity_replay import packing_context
from tools.cargo_capacity_baseline import Inputs

DAY = 86400
START = "2026-11-10"
WARMUP_DAYS = 14
MEASURE_DAYS = 7
DAILY = "0123456"
WEEKDAYS = "01234"
# Fixed catalogue rotations. Day offsets are weekdays in UTC; the reverse
# leaves after the inbound aircraft has arrived. Inputs are set before stocking.
ROTATIONS = (
    ("PAC1001", "PAC1035", "B763F", DAILY, "03:00", 600),
    ("PAC1022", "PAC1103", "B738F", DAILY, "05:00", 270),
    ("PAC1017", "PAC1043", "B752F", DAILY, "06:00", 300),
    ("PAC1014", "PAC1041", "B733F", WEEKDAYS, "04:00", 240),
    ("PAC1021", "PAC1044", "B738F", WEEKDAYS, "02:00", 270),
    ("PAC1024", "PAC1045", "B763F", DAILY, "08:00", 360),
    ("PAC1049", "PAC1115", "B752F", "0246", "11:00", 360),
    ("PAC1469", "PAC7008", "MD11F", DAILY, "06:00", 600),
    ("PAC7001", "PAC7014", "B77F", "02456", "00:00", 930),
    ("PAC7004", "PAC7018", "B763F", "135", "03:00", 720),
    ("PAC1058", "PAC1121", "B732F", WEEKDAYS, "16:00", 240),
    ("PAC1057", "PAC1120", "B732F", "025", "17:00", 210),
    ("PAC1056", "PAC7037", "B752F", "0246", "07:00", 420),
    ("PAC3023", "PAC3022", "B77F", "0246", "01:00", 780),
    ("PAC3025", "PAC3024", "MD11F", "135", "02:00", 720),
    ("PAC3019", "PAC3018", "B77F", "0246", "01:30", 750),
    ("PAC2016", "PAC2004", "B763F", WEEKDAYS, "13:00", 540),
    ("PAC2015", "PAC2001", "B752F", "0246", "12:00", 420),
    ("PAC1142", "PAC2007", "MD11F", "035", "09:00", 720),
    ("PAC1143", "PAC2008", "B738F", "024", "14:00", 390),
    ("PAC5001", "PAC5018", "B77F", "0246", "08:00", 630),
    ("PAC4001", "PAC4023", "B738F", "135", "07:30", 270),
    ("PAC6002", "PAC6001", "B77F", "0246", "02:00", 690),
    ("PAC6005", "PAC6006", "B763F", "01246", "06:30", 420),
    ("PAC6007", "PAC1379", "B738F", "0135", "04:00", 270),
    ("PAC1251", "PAC4030", "B752F", "025", "08:30", 360),
    ("PAC3047", "PAC1228", "B763F", "135", "16:00", 480),
)
REPRESENTATIVE = (("VHHH", "KCVG"), ("KCVG", "VHHH"), ("PANC", "KCVG"), ("KCVG", "EDDP"),
                  ("EDDP", "KCVG"), ("PANC", "PABE"), ("SPJC", "KMIA"), ("KMIA", "SPJC"),
                  ("KCVG", "KCLT"), ("VHHH", "PANC"), ("PANC", "VHHH"))
PILOT = {"id": cargo_orders.ORDER_PILOT, "name": "PAC Operations", "rank": "Dispatch"}


def quantities(rows):
    weights = [r["gross_weight_lbs"] for r in rows]
    return {"awbs": len(weights), "lbs": round(sum(weights)), "m3": round(sum(r["cube"] or 0 for r in rows), 2)}


def market_rows(rows):
    return {**quantities(rows), "commodities": dict(Counter(r["commodity"] for r in rows).most_common(4)),
            "transport": dict(Counter(r["transport"] for r in rows)),
            "priority": dict(Counter(r["priority"] for r in rows).most_common(4)),
            "shipper_profiles": len({r["shipper"] for r in rows})}


def lot(con, app, route, room, fuel, rules, now, index, automated, experiment=None):
    """Release actual whole-AWB freight against the fixed operating plan."""
    code, maximum = room
    mission = cargo_orders.empty_offer(route)
    if route.get("customer_ref"):
        mission["soc_basic"] = {"customer_ref": route["customer_ref"]}
    options = cargo_network.transfer_options(con, route["origin"]["icao"], route["destination"]["icao"],
                                             app.scheduled_connectivity(con), now=now, mission=mission)
    offered = sum(item["gross_weight_lbs"] for item in options)
    selected = app.automatic_cargo(con, mission, code, room=maximum, now=now) if options else []
    booking = dict(mission=mission, aircraft=code, flight_number=route["id"], requested_at=now,
                   manifest_seed=f"calibration-{index}", cargo_accounting_version=cargo_revenue.VERSION)
    booking["dispatch"] = app.build_dispatch_with_transfers(booking, selected, room_lbs=maximum, captain=PILOT)
    payload = booking["dispatch"]["totals"]["weight_lbs"]
    dep, arr = route["origin"]["icao"], route["destination"]["icao"]
    frame = experiment.airframe(con, code, dep, now) if experiment else None
    if experiment:
        if frame is None:
            return None
        booking.update(airframe=frame["reg"], asset_id=frame["asset_id"])
        booking["operating_terms"] = app.fleet_operating_terms(con, code, app.FLEET[code], frame)
        if not payload:
            booking["mission"] = mission = dict(mission, category="Ferry", payload_lbs=0)
    booking.update(economics.booking_freight_terms(mission, code, app.FLEET, rules, route["distance_nm"]))
    app.prepare_cargo_commercial(con, booking)
    owner = f"CAL{index:08d}"
    minutes = route.get("target_block_min") or 120
    arrival = now + minutes * 60
    report = dict(dep=dep, arr=arr, status="Delivered", payload_lbs=payload, block_min=minutes,
                  fuel_used_lbs=round(fuel["trip"] + fuel["taxi"]), flight_min=max(1, minutes-25))
    report["economics"] = economics.flight_economics(report, booking, app.FLEET, rules, route["distance_nm"])
    if experiment and not experiment.dispatch(automated, report["economics"], payload):
        return None
    if frame:
        con.execute("UPDATE airframes SET status='Booked',updated=? WHERE asset_id=?", (now, frame["asset_id"]))
    if automated:
        if not frame:
            registration = f"CAL{index:04d}"
            # The original calibration gives each automated leg a fresh tail.
            con.execute("""INSERT INTO airframes (reg,type,location,status,updated)
                VALUES (?,?,?,'Booked',?)""", (registration, code, dep, now))
            asset = con.execute("SELECT asset_id FROM airframes WHERE reg=?", (registration,)).fetchone()[0]
            booking.update(airframe=registration, asset_id=asset)
        detail = dict(booking=booking, report=report, estimates=report["economics"], fuel=fuel,
                      capacity=app.FLEET[code]["usable_fuel_lbs"], inventory=False,
                      loading_mode="positioning" if experiment and not payload else "commercial",
                      room_lbs=maximum, distance_nm=route["distance_nm"], ofp=None,
                      schedule=dict(network="legacy", id=owner, out=now, in_at=arrival, **{"in": arrival}))
        otto.save_sector(con, detail, owner, owner, "CAL", now)
        step_otto(con, owner, now, "Committed")
    else:
        cargo_network.register_booking(con, booking, None, owner_key=owner, now=now)
    return arrival, owner, booking, report, maximum, offered, automated, now


def step_otto(con, identity, stamp, expected):
    row = con.execute("SELECT * FROM otto_flights WHERE id=?", (identity,)).fetchone()
    assert row["status"] == expected
    otto.transition(con, row, stamp)


def land(con, app, operation, experiment=None):
    now, owner, booking, report, room, _, automated, _ = operation
    if automated:
        step_otto(con, owner, now, "Enroute")
        step_otto(con, owner, now, "Settling")
        row = con.execute("SELECT status,settlement FROM otto_flights WHERE id=?", (owner,)).fetchone()
        assert row["status"] == "Completed"
        return None, json.loads(row["settlement"])
    filing = dict(pilot_rank="Captain", economics=report["economics"], payload_room_lbs=room)
    identity = con.execute("""INSERT INTO pireps (pilot_id,dep,arr,review_status,demo,status,payload_lbs,category,filed_at,
        flight_number,aircraft,block_min,distance_nm,fuel_used_lbs,revenue,cost,profit,detail)
        VALUES ('CAL',?,?,'Accepted',0,'Delivered',?,'Scheduled',?,?,?,?,?,?,?,?,?,?)""",
        (report["dep"], report["arr"], report["payload_lbs"], now, booking["flight_number"], booking["aircraft"],
         report["block_min"], booking["mission"]["distance_nm"], report["fuel_used_lbs"], report["economics"]["revenue"],
         report["economics"]["total_cost"], report["economics"]["profit"], json.dumps(filing))).lastrowid
    cargo_network.record_arrival(con, booking, booking["dispatch"]["shipments"], report, owner,
                                 f"pirep:{identity}", now, pirep_id=identity)
    filing["cargo_settlement"] = cargo_revenue.remember_filing(con, identity, booking, report, app._airport_nm)
    if experiment:
        con.execute("UPDATE pireps SET airframe=?,asset_id=?,category=? WHERE id=?",
                    (booking["airframe"], booking["asset_id"], booking["mission"]["category"], identity))
        frame = con.execute("SELECT * FROM airframes WHERE asset_id=?", (booking["asset_id"],)).fetchone()
        va.apply_airframe_movement(con, frame, report["arr"], report["flight_min"], booking["flight_number"], now,
                                   pilot_id="CAL", pirep_id=identity)
    return identity, cargo_revenue.settle_pirep(con, identity, filing, True) or report["economics"]


def received(con, lo, hi):
    return [dict(row) for row in con.execute("""SELECT origin,destination,gross_weight_lbs,commodity,shipper,
        s.priority,json_extract(s.data,'$.customer_ref') AS customer,
        json_extract(s.data,'$.awb_doc.vol_m3') AS cube,
        json_extract(s.data,'$.season') AS season,
        CASE WHEN json_extract(s.data,'$.connection') IS NOT NULL THEN 'air connection'
             WHEN json_extract(s.data,'$.truck_from') IS NOT NULL THEN 'road feeder' ELSE 'direct' END AS transport
        FROM cargo_shipments s WHERE booking_key LIKE 'ORDER:%' AND created_at>=? AND created_at<?""", (lo, hi))]


def report_day(con, cubes, loaded, config=None):
    # Committed freight is reported separately from unreserved warehouse stock.
    physical = warehouses.physical_inventory(con)
    inventory = con.execute("""SELECT SUM(CASE WHEN current_station=origin THEN gross_weight_lbs ELSE 0 END),
        SUM(CASE WHEN current_station!=origin THEN gross_weight_lbs ELSE 0 END)
        FROM cargo_shipments WHERE status IN ('AT_STATION','HELD_AT_STATION')""").fetchone()
    return dict(**quantities(cubes), departures=len(loaded), empty=sum(not lb for lb, _ in loaded),
                flown_lbs=sum(lb for lb, _ in loaded),
                utilization=round(sum(lb for lb, _ in loaded)/sum(room for _, room in loaded), 4) if loaded else None,
                local_waiting_lbs=round(inventory[0] or 0), transfer_waiting_lbs=round(inventory[1] or 0),
                max_shed_fraction=round(max((lb/warehouses.capacity(code, config) for code, (_, lb) in physical.items()), default=0), 4))


def stage_timetable(con, app, first, last, rng, rotations=ROTATIONS, *, extra=(), extra_basic=(), sampled_basic=80,
                    basic_only=False, flexible_services=()):
    """Populate isolated, published SOC revisions and materialize their UTC calendar."""
    legacy = app.commercial_connectivity(con, first.timestamp())
    eligible = {row["id"]: row for row in legacy if row["aircraft"]}
    services = 0
    departures = defaultdict(list)

    def publish(route, code, numbers, clock=None, customer=None):
        nonlocal services
        types = [code] if isinstance(code, str) else code
        services += 1
        number = 50000 + services
        identity = f"{number:032x}"
        weekdays = set(numbers)
        leg = dict(origin=route["origin"]["icao"], destination=route["destination"]["icao"], route=route["id"],
                   block=route["target_block_min"], types=types)
        # The Alaska 737-200 is available in Basic, outside Advanced's
        # eligible divisions. Its flown rotations provide the history signal.
        flexible = basic_only or (customer is None and isinstance(code, str)
                                  and (route["id"], code) in flexible_services)
        dated = not flexible and clock is not None and code != "B732F"
        if dated:
            leg["departure"] = clock
        doc = dict(name=route["title"], namespace="CAL", scheduling_model="advanced" if dated else "basic",
                   start=first.date().isoformat(), validity="indefinite", basis="utc", legs=[leg],
                   numbers={str(day): number for day in weekdays} if dated else {"basic": number},
                   aircraft_assignment="restricted", customer_ref=customer)
        terms = schedule_calendar.definition(doc, app.AIRPORTS, app.ROUTES, app.FLEET, set())
        release = {"eligible": [types], "zones": {}, "legacy": {k: route[k] for k in schedule_basic.LEGACY_FIELDS if k in route}}
        con.execute("INSERT INTO soc_service VALUES(?,2,NULL,?,'CAL')", (identity, first.timestamp()))
        con.execute("""INSERT INTO soc_revision VALUES(?,1,?,'','published',?,?,'CAL',?,'Isolated simulation')""",
                    (identity, terms["start"], schedules.encode(terms), schedules.encode(release), first.timestamp()))
        if dated:
            sectors, errors = schedule_calendar.calendar(terms, {}, [types], first=first.date(), last=last.date())
            if errors:
                raise ValueError(errors)
            changes = []
            for row in sectors:
                sector = dict(row, service=identity, rev=1, state="planned", id=f"{identity}:{row['service_day']}:1")
                changes.append((None, sector))
                departures[sector["dep"]].append((route["id"], code, customer))
            schedules._apply_sectors(con, changes)
        elif clock is not None:
            for day in schedule_calendar.dates(first.date(), last.date()):
                if day.weekday() in weekdays:
                    dep = schedule_calendar.resolve_clock(day, clock, "UTC")
                    departures[dep].append((route["id"], code, customer))

    active = set()
    for forward, back, code, days, clock, minutes in rotations:
        for key in (forward, back):
            if code not in eligible[key]["aircraft"]:
                raise ValueError(f"{key} cannot use {code} in the PAC network.")
        active.update((forward, back))
        publish(eligible[forward], code, map(int, days), clock)
        hour, minute = map(int, clock.split(":"))
        reverse_hours, reverse_minutes = divmod(hour * 60 + minute + minutes, 60)
        publish(eligible[back], code, ((int(day) + reverse_hours // 24) % 7 for day in days),
                f"{reverse_hours % 24:02}:{reverse_minutes:02}")
    for key, code, weekdays, clock in extra:
        active.add(key)
        publish(eligible[key], code, weekdays, clock)
    publish(eligible["PAC1022"], "B733F", (1, 3), "13:00", "charter:dhl")
    # Include flexible catalogue alternatives with no dated frequency, plus a
    # pair flown once per week as occasional human service.
    for key in ("PAC1419", "PAC6059"):
        active.add(key)
        publish(eligible[key], "B752F", ())
        for day in schedule_calendar.dates(first.date(), last.date()):
            if day.weekday() == 5:
                slot = 1 if key == "PAC1419" else 13
                timestamp = int(datetime.combine(day, datetime.min.time(), timezone.utc).timestamp() + slot*3600)
                departures[timestamp].append((key, "B752F", None))
    for key in extra_basic:
        if key not in active and key in eligible:
            active.add(key)
            publish(eligible[key], eligible[key]["aircraft"][0], ())
    pool = sorted(set(eligible)-active)
    if sampled_basic is None:
        for route in eligible.values():
            publish(route, route["aircraft"], ())
    else:
        for key in rng.sample(pool, sampled_basic):
            route = eligible[key]
            publish(route, route["aircraft"][0], ())
    con.execute("UPDATE soc_operating_mode SET mode='soc',changed_at=? WHERE id=1", (first.timestamp(),))
    return departures


def simulate(app, edits, preset, seed, start, source, *, experiment=None):
    import heapq

    warmup, measured_days = (experiment.warmup, experiment.days) if experiment else (WARMUP_DAYS, MEASURE_DAYS)
    now = start - warmup * DAY
    begin = now
    end = start + measured_days * DAY
    settings = dict(app.DEFAULT_SETTINGS, **{cargo_orders.SETTING: True, "cargo_intermediate_rollover_enabled": True})
    if experiment:
        settings.update(experiment.settings)
    config, _ = cargo_management.inherited(settings, cargo_orders.policy(settings))
    config = cargo_management.proposed(dict(config, fields=cargo_management.preset_fields(preset), profile=preset),
                                       edits, app.AIRPORTS)
    rules = app.economic_rules(settings)
    rng = random.Random(seed)
    virtual_clock = lambda: now
    with closing(app.db()) as con, patch.object(app.time, "time", virtual_clock), \
            patch.object(app, "settings", return_value=settings), packing_context(source, str(seed)):
        with con:
            departures = stage_timetable(con, app, datetime.fromtimestamp(begin, timezone.utc),
                                         datetime.fromtimestamp(end + 14*DAY, timezone.utc), rng,
                                         rotations=experiment.rotations if experiment else ROTATIONS)
        routes = app.commercial_connectivity(con, begin)
        by_id = {(r["id"], r.get("customer_ref")): r for r in routes}
        if experiment:
            with con:
                experiment.initialize(con, app, by_id, departures, begin)
        for key, code, customer in {row for sectors in departures.values() for row in sectors}:
            if (key, customer) not in by_id or code not in by_id[key, customer]["aircraft"]:
                raise ValueError(f"Ineligible recurring sector {key} / {code}")
        flight_pool = {(r["origin"]["icao"], r["destination"]["icao"]) for r in routes}

        @lru_cache(maxsize=None)
        def room_for(route_id, code):
            return app.stock_payload_limit(by_id[route_id], code)

        @lru_cache(maxsize=None)
        def fuel_for(route_id, code):
            return app.plan_estimate(by_id[route_id], code)["fuel"]

        def payload_limit(route, code):
            return room_for((route["id"], route.get("customer_ref")), code)

        arrivals, daily, totals = [], [], []
        lane_loads, type_loads = defaultdict(list), defaultdict(list)
        index, warmup_backlog = 0, None
        financial, measured_manifests = [], []
        with con:
            con.execute("INSERT INTO pilots (id,name,status) VALUES ('CAL','Calibration Captain','Active')")
        for day in range(warmup + measured_days):
            day_start = begin + day*DAY
            measured = day_start >= start
            loaded = []
            for slot in range(DAY // cargo_orders.TICK_S):
                now = day_start + slot*cargo_orders.TICK_S
                paid, settled = [], []
                with con:
                    if experiment and slot == 0:
                        experiment.day_start(con, app, now)
                    while arrivals and arrivals[0][0] <= now:
                        flight = heapq.heappop(arrivals)
                        identity, value = land(con, app, flight, experiment)
                        if identity:
                            paid.append(identity)
                        if measured:
                            settled.append((identity, flight, value))
                    published = cargo_supply.published_frequencies(con, now, config["fields"]["history_days"], routes=routes)
                    cargo_orders.tick(con, routes, app.FLEET, PILOT, settings, now=now, payload_limit=payload_limit,
                                      published=published, config=config)
                    for key, code, customer in departures.get(now, ()):
                        route = by_id[key, customer]
                        room = payload_limit(route, code)
                        if code not in route["aircraft"] or room <= 0:
                            raise ValueError(f"Ineligible recurring sector {key} / {code}")
                        index += 1
                        automated = index % 5 == 0
                        if experiment and not experiment.participates(index, automated):
                            continue
                        operation = lot(con, app, route, (code, room), fuel_for((key, customer), code),
                                        rules, now, index, automated, experiment)
                        if operation is None:
                            continue
                        heapq.heappush(arrivals, operation)
                        if measured:
                            measured_manifests.extend(operation[2]["dispatch"]["shipments"])
                            payload = operation[3]["payload_lbs"]
                            loaded.append((payload, room))
                            dep, arr = operation[3]["dep"], operation[3]["arr"]
                            lane_loads[f"{dep}>{arr}"].append((payload, room, operation[5]))
                            type_loads[code].append((payload, room, operation[5]))
                payroll = {identity: va._pay_pirep(identity) for identity in paid}
                for identity, flight, value in settled:
                    _, operation_id, booking, report, room, available, automated, _ = flight
                    financial.append(dict(source="otto" if automated else "human", operation=operation_id if automated else identity,
                                          sector=report["dep"] + ">" + report["arr"], aircraft=booking["aircraft"],
                                          customer=cargo_network.service_customer(booking["mission"]),
                                          payload_lbs=report["payload_lbs"], available_lbs=available, payload_limit_lbs=room,
                                          total_cost=value["total_cost"], crew=value["costs"].get("crew"),
                                          handling=value["costs"].get("handling"), revenue=value["revenue"],
                                          awb_cents=(value.get("cargo_revenue") or {}).get("revenue_cents", 0), profit=value["profit"],
                                          pay=payroll.get(identity)))
                    if experiment:
                        experiment.capture(financial[-1], flight, value)
            if measured:
                rows = received(con, day_start, day_start+DAY)
                totals.extend(rows)
                daily.append(report_day(con, rows, loaded, config))
            elif day == warmup - 1:
                warmup_backlog = report_day(con, [], [], config)
        grouped = defaultdict(list)
        directions = defaultdict(list)
        stations = defaultdict(list)
        history = app.lane_rep.compute(con, end, include_otto=True, service_days=config["fields"]["history_days"])
        published = cargo_supply.published_frequencies(con, end, config["fields"]["history_days"], routes=routes)
        net = cargo_supply.network(routes, recurring=cargo_supply.recurring_legs(history, published, end, config["fields"]))
        for row in totals:
            grouped[row["origin"], row["destination"], row["customer"]].append(row)
            stations[row["origin"]].append(row)
            a, b = (net.regions.get(row[k]) or "unknown" for k in ("origin", "destination"))
            directions[f"{a}>{b}"].append(row)
        model = cargo_markets.DemandModel(config["participation"], datetime.fromtimestamp(start, timezone.utc).date(),
                                        season_factor=1 + config["fields"]["season_pct"] / 100)
        markets = {}
        for a, b, key in [(*pair, None) for pair in REPRESENTATIVE] + [("KCVG", "KCLT", "charter:dhl")]:
            candidate = next((m for m in net.markets(a) if (m.final, m.customer_ref) == (b, key)), None)
            if candidate:
                demand = cargo_supply.score(model, candidate)
                markets[f"{a}>{b}" + (f" ({key})" if key else "")] = {
                    **market_rows(grouped[a, b, key]), "score": round(demand.weight, 5), "trade": demand.trade_factor,
                    "profile": candidate.profile["cargo"], "path": [a, *candidate.path],
                    "local_factor": cargo_supply.local_factor(a, b), "transport_factor": candidate.transport_factor,
                    "seasonal_awbs": sum(bool(r["season"]) for r in grouped[a, b, key]),
                    "seasons": list(demand.seasons),
                }
        weights = [r["gross_weight_lbs"] for r in totals]
        withdrawals = con.execute("""SELECT COUNT(*),COALESCE(SUM(json_extract(details,'$.lost_revenue')),0)
            FROM cargo_movements WHERE event_type='ORDER_WITHDRAWN' AND event_time>=?""", (start,)).fetchone()
        ceiling_error = con.execute("""SELECT COUNT(*) FROM cargo_commercial_terms t WHERE maximum_cents <
            (SELECT SUM(e.amount_cents) FROM cargo_commercial_effects e
             WHERE e.shipment_id=t.shipment_id AND e.voided_at IS NULL)""").fetchone()[0]
        assert ceiling_error == 0
        def loads(rows):
            return {"departures": len(rows), "empty": sum(not lb for lb, _, _ in rows),
                    "airborne_lbs": sum(lb for lb, _, _ in rows), "max_lbs": sum(room for _, room, _ in rows),
                    "mean_available_lbs": round(mean(offered for _, _, offered in rows))}

        cohort = dict(con.execute("""SELECT status, COUNT(*) AS count FROM cargo_shipments WHERE created_at>=?
            AND booking_key LIKE 'ORDER:%' GROUP BY status""", (start,)).fetchall())
        delivered = con.execute("""SELECT COUNT(*) FROM cargo_shipments WHERE status LIKE 'DELIVERED%'
            AND updated_at>=?""", (start,)).fetchone()[0]
        settlement = financial_report(con, financial, start, end)
        carrier = {item["shipment_id"]: item["weight_lbs"] for item in measured_manifests}
        delivered_lbs = con.execute("""SELECT COALESCE(SUM(gross_weight_lbs),0) FROM cargo_shipments
            WHERE status LIKE 'DELIVERED%' AND updated_at>=?""", (start,)).fetchone()[0]
        return {"configuration": config, "seed": seed, "warmup_days": warmup,
                "start": datetime.fromtimestamp(start, timezone.utc).isoformat(),
                "network": {"sectors": len(flight_pool), "origins": len(net.edges)},
                "generated": market_rows(totals), "average_lb": round(mean(weights)) if weights else 0,
                "median_lb": round(median(weights)) if weights else 0, "withdrawn": withdrawals[0],
                "forfeited_quote_usd": round(withdrawals[1]), "finances": settlement,
                "carried_unique": {"awbs": len(carrier), "lbs": sum(carrier.values())},
                "delivered_lbs": delivered_lbs,
                "delivered": delivered, "receipt_outcomes": cohort, "warmup_backlog": warmup_backlog,
                "days": daily, "markets": markets, "directions": {lane: quantities(rows) for lane, rows in directions.items()},
                "lift_by_lane": {lane: loads(values) for lane, values in lane_loads.items()},
                "lift_by_type": {code: loads(values) for code, values in type_loads.items()},
                "per_origin_per_day": {code: {k: round(v/measured_days, 2) for k, v in quantities(rows).items()}
                                       for code, rows in sorted(stations.items())},
                **(experiment.report(con, app, financial, start, end) if experiment else {})}


def financial_report(con, flights, start, end):
    a, b = (datetime.fromtimestamp(value, timezone.utc) for value in (start, end))
    period = Period(a, b, b, "Synthetic operating week")
    ops = finance_reporting.flight_summary(con, period)
    ledger, wallet = finance_reporting.posted(con, period)
    overview = finance_reporting.company_metrics(ops, ledger, wallet, period)
    sums = lambda rows, key: round(sum(row.get(key) or 0 for row in rows), 2)

    def rollup(rows):
        revenue, operating = sums(rows, "revenue"), sums(rows, "total_cost")
        share = round(sum((r["pay"] or {}).get("profit_share", 0) for r in rows), 2)
        base_pay = round(sum((r["pay"] or {}).get("flight_pay", 0) for r in rows), 2)
        pay = round(sum((r["pay"] or {}).get("total", 0) for r in rows), 2)
        pounds = sums(rows, "payload_lbs")
        variable = sums(rows, "handling")
        margin_per_lb = (revenue-variable)/pounds if pounds else 0
        break_even = (operating-variable) / len(rows) / margin_per_lb if margin_per_lb > 0 else None
        capacity = sums(rows, "payload_limit_lbs") / len(rows)
        return dict(flights=len(rows), revenue=revenue, operating_cost=operating, contribution=round(revenue-operating,2),
                    margin_pct=finance_reporting.ratio(revenue-operating,revenue,100), pounds=pounds,
                    payload_limit_lbs=sums(rows,"payload_limit_lbs"), crew_in_cost=sums(rows,"crew"),
                    human_flight_pay=base_pay, human_profit_share=share, human_total_pay=pay,
                    break_even_lbs=round(break_even) if break_even else None,
                    break_even_pct=finance_reporting.ratio(break_even,capacity,100),)

    operations = rollup(flights)
    assert operations["revenue"] == overview["revenue"] and operations["operating_cost"] == overview["flight_cost"]
    assert operations["human_profit_share"] == -(overview.get("treasury_wallet") or 0)
    recognized = sum(row["awb_cents"] for row in flights)
    ledger_awbs = con.execute("""SELECT COALESCE(SUM(amount_cents),0) FROM cargo_commercial_effects
        WHERE voided_at IS NULL AND (operation IN (SELECT 'PIREP:' || id FROM pireps WHERE filed_at>=? AND filed_at<?)
        OR operation IN (SELECT 'OTTO:' || id FROM otto_flights WHERE completed_at>=? AND completed_at<?))""",
        (start,end,start,end)).fetchone()[0]
    assert recognized == ledger_awbs
    groups = {}
    for key in ("source", "aircraft", "sector"):
        grouped = defaultdict(list)
        for row in flights:
            grouped[row[key]].append(row)
        groups[key] = {value: rollup(rows) for value,rows in sorted(grouped.items())}
    if dedicated := [row for row in flights if row["customer"]]:
        groups["customer"] = rollup(dedicated)
    return dict(operations=operations, staff_finance=overview, recognized_awb_usd=recognized/100, groups=groups)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--profile-scale", type=float, help="Override the profiled tender multiplier for this run.")
    parser.add_argument("--preset", choices=cargo_management.PRESETS, default="balanced")
    parser.add_argument("--global-pct", type=float)
    parser.add_argument("--settings", type=Path, help="Sanitized demand edits containing fields, participation and/or overrides.")
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--start", type=date.fromisoformat, default=date.fromisoformat(START))
    parser.add_argument("--json", type=Path, required=True)
    args = parser.parse_args()
    if args.profile_scale is not None and not 0 < args.profile_scale <= 4:
        parser.error("Choose a profile scale above 0 and at most 4.")
    if args.json.exists():
        parser.error("Choose a new JSON output path.")
    with TemporaryDirectory(prefix="pac-cargo-calibration-") as directory:
        os.environ.update(PAC_DATA_DIR=directory, PAC_STAGING="1")
        import app

        source = Inputs.load(None, ROOT / "data")
        edits = json.loads(args.settings.read_text(encoding="utf-8")) if args.settings else {}
        fields = edits.setdefault("fields", {})
        if args.profile_scale is not None:
            fields["profile"] = args.profile_scale
        if args.global_pct is not None:
            fields["global_pct"] = args.global_pct
        result = simulate(app, edits, args.preset, args.seed,
                          datetime.combine(args.start, datetime.min.time(), timezone.utc).timestamp(), source)
    with args.json.open("x", encoding="utf-8") as out:
        json.dump(result, out, indent=2, sort_keys=True)
        out.write("\n")


if __name__ == "__main__":
    main()
