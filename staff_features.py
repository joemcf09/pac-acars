"""Allowlisted operational controls backed by PAC's existing settings and audit."""
from contextlib import closing
from dataclasses import dataclass
import json
import re
import sqlite3
from typing import Callable

from flask import jsonify, request, session

import acmi
import acmi_settings
import auth
import cargo_daily
import cargo_retention
import cargo_departures
import cargo_demand
import cargo_network
import cargo_orders
import cargo_supply
import cargo_tariffs
import commodity_catalog
import staff_roles
import volume
import warehouse_pressure


@dataclass(frozen=True)
class Feature:
    id: str
    label: str
    group: str
    impact: str
    resolve: Callable[[dict], bool]
    mode: str = "direct"
    page: str = ""
    requires: tuple = ()
    activates_with: tuple = ()


FEATURES = (
    Feature("auto_ferry_enabled", "Automated aircraft repositioning", "Flight Operations",
            "Controls new automatic ferry quotes and purchases. Completed ferry records are preserved.",
            lambda s: bool(s.get("auto_ferry_enabled")), page="autoferry"),
    Feature(cargo_orders.SETTING, "Unified Persistent Cargo", "Cargo & Commercial",
            "Generates warehouse AWBs in the background and uses them to load new scheduled flights. "
            "Existing bookings and released flights retain their cargo.",
            cargo_orders.enabled, page="cargostock"),
    Feature(cargo_daily.SETTING, "Simplified daily scheduled demand", "Cargo & Commercial",
            "Use stable daily freight targets for published markets. Existing cargo and flights keep their commitments.",
            cargo_daily.enabled, page="cargostock", requires=(cargo_orders.SETTING,)),
    Feature(warehouse_pressure.SETTING, "Soft warehouse capacity", "Cargo & Commercial",
            "Allows native cargo generation to taper progressively as warehouses exceed their normal modeled capacity. "
            "Existing cargo commitments and maximum overflow safeguards remain protected.",
            warehouse_pressure.enabled, page="cargostock", requires=(cargo_orders.SETTING,),
            activates_with=(cargo_daily.SETTING,)),
    Feature(cargo_daily.ORDINARY, "Ordinary native freight generation", "Cargo & Commercial",
            "Allow the selected ordinary native generator to replenish warehouse freight.",
            lambda s: s.get(cargo_daily.ORDINARY, True) is True, page="cargostock"),
    Feature(cargo_daily.STRATEGIC, "Strategic export generation", "Cargo & Commercial",
            "Allow the configured airport export sources to generate freight.",
            lambda s: s.get(cargo_daily.STRATEGIC, True) is True, page="cargostock"),
    Feature(cargo_departures.SETTING, "Departure-backed cargo generation", "Cargo & Commercial",
            "Generate supplementary native AWBs when committing an eligible commercial departure.",
            cargo_departures.enabled, page="cargostock", requires=(cargo_orders.SETTING,)),
    Feature(cargo_retention.SETTING, "Unused native AWB retention", "Cargo & Commercial",
            "Compact positively identified unused native orders seven days after withdrawal.",
            lambda s: s.get(cargo_retention.SETTING) is True, page="cargostock", requires=(cargo_orders.SETTING,)),
    Feature(commodity_catalog.SETTING, "Directional commodity assortment", "Cargo & Commercial",
            "Uses the versioned commodity catalogue for new native warehouse tenders.",
            commodity_catalog.enabled, page="cargostock", requires=(cargo_orders.SETTING,)),
    Feature(cargo_tariffs.SETTING, "Calibrated commercial tariffs", "Cargo & Commercial",
            "Applies market-calibrated quotes when eligible native warehouse AWBs are issued.",
            cargo_tariffs.enabled, page="cargostock", requires=(cargo_orders.SETTING,)),
    Feature(cargo_supply.AVAILABILITY_SETTING, "Schedule-independent cargo demand", "Cargo & Commercial",
            "Uses admitted freight and feasible remaining tenders when calculating configured strategic export shortfalls.",
            cargo_supply.availability_enabled, page="cargostock", requires=(cargo_orders.SETTING,)),
    Feature(cargo_supply.ALLOCATION_SETTING, "Revised commercial allocation", "Cargo & Commercial",
            "Shares the lift of through services across new tenders and accounts for the full journey in new delivery promises.",
            cargo_supply.allocation_enabled, page="cargostock", requires=(cargo_orders.SETTING,)),
    Feature(cargo_network.DISPATCH_SETTING, "Revised cargo dispatch", "Cargo & Commercial",
            "Ranks new automatic loads by achievable delivery promises and limits inferred routing detours.",
            cargo_network.dispatch_enabled, page="cargostock", requires=(cargo_orders.SETTING,)),
    Feature("cargo_orders_enabled", "Customer cargo orders", "Cargo & Commercial",
            "Controls legacy customer-order stocking. Unified Persistent Cargo uses the active commercial network.",
            lambda s: cargo_orders.policy(s)["enabled"], page="cargostock"),
    Feature("cargo_intermediate_rollover_enabled", "Onward cargo rollover", "Cargo & Commercial",
            "Controls competing-carrier transfers after a verified onward arrival.",
            lambda s: s.get("cargo_intermediate_rollover_enabled") is True, page="cargostock"),
    Feature("volumetric_loading", "Volumetric loading", "Cargo & Commercial",
            "Applies cargo density and hold-volume limits to applicable new loads.", volume.enabled),
    Feature("directional_cargo_demand", "Directional cargo demand", "Cargo & Commercial",
            "Varies legacy scheduled loads by direction and day. Requires volumetric loading.",
            cargo_demand.enabled, requires=("volumetric_loading",)),
    Feature(acmi_settings.SETTING, "ACMI contract administration", "Cargo & Commercial",
            "Controls access to ACMI customer contracts and their administrative workflows.", acmi.enabled,
            mode="workflow", page="acmi"),
    Feature("shop_enabled", "PAC Shop purchases", "Finance",
            "Controls new purchases. Staff can manage the catalogue and pilots retain previous purchases.",
            lambda s: bool(s.get("shop_enabled")), page="shopadmin"),
)

BY_ID = {f.id: f for f in FEATURES}
DIRECT = {f.id: f for f in FEATURES if f.mode == "direct"}
AUDIT_ACTION = "staff_feature_setting"


def validate_registry():
    ordered = set()
    for feature in FEATURES:
        if not re.fullmatch(r"[a-z][a-z0-9_]+", feature.id) or feature.id in ordered:
            raise ValueError(f"Invalid or duplicate feature ID: {feature.id}")
        if not set(feature.requires + feature.activates_with) <= ordered:
            raise ValueError(f"Dependencies for {feature.id} must be registered first")
        ordered.add(feature.id)


validate_registry()


def audit_change(con, actor, before, after, keys, reason):
    for key in DIRECT.keys() & keys:
        feature = DIRECT[key]
        prior = before.get(key)
        if type(prior) is type(after[key]) and prior == after[key]:
            continue
        staff_roles.audit(con, actor, AUDIT_ACTION, key,
                          {"configured": boolean(before.get(key, False)), "effective": feature.resolve(before)},
                          {"configured": boolean(after[key]), "effective": feature.resolve(after), "reason": reason,
                           "result": "applied"})


def boolean(value):
    return value if type(value) is bool else None


def history_state(row, column):
    state = json.loads(row[column])
    if row["action"] == acmi_settings.AUDIT_ACTION:
        enabled = acmi.enabled(state)
        return {"configured": enabled, "effective": enabled}
    return state


def register(app, db, settings, save, defaults):
    def revisions(con):
        return {r["role_id"]: r["revision"] for r in con.execute(
            "SELECT role_id, MAX(audit_id) AS revision FROM staff_role_audit WHERE action IN (?,?) GROUP BY role_id",
            (AUDIT_ACTION, acmi_settings.AUDIT_ACTION))}

    def revision(feature, config, versions):
        ids = (feature.id, *feature.requires, *feature.activates_with)
        return json.dumps([(key, boolean(config.get(key)), versions.get(key, 0)) for key in ids],
                          separators=(",", ":"))

    def feature_state(feature, config, versions):
        configured = boolean(config.get(feature.id, defaults.get(feature.id, False)))
        effective = feature.resolve(config) if configured is not None or feature.id == acmi_settings.SETTING else None
        return {"id": feature.id, "label": feature.label, "group": feature.group,
                "impact": feature.impact, "page": feature.page, "mode": feature.mode,
                "requires": list(feature.requires), "activates_with": list(feature.activates_with),
                "restart": False,
                "configured": configured, "effective": effective,
                "default": defaults.get(feature.id, False), "revision": revision(feature, config, versions)}

    @app.route("/api/staff/features", methods=["GET", "POST"])
    def staff_feature_management():
        scope = session.get("hoppie_csrf_scope")
        if not auth.same_origin_browser_request(app):
            return jsonify(error="Open Feature Management from the PAC website."), 403
        changing = request.method == "POST"
        if changing and (not scope or request.headers.get("X-Staff-Feature-Confirmation") != scope):
            return jsonify(error="Reload Feature Management and confirm the change."), 403

        try:
            with closing(db()) as con, con:
                con.execute("BEGIN IMMEDIATE" if changing else "BEGIN")
                pilot = auth.session_pilot(con)
                if not pilot:
                    return jsonify(error="Sign in again on the PAC website to use Feature Management."), 403
                administrator = bool(pilot["staff"])
                if not auth.scheduling_administrator(con, pilot):
                    return jsonify(error="Feature Management requires CEO or Site Administrator authority."), 403
                cargo_features = (cargo_orders.SETTING, "cargo_intermediate_rollover_enabled")
                visible = FEATURES if administrator else tuple(BY_ID[key] for key in cargo_features)
                config = settings()
                versions = revisions(con)
                if not changing:
                    history = con.execute("""SELECT actor_pilot_id, role_id, action, before_state, after_state, timestamp
                        FROM staff_role_audit WHERE action IN (?,?) AND (? OR role_id IN (?,?))
                        ORDER BY audit_id DESC LIMIT 25""",
                                          (AUDIT_ACTION, acmi_settings.AUDIT_ACTION, administrator, *cargo_features))
                    return jsonify(features=[feature_state(f, config, versions) for f in visible],
                                   history=[{"actor": row["actor_pilot_id"], "id": row["role_id"],
                                             "before": history_state(row, "before_state"),
                                             "after": history_state(row, "after_state"), "timestamp": row["timestamp"]}
                                            for row in history], confirmation=auth.ensure_website_csrf_scope())

                body = request.get_json(silent=True)
                if (not isinstance(body, dict) or set(body) != {"id", "enabled", "revision", "reason", "confirmed"}
                        or not isinstance(body["id"], str) or type(body["enabled"]) is not bool
                        or not isinstance(body["revision"], str) or len(body["revision"]) > 1024
                        or not isinstance(body["reason"], str) or len(body["reason"]) > 240
                        or not body["reason"].strip() or body["confirmed"] is not True):
                    return jsonify(error="Supply a feature, a current revision, confirmation and a reason."), 400
                feature = DIRECT.get(body["id"])
                if feature is None:
                    return jsonify(error="This feature cannot be changed here."), 400
                if feature not in visible:
                    return jsonify(error="This feature requires Site Administrator authority."), 403
                if body["revision"] != revision(feature, config, versions):
                    return jsonify(error="The configuration changed. Reload and review the current state."), 409

                updated = dict(config, **{feature.id: body["enabled"]})
                if body["enabled"] and not all(BY_ID[key].resolve(updated) is True for key in feature.requires):
                    return jsonify(error="Enable the required features before applying this change."), 409
                if not body["enabled"] and any(feature.id in f.requires
                                               and (f.resolve(config) is True
                                                    or f.activates_with and config.get(f.id) is True)
                                               for f in FEATURES):
                    return jsonify(error="Disable dependent features before applying this change."), 409
                audit_change(con, pilot["id"], config, updated, {feature.id}, body["reason"].strip())
                published = False
                try:
                    if updated[feature.id] is not config.get(feature.id):
                        save(updated)
                        published = True
                    persisted = settings()
                    expected = body["enabled"] and all(BY_ID[key].resolve(updated) is True
                                                       for key in feature.activates_with)
                    if persisted.get(feature.id) is not body["enabled"] or feature.resolve(persisted) is not expected:
                        raise OSError("Feature settings could not be verified after saving")
                    state = feature_state(feature, persisted, revisions(con))
                    con.commit()
                except (OSError, sqlite3.Error):
                    if published and settings() == updated:
                        save(config)
                    raise
                return jsonify(feature=state)
        except (OSError, sqlite3.Error):
            app.logger.exception("Unable to complete Staff feature change or read")
            return jsonify(error="Feature settings could not be verified. Reload to see the current state."), 503

    @app.after_request
    def private_feature_response(response):
        if request.endpoint == "staff_feature_management":
            response.headers["Cache-Control"] = "private, no-store"
        return response
