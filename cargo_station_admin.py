"""Owner-reviewed administrative intake and withdrawal using the native cargo engine."""
from collections import defaultdict
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import math
import random
import sqlite3
from threading import BoundedSemaphore
import time
from uuid import uuid4

from flask import jsonify, request, session
from itsdangerous import BadData, URLSafeTimedSerializer

import auth
import cargo_manifest
import cargo_management
import cargo_markets
import cargo_network
import cargo_orders
import cargo_reconciliation
import cargo_supply
import cargo_tariffs
import commodity_catalog
import lanes
import schedule_operations
import schedule_planning
import staff_roles
import warehouses

AUDIT_ACTION = "cargo_station_inventory"
AUDIT_ROLE = cargo_management.KEY
PREVIEW_SECONDS = 300
INSPECT_LIMIT = 2500
CLEAR_LIMIT = 250
STOCK_ATTEMPTS = 256
STOCK_SECONDS = 2.5
REQUEST_SECONDS = 7
WORK = BoundedSemaphore(1)
PROTECTION_FIELDS = ("acmi", "campaign", "campaign_id", "contract", "contract_id", "customer_ref",
                     "fixed_consignment", "humanitarian", "relief", "authored", "season", "non_commercial",
                     "recovery", "recovery_for", "recovery_prepaid_lbs")


class InventoryChanged(ValueError):
    pass


def fingerprint(value):
    content = json.dumps(value, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(content.encode()).hexdigest()


def amounts(rows):
    return dict(awbs=len(rows), lbs=math.fsum(row["gross_weight_lbs"] for row in rows))


def source_state(config, station):
    row = config["overrides"].get(station, {})
    return dict(enabled=bool(cargo_management.organic_export_target(row)),
                target_lbs_day=row.get("organic_export_lbs_day", 0), preferred_gateways=row.get("organic_export_gateways", []),
                redistribute=bool(row.get("organic_export_redistribute")))


def physical_rows(con, station, excluded):
    # Same station attribution as warehouse admission. Settling cargo remains protected.
    rows = con.execute(f"""SELECT s.*, f.status AS otto_status FROM cargo_shipments s
        LEFT JOIN otto_flights f ON f.id=substr(s.reserved_booking_key,6) AND s.reserved_booking_key LIKE 'OTTO:%'
        WHERE s.current_station=? AND s.status IN ({warehouses.PHYSICAL_STATES})
        AND COALESCE(f.status,'') NOT IN ('Enroute','Settling')
        UNION ALL
        SELECT s.*, f.status FROM otto_flights f
        JOIN cargo_shipments s ON s.reserved_booking_key='OTTO:' || f.id
        WHERE f.arr=? AND f.status='Settling' AND s.status IN ('AT_STATION','HELD_AT_STATION','BOOKED')
        ORDER BY id LIMIT ?""", (station, station, INSPECT_LIMIT+1)).fetchall()
    if len(rows) > INSPECT_LIMIT:
        raise InventoryChanged("This station exceeds the inventory inspection limit.")
    return [row for row in rows if row["id"] not in excluded]


def retained_state(con, code, ids):
    """Check movement, partner and financial custody on the selected station rows."""
    return {row["id"]: row for row in con.execute("""SELECT s.id, m.id AS movement_id, m.event_type, m.status,
        m.to_station, m.details, t.model, t.root_id,
        EXISTS(SELECT 1 FROM bridge_inbound b WHERE b.shipment_id=s.id)
            OR EXISTS(SELECT 1 FROM bridge_handoffs b WHERE b.shipment_id=s.id)
            OR EXISTS(SELECT 1 FROM bridge_pieces b WHERE b.id='PAC-AWB-' || s.awb) AS partner,
        EXISTS(SELECT 1 FROM cargo_commercial_effects e WHERE e.shipment_id=s.id AND e.voided_at IS NULL)
            OR EXISTS(SELECT 1 FROM cargo_effective_commercial_reviews v WHERE v.shipment_id=s.id) AS accounted,
        COALESCE((SELECT state FROM cargo_commercial_operations op WHERE op.operation=CASE WHEN f.id IS NOT NULL
            THEN 'OTTO:' || f.id ELSE 'PIREP:' || p.id END),'') AS settlement,
        (p.review_status='Accepted' AND COALESCE(p.demo,0)=0 AND p.arr=:code)
            OR (f.status='Completed' AND f.arr=:code) AS accepted
        FROM json_each(:ids) chosen JOIN cargo_shipments s ON s.id=chosen.value
        LEFT JOIN cargo_commercial_terms t ON t.shipment_id=s.id
        LEFT JOIN cargo_movements m ON m.id=(SELECT id FROM cargo_movements history
            WHERE history.shipment_id=s.id AND history.event_type IN (
                'FLIGHT_ARRIVAL','FLIGHT_REJECTED','FLIGHT_REINSTATED','FLIGHT_NOT_CREDITED','SPLIT_LOAD_WAITING')
            ORDER BY history.event_time DESC,history.id DESC LIMIT 1)
        LEFT JOIN pireps p ON p.id=m.pirep_id
        LEFT JOIN otto_flights f ON m.event_key LIKE 'OTTO:%' AND f.id=substr(m.event_key,6,instr(substr(m.event_key,6),':')-1)
        """, dict(code=code, ids=json.dumps(ids)))}


def protection(row, record, manifests, now):
    if (row["status"] not in ("AT_STATION", "HELD_AT_STATION") or row["reserved_booking_key"] is not None
            or row["reserved_previous_status"] is not None or row["otto_status"]
            or row["id"] in manifests[0] or row["awb"] in manifests[1]
            or (row["claimed_by"] and (row["claimed_until"] is None or row["claimed_until"] >= now))):
        return "Reserved, claimed, in a flight manifest or settling"
    data = cargo_network.shipment_data(row["data"])
    if cargo_network.external_custody(row["booking_key"], data) or record["partner"]:
        return "Interline or partner custody"
    if (row["booking_key"] != f"ORDER:{row['id']}" or data.get("order") is not True
            or any(data.get(key) for key in PROTECTION_FIELDS)):
        return "Protected contract, recovery, campaign or non-native freight"
    if (record["accounted"] or record["model"] not in (None, "tariff")
            or record["root_id"] not in (None, row["id"])):
        return "Existing financial coverage, review or unsupported commercial terms"
    if (cargo_manifest.problem(dict(row, data=data)) or row["gross_weight_lbs"] <= 0
            or not cargo_network.station_code(row["destination"])):
        return "Unverified shipment or physical quantity"
    if row["current_station"] == row["origin"]:
        if record["movement_id"]:
            return "Earlier flight or split-load custody"
        return None
    route = cargo_network.shipment_data(record["details"]).get("otto_routing") or {}
    if (record["event_type"] != "FLIGHT_ARRIVAL" or record["to_station"] != row["current_station"]
            or record["status"] != row["status"] or not record["accepted"] or record["settlement"] != "settled"
            or not isinstance(route, dict) or route.get("technical_stop")):
        return "Unverified transfer custody or settlement"
    return None


@dataclass
class Inventory:
    details: dict
    local: list
    transfer: list
    identity: str
    occupied: dict
    rows: list


def inspect(con, config, code, now, *, human_airborne=()):
    occupied = warehouses.admission_inventory(con)
    onboard = warehouses.onboard_cargo(con)
    physical = warehouses.physical_inventory(con, conservative=occupied, onboard=onboard, human_airborne=human_airborne)
    physical_count, physical_lbs = physical.get(code, (0, 0))
    rows = physical_rows(con, code, onboard.keys() | set(human_airborne))
    if len(rows) != physical_count or not math.isclose(amounts(rows)["lbs"], physical_lbs, abs_tol=.01):
        raise InventoryChanged("Warehouse custody changed. Refresh the station before continuing.")
    manifests = cargo_reconciliation.held_manifests(con, {"otto_flights"})
    records = retained_state(con, code, [row["id"] for row in rows])
    local, transfer, protected = [], [], defaultdict(list)
    identity = []
    for row in rows:
        reason = protection(row, records[row["id"]], manifests, now)
        if reason:
            protected[reason].append(row)
        elif row["origin"] == code:
            local.append(row)
        else:
            transfer.append(row)
        identity.append((row["id"], row["status"], row["gross_weight_lbs"], row["updated_at"], reason))
    capacity = warehouses.station_capacity(code, config, physical_lbs, occupied.get(code, (0, 0))[1], unified=True)
    details = dict(capacity, icao=code, physical_awbs=physical_count,
                   eligible_local=amounts(local), eligible_transfer=amounts(transfer),
                   protected=amounts([row for group in protected.values() for row in group]),
                   protection=[dict(reason=reason, **amounts(group)) for reason, group in sorted(protected.items())],
                   strategic=source_state(config, code))
    return Inventory(details, local, transfer, fingerprint(identity), occupied, rows)


CUSTODY_LABELS = {
    "available": "Available in the warehouse", "claimed": "Claimed by a pilot", "booked": "Booked in the warehouse",
    "aboard": "Retained aboard", "transit": "In transit", "settling": "Pending arrival settlement",
    "partner": "Awaiting partner pickup", "unresolved": "Needs custody review", "historical": "Closed shipment records",
}


def custody_view(con, code, now, airborne, rows):
    """Read-only, mutually exclusive placement of currently recorded custody."""
    owners = {}
    for booking in con.execute("SELECT pilot_id,requested_at,data FROM bookings"):
        data = cargo_network.shipment_data(booking["data"])
        data.setdefault("requested_at", booking["requested_at"])
        key = cargo_network.booking_cargo_key(data, booking["pilot_id"])
        dispatch = data.get("dispatch")
        if not isinstance(dispatch, dict):
            continue
        released = {sid for sid in data.get("cargo_released_ids") or () if isinstance(sid, str)}
        for awb in dispatch.get("shipments") or ():
            if isinstance(awb, dict) and awb.get("shipment_id") not in released:
                owners[key, awb.get("shipment_id") or awb.get("awb")] = cargo_network.idle_release_due(data, now)
    rotations = {"ROT:"+row[0] for row in con.execute("SELECT id FROM soc_rotation_instance WHERE status IN ('active','review')")}
    pending_reports = {row[0] for row in con.execute("""SELECT p.pilot_id || ':' || p.booking_key FROM pireps p
        WHERE p.review_status='Pending' AND p.demo=0 AND p.booking_key IS NOT NULL
        AND (p.dep=? OR p.arr=?)""", (code, code))}
    evidence = defaultdict(list)

    def add(row, group, physical, note=None):
        evidence[group].append(dict(id=row["id"], awb=row["awb"], origin=row["origin"], destination=row["destination"],
                                    status=row["status"], gross_weight_lbs=row["gross_weight_lbs"],
                                    physical=physical, note=note))

    for row in rows:
        owner = row["reserved_booking_key"] or row["booking_key"]
        human = owners.get((owner, row["id"]), owners.get((owner, row["awb"])))
        if row["otto_status"] == "Settling":
            add(row, "settling", True, "Aircraft arrival confirmed. Warehouse intake is pending settlement.")
        elif owner in pending_reports and row["status"] == "BOOKED":
            add(row, "settling", True, "Human arrival report awaits review. The original booking remains protected.")
        elif row["status"] == "AWAITING_PARTNER":
            add(row, "partner", True)
        elif human is not None or owner in rotations or row["otto_status"] == "Committed":
            add(row, "booked", True, "An aged booking still owns this AWB. Check the flight before changing custody." if human else None)
        elif row["status"] == "BOOKED" or row["reserved_booking_key"] or row["reserved_previous_status"]:
            add(row, "unresolved", True, "No matching active manifest was found. Review the booking and arrival history.")
        elif row["claimed_by"] and (row["claimed_until"] is None or row["claimed_until"] >= now):
            add(row, "claimed", True)
        elif row["security_status"] not in (None, "", "SPX", "SCO", "SHR") or not cargo_manifest.positive(row["gross_weight_lbs"]) or row["pieces"] <= 0:
            add(row, "unresolved", True, "Security or quantity prevents an available freight offer.")
        else:
            add(row, "available", True)

    deck = warehouses.onboard_cargo(con)
    aboard = {sid for sid, item in deck.items() if item["station"] == code}
    for row in con.execute("""SELECT id,awb,origin,destination,status,current_station,gross_weight_lbs
        FROM cargo_shipments WHERE id IN (SELECT value FROM json_each(?))
        AND (current_station=? OR id IN (SELECT value FROM json_each(?)))""",
        (json.dumps(sorted(aboard | set(airborne))), code, json.dumps(sorted(aboard)))):
        add(row, "aboard" if row["id"] in aboard and row["id"] not in airborne else "transit", False)
    for row in con.execute("""SELECT s.id,s.awb,s.origin,s.destination,s.status,s.gross_weight_lbs
        FROM otto_flights f JOIN cargo_shipments s ON s.reserved_booking_key='OTTO:' || f.id
        WHERE f.arr=? AND f.status='Enroute' AND s.status='BOOKED'""", (code,)):
        add(row, "transit", False, "En route to this station.")
    for row in con.execute("""SELECT id,awb,origin,destination,status,gross_weight_lbs FROM cargo_shipments
        WHERE current_station=? AND status='EXCEPTION' ORDER BY id LIMIT ?""", (code, INSPECT_LIMIT)):
        add(row, "unresolved", False, "An exception requires custody confirmation before this AWB becomes stock.")

    category = request.args.get("category") or "available"
    if category not in CUSTODY_LABELS:
        raise ValueError("Choose a warehouse custody category.")
    history_clause = "current_station=? AND status IN ('DELIVERED','DELIVERED_LATE','WITHDRAWN','HANDED_TO_PARTNER')"
    history = con.execute("SELECT COUNT(*),COALESCE(SUM(gross_weight_lbs),0) FROM cargo_shipments WHERE " + history_clause, (code,)).fetchone()
    totals = {key: dict(label=label, awbs=len(evidence[key]), lbs=sum(row["gross_weight_lbs"] for row in evidence[key]),
                        physical_lbs=sum(row["gross_weight_lbs"] for row in evidence[key] if row["physical"]))
              for key, label in CUSTODY_LABELS.items()}
    totals["historical"].update(awbs=history[0], lbs=history[1])
    size = 25
    pages = max(1, math.ceil(totals[category]["awbs"] / size))
    page = min(pages, max(1, request.args.get("page", 1, type=int)))
    offset = (page-1)*size
    if category == "historical":
        result = [dict(row, physical=False) for row in con.execute("""SELECT id,awb,origin,destination,status,gross_weight_lbs
            FROM cargo_shipments WHERE """ + history_clause + " ORDER BY updated_at DESC,id LIMIT ? OFFSET ?", (code, size, offset))]
    else:
        result = sorted(evidence[category], key=lambda row: row["awb"])[offset:offset+size]
    return dict(custody=dict(categories=totals, category=category, rows=result, page=page, pages=pages))


def parameters(data):
    action = data.get("action")
    if action == "clear" and set(data) <= {"action", "include_transfers"}:
        include = data.get("include_transfers", False)
        if type(include) is bool:
            return dict(action=action, include_transfers=include)
    if action == "stock" and set(data) <= {"action", "mode", "target"}:
        mode = data.get("mode", "occupancy")
        target = data.get("target", 50)
        if mode == "ceiling":
            return dict(action=action, mode=mode)
        if mode == "occupancy":
            return dict(action=action, mode=mode, target=cargo_management.number(target, 0, 100, "target occupancy"))
        if mode == "pounds":
            return dict(action=action, mode=mode, target=cargo_management.number(
                target, 0, cargo_management.CAPACITY_MAX_LBS, "target gross pounds", whole=True))
    raise ValueError("Choose a valid stock target or clearing scope.")


def plan_stock(con, context, config, inv, request_data, now):
    code = inv.details["icao"]
    capacity = inv.details["capacity_lbs"]
    ceiling = capacity * warehouses.admission_fraction(code, config)
    mode = request_data["mode"]
    target = (ceiling if mode == "ceiling" else request_data["target"] if mode == "pounds"
              else request_data["target"] * capacity / 100)
    maximum = max(0, min(target-inv.details["physical_lbs"], ceiling-inv.details["admission_used_lbs"],
                         capacity-inv.details["physical_lbs"]))
    fields = config["fields"]
    fleet = context["FLEET"]
    model = cargo_markets.DemandModel(config["participation"], datetime.fromtimestamp(now, timezone.utc).date(),
                                     season_factor=1 + fields["season_pct"] / 100)
    preview = dict(requested_lbs=target, requested_occupancy_pct=100*target/capacity, maximum_additional_lbs=maximum,
                   destination_lbs={}, eligible_destinations=0, limitations=[])
    if target > inv.details["physical_lbs"] + maximum:
        preview["limitations"].append("Warehouse capacity or conservative admission commitments limit the target.")
    if not maximum:
        preview["limitations"].append("The requested target is already met or there is no admission headroom.")
        return preview, None
    group = "hub_pct" if code in cargo_orders.HUBS else "station_pct"
    if model.excluded or not all((fields["global_pct"], fields[group], config["overrides"].get(code, {}).get("origin_pct", 100))):
        preview["limitations"].append("The saved commercial participation settings exclude this station.")
        return preview, None

    routes = context["commercial_connectivity"](con, now)
    history = lanes.compute(con, now, include_otto=True, service_days=fields["history_days"])
    published = (cargo_supply.published_frequencies(con, now, fields["history_days"], routes=routes)
                 if schedule_operations.mode(con)["mode"] != "legacy" else {})
    network = cargo_supply.network(routes, recurring=cargo_supply.recurring_legs(history, published, now, fields))
    waiting = cargo_supply.waiting_by_sector(con)
    caps = {}

    def limit(route, code):
        key = id(route), code
        if key not in caps:
            caps[key] = context["stock_payload_limit"](route, code, con=con)
        return caps[key]

    def feasible(route):
        return any(cargo_orders.order_capacity(route, code, fleet, limit) > 0 for code in route["aircraft"])

    queue_load = cargo_supply.achievable_queue_load(network, fleet, limit, history, published, now, fields)
    strategic = inv.details["strategic"]["enabled"]
    if strategic:
        # The same strategic allocation without the recurring-rate or organic daily shortfall.
        plan = cargo_supply.strategic_plan(network, model, code, inv.occupied, waiting,
                                            config, fleet, maximum, (), (), feasible, queue_load=queue_load)
        choices = plan.choices
        budgets = {key: row["allocated_lbs_day"] for key, row in plan.report["distribution"].items()}
    else:
        choices = cargo_supply.tender_choices(
            network, model, code, history, inv.occupied, now, fleet, published, waiting, config, cargo_orders.HUBS,
            queue_load=queue_load, feasible=feasible)
    customers = {ref: schedule_planning.customer(con, ref)
                 for ref in {row[0].customer_ref for row in choices} if ref}
    choices = [row for row in choices if not row[0].customer_ref or customers[row[0].customer_ref]]
    by_region = defaultdict(list)
    for choice, frequency in zip(choices, cargo_supply.shared_frequencies(choices)):
        by_region[choice[1].destination.region].append((choice, frequency))
    if not strategic:
        pounds = {region: math.fsum(choice[2]*rate for choice, rate in candidates)
                  for region, candidates in by_region.items()}
        total = math.fsum(pounds.values())
        budgets = {region: maximum*weight/total for region, weight in pounds.items()} if total else {}
    preview["destination_lbs"] = {region: weight for region, weight in budgets.items() if weight > 0 and region in by_region}
    preview["eligible_destinations"] = len({row[0].final for row in choices})
    preview["limitations"].append("Whole-AWB fit, feasible lift, receiving warehouse pressure and lane queues limit fulfillment.")
    if not choices:
        preview["limitations"].append("No eligible commercial destinations have a feasible route.")
    elif math.fsum(preview["destination_lbs"].values()) < maximum -.01:
        preview["limitations"].append("Some saved regional allocations have no eligible market or usable connection.")
    return preview, (network, by_region, customers, limit, waiting, queue_load) if choices else None


def stock(con, context, config, settings, code, preview, plan, now, actor, nonce):
    before = preview["inventory"]
    after = before["physical_lbs"]
    totals = defaultdict(float)
    result = dict(awbs=0, lbs=0, regions={}, requested_lbs=preview["requested_lbs"],
                  maximum_additional_lbs=preview["maximum_additional_lbs"], reasons=list(preview["limitations"]))
    if plan:
        network, by_region, customers, limit, waiting, queue_load = plan
        fleet = context["FLEET"]
        operator = dict(id=cargo_orders.ORDER_PILOT, name="PAC Operations", rank="Dispatch")
        provenance = dict(operation=nonce, actor=actor, strategic=before["strategic"]["enabled"])
        randomizer = random.Random(nonce)
        deadline = time.monotonic()+STOCK_SECONDS
        budgets = preview["destination_lbs"]
        rejected = defaultdict(int)
        queued = defaultdict(float)
        tries = 0
        while tries < STOCK_ATTEMPTS and time.monotonic() < deadline:
            remaining = preview["maximum_additional_lbs"]-result["lbs"]
            eligible = [key for key in budgets if budgets[key]-totals[key] >= 1 and rejected[key] < 12]
            if remaining < 1 or not eligible:
                break
            region = min(eligible, key=lambda key: totals[key]/budgets[key])
            candidates = by_region[region]
            weights = []
            for (market, _, _, _), weight in candidates:
                lane = code, market.path[0]
                initial = waiting.get(lane, 0)
                old = cargo_supply.queue_pressure(market.first, initial, fleet, 0, config["fields"], queue_load=queue_load)
                new = cargo_supply.queue_pressure(market.first, initial+queued[lane], fleet, 0, config["fields"],
                                                  queue_load=queue_load)
                weights.append(weight * new/old)
            (market, demand, size, _), _ = randomizer.choices(candidates, weights)[0]
            cap = min(remaining, budgets[region]-totals[region])
            tries += 1

            def admit(shipment, units, onward):
                weight = shipment["weight_lbs"]
                if shipment.get("non_commercial") or weight <= 0 or weight > cap:
                    return False
                if not all(cargo_orders.can_load_order(leg, fleet, operator, now, shipment, units, limit)
                           for leg in market.legs):
                    return False
                queued[code, market.path[0]] += weight
                totals[region] += weight
                result["lbs"] += weight
                return True

            made, _ = cargo_orders.stock_tender(con, market, demand, min(size, cap), network, fleet, operator,
                                               randomizer, now, customers.get(market.customer_ref), admit,
                                               settings=settings, manual_stock=provenance, maximum_lbs=cap, payload_limit=limit)
            result["awbs"] += len(made)
            rejected[region] = 0 if made else rejected[region]+1
        if tries >= STOCK_ATTEMPTS or time.monotonic() >= deadline:
            result["reasons"].append("This operation reached its execution limit. Preview again to continue stocking.")
        if rejected and any(value >= 12 for value in rejected.values()):
            result["reasons"].append("Remaining allocations could not accept an eligible whole AWB.")
    result["regions"] = {region: pounds for region, pounds in totals.items() if pounds}
    after += result["lbs"]
    result["shortfall_lbs"] = max(0, preview["requested_lbs"]-after)
    result["after"] = warehouses.station_capacity(code, config, after, before["admission_used_lbs"]+result["lbs"],
                                                   unified=True)
    result["after"]["physical_awbs"] = before["physical_awbs"]+result["awbs"]
    return result


def clearing(inv, include_transfers):
    available = inv.local + (inv.transfer if include_transfers else [])
    selected = available[:CLEAR_LIMIT]
    removed = amounts(selected)
    before = inv.details
    remaining = before["physical_lbs"]-removed["lbs"]
    preview = dict(selected=removed, local=amounts([row for row in selected if row["origin"] == before["icao"]]),
                   transfer=amounts([row for row in selected if row["origin"] != before["icao"]]),
                   available=amounts(available), batch_limit=CLEAR_LIMIT, remaining_lbs=remaining,
                   remaining_occupancy_pct=100*remaining/before["capacity_lbs"])
    return preview, selected


def clear(con, config, preview, selected, now, code, actor, nonce, reason):
    for row in selected:
        details = dict(disposition="administrative", operation=nonce, reason=reason, previous_status=row["status"],
                       weight_lbs=row["gross_weight_lbs"], pieces=row["pieces"])
        if not cargo_orders.withdraw_order(con, row, now, actor, "ORDER_ADMIN_WITHDRAWN",
                                           f"admin-withdrawn:{row['id']}:{nonce}", details):
            raise InventoryChanged("A selected AWB changed. Request a fresh preview.")
    targets = preview["selected"]
    before = preview["inventory"]
    after = warehouses.station_capacity(code, config, preview["remaining_lbs"],
                                        before["admission_used_lbs"]-targets["lbs"], unified=True)
    after["physical_awbs"] = before["physical_awbs"]-targets["awbs"]
    return dict(**targets, after=after, protected=before["protected"], local=preview["local"], transfer=preview["transfer"],
                remaining_eligible_awbs=preview["available"]["awbs"]-targets["awbs"])


def register(app, context, base, read, private):
    signer = lambda: URLSafeTimedSerializer(app.secret_key, salt="pac-station-inventory-v1")

    @app.route(base + "/airport/<code>/inventory", methods=("GET", "POST"))
    def cargo_station_inventory(code):
        if request.method == "POST" and (
            not auth.same_origin_browser_request(app) or not session.get("hoppie_csrf_scope")
            or request.headers.get("X-Cargo-Confirmation") != session["hoppie_csrf_scope"]
        ):
            return jsonify(error="Reload Cargo Demand Management to confirm station inventory changes."), 403
        if code not in context["AIRPORTS"]:
            return jsonify(error="Choose a catalogue airport."), 404
        data = {}
        if request.method == "POST":
            if (request.content_length or 0) > 8192:
                return jsonify(error="The station inventory request is too large."), 400
            data = request.get_json(silent=True)
            if not isinstance(data, dict):
                return jsonify(error="Supply a station inventory request."), 400
        executing = "preview" in data
        if not WORK.acquire(blocking=False):
            return jsonify(error="Another station inventory request is in progress. Try again."), 409
        try:
            with closing(context["db"]()) as con, con:
                con.execute("PRAGMA busy_timeout=700")
                deadline = time.monotonic()+REQUEST_SECONDS
                con.set_progress_handler(lambda: time.monotonic() > deadline, 5000)
                con.execute("BEGIN IMMEDIATE" if executing else "BEGIN")
                pilot = auth.session_pilot(con)
                if not auth.scheduling_administrator(con, pilot):
                    return jsonify(error="CEO or Site Administrator authority is required."), 403
                st, _, (config, revision, _) = read(con)
                if not cargo_orders.enabled(st):
                    return jsonify(error="Station inventory management requires Unified Persistent Cargo."), 409

                now = time.time()
                airborne = context["cargo_airborne_shipments"](con, now)
                actor = pilot["id"]
                flags = [commodity_catalog.enabled(st), cargo_tariffs.enabled(st), cargo_supply.availability_enabled(st),
                         schedule_operations.mode(con)["mode"]]
                if executing:
                    if set(data) != {"preview", "confirmed", "reason"} or data["confirmed"] is not True:
                        raise ValueError("Confirm the reviewed inventory operation and supply a reason.")
                    reason = staff_roles.text(data["reason"], 240, "Administrative reason")
                    if not reason:
                        raise ValueError("Enter an administrative reason.")
                    try:
                        token = signer().loads(data["preview"], max_age=PREVIEW_SECONDS)
                    except (BadData, TypeError, ValueError) as exc:
                        raise InventoryChanged("The preview expired or is invalid. Request a fresh preview.") from exc
                    if token["actor"] != actor or token["code"] != code:
                        return jsonify(error="This preview belongs to another administrator or airport."), 403
                    receipt = con.execute("""SELECT after_state FROM staff_role_audit
                        WHERE action=? AND role_id=? AND audit_id>?
                        AND json_extract(after_state,'$.operation')=?""",
                        (AUDIT_ACTION, AUDIT_ROLE, token["audit_floor"], token["nonce"])).fetchone()
                    if receipt:
                        return jsonify(json.loads(receipt["after_state"]) | {"replayed": True}), 200, private
                    action = token["request"]
                elif request.method == "POST":
                    action = parameters(data)
                else:
                    inv = inspect(con, config, code, now, human_airborne=airborne)
                    return jsonify(inv.details | custody_view(con, code, now, airborne, inv.rows)), 200, private

                inv = inspect(con, config, code, now, human_airborne=airborne)
                if action["action"] == "stock":
                    preview, plan = plan_stock(con, context, config, inv, action, now)
                else:
                    preview, plan = clearing(inv, action["include_transfers"])
                preview["inventory"] = inv.details
                # Identities protect a clearing batch even if new cargo has the same aggregate weight.
                comparable = {key: value for key, value in preview.items() if key != "destination_lbs"}
                if action["action"] == "stock":
                    comparable["markets"] = [([leg["id"] for leg in market.legs], market.final, market.customer_ref)
                                             for choices in (plan[1].values() if plan else ())
                                             for (market, _, _, _), _ in choices]
                signature = fingerprint([revision, flags, inv.identity, comparable])
                if not executing:
                    signed = signer().dumps(dict(actor=actor, code=code, request=action, signature=signature,
                                                nonce=uuid4().hex, audit_floor=con.execute(
                                                    "SELECT COALESCE(MAX(audit_id),0) FROM staff_role_audit").fetchone()[0]))
                    return jsonify(preview=preview, token=signed), 200, private
                if signature != token["signature"]:
                    raise InventoryChanged("The inventory, route options or saved settings changed. Request a fresh preview.")
                nonce = token["nonce"]
                if action["action"] == "stock":
                    result = stock(con, context, config, st, code, preview, plan, now, actor, nonce)
                else:
                    result = clear(con, config, preview, plan, now, code, actor, nonce, reason)
                response = dict(icao=code, operation=nonce, reason=reason, request=action, result=result)
                staff_roles.audit(con, actor, AUDIT_ACTION, AUDIT_ROLE, inv.details, response)
                return jsonify(response), 200, private
        except InventoryChanged as error:
            return jsonify(error=str(error)), 409
        except ValueError as error:
            return jsonify(error=str(error)), 400
        except sqlite3.OperationalError as error:
            if (error.sqlite_errorcode & 255) not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED, sqlite3.SQLITE_INTERRUPT):
                raise
            return jsonify(error="Station inventory is temporarily unavailable. Retry the same confirmation or refresh the preview."), 503
        finally:
            WORK.release()
