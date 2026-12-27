"""PAC tariff policy for freight that enters confirmed Interline custody."""

import json
import math

import cargo_revenue

MODELS = ("standard", "adjusted", "reciprocal")
DEFAULT = {"model": "standard", "multiplier": 100}


def policy(con):
    row = con.execute("SELECT value FROM bridge_meta WHERE key='commercial_policy'").fetchone()
    return json.loads(row["value"]) if row else DEFAULT.copy()


def change(con, values, actor):
    import staff_roles

    model, multiplier = values.get("model"), values.get("multiplier")
    if model not in MODELS or type(multiplier) is not int or not 0 <= multiplier <= 500:
        raise ValueError("Choose an Interline revenue model and a multiplier from 0 to 500 percent.")
    before = policy(con)
    after = {"model": model, "multiplier": multiplier if model == "adjusted" else 0 if model == "reciprocal" else 100}
    if after != before:
        con.execute("INSERT OR REPLACE INTO bridge_meta VALUES ('commercial_policy',?)", (json.dumps(after),))
        staff_roles.audit(con, actor, "interline_commercial_policy", "interline", before, after)
    return after


def terms(shipment, bridge_id, origin, destination, distance, values):
    nm = distance(origin, destination)
    weight = shipment.get("weight_lbs")
    if nm is None or not math.isfinite(nm) or nm <= 0 or not weight or not math.isfinite(weight) or weight <= 0:
        return None
    kg = cargo_revenue.chargeable_kg(shipment, {})
    model = values["model"]
    multiplier = values["multiplier"]
    rate = round(cargo_revenue.tariff_basis(nm), 4) * multiplier / 100
    return cargo_revenue.frozen_terms(shipment["shipment_id"], "INTERLINE:" + bridge_id, "tariff",
        origin, destination, nm, rate, kg, weight, round(kg * rate * 100), f"interline_{model}:{multiplier}")
