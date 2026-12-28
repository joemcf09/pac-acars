"""Closed UTC reporting periods and the only fields approved for Investor Relations."""
from datetime import datetime, timedelta, timezone
from math import isfinite
import re

import finance_reporting as finance
from finance_periods import requested, shift_month

KEY = re.compile(r"20\d{2}(?:-Q[1-4])?")
TYPE = re.compile(r"[A-Z0-9]{2,8}")
PUBLICATION_TIME = re.compile(r"20\d{2}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{6})?\+00:00")
UTC = timezone.utc
SCHEMA = 1
METRICS = {
    "revenue": ("Operating revenue", "USD"),
    "operating_expense": ("Operating expenses", "USD"),
    "operating_result": ("Operating profit / loss", "USD"),
    "operating_margin": ("Operating margin", "%"),
    "flights": ("Completed operations", "flights"),
    "block_hours": ("Block hours", "hours"),
    "cargo_lbs": ("Cargo transported", "lb"),
    "load_factor": ("Cargo load factor", "%"),
    "revenue_per_bh": ("Revenue per block hour", "USD/hr"),
    "cost_per_bh": ("Cost per block hour", "USD/hr"),
    "aircraft_operated": ("Recorded aircraft operated", "aircraft"),
    "aircraft_types": ("Aircraft types operated", "types"),
    "destinations": ("Destinations served", "destinations"),
    "service_completion": ("Dated service completion", "%"),
}
FINANCIAL = tuple(METRICS)[:4]
COMMENT_LIMIT = 4000
REASON_LIMIT = 500
COVERAGE = {
    "economics": "Some completed operations lack recorded economics or scalar costs.",
    "legacy_expense_basis": "Legacy recorded flight expenses may include hourly aircraft ownership charges.",
    "fin03_expense_basis": "FIN-03 flight expenses are direct operating costs. Allocated aircraft capacity is a management measure and includes no additional company payment.",
    "mixed_expense_basis": "Legacy flight expenses and FIN-03 direct costs appear in this period. Changes in operating expenses and margin across accounting bases cannot be attributed to operational performance alone.",
    "incomplete_entitlements": "Some recorded freight revenue excludes unresolved commercial entitlement.",
    "hours": "Block hours and per-hour results use covered operations. Automatic relocations use modeled hours.",
    "cargo": "Cargo is counted per flown leg. Payload and capacity figures cover eligible retained records only.",
    "fleet": "Aircraft counts use recorded stable identities and type codes. Historical availability and idle time are unavailable.",
    "service": "Completion covers documented mature dated sectors, including known retained service totals.",
}
DISCLAIMER = (
    "Pagani Air Cargo is a free, non-commercial virtual airline and flight simulation community. "
    "All financial results, operating statistics and corporate activities presented in Investor Relations "
    "are simulated and do not represent actual investment opportunities, securities, financial returns "
    "or real-world airline operations."
)


def fiscal_period(key, now):
    if not isinstance(key, str) or not KEY.fullmatch(key):
        raise ValueError("Choose a fiscal year or quarter.")
    args = {"period": "quarter", "quarter": key} if "-Q" in key else {"period": "year", "year": key}
    period, _ = requested({**args, "compare": "none"}, now)
    if period.end < period.planned_end:
        raise ValueError("Only completed UTC periods can be published.")
    return period


def period_key(start, quarterly):
    return f"{start.year}-Q{(start.month + 2) // 3}" if quarterly else str(start.year)


def text(value, limit, label):
    if not isinstance(value, str) or len(value) > limit or any(
            ord(c) < 32 and c not in "\n\r\t" for c in value):
        raise ValueError(f"{label} must be plain text up to {limit:,} characters.")
    return value.strip()


def period_facts(con, period):
    ops = finance.flight_summary(con, period)
    company, wallet = finance.posted(con, period)
    metrics = finance.company_metrics(ops, company, wallet, period)
    observed = bool(metrics["flights"] or any(r["class"] == "operating" for r in company)
                    or any(r["kind"] in finance.TREASURY_PAY for r in wallet))
    return metrics, observed


def public_operations(con, period, objects, now, late_hours, approved_types):
    cargo = finance.trend_cargo(con, period)
    rows = con.execute(f"""WITH ops AS ({finance.ops_cte()})
        SELECT DISTINCT aircraft FROM ops ORDER BY aircraft LIMIT 201""", finance.parameters(period)).fetchall()
    # One historical asset can appear under several aircraft types.
    identity = con.execute(f"""WITH ops AS ({finance.ops_cte()})
        SELECT COUNT(DISTINCT NULLIF(asset_id,'')) assets,
               COUNT(DISTINCT CASE WHEN length(arr) IN (3,4) AND arr NOT GLOB '*[^A-Z0-9]*' THEN arr END) destinations
        FROM ops""", finance.parameters(period)).fetchone()
    types = [r["aircraft"] for r in rows[:200] if r["aircraft"] in approved_types and TYPE.fullmatch(r["aircraft"])]
    service = finance.schedule_cohort(con, objects, period, now.timestamp(), late_hours)
    cohorts = service.get("rows", ())
    completion = (finance.ratio(sum(row["completed"] for row in cohorts), sum(row["mature"] for row in cohorts), 100)
                  if not service.get("truncated") else None)
    return {
        "cargo_lbs": cargo["cargo_lbs"], "load_factor": cargo["load_factor"],
        "aircraft_operated": identity["assets"] or None, "aircraft_types": types if types and len(rows) <= 200 else None,
        "destinations": identity["destinations"] or None, "service_completion": completion,
    }


def calculate(con, objects, key, now, late_hours, approved_types, selected=None):
    period = fiscal_period(key, now)
    picks = tuple(METRICS) if selected is None else validate_selection(selected)
    metrics, observed = period_facts(con, period)
    if not observed:
        raise ValueError("This period has insufficient retained operating records for an earnings report.")
    if set(picks) - set(metrics):
        metrics.update(public_operations(con, period, objects, now, late_hours, approved_types))
    values = {name: metrics[name] for name in picks}
    coverage = []
    if metrics["priced"] < metrics["flights"] or metrics["cost_covered"] < metrics["priced"]:
        coverage.append("economics")
    if metrics["expense_basis"] != "unavailable":
        coverage.append(metrics["expense_basis"] + "_expense_basis")
    if metrics["unresolved_commercial_flights"]:
        coverage.append("incomplete_entitlements")
    for code, group in (
        ("hours", {"block_hours", "revenue_per_bh", "cost_per_bh"}),
        ("cargo", {"cargo_lbs", "load_factor"}),
        ("fleet", {"aircraft_operated", "aircraft_types"}),
        ("service", {"service_completion"}),
    ):
        if group.intersection(values):
            coverage.append(code)
    quarters = []
    if "-" not in key:
        for index in range(1, 5):
            quarter_key = f"{key}-Q{index}"
            quarter, seen = period_facts(con, fiscal_period(quarter_key, now))
            quarters.append({"key": quarter_key, "metrics": {
                name: quarter[name] if seen else None for name in picks if name in FINANCIAL}})
    return {
        "schema": SCHEMA, "key": key, "version": finance.VERSION, "metrics": values,
        "coverage": coverage, "quarters": quarters, "comparisons": [], "commentary": "", "correction": "",
    }


def validate_selection(selected):
    if (not isinstance(selected, list) or not selected or len(selected) > len(METRICS)
            or any(not isinstance(key, str) or key not in METRICS for key in selected)
            or len(set(selected)) != len(selected)):
        raise ValueError("Choose at least one eligible public metric.")
    chosen = set(selected)
    return tuple(key for key in METRICS if key in chosen)


def comparisons(report, read_active, now):
    period = fiscal_period(report["key"], now)
    quarterly = "-Q" in report["key"]
    offsets = [("qoq", -3), ("yoy", -12)] if quarterly else [("yoy", -12)]
    results = []
    for label, offset in offsets:
        key = period_key(shift_month(period.start, offset), quarterly)
        prior = read_active(key)
        if not prior or prior["version"] != report["version"] or set(prior["coverage"]) != set(report["coverage"]):
            continue
        comparable = {"revenue"} if "mixed_expense_basis" in report["coverage"] else FINANCIAL
        values = {metric: prior["metrics"][metric] for metric in report["metrics"]
                  if metric in comparable and prior["metrics"].get(metric) is not None and report["metrics"][metric] is not None}
        if values:
            results.append({"kind": label, "key": key, "revision": prior["revision"], "metrics": values})
    return results


def label(key):
    return key.replace("-Q", " Q") + " earnings report" if "-Q" in key else f"{key} annual earnings report"


def _metrics(values, allowed):
    if not isinstance(values, dict) or not values.keys() <= set(allowed):
        raise ValueError("Unrecognized public metrics.")
    for key, value in values.items():
        if value is None:
            continue
        if key == "aircraft_types":
            if (not isinstance(value, list) or len(value) > 200
                    or any(not isinstance(code, str) or not TYPE.fullmatch(code) for code in value)):
                raise ValueError("Invalid public aircraft types.")
        elif type(value) not in (int, float) or not -1e16 <= value <= 1e16 or not isfinite(value):
            raise ValueError("Invalid public metric value.")
    return values


def validated_projection(data, *, published=False):
    """Reject unknown fields even in nested stored records. The reader cannot serialize private fields."""
    expected = {"schema", "key", "version", "metrics", "coverage", "quarters", "comparisons", "commentary", "correction"}
    if published:
        expected |= {"revision", "published_at"}
    if not isinstance(data, dict) or set(data) != expected:
        raise ValueError("Unrecognized earnings report format.")
    key = data["key"]
    if not isinstance(key, str) or not KEY.fullmatch(key) or data["schema"] != SCHEMA:
        raise ValueError("Invalid report identity.")
    if not isinstance(data["version"], str) or not re.fullmatch(r"FIN-[0-9.]{2,16}", data["version"]):
        raise ValueError("Invalid reporting version.")
    _metrics(data["metrics"], METRICS)
    coverage = data["coverage"]
    if not isinstance(coverage, list) or len(coverage) > len(COVERAGE) or any(
            not isinstance(item, str) or item not in COVERAGE for item in coverage):
        raise ValueError("Invalid public coverage.")
    quarters = data["quarters"]
    if not isinstance(quarters, list) or len(quarters) != (0 if "-Q" in key else 4):
        raise ValueError("Invalid quarterly series.")
    for index, row in enumerate(quarters, 1):
        if not isinstance(row, dict) or set(row) != {"key", "metrics"} or row["key"] != f"{key}-Q{index}":
            raise ValueError("Invalid quarterly figures.")
        _metrics(row["metrics"], set(data["metrics"]).intersection(FINANCIAL))
    prior = data["comparisons"]
    if not isinstance(prior, list) or len(prior) > 2:
        raise ValueError("Invalid comparison.")
    for row in prior:
        if (not isinstance(row, dict) or set(row) != {"kind", "key", "revision", "metrics"}
                or row["kind"] not in ("qoq", "yoy") or not isinstance(row["key"], str) or not KEY.fullmatch(row["key"])
                or type(row["revision"]) is not int or row["revision"] < 1):
            raise ValueError("Invalid comparison period.")
        _metrics(row["metrics"], set(data["metrics"]).intersection(FINANCIAL))
        if not row["metrics"] or any(value is None or data["metrics"][name] is None
                                     for name, value in row["metrics"].items()):
            raise ValueError("Invalid comparison figures.")
    text(data["commentary"], COMMENT_LIMIT, "Commentary")
    text(data["correction"], REASON_LIMIT, "Correction explanation")
    if published:
        if type(data["revision"]) is not int or not 1 <= data["revision"] <= 9999:
            raise ValueError("Invalid report revision.")
        published_at = data["published_at"]
        if not isinstance(published_at, str) or not PUBLICATION_TIME.fullmatch(published_at):
            raise ValueError("Invalid publication time.")
        datetime.fromisoformat(published_at)
    return data


def dates(key):
    # All stored keys have already passed completed-period validation at generation.
    period = fiscal_period(key, datetime(2100, 1, 1, tzinfo=UTC))
    return period.start.date().isoformat(), (period.end - timedelta(days=1)).date().isoformat()
