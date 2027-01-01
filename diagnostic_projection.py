"""Reviewed SQLite and nested payload projections for diagnostic downloads."""

from collections import Counter
from decimal import Decimal
from functools import lru_cache
from hashlib import sha256
import hmac
import json
import math
import re
import secrets

import acmi
import cargo_management
import cargo_markets
import cargo_themes
import commodity_catalog
import electronics_classification
from dispatch import SHC_NAMES
from uld_load import LOCKED_PACKAGING, REFERENCE, RESTRICTIONS
from finance_reporting import COST_KEYS, INCIDENT_KEYS, INVESTING, MISSION_CATEGORIES, MONTHLY_MEMOS, OPERATING_LEDGER, TREASURY_PAY


PROJECTION_VERSION = 2
MAX_JSON_BYTES = 32 * 1024 * 1024
NUMBER = "n"
HIDDEN = "redact"
OPERATIONAL = frozenset("""
AT_STATION HELD_AT_STATION BOOKED AWAITING_PARTNER WITHDRAWN DELIVERED DELIVERED_LATE
HANDED_TO_PARTNER EXCEPTION Committed Enroute Settling Completed Cancelled Available Maintenance
Inspection Booked Stored Active Pending Accepted Rejected Delivered Diverted General Standard
EXPRESS GENERAL ECONOMY PRIORITY legacy soc planned published cancelled retired draft revoked
air ground partner direct onward consolidation native tariff agreed sector_contract route integrity restriction
exact_offload native_tariff staff_verified_remaining approved_charge partially_recognized
already_recognized unresolved external_unresolved no_charge settled voided
active review completed interrupted waiting booked flight hold pending sending sent acknowledged
taken releasing released delivered offered failed accepted claimed expired
ORDER_RECEIVED ORDER_WITHDRAWN ORDER_ADMIN_WITHDRAWN LEGACY_ADMIN_WITHDRAWN FLIGHT_ARRIVAL FLIGHT_REJECTED
FLIGHT_REINSTATED FLIGHT_NOT_CREDITED BOOKING_CANCELLED BOOKED BOOKING_REINSTATED
TRANSFER_BOOKED TRANSFER_CANCELLED TRANSFER_RELEASED ROTATION_OFFLOADED INTERLINE_RECEIVED
SPLIT_LOAD_WAITING SPLIT_LOAD_REVOKED SPLIT_LOAD_RESTORED INTERLINE_DELIVERED PARTNER_HANDED_OFF
positioning_sector_committed rotation_sector_committed cargo_demand_configuration cargo_demand_management
SPX SCO SHR GEN EAT AVI DGR PER HEA BIG VAL COL CRT AOG
Scheduled Basic Advanced basic advanced recurring cancelled expired idle manual
CRUISE PREFLIGHT TAXI_OUT PUSHBACK CLIMB DESCENT LANDING TAXI_IN
flight_pay cargo revenue expense lease purchase fuel commercial positioning
balanced custom conservative aggressive NA EU ME AS AF SA OC
""".split())


def fields(spec):
    return {part.split(":")[0]: part.split(":", 1)[-1] if ":" in part else NUMBER
            for part in spec.split()}


def obj(spec, **nested):
    return fields(spec) | nested


AIRPORT = obj("icao:airport")
# Keep only structured cargo evidence. Originator names, remarks, documents
# and free-text descriptions remain outside the allowlist.
DG_ENTRY = obj("awb:awb pos:uld_position un:dg_id cls:hazard sub:subsidiary_hazard imp:shc "
               "pieces net:dg_quantity cao packing_instruction:packing_instruction section:dg_section")
ELECTRONICS = obj("version:catalogue_version variant:electronics_variant battery:electronics_battery "
                  "security:electronics_security source:electronics_source")
UNIT = obj("awb:awb weight_lbs pieces unit:key pos:uld_position indivisible volume_m3 "
           "uld:uld_type packaging_state:packaging dg:shc contents:cargo_label",
           shc=["shc"], dg_entry=DG_ENTRY, verified_piece_dimensions_cm=[[NUMBER]], electronics_classification=ELECTRONICS)
MANUAL_STOCK = obj("operation:key strategic")
ALLOCATION = obj("awb:awb weight_lbs pieces volume_m3 indivisible dg:shc", shc=["shc"])
POSITION = UNIT | obj("tare_lbs loaded_weight_lbs gross_limit_lbs volume_limit_m3 protected_equipment "
                      "dimensioned max_piece_height_in consolidation_restriction:uld_restriction "
                      "commercial_unload:airport warehouse_action:uld_action",
                      allocations=[ALLOCATION])
ROUTING = obj("technical_stop retained_aboard classification:enum unload_station:airport", destination=AIRPORT)
MANIFEST_LINE = obj(
    "awb:awb shipment_id:key cargo_source_awb:awb weight_lbs pieces deadline service:enum "
    "unified_persistent_cargo non_commercial order source_awb:awb connection:airport truck_from:airport "
    "contract_id:key customer_ref:ref recovery_source_ref:ref deliver_h "
    "contents:cargo_label commodity_id:commodity_id commodity_version:catalogue_version "
    "commodity_catalogue_version:catalogue_version packaging_state:packaging dg:shc indivisible",
    origin=AIRPORT, destination=AIRPORT, unit_details=[UNIT], recovery_source_awbs=["awb"],
    awb_doc=obj("vol_m3 chg_kg packaging:shipper_packaging", dims=[obj("n l w h")]),
    shc=["shc"], handling=["shc"], dg_entry=DG_ENTRY, electronics_classification=ELECTRONICS,
    organic_export_path=["airport"], strategic_export_path=["airport"],
    interline=obj("bridge_id:key original_pieces"), acmi=obj("contract_id:key"), recovery=obj("shipment_id:key"),
    manual_stock=MANUAL_STOCK, units=["uld_position"])
EXCLUSION = obj("awb:awb origin:airport destination:airport gross_weight_lbs kind:enum reason:exclusion_reason")
EQUIPMENT_LIMIT = obj("gross_lbs tare_lbs cube_m3")
POSITION_LIMIT = obj("compartment:uld_compartment height_in", equipment=("map", "uld_type", EQUIPMENT_LIMIT))
COMPARTMENT_LIMIT = obj("positions gross_lbs volume_m3 independent_weight_limit_lbs")
DISPATCH = obj("flight:flight flight_number:flight uld_catalogue_version:catalogue_version "
               "uld_handling_policy_version:catalogue_version retained_buildup",
               origin=AIRPORT, destination=AIRPORT, shipments=[MANIFEST_LINE],
               positions=[POSITION], dg=[DG_ENTRY], offloaded_cargo=[MANIFEST_LINE],
               uld_position_limits=("map", "uld_position", POSITION_LIMIT),
               uld_compartment_limits=("map", "uld_compartment", COMPARTMENT_LIMIT),
               cargo_manifest_exclusions=[EXCLUSION])
ROTATION = obj("id:key index technical_origin unload:airport", technical_stops=["airport"])
MISSION = obj("id:key customer_ref:ref contract_id:key category:enum", origin=AIRPORT, destination=AIRPORT,
              soc_rotation=ROTATION, soc=obj("id:key dep arr"))
BOOKING = obj("requested_at soc_started_at asset_id:key flight_number:flight", dispatch=DISPATCH, mission=MISSION,
              cargo_transfer_ids=["key"], cargo_released_ids=["key"], release_start=obj("at requested_at"),
              rotation_aboard=("map", "key", [NUMBER]), otto_cargo_routing=("map", "key", ROUTING))
DETAIL = obj("room_lbs", dispatch=DISPATCH, booking=BOOKING, cargo_manifest_exclusions=[EXCLUSION],
             cargo_settlement=obj("", plan=obj("", lines=[obj("id:key awb:awb")])),
             remaining=[obj("", booking=BOOKING, report=obj("dep:airport arr:airport"))])
MOVEMENT = obj(
    "deadline weight_lbs pieces booking_key:owner remaining_lbs original_pieces action:enum bridge_id:key "
    "otto_id:key retained_aboard registration:key previous_status:enum actor:pilot operation:key batch:key "
    "strategic_native organic_export_lbs",
    source_awbs=["awb"], otto_routing=ROUTING, soc_rotation=ROTATION, manual_stock=MANUAL_STOCK,
    commercial_uld=obj("arrival:key", expected=["key"],
                       units=[obj("unit:key uld:uld_type tare_lbs height_in", allocations=[ALLOCATION])]))
PLAN = obj("id:key", sectors=[obj("number dep arr origin:airport destination:airport unload:airport technical_origin")])
RECOGNITION = obj("revenue_cents weight_lbs",
                  items=[obj("shipment_id:key awb:awb start end amount_cents")])
SETTLEMENT = obj("revenue total_cost profit", cargo_revenue=RECOGNITION,
                 costs=obj("fuel crew handling maintenance ownership landing navigation lease"))
PARTICIPATION = {name: NUMBER for name in cargo_management.EXPORT_REGIONS}
OVERRIDE = obj("capacity_lbs admission_pct origin_pct dest_pct intermediate_pressure_pct "
               "organic_export_enabled organic_export_lbs_day organic_export_apply_standard organic_export_redistribute",
               organic_export_distribution=PARTICIPATION, organic_export_gateways=["airport"])
CONFIG = obj("version profile:enum", fields={key: NUMBER for key in cargo_management.FIELDS},
             participation=PARTICIPATION, overrides=("map", "airport", OVERRIDE),
             legacy=obj("hub_target station_target stations"))
TERMS = obj("start:date end:date end_day:date scheduling_model:enum basis:enum validity:enum",
            legs=[obj("origin:airport destination:airport route:key block", types=["aircraft"])])
MOVES = fields("id shipment_id:key event_key:ref event_type:enum event_time from_station:airport "
               "to_station:airport pilot_id:pilot flight_number:flight pirep_id status:enum")
FLIGHTS = fields("id filed_at mission_id:key category:enum flight_number:flight aircraft:aircraft registration:key dep:airport "
                 "arr:airport planned_arr:airport block_min flight_min distance_nm fuel_used_lbs payload_lbs status:enum "
                 "demo pilot_id:pilot review_status:enum revenue cost profit booking_key:clock asset_id:key")
OTTO = fields("id:key actor:pilot request_key:key network:enum source_id:ref flight_number:flight asset_id:key registration:key "
              "aircraft:aircraft dep:airport arr:airport committed_at out_at in_at block_min flight_min distance_nm payload_lbs "
              "fuel_used_lbs status:enum next_at departed_at arrived_at completed_at attempts revenue cost loading_mode:enum")
GENERAL = {
    "airframes": fields("reg:key type:aircraft location:airport status:enum hours cycles hours_since_check updated "
                        "hours_since_heavy heavy_until asset_id:key fuel_onboard_lbs fuel_value_usd fuel_updated_at lease_rate "
                        "lease_until next_payment deliver_at deliver_to:airport"),
    "pireps": FLIGHTS | {"detail": ("json", {})},
    "otto_flights": OTTO | {"detail": ("json", {}), "settlement": ("json", SETTLEMENT)},
    "soc_schema": fields("version"),
    "soc_operating_mode": fields("id mode:enum changed_at lifecycle_since"),
    "soc_service": fields("id:key version updated_at"),
    "soc_revision": fields("service:key rev effective:date end_day:date state:enum at") | {"terms": ("json", TERMS)},
    "soc_sector": fields("id:key service:key service_day:date leg rev namespace:key number origin:airport "
                         "destination:airport dep arr state:enum") | {"types": ("json", ["aircraft"])},
    "soc_cancellation": fields("id:key service:key service_day:date leg rev flight:flight origin:airport "
                               "destination:airport dep arr cancelled_at pilot_id:pilot aircraft:aircraft airframe:key"),
    "soc_rotation": fields("id:key version updated_at"),
    "soc_rotation_instance": fields("id:key rotation:key service_day:date version asset:key aircraft:aircraft "
                                    "pilot:pilot status:enum updated") | {"plan": ("json", PLAN)},
    "soc_rotation_automated_execution": fields("instance:key sector operation:key"),
    "soc_rotation_execution": fields("instance:key sector status:enum booking:owner report arrived payload"),
    "otto_rotation_dispatch": fields("instance:key actor:pilot request_key:key sector flight:key status:enum next_at updated"),
    "mx_movements": fields("source:enum flight_id:key asset_id:key arrived hours"),
    "mx_baselines": fields("asset_id:key check_code:enum hours cycles calendar_start event_id:key"),
}
REVIEW = fields("shipment_id:key disposition:enum eligible_cents reference:redact reviewer:pilot recorded_at")
CARGO = {
    **GENERAL,
    "pireps": FLIGHTS | {"detail": ("json", DETAIL)},
    "otto_flights": OTTO | {"detail": ("json", DETAIL), "settlement": ("json", SETTLEMENT)},
    "cargo_shipments": fields("id:key awb:awb booking_key:owner source_awb:awb origin:airport destination:airport "
                              "current_station:airport status:enum shipper:redact consignee:redact commodity:cargo_or_redacted "
                              "pieces gross_weight_lbs chargeable_weight_kg priority:enum security_status:enum "
                              "reserved_booking_key:owner reserved_previous_status:enum created_at updated_at claimed_by:pilot claimed_until")
                      | {"data": ("json", MANIFEST_LINE), "handling": ("json", ["shc"])},
    "cargo_movements": MOVES | {"details": ("json", MOVEMENT)},
    "bookings": fields("pilot_id:pilot requested_at") | {"data": ("json", BOOKING)},
    "acars_checkpoints": fields("pilot_id:pilot booking_at") | {"data": ("json", obj("requested_at saved_at phase:enum"))},
    "manual_pirep_booking_snapshots": fields("pilot_id:pilot booking_key:clock flight:flight dep:airport arr:airport "
                                             "aircraft:aircraft tail:key booked_at") | {"soc": ("json", obj("id:key dep arr"))},
    "otto_audit": fields("id flight_id:key actor:pilot event:enum occurred_at processed_at")
                  | {"detail": ("json", obj("previous_sector:key rotation:key sector"))},
    "bridge_inbound": fields("bridge_id:key shipment_id:key awb:awb from_va:key gateway:airport dest:airport "
                             "lb status:enum taken_at delivered_at flight:flight"),
    "bridge_pieces": fields("id:ref pirep_id ref:ref flight:flight dest:airport status:enum carrier_va:key "
                            "carrier_flight:flight sent_at delivered_at:timestamp updated"),
    "bridge_handoffs": fields("shipment_id:key ref:ref arrival_key:ref pirep_id otto_id:key partner:key arrived_at state:enum")
                       | {"piece": ("json", obj("lb pcs"))},
    "cargo_commercial_terms": fields("shipment_id:key root_id:key model:enum origin:airport destination:airport "
                                     "basis_nm rate chargeable_kg weight_lbs maximum_cents provenance:enum recorded_at"),
    "cargo_commercial_effects": fields("id operation:ref shipment_id:key lower_bound upper_bound amount_cents recorded_at voided_at void_reason:redact"),
    "cargo_commercial_operations": fields("operation:ref state:enum") | {"result": ("json", RECOGNITION)},
    "cargo_commercial_reviews": REVIEW,
    "cargo_commercial_review_decisions": REVIEW | fields("sequence operation:key reason:redact previous:redact"),
    "company_ledger": fields("id time kind:enum amount description:redact ref:ref by_pilot:pilot"),
    "wallet": fields("id pilot_id:pilot time kind:enum amount description:redact pirep_id"),
    "cargo_orders_state": fields("id last unified") | {"last_result": ("json", obj("created withdrawn stations_visited"))},
    "cargo_orders_route": fields("route_id:key last"),
    "staff_role_audit": fields("audit_id actor_pilot_id:pilot action:enum role_id:enum timestamp")
                        | {"after_state": ("json", obj("", configuration=CONFIG))},
}
FINANCE_LABELS = frozenset((*MISSION_CATEGORIES, *INVESTING, *MONTHLY_MEMOS, *OPERATING_LEDGER, *TREASURY_PAY,
    *acmi.STATUSES, *acmi.SERVICE_MODELS, *acmi.AIRCRAFT_COMMITMENTS,
    "Ferry", "Automatic ferry", "Scheduled", "Charter", "Tour", "Contract", "Training", "Manual", "Unscheduled Cargo",
    "Checkride", "Type checkride", "Failed", "Delivered late", "Incomplete", "On order", "Retired", "owned", "leased",
    "wet_lease", "open", "grounding", "departure_price", "weighted_average", "basic", "advanced", "dedicated",
    "pooled", "airline", "customer", "operator", "pac", "retained_aboard", "pending_review", "unpaid",
    "unpaid_legacy_onward", "unverified_progress"))
FINANCE_COSTS = dict.fromkeys((*COST_KEYS, *INCIDENT_KEYS), NUMBER)
FINANCE_CARGO = obj("recognized_awbs unresolved_awbs deferred_awbs revenue_cents eligible_cents",
    exceptions=obj("external_unresolved unresolved"),
    shipments=[obj("id:key shipment_id:key awb:key amount_cents weight_lbs reason:finance_label "
                   "treatment:finance_label movement:finance_label")])
FINANCE_ECONOMICS = obj("aircraft_allocation", costs=FINANCE_COSTS, cargo_revenue=FINANCE_CARGO,
    operating_terms=obj("ownership:finance_label", aircraft=obj("max_payload_lbs")),
    fuel_settlement=obj("method:finance_label policy_enabled"))
FINANCE_SOC = obj("service:key")
FINANCE_DETAIL = obj("training", economics=FINANCE_ECONOMICS, soc=FINANCE_SOC,
    dispatch=obj("", shipments=[obj("")]))
FINANCE = {
    "pireps": fields("id filed_at airframe:key asset_id:key aircraft:aircraft dep:airport arr:airport category:finance_label "
                     "mission_id:soc_ref block_min distance_nm fuel_used_lbs payload_lbs revenue cost profit "
                     "status:finance_label review_status:enum demo") | {"detail": ("json", FINANCE_DETAIL)},
    "system_flights": fields("id:key completed_at asset_id:key registration:key aircraft:aircraft dep:airport arr:airport "
                             "block_min distance_nm fuel_used_lbs revenue cost status:enum operation_id:key")
        | {"detail": ("json", obj("aircraft_allocation", costs=FINANCE_COSTS))},
    "otto_flights": fields("id:key completed_at asset_id:key registration:key aircraft:aircraft dep:airport arr:airport "
                           "block_min distance_nm fuel_used_lbs payload_lbs revenue cost status:enum loading_mode:enum "
                           "source_id:ref network:enum expedited_at") | {"settlement": ("json", FINANCE_ECONOMICS),
        "detail": ("json", obj("", booking=obj("", mission=obj("", soc=FINANCE_SOC))))},
    "wallet": fields("id time kind:finance_label amount pirep_id"),
    "company_ledger": fields("id time kind:finance_label amount"),
    "airframes": fields("reg:key type:aircraft asset_id:key status:finance_label ownership:finance_label "
                        "lease_rate next_payment lease_until fuel_continuity fuel_onboard_lbs fuel_value_usd fuel_updated_at"),
    "maint": fields("asset_id:key status:finance_label severity:finance_label due"),
    "soc_rotation_instance": fields("asset:key status:enum"),
    "soc_operating_mode": GENERAL["soc_operating_mode"],
    "soc_sector": fields("id:key service:key dep arr destination:airport state:enum"),
    "soc_cancellation": fields("id:key"),
    "soc_retention": fields("service:key departure_day:date state:enum sectors"),
    "cargo_shipments": fields("id:key status:enum reserved_booking_key:owner current_station:airport "
                              "destination:airport gross_weight_lbs updated_at booking_key:owner origin:airport "
                              "claimed_by:pilot claimed_until created_at") | {"data": ("json", obj("deadline"))},
    "cargo_movements": fields("id shipment_id:key event_key:ref event_type:enum event_time from_station:airport "
                              "to_station:airport status:enum pirep_id") | {"details": ("json", obj("deadline otto_id:key"))},
    "acmi_customers": fields("id:key name:redact code:key"),
    "acmi_contracts": fields("id:key customer_id:key name:redact status:finance_label starts_at ends_at base:airport "
                             "approved_aircraft_count current_version current_tier"),
    "acmi_contract_terms": fields("contract_id:key version") | {"eligible_types": ("json", ["aircraft"]),
        "cost_policy": ("json", obj("fuel:finance_label landing_fees:finance_label handling:finance_label navigation:finance_label"))},
    "acmi_terms_models": fields("contract_id:key version service_model:finance_label aircraft_commitment:finance_label"),
    "acmi_tiers": fields("contract_id:key version ordinal target_minutes rate_cents name:redact"),
}
FINANCE_SETTINGS = obj("starting_capital acmi_enabled", scheduled_operations_policy=obj("late_hours"))
PROFILES = {
    "cargo": ("Cargo Integrity Diagnostic Snapshot", CARGO),
    "system": ("General System Diagnostics", GENERAL),
    "finance": ("Finance Diagnostics", FINANCE),
}
SETTINGS = obj("unified_persistent_cargo cargo_orders_enabled cargo_orders_hub_target cargo_orders_station_target "
               "cargo_orders_stations cargo_intermediate_rollover_enabled volumetric_loading calibrated_commodity_mix "
               "calibrated_commercial_tariffs cargo_schedule_availability_enabled fuel_price_gal",
               **{cargo_markets.SETTING: PARTICIPATION})


THEMED_ITEMS = tuple(item for themes in (cargo_themes.JOB, cargo_themes.SHORT, cargo_themes.URGENT)
                     for theme in themes.values() for item in theme["items"])
# Values come from public catalogues or the simulation's controlled vocabulary.
# In particular, cargo and DG free text is never copied.
CARGO_LABELS = {
    "shc": frozenset(SHC_NAMES) | {"ELM", "CAO", "DGR"},
    "uld_type": frozenset(REFERENCE["equipment"]),
    "uld_action": {"built", "rebuilt", "intact_transfer"},
    "uld_restriction": frozenset(RESTRICTIONS),
    "uld_compartment": frozenset(name for aircraft in REFERENCE["aircraft"].values()
                                 for name in aircraft["lower_compartments"]) | {"main_deck"},
    "packaging": LOCKED_PACKAGING | {"repackable"},
    "cargo_label": ({"E-commerce parcels"} | {p["name"] for p in commodity_catalog.PROFILES.values()}
                    | {c["item"][0] for c in commodity_catalog.LEGACY["CATALOG"] if "{cargo}" not in c["item"][0]}
                    | {item[0] for item in THEMED_ITEMS}),
    "shipper_packaging": ({"Netted stacks of empty pallets and nested containers"}
                          | {p["packaging"] for p in commodity_catalog.PROFILES.values()}
                          | {goods[3] for goods in commodity_catalog.LEGACY["GOODS"]}
                          | {item[6] for item in THEMED_ITEMS}),
    "commodity_id": frozenset(commodity_catalog.PROFILES),
    "dg_section": {"I", "IA", "IB", "II"},
    "electronics_variant": frozenset(electronics_classification.VARIANTS),
    "electronics_battery": {battery for _, battery in electronics_classification.VARIANTS.values()},
    "electronics_security": {"standard", "controlled"},
    "electronics_source": {"generated_catalogue", "authored_catalogue"},
}
CARGO_PATTERNS = {
    "uld_position": r"(?:[ML][0-9]{1,2}|FWD(?: BULK)?|MID|AFT(?: BULK)?|BULK)",
    "catalogue_version": r"(?:[0-9]{4}\.[0-9]{1,2}\.[0-9]{1,2}|dc[0-9]{2}-[0-9]{1,3})",
    "dg_id": r"(?:UN|ID)[0-9]{4}",
    "hazard": r"[1-9](?:\.[1-6])?",
    "subsidiary_hazard": r"(?:[1-9](?:\.[1-6])?)?",
    "dg_quantity": r"[0-9]{1,5}(?:\.[0-9]{1,4})? (?:kg|L|pc|TI)",
    "packing_instruction": r"(?:PI )?[0-9]{3}",
}


class Projection:
    def __init__(self, airports, aircraft):
        self.airports = frozenset(airports)
        self.aircraft = frozenset(aircraft)
        self.secret = secrets.token_bytes(32)
        self.omissions = Counter()
        self.identifier = lru_cache(maxsize=4096)(self._identifier)

    def _identifier(self, value):
        return hmac.new(self.secret, value.encode(), sha256).hexdigest()[:32]

    def reference(self, value):
        if value.startswith("PAC-AWB-"):
            return "PAC-AWB-" + self.scalar("awb", value[8:])
        prefix, _, rest = value.partition(":")
        if prefix in ("PIREP", "OTTO"):
            owner, sep, suffix = rest.partition(":")
            operation = prefix + ":" + (owner if prefix == "PIREP" and re.fullmatch(r"[0-9]{1,16}", owner) else self.identifier(owner))
            marker, _, sid = suffix.partition(":")
            return operation + (":" + marker + ":" + self.identifier(sid) if sep and marker == "arrival" else "")
        if prefix in ("ROT", "ORDER", "INTERLINE", "RECOVERY", "order", "OFFLOAD", "positioning", "ACMI", "acmi"):
            return prefix + ":" + self.identifier(rest)
        if prefix in ("booking", "transfer-booking"):
            pilot, _, remainder = rest.partition(":")
            clock, _, sid = remainder.partition(":")
            if pilot.startswith("PAC") and self.scalar("clock", clock):
                return prefix + ":" + self.scalar("pilot", pilot) + ":" + clock + ":" + self.identifier(sid)
        if prefix.startswith("PAC") and self.scalar("clock", rest):
            return self.scalar("pilot", prefix) + ":" + rest
        return self.identifier(value)

    def scalar(self, rule, value):
        if value is None:
            return None
        if rule == "redact":
            return "Redacted"
        if rule == NUMBER:
            return value if type(value) in (bool, int) or type(value) is float and math.isfinite(value) else None
        if rule == "packing_instruction" and type(value) is int and 100 <= value <= 999:
            return value
        if not isinstance(value, str) or len(value) > 256:
            return None
        if rule in ("key", "pilot"):
            return ("PAC" if rule == "pilot" else "") + self.identifier(value)
        if rule == "finance_label":
            return value if value in FINANCE_LABELS or value in OPERATIONAL else self.identifier(value)
        if rule == "soc_ref":
            return "SOC:" + self.identifier(value[4:]) if value.startswith("SOC:") else self.identifier(value) if value else ""
        if rule in ("owner", "ref"):
            return self.reference(value)
        if rule == "awb":
            return value if re.fullmatch(r"[0-9]{3}-[0-9]{8}", value) else self.identifier(value)
        if rule == "airport":
            return value if value in self.airports else None
        if rule == "aircraft":
            return value if value in self.aircraft else None
        if rule == "exclusion_reason":
            return (value if value == "The commercial unloading point cannot serve this destination under "
                    "the current route and cargo rules." else "Review original eligibility evidence")
        if rule == "enum":
            return value if value in OPERATIONAL else "Other"
        if rule == "cargo_or_redacted":
            return value if value in CARGO_LABELS["cargo_label"] else "Redacted"
        if rule in CARGO_LABELS:
            return value if value in CARGO_LABELS[rule] else "Other" if rule == "shc" else None
        if rule in CARGO_PATTERNS:
            return value if re.fullmatch(CARGO_PATTERNS[rule], value) else None
        if rule == "clock":
            return value if re.fullmatch(r"[0-9]{1,12}(?:\.[0-9]{1,12})?", value) and Decimal(value).is_finite() else None
        if rule == "date":
            return value if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value) else None
        if rule == "timestamp":
            return value if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}[T ][0-9]{2}:[0-9]{2}:[0-9]{2}"
                                         r"(?:\.[0-9]{1,9})?(?:Z|[+-][0-9]{2}:[0-9]{2})?", value) else None
        if rule == "flight":
            return value if re.fullmatch(r"PAC[0-9]{1,7}", value) else self.identifier(value)
        raise ValueError("Unknown diagnostic projection rule")

    def project(self, rule, value):
        if value is None:
            return None
        if isinstance(rule, tuple):
            if rule[0] == "json":
                if not isinstance(value, str) or len(value) > MAX_JSON_BYTES:
                    raise ValueError("Unsupported diagnostic payload size or type")
                try:
                    return json.dumps(self.project(rule[1], json.loads(value)), separators=(",", ":"), allow_nan=False)
                except (json.JSONDecodeError, RecursionError) as exc:
                    raise ValueError("An archived payload could not be sanitized") from exc
            if isinstance(value, dict):
                return {mapped: self.project(rule[2], item) for key, item in value.items()
                        if (mapped := self.scalar(rule[1], key)) is not None}
            self.omissions["unexpected_objects"] += 1
            return {}
        if isinstance(rule, dict):
            if isinstance(value, dict):
                return {key: result for key, item in rule.items() if key in value
                        and (result := self.project(item, value[key])) is not None}
            self.omissions["unexpected_objects"] += 1
            return {}
        if isinstance(rule, list):
            if isinstance(value, list):
                return [item for raw in value if (item := self.project(rule[0], raw)) is not None]
            self.omissions["unexpected_arrays"] += 1
            return []
        result = self.scalar(rule, value)
        if result is None or rule in ("enum", "shc") and result != value:
            self.omissions["unexpected_values"] += 1
        return result
