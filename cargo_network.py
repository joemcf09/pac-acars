"""Persistent records for the shipment documents generated for each booked flight."""
from __future__ import annotations

from copy import deepcopy
import json
import sqlite3
import logging
import re
import time
import uuid

import cargo_discretionary as discretionary
import cargo_manifest
import cargo_road
import uld_load


LOG = logging.getLogger(__name__)
AWAITING_HANDOFF = "AWAITING_PARTNER"
WAITING_STATES = ("AT_STATION", "HELD_AT_STATION")


def migrate(con):
    con.execute("""CREATE TABLE IF NOT EXISTS cargo_shipments (
        id TEXT PRIMARY KEY,
        awb TEXT NOT NULL UNIQUE,
        booking_key TEXT NOT NULL,
        source_awb TEXT NOT NULL,
        origin TEXT NOT NULL,
        destination TEXT NOT NULL,
        current_station TEXT NOT NULL,
        status TEXT NOT NULL,
        shipper TEXT NOT NULL,
        consignee TEXT NOT NULL,
        commodity TEXT NOT NULL,
        pieces INTEGER NOT NULL,
        gross_weight_lbs REAL NOT NULL,
        chargeable_weight_kg REAL,
        priority TEXT,
        handling TEXT NOT NULL,
        security_status TEXT,
        reserved_booking_key TEXT,
        reserved_previous_status TEXT,
        data TEXT NOT NULL,
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL,
        UNIQUE (booking_key, source_awb)
    )""")
    con.execute("""CREATE TABLE IF NOT EXISTS cargo_movements (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        shipment_id TEXT NOT NULL,
        event_key TEXT NOT NULL UNIQUE,
        event_type TEXT NOT NULL,
        event_time REAL NOT NULL,
        from_station TEXT,
        to_station TEXT,
        pilot_id TEXT,
        flight_number TEXT,
        pirep_id INTEGER,
        status TEXT NOT NULL,
        details TEXT NOT NULL
    )""")
    con.execute("CREATE INDEX IF NOT EXISTS idx_cargo_shipments_station ON cargo_shipments(current_station, status)")
    con.execute("CREATE INDEX IF NOT EXISTS idx_cargo_movements_shipment ON cargo_movements(shipment_id, event_time)")
    con.execute("CREATE INDEX IF NOT EXISTS idx_cargo_movements_time ON cargo_movements(event_time)")
    con.execute("""CREATE INDEX IF NOT EXISTS idx_cargo_movement_pirep_arrival
                  ON cargo_movements(pirep_id) WHERE event_type='FLIGHT_ARRIVAL'""")
    con.execute("""CREATE INDEX IF NOT EXISTS idx_cargo_latest_arrival
                  ON cargo_movements(shipment_id,id) WHERE event_type='FLIGHT_ARRIVAL'""")
    con.execute("""CREATE INDEX IF NOT EXISTS idx_cargo_receipt_report_period
                  ON cargo_movements(event_time,shipment_id) WHERE event_type='ORDER_RECEIVED'""")
    con.execute("""CREATE INDEX IF NOT EXISTS idx_cargo_delivery_report_period
                  ON cargo_movements(event_time,shipment_id,pirep_id)
                  WHERE event_type='FLIGHT_ARRIVAL' AND status IN ('DELIVERED','DELIVERED_LATE')""")
    con.execute("""CREATE INDEX IF NOT EXISTS idx_cargo_recovery_arrival ON cargo_movements(event_time,shipment_id)
        WHERE event_type='FLIGHT_ARRIVAL' AND CASE WHEN json_valid(details) THEN
        json_type(details,'$.recovery_class')='text' ELSE 0 END""")
    columns = {row["name"] for row in con.execute("PRAGMA table_info(cargo_shipments)")}
    if "reserved_booking_key" not in columns:
        con.execute("ALTER TABLE cargo_shipments ADD COLUMN reserved_booking_key TEXT")
    if "reserved_previous_status" not in columns:
        con.execute("ALTER TABLE cargo_shipments ADD COLUMN reserved_previous_status TEXT")
    if "claimed_by" not in columns:
        con.execute("ALTER TABLE cargo_shipments ADD COLUMN claimed_by TEXT")
    if "claimed_until" not in columns:
        con.execute("ALTER TABLE cargo_shipments ADD COLUMN claimed_until REAL")
    con.execute("""CREATE INDEX IF NOT EXISTS idx_cargo_reservation ON cargo_shipments(reserved_booking_key, status)
        WHERE reserved_booking_key IS NOT NULL""")
    con.execute("""CREATE INDEX IF NOT EXISTS idx_cargo_booked_origin ON cargo_shipments(booking_key)
        WHERE status='BOOKED' AND reserved_booking_key IS NULL""")
    con.execute("CREATE INDEX IF NOT EXISTS idx_cargo_status_updated ON cargo_shipments(status, updated_at)")
    discretionary.migrate(con)
    # HUM is the IATA code for human remains. PAC once used it for humanitarian aid: take it off stored relief freight.
    for row in con.execute("SELECT id, handling FROM cargo_shipments WHERE handling LIKE '%\"HUM\"%'").fetchall():
        codes = [c for c in json.loads(row["handling"] or "[]") if c != "HUM"] or ["GEN"]
        con.execute("UPDATE cargo_shipments SET handling=? WHERE id=?", (json.dumps(codes), row["id"]))


def has_route(routes, origin, destination):
    return any((r.get("origin") or {}).get("icao") == origin
               and (r.get("destination") or {}).get("icao") == destination
               and r.get("category") == "Scheduled" for r in routes)


NEAR_NM = cargo_road.DEFAULT_NM
MAX_DETOUR = 1.45
DISPATCH_SETTING = "cargo_revised_dispatch_enabled"
_ctx = {"near": None, "routes": None, "partner": None, "handoff": None, "dispatch_policy": None, "road_policy": None}


def set_context(near=None, routes=None, *, partner=None, handoff=None, dispatch_policy=None, road_policy=None):
    """near(a, b) -> nautical miles between two airports (or None); routes() -> PAC's routes. Set once by the app."""
    _ctx.update(near=near, routes=routes, partner=partner, handoff=handoff, dispatch_policy=dispatch_policy, road_policy=road_policy)


def road_policy(con, origin=None, now=None):
    policy = _ctx["road_policy"]
    return policy(con, origin, now) if policy else None


def arrival_estimate(mission, now):
    mission = mission or {}
    schedule = mission.get("soc") or {}
    departure = max(now, schedule.get("dep") or now)
    block = mission.get("target_block_min") or ((mission.get("distance_nm") or 0) / 400 * 60 + 45)
    return unload_arrival(mission, departure + block * 60)


def unload_arrival(mission, arrival):
    return arrival + 60 * sum((leg.get("target_block_min") or 0) + (leg.get("ground_before_min") or 0)
                              for leg in mission.get("rotation_payload_sectors", ()))


def dispatch_enabled(settings):
    return settings.get("unified_persistent_cargo") is True and settings.get(DISPATCH_SETTING) is True


def revised_dispatch():
    policy = _ctx["dispatch_policy"]
    return policy() if policy else False


def external_custody(booking_key, data):
    return str(booking_key or "").startswith("INTERLINE:") or bool(data.get("interline"))


def gateway_partner(gateway, destination):
    resolve = _ctx["partner"]
    return resolve(gateway, destination) if resolve else None


def station_distance(a, b):
    """Use the app's airport coordinates for cargo routing and settlement."""
    return _ctx["near"](a, b) if _ctx["near"] else None


def nearby(a, b):
    """Two different airports close enough for the last leg to go by road (road feeder service)."""
    if not a or not b or a == b:
        return False
    d = station_distance(a, b)
    return d is not None and d <= NEAR_NM


def reachable(routes, destination, final):
    """(ok, by_truck): the shipment can travel on a flight to `destination`: it's going there, PAC flies on from there,
    or its final airport is within 300 nm and the last leg goes by truck."""
    if final == destination or has_route(routes, destination, final):
        return True, False
    return (True, True) if nearby(destination, final) else (False, False)


def service_customer(mission):
    sector = mission.get("soc") or mission.get("soc_basic") or {}
    return sector.get("customer_ref")


def allocation_problem(con, item, mission, *, confirmed_custody=None):
    """Check custody and service ownership before offering a whole AWB."""
    data = item["data"]
    if external_custody(item["booking_key"], data):
        sid = item["id"]
        confirmed = local_bridge_custody(con, sid) if confirmed_custody is None else sid in confirmed_custody
        if not confirmed:
            return f"AWB {item['awb']} needs confirmed local Interline custody."
    if item["security_status"] and item["security_status"] not in ("SPX", "SCO", "SHR"):
        return f"AWB {item['awb']} needs a supported cargo security status."
    customer = service_customer(mission)
    if customer and data.get("customer_ref") != customer:
        return f"AWB {item['awb']} belongs to a different customer than this service."
    if data.get("contract") or data.get("contract_id"):
        return f"AWB {item['awb']} requires its assigned contract service."
    return None


def eligible_sector(routes, origin, destination, final, data, *, dispatch_policy=None, exclusion=None,
                    road=None, feeder=None):
    def unavailable(category, truck=False):
        if exclusion is not None:
            exclusion.append(category)
        return False, truck

    if feeder:
        return True, not feeder.get("onward")
    if data.get("unified_persistent_cargo"):
        if road is None and data.get("truck_from") == destination and nearby(destination, final):
            return True, True
        if destination == origin or destination == (data.get("origin") or {}).get("icao"):
            return unavailable("route")
        if destination == final:
            return True, False
        # A new connection uses the commercial network. If its planned connection
        # changes, another eligible onward flight or the road feeder can take it.
        if dispatch_policy is None:
            dispatch_policy = revised_dispatch()
        routes = [r for r in routes if not (r.get("contract_id") or dispatch_policy and r.get("contract"))
                  and r.get("customer_ref") in (None, data.get("customer_ref"))]
        export_path = data.get("organic_export_path") or data.get("strategic_export_path")
        if isinstance(export_path, list) and export_path and export_path[-1] == final:
            itinerary = [(data.get("origin") or {}).get("icao"), *export_path]
            if origin in itinerary:
                remaining = itinerary[itinerary.index(origin)+1:]

                def connected(stops):
                    return all(has_route(routes, a, b) for a, b in zip(stops, stops[1:]))

                # A planned unloading gateway may be reached via technical stops
                # on a verified Otto itinerary. The release still validates every leg.
                if destination in remaining and connected(remaining[remaining.index(destination):]):
                    return True, False
                if connected([origin, *remaining]):
                    return unavailable("route")
        if origin == (data.get("origin") or {}).get("icao") and destination != final:
            via = data.get("connection")
            if via and has_route(routes, origin, via) and has_route(routes, via, final):
                return (True, False) if destination == via else unavailable("route")
            if has_route(routes, origin, final):
                return unavailable("route")
        compatible, truck = (reachable(routes, destination, final) if road is None else
                             (has_route(routes, destination, final), False))
        if not compatible:
            return unavailable("connection", truck)
        if not dispatch_policy:
            return compatible, truck
        before = station_distance(origin, final)
        after = station_distance(destination, final)
        incoming = station_distance(origin, destination)
        if before is not None and after is not None and incoming is not None:
            # Preserve booked paths and explicit road feeders above. An inferred
            # diversion must make progress within the stocking detour limit.
            if after >= before or incoming + after > MAX_DETOUR * before:
                return unavailable("detour")
        return True, truck
    compatible, truck = (reachable(routes, destination, final) if road is None else
                         (final == destination or has_route(routes, destination, final), False))
    return (compatible, truck) if compatible else unavailable("connection", truck)


EXCLUSION_REASONS = {
    "route": "The commercial unloading point cannot serve this destination under the current route and cargo rules.",
    "connection": "No supported onward connection serves this shipment's final destination from the unloading airport.",
    "detour": "This sector would move the freight away from its destination or exceed the allowed routing detour.",
}


def exclusion_category(reason):
    if "custody" in reason or "another manifest" in reason:
        return "custody"
    if "contract" in reason or "different customer" in reason:
        return "contract"
    return "restriction"


def transfer_exclusion(row, kind, reason, category=None):
    weight = cargo_manifest.positive(row["gross_weight_lbs"])
    return dict(awb=row["awb"], origin=row["origin"], destination=row["destination"],
                commodity=row["commodity"], gross_weight_lbs=float(weight) if weight is not None else None,
                kind=kind, category=category or kind, reason=reason)


def commercial_routing(routes, origin, unload, item, compatible, truck, partner, *, restriction=None, allow=False):
    data, final = item["data"], item["destination"]
    if not compatible:
        if external_custody(item["booking_key"], data):
            restriction = restriction or "Interline freight must follow its authorized routing."
        elif not station_code(unload) or unload in (origin, item["origin"]) or final == origin:
            restriction = restriction or "This movement would return the freight or has no commercial unloading point."
    services = (not compatible or (unload != final and not (truck or partner))) and any(
        (r.get("origin") or {}).get("icao") == unload and (r.get("destination") or {}).get("icao") == final
        and r.get("category") == "Scheduled" and not (r.get("contract") or r.get("contract_id"))
        and r.get("customer_ref") in (None, data.get("customer_ref")) for r in routes)
    detour = False
    if not compatible and (services or nearby(unload, final)):
        before, after, incoming = (station_distance(a, b) for a, b in
                                   ((origin, final), (unload, final), (origin, unload)))
        detour = None not in (before, after, incoming) and (after >= before or incoming + after > MAX_DETOUR * before)
    result = discretionary.classification(origin=origin, unload=unload, final=final, compatible=compatible,
        truck=truck, partner=partner, services=services, data=data, detour=detour, restriction=restriction,
        discretionary=allow)
    if result["automatic_allowed"]:
        result["automatic_allowed"] = automatic_progress({**item, "truck": truck}, origin, unload)
    return result


def release_priority(item, unload, arrival_at, *, feeder_priority=False):
    due = item["customer_deadline"]
    if feeder_priority:
        kind = 0 if item["destination"] == unload else 2 if item.get("truck") else 1
        final_at = cargo_road.delivered_at(item.get("road_feeder", {}), arrival_at) if arrival_at else None
        return (not item["claimed_by_me"], bool(due and final_at and due < final_at), kind,
                due or float("inf"), item["awb"])
    if arrival_at is None:
        return (not item["claimed_by_me"], due or float("inf"), item["destination"] != unload, item["awb"])
    # Already unachievable promises remain loadable. First protect consignments
    # that can still meet their promise, preserving pilot holds and whole AWBs.
    return (not item["claimed_by_me"], due is not None and due < arrival_at, due or float("inf"),
            item["destination"] != unload, item["awb"])


def automatic_progress(item, origin, destination):
    """Require progress for an inferred connection on an already eligible sector."""
    final = item["destination"]
    if destination == final:
        return True
    if final == origin or destination == item["origin"]:
        return False

    data = item["data"]
    if item.get("truck") and data.get("truck_from") == destination:
        return True
    if data.get("unified_persistent_cargo"):
        if origin == item["origin"] and destination == data.get("connection"):
            return True
        path = data.get("organic_export_path") or data.get("strategic_export_path")
        if isinstance(path, list) and path and path[-1] == final:
            stops = [item["origin"], *path]
            if origin in stops and destination in stops[stops.index(origin) + 1:]:
                return True

    before = station_distance(origin, final)
    after = station_distance(destination, final)
    return before is not None and after is not None and after < before


def waiting_transfers(con, origin, now, pilot_id=None, *, shipment_ids=None, release_fields=False):
    """Station inventory before applying a flight's routing policy."""
    chosen = "" if shipment_ids is None else "AND id IN (SELECT value FROM json_each(?))"
    args = [str(origin or "").upper(), now, pilot_id or ""]
    if shipment_ids is not None:
        args.append(json.dumps(shipment_ids))
    args.extend((pilot_id or "", now))
    receipt = """, CASE WHEN booking_key LIKE 'ORDER:%' THEN (
        SELECT details FROM cargo_movements WHERE shipment_id=cargo_shipments.id AND event_type='ORDER_RECEIVED'
        ORDER BY event_time,id LIMIT 1) END AS receipt""" if release_fields else ""
    return con.execute(f"""SELECT id, awb, origin, destination, current_station, status, shipper, consignee,
        commodity, pieces, gross_weight_lbs, data, claimed_by, claimed_until, booking_key, source_awb, security_status,
        updated_at, handling {receipt}
        FROM cargo_shipments
        WHERE current_station=? AND status IN ('AT_STATION','HELD_AT_STATION') AND reserved_booking_key IS NULL
          AND (claimed_by IS NULL OR claimed_until < ? OR claimed_by=?) {chosen}
        ORDER BY (claimed_by=? AND claimed_until>=?) DESC, updated_at, awb""", args).fetchall()


def transfer_options(con, origin, destination, routes, pilot_id=None, now=None, *, release_fields=False, mission=None,
                     blocked=None, selected_ids=None, discretionary_review=False, include_discretionary=False,
                     road=None, arrival_at=None):
    """Freight waiting at `origin` that a flight to `destination` can carry. Freight another pilot has claimed
    (held for their next flight, up to 24 hours) is left out; the pilot's own claims come first."""
    origin, destination = str(origin or "").upper(), str(destination or "").upper()
    now = now or time.time()
    rotation = (mission or {}).get("soc_rotation")
    if rotation and rotation["technical_origin"]:
        key = "ROT:" + rotation["id"]
        rows = con.execute("""SELECT s.id, m.details FROM cargo_shipments s
            LEFT JOIN cargo_movements m ON m.id=(SELECT MAX(last.id) FROM cargo_movements last
                WHERE last.shipment_id=s.id AND last.event_type='FLIGHT_ARRIVAL')
            WHERE s.reserved_booking_key=? ORDER BY m.id,s.awb""", (key,)).fetchall()
        ids = [row["id"] for row in rows]
        evidence = {row["id"]: shipment_data(row["details"]) for row in rows}
        if selected_ids is not None and set(selected_ids) != set(ids):
            raise ValueError("Only the complete through manifest can continue from this technical stop.")
        return [dict(item, claimed_by_me=True, uld_buildup=evidence[item["id"]].get("uld_buildup"),
                     road_feeder=evidence[item["id"]].get("road_feeder_authorization"),
                     customer_deadline=customer_deadline(con, item["id"], item["booking_key"].startswith("ORDER:"), item["data"]))
                for item in selected_transfers(con, ids, origin, destination, routes, key, pilot_id, mission=mission)]
    if rotation:
        destination = rotation["unload"]
    road = road_policy(con, origin, now) if road is None else road
    arrival_at = arrival_at or arrival_estimate(mission, now)
    rows = waiting_transfers(con, origin, now, pilot_id, release_fields=release_fields or bool(road and road.maximum),
                             shipment_ids=selected_ids)
    available, itinerary = [], {}
    routes = list(routes)
    dispatch_policy = revised_dispatch()
    held = None
    for row in rows:
        if rotation and row["destination"] in rotation.get("technical_stops", ()):
            if blocked is not None:
                blocked.append(transfer_exclusion(row, "route", "Final destination is a technical stop on this rotation."))
            continue
        item = dict(row)
        if not discretionary_review:
            item.pop("updated_at")
        if not release_fields:
            item.pop("handling")
        by, until = item.pop("claimed_by", None), item.pop("claimed_until", None) or 0
        item["claimed_by_me"] = bool(pilot_id and by == pilot_id and until >= now)
        data = item["data"] = shipment_data(item["data"])
        if problem := cargo_manifest.problem(item):
            if selected_ids is not None:
                raise ValueError(problem)
            if blocked is not None:
                blocked.append(transfer_exclusion(row, "integrity", problem))
            continue
        external = external_custody(row["booking_key"], data)
        if external and mission is None and not local_bridge_custody(con, row["id"]):
            continue
        # Route compatibility is market-level. Custody and ownership still validate each AWB.
        path = data.get("organic_export_path") or data.get("strategic_export_path")
        routing = tuple(path) if isinstance(path, list) and all(isinstance(code, str) for code in path) else ()
        due = retained_deadline(item.pop("receipt", None), data)
        feeder = (road.plan(origin, destination, row["destination"], data, external=external, handling=row["handling"],
                            deadline=due, arrival=arrival_at, weight=row["gross_weight_lbs"], detour=MAX_DETOUR)
                  if road is not None else None)
        key = (row["destination"], external, bool(data.get("unified_persistent_cargo")), data.get("truck_from"),
               bool(feeder), bool((feeder or {}).get("onward")),
               (data.get("origin") or {}).get("icao"), data.get("connection"), data.get("customer_ref"), routing)
        if key not in itinerary:
            exclusion = [] if blocked is not None else None
            if rotation and row["destination"] == destination and origin != destination:
                # A verified commercial endpoint supersedes a suggested transit
                # path. The hold, customer, AWB and contract checks still apply.
                ok, truck = True, False
            else:
                ok, truck = eligible_sector(routes, origin, destination, row["destination"], data,
                                            dispatch_policy=dispatch_policy, exclusion=exclusion, road=road, feeder=feeder)
            partner = (gateway_partner(destination, row["destination"])
                       if not external and (not ok or truck and data.get("truck_from") != destination) else None)
            itinerary[key] = (ok or bool(partner), truck and not partner, partner, exclusion[0] if exclusion else "route")
        ok, truck, partner, category = itinerary[key]
        if truck and feeder:
            item["road_feeder"] = feeder
        if include_discretionary or item.get("road_feeder"):
            if held is None:
                held = current_manifest_refs(con, include_otto=True)
            if item["id"] in held[0] or item["awb"] in held[1]:
                if blocked is not None:
                    blocked.append(transfer_exclusion(row, "restriction", "AWB already appears on an active manifest.", "custody"))
                continue
        if discretionary_review:
            restriction = allocation_problem(con, item, mission or {}) if ok or include_discretionary else None
            item["routing"] = commercial_routing(routes, origin, destination, item, ok, truck, partner,
                                                 restriction=restriction, allow=include_discretionary)
            if not item["routing"]["manual_allowed"]:
                if blocked is not None:
                    blocked.append(dict(transfer_exclusion(row, "restriction" if restriction or
                        item["routing"]["classification"] == "prohibited" else "route", item["routing"]["reason"],
                        exclusion_category(restriction) if restriction else category),
                        routing=item["routing"]))
                continue
            item["customer_deadline"] = due
            item["truck"] = truck
            if partner:
                item["onward_partner"] = partner
            available.append(item)
            continue
        problem = (allocation_problem(con, item, mission) if mission is not None and ok else
                   EXCLUSION_REASONS[category]
                   if not ok else None)
        if problem:
            if blocked is not None:
                blocked.append(transfer_exclusion(row, "restriction" if ok else "route", problem,
                                                  exclusion_category(problem) if ok else category))
            continue
        item["truck"] = truck
        if partner:
            item["onward_partner"] = partner
        if release_fields:
            item["customer_deadline"] = due
        else:
            item.pop("booking_key")
            item.pop("security_status")
        available.append(item)
    return available


def shipper_freight(con, shipper, station, destinations, routes, pilot_id=None, now=None):
    """One shipper's freight waiting at `station`, and which of `destinations` (where today's flights from the station go)
    can carry each piece. Same rules as transfer_options, so anything listed here can go on the load sheet: not
    reserved for a booking, and not claimed by another pilot."""
    station = str(station or "").upper()
    now = now or time.time()
    dests = list(dict.fromkeys(str(d or "").upper() for d in destinations or [] if d))[:200]
    routes = list(routes)
    road = road_policy(con, station, now)
    estimates = {r["destination"]["icao"]: arrival_estimate(r, now) for r in routes
                 if (r.get("origin") or {}).get("icao") == station and r.get("destination")}
    rows = con.execute("""SELECT id, awb, destination, commodity, pieces, gross_weight_lbs, data, claimed_by,
        claimed_until, booking_key, handling
        FROM cargo_shipments WHERE shipper=? AND current_station=? AND status IN ('AT_STATION','HELD_AT_STATION')
          AND reserved_booking_key IS NULL ORDER BY updated_at, awb""", (shipper, station)).fetchall()
    out, held = [], 0
    dispatch_policy = revised_dispatch()
    for row in rows:
        mine = bool(pilot_id and row["claimed_by"] == pilot_id and (row["claimed_until"] or 0) >= now)
        if row["claimed_by"] and (row["claimed_until"] or 0) >= now and not mine:
            held += 1
            continue
        data = shipment_data(row["data"])
        carry, truck = [], []
        external = external_custody(row["booking_key"], data)
        due = None
        for d in dests:
            feeder = None
            if road and (data.get("truck_from") == d or road.progress(station, d, row["destination"], MAX_DETOUR)):
                if due is None:
                    due = customer_deadline(con, row["id"], row["booking_key"].startswith("ORDER:"), data) or 0
                feeder = road.plan(station, d, row["destination"], data, external=external, handling=row["handling"],
                                   deadline=due, arrival=estimates.get(d), weight=row["gross_weight_lbs"])
            ok, by_truck = eligible_sector(routes, station, d, row["destination"], data, dispatch_policy=dispatch_policy,
                                          road=road, feeder=feeder)
            if ok:
                carry.append(d)
                if by_truck:
                    truck.append(d)
        out.append({"id": row["id"], "awb": row["awb"], "destination": row["destination"], "commodity": row["commodity"],
                    "pieces": row["pieces"], "weight_lbs": round(row["gross_weight_lbs"] or 0), "deadline": data.get("deadline"),
                    "claimed_by_me": mine, "carry_to": carry, "truck_from": truck})
    return {"shipments": out, "held_by_others": held}


TRANSFER_LIMIT = 100


def validate_transfer_ids(shipment_ids):
    if not isinstance(shipment_ids, list) or len(shipment_ids) > TRANSFER_LIMIT:
        raise ValueError("Choose no more than 100 transfer shipments.")
    if any(not isinstance(shipment_id, str) or len(shipment_id) != 32
           or any(char not in "0123456789abcdef" for char in shipment_id) for shipment_id in shipment_ids):
        raise ValueError("A selected transfer shipment is invalid.")
    if len(set(shipment_ids)) != len(shipment_ids):
        raise ValueError("A transfer shipment was selected more than once.")


def selected_transfers(con, shipment_ids, origin, destination, routes, booking_key=None, pilot_id=None, *, mission=None,
                       include_discretionary=False, arrival_at=None):
    validate_transfer_ids(shipment_ids)
    if booking_key:
        allowed = {}
        for shipment_id in shipment_ids:
            row = con.execute("""SELECT id, awb, origin, destination, current_station, status, shipper, consignee,
                commodity, pieces, gross_weight_lbs, reserved_booking_key, data, booking_key, source_awb, security_status
                FROM cargo_shipments WHERE id=?""", (shipment_id,)).fetchone()
            if (not row or row["current_station"] != str(origin or "").upper() or row["status"] != "BOOKED"
                    or row["reserved_booking_key"] != booking_key):
                raise ValueError(f"Transfer shipment {shipment_id} is no longer reserved on this flight.")
            item = dict(row)
            item["data"] = shipment_data(item["data"])
            if problem := cargo_manifest.problem(item):
                raise ValueError(problem)
            external = external_custody(row["booking_key"], item["data"])
            if external and not local_bridge_custody(con, shipment_id):
                raise ValueError(f"Transfer shipment {row['awb']} needs confirmed local Interline custody.")
            # The exact existing reservation survives schedule and mode changes.
            if not item["data"].get("unified_persistent_cargo") and mission is None:
                arrival = str(destination or "").upper()
                if not reachable(list(routes), arrival, row["destination"])[0] and (
                        external or not gateway_partner(arrival, row["destination"])):
                    raise ValueError(f"Transfer shipment {row['awb']} is not routed through {destination}.")
            allowed[shipment_id] = item
    else:
        # Keep warehouse provenance for the shared packer's compatibility check.
        allowed = {item["id"]: item for item in transfer_options(con, origin, destination, routes, pilot_id,
                   release_fields=True, mission=mission, selected_ids=shipment_ids,
                   discretionary_review=include_discretionary, include_discretionary=include_discretionary,
                   arrival_at=arrival_at)}
    selected = []
    for shipment_id in shipment_ids:
        item = allowed.get(shipment_id)
        if not item:
            raise ValueError("A selected shipment is no longer available for this route. Refresh the load sheet.")
        selected.append(item)
    return selected


def _next_awb(con, reserved):
    con.execute("CREATE TABLE IF NOT EXISTS cargo_awb_sequence (id INTEGER PRIMARY KEY CHECK(id=1), next_serial INTEGER NOT NULL)")
    con.execute("INSERT OR IGNORE INTO cargo_awb_sequence (id, next_serial) VALUES (1, 1000000)")
    while True:
        row = con.execute("SELECT next_serial FROM cargo_awb_sequence WHERE id=1").fetchone()
        serial = int(row[0])
        if serial > 9999999:
            raise RuntimeError("The PAC air waybill number range is exhausted.")
        con.execute("UPDATE cargo_awb_sequence SET next_serial=? WHERE id=1", (serial + 1,))
        awb = f"901-{serial:07d}{serial % 7}"
        if awb not in reserved and not con.execute("SELECT 1 FROM cargo_shipments WHERE awb=?", (awb,)).fetchone():
            return awb


def _rewrite_awbs(value, replacements):
    if isinstance(value, dict):
        for key, item in list(value.items()):
            if key != "cargo_source_awb":
                value[key] = _rewrite_awbs(item, replacements)
        return value
    if isinstance(value, list):
        for index, item in enumerate(value):
            value[index] = _rewrite_awbs(item, replacements)
        return value
    if isinstance(value, str) and replacements:
        pattern = "|".join(re.escape(awb) for awb in sorted(replacements, key=len, reverse=True))
        return re.sub(pattern, lambda match: replacements[match[0]], value)
    return value


def booking_cargo_key(booking, pilot_id):
    requested_at = booking.get("requested_at")
    return f"{pilot_id}:{requested_at}" if requested_at is not None else None


def station_code(value):
    return isinstance(value, str) and bool(re.fullmatch(r"[A-Z0-9]{3,4}", value))


def shipment_data(raw):
    try:
        data = json.loads(raw or "{}")
    except (ValueError, TypeError):
        return {}
    return data if isinstance(data, dict) else {}


def held_booking_lines(booking):
    """Yield manifest rows still held by the booking, including AWB-only legacy rows."""
    dispatch = booking.get("dispatch")
    lines = dispatch.get("shipments") if isinstance(dispatch, dict) else None
    released = booking.get("cargo_released_ids")
    released = {sid for sid in released if isinstance(sid, str)} if isinstance(released, list) else set()
    for item in lines if isinstance(lines, list) else ():
        if isinstance(item, dict):
            sid = item.get("shipment_id")
            if not isinstance(sid, str) or sid not in released:
                yield item


def current_manifest_refs(con, *, other_than=None, include_otto=False):
    """IDs and AWBs in currently held manifests, including older AWB-only manifests."""
    ids, awbs = set(), set()
    tables = {row[0] for row in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name IN ('bookings','otto_flights')")}
    manifests = []
    if "bookings" in tables:
        manifests.extend(shipment_data(raw) for pid, raw in con.execute("SELECT pilot_id,data FROM bookings")
                         if other_than is None or pid != other_than)
    if include_otto and "otto_flights" in tables:
        manifests.extend(shipment_data(raw).get("booking") or {} for (raw,) in con.execute(
            "SELECT detail FROM otto_flights WHERE status IN ('Committed','Enroute','Settling')"))
    for manifest in manifests:
        for item in held_booking_lines(manifest):
            sid, awb = item.get("shipment_id"), item.get("awb")
            if isinstance(sid, str):
                ids.add(sid)
            if isinstance(awb, str):
                awbs.add(awb)
    return ids, awbs


DEADLINE_LIMIT = 253402300800


def valid_deadline(value):
    return type(value) in (int, float) and 0 < value < DEADLINE_LIMIT


def waiting_clocks_sql(*, unreserved=False, stock_only=False, include_dwell=True):
    """Station-entry and original customer promise expressions used in reports."""
    materialization = "MATERIALIZED" if sqlite3.sqlite_version_info >= (3, 35, 0) else ""
    fields = ",s.status,s.booking_key,s.origin,s.data,s.claimed_by,s.claimed_until" if unreserved and not stock_only else ""
    reservations = " AND s.reserved_booking_key IS NULL" if unreserved else ""
    # Claim, booking and release updates are not station-entry events.
    dwell = """,
        COALESCE((SELECT m.event_time FROM cargo_movements m WHERE m.shipment_id=s.id
                  AND m.to_station=s.current_station AND m.from_station IS NOT m.to_station
                  AND m.event_type IN ('FLIGHT_ARRIVAL','FLIGHT_REJECTED','FLIGHT_REINSTATED','FLIGHT_NOT_CREDITED',
                      'ORDER_RECEIVED','INTERLINE_RECEIVED','SPLIT_LOAD_WAITING','BOOKED')
                  ORDER BY m.event_time DESC,m.id DESC LIMIT 1),
                 CASE WHEN s.current_station=s.origin THEN s.created_at END) AS station_since""" if include_dwell else ""
    return """WITH waiting_rows AS """ + materialization + """ (
    SELECT s.current_station AS station, s.destination, s.gross_weight_lbs,s.updated_at""" + fields + """,
        CASE WHEN json_valid(s.data) THEN json_extract(s.data,'$.deadline') END AS legacy_due,
        (SELECT CASE WHEN json_valid(o.details) THEN json_extract(o.details,'$.deadline') END
         FROM cargo_movements o WHERE s.booking_key LIKE 'ORDER:%' AND o.shipment_id=s.id
         AND o.event_type='ORDER_RECEIVED' ORDER BY o.event_time,o.id LIMIT 1) AS receipt_due""" + dwell + """
    FROM cargo_shipments s WHERE s.status IN ('AT_STATION','HELD_AT_STATION')""" + reservations + """
), normalized AS (
    SELECT *, CASE WHEN typeof(receipt_due) IN ('integer','real') AND receipt_due>0 AND receipt_due<253402300800
              THEN receipt_due WHEN typeof(legacy_due) IN ('integer','real') AND legacy_due>0 AND legacy_due<253402300800
              THEN legacy_due END AS customer_deadline FROM waiting_rows
) """


def customer_deadline(con, sid, native_order, data):
    if native_order:
        first = con.execute("""SELECT details FROM cargo_movements WHERE shipment_id=? AND event_type='ORDER_RECEIVED'
                             ORDER BY event_time,id LIMIT 1""", (sid,)).fetchone()
        if first:
            return retained_deadline(first[0], data)
    return retained_deadline(None, data)


def retained_deadline(receipt, data):
    if receipt:
        deadline = shipment_data(receipt).get("deadline")
        if valid_deadline(deadline):
            return deadline
    deadline = data.get("deadline")
    return deadline if valid_deadline(deadline) else None


def register_booking(con, booking, pilot_id, *, amend=False, owner_key=None, now=None):
    dispatch = booking.get("dispatch") or {}
    listed = dispatch.get("shipments") or []
    if not listed:
        return []

    booking_key = owner_key or booking_cargo_key(booking, pilot_id)
    if booking_key is None:
        raise ValueError("A booked cargo flight must have a booking timestamp.")
    origin = (dispatch.get("origin") or {}).get("icao") or (booking.get("mission", {}).get("origin") or {}).get("icao") or ""
    destination = (dispatch.get("destination") or {}).get("icao") or (booking.get("mission", {}).get("destination") or {}).get("icao") or ""
    now = time.time() if now is None else now
    released = set(booking.get("cargo_released_ids") or [])     # waiting freight handed back while this booking sat idle
    listed = [s for s in listed if s.get("shipment_id") not in released]
    selected_ids = set(booking.get("cargo_transfer_ids") or []) - released
    otto_routing = booking.get("otto_cargo_routing") or {}
    listed_transfer_ids = {shipment.get("shipment_id") for shipment in listed if shipment.get("transfer")}
    if selected_ids != listed_transfer_ids:
        raise ValueError("The selected transfer cargo does not match the dispatch manifest.")
    other_manifest = None
    registered = []
    completed_transfers = set()
    promises = {}
    replacements = {}
    source_awbs = set()
    reserved_awbs = set()

    for shipment in listed:
        source_awb = str(shipment.get("cargo_source_awb") or shipment.get("awb") or "").strip()
        if not source_awb:
            raise ValueError("A generated shipment is missing its air waybill.")
        if source_awb in source_awbs:
            raise ValueError(f"Multiple shipments share air waybill {source_awb}.")
        source_awbs.add(source_awb)

        row = None
        reserved_previous_status = None
        existing_status = None
        shipment_id = shipment.get("shipment_id")
        if shipment_id:
            row = con.execute("""SELECT id, awb, current_station, status, reserved_booking_key,
                reserved_previous_status, booking_key, source_awb, gross_weight_lbs, pieces, claimed_by, claimed_until, data, security_status
                FROM cargo_shipments WHERE id=?""",
                              (shipment_id,)).fetchone()
        if row is None:
            row = con.execute("""SELECT id, awb, current_station, status, reserved_booking_key,
                reserved_previous_status, booking_key, source_awb, gross_weight_lbs, pieces, claimed_by, claimed_until, data, security_status
                FROM cargo_shipments WHERE booking_key=? AND source_awb=?""",
                              (booking_key, source_awb)).fetchone()

        if row:
            shipment_id, permanent_awb = row["id"], row["awb"]
            existing_status = row["status"]
            if shipment_id in selected_ids:
                transfer_event = con.execute("""SELECT 1 FROM cargo_movements WHERE shipment_id=? AND event_key=?""",
                                             (shipment_id, f"transfer-booking:{booking_key}:{shipment_id}")).fetchone()
                completed = bool(transfer_event and row["reserved_booking_key"] is None
                                 and row["current_station"] != origin)
                if completed:
                    completed_transfers.add(shipment_id)
                else:
                    already_reserved = (row["status"] == "BOOKED" and row["reserved_booking_key"] == booking_key)
                    if row["current_station"] != origin or (
                            row["status"] not in ("AT_STATION", "HELD_AT_STATION") and not already_reserved):
                        raise ValueError(f"Transfer shipment {permanent_awb} is no longer at {origin}.")
                    if row["reserved_booking_key"] not in (None, booking_key):
                        raise ValueError(f"Transfer shipment {permanent_awb} is already booked on another flight.")
                    if not already_reserved:
                        mission = booking.get("mission") or {}
                        if mission.get("unified_persistent_cargo"):
                            problem = allocation_problem(con, {**dict(row), "data": shipment_data(row["data"])}, mission)
                            if problem:
                                raise ValueError(problem)
                        if other_manifest is None:
                            other_manifest = current_manifest_refs(con, other_than=pilot_id)
                        if shipment_id in other_manifest[0] or permanent_awb in other_manifest[1]:
                            raise ValueError(f"Transfer shipment {permanent_awb} appears on another manifest. Ask Staff to review it.")
                    if (not already_reserved and row["claimed_by"] not in (None, pilot_id)
                            and (row["claimed_until"] or 0) >= now):
                        raise ValueError(f"Transfer shipment {permanent_awb} is held by another pilot.")
                    if ((row["booking_key"].startswith("INTERLINE:") or shipment_data(row["data"]).get("interline"))
                            and not local_bridge_custody(con, shipment_id)):
                        raise ValueError(f"Transfer shipment {permanent_awb} needs confirmed local Interline custody.")
                    if (not already_reserved and (shipment.get("weight_lbs") != row["gross_weight_lbs"]
                            or shipment.get("pieces") != row["pieces"])):
                        raise ValueError(f"The quantity of transfer shipment {permanent_awb} changed. Reload the manifest.")
                    reserved_previous_status = row["reserved_previous_status"] or (
                        "AT_STATION" if already_reserved else row["status"])
            elif row["booking_key"] != booking_key or row["reserved_booking_key"] is not None:
                raise ValueError(f"Air waybill {permanent_awb} belongs to another shipment commitment.")
            if shipment_id in selected_ids:
                source_awb = row["source_awb"]
                # The station record owns the original promise, even if an older manifest omits it.
                source_data = shipment_data(row["data"])
                due = customer_deadline(con, shipment_id, row["booking_key"].startswith("ORDER:"), source_data)
                if due is not None:
                    promises[shipment_id] = due
                elif "deadline" in source_data:
                    promises[shipment_id] = source_data["deadline"]
        else:
            if shipment_id in selected_ids:
                raise ValueError(f"Transfer shipment {source_awb} no longer exists.")
            shipment_id = uuid.uuid4().hex
            candidate = str(shipment["awb"])
            collision = con.execute("SELECT 1 FROM cargo_shipments WHERE awb=?", (candidate,)).fetchone()
            permanent_awb = _next_awb(con, reserved_awbs) if collision or candidate in reserved_awbs else candidate

        if permanent_awb in reserved_awbs:
            raise ValueError(f"Air waybill {permanent_awb} was assigned more than once in a booking.")
        reserved_awbs.add(permanent_awb)
        if shipment_id not in selected_ids and source_awb != permanent_awb:
            replacements[source_awb] = permanent_awb
        registered.append((shipment, shipment_id, source_awb, permanent_awb, existing_status, reserved_previous_status))

    _rewrite_awbs(dispatch, replacements)
    for shipment, shipment_id, source_awb, permanent_awb, existing_status, reserved_previous_status in registered:
        shipment["shipment_id"] = shipment_id
        shipment["cargo_source_awb"] = source_awb
        shipment["awb"] = permanent_awb
        shipment["unit_details"] = [
            {**p, "dg_entry": next((g for g in dispatch.get("dg") or []
                                    if g.get("pos") == p.get("pos") and g.get("awb") == permanent_awb), None)}
            for p in uld_load.awb_units(dispatch.get("positions") or [], permanent_awb)
        ]
        if existing_status is None:
            if problem := cargo_manifest.problem({"id": shipment_id, "awb": permanent_awb, "data": shipment}):
                raise ValueError(problem)
        stored = dict(shipment, deadline=promises[shipment_id]) if shipment_id in promises else shipment
        payload = json.dumps(stored, separators=(",", ":"), ensure_ascii=False)
        details = json.dumps({
            "service": shipment.get("service"),
            "units": shipment.get("units") or [],
            "weight_lbs": shipment.get("weight_lbs"),
            "pieces": shipment.get("pieces"),
            "uld_assignments": [
                {"position": p.get("pos"), "uld": p.get("uld"), "unit": p.get("unit")}
                for p in uld_load.awb_units(dispatch.get("positions") or [], permanent_awb)
            ],
        }, separators=(",", ":"))
        row = con.execute("SELECT id,data FROM cargo_shipments WHERE id=?", (shipment_id,)).fetchone()
        if row:
            if shipment_id in completed_transfers:
                continue
            if shipment_id in selected_ids:
                con.execute("""UPDATE cargo_shipments SET status='BOOKED', reserved_booking_key=?,
                    reserved_previous_status=?, updated_at=? WHERE id=?""",
                    (booking_key, reserved_previous_status, now, shipment_id))
            else:
                restored = amend and existing_status == "WITHDRAWN" and con.execute("""SELECT id FROM cargo_movements
                    WHERE shipment_id=? AND event_type='BOOKING_CANCELLED'
                    AND json_extract(details,'$.action')='amended'
                    AND id=(SELECT MAX(id) FROM cargo_movements WHERE shipment_id=?)""",
                    (shipment_id, shipment_id)).fetchone()
                if restored:
                    con.execute("""INSERT INTO cargo_movements (shipment_id,event_key,event_type,event_time,from_station,
                        to_station,pilot_id,flight_number,status,details) VALUES (?,?,?,?,?,?,?,?,?,?)""",
                        (shipment_id, f"booking-restored:{booking_key}:{restored['id']}", "BOOKING_REINSTATED", now,
                         origin, origin, pilot_id, dispatch.get("flight"), "BOOKED",
                         json.dumps({"booking_key": booking_key, "previous_status": "WITHDRAWN",
                                     "reason": "Restored to the same booking by a dispatch amendment"})))
                if amend and (restored or existing_status == "BOOKED"):
                    con.execute("""UPDATE cargo_shipments SET data=?, status='BOOKED', gross_weight_lbs=?, pieces=?,
                        chargeable_weight_kg=?, updated_at=? WHERE id=?""",
                        (payload, float(shipment.get("weight_lbs") or 0), int(shipment.get("pieces") or 0),
                         (shipment.get("awb_doc") or {}).get("chg_kg"), now, shipment_id))
                elif existing_status == "BOOKED":
                    con.execute("UPDATE cargo_shipments SET data=?, updated_at=? WHERE id=?", (payload, now, shipment_id))
        else:
            awb_doc = shipment.get("awb_doc") or {}
            screening = awb_doc.get("screen") or {}
            final_destination = (shipment.get("destination") or {}).get("icao") or destination
            con.execute("""INSERT INTO cargo_shipments
                (id, awb, booking_key, source_awb, origin, destination, current_station, status, shipper, consignee,
                 commodity, pieces, gross_weight_lbs, chargeable_weight_kg, priority, handling, security_status,
                 reserved_booking_key, reserved_previous_status, data, created_at, updated_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (shipment_id, permanent_awb, booking_key, source_awb, origin, final_destination, origin, "BOOKED",
                 (shipment.get("shipper") or {}).get("name") or "",
                 (shipment.get("consignee") or {}).get("name") or "",
                 shipment.get("contents") or "", int(shipment.get("pieces") or 0),
                 float(shipment.get("weight_lbs") or 0), awb_doc.get("chg_kg"),
                 dispatch.get("priority") or shipment.get("service"),
                 json.dumps(shipment.get("handling") or []), screening.get("status"), None, None, payload, now, now))
            con.execute("""INSERT OR IGNORE INTO cargo_movements
                (shipment_id, event_key, event_type, event_time, from_station, to_station, pilot_id, flight_number,
                 status, details)
                VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (shipment_id, f"booking:{booking_key}:{source_awb}", "BOOKED", now, None, origin, pilot_id,
                 dispatch.get("flight"), "BOOKED", details))
        if shipment_id in selected_ids:
            transfer_details = details
            if shipment_id in otto_routing:
                transfer_details = json.dumps({**json.loads(details), "otto_routing": otto_routing[shipment_id],
                                               "aircraft": booking["aircraft"], "registration": booking["airframe"]},
                                              separators=(",", ":"))
            con.execute("""INSERT OR IGNORE INTO cargo_movements
                (shipment_id, event_key, event_type, event_time, from_station, to_station, pilot_id, flight_number,
                 status, details)
                VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (shipment_id, f"transfer-booking:{booking_key}:{shipment_id}", "TRANSFER_BOOKED", now, origin, destination,
                 pilot_id, dispatch.get("flight"), "BOOKED", transfer_details))
            discretionary.commit(con, booking, booking_key, shipment_id, now)

    return [shipment_id for _, shipment_id, _, _, _, _ in registered]



def rotation_routing(booking):
    return booking.get("rotation_cargo_routing", booking.get("otto_cargo_routing"))


def prepare_rotation_routing(booking):
    if not (rotation := (booking.get("mission") or {}).get("soc_rotation")):
        return
    booking["rotation_cargo_routing"] = {
        line["shipment_id"]: dict(technical_stop=rotation["stop"] == "technical",
                                  itinerary_origin=rotation["itinerary_origin"],
                                  classification=booking.get("otto_cargo_routing", {}).get(line["shipment_id"], {}).get(
                                      "classification", "ground" if line.get("truck_from") == rotation["unload"] else "air"))
        for line in (booking.get("dispatch") or {}).get("shipments") or []
    }


def check_rotation_manifest(booking):
    required = booking.get("rotation_aboard") or {}
    listed = {line.get("shipment_id"): [line.get("weight_lbs"), line.get("pieces")]
              for line in (booking.get("dispatch") or {}).get("shipments") or []}
    if required and (listed != required or set(booking.get("cargo_released_ids") or ()) & required.keys()):
        raise ValueError("The through manifest must stay aboard intact at a technical stop.")


def claim_rotation_cargo(con, booking, pilot, *, owner_key=None):
    rotation = booking["mission"]["soc_rotation"]
    if not rotation["technical_origin"]:
        return
    owner = "ROT:" + rotation["id"]
    booking["rotation_aboard"] = {row["id"]: [row["gross_weight_lbs"], row["pieces"]]
        for row in con.execute("SELECT id,gross_weight_lbs,pieces FROM cargo_shipments WHERE reserved_booking_key=?", (owner,))}
    check_rotation_manifest(booking)
    con.execute("UPDATE cargo_shipments SET reserved_booking_key=? WHERE reserved_booking_key=?",
                (owner_key or booking_cargo_key(booking, pilot), owner))


def return_rotation_cargo(con, booking, pilot, *, owner_key=None):
    if booking.get("rotation_aboard"):
        owner = "ROT:" + booking["mission"]["soc_rotation"]["id"]
        con.execute("""UPDATE cargo_shipments SET reserved_booking_key=? WHERE reserved_booking_key=?
            AND id IN (SELECT key FROM json_each(?))""",
            (owner, owner_key or booking_cargo_key(booking, pilot), json.dumps(booking["rotation_aboard"])))


def booking_retains_cargo(con, key, manifested=()):
    """A booking owner may close only after all of its booked AWBs are accounted for."""
    if key is None:
        return False
    excluded = set(manifested)
    rows = con.execute("""SELECT id FROM cargo_shipments WHERE status='BOOKED' AND reserved_booking_key=?
        UNION ALL SELECT id FROM cargo_shipments WHERE status='BOOKED' AND booking_key=? AND reserved_booking_key IS NULL""",
        (key, key))
    return any(row["id"] not in excluded for row in rows)


def record_flight(con, booking, pirep, pirep_id, pilot_id):
    dispatch = booking.get("dispatch") or {}
    released = set(booking.get("cargo_released_ids") or [])
    shipments = [s for s in dispatch.get("shipments") or [] if s.get("shipment_id") not in released]
    key = booking_cargo_key(booking, pilot_id)
    # Filing is atomic. An exact replay must not re-register cargo now reserved elsewhere.
    if shipments and all(s.get("shipment_id") and con.execute("SELECT 1 FROM cargo_movements WHERE event_key=?",
            (f"pirep:{pirep_id}:{s['shipment_id']}",)).fetchone() for s in shipments):
        if booking_retains_cargo(con, key):
            raise ValueError("Booked cargo remains after this report. Review custody before closing the booking.")
        return
    registered = register_booking(con, booking, pilot_id)
    if len(registered) != len(shipments):
        raise RuntimeError("Not every dispatch shipment has a persistent cargo record.")
    record_arrival(con, booking, shipments, pirep, key,
                   f"pirep:{pirep_id}", time.time(), pilot_id=pilot_id, pirep_id=pirep_id)


def record_arrival(con, booking, shipments, pirep, key, arrival_key, now, *, pilot_id=None, pirep_id=None, service_at=None, otto_id=None):
    """Move the exact cargo owned by a committed flight, inside the caller's write transaction."""
    if booking_retains_cargo(con, key, (line["shipment_id"] for line in shipments)):
        raise ValueError("Booked cargo is missing from this arrival manifest. Review cargo custody before settlement.")
    dispatch = booking.get("dispatch") or {}
    planned_station = (dispatch.get("destination") or (booking.get("mission") or {}).get("destination") or {}).get("icao")
    actual_station = str(pirep.get("arr") or "").upper()
    otto_id = otto_id or (key.removeprefix("OTTO:") if key.startswith("OTTO:") else None)
    flight_status = str(pirep.get("status") or "")
    otto_routing = rotation_routing(booking) or {}
    feeders = booking.get("cargo_road_feeders")
    rotation = (booking.get("mission") or {}).get("soc_rotation")
    routes = None
    care_by_awb = {c.get("awb"): {"label": c.get("label"), "status": c.get("status"), "log": c.get("log")}
                   for c in pirep.get("cargo_care") or [] if c.get("awb")}

    for shipment in shipments:
        shipment_id = shipment["shipment_id"]
        row = con.execute("""SELECT id,awb,current_station,origin,destination,booking_key,data,status,
            reserved_booking_key,commodity,gross_weight_lbs,pieces,shipper,consignee
            FROM cargo_shipments WHERE id=?""", (shipment_id,)).fetchone()
        if not row or row["status"] != "BOOKED" or (row["reserved_booking_key"] or row["booking_key"]) != key:
            raise ValueError("A shipment on this flight no longer belongs to its booking.")
        previous_station = row["current_station"]
        routing = otto_routing.get(shipment_id)
        data = shipment_data(row["data"])
        feeder = (feeders or {}).get(shipment_id)
        verified_feeder = bool(feeder and feeder["via"] == actual_station == planned_station
                               and feeder["destination"] == row["destination"] and not pirep.get("demo"))
        reviewed_transfer = con.execute("""SELECT id FROM cargo_discretionary_movements
            WHERE shipment_id=? AND state='released' AND (booking_key=? OR continuation=?)""",
            (shipment_id, key, discretionary.continuation(booking))).fetchone()
        partner = None
        if (not reviewed_transfer and not verified_feeder and _ctx["handoff"] and shipment.get("transfer") and (pirep_id or otto_id) and not pirep.get("demo") and actual_station == planned_station
                and actual_station != row["destination"] and not external_custody(row["booking_key"], data)
                and not (rotation and rotation["stop"] == "technical")
                and (not otto_id or (routing and routing.get("classification") == "partner" and not routing.get("technical_stop")))):
            partner = gateway_partner(actual_station, row["destination"])
            if partner and not otto_id:
                if routes is None:
                    routes = list(_ctx["routes"]()) if _ctx["routes"] else []
                if has_route(routes, actual_station, row["destination"]):
                    partner = None
        trucked = False
        # a shipment is late against its own promised delivery time; without one, the flight's on-time result decides
        deadline = customer_deadline(con, shipment_id, row["booking_key"].startswith("ORDER:"), data)
        late = ((now if service_at is None else service_at) > deadline) if deadline else flight_status == "Delivered late"
        if flight_status in ("Delivered", "Delivered late"):
            if routing and routing.get("technical_stop"):
                status = "AT_STATION"   # Reassigned to the next sector in the same Otto settlement transaction.
            elif actual_station == row["destination"]:
                status = "DELIVERED_LATE" if late else "DELIVERED"
            elif partner:
                status = AWAITING_HANDOFF
            elif verified_feeder or (not reviewed_transfer and (not routing or routing["classification"] == "ground")
                  and (data.get("truck_from") == actual_station
                       or (feeders is None and nearby(actual_station, row["destination"]) and not
                           (_ctx["routes"] and has_route(list(_ctx["routes"]()), actual_station, row["destination"]))))):
                if verified_feeder and deadline:
                    late = cargo_road.delivered_at(feeder, now if service_at is None else service_at) > deadline
                status = "DELIVERED_LATE" if late else "DELIVERED"
                trucked = True           # the last leg goes by road from the arrival airport
            else:
                status = "AT_STATION"
        elif flight_status == "Diverted":
            status = "HELD_AT_STATION"
        else:
            status = "EXCEPTION"
        event_key = f"{arrival_key}:{shipment_id}"
        retained = bool(rotation and routing and routing.get("technical_stop") and actual_station == planned_station
                        and flight_status in ("Delivered", "Delivered late") and not pirep.get("demo")
                        and pirep.get("review_status") != "Rejected")
        otto_retained = bool(reviewed_transfer and not rotation and otto_id and routing and routing.get("technical_stop")
                             and booking.get("discretionary_itinerary") and actual_station == planned_station
                             and flight_status in ("Delivered", "Delivered late"))
        retention_owner = "ROT:" + rotation["id"] if retained else key if otto_retained else None
        new_native_arrival = (not retention_owner and status == "AT_STATION" and station_code(actual_station)
                              and actual_station not in (previous_station, row["origin"])
                              and row["booking_key"].startswith("ORDER:") and not pirep.get("demo"))
        details = json.dumps({"flight_status": flight_status, "planned_destination": dispatch.get("destination", {}).get("icao"),
                              "final_destination": row["destination"], "cargo_status": status,
                              **({"otto_routing": routing, "aircraft": booking["aircraft"], "registration": booking["airframe"]}
                                 if routing else {}),
                              **({"soc_rotation": rotation["id"], "retained_aboard": retained} if rotation else {}),
                              **({"retained_aboard": True} if otto_retained else {}),
                              **(uld_load.retained_units(dispatch, shipment["awb"]) if retained else {}),
                              **({"continued_rotation_from": rotation["itinerary_origin"]}
                                 if rotation and shipment_id in (booking.get("rotation_aboard") or {})
                                 and actual_station == planned_station and flight_status in ("Delivered", "Delivered late") else {}),
                              **({"trucked_from": actual_station} if trucked else {}),
                              **({"road_feeder_authorization": feeder} if feeder else {}),
                              **({"road_feeder": dict(feeder, estimated_delivery_at=cargo_road.delivered_at(
                                  feeder, now if service_at is None else service_at))}
                                 if trucked and verified_feeder else {}),
                              **({"onward_partner": partner} if status == AWAITING_HANDOFF else {}),
                              **({"native_intermediate_arrival": True} if new_native_arrival else {}),
                              **({"otto_id": otto_id} if otto_id else {}),
                              **({"discretionary_release": reviewed_transfer["id"]} if reviewed_transfer else {}),
                              **({"recovery_class": booking["cargo_recovery"][shipment_id]}
                                 if shipment_id in (booking.get("cargo_recovery") or {}) and not retained
                                 and not (routing or {}).get("technical_stop") and not pirep.get("demo") else {}),
                              **({"customer_deadline": deadline} if deadline is not None and
                                 shipment_id in (booking.get("cargo_recovery") or {}) else {}),
                              **({"care": care_by_awb[shipment.get("awb")]} if shipment.get("awb") in care_by_awb else {})},
                             separators=(",", ":"))
        inserted = con.execute("""INSERT OR IGNORE INTO cargo_movements
            (shipment_id, event_key, event_type, event_time, from_station, to_station, pilot_id, flight_number,
             pirep_id, status, details)
            VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (shipment_id, event_key, "FLIGHT_ARRIVAL", now, previous_station, actual_station, pilot_id,
             dispatch.get("flight"), pirep_id, status, details)).rowcount
        if inserted:
            if reviewed_transfer:
                if pirep.get("demo") or (flight_status not in ("Delivered", "Delivered late", "Diverted")):
                    discretionary.cancel(con, key, shipment_id, itinerary=discretionary.continuation(booking))
                else:
                    discretionary.arrival(con, booking, key, shipment_id, event_key, actual_station,
                                          retained=retained or otto_retained, now=now,
                                          pending=pirep.get("review_status") == "Pending")
            if status == AWAITING_HANDOFF:
                _ctx["handoff"](con, row, shipment, actual_station, partner, dispatch.get("flight"),
                                           event_key, now, pirep_id, otto_id)
            con.execute("""UPDATE cargo_shipments SET current_station=?, status=?, reserved_booking_key=?,
                reserved_previous_status=NULL, claimed_by=NULL, claimed_until=NULL, updated_at=? WHERE id=?""",
                (row["destination"] if trucked else (actual_station or previous_station),
                 "BOOKED" if retention_owner else status, retention_owner, now, shipment_id))


def _save_recovery(con, booking, key, pirep_id, pilot_id, shipment, units, source_awbs, source_ref):
    destination = (shipment.get("destination") or {}).get("icao") or booking["mission"]["destination"]["icao"]
    origin = booking["mission"]["origin"]["icao"]
    new_awb, sid, now = _next_awb(con, set()), uuid.uuid4().hex, time.time()
    replacements = {shipment["awb"]: new_awb}
    # Unloaded paperwork can point to a provisional AWB which was never issued to a flight.
    payload = _rewrite_awbs(deepcopy(shipment), replacements)
    details = _rewrite_awbs(deepcopy(units), replacements)
    payload.pop("shipment_id", None)
    payload.update(shipment_id=sid, cargo_source_awb=source_ref, unit_details=details,
                   recovery=True, recovery_for=booking["flight_number"], recovery_pirep_id=pirep_id,
                   recovery_source_awbs=source_awbs, recovery_prepaid_lbs=int(shipment["weight_lbs"]),
                   recovery_source_ref=source_ref, destination={**(shipment.get("destination") or {}), "icao": destination})
    commercial = ((booking.get("cargo_commercial") or {}).get("splits") or {}).get(shipment.get("cargo_source_awb"))
    if commercial:
        payload.pop("recovery_prepaid_lbs")
        payload["commercial_root_id"] = commercial["root_id"]
    doc = payload.setdefault("awb_doc", {})
    doc["track"] = [e for e in doc.get("track") or [] if e.get("code") in ("BKD", "RCS")]
    doc["freight"], doc["others"], doc["total"] = 0, [], 0
    doc["terms"] = "ORIGINAL SHIPMENT TERMS" if commercial else "PREPAID ON ORIGINAL CHARTER"
    if problem := cargo_manifest.problem({"id": sid, "awb": new_awb, "data": payload}):
        raise ValueError(problem)
    con.execute("""INSERT INTO cargo_shipments (id, awb, booking_key, source_awb, origin, destination,
        current_station, status, shipper, consignee, commodity, pieces, gross_weight_lbs,
        chargeable_weight_kg, priority, handling, security_status, data, created_at, updated_at)
        VALUES (?,?,?,?,?,?,?,'AT_STATION',?,?,?,?,?,?,?,?,?,?,?,?)""",
        (sid, new_awb, key, source_ref, origin, destination, origin, (payload.get("shipper") or {}).get("name") or "",
         (payload.get("consignee") or {}).get("name") or "", payload.get("contents") or "",
         int(payload["pieces"]), float(payload["weight_lbs"]), doc.get("chg_kg"), payload.get("service"),
         json.dumps(payload.get("handling") or []), (doc.get("screen") or {}).get("status"),
         json.dumps(payload, separators=(",", ":"), ensure_ascii=False), now, now))
    con.execute("""INSERT INTO cargo_movements (shipment_id, event_key, event_type, event_time, from_station,
        to_station, pilot_id, flight_number, pirep_id, status, details)
        VALUES (?,?,'SPLIT_LOAD_WAITING',?,NULL,?,?,?,?,'AT_STATION',?)""",
        (sid, f"recovery:{key}:{source_ref}", now, origin, pilot_id, booking["flight_number"], pirep_id,
         json.dumps({"source_awbs": source_awbs, "prepaid": not bool(commercial), "source_ref": source_ref,
                     "pieces": payload["pieces"], "weight_lbs": payload["weight_lbs"]})))
    if commercial:
        import cargo_revenue

        cargo_revenue.remember(con, {**commercial, "shipment_id": sid})
    return new_awb


def create_volume_recovery(con, booking, pirep, pirep_id, pilot_id, fleet, pilot):
    """Recover actual offloaded units first, then any unmanifested portion of a legacy preflight cap."""
    mission = booking.get("mission") or {}
    cap = mission.get("volume_cap") or mission.get("weight_cap") or {}
    dispatched = booking.get("dispatch") or {}
    left = sum(int(x.get("weight_lbs") or 0) for x in dispatched.get("offloaded") or [])
    if ((not cap and not left) or pirep.get("status") not in ("Delivered", "Delivered late")
            or pirep.get("review_status") == "Rejected" or pirep.get("demo")):
        return []
    source_key = booking_cargo_key(booking, pilot_id)
    booking_key = f"RECOVERY:{source_key}"
    # Use the existing booking-level result across retries, including bookings filed on an older release.
    existing = [r["awb"] for r in con.execute("SELECT awb FROM cargo_shipments WHERE booking_key=? ORDER BY rowid",
                                               (booking_key,))]
    if existing:
        return existing
    carried = [s for s in dispatched.get("shipments") or [] if not s.get("transfer")]
    cap_balance = int(cap.get("from_lbs") or 0) - sum(int(s.get("weight_lbs") or 0) for s in carried)
    remainder = max(left, cap_balance)
    if remainder <= 0:
        return []
    exact = dispatched.get("offloaded_cargo") or []
    offloaded = dispatched.get("offloaded") or []
    if exact and (sum(s["weight_lbs"] for s in exact) != left
                  or sum(s["pieces"] for s in exact) != sum(p["pieces"] for p in offloaded)):
        raise ValueError("The offloaded cargo quantities do not match the dispatch.")
    source_awbs = {s["awb"] for s in carried}
    made = []
    for shipment in exact:
        parent = shipment["awb"]
        if (sum(p["weight_lbs"] for p in shipment["unit_details"]) != shipment["weight_lbs"]
                or sum(p["pieces"] for p in shipment["unit_details"]) != shipment["pieces"]):
            raise ValueError("An offloaded AWB does not match its unit quantities.")
        made.append(_save_recovery(con, booking, booking_key, pirep_id, pilot_id, shipment,
                                   shipment["unit_details"], [parent] if parent in source_awbs else [],
                                   "OFFLOAD:" + shipment["cargo_source_awb"]))
        remainder -= shipment["weight_lbs"]
    import dispatch as dispatch_module
    import shipments as shipments_module
    batch = 0
    while remainder > 0:
        batch_weight = min(remainder, int(mission.get("payload_lbs") or 0),
                           int(fleet[booking["aircraft"]]["max_payload_lbs"]))
        if batch_weight <= 0:
            raise ValueError("Recovery cargo has no available aircraft payload capacity.")
        fake = {"mission": dict(mission, payload_lbs=batch_weight, volume_cap=None),
                "aircraft": booking["aircraft"], "ofp": None, "flight_number": booking["flight_number"],
                "requested_at": booking["requested_at"],
                "manifest_seed": f"RECOVERY|{booking.get('manifest_seed') or booking_key}|{batch}"}
        manifest = dispatch_module.generate(fake, fleet, pilot)
        shipments_module.enrich(manifest)
        for shipment in manifest.get("shipments") or []:
            source_awb = shipment["awb"]
            units = [{**p, "dg_entry": next((g for g in manifest.get("dg") or []
                      if g.get("pos") == p.get("pos") and g.get("awb") == source_awb), None)}
                     for p in manifest.get("positions") or [] if p.get("awb") == source_awb]
            # A notional cap has no original physical units or deadline to inherit.
            # Preserve the legacy cap recovery destination and financial terms.
            shipment["destination"] = mission["destination"]
            made.append(_save_recovery(con, booking, booking_key, pirep_id, pilot_id, shipment,
                                       units, sorted(source_awbs), source_awb))
        remainder -= batch_weight
        batch += 1
    for row in con.execute("SELECT id, data FROM cargo_shipments WHERE booking_key=?", (source_key,)).fetchall():
        data = shipment_data(row["data"])
        if data.get("recovery_awbs") != made:
            data["recovery_awbs"] = made
            con.execute("UPDATE cargo_shipments SET data=? WHERE id=?",
                        (json.dumps(data, separators=(",", ":"), ensure_ascii=False), row["id"]))
    return made


IDLE_RELEASE_S = 72 * 3600


def idle_release_due(booking, now, idle_s=IDLE_RELEASE_S):
    requested = booking.get("requested_at")
    return requested is not None and now - float(requested) >= idle_s


def release_idle(con, bookings, flying=(), now=None, idle_s=IDLE_RELEASE_S, *, protect=None):
    """Return idle transfers while the existing bid and its own load remain available to its pilot."""
    now = time.time() if now is None else now
    out = {}
    for pilot_id, booking in bookings:
        if pilot_id in flying or booking.get("rotation_aboard") or not idle_release_due(booking, now, idle_s):
            continue
        key = booking_cargo_key(booking, pilot_id)
        if protect is not None and con.execute("""SELECT 1 FROM cargo_shipments
                WHERE reserved_booking_key=? AND status='BOOKED' LIMIT 1""", (key,)).fetchone():
            if protect(pilot_id, booking):
                continue
        released = release_booking(con, booking, pilot_id, reason="idle", now=now)
        if released:
            out[pilot_id] = released
    return out


_RELEASE_EVENTS = {
    "cancelled": ("TRANSFER_CANCELLED", "Booking cancelled"),
    "expired": ("TRANSFER_CANCELLED", "Dated booking expired"),
    "idle": ("TRANSFER_RELEASED", "The booked flight wasn't flown within three days"),
    "amended": ("TRANSFER_RELEASED", "Cargo removed in a dispatch amendment"),
}


def bridge_inbound_exists(con):
    return con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='bridge_inbound'").fetchone() is not None


def station_bridge_custody(con, station):
    """Confirmed local custody for available station stock, including duplicate-receipt checks."""
    if not bridge_inbound_exists(con):
        return set()
    return {row[0] for row in con.execute("""
        SELECT b.shipment_id FROM cargo_shipments s JOIN bridge_inbound b ON b.shipment_id=s.id
        WHERE s.current_station=? AND s.status IN ('AT_STATION','HELD_AT_STATION')
          AND s.reserved_booking_key IS NULL
        GROUP BY b.shipment_id HAVING COUNT(*)=1 AND MIN(b.status)='taken'
        """, (str(station or "").upper(),))}


def local_bridge_custody(con, shipment_id):
    """Check the local custody acknowledgement without contacting a partner."""
    if not bridge_inbound_exists(con):
        return False
    rows = con.execute("SELECT status FROM bridge_inbound WHERE shipment_id=? LIMIT 2",
                       (shipment_id,)).fetchall()
    return len(rows) == 1 and rows[0]["status"] == "taken"


def release_booking(con, booking, pilot_id, *, reason="cancelled", actor=None, only_ids=None, now=None, owner_key=None):
    """Release only exact booking-owned cargo, inside the caller's booking write transaction."""
    key = owner_key or booking_cargo_key(booking, pilot_id)
    if key is None:
        return []
    now = now if now is not None else time.time()
    transfer_event, message = _RELEASE_EVENTS[reason]
    dispatch = booking.get("dispatch") or {}
    origin = (dispatch.get("origin") or (booking.get("mission") or {}).get("origin") or {}).get("icao")
    own = reason != "idle"
    rows = con.execute("""SELECT id, awb, booking_key, origin, current_station, data, reserved_booking_key,
                  reserved_previous_status, gross_weight_lbs, pieces
           FROM cargo_shipments WHERE status='BOOKED' AND reserved_booking_key=?
           UNION ALL
           SELECT id, awb, booking_key, origin, current_station, data, reserved_booking_key,
                  reserved_previous_status, gross_weight_lbs, pieces
           FROM cargo_shipments INDEXED BY idx_cargo_booked_origin
           WHERE ? AND status='BOOKED' AND booking_key=? AND reserved_booking_key IS NULL""",
                       (key, own, key)).fetchall()
    released = []
    manifest_ids, manifest_awbs = current_manifest_refs(con, other_than=pilot_id) if rows else (set(), set())
    for row in rows:
        sid, station = row["id"], row["current_station"]
        if only_ids is not None and sid not in only_ids:
            continue
        explicit = row["reserved_booking_key"] is not None
        external = row["booking_key"].startswith("INTERLINE:") or bool(shipment_data(row["data"]).get("interline"))
        prior = row["reserved_previous_status"]
        if (sid in manifest_ids or row["awb"] in manifest_awbs or not station_code(station) or (origin and origin != station)
                or (not explicit and (station != row["origin"] or external))
                or (explicit and prior is not None and prior not in WAITING_STATES)
                or (external and not local_bridge_custody(con, sid))):
            LOG.warning("Cargo reservation for shipment %s requires reconciliation", sid)
            continue
        if not explicit and con.execute("""SELECT 1 FROM cargo_movements WHERE shipment_id=?
                                           AND event_type='FLIGHT_ARRIVAL' LIMIT 1""", (sid,)).fetchone():
            LOG.warning("Booking-origin cargo %s has arrival history and requires reconciliation", sid)
            continue
        status = (prior or "AT_STATION") if explicit else "WITHDRAWN"
        event = transfer_event if explicit else "BOOKING_CANCELLED"
        moved = con.execute("""UPDATE cargo_shipments SET status=?, reserved_booking_key=NULL,
                reserved_previous_status=NULL, updated_at=? WHERE id=? AND status='BOOKED'
                AND reserved_booking_key IS ? AND booking_key=?""",
                            (status, now, sid, row["reserved_booking_key"], row["booking_key"])).rowcount
        if not moved:
            continue
        # The latest reservation movement differentiates re-added freight from a repeated release.
        revision = con.execute("""SELECT MAX(id) FROM cargo_movements WHERE shipment_id=?
                                  AND event_type IN ('TRANSFER_BOOKED','TRANSFER_RELEASED','TRANSFER_CANCELLED','BOOKING_REINSTATED')""",
                               (sid,)).fetchone()[0]
        details = {"reason": message, "action": reason, "booking_key": key, "actor": actor or pilot_id,
                   "previous_status": "BOOKED", "remaining_lbs": row["gross_weight_lbs"], "pieces": row["pieces"]}
        con.execute("""INSERT INTO cargo_movements (shipment_id, event_key, event_type, event_time, from_station,
            to_station, pilot_id, flight_number, status, details) VALUES (?,?,?,?,?,?,?,?,?,?)""",
                    (sid, f"{event}:{key}:{sid}:{revision or 0}", event, now, station, station, pilot_id,
                     dispatch.get("flight"), status, json.dumps(details)))
        if explicit:
            discretionary.cancel(con, key, sid, itinerary=discretionary.continuation(booking))
            released.append(sid)
    return released


def set_flight_outcome(con, pirep_id, accepted, keep_cargo=False):
    """What a staff decision on a flight means for the cargo it carried.

    Accepted: the arrival stands (restored if the flight had been rejected).
    Rejected, keep_cargo=False: the flight didn't really happen (a restricted zone, a bogus report), so each shipment goes
      back to waiting where it was loaded.
    Rejected, keep_cargo=True: the flight happened but doesn't count for the pilot (a deliberate or very hard landing).
      As at a real airline, the freight is offloaded and inspected where the aircraft landed and carries on from there.
    Only shipments whose latest arrival is this flight change (cargo that has since flown on is left alone), and every
    change is a logged movement, applied once."""
    moved = 0
    handoff_state = "h.state" if _ctx["handoff"] else "NULL"
    handoff_join = "LEFT JOIN bridge_handoffs h ON h.shipment_id=s.id" if _ctx["handoff"] else ""
    arrivals = con.execute(f"""SELECT m.id AS movement_id,m.shipment_id, m.from_station, m.to_station, m.status, m.flight_number, m.pilot_id,m.details,
        s.destination, s.status AS current_status, s.booking_key, s.reserved_booking_key,
        {handoff_state} AS handoff_state
        FROM cargo_movements m JOIN cargo_shipments s ON s.id=m.shipment_id
        {handoff_join}
        WHERE m.pirep_id=? AND m.event_type='FLIGHT_ARRIVAL'""", (pirep_id,)).fetchall()
    now = time.time()
    want = "FLIGHT_REINSTATED" if accepted else ("FLIGHT_NOT_CREDITED" if keep_cargo else "FLIGHT_REJECTED")
    outcomes = ("FLIGHT_REJECTED", "FLIGHT_REINSTATED", "FLIGHT_NOT_CREDITED")
    # A staff rejection that says the flight never happened also withdraws its
    # unflown split-load orders. Reinstating the PIREP puts them back on the shelf.
    if accepted or not keep_cargo:
        recovery_rows = con.execute("""SELECT id, current_station, status FROM cargo_shipments
            WHERE booking_key LIKE 'RECOVERY:%' AND reserved_booking_key IS NULL
            AND CASE WHEN json_valid(data) THEN json_extract(data,'$.recovery_pirep_id') END=?""",
            (pirep_id,)).fetchall()
        for recovery in recovery_rows:
            current, wanted = recovery["status"], "AT_STATION" if accepted else "WITHDRAWN"
            if current != ("WITHDRAWN" if accepted else "AT_STATION"):
                continue  # already in the target state, or reserved/flown on a later flight
            event = "SPLIT_LOAD_RESTORED" if accepted else "SPLIT_LOAD_REVOKED"
            event_number = con.execute("SELECT COUNT(*) FROM cargo_movements WHERE shipment_id=? AND event_type=?",
                                       (recovery["id"], event)).fetchone()[0]
            con.execute("UPDATE cargo_shipments SET status=?, updated_at=? WHERE id=?",
                        (wanted, now, recovery["id"]))
            con.execute("""INSERT INTO cargo_movements (shipment_id, event_key, event_type, event_time,
                from_station, to_station, pirep_id, status, details) VALUES (?,?,?,?,?,?,?,?,?)""",
                (recovery["id"], f"{event}:{pirep_id}:{recovery['id']}:{event_number}", event, now,
                 recovery["current_station"], recovery["current_station"], pirep_id, wanted, "{}"))
    for a in arrivals:
        discretionary.outcome(con, a["movement_id"], accepted, keep_cargo)
        if (a["reserved_booking_key"] is not None or a["current_status"] in ("BOOKED", "WITHDRAWN")
                or a["handoff_state"] in ("sending", "published")
                or (a["booking_key"].startswith("INTERLINE:") and not local_bridge_custody(con, a["shipment_id"]))):
            continue
        latest = con.execute("""SELECT pirep_id FROM cargo_movements WHERE shipment_id=? AND event_type='FLIGHT_ARRIVAL'
            ORDER BY event_time DESC, id DESC LIMIT 1""", (a["shipment_id"],)).fetchone()
        if not latest or latest["pirep_id"] != pirep_id:
            continue
        q = ",".join("?" * len(outcomes))
        last = con.execute(f"""SELECT event_type FROM cargo_movements WHERE shipment_id=? AND pirep_id=?
            AND event_type IN ({q}) ORDER BY id DESC LIMIT 1""", (a["shipment_id"], pirep_id, *outcomes)).fetchone()
        current = last["event_type"] if last else "FLIGHT_REINSTATED"       # a fresh arrival counts as standing
        if current == want:
            continue                       # already in the right state
        n = con.execute(f"SELECT COUNT(*) FROM cargo_movements WHERE shipment_id=? AND pirep_id=? AND event_type IN ({q})",
                        (a["shipment_id"], pirep_id, *outcomes)).fetchone()[0]
        if want == "FLIGHT_REINSTATED":
            station, status, frm = a["to_station"], a["status"], a["from_station"]
            if status in ("DELIVERED", "DELIVERED_LATE") and shipment_data(a["details"]).get("trucked_from"):
                station = a["destination"]
            reason = "PIREP accepted by staff"
        elif want == "FLIGHT_REJECTED":
            station, status, frm = a["from_station"], "AT_STATION", a["to_station"]
            reason = "PIREP rejected: the flight doesn't count, so the cargo wasn't carried"
        else:
            station, frm = a["to_station"], a["to_station"]
            status = a["status"]
            if status in ("DELIVERED", "DELIVERED_LATE") and shipment_data(a["details"]).get("trucked_from"):
                station = a["destination"]
            if status in ("EXCEPTION", "HELD_AT_STATION", "BOOKED", "AWAITING_PARTNER"):
                status = "DELIVERED" if station == a["destination"] else "AT_STATION"
            reason = "Flight not credited to the pilot; the cargo was offloaded and inspected where the aircraft landed"
        con.execute("""INSERT OR IGNORE INTO cargo_movements
            (shipment_id, event_key, event_type, event_time, from_station, to_station, pilot_id, flight_number, pirep_id, status, details)
            VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (a["shipment_id"], f"pirep-outcome:{pirep_id}:{a['shipment_id']}:{n}", want, now, frm, station, a["pilot_id"],
             a["flight_number"], pirep_id, status, json.dumps({"reason": reason}, separators=(",", ":"))))
        con.execute("UPDATE cargo_shipments SET current_station=?, status=?, updated_at=? WHERE id=?",
                    (station, status, now, a["shipment_id"]))
        moved += 1
    return moved


# ---------------------------------------------------------------- handover notes: pilot to pilot, on the waybill
NOTE_MAX = 280


def _notes_table(con):
    con.execute("""CREATE TABLE IF NOT EXISTS cargo_notes (id INTEGER PRIMARY KEY AUTOINCREMENT, shipment_id TEXT NOT NULL,
        pilot_id TEXT NOT NULL, station TEXT, text TEXT NOT NULL, created_at REAL NOT NULL)""")
    con.execute("CREATE INDEX IF NOT EXISTS idx_cargo_notes_shipment ON cargo_notes(shipment_id, created_at)")


def notes(con, shipment_ids):
    """{shipment_id: [note, ...]} oldest first, with the pilot's name."""
    _notes_table(con)
    ids = list(shipment_ids)
    if not ids:
        return {}
    marks = ",".join("?" for _ in ids)
    out = {}
    for r in con.execute(f"""SELECT n.id, n.shipment_id, n.pilot_id, p.name AS pilot_name, n.station, n.text, n.created_at
            FROM cargo_notes n LEFT JOIN pilots p ON p.id=n.pilot_id WHERE n.shipment_id IN ({marks})
            ORDER BY n.created_at, n.id""", ids):
        out.setdefault(r["shipment_id"], []).append(dict(r))
    return out


def can_note(con, shipment_id, pilot_id):
    """A pilot can leave a note on freight they were the last to fly, while it waits at a station for its next leg."""
    row = con.execute("SELECT status, current_station FROM cargo_shipments WHERE id=?", (shipment_id,)).fetchone()
    if not row or row["status"] not in ("AT_STATION", "HELD_AT_STATION"):
        return False
    last = con.execute("""SELECT pilot_id FROM cargo_movements WHERE shipment_id=? AND event_type='FLIGHT_ARRIVAL'
        ORDER BY event_time DESC, id DESC LIMIT 1""", (shipment_id,)).fetchone()
    return bool(last and last["pilot_id"] == pilot_id)


def add_note(con, shipment_id, pilot_id, text, now=None):
    _notes_table(con)
    text = " ".join(str(text or "").split())[:NOTE_MAX]
    if len(text) < 3:
        raise ValueError("Write a short note for the next pilot (at least a few words).")
    if not can_note(con, shipment_id, pilot_id):
        raise PermissionError("You can leave a note on freight you flew in, while it waits for its next flight.")
    if con.execute("SELECT COUNT(*) FROM cargo_notes WHERE shipment_id=? AND pilot_id=?", (shipment_id, pilot_id)).fetchone()[0] >= 3:
        raise ValueError("That's the most notes one pilot can leave on a shipment (3).")
    station = con.execute("SELECT current_station FROM cargo_shipments WHERE id=?", (shipment_id,)).fetchone()[0]
    con.execute("INSERT INTO cargo_notes (shipment_id, pilot_id, station, text, created_at) VALUES (?,?,?,?,?)",
                (shipment_id, pilot_id, station, text, now or time.time()))


# ---------------------------------------------------------------- claims: hold waiting freight for your next flight
CLAIM_S = 24 * 3600
CLAIM_MAX = 3


def claim(con, shipment_id, pilot_id, now=None):
    """Hold waiting freight for this pilot's next flight for 24 hours (website or Discord /claim)."""
    now = now or time.time()
    row = con.execute("""SELECT id, awb, status, current_station, reserved_booking_key, claimed_by, claimed_until FROM cargo_shipments
        WHERE id=?""", (shipment_id,)).fetchone()
    if not row or row["status"] not in ("AT_STATION", "HELD_AT_STATION") or row["reserved_booking_key"]:
        raise ValueError("That freight isn't waiting at a station right now.")
    if row["claimed_by"] and row["claimed_by"] != pilot_id and (row["claimed_until"] or 0) >= now:
        raise ValueError("Another pilot is already holding that freight.")
    mine = con.execute("SELECT COUNT(*) FROM cargo_shipments WHERE claimed_by=? AND claimed_until>=? AND id!=?",
                       (pilot_id, now, shipment_id)).fetchone()[0]
    if mine >= CLAIM_MAX:
        raise ValueError(f"You're already holding {CLAIM_MAX} shipments. Fly or release one first.")
    until = now + CLAIM_S
    changed = con.execute("""UPDATE cargo_shipments SET claimed_by=?, claimed_until=? WHERE id=?
        AND status IN ('AT_STATION','HELD_AT_STATION') AND reserved_booking_key IS NULL
        AND (claimed_by IS NULL OR claimed_by=? OR COALESCE(claimed_until,0)<?)
        AND (SELECT COUNT(*) FROM cargo_shipments WHERE claimed_by=? AND claimed_until>=? AND id!=?)<?""",
                          (pilot_id, until, shipment_id, pilot_id, now, pilot_id, now, shipment_id, CLAIM_MAX)).rowcount
    if not changed:
        raise ValueError("That freight or your current holds changed. Refresh and try again.")
    con.execute("""INSERT OR IGNORE INTO cargo_movements (shipment_id, event_key, event_type, event_time, from_station, to_station, pilot_id,
        status, details) VALUES (?,?,?,?,?,?,?,?,?)""", (shipment_id, f"claim:{shipment_id}:{pilot_id}:{int(now // 60)}", "CLAIMED", now,
        row["current_station"], row["current_station"], pilot_id, row["status"], json.dumps({"until": until})))
    return {"awb": row["awb"], "station": row["current_station"], "until": until}


def release_claim(con, shipment_id, pilot_id):
    con.execute("UPDATE cargo_shipments SET claimed_by=NULL, claimed_until=NULL WHERE id=? AND claimed_by=?", (shipment_id, pilot_id))
