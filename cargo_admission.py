"""Read-only warehouse allocation followed by authoritative, atomic intake."""
from collections import Counter, defaultdict
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
import json
import math
import os
from random import Random
import sqlite3
import time

import cargo_daily
import cargo_management
import cargo_network
import cargo_orders
import cargo_retention
import cargo_tariffs
import warehouses
import warehouse_pressure

WRITER_BUDGET = 7.5
RETRIES = 3
BATCH_AWBS = 160
BATCH_MARKETS = 100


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
    dependencies: set = field(default_factory=set)
    shipper_rates: dict = field(default_factory=dict)

    def strategic_occupancy(self):
        dependencies = self.dependencies

        class Occupancy(dict):
            def get(self, key, default=None):
                dependencies.add(key)
                return super().get(key, default)

        return Occupancy(self.occupancy)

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


def allocate(con, markets, routes, fleet, pilot, rules, config, cycle, payload_limit, graph, occupancy,
             *, ordinary=None):
    """Allocate a single shared physical budget before committing either source."""
    if ordinary is None:
        ordinary_requirements = Counter()
        rows, queued = (cargo_daily.plan_batch(con, markets, routes, fleet, pilot, rules, config, cycle,
                                             snapshot=occupancy, requirements=ordinary_requirements)
                        if rules.get(cargo_daily.ORDINARY, True) else ([], 0))
    else:
        rows, queued, ordinary_requirements = ordinary
    dependencies, shipper_rates = set(), {}

    def strategy_for(plan, *, requirements_only=False):
        return cargo_orders.unified_stock(con, routes, fleet, pilot, config, {},
            Random(f"orders|{cycle // cargo_orders.TICK_S}"), cycle, payload_limit, {}, settings=rules,
            daily_markets=markets, daily_network=graph, admission_plan=plan, requirements_only=requirements_only)

    def project(batch, shared_opening):
        plan = Allocation(dict(occupancy), shared_opening, dependencies=dependencies, shipper_rates=shipper_rates)
        for market, _, _, _, tenders, *_ in batch:
            for data, _ in tenders:
                plan.add_ordinary(market.origin, data)
        return plan

    opening_strategy = strategy_for(project([], {}), requirements_only=True)
    reports, ordinary_budget = {}, {}
    for origin, report in opening_strategy.get("strategic_allowances", {}).items():
        curve = warehouse_pressure.active_curve(config, origin)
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


def migrate(con):
    # One row per committed batch. Stock, allowance, and progress are committed together.
    con.execute("""CREATE TABLE IF NOT EXISTS cargo_stock_batches (
        cycle INTEGER NOT NULL, batch INTEGER NOT NULL, origins TEXT NOT NULL,
        ordinary_awbs INTEGER NOT NULL, ordinary_lbs REAL NOT NULL, markets INTEGER NOT NULL,
        strategic TEXT, strategic_awbs INTEGER NOT NULL, strategic_lbs REAL NOT NULL,
        PRIMARY KEY(cycle,batch))""")


class ReadSet:
    """Read-only projection of the input rows used by a planning scope."""

    def __init__(self, con):
        self.con = con
        self.rows = {}
        self.projections = {}

    def execute(self, sql, args=()):
        lookup = (sql, tuple(sorted(args.items())) if isinstance(args, dict) else tuple(args))
        if lookup not in self.rows:
            self.rows[lookup] = args, self.con.execute(sql, args).fetchall()
        cursor = iter(self.rows[lookup][1])

        class Rows:
            def fetchone(self):
                return next(cursor, None)

            def fetchall(self):
                return list(cursor)

            def __iter__(self):
                return cursor

        return Rows()

    def observe(self, reader, key):
        if key not in self.projections:
            self.projections[key] = reader, reader(self.con, key)
        return self.projections[key][1]

    def matches(self, con):
        return (all(con.execute(sql, args).fetchall() == expected
                    for (sql, _), (args, expected) in self.rows.items())
                and all(reader(con, key) == expected for key, (reader, expected) in self.projections.items()))



@dataclass
class OriginWork:
    selected: list
    pounds: float
    inputs: ReadSet
    rows: dict
    requirement: Counter


@dataclass
class Window:
    cycle: int
    identity: tuple
    fleet_stamp: object
    settings: dict
    config: dict
    config_revision: str
    publication: tuple
    version: int
    shared_reads: ReadSet
    strategic_reads: ReadSet
    fleet: dict
    markets: dict
    routes: list
    pilot: dict
    occupancy: dict
    ordinary: dict
    rows: list
    strategy: dict
    allocation: Allocation
    expiry: list
    checkpoints: list
    completed: set
    strategic_done: bool
    reuses: int


def checkpoints(con, cycle):
    return con.execute("SELECT * FROM cargo_stock_batches WHERE cycle=? ORDER BY batch", (cycle,)).fetchall()


def common_config(config):
    return {key: value for key, value in config.items() if key != "overrides"}


def origin_config(config, selected):
    stations = {code for market, _ in selected for code in (market.origin, market.destination)}
    return {code: config["overrides"].get(code) for code in stations}


def prepare_window(runtime, con, settings, now, progress, previous, tracking=None):
    cycle = int(now // cargo_orders.TICK_S) * cargo_orders.TICK_S
    if tracking:
        tracking.reach("eligibility", cycle)
    identity = runtime.database_identity(runtime.DB_PATH)
    fleet_stamp = runtime._fleet_file_stamp()
    # Read before opening the snapshot. A commit at snapshot acquisition only
    # forces a comparison; it cannot cause a changed projection to be accepted.
    version = con.execute("PRAGMA data_version").fetchone()[0]
    con.execute("PRAGMA query_only=ON")
    try:
        con.execute("BEGIN")
        if not cargo_orders.due(con, now, unified=True):
            return None
        pending = con.execute("SELECT min(cycle) FROM cargo_stock_batches WHERE cycle>=? AND cycle<=?",
                              (cycle // cargo_daily.DAY * cargo_daily.DAY, cycle)).fetchone()[0]
        if pending is not None:
            cycle = pending
        saved = checkpoints(con, cycle)
        if tracking:
            tracking.reach("market_discovery", cycle)
            tracking.batches(saved)
        completed = {origin for row in saved for origin in json.loads(row["origins"])}
        strategic_done = any(row["strategic"] is not None for row in saved)
        config, revision, _ = cargo_management.runtime(con, settings, cargo_orders.policy(settings))
        publication = cargo_daily.publication_revision(con)
        progress("planning", cycle)
        shared = ReadSet(con)
        strategy_reads = ReadSet(con)
        occupancy = warehouses.admission_inventory(con)
        if (previous and previous.cycle == cycle and previous.settings == settings and previous.config == config
                and previous.identity == identity and previous.fleet_stamp == fleet_stamp
                and previous.publication == publication and previous.shared_reads.matches(con)):
            routes, fleet, markets = previous.routes, previous.fleet, previous.markets
            shared = previous.shared_reads
            # A fresh closure must read against this attempt's snapshot.
            payload = runtime.daily_stock_payload(shared, fleet_snapshot=fleet, observe_weight=shared.observe)
        else:
            routes = runtime.daily_stock_routes(shared, cycle, settings, identity)
            cargo_orders.learn(routes)
            fleet = runtime.programme_fleet()
            payload = runtime.daily_stock_payload(shared, fleet_snapshot=fleet, observe_weight=shared.observe)
            if tracking:
                tracking.reach("market_calculation", cycle)
            markets = cargo_daily.build(shared, routes, fleet, config, cycle, payload)
        if tracking:
            tracking.reach("ordinary_planning", cycle)
        graph = runtime.daily_export_graph(routes, settings, config)
        if graph is not None and not strategic_done:
            cargo_orders.accounts.refresh(con, cycle, prepared=True)
        pilot = {"id": cargo_orders.ORDER_PILOT, "name": "PAC Operations", "rank": "Dispatch"}
        selected = [(market, row) for market, row in cargo_daily.eligible_rows(con, markets, cycle // cargo_daily.DAY)
                    if market.origin not in completed] if settings.get(cargo_daily.ORDINARY, True) else []
        by_origin = defaultdict(list)
        for market, row in selected:
            by_origin[market.origin].append((market, row))
        ordinary, reuses = {}, 0
        requirements = Counter()
        reusable = (previous and previous.settings == settings and previous.cycle == cycle
                    and common_config(previous.config) == common_config(config))
        for origin, selected_rows in by_origin.items():
            if tracking:
                tracking.origin = origin
            pounds = occupancy.get(origin, (0, 0))[1]
            cached = previous.ordinary.get(origin) if reusable else None
            if (cached and cached.selected == selected_rows and cached.pounds == pounds
                    and origin_config(previous.config, selected_rows) == origin_config(config, selected_rows)
                    and previous.fleet == fleet and previous.routes == routes and cached.inputs.matches(con)):
                ordinary[origin] = cached
                reuses += 1
            else:
                inputs = ReadSet(con)
                inputs.execute("SELECT * FROM cargo_daily_markets WHERE period=? AND origin=? ORDER BY destination",
                               (cycle // cargo_daily.DAY, origin))
                requirement = Counter()
                rows, _ = cargo_daily.plan_batch(inputs, markets, routes, fleet, pilot, settings, config, cycle,
                                                  snapshot=occupancy, requirements=requirement, selected=selected_rows)
                ordinary[origin] = OriginWork(selected_rows, pounds, inputs,
                                               {row[0].destination: row for row in rows}, requirement)
            requirements.update(ordinary[origin].requirement)
        rows = [ordinary[m.origin].rows[m.destination] for m, _ in selected]
        if tracking:
            tracking.reach("strategic_planning", cycle)
        if strategic_done:
            work, allocation, strategy = (rows, len(rows)), Allocation(dict(occupancy), {}), {"stations_visited": 0}
        else:
            work, allocation, strategy = allocate(strategy_reads, markets, routes, fleet, pilot, settings, config, cycle,
                                                  payload, graph, occupancy, ordinary=(rows, len(rows), requirements))
        if allocation.shipper_rates:
            observed = allocation.shipper_rates
            strategy_reads.projections["shipper_retention"] = (
                lambda source, _: cargo_orders.accounts.retention_rates(source, cycle, observed), observed)
        expiry = sorted(row["id"] for row, _, _, disposition in cargo_orders.rollover_candidates(con, cycle)
                        if disposition == "origin" or disposition == "intermediate"
                        and settings.get("cargo_intermediate_rollover_enabled", True) is True)
        return Window(cycle, identity, fleet_stamp, settings, config, revision, publication, version, shared,
                      strategy_reads, fleet, markets, routes, pilot, occupancy, ordinary, work[0], strategy,
                      allocation, expiry, saved, completed, strategic_done, reuses)
    finally:
        con.rollback()
        con.execute("PRAGMA query_only=OFF")


def groups(plan):
    """Keep proportional sources and their shared queue/transfer inputs in one transaction."""
    by_origin = defaultdict(list)
    for row in plan.rows:
        by_origin[row[0].origin].append(row)
    shared = plan.allocation.dependencies
    if not plan.strategic_done and shared:
        yield set(by_origin) & shared, True
    origins, tenders, markets = set(), 0, 0
    for origin, rows in by_origin.items():
        if origin in shared:
            continue
        added = sum(len(row[4]) for row in rows)
        if origins and (tenders + added > BATCH_AWBS or markets + len(rows) > BATCH_MARKETS):
            yield origins, False
            origins, tenders, markets = set(), 0, 0
        origins.add(origin)
        tenders += added
        markets += len(rows)
    if origins:
        yield origins, False


def data_version(con):
    return con.execute("PRAGMA data_version").fetchone()[0]


@contextmanager
def writer(con, timings):
    waiting = time.perf_counter()
    with con:
        con.execute("BEGIN IMMEDIATE")
        acquired = time.perf_counter()
        deadline = acquired + WRITER_BUDGET

        def check():
            if time.perf_counter() >= deadline:
                raise WriterBudget("Stocking exceeded its writer budget")

        con.set_progress_handler(lambda: int(time.perf_counter() >= deadline), 1000)
        try:
            try:
                yield check
                check()
                commit = time.perf_counter()
                con.commit()
                timings["commit_ms"] += (time.perf_counter()-commit)*1000
            except sqlite3.OperationalError as exc:
                if getattr(exc, "sqlite_errorcode", None) == sqlite3.SQLITE_INTERRUPT:
                    raise WriterBudget("Stocking exceeded its writer budget") from exc
                raise
        finally:
            con.set_progress_handler(None, 0)
            timings["writer_wait_ms"] += (acquired-waiting)*1000
            elapsed = (time.perf_counter()-acquired)*1000
            timings["writer_ms"] = max(timings["writer_ms"], elapsed)
            timings["writer_total_ms"] += elapsed


def check_window(runtime, con, plan, batch):
    now = time.time()
    if (runtime.database_identity(runtime.DB_PATH) != plan.identity
            or runtime._fleet_file_stamp() != plan.fleet_stamp or runtime.settings() != plan.settings
            or int(now // cargo_daily.DAY) != plan.cycle // cargo_daily.DAY):
        raise StalePlan("Generation window, fleet or settings changed")
    if not cargo_orders.due(con, now, unified=True):
        raise StalePlan("The stocking window has already completed")
    if not batch and not plan.checkpoints and int(now // cargo_orders.TICK_S) * cargo_orders.TICK_S != plan.cycle:
        raise StalePlan("Generation window changed before the first batch")
    latest = con.execute("SELECT coalesce(max(batch)+1,0) FROM cargo_stock_batches WHERE cycle=?",
                         (plan.cycle,)).fetchone()[0]
    if latest != batch:
        raise StalePlan("Another stock process advanced the window")


def validate_group(con, plan, origins, strategic, cache, stats, version):
    if version == plan.version:
        return origins
    if cache.get("version") != version:
        config = cargo_management.runtime(con, plan.settings, cargo_orders.policy(plan.settings))[0]
        stats["dependency_reads"] += len(plan.shared_reads.rows) + len(plan.shared_reads.projections)
        if (common_config(config) != common_config(plan.config) or cargo_daily.publication_revision(con) != plan.publication
                or not plan.shared_reads.matches(con)):
            raise StalePlan("Commercial configuration or feasible schedule inputs changed")
        cache.update(version=version, config=config, occupancy=warehouses.admission_inventory(con))
    live = cache["occupancy"]
    scope = origins | plan.allocation.dependencies if strategic else origins
    changed = {origin for origin in scope if live.get(origin, (0, 0))[1] != plan.occupancy.get(origin, (0, 0))[1]}
    for origin in sorted(origins - changed):
        inputs = plan.ordinary[origin].inputs
        stats["dependency_reads"] += len(inputs.rows)
        selected = plan.ordinary[origin].selected
        if (origin_config(cache["config"], selected) != origin_config(plan.config, selected)
                or not inputs.matches(con)):
            changed.add(origin)
    if strategic:
        stats["dependency_reads"] += len(plan.strategic_reads.rows) + len(plan.strategic_reads.projections)
        if changed or cache["config"] != plan.config or not plan.strategic_reads.matches(con):
            return None
    return origins - changed


def apply_group(con, plan, origins, strategic, batch, check):
    rows = [row for row in plan.rows if row[0].origin in origins]
    exports = plan.allocation.strategic if strategic else []
    expected = sum(len(row[4]) for row in rows)
    awbs = cargo_network.reserve_awbs(con, expected + len(exports))
    daily = cargo_daily.replenish(con, plan.markets, plan.routes, plan.fleet, plan.pilot, plan.settings,
                                  plan.config, plan.cycle, work=(rows, len(rows)), snapshot=plan.occupancy,
                                  check_writer=check, awbs=awbs)
    if daily["created"] != expected:
        raise StalePlan("Authoritative ordinary admission bounds changed")
    # Scoped occupancy was checked before admission. Use actual accepted ordinary
    # weights to advance it, avoiding a second network-wide query under the writer.
    actual = {origin: plan.occupancy.get(origin, (0, 0))[1]
              for origin in plan.allocation.dependencies} if exports else {}
    for row in rows:
        origin = row[0].origin
        if origin in actual:
            actual[origin] += sum(data["weight_lbs"] for data, _ in row[4])
    limits = {}
    for data, receipt in exports:
        check()
        origin = data["origin"]["icao"]
        weight = data["weight_lbs"]
        if origin not in limits:
            limits[origin] = warehouses.native_ceiling(origin, plan.config,
                warehouse_pressure.active_curve(plan.config, origin))
        if actual.get(origin, 0) + weight > limits[origin]:
            raise StalePlan("Authoritative strategic warehouse bounds changed")
        cargo_orders.receive_order(con, origin, data, receipt, plan.cycle,
                                   revised_tariff=cargo_tariffs.enabled(plan.settings), awb=next(awbs))
        actual[origin] = actual.get(origin, 0) + weight
    con.execute("""INSERT INTO cargo_stock_batches
        (cycle,batch,origins,ordinary_awbs,ordinary_lbs,markets,strategic,strategic_awbs,strategic_lbs)
        VALUES (?,?,?,?,?,?,?,?,?)""",
        (plan.cycle, batch, json.dumps(sorted(origins)), expected,
         sum(data["weight_lbs"] for row in rows for data, _ in row[4]), daily["markets_visited"],
         json.dumps(plan.strategy) if strategic else None, len(exports), sum(data["weight_lbs"] for data, _ in exports)))
    return expected + len(exports)


def finish_window(con, plan, check, stats):
    saved = checkpoints(con, plan.cycle)
    strategy = next((json.loads(row["strategic"]) for row in saved if row["strategic"] is not None), plan.strategy)
    ordinary = sum(row["ordinary_awbs"] for row in saved)
    strategic = sum(row["strategic_awbs"] for row in saved)
    withdrawn = cargo_orders.withdraw_stale(con, plan.cycle,
        intermediate_enabled=plan.settings.get("cargo_intermediate_rollover_enabled", True) is True,
        shipment_ids=plan.expiry, check_writer=check)
    result = dict(strategy, created=ordinary+strategic, withdrawn=withdrawn, ordinary_admitted=ordinary,
                  strategic_admitted=strategic, ordinary_admitted_lbs=sum(row["ordinary_lbs"] for row in saved),
                  strategic_admitted_lbs=sum(row["strategic_lbs"] for row in saved),
                  daily_markets_visited=sum(row["markets"] for row in saved), daily_markets_budget_deferred=0,
                  cycle=plan.cycle, publication_revision=plan.publication, configuration_revision=plan.config_revision,
                  committed_batches=len(saved), scoped_replans=stats["scoped_replans"],
                  discarded_plans=stats["discarded_plans"], reused_origins=stats["reused_origins"],
                  dependency_reads=stats["dependency_reads"])
    if plan.settings.get(cargo_retention.SETTING) is True:
        result["retention"] = cargo_retention.advance(con, plan.cycle)
    cargo_orders._record_stock(con, plan.cycle, True, result)
    con.execute("DELETE FROM cargo_stock_batches WHERE cycle<=?", (plan.cycle,))
    return result


def execute_window(runtime, con, settings, now, progress, tracking=None):
    started, cpu = time.perf_counter(), time.thread_time()
    stats = Counter()
    plan, last_stale = None, None
    for attempt in range(RETRIES):
        if not enabled(settings):
            return {"created": 0, "withdrawn": 0}
        plan = prepare_window(runtime, con, settings, now, progress, plan, tracking)
        if plan is None:
            return {"created": 0, "withdrawn": 0}
        stats["reused_origins"] += plan.reuses
        batch = len(plan.checkpoints)
        progress("admission", plan.cycle)
        cache = {}
        needs_replan = False
        work = list(groups(plan))
        if tracking:
            tracking.batches(plan.checkpoints, len(work))
        try:
            for origins, strategic in work:
                origin = next(iter(origins)) if len(origins) == 1 else None
                if tracking:
                    tracking.reach("revalidation", plan.cycle, origin)
                # Replay the scoped inputs on a short read snapshot before
                # asking for SQLite's writer. A commit between the check and
                # writer acquisition requires a second, authoritative check.
                version = data_version(con)
                con.execute("BEGIN")
                try:
                    clean = validate_group(con, plan, origins, strategic, cache, stats, version)
                finally:
                    con.rollback()
                with writer(con, stats) as check:
                    check_window(runtime, con, plan, batch)
                    current_version = data_version(con)
                    if current_version != version:
                        clean = validate_group(con, plan, origins, strategic, cache, stats, current_version)
                    if clean != origins:
                        stats["scoped_replans"] += 1
                        needs_replan = True
                    if clean is None or not (clean or strategic):
                        continue
                    if tracking:
                        tracking.reach("admission", plan.cycle, origin)
                    admitted = apply_group(con, plan, clean, strategic, batch, check)
                batch += 1
                if tracking:
                    tracking.commit(admitted)
                progress("batch_committed", plan.cycle)
            if not needs_replan:
                if tracking:
                    tracking.reach("checkpoint", plan.cycle)
                progress("checkpoint", plan.cycle)
                with writer(con, stats) as check:
                    check_window(runtime, con, plan, batch)
                    result = finish_window(con, plan, check, stats)
                result.update(writer_ms=stats["writer_ms"], writer_total_ms=stats["writer_total_ms"],
                              writer_wait_ms=stats["writer_wait_ms"], commit_ms=stats["commit_ms"],
                              worker_ms=(time.perf_counter()-started)*1000, worker_cpu_ms=(time.thread_time()-cpu)*1000)
                return result
        except StalePlan as error:
            last_stale = error
            stats["discarded_plans"] += 1
        progress("retry", plan.cycle)
        settings, now = runtime.settings(), time.time()
    raise StalePlan("Relevant stocking inputs kept changing; completed batches were saved") from last_stale


def stock(runtime, progress=lambda *_: None, *, tracking=None):
    last_busy = None
    for retry in range(RETRIES):
        rules = runtime.settings()
        if not enabled(rules):
            return {"created": 0, "withdrawn": 0}
        try:
            with closing(runtime.db()) as con:
                con.execute("PRAGMA busy_timeout=150")
                return execute_window(runtime, con, rules, time.time(), progress, tracking)
        except sqlite3.OperationalError as exc:
            if getattr(exc, "sqlite_errorcode", 0) & 255 not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                raise
            last_busy = exc
        progress("retry", None)
        if retry + 1 < RETRIES:
            time.sleep(.15 * (retry+1))
    raise StalePlan("Stocking writer contention; completed batches were saved") from last_busy
