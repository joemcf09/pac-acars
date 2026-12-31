"""Read-only warehouse allocation followed by authoritative, atomic intake."""
from collections import Counter
from contextlib import closing
from dataclasses import dataclass, field
import math
import os
from random import Random
import sqlite3
import time

import cargo_daily
import cargo_management
import cargo_orders
import cargo_retention
import cargo_tariffs
import warehouses
import warehouse_pressure

WRITER_BUDGET = 7.5
RETRIES = 3


class StalePlan(Exception):
    """Conditions used to prepare this window changed before admission."""


class WriterBudget(Exception):
    """The writer will roll the entire window back before retrying."""


def enabled(rules):
    return cargo_daily.enabled(rules) and os.environ.get("PAC_CARGO_ADMISSION") == "planned"


@dataclass
class Allocation:
    """Physical stock and the ordinary admissions projected onto it."""
    occupancy: dict
    opening: dict
    strategic: list = field(default_factory=list)
    ordinary_credits: Counter = field(default_factory=Counter)
    ordinary_queue: Counter = field(default_factory=Counter)

    def add_ordinary(self, origin, data):
        final = data["destination"]["icao"]
        weight = data["weight_lbs"]
        count, pounds = self.occupancy.get(origin, (0, 0))
        self.occupancy[origin] = count + 1, pounds + weight
        self.ordinary_queue[origin, data.get("connection") or data.get("truck_from") or final] += weight
        if not any(data.get(key) for key in ("non_commercial", "customer_ref", "season", "manual_stock", "organic_export_path")):
            self.ordinary_credits[origin, final] += weight


def proportional(ordinary, strategic, capacity):
    """Divide whole pounds, assigning the fractional remainder to the larger fraction."""
    total = ordinary + strategic
    if total <= capacity:
        return ordinary, strategic
    if capacity <= 0:
        return 0, 0
    exact = capacity * ordinary / total
    ordinary_share = math.floor(exact + .5)
    return ordinary_share, capacity - ordinary_share


def fit(tenders, remaining):
    """Take whole AWBs in stable tender order, skipping any too large for the budget."""
    accepted, held = [], []
    for tender in tenders:
        weight = tender[0]["weight_lbs"]
        if weight <= remaining:
            accepted.append(tender)
            remaining -= weight
        else:
            held.append(tender)
    return accepted, held, remaining


def work_with_tenders(row, tenders, held):
    market, ready, committed, allowance, _, attempts, rejects, reason = row
    return (market, ready, committed, allowance, tenders, attempts, rejects,
            "Proportional warehouse allocation" if held else reason)


def allocate(con, markets, routes, fleet, pilot, rules, config, cycle, payload_limit, graph, occupancy):
    """Allocate a single shared physical budget before committing either source."""
    ordinary_requirements = Counter()
    rows, queued = (cargo_daily.plan_batch(con, markets, routes, fleet, pilot, rules, config, cycle,
                                         snapshot=occupancy, requirements=ordinary_requirements)
            if rules.get(cargo_daily.ORDINARY, True) else ([], 0))

    def strategy_for(plan, *, requirements_only=False):
        return cargo_orders.unified_stock(con, routes, fleet, pilot, config, {},
            Random(f"orders|{cycle // cargo_orders.TICK_S}"), cycle, payload_limit, {}, settings=rules,
            daily_markets=markets, daily_network=graph, admission_plan=plan, requirements_only=requirements_only)

    def project(batch, shared_opening):
        plan = Allocation(dict(occupancy), shared_opening)
        for market, _, _, _, tenders, *_ in batch:
            for data, _ in tenders:
                plan.add_ordinary(market.origin, data)
        return plan

    opening_strategy = strategy_for(project([], {}), requirements_only=True)
    curve = warehouse_pressure.active_curve(config)
    reports, ordinary_budget = {}, {}
    for origin, report in opening_strategy.get("strategic_allowances", {}).items():
        capacity = max(0, math.floor(warehouses.native_ceiling(origin, config, curve)
                                    - occupancy.get(origin, (0, 0))[1]))
        ordinary, strategic = ordinary_requirements[origin], report["eligible_requirement_lbs"]
        ordinary_share, strategic_share = proportional(ordinary, strategic, capacity)
        if strategic and ordinary + strategic > capacity:
            ordinary_budget[origin] = ordinary_share
        reports[origin] = dict(capacity_lbs=capacity, ordinary_requirement_lbs=ordinary,
            strategic_requirement_lbs=strategic, ordinary_initial_lbs=ordinary_share,
            strategic_initial_lbs=strategic_share)

    initial, held = [], {}
    for index, row in enumerate(rows):
        origin = row[0].origin
        if origin not in ordinary_budget:
            initial.append(row)
            continue
        selected, deferred, ordinary_budget[origin] = fit(row[4], ordinary_budget[origin])
        initial.append(work_with_tenders(row, selected, deferred))
        if deferred:
            held[index] = deferred

    shared_opening = {origin: occupancy.get(origin, (0, 0)) for origin in ordinary_budget}
    plan = project(initial, shared_opening)
    strategy = strategy_for(plan)
    initial_pounds = Counter({origin: plan.occupancy.get(origin, (0, 0))[1] - occupancy.get(origin, (0, 0))[1]
                              for origin in reports})
    strategic_pounds = Counter()
    for data, _ in plan.strategic:
        strategic_pounds[data["origin"]["icao"]] += data["weight_lbs"]
    # Strategic tenders were constrained by the actual first pass. Give their
    # unused room back to ordinary AWBs, then recompute floors and network
    # pressure against the exact whole ordinary tenders that will be committed.
    remaining = {origin: report["capacity_lbs"] - initial_pounds[origin] - strategic_pounds[origin]
                 for origin, report in reports.items()}
    final = list(initial)
    released = Counter()
    for index, tenders in held.items():
        row = final[index]
        origin = row[0].origin
        more, still_held, remaining[origin] = fit(tenders, remaining[origin])
        released[origin] += sum(data["weight_lbs"] for data, _ in more)
        if more:
            final[index] = work_with_tenders(rows[index], row[4] + more, still_held)
    if any(released.values()):
        plan = project(final, shared_opening)
        strategy = strategy_for(plan)

    actual_strategic = Counter()
    for data, _ in plan.strategic:
        actual_strategic[data["origin"]["icao"]] += data["weight_lbs"]
    for origin, report in reports.items():
        ordinary = initial_pounds[origin] + released[origin]
        strategic = actual_strategic[origin]
        report.update(ordinary_first_pass_lbs=initial_pounds[origin], ordinary_admitted_lbs=ordinary,
                      strategic_admitted_lbs=strategic, ordinary_released_capacity_lbs=released[origin],
                      strategic_released_capacity_lbs=max(0, strategic - report["strategic_initial_lbs"]),
                      ordinary_unused_initial_lbs=max(0, report["ordinary_initial_lbs"] - initial_pounds[origin]),
                      strategic_unused_initial_lbs=max(0, report["strategic_initial_lbs"] - strategic),
                      unfilled_capacity_lbs=max(0, report["capacity_lbs"] - ordinary - strategic))
    strategy["proportional_allowances"] = reports
    return (final, queued), plan, strategy


def execute_window(runtime, con, settings, now, progress):
    cycle = int(now // cargo_orders.TICK_S) * cargo_orders.TICK_S
    version = con.execute("PRAGMA data_version").fetchone()[0]
    identity = runtime.database_identity(runtime.DB_PATH)
    fleet_stamp = runtime._fleet_file_stamp()
    started, cpu = time.perf_counter(), time.thread_time()
    con.execute("BEGIN")
    if not cargo_orders.due(con, now, unified=True):
        con.rollback()
        return {"created": 0, "withdrawn": 0}
    config, config_revision, _ = cargo_management.current(con, settings, cargo_orders.policy(settings))
    publication = cargo_daily.publication_revision(con)
    progress("planning", cycle)
    occupancy = warehouses.admission_inventory(con)
    routes = runtime.daily_stock_routes(con, cycle, settings, identity)
    cargo_orders.learn(routes)
    fleet = runtime.programme_fleet()
    payload = runtime.daily_stock_payload(con, fleet_snapshot=fleet)
    markets = cargo_daily.build(con, routes, fleet, config, cycle, payload)
    graph = runtime.daily_export_graph(routes, settings, config)
    if graph is not None:
        cargo_orders.accounts.refresh(con, cycle)
    pilot = {"id": cargo_orders.ORDER_PILOT, "name": "PAC Operations", "rank": "Dispatch"}
    work, plan, strategic = allocate(con, markets, routes, fleet, pilot, settings, config, cycle,
                                     payload, graph, occupancy)
    intermediate = settings.get("cargo_intermediate_rollover_enabled", True) is True
    expiry = sorted(row["id"] for row, _, _, disposition in cargo_orders.rollover_candidates(con, cycle)
                    if disposition == "origin" or disposition == "intermediate" and intermediate)
    con.rollback()
    progress("admission", cycle)
    waiting_at = time.perf_counter()
    con.execute("BEGIN IMMEDIATE")
    writer = time.perf_counter()
    current = runtime.settings()
    if (current != settings or con.execute("PRAGMA data_version").fetchone()[0] != version
            or runtime.database_identity(runtime.DB_PATH) != identity or runtime._fleet_file_stamp() != fleet_stamp
            or int(time.time() // cargo_orders.TICK_S) * cargo_orders.TICK_S != cycle
            or cargo_daily.publication_revision(con) != publication):
        raise StalePlan("Planning snapshot changed")
    if not cargo_orders.due(con, now, unified=True):
        con.rollback()
        return {"created": 0, "withdrawn": 0}

    def check_writer():
        if time.perf_counter() - writer >= WRITER_BUDGET:
            raise WriterBudget("Atomic admission exceeded its writer budget")

    daily = cargo_daily.replenish(con, markets, routes, fleet, pilot, settings, config, cycle,
                                  work=work, snapshot=occupancy, check_writer=check_writer)
    if daily["created"] != sum(len(row[4]) for row in work[0]):
        raise StalePlan("Committed ordinary intake differs from its strategic credits")
    actual = (warehouses.admission_inventory(con) if plan.strategic else {})
    curve = warehouse_pressure.active_curve(config)
    for data, receipt in plan.strategic:
        check_writer()
        origin = data["origin"]["icao"]
        count, pounds = actual.get(origin, (0, 0))
        weight = data["weight_lbs"]
        if pounds + weight > warehouses.native_ceiling(origin, config, curve):
            raise StalePlan("Strategic admission no longer fits the planned warehouse")
        cargo_orders.receive_order(con, origin, data, receipt, cycle, revised_tariff=cargo_tariffs.enabled(settings))
        actual[origin] = count + 1, pounds + weight
    withdrawn = cargo_orders.withdraw_stale(con, cycle, intermediate_enabled=intermediate,
                                            shipment_ids=expiry, check_writer=check_writer)
    result = dict(strategic, created=daily["created"] + len(plan.strategic), withdrawn=withdrawn,
                  ordinary_admitted=daily["created"], strategic_admitted=len(plan.strategic),
                  ordinary_admitted_lbs=sum(data["weight_lbs"] for row in work[0] for data, _ in row[4]),
                  strategic_admitted_lbs=sum(data["weight_lbs"] for data, _ in plan.strategic),
                  daily_markets_visited=daily["markets_visited"], daily_markets_budget_deferred=0,
                  snapshot_revision=version, cycle=cycle, publication_revision=publication,
                  configuration_revision=config_revision)
    if settings.get(cargo_retention.SETTING) is True:
        result["retention"] = cargo_retention.advance(con, cycle)
    check_writer()
    cargo_orders._record_stock(con, cycle, True, result)
    con.commit()
    result.update(writer_ms=(time.perf_counter()-writer)*1000,
                  writer_wait_ms=(writer-waiting_at)*1000,
                  worker_ms=(time.perf_counter()-started)*1000, worker_cpu_ms=(time.thread_time()-cpu)*1000)
    return result


def stock(runtime, progress=lambda *_: None):
    for retry in range(RETRIES):
        rules = runtime.settings()
        if not enabled(rules):
            return {"created": 0, "withdrawn": 0}
        try:
            with closing(runtime.db()) as con, con:
                con.execute("PRAGMA busy_timeout=150")
                return execute_window(runtime, con, rules, time.time(), progress)
        except StalePlan:
            pass
        except sqlite3.OperationalError as exc:
            if getattr(exc, "sqlite_errorcode", 0) & 255 not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                raise
        progress("retry", None)
        if retry + 1 < RETRIES:
            time.sleep(.15 * (retry+1))
    raise StalePlan("Stocking snapshot changed on all attempts")
