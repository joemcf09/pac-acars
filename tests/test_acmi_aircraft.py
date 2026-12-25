"""Isolated ACMI commitment API, persistence and writer-order regression."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from threading import Event
import time
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
if len(sys.argv) == 1:
    with tempfile.TemporaryDirectory(prefix="pac-acmi-aircraft-") as data:
        shutil.copy2(ROOT / "data/runways.json", data)
        sys.exit(subprocess.run([sys.executable, __file__, "--isolated"], cwd=ROOT,
                                env=dict(os.environ, PAC_DATA_DIR=data)).returncode)
sys.path.insert(0, str(ROOT))

from test_acmi_admin import A, URL, csrf, expect, post, settings, staff_users, terms
from test_acmi_schema import draft as legacy_draft, rejected
import acmi_admin
import acmi_fleet as fleet
import company
import fleet_market
import shop
from staff_capabilities import ACMI_AIRCRAFT, ACMI_VIEW
import va

NOW = int(time.time())
FIELDS = ("airframes", "maint", "aog_cases", "bookings", "system_flights", "pireps", "cargo_shipments",
          "company_ledger", "wallet", "soc_sector")


def snapshot(con):
    return {t: list(map(tuple, con.execute(f"SELECT * FROM {t}"))) for t in FIELDS}


def migration():
    for fks in (0, 1):
        with closing(sqlite3.connect(":memory:")) as con:
            con.row_factory = sqlite3.Row
            con.execute(f"PRAGMA foreign_keys={fks}")
            with patch.object(fleet, "migrate"):
                A.prepare_database(con)
            con.execute("INSERT INTO acmi_customers(id,code,name) VALUES ('customer','UPGR','Upgrade fixture')")
            legacy_draft(con, "upgrade-established")
            con.execute("UPDATE acmi_contracts SET status='awarded' WHERE id='upgrade-established'")
            original_terms = list(map(tuple, con.execute("SELECT * FROM acmi_contract_terms")))
            con.commit()
            original_objects = dict(con.execute("SELECT name,sql FROM sqlite_master"))
            original_data = snapshot(con)
            with patch.object(A, "_hoppie_inbox_init", side_effect=RuntimeError("after migration")):
                with rejected(RuntimeError):
                    A.prepare_database(con)
            assert dict(con.execute("SELECT name,sql FROM sqlite_master")) == original_objects
            A.prepare_database(con)
            upgraded = dict(con.execute("SELECT name,sql FROM sqlite_master"))
            A.prepare_database(con)
            assert all(upgraded[name] == sql for name, sql in original_objects.items())
            assert dict(con.execute("SELECT name,sql FROM sqlite_master")) == upgraded
            assert snapshot(con) == original_data
            assert list(map(tuple, con.execute("SELECT * FROM acmi_contract_terms"))) == original_terms
            assert not list(con.execute("PRAGMA foreign_key_check"))


def frame(con, reg, *, aircraft="A306F", ownership="owned", location="EPWA", status="Available", expires=None):
    con.execute("""INSERT INTO airframes(reg,type,location,status,ownership,lease_until,hours_since_heavy)
                   VALUES (?,?,?,?,?,?,0)""", (reg, aircraft, location, status, ownership, expires))
    return con.execute("SELECT asset_id FROM airframes WHERE reg=?", (reg,)).fetchone()[0]


def award(owner, customer, title, **fields):
    proposal = dict(terms(customer), name=title, starts_at=NOW + 86400, ends_at=NOW + 86400 * 30,
                    **fields)
    if proposal.get("aircraft_commitment") == "shared_fleet":
        proposal.pop("approved_aircraft_count")
    entry = post(owner, "/drafts", dict(action="create", proposal=proposal))
    path = "/contracts/" + entry["id"]
    post(owner, path + "/award", dict(revision=entry["revision"], confirmed=True, reason="Synthetic commercial award."))
    return path


def current(client, path):
    return expect(client.get(URL + path))


def command(client, path, action, status=200, **fields):
    fields.setdefault("revision", current(client, path)["revision"])
    fields.setdefault("confirmed", True)
    fields.setdefault("reason", "Synthetic aircraft review.")
    return post(client, path + "/aircraft", dict(action=action, **fields), status)


def operation(aircraft="A306F", reg=None, asset=None):
    return dict(aircraft=aircraft, airframe=reg, asset_id=asset, requested_at=time.time(),
                flight_number="PR3TEST", mission=dict(id="PR3TEST"))


def lifecycle(owner, observer, scheduler, delegate, customer):
    path = award(owner, customer, "Dedicated linehaul")
    cross = award(owner, customer, "Other dedicated contract")
    shared = award(owner, customer, "Shared linehaul", aircraft_commitment="shared_fleet",
                   operating_divisions=["PAC Mainline"])
    token = csrf(owner)
    with closing(A.db()) as con, con:
        ids = {reg: frame(con, reg, **kwargs) for reg, kwargs in (
            ("PACACMI1", {}), ("PACACMI2", dict(ownership="leased")), ("PACACMI3", {}),
            ("PACACMI4", dict(ownership="wet_lease")), ("PACACMI5", dict(ownership="partner")),
            ("PACACMI6", dict(ownership="leased", expires=NOW + 120)),
            ("PACACMI7", dict(status="Retired")), ("PACACMI8", dict(aircraft="B738F")),
            ("PACACMI9", dict(status="Maintenance")),
        )}
        con.execute("UPDATE airframes SET fuel_onboard_lbs=1800 WHERE reg='PACACMI1'")
        con.execute("""INSERT INTO maint(reg,description,severity,time) VALUES ('PACACMI1','Check tone','deferred',?)""", (NOW,))
        base = snapshot(con)
    index = current(observer, path)["aircraft_commitments"]
    assert (index["assigned"], index["remaining"]) == (0, 2)
    shared_before = current(owner, shared)["aircraft_commitments"]["counts"]["A306F"]
    assert shared_before >= 4
    with closing(A.db()) as con:
        shared_contract = acmi_admin.contract_row(con, shared.split("/")[-1])
        moved = dict(A.schedule_fleet())
        moved["A306F"] = dict(moved["A306F"], division="PAC Feeder")
        assert all(not f["eligible"] for f in fleet.shared_eligibility(con, shared_contract, moved, NOW))
    post(owner, path + "/aircraft", dict(action="assign", confirmed=True, reason="Trial", revision=2,
                                        asset_id=ids["PACACMI1"]), 403, headers={})
    post(owner, path + "/aircraft", dict(action="assign", confirmed=True, reason="Trial", revision=2,
                                        asset_id=ids["PACACMI1"]), 403,
         headers={**token, "Origin": "https://foreign.example"})
    expect(observer.post(URL + path + "/aircraft", json={}), 403)
    expect(scheduler.post(URL + path + "/aircraft", json={}, headers=csrf(scheduler)), 403)
    expect(delegate.post(URL + path + "/aircraft", json={}), 403)
    command(owner, path, "assign", 400, asset_id=ids["PACACMI1"], confirmed=False)
    command(owner, path, "assign", 409, asset_id="forged")
    expect(owner.get(URL + "/contracts/forged"), 404)
    command(owner, shared, "assign", 409, asset_id=ids["PACACMI1"])
    for reg in ("PACACMI4", "PACACMI5", "PACACMI6", "PACACMI7", "PACACMI8", "PACACMI9"):
        command(owner, path, "assign", 409, asset_id=ids[reg])
    with closing(A.db()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        A.persist_booking(con, operation(), "PAC0005", new=True)
    assert "type-only" in command(owner, path, "assign", 409, asset_id=ids["PACACMI1"])["error"]
    assert A.clear_booking("PAC0005")
    with closing(A.db()) as con, con:
        con.execute("INSERT INTO jobs(id,kind,data,status) VALUES ('ACMI-FERRY','ferry',?,'open')",
                    (json.dumps(dict(fixed_airframe="PACACMI1", expires=NOW+3600)),))
    assert "offer" in command(owner, path, "assign", 409, asset_id=ids["PACACMI1"])["error"]
    with closing(A.db()) as con, con:
        con.execute("UPDATE jobs SET status='expired' WHERE id='ACMI-FERRY'")
        con.execute("INSERT INTO pireps(asset_id,registration,review_status,source) VALUES (?,?,'Pending','Manual')",
                    (ids["PACACMI1"], "PACACMI1"))
    assert "report" in command(owner, path, "assign", 409, asset_id=ids["PACACMI1"])["error"]
    with closing(A.db()) as con, con:
        con.execute("DELETE FROM pireps WHERE registration='PACACMI1'")
        # Booking setup can leave normal administrative bookkeeping. Capture
        # isolation immediately before successful commercial mutations.
        base = snapshot(con)

    r = command(owner, path, "assign", asset_id=ids["PACACMI1"])
    first = r["assignment_id"]
    inspection = current(observer, path)["aircraft_commitments"]
    assert inspection["current"][0]["aircraft"]["positioning"]
    assert inspection["current"][0]["aircraft"]["location"] == "EPWA"
    assert current(owner, shared)["aircraft_commitments"]["counts"]["A306F"] == shared_before - 1
    command(owner, path, "assign", 409, asset_id=ids["PACACMI2"], revision=r["revision"] - 1)
    command(owner, cross, "assign", 409, asset_id=ids["PACACMI1"])
    command(owner, cross, "substitute", 409, assignment_id=first, asset_id=ids["PACACMI2"])

    with closing(A.db()) as con, con:
        assert snapshot(con) == base
        con.execute("BEGIN IMMEDIATE")
        assert not va.claim_airframe(con, "PACACMI1", "A306F", "EPWA")
        with rejected(ValueError):
            A.persist_booking(con, operation(), "PAC0005", new=True)
        with rejected(ValueError):
            fleet_market.give_back(con, "PACACMI1", "PAC0001")
        with rejected(ValueError):
            shop.reposition_terms(con, "PACACMI1", "PAC0001", NOW, "EDDP")
        for sql in ("DELETE FROM airframes WHERE reg='PACACMI1'", "UPDATE airframes SET type='B738F' WHERE reg='PACACMI1'",
                    "UPDATE airframes SET asset_id='forged' WHERE reg='PACACMI1'"):
            with rejected(sqlite3.IntegrityError):
                con.execute(sql)
        con.execute("""CREATE TRIGGER inject_commitment_failure BEFORE INSERT ON acmi_aircraft_commitments
                       BEGIN SELECT RAISE(ABORT,'injected'); END""")
    with patch.object(A.app.logger, "error"):
        command(owner, path, "substitute", 500, assignment_id=first, asset_id=ids["PACACMI2"])
    assert current(owner, path)["aircraft_commitments"]["current"][0]["id"] == first
    with closing(A.db()) as con, con:
        con.execute("DROP TRIGGER inject_commitment_failure")
    expect(owner.post("/api/staff/fleet-types/A306F/retire", json={"retired": True}), 409)
    expect(owner.delete("/api/staff/airframes/PACACMI1"), 409)
    expect(owner.post("/api/staff/airframes", json=dict(reg="PACACMI1", type="A306F", location="EDDP")), 409)
    staff_aircraft = next(r for r in expect(owner.get("/api/staff/airframes"))["airframes"] if r["reg"] == "PACACMI1")
    assert staff_aircraft["commercial_assignment"]["name"] == "Dedicated linehaul" and staff_aircraft["status"] == "Available"
    public = next(r for r in expect(delegate.get("/api/airframes")) if r["reg"] == "PACACMI1")
    assert public["commercially_committed"] and "commercial_assignment" not in public

    settings(acmi_enabled=False, enforce_airframes=False)
    expect(owner.get(URL + path), 404)
    post(owner, path + "/aircraft", dict(action="release", assignment_id=first), 404, headers=token)
    with closing(A.db()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        assert not va.claim_airframe(con, "PACACMI1", "A306F", "EPWA")
        with rejected(ValueError):
            fleet.require_ordinary_booking(con, operation())
        fleet.require_ordinary_booking(con, operation("B738F"))
    settings(acmi_enabled=True)
    # An open recovery or booked tail still blocks release/substitution, even
    # if the tail was already committed when an older process recorded it.
    with closing(A.db()) as con, con:
        booked = operation(reg="PACACMI1", asset=ids["PACACMI1"])
        con.execute("INSERT INTO bookings VALUES (?,?,?)", ("PAC0005", json.dumps(booked), booked["requested_at"]))
        con.execute("INSERT INTO acars_checkpoints VALUES (?,?,?)", ("PAC0005", booked["requested_at"], "{}"))
    command(owner, path, "substitute", 409, assignment_id=first, asset_id=ids["PACACMI2"])
    command(owner, path, "release", 409, assignment_id=first)
    assert A.clear_booking("PAC0005")
    with closing(A.db()) as con:
        before_substitution = snapshot(con)
    replacement = command(owner, path, "substitute", assignment_id=first, asset_id=ids["PACACMI2"])["assignment_id"]
    with closing(A.db()) as con:
        assert snapshot(con) == before_substitution
    assert replacement != first
    spare = command(owner, path, "assign", asset_id=ids["PACACMI3"])["assignment_id"]
    command(owner, path, "assign", 409, asset_id=ids["PACACMI1"])
    with closing(A.db()) as con, con:
        con.execute("UPDATE airframes SET status='Maintenance' WHERE reg='PACACMI2'")
        con.execute("UPDATE acmi_contracts SET status='suspended' WHERE id=?", (path.split("/")[-1],))
    command(owner, path, "assign", 409, asset_id=ids["PACACMI1"])
    assert current(owner, path)["aircraft_commitments"]["assigned"] == 2
    va.rename_airframe("PACACMI2", "PACACMIR")
    command(owner, path, "release", assignment_id=replacement)
    command(owner, path, "release", assignment_id=spare)
    history = current(owner, path)["aircraft_commitments"]["history"]
    assert any(a["id"] == replacement and a["replaces_id"] == first and a["registration"] == "PACACMI2" for a in history)
    assert len(history) == 3 and all(a["released_at"] for a in history)

    with closing(A.db()) as con, con:
        assert con.execute("SELECT status FROM airframes WHERE reg='PACACMIR'").fetchone()[0] == "Maintenance"
        con.execute("DELETE FROM airframes WHERE reg='PACACMIR'")
        assert frame(con, "PACACMIR") != ids["PACACMI2"]
        with rejected(sqlite3.IntegrityError):
            con.execute("UPDATE airframes SET asset_id=? WHERE reg='PACACMIR'", (ids["PACACMI2"],))
        assert not list(con.execute("PRAGMA foreign_key_check"))
    with closing(A.db()) as con, closing(sqlite3.connect(":memory:")) as clone:
        con.backup(clone)
        clone.execute("PRAGMA foreign_keys=ON")
        clone.row_factory = sqlite3.Row
        A.prepare_database(clone)
        assert clone.execute("SELECT COUNT(*) FROM acmi_aircraft_commitments").fetchone()[0] == 3
        assert not list(clone.execute("PRAGMA foreign_key_check"))

    role_headers = {"X-Role-CSRF": expect(owner.get("/api/staff/roles"))["csrf_token"]}
    role = expect(owner.post("/api/staff/roles/catalogue", headers=role_headers,
                             json=dict(operation="create", title="Commitments", grants=[ACMI_VIEW, ACMI_AIRCRAFT],
                                       stipend_cents=0)))["role_id"]
    with closing(A.db()) as con, con:
        company.assign(con, "PAC0005", role)
    delegate_token = csrf(delegate)
    held = command(delegate, cross, "assign", asset_id=ids["PACACMI1"])["assignment_id"]
    expect(delegate.get("/api/staff/backups"), 403)
    with closing(A.db()) as con, con:
        company.unassign(con, "PAC0005", role)
    post(delegate, cross + "/aircraft", dict(action="release", assignment_id=held), 403, headers=delegate_token)
    command(owner, cross, "release", assignment_id=held)
    access = expect(owner.get("/api/staff/roles/access/PAC0005"))
    expect(owner.post("/api/staff/roles/authority", headers=role_headers,
                      json=dict(pilot_id="PAC0005", staff=True, revision=access["authority_revision"],
                                reason="Synthetic Site Administrator verification.", confirmed=True)))
    elevated = expect(delegate.get("/api/auth/me"))["pilot"]
    assert elevated["staff"] and not elevated["staff_ceo"]
    held = command(delegate, cross, "assign", asset_id=ids["PACACMI1"])["assignment_id"]
    command(delegate, cross, "release", assignment_id=held)
    expect(delegate.get("/api/staff/roles/authority"), 403)
    print("ok  eligibility, authority, revision, recovery, substitution, history, replay and operational isolation")


def race(first, second):
    first_locked, second_attempted = Event(), Event()

    def transaction(is_first, work):
        with closing(A.db()) as con:
            try:
                with con:
                    if not is_first:
                        assert first_locked.wait(10)
                        second_attempted.set()
                    con.execute("BEGIN IMMEDIATE")
                    if is_first:
                        first_locked.set()
                        assert second_attempted.wait(10)
                    work(con)
                return True
            except (ValueError, sqlite3.IntegrityError):
                return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = (pool.submit(transaction, True, first), pool.submit(transaction, False, second))
        return [f.result() for f in futures]


def writer_order(owner, customer):
    p1 = award(owner, customer, "Race one").split("/")[-1]
    p2 = award(owner, customer, "Race two").split("/")[-1]

    def assign(con, key, asset):
        row = acmi_admin.contract_row(con, key)
        fleet.change(con, row, "assign", asset, None, "Race", "PAC0001", NOW, A.schedule_fleet())

    def booking(con, reg, asset):
        if not va.claim_airframe(con, reg, "A306F", "EPWA"):
            raise ValueError("No ordinary tail")
        A.persist_booking(con, operation(reg=reg, asset=asset), "PAC0005", new=True)

    for i, other in enumerate(("booking", "assign", "sale", "return", "retirement")):
        for reverse in (False, True):
            reg = f"PACRACE{i}{int(reverse)}"
            with closing(A.db()) as con, con:
                asset = frame(con, reg, ownership="leased" if other == "return" else "owned")

            def competing(con):
                if other == "booking":
                    booking(con, reg, asset)
                elif other == "assign":
                    assign(con, p2, asset)
                elif other in ("sale", "return"):
                    fleet_market.give_back(con, reg, "PAC0001", NOW)
                else:
                    con.execute("UPDATE airframes SET status='Retired' WHERE asset_id=?", (asset,))

            work = (lambda con: assign(con, p1, asset), competing)
            assert race(*(work[::-1] if reverse else work)) == [True, False], (other, reverse)
            if reverse and other == "booking":
                assert A.clear_booking("PAC0005")
            with closing(A.db()) as con, con:
                con.execute("BEGIN IMMEDIATE")
                active = con.execute("SELECT id,contract_id FROM acmi_aircraft_commitments WHERE asset_id=? AND released_at IS NULL",
                                     (asset,)).fetchone()
                if active:
                    row = acmi_admin.contract_row(con, active["contract_id"])
                    fleet.change(con, row, "release", None, active["id"], "Race cleanup", "PAC0001", NOW, A.schedule_fleet())
    print("ok  both writer orderings for booking, exclusive dedication, sale, lease return and retirement")


def release_and_substitute_races(owner, customer):
    path = award(owner, customer, "Substitute race")
    key = path.split("/")[-1]
    for suffix, reverse in enumerate((False, True)):
        old_reg, new_reg = f"PR3OLD{suffix}", f"PR3NEW{suffix}"
        with closing(A.db()) as con, con:
            old_asset, new_asset = frame(con, old_reg), frame(con, new_reg)
        old = command(owner, path, "assign", asset_id=old_asset)["assignment_id"]

        def substitute(con):
            fleet.change(con, acmi_admin.contract_row(con, key), "substitute", new_asset, old,
                         "Replacement race", "PAC0001", int(time.time()), A.schedule_fleet())

        def reserve(con):
            if not va.claim_airframe(con, new_reg, "A306F", "EPWA"):
                raise ValueError("No ordinary tail.")

        work = (substitute, reserve)
        assert race(*(work[::-1] if reverse else work)) == [True, False]
        active = current(owner, path)["aircraft_commitments"]["current"][0]
        assert (active["id"] == old) == reverse

        def give_back(con):
            fleet_market.give_back(con, active["aircraft"]["reg"], "PAC0001", NOW)

        def release(con):
            fleet.change(con, acmi_admin.contract_row(con, key), "release", None, active["id"],
                         "Release race", "PAC0001", int(time.time()), A.schedule_fleet())

        work = (release, give_back)
        assert race(*(work[::-1] if reverse else work)) == [not reverse, True]
        assert current(owner, path)["aircraft_commitments"]["assigned"] == 0
    print("ok  both writer orderings for substitution/reservation and release/disposal")


def direct_booking(owner, customer):
    from datetime import datetime, timedelta, timezone
    from test_soc_operations import publish, switch

    settings(enforce_airframes=False, enforce_pilot_location=False, enforce_ranks=False)
    path = award(owner, customer, "Scheduled protection", eligible_types=["B733F"])
    legacy = dict(mission_id="PAC1022", aircraft="B733F")
    with closing(A.db()) as con, con:
        held = frame(con, "PR3SOC1", aircraft="B733F", location="KCVG")
        frame(con, "PR3SOC2", aircraft="B733F", location="KCVG")
    ref = command(owner, path, "assign", asset_id=held)["assignment_id"]
    expect(owner.post("/api/booking", json=dict(legacy, airframe="PR3SOC1")), 400)
    expect(owner.post("/api/booking", json=legacy), 400)
    active = expect(owner.post("/api/booking", json=dict(legacy, airframe="PR3SOC2")))
    expect(owner.delete("/api/booking", json={"requested_at": active["requested_at"]}))
    tomorrow = datetime.fromtimestamp(NOW, timezone.utc).date() + timedelta(days=1)
    publish(owner, tomorrow)
    flight_time = datetime.combine(tomorrow, datetime.min.time(), timezone.utc).timestamp() - 8 * 3600
    clock = Mock(wraps=time)
    clock.time.return_value = flight_time
    with patch.object(A, "time", clock):
        switch(owner, "soc", source=("PAC1022",))
        flights = expect(owner.get(f"/api/scheduled-network?date={tomorrow.isoformat()}&origin=KCVG"))["flights"]
        offer = flights[0]
        dated = dict(mission_id=offer["id"], aircraft="B733F", soc_revision=offer["soc"]["rev"])
        expect(owner.post("/api/booking", json=dict(dated, airframe="PR3SOC1")), 400)
        active = expect(owner.post("/api/booking", json=dict(dated, airframe="PR3SOC2")))
    assert A.clear_booking("PAC0001", expected=active["requested_at"])
    command(owner, path, "release", assignment_id=ref)
    print("ok  direct legacy and SOC pilot booking guards and ordinary booking completion")


migration()
settings(acmi_enabled=True, enforce_airframes=False)
owner, observer, _, scheduler, delegate, _ = staff_users()
with closing(A.db()) as con, con:
    company.assign(con, "PAC0004", "scheduler")
customer = post(owner, "/customers", dict(code="PR3", name="Aircraft test company", active=True))["id"]
lifecycle(owner, observer, scheduler, delegate, customer)
writer_order(owner, customer)
release_and_substitute_races(owner, customer)
direct_booking(owner, customer)
