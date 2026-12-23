#!/usr/bin/env python3
"""Summarize the retained PAC cargo ledger from an operator-provided SQLite backup."""

import argparse
from collections import Counter, defaultdict
from contextlib import closing
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import re
import sqlite3


DAY = 86400
WAITING = {"AT_STATION", "HELD_AT_STATION"}
DELIVERED = {"DELIVERED", "DELIVERED_LATE"}
CANCELLED = {"CANCELLED", "CANCELED"}
TERMINAL = DELIVERED | CANCELLED | {"WITHDRAWN"}
STATUS = WAITING | TERMINAL | {"BOOKED", "EXCEPTION"}
SERVICE = {"GENERAL", "EXPRESS", "PRIORITY", "TEMP CONTROLLED", "TEMP CONTROLLED FROZEN",
           "LIVE ANIMALS", "DANGEROUS GOODS", "VALUABLES", "AOG", "HUMANITARIAN",
           "STANDARD", "HIGH", "CRITICAL"}
BUCKETS = ("<24h", "24–72h", "3–7d", "7–14d", "14–30d", "30–45d", ">45d", "unknown")
EVENTS = {"ORDER_RECEIVED", "ORDER_WITHDRAWN", "INTERLINE_RECEIVED", "BOOKED", "TRANSFER_BOOKED",
          "TRANSFER_RELEASED", "TRANSFER_CANCELLED", "SPLIT_LOAD_WAITING", "SPLIT_LOAD_RESTORED",
          "SPLIT_LOAD_REVOKED", "FLIGHT_ARRIVAL", "FLIGHT_REJECTED", "FLIGHT_REINSTATED",
          "FLIGHT_NOT_CREDITED"}
FLOW = ("orders", "new_booking_awbs", "external_inbound", "first_standing_pickups",
        "intermediate_standing_arrivals", "final_standing_arrivals", "competing_carrier",
        "interline_release_inferred", "split_recovery_created", "review_or_split_correction")
IDLE = 72 * 3600


def number(value):
    if type(value) in (int, float) and abs(value) < 2**63:
        return value
    return None


def stamp(value):
    if not number(value) or value < 0 or value >= 253402300800:
        return None
    return value


def utc(value):
    return datetime.fromtimestamp(value, timezone.utc).isoformat(timespec="seconds") if stamp(value) else None


def parse_time(value):
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if dt.tzinfo is None or not stamp(dt.timestamp()):
            raise ValueError
        return dt.timestamp()
    except (ValueError, OverflowError) as exc:
        raise argparse.ArgumentTypeError("use an ISO-8601 date and time with UTC offset") from exc


def obj(value):
    try:
        parsed = json.loads(value or "null")
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def code(value):
    return value if isinstance(value, str) and re.fullmatch(r"[A-Z0-9]{3,4}", value) else "unknown"


def add(group, key, weight, pieces):
    entry = group.setdefault(key, {"rows": 0, "lb": 0, "pieces": 0})
    entry["rows"] += 1
    entry["lb"] += weight
    entry["pieces"] += pieces


def age_profile(observations):
    groups, seconds = {}, []
    for age, weight, pieces in observations:
        if age is None or age < 0:
            label = "unknown"
        else:
            seconds.append(age)
            index = sum(age >= d * DAY for d in (1, 3, 7, 14, 30)) + (age > 45 * DAY)
            label = BUCKETS[index]
        add(groups, label, weight, pieces)
    seconds.sort()
    n = len(seconds)
    return {"buckets": {k: groups.get(k, {"rows": 0, "lb": 0, "pieces": 0}) for k in BUCKETS},
            "median_h": (seconds[(n - 1) // 2] + seconds[n // 2]) / 7200 if n else None,
            "p90_h": seconds[math.ceil(n * .9) - 1] / 3600 if n else None,
            "max_h": seconds[-1] / 3600 if n else None}


def optional_schema(con, table, columns):
    return columns <= {r["name"] for r in con.execute(f"PRAGMA table_info({table})")}


def source(row, data):
    key = row["booking_key"]
    if key.startswith("ORDER:"):
        return "seasonal_order" if data.get("season") else "regular_order_origin_unresolved"
    if key.startswith("RECOVERY:"):
        return "split_recovery"
    if key.startswith("INTERLINE:"):
        return "interline"
    return "booking_origin_awb"


def booking_index(con, coverage):
    bookings, references, closed = {}, defaultdict(set), set()
    if coverage["bookings"]:
        for row in con.execute("SELECT pilot_id,requested_at,data FROM bookings"):
            data = obj(row["data"])
            requested = stamp(data.get("requested_at")) or stamp(row["requested_at"])
            if not requested:
                coverage["booking_rows_missing_identity"] = coverage.get("booking_rows_missing_identity", 0) + 1
                continue
            key = f'{row["pilot_id"]}:{requested}'
            shipments = obj_value(data.get("dispatch")).get("shipments")
            manifest = {s["shipment_id"]: number(s.get("weight_lbs"))
                        for s in shipments if isinstance(s, dict) and isinstance(s.get("shipment_id"), str)
                        } if isinstance(shipments, list) else {}
            released = set(strings(data.get("cargo_released_ids")))
            bookings[key] = (requested, manifest, released)
            for sid in manifest.keys() - released:
                references[sid].add(key)
    if coverage["pirep_booking_keys"]:
        for row in con.execute("SELECT DISTINCT pilot_id, booking_key FROM pireps WHERE booking_key IS NOT NULL"):
            closed.add(f'{row["pilot_id"]}:{row["booking_key"]}')
    return bookings, references, closed


def obj_value(value):
    return value if isinstance(value, dict) else {}


def strings(value):
    return [v for v in value if isinstance(v, str)] if isinstance(value, list) else []


def custody(booking, sid, gross, cutoff, has_checkpoint, closed, count):
    if booking is None:
        count("booked_without_current_bid")
        return
    requested, manifest, released = booking
    if sid in released:
        count("booked_marked_released")
    elif sid not in manifest:
        count("booked_missing_from_manifest")
    else:
        count("booked_with_current_manifest")
        if manifest[sid] is None or abs(manifest[sid] - gross) > .5:
            count("manifest_weight_mismatch")
    if closed:
        count("booked_with_filed_pirep")
    if has_checkpoint:
        count("booked_with_checkpoint")
    if cutoff - requested >= IDLE:
        count("booked_72h_or_older_checkpoint_present" if has_checkpoint else
              "booked_72h_or_older_no_checkpoint_evidence")


def reference(path):
    if path is None:
        return None
    def read(name):
        return json.loads((path / (name + ".json")).read_text(encoding="utf-8"))
    index = defaultdict(dict)
    for route in read("routes"):
        if route.get("category") == "Scheduled":
            index[route["origin"]["icao"]].setdefault(route["destination"]["icao"], []).append(route)
    airports = read("airports")
    return index, {r[0]: dict(zip(airports["fields"], r)) for r in airports["rows"]}, read("fleet")


def near(airports, a, b):
    p, q = airports.get(a, {}), airports.get(b, {})
    coords = [number(x.get(k)) for x in (p, q) for k in ("lat", "lon")]
    if None in coords:
        return False
    la, lo, lb, lp = map(math.radians, coords)
    d = math.sin((lb - la) / 2)**2 + math.cos(la) * math.cos(lb) * math.sin((lp - lo) / 2)**2
    return 3440.065 * 2 * math.asin(min(1, math.sqrt(max(0, d)))) <= 300


def sectors(ref, station, final):
    routes, airports, _ = ref
    if station == final:
        return {}
    return {a: "direct" if a == final else "via_air" if final in routes.get(a, {}) else "via_road"
            for a in routes.get(station, {}) if a == final or final in routes.get(a, {}) or near(airports, a, final)}


def split_checks(rows, split, counts):
    parents = set()
    out = dict(counts)
    for data in split.values():
        expected = set(strings(data.get("recovery_source_awbs")))
        if not expected:
            out["children_without_parent_awb_links"] = out.get("children_without_parent_awb_links", 0) + 1
        any_missing = False
        for awb in expected:
            if awb in rows:
                parents.add(awb)
            else:
                any_missing = True
        if any_missing:
            out["children_with_missing_parent_awbs"] = out.get("children_with_missing_parent_awbs", 0) + 1
    out["distinct_linked_parent_awbs"] = len(parents)
    return out


def commodity_family(commodity, service):
    if service in {"LIVE ANIMALS", "DANGEROUS GOODS", "VALUABLES"}:
        return service
    words = set(re.findall(r"[a-z]+", str(commodity or "").lower()))
    for family, markers in (
        ("express/mail", {"express", "parcels", "mail"}),
        ("pharma/medical", {"pharma", "pharmaceuticals", "vaccines", "medical"}),
        ("perishables", {"flowers", "fruit", "seafood", "produce", "salmon", "vegetables"}),
        ("electronics", {"electronics", "semiconductors", "smartphones"}),
        ("industrial", {"machinery", "engines", "industrial", "automotive", "spares"}),
    ):
        if words & markers:
            return family
    return "other_or_unknown"


def collect_inventory(con, now, ref, coverage):
    bookings, manifests, filed = booking_index(con, coverage)
    checkpoints = set()
    if coverage["checkpoints"]:
        checkpoints = {f'{r["pilot_id"]}:{r["booking_at"]}' for r in con.execute(
            "SELECT pilot_id,booking_at FROM acars_checkpoints WHERE data IS NOT NULL AND booking_at IS NOT NULL")}
    inventory, awaiting, reservations, integrity = {}, {}, {}, {}
    ages = defaultdict(list)
    ui = Counter(dict.fromkeys(("waiting", "transit", "delivered", "overdue", "exceptions"), 0))
    top300 = {}
    distributions = defaultdict(dict)
    rows, split, IDs = set(), {}, set()
    eligibility = {}
    shipper_keys = {}
    for r in con.execute("""SELECT s.*,
        (SELECT MIN(m.event_time) FROM cargo_movements m WHERE m.shipment_id=s.id
          AND m.event_type IN ('ORDER_RECEIVED','INTERLINE_RECEIVED','SPLIT_LOAD_WAITING','BOOKED')) AS received,
        (SELECT MAX(m.event_time) FROM cargo_movements m WHERE m.shipment_id=s.id
          AND m.event_type IN ('FLIGHT_ARRIVAL','FLIGHT_REJECTED','FLIGHT_REINSTATED','FLIGHT_NOT_CREDITED')
          AND m.from_station IS NOT m.to_station) AS moved,
        (SELECT MAX(m.event_time) FROM cargo_movements m WHERE m.shipment_id=s.id
          AND m.event_type IN ('BOOKED','TRANSFER_BOOKED')) AS booked,
        (SELECT m.details FROM cargo_movements m WHERE m.shipment_id=s.id
          AND m.event_type='ORDER_RECEIVED' ORDER BY m.event_time,m.id LIMIT 1) AS order_details
        FROM cargo_shipments s ORDER BY s.updated_at DESC,s.awb"""):
        data, sid, raw_status = obj(r["data"]), r["id"], r["status"]
        status = raw_status if raw_status in STATUS else "UNKNOWN"
        weight, pieces = number(r["gross_weight_lbs"]), number(r["pieces"])
        qty_bad = weight is None or weight <= 0 or pieces is None or pieces <= 0 or int(pieces) != pieces
        gross, pcs = max(0, weight or 0), max(0, pieces or 0)
        def flag(name):
            add(integrity, name, gross, pcs)
        src = source(r, data)
        rows.add(r["awb"])
        IDs.add(sid)
        add(inventory, status, gross, pcs)
        add(distributions["by_source_all"], src, gross, pcs)
        if status in WAITING | {"BOOKED", "EXCEPTION"}:
            add(inventory, "outstanding_known", gross, pcs)
            add(distributions["by_source_outstanding"], src, gross, pcs)
        if status == "WITHDRAWN":
            add(distributions["withdrawn_by_source"], src, gross, pcs)
        if status == "UNKNOWN":
            flag("unclassified_status")
        if qty_bad:
            flag("invalid_weight_or_pieces")
        if not data:
            flag("missing_invalid_or_empty_payload")
        if src == "interline":
            add(distributions["interline_size"], "<=2,000 lb" if gross <= 2000 else ">2,000 lb", gross, pcs)
        if not r["received"]:
            flag("missing_acceptance_event")
        if max(number(r["created_at"]) or 0, number(r["updated_at"]) or 0) > now:
            flag("row_timestamp_after_snapshot")
        if src == "split_recovery":
            split[sid] = data
            add(distributions["split_children_by_status"], status, gross, pcs)
        if len(manifests.get(sid, ())) > 1:
            flag("multiple_current_manifests_reference_shipment")
        if r["reserved_booking_key"] and status != "BOOKED":
            flag("reservation_on_non_booked_row")
        if status in DELIVERED and (number(r["updated_at"]) or 0) >= now - 7 * DAY:
            ui["delivered"] += 1
        if status == "EXCEPTION":
            ui["exceptions"] += 1
        if status == "BOOKED":
            ui["transit"] += 1
            key = r["reserved_booking_key"] or r["booking_key"]
            if r["reserved_booking_key"]:
                add(reservations, "transfer_reserved", gross, pcs)
            else:
                add(reservations, "booked_without_explicit_reservation", gross, pcs)
            if coverage["bookings"]:
                def reservation(label):
                    add(reservations, label, gross, pcs)
                custody(bookings.get(key), sid, gross, now, key in checkpoints, key in filed, reservation)
            booked = stamp(r["booked"])
            ages["booked_since_last_booking_event"].append((now - booked if booked else None, gross, pcs))
        if status not in WAITING:
            continue
        ui["waiting"] += 1
        if ui["waiting"] <= 300:
            add(top300, "waiting_rows", gross, pcs)
            if src == "split_recovery" or data.get("recovery_for"):
                add(top300, "split_rows", gross, pcs)
        created, updated, moved, received = (stamp(r[k]) for k in ("created_at", "updated_at", "moved", "received"))
        deadline = stamp(data.get("deadline"))
        raw_deadline = data.get("deadline")
        # SQLite compares JSON text to a number as text of a higher storage class.
        comparable = raw_deadline if isinstance(raw_deadline, (int, float)) else None
        if raw_deadline is None:
            comparable = (updated + IDLE) if updated else None
        if comparable is not None and comparable < now:
            ui["overdue"] += 1
        if updated and updated < now - IDLE:
            ui["waiting_updated_over_72h"] += 1
        station, origin, final = (code(r[k]) for k in ("current_station", "origin", "destination"))
        initial = station != "unknown" and origin != "unknown" and station == origin and not moved
        intermediate = station != "unknown" and origin != "unknown" and station != origin
        add(awaiting, "initial_observed" if initial else "intermediate_observed" if intermediate else
            "history_or_station_uncertain", gross, pcs)
        age_values = {"record_creation": created, "customer_order": received if r["booking_key"].startswith("ORDER:") else None,
                      "first_recorded_acceptance": received, "last_station_movement": moved,
                      "station_dwell_proxy": moved or (received if initial else None), "row_update": updated}
        for label, value in age_values.items():
            ages[label].append((now - value if value else None, gross, pcs))
        ages["time_overdue"].append((now - deadline if deadline and now > deadline else None, gross, pcs))
        if deadline and deadline < now:
            add(awaiting, "customer_deadline_passed", gross, pcs)
        order = r["booking_key"].startswith("ORDER:")
        if order:
            original_due = stamp(obj(r["order_details"]).get("deadline"))
            if not deadline:
                flag("waiting_native_order_missing_or_invalid_deadline")
            if original_due and deadline != original_due:
                flag("waiting_native_order_deadline_differs_from_receipt")
        if order and deadline and now > deadline + DAY:
            qualifies = status == "AT_STATION" and r["reserved_booking_key"] is None and r["current_station"] == r["origin"]
            add(awaiting, "rollover_candidate" if qualifies else "rollover_ineligible_after_grace", gross, pcs)
        service = data.get("service") or r["priority"]
        customer = r["shipper"]
        if customer not in shipper_keys:
            shipper_keys[customer] = f"account_{len(shipper_keys) + 1}" if customer else "unknown"
        for field, name in (("station", station), ("origin", origin), ("destination", final),
                            ("station_to_final", f"{station}>{final}"), ("service", service if isinstance(service, str)
                             and service in SERVICE else "other"), ("anonymous_customer", shipper_keys[customer]),
                            ("commodity_family_proxy", commodity_family(r["commodity"], service)),
                            ("waiting_source", src)):
            add(distributions[field], name, gross, pcs)
        if ref:
            continent = ref[1].get(station, {}).get("continent")
            add(distributions["region_continent"], continent if continent in
                {"AF", "AN", "AS", "EU", "NA", "OC", "SA"} else "unknown", gross, pcs)
            pair = (station, final)
            if pair not in eligibility:
                eligibility[pair] = sectors(ref, *pair)
            choices = eligibility[pair]
            add(distributions["legacy_service_coverage"], "direct" if final in choices else "connection_only"
                if choices else "no_candidate", gross, pcs)
            for arr, how in choices.items():
                add(distributions["candidate_next_sector_overlapping"], f"{station}>{arr}:{how}", gross, pcs)
    if coverage["bookings"]:
        integrity["current_manifest_ids_without_cargo_row"] = {"distinct_ids": len(manifests.keys() - IDs)}
    result = {"inventory": inventory, "waiting_detail": awaiting, "reservations": reservations,
              "integrity": integrity, "waiting_ages": {k: age_profile(v) for k, v in ages.items()},
              "overview_counts": dict(ui), "first_300_waiting": top300, "distributions": dict(distributions),
              "split_links": split_checks(rows, split, {"child_rows": len(split)}),
              "distinct_awbs": len(rows), "distinct_shipment_ids": len(IDs)}
    return result


def read_flows(con, now, since, coverage):
    start = min(now - 90 * DAY, since)
    windows = {str(d): {} for d in (7, 30, 90)}
    daily, activity, raw, generation_lanes = {}, Counter(), Counter(), defaultdict(dict)
    orphans = 0

    def flow(label, at, weight, pieces):
        day = utc(at)[:10]
        add(daily.setdefault(day, {}), label, weight, pieces)
        for days, window in windows.items():
            if at > now - int(days) * DAY:
                add(window, label, weight, pieces)

    for r in con.execute("""SELECT m.event_type, m.event_time, m.status, m.pirep_id, m.from_station, m.to_station,
        s.id AS sid, s.gross_weight_lbs, s.pieces, s.origin, s.destination, s.booking_key, s.data,
        CASE WHEN m.event_type='FLIGHT_ARRIVAL' THEN (
            SELECT x.event_type FROM cargo_movements x WHERE x.shipment_id=m.shipment_id
            AND x.pirep_id=m.pirep_id AND x.event_time<=? AND x.event_type IN
            ('FLIGHT_REJECTED','FLIGHT_REINSTATED','FLIGHT_NOT_CREDITED') ORDER BY x.id DESC LIMIT 1
        ) END AS review,
        CASE WHEN m.event_type='FLIGHT_ARRIVAL' THEN EXISTS (
            SELECT 1 FROM cargo_movements x WHERE x.shipment_id=m.shipment_id
            AND x.event_type='FLIGHT_ARRIVAL' AND (x.event_time,x.id)<(m.event_time,m.id)
            AND x.status IN ('DELIVERED','DELIVERED_LATE','AT_STATION','HELD_AT_STATION')
            AND COALESCE((SELECT y.event_type FROM cargo_movements y WHERE y.shipment_id=x.shipment_id
                AND y.pirep_id=x.pirep_id AND y.event_time<=? AND y.event_type IN
                ('FLIGHT_REJECTED','FLIGHT_REINSTATED','FLIGHT_NOT_CREDITED') ORDER BY y.id DESC LIMIT 1),'')!='FLIGHT_REJECTED'
        ) END AS earlier_arrival
        FROM cargo_movements m LEFT JOIN cargo_shipments s ON s.id=m.shipment_id
        WHERE m.event_time>? AND m.event_time<=?""", (now, now, start, now)):
        event, at = r["event_type"], stamp(r["event_time"])
        if at is None:
            continue
        raw[event if event in EVENTS else "other"] += 1
        if at > since and event in {"ORDER_RECEIVED", "ORDER_WITHDRAWN", "FLIGHT_ARRIVAL", "TRANSFER_RELEASED"}:
            activity[event] += 1
        if not r["sid"]:
            orphans += 1
            continue
        weight, pieces = max(0, number(r["gross_weight_lbs"]) or 0), max(0, number(r["pieces"]) or 0)
        simple = {"ORDER_RECEIVED": "orders", "BOOKED": "new_booking_awbs",
                  "INTERLINE_RECEIVED": "external_inbound", "ORDER_WITHDRAWN": "competing_carrier",
                  "SPLIT_LOAD_WAITING": "split_recovery_created"}
        if event in simple:
            flow(simple[event], at, weight, pieces)
            if event in {"ORDER_RECEIVED", "BOOKED", "INTERLINE_RECEIVED"}:
                lane = f'{code(r["origin"])}>{code(r["destination"])}'
                add(generation_lanes[source(r, obj(r["data"]))], lane, weight, pieces)
        elif (event == "FLIGHT_ARRIVAL" and r["review"] != "FLIGHT_REJECTED" and r["from_station"]
              and r["to_station"] and r["from_station"] != r["to_station"]):
            if r["status"] in WAITING | DELIVERED:
                flow("final_standing_arrivals" if r["status"] in DELIVERED else "intermediate_standing_arrivals",
                     at, weight, pieces)
                if not r["earlier_arrival"]:
                    flow("first_standing_pickups", at, weight, pieces)
        elif event in {"FLIGHT_REJECTED", "FLIGHT_REINSTATED", "FLIGHT_NOT_CREDITED",
                       "SPLIT_LOAD_RESTORED", "SPLIT_LOAD_REVOKED"}:
            flow("review_or_split_correction", at, weight, pieces)
    if coverage["bridge_inbound"]:
        for r in con.execute("""SELECT s.updated_at,s.gross_weight_lbs,s.pieces
            FROM bridge_inbound b JOIN cargo_shipments s ON s.id=b.shipment_id
            WHERE b.status='released' AND s.status='WITHDRAWN' AND s.updated_at>? AND s.updated_at<=?""",
                             (start, now)):
            at = stamp(r["updated_at"])
            if at:
                flow("interline_release_inferred", at, max(0, number(r["gross_weight_lbs"]) or 0),
                     max(0, number(r["pieces"]) or 0))
    for window in windows.values():
        for label in FLOW:
            window.setdefault(label, {"rows": 0, "lb": 0, "pieces": 0})
    return {"windows_days": windows, "daily_utc": daily, "overview_activity": dict(activity),
            "events_in_scan": dict(raw), "orphan_movements_in_scan": orphans,
            "generation_lanes_in_scan": dict(generation_lanes),
            "net_inventory_change": None, "cancelled_flow": None}


def network_summary(con, now, coverage, ref):
    result = {}
    if coverage["flown_routes"]:
        pairs = {}
        for r in con.execute("""SELECT dep,arr,COUNT(*) AS flights,SUM(payload_lbs) AS flown_payload_lb
            FROM pireps WHERE filed_at>? AND filed_at<=? AND COALESCE(demo,0)=0 AND review_status='Accepted'
            AND status IN ('Delivered','Delivered late','Diverted') AND dep IS NOT NULL AND arr IS NOT NULL AND dep!=arr
            GROUP BY dep,arr""", (now - 90 * DAY, now)):
            if code(r["dep"]) != "unknown" and code(r["arr"]) != "unknown":
                pairs[f'{r["dep"]}>{r["arr"]}'] = {"flights": r["flights"], "flown_payload_lb": number(r["flown_payload_lb"])}
        result["accepted_flown_sectors_90d"] = pairs
    if coverage["airframes"] and ref:
        available = Counter((r["location"], r["type"]) for r in
                            con.execute("SELECT location,type FROM airframes WHERE status='Available'")
                            if code(r["location"]) != "unknown" and r["type"] in ref[2])
        result["available_airframes_by_station_type"] = {f"{loc}:{kind}": n for (loc, kind), n in available.items()}
    if coverage["soc_timetable"]:
        result["soc_next_30d_materialized_planned_sectors"] = {
            f'{r["origin"]}>{r["destination"]}': r["n"] for r in con.execute(
                """SELECT s.origin,s.destination,COUNT(*) AS n FROM soc_sector s
                WHERE s.state='planned' AND s.dep>=? AND s.dep<?
                AND NOT EXISTS(SELECT 1 FROM soc_cancellation c WHERE c.id=s.id)
                GROUP BY s.origin,s.destination""", (now, now + 30 * DAY))
            if code(r["origin"]) != "unknown" and code(r["destination"]) != "unknown"}
    return result


def analyze(path, snapshot_at, since=None, reference_dir=None):
    ref = reference(reference_dir)
    start = max(snapshot_at - 7 * DAY, since) if since and since <= snapshot_at else snapshot_at - DAY
    with closing(sqlite3.connect(path.resolve(strict=True).as_uri() + "?mode=ro", uri=True, timeout=2)) as con:
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA query_only=ON")
        con.execute("PRAGMA trusted_schema=OFF")
        con.execute("BEGIN")
        optional = {
            "bookings": ("bookings", {"pilot_id", "requested_at", "data"}),
            "pirep_booking_keys": ("pireps", {"pilot_id", "booking_key"}),
            "flown_routes": ("pireps", {"filed_at", "review_status", "demo", "dep", "arr", "status", "payload_lbs"}),
            "checkpoints": ("acars_checkpoints", {"pilot_id", "booking_at", "data"}),
            "bridge_inbound": ("bridge_inbound", {"shipment_id", "status"}),
            "airframes": ("airframes", {"type", "location", "status"}),
            "soc_timetable": ("soc_sector", {"origin", "destination", "dep", "state", "id"}),
            "stock_tick": ("cargo_orders_state", {"id", "last"}),
        }
        coverage = {key: optional_schema(con, table, cols) for key, (table, cols) in optional.items()}
        coverage["soc_timetable"] &= optional_schema(con, "soc_cancellation", {"id"})
        coverage["legacy_reference"] = ref is not None
        coverage["live_tracking"] = False
        earliest, latest = con.execute("SELECT MIN(event_time), MAX(event_time) FROM cargo_movements").fetchone()
        coverage.update(first_retained_event_utc=utc(earliest), latest_retained_event_utc=utc(latest),
                        snapshot_utc=utc(snapshot_at), overview_activity_since_utc=utc(start))
        if coverage["stock_tick"]:
            last = con.execute("SELECT last FROM cargo_orders_state WHERE id=1").fetchone()
            coverage["last_stock_tick_utc"] = utc(last[0]) if last else None
        result = collect_inventory(con, snapshot_at, ref, coverage)
        result["flow"] = read_flows(con, snapshot_at, start, coverage)
        result["network"] = network_summary(con, snapshot_at, coverage, ref)
        result["coverage"] = coverage
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path, help="consistent, locally approved SQLite backup")
    parser.add_argument("--snapshot-at", required=True, type=parse_time, help="backup capture time with UTC offset")
    parser.add_argument("--since", type=parse_time, help="optional Inventory activity cursor with UTC offset")
    parser.add_argument("--reference-dir", type=Path, help="matching PAC routes, airports and fleet JSON directory")
    parser.add_argument("--json", type=Path, help="create a new aggregate JSON output file")
    args = parser.parse_args()
    try:
        report = analyze(args.snapshot, args.snapshot_at, args.since, args.reference_dir)
        if args.json:
            with args.json.open("x", encoding="utf-8") as output:
                json.dump(report, output, indent=2, ensure_ascii=False, sort_keys=True, allow_nan=False)
                output.write("\n")
    except (OSError, ValueError, KeyError, TypeError, sqlite3.Error):
        parser.exit(2, "Cargo analysis failed. Check snapshot availability, schema, reference files or output path.\n")
    c = report["overview_counts"]
    known = report["inventory"].get("outstanding_known", {"lb": 0, "pieces": 0})
    print(f'Snapshot {report["coverage"]["snapshot_utc"]} · {report["distinct_awbs"]:,} distinct AWBs')
    print(f'{c["waiting"]:,} waiting · {c["transit"]:,} booked · {c["delivered"]:,} delivered in 7 days by UI definition')
    print(f'{c["overdue"]:,} UI overdue · {c.get("waiting_updated_over_72h", 0):,} last updated over 72h ago')
    print(f'{known["lb"]:,.0f} lb and {known["pieces"]:,.0f} pieces in recognized outstanding states')
    print("Historical flows use retained events and current row weights. Net change and true live flight status are unavailable.")


if __name__ == "__main__":
    main()
