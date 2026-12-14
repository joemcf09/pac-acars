"""Offline ACMI foundation checks. Run with python tests/test_acmi_schema.py."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Barrier
from unittest.mock import patch
import os
import shutil
import sqlite3
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import acmi
import company
import va

TABLES = {"acmi_customers", "acmi_contracts", "acmi_contract_terms", "acmi_tiers",
          "acmi_routes", "acmi_tier_routes", "acmi_history"}


def tables(con):
    return {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name GLOB 'acmi_*'")}


def empty(con):
    assert tables(con) == TABLES
    assert all(not con.execute(f"SELECT 1 FROM {t}").fetchone() for t in TABLES)


def fresh_start(app):
    # Use the production connection timeout. A full profile lookup while seeding
    # the first pilot used to open a second writer and exhaust this timeout.
    barrier = Barrier(4, timeout=10)

    def initialize(_):
        barrier.wait()
        with closing(app.db()) as con:
            empty(con)
            return [tuple(r) for r in con.execute("SELECT id,name FROM pilots")]

    profile = app.DATA / "fixture-profile.json"
    profile.write_text('{"name":"Example Founder"}', encoding="utf-8")
    with patch.object(app, "PROFILE_PATH", profile), patch.object(app, "DB_PATH", app.DATA / "fresh.db"):
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(initialize, range(4)))
    assert results == [[("PAC0001", "Example Founder")]] * 4
    print("ok  simultaneous first startup preserves the founder's configured name")


def snapshot(con):
    operational = ("airframes", "bookings", "pireps", "flight_operations", "system_flights", "company_ledger", "wallet")
    records = {t: sorted(tuple(r) for r in con.execute(f"SELECT * FROM {t}")) for t in operational}
    frame = dict(con.execute("SELECT * FROM airframes WHERE reg='TEST01'").fetchone())
    mission = {"origin": {"icao": "EDDP"}, "destination": {"icao": "EPWA"}}
    assert va.booking_airframe_problem(frame, mission, "A306F", "TEST01", {}) is None
    assert company.operating_profit(con) == 3500 and company.ledger_total(con) == -123.45
    return records


def migration(app, path):
    # Model PAC immediately before PR1 using every other real migration.
    with closing(sqlite3.connect(path)) as con:
        con.row_factory = sqlite3.Row
        with patch.object(acmi, "migrate"):
            app.prepare_database(con)
        assert not tables(con)
        con.execute("""INSERT INTO airframes(reg,type,location,status) VALUES
            ('TEST01','A306F','EDDP','Available'),('TEST02','A306F','EDDP','Booked')""")
        con.execute("""INSERT INTO bookings VALUES ('PAC0001','{"airframe":"TEST02"}',1700000000)""")
        con.execute("""INSERT INTO pireps(pilot_id,airframe,aircraft,flight_number,block_min,demo,review_status,
                    revenue,cost,profit,filed_at) VALUES
                    ('PAC0001','TEST01','A306F','PAC1234',90.25,0,'Accepted',8000,4500,3500,1699900000)""")
        company.post(con, "other", -123.45, "Fixture")
        con.execute("INSERT INTO wallet(pilot_id,amount) VALUES ('PAC0001',100)")
        con.commit()
        before = snapshot(con)
        # A failure later in preparation must also roll back ACMI DDL.
        with patch.object(app, "_hoppie_inbox_init", side_effect=RuntimeError("injected")):
            try:
                app.prepare_database(con)
            except RuntimeError as exc:
                assert str(exc) == "injected"
            else:
                raise AssertionError("Preparation failure was lost")
        assert not tables(con) and snapshot(con) == before

    barrier = Barrier(4, timeout=10)

    def initialize(_):
        with closing(sqlite3.connect(path, timeout=15)) as con:
            con.row_factory = sqlite3.Row
            barrier.wait()
            app.prepare_database(con)
            empty(con)
            assert snapshot(con) == before

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(initialize, range(4)))
    with closing(sqlite3.connect(path)) as con:
        con.row_factory = sqlite3.Row
        app.prepare_database(con)
        empty(con)
        assert snapshot(con) == before
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    print("ok  populated PAC migration, rollback, concurrent preparation, unchanged fleet, flights and finances")


def configuration(app, con):
    con.execute("INSERT INTO acmi_customers(id,code,name) VALUES ('customer','EX','Example Express')")
    route = dict(route_id="east", origin="EDDP", destination="EPWA", flight_number="EX1", planned_minutes=90)
    link = dict(route_id="east", frequency=1, operating_days=31)
    tier = dict(ordinal=1, name="Base", target_minutes=600, rate_cents=900000, routes=[link])
    higher = dict(tier, ordinal=2, name="Expanded", target_minutes=1200, rate_cents=1050000)
    terms = dict(customer_id="customer", name="Test", starts_at=1700000000, ends_at=1710000000, base="EDDP",
                 eligible_types=["A306F"], cost_policy={"fuel": "customer"}, routes=[route], current_tier=2,
                 tiers=[tier, higher])

    def validate(data):
        acmi.validate_contract(con, data, fleet=app.FLEET, airports=app.AIRPORTS)

    writes = con.total_changes
    validate(terms)
    validate(dict(terms, current_tier=1, approved_aircraft_count=2))
    validate(dict(terms, version=2, effective_at=terms["starts_at"] + 1))
    invalid = [dict(customer_id="missing"), dict(name=" "), dict(base="XXX"), dict(starts_at="yesterday"),
               dict(ends_at=terms["starts_at"]), dict(starts_at=terms["ends_at"]+1), dict(effective_at=terms["ends_at"]),
               dict(status="unknown"), dict(version=0), dict(version=2), dict(effective_at=terms["starts_at"] + 1),
               dict(version=2, effective_at=terms["ends_at"]), dict(livery=1),
               dict(eligible_types=["UNKNOWN"]), dict(cost_policy={"fuel": "unknown"}), dict(approved_aircraft_count=3),
               dict(routes=[route, route]), dict(routes=[dict(route, destination="EDDP")]), dict(routes=[]),
               dict(current_tier=0), dict(current_tier=True), dict(current_tier=3), dict(tiers=[]), dict(tiers=[tier, tier])]
    for change in (dict(ordinal=3), dict(rate_cents=899999), dict(rate_cents=1050001), dict(rate_cents=950000.5),
                   dict(target_minutes=-1), dict(target_minutes=0.5), dict(routes=[]), dict(routes=[link, link])):
        invalid.append(dict(tiers=[tier, dict(higher, **change)]))
    for change in (dict(frequency=0), dict(frequency=True), dict(operating_days=128), dict(route_id="missing"),
                   dict(start_minute=60, end_minute=60), dict(end_minute=1441)):
        invalid.append(dict(tiers=[tier, dict(higher, routes=[dict(link, **change)])]))
    for change in invalid:
        try:
            validate(dict(terms, **change))
        except ValueError:
            continue
        raise AssertionError(change)
    assert con.total_changes == writes
    print(f"ok  read-only validation, both rate endpoints and {len(invalid)} invalid configurations")


def constraints(con):
    def reject(sql, args=()):
        try:
            con.execute(sql, args)
        except sqlite3.IntegrityError:
            return
        raise AssertionError(sql)

    customer = "INSERT INTO acmi_customers(id,code,name) VALUES "
    reject(customer + "('customer','OTHER','Other')")
    reject(customer + "('other','EX','Other')")
    contract = "INSERT INTO acmi_contracts(id,customer_id,name,starts_at,ends_at,base) VALUES "
    reject(contract + "('c','missing','Test',100,200,'EDDP')")
    reject(contract + "('c','customer','Test',200,100,'EDDP')")
    con.execute(contract + "('c','customer','Test',100,200,'EDDP'),('other','customer','Test',100,200,'EDDP')")
    reject("UPDATE acmi_contracts SET status='unknown'")
    reject("UPDATE acmi_contracts SET status='active'")
    reject("DELETE FROM acmi_customers")
    reject("INSERT OR REPLACE INTO acmi_customers(id,code,name) VALUES ('new','EX','Other')")
    terms = """INSERT INTO acmi_contract_terms(contract_id,version,effective_at,eligible_types,cost_policy)
               VALUES ('c',?,?,'["A306F"]','{}')"""
    con.execute(terms, (1, 100))
    for version, at in [(1, 110), (2, 99), (2, 100), (2, 200), (3, 150)]:
        reject(terms, (version, at))
    con.execute(terms, (2, 150))
    reject("UPDATE acmi_contract_terms SET effective_at=101 WHERE version=1")
    reject("UPDATE acmi_contracts SET ends_at=110 WHERE id='c'")
    tier = "INSERT INTO acmi_tiers VALUES "
    for data in ("('c',3,1,'Base',600,900000)", "('other',1,1,'Base',600,900000)",
                 "('c',1,0,'Base',600,900000)", "('c',1,1,'Base',1.5,900000)",
                 "('c',1,1,'Base',600,900000.5)", "('c',1,1,'Base',600,899999)"):
        reject(tier + data)
    con.execute(tier + "('c',1,1,'Base',600,900000),('c',1,2,'Plus',800,950000),('c',2,1,'New',700,1050000)")
    reject(tier + "('c',1,1,'Duplicate',600,900000)")
    route = """INSERT INTO acmi_routes(contract_id,route_id,origin,destination,flight_number,planned_minutes)
               VALUES """
    con.execute(route + "('c','east','EDDP','EPWA','EX1',90),('other','west','EPWA','EDDP','EX2',90)")
    reject(route + "('c','east','EPWA','EDDP','EX2',90)")
    reject(route + "('c','west','EPWA','EPWA','EX2',90)")
    link = "INSERT INTO acmi_tier_routes VALUES "
    for data in ("('c',1,1,'west',1,31,0,1440)", "('c',1,3,'east',1,31,0,1440)",
                 "('c',1,1,'east',0,31,0,1440)", "('c',1,1,'east',1,128,0,1440)",
                 "('c',1,1,'east',1,31,100,90)"):
        reject(link + data)
    con.execute(link + "('c',1,1,'east',1,31,0,1440)")
    con.execute(link + "('c',1,2,'east',2,31,0,1440)")
    reject(link + "('c',1,1,'east',2,31,0,1440)")
    choose = "UPDATE acmi_contracts SET current_version=1,current_tier=1 WHERE id="
    reject(choose + "'other'")
    con.execute(choose + "'c'")
    con.execute("UPDATE acmi_contracts SET current_tier=2 WHERE id='c'")
    assert con.execute("SELECT current_tier FROM acmi_contracts WHERE id='c'").fetchone()[0] == 2
    reject("UPDATE acmi_contracts SET current_version=2 WHERE id='c'")
    reject(tier + "('c',1,3,'Late',600,900000)")
    con.execute(link + "('c',2,1,'east',2,31,0,1440)")
    con.execute("UPDATE acmi_contracts SET current_version=2,current_tier=1 WHERE id='c'")
    reject(choose + "'c'")
    reject("UPDATE acmi_tiers SET rate_cents=950000")
    reject("DELETE FROM acmi_tier_routes")
    history = """INSERT INTO acmi_history(id,contract_id,action,actor,reason)
                 VALUES ('evt','c','created','staff','fixture')"""
    con.execute(history)
    reject(history)
    reject(history.replace("INSERT", "INSERT OR REPLACE"))
    reject("UPDATE acmi_history SET reason='rewrite'")
    reject("DELETE FROM acmi_history")
    acmi.migrate(con)
    assert con.in_transaction and not con.execute("PRAGMA foreign_key_check").fetchall()
    rates = con.execute("SELECT rate_cents FROM acmi_tiers ORDER BY version,ordinal")
    assert [r[0] for r in rates] == [900000, 950000, 1050000]
    assert con.execute("SELECT count(*) FROM acmi_history WHERE at>0").fetchone()[0] == 1
    print("ok  keys, cross-contract references, immutable versions, history and repeated migration")


def exercise(app):
    assert app.DEFAULT_SETTINGS["acmi_enabled"] is False and not acmi.enabled(app.settings())
    for value in ("true", 1, False, None, "false"):
        assert not acmi.enabled({"acmi_enabled": value})
    assert not acmi.enabled({}) and acmi.enabled({"acmi_enabled": True})
    assert "acmi_enabled" not in app.public_settings({"acmi_enabled": True})
    with app.app.test_request_context("/api/settings", method="POST", json={"acmi_enabled": True}):
        with patch("auth.is_staff", return_value=True):
            assert "acmi_enabled" not in app.save_settings().get_json()
    assert not acmi.enabled(app.settings())
    with closing(app.db()) as con:
        empty(con)
        assert con.execute("SELECT name FROM pilots WHERE id='PAC0001'").fetchone()[0] == app.DEFAULT_PROFILE["name"]
    print("ok  fresh logbook, no seeds and private opt-in only")
    fresh_start(app)
    migration(app, app.DATA / "existing.db")
    for mode in ("OFF", "ON"):
        with closing(sqlite3.connect(":memory:")) as con:
            con.execute(f"PRAGMA foreign_keys={mode}")
            con.execute("BEGIN IMMEDIATE")
            acmi.migrate(con)
            empty(con)
            configuration(app, con)
            constraints(con)
            con.rollback()
            assert not tables(con)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="pac-acmi-") as data:
        os.environ.update(PAC_DATA_DIR=data, PAC_STAGING="1")
        shutil.copy2(ROOT / "data" / "runways.json", data)
        import app

        exercise(app)
