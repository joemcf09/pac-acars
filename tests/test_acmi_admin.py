"""Synthetic end-to-end commercial administration, migration and SOC boundary."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import csv
from copy import deepcopy
import io
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from threading import Barrier
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__" and len(sys.argv) == 1:
    with tempfile.TemporaryDirectory(prefix="pac-acmi-admin-") as path:
        shutil.copy2(ROOT / "data/runways.json", path)
        sys.exit(subprocess.run([sys.executable, __file__, "--isolated"], cwd=ROOT,
                                env=dict(os.environ, PAC_DATA_DIR=path)).returncode)
sys.path.insert(0, str(ROOT))

import acmi
import app as A
import auth
import company
import schedule_admin
import schedule_csv
from staff_capabilities import ACMI_AWARD, ACMI_CUSTOMERS, ACMI_DISCARD, ACMI_DRAFT, ACMI_TIERS, ACMI_VIEW
from test_acmi_schema import draft as legacy_draft, rejected
from test_staff_schedules import example, SIM_TIME

URL = "/api/staff/acmi"
SOC = "/api/staff/schedules"
PASSWORD = "Synthetic-ACMI-2027"


def expect(response, status=200):
    assert response.status_code == status, (response.status_code, response.get_data(as_text=True)[:1000])
    return response.json


def settings(**overrides):
    A.save_json(A.SETTINGS_PATH, {**A.settings(), **overrides})


def connect(pid):
    client = A.app.test_client()
    expect(client.post("/api/auth/login", json=dict(pilot_id=pid, password=PASSWORD)))
    return client


def terms(customer):
    def link(key, frequency, days):
        return dict(route_id=key, frequency=frequency, operating_days=days, start_minute=80, end_minute=540)
    return dict(customer_id=customer, name="Synthetic linehaul", base="EDDP", starts_at=1800000000,
                ends_at=1830000000, eligible_types=["A306F"], approved_aircraft_count=2, current_tier=1,
                livery=None, cost_policy=dict(fuel="customer", landing_fees="pac", handling="customer", navigation="pac"),
                routes=[dict(route_id="east", origin="EDDP", destination="EPWA", planned_minutes=90),
                        dict(route_id="west", origin="EPWA", destination="EDDP", planned_minutes=96)],
                tiers=[dict(ordinal=1, name="Core", rate_cents=900000, target_minutes=600, routes=[link("east", 2, 31)]),
                       dict(ordinal=2, name="Peak", rate_cents=1050000, target_minutes=1200, routes=[link("west", 1, 96)])])


def migration():
    # Reproduce PR1's required route fields against an established contract and
    # a draft. Keep byte-equivalent original relationships in both FK modes.
    for foreign_keys in (0, 1):
        with closing(sqlite3.connect(":memory:")) as con:
            con.execute(f"PRAGMA foreign_keys={foreign_keys}")
            con.execute("BEGIN IMMEDIATE")
            acmi.migrate(con)
            definition = con.execute("SELECT sql FROM sqlite_master WHERE name='acmi_routes'").fetchone()[0]
            con.execute("DROP TABLE acmi_routes")
            con.execute(definition.replace("flight_number TEXT CHECK", "flight_number TEXT NOT NULL CHECK")
                        .replace("planned_minutes INTEGER CHECK", "planned_minutes INTEGER NOT NULL CHECK"))
            # Capture historical routes as they were stored by PR1.
            con.execute("INSERT INTO acmi_customers(id,code,name) VALUES ('customer','EX','Example Express')")
            legacy_draft(con, "legacy-established")
            legacy_draft(con, "legacy-draft")
            con.execute("UPDATE acmi_contracts SET status='awarded' WHERE id='legacy-established'")
            history = list(con.execute("SELECT * FROM acmi_history"))
            routes = list(con.execute("SELECT * FROM acmi_routes"))
            entitlements = list(con.execute("SELECT * FROM acmi_tier_routes"))
            con.commit()
            with con:
                con.execute("BEGIN IMMEDIATE")
                acmi.migrate(con)
                acmi.migrate(con)
                assert list(con.execute("SELECT * FROM acmi_routes")) == routes
                assert list(con.execute("SELECT * FROM acmi_history")) == history
                assert list(con.execute("SELECT * FROM acmi_tier_routes")) == entitlements
                assert not list(con.execute("PRAGMA foreign_key_check"))
                with rejected(sqlite3.IntegrityError):
                    con.execute("UPDATE acmi_routes SET flight_number='CHANGED'")
                with rejected(sqlite3.IntegrityError):
                    con.execute("DELETE FROM acmi_routes")
                with rejected(sqlite3.IntegrityError):
                    con.execute("UPDATE acmi_contracts SET name='CHANGED' WHERE status='awarded'")
                con.execute("INSERT INTO acmi_routes VALUES ('legacy-draft','north','EDDP','EPWA',NULL,90,NULL)")
                acmi.delete_draft(con, "legacy-draft")
                assert con.execute("SELECT flight_number FROM acmi_routes").fetchone()[0] == "EX1"
                assert not list(con.execute("PRAGMA foreign_key_check"))


def staff_users():
    owner = A.app.test_client()
    expect(owner.post("/api/auth/setup", json={"password": PASSWORD}))
    with closing(A.db()) as con, con:
        for pid in ("PAC0002", "PAC0003", "PAC0004", "PAC0005"):
            con.execute("INSERT INTO pilots(id,name,status) VALUES (?,?,'Active')", (pid, pid))
        company.assign(con, "PAC0002", "staff_observer")
    for pid in ("PAC0002", "PAC0003", "PAC0004", "PAC0005"):
        auth._set_password(pid, PASSWORD)
    role_headers = {"X-Role-CSRF": expect(owner.get("/api/staff/roles"))["csrf_token"]}

    def create(title, grants, status):
        return expect(owner.post("/api/staff/roles/catalogue", headers=role_headers,
                                 json=dict(operation="create", title=title, grants=grants, stipend_cents=0)), status)

    create("Missing prerequisite", [ACMI_DRAFT], 400)
    view = create("ACMI reader", [ACMI_VIEW], 200)["role_id"]
    editor = create("ACMI proposal preparer", [ACMI_VIEW, ACMI_DRAFT], 200)["role_id"]
    for pid, role in (("PAC0003", view), ("PAC0004", editor)):
        expect(owner.post("/api/staff/roles", headers=role_headers, json=dict(pilot_id=pid, role=role)))
    return owner, connect("PAC0002"), connect("PAC0003"), connect("PAC0004"), connect("PAC0005"), editor


def csrf(client):
    return {"X-ACMI-CSRF": expect(client.get(URL))["csrf"]}


def post(client, path, data, status=200, headers=None):
    return expect(client.post(URL + path, json=data, headers=csrf(client) if headers is None else headers), status)


def snapshot():
    tables = ("airframes", "bookings", "pireps", "company_ledger", "wallet", "system_flights",
              "cargo_shipments", "soc_revision", "soc_sector", "soc_number_block", "soc_operating_mode")
    with closing(A.db()) as con:
        return {name: list(map(tuple, con.execute(f"SELECT * FROM {name}"))) for name in tables}


def exercise():
    migration()
    owner, observer, viewer, editor, pilot, role = staff_users()
    assert expect(owner.get(URL), 404)
    assert expect(observer.get(URL), 404)
    assert expect(A.app.test_client().get(URL), 401)
    settings(acmi_enabled="true")
    expect(owner.get(URL), 404)
    settings(acmi_enabled=True)
    assert expect(owner.get(URL))["customers"] == []
    assert expect(owner.get(URL))["rate_limits"] == [900000, 1050000]
    expect(pilot.get(URL), 403)
    expect(viewer.get("/api/staff/overview"), 403)
    private = pilot.get("/api/bootstrap").get_data(as_text=True)
    assert "acmi_enabled" not in private and "acmi_min_rate_cents" not in private
    assert "csrf" not in expect(observer.get(URL)) and "csrf" not in expect(viewer.get(URL))
    assert expect(observer.get(URL + "?availability=1")) == {"available": True}
    native = A.app.test_client()
    native_token = expect(native.post("/api/auth/token", json=dict(pilot_id="PAC0001", password=PASSWORD)))["token"]
    expect(native.get(URL, headers={"Authorization": "Bearer " + native_token}), 403)
    owner_token = csrf(owner)
    edit_token = csrf(editor)
    template = dict(code="SYN", name="Synthetic Parcel", branding="Synthetic Air Freight", active=True)
    expect(owner.post(URL + "/customers", json=template), 403)
    expect(owner.post(URL + "/customers", json=template, headers={**owner_token, "Origin": "https://wrong.invalid"}), 403)
    expect(owner.post(URL + "/customers", json=template, headers={**owner_token, "Sec-Fetch-Site": "cross-site"}), 403)
    another_owner = connect("PAC0001")
    post(another_owner, "/customers", template, 403, headers=owner_token)
    post(editor, "/customers", template, 403, headers=edit_token)
    # Cookie is set for HTTPS while the proxied origin reaches WSGI over HTTP.
    with patch.dict(A.app.config, SESSION_COOKIE_SECURE=True):
        customer = post(owner, "/customers", template, headers={**owner_token, "Origin": "https://localhost"})["id"]
    post(owner, "/customers", template, 409)
    alternate = post(owner, "/customers", dict(template, code="ALTERNATE", name="Synthetic Express"))["id"]
    p = terms(customer)
    operational = snapshot()

    invalid = [dict(base="ZZZZ"), dict(eligible_types=["UNKNOWN"]), dict(ends_at=p["starts_at"]),
               dict(approved_aircraft_count=3), dict(livery="missing"), dict(cost_policy={}),
               dict(current_tier=3), dict(tiers=[dict(p["tiers"][0], rate_cents=900000.0)]),
               dict(tiers=[dict(p["tiers"][0], ordinal=2)]),
               dict(tiers=[dict(p["tiers"][0], routes=[dict(p["tiers"][0]["routes"][0], operating_days=0)])]),
               dict(tiers=[dict(p["tiers"][0], routes=[dict(p["tiers"][0]["routes"][0], route_id="missing")])])]
    for change in invalid:
        post(owner, "/drafts", dict(action="create", proposal=dict(p, **change)), 400)
    for reader in (observer, viewer):
        post(reader, "/drafts", dict(action="create", proposal=p), 403, headers=owner_token)
    assert post(editor, "/drafts", dict(action="validate", proposal=p)) == {"valid": True}
    saved = post(editor, "/drafts", dict(action="create", proposal=p))
    key, rev = saved["id"], saved["revision"]
    path = "/contracts/" + key
    first = expect(observer.get(URL + path))
    assert len(first["proposal"]["tiers"]) == 2 and first["proposal"]["routes"][0]["flight_number"] is None
    assert first["summaries"]["1"] == dict(weekly_departures=10, weekly_minutes=900)
    assert first["history"][0]["actor"] == "PAC0004"
    assert expect(viewer.get(URL + path)) == first
    assert expect(observer.get(URL + path + "?proposal_revision=1"))["proposal_revision"] == 1
    assert expect(observer.get(URL)).get("csrf") is None

    # Independent draft grant is additive to Observer and still needs its own token.
    with closing(A.db()) as con, con:
        company.assign(con, "PAC0002", role)
    combo_token = csrf(observer)
    second = post(observer, "/drafts", dict(action="edit", id=key, revision=rev,
                  proposal=dict(p, customer_id=alternate, name="Synthetic revised")), headers=combo_token)
    post(editor, "/drafts", dict(action="edit", id=key, revision=rev, proposal=p), 409)
    rev = second["revision"]
    assert expect(owner.get(URL))["contracts"][0]["customer_id"] == alternate
    duplicate = post(editor, "/drafts", dict(action="duplicate", id=key, revision=rev))["id"]
    assert duplicate != key and expect(owner.get(URL + "/contracts/" + duplicate))["proposal"]["customer_id"] == alternate
    post(editor, "/contracts/" + duplicate + "/discard", dict(revision=1, confirmed=True), 403)
    post(owner, "/contracts/" + duplicate + "/discard", dict(revision=1, confirmed=True))
    expect(owner.get(URL + "/contracts/" + duplicate), 404)
    with closing(A.db()) as con:
        for table in ("history", "draft_revisions", "contract_terms", "tier_routes", "tiers", "routes"):
            assert not con.execute(f"SELECT 1 FROM acmi_{table} WHERE contract_id=?", (duplicate,)).fetchone()
    with closing(A.db()) as con, con:
        company.unassign(con, "PAC0002", role)
    expect(observer.get(URL + path))
    assert "csrf" not in expect(observer.get(URL))
    post(observer, "/drafts", dict(action="validate", id=key, revision=rev), 403, headers=combo_token)

    award = dict(revision=rev, confirmed=True, reason="Agreed by commercial staff")
    post(editor, path + "/award", award, 403)
    post(owner, path + "/award", dict(award, revision=rev - 1), 409)
    post(owner, path + "/award", dict(award, confirmed=False), 400)
    settings(acmi_min_rate_cents=950000)
    post(owner, path + "/award", award, 400)
    expect(owner.get(URL + path))
    settings(acmi_min_rate_cents=900000)
    post(owner, "/customers", dict(template, id=alternate, revision=1, name="Synthetic Express", active=False))
    post(owner, path + "/award", award, 400)
    post(owner, "/customers", dict(template, id=alternate, revision=1), 409)
    post(owner, "/customers", dict(template, id=alternate, revision=2, name="Synthetic Express"))
    with closing(A.db()) as con, con:
        con.execute("""CREATE TRIGGER test_acmi_abort_award BEFORE INSERT ON acmi_history
                       WHEN NEW.action='award' BEGIN SELECT RAISE(ABORT,'test award rollback'); END""")
    post(owner, path + "/award", award, 500)
    assert expect(owner.get(URL + path))["status"] == "draft"
    with closing(A.db()) as con, con:
        con.execute("DROP TRIGGER test_acmi_abort_award")
        assert con.execute("SELECT count(*) FROM acmi_contract_terms").fetchone()[0] == 0
    result = post(owner, path + "/award", award)
    rev = result["revision"]
    established = expect(observer.get(URL + path))
    assert established["status"] == "awarded" and established["current_version"] == 1
    assert established["history"][0]["action"] == "award" and established["history"][0]["reason"] == award["reason"]
    assert [h["action"] for h in established["history"]] == ["award", "edit", "create"]
    assert expect(observer.get(URL + path + "?proposal_revision=1"))["proposal"]["name"] == "Synthetic linehaul"
    assert established["proposal"]["routes"][0]["flight_number"] is None
    with closing(A.db()) as con:
        assert not list(con.execute("PRAGMA foreign_key_check"))
        with rejected(sqlite3.IntegrityError):
            con.execute("UPDATE acmi_contract_terms SET eligible_types='[]' WHERE contract_id=?", (key,))
        with rejected(sqlite3.IntegrityError):
            con.execute("UPDATE acmi_contracts SET status='draft',current_version=NULL,current_tier=NULL WHERE id=?", (key,))
        with rejected(sqlite3.IntegrityError):
            con.execute("UPDATE acmi_contracts SET approved_aircraft_count=1 WHERE id=?", (key,))
    post(owner, path + "/discard", dict(revision=rev, confirmed=True), 409)
    post(owner, "/drafts", dict(action="edit", id=key, revision=rev, proposal=p), 409)

    settings(acmi_min_rate_cents=1100000, acmi_max_rate_cents=1250000)
    assert expect(owner.get(URL + path))["proposal"] == established["proposal"]
    post(owner, "/drafts", dict(action="create", proposal=p), 400)
    tier = dict(revision=rev, tier=2, confirmed=True, reason="Manual capacity increase")
    post(editor, path + "/tier", tier, 403)
    post(owner, path + "/tier", dict(tier, tier=1), 400)
    post(owner, path + "/tier", dict(tier, tier=5), 400)
    post(owner, path + "/tier", dict(tier, reason=""), 400)
    post(owner, path + "/tier", tier)
    post(owner, path + "/tier", dict(tier, tier=1), 409)
    post(owner, path + "/tier", dict(tier, revision=rev + 1, tier=1, reason="Manual reduction"))
    updated = expect(observer.get(URL + path))
    assert updated["proposal"] == established["proposal"]
    assert [(h["old_state"]["tier"], h["new_state"]["tier"]) for h in updated["history"]
            if h["action"] == "tier_change"] == [(2, 1), (1, 2)]
    assert snapshot() == operational
    settings(acmi_min_rate_cents=900000, acmi_max_rate_cents=1050000)
    with closing(A.db()) as con, con:
        con.execute("INSERT INTO acmi_customers(id,code,name) VALUES ('customer','LEG','Legacy fixture')")
        legacy_draft(con, "legacy-test")
    old = expect(owner.get(URL + "/contracts/legacy-test"))
    assert old["proposal"]["routes"][0]["flight_number"] == "EX1"
    proposal = dict(p, name="Updated PR1 draft")
    post(owner, "/drafts", dict(action="edit", id="legacy-test", revision=0, proposal=proposal))
    post(owner, "/contracts/legacy-test/award", dict(award, revision=1))
    legacy = expect(owner.get(URL + "/contracts/legacy-test"))
    assert legacy["proposal"]["routes"][0]["flight_number"] == "EX1"
    assert legacy["current_version"] == 1 and len(legacy["history"]) == 3
    with closing(A.db()) as con:
        state = json.loads(con.execute("SELECT old_state FROM acmi_history WHERE contract_id='legacy-test' AND action='award'").fetchone()[0])
        assert state["legacy_configuration"]["routes"][0]["flight_number"] == "EX1"

    barrier = Barrier(2)
    contenders = [owner, another_owner]
    tokens = [csrf(client) for client in contenders]
    race = post(owner, "/drafts", dict(action="create", proposal=p))["id"]
    def complete(i):
        barrier.wait(timeout=10)
        action = "award" if i == 0 else "discard"
        response = contenders[i].post(URL + f"/contracts/{race}/{action}", headers=tokens[i],
                                      json=dict(award, revision=1))
        return response.status_code
    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = sorted(pool.map(complete, range(2)))
    assert statuses in ([200, 404], [200, 409]), statuses
    with closing(A.db()) as con:
        assert not list(con.execute("PRAGMA foreign_key_check"))
    assert snapshot() == operational

    # Revocation and account suspension take effect against a previously issued token.
    with closing(A.db()) as con, con:
        company.unassign(con, "PAC0004", role)
    post(editor, "/drafts", dict(action="create", proposal=p), 403, headers=edit_token)
    expect(editor.get(URL), 403)
    with closing(A.db()) as con, con:
        con.execute("UPDATE pilots SET status='Suspended' WHERE id='PAC0003'")
    expect(viewer.get(URL), 401)
    exercise_delegation(owner, observer, editor, pilot, customer)
    exercise_models(owner, observer)
    soc_roundtrip(owner, observer, key, alternate)
    settings(acmi_enabled=False)
    expect(owner.get(URL), 404)
    post(owner, path + "/tier", tier, 404, headers=owner_token)
    settings(acmi_enabled=True)
    assert expect(owner.get(URL + path))["status"] == "awarded"


def exercise_delegation(owner, observer, scheduler, delegate, customer):
    before = snapshot()
    headers = {"X-Role-CSRF": expect(owner.get("/api/staff/roles"))["csrf_token"]}

    def role(client, pid, key, *, remove=False):
        expect(owner.post("/api/staff/roles", headers=headers, json=dict(pilot_id=pid, role=key, remove=remove)))
        pilot = expect(client.get("/api/auth/me"))["pilot"]
        assert pilot["staff"] is False and pilot["staff_ceo"] is False

    role(scheduler, "PAC0004", "scheduler")
    scheduler_index = expect(scheduler.get(URL))
    assert scheduler_index["permissions"] == [ACMI_DRAFT] and scheduler_index["can_edit"]
    assert customer in {c["id"] for c in scheduler_index["customers"]}
    proposal = terms(customer)
    created = post(scheduler, "/drafts", dict(action="create", proposal=proposal))
    draft = "/contracts/" + created["id"]
    expect(scheduler.get(URL + draft))
    post(scheduler, "/drafts", dict(action="edit", **created, proposal=dict(proposal, name="Scheduler proposal")))
    revision = dict(id=created["id"], revision=created["revision"] + 1)
    duplicate = post(scheduler, "/drafts", dict(action="duplicate", **revision))
    post(scheduler, "/drafts", dict(action="validate", **revision))
    assert expect(scheduler.get(SOC + "/workspace"))["csrf"]
    available = expect(scheduler.get(SOC + "/catalogue?kind=contracts&customer_ref=acmi:" + customer))
    assert created["id"] in {r["id"] for r in available["matches"]}
    assert scheduler.post(SOC + "/publish", json={}).status_code == 403

    authority = dict(revision=revision["revision"], confirmed=True, reason="Independent commercial grant")
    customer_body = dict(code="DELEGATE", name="Synthetic Delegated Customer", active=True)
    for path, body in (("/customers", customer_body), (draft + "/award", authority),
                       (draft + "/tier", dict(authority, tier=2)), (draft + "/discard", authority)):
        post(scheduler, path, body, 403)
    assert expect(scheduler.get(URL + draft))["status"] == "draft"

    # Verify the CEO can configure each sensitive operation without granting
    # any of the others or draft preparation. Exercise every action one by one.
    roles = {}
    keys = (ACMI_CUSTOMERS, ACMI_AWARD, ACMI_TIERS, ACMI_DISCARD)
    for capability in keys:
        fields = dict(operation="create", title=capability, stipend_cents=0)
        expect(owner.post("/api/staff/roles/catalogue", headers=headers, json=dict(fields, grants=[capability])), 400)
        definition = expect(owner.post("/api/staff/roles/catalogue", headers=headers,
                                       json=dict(fields, grants=[ACMI_VIEW, capability])))
        roles[capability] = definition["role_id"]
    permissions = expect(owner.get("/api/staff/roles"))["permissions"]
    matrix = {row["title"]: row["access"] for group in permissions["groups"] for row in group["rows"]}
    for title in ("Manage ACMI customers", "Delete ACMI drafts", "Award ACMI contracts", "Manage ACMI service tiers"):
        assert matrix[title]["scheduler"] == matrix[title]["staff_observer"] == "none"
    assert matrix["Inspect ACMI contracts"]["scheduler"] == "read"
    assert matrix["Prepare ACMI contract drafts"]["scheduler"] == "manage"

    for capability in keys:
        role(delegate, "PAC0005", roles[capability])
        data = expect(delegate.get(URL))
        assert data["permissions"] == [capability] and not data["can_edit"]
        access = expect(owner.get("/api/staff/roles/access/PAC0005", headers=headers))
        assert set(access["grants"]) == {ACMI_VIEW, capability}
        token = csrf(delegate)
        post(delegate, "/drafts", dict(action="create", proposal=proposal), 403, headers=token)
        if capability != ACMI_CUSTOMERS:
            post(delegate, "/customers", customer_body, 403, headers=token)
        if capability != ACMI_DISCARD:
            post(delegate, "/contracts/" + duplicate["id"] + "/discard", dict(revision=1, confirmed=True), 403,
                 headers=token)
        if capability == ACMI_CUSTOMERS:
            record = post(delegate, "/customers", customer_body)["customer"]
            post(delegate, "/customers", dict(record, name="Renamed delegated customer"))
            post(delegate, draft + "/award", authority, 403)
        elif capability == ACMI_AWARD:
            post(delegate, draft + "/award", authority)
            assert expect(delegate.get(URL + draft))["history"][0]["actor"] == "PAC0005"
            post(delegate, draft + "/tier", dict(authority, revision=3, tier=2), 403)
        elif capability == ACMI_TIERS:
            post(delegate, draft + "/tier", dict(authority, revision=3, tier=2))
            assert expect(delegate.get(URL + draft))["proposal"]["current_tier"] == 2
            post(delegate, "/contracts/" + duplicate["id"] + "/award", dict(authority, revision=1), 403)
        else:
            post(delegate, "/contracts/" + duplicate["id"] + "/discard", dict(revision=1, confirmed=True))
            expect(delegate.get(URL + "/contracts/" + duplicate["id"]), 404)
        role(delegate, "PAC0005", roles[capability], remove=True)
        expect(delegate.get(URL), 403)
        post(delegate, "/customers", customer_body, 403, headers=token)

    combined = expect(owner.post("/api/staff/roles/catalogue", headers=headers, json=dict(
        operation="create", title="Combined ACMI grants", grants=[ACMI_VIEW, ACMI_DRAFT, *keys], stipend_cents=0)))
    role(delegate, "PAC0005", combined["role_id"])
    delegated = expect(delegate.get(URL))
    assert set(delegated["permissions"]) == {ACMI_DRAFT, *keys}
    for method, path in (
        ("GET", "/api/staff/roles/authority"),
        ("POST", "/api/staff/roles/authority"),
        ("POST", "/api/staff/pilots/PAC0001/signin-link"),
        ("DELETE", "/api/staff/pilots/PAC0001"),
        ("GET", "/api/staff/backup/download"),
        ("POST", "/api/staff/backup/restore"),
        ("GET", "/api/staff/acars/build"),
        ("POST", "/api/staff/acars/build"),
        ("DELETE", "/api/staff/acars/build/PAC-ACARS-Setup-0.0.1.exe"),
    ):
        expect(delegate.open(path, method=method, headers={"X-ACMI-CSRF": delegated["csrf"]}), 403)
    role(delegate, "PAC0005", combined["role_id"], remove=True)

    role(observer, "PAC0002", roles[ACMI_CUSTOMERS])
    post(observer, "/customers", dict(code="OBS-MGMT", name="Independent observer grant", active=True))
    post(observer, draft + "/tier", dict(authority, revision=4, tier=1), 403)
    role(observer, "PAC0002", roles[ACMI_CUSTOMERS], remove=True)
    assert "csrf" not in expect(observer.get(URL))
    token = csrf(scheduler)
    settings(acmi_enabled=False)
    expect(scheduler.get(URL), 404)
    post(scheduler, "/drafts", dict(action="create", proposal=proposal), 404, headers=token)
    settings(acmi_enabled=True)
    role(scheduler, "PAC0004", "scheduler", remove=True)
    expect(scheduler.get(URL), 403)
    assert snapshot() == before


def exercise_models(owner, observer):
    operational = snapshot()
    identity = dict(code="SUS", name="Synthetic Sustainment", active=True)
    customer = post(owner, "/customers", identity)["id"]
    post(owner, "/customers", dict(identity, name="Another name"), 409)
    duplicate = dict(identity, code="DISTINCT", name="synthetic  SUSTAINMENT")
    assert post(owner, "/customers", duplicate, 409)["code"] == "duplicate_customer_name"
    distinct = post(owner, "/customers", dict(duplicate, confirm_duplicate_name=True))["id"]
    assert distinct != customer
    post(owner, "/customers", dict(identity, id=customer, revision=1, name="Synthetic Logistics"))
    choices = expect(observer.get(URL + "?customer_lookup=1&customer_q=SUS"))["customers"]
    assert {(r["id"], r["name"]) for r in choices} == {(customer, "Synthetic Logistics"),
                                                        (distinct, "synthetic  SUSTAINMENT")}

    keys = []
    titles = ["Express timetable", "Shared express", "Dedicated sustainment", "Greenland sustainment",
              "Exercise transport", "On-demand logistics"]
    for service in acmi.SERVICE_MODELS:
        for fleet in acmi.AIRCRAFT_COMMITMENTS:
            shared = fleet == "shared_fleet"
            proposal = terms(customer)
            proposal.update(service_model=service, aircraft_commitment=fleet, name=titles[len(keys)])
            if shared:
                proposal.pop("approved_aircraft_count")
                proposal.update(eligible_types=["B752F", "B763F"], operating_divisions=["PAC Mainline"])
            if service == "on_demand":
                for tier, route in zip(proposal["tiers"], proposal["routes"]):
                    tier["routes"] = [{"route_id": route["route_id"]}]
                for route in proposal["routes"]:
                    route.pop("planned_minutes")
            elif service == "flexible_frequency":
                proposal.update(base="KBWI", operating_restrictions="Staff review of dispatch readiness",
                    routes=[dict(route_id="north", origin="KBWI", destination="BGTL", planned_minutes=290),
                            dict(route_id="south", origin="BGTL", destination="KBWI", planned_minutes=300),
                            dict(route_id="east", origin="BGTL", destination="BIKF", planned_minutes=180)])
                for tier in proposal["tiers"]:
                    tier["routes"] = []
                    tier["commitments"] = [dict(commitment_id="sustainment", unit="round_trip", period="weekly",
                                                required_count=1, route_ids=["north", "south"])]
                proposal["tiers"][1]["commitments"] = [
                    dict(commitment_id="local", unit="sector", period="daily", required_count=2, route_ids=["north"]),
                    dict(commitment_id="chain", unit="sequence", period="monthly", required_count=1, route_ids=["north","east"])]
                if shared:
                    bad_cases = [dict(required_count=0), dict(required_count=True), dict(period="yearly"),
                                 dict(unit="round_trip", route_ids=["north","east"]),
                                 dict(unit="sector", route_ids=["north","south"]),
                                 dict(unit="sequence", route_ids=["east","north"]), dict(route_ids=["north","missing"])]
                    for change in bad_cases:
                        invalid = deepcopy(proposal)
                        invalid["tiers"][0]["commitments"][0].update(change)
                        post(owner, "/drafts", dict(action="validate", proposal=invalid), 400)
            if shared:
                post(owner, "/drafts", dict(action="validate", proposal=dict(proposal, approved_aircraft_count=1)), 400)
                post(owner, "/drafts", dict(action="validate", proposal=dict(proposal, operating_divisions=["PAC Heavy"])), 400)
            if service == "on_demand":
                invalid = deepcopy(proposal)
                invalid["tiers"][0]["routes"][0]["frequency"] = 1
                post(owner, "/drafts", dict(action="validate", proposal=invalid), 400)
            key = post(owner, "/drafts", dict(action="create", proposal=proposal))["id"]
            keys.append(key)
            path = "/contracts/" + key
            revived = expect(observer.get(URL + path))
            assert revived["proposal"]["service_model"] == service
            assert revived["proposal"]["aircraft_commitment"] == fleet
            assert revived["proposal"]["approved_aircraft_count"] == (None if shared else 2)
            assert revived["customer"]["id"] == customer
            if shared and service == "flexible_frequency":
                copy = post(owner, "/drafts", dict(action="duplicate", id=key, revision=1))["id"]
                assert expect(observer.get(URL + "/contracts/" + copy))["proposal"] == revived["proposal"]
                post(owner, "/contracts/" + copy + "/discard", dict(revision=1, confirmed=True))
                post(owner, "/drafts", dict(action="edit", id=key, revision=1,
                     proposal=dict(proposal, operating_restrictions="Revised restrictions")))
            rev = expect(owner.get(URL + path))["revision"]
            post(owner, path + "/award", dict(revision=rev, confirmed=True, reason="Model acceptance"))
            awarded = expect(observer.get(URL + path))
            assert awarded["proposal"]["service_model"] == service and awarded["status"] == "awarded"
            assert awarded["proposal"]["aircraft_commitment"] == fleet and awarded["customer"]["id"] == customer
            assert awarded["proposal"]["tiers"] == revived["proposal"]["tiers"]
            capacity = awarded["aircraft_commitments"]
            assert capacity["model"] == fleet
            if shared:
                assert set(capacity["counts"]) == set(proposal["eligible_types"])
                assert "current" not in capacity
            else:
                assert (capacity["approved"], capacity["assigned"], capacity["remaining"]) == (2, 0, 2)
            if service != "fixed_timetable":
                with closing(A.db()) as con:
                    assert not con.execute("SELECT 1 FROM acmi_tier_routes WHERE contract_id=?", (key,)).fetchone()
            post(owner, path + "/tier", dict(revision=rev+1, tier=2, confirmed=True, reason="Alternate tier"))
            assert expect(owner.get(URL + path))["proposal"]["current_tier"] == 2
            with closing(A.db()) as con:
                with rejected(sqlite3.IntegrityError):
                    con.execute("UPDATE acmi_terms_models SET service_model='on_demand' WHERE contract_id=?", (key,))
                with rejected(sqlite3.IntegrityError):
                    con.execute("DELETE FROM acmi_terms_models WHERE contract_id=?", (key,))
                with rejected(sqlite3.IntegrityError):
                    con.execute("INSERT OR REPLACE INTO acmi_terms_models SELECT * FROM acmi_terms_models WHERE contract_id=?",
                                (key,))
    catalogue = expect(observer.get(URL + "?customer=" + customer))
    assert {r["id"] for r in catalogue["contracts"]} == set(keys)
    assert {r["name"] for r in catalogue["contracts"]} == set(titles)
    current = next(c for c in catalogue["customers"] if c["id"] == customer)
    assert current["contract_count"] == 6
    post(owner, "/customers", dict(current, active=False))
    assert customer not in {r["id"] for r in expect(observer.get(URL + "?customer_lookup=1&customer_q=SUS"))["customers"]}
    assert all(expect(observer.get(URL + "/contracts/" + key))["customer"]["id"] == customer for key in keys)

    with closing(A.db()) as con, closing(sqlite3.connect(":memory:")) as backup:
        con.backup(backup)
        assert backup.execute("SELECT count(*) FROM acmi_terms_models WHERE aircraft_commitment='shared_fleet'").fetchone()[0] == 3
        with backup:
            backup.execute("BEGIN IMMEDIATE")
            acmi.migrate(backup)
            acmi.migrate(backup)
            assert not list(backup.execute("PRAGMA foreign_key_check"))
    assert snapshot() == operational
    assert operational["soc_operating_mode"][0][1] == "legacy"

def soc_roundtrip(owner, observer, contract, customer):
    token = expect(owner.get(SOC + "/workspace"))["csrf"]

    def call(path, data, status=200):
        return expect(owner.post(SOC + path, json=data, headers={"X-Schedule-CSRF": token}), status)
    ref = "acmi:" + customer
    matches = expect(owner.get(SOC + "/catalogue?kind=customers&q=Synthetic%20Express"))["matches"]
    assert ref in {item["ref"] for item in matches}
    with patch.object(schedule_admin, "time", SimpleNamespace(time=lambda: SIM_TIME)):
        terms = dict(example(namespace="SYN"), contract_id=contract, customer_ref=ref)
        assert "registered contract" in call("/drafts", dict(terms=dict(terms, customer_ref="charter:dhl")), 400)["error"]
        assert "registered contract" in call("/drafts", dict(terms=dict(terms, customer_ref="")), 400)["error"]
        other = next(c["id"] for c in expect(owner.get(URL))["customers"] if c["id"] != customer)
        assert "registered contract" in call(
            "/drafts", dict(terms=dict(terms, customer_ref="acmi:" + other)), 400)["error"]
        lookup = expect(owner.get(SOC + "/catalogue?kind=contracts&customer_ref=" + ref))
        assert contract in {row["id"] for row in lookup["matches"]}
        draft = call("/drafts", dict(terms=terms), 201)
        entry = next(row for row in expect(owner.get(URL))["customers"] if row["id"] == customer)
        post(owner, "/customers", dict(entry, active=False))
        assert ref not in {row["ref"] for row in expect(owner.get(SOC + "/catalogue?kind=customers"))["matches"]}
        old_award = expect(owner.get(URL + "/contracts/" + contract))
        assert old_award["proposal"]["customer_id"] == customer and old_award["status"] == "awarded"
        selection = [draft]
        copied = call("/copy", dict(mode="copy", selection=selection, name="Managed copy"), 201)
        copied_terms = expect(owner.get(SOC + "/service/" + copied["id"]))["draft"]
        assert copied_terms["contract_id"] == contract and copied_terms["customer_ref"] == ref
        call("/edits", dict(selection=selection, terms=dict(example(namespace="SYN"), name="Managed revised")))
        service = expect(owner.get(SOC + "/service/" + draft["id"]))
        assert service["draft"]["contract_id"] == contract and service["draft"]["customer_ref"] == ref
        preview = dict(selection=[dict(id=draft["id"], version=service["version"])], effective="2027-01-04")
        assert "Managed ACMI" in call("/publication-preview", preview, 400)["error"]
        assert "Managed ACMI" in call("/validate", preview, 400)["error"]
        csv_data = schedule_csv.write([("acmi-staff-fixture", dict(service["draft"], namespace="SYNCSV"))])
        preview_csv = call("/import", dict(action="preview", csv=csv_data))
        imported = call("/import", dict(action="apply", csv=csv_data, token=preview_csv["token"]))["drafts"][0]
        exported = owner.get(SOC + "/export?scope=filtered")
        found = [r for r in csv.DictReader(io.StringIO(exported.get_data(as_text=True))) if r["service_key"] == imported["id"]]
        assert found and found[0]["customer_ref"] == ref and found[0]["contract_id"] == contract
        inconsistent = schedule_csv.write([("wrong", dict(service["draft"], customer_ref="charter:dhl"))])
        assert call("/import", dict(action="preview", csv=inconsistent))["token"] is None
        memo = call("/drafts", dict(terms=dict(terms, namespace="MEMPLAN", customer_ref="", customer="Synthetic Parcel",
                                              contract_id="memo")), 201)
        memo_terms = expect(owner.get(SOC + "/service/" + memo["id"]))["draft"]
        assert memo_terms["customer"] == "Synthetic Parcel" and "customer_ref" not in memo_terms
        # A typed customer reference and an unrelated planning label can still publish.
        ordinary = call("/drafts", dict(terms=dict(terms, namespace="SYNOPS", contract_id="ordinary planning memo")), 201)
        target = dict(selection=[ordinary], effective="2027-01-04")
        release = call("/publication-preview", target)
        assert release["token"], release
        call("/publish", dict(target, token=release["token"]))
        detail = expect(observer.get(SOC + "/service/" + ordinary["id"]))
        assert "ordinary planning memo" not in json.dumps(detail) and ref not in json.dumps(detail)
        assert expect(owner.get(SOC + "/service/" + ordinary["id"]))["revisions"][0]["terms"]["customer_ref"] == ref


if __name__ == "__main__":
    exercise()
    print("ok  ACMI schema compatibility, commercial lifecycle, permissions, concurrent award, SOC and operational isolation")
