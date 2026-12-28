"""Inventory custody and lift evidence for the offline DC-03 comparison."""

from collections import Counter, defaultdict
from contextlib import contextmanager, closing
from datetime import datetime
from dataclasses import dataclass, replace
import hashlib
import json
import sqlite3

import cargo_demand
import cargo_markets
import cargo_network
import cargo_orders
import dispatch
from tracker import AIRBORNE
import volume
import warehouses
import schedule_basic
import schedules
from sim_sources import gc_distance_nm
from tools import cargo_health as health, cargo_integrity as integrity


WINDOWS = (7, 30, 90)
ON_HAND = {"unreserved", "reserved_on_hand"}
CHECKPOINT_MAX_AGE = 120
SCHEMA = {
    "bookings": ("bookings", "pilot_id requested_at data"),
    "checkpoints": ("acars_checkpoints", "pilot_id booking_at data"),
    "pirep_booking_keys": ("pireps", "pilot_id booking_key"),
    "human": ("pireps", "id dep arr aircraft category status demo review_status filed_at payload_lbs detail"),
    "otto": ("otto_flights", "id dep arr aircraft completed_at departed_at arrived_at out_at in_at status payload_lbs detail network source_id"),
    "bridge_inbound": ("bridge_inbound", "shipment_id status"),
    "soc": ("soc_sector", "id origin destination dep arr types state"),
    "soc_cancellation": ("soc_cancellation", "id"),
    "soc_mode": ("soc_operating_mode", "id mode changed_at actor"),
    "soc_revision": ("soc_revision", "service rev terms"),
}


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


@contextmanager
def read_backup(path):
    path = path.resolve(strict=True)
    for suffix in ("-wal", "-journal", "-shm"):
        if path.with_name(path.name + suffix).exists():
            raise ValueError("Use a standalone SQLite backup without sidecars.")
    # immutable avoids creating SHM/WAL files even when the backup header uses WAL mode.
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as con:
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA query_only=ON")
        con.execute("PRAGMA trusted_schema=OFF")
        con.execute("BEGIN")
        yield con


@dataclass
class Inputs:
    settings: dict | None
    routes: list | None
    fleet: dict | None
    airports: dict | None
    demand: dict | None
    policy: cargo_demand.Policy | None
    provenance: dict

    @classmethod
    def load(cls, settings, refs):
        hashes = {}

        def read(name, path):
            if path is None or not path.is_file():
                return None
            raw = path.read_bytes()
            hashes[name] = hashlib.sha256(raw).hexdigest()
            return json.loads(raw, object_pairs_hook=cargo_demand._unique_pairs)

        rules = read("settings", settings)
        if rules is not None and not isinstance(rules, dict):
            raise ValueError("Expected a settings object.")
        paths = {name: refs / (name + ".json") if refs else None
                 for name in ("routes", "fleet", "airports", "cargo_markets", "cargo_demand")}
        data = {name: read(name, path) for name, path in paths.items()}
        airports = data["airports"]
        if airports is not None:
            airports = {r[0]: dict(zip(airports["fields"], r)) for r in airports["rows"]}
        policy = cargo_demand.parse_policy(data["cargo_demand"]) if data["cargo_demand"] is not None else None
        return cls(rules, data["routes"], data["fleet"], airports, data["cargo_markets"], policy,
                   {"sha256": hashes, "missing": sorted({"settings", *paths} - hashes.keys()),
                    "demand_reference_version": data["cargo_markets"]["version"] if data["cargo_markets"] else None,
                    "directional_policy_version": policy.version if policy else None,
                    "directional_policy_revision": policy.revision if policy else None})


def connectivity(con, inputs, cutoff):
    if not health.optional_schema(con, "soc_operating_mode", {"id", "mode", "changed_at", "actor"}):
        return inputs, None, "supplied_route_catalogue_only"
    row = con.execute("SELECT mode FROM soc_operating_mode WHERE id=1").fetchone()
    mode = row["mode"] if row else None
    if mode != "soc":
        return inputs, mode, "supplied_route_catalogue"
    if any(x is None for x in (inputs.routes, inputs.fleet, inputs.airports)):
        return replace(inputs, routes=None), mode, "missing_reference_for_soc_connectivity"
    projected = schedule_basic.connectivity(con, schedules.today(cutoff).isoformat(),
                                            {r["id"]: r for r in inputs.routes}, inputs.fleet,
                                            inputs.airports, gc_distance_nm)
    return replace(inputs, routes=projected), mode, "soc_connectivity_at_capture_frozen_for_replay"


def qty(value):
    value = health.number(value)
    return value if value is not None and value > 0 else None


def cube(data):
    return qty(health.obj_value(data.get("awb_doc")).get("vol_m3"))


def totals():
    return dict(awbs=0, pieces=0, unknown_pieces_awbs=0, lb=0, unknown_weight_awbs=0,
                known_m3=0, unknown_volume_awbs=0, unknown_volume_lb=0)


def add_cargo(out, lb, m3, pieces=None):
    out["awbs"] += 1
    out["pieces"] += pieces or 0
    out["unknown_pieces_awbs"] += pieces is None
    out["lb"] += lb or 0
    out["unknown_weight_awbs"] += lb is None
    out["known_m3"] += m3 or 0
    out["unknown_volume_awbs"] += m3 is None
    out["unknown_volume_lb"] += (lb or 0) if m3 is None else 0


def sector(origin, dest):
    return f"{health.code(origin)}>{health.code(dest)}"


def mission_sector(mission):
    return sector((mission.get("origin") or {}).get("icao"), (mission.get("destination") or {}).get("icao"))


def manifest(booking):
    dispatch = booking.get("dispatch") or {}
    rows = dispatch.get("shipments")
    if not isinstance(rows, list):
        return None
    released = set(booking.get("cargo_released_ids") or [])
    return [r for r in rows if isinstance(r, dict) and r.get("shipment_id") not in released]


def protected(mission, inputs):
    dated = mission.get("soc") or {}
    return (not cargo_demand.market_freight(mission)
            or bool(inputs.policy and {mission.get("id"), dated.get("legacy_route")} & inputs.policy.protected_routes)
            or bool(mission.get("acmi") or mission.get("acmi_contract") or dated.get("contract_id")))


def commitments(con, cutoff, schema, inputs):
    tables = {table for key, table in (("bookings", "bookings"), ("checkpoints", "acars_checkpoints"),
                                      ("pirep_booking_keys", "pireps")) if schema[key]}
    current, owners, tracking, filed = integrity.booking_index(con, tables)
    checkpoints = {}
    if schema["checkpoints"]:
        checkpoints = {f'{r["pilot_id"]}:{r["booking_at"]}': health.obj(r["data"]) for r in con.execute(
            "SELECT pilot_id,booking_at,data FROM acars_checkpoints WHERE data IS NOT NULL")}
    active, index = [], {}

    def register(key, booking, direction, phase, kind, source, departure, arrival, payload):
        mission = booking.get("mission") or {}
        rows = manifest(booking)
        total = totals()
        for row in rows or []:
            add_cargo(total, qty(row.get("weight_lbs")), cube(row), qty(row.get("pieces")))
        item = {"sector": direction, "kind": kind, "phase": phase, "source_id": source,
                "aircraft": booking.get("aircraft"), "protected": protected(mission, inputs),
                "aircraft_commitment_unavailable_for_replay": True, "booked_payload_lb": payload,
                "manifest": total if rows is not None else None, "departure_utc": health.utc(departure),
                "arrival_utc": health.utc(arrival)}
        active.append(item)
        index[key] = item

    if schema["bookings"]:
        for row in con.execute("SELECT pilot_id,requested_at,data FROM bookings ORDER BY pilot_id"):
            booking = health.obj(row["data"])
            booking.setdefault("requested_at", row["requested_at"])
            key = cargo_network.booking_cargo_key(booking, row["pilot_id"])
            if key not in current or key in filed:
                continue
            mission = booking.get("mission") or {}
            dated = mission.get("soc") or {}
            cp = checkpoints.get(key, {})
            saved = health.stamp(cp.get("saved_at"))
            phase = "tracking_custody_unknown" if key in tracking else "reserved"
            if saved and booking["requested_at"] <= saved <= cutoff and cutoff - saved <= CHECKPOINT_MAX_AGE:
                if cp.get("phase") in AIRBORNE:
                    phase = "observed_airborne"
                elif cp.get("phase") in {"PREFLIGHT", "PUSHBACK", "TAXI_OUT"}:
                    phase = "reserved"
            register(key, booking, mission_sector(mission), phase, "human", dated.get("id"),
                     dated.get("dep"), dated.get("arr"),
                     health.number((booking.get("dispatch") or {}).get("totals", {}).get("weight_lbs",
                                                                                         mission.get("payload_lbs"))))
    if schema["otto"]:
        loading = "loading_mode" if health.optional_schema(con, "otto_flights", {"loading_mode"}) else "NULL"
        for r in con.execute(f"""SELECT *, {loading} AS mode FROM otto_flights
                                WHERE status IN ('Committed','Enroute','Settling') ORDER BY id"""):
            booking = health.obj(r["detail"]).get("booking") or {}
            key = "OTTO:" + r["id"]
            phase = "tracking_custody_unknown"
            if r["status"] == "Committed":
                phase = "reserved"
            elif r["status"] == "Enroute" and health.stamp(r["departed_at"]) and r["departed_at"] <= cutoff:
                phase = "observed_airborne"
            observed = health.stamp(r["arrived_at"])
            if r["status"] == "Settling" and observed and observed <= cutoff:
                phase = "observed_arrived"
            register(key, booking, sector(r["dep"], r["arr"]), phase, "otto",
                     r["source_id"], r["out_at"], observed or r["in_at"], r["payload_lbs"])
            if r["mode"] == "positioning":
                index[key]["protected"] = True
            for row in manifest(booking) or []:
                if sid := row.get("shipment_id"):
                    owners[sid].add(key)
    return active, index, owners


def inventory(con, cutoff, schema, ownership):
    """Keep per-consignment evidence in memory for replay. Export aggregates only."""
    index, owners = ownership
    bridge = defaultdict(list)
    if schema["bridge_inbound"]:
        for row in con.execute("SELECT shipment_id,status FROM bridge_inbound"):
            bridge[row["shipment_id"]].append(row["status"])
    observations = []
    for row in con.execute("""SELECT s.*,
        (SELECT MAX(m.event_time) FROM cargo_movements m WHERE m.shipment_id=s.id
          AND m.to_station=s.current_station AND m.from_station IS NOT m.to_station AND m.event_time<=?
          AND m.event_type IN ('FLIGHT_ARRIVAL','FLIGHT_REJECTED','FLIGHT_REINSTATED','FLIGHT_NOT_CREDITED',
            'ORDER_RECEIVED','INTERLINE_RECEIVED','SPLIT_LOAD_WAITING','BOOKED')) AS station_since
        FROM cargo_shipments s ORDER BY s.awb""", (cutoff,)):
        sid, status = row["id"], row["status"]
        data = health.obj(row["data"])
        origin, current, final = (health.code(row[k]) for k in ("origin", "current_station", "destination"))
        key = row["reserved_booking_key"] or row["booking_key"]
        operation = index.get(key)
        refs = owners.get(sid, set())
        phase, reason = "unresolved", "custody_evidence_incomplete"
        mirror = bridge[sid]
        if status in health.DELIVERED:
            phase, reason = "delivered", "ledger_delivery"
        elif status in health.TERMINAL or mirror in (["released"], ["delivered"]):
            phase, reason = "external_or_closed", "terminal_or_partner_disposition"
        elif any((health.stamp(row[k]) or 0) > cutoff for k in ("created_at", "updated_at")):
            reason = "row_timestamp_after_capture"
        elif current == "unknown" or (mirror and mirror != ["taken"]):
            reason = "station_or_partner_custody_unknown"
        elif status in health.WAITING and not refs and not row["reserved_booking_key"]:
            phase, reason = "unreserved", "waiting_at_station"
        elif status == "BOOKED" and refs == {key} and operation and operation["sector"].split(">")[0] == current:
            phase, reason = {
                "reserved": ("reserved_on_hand", "matched_current_manifest"),
                "observed_airborne": ("observed_airborne", "checkpoint_or_otto_enroute"),
                "observed_arrived": ("reserved_on_hand", "otto_arrived_awaiting_settlement"),
                "tracking_custody_unknown": ("unresolved", "tracking_without_current_custody_evidence"),
            }[operation["phase"]]
        if reason == "otto_arrived_awaiting_settlement":
            current = operation["sector"].split(">")[1]
        start = health.stamp(row["station_since"]) or (health.stamp(row["created_at"]) if current == origin else None)
        if reason == "otto_arrived_awaiting_settlement":
            start = datetime.fromisoformat(operation["arrival_utc"]).timestamp()
        pieces = qty(row["pieces"])
        shc = data.get("shc")
        if shc is None:
            raw = row["handling"]
            try:
                shc = json.loads(raw) if raw else None
            except (ValueError, TypeError):
                shc = None
            if not isinstance(shc, list) or not all(isinstance(c, str) and c in dispatch.SHC_NAMES for c in shc):
                shc = None
        observations.append({
            "id": sid, "awb": row["awb"], "custody": phase, "reason": reason, "station": current,
            "market": sector(origin, final), "station_to_final": sector(current, final),
            "stock_type": "unknown" if "unknown" in (origin, current) else "local" if origin == current else "transfer",
            "legacy_waiting": status in health.WAITING and not row["reserved_booking_key"],
            "native_order": row["booking_key"].startswith("ORDER:"),
            "warehouse_waiting": status in health.WAITING,
            "lb": qty(row["gross_weight_lbs"]), "m3": cube(data),
            "pieces": pieces if pieces is not None and pieces == int(pieces) else None,
            "dwell_h": (cutoff - start) / 3600 if start and phase in ON_HAND else None,
            "deadline": cargo_network.customer_deadline(con, sid, row["booking_key"].startswith("ORDER:"), data),
            "shc": sorted(set(shc)) if isinstance(shc, list) and all(isinstance(c, str) for c in shc) else None,
            "truck_from": data.get("truck_from"),
            "packing_data": data,
        })
    return observations


def inventory_summary(rows, cutoff, inputs):
    custody, reasons, stations, markets, next_markets = (defaultdict(totals) for _ in range(5))
    dwell = defaultdict(list)
    lane_dwell = defaultdict(list)
    for r in rows:
        def add(group):
            add_cargo(group, r["lb"], r["m3"], r["pieces"])
        add(custody[r["custody"]])
        add(reasons[r["reason"]])
        station = r["station"]
        if r["custody"] not in ON_HAND and not r["warehouse_waiting"]:
            continue
        s = stations.setdefault(station, {"physical": totals(), "local": totals(), "transfer": totals(),
                                           "reserved_on_hand": totals(), "cargo_stock_waiting": totals(),
                                           "cargo_stock_native_orders": 0, "legacy_shed_waiting": totals(),
                                           "promise_late": totals(), "promise_unknown": totals()})
        if r["legacy_waiting"]:
            add(s["cargo_stock_waiting"])
            s["cargo_stock_native_orders"] += r["native_order"]
        if r["warehouse_waiting"]:
            add(s["legacy_shed_waiting"])
        if r["custody"] not in ON_HAND:
            continue
        add(s["physical"])
        if r["stock_type"] != "unknown":
            add(s[r["stock_type"]])
        if r["custody"] == "reserved_on_hand":
            add(s["reserved_on_hand"])
        if r["deadline"] is None:
            add(s["promise_unknown"])
        elif r["deadline"] < cutoff:
            add(s["promise_late"])
        duration = (r["dwell_h"] * 3600 if r["dwell_h"] is not None else None, r["lb"] or 0, r["pieces"] or 0)
        dwell[station].append(duration)
        lane_dwell[r["station_to_final"]].append(duration)
        for grouping, key in ((markets, "market"), (next_markets, "station_to_final")):
            group = grouping.setdefault(r[key], {"physical": totals(), "local": totals(), "transfer": totals(),
                                                  "promise_late": totals(), "promise_unknown": totals()})
            add(group["physical"])
            if r["stock_type"] != "unknown":
                add(group[r["stock_type"]])
            if r["deadline"] is None:
                add(group["promise_unknown"])
            elif r["deadline"] < cutoff:
                add(group["promise_late"])
    visible = (cargo_orders.stations(inputs.routes, cargo_orders.policy(inputs.settings)["stations"])
               if inputs.routes is not None and inputs.settings is not None else None)
    for station, entry in stations.items():
        cap = warehouses.capacity(station) if station != "unknown" else None
        entry.update(capacity_lb=cap, physical_pct=100 * entry["physical"]["lb"] / cap if cap else None,
                     physical_minus_cargo_stock_lb=entry["physical"]["lb"] - entry["cargo_stock_waiting"]["lb"],
                     station_dwell=health.age_profile(dwell[station]),
                     on_supplied_stock_station_list=station in visible if visible is not None else None)
    for lane, group in next_markets.items():
        group["station_dwell"] = health.age_profile(lane_dwell[lane])
    return {"custody": dict(custody), "custody_reasons": dict(reasons), "stations": dict(stations),
            "physical_by_commercial_market": dict(markets), "physical_by_station_to_final": dict(next_markets),
            "cargo_stock_station_list_from_supplied_routes": visible}


def lift_history(con, cutoff, inputs, schema, history_from):
    movements, gaps = {}, Counter()
    start = cutoff - max(WINDOWS) * health.DAY

    def flight(kind, row, at, load, is_empty, direction, commercial, retained, mission):
        if not at or not start < at <= cutoff:
            return
        if "unknown" in direction or len(set(direction.split(">"))) != 2:
            gaps["invalid_or_same_station_sector"] += 1
            return
        airframe = (inputs.fleet or {}).get(row["aircraft"], {})
        nominal_lb = qty(airframe.get("max_payload_lbs"))
        nominal_m3 = volume.effective_capacity_m3(airframe)
        manifest_lb = [qty(s.get("weight_lbs")) for s in retained or ()]
        complete = (is_empty or (bool(manifest_lb) and None not in manifest_lb and load is not None
                                 and abs(sum(manifest_lb) - load) <= .5))
        movements[kind, row["id"]] = {
            "at": at, "sector": direction, "commercial_mission_sector": commercial,
            "aircraft": row["aircraft"], "recorded_lb": load, "empty_positioning": is_empty and load == 0,
            "protected": protected(mission, inputs) or is_empty, "nominal_lb": nominal_lb,
            "nominal_m3": nominal_m3, "manifest_complete_by_weight": complete,
            "manifest": retained or [], "awb_movements": [], "final_deliveries": [],
        }

    if schema["human"]:
        fields = {r["name"] for r in con.execute("PRAGMA table_info(pireps)")}
        extras = ", ".join(f"{name}" if name in fields else f"NULL AS {name}" for name in ("planned_arr", "mission_id"))
        for r in con.execute(f"""SELECT id, dep, arr, aircraft, category, status, filed_at, payload_lbs, detail, {extras}
            FROM pireps WHERE review_status='Accepted' AND COALESCE(demo,0)=0
            AND status IN ('Delivered','Delivered late','Diverted','Manual')
            AND filed_at>? AND filed_at<=? ORDER BY id""",
                             (start, cutoff)):
            detail = health.obj(r["detail"])
            at = health.stamp((detail.get("oooi") or {}).get("in")) or health.stamp(r["filed_at"])
            direction = sector(r["dep"], r["arr"])
            retained = manifest(detail)
            planned = (detail.get("dispatch") or {}).get("destination") or {}
            mission = {"id": r["mission_id"], "category": r["category"], "contract": detail.get("contract"),
                       "training": detail.get("training"), "soc": detail.get("soc"),
                       "acmi": (detail.get("economics") or {}).get("acmi")}
            # Manual reports retain an administrative zero without a measured payload.
            load = health.number(r["payload_lbs"]) if r["status"] != "Manual" else None
            if not health.stamp((detail.get("oooi") or {}).get("in")):
                gaps["human_clock_filed_at_fallback"] += 1
            flight("human", r, at, load, r["category"] == "Ferry",
                   direction, sector(r["dep"], r["planned_arr"] or planned.get("icao")), retained, mission)
    if schema["otto"]:
        loading = "loading_mode" if health.optional_schema(con, "otto_flights", {"loading_mode"}) else "NULL"
        for r in con.execute(f"""SELECT *, {loading} AS mode FROM otto_flights WHERE status='Completed'
                             AND completed_at>? AND completed_at<=? ORDER BY id""", (start, cutoff)):
            detail = health.obj(r["detail"])
            booking = detail.get("booking") or {}
            mission = booking.get("mission") or {}
            flight("otto", r, health.stamp(r["arrived_at"]) or health.stamp(r["completed_at"]),
                   health.number(r["payload_lbs"]), r["mode"] == "positioning" or mission.get("category") == "Ferry",
                   sector(r["dep"], r["arr"]), mission_sector(mission), manifest(booking), mission)

    linked, delivered = set(), set()
    for r in con.execute("""SELECT m.shipment_id,m.pirep_id,m.event_key,m.status,m.from_station,m.to_station,
            s.origin,s.destination, s.id AS retained
        FROM cargo_movements m LEFT JOIN cargo_shipments s ON s.id=m.shipment_id
        WHERE m.event_type='FLIGHT_ARRIVAL' AND m.event_time<=? AND m.event_time>?
        ORDER BY m.event_time,m.id""", (cutoff, start)):
        if r["pirep_id"] is not None:
            key = ("human", r["pirep_id"])
        elif (r["event_key"] or "").startswith("OTTO:"):
            key = ("otto", r["event_key"].split(":", 2)[1])
        else:
            gaps["arrival_with_no_flight_identity"] += 1
            continue
        f = movements.get(key)
        if not f:
            gaps["arrival_without_in_window_accepted_or_completed_flight"] += 1
            continue
        identity = (*key, r["shipment_id"])
        if identity in linked:
            gaps["duplicate_arrival_for_same_awb_and_flight"] += 1
            continue
        if f["sector"] != sector(r["from_station"], r["to_station"]):
            gaps["arrival_sector_disagrees_with_flight"] += 1
            continue
        linked.add(identity)
        market = sector(r["origin"], r["destination"])
        f["awb_movements"].append(market)
        if r["status"] in health.DELIVERED and r["retained"] and r["shipment_id"] not in delivered:
            delivered.add(r["shipment_id"])
            f["final_deliveries"].append(market)

    windows = {}
    for days in WINDOWS:
        sectors, markets, missions = {}, {}, Counter()
        for (kind, _), f in movements.items():
            if f["at"] <= cutoff - days * health.DAY:
                continue
            entry = sectors.setdefault(f["sector"], {}).setdefault(kind, {
                "flights": 0, "recorded_freight_lb": None, "recorded_payload_unknown_flights": 0,
                "nominal_payload_lb": None, "nominal_payload_unknown_flights": 0,
                "protected_flights": 0, "empty_positioning_flights": 0, "incomplete_manifest_flights": 0,
                "nominal_ordinary_flight_types_with_manifest": {}, "observed_ordinary_handling_codes": {}, "manifest": totals(),
                "linked_awb_movements": 0, "ordinary_spare_compatible_lift_lb": None,
            })
            entry["flights"] += 1
            entry["protected_flights"] += f["protected"]
            entry["empty_positioning_flights"] += f["empty_positioning"]
            entry["incomplete_manifest_flights"] += not f["manifest_complete_by_weight"]
            entry["linked_awb_movements"] += len(f["awb_movements"])
            for key, value, missing in (
                ("recorded_freight_lb", f["recorded_lb"], "recorded_payload_unknown_flights"),
                ("nominal_payload_lb", f["nominal_lb"], "nominal_payload_unknown_flights"),
            ):
                if value is not None and value >= 0:
                    entry[key] = (entry[key] or 0) + value
                else:
                    entry[missing] += 1
            if not f["protected"] and f["manifest_complete_by_weight"] and f["aircraft"]:
                types = entry["nominal_ordinary_flight_types_with_manifest"]
                types[f["aircraft"]] = {"nominal_lb_per_flight": f["nominal_lb"], "nominal_m3_per_flight": f["nominal_m3"],
                                       "flights": types.get(f["aircraft"], {}).get("flights", 0) + 1}
            for row in f["manifest"]:
                if not f["protected"]:
                    for shc in row.get("shc") or []:
                        codes = entry["observed_ordinary_handling_codes"]
                        codes[shc] = codes.get(shc, 0) + 1
                add_cargo(entry["manifest"], qty(row.get("weight_lbs")), cube(row), qty(row.get("pieces")))
            missions[f["commercial_mission_sector"]] += 1
            for field in ("awb_movements", "final_deliveries"):
                for market in f[field]:
                    info = markets.setdefault(market, {"awb_movements": 0, "final_deliveries": 0, "actual_sectors": {}})
                    info[field] += 1
                    if field == "awb_movements":
                        actual = info["actual_sectors"]
                        actual[f["sector"]] = actual.get(f["sector"], 0) + 1
        windows[str(days)] = {
            "from_utc_exclusive": health.utc(cutoff - days * health.DAY), "through_utc": health.utc(cutoff),
            "operator_attested_full_window": history_from <= cutoff - days * health.DAY if history_from else None,
            "by_actual_sector": sectors, "by_awb_market": markets, "flights_by_planned_mission_sector": dict(missions),
        }
    return {"windows": windows, "gaps": dict(gaps)}


def plans(con, cutoff, schema, inputs, active):
    if not (schema["soc"] and schema["soc_cancellation"]):
        return None
    linked = {x["source_id"] for x in active if x["source_id"]}
    result = []
    join = "LEFT JOIN soc_revision r ON r.service=s.service AND r.rev=s.rev" if schema["soc_revision"] else ""
    contract = "json_extract(r.terms,'$.contract_id')" if join else "NULL"
    for r in con.execute(f"""SELECT s.id,s.origin,s.destination,s.dep,s.arr,s.types,{contract} AS contract
        FROM soc_sector s {join}
        WHERE s.dep>=? AND s.dep<? AND s.state='planned'
        AND NOT EXISTS(SELECT 1 FROM soc_cancellation c WHERE c.id=s.id)
        ORDER BY s.dep,s.id""", (cutoff, cutoff + 90 * health.DAY)):
        types = json.loads(r["types"])
        capacities = {t: qty(((inputs.fleet or {}).get(t) or {}).get("max_payload_lbs")) for t in types}
        result.append({"id": r["id"], "sector": sector(r["origin"], r["destination"]),
                       "departure_utc": health.utc(r["dep"]), "arrival_utc": health.utc(r["arr"]),
                       "nominal_lb_by_listed_type": capacities, "linked_commitment": r["id"] in linked,
                       "protected_contract": bool(r["contract"]) if join else None,
                       "ordinary_compatible_lb": None})
    return result


def build(con, cutoff, inputs, history_from=None):
    schema = {key: health.optional_schema(con, table, set(cols.split())) for key, (table, cols) in SCHEMA.items()}
    active, index, owners = commitments(con, cutoff, schema, inputs)
    rows = inventory(con, cutoff, schema, (index, owners))
    ref = None
    if inputs.routes is not None and inputs.airports is not None and inputs.fleet is not None:
        routes = defaultdict(dict)
        for route in inputs.routes:
            if route.get("category") == "Scheduled":
                routes[route["origin"]["icao"]].setdefault(route["destination"]["icao"], []).append(route)
        ref = routes, inputs.airports, inputs.fleet
    old = health.collect_inventory(con, cutoff, ref, schema)
    flows = health.read_flows(con, cutoff, cutoff - health.DAY, schema)
    findings = integrity.inspect(con, cutoff)
    recorded = defaultdict(totals)
    for r in con.execute("""SELECT s.id,s.origin,s.destination,s.booking_key,s.data,s.pieces,s.gross_weight_lbs
        FROM cargo_shipments s WHERE EXISTS(SELECT 1 FROM cargo_movements m WHERE m.shipment_id=s.id
           AND m.event_type='ORDER_RECEIVED' AND m.event_time>? AND m.event_time<=?) ORDER BY s.id""",
                         (cutoff - 7 * health.DAY, cutoff)):
        data = health.obj(r["data"])
        key = sector(r["origin"], r["destination"])
        add_cargo(recorded[key], qty(r["gross_weight_lbs"]), cube(data), qty(r["pieces"]))
    first, last = con.execute("SELECT MIN(event_time),MAX(event_time) FROM cargo_movements").fetchone()
    tick = None
    if health.optional_schema(con, "cargo_orders_state", {"id", "last"}):
        tick = con.execute("SELECT last FROM cargo_orders_state WHERE id=1").fetchone()
    summary = inventory_summary(rows, cutoff, inputs)
    coverage = {"schema": schema, "first_retained_cargo_event_utc": health.utc(first),
                "last_retained_cargo_event_utc": health.utc(last),
                "history_attested_from_utc": health.utc(history_from), "live_tracking": False,
                "last_stock_tick_utc": health.utc(tick[0]) if tick else None}
    return {
        "inventory": summary, "coverage": coverage,
        "reconciliation": {k: old[k] for k in ("distinct_awbs", "inventory", "integrity", "overview_counts",
                                                 "first_300_waiting", "reservations")},
        "dc01_finding_counts": findings["finding_counts"], "dc01_findings_are_overlapping": True,
        "retained_ledger_flows": flows["windows_days"],
        "measured_native_order_receipts_prior_7d_by_market": dict(recorded),
        "historical_lift": lift_history(con, cutoff, inputs, schema, history_from),
        "forward": {"active_commitments": active, "materialized_soc_next_90d": plans(con, cutoff, schema, inputs, active)},
    }, rows
