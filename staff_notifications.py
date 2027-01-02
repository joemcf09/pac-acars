"""Authorized, read-only Staff navigation work counts."""
from contextlib import closing
from dataclasses import dataclass
import sqlite3
import time
from typing import Callable

from flask import Blueprint, jsonify

import acmi
import acmi_admin
import acmi_operations
import activity
import auth
import airspace_policy
import conflict_zones
import company
import observer_access
import ops_exception_desk
import problem_reports
import staff_hoppie
import staff_roles
import va
from staff_capabilities import ACMI_APPROVE, ACMI_VIEW


@dataclass(frozen=True)
class Snapshot:
    con: sqlite3.Connection
    db_path: str
    settings: dict
    now: float
    administrator: bool
    observer: bool
    grants: frozenset

    def can_read(self, rule):
        return (self.administrator or company.capability_for(rule, "GET") in self.grants
                or self.observer and observer_access.observer_read_allowed(rule, "GET"))


@dataclass(frozen=True)
class Provider:
    destination: str
    subject: str
    read_rule: str
    resolve: Callable[[Snapshot], int]
    enabled: Callable[[dict], bool] = lambda settings: True
    permitted: Callable[[Snapshot], bool] = lambda snapshot: True


def sql_count(query):
    def resolve(snapshot):
        return snapshot.con.execute(query).fetchone()[0]
    return resolve


def airspace_count(snapshot):
    now = snapshot.now
    active = conflict_zones.zones(snapshot.settings, at=now, con=snapshot.con)
    due = sum(1 for zone in active
              if zone.get("expires") is not None and zone["expires"] <= now + 7*86400)
    failure = snapshot.con.execute("""SELECT action FROM airspace_audit
        WHERE action IN ('reference_refresh', 'reference_refresh_failed') ORDER BY serial DESC LIMIT 1""").fetchone()
    impacts = sum(len(item[key]) for item in airspace_policy.activation_impacts(snapshot.con, active)
                  for key in ("routings", "schedules", "flights"))
    return due + impacts + int(bool(failure and failure[0] == "reference_refresh_failed"))


PROVIDERS = (
    Provider("finance", "enterprise decisions awaiting approval", "/api/staff/finance/enterprise",
             sql_count("""SELECT COUNT(*) FROM enterprise_decisions WHERE status='proposed'
                 AND json_extract(data,'$.mode') IN ('assisted','managed')"""),
             permitted=lambda s: s.administrator and bool(s.con.execute(
                 "SELECT 1 FROM enterprise_settings LIMIT 1").fetchone())),
    Provider("airspace", "airspace reviews and reference import failures", "/api/staff/airspace", airspace_count),
    Provider("complaints", "shipper complaints awaiting a response", "/api/staff/complaints",
             sql_count("SELECT COUNT(*) FROM complaints WHERE status='open'")),
    Provider("applications", "pilot applications awaiting a decision", "/api/staff/overview",
             sql_count("SELECT COUNT(*) FROM applications WHERE status='Pending'")),
    Provider("reviews", "PIREPs awaiting review", "/api/staff/overview",
             sql_count("SELECT COUNT(*) FROM pireps WHERE demo=0 AND review_status='Pending'")),
    Provider("transfers", "transfer requests awaiting a decision", "/api/staff/transfers",
             sql_count("SELECT COUNT(*) FROM transfer_requests WHERE status='Pending'")),
    Provider("activity", "pilots overdue under the activity rule", "/api/staff/activity",
             lambda s: activity.overdue_count(s.con, s.settings, s.now),
             enabled=lambda settings: activity.policy(settings)["enabled"]),
    Provider("hoppie", "incoming messages awaiting review", "/api/staff/hoppie/audit",
             lambda s: staff_hoppie.inbound_awaiting_review(s.con, native_access=s.can_read("/api/staff/hoppie/flights"))),
    Provider("exceptions", "exceptions awaiting an OCC decision", "/api/staff/ops-exceptions",
             lambda s: ops_exception_desk.awaiting_decision(s.con)),
    Provider("mx", "open maintenance write-ups", "/api/staff/maintenance/<int:iid>/context",
             lambda s: va.open_item_count(s.con)),
    Provider("reports", "unresolved problem reports", "/api/staff/problem-reports",
             lambda s: problem_reports.unresolved_count(s.db_path)),
    Provider("acmi", "prepared ACMI plans awaiting approval", "/api/staff/acmi",
             lambda s: acmi_operations.awaiting_approval(s.con, s.now), enabled=acmi.enabled,
             permitted=lambda s: s.administrator or (ACMI_VIEW in s.grants
                 and ACMI_APPROVE in acmi_admin.delegated_mutations(s.grants))),
)


def register(app, db, settings, db_path):
    bp = Blueprint("staff_notifications", __name__)

    @bp.get("/api/staff/notifications")
    def notifications():
        if not auth.same_origin_browser_request(app):
            return jsonify(error="Open Staff notifications from the PAC website."), 403
        try:
            with closing(db()) as con, con:
                con.execute("PRAGMA query_only=ON")
                con.execute("BEGIN")
                pilot = auth.session_pilot(con)
                if not pilot:
                    return jsonify(error="Sign in on the PAC website.", signin=True), 401
                administrator = bool(pilot["staff"])
                grants = frozenset() if administrator else frozenset(company.grants_of(con, pilot["id"]))
                observer = not administrator and company.is_observer(con, pilot["id"])
                if not (administrator or observer or grants or staff_roles.has_ceo(con, pilot["id"])):
                    return jsonify(error="Staff access required."), 403
                snapshot = Snapshot(con, db_path(), settings(), time.time(), administrator, observer, grants)
                counts = {
                    entry.destination: {"count": entry.resolve(snapshot), "description": entry.subject}
                    for entry in PROVIDERS
                    if snapshot.can_read(entry.read_rule) and entry.permitted(snapshot) and entry.enabled(snapshot.settings)
                }
            return jsonify(counts=counts)
        except sqlite3.Error:
            app.logger.exception("Unable to read Staff notification counts")
            return jsonify(error="Staff notification counts are temporarily unavailable."), 503

    @bp.after_request
    def private(response):
        response.headers["Cache-Control"] = "private, no-store"
        return response

    app.register_blueprint(bp)
