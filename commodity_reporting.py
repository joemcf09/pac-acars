"""Read-only DC-04 reporting from retained cargo, movements and settlement evidence."""
from collections import defaultdict

import cargo_demand
import cargo_network
import cargo_revenue
import cargo_tariffs
import commodity_catalog
import volume
import warehouses


def reference():
    values = commodity_catalog.valuations()
    return dict(version=commodity_catalog.VERSION, valuation_version=values["version"],
                valuation_sources=values["sources"], tariff_sources=cargo_tariffs.reference()["sources"],
                rows=[dict(id=key, name=profile["name"], group=profile["group"], hs=profile["hs_group"],
                           service=profile["service"], density=profile["density_kg_m3"],
                           basis=profile["valuation"], range=values["profiles"].get(key, {}).get("range_usd_kg"))
                      for key, profile in sorted(commodity_catalog.PROFILES.items())])


def report(con, start, end, *, station=None, region=None, money=False):
    args = dict(start=start, end=end, station=station)
    onboard = warehouses.onboard_cargo(con)
    rows = con.execute("""WITH activity AS (
        SELECT m.shipment_id,
               MAX(m.event_type='ORDER_WITHDRAWN') AS rollover,
               MAX(m.event_type='FLIGHT_ARRIVAL' AND m.status LIKE 'DELIVERED%') AS delivered,
               MAX(m.event_type='FLIGHT_ARRIVAL' AND m.status='DELIVERED') AS on_time
        FROM cargo_movements m WHERE m.event_time>=:start AND m.event_time<:end
        AND m.event_type IN ('ORDER_WITHDRAWN','FLIGHT_ARRIVAL') GROUP BY m.shipment_id
    ), covered AS (
        SELECT id FROM cargo_shipments WHERE created_at>=:start AND created_at<:end
        UNION SELECT id FROM cargo_shipments WHERE status IN ('AT_STATION','HELD_AT_STATION','BOOKED')
        UNION SELECT shipment_id FROM activity
    )
    SELECT s.id,s.origin,s.destination,s.gross_weight_lbs,s.chargeable_weight_kg,s.data,s.created_at,s.status,
           s.reserved_booking_key,s.claimed_until,f.status AS aircraft_status,
           a.rollover,a.delivered,a.on_time FROM covered c JOIN cargo_shipments s ON s.id=c.id
    LEFT JOIN activity a ON a.shipment_id=s.id
    LEFT JOIN otto_flights f ON f.id=substr(s.reserved_booking_key,6) AND s.reserved_booking_key LIKE 'OTTO:%'
    WHERE :station IS NULL OR :station IN (s.origin,s.destination)""", args)
    groups, items, lanes = defaultdict(totals), defaultdict(totals), defaultdict(totals)

    def keys(row):
        origin, dest = (cargo_demand.market_region(row[key]) or "Unknown" for key in ("origin", "destination"))
        if region and region not in (origin, dest):
            return None
        return f"{origin} → {dest}", origin, dest

    def commodity(data):
        key = data.get("commodity_id")
        return (key, data.get("commodity_group") or "unclassified") if key in commodity_catalog.PROFILES else (
            "unclassified", "unclassified")

    for row in rows:
        market = keys(row)
        if market is None:
            continue
        data = cargo_network.shipment_data(row["data"])
        key, group = commodity(data)
        doc = data.get("awb_doc") or {}
        for result in (groups[group], items[key], lanes[market[0]]):
            if start <= row["created_at"] < end and not (data.get("recovery") or data.get("interline")):
                result["generated"] += 1
                result["physical_kg"] += row["gross_weight_lbs"] / volume.LB_PER_KG
                result["chargeable_kg"] += row["chargeable_weight_kg"] or 0
                result["cube_m3"] += doc.get("vol_m3") or 0
                if money and isinstance(doc.get("value"), (float, int)):
                    result["declared_usd"] += doc["value"]
                    result["values"] += 1
                if money and isinstance(doc.get("total"), (float, int)):
                    result["quoted_usd"] += doc["total"]
            if (row["status"] in ("AT_STATION", "HELD_AT_STATION", "BOOKED")
                    and row["aircraft_status"] != "Enroute" and row["id"] not in onboard):
                result["on_hand"] += 1
                result["on_hand_kg"] += row["gross_weight_lbs"] / volume.LB_PER_KG
                result["available"] += (row["status"] in ("AT_STATION", "HELD_AT_STATION")
                                        and not row["reserved_booking_key"] and (row["claimed_until"] or 0) < end)
            if row["delivered"] and row["status"].startswith("DELIVERED"):
                result["delivered"] += 1
                result["on_time"] += bool(row["on_time"] and row["status"] == "DELIVERED")
            result["rolled"] += bool(row["rollover"] and not data.get("non_commercial"))

    if money:
        recognized = con.execute("""WITH accepted AS (
            SELECT 'PIREP:'||id AS operation FROM pireps WHERE demo=0 AND review_status='Accepted'
            AND filed_at>=:start AND filed_at<:end
            UNION ALL
            SELECT 'OTTO:'||id FROM otto_flights WHERE status='Completed' AND loading_mode='commercial'
            AND completed_at>=:start AND completed_at<:end
        )
        SELECT t.origin,t.destination,t.rate,t.basis_nm,t.model,t.provenance,s.priority,s.data,
               SUM(e.amount_cents) cents, SUM(e.upper_bound-e.lower_bound)*t.chargeable_kg/:scale kg
        FROM accepted a JOIN cargo_commercial_effects e ON e.operation=a.operation
        JOIN cargo_commercial_terms t ON t.shipment_id=e.shipment_id
        JOIN cargo_shipments s ON s.id=e.shipment_id
        WHERE e.voided_at IS NULL AND (:station IS NULL OR :station IN (t.origin,t.destination))
        GROUP BY e.shipment_id""", dict(args, scale=cargo_revenue.SCALE))
        for row in recognized:
            market = keys(row)
            if market is None:
                continue
            data = cargo_network.shipment_data(row["data"])
            key, group = commodity(data)
            native = (row["model"] == "tariff" and row["provenance"] in (
                "native_order", "booking_origin", "exact_offload", cargo_tariffs.reference()["version"])
                and not data.get("interline") and not data.get("non_commercial"))
            for result in (groups[group], items[key], lanes[market[0]]):
                result["recognized_usd"] += row["cents"] / 100
                if native and row["kg"] > 0:
                    result["native_kg"] += row["kg"]
                    result["native_usd"] += row["cents"] / 100
                    if cargo_tariffs.market_for_route(row["origin"], row["destination"]) and row["basis_nm"] > 0:
                        rate, _ = cargo_tariffs.quote(data.get("service") or row["priority"],
                                                     row["origin"], row["destination"], row["basis_nm"])
                        result["benchmark_kg"] += row["kg"]
                        result["benchmark_usd"] += row["kg"] * rate
                        result["covered_realized_usd"] += row["cents"] / 100

    def serialize(table):
        return [row_result(key, row, money) for key, row in sorted(
            table.items(), key=lambda entry: (-entry[1]["physical_kg"], entry[0]))]

    market_rows = serialize(lanes)
    for row in market_rows:
        origin, dest = row["key"].split(" → ")
        row["published_proxy"] = cargo_tariffs.benchmark(origin, dest) if money else None
    return dict(groups=serialize(groups), items=serialize(items), markets=market_rows)


def totals():
    return dict(generated=0, physical_kg=0, chargeable_kg=0, cube_m3=0, on_hand=0, on_hand_kg=0, available=0,
                delivered=0, on_time=0, rolled=0, declared_usd=0, values=0, quoted_usd=0, recognized_usd=0,
                native_kg=0, native_usd=0, benchmark_usd=0, benchmark_kg=0, covered_realized_usd=0)


def row_result(key, row, money):
    physical = ("generated", "physical_kg", "chargeable_kg", "cube_m3", "on_hand", "on_hand_kg", "available",
                "delivered", "on_time", "rolled")
    result = dict(key=key, **{field: round(row[field], 2) for field in physical})
    if money:
        result.update(declared_usd=round(row["declared_usd"], 2) if row["values"] else None,
                      declared_average_usd=round(row["declared_usd"]/row["values"], 2) if row["values"] else None,
                      declared_count=row["values"], quoted_usd=round(row["quoted_usd"], 2),
                      recognized_usd=round(row["recognized_usd"], 2),
                      realized_usd_kg=round(row["native_usd"]/row["native_kg"], 4) if row["native_kg"] else None,
                      matched_realized_usd_kg=(round(row["covered_realized_usd"]/row["benchmark_kg"], 4)
                                               if row["benchmark_kg"] else None),
                      benchmark_usd_kg=round(row["benchmark_usd"]/row["benchmark_kg"], 4)
                      if row["benchmark_kg"] else None)
    return result
