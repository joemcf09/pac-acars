"""Pure management sensitivities. Inputs are assumptions in simulated USD."""
from math import isfinite

from finance_reporting import money, ratio

ASSUMPTIONS = {
    "fuel_pct": (-100, 500), "hours_delta": (-100000, 100000),
    "revenue_per_hour": (0, 10000000), "variable_cost_per_hour": (0, 10000000),
    "available_ton_nm": (0, 10000000000), "load_factor_before_pct": (0, 100),
    "load_factor_after_pct": (0, 100), "yield_per_ton_nm": (0, 1000000),
    "marginal_cost_per_ton_nm": (0, 1000000), "fixed_cost": (0, 100000000),
    "capital_outlay": (0, 1000000000), "sale_proceeds": (0, 1000000000),
    "lease_cost": (0, 100000000), "acmi_hours_delta": (-100000, 100000),
    "acmi_rate": (0, 10000000), "acmi_cost_per_hour": (0, 10000000),
    "other_operating_cost_delta": (-100000000, 100000000),
    "enterprise_cost_delta": (-100000000, 100000000),
    "selected_cost_pct": (-100, 500),
}

COST_OPTIONS = ("crew", "maintenance", "ownership", "landing_fees", "navigation", "handling", "incidents")


def validated(body):
    if not isinstance(body, dict) or not body or set(body) - {*ASSUMPTIONS, "selected_cost"}:
        raise ValueError("Enter supported scenario assumptions.")
    for key, value in body.items():
        if key == "selected_cost":
            if value not in COST_OPTIONS:
                raise ValueError("Choose a recorded flight cost category.")
            continue
        low, high = ASSUMPTIONS[key]
        if type(value) not in (int, float) or not low <= value <= high or not isfinite(value):
            raise ValueError(f"{key.replace('_', ' ').capitalize()} must be between {low:,} and {high:,}.")
    for trigger, fields in {
        "hours_delta": ("revenue_per_hour", "variable_cost_per_hour"),
        "load_factor_after_pct": ("available_ton_nm", "load_factor_before_pct", "yield_per_ton_nm", "marginal_cost_per_ton_nm"),
        "acmi_hours_delta": ("acmi_rate", "acmi_cost_per_hour"),
        "selected_cost_pct": ("selected_cost",),
    }.items():
        if trigger in body and any(key not in body for key in fields):
            raise ValueError(f"Complete all assumptions for {trigger.replace('_', ' ')}.")
    if not set(body) & {"fuel_pct", "hours_delta", "load_factor_after_pct", "capital_outlay", "sale_proceeds",
                        "lease_cost", "acmi_hours_delta", "other_operating_cost_delta", "enterprise_cost_delta", "selected_cost_pct"}:
        raise ValueError("Enter at least one financial change.")
    return body


def calculate(inputs, metrics, costs):
    value = lambda key: inputs.get(key, 0)
    fuel = costs.get("fuel")
    selected = costs.get(inputs.get("selected_cost"))
    if "fuel_pct" in inputs and fuel is None:
        raise ValueError("This period has no covered fuel expense for a price sensitivity.")
    if "selected_cost_pct" in inputs and selected is None:
        raise ValueError("This period has no covered expense in that cost category.")
    volume_delta = value("available_ton_nm") * (value("load_factor_after_pct") - value("load_factor_before_pct")) / 100
    revenue = (value("hours_delta") * value("revenue_per_hour")
               + volume_delta * value("yield_per_ton_nm") + value("acmi_hours_delta") * value("acmi_rate"))
    expense = ((fuel or 0) * value("fuel_pct") / 100 + (selected or 0) * value("selected_cost_pct") / 100
               + value("hours_delta") * value("variable_cost_per_hour")
               + volume_delta * value("marginal_cost_per_ton_nm") + value("acmi_hours_delta") * value("acmi_cost_per_hour")
               + value("lease_cost") + value("other_operating_cost_delta") + value("enterprise_cost_delta"))
    operating_delta = revenue - expense
    capital = value("sale_proceeds") - value("capital_outlay")
    baseline = metrics["operating_result"]
    adjusted_result = baseline + operating_delta if baseline is not None else None
    adjusted_revenue = metrics["revenue"] + revenue if metrics["revenue"] is not None else None
    marginal = value("yield_per_ton_nm") - value("marginal_cost_per_ton_nm")
    return {"inputs": inputs, "baseline": {key: metrics[key] for key in ("revenue", "operating_expense", "operating_result",
                                                                          "operating_margin", "treasury_movement")},
            "changes": {"revenue": money(revenue), "operating_expense": money(expense),
                        "operating_result": money(operating_delta), "investing": money(capital),
                        "treasury_movement_proxy": money(operating_delta + capital)},
            "adjusted_operating_result": money(adjusted_result), "adjusted_operating_margin": ratio(adjusted_result, adjusted_revenue, 100),
            "break_even_load_factor": ratio(value("fixed_cost"), marginal * value("available_ton_nm"), 100)
            if "fixed_cost" in inputs else None}
