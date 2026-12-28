"""On-demand Staff reporting over one read-only logbook snapshot."""
from contextlib import closing
from datetime import datetime, timezone
from heapq import nsmallest
from math import ceil
import json
from pathlib import Path
import sqlite3
from threading import Condition
import time
from time import thread_time

from flask import jsonify, request, session

import acmi
import acmi_operations
import finance_reporting as finance
from finance_periods import midnight, quarter_start, shift_month
import network_dashboard_inventory as inventory
import ops_exception_desk
from otto_priorities import can_see_finance
from otto_state import ACTIVE as OTTO_ACTIVE
import training
import va

DAY = 86400
PERIODS = ("24h", "7", "30", "90", "qtd")
SOURCES = ("all", "human", "otto")
TTL = 60
MAX_AGE = 180
RETRY = 3
JOIN_TIMEOUT = 2.4
JOIN_LIMIT = 3
BUSY_TIMEOUT = 0.075
BUDGET = 2.25
LONG_BUDGET = 8
LONG_CPU_BUDGET = 2.5
WRITER_CHECK_INTERVAL = 0.025
MATERIALIZED = "MATERIALIZED" if sqlite3.sqlite_version_info >= (3, 35) else ""
COMPLETED = "status IN ('Delivered','Delivered late','Diverted','Manual')"
SECTION_RULES = {
    "cargo": "/api/staff/cargo-stock",
    "fleet": "/api/staff/airframes",
    "maintenance": "/api/staff/mx",
    "otto": "/api/staff/otto/priorities",
    "schedules": "/api/staff/schedules",
    "exceptions": "/api/staff/ops-exceptions",
    "acmi": "/api/staff/acmi",
}
ALL_SECTIONS = frozenset((*SECTION_RULES, "finance"))


def bounds(key, now):
    end = datetime.fromtimestamp(now, timezone.utc)
    day = midnight(end.date())
    if key == "qtd":
        quarter = quarter_start(day)
        return quarter.timestamp(), shift_month(quarter, 3).timestamp(), DAY
    if key == "24h":
        return now - DAY, now, 3600
    return day.timestamp() - (int(key) - 1) * DAY, day.timestamp() + DAY, 7 * DAY if key == "90" else DAY


def known_station(field):
    return f"length({field}) BETWEEN 3 AND 4 AND {field} NOT GLOB '*[^A-Z0-9]*'"


# Staff Finance recognition and coverage applied within the same indexed flight read.
# Authorization determines whether these columns are read at all.
FINANCIAL_SUMS = f"""
    COUNT(*) AS finance_flights,COUNT(CASE WHEN {finance.PRICED} THEN 1 END) priced,
    COUNT(CASE WHEN ({finance.PRICED}) AND cost IS NOT NULL THEN 1 END) cost_covered,
    SUM(CASE WHEN {finance.PRICED} THEN revenue END) revenue,
    SUM(CASE WHEN {finance.PRICED} THEN COALESCE(cost,0) END) flight_cost,
    SUM(CASE WHEN ({finance.PRICED}) AND cost IS NOT NULL AND minutes>0 THEN cost END) covered_cost,
    SUM(CASE WHEN ({finance.PRICED}) AND cost IS NOT NULL AND minutes>0 THEN minutes END) covered_minutes,
    SUM(CASE WHEN completed AND freight>0 AND revenue IS NOT NULL THEN freight END) covered_lbs,
    SUM(CASE WHEN completed AND freight>0 AND revenue IS NOT NULL THEN revenue END) covered_revenue"""
FINANCIAL_FIELDS = ("finance_flights", "priced", "cost_covered", "revenue", "flight_cost", "covered_cost",
                    "covered_minutes", "covered_lbs", "covered_revenue")


def json_summary(fields):
    return ",".join(f"'{field}',{field}" for field in fields)


def flight_history(con, tables, args, source, with_fleet, with_finance=False):
    arms = []
    financial_columns = ",revenue,cost" if with_finance else ""
    financial_sums = "," + FINANCIAL_SUMS if with_finance else ""
    financial_json = "," + json_summary(FINANCIAL_FIELDS) if with_finance else ""
    if "pireps" in tables and source != "otto":
        ferry = "lower(trim(COALESCE(category,'')))='ferry'"
        training_categories = finance.quoted(sorted(training.TRAINING_CATEGORIES))
        arms.append(f"""
            SELECT 'human' source, filed_at ts, dep, arr, pilot_id, asset_id, airframe registration,
                {COMPLETED} completed, {ferry} positioning, block_min minutes,
                CASE WHEN {ferry} OR lower(trim(COALESCE(category,''))) IN ({training_categories})
                     OR mission_id=:checkride OR mission_id GLOB 'TR-*' THEN 0
                     WHEN payload_lbs>=0 THEN payload_lbs END freight {financial_columns}
            FROM pireps WHERE demo=0 AND review_status='Accepted' AND filed_at>=:start AND filed_at<:end""")
    if "otto_flights" in tables and source != "human":
        arms.append(f"""
            SELECT 'otto' source, completed_at ts, dep, arr, NULL pilot_id, asset_id, registration,
                1 completed, loading_mode='positioning' positioning, block_min minutes,
                CASE WHEN loading_mode='positioning' THEN 0 WHEN payload_lbs>=0 THEN payload_lbs END freight {financial_columns}
            FROM otto_flights WHERE status='Completed' AND completed_at>=:start AND completed_at<:end""")
    if not arms:
        return None, [], {}, None
    asset_group = """
        UNION ALL
        SELECT 'asset', json_array(a.asset_id,a.reg)
        FROM airframes a JOIN (
            SELECT DISTINCT asset_id,CASE WHEN asset_id IS NULL THEN registration END registration FROM reports
            WHERE completed AND minutes>0 AND (asset_id IS NOT NULL OR registration IS NOT NULL)
        ) r ON (r.asset_id=a.asset_id OR r.asset_id IS NULL AND a.legacy_history=1 AND r.registration=a.reg)
    """ if with_fleet and "airframes" in tables else ""
    query = f"""
        WITH reports AS {MATERIALIZED} ({" UNION ALL ".join(arms)}),
        routes AS (
            SELECT source, dep, arr, COUNT(*) flights, COUNT(CASE WHEN freight>0 THEN 1 END) cargo_flights,
                SUM(CASE WHEN freight>0 THEN freight ELSE 0 END) lbs
            FROM reports WHERE completed GROUP BY source,dep,arr
        ), lane_totals AS (
            SELECT dep,arr,SUM(lbs) lbs,SUM(cargo_flights) flights FROM routes
            WHERE cargo_flights>0 AND dep!=arr AND {known_station('dep')} AND {known_station('arr')}
            GROUP BY dep,arr
        ), weight_rank AS (
            SELECT dep,arr FROM lane_totals ORDER BY lbs DESC,dep,arr LIMIT 10
        ), flight_rank AS (
            SELECT dep,arr FROM lane_totals ORDER BY flights DESC,dep,arr LIMIT 10
        ), top_lanes AS (
            SELECT * FROM weight_rank UNION SELECT * FROM flight_rank
        ), movements AS (
            SELECT source,dep station,flights departures,0 arrivals FROM routes WHERE {known_station('dep')}
            UNION ALL
            SELECT source,arr,0,flights FROM routes WHERE {known_station('arr')}
        )
        SELECT 'summary', json_object('source',source,'pilots',pilots,'accepted_reports',accepted_reports,
            'flights',flights,'missing_block',missing_block,'missing_payload',missing_payload,
            'freight_lbs',freight_lbs,'minutes',minutes,'positioning_minutes',positioning_minutes {financial_json})
        FROM (
            SELECT source,COUNT(DISTINCT NULLIF(pilot_id,'')) pilots,COUNT(*) accepted_reports,
                COUNT(CASE WHEN completed THEN 1 END) flights,
                COUNT(CASE WHEN completed AND (minutes IS NULL OR minutes<0) THEN 1 END) missing_block,
                COUNT(CASE WHEN completed AND freight IS NULL THEN 1 END) missing_payload,
                SUM(CASE WHEN completed THEN freight END) freight_lbs,
                SUM(CASE WHEN completed AND minutes>=0 THEN minutes END) minutes,
                SUM(CASE WHEN completed AND positioning AND minutes>=0 THEN minutes ELSE 0 END) positioning_minutes
                {financial_sums}
            FROM reports GROUP BY source
        )
        UNION ALL
        SELECT 'activity', json_object('source',source,'bucket',CAST((ts-:bucket_start)/:step AS INTEGER),'flights',COUNT(*))
        FROM reports WHERE completed GROUP BY source,CAST((ts-:bucket_start)/:step AS INTEGER)
        UNION ALL
        SELECT 'lane', json_object('source',r.source,'dep',r.dep,'arr',r.arr,'flights',r.cargo_flights,'lbs',r.lbs)
        FROM top_lanes l JOIN routes r ON r.dep=l.dep AND r.arr=l.arr WHERE r.cargo_flights>0
        UNION ALL
        SELECT 'station',json_object('source',source,'station',station,'departures',SUM(departures),'arrivals',SUM(arrivals))
        FROM movements GROUP BY source,station
        {asset_group}
    """
    sources = {
        name: dict(flights=0, accepted_reports=0, pilots=0, freight_lbs=0, minutes=0,
                   missing_block=0, missing_payload=0, positioning_minutes=0)
        for name, table in (("human", "pireps"), ("otto", "otto_flights"))
        if table in tables and source in ("all", name)
    }
    counts, station, lanes, assets, money = {}, {}, {}, [], {}
    for kind, raw in con.execute(query, args | {"checkride": va.CHECKRIDE_ID}):
        row = json.loads(raw)
        if kind == "asset":
            assets.append(row)
            continue
        name = row.pop("source")
        if kind == "summary":
            if with_finance:
                money[name] = {field: row.pop(field) for field in FINANCIAL_FIELDS}
            if not row["flights"]:
                row.update(minutes=0, freight_lbs=0)
            sources[name] = row
        elif kind == "activity":
            counts.setdefault(row["bucket"], {})[name] = row["flights"]
        elif kind == "station":
            item = station.setdefault(row["station"], {})
            item[f"{name}_departures"] = row["departures"]
            item[f"{name}_arrivals"] = row["arrivals"]
        else:
            dep, arr = row["dep"], row["arr"]
            lane = lanes.setdefault((dep, arr), dict(dep=dep, arr=arr, flights=0, lbs=0, sources={}))
            lane["sources"][name] = dict(flights=row["flights"], lbs=row["lbs"])
            lane["flights"] += row["flights"]
            lane["lbs"] += row["lbs"]

    series = []
    start, end, step = args["bucket_start"], args["end"], args["step"]
    for i in range(max(1, ceil((end - start) / step))):
        begin = start + i * step
        split = {name: counts.get(i, {}).get(name, 0) for name in sources}
        series.append(dict(start=max(begin, args["start"]), end=min(begin + step, end),
                           partial=begin < args["start"] or begin + step > end,
                           flights=sum(split.values()), sources=split))
    completed_sources = [row for row in sources.values() if row["flights"]]
    totals = {field: finance.aggregate(completed_sources, field) if completed_sources else 0 for field in
              ("flights", "freight_lbs", "minutes", "missing_block", "missing_payload", "positioning_minutes")}
    for row in (totals, *sources.values()):
        row["block_hours"] = finance.ratio(row.pop("minutes"), 60)
        row["positioning_hours"] = finance.ratio(row.pop("positioning_minutes"), 60)
    totals.update(sources=sources, pilots=sources["human"]["pilots"] if "human" in sources else None,
                  partial=(source == "all" and len(sources) < 2))
    return totals, series, station, (list(lanes.values()), assets, money)


def financial_snapshot(con, tables, args, source, rows):
    if not {"pireps", "otto_flights", "system_flights"} <= tables:
        return None
    if source == "all":
        system = con.execute(f"""
            WITH reports AS (
                SELECT 'system' source, revenue, cost, block_min minutes, 1 completed, 0 freight
                FROM system_flights WHERE status='Completed' AND completed_at>=:start AND completed_at<:end
            )
            SELECT {FINANCIAL_SUMS} FROM reports
        """, args).fetchone()
        if system["finance_flights"]:
            rows = rows | {"system": system}

    def project(group):
        def total(key):
            return finance.aggregate(group, key)

        revenue, cost = total("revenue"), total("flight_cost")
        contribution = revenue - cost if revenue is not None and cost is not None else None
        return dict(flights=total("finance_flights") or 0, priced=total("priced") or 0,
                    cost_covered=total("cost_covered") or 0, revenue=finance.money(revenue),
                    flight_cost=finance.money(cost), contribution=finance.money(contribution),
                    flight_margin=finance.ratio(contribution, revenue, 100),
                    cost_per_bh=finance.ratio(total("covered_cost"), total("covered_minutes"), 60),
                    revenue_per_lb=finance.ratio(total("covered_revenue"), total("covered_lbs")))

    return project(list(rows.values())) | {"sources": {key: project([row]) for key, row in rows.items()}}


def station_overview(history, stock, positioned):
    stations = []
    for code in history.keys() | stock.keys() | positioned.keys():
        if not inventory.station_code(code):
            continue
        activity = history.get(code, {})
        arrived = sum(activity.get(f"{name}_arrivals", 0) for name in ("human", "otto"))
        departed = sum(activity.get(f"{name}_departures", 0) for name in ("human", "otto"))
        waiting = stock.get(code, {})
        tails = positioned.get(code, {})
        stations.append(dict(icao=code, arrivals=arrived, departures=departed, sources=activity,
                             waiting_lbs=waiting.get("waiting_lbs", 0), waiting_shipments=waiting.get("waiting_shipments", 0),
                             overdue=waiting.get("overdue", 0), due=waiting.get("due", 0),
                             oldest_hours=waiting.get("oldest_hours"), aircraft=tails.get("aircraft", 0),
                             ready=tails.get("ready", 0), imbalance=abs(arrived - departed)))
    return stations


def prioritized_stations(stations):
    result = {}
    for key in (lambda r: r["waiting_lbs"], lambda r: r["waiting_shipments"],
                lambda r: r["arrivals"] + r["departures"], lambda r: r["ready"], lambda r: r["imbalance"]):
        for row in nsmallest(20, stations, key=lambda r: (-key(r), -r["waiting_lbs"], r["icao"])):
            result.setdefault(row["icao"], row)
    return list(result.values())


def management_attention(stations, cargo, fleet, sections, extra):
    items = []
    blocked = (r for r in stations if r["waiting_lbs"] >= 10000 and not r["ready"])
    if cargo and fleet:
        for row in nsmallest(3, blocked, key=lambda r: (-r["waiting_lbs"], r["icao"])):
            items.append(dict(kind="stranded", level="high", icao=row["icao"], waiting_lbs=row["waiting_lbs"]))
    if cargo:
        for field in ("overdue", "due"):
            if cargo[field]:
                items.append(dict(kind=field, level="high" if field == "overdue" else "review",
                                  count=cargo[field]))
        long_dwell = max((r for r in stations if r["oldest_hours"] is not None),
                         key=lambda r: (r["oldest_hours"], r["icao"]), default=None)
        if long_dwell and long_dwell["oldest_hours"] >= 72:
            items.append(dict(kind="dwell", level="review", icao=long_dwell["icao"], oldest_hours=long_dwell["oldest_hours"]))
    if fleet and "maintenance" in sections:
        grounded = fleet["aog"] + fleet["maintenance"]
        if grounded:
            items.append(dict(kind="grounded", level="high", count=grounded))
        if fleet.get("approaching"):
            items.append(dict(kind="approaching", level="review", count=fleet["approaching"]))
    items.extend(extra)
    balance = max(stations, key=lambda r: (r["imbalance"], r["icao"]), default=None)
    if balance and balance["imbalance"] >= 5 and balance["imbalance"] * 2 >= balance["arrivals"] + balance["departures"]:
        items.append(dict(kind="imbalance", level="review", icao=balance["icao"],
                          arrivals=balance["arrivals"], departures=balance["departures"]))
    idle = max(stations, key=lambda r: (r["ready"], r["icao"]), default=None)
    if fleet and idle and idle["ready"] >= 4 and idle["ready"] * 2 >= fleet["ready"]:
        items.append(dict(kind="idle", level="review", icao=idle["icao"], ready=idle["ready"]))
    return sorted(items, key=lambda item: item["level"] != "high")[:8]


class SnapshotInterrupted(sqlite3.OperationalError):
    """Controlled reporting interruption with a bounded diagnostic reason."""

    def __init__(self, reason, section=None):
        super().__init__("Network snapshot interrupted")
        self.reason = reason
        self.section = section


def collect(path, period, source="all", sections=ALL_SECTIONS, *, settings=None, sessions=None,
            live_stale=0, airport_codes=(), logger=None):
    now = time.time()
    start, planned_end, step = bounds(str(period), now)
    args = dict(start=start, end=now, step=step, bucket_start=start // step * step if str(period) == "24h" else start)
    long_window = now-start > 30*DAY
    deadline = time.monotonic() + (LONG_BUDGET if long_window else BUDGET)
    cpu_deadline = thread_time() + LONG_CPU_BUDGET if long_window else None
    uri = Path(path).resolve().as_uri() + "?mode=ro"
    failures = []
    interruption = None

    def out_of_budget(clock):
        if clock >= deadline:
            return "read_budget"
        if cpu_deadline is not None and thread_time() >= cpu_deadline:
            return "read_cpu_budget"
        return None

    def section(name, read, fallback=None):
        try:
            result = read()
        except (sqlite3.Error, ValueError, KeyError, OverflowError) as exc:
            if interruption:
                raise SnapshotInterrupted(interruption, name) from exc
            if reason := out_of_budget(time.monotonic()):
                raise SnapshotInterrupted(reason, name) from exc
            if isinstance(exc, sqlite3.OperationalError) and str(exc) in ("interrupted", "database is locked"):
                raise
            failures.append(name)
            if logger:
                logger.warning("Network dashboard section %s unavailable (%s)", name, type(exc).__name__)
            return fallback
        if reason := out_of_budget(time.monotonic()):
            raise SnapshotInterrupted(reason, name)
        return result

    with closing(sqlite3.connect(uri, uri=True, timeout=BUSY_TIMEOUT)) as con, \
            closing(sqlite3.connect(uri, uri=True, timeout=0)) as probe:
        check_at = time.monotonic() + WRITER_CHECK_INTERVAL

        def interrupted():
            nonlocal check_at, interruption
            clock = time.monotonic()
            if reason := out_of_budget(clock):
                interruption = reason
                return True
            if clock >= check_at:
                check_at = clock + WRITER_CHECK_INTERVAL
                try:
                    probe.execute("PRAGMA schema_version").fetchone()
                except sqlite3.OperationalError:
                    interruption = "waiting_writer"
                    return True
            return False

        con.row_factory = sqlite3.Row
        con.set_progress_handler(interrupted, 1000)
        con.execute("BEGIN")
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        history, activity, movements, detail = section("history", lambda: flight_history(
            con, tables, args, source, "fleet" in sections, "finance" in sections), (None, [], {}, None))
        lanes, assets, financials = detail or ([], [], {})
        cargo, stock = section("cargo", lambda: inventory.cargo_stock(con, tables, args), (None, {})) \
            if "cargo" in sections else (None, {})
        fleet, positioned = section("fleet", lambda: inventory.fleet_snapshot(
            con, tables, args, history, assets, source, sessions or {}, live_stale, sections), (None, {})) \
            if "fleet" in sections else (None, {})
        money = section("finance", lambda: financial_snapshot(con, tables, args, source, financials)) \
            if "finance" in sections and history is not None else None
        extra = []
        if "exceptions" in sections and {"ops_exception_actions", "cargo_shipments", "cargo_movements", "aog_cases"} <= tables:
            count = section("exceptions", lambda: ops_exception_desk.awaiting_decision(con))
            if count:
                extra.append(dict(kind="exceptions", level="high", count=count))
        if "schedules" in sections and "soc_cancellation" in tables:
            recent = section("schedules", lambda: con.execute("""
                SELECT COUNT(*) FROM soc_cancellation WHERE dep>=:cutoff AND dep<:end
                AND source='automatic_expiry'""", {"cutoff": now-2*DAY, "end": now}).fetchone()[0])
            if recent:
                extra.append(dict(kind="schedule", level="review", count=recent))
        if "otto" in sections and "otto_flights" in tables:
            recovery = section("otto", lambda: con.execute(f"""
                SELECT COUNT(*) FROM otto_flights WHERE {OTTO_ACTIVE} AND issue IS NOT NULL
                AND next_at IS NULL""").fetchone()[0])
            if recovery:
                extra.append(dict(kind="otto_recovery", level="high", count=recovery))
        acmi_visible = "acmi" in sections and acmi.enabled(settings or {})
        if acmi_visible and "acmi_operational_plan" in tables:
            count = section("acmi", lambda: acmi_operations.awaiting_approval(con, now))
            if count:
                extra.append(dict(kind="acmi", level="review", count=count))
        if cargo is not None:
            cargo.update(section("cargo_history", lambda: inventory.cargo_history(con, tables, args), {}))
    stations = station_overview(movements, stock, positioned)
    attention = management_attention(stations, cargo, fleet, sections, extra)
    if "otto" in sections:
        for row in stations:
            row["otto_station"] = row["icao"] in airport_codes
        for item in attention:
            if item["kind"] == "stranded":
                item["otto_station"] = item["icao"] in airport_codes
    display_sections = sections if acmi_visible else sections - {"acmi"}
    if reason := out_of_budget(time.monotonic()):
        raise SnapshotInterrupted(reason, "projection")
    result = dict(period=str(period), source=source, snapshot_at=now, since=start, end=now, planned_end=planned_end,
                  partial=now < planned_end, history=history, activity=activity, lanes=lanes,
                  stations=prioritized_stations(stations), attention=attention, unavailable=failures,
                  sections=sorted(display_sections))
    for key, value in (("cargo", cargo), ("fleet", fleet), ("finance", money)):
        if key in sections:
            result[key] = value
        if value is None and key != "finance":
            fields = {"cargo": ("waiting_lbs", "waiting_shipments", "overdue", "due", "oldest_hours"),
                      "fleet": ("aircraft", "ready")}[key]
            for row in result["stations"]:
                for field in fields:
                    row.pop(field, None)
    return result


class SnapshotCache:
    def __init__(self, load, logger):
        self.load = load
        self.logger = logger
        self.snapshots = {}
        self.ready = Condition()
        self.loading = False
        self.waiters = 0
        self.retry_at = {}

    def previous(self, key, now):
        expires, snapshot = self.snapshots.get(key, (0, None))
        if now >= expires + MAX_AGE - TTL:
            self.snapshots.pop(key, None)
            return 0, None
        return expires, snapshot

    def get(self, key, *, force=False):
        with self.ready:
            now = time.monotonic()
            expires, snapshot = self.previous(key, now)
            if not force and now < expires:
                return snapshot, "fresh"
            if now < self.retry_at.get(key, 0):
                return snapshot, "retry"
            if self.loading:
                if snapshot is not None or self.waiters >= JOIN_LIMIT:
                    return snapshot, "refreshing"
                self.waiters += 1
                try:
                    self.ready.wait_for(lambda: not self.loading or key in self.snapshots
                                        or time.monotonic() < self.retry_at.get(key, 0), timeout=JOIN_TIMEOUT)
                finally:
                    self.waiters -= 1
                now = time.monotonic()
                expires, snapshot = self.previous(key, now)
                if now < expires:
                    return snapshot, "fresh"
                if now < self.retry_at.get(key, 0):
                    return snapshot, "retry"
                if self.loading:
                    return snapshot, "refreshing"
            self.loading = True
        try:
            try:
                result = self.load(key)
            except (sqlite3.Error, OSError, TimeoutError) as exc:
                reason = exc.reason if isinstance(exc, SnapshotInterrupted) else getattr(
                    exc, "sqlite_errorname", type(exc).__name__)
                if isinstance(exc, SnapshotInterrupted) and exc.section:
                    reason = f"{reason}/{exc.section}"
                self.logger.warning("Network dashboard refresh failed (%s)", reason)
                result = None
            with self.ready:
                now = time.monotonic()
                self.retry_at = {item: until for item, until in self.retry_at.items() if until > now}
                if result is None or result.get("unavailable"):
                    if len(self.retry_at) >= 40:
                        self.retry_at.pop(next(iter(self.retry_at)))
                    self.retry_at[key] = now + RETRY
                    _, snapshot = self.previous(key, now)
                    if snapshot is None and result is not None:
                        return result, "partial"
                    return snapshot, "retry"
                if len(self.snapshots) >= 40 and key not in self.snapshots:
                    del self.snapshots[next(iter(self.snapshots))]
                self.snapshots[key] = (now + TTL, result)
                return result, "fresh"
        finally:
            with self.ready:
                self.loading = False
                self.ready.notify_all()


def register(app, context):
    import auth
    import company
    import observer_access

    endpoint = "/api/staff/network-dashboard"

    def database_identity(path):
        try:
            stat = path.stat()
            return stat.st_dev, stat.st_ino
        except FileNotFoundError:
            return None

    def load(key):
        period, source, sections, acmi_enabled, path, database = key
        result = collect(path, period, source, sections, settings={"acmi_enabled": acmi_enabled},
                         sessions=context["SESSIONS"], live_stale=context["LIVE_STALE_S"],
                         airport_codes=context.get("AIRPORTS", ()), logger=app.logger)
        if database != database_identity(path):
            raise SnapshotInterrupted("database_replaced")
        return result

    cache = SnapshotCache(load, app.logger)

    @app.after_request
    def private_dashboard(response):
        if request.path == endpoint:
            response.headers["Cache-Control"] = "private, no-store"
        return response

    @app.get(endpoint)
    def staff_network_dashboard():
        path = Path(context["DB_PATH"]).resolve()
        database = database_identity(path)
        pilot = auth.current()
        if not pilot:
            return jsonify(error="Please sign in to view Staff reporting."), 401
        if any(len(request.args.getlist(k)) != 1 for k in request.args) or {"days", "period"} <= request.args.keys():
            return jsonify(error="Choose one reporting period and one operations source."), 400
        period = request.args.get("period", request.args.get("days", "7"))
        source = request.args.get("source", "all")
        force = request.args.get("refresh", "0")
        if period not in PERIODS or source not in SOURCES or force not in ("0", "1"):
            return jsonify(error="Choose a supported reporting period, operations source and refresh option."), 400
        if pilot["staff"]:
            sections = ALL_SECTIONS if session.get("pid") == pilot["id"] else ALL_SECTIONS - {"finance"}
        else:
            uri = Path(context["DB_PATH"]).resolve().as_uri() + "?mode=ro"
            try:
                with closing(sqlite3.connect(uri, uri=True, timeout=BUSY_TIMEOUT)) as con:
                    con.row_factory = sqlite3.Row
                    con.execute("BEGIN")
                    if not auth.may_staff_path(con, pilot, request.path, request.method):
                        return jsonify(error="Staff access required."), 403
                    grants = company.grants_of(con, pilot["id"])
                    observer = session.get("pid") == pilot["id"] and company.is_observer(con, pilot["id"])
                    sections = {key for key, rule in SECTION_RULES.items()
                                if company.capability_for(rule, "GET") in grants
                                or observer and observer_access.observer_read_allowed(rule, "GET")}
                    if session.get("pid") == pilot["id"] and can_see_finance(con, pilot, "overview"):
                        sections.add("finance")
            except sqlite3.Error:
                return jsonify(error="Staff reporting access is temporarily unavailable."), 503
        acmi_enabled = "acmi" in sections and acmi.enabled(context["settings"]())
        key = period, source, frozenset(sections), acmi_enabled, path, database
        snapshot, state = cache.get(key, force=force == "1")
        if database != database_identity(path):
            snapshot, state = None, "retry"
        if snapshot is None:
            retry = RETRY if state == "retry" else 1
            return jsonify(error="Network snapshot temporarily unavailable. Try again shortly.", state=state,
                           retry_after=retry), 503, {"Retry-After": str(retry)}
        return jsonify(snapshot | {"stale": state in ("refreshing", "retry"), "state": state,
                                   "retry_after": RETRY if state == "retry" else 1 if state == "refreshing" else None})
