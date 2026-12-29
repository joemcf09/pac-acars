"""Offline DC-04H corridor comparison using published SOC and the real Otto worker."""
from argparse import ArgumentParser
from collections import Counter, defaultdict
from contextlib import closing, nullcontext, redirect_stdout
from dataclasses import replace
from datetime import datetime, timezone
from functools import lru_cache
import json
import gzip
import logging
import math
import os
from pathlib import Path
import random
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import cargo_demand
import cargo_management
import cargo_markets
import cargo_network
import cargo_orders
import cargo_supply
import economics
import finance_reporting
from finance_periods import Period
import maintenance
import otto
import otto_rotations
import schedule_basic
import schedule_calendar as cal
import schedule_rotations as rotations
import schedules
import uld_load
from tools.cargo_inventory_audit import STATIONS as AUDIT_STATIONS, reconcile as warehouse_reconciliation
from tools import cargo_export_study, cargo_sustainability as replay
from tools.cargo_capacity_replay import seeded_uuid

DAY = 86400
B748 = "B748F"
THROUGH = (("PAC7001", "PAC7008", "PAC1469", "PAC7014"),
           ("PAC7001", "PAC7009", "PAC1470", "PAC7014"))
SHIFTS = {"A": (), "B": THROUGH[:1], "C": THROUGH[:1], "D": THROUGH, "unload": THROUGH,
          "E": (THROUGH[0][:2]+("PAC3025","PAC3011","PAC3002","PAC1389","PAC6094"),), "F": THROUGH,
          "G": (THROUGH[0], ("PAC7001", "PAC7020", "PAC1476", "PAC7014"))}
LOGGER = logging.getLogger("otto-corridor")
PRIORITIES = ("upstream", "candidate", "earliest-due", "confirmed-direct")


def comparison_priority(mode):
    if mode == "candidate":
        return cargo_network.release_priority

    def priority(item, unload, arrival_at):
        due = item["customer_deadline"]
        direct_and_timely = item["destination"] == unload and due is not None and due >= arrival_at
        return (not item["claimed_by_me"], mode == "confirmed-direct" and not direct_and_timely,
                due if due is not None else float("inf"), item["awb"])

    return priority


def cargo_accounting(con, start, end):
    flows = defaultdict(Counter)
    north_america_to_asia = defaultdict(Counter)
    for row in con.execute("""SELECT origin,destination,status,COALESCE(priority,'Unspecified') AS service,
        CASE WHEN json_valid(data) AND json_type(data,'$.organic_export_path')='array' THEN 'strategic' ELSE 'ordinary' END kind,
        COUNT(*) awbs,SUM(gross_weight_lbs) lbs FROM cargo_shipments
        WHERE created_at>=? AND created_at<? AND booking_key LIKE 'ORDER:%'
        AND COALESCE(json_extract(CASE WHEN json_valid(data) THEN data END,'$.non_commercial'),0)=0
        GROUP BY origin,destination,status,service,kind""", (start,end)):
        key = f"{row['kind']} {row['status']}"
        values = {"awbs": row["awbs"], "lbs": row["lbs"]}
        flows[key].update(values)
        if cargo_demand.market_region(row["origin"]) == "NA" and cargo_demand.market_region(row["destination"]) == "AS":
            north_america_to_asia[f"{row['origin']}-{row['destination']} {row['service']} {key}"].update(values)
    yields = [dict(row) for row in con.execute("""SELECT s.origin,s.destination,
        COALESCE(json_extract(CASE WHEN json_valid(s.data) THEN s.data END,'$.commodity_group'),s.priority,'Unspecified') commodity,
        SUM(e.amount_cents) cents,SUM(t.chargeable_kg*(e.upper_bound-e.lower_bound)/1000000.0) kg
        FROM soc_rotation_automated_execution a JOIN otto_flights f ON f.id=a.operation
        JOIN cargo_commercial_effects e ON e.operation='OTTO:' || f.id AND e.voided_at IS NULL
        JOIN cargo_commercial_terms t ON t.shipment_id=e.shipment_id JOIN cargo_shipments s ON s.id=t.shipment_id
        GROUP BY s.origin,s.destination,commodity ORDER BY cents DESC""")]
    return dict(network_native=flows, north_america_to_asia=north_america_to_asia, recognized_yields=yields)


class Corridor(cargo_export_study.Trial):
    def __init__(self, app, scenario, days, target, na_share, seed, *, return_to_service=False):
        super().__init__("moderate", "diversified", 1, "reference", True)
        self.scenario, self.days, self.target, self.na_share, self.seed = scenario, days, target, na_share, seed
        self.app = app
        self.launches = defaultdict(list)
        self.tails = {}
        self.missed = {}
        self.attempts = []
        self.generated = Counter()
        self.intake = {}
        self.measures = []
        self.authorized_times = set()
        self.return_to_service = return_to_service
        self.maintenance_returns = []

    def complete_base_checks(self, con, clock, before):
        """Exercise normal A-check clearance after the modeled layover at the home base."""
        if not self.return_to_service or not self.tails:
            return
        for row in con.execute("""SELECT t.*,m.id AS writeup,m.time AS grounded_at
            FROM airframes t JOIN maint m ON m.asset_id=t.asset_id
            WHERE t.status='A-check due' AND t.location='VHHH'
            AND t.reg IN (SELECT value FROM json_each(?)) AND m.status='open'
            AND m.ata=5 AND m.source='system' AND m.description LIKE 'A-check due at %'
            ORDER BY m.time,m.id""", (json.dumps(list(self.tails)),)).fetchall():
            checks = maintenance.program(con, row["type"])["checks"]
            downtime = next(check["downtime_hours"] for check in checks if check["code"] == "A")
            ready = row["grounded_at"] + downtime*3600
            if ready > before or self.app.va.airframe_has_booking(con, row["reg"]):
                continue
            if con.execute("""SELECT 1 FROM soc_rotation_instance
                WHERE asset=? AND status IN ('active','review') LIMIT 1""", (row["asset_id"],)).fetchone():
                continue
            clock(ready)
            self.app.va.clear_item(row["writeup"], "Isolated replay scheduled A-check completion", by="CAL")
            status = con.execute("SELECT status FROM airframes WHERE asset_id=?", (row["asset_id"],)).fetchone()[0]
            self.maintenance_returns.append(dict(tail=row["reg"], started=row["grounded_at"], completed=ready,
                                                 downtime_hours=downtime, status=status))

    def stock(self, original, *, capture=False, matched=None):
        def tick(con, routes, fleet, pilot, settings, now=None, **kwargs):
            if matched is None:
                out = original(con, routes, fleet, pilot, settings, now=now, **kwargs)
                if capture:
                    orders = con.execute("""SELECT s.*,m.details AS receipt
                        FROM cargo_shipments s JOIN cargo_movements m ON m.shipment_id=s.id
                        WHERE m.event_type='ORDER_RECEIVED' AND m.event_time=? ORDER BY m.id""", (now,)).fetchall()
                    if orders:
                        self.intake[str(int(now))] = [dict(order) for order in orders]
                return out
            # Fix issued AWB receipts across the controlled pair. Keep physical
            # custody, expiry, booking, transport and settlement on their normal paths.
            if not con.in_transaction:
                con.execute("BEGIN IMMEDIATE")
            withdrawn = cargo_orders.withdraw_stale(con, now,
                intermediate_enabled=settings.get("cargo_intermediate_rollover_enabled", True) is True)
            batch = matched.get(str(int(now)), [])
            if batch:
                shipment_fields = {row["name"] for row in con.execute("PRAGMA table_info(cargo_shipments)")}
            for saved in batch:
                doc = dict(saved)
                receipt = doc.pop("receipt")
                if set(doc) != shipment_fields:
                    raise ValueError("The matched intake does not match the cargo shipment schema.")
                fields = tuple(doc)
                con.execute(f"INSERT INTO cargo_shipments ({','.join(fields)}) VALUES ({','.join('?' for _ in fields)})",
                            tuple(doc.values()))
                con.execute("""INSERT INTO cargo_movements
                    (shipment_id,event_key,event_type,event_time,to_station,pilot_id,status,details)
                    VALUES(?,?,'ORDER_RECEIVED',?,?,?,'AT_STATION',?)""",
                    (doc["id"], "order:"+doc["id"], now, doc["origin"], cargo_orders.ORDER_PILOT, receipt))
            out = dict(created=len(batch), withdrawn=withdrawn)
            cargo_orders._record_stock(con, now, True, out)
            return out
        return tick

    def observe(self, route, shipment, accepted):
        if route["origin"]["icao"] == "VHHH" and not shipment.get("non_commercial"):
            if cargo_demand.market_region(shipment["destination"]["icao"]) == "NA":
                self.generated["na_candidate_lbs"] += shipment["weight_lbs"]
                self.generated["na_admitted_lbs"] += shipment["weight_lbs"] if accepted else 0

    def overrides(self, original):
        shares = dict.fromkeys(cargo_markets.REGION_NAMES, 0) | {"NA": self.na_share}
        if self.na_share == 80:
            shares.update(EU=10, ME=5, SA=5)
        return original | {"VHHH": original["VHHH"] | dict(capacity_lbs=2_000_000, admission_pct=85,
            organic_export_enabled=True, organic_export_lbs_day=self.target, organic_export_distribution=shares,
            organic_export_gateways=["PANC", "KCVG", "KLAX"], reason="Isolated combined rotation replay")}

    def rotations(self, app, con, existing, at):
        return tuple(row for row in existing if self.scenario in ("A", "C", "F") or row[0] != "PAC7001")

    def operational(self, schedule, start, seed):
        return {
            when: [replace(row, operator="human") if self.scenario in ("C","F") and row.code in ("B77F","MD11F")
                   and row.route in {"PAC7001","PAC7014","PAC7008","PAC1469","PAC7009","PAC1470"} else row
                   for row in rows if row.tail != "CALTECH"]
            for when, rows in schedule.items()
        }

    def publish(self, con, start, end):
        self.start = start
        self.end = start+self.days*DAY
        app = self.app
        fleet = app.schedule_fleet()
        resolve = app.rotation_equipment(fleet)
        self.catalogue = {row["reg"]:row["location"] for row in con.execute(
            "SELECT reg,location FROM airframes WHERE type=? AND status='Available'", (B748,))}
        paths = SHIFTS[self.scenario]
        self.qualification_edits = sorted({key for path in paths for key in path
                                          if B748 not in app.ROUTES[key]["aircraft"]})
        if self.scenario == "G" and self.qualification_edits:
            raise ValueError("The published multi-market case requires catalogue-eligible aircraft on every leg.")
        for key in self.qualification_edits:
            app.ROUTES[key] = dict(app.ROUTES[key], aircraft=[*app.ROUTES[key]["aircraft"], B748])
        first = schedules.today(start)
        last = schedules.today(end)
        services = {}
        speed = {}
        for key in dict.fromkeys(key for path in paths for key in path):
            route = app.ROUTES[key]
            speed[key] = app.plan_estimate(route, B748, con=con)["fuel"]["est_block_min"]
            # F uses a dated KCVG service after the same reusable Basic trunk.
            timed = self.scenario == "F" and key == "PAC7008"
            number = 82000+len(services)
            service_id = f"{number:032x}"
            origin, destination = replay.market(route)
            leg = dict(origin=origin, destination=destination, route=key, block=speed[key], types=[B748])
            if timed:
                at = math.ceil((speed["PAC7001"]+90)/30)*30 if "PAC7001" in speed else 750
                leg["departure"] = f"{at//60:02d}:{at%60:02d}"
            terms = cal.definition(dict(name=route["title"], namespace="CAL", scheduling_model="advanced" if timed else "basic",
                start=first.isoformat(), validity="indefinite", basis="utc", legs=[leg], aircraft_assignment="restricted",
                numbers={str(day):number for day in range(7)} if timed else {"basic":number}), app.AIRPORTS, app.ROUTES, fleet, set())
            release = dict(eligible=[[B748]], zones={}, legacy={k: route[k] for k in schedule_basic.LEGACY_FIELDS if k in route})
            con.execute("INSERT INTO soc_service VALUES(?,2,NULL,?,'CAL')", (service_id, start))
            con.execute("""INSERT INTO soc_revision VALUES(?,1,?,'','published',?,?,'CAL',?,'Isolated simulation')""",
                        (service_id, terms["start"], schedules.encode(terms), schedules.encode(release), start))
            if timed:
                sectors, errors = cal.calendar(terms, {}, [[B748]], first=first, last=last)
                if errors:
                    raise ValueError(errors)
                schedules._apply_sectors(con, [(None, dict(row, service=service_id, rev=1, state="planned",
                    id=f"{service_id}:{row['service_day']}:1")) for row in sectors])
            services[key] = service_id
        for index, path in enumerate(paths):
            cycle_min = sum(speed[key]+(90 if n == 0 or n == len(path)-1 else 120)
                            for n,key in enumerate(path))
            tails = max(1, math.ceil(cycle_min/1440))
            turn = [0, 90, *([120] * (len(path)-2))]
            for j in range(tails):
                self.tails[f"ORT{index}{j}"] = (B748, "VHHH")
            for at in range(0, self.days, cal.ROTATION_DAYS):
                begin = first+at*cal.DAY
                finish = first+min(self.days-1, at+cal.ROTATION_DAYS-1)*cal.DAY
                identity = f"otto-replay-{index}-{at}"
                cumulative = index*30
                references = []
                for n, key in enumerate(path):
                    cumulative += turn[n]
                    references.append(dict(service=services[key], leg=1, offset=cumulative//1440, turn=turn[n],
                                           stop="technical" if n == 0 and self.scenario != "unload" else "commercial"))
                    cumulative += speed[key]
                terms = schedules.rotation_terms(con, dict(name=f"VHHH corridor {path[1]}", start=begin.isoformat(),
                    end=finish.isoformat(), weekdays=list(range(7)), aircraft=B748, tail="", legs=references),
                    fleet, operational=True)
                validation = rotations.report(con, terms, fleet, resolve)
                if validation["warnings"]:
                    raise ValueError(validation["warnings"])
                terms["status"] = "published"
                con.execute("INSERT INTO soc_rotation VALUES(?,1,?,'CAL',?)", (identity, schedules.encode(terms), start))
                schedules.audit(con, None, "CAL", start, "rotation_publish", dict(id=identity, version=1))
                for day in cal.dates(begin, finish):
                    ordinal = (day-first).days
                    plan = rotations.read_opportunity(con, f"{identity}:{day}", fleet, resolve)
                    launch = plan["sectors"][0]["dep"]
                    when = int(datetime.combine(day, datetime.min.time(), timezone.utc).timestamp()) + index*1800
                    # Authorize at the scheduled block out, or at the Basic duty's daily launch time.
                    self.launches[launch if launch is not None else when].append((plan, f"ORT{index}{ordinal%tails}"))
        schedules.changed(con)
        con.execute("UPDATE otto_policy SET enabled=1,maximum=24 WHERE id=1")

    def advance(self, con, clock, before):
        while True:
            at = con.execute(f"""SELECT MIN(at) FROM (
                SELECT MIN(next_at) at FROM otto_flights WHERE {otto.ACTIVE} AND source_id IN
                    (SELECT f.source_id FROM otto_flights f JOIN otto_rotation_dispatch j ON j.flight=f.id)
                UNION ALL SELECT MIN(next_at) FROM otto_rotation_dispatch WHERE status='ground')""").fetchone()[0]
            launch_time = min((time for time in self.launches if time not in self.authorized_times and time < before), default=None)
            if launch_time is not None and (at is None or launch_time < at):
                clock(launch_time)
                self.launch(con, launch_time)
                continue
            if at is None or at >= before:
                break
            clock(at)
            import time
            started = time.perf_counter()
            result = otto.advance(self.app.db, LOGGER, clock=lambda:at, context=vars(self.app))
            if result == (0, 0):
                raise RuntimeError("The real Otto worker did not process a due event.")
            self.measures.append(time.perf_counter()-started)
        self.complete_base_checks(con, clock, before)

    def launch(self, con, now):
        if now not in self.launches or now in self.authorized_times:
            return
        self.authorized_times.add(now)
        with con:
            for plan, tail in self.launches[now]:
                body = dict(rotation=plan["id"], registration=tail, confirmed=True, request_key=plan["id"],
                            planning_method="estimated")
                try:
                    con.execute("SAVEPOINT corridor_launch")
                    # Capture eligible inventory with its commercial origin and final
                    # destination immediately before the reviewed release.
                    mission = self.app.rotation_mission(con, rotations.PREFIX+plan["id"]+":0", now, "OTTO:CAL")
                    exclusions = []
                    options = cargo_network.transfer_options(con, "VHHH", mission["destination"]["icao"],
                        self.app.scheduled_connectivity(con), now=now, mission=mission, release_fields=True, blocked=exclusions)
                    excluded = {item["awb"]:item["reason"] for item in exclusions}
                    unload = mission["soc_rotation"]["unload"]
                    accepted = set()
                    for item in options:
                        if cargo_network.automatic_progress(item, "VHHH", unload):
                            accepted.add(item["id"])
                        else:
                            excluded[item["awb"]] = "The inferred connection does not advance the AWB from its current station."
                    waiting = cargo_network.waiting_transfers(con, "VHHH", now)
                    reasons = [dict(awb=item["awb"], origin=item["origin"], final=item["destination"],
                                    pounds=item["gross_weight_lbs"], eligible=item["id"] in accepted,
                                    reason=excluded.get(item["awb"]))
                               for item in waiting]
                    body["review"] = otto_rotations.review(con, vars(self.app), body, "CAL", now)[3]
                    otto_rotations.dispatch(con, vars(self.app), body, "CAL", now)
                    self.attempts.append(dict(instance=plan["id"], at=now, tail=tail, eligibility=reasons))
                except ValueError as exc:
                    con.execute("ROLLBACK TO corridor_launch")
                    self.missed[plan["id"]] = str(exc)
                finally:
                    con.execute("RELEASE corridor_launch")

    def result(self, con, flights, start, end):
        sectors = []
        for row in con.execute("""SELECT f.*,e.instance,e.sector FROM soc_rotation_automated_execution e
            JOIN otto_flights f ON f.id=e.operation ORDER BY f.out_at,f.id"""):
            detail = json.loads(row["detail"])
            dispatch = detail["booking"]["dispatch"]
            manifest = dispatch["shipments"]
            recorded = json.loads(row["settlement"])
            operation = "OTTO:"+row["id"]
            cents = con.execute("""SELECT COALESCE(SUM(amount_cents),0) FROM cargo_commercial_effects
                WHERE operation=? AND voided_at IS NULL""", (operation,)).fetchone()[0]
            assert cents == (recorded.get("cargo_revenue") or {}).get("revenue_cents", 0)
            allocated = economics.expense_view(recorded, row["block_min"],
                incomplete=bool((recorded.get("cargo_revenue") or {}).get("unresolved_awbs")))
            sectors.append(dict(id=row["id"], instance=row["instance"], sector=row["sector"], tail=row["registration"],
                origin=row["dep"], destination=row["arr"], departed=row["departed_at"], arrived=row["arrived_at"],
                block_min=row["block_min"], revenue=row["revenue"], cost=row["cost"], cents=cents,
                contribution=row["revenue"]-row["cost"], costs=recorded["costs"], payload=row["payload_lbs"],
                allocated=allocated["fully_allocated_contribution"],
                reconciliation=detail["payload_reconciliation"], award=[line["awb"] for line in manifest],
                packing=replay.buildup_metrics(dispatch), room_lbs=detail["room_lbs"], distance_nm=detail["distance_nm"],
                volume_m3=detail.get("loadsheet_figures", {}).get("volume_m3")))
        reached = defaultdict(list)
        by_sector = {row["id"]:row for row in sectors}
        trace = {}
        for row in con.execute("""SELECT s.awb,s.origin,s.destination,s.gross_weight_lbs,s.status,s.created_at,s.data,
            m.id,m.event_type,m.event_time,m.from_station,m.to_station,m.pirep_id,m.status AS movement_status,m.details
            FROM cargo_shipments s JOIN cargo_movements m ON m.shipment_id=s.id WHERE
            (s.origin='VHHH' AND s.booking_key LIKE 'ORDER:%' AND s.created_at>=? AND s.created_at<?)
            OR s.id IN (SELECT shipment_id FROM cargo_movements WHERE json_extract(details,'$.soc_rotation') IS NOT NULL)
            ORDER BY s.awb,m.id""", (start, self.end)):
            data, info = json.loads(row["data"]), json.loads(row["details"] or "{}")
            if data.get("non_commercial"):
                continue
            item = trace.setdefault(row["awb"], dict(origin=row["origin"], final=row["destination"],
                pounds=row["gross_weight_lbs"], created=row["created_at"], status=row["status"],
                supplemental=bool(data.get("organic_export_path")), planned=data.get("organic_export_path") or data.get("connection"),
                deadline=data.get("deadline"),
                events=[]))
            item["events"].append(dict(event=row["event_type"], time=row["event_time"], dep=row["from_station"],
                arr=row["to_station"], status=row["movement_status"], flight=info.get("otto_id"), pirep=row["pirep_id"],
                retained=info.get("retained_aboard", False), registration=info.get("registration")))
        flow = Counter()
        endpoint = defaultdict(Counter)
        daily_intake = defaultdict(lambda: defaultdict(Counter))
        all_destinations = defaultdict(Counter)
        for item in trace.values():
            if item["origin"] != "VHHH" or not start <= item["created"] < self.end:
                continue
            final, weight = item["final"], item["pounds"]
            day = schedules.today(item["created"]).isoformat()
            intake = daily_intake[day][final]
            kind = "strategic" if item["supplemental"] else "ordinary"
            intake.update({kind+"_lbs": weight, kind+"_awbs": 1})
            balance = all_destinations[final]
            balance["admitted_lbs"] += weight
            outcome = ("delivered" if item["status"].startswith("DELIVERED") else
                       "expired" if item["status"] == "WITHDRAWN" else "remaining")
            balance[outcome+"_lbs"] += weight
            arrivals = [event for event in item["events"] if event["event"] == "FLIGHT_ARRIVAL"]
            if any(event["dep"] == "VHHH" for event in arrivals):
                balance["collected_lbs"] += weight
            if final != "PANC":
                stops = [event for event in arrivals if event["arr"] == "PANC"]
                if any(event["retained"] for event in stops):
                    balance["panc_through_lbs"] += weight
                elif stops:
                    balance["panc_warehouse_lbs"] += weight
        for balance in all_destinations.values():
            assert balance["admitted_lbs"] == sum(balance[key+"_lbs"] for key in ("delivered", "expired", "remaining"))
        for awb, item in trace.items():
            weight = item["pounds"]
            native = item["origin"] == "VHHH" and start <= item["created"] < self.end and cargo_demand.market_region(item["final"])=="NA"
            if not native:
                if item["origin"] != "VHHH" and any(e["flight"] in by_sector for e in item["events"]):
                    flow["other_origin_unique_lbs"] += weight
                continue
            keys = ["admitted"]
            if item["status"].startswith("DELIVERED"):
                keys.append("delivered")
            elif item["status"] == "WITHDRAWN":
                keys.append("expired")
            else:
                keys.append("open")
            for event in item["events"]:
                flight = by_sector.get(event["flight"])
                if event["retained"]:
                    keys.append("retained")
                    assert not event["status"].startswith("DELIVERED")
                    reached[awb].append(flight["tail"])
                if flight and flight["origin"]=="VHHH":
                    keys.append("collected")
                if flight and flight["origin"]=="PANC" and event["flight"] and awb in reached:
                    assert flight["tail"] in reached[awb]
                    keys.append("continued")
                if flight and event["status"].startswith("DELIVERED"):
                    keys.append("delivered_by_dedicated")
            for key in set(keys):
                flow[key+"_lbs"] += weight
                endpoint[item["final"]][key+"_lbs"] += weight
        assert flow["admitted_lbs"] == sum(flow[name+"_lbs"] for name in ("delivered", "expired", "open"))
        options_by_awb = defaultdict(list)
        for attempt in self.attempts:
            for option in attempt["eligibility"]:
                options_by_awb[option["awb"]].append(option["eligible"])
        connections = Counter()
        panc_network = defaultdict(list)
        for sector in sectors:
            if sector["origin"] == "PANC":
                panc_network[sector["destination"]].append((sector["departed"], sector["arrived"]))
        for flight in flights:
            if flight["origin"] == "PANC":
                panc_network[flight["destination"]].append((flight["time"], flight["arrived_at"]))
        for awb, item in trace.items():
            weight = item["pounds"]
            if item["origin"] != "VHHH":
                continue
            if options_by_awb[awb]:
                flow["offered_eligible_lbs" if any(options_by_awb[awb]) else "offered_ineligible_lbs"] += weight
            events = item["events"]
            unload = next((e for e in events if e["arr"] == "PANC" and e["event"] == "FLIGHT_ARRIVAL"
                           and e["status"] == "AT_STATION" and not e["retained"]), None)
            if not unload:
                continue
            windows = panc_network[item["final"]]
            if item["status"].startswith("DELIVERED"):
                key = "pool_delivered" if any(e["dep"] == "PANC" and (e["flight"] or e["pirep"])
                                              and e["status"].startswith("DELIVERED") for e in events) else "delivered_via_other_path"
            elif item["deadline"] and any(out >= unload["time"] and arrive <= item["deadline"] for out,arrive in windows):
                key = "timely_window_without_final_delivery"
            elif item["deadline"]:
                key = "no_timely_direct_window"
            else:
                key = "no_deadline"
            connections[key+"_lbs"] += weight
        outbound = [r for r in sectors if r["origin"]=="VHHH"]
        daily = Counter(schedules.today(f["departed"]).isoformat() for f in outbound)
        jobs = [dict(row) for row in con.execute("""SELECT j.instance,j.status,j.issue,j.sector,j.next_at,f.status AS flight_state,
            f.issue AS flight_issue FROM otto_rotation_dispatch j LEFT JOIN otto_flights f ON f.id=j.flight ORDER BY j.instance""")]
        window = [datetime.fromtimestamp(at, timezone.utc) for at in (start,end)]
        finance = finance_reporting.summary(con, Period(*window,window[-1],"Isolated combined rotation replay"),
                                            None, economics.DEFAULT_START_CAPITAL, end)
        assert not finance["treasury"]["bridge_difference"]
        cargo = cargo_accounting(con, start, self.end)
        assert sum(row["cents"] for row in cargo["recognized_yields"]) == sum(s["cents"] for s in sectors)
        return dict(scenario=self.scenario, seed=self.seed, days=self.days, target_airport=self.target,
            maintenance_returns=self.maintenance_returns,
            cargo_accounting=cargo,
            warehouse_reconciliation=warehouse_reconciliation(con, AUDIT_STATIONS, end, settings=self.app.settings()),
            daily_intake=daily_intake, all_destination_balance=all_destinations,
            target_na=self.target*self.na_share/100, checked_in_available_b748=self.catalogue,
            isolated_equipment_overrides=self.qualification_edits, planned_tails=sorted(self.tails), daily=daily,
            daily_missed=sum(len(items) for items in self.launches.values())-len(outbound),
            release_holds=self.missed, jobs=jobs, flow=flow, tendered=self.generated, by_endpoint=endpoint,
            connection_windows=connections, sectors=sectors, awbs=trace, release_eligibility=self.attempts,
            network=replay.rollup(flights),
            network_by_aircraft={code: replay.rollup([f for f in flights if f["code"] == code])
                                 for code in sorted({f["code"] for f in flights})},
            network_by_operator={operator: replay.rollup([f for f in flights if f["operator"] == operator])
                                 for operator in sorted({f["operator"] for f in flights})},
            db_bytes=con.execute("PRAGMA page_count").fetchone()[0] *
                con.execute("PRAGMA page_size").fetchone()[0],
            worker_ms=dict(calls=len(self.measures), median=round(sorted(self.measures)[len(self.measures)//2]*1000, 2)
                           if self.measures else None, total=round(sum(self.measures)*1000, 2)),
            contribution=sum(s["contribution"] for s in sectors), revenue=sum(s["revenue"] for s in sectors),
            cost=sum(s["cost"] for s in sectors), reconciled_awb_cents=sum(s["cents"] for s in sectors),
            treasury=finance["treasury"],
            fleet_cash=con.execute("SELECT COALESCE(SUM(amount),0) FROM company_ledger WHERE kind='lease'").fetchone()[0])


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", choices=SHIFTS, required=True)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--days", type=int, choices=range(1,91), required=True)
    parser.add_argument("--target", type=int, choices=(15000,50000,100000,120000,150000,200000,300000), default=150000)
    parser.add_argument("--na-share", type=int, choices=(80,100), default=100)
    parser.add_argument("--full-network", action="store_true")
    parser.add_argument("--catalogue", action="store_true", help="Use every eligible published Basic catalogue service.")
    parser.add_argument("--basic-only", action="store_true", help="Publish the background catalogue without dated departures.")
    parser.add_argument("--return-to-service", action="store_true",
                        help="Complete due A-checks at the isolated VHHH base after the catalogue downtime.")
    parser.add_argument("--priority", choices=PRIORITIES, default="candidate", help="Replay-only automatic load ordering.")
    parser.add_argument("--packing", choices=uld_load.MODES, default="combined")
    parser.add_argument("--output", type=Path, required=True)
    admissions = parser.add_mutually_exclusive_group()
    admissions.add_argument("--capture-admissions", type=Path)
    admissions.add_argument("--matched-admissions", type=Path)
    args = parser.parse_args()
    revised = args.priority != "upstream"
    if args.basic_only and args.scenario == "F":
        parser.error("Scenario F requires a dated departure.")
    if args.output.exists() or args.capture_admissions and args.capture_admissions.exists():
        parser.error("Choose fresh output files.")
    meta = dict(seed=args.seed, days=args.days, target=args.target, na_share=args.na_share, full_network=args.full_network)
    if args.basic_only or args.catalogue:
        meta.update(basic_only=args.basic_only, catalogue=args.catalogue)
    if args.return_to_service:
        meta["return_to_service"] = True
    matched = None
    if args.matched_admissions:
        with gzip.open(args.matched_admissions, "rt") as stream:
            matched = json.load(stream)
        if matched["input"] != meta:
            parser.error("The controlled intake must match the seed, measure, target and background network.")
    uld_load.mode.set(args.packing)  # Process-local replay only.
    with TemporaryDirectory(prefix="otto-rot-replay-") as directory, redirect_stdout(sys.stderr):
        os.environ.update(PAC_DATA_DIR=directory, PAC_STAGING="1")
        import app
        trial = Corridor(app, args.scenario, args.days, args.target, args.na_share, args.seed,
                         return_to_service=args.return_to_service)
        inputs = json.loads(replay.INPUT.read_text())
        randomizer = SimpleNamespace(Random=lambda key: random.Random(f"{args.seed}|{key}"))
        policy = (patch.dict(app.DEFAULT_SETTINGS, {cargo_supply.ALLOCATION_SETTING: True,
                                                      cargo_network.DISPATCH_SETTING: True})
                  if revised else nullcontext())
        ranking = (patch.object(cargo_network, "release_priority", comparison_priority(args.priority))
                   if revised else nullcontext())
        with policy, ranking, patch.object(cargo_management, "MAX_ORGANIC_EXPORT_LBS_DAY", max(300000,args.target)), \
             patch.object(cargo_orders, "random", randomizer), \
             patch.object(cargo_orders, "tick", trial.stock(cargo_orders.tick, capture=bool(args.capture_admissions),
                                                          matched=matched["orders"] if matched else None)), \
             patch.object(otto_rotations, "uuid4", seeded_uuid(f"{args.seed}|rotation").uuid4):
            result = replay.simulate(app, inputs, "balanced", "D", args.seed, 0, args.days+2, 0,
                roster_scope=("catalogue-basic" if args.basic_only else "catalogue" if args.catalogue else
                              "broad" if args.full_network else "representative"),
                export_trial=trial, autonomy=trial)
    summary = result["strategic_export"]
    summary["fixture"] = meta
    summary["loading_priority"] = args.priority
    summary["packing"] = args.packing
    summary["matched_admissions"] = bool(matched)
    if args.capture_admissions:
        with gzip.open(args.capture_admissions, "xt") as stream:
            json.dump(dict(input=meta, orders=trial.intake), stream, sort_keys=True, allow_nan=False)
    with args.output.open("x") as stream:
        json.dump(summary, stream, sort_keys=True, allow_nan=False)
        stream.write("\n")


if __name__ == "__main__":
    main()
