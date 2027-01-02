"""Staff Finance Center authorization, request validation and response projections."""
from collections import OrderedDict, deque
import csv
from datetime import datetime, timezone
import io
import json
from math import isfinite
import re
from threading import BoundedSemaphore, Lock
from time import monotonic

from flask import Blueprint, Response, jsonify, request, session

import acmi
import auth
import company
import economics
import finance_reporting as reporting
import finance_scenarios
import schedule_operations
import staff_capabilities as capabilities
from finance_periods import requested

PERIOD_KEYS = {"period", "quarter", "year", "start", "end", "compare"}
GROUPS = {"fleet": {"asset", "type", "ownership"}, "network": {"route", "service", "activity"}}
FILTERS = {
    "fleet": {"asset", "type", "ownership", "source"}, "network": {"origin", "destination", "service", "category", "source", "activity"},
    "commercial": {"customer", "contract"}, "costs": {"source"}, "ledger": {"source", "kind", "class", "memo"},
}
EXTRA = {
    "statements": {"detail"},
    "fleet": {"group", "sort", "direction", "drill"}, "network": {"group", "sort", "direction", "drill"},
    "ledger": {"cursor", "limit"}, "trends": {"cost_trend", "cargo_trend", "trend_offset"},
}
LEDGER_SOURCES = {"human", "system", "otto", "wallet", "company"}
SOURCES = {"human", "system", "otto"}
LEDGER_CLASSES = {"operating", "investing", "payroll", "flight", "unclassified", "memo"}
BASICS = {"overview", "statements"}
READ_ERRORS = {
    "sqlite_busy": ("database_busy", "The logbook is temporarily busy. Try again shortly."),
    "sqlite_locked": ("database_busy", "The logbook is temporarily busy. Try again shortly."),
    "deadline": ("report_deadline", "Finance reached its execution time limit for this report. Refresh to try again."),
    "schema": ("report_schema", "The logbook schema is unavailable for Finance. Contact a PAC administrator."),
    "invalid_sql": ("report_schema", "Finance could not read the reporting schema. Contact a PAC administrator."),
    "database": ("report_database", "Finance could not read the logbook. Contact a PAC administrator."),
    "file_access": ("report_database", "The logbook is unavailable for Finance. Try again shortly."),
    "replaced": ("logbook_changed", "The logbook changed while Finance was reading it. Refresh to try again."),
}
EXPENSE_COLUMNS = ("expense_basis", "legacy_flights", "fin03_flights", "unresolved_commercial_flights", "allocation_covered",
                   "direct_expenses", "direct_contribution", "aircraft_allocation", "fully_allocated_profit")
EXPORT_COLUMNS = {
    "fleet": ("key", "registration", "aircraft", "flights", "priced", "cost_covered", "block_hours",
              "revenue", "flight_cost", "contribution", "flight_margin", "revenue_per_bh", "cost_per_bh",
              "profit_per_bh", "fuel_burn_lbs", "fuel_lbs_per_bh", "ferry_legs", "ferry_cost", *EXPENSE_COLUMNS),
    "network": ("key", "dep", "arr", "flights", "priced", "block_hours", "revenue", "flight_cost", "contribution",
                "flight_margin", "revenue_per_bh", "cost_per_bh", "profit_per_bh", "cargo_lbs", "capacity_lbs",
                "cargo_legs", "capacity_legs", "distance_legs", "load_factor", "cargo_ton_nm", "cargo_tonne_km",
                "available_ton_nm", "cargo_revenue", "yield_per_kg", "yield_per_ton_nm", "cost_per_ton_nm",
                "cost_per_available_ton_nm", *EXPENSE_COLUMNS),
    "commercial": ("contract_id", "contract", "customer", "customer_code", "status", "starts_at", "ends_at", "base",
                   "approved_aircraft_count", "eligible_types", "service_model", "aircraft_commitment",
                   "tier", "target_hours", "hourly_rate", "planned_target_value", "cost_policy"),
    "ledger": ("ts", "source", "id", "kind", "class", "amount", "treasury_amount", "revenue", "cost"),
    "trends": ("quarter", "period_start", "period_end_exclusive", "incomplete", "flights", "priced", "block_hours",
               "revenue", "flight_cost", "operating_expense", "operating_result", "operating_margin",
               "fixed_fleet_expense", "ground_expense", "corporate_expense", "other_company_operating_expense",
               "enterprise_ground", "enterprise_corporate", "cost_per_bh", "profit_per_bh", "treasury_movement", "treasury", "fuel", "maintenance",
               "cargo_lbs", "capacity_lbs", "cargo_legs", "capacity_legs", "cargo_ton_nm", "load_factor",
               "yield_per_ton_nm", "cost_per_ton_nm", *EXPENSE_COLUMNS),
}

NOTES = {
    "overview": ["Accepted, non-demo PIREPs use UTC filing time. Automatic ferries use completion time and modeled fuel and hours.",
                 "Revenue, costs and balances reflect retained records as of this request. Empty intervals with unverified coverage leave financial values blank."],
    "statements": ["Flight costs are stored simulation amounts. Pilot treasury payouts and signed company operating adjustments are separate.",
                   "Purchases, conversions and sales appear in investing. Per diem and campaign rewards reduce the legacy monthly result only.",
                   "Financial Position shows current fleet observations. True cash flow, equity, depreciation, liabilities and accrual net income are unavailable."],
    "fleet": ["Historical results use recorded asset IDs. Former, reused and unidentified registrations remain separate.",
              "Company postings without reliable asset IDs stay unallocated. Historical availability, idle days and grounded intervals are unavailable."],
    "network": ["Cargo counts weight carried on each leg. Capacity coverage uses filing-time aircraft limits and may differ from usable payload.",
                "Yield and unit cost use matching covered legs. Inventory is currently observed unreserved station stock, with legacy custody limitations.",
                "Retained delivery counts describe accepted shipment records. Overdue promises cover current stock with an explicit recorded deadline.",
                "Historical unique demand, custody, promise performance, mission completion rates and legacy schedule completion are unavailable."],
    "commercial": ["Managed ACMI provides customer capacity. Partner crew placements and wet leases procured by PAC have separate financial treatment."],
    "costs": ["Fuel expense reflects the recorded settlement method. Uplift and current inventory value are excluded from operating expense.",
              "Net AOG and insurance postings include signed overlaps and recoveries. Price/quantity and cost/hour bridges describe arithmetic changes."],
    "trends": ["Eight quarterly points end in the selected period's final quarter. Partial points include the current elapsed quarter.",
                "Fuel, maintenance and cargo histories are on-demand two-quarter windows. Empty periods can have unknown coverage."],
    "ledger": ["Amounts use the company sign. Optional wallet memos show reversed pilot amounts for context and do not affect treasury.",
               "References are source record IDs. Raw notes, contacts, pilot identities and payment details are omitted."],
    "scenario": ["All outputs are hypothetical. Hours, load, price and capital assumptions do not alter company records."],
}

METRIC_META = {
    "revenue": ("USD", "Stored recognized operating revenue", "available"),
    "flight_cost": ("USD", "Stored scalar flight costs; missing cost flagged", "partial"),
    "contribution": ("USD", "Stored revenue less recorded flight cost", "derivable"),
    "direct_contribution": ("USD", "Revenue less attributable flight expenses on operations with an approved hourly profile", "partial"),
    "aircraft_allocation": ("USD", "Owned capital or dry rent allocated to the covered flights for management review", "partial"),
    "fully_allocated_profit": ("USD", "Covered direct contribution after the aircraft allocation", "partial"),
    "operating_result": ("USD", "Flight contribution plus signed operating postings minus treasury wallet pay", "derivable"),
    "treasury_movement": ("USD", "Stored flight profit minus the treasury wallet trio plus all company postings", "derivable"),
    "block_hours": ("hours", "Sum of valid reported minutes divided by 60; system minutes are modeled", "partial"),
    "revenue_per_bh": ("USD/h", "Revenue divided by block hours from the same covered rows", "partial"),
    "cost_per_bh": ("USD/h", "Cost divided by block hours from the same covered rows", "partial"),
    "profit_per_bh": ("USD/h", "Contribution divided by block hours from the same covered rows", "partial"),
    "load_factor": ("%", "Covered carried cargo divided by matched recorded ceiling", "partial"),
    "cargo_ton_nm": ("short ton-nm", "Sum of carried weight times the retained leg distance", "partial"),
    "yield_per_ton_nm": ("USD/short ton-nm", "Recorded cargo revenue divided by matching covered cargo ton-distance", "partial"),
    "cost_per_ton_nm": ("USD/short ton-nm", "Recorded cost divided by matching covered cargo ton-distance", "partial"),
    "historical_availability": ("%", "No durable fleet state intervals", "unavailable"),
    "managed_acmi_results": ("USD/h", "Requires operational obligations and recognized settlements", "future_dependency"),
    "balance_sheet": ("USD", "No authoritative asset valuation, equity or accrual ledger", "unavailable"),
}
META_FIELDS = {
    "overview": ("revenue", "flight_cost", "contribution", "direct_contribution", "aircraft_allocation",
                 "fully_allocated_profit", "operating_result", "treasury_movement", "block_hours",
                 "revenue_per_bh", "cost_per_bh", "profit_per_bh"),
    "statements": ("revenue", "flight_cost", "contribution", "operating_result", "treasury_movement", "balance_sheet"),
    "fleet": ("block_hours", "contribution", "revenue_per_bh", "cost_per_bh", "profit_per_bh", "historical_availability"),
    "network": ("contribution", "load_factor", "cargo_ton_nm", "yield_per_ton_nm", "cost_per_ton_nm"),
    "commercial": ("managed_acmi_results",), "costs": ("flight_cost", "cost_per_bh"),
    "trends": ("revenue", "operating_result", "cost_per_bh", "treasury_movement"),
    "ledger": ("treasury_movement",), "scenario": ("operating_result",),
}


class InvalidRequest(ValueError):
    pass


def report_access(con, pilot, report, *, export=False):
    """Use Finance Center report and export capabilities in other workspaces."""
    if not pilot:
        return False
    pid = pilot["id"]
    roles = company.roles_of(con, pid)
    if pilot["staff"] or "ceo" in roles:
        return True
    explicit = set(company.grants_of(con, pid))
    can_report = (capabilities.finance_grant(report) in explicit
                  or "staff_observer" in roles and report in capabilities.FINANCE_OBSERVER)
    return can_report and (not export or capabilities.FINANCE_EXPORT in explicit)



def parse_args(report, exporting=False):
    allowed = PERIOD_KEYS | FILTERS.get(report, set()) | EXTRA.get(report, set())
    if exporting:
        allowed = (allowed | {"report"}) - {"limit", "cursor", "drill"}
    if set(request.args) - allowed or any(len(request.args.getlist(k)) != 1 for k in request.args):
        raise InvalidRequest("Unknown or repeated report filter.")
    if any(len(value) > (200 if key == "cursor" else 80) for key, value in request.args.items()):
        raise InvalidRequest("Report filter is too long.")
    filters = {k: request.args[k] for k in FILTERS.get(report, ()) if request.args.get(k)}
    for key, value in filters.items():
        if not value.isprintable() or (key not in ("kind", "category")
                                       and not re.fullmatch(r"[A-Za-z0-9 _./:-]+", value)):
            raise InvalidRequest("Invalid report filter.")
        if key in ("origin", "destination") and not re.fullmatch(r"[A-Z0-9]{3,5}", value):
            raise InvalidRequest("Enter an airport code in uppercase.")
    if "source" in filters and filters["source"] not in (LEDGER_SOURCES if report == "ledger" else SOURCES):
        raise InvalidRequest("Unknown transaction or operation source.")
    if "class" in filters and filters["class"] not in LEDGER_CLASSES:
        raise InvalidRequest("Unknown transaction class.")
    if "memo" in filters:
        if filters["memo"] not in ("0", "1"):
            raise InvalidRequest("Choose whether to include wallet memos.")
        filters["memo"] = int(filters["memo"])
    return filters


def order_for(report):
    group = request.args.get("group", "asset" if report == "fleet" else "route")
    sort = request.args.get("sort", "contribution")
    direction = request.args.get("direction", "asc")
    if group not in GROUPS[report] or sort not in reporting.GROUP_SORTS or direction not in ("asc", "desc"):
        raise InvalidRequest("Choose a supported group and sort order.")
    return {"group": group, "sort": sort, "direction": direction}


def ledger_page(period):
    try:
        size = int(request.args.get("limit", "50"))
        cursor = json.loads(request.args.get("cursor", "null"))
        if size < 1 or size > reporting.MAX_PAGE:
            raise ValueError
        if cursor is not None and (not isinstance(cursor, list) or len(cursor) != 3
                or type(cursor[0]) not in (int, float) or not period.bounds[0] <= cursor[0] < period.bounds[1]
                or not isinstance(cursor[1], str) or cursor[1] not in LEDGER_SOURCES
                or not isinstance(cursor[2], str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", cursor[2])):
            raise ValueError
    except (ValueError, RecursionError):
        raise InvalidRequest("Invalid ledger page or cursor.") from None
    return cursor, size


def csv_value(value):
    if value is None:
        return ""
    if isinstance(value, str) and (value[:1] in ("\t", "\r", "\n") or
                                   value.lstrip(" \t\r\n\v\f\0\ufeff").startswith(("=", "-", "+", "@"))):
        return "'" + value
    return value


def download(report, envelope, data):
    if data.get("truncated"):
        return jsonify(error="The export exceeds the row limit. Narrow the period or filters."), 422
    if data.get("status") == "unavailable":
        return jsonify(error=data["reason"]), 422
    keys = EXPORT_COLUMNS.get(report)
    rows = data.get("rows")
    if report == "trends":
        rows = [{**r, "quarter": r["period"]["label"], "period_start": r["period"]["start"],
                 "period_end_exclusive": r["period"]["end"], "incomplete": r["period"]["incomplete"]} for r in rows]
    if report in BASICS:
        keys = ("metric", "current", "comparison", "coverage", "section")
        rows = [{"metric": key, "current": value, "comparison": (data["comparison"] or {}).get(key),
                 "coverage": "observed" if value is not None else "unknown", "section": "statement"}
                for key, value in data["metrics"].items()]
        rows += [{"metric": key, "current": value, "section": "treasury"} for key, value in data["treasury"].items()
                 if key != "source_coverage"]
        rows += [{"metric": item["kind"], "current": item["amount"], "coverage": item["amount_count"], "section": item["class"]}
                 for item in data.get("company_ledger", ())]
    elif report == "costs":
        keys = ("category", "amount", "source", "covered", "eligible")
        rows = [{"category": key, "amount": row[key], "source": row["source"],
                 "covered": row["detail_covered"], "eligible": row["priced"]}
                for row in data["flight_costs"] for key in (*reporting.COST_KEYS, "incidents", "unclassified_flight_cost")]
        rows += [{"category": row["kind"], "amount": row["amount"], "source": "company",
                  "covered": row["amount_count"], "eligible": row["count"]} for row in data["company_ledger"]]
    out = io.StringIO(newline="")
    writer = csv.writer(out)
    writer.writerow((*keys, "report_as_of_utc", "selection_start_utc", "selection_end_exclusive_utc",
                     "selection_incomplete", "basis", "calculation_version"))
    meta = (envelope["as_of"], envelope["period"]["start"], envelope["period"]["end"],
            envelope["period"]["incomplete"], envelope["basis"], envelope["version"])
    for row in rows:
        writer.writerow([csv_value(row.get(key)) for key in keys] + list(meta))
    out.seek(0)
    return Response(out.read(), mimetype="text/csv", headers={"Content-Disposition": f'attachment; filename="pac-finance-{report}.csv"'})


class Admission:
    def __init__(self):
        self.slots = BoundedSemaphore(1)
        self.lock = Lock()
        self.recent = OrderedDict()

    def accept(self, pilot_id):
        now = monotonic()
        with self.lock:
            hits = self.recent.pop(pilot_id, deque())
            while hits and now - hits[0] >= 30:
                hits.popleft()
            self.recent[pilot_id] = hits
            while len(self.recent) > 256:
                self.recent.popitem(last=False)
            if len(hits) >= 36:
                return False
            hits.append(now)
            return True


def starting_capital(settings):
    try:
        capital = float(settings.get("starting_capital") or economics.DEFAULT_START_CAPITAL)
    except (ValueError, TypeError, OverflowError):
        capital = float("nan")
    if not isfinite(capital):
        raise reporting.Unavailable("The configured starting capital is unavailable.")
    return capital


def report_data(con, objects, report, period, prior, settings, now, filters, *, export=False, detail=None, grants=()):
    limit = reporting.MAX_EXPORT if export else reporting.MAX_PAGE
    if report in BASICS:
        statement_detail = request.args.get("detail")
        if statement_detail:
            if export or statement_detail not in ("activity", "costs"):
                raise InvalidRequest("Choose a valid statement breakdown.")
            if statement_detail == "activity":
                return {"activities": reporting.grouped(con, period, {}, group="activity", cargo=True)["rows"]}
            return {"flight_costs": reporting.cost_details(con, period)}
        data = reporting.summary(con, period, prior, starting_capital(settings), now, check_orphans=report == "statements")
        if report == "statements":
            data.update(position=reporting.fleet_position(con, now),
                        orphaned_payroll=sum(r["orphaned"] for r in data["wallet"]))
        else:
            data.pop("company_ledger")
            data.pop("wallet")
        return data
    if report in GROUPS:
        order = order_for(report)
        drill = request.args.get("drill")
        if drill is not None:
            exact = {"route": {"origin", "destination"}, "asset": {"asset"}, "type": {"type"},
                     "ownership": {"ownership"}, "service": {"service"}, "activity": {"activity"}}
            if drill != "1" or not exact[order["group"]] <= filters.keys():
                raise InvalidRequest("Choose a single recorded aircraft, route, service or activity.")
            group_args = dict(order, limit=1, cargo=report == "network")
            current = reporting.grouped(con, period, filters, **group_args)
            previous = reporting.grouped(con, prior, filters, **group_args)["rows"] if prior else []
            return {**current, "drill_comparison": previous}
        data = reporting.grouped(con, period, filters, **order, limit=limit, cargo=report == "network")
        if not export:
            ledger, wallet = reporting.posted(con, period)
            data["unallocated_company"] = reporting.money(sum(r["amount"] or 0 for r in ledger) -
                                                           sum(r["amount"] or 0 for r in wallet if r["kind"] in reporting.TREASURY_PAY))
            data["unallocated_breakdown"] = ledger
            if report == "fleet":
                data["current"] = reporting.current_fleet(con, now, filters)
                data["position"] = reporting.fleet_position(con, now)
            else:
                # Date/service cohorts cannot be silently filtered by aircraft, activity or route.
                data["schedule"] = (reporting.schedule_cohort(con, objects, period, now,
                                        schedule_operations.policy(settings).late_hours, filters.get("service"))
                                    if not set(filters) - {"service"} else
                                    {"status": "unavailable", "reason": "Clear route and activity filters to see documented service completion."})
                data["stock"] = reporting.stock(con, objects, now) if not filters else None
                data["retained_deliveries"] = reporting.retained_deliveries(con, objects, period) if not filters else None
        return data
    if report == "commercial":
        result = reporting.commercial(con, objects, period, acmi.enabled(settings), filters, limit)
        if not export:
            result["crew_placement"] = reporting.grouped(con, period, {"category": "Contract"}, group="activity")["rows"]
        return result
    if report == "costs":
        return reporting.cost_report(con, period, prior, filters.get("source"))
    if report == "trends":
        cost_trend, cargo_trend = (request.args.get(key, "0") for key in ("cost_trend", "cargo_trend"))
        offset = request.args.get("trend_offset", "0")
        if cost_trend not in ("0", "1") or cargo_trend not in ("0", "1") or (cost_trend == cargo_trend == "1") or offset not in ("0", "1", "2", "3"):
            raise InvalidRequest("Choose a valid trend dataset and historical window.")
        detail = "costs" if cost_trend == "1" else "network" if cargo_trend == "1" else None
        if detail and detail not in grants:
            return None
        return reporting.trends(con, period, now, None if detail else starting_capital(settings), detail=detail, offset=int(offset))
    if report == "ledger":
        cursor, size = (None, limit) if export else ledger_page(period)
        return reporting.transaction_ledger(con, period, filters, cursor=cursor, limit=size, detail=detail)
    try:
        inputs = finance_scenarios.validated(request.get_json(silent=True))
    except ValueError as exc:
        raise InvalidRequest(str(exc)) from None
    needs_cost = "fuel_pct" in inputs or "selected_cost_pct" in inputs
    if needs_cost and "costs" not in grants:
        return None
    ops = reporting.flight_summary(con, period)
    ledger, wallet = reporting.posted(con, period)
    baseline = reporting.company_metrics(ops, ledger, wallet, period)
    lines = reporting.cost_details(con, period) if needs_cost else []
    costs = {key: reporting.aggregate(lines, key) for key in ("fuel", *finance_scenarios.COST_OPTIONS)}
    try:
        return finance_scenarios.calculate(inputs, baseline, costs)
    except ValueError as exc:
        raise InvalidRequest(str(exc)) from None


def register(app, database, load_settings):
    bp = Blueprint("staff_finance", __name__, url_prefix="/api/staff/finance")
    admission = Admission()

    @bp.after_request
    def private(response):
        response.cache_control.private = True
        response.cache_control.no_store = True
        return response

    def run(report, *, export=False, detail=None):
        if not session.get("pid"):
            return jsonify(error="Please sign in to the website.", signin=True), 401
        if request.method == "POST" and (not auth.same_origin_browser_request(app)
                or request.headers.get("X-PAC-Finance") != "scenario" or not request.is_json):
            return jsonify(error="Submit the scenario from the Finance Center."), 403
        if request.method == "POST" and not 0 < (request.content_length or 0) <= 8192:
            return jsonify(error="Invalid scenario request size."), 413
        log_report = report if report in capabilities.FINANCE_REPORTS or report == "scenario" else "unknown"
        if not admission.slots.acquire(blocking=False):
            app.logger.info("Staff Finance outcome=admission_busy report=%s", log_report)
            return jsonify(code="report_running", error="A Finance report is already running. Try again shortly."), 429
        read = reporting.ReportRead()
        try:
            with reporting.snapshot(database(), read=read) as (con, objects):
                read.step("authorization")
                pilot = auth.session_pilot(con)
                if not pilot:
                    return jsonify(error="Please sign in to the website.", signin=True), 401
                pid = pilot["id"]
                roles = company.roles_of(con, pid)
                full = bool(pilot["staff"] or "ceo" in roles)
                explicit = set(company.grants_of(con, pid))
                grants = {key for key in capabilities.FINANCE_REPORTS if full or capabilities.finance_grant(key) in explicit}
                if "staff_observer" in roles:
                    grants.update(capabilities.FINANCE_OBSERVER)
                if ("trends" in grants and not grants & BASICS):
                    grants.remove("trends")
                if report == "scenario":
                    permitted = (full or capabilities.FINANCE_SCENARIOS in explicit) and grants & BASICS
                else:
                    permitted = report in grants and (not export or full or capabilities.FINANCE_EXPORT in explicit)
                if not permitted:
                    return jsonify(error="This Finance report requires an assigned capability."), 403
                if not admission.accept(pid):
                    return jsonify(code="rate_limited", error="Too many finance requests. Try again shortly."), 429
                read.step("filters")
                as_of = datetime.now(timezone.utc)
                try:
                    period, prior = requested(request.args, as_of)
                except ValueError as exc:
                    raise InvalidRequest(str(exc)) from None
                read.period = period.label
                read.comparison = prior.label if prior else None
                filters = parse_args(report, export)
                if detail and (detail[0] not in LEDGER_SOURCES or not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", detail[1])):
                    raise InvalidRequest("Invalid transaction reference.")
                if detail:
                    filters["memo"] = 1
                read.step("settings")
                settings = load_settings()
                read.step("report")
                data = report_data(con, objects, report, period, prior, settings, as_of.timestamp(), filters,
                                   export=export, detail=detail, grants=grants)
            read.step("response")
            elapsed = (monotonic() - read.started) * 1000
            if elapsed >= 500:
                app.logger.info("Staff Finance outcome=slow report=%s elapsed_ms=%.1f comparison=%s",
                                log_report, elapsed, bool(prior))
            if data is None:
                return jsonify(error="This calculation requires access to the underlying Finance report."), 403
            if detail and data["transaction"] is None:
                return jsonify(error="Transaction unavailable in this period."), 404
            envelope = {"report": report, "as_of": as_of.isoformat(), "basis": reporting.BASIS, "version": reporting.VERSION,
                        "period": period.metadata(), "comparison_period": prior.metadata() if prior else None,
                        "filters": filters, "notes": NOTES[report],
                        "definitions": {key: dict(zip(("unit", "basis", "status"), METRIC_META[key])) for key in META_FIELDS[report]}}
            return download(report, envelope, data) if export else jsonify(**envelope, **data)
        except InvalidRequest as exc:
            return jsonify(error=str(exc)), 400
        except Exception as exc:
            return unavailable(report, export, read, exc)
        finally:
            admission.slots.release()

    def unavailable(report, export, read, error):
        category = reporting.failure_category(error, read)
        now = monotonic()
        app.logger.warning(
            "Staff Finance unavailable report=%s export=%s period=%s comparison=%s stage=%s category=%s elapsed_ms=%.1f "
            "stage_ms=%.1f lock_wait_ms=%.0f sql_deadline_ms=%.0f exception=%s sqlite_code=%s errno=%s",
            report if report in capabilities.FINANCE_REPORTS or report == "scenario" else "unknown",
            export, read.period, read.comparison, read.stage, category, (now - read.started) * 1000,
            (now - read.stage_started) * 1000,
            reporting.LOCK_WAIT * 1000, reporting.SQL_DEADLINE * 1000, type(error).__name__,
            getattr(error, "sqlite_errorcode", None), getattr(error, "errno", None))
        code, message = READ_ERRORS.get(category, ("report_unavailable", "Finance could not load this report. Try again shortly."))
        return jsonify(code=code, error=message), 503

    def view(report):
        return lambda: run(report)

    for report in capabilities.FINANCE_REPORTS:
        bp.add_url_rule("/" + report, report, view(report), methods=["GET"])

    @bp.get("/ledger/<source>/<entry>")
    def transaction(source, entry):
        return run("ledger", detail=(source, entry))

    @bp.get("/export")
    def export_report():
        return run(request.args.get("report", ""), export=True)

    @bp.post("/scenario")
    def scenario():
        return run("scenario")

    app.register_blueprint(bp)
