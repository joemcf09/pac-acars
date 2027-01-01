"""Map PAC source fields to the pinned Planning API 1.0.0 schemas."""

from datetime import datetime, timedelta
from decimal import Decimal
from math import isfinite
import re

from planning_credentials import iso
from planning_history import group_id
from schedule_operations import ordinary_route

KG_PER_LB = 0.45359237
METRES_PER_FOOT = 0.3048


def nonnegative(value):
    return value if type(value) in (int, float) and isfinite(value) and value >= 0 else None


def kg(pounds):
    weight = nonnegative(pounds)
    return weight * KG_PER_LB if weight is not None else None


def decimal(value):
    return format(Decimal(str(value)), "f")


def common(source_id, status, updated_at=None):
    return {"source_id": source_id, "status": status, "source_updated_at": updated_at}


def airport_code(code, data):
    return code if code in data.context["AIRPORTS"] else None


def valid_code(code, pattern):
    return code if isinstance(code, str) and re.fullmatch(pattern, code) else None


def clock(value):
    return value + ":00" if value and len(value) == 5 else value


def basic(record):
    return record["operating_model"] == "basic"


def service_id(identity, weekday):
    return f"{identity}:weekday:{weekday}" if weekday is not None else identity


class Projection:
    def __init__(self, data):
        self.data = data
        self.warnings = {}

    def warn(self, code, message):
        self.warnings[code] = {"code": code, "message": message}

    def organization(self):
        org, = self.data.organization()
        yield {"source_id": org["id"], "name": org["name"], "icao_designator": org["icao"], "iata_designator": org["iata"],
               "callsign": org["callsign"], "headquarters": org["headquarters_airport_id"], "currency": org["currency"],
               "preferred_units": org["measurement_system"], "default_timezone": org["default_timezone"],
               "operating_day_timezone": None, "operating_day_start": None, "supported_schedule_modes": org["scheduling_models"],
               "logo_url": None, "source_updated_at": None}

    def airports(self):
        for row in self.data.airports():
            if not row["name"]:
                self.warn("airport_name_missing", "Unnamed airport reference records were omitted.")
                continue
            yield {**common(row["id"], "active"), "icao": valid_code(row["icao"], r"[A-Z0-9]{3,4}"),
                   "iata": row["iata"], "name": row["name"], "city": row["city"] or None,
                   "country_code": valid_code(row["country"], r"[A-Z]{2}"), "latitude_deg": row["latitude_deg"],
                   "longitude_deg": row["longitude_deg"], "elevation_ft": row["elevation_ft"], "timezone": row["timezone"]}

    def stations(self):
        for row in self.data.stations():
            role = "station"
            if row["hub_classification"] in ("founding", "opened", "closed"):
                role = "primary_hub" if row["airport_id"] == "KCVG" else "secondary_hub"
            yield {**common(row["id"], "active" if row["active"] else "inactive", row["hub_closed_at"] or row["hub_opened_at"]),
                   "airport_id": row["airport_id"], "role": role, "division_ids": [], "min_ground_minutes": None,
                   "cargo_handling_minutes": None, "notes": None,
                   "hub_classification": row["hub_classification"], "modeled_warehouse_capacity_kg": kg(row["modeled_warehouse_capacity_lbs"])}

    def fleet_types(self):
        for row in self.data.fleet_types():
            profile = self.data.fleet[row["id"]]
            # PAC's reference describes configuration in the verified fleet name for several types.
            label = row["name"].upper()
            description = str(profile.get("description") or "").lower()
            manufacturer = next((name for name in ("Boeing", "Airbus", "McDonnell Douglas")
                                 if row["name"].startswith(name + " ")), None)
            configuration = ("converted_freighter" if "converted" in description or any(
                tag in label for tag in ("BCF", "BDSF", "P2F", "PCF"))
                else "factory_freighter" if row["id"] in {"A306F", "B77F", "B748F", "MD11F", "B763F", "B742F", "B744F"}
                and not profile.get("custom_type") else "unknown")
            runway = nonnegative(row["minimum_runway_length_ft"])
            yield {**common(row["id"], "active" if row["active"] else "retired"), "code": row["id"],
                   "icao_type": row["icao"], "manufacturer": profile.get("manufacturer") or manufacturer, "model": row["name"],
                   "variant": profile.get("variant"), "engine_variant": row["engine_description"], "configuration": configuration,
                   "operating_empty_weight_kg": kg(profile.get("oew_lbs")), "mtow_kg": kg(row["mtow_lbs"]),
                   "mlw_kg": kg(row["max_landing_weight_lbs"]), "max_payload_kg": kg(row["max_payload_lbs"]),
                   "fuel_capacity_kg": kg(row["usable_fuel_lbs"]), "cruise_speed_kt": nonnegative(row["cruise_speed_ktas"]),
                   "nominal_range_nm": nonnegative(row["nominal_range_nm"]), "range_observations": [],
                   "min_runway_m": runway * METRES_PER_FOOT if runway is not None else None, "default_turnaround_minutes": None,
                   "weights_source": row["weights_source"], "fuel_capacity_source": row["fuel_capacity_source"]}

    def fleet_subfleets(self):
        for row in self.data.subfleets():
            yield {**common(row["id"], "active" if row["active"] else "retired"), "code": row["code"],
                   "name": row["name"], "fleet_type_id": row["type_id"], "division_id": row["division"],
                   "division_name": row["division"], "service_categories": [], "notes": None}

    def fleet_airframes(self):
        for row in self.data.airframes():
            if not row["id"] or not row["type_id"] or not row["registration"]:
                self.warn("airframe_identity_missing", "Airframes without a stable identity, type or registration were omitted.")
                continue
            lifecycle = ("retired" if row["retired"] else "inactive" if row["stored_status"] in ("Stored", "Delivery", "On order")
                         else "active" if row["stored_status"] else "unknown")
            observed, state = row["observed_position"], row["availability"]
            if observed != "airborne":
                if state in ("maintenance", "grounded"):
                    observed = "maintenance"
                elif observed == "unknown" and state in ("unavailable", "reserved"):
                    observed = "unavailable" if state == "unavailable" else "unknown"
            yield {**common(row["id"], lifecycle, row["observed_at"]), "registration": row["registration"],
                   "fleet_type_id": row["type_id"], "subfleet_id": row["subfleet_id"], "home_airport_id": row["home_base_airport_id"],
                   "observed_airport_id": airport_code(row["observed_airport_id"], self.data),
                   "observed_at": row["observed_at"], "observed_state": observed,
                   "availability": state if state in ("available", "unknown") else "unavailable",
                   "ownership": {None: "unknown", "owned": "owned", "leased": "dry_lease", "wet_lease": "wet_lease"}.get(row["ownership"], "other"),
                   "total_hours": nonnegative(row["hours"]), "total_cycles": nonnegative(row["cycles"]),
                   "last_recorded_airport_id": row["last_recorded_airport_id"], "maintenance_state": row["maintenance_state"]}

    def routes(self):
        for row in self.data.routes():
            state = row["lifecycle"]
            yield {**common(row["id"], "active" if row["active"] else state if state in ("retired", "suspended") else "inactive"),
                   "origin_airport_id": row["origin"], "destination_airport_id": row["destination"], "category": row["category"],
                   "source_model": "legacy" if row["source"] == "legacy_catalogue" else "soc",
                   "eligible_fleet_type_ids": row["eligible_type_ids"], "eligible_subfleet_ids": [],
                   "eligible_division_ids": row["eligible_divisions"], "distance_nm": nonnegative(row["distance_nm"]),
                   "preferred_route": None, "notes": None, "source_lifecycle": state,
                   "gravel_kit_required": row["gravel_kit_required"]}

    def schedule_groups(self):
        for row in self.data.schedule_groups():
            yield {**common("group:" + row["id"], "active" if row["active"] else "inactive"), "name": row["name"],
                   "description": None, "category": None, "division_id": None, "effective_from": None, "effective_to": None}

    def schedules(self):
        if self.data.mode == "legacy":
            yield from self.legacy_schedules()
        for service in self.data.schedules():
            untimed = basic(service)
            source_model = service["operating_model"]
            if not untimed and any(not leg["departure_clock"] or leg["departure_day_offset"] < 0 for leg in service["sectors"]):
                self.warn("advanced_clock_unrepresentable", "Advanced schedules with unavailable clocks or negative departure offsets were omitted.")
                continue
            lifecycle = service["lifecycle"]
            state = "active" if service["active"] else lifecycle if lifecycle in ("suspended", "retired") else "inactive"
            days = [(None, service["flight_number"])] if untimed else [
                (row["weekday"] + 1, row["number"]) for row in service["weekday_flight_numbers"]]
            if not days or any(number is None for _, number in days):
                self.warn("service_number_missing", "Services without a published flight number were omitted.")
                continue
            sectors = []
            for leg in service["sectors"]:
                departure = clock(leg["departure_clock"])
                offset, block = leg["departure_day_offset"], leg["block_minutes"]
                arrival, arrival_offset = None, None
                if departure and service["time_basis"] == "utc":
                    hour, minute, second = map(int, departure.split(":"))
                    arrival_offset, at = divmod(offset * 1440 + hour * 60 + minute + block, 1440)
                    arrival = f"{at // 60:02}:{at % 60:02}:{second:02}"
                route = self.data.context["ROUTES"].get(leg["legacy_route_id"], {})
                sectors.append({"sequence": leg["sequence"], "route_id": f"soc:{service['id']}:{leg['sequence']}",
                    "origin_airport_id": leg["origin"], "destination_airport_id": leg["destination"],
                    "distance_nm": nonnegative(route.get("distance_nm")), "block_minutes": block,
                    "minimum_ground_minutes": leg["minimum_ground_minutes"], "departure_clock": departure,
                    "arrival_clock": arrival, "departure_day_offset": offset, "arrival_day_offset": arrival_offset,
                    "arrival_role": "unknown", "origin_timezone": leg["origin_timezone"], "destination_timezone": leg["destination_timezone"]})
            for weekday, number in days:
                yield {**common(service_id(service["id"], weekday), state, service["updated_at"]),
                       "airline_namespace": service["namespace"], "flight_number": str(number), "operating_model": source_model,
                       "publication_state": "published", "category": service["category"],
                       "schedule_group_id": "group:" + service["group_id"] if service["group_id"] else None,
                       "effective_from": service["effective_from"], "effective_to": service["effective_through"],
                       "operating_weekdays": None if weekday is None else [weekday],
                       "clock_basis": "airport_local" if service["time_basis"] == "local" else service["time_basis"] or "unknown",
                       "opportunities_per_operational_day": None, "eligible_fleet_type_ids": sorted({
                           code for leg in service["sectors"] for code in leg["eligible_type_ids"]}),
                       "eligible_subfleet_ids": [], "eligible_division_ids": sorted({
                           division for leg in service["sectors"] for division in leg["eligible_divisions"]}),
                       "sectors": sectors, "notes": None, "suspended_periods": service["suspensions"],
                       "source_service_id": service["id"], "date_exceptions": service["date_exceptions"]}

    def legacy_schedules(self):
        for code, route in self.data.context["ROUTES"].items():
            number = re.fullmatch(r"([A-Z]+)([0-9]+)", code)
            if not ordinary_route(route):
                continue
            if not number:
                self.warn("legacy_number_unresolved", "Legacy services without a source flight number were omitted.")
                continue
            yield {**common("legacy:" + code, "active"), "airline_namespace": number[1], "flight_number": number[2],
                   "operating_model": "legacy", "publication_state": "unknown", "category": route.get("category"),
                   "schedule_group_id": None, "effective_from": None, "effective_to": None, "operating_weekdays": None,
                   "clock_basis": "unknown", "opportunities_per_operational_day": None,
                   "eligible_fleet_type_ids": route["aircraft"], "eligible_subfleet_ids": [],
                   "eligible_division_ids": route.get("aircraft_divisions") or [],
                   "sectors": [{"sequence": 1, "route_id": code, "origin_airport_id": route["origin"]["icao"],
                       "destination_airport_id": route["destination"]["icao"], "distance_nm": nonnegative(route.get("distance_nm")),
                       "block_minutes": route.get("target_block_min") or None, "minimum_ground_minutes": None,
                       "departure_clock": None, "arrival_clock": None, "departure_day_offset": None,
                       "arrival_day_offset": None, "arrival_role": "unknown"}], "notes": None}

    def rotations(self):
        services = {row["id"]: row for row in self.data.schedules()}
        for row in self.data.rotations():
            activities = row["sectors"]
            if not activities or not row["weekdays"] or any(not leg["origin"] or not leg["destination"] for leg in activities):
                self.warn("rotation_reference_unresolved", "Rotations referencing unavailable published sectors were omitted.")
                continue
            earliest = min(0, *(leg["service_day_offset"] for leg in activities))
            for weekday in row["weekdays"]:
                entries = []
                for leg in activities:
                    service = services[leg["service_id"]]
                    ref = service["sectors"][leg["service_sector"] - 1]
                    leg_day = None if basic(service) else (weekday + leg["service_day_offset"]) % 7 + 1
                    if leg_day is not None and (not any(n["weekday"] + 1 == leg_day for n in service["weekday_flight_numbers"])
                            or any(sector["departure_day_offset"] < 0 or not sector["departure_clock"] for sector in service["sectors"])):
                        self.warn("rotation_reference_unresolved", "Rotations referencing unavailable published sectors were omitted.")
                        break
                    entries.append({"sequence": leg["sequence"], "kind": "service_sector",
                        "service_id": service_id(leg["service_id"], leg_day), "sector_sequence": leg["service_sector"],
                        "origin_airport_id": leg["origin"], "destination_airport_id": leg["destination"],
                        "day_offset": leg["service_day_offset"] - earliest,
                        "duration_minutes": ref["block_minutes"], "earliest_clock": None, "latest_clock": None,
                        "fixed_departure_clock": clock(ref["departure_clock"]),
                        "clock_basis": "airport_local" if service["time_basis"] == "local" else service["time_basis"] or "unknown",
                        "minimum_ground_minutes": leg["minimum_ground_minutes"], "stop_classification": leg["stop_classification"]})
                if len(entries) != len(activities):
                    continue
                types = row["eligible_type_ids"]
                status = "active" if row["active"] else "archived" if row["lifecycle"] == "archived" else "inactive"
                yield {**common(service_id(row["id"], weekday + 1), status, row["updated_at"]),
                       "name": row["name"], "operating_model": row["operating_model"], "fleet_type_id": types[0] if len(types) == 1 else None,
                       "subfleet_id": None, "preferred_airframe_id": row["assigned_airframe_id"], "dedicated_airframe_id": None,
                       "start_airport_id": activities[0]["origin"], "end_airport_id": activities[-1]["destination"], "recurrence": "weekly",
                       "operating_weekdays": [(weekday + earliest) % 7 + 1], "activities": entries,
                       "source_rotation_id": row["id"], "effective_from": row["effective_from"],
                       "effective_to": row["effective_through"]}

    def flight_number_policy(self):
        for row in self.data.flight_number_policy():
            position = row["purpose"] == "positioning"
            fallback = row["kind"] == "conditional_default"
            if fallback:
                continue   # the implicit fallback depends on an operational occupancy check
            bounds = {"first": row["first_number"], "last": row["last_number"]}
            yield {**common(row["id"], "active"), "name": row["name"], "airline_namespace": row["namespace"],
                   **bounds, "display_digits": None, "allocation_method": "random" if position else "unknown",
                   "reserved_ranges": [bounds] if row["reserved"] else [],
                   "eligible_fleet_type_ids": [], "eligible_division_ids": [], "service_categories": [],
                   "positioning_block": position, "enabled": not row["reserved"] or position, "parity": row["parity"]}

    def economics(self):
        def assumption(identity, metric, value, unit, kind, *, when=None, source=None, type_id=None, airport=None):
            return {**common(identity, "active"), "metric": metric, "fleet_type_id": type_id,
                    "subfleet_id": None, "airport_id": airport, "value_decimal": decimal(value), "unit": unit,
                    "currency": "USD" if unit.startswith("USD/") else None, "value_kind": kind,
                    "effective_from": when, "effective_to": None, "source": source, "notes": None}

        for row in self.data.economics():
            if policy := row["fuel_policy"]:
                if nonnegative(policy["manual_price_usd_per_us_gal"]) is not None:
                    yield assumption("fuel:manual", "fuel_price", policy["manual_price_usd_per_us_gal"], "USD/us_gallon",
                                     "configured", source="PAC manual fuel price")
                if policy["market_price_usd_per_us_gal"] is not None:
                    yield assumption("fuel:market", "fuel_price", policy["market_price_usd_per_us_gal"], "USD/us_gallon",
                                     "observed", when=policy["market_date"], source=policy["market_provider"])
                yield assumption("handling", "ground_handling", row["handling_usd_per_kg"], "USD/kg", "estimated",
                                 source="PAC operating cost model")
            elif adjustment := row["fuel_adjustment"]:
                value = adjustment["override_usd_per_us_gal"]
                if nonnegative(value) is not None:
                    yield assumption(row["id"], "fuel_price", value, "USD/us_gallon", "configured", airport=row["airport_id"])
                elif adjustment["adjustment_usd_per_us_gal"] is not None:
                    adjustment = adjustment["adjustment_usd_per_us_gal"]
                    yield assumption(row["id"], "other", abs(adjustment), "USD/us_gallon", "configured", airport=row["airport_id"],
                                     source="Airport fuel discount" if adjustment < 0 else "Airport fuel premium")
            elif rates := row["operating_rates"]:
                for metric, name, unit in (("fuel_burn", "fuel_burn_lbs_per_hour", "kg/hour"),
                    ("ownership_cost", "ownership_usd_per_block_hour", "USD/block_hour"),
                    ("dry_lease_cost", "lease_usd_per_block_hour", "USD/block_hour"),
                    ("maintenance_cost", "maintenance_usd_per_block_hour", "USD/block_hour"),
                    ("crew_cost", "crew_usd_per_block_hour", "USD/block_hour")):
                    value = kg(rates[name]) if metric == "fuel_burn" else nonnegative(rates[name])
                    if value is not None and (metric != "dry_lease_cost" or rates["source"] == "fleet_economics"):
                        yield assumption(f"{row['id']}:{metric}", metric, value, unit,
                                         "configured" if rates["source"] == "fleet_economics" else "estimated",
                                         source=rates["source"], type_id=row["type_id"])

    def maintenance(self):
        for row in self.data.maintenance():
            orders = row["work_orders"]
            order = next((item for item in orders if item["inducted_at"]), orders[0] if orders else {})
            hours = [item["hours_remaining"] for item in row["checks"] if item["hours_remaining"] is not None]
            cycles = [item["cycles_remaining"] for item in row["checks"] if item["cycles_remaining"] is not None]
            if row["state"] != "no_stored_restriction":
                available = "unavailable"
            else:
                available = "available" if hours or cycles else "unknown"
            if not row["airframe_id"]:
                self.warn("airframe_identity_missing", "Maintenance records without a stable airframe ID were omitted.")
                continue
            yield {**common(row["id"], "active", order.get("updated_at") or row["frame_observed_at"]),
                   "airframe_id": row["airframe_id"], "program": row["program_name"], "availability": available,
                   "due_hours_remaining": min(hours, default=None), "due_cycles_remaining": min(cycles, default=None),
                   "window_start": order.get("starts_at"), "window_end": order.get("scheduled_ends_at"),
                   "facility_airport_id": order.get("airport_id"), "observed_at": row["frame_observed_at"],
                   "value_kind": "forecast" if order and not order.get("inducted_at") else "observed",
                   "checks": row["checks"]}

    def airspace(self):
        for row in self.data.airspace():
            provenance = row["geometry_provenance"]
            if not provenance or not row["geometry"]:
                self.warn("airspace_geometry_unavailable", "Policies without verified redistributable geometry were omitted.")
                continue
            status = "active" if row["active"] else "inactive"
            lower, upper = row["lower_altitude_ft"], row["upper_altitude_ft"]
            yield {**common(row["id"], status, row["recorded_at"]), "name": row["name"],
                   "geographic_code": provenance["id"], "classification": "restricted" if row["severity"] == "restricted" else "hazard",
                   "geometry": row["geometry"], "geometry_source": provenance["source"], "source_revision": provenance["version"],
                   "source_date": (provenance["retrieved"] or "")[:10] or None, "redistribution_permitted": True,
                   "policy": {"restricted": "restricted", "caution": "advisory", "off": "none"}.get(row["severity"], "unknown"),
                   "policy_reason": None, "effective_start": row["effective_at"], "effective_end": row["expires_at"],
                   "lower_altitude_ft": nonnegative(lower), "upper_altitude_ft": nonnegative(upper),
                   "altitude_reference": "msl" if lower is not None or upper is not None else "unknown",
                   "applicable_fleet_type_ids": [], "notes": provenance["attribution"], "geometry_license": provenance["license"],
                   "geometry_license_url": provenance["license_url"]}

    def cargo(self, rows):
        for row in rows:
            source = "PAC persistent cargo records and retained flight arrivals"
            as_of = None
            count = row["shipment_count"]
            start, end = row["period_start"], row["period_end"]
            population = "combined"
            measure = row["measure"]
            weight = kg(row["recorded_shipment_weight_lbs"])
            measures = []
            if measure == "delivered_shipment_records":
                measures = [("unique_shipments_delivered", count), ("delivered_unique_net_kg", weight)]
            elif measure == "sector_shipment_movements":
                measures = [("shipment_sector_movements", count), ("sector_movement_net_kg", weight)]
            elif measure == "generated_orders":
                measures = [("generated_net_kg", weight)]
                population = "unknown"
            elif measure == "current_backlog_for_creation_period":
                measures = [("backlog_net_kg", weight)]
                as_of = iso(self.data.now)
                day = datetime.fromisoformat(as_of).date()
                start, end = day.isoformat() + "T00:00:00Z", (day + timedelta(days=1)).isoformat() + "T00:00:00Z"
                population = "unknown"
                source = "PAC waiting station stock from records created within the captured history"
            for metric, value in measures:
                if value is None:
                    continue
                yield {"source_id": group_id(row["id"], metric), "period_start": start, "period_end_exclusive": end,
                       "station_airport_id": airport_code(row["station"], self.data),
                       "origin_airport_id": airport_code(row["origin"], self.data),
                       "destination_airport_id": airport_code(row["destination"], self.data),
                       "fleet_type_id": None, "cargo_category": None, "measure": metric, "value": value,
                       "sample_count": count, "as_of": as_of, "population": population, "source": source}

    def operations(self, rows, include_finance):
        def money(value):
            return {"amount": decimal(value), "currency": "USD", "unit": "total"} if value is not None else None

        for row in rows:
            count = row["completed_count"]
            revenue = include_finance and row["revenue_sample_count"] == count
            cost = include_finance and row["cost_sample_count"] == count
            yield {"source_id": row["id"], "period_start": row["period_start"], "period_end_exclusive": row["period_end"],
                   "origin_airport_id": airport_code(row["origin"], self.data),
                   "destination_airport_id": airport_code(row["destination"], self.data),
                   "fleet_type_id": row["type_id"] or None, "division_id": None, "population": row["population"],
                   "flight_count": count, "completed_count": count, "cancelled_count": None,
                   "positioning_count": row["positioning_count"], "revenue_count": row["revenue_count"] if revenue else None,
                   "block_minutes_total": row["block_minutes"] if row["block_sample_count"] == count else None,
                   "fuel_kg_total": kg(row["fuel_used_lbs"]) if row["fuel_sample_count"] == count else None,
                   "payload_net_kg_total": None, "revenue_total": money(row["revenue_total"]) if revenue else None,
                   "operating_cost_total": money(row["operating_cost_total"]) if cost else None,
                   "sample_count": count, "source": "PAC accepted human PIREPs and completed Otto or automated ferry records"}
