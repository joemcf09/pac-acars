"""Staff-directed scheduled cargo flights, using one durable execution path."""

from contextlib import closing
import json
import math
import sqlite3
import time
from datetime import datetime, timezone
from hashlib import sha256
from types import SimpleNamespace
from uuid import uuid4

from flask import jsonify, request, session

import aircraft_fuel
import aircraft_performance
import acmi_fleet
import aircraft_turnaround
import auth
import cargo_manifest
import cargo_management
import cargo_network
import cargo_departures
import cargo_orders
import cargo_revenue
import company
import dispatch
import economics
import otto_cargo
import otto_history
import otto_load
import otto_navigation
import otto_planning
import otto_queue
import otto_positioning as positioning
import fleet_locations
from otto_state import ACTIVE, HISTORY_TIME, LIVE, LIVE_GROUND
import schedule_basic
import schedule_rotations
import schedule_calendar
import schedule_operations as dated
import scheduled_aircraft
import schedules
import soc_positioning_numbers
from staff_capabilities import OTTO_DISPATCH, OTTO_EXPEDITE, OTTO_POLICY_PATH, OTTO_TURNAROUND, OTTO_VIEW
import staff_roles
import va
import maintenance as mx
import maintenance_planning
import volume
import warehouses

BATCH = 24
MAX_ATTEMPTS = 6


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def policy(con):
    return dict(con.execute("SELECT enabled,maximum,revision FROM otto_policy WHERE id=1").fetchone())



def commitment_count(con):
    return con.execute(f"SELECT COUNT(*) FROM otto_flights WHERE {ACTIVE}").fetchone()[0]

def audit(con, flight_id, actor, event, occurred, processed, detail=None):
    con.execute("""INSERT INTO otto_audit(flight_id,actor,event,occurred_at,processed_at,detail)
        VALUES (?,?,?,?,?,?)""", (flight_id, actor, event, occurred, processed, encode(detail or {})))


def bounded_text(value, label, limit):
    if not isinstance(value, str) or not value.strip() or len(value) > limit or not value.isprintable():
        raise ValueError(f"Enter a valid {label}.")
    return value.strip()


def airport_zones(con, codes):
    overrides = schedules.zone_map(con, overrides_only=True)
    catalogue = schedule_calendar.catalogue_zones()
    return {code: overrides.get(code) or catalogue.get(code) for code in set(codes)}


def itinerary_zones(con, sectors):
    return airport_zones(con, (leg[key] for leg in sectors for key in ("origin", "destination")))


def legacy_time(value, now):
    if value is None or value == "":
        return None
    try:
        if not isinstance(value, str):
            raise ValueError()
        departure = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if departure.utcoffset() != timezone.utc.utcoffset(departure):
            raise ValueError()
        timestamp = departure.timestamp()
    except (ValueError, OverflowError, OSError) as exc:
        raise ValueError("Enter the planned departure as a UTC date and time.") from exc
    if timestamp < now:
        raise ValueError("Choose immediate departure or a future UTC departure.")
    return timestamp


def source(con, body, context, now, rules):
    network = dated.mode(con)["mode"]
    if body.get("network") != network:
        raise ValueError("The scheduled booking mode changed. Refresh the dispatch.")
    source_id = bounded_text(body.get("source_id"), "schedule identifier", 128)
    review_at = context.get("otto_requested_at", now)
    if network == "legacy":
        mission = context["ROUTES"].get(source_id)
        if not dated.ordinary_route(mission):
            raise ValueError("Choose an existing ordinary scheduled route.")
        dated.require_mode(con, mission, mission)
        if con.execute("""SELECT 1 FROM bookings WHERE CASE WHEN json_valid(data)
            THEN json_extract(data,'$.mission.id')=? AND json_extract(data,'$.mission.category')='Scheduled'
            END LIMIT 1""", (source_id,)).fetchone():
            raise ValueError("A human booking holds this scheduled service.")
        planned = legacy_time(body.get("departure"), review_at)
        return network, source_id, mission, planned, None, source_id
    if source_id.startswith(schedule_basic.PREFIX):
        planned = legacy_time(body.get("departure"), review_at)
        row = schedule_basic.find(con, source_id, planned if planned is not None else now)
        mission = basic_dispatch_mission(row, context, context["schedule_fleet"]()) if row else None
        current = schedule_basic.find(con, source_id, now)
        if not mission or not current or current["rev"] != row["rev"]:
            raise ValueError("Choose an active Basic service with a valid release date.")
        if schedule_rotations.covering(con, row["service"], 1, schedules.today(planned if planned is not None else now).isoformat(),
                                       context["schedule_fleet"]()):
            raise ValueError("This Basic service is reserved for an operational SOC rotation.")
        return network, source_id, mission, planned, None, mission["soc_basic"]["number"]
    if body.get("departure") not in (None, ""):
        raise ValueError("Dated SOC releases use the published departure time.")
    row = dated.find(con, source_id, now, dated.policy(rules))
    if not row or row["contract_id"]:
        raise ValueError("Choose an eligible, unclaimed ordinary SOC departure.")
    if schedule_rotations.covering(con, row["service"], row["leg"], row["service_day"], context["schedule_fleet"]()):
        raise ValueError("This dated departure is reserved for an operational SOC rotation.")
    mission = advanced_dispatch_mission(row, context, context["schedule_fleet"]())
    if not mission:
        raise ValueError("This published sector has an airport missing from the PAC catalogue.")
    return network, source_id, mission, row["dep"], row["arr"], mission["soc"]["number"]


def basic_dispatch_mission(row, context, fleet):
    return context["basic_mission"](row, fleet, resolve_equipment=False)


def advanced_dispatch_mission(row, context, fleet):
    return context["dated_mission"](row, fleet, demand_context=None, resolve_equipment=False)


def aircraft(con, mission, registration, context, rules, now, departure=None):
    frame = con.execute("SELECT * FROM airframes WHERE reg=?", (registration,)).fetchone()
    if (not frame or not frame["asset_id"] or frame["location"] != mission["origin"]["icao"]
            or frame["status"] != "Available"):
        raise ValueError("Choose an available company aircraft at the departure airport.")
    fleet = context["schedule_fleet"]()
    estimate = scheduled_aircraft.estimator(context, fleet)
    problem = (scheduled_aircraft.commitment_problem(con, frame, now, rotation=(mission.get("soc_rotation") or {}).get("id"),
                                                      departure=departure) or
               scheduled_aircraft.operating_problem(dict(frame), mission, context, rules, estimate, fleet=fleet, con=con,
                                                    now=now, departure=departure))
    if problem:
        raise ValueError(problem)
    return frame


def flight_plan(con, frame, mission, network, context, rules, now, ofp=None, projected_fuel=None, *, nav=None, departure=None):
    code = frame["type"]
    profile = context["FLEET"][code]
    if ofp:
        otto_planning.check_weights(ofp, code, profile, ofp["payload_lbs"])
    # A new reader can wait on a pending writer that is blocked by this snapshot.
    fitted = context["fit_mission"](mission, code, rules=rules, wet_lease=frame["ownership"] == "wet_lease", con=con)
    if ofp:
        plan = dict(fuel=ofp["fuel"], distance=ofp["distance_nm"])
    else:
        routing = {"route_distance": nav["distance_nm"]} if nav and (nav["method"] == "preferred" or len(nav["points"]) > 2) else {}
        plan = context["plan_estimate"](fitted, code, con=con, **routing)
    fuel = plan["fuel"]
    if ofp and (network != positioning.MODE or fitted["category"] != "Ferry") and fuel["reserve"] <= 0:
        raise ValueError("The OFP must include reserve fuel for the selected aircraft.")
    capacity = profile.get("usable_fuel_lbs")
    reserve = fuel["reserve"] if ofp else fuel["final_reserve"]
    if problem := aircraft_performance.fuel_problem(profile, fuel["block"], fuel["trip"], fuel["taxi"], reserve, tolerance=2 if ofp else 0):
        raise ValueError(problem)
    block = fuel["est_block_min"]
    if not block or (not ofp and block <= 25):
        raise ValueError("The planned block time cannot accommodate the PAC taxi and airborne estimate.")
    if network != positioning.MODE:
        problem = va.booking_airframe_problem(dict(frame), dict(fitted, target_block_min=block),
                                              code, frame["reg"], rules, con=con, now=now, departure=departure)
        if problem:
            raise ValueError(problem)
    fuel_inputs = dict(block_fuel_lbs=fuel["block"], taxi_fuel_lbs=fuel["taxi"], trip_fuel_lbs=fuel["trip"])
    empty = dict(fitted, payload_lbs=0)
    empty.pop("volume_cap", None)
    dry_weight = ofp["zfw_lbs"] - ofp["payload_lbs"] if ofp else None
    room = context["transfer_room"](empty, code, fuel_inputs, pilot_id="", require_empty_fit=True,
                                    dry_weight_lbs=dry_weight, con=con)
    if ofp:
        room = min(room, *(int(ofp["payload_lbs"] + limit - value)
                           for _, value, limit in aircraft_performance.ofp_weights(ofp, code, profile)))
    fob, reason = aircraft_fuel.retained_inventory(con, frame, fitted["origin"]["icao"], capacity, now)
    if projected_fuel is not None:
        fob, reason = projected_fuel, "Projected fuel remaining from the preceding sector"
    if fob is not None and fob > fuel["block"]:
        raise ValueError("Existing fuel exceeds planned ramp fuel. Resolve the fuel load before releasing.")
    return profile, fitted, plan, block, room, fob, reason


def scheduled_cargo_offer(context, mission, rules):
    unified = "automatic_cargo" in context and cargo_orders.enabled(rules) and cargo_orders.scheduled(mission)
    return (cargo_orders.empty_offer(mission) if unified else mission), unified


def selected_cargo(con, body, context, now, origin, destination, mode, *, mission=None):
    cargo_scope = otto_cargo.scope(body) if context.get("otto_cargo_consolidation") else otto_cargo.ROUTE_COMPATIBLE
    ids = body.get("cargo_ids", [])
    if mode == "positioning":
        if ids != []:
            raise ValueError("Empty positioning cannot carry cargo.")
        return [], 0
    if mode != "commercial":
        raise ValueError("Choose commercial cargo or empty positioning.")
    cargo_network.validate_transfer_ids(ids)
    if not ids and mission is None:
        raise ValueError("Select at least one shipment or explicitly choose empty positioning.")
    selected = otto_cargo.shipments(con, origin, destination, context["scheduled_connectivity"](con), now,
                                    cargo_scope, shipment_ids=ids, mission=mission)
    payload = cargo_manifest.total(item["gross_weight_lbs"] for item in selected)
    if not math.isfinite(payload):
        raise ValueError("The selected cargo has an invalid payload.")
    return selected, payload


def allocate_cargo(con, context, mission, code, room, rules, now, *, arrival_at):
    origin, destination = mission["origin"]["icao"], mission["destination"]["icao"]
    routes = context["scheduled_connectivity"](con)
    available = {item["id"]: item for item in otto_cargo.shipments(
        con, origin, destination, routes, now, otto_cargo.ROUTE_COMPATIBLE, mission=mission)}
    candidates = [dict(available[item["id"]], claimed_by_me=item["claimed_by_me"],
                       commercial_uld=item.get("commercial_uld"))
                  for item in cargo_network.transfer_options(
                      con, origin, destination, routes, now=now, mission=mission, release_fields=True)
                  if item["id"] in available]
    usable = volume.effective_capacity_m3(context["FLEET"][code])
    suggested = context["automatic_cargo"](con, mission, code, room=room, now=now, eligible=candidates,
        max_shipments=cargo_network.TRANSFER_LIMIT, arrival_at=arrival_at,
        check_manifest=(lambda manifest: otto_load.cube(manifest, usable, True)) if usable and volume.enabled(rules) else None)
    return suggested, candidates


def release_inputs(con, body, context, now, *, measure=True):
    rules = context["settings"]()
    network, source_id, mission, planned, scheduled_in, number = source(con, body, context, now, rules)
    mission, unified = scheduled_cargo_offer(context, mission, rules)
    reg = bounded_text(body.get("registration"), "aircraft registration", 24).upper()
    frame = aircraft(con, mission, reg, context, rules, now, planned)
    mode = body.get("loading_mode", "commercial")

    if mode == "positioning" and body.get("confirm_empty") is not True:
        raise ValueError("Explicitly confirm empty positioning with zero selected cargo.")
    origin, destination = mission["origin"]["icao"], mission["destination"]["icao"]
    rules_mission = mission if unified else None
    auto = unified and mode == "commercial" and body.get("cargo_ids") is None
    eligible = []
    nav = fitted_plan = None
    if auto:
        departure = max(now, planned or now)
        nav = (navigation(con, frame, mission, body, context, at=departure)
               if body.get("planning_method") != "simbrief" else None)
        fitted_plan = flight_plan(con, frame, mission, network, context, rules, now, nav=nav, departure=departure)
        _, _, _, block, room, _, _ = fitted_plan
        selected, eligible = allocate_cargo(con, context, mission, frame["type"], room, rules, now,
                                            arrival_at=departure + block * 60)
        payload = cargo_manifest.total(item["gross_weight_lbs"] for item in selected)
    else:
        selected, payload = selected_cargo(con, body, context, now, origin, destination, mode, mission=rules_mission)
        if measure and mode == "commercial":
            scope = otto_cargo.scope(body) if context.get("otto_cargo_consolidation") else otto_cargo.ROUTE_COMPATIBLE
            eligible = otto_cargo.shipments(con, origin, destination, context["scheduled_connectivity"](con),
                                           now, scope, mission=rules_mission)
    schedule = dict(network=network, id=source_id, out=planned, in_at=scheduled_in)
    return SimpleNamespace(rules=rules, mission=mission, frame=frame, selected=selected, auto=auto,
                           eligible_lbs=cargo_manifest.total(item["gross_weight_lbs"] for item in eligible),
                           eligible_awbs=len(eligible), versions=otto_cargo.versions(selected),
                           payload=payload, mode=mode, schedule=schedule, number=number,
                           automatic_nav=nav, automatic_plan=fitted_plan)


def plan_inputs(release, actor):
    return dict(schedule=release.schedule, aircraft=release.frame["asset_id"],
                registration=release.frame["reg"], aircraft_type=release.frame["type"], cargo=release.versions, actor=actor,
                loading_mode=release.mode, flight_number=release.number)


def assess_plan(context, release, ofp, actor, *, now, con=None, departure=None, arrival=None):
    route = dict(ofp or {}, route_points=ofp["points"] if ofp else None)
    departure = max(now, departure or release.schedule["out"] or now)
    if arrival is None:
        duration = (ofp or {}).get("block_seconds")
        arrival = departure + duration if duration else release.schedule.get("in_at")
    assessment = context["flight_zone"](release.mission, route, at=departure, end_at=arrival, con=con)
    if not assessment:
        return None, None
    if assessment["level"] == "restricted":
        raise otto_planning.AirspaceError(assessment)
    assessment = dict(assessment)
    assessment["text"] = "Caution area (" + ", ".join(zone["name"] for zone in assessment["zones"]) + ")."
    confirmation = sha256(encode([assessment, plan_inputs(release, actor), ofp]).encode()).hexdigest()
    return assessment, confirmation


def prepare(con, body, context, now, actor):
    if body.get("network") == positioning.MODE:
        return prepare_positioning(con, body, context, now, actor)
    return prepare_release(con, body, context, now, actor, release_inputs(con, body, context, now))


def navigation(con, frame, mission, body, context, *, at=None):
    profile = context["FLEET"][frame["type"]]

    def feasible(route):
        estimates = context["plan_estimate"](mission, frame["type"], con=con, route_distance=route["distance_nm"])
        fuel = estimates["fuel"]
        return not aircraft_performance.fuel_problem(profile, fuel["block"], fuel["trip"], fuel["taxi"], fuel["final_reserve"])

    return otto_navigation.plan(con, context, mission, frame["type"], body, feasible, at=at)


def packing_booking(release, mission, now):
    frame = release.frame
    network, source_id = release.schedule["network"], release.schedule["id"]
    selection = ",".join(item["id"] for item in release.selected)
    return dict(mission=dict(mission, payload_lbs=0), aircraft=frame["type"], airframe=frame["reg"],
                asset_id=frame["asset_id"], flight_number=release.number, requested_at=now, ofp=None,
                manifest_seed=f"OTTO:{network}:{source_id}:{frame['reg']}:{selection}")


def prepare_release(con, body, context, now, actor, release, projected_fuel=None, previous_quotes=(), *,
                    nav=None, fitted_plan=None, approved_caution=None, load_only=False, departure=None):
    rules, mission, frame = release.rules, release.mission, release.frame
    network, source_id = release.schedule["network"], release.schedule["id"]
    reg, code = frame["reg"], frame["type"]
    mode, selected, payload = release.mode, release.selected, release.payload
    method = body.get("planning_method", "estimated")
    ofp = otto_planning.bound_plan(body.get("plan_token"), plan_inputs(release, actor)) if method == "simbrief" else None
    if method == "simbrief" and not ofp:
        raise ValueError("Import and validate a SimBrief OFP before dispatch.")
    departure = max(now, departure or release.schedule["out"] or now)
    if ofp:
        otto_planning.check_timing(ofp["generated"], ofp["scheduled_departure"], release.schedule["out"], now)
    elif nav is None:
        if (projected_fuel is None and getattr(release, "automatic_nav", None) is not None
                and departure == max(now, release.schedule["out"] or now)):
            nav, fitted_plan = release.automatic_nav, fitted_plan or release.automatic_plan
        else:
            nav = navigation(con, frame, mission, body, context, at=departure)
    frame_profile, mission, plan, block_min, room, fob, fuel_reason = fitted_plan or flight_plan(
        con, frame, mission, network, context, rules, now, ofp, projected_fuel, nav=nav, departure=departure)
    arrival = departure + (ofp["block_seconds"] if ofp else block_min * 60)
    assessment, caution = assess_plan(context, release, ofp or nav, actor, now=now, con=con,
                                     departure=departure, arrival=arrival)
    if caution and not load_only and body.get("zone_ack") != caution and approved_caution != assessment["zones"]:
        raise otto_planning.AirspaceError(assessment, caution)
    if network == positioning.MODE:
        positioning.check_maintenance(con, frame, mission["destination"], block_min, context, now)
    fuel, distance = plan["fuel"], plan["distance"]
    ownership = frame["ownership"]
    wet_lease = ownership == "wet_lease"
    flight_min = ofp["airborne_seconds"]/60 if ofp else block_min - 25
    capacity = frame_profile["usable_fuel_lbs"]
    empty_mission = dict(mission, payload_lbs=0)
    empty_mission.pop("volume_cap", None)
    booking = packing_booking(release, empty_mission, now)
    manifest, occupied, usable = otto_load.pack(context, booking, selected, payload, room, frame_profile, rules)
    packed_payload = manifest["weights"]["payload_lbs"]
    if ofp and mode == "commercial" and abs(ofp["payload_lbs"] - packed_payload) > 2:
        raise ValueError("The SimBrief payload must match the loaded payload including ULD equipment.")
    booking["dispatch"] = manifest
    if mode == "commercial":
        booking["otto_cargo_routing"] = {item["id"]: item["routing"] for item in selected}
    dry_weight = None if ofp else (context["learned_dow"](code, "", con=con) or {}).get("dow")
    if load_only:
        return dict(booking=booking, room_lbs=room, volume_m3=occupied, available_volume_m3=usable,
                    loadsheet_figures=otto_load.figures(booking, fuel, block_min, context["FLEET"], dry_weight, ofp),
                    schedule={**release.schedule, "in": None}, ofp=ofp, fuel=fuel,
                    report=dict(block_min=block_min, flight_min=flight_min,
                                fuel_used_lbs=round(fuel["trip"] + fuel["taxi"])))
    if mode == "positioning":
        booking["mission"] = dict(mission, category="Ferry", payload_lbs=0)
    elif network == positioning.MODE:
        booking["mission"] = dict(mission, payload_lbs=payload)
    else:
        booking["mission"] = mission
    booking["operating_terms"] = context["fleet_operating_terms"](con, code, frame_profile, dict(frame))
    quote_rules = context["economic_rules"](rules)
    lane_distance = cargo_network.station_distance(mission["origin"]["icao"], mission["destination"]["icao"])
    booking.update(economics.booking_freight_terms(
        booking["mission"], code, context["FLEET"], quote_rules, lane_distance, wet_lease=wet_lease))
    if mode == "commercial":
        booking["cargo_accounting_version"] = cargo_revenue.VERSION
        cargo_network.prepare_rotation_routing(booking)
        if previous_quotes:
            booking["cargo_commercial"] = previous_quotes[-1]["booking"]["cargo_commercial"]
        context["prepare_cargo_commercial"](con, booking)
        if previous_quotes:
            coverage = {}
            for quote in previous_quotes:
                for item in quote["estimates"]["cargo_revenue"]["items"]:
                    coverage.setdefault(item["shipment_id"], []).append((item["start"], item["end"]))
            for line in booking["cargo_commercial"]["lines"]:
                if line["id"] in coverage:
                    line["coverage"] = sorted([*line["coverage"], *coverage[line["id"]]])
    burn = round(fuel["trip"] + fuel["taxi"])
    report = dict(dep=mission["origin"]["icao"], arr=mission["destination"]["icao"], status="Delivered",
                  block_min=block_min, flight_min=flight_min, fuel_used_lbs=burn, payload_lbs=payload)
    estimate = economics.flight_economics(report, booking, context["FLEET"], quote_rules, distance)
    # The financial calculation and model inputs are retained with the release. The fuel inventory
    # settlement reuses its human-flight service at arrival with the modeled OUT/IN observation.
    inventory = rules.get(aircraft_fuel.ACCOUNTING_SETTING) is True
    if nav:
        nav = dict(nav, distance_nm=distance, taxi_out=15*60, airborne_seconds=flight_min*60)
    detail = dict(booking=booking, report=report, estimates=estimate, fuel=fuel, inventory=inventory,
                  loading_mode=mode, volume_m3=occupied if volume.enabled(rules) else None,
                  available_volume_m3=usable if volume.enabled(rules) else None,
                  onboard_fuel_lbs=fob, fuel_reason=fuel_reason, uplift_lbs=fuel["block"]-fob if fob is not None else None,
                  capacity=capacity, schedule={"network": network, "id": source_id,
                                               "out": release.schedule["out"], "in": None,
                                               "published_in": release.schedule["in_at"]},
                  ofp=ofp, nav_plan=nav, zone_ack={"assessment": assessment, "by": actor} if caution else None,
                  distance_nm=distance, room_lbs=room, cargo=release.versions, asset_update=frame["updated"],
                  fuel_update=frame["fuel_updated_at"])
    # Ignore uncommitted preview timestamps while binding review to planning and source versions.
    review = {**detail, "booking": {key: value for key, value in booking.items()
                                    if key not in ("requested_at", "dispatch")}}
    review["positions"] = manifest["positions"]
    detail["review"] = sha256(encode(review).encode()).hexdigest()
    detail["loadsheet_figures"] = otto_load.figures(booking, fuel, block_min, context["FLEET"], dry_weight, ofp)
    detail["loadsheet_figures"].update(volume_m3=occupied, available_volume_m3=usable)
    detail["range_advisory"] = aircraft_performance.range_advisory(frame_profile, distance)
    if hasattr(release, "eligible_lbs"):
        detail["payload_reconciliation"] = dict(achievable_lbs=room, eligible_lbs=release.eligible_lbs,
            eligible_awbs=release.eligible_awbs, reserved_lbs=payload, reserved_awbs=len(selected),
            through_lbs=0, new_lbs=payload, unused_lbs=room-payload, weight_pct=round(100*payload/room, 1) if room else None,
            volume_pct=round(100*occupied/usable, 1) if occupied is not None and usable else None,
            constraint=("empty positioning" if mode == "positioning" else "manual selection" if not release.auto else
                        "eligible supply" if release.eligible_lbs == payload else "whole-AWB weight, cube, or loading positions"))
    return detail


def positioning_release(context, route, frame, profile, rules, index, mode, selected):
    sector = route["sectors"][index]
    origin = positioning.airport(context, sector["origin"], profile)
    destination = positioning.airport(context, sector["destination"], profile)
    number = sector["flight_number"]
    active = [item for item in selected if item["unload_sector"] >= index]
    cargo = mode == "commercial" and bool(active)
    for i, item in enumerate(active):
        routing = dict(item["routing"], technical_stop=item["unload_sector"] != index, itinerary_origin=route["origin"])
        active[i] = dict(item, routing=routing)
    mission = positioning.mission(origin, destination, frame["type"], number, commercial=cargo)
    # The existing multi-sector itinerary has separate custody and load plans.
    if cargo and len(route["sectors"]) == 1 and cargo_orders.enabled(rules):
        mission = cargo_orders.empty_offer(mission)
    schedule = dict(network=positioning.MODE, id=positioning.PREFIX + route["id"], sector=index,
                    out=sector["planned_out"] if index or route["departure"] is not None else None, in_at=None)
    return SimpleNamespace(rules=rules, mission=mission, frame=frame, selected=active,
                           versions=otto_cargo.versions(active), payload=cargo_manifest.total(item["gross_weight_lbs"] for item in active),
                           mode="commercial" if cargo else "positioning", schedule=schedule,
                           number=number, filing_number=sector["filing_number"])


def itinerary_cargo(con, body, context, now, route):
    mode = body.get("loading_mode", "positioning")
    selected, _ = selected_cargo(con, body, context, now, route["origin"], route["destination"], mode)
    if (route.get("loading_mode", "positioning") != mode
            or route.get("cargo_versions", []) != otto_cargo.versions(selected)):
        raise ValueError("The itinerary's loading mode or selected cargo changed. Plan the route again.")
    unloading = body.get("cargo_unloads", {})
    final_sector = len(route["sectors"]) - 1
    if not isinstance(unloading, dict) or not unloading.keys() <= {item["id"] for item in selected}:
        raise ValueError("Assign unloading only for selected AWBs.")
    if any(type(index) is not int or not 0 <= index < final_sector for index in unloading.values()):
        raise ValueError("Choose a listed intermediate stop for unloading.")
    routes = context["scheduled_connectivity"](con) if unloading else ()
    classifiers = {}
    for item in selected:
        index = unloading.get(item["id"], final_sector)
        station = route["sectors"][index]["destination"]
        if index != final_sector:
            if station not in classifiers:
                classifiers[station] = otto_cargo.classifier(routes, route["origin"], station)
            routing = otto_cargo.classification(routes, route["origin"], station, item["destination"],
                                                item["data"], classify=classifiers[station],
                                                allow_partner=not bool(item["data"].get("interline")))
            if not routing["route_compatible"] and otto_cargo.scope(body) == otto_cargo.ROUTE_COMPATIBLE:
                raise ValueError("Choose all available cargo for this intermediate unloading plan.")
        else:
            routing = item["routing"]
        item.update(unload_sector=index, truck=routing["classification"] == "ground",
                    routing=dict(routing, unload_station=station))
    return mode, selected


def prepare_positioning(con, body, context, now, actor, *, load_only=False):
    if not load_only and body.get("loading_mode", "positioning") == "positioning" and body.get("confirm_empty") is not True:
        raise ValueError("Explicitly confirm empty positioning with zero selected cargo.")
    route, frame, profile, rules = positioning.route_for(con, body.get("route_token"), actor, context, now)
    mode, selected = itinerary_cargo(con, body, context, now, route)
    method = body.get("planning_method", "estimated")
    methods,routings = body.get("sector_methods",{}),body.get("sector_routings",{})
    if (not isinstance(methods,dict) or not isinstance(routings,dict)
            or not (set(methods) | set(routings)) <= {str(i) for i in range(len(route["sectors"]))}
            or any(value not in ("estimated","preferred","simbrief") for value in methods.values())):
        raise ValueError("Choose eligible flight planning methods by sector.")
    plans = body.get("plan_tokens", {})
    acks = body.get("zone_acks", {})
    if not isinstance(plans, dict) or not isinstance(acks, dict):
        raise ValueError("Supply sector plans and acknowledgements by sector.")
    turn_config = aircraft_turnaround.policy(con, context["FLEET"])
    details, sectors, residual = [], [], None
    current = frame
    out = route["departure"] if route["departure"] is not None else route["sectors"][0]["planned_out"]
    for index, sector in enumerate(route["sectors"]):
        release = positioning_release(context, route, current, profile, rules, index, mode, selected)
        selected_method = methods.get(str(index), method)
        requires_ofp = sector.get("requires_ofp")
        if selected_method != "simbrief" and requires_ofp:
            raise ValueError("Validate a SimBrief OFP before releasing this draft sector.")
        token = plans.get(str(index))
        estimate_ofp_fuel = load_only and selected_method == "simbrief" and not token and not requires_ofp
        inputs = dict(planning_method="estimated" if estimate_ofp_fuel else selected_method,
                      preferred_route=routings.get(str(index)), plan_token=token, zone_ack=acks.get(str(index)))
        try:
            detail = prepare_release(con, inputs, context, now, actor, release, residual,
                                     previous_quotes=details if release.selected else (), load_only=load_only, departure=out)
        except otto_planning.AirspaceError as exc:
            exc.sector = index
            raise
        arrival = planned_arrival(detail, out)
        detail["schedule"]["out"] = out if index or route["departure"] is not None else None
        report = detail["report"]
        if load_only:
            sectors.append(dict(origin=sector["origin"], destination=sector["destination"], loadsheet=otto_load.view(detail),
                                ofp_validated=detail["ofp"] is not None, estimated_ofp_fuel=estimate_ofp_fuel))
        else:
            quote = projection(detail)
            sectors.append(dict(flight_number=sector["flight_number"], origin=sector["origin"], destination=sector["destination"],
                                planned_out=out, planned_in=arrival, block_min=report["block_min"],
                                cost=detail["estimates"]["total_cost"], revenue=detail["estimates"]["revenue"],
                                finance=quote["finance"], unresolved_awbs=quote["unresolved_awbs"], deferred_awbs=quote["deferred_awbs"],
                                loading_mode=release.mode, payload_lbs=release.payload,
                                shipments=quote["shipments"], unresolved_lbs=quote["unresolved_lbs"],
                                fuel_used_lbs=report["fuel_used_lbs"],
                                block_fuel_lbs=detail["fuel"]["block"], uplift_lbs=detail.get("uplift_lbs")))
        details.append(detail)
        residual = detail["fuel"]["block"] - report["fuel_used_lbs"]
        positioning.check_maintenance(con, current, release.mission["destination"], report["block_min"], context, out)
        current = positioning.project_airframe(con, current, sector["destination"], report["flight_min"], arrival, context)
        if index + 1 < len(route["sectors"]) and current["status"] != "Available":
            raise ValueError(f"The aircraft would require maintenance at {sector['destination']} before the next sector.")
        profile_kind = "commercial" if any(item["unload_sector"] == index for item in selected) else "technical"
        ground = aircraft_turnaround.minutes(turn_config, frame["type"], profile_kind) * 60
        out = arrival + max(positioning.TURN_SECONDS, ground)
    if load_only:
        return dict(sectors=sectors)
    summary = dict(id=route["id"], origin=route["origin"], destination=route["destination"], loading_mode=mode,
                   sectors=sectors, cost=sum(s["cost"] for s in sectors), revenue=sum(s["revenue"] for s in sectors),
                   block_min=sum(s["block_min"] for s in sectors),
                   stops=route["stop_policy"]["stops"])
    summary["finance"] = economics.combined_expense_view([s["finance"] for s in sectors], summary["block_min"])
    if route.get("ferry_offer"):
        summary["ferry_offer"] = route["ferry_offer"]
    for index, detail in enumerate(details):
        detail["positioning"] = {**summary, "sequence": index + 1}
    first, *remaining = details
    first["remaining"] = remaining
    first["review"] = sha256(encode([summary, [d["review"] for d in details]]).encode()).hexdigest()
    for sector, detail in zip(sectors, details):
        sector["range_advisory"] = detail["range_advisory"]
        sector["ofp_validated"] = detail["ofp"] is not None
        sector["planning_method"] = "simbrief" if detail["ofp"] else (detail.get("nav_plan") or {}).get("method","estimated")
        nav = detail.get("nav_plan")
        if nav:
            sector["preferred_routing"] = {key:nav[key] for key in ("identity","name","distance_nm","navigation_cycle") if key in nav}
    return first


def planned_arrival(detail, out):
    ofp = detail.get("ofp")
    if ofp:
        return out + ofp["block_seconds"]
    # Older releases may already have committed to their published arrival time.
    scheduled = detail["schedule"]["in"]
    return scheduled if scheduled is not None else out + detail["report"]["block_min"] * 60


def shipment_projection(booking, estimate):
    """Show the commercial calculation from the same quote shown for the flight."""
    quoted = {row["shipment_id"]: row for row in (estimate.get("cargo_revenue") or {}).get("shipments", [])}
    plan = booking.get("cargo_commercial") or {}
    flight_contract = set()
    if plan.get("tariff") is None and estimate.get("non_shipment_revenue", 0) > 0:
        flight_contract = {line["id"] for line in plan.get("lines", [])
                           if cargo_revenue.contract_excluded_lbs(line) < line["weight_lbs"]}
    shipments = []
    for shipment in booking["dispatch"]["shipments"]:
        line = {key: shipment.get(key) for key in ("awb", "shipment_id", "contents", "weight_lbs", "destination")}
        sid = line["shipment_id"]
        routing = (booking.get("otto_cargo_routing") or {}).get(sid)
        if routing:
            line["routing"] = routing
        if sid in quoted:
            revenue = cargo_revenue.display_estimate(quoted[sid])
            if sid in flight_contract and revenue["reason"] in ("generic", "sector_contract"):
                revenue.update(amount_cents=None, reason="flight_contract")
            line["sector_revenue"] = revenue
        shipments.append(line)
    return shipments


def projection(detail):
    booking = detail["booking"]
    estimate = detail["estimates"]
    mode = detail.get("loading_mode", "commercial")
    pricing = "Positioning" if mode == "positioning" else "Tariff" if "freight_rate" in booking else "Cost-plus"
    shipments = shipment_projection(booking, estimate)
    def disposition(item):
        return item.get("sector_revenue") or {}

    deferred_reasons = {"retained_aboard", "pending_review"}
    # Unscheduled cargo can earn only frozen AWB entitlements without a flight tariff.
    if (pricing == "Cost-plus" and estimate.get("non_shipment_revenue") == 0 and shipments
            and all(type(disposition(item).get("amount_cents")) is int or disposition(item).get("reason") in deferred_reasons
                    for item in shipments)):
        pricing = "Shipment terms"
    entitlement = cargo_revenue.unresolved_summary(shipments, estimate)
    incomplete = mode == "commercial" and bool(pricing == "Cost-plus" or entitlement["unresolved_awbs"])
    zero_reason = ("Commercial entitlement is unresolved for part of the load." if incomplete else
                   "Shipment recognition is deferred while the freight remains aboard." if entitlement["deferred_awbs"] else
                   "Empty positioning earns no freight revenue." if mode == "positioning" else
                   "No eligible shipment revenue is attributable to this sector." if pricing in ("Tariff", "Shipment terms") else
                   "The configured flight calculation returned zero revenue.") if not estimate["revenue"] else None
    schedule = detail["schedule"]
    out = schedule["out"] if schedule["out"] is not None else booking["requested_at"]
    ofp = detail.get("ofp")
    arrive = planned_arrival(detail, out)
    return dict(review=detail["review"], schedule=schedule, planned_out=out, planned_in=arrive,
                planning_method=ofp["method"] if ofp else (detail.get("nav_plan") or {}).get("method", "estimated"),
                plan={key: ofp[key] for key in ("identity", "generated", "route", "provenance")} if ofp else detail.get("nav_plan"),
                payload_reconciliation=detail.get("payload_reconciliation"),
                distance_nm=detail["distance_nm"], range_advisory=detail.get("range_advisory"),
                flight_min=detail["report"]["flight_min"],
                fuel_reason=detail.get("fuel_reason"), zone_ack=detail.get("zone_ack"),
                payload_lbs=detail["report"]["payload_lbs"],
                loading_mode=mode, registration=booking["airframe"], pricing=pricing, zero_reason=zero_reason,
                cargo_revenue=estimate.get("cargo_revenue"), costs=estimate["costs"], fuel_used_lbs=detail["report"]["fuel_used_lbs"],
                onboard_fuel_lbs=detail.get("onboard_fuel_lbs"), uplift_lbs=detail.get("uplift_lbs"),
                volume_m3=detail.get("volume_m3"), available_volume_m3=detail.get("available_volume_m3"),
                aircraft=booking["aircraft"], flight_number=booking["flight_number"],
                **({"positioning": detail["positioning"]} if "positioning" in detail else {}),
                origin=detail["report"]["dep"], destination=detail["report"]["arr"],
                block_min=detail["report"]["block_min"], room_lbs=detail["room_lbs"], fuel=detail["fuel"],
                revenue=estimate["revenue"], cost=estimate["total_cost"], profit=estimate["profit"],
                finance=economics.expense_view(estimate, detail["report"]["block_min"], incomplete=incomplete),
                break_even=economics.break_even(estimate, commercial=mode == "commercial", incomplete=incomplete,
                                                shipments=shipments, room=detail["room_lbs"]),
                aircraft_allocation=estimate.get("aircraft_allocation"),
                shipments=shipments, loadsheet=otto_load.view(detail), **entitlement)


def release_view(con, detail, *, itinerary_loads=False):
    result = projection(detail)
    itinerary = result.get("positioning")
    if itinerary and itinerary_loads:
        result["positioning"] = dict(itinerary, sectors=[
            dict(sector, loadsheet=otto_load.view(sector_detail))
            for sector, sector_detail in zip(itinerary["sectors"], [detail, *detail["remaining"]])])
    result["airport_zones"] = (itinerary_zones(con, itinerary["sectors"]) if itinerary
                               else airport_zones(con, (result["origin"], result["destination"])))
    return result


def commit(con, body, actor, context, now, *, prepared=None, queued=None):
    config = policy(con)
    requested = bounded_text(body.get("request_key"), "dispatch request identifier", 80)
    found = con.execute("SELECT id,detail FROM otto_flights WHERE actor=? AND request_key=?",
                        (actor, requested)).fetchone()
    if found:
        if json.loads(found["detail"])["review"] != body.get("review"):
            raise ValueError("This request identifier was used for a different dispatch.")
        return found["id"]
    if not config["enabled"]:
        raise ValueError("Otto is disabled in Feature Management.")
    count = commitment_count(con)
    if count >= config["maximum"]:
        raise ValueError("The configured Otto commitment limit has been reached.")
    detail = prepared if prepared is not None else prepare(con, body, context, now, actor)
    if detail["review"] != body.get("review"):
        raise ValueError("The dispatch changed. Refresh and review the current release.")
    if (cargo_departures.enabled(context["settings"]()) and not detail.get("positioning")
            and detail["loading_mode"] == "commercial" and not detail.get("ofp")
            and body.get("cargo_ids") is None):
        release = release_inputs(con, body, context, now)
        added = cargo_departures.capture(con, context, release.mission, release.frame["type"], detail["room_lbs"],
            release.selected, now, arrival_at=planned_arrival(detail, detail["schedule"]["out"] or now),
            in_commit=True)
        if added:
            release.selected = [*release.selected, *(dict(item, routing=dict(classification="direct"
                if item["destination"] == detail["report"]["arr"] else "onward", route_compatible=True)) for item in added)]
            release.versions = otto_cargo.versions(release.selected)
            release.payload = cargo_manifest.total(row["gross_weight_lbs"] for row in release.selected)
            detail = prepare_release(con, body, context, now, actor, release)
            detail["review"] = body["review"]
    booking = detail["booking"]
    itinerary = detail.get("positioning")
    ferry_offer = itinerary.get("ferry_offer") if itinerary else None
    if ferry_offer and body.get("withdraw_mission") != ferry_offer["id"]:
        raise ValueError(f"Confirm withdrawal of ferry mission {ferry_offer['id']} to release this flight.")
    flight_id = itinerary["id"] if itinerary else uuid4().hex
    if itinerary and con.execute("SELECT 1 FROM otto_flights WHERE id=?", (flight_id,)).fetchone():
        raise ValueError("This positioning itinerary has already been released. Plan a new itinerary.")
    if itinerary and detail["schedule"]["out"] is None:
        # The reviewed modeling and digest stay fixed. An immediate itinerary's
        # clock starts at the actual release, including its onward turnaround.
        delay = now - itinerary["sectors"][0]["planned_out"]
        for sector in itinerary["sectors"]:
            sector["planned_out"] += delay
            sector["planned_in"] += delay
        for sector in detail["remaining"]:
            sector["schedule"]["out"] += delay
    for index, sector in enumerate([detail, *detail.get("remaining", [])]):
        out = sector["schedule"]["out"]
        out = now if out is None else max(now, out) if queued else out
        check_released_airspace(con, context, sector, out, planned_arrival(sector, out), index)
    if not va.claim_airframe(con, booking["airframe"], booking["aircraft"], detail["report"]["dep"],
                             now=now, departure=detail["schedule"]["out"]):
        raise ValueError("The aircraft was reserved by another operation.")
    if ferry_offer and not con.execute("""UPDATE jobs SET status='expired'
            WHERE id=? AND status='open' AND kind='ferry' AND pilot_id IS NULL""", (ferry_offer["id"],)).rowcount:
        raise ValueError("The ferry offer is no longer open. Plan the itinerary again.")
    if itinerary and booking["flight_number"].startswith("PAC"):
        soc_positioning_numbers.commit(con,itinerary["id"],actor,now)
    if queued:
        detail["queue"] = queued
    save_sector(con, detail, flight_id, requested, actor, now, earliest=now if queued else None)
    audit(con, flight_id, actor, "committed", now, now,
        dict(limit=config["maximum"], registration=booking["airframe"], aircraft=booking["aircraft"],
             consolidation_awbs=[item["awb"] for item in booking["dispatch"]["shipments"]
                 if (booking.get("otto_cargo_routing") or {}).get(item["shipment_id"], {}).get("classification") == "consolidation"]))
    if ferry_offer:
        audit(con, flight_id, actor, "ferry_offer_withdrawn", now, now, ferry_offer)
    if detail["zone_ack"]:
        audit(con, flight_id, actor, "airspace_acknowledged", now, now, detail["zone_ack"])
    return flight_id


def save_sector(con, detail, flight_id, request_key, actor, now, earliest=None, issue=None):
    booking, report, schedule = detail["booking"], detail["report"], detail["schedule"]
    out = schedule["out"] if schedule["out"] is not None else now
    if earliest is not None:
        out = max(out, earliest)
    arrive = planned_arrival(detail, out)
    booking["requested_at"] = (detail["queue"]["requested_at"] if "queue" in detail
                               else out if earliest is not None else now)
    if booking["mission"].get("soc_rotation"):
        cargo_network.claim_rotation_cargo(con, booking, None, owner_key="OTTO:" + flight_id)
    cargo_network.register_booking(con, booking, None, owner_key="OTTO:" + flight_id, now=now)
    # Keep old databases compatible. Unscheduled sources use a reserved prefix and
    # an explicit positioning release, with no legacy route or SOC sector to claim.
    network = "legacy" if schedule["network"] == positioning.MODE else schedule["network"]
    source_id = schedule["id"]
    if booking["mission"].get("soc_basic"):
        # A reusable Basic service groups distinct occurrences under its stable prefix.
        source_id = f"{source_id}:{flight_id}"
    con.execute("""INSERT INTO otto_flights(id,actor,request_key,network,source_id,flight_number,asset_id,
        registration,aircraft,dep,arr,committed_at,out_at,in_at,block_min,flight_min,distance_nm,payload_lbs,
        fuel_used_lbs,status,next_at,detail,loading_mode,planning_method,issue)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'Committed',?,?,?,?,?)""",
        (flight_id, actor, request_key, network, source_id, booking["flight_number"], booking["asset_id"],
         booking["airframe"], booking["aircraft"], report["dep"], report["arr"], now, out, arrive,
         report["block_min"], report["flight_min"], detail["distance_nm"], report["payload_lbs"],
         report["fuel_used_lbs"], out if not issue else None, encode(detail), detail["loading_mode"],
         "simbrief" if detail["ofp"] else "estimated", issue))


def owned_tail(con, row):
    frame = con.execute("SELECT * FROM airframes WHERE asset_id=?", (row["asset_id"],)).fetchone()
    if (not frame or frame["status"] != "Booked" or frame["location"] != row["dep"]
            or frame["type"] != row["aircraft"] or va.airframe_has_human_booking(con, frame["reg"])):
        raise ValueError("The committed aircraft requires reconciliation.")
    return frame


def check_released_airspace(con, context, detail, out, arrival, sector=None):
    plan = detail.get("ofp") or detail.get("nav_plan") or {}
    zone = context["flight_zone"](detail["booking"]["mission"], dict(plan, route_points=plan.get("points")),
                                  at=out, end_at=arrival, con=con)
    approved = (detail.get("zone_ack") or {}).get("assessment") or {}
    if zone and (zone["level"] == "restricted" or zone["zones"] != approved.get("zones")
                 or zone["pct"] != approved.get("pct")):
        if zone["level"] == "restricted":
            error = otto_planning.AirspaceError(zone)
            error.sector = sector
            raise error
        raise ValueError("Airspace policy changed after this sector was reviewed. Review the route before departure.")


def transition(con, row, now):
    flight_id = row["id"]
    if row["status"] == "Committed":
        detail = json.loads(row["detail"])
        mission = detail["booking"]["mission"]
        rotation = mission.get("soc_rotation")
        tail = None
        if turnaround := aircraft_turnaround.open_turnaround(con, row["asset_id"], now):
            con.execute("UPDATE otto_flights SET next_at=? WHERE id=?", (turnaround["ready_at"], flight_id))
            return
        validation_out = max(now, row["out_at"])
        check_released_airspace(con, va.C, detail, validation_out,
                                row["in_at"] + validation_out - row["out_at"])
        if rotation:
            current = schedule_rotations.instance(con, rotation["id"])
            sector = json.loads(current["plan"])["sectors"][rotation["index"]]
            if current["rotation"] is not None:
                schedule_rotations.sector_current(con, sector)
            expires = sector["dep"]
            if expires is not None and now >= expires+dated.policy(va.C["settings"]()).late_hours*3600:
                raise ValueError("This departure missed the timed SOC operating window.")
            prohibited = va.C["settings"]()["technical_stop_policy"]["airports"]
            if ((rotation["stop"] == "technical" and prohibited.get(row["arr"]) == "prohibited")
                    or (rotation["technical_origin"] and prohibited.get(row["dep"]) == "prohibited")):
                raise ValueError("An airport on the rotation is now prohibited for technical stops.")
            tail = owned_tail(con, row)
            fob, _ = aircraft_fuel.retained_inventory(con, tail, row["dep"], detail["capacity"], now)
            if fob is not None and fob > detail["fuel"]["block"]:
                raise ValueError("Fuel onboard exceeds the approved rotation ramp fuel.")
        if row["source_id"].startswith(positioning.PREFIX):
            frame, profile, _ = positioning.frame_for(con, row["registration"], va.C, now, held=True)
            positioning.airport(va.C, row["dep"], profile)
            target = positioning.airport(va.C, row["arr"], profile)
            positioning.check_maintenance(con, frame, target, row["block_min"], va.C, now)
            fob, _ = aircraft_fuel.retained_inventory(con, frame, row["dep"], detail["capacity"], now)
            if fob is not None and fob > detail["fuel"]["block"]:
                raise ValueError("Fuel onboard exceeds the approved positioning ramp fuel.")
            if frame["status"] == "Available" and frame["asset_id"] == row["asset_id"] and frame["location"] == row["dep"]:
                con.execute("UPDATE airframes SET status='Booked' WHERE asset_id=?", (row["asset_id"],))
            tail = None
        frame = tail if tail is not None else owned_tail(con, row)
        problem = maintenance_planning.dispatch_problem(con, dict(frame), dict(mission, target_block_min=row["block_min"]),
                                                       va.C, va.C["settings"](), now, held=True)
        if problem:
            raise ValueError(problem)
        out = max(row["out_at"], now) if rotation or "queue" in detail or row["next_at"] > row["out_at"] else row["out_at"]
        arrival_time = row["in_at"]+out-row["out_at"]
        con.execute("""UPDATE otto_flights SET status='Enroute',departed_at=?,out_at=?,in_at=?,next_at=?,
                       issue=NULL,attempts=0 WHERE id=?""", (out, out, arrival_time, arrival_time, flight_id))
        audit(con, flight_id, None, "departed", out, now)
        return
    if row["status"] == "Enroute":
        arrival = row["expedited_at"] or row["in_at"]
        con.execute("""UPDATE otto_flights SET status='Settling',arrived_at=?,next_at=?,
                       issue=NULL,attempts=0 WHERE id=?""", (arrival, arrival, flight_id))
        audit(con, flight_id, None, "arrived", arrival, now)
        return

    frame = owned_tail(con, row)
    arrival = row["arrived_at"] or row["in_at"]
    completion = now if row["expedited_at"] is not None else row["in_at"]
    detail = json.loads(row["detail"])
    booking, report = detail["booking"], detail["report"]
    report["economics"] = detail["estimates"]
    rec = SimpleNamespace(booking=booking, oooi={"out": row["out_at"], "in": arrival},
                          fuel={"out": detail["fuel"]["block"], "in": detail["fuel"]["block"] - row["fuel_used_lbs"]})
    value = aircraft_fuel.settlement(con, frame, booking, report, rec, detail["capacity"], detail["inventory"], now)
    actual = economics.with_inventory_fuel(report["economics"], value) if value else report["economics"]
    report["economics"] = actual
    shipment_key = "OTTO:" + flight_id
    arrival_key = shipment_key + ":arrival"
    cargo_network.record_arrival(con, booking, booking["dispatch"]["shipments"], report,
                                 shipment_key, arrival_key, arrival, service_at=row["in_at"], otto_id=flight_id)
    actual = cargo_revenue.settle_completion(con, shipment_key, arrival_key, booking, report, actual,
                                              cargo_network.station_distance)
    if "positioning" in detail:
        actual = {**actual, "modeled_arrival_fuel_lbs": rec.fuel["in"]}
    report["economics"] = actual
    arrival_status = "Maintenance" if va.blocking_airframe_writeup(con, frame["asset_id"], now) else "Available"
    va.apply_airframe_movement(con, frame, row["arr"], row["flight_min"], row["flight_number"], arrival,
                               arrival_status=arrival_status, system_flight_id=flight_id, otto_fuel=(report, rec, now))
    remaining = detail.pop("remaining", [])
    profile = aircraft_turnaround.arrival_profile(detail, bool(remaining))
    ready = aircraft_turnaround.establish(con, row, arrival, profile, va.C["FLEET"])
    con.execute("""UPDATE otto_flights SET status='Completed',next_at=NULL,completed_at=?,revenue=?,cost=?,
                   settlement=?,issue=NULL,attempts=0 WHERE id=?""",
                (completion, actual["revenue"], actual["total_cost"], encode(actual), flight_id))
    audit(con, flight_id, None, "completed", completion, now)
    if detail.get("positioning") and row["flight_number"].startswith("PAC") and row["flight_number"][3:].isdigit():
        soc_positioning_numbers.release(con,detail["positioning"]["id"],row["actor"],now,
                                        number=int(row["flight_number"][3:]))
    if booking["mission"].get("soc_rotation"):
        import otto_rotations
        otto_rotations.completed(con, row, arrival, booking, ready)
    if remaining:
        next_detail, *later = remaining
        next_detail["remaining"] = later
        next_id = uuid4().hex
        next_issue = None
        earliest = max(ready, arrival + positioning.TURN_SECONDS)
        out = max(next_detail["schedule"]["out"] or now, earliest)
        try:
            check_released_airspace(con, va.C, next_detail, out, planned_arrival(next_detail, out))
        except ValueError as exc:
            # Keep the released itinerary and its custody intact while departure awaits review.
            next_issue = str(exc)
            audit(con, flight_id, None, "positioning_sector_held_for_airspace", arrival, now,
                  {"sector": next_detail["schedule"].get("sector"), "issue": next_issue})
        if not va.claim_airframe(con, row["registration"], row["aircraft"], row["arr"], now=now, departure=out):
            next_issue = next_issue or "The aircraft needs reconciliation before the next positioning sector."
        # Transferring the hold and settling this sector succeed or roll back together.
        # Keep the reviewed UTC schedule after an expedited sector, and allow a
        # normal turnaround after the recorded arrival if recovery changed it.
        save_sector(con, next_detail, next_id, uuid4().hex, row["actor"], now,
                    earliest=earliest, issue=next_issue)
        con.execute("UPDATE otto_flights SET detail=? WHERE id=?", (encode(detail), flight_id))
        audit(con, next_id, None, "positioning_sector_committed", arrival, now, {"previous_sector": flight_id})
        if next_detail["zone_ack"]:
            audit(con, next_id, row["actor"], "airspace_acknowledged", arrival, now, next_detail["zone_ack"])


def busy_error(exc):
    return ((getattr(exc, "sqlite_errorcode", 0) or 0) & 255) in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)


def advance(db, logger, clock=time.time, limit=BATCH, *, context=None, metrics=None, on_commit=None):
    """Process ordered due transitions. Count each result only after its transaction commits."""
    import otto_rotations

    context = va.C if context is None else context
    started = time.monotonic()
    processed = failures = 0
    oldest_age = None
    writer_ms = commit_ms = max_transition_ms = 0
    interruption = None
    phase = "connection"
    queued = otto_queue.enabled()
    if limit <= 0:
        return 0, 0
    try:
        with closing(db()) as con:
            con.execute("PRAGMA busy_timeout=500")
            for _ in range(limit):
                now = clock()
                phase = "due_read"
                due = con.execute(f"""SELECT next_at FROM otto_flights WHERE {ACTIVE}
                    AND next_at<=? ORDER BY next_at,id LIMIT 1""", (now,)).fetchone()
                ground = otto_rotations.due(con, now, queued=queued)
                if not due and not ground:
                    break
                earliest = min(row["next_at"] for row in (due, ground) if row is not None)
                age = max(0, now-earliest)
                oldest_age = age if oldest_age is None else max(oldest_age, age)
                tick = time.monotonic()
                failure = None
                with con:
                    phase = "writer_acquire"
                    try:
                        con.execute("BEGIN IMMEDIATE")
                    finally:
                        writer_ms += (time.monotonic()-tick)*1000
                    phase = "transition"
                    row = con.execute(f"""SELECT * FROM otto_flights WHERE {ACTIVE}
                        AND next_at<=? ORDER BY next_at,id LIMIT 1""", (now,)).fetchone()
                    job = otto_rotations.due(con, now, queued=queued)
                    if job and (not row or (not queued and job["next_at"] < row["next_at"])):
                        if queued:
                            otto_queue.continuation(con, job, now)
                        else:
                            otto_rotations.continue_sector(con, job, context, now, logger)
                        identity, previous, due_at = job["instance"], job["status"], job["next_at"]
                    elif row:
                        identity, previous, due_at = row["id"], row["status"], row["next_at"]
                        con.execute("SAVEPOINT otto_transition")
                        try:
                            transition(con, row, now)
                        except (ValueError, RuntimeError, KeyError, TypeError, sqlite3.Error) as exc:
                            if isinstance(exc, sqlite3.Error) and busy_error(exc):
                                raise
                            con.execute("ROLLBACK TO otto_transition")
                            attempts = row["attempts"] + 1
                            next_at = now + min(900, 15 * 2 ** attempts) if attempts < MAX_ATTEMPTS else None
                            issue = str(exc) if isinstance(exc, ValueError) else "Database settlement failed. Review server logs."
                            con.execute("UPDATE otto_flights SET attempts=?,issue=?,next_at=? WHERE id=?",
                                        (attempts, issue, next_at, row["id"]))
                            audit(con, row["id"], None, "retry_required", now, now, {"issue": issue, "attempt": attempts})
                            failure = type(exc).__name__
                        con.execute("RELEASE otto_transition")
                    else:
                        break
                    phase = "commit"
                    committing = time.monotonic()
                    try:
                        con.commit()
                    finally:
                        commit_ms += (time.monotonic()-committing)*1000
                max_transition_ms = max(max_transition_ms, (time.monotonic()-tick)*1000)
                if failure:
                    logger.warning("Otto transition interrupted (%s)", failure)
                    failures += 1
                else:
                    processed += 1
                if on_commit is not None:
                    on_commit(identity, previous, due_at, failure is not None, tick, time.monotonic())
    except sqlite3.Error as exc:
        interruption = "busy" if busy_error(exc) else "database"
        logger.warning("Otto due processing interrupted at %s (%s)", phase, interruption)
    duration_ms = round((time.monotonic()-started)*1000)
    if metrics is not None:
        metrics.update(duration_ms=duration_ms, oldest_due_seconds=oldest_age,
                       writer_wait_ms=round(writer_ms), max_transition_ms=round(max_transition_ms),
                       commit_ms=round(commit_ms), interruption=interruption,
                       busy_phase=phase if interruption == "busy" else None)
    if processed or failures:
        logger.info("Otto transitions=%d failures=%d duration_ms=%d", processed, failures, duration_ms)
    return processed, failures


def may_expedite(row, now):
    return bool(row["status"] == "Enroute" and
                row["expedited_at"] is None and row["departed_at"] is not None and
                row["departed_at"] < now < row["in_at"] and not row["issue"])


def expedite(con, row, actor, body, now):
    """Schedule the normal arrival transition early, preserving the reviewed model."""
    if body.get("confirmed") is not True:
        raise ValueError("Explicitly confirm expedited arrival.")
    reason = bounded_text(body.get("reason"), "reason", 240)
    if not may_expedite(row, now):
        raise ValueError("This flight is not eligible for expedited arrival.")
    con.execute("""UPDATE otto_flights SET expedited_at=?,expedited_by=?,expedite_reason=?,next_at=?
                   WHERE id=?""", (now, actor, reason, now, row["id"]))
    audit(con, row["id"], actor, "expedited_arrival_requested", now, now,
          {"reason": reason, "planned_arrival": row["in_at"], "modeled_block_min": row["block_min"]})


def recover(con, row, actor, body, now):
    reason = bounded_text(body.get("reason"), "reason", 240)
    if body.get("action") == "retry" and row["issue"] and row["status"] in ("Committed", "Enroute", "Settling"):
        retry_at = max(now, row["out_at"]) if row["status"] == "Committed" else now
        con.execute("UPDATE otto_flights SET next_at=?,attempts=0 WHERE id=?", (retry_at, row["id"]))
        audit(con, row["id"], actor, "retry_requested", now, now, {"reason": reason})
        return
    unscheduled = row["source_id"].startswith(positioning.PREFIX)
    detail = json.loads(row["detail"])
    rotation = detail["booking"]["mission"].get("soc_rotation")
    if body.get("action") != "cancel" or row["status"] != "Committed" or (
        now >= row["out_at"] and not ((unscheduled or rotation) and row["issue"])
    ):
        raise ValueError("This release cannot be cancelled or retried in its current phase.")
    if not unscheduled:
        owned_tail(con, row)
    booking = detail["booking"]
    key = "OTTO:" + row["id"]
    if rotation:
        cargo_network.return_rotation_cargo(con, booking, None, owner_key=key)
    released = cargo_network.release_booking(con, booking, None, actor=actor, owner_key=key, now=now)
    if set(released) != set(booking["cargo_transfer_ids"])-set(booking.get("rotation_aboard", {})):
        raise ValueError("The cargo commitment needs reconciliation before cancellation can finish.")
    detail.pop("remaining", None)
    if detail.get("positioning"):
        soc_positioning_numbers.release(con,detail["positioning"]["id"],actor,now)
    con.execute("UPDATE otto_flights SET status='Cancelled',next_at=NULL,issue=NULL,detail=? WHERE id=?",
                (encode(detail), row["id"]))
    if not unscheduled or con.execute("SELECT asset_id FROM airframes WHERE reg=? AND asset_id=?",
                                      (row["registration"], row["asset_id"])).fetchone():
        va.release_airframe(con, row["registration"])
    if rotation:
        import otto_rotations
        otto_rotations.interrupt(con, rotation["id"], now)
    audit(con, row["id"], actor, "cancelled", now, now, {"reason": reason})


def page_args(args):
    size = args.get("size", 25, type=int)
    return max(1, args.get("page", 1, type=int)), size if size in (10, 25, 50, 100) else 25


def schedule_row(mission, flight, *, source_id=None, **timing):
    return dict(id=source_id or mission["id"], flight=flight, dep=mission["origin"]["icao"], arr=mission["destination"]["icao"],
                types=mission.get("preferred_aircraft", mission["aircraft"]), block_min=mission.get("target_block_min"),
                mission=mission, **timing)


def schedule_candidates(con, context, network, now, *, origins=None, until=None):
    fleet = context["schedule_fleet"]()
    if network == "legacy":
        human_holds = {row[0] for row in con.execute("""SELECT CASE WHEN json_valid(data) THEN
            CASE WHEN json_extract(data,'$.mission.category')='Scheduled'
                 THEN json_extract(data,'$.mission.id') END END FROM bookings""")}
        rows = [schedule_row(mission, mission["id"]) for mission in context["ROUTES"].values()
                if dated.ordinary_route(mission) and mission["id"] not in human_holds
                and (origins is None or mission["origin"]["icao"] in origins)]
    else:
        rules = dated.policy(context["settings"]())
        limit = min(until, rules.booking_limit(now)) if until is not None else rules.booking_limit(now)
        station = " AND s.origin IN (SELECT value FROM json_each(?))" if origins is not None else ""
        departures = con.execute(dated.SELECT + f""" WHERE {dated.available_clause()}
            AND {dated.expiry_expression(rules)}>? AND s.dep<=?
            AND COALESCE(json_extract(r.terms,'$.contract_id'),'')='' {station}
            ORDER BY s.dep,s.id""", (dated.PREFIX, now, limit, *((encode(sorted(origins)),) if origins is not None else ())))
        rows = [schedule_row(mission, mission["soc"]["number"], source_id=row["id"],
                             out=row["dep"], scheduled_in=row["arr"])
                for row in departures if (mission := advanced_dispatch_mission(row, context, fleet))]
        for row in schedule_basic.active(con, schedules.today(now).isoformat()):
            mission = basic_dispatch_mission(row, context, fleet)
            if mission and (origins is None or mission["origin"]["icao"] in origins):
                rows.append(schedule_row(mission, mission["soc_basic"]["number"], scheduling_model="basic"))

    return rows


def schedules_for(con, context, network, args, now):
    fleet = context["schedule_fleet"]()
    departure = args.get("dep", "").strip().upper()[:40]
    rows = schedule_candidates(con, context, network, now,
                               origins={departure} if departure and args.get("catalog") != "1" else None)
    if args.get("catalog") == "1":
        destinations = {}
        for row in rows:
            destinations.setdefault(row["dep"], set()).add(row["arr"])
        codes = sorted(set(destinations) | {dest for values in destinations.values() for dest in values})
        airports = context["AIRPORTS"]
        return dict(destinations={dep: sorted(values) for dep, values in destinations.items()},
                    airport_refs=positioning.airport_refs(airports[code] for code in codes if code in airports),
                    airports={code: airports.get(code, {}).get("name") or airports.get(code, {}).get("city") or ""
                              for code in codes},
                    types={code: profile.get("name", "") for code, profile in fleet.items() if not profile.get("retired")})

    search = {key: args.get(key, "").strip().upper()[:40] for key in ("q", "flight", "dep", "arr", "type")}
    estimate = scheduled_aircraft.estimator(context, fleet)
    date = args.get("date", "")
    rows = [r for r in rows if search["q"] in f"{r['flight']} {r['dep']} {r['arr']}"
            and search["flight"] in r["flight"] and (not search["dep"] or r["dep"] == search["dep"])
            and (not search["arr"] or r["arr"] == search["arr"])
            and (not search["type"] or not scheduled_aircraft.type_problem(
                r["mission"], search["type"], context, estimate, fleet=fleet))
            and (not date or network == "legacy" or r.get("scheduling_model") == "basic" or datetime.fromtimestamp(r["out"], timezone.utc).date().isoformat() == date)]
    page, size = page_args(args)
    sort = args.get("sort") or "freight_lbs"
    if sort not in ("flight", "dep", "arr", "out", "block_min", "aircraft_count", "freight_lbs"):
        sort = "flight"
    ready = args.get("ready") == "1"
    freight = args.get("freight") in ("1", "all")
    freight_field = "station_freight_lbs" if args.get("freight") == "all" else "freight_lbs"
    opportunities = bool(departure) and args.get("opportunities") == "1"
    all_availability = opportunities or ready or freight or sort in ("aircraft_count", "freight_lbs")
    if all_availability:
        add_availability(con, context, rows, now, search["type"], estimate, fleet, ready_only=ready)
        rows = [r for r in rows if (not ready or r["aircraft_count"]) and (not freight or r[freight_field])]
    rows.sort(key=lambda r: (r["flight"], r["dep"], r["arr"], r["id"]))
    rows.sort(key=lambda r: r.get(sort) or 0, reverse=args.get("dir", "desc" if sort == "freight_lbs" else "asc") == "desc")
    if sort == "freight_lbs":
        rows.sort(key=lambda r: r.get("freight_lbs") is None)
    total = len(rows)
    page = min(page, max(1, math.ceil(total / size)))
    snapshot = rows if opportunities and total <= 200 else None
    maximum = max((r.get("freight_lbs") or 0 for r in rows), default=0) if opportunities else None
    rows = rows[(page - 1) * size:page * size]
    if not all_availability:
        add_availability(con, context, rows, now, search["type"], estimate, fleet)
    for row in snapshot if snapshot is not None else rows:
        row.pop("mission")
        if opportunities:
            airport = context["AIRPORTS"].get(row["arr"], {})
            row["destination_name"] = airport.get("city") or airport.get("name")
    origin = None
    if search["dep"] in context["AIRPORTS"]:
        rules = context["settings"]()
        config = cargo_management.runtime(con, rules, cargo_orders.policy(rules))[0]
        stock = warehouses.station_inventory(con, config, now=now, unified=cargo_orders.enabled(rules),
                                             stations=(search["dep"],))
        origin = dict(stock[search["dep"]], name=context["AIRPORTS"][search["dep"]].get("name"))
    result = dict(schedules=rows, page=page, size=size, total=total, origin=origin)
    if opportunities:
        result.update(calculated_at=now, max_freight_lbs=maximum)
        if snapshot is not None:
            result.pop("schedules")
            result["opportunities"] = snapshot
    return result


def add_availability(con, context, rows, now, code_filter, estimate, fleet, *, ready_only=False):
    if not rows:
        return
    origins = encode(sorted({r["dep"] for r in rows}))
    candidates = [dict(row) for row in con.execute(f"""SELECT * FROM airframes f
        WHERE status='Available' AND asset_id IS NOT NULL AND location IN (SELECT value FROM json_each(?))
        AND {acmi_fleet.ordinary_sql('f.asset_id')}
        AND NOT EXISTS (SELECT 1 FROM soc_rotation_instance r WHERE r.asset=f.asset_id AND r.status IN ('active','review'))
        AND NOT EXISTS (SELECT 1 FROM otto_flights o WHERE o.asset_id=f.asset_id AND {ACTIVE})
        AND NOT EXISTS (SELECT 1 FROM bookings b WHERE json_valid(b.data) AND json_extract(b.data,'$.airframe')=f.reg)
        """, (origins,))]
    turns = aircraft_turnaround.active_times(con, now)
    restrictions, checks = fleet_locations.maintenance_evidence(con, candidates, now, planning=True)
    registry = maintenance_planning.facilities(con) if any(item[0] for item in checks.values()) else None
    frames = {}
    for frame in candidates:
        if not restrictions[frame["reg"]]:
            frames.setdefault(frame["location"], []).append(frame)
    freight = {}
    held_ids, held_awbs = cargo_network.current_manifest_refs(con)
    for row in con.execute("""SELECT current_station,destination,SUM(gross_weight_lbs) weight,
                (booking_key LIKE 'INTERLINE:%' OR COALESCE(json_extract(CASE WHEN json_valid(data) THEN data END,
                '$.interline'),'') NOT IN ('',0,'{}','[]')) AS external
           FROM cargo_shipments WHERE current_station IN (SELECT value FROM json_each(?))
           AND status IN ('AT_STATION','HELD_AT_STATION') AND reserved_booking_key IS NULL
           AND (claimed_by IS NULL OR claimed_until < ?)
           AND id NOT IN (SELECT value FROM json_each(?)) AND awb NOT IN (SELECT value FROM json_each(?))
           AND gross_weight_lbs>0 AND pieces>0
           AND COALESCE(security_status,'') IN ('','SPX','SCO','SHR')
           AND CASE WHEN json_valid(data) THEN
               json_array_length(data,'$.unit_details')>0 AND
               COALESCE(json_extract(data,'$.contract'),'') IN ('',0,'{}','[]') AND
               COALESCE(json_extract(data,'$.contract_id'),'') IN ('',0,'{}','[]') AND
               CASE WHEN booking_key LIKE 'INTERLINE:%' OR COALESCE(json_extract(data,'$.interline'),'') NOT IN ('',0,'{}','[]')
                    THEN id IN (SELECT shipment_id FROM bridge_inbound GROUP BY shipment_id
                                HAVING COUNT(*)=1 AND MAX(status)='taken')
                    ELSE 1 END
               ELSE 0 END
           GROUP BY current_station,destination,external""", (origins, now, encode(sorted(held_ids)), encode(sorted(held_awbs)))):
        freight.setdefault(row["current_station"], []).append((row["destination"], row["weight"], row["external"]))
    routes = context["scheduled_connectivity"](con)
    reach = {}
    station_stock = {}
    rules = context["settings"]()
    connections = None
    for row in rows:
        eligible, upcoming = [], 0
        for frame in frames.get(row["dep"], ()):
            if code_filter and frame["type"] != code_filter:
                continue
            ready_at = turns.get(frame["asset_id"], now)
            departure = row.get("out") or ready_at
            if scheduled_aircraft.operating_problem(
                    frame, row["mission"], context, rules, estimate, fleet=fleet, con=con,
                    maintenance_evidence=(*checks[frame["reg"]], registry), now=now, departure=departure):
                continue
            eligible.append(frame["type"])
            upcoming += ready_at > now
        row["aircraft_count"] = len(eligible)
        row["aircraft_upcoming"] = upcoming
        row["eligible_types"] = sorted(set(eligible))
        if ready_only and not eligible:
            continue
        mission, unified = scheduled_cargo_offer(context, row["mission"], rules)
        if unified:
            if connections is None:
                connections = cargo_network.sector_connections(routes, cargo_network.revised_dispatch())
            key = (row["dep"], row["arr"], cargo_network.service_customer(row["mission"]))
            if key not in reach:
                if row["dep"] not in station_stock:
                    station_stock[row["dep"]] = otto_cargo.available_stock(con, row["dep"], now, (held_ids, held_awbs))
                items = otto_cargo.shipments(con, row["dep"], row["arr"], routes, now,
                                             otto_cargo.ALL_AVAILABLE, mission=mission, stock=station_stock[row["dep"]],
                                             connections=connections)
                breakdown = {}
                for item in items:
                    routing = item["routing"]
                    kind = routing["classification"] if routing["route_compatible"] else "consolidation"
                    breakdown[kind] = breakdown.get(kind, 0) + item["gross_weight_lbs"]
                reach[key] = breakdown
            breakdown = reach[key]
            row["freight_breakdown"] = breakdown
            row["station_freight_lbs"] = sum(breakdown.values())
            row["freight_lbs"] = sum(weight for kind, weight in breakdown.items() if kind != "consolidation")
            row["consolidation_lbs"] = row["station_freight_lbs"] - row["freight_lbs"]
            continue
        weight = 0
        for final, pounds, external in freight.get(row["dep"], ()):
            key = (row["arr"], final, external)
            if key not in reach:
                reach[key] = (cargo_network.reachable(routes, *key[:2])[0]
                              or (not external and cargo_network.gateway_partner(*key[:2]) is not None))
            if reach[key]:
                weight += pounds
        row["freight_lbs"] = weight
        row["station_freight_lbs"] = sum(pounds for _, pounds, _ in freight.get(row["dep"], ()))
        row["consolidation_lbs"] = row["station_freight_lbs"] - weight


def live_descriptors(con, airports, member):
    out = []
    for row in con.execute(f"""SELECT id,flight_number,registration,aircraft,dep,arr,departed_at,in_at,flight_min,distance_nm,
                 status,expedited_at,payload_lbs,loading_mode,planning_method,source_id,
                 json_extract(detail,'$.nav_plan.method') AS nav_method,
                 json_array_length(detail,'$.nav_plan.points') AS nav_points,
                 json_extract(detail,'$.booking.mission.soc_rotation') AS rotation FROM otto_flights
                 WHERE {LIVE} ORDER BY id"""):
        origin, destination = airports.get(row["dep"]), airports.get(row["arr"])
        if origin and destination:
            item = dict(id=row["id"], flight=row["flight_number"], aircraft=row["aircraft"],
                        dep=row["dep"], arr=row["arr"], out_at=row["departed_at"], in_at=row["in_at"],
                        origin=[origin["lat"], origin["lon"]], destination=[destination["lat"], destination["lon"]],
                        status=row["status"], expedited=bool(row["expedited_at"]), loading_mode=row["loading_mode"],
                        planning_method=row["nav_method"] or row["planning_method"],
                        route_geometry=bool((row["nav_points"] or 0) > 2 or row["planning_method"] == "simbrief"))
            if row["nav_points"] == 2:
                item.update(direct_distance_nm=row["distance_nm"], airborne_seconds=row["flight_min"]*60, taxi_out=15*60)
            if row["rotation"]:
                rotation = json.loads(row["rotation"])
                item.update(rotation_sector=rotation["index"]+1, sector_count=rotation["count"],
                            stop=rotation["stop"], next_airport=row["arr"])
            if row["source_id"].startswith(positioning.PREFIX):
                item["positioning"] = row["loading_mode"] == "positioning"
                item["unscheduled_cargo"] = row["loading_mode"] == "commercial"
            if member:
                item.update(reg=row["registration"], payload_lbs=row["payload_lbs"])
            out.append(item)
    if member:
        ground = con.execute(f"""SELECT j.instance,j.status,j.sector,j.next_at,i.plan,i.aircraft,a.reg
            FROM otto_rotation_dispatch j JOIN soc_rotation_instance i ON i.id=j.instance
            JOIN airframes a ON a.asset_id=i.asset WHERE {LIVE_GROUND}
            ORDER BY j.updated DESC LIMIT 100""")
        for row in ground:
            plan = json.loads(row["plan"])
            sector = plan["sectors"][row["sector"]]
            airport = airports.get(sector["origin"])
            if airport:
                position = [airport["lat"], airport["lon"]]
                out.append(dict(id=row["instance"], flight=f"{sector['namespace']}{sector['number']}",
                                aircraft=row["aircraft"], dep=sector["origin"], arr=sector["destination"],
                                origin=position, destination=position, status="Ground",
                                rotation_sector=row["sector"]+1, sector_count=len(plan["sectors"]),
                                stop=plan["sectors"][row["sector"]-1]["stop"], next_airport=sector["destination"],
                                next_departure=row["next_at"], reg=row["reg"], held=row["status"] == "hold"))
    return out


def live_plans(con, ids):
    if not ids:
        return {}
    active = con.execute(f"""SELECT id,COALESCE(json_extract(detail,'$.ofp'),json_extract(detail,'$.nav_plan')) geometry FROM otto_flights
        WHERE {LIVE} AND (planning_method='simbrief' OR json_extract(detail,'$.nav_plan') IS NOT NULL)
        AND id IN (SELECT value FROM json_each(?))""", (encode(ids),))
    plans = {}
    for row in active:
        plan = json.loads(row["geometry"])
        plans[row["id"]] = {key: plan[key] for key in ("points", "taxi_out", "airborne_seconds")}
    return plans


def operational_record(value):
    """Remove commercial figures from nested inspection projections."""
    if isinstance(value, list):
        return [operational_record(item) for item in value]
    if isinstance(value, dict):
        financial = ("revenue", "profit", "cost", "contribution", "expense", "finance", "pricing",
                     "break_even", "allocation_basis", "aircraft_allocation", "amount_cents", "tariff")
        return {key: operational_record(item) for key, item in value.items()
                if not any(term in key for term in financial)}
    return value


def register(app, context, clock=None):
    db = context["db"]
    clock = clock or (lambda: time.time())

    def access(con, permission=OTTO_VIEW):
        pilot = auth.session_pilot(con)
        actor = pilot["id"] if pilot else None
        grants = set()
        if pilot:
            if pilot["staff"] or staff_roles.has_ceo(con, actor):
                grants = {OTTO_VIEW, OTTO_DISPATCH, OTTO_EXPEDITE, OTTO_POLICY_PATH, OTTO_TURNAROUND}
            else:
                grants = set(company.grants_of(con, actor))
                if company.is_observer(con, actor):
                    grants.add(OTTO_VIEW)
        nonce = session.get("hoppie_csrf_scope")
        confirmed = request.method != "POST" or (nonce and request.headers.get("X-Otto-Confirmation") == nonce)
        if permission not in grants or not confirmed or not auth.same_origin_browser_request(app):
            app.logger.warning("Otto authorization denied for %s (%s)", actor or "anonymous", request.method)
            return None, set()
        return actor, grants

    def prepare_commit(con, body, actor, now):
        """Recalculate a reviewed release in this request's read snapshot."""
        requested = bounded_text(body.get("request_key"), "dispatch request identifier", 80)
        config = policy(con)
        if (not config["enabled"] or commitment_count(con) >= config["maximum"]
                or con.execute("SELECT 1 FROM otto_flights WHERE actor=? AND request_key=?", (actor, requested)).fetchone()):
            return None  # The writer handles idempotency and the current policy in its normal order.
        return prepare(con, body, context, now, actor)

    def commit_dispatch(con, body):
        rules = context["settings"]()
        snapshot = expected_error = None
        # Positioning and capture include extra authoritative work. Keep their
        # existing path and use snapshot promotion for ordinary staff releases.
        if (body.get("network") != positioning.MODE and not cargo_departures.enabled(rules)
                and "database_identity" in context and "_fleet_file_stamp" in context):
            started = time.monotonic()
            version = con.execute("PRAGMA data_version").fetchone()[0]
            database = context["database_identity"](context["DB_PATH"])
            fleet = context["_fleet_file_stamp"]()
            routes = context["ROUTES"]
            con.execute("BEGIN")
            planning_actor, _ = access(con, OTTO_DISPATCH)
            if planning_actor is None:
                return jsonify(error="Otto dispatch permission and confirmation are required."), 403
            now = clock()
            try:
                snapshot = prepare_commit(con, body, planning_actor, now)
            except (ValueError, otto_load.LoadError, dispatch.PackingError) as exc:
                expected_error = exc
            con.rollback()

        con.execute("BEGIN IMMEDIATE")
        actor, _ = access(con, OTTO_DISPATCH)
        if actor is None:
            return jsonify(error="Otto dispatch permission and confirmation are required."), 403
        try:
            if ((snapshot is not None or expected_error is not None)
                    and actor == planning_actor
                    and time.monotonic() - started < 2
                    and con.execute("PRAGMA data_version").fetchone()[0] == version
                    and context["database_identity"](context["DB_PATH"]) == database
                    and context["_fleet_file_stamp"]() == fleet and context["ROUTES"] is routes
                    and context["settings"]() == rules):
                if expected_error is not None:
                    raise expected_error
                return jsonify(id=commit(con, body, actor, context, now, prepared=snapshot))
            return jsonify(id=commit(con, body, actor, context, clock()))
        except otto_planning.AirspaceError as exc:
            con.rollback()
            return zone_error(exc, actor)

    import otto_priorities
    import otto_rotations

    otto_queue.register(app, context, access, clock)
    otto_navigation.register(app, context, access, clock)
    otto_rotations.register(app, context, access, clock)

    @app.get("/api/staff/otto/priorities")
    def staff_otto_priorities():
        try:
            with otto_priorities.snapshot(context) as con:
                actor, grants = access(con)
                if not actor:
                    return jsonify(error="Otto inspection permission is required."), 403
                can_dispatch = OTTO_DISPATCH in grants
                money = can_dispatch or otto_priorities.can_see_finance(con, auth.session_pilot(con))
                result = otto_priorities.search(con, context, request.args, clock(), actor, money=money)
                result["can_plan"] = can_dispatch and bool(policy(con)["enabled"])
                if not result["can_plan"]:
                    for row in result["rows"]:
                        row.pop("cargo_ids", None)
                        row.pop("review", None)
                return jsonify(result), 200, {"Cache-Control": "private, no-store"}
        except (sqlite3.Error, OSError, otto_priorities.Unavailable):
            return jsonify(error="The dispatch shortlist is temporarily unavailable. Refresh to try again."), 503
        except ValueError as error:
            return jsonify(error=str(error)), 400

    @app.get("/api/staff/otto")
    def staff_otto():
        with closing(db()) as con:
            actor, grants = access(con)
            if actor is None:
                return jsonify(error="Use an authorized Staff browser session."), 403
            if "airport_search" in request.args:
                airports = positioning.airport_search(context["AIRPORTS"], request.args["airport_search"])
                zones = airport_zones(con, (airport["icao"] for airport in airports))
                return jsonify(airports=[dict(airport, time_zone=zones[airport["icao"]]) for airport in airports])
            con.execute("BEGIN")
            network = dated.mode(con)["mode"]
            config = policy(con)
            count = commitment_count(con)
            tab = request.args.get("tab")
            money = OTTO_DISPATCH in grants or otto_priorities.can_see_finance(con, auth.session_pilot(con))
            filters = {key: request.args.get(key, "").strip()[:24] for key in ("status", "dep", "arr", "aircraft", "flight_number")}
            terms, values = ["1=1"], []
            for key, value in filters.items():
                if not value:
                    continue
                if key == "status" and value == "Recovery":
                    terms.append("""EXISTS (SELECT 1 FROM otto_audit WHERE flight_id=otto_flights.id
                                            AND event='retry_required')""" if tab == "history" else "issue IS NOT NULL")
                elif key == "aircraft":
                    terms.append("(aircraft=? OR registration=?)")
                    values.extend((value.upper(), value.upper()))
                else:
                    terms.append(f"{key}=?")
                    values.append(value if key == "status" else value.upper())
            if tab == "history":
                kind = request.args.get("operation")
                if kind in ("scheduled", "unscheduled"):
                    terms.append("source_id LIKE 'positioning:%'" if kind == "unscheduled"
                                 else "source_id NOT LIKE 'positioning:%'")
                load = request.args.get("load")
                if load in ("commercial", "positioning"):
                    terms.append("loading_mode=?")
                    values.append(load)
                completion = request.args.get("completion")
                if completion in ("normal", "expedited"):
                    terms.extend(("status='Completed'", "expedited_at IS NULL" if completion == "normal"
                                  else "expedited_at IS NOT NULL"))
                try:
                    history_terms, history_values, period = otto_history.filters(request.args, clock())
                except (ValueError, OverflowError):
                    return jsonify(error="Choose a valid UTC period and dates for Flight History."), 400
                if not money and request.args.get("result") == "revenue":
                    return jsonify(error="Finance access is required for the revenue filter."), 403
                terms.extend(history_terms)
                values.extend(history_values)
            historical_fields = f""", {otto_history.RECOVERY} AS had_recovery,
                CASE WHEN json_valid(detail) THEN json_array_length(detail,'$.booking.dispatch.shipments') END AS manifest_awbs,
                CASE WHEN json_valid(settlement) THEN json_extract(settlement,'$.costs') END AS settled_costs,
                CASE WHEN status='Completed' THEN CASE WHEN {otto_history.ALLOCATION} IS NULL THEN 'legacy' ELSE 'fin03' END END AS expense_basis,
                {otto_history.UNRESOLVED} AS unresolved_commercial,
                {otto_history.ALLOCATION} AS aircraft_allocation,
                CASE WHEN {otto_history.FIN03_COMPLETE} THEN revenue-cost END AS direct_contribution,
                CASE WHEN {otto_history.FIN03_COMPLETE} THEN cost+({otto_history.ALLOCATION}) END AS fully_allocated_expenses,
                CASE WHEN {otto_history.FIN03_COMPLETE} THEN revenue-cost-({otto_history.ALLOCATION}) END AS fully_allocated_contribution,
                expedite_reason""" if tab == "history" else ""
            listing = f"""SELECT {otto_history.UNRESOLVED_AWBS} AS unresolved_awbs,
                {otto_history.UNRESOLVED_LBS} AS unresolved_lbs,{otto_history.DEFERRED_AWBS} AS deferred_awbs,
                id,actor,CASE WHEN source_id LIKE '{positioning.PREFIX}%' THEN 'positioning'
                ELSE network END AS network,source_id,flight_number,registration,aircraft,dep,arr,
                committed_at,out_at,in_at,status,departed_at,arrived_at,completed_at,issue,revenue,cost,payload_lbs,
                loading_mode,expedited_at,expedited_by,block_min, {otto_history.NET} AS contribution,
                (settlement IS NOT NULL) AS has_settlement,
                COALESCE(json_extract(detail,'$.nav_plan.method'),planning_method) AS planning_method,attempts{historical_fields}
                FROM otto_flights WHERE {' AND '.join(terms)}"""
            summary = {r["status"]: r["total"] for r in con.execute(f"""SELECT status, COUNT(*) total
                       FROM otto_flights WHERE {ACTIVE} AND issue IS NULL GROUP BY status""")}
            summary["Recovery"] = con.execute(f"""SELECT
                (SELECT COUNT(*) FROM otto_flights WHERE {ACTIVE} AND issue IS NOT NULL) +
                (SELECT COUNT(*) FROM otto_rotation_dispatch WHERE status='hold' AND flight IS NULL)""").fetchone()[0]
            if tab in (None, "active"):
                now = clock()
                summary.update(fleet_locations.availability_counts(con, now))
            sort = request.args.get("sort", "in_at" if tab == "active" else "completed_at")
            if sort not in ("committed_at", "completed_at", "out_at", "in_at", "flight_number", "registration", "status", "payload_lbs", "contribution"):
                sort = "committed_at"
            direction = "ASC" if request.args.get("dir", "asc" if tab == "active" else "desc") == "asc" else "DESC"
            if not money and sort == "contribution":
                sort = "completed_at"
            urgent = "(issue IS NOT NULL) DESC, " if tab == "active" else ""
            sort_expression = HISTORY_TIME if sort == "completed_at" else sort
            order = f" ORDER BY {urgent}{sort_expression} {direction},id {direction}"
            history = None
            if tab == "history":
                where = ' AND '.join([*terms, f"NOT ({ACTIVE})"])
                if request.args.get("format") == "csv":
                    if not money:
                        return jsonify(error="Finance access is required for the history export."), 403
                    return otto_history.export(db, listing + f" AND NOT ({ACTIVE})", order, values)
                history = dict(otto_history.summary(con, where, values), period=period)
            order += " LIMIT ? OFFSET ?"
            page, size = page_args(request.args)
            if tab in ("active", "history"):
                condition = ACTIVE if tab == "active" else f"NOT ({ACTIVE})"
                total = history["matched"] if history is not None else con.execute(
                    f"SELECT COUNT(*) FROM otto_flights WHERE {' AND '.join(terms)} AND {condition}", values).fetchone()[0]
                page = min(page, max(1, math.ceil(total / size)))
                rows = con.execute(listing + f" AND {condition}" + order, (*values, size, (page-1)*size)).fetchall()
            elif tab in ("dispatch", "fleet", "routings", "priorities", "rotations", "settings"):
                rows, total = [], 0
            else:
                rows = con.execute(listing + f" AND {ACTIVE}" + order, (*values, 100, 0)).fetchall()
                if len(rows) < 100:
                    rows += con.execute(listing + f" AND NOT ({ACTIVE})" + order, (*values, 100-len(rows), 0)).fetchall()
                total = len(rows)
            flights = [dict(row) for row in rows]
            return jsonify(network=network, config=config, count=count, summary=summary, page=page, size=size,
                           total=total, history=history if money else None, flights=flights if money else operational_record(flights),
                           can_view_finance=money, can_dispatch=OTTO_DISPATCH in grants, now=clock(),
                           queue_enabled=otto_queue.enabled() and OTTO_DISPATCH in grants,
                           can_manage_policy=OTTO_POLICY_PATH in grants,
                           confirmation=auth.ensure_website_csrf_scope()
                           if grants & {OTTO_DISPATCH, OTTO_EXPEDITE, OTTO_POLICY_PATH, OTTO_TURNAROUND} else None)

    @app.get("/api/staff/otto/<flight_id>")
    def staff_otto_record(flight_id):
        with closing(db()) as con:
            actor, grants = access(con)
            if not actor:
                return jsonify(error="Use an authorized Staff browser session."), 403
            row = con.execute("SELECT * FROM otto_flights WHERE id=?", (flight_id,)).fetchone()
            if not row:
                return jsonify(error="The Otto flight was not found."), 404
            events = con.execute("""SELECT actor,event,occurred_at,processed_at,detail FROM otto_audit
                WHERE flight_id=? ORDER BY id DESC LIMIT 50""", (flight_id,)).fetchall()
            timing = {key: row[key] for key in ("committed_at","out_at","in_at","departed_at","arrived_at",
                       "completed_at","expedited_at","expedited_by","expedite_reason","block_min","actor","issue")}
            detail = json.loads(row["detail"])
            rotation = detail["booking"].get("mission", {}).get("soc_rotation") or {}
            manifest_ids = [item["shipment_id"] for item in detail["booking"]["dispatch"].get("shipments", ())
                            if item.get("shipment_id")]
            movements = [dict(r) for r in con.execute("""SELECT s.awb,m.from_station,m.to_station,m.event_time,m.status
                FROM json_each(?) item JOIN cargo_shipments s ON s.id=item.value
                JOIN cargo_movements m ON m.event_key='OTTO:' || ? || ':arrival:' || s.id
                ORDER BY m.event_time,s.awb""", (encode(manifest_ids), flight_id))]
            settlement = json.loads(row["settlement"]) if row["settlement"] else None
            accounting = (settlement or {}).get("cargo_revenue")
            entitlement = None
            if accounting:
                if "unresolved_awbs" in accounting:
                    entitlement = {key: accounting.get(key) for key in ("unresolved_awbs", "unresolved_lbs", "deferred_awbs")}
                elif accounting.get("shipments"):
                    entitlement = cargo_revenue.unresolved_summary(
                        detail["booking"]["dispatch"].get("shipments", ()), settlement)
            if settlement and settlement.get("total_cost") is not None:
                exceptions = (accounting or {}).get("exceptions") or {}
                incomplete = bool((entitlement or {}).get("unresolved_awbs")
                                  or exceptions.get("unresolved") or exceptions.get("external_unresolved"))
                settlement["finance"] = economics.expense_view(settlement, row["block_min"], incomplete=incomplete)
            money = OTTO_DISPATCH in grants or otto_priorities.can_see_finance(con, auth.session_pilot(con))
            record = dict(id=flight_id, status=row["status"], release=release_view(con, detail), movements=movements,
                           can_view_finance=money,
                           settlement_entitlement=entitlement,
                           timing=timing, can_expedite=OTTO_EXPEDITE in grants and may_expedite(row, clock()),
                           events=[dict(event) | {"detail": json.loads(event["detail"])}
                                   for event in reversed(events) if event["event"] != "turnaround_completed_now"
                                   or OTTO_TURNAROUND in grants],
                           settlement=settlement)
            turnaround = con.execute("SELECT * FROM aircraft_turnarounds WHERE flight_id=?", (flight_id,)).fetchone()
            record["turnaround"] = dict(turnaround) if turnaround else None
            record["can_complete_turnaround"] = bool(turnaround and turnaround["ready_at"] > clock()
                                                      and OTTO_TURNAROUND in grants)
            if isinstance(rotation.get("index"), int):
                record["rotation_sector"] = {"number": rotation["index"] + 1, "count": rotation.get("count")}
            if not money and settlement:
                record["settlement"] = {key: settlement.get(key) for key in ("fuel_settlement", "modeled_arrival_fuel_lbs")}
            return jsonify(record if money else {**operational_record(record), "can_view_finance": False})

    @app.get("/api/staff/otto/schedules")
    def staff_otto_schedules():
        with closing(db()) as con:
            actor, _ = access(con, OTTO_DISPATCH)
            if not actor:
                return jsonify(error="Otto dispatch permission is required."), 403
            if not policy(con)["enabled"]:
                return jsonify(error="Otto is disabled in Feature Management."), 409
            network = dated.mode(con)["mode"]
            return (jsonify(network=network, **schedules_for(con, context, network, request.args, clock())),
                    200, {"Cache-Control": "private, no-store"})

    def warehouse_planning(con, rules, origin, destination):
        config = cargo_management.runtime(con, rules, cargo_orders.policy(rules))[0]
        return warehouses.airport_capacities(con, config, (origin, destination), unified=cargo_orders.enabled(rules))

    @app.get("/api/va/fleet-locations")
    def pilot_fleet_locations():
        with closing(db()) as con:
            con.execute("BEGIN")
            if not auth.session_pilot(con) or not auth.same_origin_browser_request(app):
                return jsonify(error="Sign in as a pilot to see fleet locations."), 403
            code = request.args.get("type", "")
            if not code or code not in context["schedule_fleet"]():
                return jsonify(error="Choose a fleet type."), 404
            return jsonify(fleet_locations.snapshot(con, context, clock(), code=code)), 200, {
                "Cache-Control": "private, no-store"}

    @app.get("/api/staff/otto/fleet-locations")
    def staff_otto_fleet_locations():
        with closing(db()) as con:
            con.execute("BEGIN")
            actor, grants = access(con)
            if not actor:
                return jsonify(error="Otto inspection permission is required."), 403
            result = fleet_locations.snapshot(con, context, clock(), staff=True)
            return jsonify(**result, can_complete_turnaround=OTTO_TURNAROUND in grants,
                           can_plan=OTTO_DISPATCH in grants and bool(policy(con)["enabled"])), 200, {
                "Cache-Control": "private, no-store"}

    @app.get("/api/staff/otto/options")
    def staff_otto_options():
        with closing(db()) as con, con:
            con.execute("BEGIN")
            actor, _ = access(con, OTTO_DISPATCH)
            if not actor:
                return jsonify(error="Otto dispatch permission is required."), 403
            if not policy(con)["enabled"]:
                return jsonify(error="Otto is disabled in Feature Management."), 409
            now = clock()
            if request.args.get("origins") == "scheduled":
                stations, ready = fleet_locations.origins(fleet_locations.snapshot(con, context, now, staff=True, scheduled=True))
                ready_tails = [{key: row[key] for key in ("reg", "type", "location", "ready_at")} for row in ready]
                return jsonify(aircraft=ready_tails, origins=stations), 200, {"Cache-Control": "private, no-store"}
            if request.args.get("network") == positioning.MODE:
                reg, arrival = request.args.get("registration"), request.args.get("destination")
                if reg or arrival:
                    try:
                        frame, profile, _ = positioning.frame_for(con, reg, context, now, planning=True)
                        origin = positioning.airport(context, frame["location"], profile)
                        destination = positioning.airport(context, arrival, profile)
                        if origin["icao"] == destination["icao"]:
                            raise ValueError("The aircraft is already at the destination.")
                        blocked = []
                        freight = otto_cargo.shipments(con, origin["icao"], destination["icao"],
                            context["scheduled_connectivity"](con), now, otto_cargo.scope(request.args), blocked=blocked)
                        distance = positioning.route_distance(context, origin, destination)
                        return jsonify(cargo=otto_cargo.cargo_rows(con, freight, origin["icao"], destination["icao"]), now=now,
                                       cargo_manifest_exclusions=blocked,
                                       warehouses=warehouse_planning(con, context["settings"](), origin["icao"], destination["icao"]),
                                       range_advisory=aircraft_performance.range_advisory(profile, distance),
                                       max_payload_lbs=profile["max_payload_lbs"],
                                       volume_m3=volume.effective_capacity_m3(profile) if volume.enabled(context["settings"]()) else None)
                    except ValueError as exc:
                        return jsonify(error=str(exc)), 409
                snapshot = fleet_locations.snapshot(con, context, now, staff=True)
                stations, ready = fleet_locations.origins(snapshot)
                frames = [{key: row[key] for key in ("reg", "type", "location", "status", "ready_at")} for row in ready]
                zones = airport_zones(con, (station["icao"] for station in stations))
                return jsonify(aircraft=frames, origins=stations, airport_zones=zones), 200, {
                    "Cache-Control": "private, no-store"}
            try:
                rules = context["settings"]()
                network, _, mission, out, arrive, flight = source(con, request.args, context, now, rules)
                mission, unified = scheduled_cargo_offer(context, mission, rules)
                option_details = {}
                departure = max(now, out or now)
                zone = context["flight_zone"](mission, at=departure, end_at=arrive, con=con)
                if zone and zone["level"] == "caution":
                    zone = dict(zone, text="Caution area (" + ", ".join(item["name"] for item in zone["zones"]) + ").")
                registration = request.args.get("registration")
                if registration:
                    frame = aircraft(con, mission, registration, context, rules, now, departure=out)
                    profile = context["FLEET"][frame["type"]]
                    volume_m3 = volume.effective_capacity_m3(profile) if volume.enabled(rules) else None
                    distance = positioning.route_distance(context, mission["origin"], mission["destination"])
                    option_details["range_advisory"] = aircraft_performance.range_advisory(profile, distance)
                    try:
                        planning = dict(request.args)
                        planning["allow_estimated"] = request.args.get("allow_estimated") != "false"
                        if planning.get("planning_method") == "simbrief":
                            planning["planning_method"] = "estimated"
                        nav = navigation(con, frame, mission, planning, context, at=departure)
                        _, _, plan, block, room, fob, reason = flight_plan(
                            con, frame, mission, network, context, rules, now, nav=nav, departure=departure)
                        route = dict(nav, route_points=nav["points"])
                        zone = context["flight_zone"](mission, route, at=departure, end_at=departure + block * 60, con=con)
                        if zone and zone["level"] == "restricted":
                            raise otto_planning.AirspaceError(zone)
                    except ValueError as exc:
                        return jsonify(estimated_error=str(exc), room_lbs=profile["max_payload_lbs"], max_payload_lbs=profile["max_payload_lbs"],
                                       volume_m3=volume_m3, location=frame["location"], zone=zone, **option_details)
                    suggestion = (allocate_cargo(con, context, mission, frame["type"], room, rules, now,
                                                 arrival_at=departure + block * 60)[0]
                                  if unified and request.args.get("automatic") == "1" else [])
                    return jsonify(automatic_cargo_ids=[item["id"] for item in suggestion],
                                   block_min=block, estimated_in=departure + block * 60,
                                   planning_method=nav["method"], planning_source=nav.get("provenance"),
                                   estimated_fallback=planning.get("planning_method") == "auto" and nav["method"] == "estimated",
                                   room_lbs=room, max_payload_lbs=profile["max_payload_lbs"],
                                   fuel=plan["fuel"], location=frame["location"],
                                   onboard_fuel_lbs=fob, fuel_reason=reason, zone=zone,
                                   uplift_lbs=plan["fuel"]["block"] - fob if fob is not None else None,
                                   volume_m3=volume_m3, **option_details)
                frames, rejected = [], []
                origin = mission["origin"]["icao"]
                destination = mission["destination"]["icao"]
                option_details["airport_zones"] = airport_zones(con, (origin, destination))
                option_details["warehouses"] = warehouse_planning(con, rules, origin, destination)
                fleet = context["schedule_fleet"]()
                estimate = scheduled_aircraft.estimator(context, fleet)
                for row in con.execute("""SELECT * FROM airframes WHERE location=? AND status='Available'
                                           AND asset_id IS NOT NULL ORDER BY reg""", (origin,)):
                    turnaround = aircraft_turnaround.open_turnaround(con, row["asset_id"], now)
                    available_at = turnaround["ready_at"] if turnaround else None
                    candidate_departure = out if out is not None else available_at
                    problem = (scheduled_aircraft.commitment_problem(con, row, now, departure=candidate_departure) or
                               scheduled_aircraft.operating_problem(dict(row), mission, context, rules, estimate, fleet=fleet,
                                                                     con=con, now=now, departure=candidate_departure))
                    if problem:
                        rejected.append(f"{row['reg']}: {problem}")
                    else:
                        frames.append(dict(reg=row["reg"], type=row["type"],
                                           scheduled_type=row["type"] in mission.get("preferred_aircraft", mission["aircraft"]),
                                           **({"ready_at": available_at} if available_at is not None else {})))
                frames.sort(key=lambda frame: (not frame["scheduled_type"], frame["reg"]))
                aircraft_issue = None
                if not frames:
                    aircraft_issue = (f"No available aircraft at {origin} meets this route's requirements. " + " ".join(rejected[:3])
                                      if rejected else f"No aircraft at {origin} is marked Available for dispatch.")
                cargo_scope = (otto_cargo.scope(request.args) if context.get("otto_cargo_consolidation")
                               else otto_cargo.ROUTE_COMPATIBLE)
                blocked = []
                freight = otto_cargo.shipments(con, origin, mission["destination"]["icao"],
                    context["scheduled_connectivity"](con), now, cargo_scope, mission=mission if unified else None, blocked=blocked)
                eligible = otto_cargo.cargo_rows(con, freight, origin, mission["destination"]["icao"])
            except ValueError as exc:
                return jsonify(error=str(exc)), 409
            return jsonify(flight=flight, scheduled_out=out, scheduled_in=arrive, aircraft=frames,
                           aircraft_issue=aircraft_issue, cargo=eligible, zone=zone, now=now,
                           cargo_manifest_exclusions=blocked,
                           unified_persistent_cargo=unified, **option_details)

    def zone_error(exc, actor):
        app.logger.info("Otto airspace review for %s: %s", actor,
                        ",".join(zone["id"] for zone in exc.assessment["zones"]))
        return jsonify(error=str(exc), zone=exc.assessment, zone_confirmation=exc.confirmation,
                       **({"sector": exc.sector} if hasattr(exc, "sector") else {})), 409

    @app.post("/api/staff/otto/plan")
    def staff_otto_plan():
        body = request.get_json(silent=True)
        if not isinstance(body, dict) or body.get("action") not in ("route", "generate", "import", "discard"):
            return jsonify(error="Choose a positioning route or a SimBrief OFP action."), 400
        actor = None
        try:
            with closing(db()) as con:
                actor, _ = access(con, OTTO_DISPATCH)
                if actor is None:
                    return jsonify(error="Otto dispatch permission and confirmation are required."), 403
                if not policy(con)["enabled"]:
                    raise ValueError("Otto is disabled in Feature Management.")
                now = clock()
                if body.get("action") == "discard":
                    route, _, _, _ = positioning.route_for(con,body.get("route_token"),actor,context,now)
                    with con:
                        con.execute("BEGIN IMMEDIATE")
                        soc_positioning_numbers.release(con,route["id"],actor,now,uncommitted=True)
                    return jsonify(ok=True)
                if body.get("action") == "route":
                    if body.get("network") != positioning.MODE:
                        raise ValueError("Choose unscheduled positioning to plan an itinerary.")
                    departure = legacy_time(body.get("departure"), now)
                    frame, profile, _ = positioning.frame_for(con, body.get("registration"), context, now)
                    origin = positioning.airport(context, frame["location"], profile)["icao"]
                    destination = positioning.airport(context, body.get("destination"), profile)["icao"]
                    mode = body.get("loading_mode", "positioning")
                    selected, payload = selected_cargo(con, body, context, now, origin, destination, mode)
                    result = positioning.plan_route(con, body, context, now, actor, departure, loading_mode=mode,
                                                    payload=payload, cargo_versions=otto_cargo.versions(selected))
                    return jsonify(**result, airport_zones=itinerary_zones(con, result["route"]["sectors"]))
                if body.get("network") == positioning.MODE:
                    route, frame, profile, rules = positioning.route_for(con, body.get("route_token"), actor, context, now)
                    index = body.get("sector")
                    if type(index) is not int or not 0 <= index < len(route["sectors"]):
                        raise ValueError("Choose a sector of the reviewed itinerary.")
                    mode, selected = itinerary_cargo(con, body, context, now, route)
                    release = positioning_release(context, route, frame, profile, rules, index, mode, selected)
                elif body.get("rotation") is not None:
                    release = otto_rotations.import_inputs(con, context, body, actor, now)
                else:
                    release = release_inputs(con, body, context, now)
            frame = release.frame
            profile = context["FLEET"][frame["type"]]
            depart = release.schedule["out"]
            filing_number = getattr(release, "filing_number", release.number)
            flight_payload = release.payload
            if release.mode == "commercial" and release.selected:
                packing = packing_booking(release, release.mission, now)
                manifest, _, _ = otto_load.pack(context, packing, release.selected, release.payload,
                                                 profile["max_payload_lbs"], profile, release.rules)
                flight_payload = manifest["weights"]["payload_lbs"]
            if body["action"] == "generate":
                params = otto_planning.generation_params(
                    context, profile, filing_number, frame, release.mission, flight_payload, depart or now, actor)
                if key := body.get("preferred_for_simbrief"):
                    if body.get("simbrief_route_authorized") is not True:
                        raise ValueError("Confirm that this routing may be shared with SimBrief.")
                    if not isinstance(key,str) or len(key)!=32:
                        raise ValueError("Choose a saved preferred routing.")
                    with closing(db()) as con:
                        preferred = otto_navigation.lookup(con,context,release.mission,frame["type"],key)
                    if not preferred or not preferred["route"]:
                        raise ValueError("The selected preferred routing is unavailable for this sector.")
                    risk = otto_navigation.assessment(context, release.mission, preferred, at=max(now, depart or now))
                    if risk and risk["level"]=="restricted":
                        raise ValueError(risk["text"])
                    from nav_reference import route_tokens
                    original = preferred.get("original_route") if preferred.get("validation_status")!="partial" else None
                    params["route"] = " ".join(route_tokens(original or preferred["route"],
                                               release.mission["origin"]["icao"],release.mission["destination"]["icao"]))
                if not context["simbrief_api_key"]():
                    return jsonify(params=params, signed=False)
                # SimBrief's existing plan ID uses the timestamp and sector/type. Allocate
                # distinct timestamps for simultaneous Otto plans, including across workers.
                with closing(db()) as con, con:
                    con.execute("BEGIN IMMEDIATE")
                    if not policy(con)["enabled"]:
                        raise ValueError("Otto is disabled in Feature Management.")
                    previous = con.execute("SELECT timestamp FROM otto_simbrief_clock WHERE id=1").fetchone()[0]
                    timestamp = max(int(now), previous+1)
                    if timestamp > now+60:
                        raise ValueError("Many SimBrief plans are being prepared. Try again shortly.")
                    con.execute("UPDATE otto_simbrief_clock SET timestamp=? WHERE id=1", (timestamp,))
                params["static_id"] = "PAC_OTTO_" + uuid4().hex
                return jsonify(params=params, signed=True, timestamp=timestamp)
            document, provenance = otto_planning.load_document(context, body, actor)
            plan = otto_planning.normalize(
                document, provenance, release.mission, frame, profile, flight_payload, depart, now, context, filing_number,
                selected=release.selected)
            assess_plan(context, release, plan, actor, now=now)
            with closing(db()) as con:
                _, _, _, _, room, fob, _ = flight_plan(
                    con, frame, release.mission, release.schedule["network"], context, release.rules, now, plan,
                    departure=release.schedule["out"])
            otto_load.payload_limit(release.selected, room, f"The OFP fuel load leaves only {room:,} lb of allowable payload.")
            if flight_payload > room:
                raise ValueError("The OFP fuel load cannot lift the selected freight and ULD equipment.")
            token = otto_planning.seal().dumps(dict(inputs=plan_inputs(release, actor), plan=plan))
            return jsonify(plan_token=token, plan=dict(identity=plan["identity"], route=plan["route"],
                           distance_nm=plan["distance_nm"], block_min=plan["block_seconds"]/60,
                           range_advisory=aircraft_performance.range_advisory(profile, plan["distance_nm"]),
                           airborne_min=plan["airborne_seconds"]/60, room_lbs=room, fuel=plan["fuel"],
                           onboard_fuel_lbs=fob, uplift_lbs=plan["fuel"]["block"]-fob if fob is not None else None))
        except otto_planning.AirspaceError as exc:
            return zone_error(exc, actor)
        except otto_load.LoadError as exc:
            return jsonify(error=str(exc), loading=exc.loading), 409
        except ValueError as exc:
            return jsonify(error=str(exc)), 409

    @app.post("/api/staff/otto/dispatch")
    @app.post("/api/staff/otto/loadsheet")
    def staff_otto_dispatch():
        body = request.get_json(silent=True)
        loadsheet = request.path.endswith("/loadsheet")
        if not isinstance(body, dict) or (not loadsheet and body.get("action") not in ("preview", "commit")):
            return jsonify(error="Supply dispatch inputs." if loadsheet else "Choose preview or commit."), 400
        try:
            with closing(db()) as con, con:
                changing = not loadsheet and body["action"] == "commit"
                if changing and otto_queue.enabled():
                    con.execute("PRAGMA busy_timeout=1500")
                    con.execute("BEGIN IMMEDIATE")
                    actor, _ = access(con, OTTO_DISPATCH)
                    if actor is None:
                        return jsonify(error="Otto dispatch permission and confirmation are required."), 403
                    return otto_queue.acknowledgment(otto_queue.enqueue(con, "dispatch", body, actor, clock()))
                if changing:
                    if otto_queue.pending(con):
                        raise ValueError("Drain the Otto queue before switching to inline dispatch.")
                    return commit_dispatch(con, body)
                con.execute("BEGIN")
                actor, _ = access(con, OTTO_DISPATCH)
                if actor is None:
                    return jsonify(error="Otto dispatch permission and confirmation are required."), 403
                now = clock()
                if not policy(con)["enabled"]:
                    raise ValueError("Otto is disabled in Feature Management.")
                if loadsheet:
                    if body.get("network") == positioning.MODE:
                        return jsonify(prepare_positioning(con, body, context, now, actor, load_only=True))
                    release = release_inputs(con, body, context, now, measure=False)
                    detail = prepare_release(con, body, context, now, actor, release, load_only=True)
                    return jsonify(loadsheet=otto_load.view(detail), cargo_ids=[item["id"] for item in release.selected])
                return jsonify(release_view(con, prepare(con, body, context, now, actor), itinerary_loads=True))
        except otto_planning.AirspaceError as exc:
            return zone_error(exc, actor)
        except otto_load.LoadError as exc:
            return jsonify(error=str(exc), loading=exc.loading), 409
        except dispatch.PackingError as exc:
            return jsonify(error=str(exc), loading=dict(reason=exc.reason, awbs=[exc.awb])), 409
        except ValueError as exc:
            return jsonify(error=str(exc)), 409
        except sqlite3.IntegrityError:
            return jsonify(error="A competing commitment took a requested resource. Refresh the release."), 409

        except sqlite3.OperationalError as exc:
            if not otto_queue.enabled() or not otto_queue.busy(exc):
                raise
            return jsonify(error="Otto queue is temporarily busy. Resubmit this request."), 503

    @app.post("/api/staff/otto/<flight_id>/recovery")
    def staff_otto_recovery(flight_id):
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return jsonify(error="Supply an action and reason."), 400
        try:
            with closing(db()) as con, con:
                con.execute("BEGIN IMMEDIATE")
                actor, _ = access(con, OTTO_DISPATCH)
                if actor is None:
                    return jsonify(error="Otto recovery permission and confirmation are required."), 403
                row = con.execute("SELECT * FROM otto_flights WHERE id=?", (flight_id,)).fetchone()
                if row is None:
                    return jsonify(error="The Otto flight was not found."), 404
                recover(con, row, actor, body, clock())
            return jsonify(ok=True)
        except ValueError as exc:
            return jsonify(error=str(exc)), 409

    @app.post("/api/staff/otto/<flight_id>/expedite")
    def staff_otto_expedite(flight_id):
        try:
            with closing(db()) as con, con:
                con.execute("BEGIN IMMEDIATE")
                actor, _ = access(con, OTTO_EXPEDITE)
                if actor is None:
                    return jsonify(error="Otto expedited arrival permission and confirmation are required."), 403
                body = request.get_json(silent=True)
                if not isinstance(body, dict):
                    raise ValueError("Confirm the expedited arrival and give a reason.")
                row = con.execute("SELECT * FROM otto_flights WHERE id=?", (flight_id,)).fetchone()
                if row is None:
                    return jsonify(error="The Otto flight was not found."), 404
                expedite(con, row, actor, body, clock())
            return jsonify(ok=True), 202
        except ValueError as exc:
            return jsonify(error=str(exc)), 409

    @app.post("/api/staff/otto/<flight_id>/turnaround")
    def staff_otto_complete_turnaround(flight_id):
        try:
            with closing(db()) as con, con:
                con.execute("BEGIN IMMEDIATE")
                actor, _ = access(con, OTTO_TURNAROUND)
                if actor is None:
                    return jsonify(error="Turnaround permission and confirmation are required."), 403
                body = request.get_json(silent=True)
                if not isinstance(body, dict) or body.get("confirmed") is not True:
                    raise ValueError("Confirm completion of ground turnaround and enter a reason.")
                reason = bounded_text(body.get("reason"), "operational reason", 240)
                now = clock()
                turnaround = aircraft_turnaround.complete(con, flight_id, actor, reason, now, audit)
                otto_rotations.turnaround_completed_now(con, flight_id, now)
                con.execute("""UPDATE otto_flights SET next_at=MAX(out_at,?)
                    WHERE asset_id=? AND status='Committed' AND issue IS NULL AND next_at=? AND next_at>out_at""",
                    (now, turnaround["asset_id"], turnaround["ready_at"]))
            return jsonify(ok=True, ready_at=now)
        except ValueError as exc:
            return jsonify(error=str(exc)), 409

    @app.route(OTTO_POLICY_PATH, methods=["GET", "POST"])
    def staff_otto_policy():
        changing = request.method == "POST"
        try:
            with closing(db()) as con, con:
                con.execute("BEGIN IMMEDIATE" if changing else "BEGIN")
                actor, _ = access(con, OTTO_POLICY_PATH)
                if actor is None:
                    return jsonify(error="An authorized administrator must manage Otto policy."), 403
                current = policy(con)
                if changing:
                    body = request.get_json(silent=True)
                    if isinstance(body, dict) and body.get("section") == "turnaround":
                        aircraft_turnaround.configure(con, context["FLEET"], body, actor, clock(), audit)
                        return jsonify(turnaround=aircraft_turnaround.policy(con, context["FLEET"]))
                    if (not isinstance(body, dict) or type(body.get("enabled")) is not bool
                            or type(body.get("maximum")) is not int or not 1 <= body["maximum"] <= 100
                            or body.get("confirmed") is not True):
                        return jsonify(error="Confirm enablement and a commitment limit from 1 to 100."), 400
                    if body.get("revision") != current["revision"]:
                        raise ValueError("Otto policy changed. Reload and review the current policy.")
                    reason = bounded_text(body.get("reason"), "reason", 240)
                    requested = (body["enabled"], body["maximum"])
                    if requested != (current["enabled"], current["maximum"]):
                        con.execute("UPDATE otto_policy SET enabled=?,maximum=?,revision=revision+1 WHERE id=1",
                                    requested)
                        now = clock()
                        audit(con, None, actor, "policy", now, now,
                              {"previous": current, "current": policy(con), "reason": reason})
                return jsonify(**policy(con), turnaround=aircraft_turnaround.policy(con, context["FLEET"]),
                               turnaround_types=sorted(context["FLEET"]), confirmation=auth.ensure_website_csrf_scope())
        except ValueError as exc:
            return jsonify(error=str(exc)), 409
