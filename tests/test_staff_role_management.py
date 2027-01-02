"""Staff role migration, authorization parity, lifecycle, payroll and backup regression."""
from contextlib import closing
import datetime as dt
import io
import itertools
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
from unittest.mock import patch

from itsdangerous import TimestampSigner
from werkzeug.middleware.proxy_fix import ProxyFix

ROOT = Path(__file__).resolve().parent.parent
if len(sys.argv) == 1:
    with tempfile.TemporaryDirectory(prefix="pac-staff-roles-") as temp:
        data = Path(temp) / "data"
        data.mkdir()
        shutil.copy2(ROOT / "data" / "runways.json", data / "runways.json")
        sys.exit(subprocess.run([sys.executable, __file__, "--isolated"], cwd=ROOT,
                                env=dict(os.environ, PAC_DATA_DIR=str(data))).returncode)
sys.path.insert(0, str(ROOT))

import app as A
import auth
import company
import observer_access
import payroll
import relief
import staff_capabilities
import staff_roles
import va

relief.fetch_gdacs = lambda *_: []

PASSWORD = "Synthetic-Roles-Testing-2026"
ROLE_URL = "/api/staff/roles"
CATALOGUE_URL = ROLE_URL + "/catalogue"
baseline = json.loads((ROOT / "tests/fixtures/staff_roles_baseline.json").read_text())
owner = A.app.test_client()
assert owner.post("/api/auth/setup", json={"password": PASSWORD}).status_code == 200


def client(pid):
    c = A.app.test_client()
    assert c.post("/api/auth/login", json={"password": PASSWORD, "pilot_id": pid}).status_code == 200
    return c


def bearer_client(pid):
    c = A.app.test_client()
    response = c.post("/api/auth/token", json={"pilot_id": pid, "password": PASSWORD})
    assert response.status_code == 200
    return c, {"Authorization": "Bearer " + response.json["token"]}


def catalogue():
    return owner.get(ROLE_URL).get_json()


def role(role_id):
    return next(r for r in catalogue()["roles"] if r["key"] == role_id)


def change(operation, status=200, acting=owner, csrf=True, **fields):
    token = catalogue()["csrf_token"]
    response = acting.post(CATALOGUE_URL, json={"operation": operation, **fields},
                           headers={"X-Role-CSRF": token} if csrf else {})
    assert response.status_code == status, (operation, response.status_code, response.get_json())
    return response.get_json()


def update(role_id, **changes):
    data = role(role_id)
    fields = {key: data[key] for key in (*staff_roles.FIELDS, "stipend_cents", "grants", "revision")}
    return change("edit", role=role_id, **{**fields, **changes})


def assign(pid, role_id, status=200, *, remove=False, note=""):
    token = catalogue()["csrf_token"]
    response = owner.post(ROLE_URL, headers={"X-Role-CSRF": token},
                          json={"pilot_id": pid, "role": role_id, "remove": remove, "note": note})
    assert response.status_code == status, response.get_json()
    return response.get_json()


def access(pid, **params):
    return owner.get(ROLE_URL + "/access/" + pid, query_string=params).get_json()


for i in range(2, 7):
    pid = f"PAC{i:04}"
    with closing(A.db()) as con, con:
        con.execute("INSERT INTO pilots (id,name,status,checkride,staff) VALUES (?,?,'Active','Passed',?)",
                    (pid, "Synthetic Pilot " + str(i), int(i in (4, 6))))
    auth._set_password(pid, PASSWORD)
pilot, observer, full, ceo_only, second_full = (client(f"PAC{i:04}") for i in range(2, 7))

# Build a pre-v1 backup from an otherwise representative PAC database, including existing
# timestamps, notes, pay runs and an unknown assignment.
legacy_db = A.DATA / "legacy-role-test.db"
with closing(A.db()) as live, closing(sqlite3.connect(legacy_db)) as legacy:
    live.backup(legacy)
    with legacy:
        payroll.migrate(legacy)
        for name in ("staff_role_migrations", "staff_role_definitions", "staff_role_permissions", "staff_role_rates",
                     "staff_role_tombstones", "staff_role_audit"):
            legacy.execute("DROP TABLE " + name)
        legacy.execute("DROP INDEX staff_role_assignments_by_role")
        legacy.execute("INSERT INTO roles VALUES ('PAC0002','fleet_mgr','original note',123)")
        legacy.execute("INSERT INTO roles VALUES ('PAC0002','legacy_unknown','preserve this',456)")
        legacy.execute("INSERT INTO role_pay_runs VALUES ('PAC0002','fleet_mgr','2020-W01',789,2500)")
    legacy.row_factory = sqlite3.Row
    # Interrupt migration inside its transaction. Startup must neither mark the
    # version complete nor leave half-seeded tables behind.
    with patch.dict(company.ROLE_PLAYBOOK, {"fleet_mgr": (None, "")}):
        try:
            A.prepare_database(legacy)
        except sqlite3.IntegrityError:
            pass
        else:
            raise AssertionError("Expected migration rollback")
    assert not legacy.execute("SELECT 1 FROM sqlite_master WHERE name='staff_role_migrations'").fetchone()
    A.prepare_database(legacy)
    assert [tuple(r) for r in legacy.execute("SELECT role,note,since FROM roles WHERE pilot_id='PAC0002' ORDER BY role")] == [
        ("fleet_mgr", "original note", 123.0), ("legacy_unknown", "preserve this", 456.0)]
    assert staff_roles.assignments(legacy, pid="PAC0002")[1]["status"] == "legacy"
    assert company.roles_of(legacy, "PAC0002") == {"fleet_mgr"}
    assert legacy.execute("SELECT amount FROM role_pay_runs WHERE period='2020-W01'").fetchone()[0] == 2500

    scheduler = next(r for r in staff_roles.definitions(legacy) if r["key"] == staff_roles.SCHEDULER)
    assert set(scheduler["grants"]) == set(staff_roles.SCHEDULER_GRANTS)
    # A migrated database may already have an intentionally customized
    # Scheduler position. Default seeding must preserve it and its grants.
    legacy.execute("SAVEPOINT scheduler_fixture")
    legacy.execute("DELETE FROM staff_role_migrations WHERE version=2")
    legacy.execute("DELETE FROM staff_role_permissions WHERE role_id='scheduler'")
    legacy.execute("DELETE FROM staff_role_rates WHERE role_id='scheduler'")
    legacy.execute("DELETE FROM staff_role_definitions WHERE role_id='scheduler'")
    custom = staff_roles.role_change(legacy, "PAC0001", {"operation": "create", "title": "Scheduler",
        "grants": [staff_capabilities.SCHEDULE_VIEW]})["role_id"]
    company.assign(legacy, "PAC0002", custom)
    before = staff_roles.definitions(legacy)
    staff_roles.migrate_scheduler(legacy)
    staff_roles.migrate_scheduler(legacy)
    assert staff_roles.definitions(legacy) == before and custom in company.roles_of(legacy, "PAC0002")
    assert staff_capabilities.ACMI_VIEW not in company.grants_of(legacy, "PAC0002")
    legacy.execute("ROLLBACK TO scheduler_fixture")
    legacy.execute("RELEASE scheduler_fixture")

    # Compare the pre-migration route gate, handler checks, protected identities
    # and compatibility projections for all single roles and pairs.
    checks = baseline["checks"]
    cases = [()] + [(r,) for r in checks] + list(itertools.combinations(checks, 2))
    con = legacy
    reviewed_extensions = set()
    scope_by_route = {tuple(route): section for section, operations in baseline["scope"].items() for route in operations}
    comms_routes = {("GET", "/api/staff/hoppie/flights"), ("GET", "/api/staff/hoppie/conversations"),
                    ("GET", "/api/staff/hoppie/flight-context"), ("GET", "/api/staff/hoppie/flight-release"),
                    ("POST", "/api/staff/hoppie/preview"), ("GET", "/api/staff/hoppie/templates"),
                    ("POST", "/api/staff/hoppie/templates")}
    scope_by_route.update(dict.fromkeys(comms_routes, "hoppie_comms"))
    known_routes = {tuple(r) for r in baseline["routes"]} | comms_routes | {
        ("GET", "/api/staff/cargo-commercial/<shipment_id>"),
        ("POST", "/api/staff/cargo-commercial/<shipment_id>"),
        ("POST", "/api/staff/holiday-logos"),
        ("DELETE", "/api/staff/holiday-logos/<logo_id>"),
    }
    app_rules = {(method, rule.rule) for rule in A.app.url_map.iter_rules() for method in rule.methods}
    role_admin_routes = {
        ("GET", "/api/staff/features"),
        ("POST", "/api/staff/features"),
        ("GET", "/api/staff/roles/access/<pid>"),
        ("GET", "/api/staff/roles/audit"),
        ("GET", "/api/staff/roles/authority"),
        ("POST", "/api/staff/roles/authority"),
        ("POST", "/api/staff/roles/catalogue"),
        ("GET", "/api/staff/acars/build"),
        ("GET", "/api/staff/acmi/settings"),
        ("POST", "/api/staff/acmi/settings"),
    }
    staff_routes = {(method, rule) for method, rule in app_rules
                    if rule.startswith("/api/staff/") and method not in {"HEAD", "OPTIONS"}}
    scoped_art_routes = {(method, f"/api/staff/{section}-art/<key>{suffix}")
                         for section in ("cargo-campaign", "relief")
                         for method, suffix in (("GET", ""), ("GET", "/<version>"), ("POST", ""))}
    programme_art_routes = {(method, f"/api/staff/programme-art/<key>{suffix}")
                            for method, suffix in (("GET", ""), ("GET", "/<version>"), ("POST", ""))}
    art_routes = scoped_art_routes | programme_art_routes
    assert art_routes <= staff_routes
    assert all(observer_access.observer_read_allowed(rule, method) == (method == "GET") for method, rule in art_routes)
    assert all(company.capability_for(rule, method) is None for method, rule in programme_art_routes)
    campaign_reports = {("GET", "/api/staff/cargo-campaigns/history"),
                        ("GET", "/api/staff/cargo-campaigns/<int:cid>/analytics")}
    assert campaign_reports <= staff_routes
    assert all(observer_access.observer_read_allowed(rule, method) for method, rule in campaign_reports)
    assert all(company.capability_for(rule, method) == "cargo.campaigns.manage" for method, rule in campaign_reports)
    staff_routes -= art_routes | campaign_reports
    schedule_routes = {pair for pair in staff_routes if pair[1] == "/api/staff/schedules"
                       or pair[1].startswith("/api/staff/schedules/")}
    mode_routes = {("GET", "/api/staff/scheduled-mode"), ("POST", "/api/staff/scheduled-mode")}
    acmi_reads = {("GET", "/api/staff/acmi"), ("GET", "/api/staff/acmi/contracts/<key>"),
                  ("GET", "/api/staff/acmi/customers/<key>/logo/<asset>")}
    acmi_drafts = {("POST", "/api/staff/acmi/drafts")}
    acmi_admin = {("POST", "/api/staff/acmi/customers"), *{
        ("POST", "/api/staff/acmi/contracts/<key>/" + action) for action in ("aircraft", "award", "discard", "tier", "numbers", "operations", "operations/approve", "operations/withdraw", "lifecycle")}}
    acmi_routes = acmi_reads | acmi_drafts | acmi_admin
    assert acmi_routes <= staff_routes
    assert all(observer_access.observer_read_allowed(rule, method) for method, rule in acmi_reads)
    assert all(not observer_access.observer_read_allowed(rule, method) for method, rule in acmi_drafts | acmi_admin)
    assert dict((rule.rsplit("/", 1)[-1], company.capability_for(rule, method)) for method, rule in acmi_admin) == {
        "customers": staff_capabilities.ACMI_CUSTOMERS, "award": staff_capabilities.ACMI_AWARD,
        "discard": staff_capabilities.ACMI_DISCARD, "tier": staff_capabilities.ACMI_TIERS,
        "aircraft": staff_capabilities.ACMI_AIRCRAFT, "numbers": staff_capabilities.ACMI_NUMBERS,
        "operations": staff_capabilities.ACMI_PREPARE, "approve": staff_capabilities.ACMI_APPROVE,
        "withdraw": staff_capabilities.ACMI_APPROVE, "lifecycle": staff_capabilities.ACMI_LIFECYCLE,
    }
    assert set(company.capability_for(rule, method) for method, rule in acmi_drafts | acmi_admin) == set(staff_capabilities.ACMI_MUTATIONS)
    finance_routes = {("GET", "/api/staff/finance/" + report) for report in staff_capabilities.FINANCE_REPORTS} | {
        ("GET", "/api/staff/finance/export"), ("GET", "/api/staff/finance/ledger/<source>/<entry>"),
        ("POST", "/api/staff/finance/scenario"), ("GET", "/api/staff/finance/enterprise"),
    }
    enterprise_mutation = ("POST", "/api/staff/finance/enterprise/<action>")
    assert enterprise_mutation in staff_routes
    assert observer_access.classification(*enterprise_mutation) == "mutation"
    assert company.capability_for(enterprise_mutation[1], enterprise_mutation[0]) is None
    staff_routes.remove(enterprise_mutation)
    publication_routes = {("GET", "/api/staff/finance/publications"),
                          ("GET", "/api/staff/finance/publications/<key>"),
                          ("POST", "/api/staff/finance/publications/<key>")}
    assert publication_routes <= staff_routes
    assert all(not observer_access.observer_read_allowed(rule, method) for method, rule in publication_routes)
    staff_routes -= publication_routes
    assert finance_routes <= staff_routes
    assert all(observer_access.classification(method, rule) is not None for method, rule in finance_routes)
    assert mode_routes <= staff_routes
    demand_routes = {(method, "/api/staff/cargo-demand" + suffix) for method, suffix in (
        ("GET", ""), ("POST", ""), ("GET", "/management"), ("GET", "/status"), ("POST", "/management"),
        ("GET", "/airport/<code>"), ("GET", "/preview"), ("POST", "/preview"), ("GET", "/performance"),
        ("GET", "/recommendations"), ("GET", "/recommendations/forecast"))}
    assert demand_routes <= staff_routes
    assert all(observer_access.observer_read_allowed(rule, method) == (method == "GET") for method, rule in demand_routes)
    assert not observer_access.observer_read_allowed("/api/staff/cargo-demand", "POST")
    assert all(company.capability_for(rule, method) == "cargo.demand.manage" for method, rule in demand_routes)
    staff_routes -= demand_routes
    reviewed_extensions.update(demand_routes | {("GET", "/api/staff/cargo-stock")})
    otto_reads = {("GET", "/api/staff/otto"), ("GET", "/api/staff/otto/<flight_id>"), ("GET", "/api/staff/otto/priorities"),
                  ("GET", "/api/staff/otto/rotations"), ("GET", "/api/staff/otto/routings"),
                  ("GET", "/api/staff/otto/fleet-locations"),
                  ("GET", "/api/staff/otto/navigation")}
    otto_dispatch = {("GET", "/api/staff/otto/options"), ("GET", "/api/staff/otto/schedules"),
                     ("GET", "/api/staff/otto/queue"), ("POST", "/api/staff/otto/queue"),
                     ("POST", "/api/staff/otto/dispatch"), ("POST", "/api/staff/otto/loadsheet"),
                     ("POST", "/api/staff/otto/plan"), ("POST", "/api/staff/otto/<flight_id>/recovery"),
                     ("POST", "/api/staff/otto/rotations"), ("POST", "/api/staff/otto/routings")}
    otto_config = {(method, "/api/staff/otto-policy") for method in ("GET", "POST")} | {
        ("POST", "/api/staff/otto/navigation")}
    otto_expedite = {("POST", "/api/staff/otto/<flight_id>/expedite")}
    otto_turnaround = {("POST", "/api/staff/otto/<flight_id>/turnaround")}
    otto_routes = otto_reads | otto_dispatch | otto_config | otto_expedite | otto_turnaround
    assert otto_routes <= staff_routes
    assert all(observer_access.classification(method, rule) is not None for method, rule in otto_routes)
    assert all(observer_access.observer_read_allowed(rule, method) for method, rule in otto_reads)
    assert all(not observer_access.observer_read_allowed(rule, method) for method, rule in otto_dispatch | otto_config | otto_expedite | otto_turnaround)
    assert all(company.capability_for(rule, method) == "operations.otto.view" for method, rule in otto_reads)
    assert all(company.capability_for(rule, method) == "operations.otto.dispatch" for method, rule in otto_dispatch)
    expedite_grant = staff_capabilities.OTTO_EXPEDITE
    assert all(company.capability_for(rule, method) == expedite_grant for method, rule in otto_expedite)
    assert staff_capabilities.CATALOGUE[expedite_grant].prerequisites == (staff_capabilities.OTTO_VIEW,)
    assert all(expedite_grant not in grants for grants in staff_capabilities.DEFAULT_GRANTS_V1.values())
    turnaround_grant = staff_capabilities.OTTO_TURNAROUND
    assert all(company.capability_for(rule, method) == turnaround_grant for method, rule in otto_turnaround)
    assert staff_capabilities.CATALOGUE[turnaround_grant].prerequisites == (staff_capabilities.OTTO_VIEW,)
    assert all(turnaround_grant not in grants for grants in staff_capabilities.DEFAULT_GRANTS_V1.values())
    assert all(company.capability_for(rule, method) is None for method, rule in otto_config)
    staff_routes -= otto_routes
    airspace = {operation: key for key in (staff_capabilities.AIRSPACE_VIEW, staff_capabilities.AIRSPACE_PREPARE,
                                          staff_capabilities.AIRSPACE_APPROVE)
                for operation in staff_capabilities.CATALOGUE[key].operations}
    assert airspace.keys() <= staff_routes
    assert all(company.capability_for(rule, method) == key for (method, rule), key in airspace.items())
    staff_routes -= airspace.keys()

    mx_routes = {(method, "/api/staff/mx" + path) for method, path in [
        ("GET", ""), ("GET", "/aircraft/<asset>"), ("GET", "/history"), ("GET", "/planning"),
        ("GET", "/programs"), ("GET", "/recommend"), ("POST", "/programs"), ("POST", "/providers"),
        ("POST", "/facilities"), ("POST", "/orders"), ("POST", "/orders/<identity>/plan"),
        ("POST", "/orders/<identity>/work"), ("POST", "/orders/<identity>/approve"),
        ("POST", "/aircraft/<asset>/adjust"),
    ]}
    mx_activation = {(method, "/api/staff/mx/activation") for method in ("GET", "POST")}
    assert mx_routes | mx_activation <= staff_routes
    assert all(not observer_access.observer_read_allowed(rule, method) for method, rule in mx_routes | mx_activation)
    assert all(company.capability_for(rule, method) is None for method, rule in mx_activation)
    staff_routes -= mx_routes | mx_activation
    reviewed_extensions.update(mx_routes)
    notifications = ("GET", "/api/staff/notifications")
    assert notifications in staff_routes
    assert observer_access.classification(*notifications) == "read"
    assert company.capability_for(notifications[1], notifications[0]) is None
    staff_routes.remove(notifications)
    personnel_reads = {("GET", "/api/staff/personnel/" + rule) for rule in
                       ("directory", "links", "record/<subject>", "record/<subject>/<section>", "record/<subject>/flights/<int:report_id>")}
    assert personnel_reads <= staff_routes
    assert all(observer_access.classification(*route) == "read" for route in personnel_reads)
    assert all(company.capability_for(rule, method) == staff_capabilities.PERSONNEL_AUDIT for method, rule in personnel_reads)
    staff_routes -= personnel_reads
    reviewed_extensions.update(personnel_reads)
    station_inventory = "/api/staff/cargo-demand/airport/<code>/inventory"
    station_operations = {(method, station_inventory) for method in ("GET", "POST")}
    assert station_operations <= staff_routes
    assert observer_access.classification("GET", station_inventory) == "privileged_read"
    assert observer_access.classification("POST", station_inventory) == "mutation"
    assert all(not observer_access.observer_read_allowed(path, method)
               and company.capability_for(path, method) is None for method, path in station_operations)
    staff_routes -= station_operations
    integrity = "/api/staff/cargo-demand/integrity"
    integrity_operations = {("GET", integrity), ("POST", integrity + "/scan"), ("GET", integrity + "/classification")}
    integrity_admin = {("POST", integrity + "/repair"), ("GET", integrity + "/history"),
                       ("GET", integrity + "/bulk"), ("GET", integrity + "/bulk/<operation>"),
                       ("POST", integrity + "/bulk/verify"), ("POST", integrity + "/bulk/<operation>/<action>")}
    assert integrity_operations | integrity_admin <= staff_routes
    assert observer_access.observer_read_allowed(integrity, "GET")
    assert all(not observer_access.observer_read_allowed(path, method)
               for method, path in integrity_admin | {("POST", integrity + "/scan"), ("GET", integrity + "/classification")})
    assert observer_access.classification("GET", integrity + "/classification") == "privileged_read"
    assert all(company.capability_for(path, method) == "cargo.demand.manage" for method, path in integrity_operations)
    assert all(company.capability_for(path, method) is None for method, path in integrity_admin)
    staff_routes -= integrity_operations | integrity_admin
    reviewed_extensions.update(integrity_operations)
    diagnostics = "/api/staff/diagnostic-backups"
    diagnostic_routes = {("GET", diagnostics), ("GET", diagnostics + "/progress"),
                         ("POST", diagnostics + "/analysis"), ("POST", diagnostics + "/download")}
    assert diagnostic_routes <= staff_routes
    assert all(not observer_access.observer_read_allowed(path, method)
               and company.capability_for(path, method) is None for method, path in diagnostic_routes)
    staff_routes -= diagnostic_routes

    database_maintenance_routes = {(method, "/api/staff/database-maintenance") for method in ("GET", "POST")}
    assert database_maintenance_routes <= staff_routes
    assert all(not observer_access.observer_read_allowed(path, method)
               and company.capability_for(path, method) is None for method, path in database_maintenance_routes)
    staff_routes -= database_maintenance_routes
    planning = "/api/staff/planning-api"
    planning_routes = {("GET", planning), ("GET", planning + "/contract"), ("POST", planning),
                       ("PATCH", planning + "/config"), ("PATCH", planning + "/keys/<key_id>"),
                       ("POST", planning + "/keys/<key_id>/<action>")}
    assert planning_routes <= staff_routes
    assert all(not observer_access.observer_read_allowed(path, method)
               and company.capability_for(path, method) is None for method, path in planning_routes)
    staff_routes -= planning_routes
    fleet_management_routes = {
        ("GET", "/api/staff/fleet-types/economics"): ("fleet.types.manage", "privileged_read"),
        ("POST", "/api/staff/fleet-types/economics"): ("fleet.types.manage", "mutation"),
        ("GET", "/api/staff/fleet-types/artwork"): ("fleet.types.manage", "privileged_read"),
        ("POST", "/api/staff/fleet-types/artwork/preview"): ("fleet.types.manage", "privileged_read"),
        ("POST", "/api/staff/fleet-types/artwork/apply"): ("fleet.types.manage", "mutation"),
        ("POST", "/api/staff/fleet-types/artwork/restore"): ("fleet.types.manage", "mutation"),
        ("POST", "/api/staff/airframes/economics"): ("fleet.airframes.manage", "mutation"),
        ("POST", "/api/staff/airframes/ownership"): ("fleet.airframes.manage", "mutation"),
    }
    assert fleet_management_routes.keys() <= staff_routes
    for (method, rule), (capability, classification) in fleet_management_routes.items():
        assert company.capability_for(rule, method) == capability
        assert observer_access.classification(method, rule) == classification
    staff_routes -= fleet_management_routes.keys()
    reviewed_extensions.update(fleet_management_routes)
    site_updates = {(method, "/api/staff/site-updates") for method in ("GET", "POST")}
    assert site_updates <= staff_routes
    assert all(not observer_access.observer_read_allowed(path, method)
               and company.capability_for(path, method) is None for method, path in site_updates)
    staff_routes -= site_updates
    expiry_routes = {
        ("GET", "/api/staff/booking-expiration"): "privileged_read",
        ("POST", "/api/staff/booking-expiration"): "mutation",
        ("GET", "/api/staff/flight-ops/<pid>/booking"): "safe_read",
        ("POST", "/api/staff/flight-ops/<pid>/extend"): "mutation",
    }
    assert expiry_routes.keys() <= staff_routes
    assert observer_access.observer_read_allowed("/api/staff/flight-ops/<pid>/booking", "GET")
    for method, rule in expiry_routes:
        assert company.capability_for(rule, method) is None
        assert observer_access.classification(method, rule) is not None
    staff_routes -= expiry_routes.keys()
    assert staff_routes - schedule_routes - mode_routes - acmi_routes - finance_routes == known_routes | role_admin_routes
    assert observer_access.observer_read_allowed("/api/staff/scheduled-mode", "GET")
    assert not observer_access.observer_read_allowed("/api/staff/scheduled-mode", "POST")
    assert schedule_routes <= staff_capabilities.OPERATIONS.keys()
    assert all(observer_access.classification(method, rule) is not None for method, rule in schedule_routes)
    observer_reads = {rule: observer_access.classification(method, rule)
                      for method, rule in staff_routes - schedule_routes - mode_routes - acmi_routes - finance_routes if observer_access.observer_read_allowed(rule, method)}
    assert observer_reads == baseline["observer_reads"]
    reviewed_staff_routes = (airspace.keys() | set(scope_by_route) | schedule_routes | acmi_routes | finance_routes |
                             scoped_art_routes | campaign_reports | otto_reads | otto_dispatch | otto_expedite | otto_turnaround | reviewed_extensions)
    assert {pair for pair in staff_capabilities.OPERATIONS if pair[1].startswith("/api/staff/")} == reviewed_staff_routes
    assert staff_capabilities.OPERATIONS.keys() <= app_rules
    assert len(staff_capabilities.OPERATIONS) == sum(len(cap.operations) for cap in staff_capabilities.CATALOGUE.values())
    for roles in cases:
        with con:
            con.execute("DELETE FROM roles WHERE pilot_id='PAC0003'")
            for key in roles:
                company.assign(con, "PAC0003", key)
            caps = set().union(*(checks[r]["caps"] for r in roles))
            handler_checks = set().union(*(checks[r]["handler"] for r in roles))
            grants = company.grants_of(con, "PAC0003")
            assert set(company.caps_of(con, "PAC0003")) == caps, roles
            assert company.is_observer(con, "PAC0003") == ("staff_observer" in roles), roles
            for check in ("ceo_desk", "fleet_market", "fleet_recs", "complaints", "roles", "accounts"):
                before = ("complaints" if check == "accounts" else check) in handler_checks
                assert company.may(con, "PAC0003", check) == before, (roles, check)
            for method, rule in known_routes:
                originally_scoped = scope_by_route.get((method, rule)) in caps
                now_scoped = company.capability_for(rule, method) in grants
                originally_observed = "staff_observer" in roles and method == "GET" and rule in baseline["observer_reads"]
                now_observed = "staff_observer" in roles and observer_access.observer_read_allowed(rule, method)
                for full_staff in (False, True):
                    assert (full_staff or originally_scoped or originally_observed) == (
                        full_staff or now_scoped or now_observed), (roles, method, rule)
    defaults = {r["key"]: r for r in staff_roles.definitions(legacy)}
    assert set(defaults) == set(baseline["roles"]) | {staff_roles.SCHEDULER}
    assert {key: [defaults[key]["title"], defaults[key]["does"]] for key in baseline["roles"]} == baseline["roles"]
    assert {key: r["pay"] for key, r in defaults.items()} == {key: baseline["pay"].get(key, 0) for key in defaults}
    with legacy:
        legacy.execute("UPDATE staff_role_definitions SET title='Saved edit' WHERE role_id='fleet_mgr'")
    A.prepare_database(legacy)
    assert next(r for r in staff_roles.definitions(legacy) if r["key"] == "fleet_mgr")["title"] == "Saved edit"
print(f"  ok  transactional migration and parity across {len(cases)} role combinations, both staff flags and {len(known_routes)} operations")

assert pilot.post(ROLE_URL, json={"pilot_id": "PAC0002", "role": "ceo"}).status_code == 403
full_api, full_headers = bearer_client("PAC0004")
blocked = full_api.post(ROLE_URL, json={"pilot_id": "PAC0002", "role": "ceo"}, headers=full_headers)
assert blocked.status_code == 403 and "CEO and Site Administrator" in blocked.json["error"]
assert full.get(ROLE_URL + "/audit").status_code == 403
assert full.get(ROLE_URL + "/access/PAC0002").status_code == 403
assert owner.post(ROLE_URL, json={"pilot_id": "PAC0002", "role": "ceo"},
                  headers={"Origin": "https://example.invalid", "X-Role-CSRF": catalogue()["csrf_token"]}).status_code == 403
assert owner.post(ROLE_URL, data="pilot_id=PAC0002&role=ceo",
                  headers={"X-Role-CSRF": catalogue()["csrf_token"]}).status_code == 403
assign("PAC0005", "ceo")
assert ceo_only.get(ROLE_URL).status_code == 403
assert ceo_only.post(ROLE_URL, json={"pilot_id": "PAC0002", "role": "ceo"}).status_code == 403
assert not ceo_only.get("/api/auth/me").get_json()["pilot"]["staff"]
assign("PAC0001", "ceo", 400, remove=True)
assert full.delete("/api/staff/pilots/PAC0001", json={"confirm": "PAC0001"}).status_code == 400
change("create", 403, csrf=False, title="Request missing token")
change("create", 403, acting=second_full, title="Token from a different session")
for key in ("full_staff", "roles", "backup.restore", "fleet.acquisition.approve"):
    change("create", 400, title="Unsupported grant", grants=[key])
change("create", 400, title="Unexpected field", staff=True)
change("create", 400, title="Immutable key", role="ceo")
for cents in (-1, "NaN", "Infinity", 100_000_001, 1.01, True):
    change("create", 400, title="Invalid stipend", stipend_cents=cents)
change("delete", 400, role="ceo", revision=role("ceo")["revision"], confirmed=True)
change("retire", 400, role="staff_observer", revision=role("staff_observer")["revision"], confirmed=True)
change("duplicate", 400, role="staff_observer", revision=role("staff_observer")["revision"])
print("  ok  protected role mutations, scoped administration, CSRF, last-administrator and input guards")

cargo_grants = ["cargo.campaigns.manage", "cargo.relief.manage"]
cargo = change("create", title="Cargo Operations Manager", description="Manage relief and campaigns",
               watch="Check the relief queue", action="Record campaign decisions", stipend_cents=125050,
               grants=cargo_grants)["role_id"]
empty = change("create", title="Responsibilities Only")["role_id"]
assert not role(empty)["grants"]
assert access("PAC0002", role=cargo, operation="assign")["projection"]["gained"] == cargo_grants
assign("PAC0002", cargo, note="Schedule review each Monday")
assert pilot.get("/api/staff/cargo-campaigns").status_code == 200
campaign = {"title": "Synthetic cargo campaign", "start_date": "2026-12-01", "end_date": "2026-12-31",
            "target_lbs": 12000, "destinations": ["KCVG"]}
assert pilot.post("/api/staff/cargo-campaigns", json=campaign).status_code == 201
assert pilot.get("/api/staff/relief").status_code == 200
for unavailable in ("events", "backup/download", "roles", "overview", "market", "fleet-catalog"):
    assert pilot.get("/api/staff/" + unavailable).status_code == 403, unavailable
assert pilot.get("/api/auth/me").get_json()["pilot"]["staff_grants"] == cargo_grants
assert pilot.get("/api/pilot/me").get_json()["staff_grants"] == cargo_grants
with closing(A.db()) as con:
    assert company.playbook_for(con, "PAC0002")[0]["watch"] == "Check the relief queue"
    stamp = company.role_stamp(con, "PAC0002")
assert access("PAC0002")["pay_cents"] == 125050
assert access("PAC0002")["grants"] == {key: [cargo] for key in cargo_grants}
assign("PAC0002", cargo, note="Schedule review each Monday")
assert len([r for r in catalogue()["holders"] if r["role"] == cargo]) == 1
before = role(cargo)
second_admin = client("PAC0006")
assign("PAC0006", "ceo")
token_second = second_admin.get(ROLE_URL).get_json()["csrf_token"]
preview = update(cargo, grants=["cargo.relief.manage"], preview=True)
assert preview["pilots"][0]["lost"] == ["cargo.campaigns.manage"]
update(cargo, grants=["cargo.relief.manage"])
assert pilot.get("/api/staff/cargo-campaigns").status_code == 403
assert pilot.post("/api/staff/cargo-campaigns", json=campaign).status_code == 403
assert pilot.get("/api/staff/relief").status_code == 200
with closing(A.db()) as con:
    assert company.role_stamp(con, "PAC0002") != stamp
response = second_admin.post(CATALOGUE_URL, headers={"X-Role-CSRF": token_second}, json={
    "operation": "edit", "role": cargo, "revision": before["revision"], "title": "Stale edit"})
assert response.status_code == 409 and role(cargo)["title"] == before["title"]
print("  ok  granular access, effective preview, immediate revocation and stale revisions across two administrators")

dup = change("duplicate", role=cargo, revision=role(cargo)["revision"])["role_id"]
assert role(dup)["grants"] == ["cargo.relief.manage"] and role(dup)["stipend_cents"] == 125050
assert all(r["role"] != dup for r in catalogue()["holders"])
assign("PAC0002", dup)
assert access("PAC0002", role=cargo, operation="revoke")["projection"]["retained"] == ["cargo.relief.manage"]
assign("PAC0002", cargo, remove=True)
assert pilot.get("/api/staff/relief").status_code == 200
rev = role(dup)["revision"]
change("retire", 400, role=dup, revision=rev)
change("retire", role=dup, revision=rev, confirmed=True)
assert pilot.get("/api/staff/relief").status_code == 403 and access("PAC0002")["pay_cents"] == 0
assert access("PAC0002")["assignments"][0]["status"] == "retired"
assign("PAC0003", dup, 400)
change("delete", 409, role=dup, revision=role(dup)["revision"], confirmed=True)
reactivation = change("reactivate", role=dup, revision=role(dup)["revision"], preview=True)
assert reactivation["pilots"][0]["gained"] == ["cargo.relief.manage"]
assert reactivation["pilots"][0]["pay_change_cents"] == 125050
change("reactivate", role=dup, revision=role(dup)["revision"], confirmed=True)
assert pilot.get("/api/staff/relief").status_code == 200
assign("PAC0002", dup, remove=True)
change("delete", role=dup, revision=role(dup)["revision"], confirmed=True)
assert dup not in {r["key"] for r in catalogue()["roles"]}
with patch("staff_roles.uuid.uuid4", return_value=SimpleNamespace(hex=dup.removeprefix("role_"))):
    change("create", 409, title="Retired identifier")
assign("PAC0002", dup, 400)

assign("PAC0003", "staff_observer")
with patch.object(relief, "refresh") as refresh:
    assert observer.get("/api/staff/relief").status_code == 200
    refresh.assert_not_called()
assign("PAC0003", cargo)
assert observer.get("/api/staff/relief").status_code == 200
assert observer.get("/api/staff/roles/audit").status_code == 403
assert observer.get("/api/staff/roles/access/PAC0002").status_code == 403
assert observer.get(ROLE_URL).get_json()["csrf_token"] is None
assert all("note" not in h for h in observer.get(ROLE_URL).get_json()["holders"])
assert observer.post("/api/staff/events", json={}).status_code == 403
with closing(A.db()) as con, con:
    relief.migrate(con)
    con.execute("INSERT INTO relief_drafts (id,data,status,created,updated) VALUES ('synthetic-draft','{}','draft',1,1)")
assert observer.post("/api/staff/relief/synthetic-draft/dismiss", json={}).status_code == 200
with closing(A.db()) as con:
    assert con.execute("SELECT status FROM relief_drafts WHERE id='synthetic-draft'").fetchone()[0] == "dismissed"
assert all("password_hash" not in r for r in observer.get("/api/staff/overview").get_json()["roster"])

commercial = change("create", title="Shipper Account Analyst", grants=["company.accounts.view"])["role_id"]
assign("PAC0002", commercial)
assert pilot.get("/api/staff/accounts").status_code == 200
assert pilot.get("/api/staff/lanes").status_code == 200
assert pilot.get("/api/staff/complaints").status_code == 403
recommend = change("create", title="Aircraft Analyst", grants=["fleet.acquisition.recommend"])["role_id"]
assign("PAC0002", recommend)
assert pilot.get("/api/staff/fleet-recs").status_code == 200
assert pilot.get("/api/staff/market").status_code == 403
assert pilot.get("/api/staff/airframes").status_code == 403
print("  ok  duplication, union, lifecycle, non-reused IDs, Observer union and independent handler checks")

# Audit and lifecycle commits are atomic, including when audit persistence fails.
with closing(A.db()) as con:
    con.execute("""CREATE TEMP TRIGGER simulate_audit_error BEFORE INSERT ON staff_role_audit
        BEGIN SELECT RAISE(ABORT, 'synthetic audit write failure'); END""")
    saved = role(empty)
    try:
        with con:
            con.execute("BEGIN IMMEDIATE")
            staff_roles.role_change(con, "PAC0001", {"operation": "edit", "role": empty,
                                                    "revision": saved["revision"], "title": "Rolled back"})
    except sqlite3.IntegrityError:
        pass
    else:
        raise AssertionError("Expected simulated audit failure")
assert role(empty)["title"] == "Responsibilities Only"

# Simulate completed weeks with the real payroll writer. Changing the amount
# after a period cutoff must leave the old rate and historical wallet record alone.
now = time.time()
pay_role = change("create", title="Payroll fixture", stipend_cents=12345)["role_id"]
assign("PAC0002", pay_role)
today = dt.datetime.fromtimestamp(now, dt.timezone.utc).date()
first_payout = payroll._epoch(today + dt.timedelta(days=7 - today.weekday())) + 3600
with closing(A.db()) as con, con:
    payroll.migrate(con)
    payroll._pay_role_stipends(con, va.add_tx, lambda *_: "Cadet", first_payout)
    old = [tuple(r) for r in con.execute("SELECT period,amount FROM role_pay_runs WHERE role=?", (pay_role,))]
    assert len(old) == 1 and old[0][1] == 123.45, old
with patch.object(staff_roles, "time", SimpleNamespace(time=lambda: first_payout + 30)):
    update(pay_role, stipend_cents=27275)
with closing(A.db()) as con, con:
    payroll.migrate(con)
    payroll._pay_role_stipends(con, va.add_tx, lambda *_: "Cadet", first_payout + 14 * 86400)
    paid = [tuple(r) for r in con.execute("SELECT period,amount FROM role_pay_runs WHERE role=? ORDER BY period", (pay_role,))]
    assert paid[:1] == old and paid[-1][1] == 272.75, paid
    assert con.execute("SELECT COUNT(*) FROM wallet WHERE kind='role_stipend' AND amount=123.45").fetchone()[0] == 1

# Capture persisted records, including the paid stipend and wallet entry above.
def assignment_state():
    tables = ("roles", "staff_role_definitions", "staff_role_permissions", "staff_role_rates", "staff_role_audit",
              "role_pay_runs", "payroll_runs", "wallet")
    with closing(A.db()) as con:
        records = {table: [tuple(row) for row in con.execute(f"SELECT * FROM {table} ORDER BY rowid")] for table in tables}
        records["staff_flags"] = [tuple(row) for row in con.execute("SELECT id, staff FROM pilots ORDER BY id")]
        return records


assignment = {"pilot_id": "PAC0002", "role": "hub_mgr"}
revocation = {**assignment, "remove": True}

# Older authenticated cookies get their own CSRF scope on the Roles page.
older_session = client("PAC0001")
with older_session.session_transaction() as signed_in:
    signed_in.pop("hoppie_csrf_scope")
assert older_session.post(ROLE_URL, json=assignment).status_code == 403
older_token = older_session.get(ROLE_URL).json["csrf_token"]
with older_session.session_transaction() as signed_in:
    assert signed_in["hoppie_csrf_scope"]
assert older_token and older_token != catalogue()["csrf_token"]
http_headers = {"Origin": "http://localhost", "Sec-Fetch-Site": "same-origin", "X-Role-CSRF": older_token}
assert older_session.post(ROLE_URL, json=assignment, headers=http_headers).status_code == 200
assert older_session.post(ROLE_URL, json=revocation, headers=http_headers).status_code == 200

legacy_client, auth_headers = bearer_client("PAC0001")
assert legacy_client.post(ROLE_URL, json=assignment, headers=auth_headers).status_code == 200
assert legacy_client.post(ROLE_URL, json=revocation, headers=auth_headers).status_code == 200

# Caddy terminates HTTPS. Waitress sees the original Host over HTTP.
role_token = catalogue()["csrf_token"]
proxy_headers = {"Origin": "https://localhost", "Sec-Fetch-Site": "same-origin", "X-Role-CSRF": role_token}
assert owner.post(ROLE_URL, json=assignment, headers=proxy_headers).status_code == 403
with patch.dict(A.app.config, {"SESSION_COOKIE_SECURE": True}):
    assert owner.post(ROLE_URL, json=assignment, headers=proxy_headers).status_code == 200
    before = assignment_state()
    for missing_headers in ({}, {"Origin": "https://localhost", "Sec-Fetch-Site": "same-origin"}, auth_headers):
        # A bearer header cannot waive CSRF when the cookie authenticated the request.
        blocked = owner.post(ROLE_URL, json=revocation, headers=missing_headers)
        assert blocked.status_code == 403 and "Refresh Staff Roles" in blocked.json["error"]
    for overrides in (
        {"X-Role-CSRF": ""},
        {"X-Role-CSRF": "invalid"},
        {"X-Role-CSRF": older_token},
        {"Origin": "https://other.example.invalid"},
        {"Origin": "https://localhost:8443"},
        {"Origin": "null"},
        {"Sec-Fetch-Site": "same-site"},
        {"Sec-Fetch-Site": "cross-site"},
    ):
        assert owner.post(ROLE_URL, json=revocation, headers={**proxy_headers, **overrides}).status_code == 403
    # Keep the clock-advanced response's refreshed login cookie out of the owner client.
    expiry_client = A.app.test_client()
    signed_in = owner.get_cookie(A.app.config["SESSION_COOKIE_NAME"])
    assert signed_in
    expiry_client.set_cookie(signed_in.key, signed_in.value, domain=signed_in.domain, secure=True)
    with patch.object(TimestampSigner, "get_timestamp", return_value=int(time.time()) + 3601):
        expired = expiry_client.post(ROLE_URL, json=revocation, headers=proxy_headers)
        assert expired.status_code == 403 and "Refresh Staff Roles" in expired.json["error"]

    # Exercise the production middleware even if forwarded values reach Flask.
    with patch.object(A.app, "wsgi_app", ProxyFix(A.app.wsgi_app, x_for=1, x_proto=1, x_host=1)):
        foreign = {**proxy_headers, "Origin": "https://other.example.invalid",
                   "X-Forwarded-Host": "other.example.invalid", "X-Forwarded-Proto": "https"}
        denied = owner.post(ROLE_URL, json=revocation, headers=foreign)
        assert denied.status_code == 403, (denied.status_code, denied.get_json())
        forged_scheme = {**auth_headers, "Origin": "https://localhost", "X-Forwarded-Proto": "https"}
        assert legacy_client.post(ROLE_URL, json=revocation, headers=forged_scheme).status_code == 403

    for unauthorised in (pilot, observer, ceo_only):
        denied = unauthorised.post(ROLE_URL, json=revocation, headers=proxy_headers)
        assert denied.status_code == 403 and denied.json["error"] == "That's for staff only."
    denied = full_api.post(ROLE_URL, json=revocation, headers=full_headers)
    assert denied.status_code == 403 and "CEO and Site Administrator" in denied.json["error"]
    assert A.app.test_client().post(ROLE_URL, json=revocation, headers=proxy_headers).status_code == 401
    assert owner.post(ROLE_URL, data="not JSON", headers=proxy_headers).status_code == 403

    assert owner.post(ROLE_URL, headers=proxy_headers, json={**assignment, "staff": True}).status_code == 400
    assert owner.post(ROLE_URL, headers=proxy_headers, json={**assignment, "role": "full_staff"}).status_code == 400
    change("delete", 400, role="ceo", revision=role("ceo")["revision"], confirmed=True)
    change("retire", 400, role="staff_observer", revision=role("staff_observer")["revision"], confirmed=True)
    change("create", 400, title="Protected delegation", grants=["roles"], stipend_cents=1)
    assert assignment_state() == before
    assert owner.post(ROLE_URL, json=revocation, headers=proxy_headers).status_code == 200

with closing(A.db()) as con:
    actions = [tuple(row) for row in con.execute("""SELECT action, actor_pilot_id
        FROM staff_role_audit WHERE role_id='hub_mgr' AND pilot_id='PAC0002' ORDER BY audit_id""")]
    assert actions == [(action, "PAC0001") for action in ("assign", "revoke") * 3]
print("  ok  session CSRF, HTTPS proxy and bearer compatibility, protected authority, and unchanged state after denials")

history = owner.get(ROLE_URL + "/audit").get_json()["entries"]
assert {"create", "duplicate", "assign", "revoke", "edit", "retire", "reactivate", "delete"} <= {e["action"] for e in history}
assert all(e["actor_pilot_id"] == "PAC0001" for e in history)
assert all("password_hash" not in json.dumps(e) for e in history)
assert any(e["pilot_id"] == "PAC0002" and e["action"] == "assign" and e["after_state"]["note"] for e in history)

backup = A.DATA / "staff-role-regression.zip"
A.full_backup_zip(backup)
with closing(A.db()) as con:
    A.prepare_database(con)
    assert staff_roles.can_administer(con, "PAC0001")
update(cargo, title="Temporary change before restore")
response = owner.post("/api/staff/backup/restore", data={"backup": (io.BytesIO(backup.read_bytes()), "backup.zip")})
assert response.status_code == 200, response.get_json()
assert role(cargo)["title"] == "Cargo Operations Manager"
assert access("PAC0003")["grants"] == {"cargo.relief.manage": [cargo]}
assert access("PAC0002")["pay_cents"] == 27275
assert len(owner.get(ROLE_URL + "/audit").get_json()["entries"]) == len(history)
with closing(A.db()) as con:
    assert con.execute("SELECT 1 FROM staff_role_tombstones WHERE role_id=?", (dup,)).fetchone()
print("  ok  audited atomic writes, prospective payroll, repeat startup and full backup/restore")
