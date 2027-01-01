"""Read-only PAC source projections for the external Planning API."""

from collections import defaultdict
import json
import os

from shapely.geometry import shape as geographic_shape

import acmi_fleet
import aircraft_turnaround
import airspace_reference
import cargo_management
import cargo_orders
import cargo_tariffs
import dispatch
import economics
import fleet_economics
import fuel_market
import fuel_pricing
import hubs
import maintenance
import schedule_calendar
import schedule_operations
import schedule_rotations
import schedules
import soc_positioning_numbers as positioning
import va
import warehouses
from fleet_locations import MAINTENANCE, NOT_IN_SERVICE
from planning_credentials import iso
from planning_snapshots import MAX_RECORDS, CaptureLimit


def pick(row, *keys):
    return {key: row.get(key) for key in keys}


def subfleet_id(code):
    return "type:" + code


class Source:
    """One frozen set of configuration inputs and one short SQLite read transaction."""

    def __init__(self, con, context, now, window, installation_id):
        self.con, self.context, self.now, self.window = con, context, now, window
        self.installation_id = installation_id
        self.day = iso(now)[:10]
        self.settings = context["settings"](strict=True)
        self.fleet = context["_fleet_with_overrides"]()
        # Mirror PAC's established division resolver, including legacy type defaults.
        self.divisions = {code: context["fleet_division"](code, self.fleet) for code in self.fleet}
        self.mode = schedule_operations.mode(con)["mode"]
        self._releases = self._frames = None
        self.airline_name = self.settings.get("va_name") or "Pagani Air Cargo"
        self.application_version = os.environ.get("PAC_RELEASE_VERSION") or "PAC website (release identifier unavailable)"

    def organization(self):
        model = self.con.execute("SELECT default_model,allow_advanced FROM soc_model_policy WHERE id=1").fetchone()
        return [{"id": self.installation_id, "name": self.airline_name,
                 "icao": self.settings.get("filing_icao") or None, "iata": None,
                 "callsign": self.context["AIRLINE_CALLSIGN"], "headquarters_airport_id": None,
                 "currency": "USD", "measurement_system": None, "default_timezone": None,
                 "scheduling_models": ["legacy", "basic", "advanced"], "active_schedule_source": self.mode,
                 "default_soc_model": model["default_model"], "advanced_creation_enabled": bool(model["allow_advanced"]),
                 "expanded_maintenance_enabled": maintenance.enabled(self.con),
                 "cargo_generation_enabled": cargo_orders.policy(self.settings)["enabled"],
                 "public_logo_path": "/static/pac-logo.png"}]

    def airports(self):
        zones = schedules.zone_map(self.con)
        for code, row in sorted(self.context["AIRPORTS"].items()):
            yield {"id": code, "icao": code, "iata": row.get("iata") or None, **pick(row, "name", "city", "country"),
                   "latitude_deg": row["lat"], "longitude_deg": row["lon"], "elevation_ft": row["elev_ft"],
                   "reference_runway_length_ft": row["rwy_ft"], "timezone": zones.get(code)}

    def stations(self):
        cargo, _, _ = cargo_management.current(self.con, self.settings, cargo_orders.policy(self.settings))
        active = set(cargo["overrides"]) | set(hubs.CORE)
        if self.mode == "soc":
            for service in self.releases():
                if service["active"]:
                    for leg in service["sectors"]:
                        active.update((leg["origin"], leg["destination"]))
        else:
            for route in self.context["ROUTES"].values():
                if schedule_operations.ordinary_route(route):
                    active.update(route[key]["icao"] for key in ("origin", "destination"))
        opened = {row["icao"]: dict(row) for row in self.con.execute("SELECT icao,city,opened_at,closed_at FROM hubs_opened")}
        for code in sorted(active | opened.keys()):
            hub = opened.get(code, {})
            if code in hubs.CORE:
                role, hub_class = "hub", "founding"
            elif hub and hub["closed_at"] is None:
                role, hub_class = "hub", "opened"
            else:
                role, hub_class = "station", "closed" if hub else None
            available = role == "hub" or code in active
            airport = self.context["AIRPORTS"].get(code, {})
            yield {"id": code, "airport_id": code, "name": hub.get("city") or hubs.CORE.get(code) or airport.get("city"),
                   "role": role, "hub_classification": hub_class, "active": available,
                   "hub_opened_at": iso(hub.get("opened_at")), "hub_closed_at": iso(hub.get("closed_at")),
                   "modeled_warehouse_capacity_lbs": (
                       warehouses.capacity(code, cargo) if code in cargo["overrides"] or code in hubs.CORE
                       else 400_000 if role == "hub" else warehouses.STATION_LBS if available else None)}

    def fleet_types(self):
        for code, row in sorted(self.fleet.items()):
            mzfw, mlw = dispatch.LIMITS.get(code, (None, None))
            yield {"id": code, "type_id": code, "name": row["name"], "icao": row.get("icao") or None,
                   "division": self.divisions[code], "role": row.get("role") or None,
                   "engine_description": row.get("engines") or None,
                   "active": not row.get("retired", False), "max_landing_weight_lbs": mlw, "max_zero_fuel_weight_lbs": mzfw,
                   "nominal_range_nm": row.get("range_nm"), "cruise_speed_ktas": row.get("cruise_ktas"),
                   "minimum_runway_length_ft": row.get("min_rwy_ft"),
                   **pick(row, "max_payload_lbs", "mtow_lbs", "usable_fuel_lbs", "cargo_volume_ft3",
                          "weights_source", "fuel_capacity_source", "volume_source")}

    def subfleets(self):
        for code, row in sorted(self.fleet.items()):
            yield {"id": subfleet_id(code), "code": code, "name": row["name"], "type_id": code,
                   "division": self.divisions[code], "active": not row.get("retired", False)}

    def frames(self):
        if self._frames is not None:
            return self._frames
        # No call into the fleet inventory endpoint or its reconciliation helpers.
        frames = list(self.con.execute(f"""SELECT a.asset_id,a.reg,a.type,a.location,a.status,
             a.updated,a.hours,a.cycles,a.hours_since_check,a.hours_since_heavy,a.ownership,
             f.status AS otto_state,f.departed_at,f.arrived_at,f.arr AS otto_destination,
             EXISTS(SELECT 1 FROM maint m WHERE m.asset_id=a.asset_id
                 AND m.status='open' AND m.severity='grounding') AS grounding,
             EXISTS(SELECT 1 FROM aog_cases g WHERE g.reg=a.reg
                 AND g.status IN ('awaiting_parts','repairing')) AS aog,
             EXISTS(SELECT 1 FROM mx_orders m WHERE m.asset_id=a.asset_id
                 AND m.state IN ('in_maintenance','awaiting_approval')) AS in_maintenance,
             EXISTS(SELECT 1 FROM soc_rotation_instance i WHERE i.asset=a.asset_id
                 AND i.status IN ('active','review')) AS rotation_held,
             NOT ({acmi_fleet.ordinary_sql("a.asset_id")}) AS acmi_held,
             {aircraft_turnaround.ready_sql('a.asset_id', '?')} AS turnaround_ready
             FROM airframes a LEFT JOIN otto_flights f ON f.asset_id=a.asset_id
             AND f.status IN ('Committed','Enroute','Settling') ORDER BY a.asset_id LIMIT ?""", (self.now, MAX_RECORDS + 1)))
        if len(frames) > MAX_RECORDS:
            raise CaptureLimit("airframe source size budget")
        self._frames = frames
        return frames

    @staticmethod
    def maintenance_state(frame):
        if frame["grounding"] or frame["aog"] or frame["status"] == "Grounded":
            return "grounded"
        if frame["in_maintenance"] or frame["status"] in MAINTENANCE:
            return "maintenance"
        return "no_stored_restriction"

    def airframes(self):
        for frame in self.frames():
            status = frame["status"]
            mx = self.maintenance_state(frame)
            last_station = frame["location"] if frame["location"] in self.context["AIRPORTS"] else None
            position, station, observed = "unknown", None, frame["updated"]
            if frame["otto_state"] == "Enroute":
                position, observed = "airborne", frame["departed_at"]
            elif frame["otto_state"] == "Settling" and frame["arrived_at"] and frame["otto_destination"]:
                position, station, observed = "parked", frame["otto_destination"], frame["arrived_at"]
            elif status in ("Available", "Stored", "Retired") or status in MAINTENANCE or frame["otto_state"] == "Committed":
                if last_station:
                    position, station = "parked", last_station
            if position == "airborne":
                availability = "airborne"
            elif status in NOT_IN_SERVICE:
                availability = "unavailable"
            elif mx != "no_stored_restriction":
                availability = mx
            elif status == "Booked" or frame["otto_state"] or frame["rotation_held"] or frame["acmi_held"]:
                availability = "reserved"
            elif not frame["turnaround_ready"]:
                availability = "unavailable"
            elif status == "Available" and station:
                availability = "available"
            else:
                availability = "unknown" if not status or status == "Available" else "unavailable"
            code = frame["type"]
            yield {"id": frame["asset_id"], "registration": frame["reg"], "type_id": code,
                   "subfleet_id": subfleet_id(code) if code in self.fleet else None, "division": self.divisions.get(code),
                   "home_base_airport_id": None, "last_recorded_airport_id": last_station, "observed_airport_id": station,
                   "observed_position": position, "availability": availability, "stored_status": status,
                   "maintenance_state": mx, "ownership": frame["ownership"] or None, "retired": status == "Retired",
                   "hours": frame["hours"], "cycles": frame["cycles"], "observed_at": iso(observed)}

    def maintenance(self):
        expanded = maintenance.enabled(self.con)
        programs, baselines, orders = {}, defaultdict(dict), defaultdict(list)
        if expanded:
            for row in self.con.execute("SELECT id,selector,revision,data FROM mx_programs"):
                programs[row["selector"]] = dict(json.loads(row["data"]), id=row["id"], revision=row["revision"])
            for row in self.con.execute("""SELECT b.asset_id,b.check_code,b.hours,b.cycles,b.calendar_start,b.basis,NULL AS event_id
                    FROM mx_baselines b JOIN airframes a ON a.asset_id=b.asset_id"""):
                baselines[row["asset_id"]][row["check_code"]] = row
        for row in self.con.execute("""SELECT o.id,o.asset_id,o.check_code,o.facility_id,f.airport,
                o.state,o.starts,o.ends,o.inducted,o.updated FROM mx_orders o
                LEFT JOIN mx_facilities f ON f.id=o.facility_id
                WHERE o.state NOT IN ('completed','cancelled') ORDER BY o.starts,o.id"""):
            orders[row["asset_id"]].append({"id": row["id"], "check_code": row["check_code"],
                "facility_id": row["facility_id"], "airport_id": row["airport"], "state": row["state"],
                "starts_at": iso(row["starts"]), "scheduled_ends_at": iso(row["ends"]),
                "inducted_at": iso(row["inducted"]), "updated_at": iso(row["updated"])})
        for frame in self.frames():
            asset, code = frame["asset_id"], frame["type"]
            program = None
            checks = []
            if expanded and frame["ownership"] != "wet_lease":
                program = programs.get(code) or programs.get("family:" + va.rating_family(code)) or programs["*"]
                for item in maintenance.progress(self.con, frame, self.now, selected=program, baselines=baselines[asset]):
                    checks.append({"code": item["code"], "status": item["status"], "hours_remaining": item["hours_left"],
                                   "cycles_remaining": item["cycles_left"], "calendar_due_at": iso(item["calendar_due"])})
            yield {"id": asset, "airframe_id": asset, "type_id": code, "state": self.maintenance_state(frame),
                   "program_id": program["id"] if program else None, "program_name": program["name"] if program else None,
                   "program_revision": program["revision"] if program else None,
                   "checks": checks, "work_orders": orders.get(asset, []), "frame_observed_at": iso(frame["updated"])}

    def releases(self):
        if self._releases is not None:
            return self._releases
        self._releases = []
        rows = self.con.execute("""SELECT r.service,r.rev,r.state,r.effective,r.end_day,r.terms,r.release,r.at
            FROM soc_service s JOIN soc_revision r ON r.service=s.id AND r.rev=COALESCE(
                (SELECT MAX(p.rev) FROM soc_revision p WHERE p.service=s.id AND p.effective<=:day),
                (SELECT p.rev FROM soc_revision p WHERE p.service=s.id ORDER BY p.effective,p.rev DESC LIMIT 1))
            ORDER BY r.service""", {"day": self.day})
        for row in rows:
            if len(self._releases) >= MAX_RECORDS:
                raise CaptureLimit("schedule source size budget")
            terms, release = json.loads(row["terms"]), json.loads(row["release"])
            basic = schedule_calendar.model(terms) == "basic"
            group = terms.get("group") or None
            start, end = terms.get("start") or None, row["end_day"] or None
            valid_from = max(filter(None, [start, row["effective"]]))
            suspensions = [pick(period, "start", "end") for period in terms.get("suspensions", [])]
            suspended = any(period["start"] <= self.day <= period["end"] for period in suspensions)
            lifecycle = ("retired" if row["state"] == "retired" else "future" if self.day < valid_from
                         else "expired" if end and self.day > end else "suspended" if suspended else "published")
            sectors = []
            for number, leg in enumerate(terms["legs"], 1):
                zones, eligible = release.get("zones", {}), release.get("eligible", [])
                sectors.append({"sequence": number, "origin": leg["origin"], "destination": leg["destination"],
                                "legacy_route_id": leg.get("route") or None, "departure_clock": None if basic else leg["departure"],
                                "arrival_clock": None, "departure_day_offset": None if basic else leg["offset"],
                                "origin_timezone": None if basic else zones.get(leg["origin"]),
                                "destination_timezone": None if basic else zones.get(leg["destination"]),
                                "block_minutes": leg["block"], "minimum_ground_minutes": None if basic else leg["turn"],
                                "eligible_type_ids": eligible[number - 1] if number <= len(eligible) else leg["types"],
                                "eligible_divisions": leg["divisions"]})
            exceptions = [{"date": item["date"], "action": item["action"],
                           "timings": [pick(timing, "sector", "departure", "fold") for timing in item.get("timings", [])]}
                          for item in terms.get("exceptions", [])]
            self._releases.append({"id": row["service"], "name": terms["name"], "revision": row["rev"], "updated_at": iso(row["at"]),
                "namespace": terms["namespace"], "operating_model": "basic" if basic else "advanced",
                "flight_number": terms["numbers"].get("basic") if basic else None,
                "weekday_flight_numbers": [] if basic else [
                    {"weekday": int(key), "number": value} for key, value in sorted(terms["numbers"].items())],
                "time_basis": None if basic else terms["basis"], "effective_from": valid_from, "effective_through": end,
                "lifecycle": lifecycle, "active": self.mode == "soc" and lifecycle == "published",
                "category": terms.get("category") or None, "group_id": group,
                "suspensions": suspensions, "date_exceptions": exceptions, "sectors": sectors})
        return self._releases

    def routes(self):
        releases = defaultdict(list)
        for service in self.releases():
            for leg in service["sectors"]:
                if leg["legacy_route_id"]:
                    releases[leg["legacy_route_id"]].append(service["id"])
        for key, row in sorted(self.context["ROUTES"].items()):
            active = self.mode == "legacy" and schedule_operations.ordinary_route(row)
            yield {"id": key, "origin": row["origin"]["icao"], "destination": row["destination"]["icao"],
                   "name": row["title"], "category": row.get("category"), "source": "legacy_catalogue",
                   "lifecycle": "active" if active else "historical", "active": active, "eligible_type_ids": row["aircraft"],
                   "eligible_divisions": row.get("aircraft_divisions") or [], "distance_nm": row.get("distance_nm"),
                   "legacy_route_id": key, "soc_service_ids": sorted(set(releases[key])), "gravel_kit_required": bool(row.get("gravel_kit"))}
        for service in self.releases():
            for leg in service["sectors"]:
                key = leg["legacy_route_id"]
                legacy = self.context["ROUTES"].get(key, {})
                yield {"id": f"soc:{service['id']}:{leg['sequence']}", "origin": leg["origin"], "destination": leg["destination"],
                       "name": service["name"], "category": service["category"], "source": "soc_service_sector",
                       "lifecycle": service["lifecycle"], "active": service["active"], "eligible_type_ids": leg["eligible_type_ids"],
                       "eligible_divisions": leg["eligible_divisions"], "distance_nm": legacy.get("distance_nm"),
                       "legacy_route_id": key, "soc_service_ids": [service["id"]],
                       "gravel_kit_required": bool(legacy["gravel_kit"]) if "gravel_kit" in legacy else None}

    def schedules(self):
        yield from self.releases()

    def schedule_groups(self):
        # PAC stores the group name on a published service, with no separate group table.
        groups = defaultdict(list)
        for service in self.releases():
            if service["group_id"]:
                groups[service["group_id"]].append(service)
        for name, services in sorted(groups.items()):
            yield {"id": name, "name": name, "active": any(row["active"] for row in services),
                   "service_count": len(services)}

    def rotations(self):
        published = {row["id"]: row for row in self.releases()}
        for row in self.con.execute("SELECT id,terms,version,updated_at FROM soc_rotation ORDER BY id"):
            terms = json.loads(row["terms"])
            state = schedule_rotations.status(terms)
            if state in ("planning", "draft"):
                continue
            sectors, models = [], set()
            for number, leg in enumerate(terms["legs"], 1):
                service = published.get(leg["service"], {})
                legs = service.get("sectors", [])
                ref = legs[leg["leg"] - 1] if leg["leg"] <= len(legs) else {}
                models.add(service.get("operating_model", "unknown"))
                sectors.append({"sequence": number, "service_id": leg["service"], "service_sector": leg["leg"],
                                "service_day_offset": leg["offset"], "minimum_ground_minutes": leg["turn"],
                                "stop_classification": leg.get("stop"), "origin": ref.get("origin"),
                                "destination": ref.get("destination")})
            yield {"id": row["id"], "name": terms["name"], "revision": row["version"], "lifecycle": state, "updated_at": iso(row["updated_at"]),
                   "operating_model": next(iter(models)) if len(models) == 1 else "mixed",
                   "active": self.mode == "soc" and state == "published" and terms["start"] <= self.day <= terms["end"],
                   "effective_from": terms["start"], "effective_through": terms["end"], "weekdays": terms["weekdays"],
                   "assigned_airframe_id": terms.get("asset") or None,
                   "eligible_type_ids": terms.get("aircraft_types") or ([terms["aircraft"]] if terms.get("aircraft") else []),
                   "sectors": sectors}

    def flight_number_policy(self):
        blocks = list(self.con.execute("SELECT id,namespace,first,last,reserved,parity,label FROM soc_number_block ORDER BY id"))
        found = False
        for row in blocks:
            positioning_only = row["namespace"] == "PAC" and row["reserved"] and row["label"] == positioning.PURPOSE
            found |= positioning_only
            yield {"id": str(row["id"]), "namespace": row["namespace"], "name": row["label"],
                   "first_number": row["first"], "last_number": row["last"], "reserved": bool(row["reserved"]),
                   "parity": row["parity"], "purpose": "positioning" if positioning_only else "soc", "kind": "configured"}
        if not found:
            yield {"id": "default:positioning", "namespace": "PAC", "name": positioning.PURPOSE,
                   "first_number": positioning.DEFAULT_FIRST, "last_number": positioning.DEFAULT_LAST,
                   "reserved": True, "parity": "any", "purpose": "positioning", "kind": "conditional_default"}

    def economics(self):
        policy = fuel_pricing.policy_from(self.settings)
        market = fuel_market.read(self.con)
        yield {"id": "fuel", "kind": "fuel_policy", "currency": "USD", "type_id": None, "airport_id": None,
               "fuel_policy": {"mode": policy["mode"], "manual_price_usd_per_us_gal": self.settings.get("fuel_price_gal"),
                               "worldwide_premium_usd_per_us_gal": policy.get("worldwide"),
                               "market_price_usd_per_us_gal": market["benchmark"], "market_date": market["observation_date"],
                               "market_provider": market["provider"] if market["benchmark"] is not None else None,
                               "market_freshness": market["freshness"]},
               "fuel_adjustment": None, "operating_rates": None, "handling_usd_per_kg": economics.HANDLING_USD_PER_KG,
               "cargo_tariffs_enabled": cargo_tariffs.enabled(self.settings)}
        for code, row in sorted(policy.get("airports", {}).items()):
            yield {"id": "fuel:" + code, "kind": "airport_fuel_adjustment", "currency": "USD", "type_id": None,
                   "airport_id": code, "fuel_policy": None, "fuel_adjustment": {
                       "adjustment_usd_per_us_gal": row.get("adjustment"),
                       "override_usd_per_us_gal": row.get("fixed")},
                   "operating_rates": None, "handling_usd_per_kg": None, "cargo_tariffs_enabled": None}
        revision, configuration = fleet_economics.current(self.con)
        custom = self.context["load_json_file"](self.context["FLEET_CUSTOM_PATH"], {})
        for code, row in sorted(self.fleet.items()):
            profile = fleet_economics.profile(configuration, code, row, custom.get(code, {}))
            rates = profile["rates"] if profile["active"] else profile["previous"]
            yield {"id": "type:" + code, "kind": "aircraft_costs", "currency": "USD", "type_id": code,
                   "airport_id": None, "fuel_policy": None, "fuel_adjustment": None,
                   "operating_rates": {"maintenance_usd_per_block_hour": rates["maintenance"],
                       "ownership_usd_per_block_hour": rates["owned"], "lease_usd_per_block_hour": rates["leased"],
                       "crew_usd_per_block_hour": rates["crew"], "fuel_burn_lbs_per_hour": profile["fuel_burn_pph"],
                       "source": "fleet_economics" if profile["active"] else "existing_operating_estimate",
                       "source_revision": revision if profile["active"] else None},
                   "handling_usd_per_kg": None, "cargo_tariffs_enabled": None}

    def airspace(self):
        library = None
        rows = self.con.execute("""SELECT r.restriction_id,r.state,r.effective,r.recorded,r.serial,r.document
            FROM (SELECT DISTINCT restriction_id FROM airspace_revisions) ids JOIN airspace_revisions r ON r.serial=(
                SELECT p.serial FROM airspace_revisions p WHERE p.restriction_id=ids.restriction_id
                    AND p.state!='draft' AND p.effective<=? ORDER BY p.effective DESC,p.serial DESC LIMIT 1)
            ORDER BY r.restriction_id""", (self.now,))
        for row in rows:
            value = json.loads(row["document"])
            shape, provenance = value.get("geometry"), None
            references = value.get("references") or []
            if shape and len(references) == 1 and len(json.dumps(shape)) <= 120_000:
                if library is None:
                    # Use the shipped, licensed references. Imported overlays have no verified redistribution terms.
                    library = airspace_reference.library(self.context["RESOURCE_DATA"], self.context["RESOURCE_DATA"], {})
                ref = library.get(references[0]["id"], {})
                licensed = ref.get("geometry")
                # PAC's editor can orient and reorder rings when it normalizes a
                # reference. Require the same geographic footprint and a single
                # shipped reference before using its redistribution terms.
                if licensed and (licensed == shape or geographic_shape(licensed).equals(geographic_shape(shape))):
                    provenance = pick(ref, "id", "name", "kind", "source", "version", "retrieved", "attribution", "license", "license_url")
            expires = value.get("expires")
            active = self.settings["conflict_zones_enabled"] and row["state"] == "published" and (
                expires is None or expires > self.now or value.get("expiry_mode") == "hold")
            yield {"id": row["restriction_id"], "name": value["name"], "record_kind": "operating_policy",
                   "severity": value["level"], "state": row["state"], "active": bool(active),
                   "effective_at": None if value.get("legacy") else iso(row["effective"]), "expires_at": iso(expires),
                   "recorded_at": iso(row["recorded"]), "lower_altitude_ft": value.get("lower_ft"),
                   "upper_altitude_ft": value.get("upper_ft"), "reinforced_fuel_percent": value.get("pct"),
                   "airports": value.get("airports") or [], "icao_prefixes": value.get("prefixes") or [],
                   "geometry": shape if provenance else None, "geometry_provenance": provenance,
                   "geometry_status": "available" if provenance else "withheld" if shape else "unavailable"}
