"""On-demand financial reconstruction from the PAC logbook.

Operations own every source used here. Amounts, identities and recorded conditions
are read as retained at request time. Nothing is settled or recomputed in this module.
"""
from contextlib import contextmanager
from datetime import datetime, timezone
from math import isfinite
from pathlib import Path
import sqlite3
import time

from enterprise_expenses import LEDGER_LABELS
from finance_periods import trend_periods

VERSION = "FIN-01.1"
BASIS = "Simulated USD · reconstructed from retained records and current capital"
MAX_PAGE = 200
MAX_EXPORT = 25000
TREASURY_PAY = ("profit_share", "base_pay", "role_stipend")
MONTHLY_MEMOS = ("per_diem", "campaign")
OPERATING_LEDGER = ("lease", "wet_lease", "goodwill", "insurance", "insurance_settlement",
                    "hotel", "exec_travel", "hub_station", "aog_repair", "aog_overlap", "aog_contractor", *LEDGER_LABELS)
INVESTING = ("aircraft_purchase", "conversion", "aircraft_sale")
COST_KEYS = ("fuel", "crew", "maintenance", "ownership", "landing_fees", "navigation", "handling")
INCIDENT_KEYS = ("incidents", "damage_repairs", "hard_landing_inspection", "tail_strike_repairs",
                 "diversion", "insurance_deductible")
CORE_OBJECTS = {"pireps", "system_flights", "otto_flights", "flight_operations", "wallet", "company_ledger", "staff_role_permissions"}
LOCK_WAIT = 0.15
SQL_DEADLINE = 2.6


class Unavailable(Exception):
    def __init__(self, message, category="unavailable"):
        super().__init__(message)
        self.category = category


class ReportRead:
    def __init__(self):
        self.started = time.monotonic()
        self.interrupted = False
        self.period = self.comparison = None
        self.step("open")

    def step(self, stage):
        self.stage = stage
        self.stage_started = time.monotonic()


class ReportConnection(sqlite3.Connection):
    pass


def query_stage(con, stage):
    if isinstance(con, ReportConnection) and con.report_read:
        con.report_read.step(stage)


def failure_category(error, read):
    if isinstance(error, Unavailable):
        return error.category
    if isinstance(error, OSError):
        return "file_access"
    code = (getattr(error, "sqlite_errorcode", 0) or 0) & 255
    if code == sqlite3.SQLITE_INTERRUPT:
        return "deadline" if read.interrupted else "interrupted"
    if code in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
        return "sqlite_busy" if code == sqlite3.SQLITE_BUSY else "sqlite_locked"
    if code == sqlite3.SQLITE_SCHEMA:
        return "schema"
    if code in (sqlite3.SQLITE_CANTOPEN, sqlite3.SQLITE_IOERR, sqlite3.SQLITE_PERM, sqlite3.SQLITE_READONLY):
        return "file_access"
    if code in (sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB):
        return "database"
    if isinstance(error, sqlite3.OperationalError):
        message = str(error).lower()
        if message.startswith(("no such table:", "no such column:", "no such index:", "no such function:")):
            return "schema"
        if message == "malformed json":
            return "report_data"
        if message == "incomplete input" or message.startswith((
                "near ", "ambiguous column name:", "misuse of ", "wrong number of arguments to ")):
            return "invalid_sql"
    return "unavailable"


def migrate(con):
    # SQLite maintains this projection from the authoritative row in the same
    # transaction. Legacy reports benefit before any telemetry is moved.
    con.execute(f"""CREATE INDEX IF NOT EXISTS idx_pireps_finance_summary
        ON pireps(filed_at,id,category,mission_id,block_min,fuel_used_lbs,payload_lbs,
                  revenue,cost,profit,status,demo,review_status,{recorded_sql("human", AMOUNTS)})
        WHERE demo=0 AND review_status='Accepted'""")
    # An orphan check needs IDs of every report, including pending and
    # rejected records. The narrow secondary index avoids fetching core pages.
    con.execute("CREATE INDEX IF NOT EXISTS idx_pireps_report_reference ON pireps(id)")
    # Cover the dated postings and lifetime treasury scans without opening
    # the base rows. The Human summary index also covers its treasury scan.
    con.execute("""CREATE INDEX IF NOT EXISTS idx_finance_otto_cash
        ON otto_flights(completed_at,revenue,cost) WHERE status='Completed'""")
    con.execute("""CREATE INDEX IF NOT EXISTS idx_finance_wallet_time
        ON wallet(time,kind,amount,pirep_id)""")
    con.execute("""CREATE INDEX IF NOT EXISTS idx_finance_company_time
        ON company_ledger(time,kind,amount)""")
    con.execute("DROP INDEX IF EXISTS idx_wallet_finance_time")
    con.execute("DROP INDEX IF EXISTS idx_company_ledger_finance_time")
    con.execute("DROP INDEX IF EXISTS idx_finance_pirep_cash")


def identity(path):
    stat = path.stat()
    return stat.st_dev, stat.st_ino


@contextmanager
def snapshot(path, *, read=None):
    """Bound both lock wait and VM work. Close before serializing any response."""
    if sqlite3.sqlite_version_info < (3, 35):
        raise Unavailable("Finance requires SQLite 3.35 or newer.", "schema")
    path = Path(path).absolute()
    source = identity(path)
    connection = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=LOCK_WAIT, factory=ReportConnection)
    connection.report_read = read
    expires = time.monotonic() + SQL_DEADLINE

    def expired():
        if time.monotonic() < expires:
            return 0
        if read:
            read.interrupted = True
        return 1

    try:
        connection.row_factory = sqlite3.Row
        connection.set_progress_handler(expired, 2000)
        query_stage(connection, "schema")
        connection.execute("PRAGMA query_only=ON")
        connection.execute("BEGIN")
        objects = {r[0] for r in connection.execute(
            "SELECT name FROM sqlite_master WHERE type IN ('table','view')")}
        if not CORE_OBJECTS <= objects:
            raise Unavailable("Finance needs a prepared PAC logbook.", "schema")
        yield connection, objects
        query_stage(connection, "verify_snapshot")
        try:
            unchanged = source == identity(path)
        except FileNotFoundError:
            unchanged = False
        if not unchanged:
            raise Unavailable("The logbook changed while this report was running. Refresh to try again.", "replaced")
    finally:
        connection.close()


def quoted(values):
    # Only called with internal SQL constants, never request arguments.
    return ",".join("'" + item + "'" for item in values)


PAY_SQL = quoted(TREASURY_PAY)
MEMO_SQL = quoted(MONTHLY_MEMOS)
LEDGER_SQL = quoted(OPERATING_LEDGER)
CAPITAL_SQL = quoted(INVESTING)
MISSION_CATEGORIES = ("Challenge", "Express", "Heavy lift", "Humanitarian", "Medical", "Premium", "Relief", "Rotation",
                      "Special cargo", "Sports & events", "Urgent")
MISSION_SQL = quoted(MISSION_CATEGORIES)
CARGO_CATEGORY_SQL = MISSION_SQL + "," + quoted(("Scheduled", "Charter", "Tour", "Unscheduled Cargo"))

OP_COLUMNS = ("source", "id", "ts", "asset_id", "registration", "aircraft", "dep", "arr", "category", "mission_id",
              "block_min", "distance_nm", "fuel_used_lbs", "payload_lbs", "revenue", "cost", "profit", "status", "operation_id")
SUMMARY_COLUMNS = ("source", "category", "mission_id", "block_min", "fuel_used_lbs", "payload_lbs", "revenue", "cost",
                   "profit", "status", "operation_id")
HUMAN_INDEX = "idx_pireps_finance_summary"
OP_SOURCES = (
    ("human", "pireps", "filed_at", "demo=0 AND review_status='Accepted'",
     {"registration": "airframe", "operation_id": "CAST(id AS TEXT)"}),
    ("system", "system_flights", "completed_at", "status='Completed'",
     {"category": "'Automatic ferry'", "mission_id": "NULL", "payload_lbs": "NULL",
      "profit": "-cost", "operation_id": "COALESCE(operation_id,id)"}),
    ("otto", "otto_flights", "completed_at", "status='Completed'",
     {"category": """CASE WHEN loading_mode='positioning' THEN 'Otto positioning'
         WHEN source_id LIKE 'positioning:%' THEN 'Unscheduled Cargo' ELSE 'Scheduled' END""",
      "mission_id": "CASE WHEN network='soc' THEN 'SOC:' || source_id ELSE source_id END",
      "profit": "revenue-cost", "operation_id": "id"}),
)


def operations_sql(columns, fields=(), *, indexed=False, only_source=None):
    branches = []
    for source, table, timestamp, scope, overrides in OP_SOURCES:
        if only_source is not None and source != only_source:
            continue
        values = {"source": f"'{source}'", "ts": timestamp, **overrides}
        projection = [f"{values.get(column, column)} AS {column}" for column in columns]
        if fields:
            projection.append(f"{recorded_sql(source, fields)} AS recorded")
        if "soc_service" in fields:
            service = "CASE WHEN json_valid(detail) THEN json_extract(detail,'$.booking.mission.soc.service') END"
            projection.append(f"{service if source == 'otto' else 'NULL'} AS otto_service")
        if "expedited_at" in fields:
            projection.append(f"{'expedited_at' if source == 'otto' else 'NULL'} AS expedited")
        index = f"INDEXED BY {HUMAN_INDEX}" if indexed and source == "human" else ""
        branches.append(f"""SELECT {','.join(projection)} FROM {table} {index}
            WHERE {scope} AND {timestamp}>=:start AND {timestamp}<:end""")
    return " UNION ALL ".join(branches)


PRICED = "revenue IS NOT NULL OR source='system'"
CONTRIBUTION = "revenue-COALESCE(cost,0)"
STORED = f"COALESCE(profit,{CONTRIBUTION})"

SCALARS = f"""
 COUNT(*) flights, COUNT(CASE WHEN {PRICED} THEN 1 END) priced,
 COUNT(CASE WHEN ({PRICED}) AND cost IS NOT NULL THEN 1 END) cost_covered,
 COUNT(CASE WHEN ({PRICED}) AND profit IS NULL THEN 1 END) profit_missing,
 SUM(CASE WHEN {PRICED} THEN revenue END) revenue,
 SUM(CASE WHEN {PRICED} THEN COALESCE(cost,0) END) cost,
 SUM(CASE WHEN {PRICED} THEN {STORED} END) stored_profit,
 COUNT(CASE WHEN source!='otto' AND block_min>=0 THEN 1 END) block_covered,
 SUM(CASE WHEN source!='otto' AND block_min>=0 THEN block_min END) block_minutes,
 SUM(CASE WHEN block_min>0 AND revenue IS NOT NULL THEN revenue END) block_revenue,
 SUM(CASE WHEN block_min>0 AND revenue IS NOT NULL THEN block_min END) revenue_minutes,
 SUM(CASE WHEN block_min>0 AND ({PRICED}) AND cost IS NOT NULL THEN cost END) block_cost,
 SUM(CASE WHEN block_min>0 AND ({PRICED}) AND cost IS NOT NULL THEN block_min END) cost_minutes,
 SUM(CASE WHEN block_min>0 AND revenue IS NOT NULL AND cost IS NOT NULL THEN revenue-cost END) block_profit,
 SUM(CASE WHEN block_min>0 AND revenue IS NOT NULL AND cost IS NOT NULL THEN block_min END) profit_minutes,
 SUM(CASE WHEN fuel_used_lbs>0 THEN fuel_used_lbs END) fuel_burn,
 COUNT(CASE WHEN fuel_used_lbs>0 THEN 1 END) fuel_covered,
 SUM(CASE WHEN block_min>0 AND fuel_used_lbs>0 THEN fuel_used_lbs END) hourly_fuel,
 SUM(CASE WHEN block_min>0 AND fuel_used_lbs>0 THEN block_min END) fuel_minutes,
 SUM(CASE WHEN category IN ('Ferry','Automatic ferry') THEN cost END) ferry_cost,
 COUNT(CASE WHEN category IN ('Ferry','Automatic ferry') THEN 1 END) ferry_legs,
 COUNT(DISTINCT CASE WHEN source='system' THEN operation_id END) system_operations,
 COUNT(CASE WHEN status='Failed' THEN 1 END) failed,
 COUNT(CASE WHEN status='Diverted' THEN 1 END) diverted,
 COUNT(DISTINCT CASE WHEN source='human' AND mission_id IS NOT NULL AND mission_id!=''
                         AND mission_id NOT LIKE 'SOC:%' AND COALESCE(status,'') NOT IN ('Failed','Diverted') THEN mission_id END) observed_mission_ids
"""


def money(value):
    return round(value, 2) if value is not None and isfinite(value) else None


def ratio(n, d, factor=1):
    return round(factor * n / d, 4) if n is not None and d is not None and d > 0 else None


def aggregate(rows, key):
    values = [r[key] for r in rows if r[key] is not None]
    return sum(values) if values else None


def report_metrics(rows):
    total = lambda field: aggregate(rows, field)
    revenue, cost = total("revenue"), total("cost")
    contribution = revenue - cost if revenue is not None and cost is not None else None
    return {
        "flights": total("flights") or 0, "priced": total("priced") or 0,
        "cost_covered": total("cost_covered") or 0, "profit_missing": total("profit_missing") or 0,
        "block_covered": total("block_covered") or 0, "fuel_covered": total("fuel_covered") or 0,
        "block_hours": ratio(total("block_minutes"), 60),
        "average_block_hours": ratio(total("block_minutes"), 60 * (total("block_covered") or 0)),
        "revenue": money(revenue), "flight_cost": money(cost), "contribution": money(contribution),
        "flight_margin": ratio(contribution, revenue, 100),
        "revenue_per_bh": ratio(total("block_revenue"), total("revenue_minutes"), 60),
        "cost_per_bh": ratio(total("block_cost"), total("cost_minutes"), 60),
        "profit_per_bh": ratio(total("block_profit"), total("profit_minutes"), 60),
        "covered_cost_hours": ratio(total("cost_minutes"), 60),
        "fuel_burn_lbs": total("fuel_burn"), "fuel_lbs_per_bh": ratio(total("hourly_fuel"), total("fuel_minutes"), 60),
        "ferry_cost": money(total("ferry_cost")), "ferry_legs": total("ferry_legs") or 0,
        "system_operations": total("system_operations") or 0, "failed": total("failed") or 0,
        "diverted": total("diverted") or 0, "observed_mission_ids": total("observed_mission_ids") or 0,
    }


def parameters(period, **extra):
    return dict(zip(("start", "end"), period.bounds)) | extra


def ops_cte():
    return operations_sql(OP_COLUMNS)


# The legacy PIREP document may contain megabytes of recorder data. Extract
# requested paths together while reading it, before any sort or aggregation.
# Otto expenses live in settlement. Its SOC identity lives in booking detail.
AMOUNTS = ("aircraft_allocation", "unresolved_awbs", "external_unresolved", "unresolved")
COST_DETAIL = ("costs_blob", "fuel_method", "fuel_policy")
GROUP_DETAIL = ("capacity", "ownership", "training", "soc_service", "expedited_at")
PATHS = {
    "aircraft_allocation": "$.economics.aircraft_allocation",
    "unresolved_awbs": "$.economics.cargo_revenue.unresolved_awbs",
    "external_unresolved": "$.economics.cargo_revenue.exceptions.external_unresolved",
    "unresolved": "$.economics.cargo_revenue.exceptions.unresolved",
    "costs_blob": "$.economics.costs",
    "fuel_method": "$.economics.fuel_settlement.method",
    "fuel_policy": "$.economics.fuel_settlement.policy_enabled",
    "capacity": "$.economics.operating_terms.aircraft.max_payload_lbs",
    "ownership": "$.economics.operating_terms.ownership",
    "training": "$.training",
    "soc_service": "$.soc.service",
    "expedited_at": None,
}


def recorded_sql(source, fields):
    storage = "settlement" if source == "otto" else "detail"
    slots = []
    for name in fields:
        path = PATHS[name]
        if source == "system" and name in ("aircraft_allocation", "costs_blob"):
            path = path.replace("$.economics.", "$.")
        if source == "otto":
            path = path.replace("$.economics.", "$.") if path and path.startswith("$.economics.") else None
        slots.append(path or "$[#]")
    paths = quoted([*slots, "$[#]"])
    return f"CASE WHEN json_valid({storage}) THEN json_extract({storage},{paths}) END"


def projected_ops(fields, *, where="", columns=OP_COLUMNS, indexed=False, only_source=None):
    ops = operations_sql(columns, fields, indexed=indexed, only_source=only_source)
    aliases = []
    for index, field in enumerate(fields):
        value = f"json_extract(recorded,'$[{index}]')"
        if field == "soc_service":
            value = f"CASE WHEN source='otto' THEN otto_service ELSE {value} END"
        if field == "expedited_at":
            value = "expedited"
        aliases.append(f"{value} AS {field}")
    return f"""ops AS ({ops}), projected AS MATERIALIZED (
        SELECT {','.join(columns)},{','.join(aliases)} FROM ops {where})"""


def has_index(con, name):
    return bool(con.execute("SELECT 1 FROM sqlite_schema WHERE type='index' AND name=?", (name,)).fetchone())


UNRESOLVED = """CASE WHEN source='system' THEN 0 ELSE
    COALESCE(unresolved_awbs,0)>0 OR COALESCE(external_unresolved,0)>0 OR COALESCE(unresolved,0)>0
    END AS unresolved_commercial"""

ALLOCATED_COMPLETE = f"({PRICED}) AND cost IS NOT NULL AND aircraft_allocation IS NOT NULL AND NOT unresolved_commercial"
EXPENSE_TOTALS = f"""COUNT(aircraft_allocation) fin03_flights,
    COUNT(*)-COUNT(aircraft_allocation) legacy_flights,
    COUNT(CASE WHEN unresolved_commercial THEN 1 END) unresolved_commercial_flights,
    COUNT(CASE WHEN {ALLOCATED_COMPLETE} THEN 1 END) allocation_covered,
    SUM(CASE WHEN {ALLOCATED_COMPLETE} THEN aircraft_allocation END) aircraft_allocation,
    SUM(CASE WHEN {ALLOCATED_COMPLETE} THEN cost END) direct_expenses,
    SUM(CASE WHEN {ALLOCATED_COMPLETE} THEN {CONTRIBUTION} END) direct_contribution"""


def expense_summary(con, args, *, scheduled=False):
    query_stage(con, "flight_summary")
    where = "WHERE category='Scheduled'" if scheduled else ""
    indexed = has_index(con, HUMAN_INDEX)
    # Aggregate each source before unioning the three small result sets.
    queries = []
    for source in ("human", "otto", "system"):
        ops = projected_ops(AMOUNTS, where=where, columns=SUMMARY_COLUMNS, indexed=indexed, only_source=source)
        queries.append(f"""SELECT * FROM (WITH {ops}, amounts AS (
            SELECT *,{UNRESOLVED} FROM projected)
            SELECT '{source}' source,{SCALARS},{EXPENSE_TOTALS},SUM(payload_lbs) flown
            FROM amounts HAVING COUNT(*)>0)""")
    return con.execute(" UNION ALL ".join(queries), args).fetchall()


def flight_summary(con, period):
    return expense_summary(con, parameters(period))


def allocation_metrics(ops):
    total = aggregate(ops, "aircraft_allocation")
    direct = aggregate(ops, "direct_contribution")
    fin03, legacy = (aggregate(ops, key) or 0 for key in ("fin03_flights", "legacy_flights"))
    return {"expense_basis": "mixed" if fin03 and legacy else "fin03" if fin03 else "legacy" if legacy else "unavailable",
            "fin03_flights": fin03, "legacy_flights": legacy,
            "unresolved_commercial_flights": aggregate(ops, "unresolved_commercial_flights") or 0,
            "allocation_covered": aggregate(ops, "allocation_covered") or 0,
            "direct_expenses": money(aggregate(ops, "direct_expenses")),
            "aircraft_allocation": money(total), "direct_contribution": money(direct),
            "fully_allocated_profit": money(direct - total) if direct is not None and total is not None else None}


def posted(con, period, *, check_orphans=False):
    query_stage(con, "company_postings")
    args = parameters(period)
    company = con.execute("""SELECT kind,COUNT(*) count,COUNT(amount) amount_count,SUM(amount) amount
        FROM company_ledger WHERE time>=:start AND time<:end GROUP BY kind ORDER BY kind""", args)
    ledger = [{**dict(r), "class": ("operating" if r["kind"] in OPERATING_LEDGER else
                                  "investing" if r["kind"] in INVESTING else "unclassified"),
               "amount": money(r["amount"])} for r in company]
    orphan_sql = ""
    if check_orphans:
        index = "INDEXED BY idx_pireps_report_reference" if has_index(con, "idx_pireps_report_reference") else ""
        orphan_sql = f""", COUNT(CASE WHEN kind IN ({PAY_SQL}) AND pirep_id IS NOT NULL
            AND NOT EXISTS (SELECT 1 FROM pireps p {index} WHERE p.id=w.pirep_id) THEN 1 END) orphaned"""
    query_stage(con, "wallet_postings")
    wallet = [dict(row) for row in con.execute(f"""SELECT kind,COUNT(*) count,COUNT(amount) amount_count,
        SUM(amount) amount{orphan_sql} FROM wallet w WHERE time>=:start AND time<:end
        AND kind IN ({PAY_SQL},{MEMO_SQL}) GROUP BY kind ORDER BY kind""", args)]
    return ledger, wallet


def company_metrics(ops, ledger, wallet, period):
    metrics = report_metrics(ops)
    op = sum(r["amount"] or 0 for r in ledger if r["class"] == "operating")
    enterprise = {row["kind"]: -(row["amount"] or 0) for row in ledger if row["kind"] in LEDGER_LABELS}
    operating_groups = {}
    if enterprise:
        fixed_fleet = -sum(r["amount"] or 0 for r in ledger
                          if r["kind"] in ("lease", "wet_lease", "insurance", "insurance_settlement"))
        ground = enterprise.get("enterprise_ground", 0) - sum(r["amount"] or 0 for r in ledger if r["kind"] == "hub_station")
        corporate = enterprise.get("enterprise_corporate", 0)
        operating_groups = dict(fixed_fleet_expense=money(fixed_fleet), ground_expense=money(ground),
            corporate_expense=money(corporate), other_company_operating_expense=money(-op-fixed_fleet-ground-corporate))
    invest = sum(r["amount"] or 0 for r in ledger if r["class"] == "investing")
    unknown = sum(r["amount"] or 0 for r in ledger if r["class"] == "unclassified")
    payroll = sum(r["amount"] or 0 for r in wallet if r["kind"] in TREASURY_PAY)
    memo = sum(r["amount"] or 0 for r in wallet if r["kind"] in MONTHLY_MEMOS)
    stored = aggregate(ops, "stored_profit") or 0
    has_observation = bool(metrics["priced"] or ledger or wallet)
    expenses = (metrics["flight_cost"] or 0) + payroll - op if has_observation else None
    result = (metrics["revenue"] or 0) - expenses if expenses is not None else None
    net = stored - payroll + op + invest + unknown
    metrics.update(operating_expense=money(expenses), operating_result=money(result),
                   operating_margin=ratio(result, metrics["revenue"], 100),
                   **{kind: money(value) for kind, value in enterprise.items()}, **operating_groups,
                   operating_ledger=money(op) if has_observation else None,
                   investing=money(invest) if has_observation else None,
                   unclassified=money(unknown) if has_observation else None,
                   treasury_wallet=money(-payroll) if has_observation else None,
                   monthly_only_wallet=money(-memo) if has_observation else None,
                   stored_profit=money(stored) if metrics["priced"] else None,
                   profit_variance=money(stored - (metrics["contribution"] or 0)) if metrics["priced"] else None,
                   treasury_movement=money(net) if has_observation else None,
                   legacy_monthly_basis=money((result or 0) + invest + unknown - memo) if has_observation else None,
                   average_monthly_expense=ratio(expenses, period.months))
    return {**metrics, **allocation_metrics(ops)}


# The legacy treasury includes all retained qualifying dates, including records
# without usable dates and future-dated records. Show those separately from period cash.
CASH_BRANCHES = (
    ("human", "filed_at", "COALESCE(profit,revenue-COALESCE(cost,0))", "pireps",
     "demo=0 AND review_status='Accepted' AND revenue IS NOT NULL"),
    ("system", "completed_at", "-cost", "system_flights", "status='Completed'"),
    ("otto", "completed_at", "revenue-cost", "otto_flights", "status='Completed'"),
    ("wallet", "time", "-amount", "wallet", f"kind IN ({PAY_SQL})"),
    ("company", "time", "amount", "company_ledger", "1"),
)


CASH = " UNION ALL ".join(f"""
    SELECT '{source}' source, SUM(CASE WHEN {ts}<:start THEN {amount} ELSE 0 END) before,
        SUM(CASE WHEN {ts}>=:start AND {ts}<:end THEN {amount} ELSE 0 END) movement,
        SUM({amount}) all_time, MIN({ts}) first_at, MAX({ts}) last_at,
        SUM(CASE WHEN {ts} IS NULL OR {ts}>=:as_of THEN {amount} ELSE 0 END) outside_as_of,
        COUNT(CASE WHEN {ts} IS NULL THEN 1 END) undated
    FROM {table}{' {human_index}' if source == 'human' else ''} WHERE {scope} HAVING COUNT(*)>0
""" for source, ts, amount, table, scope in CASH_BRANCHES)


def treasury(con, period, capital, as_of, metrics):
    query_stage(con, "treasury")
    index = f"INDEXED BY {HUMAN_INDEX}" if has_index(con, HUMAN_INDEX) else ""
    rows = con.execute(CASH.format(human_index=index), parameters(period, as_of=as_of)).fetchall()
    totals = lambda key: aggregate(rows, key) or 0
    opening = capital + totals("before")
    movement = totals("movement")
    closing = opening + movement
    return {"starting_capital": capital, "opening": money(opening), "closing": money(closing),
            "period_movement": money(movement) if metrics["treasury_movement"] is not None else None,
            "current_legacy_treasury": money(capital + totals("all_time")),
            "outside_as_of": money(totals("outside_as_of")), "undated": totals("undated"),
            "bridge_difference": money(movement - (metrics["treasury_movement"] or 0)),
            "reserve_months": ratio(closing, metrics["average_monthly_expense"]),
            "source_coverage": [dict(r) for r in rows]}


def changes(current, previous):
    values = {}
    same_basis = current["expense_basis"] == previous["expense_basis"] and current["expense_basis"] != "mixed"
    for key in ("revenue", "operating_expense", "operating_result", "operating_margin", "treasury_movement",
                "block_hours", "flights", "cost_per_bh", "profit_per_bh"):
        if not same_basis and key in ("operating_expense", "operating_result", "operating_margin", "cost_per_bh", "profit_per_bh"):
            continue
        a, b = current[key], previous[key]
        if a is not None and b is not None:
            delta = money(a - b)
            values[key] = {"difference": delta, "percent": ratio(delta, b, 100) if a >= 0 and key != "operating_margin" else None}
    return values


def summary(con, period, prior, capital, now, *, check_orphans=False):
    ops = flight_summary(con, period)
    ledger, wallet = posted(con, period, check_orphans=check_orphans)
    metrics = company_metrics(ops, ledger, wallet, period)
    activation = None
    # Preserve the existing historical report shape when enterprise posting is absent.
    if any(key in metrics for key in LEDGER_LABELS) and con.execute(
        "SELECT 1 FROM sqlite_schema WHERE name='enterprise_settings' AND type='table'"
    ).fetchone():
        from enterprise_expenses import settings as enterprise_settings

        _, enterprise = enterprise_settings(con)
        activation = enterprise["effective"]
    previous = None
    if prior:
        old_ledger, old_wallet = posted(con, prior)
        previous = company_metrics(flight_summary(con, prior), old_ledger, old_wallet, prior)
    return {"metrics": metrics, "comparison": previous, "changes": changes(metrics, previous) if previous else {},
            "operations": [{"source": r["source"], **report_metrics([r]), **allocation_metrics([r])} for r in ops],
            "treasury": treasury(con, period, capital, now, metrics), "company_ledger": ledger,
            "wallet": wallet, **({"enterprise_activation": activation} if activation else {})}

def numeric(expr):
    return f"CASE WHEN typeof({expr}) IN ('integer','real') AND abs({expr})<=1e15 THEN {expr} END"


def detail_cte():
    return f"""{projected_ops((*AMOUNTS, *GROUP_DETAIL), where="{filter}")}, classified AS (
        SELECT *, CASE
            WHEN source='system' THEN 'Automatic ferry'
            WHEN source='otto' THEN
                (CASE WHEN category IN ('Otto positioning','Unscheduled Cargo') THEN category ELSE 'Otto cargo' END) ||
                (CASE WHEN expedited_at IS NOT NULL THEN ' (expedited)' ELSE '' END)
            WHEN category='Ferry' THEN 'Human ferry'
            WHEN category='Contract' THEN 'Partner crew placement'
            WHEN category='Scheduled' OR mission_id LIKE 'SOC:%' THEN 'Scheduled'
            WHEN category='Charter' THEN 'Charter'
            WHEN category='Tour' THEN 'Tour'
            WHEN category IN ({MISSION_SQL}) THEN 'Other missions'
            ELSE 'Unallocated' END activity,
          CASE WHEN source IN ('human','otto') AND category IN ({CARGO_CATEGORY_SQL})
               AND NOT COALESCE(training,0) AND payload_lbs>=0 THEN payload_lbs END cargo,
          CASE WHEN typeof(capacity) IN ('integer','real') AND capacity>0 AND capacity<=1e9 THEN capacity END ceiling,
          CASE WHEN source IN ('human','otto') AND mission_id LIKE 'SOC:%' AND typeof(soc_service)='text' THEN soc_service END service,
          {UNRESOLVED}
        FROM projected
    )"""


CARGO = f"""
 COUNT(cargo) cargo_legs,
 SUM(cargo) cargo_lbs,
 COUNT(CASE WHEN cargo IS NOT NULL AND ceiling>0 THEN 1 END) capacity_legs,
 SUM(CASE WHEN cargo IS NOT NULL AND ceiling>0 THEN ceiling END) capacity_lbs,
 SUM(CASE WHEN cargo IS NOT NULL AND ceiling>0 THEN cargo END) capacity_used_lbs,
 COUNT(CASE WHEN cargo IS NOT NULL AND distance_nm>0 THEN 1 END) distance_legs,
 SUM(CASE WHEN cargo IS NOT NULL AND distance_nm>0 THEN cargo*distance_nm/2000.0 END) cargo_ton_nm,
 SUM(CASE WHEN cargo IS NOT NULL AND distance_nm>0 AND ceiling>0 THEN ceiling*distance_nm/2000.0 END) available_ton_nm,
 SUM(CASE WHEN cargo>0 AND distance_nm>0 AND revenue IS NOT NULL THEN cargo*distance_nm/2000.0 END) yield_distance,
 SUM(CASE WHEN cargo>0 AND revenue IS NOT NULL THEN cargo END) yield_lbs,
 SUM(CASE WHEN cargo>0 AND revenue IS NOT NULL THEN revenue END) cargo_revenue,
 SUM(CASE WHEN cargo>0 AND distance_nm>0 AND revenue IS NOT NULL THEN revenue END) yield_revenue,
 SUM(CASE WHEN cargo>0 AND distance_nm>0 AND cost IS NOT NULL AND ({PRICED}) THEN cargo*distance_nm/2000.0 END) cost_distance,
 SUM(CASE WHEN cargo>0 AND distance_nm>0 AND cost IS NOT NULL AND ({PRICED}) THEN cost END) cargo_cost,
 SUM(CASE WHEN cargo IS NOT NULL AND ceiling>0 AND distance_nm>0 AND cost IS NOT NULL AND ({PRICED})
          THEN ceiling*distance_nm/2000.0 END) cost_capacity_distance,
 SUM(CASE WHEN cargo IS NOT NULL AND ceiling>0 AND distance_nm>0 AND cost IS NOT NULL AND ({PRICED})
          THEN cost END) capacity_cost,
 SUM(CASE WHEN cargo>0 AND distance_nm>0 AND fuel_used_lbs>0 THEN fuel_used_lbs END) cargo_fuel,
 SUM(CASE WHEN cargo>0 AND distance_nm>0 AND fuel_used_lbs>0 THEN cargo*distance_nm/2000.0 END) fuel_distance
"""
GROUPS = {
    "asset": ("asset_id", "MAX(registration) registration,MAX(aircraft) aircraft", "NULLIF(asset_id,'') key"),
    "type": ("aircraft", "NULL aircraft_label", "NULLIF(aircraft,'') key"),
    "route": ("dep,arr", "dep,arr", "CASE WHEN dep IS NOT NULL AND arr IS NOT NULL THEN dep||'/'||arr END key"),
    "service": ("service", "NULL service_label", "service key"),
    "activity": ("activity", "NULL activity_label", "activity key"),
    "ownership": ("ownership", "NULL ownership_label", "ownership key"),
}
GROUP_SORTS = {
    "contribution": "SUM(CASE WHEN revenue IS NOT NULL THEN revenue ELSE 0 END)-SUM(CASE WHEN revenue IS NOT NULL THEN COALESCE(cost,0) ELSE 0 END)",
    "revenue": "revenue", "cost": "cost", "flights": "flights", "hours": "block_minutes", "key": "key",
}


def cargo_metrics(row):
    return {"cargo_legs": row["cargo_legs"], "capacity_legs": row["capacity_legs"],
            "distance_legs": row["distance_legs"], "cargo_lbs": row["cargo_lbs"], "capacity_lbs": row["capacity_lbs"],
            "cargo_ton_nm": money(row["cargo_ton_nm"]), "available_ton_nm": money(row["available_ton_nm"]),
            "cargo_tonne_km": ratio(row["cargo_ton_nm"], 1, 0.90718474 * 1.852),
            "load_factor": ratio(row["capacity_used_lbs"], row["capacity_lbs"], 100),
            "cargo_revenue": money(row["cargo_revenue"]),
            "yield_per_kg": ratio(row["cargo_revenue"], row["yield_lbs"], 1 / 0.45359237),
            "yield_per_ton_nm": ratio(row["yield_revenue"], row["yield_distance"]),
            "cost_per_ton_nm": ratio(row["cargo_cost"], row["cost_distance"]),
            "cost_per_available_ton_nm": ratio(row["capacity_cost"], row["cost_capacity_distance"]),
            "fuel_lbs_per_ton_nm": ratio(row["cargo_fuel"], row["fuel_distance"])}


FILTER_FIELDS = {"asset": "asset_id", "type": "aircraft", "origin": "dep", "destination": "arr", "category": "category",
                 "source": "source", "service": "service", "ownership": "ownership", "activity": "activity"}


def grouped(con, period, filters, *, group, sort="contribution", direction="desc", limit=MAX_PAGE, cargo=False):
    query_stage(con, "grouped_flights")
    fields, labels, key = GROUPS[group]
    conditions = {name: FILTER_FIELDS[name] for name in filters}
    # These fields depend on the recorded detail or the activity classification.
    raw = [f"{field}=:{name}" for name, field in conditions.items() if name not in ("service", "ownership", "activity")]
    where = "WHERE " + " AND ".join(raw) if raw else ""
    projected = [f"{conditions[name]}=:{name}" for name in ("service", "ownership", "activity") if name in filters]
    detailed = cargo or group in ("activity", "service", "ownership") or bool(projected)
    cte = detail_cte().format(filter=where) if detailed else (
        f"{projected_ops(AMOUNTS, where=where)}, classified AS (SELECT *,{UNRESOLVED} FROM projected)")
    query = f"""WITH {cte}
        SELECT {key}, {labels},{SCALARS},{EXPENSE_TOTALS}{',' + CARGO if cargo else ''}
        FROM classified {'WHERE ' + ' AND '.join(projected) if projected else ''} GROUP BY {fields}
        ORDER BY {GROUP_SORTS[sort]} {direction}, key LIMIT :limit"""
    rows = con.execute(query, parameters(period, **filters, limit=limit + 1)).fetchall()
    data = []
    for row in rows[:limit]:
        item = {"key": row["key"], **{k: row[k] for k in ("registration", "aircraft", "dep", "arr") if k in row.keys()},
                **report_metrics([row]), **allocation_metrics([row])}
        if cargo:
            item.update(cargo_metrics(row))
        data.append(item)
    return {"rows": data, "truncated": len(rows) > limit}


def cost_details(con, period, source_filter=None, *, hours=None):
    query_stage(con, "flight_costs")
    # Extract only documented numeric lines from the small cost object.
    # Unknown components and incomplete breakdowns stay in the residual.
    def cost_value(key):
        return numeric(f"json_extract(cost_json,'$.{key}')")

    lines = ",\n".join(f"SUM({cost_value(key)}) {key}" for key in COST_KEYS)
    incident = "+".join(f"COALESCE({cost_value(key)},0)" for key in INCIDENT_KEYS)
    fuel = cost_value("fuel")
    source_where = "AND source=:source" if source_filter else ""
    where = f"WHERE ({PRICED}) {source_where}"
    columns = ("source", "block_min", "fuel_used_lbs", "revenue", "cost")
    ops = projected_ops((*AMOUNTS, *COST_DETAIL), where=where, columns=columns)
    comparison_totals = """, SUM(CASE WHEN block_min>0 AND cost IS NOT NULL THEN cost END) block_cost,
        SUM(CASE WHEN block_min>0 AND cost IS NOT NULL THEN block_min END) cost_minutes""" if hours is not None else ""
    query = f"""WITH {ops}, costs AS MATERIALIZED (
        SELECT source,cost,block_min,fuel_used_lbs,fuel_method,fuel_policy,aircraft_allocation,{UNRESOLVED},
            CASE WHEN json_valid(costs_blob) THEN CASE WHEN json_type(costs_blob)='object' THEN costs_blob END END cost_json
        FROM projected
    )
        SELECT source,COUNT(*) priced,COUNT(cost_json) detail_covered,SUM(COALESCE(cost,0)) scalar,
        COUNT(aircraft_allocation) fin03_flights,COUNT(*)-COUNT(aircraft_allocation) legacy_flights,
        COUNT(CASE WHEN unresolved_commercial THEN 1 END) unresolved_commercial_flights,
        {lines}, SUM(CASE WHEN cost_json IS NOT NULL THEN {incident} END) incidents,
        COUNT(CASE WHEN fuel_method='weighted_average' THEN 1 END) inventory_settlements,
        COUNT(CASE WHEN fuel_method='departure_price' AND fuel_policy=1 THEN 1 END) fuel_fallbacks,
        SUM(CASE WHEN fuel_used_lbs>0 AND {fuel} IS NOT NULL THEN {fuel} END) matched_fuel_cost,
        SUM(CASE WHEN fuel_used_lbs>0 AND {fuel} IS NOT NULL THEN fuel_used_lbs END) matched_fuel_lbs{comparison_totals}
        FROM costs GROUP BY source"""
    result = []
    for row in con.execute(query, parameters(period, source=source_filter)):
        if hours is not None:
            hours[row["source"]] = (row["cost_minutes"], row["block_cost"])
        keys = (*COST_KEYS, "incidents")
        residual = row["scalar"] - sum(row[key] or 0 for key in keys)
        result.append({"source": row["source"], "priced": row["priced"], "detail_covered": row["detail_covered"],
                       **{key:row[key] for key in ("fin03_flights", "legacy_flights", "unresolved_commercial_flights")},
                       **{key: money(row[key]) for key in keys}, "unclassified_flight_cost": money(residual),
                       "inventory_settlements": row["inventory_settlements"], "fuel_fallbacks": row["fuel_fallbacks"],
                       "matched_fuel_cost": money(row["matched_fuel_cost"]), "matched_fuel_lbs": row["matched_fuel_lbs"],
                       "fuel_cost_per_lb": ratio(row["matched_fuel_cost"], row["matched_fuel_lbs"])})
    return result


def variance(q1, c1, q0, c0):
    if q1 is None or q0 is None or min(q1, q0) <= 0 or c1 is None or c0 is None:
        return None
    activity, unit = (q1 - q0) * c0 / q0, q1 * (c1 / q1 - c0 / q0)
    return {"quantity_effect": money(activity), "unit_effect": money(unit), "change": money(c1 - c0)}


def cost_report(con, period, prior, source=None):
    current_hours, earlier_hours = {}, {}
    lines = cost_details(con, period, source, hours=current_hours if prior else None)
    ledger, wallet = posted(con, period)
    comparisons = []
    if prior:
        previous = {r["source"]: r for r in cost_details(con, prior, source, hours=earlier_hours)}
        for row in lines:
            key = row["source"]
            before = previous.get(key)
            if before:
                models = lambda item: {kind for kind in ("fin03_flights", "legacy_flights") if item[kind]}
                comparable = len(models(row)) == 1 and models(row) == models(before)
                comparisons.append({"source": key, "fuel": variance(row["matched_fuel_lbs"], row["matched_fuel_cost"],
                                      before["matched_fuel_lbs"], before["matched_fuel_cost"]),
                                    "flight": variance(*current_hours[key], *earlier_hours[key]) if comparable else None})
    return {"flight_costs": lines, "company_ledger": ledger, "wallet": wallet, "variances": comparisons}


def fleet_columns(con, alias=""):
    columns = {row[1] for row in con.execute("PRAGMA table_info(airframes)")}
    def column(name):
        return alias + name if name in columns else "NULL"
    return column


def fleet_position(con, now):
    query_stage(con, "fleet_position")
    column = fleet_columns(con)
    ownership = f"COALESCE({column('ownership')},'owned')"
    holdings = [dict(r) for r in con.execute(f"""SELECT {ownership} ownership,status,COUNT(*) aircraft,
        COUNT(CASE WHEN fuel_continuity=1 AND {ownership}='owned'
            AND fuel_onboard_lbs>=0 AND fuel_value_usd>=0 AND fuel_updated_at>0 AND fuel_updated_at<=? THEN 1 END) fuel_observed,
        SUM(CASE WHEN fuel_continuity=1 AND {ownership}='owned'
            AND fuel_onboard_lbs>=0 AND fuel_value_usd>=0 AND fuel_updated_at>0 AND fuel_updated_at<=? THEN fuel_value_usd END) fuel_value
        FROM airframes GROUP BY {ownership},status ORDER BY ownership,status""", (now, now))]
    in_service = sum(r["aircraft"] for r in holdings if r["status"] not in (None, "On order", "Retired"))
    # Same grounding and overdue inspection checks as dated dispatch. A
    # recorded Booked status is already outside this eligible cohort.
    from schedule_operations import AVAILABLE_TAIL
    available = con.execute(f"SELECT COUNT(*) FROM airframes f WHERE {AVAILABLE_TAIL}", (now,)).fetchone()[0]
    return {"holdings": holdings, "in_service": in_service, "available": available,
            "availability": ratio(available, in_service, 100),
            "fuel_value": money(aggregate(holdings, "fuel_value")), "fuel_observed": aggregate(holdings, "fuel_observed") or 0}


def current_fleet(con, now, filters):
    query_stage(con, "current_fleet")
    column = fleet_columns(con, "f.")
    ownership = f"COALESCE({column('ownership')},'owned')"
    conditions = {"asset": "f.asset_id", "type": "f.type", "ownership": ownership}
    where = " AND ".join(f"{column}=:{key}" for key, column in conditions.items() if key in filters)
    rows = con.execute(f"""SELECT f.asset_id,f.reg,f.type,f.status,{ownership} ownership,
        {column('lease_rate')} lease_rate,{column('next_payment')} next_payment,{column('lease_until')} lease_until,
        (SELECT p.filed_at FROM pireps p INDEXED BY idx_pireps_asset_filed
            WHERE p.asset_id=f.asset_id AND p.demo=0 AND p.review_status='Accepted' AND p.filed_at<:now
            ORDER BY p.filed_at DESC LIMIT 1) last_human,
        (SELECT s.completed_at FROM system_flights s WHERE s.asset_id=f.asset_id
            AND s.status='Completed' AND s.completed_at<:now ORDER BY s.completed_at DESC LIMIT 1) last_system
        FROM airframes f {'WHERE ' + where if where else ''} ORDER BY f.reg LIMIT :limit""",
                       {"now": now, "limit": MAX_PAGE + 1, **filters}).fetchall()
    data = []
    for row in rows[:MAX_PAGE]:
        item = dict(row)
        last = max(item.pop("last_human") or 0, item.pop("last_system") or 0)
        item["days_since_operation"] = ratio(now - last, 86400) if last else None
        item["last_operation"] = last or None
        data.append(item)
    return {"rows": data, "truncated": len(rows) > MAX_PAGE}


def schedule_cohort(con, objects, period, now, late_hours, service=None):
    query_stage(con, "schedule_cohort")
    if not {"soc_operating_mode", "soc_sector", "soc_cancellation", "soc_retention"} <= objects:
        return {"status": "unavailable", "reason": "Dated scheduled records are unavailable."}
    mode = con.execute("SELECT mode,lifecycle_since FROM soc_operating_mode WHERE id=1").fetchone()
    # Retention records have no per-leg timestamps and only cover complete UTC
    # departure days falling inside the selection. Their protected prune path
    # never removes a sector with a linked PIREP.
    params = parameters(period, cutoff=now - late_hours * 3600, now=now, service=service)
    rows = con.execute("""WITH live AS (
        SELECT s.service,CASE WHEN c.id IS NOT NULL THEN 'cancelled' ELSE s.state END state,
          CASE WHEN s.arr>:now OR s.dep>:cutoff THEN 1 ELSE 0 END immature,
          EXISTS(SELECT 1 FROM pireps p WHERE p.mission_id='SOC:'||s.id AND p.demo=0
            AND p.review_status='Accepted' AND p.filed_at<:now AND p.arr=s.destination
            AND COALESCE(p.status,'') NOT IN ('Failed','Diverted')) completed,
          EXISTS(SELECT 1 FROM pireps p WHERE p.mission_id='SOC:'||s.id AND p.demo=0
            AND p.review_status='Pending' AND p.filed_at<:now) pending
        FROM soc_sector s LEFT JOIN soc_cancellation c ON c.id=s.id
        WHERE s.dep>=:start AND s.dep<:end AND (:service IS NULL OR s.service=:service)
    ), cohort AS (
        SELECT service,state,immature,completed,pending,1 sectors,0 pruned FROM live
        UNION ALL
        SELECT service,state,0,0,0,sectors,sectors FROM soc_retention
        WHERE departure_day>=date(:start,'unixepoch') AND departure_day<=date(:end,'unixepoch')
          AND CAST(strftime('%s',departure_day) AS INTEGER)>=:start AND CAST(strftime('%s',departure_day) AS INTEGER)+86400<=:end
          AND CAST(strftime('%s',departure_day) AS INTEGER)+86400<=:cutoff AND (:service IS NULL OR service=:service)
    )
    SELECT service,SUM(sectors) documented,SUM(pruned) pruned,
        SUM(CASE WHEN state='planned' AND immature=0 THEN sectors ELSE 0 END) mature,
        SUM(CASE WHEN state='planned' AND immature=1 THEN sectors ELSE 0 END) immature,
        SUM(CASE WHEN state='planned' AND immature=0 THEN completed ELSE 0 END) completed,
        SUM(CASE WHEN state='planned' AND immature=0 AND completed=0 THEN pending ELSE 0 END) pending,
        SUM(CASE WHEN state='cancelled' THEN sectors ELSE 0 END) cancelled,
        SUM(CASE WHEN state='withdrawn' THEN sectors ELSE 0 END) withdrawn
    FROM cohort GROUP BY service ORDER BY service LIMIT :limit""", dict(params, limit=MAX_PAGE + 1)).fetchall()
    data = [{**dict(r), "completion": ratio(r["completed"], r["mature"], 100)} for r in rows[:MAX_PAGE]]
    return {"status": "partial" if rows else "unavailable", "mode": mode["mode"] if mode else None,
            "lifecycle_since": mode["lifecycle_since"] if mode else None, "late_hours": late_hours,
            "rows": data, "truncated": len(rows) > MAX_PAGE,
            "reason": "Documented dated service only. Retained totals cover complete UTC days. Legacy completion and on-time rates are unavailable."}


def stock(con, objects, now):
    query_stage(con, "cargo_stock")
    if not {"cargo_shipments", "cargo_movements"} <= objects:
        return None
    from cargo_network import waiting_clocks_sql
    return [dict(r) for r in con.execute(waiting_clocks_sql(unreserved=True) + """
        SELECT status,COUNT(*) shipment_records,SUM(CASE WHEN gross_weight_lbs>=0 THEN gross_weight_lbs END) stock_lbs,
            COUNT(customer_deadline) recorded_promises,COUNT(CASE WHEN customer_deadline<:now THEN 1 END) overdue_promises,
            COUNT(CASE WHEN station_since>0 AND station_since<=:now THEN 1 END) dwell_covered,
            AVG(CASE WHEN station_since>0 AND station_since<=:now THEN (:now-station_since)/3600.0 END) dwell_hours,
            COUNT(CASE WHEN station_since>0 AND station_since+:dwell<:now THEN 1 END) dwell_over_72h
        FROM normalized GROUP BY status ORDER BY status""", {"now": now, "dwell": 72 * 3600})]


def retained_deliveries(con, objects, period):
    query_stage(con, "cargo_deliveries")
    if not {"cargo_shipments", "cargo_movements"} <= objects:
        return None
    # A delivered status alone has no historical timestamp. Confirm the
    # retained, currently accepted arrival, and count its shipment once across
    # repeat filing or reinstatement. Counts describe records, not orders.
    otto = """OR (m.pirep_id IS NULL AND m.event_key LIKE 'OTTO:%' AND EXISTS (
        SELECT 1 FROM otto_flights f WHERE f.status='Completed'
        AND f.id=json_extract(CASE WHEN json_valid(m.details) THEN m.details END,'$.otto_id')
        AND m.event_key='OTTO:' || f.id || ':arrival:' || m.shipment_id))""" if "otto_flights" in objects else ""
    eligible = f"""m.event_type='FLIGHT_ARRIVAL' AND m.status IN ('DELIVERED','DELIVERED_LATE')
        AND (EXISTS (SELECT 1 FROM pireps p WHERE p.id=m.pirep_id AND p.demo=0 AND p.review_status='Accepted') {otto})"""
    row = con.execute(f"""SELECT COUNT(*) shipment_records,
        SUM(CASE WHEN s.gross_weight_lbs>=0 THEN s.gross_weight_lbs END) delivered_weight_lbs,
        COUNT(CASE WHEN a.status='DELIVERED_LATE' THEN 1 END) late_awbs,
        SUM(CASE WHEN a.status='DELIVERED_LATE' AND s.gross_weight_lbs>=0 THEN s.gross_weight_lbs ELSE 0 END) late_weight_lbs
    FROM cargo_movements a JOIN cargo_shipments s ON s.id=a.shipment_id
    WHERE a.event_time>=:start AND a.event_time<:end
        AND s.status IN ('DELIVERED','DELIVERED_LATE') AND ({eligible.replace("m.", "a.")})
        AND NOT EXISTS (SELECT 1 FROM cargo_movements m
            WHERE m.shipment_id=a.shipment_id AND m.event_time<=a.event_time
            AND (m.event_time,m.id)<(a.event_time,a.id) AND ({eligible}))""",
                      parameters(period)).fetchone()
    return dict(row) if row["shipment_records"] else None


ACMI_OBJECTS = {"acmi_contracts", "acmi_customers", "acmi_contract_terms", "acmi_tiers", "acmi_terms_models"}


def commercial(con, objects, period, enabled, filters, limit=MAX_PAGE):
    query_stage(con, "commercial_terms")
    if not enabled or not ACMI_OBJECTS <= objects:
        return {"status": "unavailable", "reason": "Managed ACMI is disabled or its commercial tables are unavailable."}
    args = parameters(period, **{"customer": None, "contract": None, **filters}, limit=limit + 1)
    scope = """FROM acmi_contracts c JOIN acmi_customers u ON u.id=c.customer_id
        LEFT JOIN acmi_contract_terms t ON t.contract_id=c.id AND t.version=c.current_version
        LEFT JOIN acmi_terms_models m ON m.contract_id=t.contract_id AND m.version=t.version
        LEFT JOIN acmi_tiers tier ON tier.contract_id=c.id AND tier.version=c.current_version AND tier.ordinal=c.current_tier
        WHERE c.status!='draft' AND c.starts_at<:end AND c.ends_at>:start
          AND (:customer IS NULL OR u.id=:customer OR u.code=:customer)
          AND (:contract IS NULL OR c.id=:contract)"""
    totals = dict(con.execute("""SELECT COUNT(*) contracts,COUNT(DISTINCT u.id) customers,
        COUNT(tier.rate_cents) covered_contracts,
        SUM(tier.target_minutes*tier.rate_cents/6000.0) planned_target_value """ + scope, args).fetchone())
    rows = con.execute("""SELECT c.id contract_id,c.name contract,u.name customer,u.code customer_code,c.status,
        c.starts_at,c.ends_at,c.base,c.approved_aircraft_count,t.eligible_types,m.service_model,m.aircraft_commitment,
        tier.target_minutes,tier.rate_cents,tier.name tier,t.cost_policy,
        tier.target_minutes*tier.rate_cents/6000.0 planned_target_value """
        + scope + " ORDER BY c.ends_at,c.id LIMIT :limit", args).fetchall()
    customers = [] if limit == MAX_EXPORT else [dict(r) for r in con.execute("""SELECT u.code customer_code,u.name customer,
        COUNT(*) contracts,COUNT(tier.rate_cents) covered_contracts,
        SUM(tier.target_minutes*tier.rate_cents/6000.0) planned_target_value """ + scope +
        " GROUP BY u.id ORDER BY planned_target_value DESC,u.code LIMIT :limit", args)]
    for customer in customers:
        customer["planned_share"] = ratio(customer["planned_target_value"], totals["planned_target_value"], 100)
        customer["planned_target_value"] = money(customer["planned_target_value"])
    totals["planned_target_value"] = money(totals["planned_target_value"])
    import json
    data = []
    for row in rows[:limit]:
        item = dict(row)
        item["eligible_types"] = ", ".join(json.loads(item["eligible_types"] or "[]"))
        item["cost_policy"] = ", ".join(f"{k}={v}" for k, v in json.loads(item["cost_policy"] or "{}").items())
        item["target_hours"] = ratio(item.pop("target_minutes"), 60)
        item["hourly_rate"] = ratio(item.pop("rate_cents"), 100)
        item["planned_target_value"] = money(item["planned_target_value"])
        data.append(item)
    return {"status": "partial", "reason": "Current recorded award and tier terms overlapping the period. Targets are conditional. Actual settlement, utilization, credits and fulfillment require authoritative ACMI operations.",
            "rows": data, "truncated": len(rows) > limit, "totals": totals, "customers": customers[:limit]}


TRANSACTIONS = f"""
 SELECT filed_at ts,'human' source,CAST(id AS TEXT) id,'flight' kind,'flight' class,
    COALESCE(profit,revenue-COALESCE(cost,0)) amount,revenue,cost
 FROM pireps {{human_index}}
 WHERE demo=0 AND review_status='Accepted' AND revenue IS NOT NULL AND filed_at>=:start AND filed_at<:end
 UNION ALL
 SELECT completed_at,'system',id,'automatic_ferry','flight',-cost,revenue,cost
 FROM system_flights WHERE status='Completed' AND completed_at>=:start AND completed_at<:end
 UNION ALL
 SELECT completed_at,'otto',id,
    (CASE WHEN loading_mode='positioning' THEN 'otto_positioning'
          WHEN source_id LIKE 'positioning:%' THEN 'otto_unscheduled_cargo' ELSE 'otto_cargo' END) ||
    (CASE WHEN expedited_at IS NOT NULL THEN '_expedited' ELSE '' END),'flight',revenue-cost,revenue,cost
 FROM otto_flights WHERE status='Completed' AND completed_at>=:start AND completed_at<:end
 UNION ALL
 SELECT time,'wallet',CAST(id AS TEXT),kind,CASE WHEN kind IN ({PAY_SQL}) THEN 'payroll' ELSE 'memo' END,
    -amount,NULL,NULL FROM wallet WHERE time>=:start AND time<:end AND (kind IN ({PAY_SQL}) OR :memo)
 UNION ALL
 SELECT time,'company',CAST(id AS TEXT),kind,CASE WHEN kind IN ({LEDGER_SQL}) THEN 'operating'
    WHEN kind IN ({CAPITAL_SQL}) THEN 'investing' ELSE 'unclassified' END,
    amount,NULL,NULL FROM company_ledger WHERE time>=:start AND time<:end
"""


def transaction_ledger(con, period, filters, *, cursor=None, limit=50, detail=None):
    query_stage(con, "ledger_detail" if detail else "ledger_totals")
    where = """(:source IS NULL OR source=:source) AND (:kind IS NULL OR kind=:kind)
               AND (:class IS NULL OR class=:class)"""
    args = parameters(period, **{"source": None, "kind": None, "class": None, "memo": 0, **filters},
                      limit=limit + 1, before=cursor[0] if cursor else None,
                      old_source=cursor[1] if cursor else None, old_id=cursor[2] if cursor else None)
    index = f"INDEXED BY {HUMAN_INDEX}" if has_index(con, HUMAN_INDEX) else ""
    with_sql = f"WITH tx AS ({TRANSACTIONS.format(human_index=index)})"
    projection = """ts,source,id,kind,class,amount,revenue,cost,
                     CASE WHEN class!='memo' THEN amount END treasury_amount"""
    if detail:
        row = con.execute(f"{with_sql} SELECT {projection} FROM tx WHERE source=:drill_source AND id=:drill_id",
                          dict(args, drill_source=detail[0], drill_id=detail[1])).fetchone()
        transaction = dict(row) if row else None
        if transaction and detail[0] in ("human", "otto"):
            from cargo_network import shipment_data

            if detail[0] == "human":
                raw = con.execute("""SELECT CASE WHEN json_valid(detail) THEN
                    json_extract(detail,'$.economics.cargo_revenue','$.dispatch.shipments') END
                    FROM pireps WHERE id=?""", (detail[1],)).fetchone()
                from json import loads
                commercial, shipments = loads(raw[0]) if raw and raw[0] else (None, None)
                economy = {"cargo_revenue": commercial}
                cargo_flight = bool(shipments)
            else:
                raw = con.execute("SELECT settlement FROM otto_flights WHERE id=?", (detail[1],)).fetchone()
                economy = shipment_data(raw[0]) if raw else {}
                cargo_flight = transaction["kind"] not in ("otto_positioning", "otto_positioning_expedited")
            if commercial := economy.get("cargo_revenue"):
                from cargo_revenue import display_estimate

                transaction["cargo_allocation"] = {**commercial, "shipments": [
                    {**shipment, **display_estimate(shipment)} for shipment in commercial.get("shipments", ())]}
            elif cargo_flight:
                transaction["cargo_coverage"] = "AWB allocations unavailable in retained settlement"
        return {"transaction": transaction}
    totals = con.execute(f"""{with_sql} SELECT COUNT(*) transactions,COUNT(amount) covered,
        SUM(amount) total,SUM(CASE WHEN class!='memo' THEN amount END) treasury_total,
        SUM(CASE WHEN class='unclassified' THEN amount END) unclassified
        FROM tx WHERE {where}""", args).fetchone()
    query_stage(con, "ledger_page")
    rows = con.execute(f"""{with_sql} SELECT {projection} FROM tx WHERE {where}
        AND (:before IS NULL OR (ts,source,id)<(:before,:old_source,:old_id))
        ORDER BY ts DESC,source DESC,id DESC LIMIT :limit""", args).fetchall()
    last = rows[limit - 1] if len(rows) > limit else None
    return {"rows": [dict(r) for r in rows[:limit]], "totals": dict(totals),
            "cursor": [last["ts"], last["source"], last["id"]] if last else None,
            "truncated": last is not None}


def trend_costs(con, period):
    query_stage(con, "trend_costs")
    human = {key: numeric(f"json_extract(detail,'$.economics.costs.{key}')") for key in ("fuel", "maintenance")}
    system = {key: numeric(f"json_extract(detail,'$.costs.{key}')") for key in ("fuel", "maintenance")}
    rows = con.execute(f"""SELECT SUM(fuel) fuel,SUM(maintenance) maintenance FROM (
        SELECT CASE WHEN json_valid(detail) THEN {human['fuel']} END fuel,
               CASE WHEN json_valid(detail) THEN {human['maintenance']} END maintenance
        FROM pireps WHERE demo=0 AND review_status='Accepted' AND revenue IS NOT NULL AND filed_at>=:start AND filed_at<:end
        UNION ALL
        SELECT CASE WHEN json_valid(detail) THEN {system['fuel']} END,
               CASE WHEN json_valid(detail) THEN {system['maintenance']} END
        FROM system_flights WHERE status='Completed' AND completed_at>=:start AND completed_at<:end
        UNION ALL
        SELECT json_extract(settlement,'$.costs.fuel'),json_extract(settlement,'$.costs.maintenance')
        FROM otto_flights WHERE status='Completed' AND completed_at>=:start AND completed_at<:end)""",
                       parameters(period)).fetchone()
    return {key: money(rows[key]) for key in ("fuel", "maintenance")}


def trend_cargo(con, period):
    query_stage(con, "trend_cargo")
    row = con.execute(f"""WITH {detail_cte().format(filter="WHERE source IN ('human','otto')")}
        SELECT {CARGO} FROM classified""", parameters(period)).fetchone()
    return cargo_metrics(row)


def trends(con, period, now, capital, *, detail=None, offset=0):
    quarters = trend_periods(period, datetime.fromtimestamp(now, timezone.utc))
    if detail:
        # Keep each optional deep trend on two fiscal quarters. A reader never
        # holds a SQLite snapshot across the full eight quarters of PIREP JSON.
        begin = 6 - offset * 2
        projection = trend_costs if detail == "costs" else trend_cargo
        rows = [{"period": quarter.metadata(), **projection(con, quarter)}
                for quarter in quarters[begin:begin + 2]]
        return {"rows": rows, "dataset": detail, "offset": offset}
    rows = []
    for quarter in quarters:
        ledger, wallet = posted(con, quarter)
        ops = flight_summary(con, quarter)
        figures = company_metrics(ops, ledger, wallet, quarter)
        rows.append({"period": quarter.metadata(), **figures})
    # One all-source opening scan for the series. Subsequent closing balances
    # roll forward using the exact quarter movement from the same snapshot.
    history = treasury(con, quarters[0], capital, now, rows[0])
    running = history["opening"]
    for row in rows:
        running += row["treasury_movement"] or 0
        row["treasury"] = money(running)
    return {"rows": rows, "dataset": "summary", "source_coverage": history["source_coverage"]}
