"""Synthetic end-to-end commercial administration, migration and SOC boundary."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import csv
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
if len(sys.argv) == 1:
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
from staff_capabilities import ACMI_DRAFT, ACMI_VIEW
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
    # Reproduce just the old route schema against an established contract and
    # a draft. Keep byte-equivalent original relationships in both FK modes.
    for foreign_keys in (0, 1):
        with closing(sqlite3.connect(":memory:")) as con:
            con.execute(f"PRAGMA foreign_keys={foreign_keys}")
            con.execute("BEGIN IMMEDIATE")
            acmi.migrate(con)
            definition = con.execute("SELECT sql FROM sqlite_master WHERE name='acmi_routes'").fetchone()[0]
            con.execute("DROP TABLE acmi_routes")
            con.execute(definition.replace("flight_number TEXT CHECK", "flight_number TEXT NOT NULL CHECK"))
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
              "cargo_shipments", "soc_revision", "soc_sector", "soc_number_block")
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
    post(owner, "/customers", dict(template, id=alternate, revision=1, active=False))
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
    soc_roundtrip(owner, observer, key, alternate)
    settings(acmi_enabled=False)
    expect(owner.get(URL), 404)
    post(owner, path + "/tier", tier, 404, headers=owner_token)
    settings(acmi_enabled=True)
    assert expect(owner.get(URL + path))["status"] == "awarded"


def soc_roundtrip(owner, observer, contract, customer):
    token = expect(owner.get(SOC + "/workspace"))["csrf"]

    def call(path, data, status=200):
        return expect(owner.post(SOC + path, json=data, headers={"X-Schedule-CSRF": token}), status)
    ref = "acmi:" + customer
    matches = expect(owner.get(SOC + "/catalogue?kind=customers&q=Synthetic%20Express"))["matches"]
    assert ref in {item["ref"] for item in matches}
    with patch.object(schedule_admin, "time", SimpleNamespace(time=lambda: SIM_TIME)):
        terms = dict(example(namespace="SYN"), contract_id=contract, customer_ref=ref)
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
        # A typed customer reference and an unrelated planning label can still publish.
        ordinary = call("/drafts", dict(terms=dict(terms, namespace="SYNOPS", contract_id="ordinary planning memo")), 201)
        target = dict(selection=[ordinary], effective="2027-01-04")
        release = call("/publication-preview", target)
        assert release["token"], release
        call("/publish", dict(target, token=release["token"]))
        detail = expect(observer.get(SOC + "/service/" + ordinary["id"]))
        assert "ordinary planning memo" not in json.dumps(detail) and ref not in json.dumps(detail)
        assert expect(owner.get(SOC + "/service/" + ordinary["id"]))["revisions"][0]["terms"]["customer_ref"] == ref


exercise()
print("ok  ACMI schema compatibility, commercial lifecycle, permissions, concurrent award, SOC and operational isolation")
