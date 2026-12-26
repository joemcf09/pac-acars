"""PAC tariff policy for freight that enters confirmed Interline custody."""

import json
import math

import cargo_network
import cargo_revenue

MODELS = ("standard", "adjusted", "reciprocal")
DEFAULT = {"model": "standard", "multiplier": 100}
BACKFILL = "commercial_inventory_v1"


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


def backfill(con, distance):
    """Initialize only pre-existing AWBs with an unambiguous custody receipt and no carriage."""
    previous = con.execute("SELECT value FROM bridge_meta WHERE key=?", (BACKFILL,)).fetchone()
    if previous:
        return json.loads(previous["value"])
    held_ids, held_awbs = cargo_network.current_manifest_refs(con)
    config = policy(con)
    summary = {"initialized": 0, "preserved": 0, "review_required": 0, "committed": 0}
    rows = con.execute("""SELECT b.bridge_id,b.gateway,b.dest,s.*,
        t.shipment_id IS NOT NULL AS frozen, r.shipment_id IS NOT NULL AS reviewed,
        EXISTS(SELECT 1 FROM cargo_movements m WHERE m.shipment_id=s.id
          AND m.event_type='INTERLINE_RECEIVED' AND m.event_key='interline:'||b.bridge_id
          AND m.to_station=b.gateway AND m.status='AT_STATION') AS received,
        EXISTS(SELECT 1 FROM cargo_movements m WHERE m.shipment_id=s.id
          AND m.event_type IN ('FLIGHT_ARRIVAL','FLIGHT_NOT_CREDITED','FLIGHT_REJECTED','FLIGHT_REINSTATED')) AS moved,
        EXISTS(SELECT 1 FROM cargo_commercial_effects e WHERE e.shipment_id=s.id) AS recognized
        FROM bridge_inbound b JOIN cargo_shipments s ON s.id=b.shipment_id
        LEFT JOIN cargo_commercial_terms t ON t.shipment_id=s.id
        LEFT JOIN cargo_commercial_reviews r ON r.shipment_id=s.id
        WHERE b.status='taken' AND s.status IN ('AT_STATION','HELD_AT_STATION','BOOKED')""")
    for row in rows:
        if row["frozen"] or row["reviewed"] or row["recognized"]:
            summary["preserved"] += 1
        elif row["status"] == "BOOKED" or row["reserved_booking_key"] or row["id"] in held_ids or row["awb"] in held_awbs:
            summary["committed"] += 1
        elif (row["status"] == "AT_STATION" and row["received"] and not row["moved"]
              and row["gateway"] == row["origin"] == row["current_station"]
              and row["destination"] == row["dest"] and row["source_awb"] == row["bridge_id"]
              and row["booking_key"] == "INTERLINE:" + row["bridge_id"]
              and cargo_network.local_bridge_custody(con, row["id"])):
            shipment = cargo_network.shipment_data(row["data"])
            shipment.update(shipment_id=row["id"], weight_lbs=row["gross_weight_lbs"])
            frozen = terms(shipment, row["bridge_id"], row["gateway"], row["dest"], distance, config)
            if frozen:
                cargo_revenue.remember(con, frozen)
                summary["initialized"] += 1
            else:
                summary["review_required"] += 1
        else:
            summary["review_required"] += 1
    con.execute("INSERT INTO bridge_meta VALUES (?,?)", (BACKFILL, json.dumps(summary)))
    return summary
