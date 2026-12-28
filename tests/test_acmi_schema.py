"""Offline ACMI foundation checks. Run with python tests/test_acmi_schema.py."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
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
import acmi_fleet
import acmi_operations
import company
import va

TABLES = {"acmi_customers", "acmi_contracts", "acmi_contract_terms", "acmi_tiers",
          "acmi_routes", "acmi_tier_routes", "acmi_history", "acmi_draft_revisions", "acmi_terms_models"}


@contextmanager
def rejected(error):
    try:
        yield
    except error:
        return
    raise AssertionError(f"Expected {error.__name__}")


def tables(con):
    return {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name GLOB 'acmi_*'")}


def empty(con, *, application=True):
    schema = TABLES | {"acmi_aircraft_identities", "acmi_aircraft_commitments", "acmi_operational_plan",
                       "acmi_plan_approval", "acmi_prepared_sector", "acmi_plan_withdrawal", "acmi_successor"} if application else TABLES
    assert tables(con) == schema
    assert all(not con.execute(f"SELECT 1 FROM {t}").fetchone() for t in schema)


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
    import acmi_lifecycle
    with closing(sqlite3.connect(path)) as con:
        con.row_factory = sqlite3.Row
        with patch.object(acmi, "migrate"), patch.object(acmi_fleet, "migrate"), patch.object(acmi_operations, "migrate"), patch.object(acmi_lifecycle, "migrate"):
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

    def validate(data, **overrides):
        acmi.validate_contract(con, data, fleet=app.FLEET, airports=app.AIRPORTS,
                               settings={**app.settings(), **overrides})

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
    for rate in (899999, 1050001, -1, 0, True, 950000.5, 950000.0, "950000", None):
        invalid.append(dict(tiers=[tier, dict(higher, rate_cents=rate)]))
    for change in (dict(ordinal=3), dict(target_minutes=-1), dict(target_minutes=0.5),
                   dict(routes=[]), dict(routes=[link, link])):
        invalid.append(dict(tiers=[tier, dict(higher, **change)]))
    for change in (dict(frequency=0), dict(frequency=True), dict(operating_days=128), dict(route_id="missing"),
                   dict(start_minute=60, end_minute=60), dict(end_minute=1441)):
        invalid.append(dict(tiers=[tier, dict(higher, routes=[dict(link, **change)])]))
    for change in invalid:
        with rejected(ValueError):
            validate(dict(terms, **change))

    assert acmi.rate_limits({}) == acmi.rate_limits(app.settings()) == (900000, 1050000)
    for key in ("acmi_min_rate_cents", "acmi_max_rate_cents"):
        for value in (None, True, False, "900000", 900000.0, 900000.5, 0, -1, 2**63, [], {}):
            with rejected(ValueError):
                acmi.rate_limits({key: value})
    with rejected(ValueError):
        validate(terms, acmi_min_rate_cents=950000, acmi_max_rate_cents=949999)
    alternative = dict(acmi_min_rate_cents=1100000, acmi_max_rate_cents=1200000)
    revised = dict(terms, tiers=[dict(tier, rate_cents=1100000), dict(higher, rate_cents=1200000)])
    for version in (1, 2):
        dates = dict(version=version, effective_at=terms["starts_at"] + version - 1)
        validate(dict(revised, **dates), **alternative)
        with rejected(ValueError):
            validate(dict(terms, **dates), **alternative)
        with rejected(ValueError):
            validate(dict(revised, **dates), acmi_max_rate_cents=1199999)
    validate(dict(terms, tiers=[tier], current_tier=1), acmi_max_rate_cents=900000)
    assert con.total_changes == writes
    print(f"ok  rate settings, new and amended terms, both endpoints and {len(invalid)} invalid proposals")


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
                 "('c',1,1,'Base',600,900000.5)", "('c',1,1,'Base',600,0)", "('c',1,1,'Base',600,-1)",
                 "('c',1,1,'Base',600,'wrong')", "('c',1,1,'Base',600,NULL)"):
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


def records(con):
    return {t: sorted(tuple(r) for r in con.execute(f"SELECT * FROM {t}")) for t in TABLES}


def draft(con, key, rate=900000):
    con.execute("""INSERT INTO acmi_contracts(id,customer_id,name,starts_at,ends_at,base)
                   VALUES (?,'customer','Test',100,200,'EDDP')""", (key,))
    con.execute("""INSERT INTO acmi_contract_terms(contract_id,version,effective_at,eligible_types,cost_policy)
                   VALUES (?,1,100,'["A306F"]','{}')""", (key,))
    con.execute("INSERT INTO acmi_tiers VALUES (?,1,1,'Base',600,?)", (key, rate))
    con.execute("INSERT INTO acmi_routes VALUES (?,'east','EDDP','EPWA','EX1',90,NULL)", (key,))
    con.execute("INSERT INTO acmi_tier_routes VALUES (?,1,1,'east',1,31,0,1440)", (key,))
    con.execute("UPDATE acmi_contracts SET current_version=1,current_tier=1 WHERE id=?", (key,))
    con.execute("""INSERT INTO acmi_history(id,contract_id,action,actor,reason)
                   VALUES (?,?,'created','staff','fixture')""", (key, key))


def deletion(con):
    before = records(con)
    con.execute("""INSERT INTO acmi_contracts(id,customer_id,name,starts_at,ends_at,base)
                   VALUES ('empty','customer','Test',100,200,'EDDP')""")
    acmi.delete_draft(con, "empty")
    with rejected(ValueError):
        acmi.delete_draft(con, "empty")
    assert records(con) == before

    draft(con, "discard")
    full = records(con)
    # FAIL deliberately leaves earlier statements in the trigger in place
    # unless the helper rolls them back without losing the caller's changes.
    con.execute("""CREATE TEMP TRIGGER fail_cleanup BEFORE DELETE ON acmi_history
                   BEGIN SELECT RAISE(FAIL,'injected'); END""")
    with rejected(sqlite3.IntegrityError):
        acmi.delete_draft(con, "discard")
    assert con.in_transaction and records(con) == full
    con.execute("DROP TRIGGER temp.fail_cleanup")
    acmi.delete_draft(con, "discard")
    assert con.in_transaction and records(con) == before

    draft(con, "keep")
    for status in ("awarded", "positioning", "active", "suspended", "draining", "completed", "terminated"):
        con.execute("UPDATE acmi_contracts SET status=? WHERE id='keep'", (status,))
        established = records(con)
        with rejected(ValueError):
            acmi.delete_draft(con, "keep")
        for sql in ("DELETE FROM acmi_contracts WHERE id='keep'",
                    "UPDATE acmi_contracts SET status='draft' WHERE id='keep'",
                    "UPDATE acmi_contracts SET status='draft',current_tier=NULL,current_version=NULL WHERE id='keep'",
                    """INSERT OR REPLACE INTO acmi_contracts(id,customer_id,name,starts_at,ends_at,base)
                       VALUES ('keep','customer','Replacement',100,200,'EDDP')""",
                    "DELETE FROM acmi_history WHERE contract_id='keep'",
                    "DELETE FROM acmi_contract_terms WHERE contract_id='keep'",
                    "UPDATE acmi_tiers SET rate_cents=1100000 WHERE contract_id='keep'"):
            with rejected(sqlite3.IntegrityError):
                con.execute(sql)
        assert records(con) == established
    # A direct delete gets the same cleanup, including all versions of c.
    con.execute("DELETE FROM acmi_contracts WHERE id='c'")
    for table in TABLES - {"acmi_contracts", "acmi_customers"}:
        assert not con.execute(f"SELECT 1 FROM {table} WHERE contract_id='c'").fetchone()
    assert not con.execute("PRAGMA foreign_key_check").fetchall()
    assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    print("ok  complete draft cleanup, injected rollback, unrelated rows and every established status protected")


def rate_change(app, con):
    before = records(con)
    schema = con.execute("PRAGMA schema_version").fetchone()[0]
    with patch.object(app, "load_json", return_value={"acmi_min_rate_cents": 1100000, "acmi_max_rate_cents": 1200000}):
        assert acmi.rate_limits(app.settings()) == (1100000, 1200000)
        acmi.migrate(con)
        assert records(con) == before
        draft(con, "new", 1200000)
    assert acmi.rate_limits(app.settings()) == (900000, 1050000)
    acmi.migrate(con)
    assert con.execute("SELECT rate_cents FROM acmi_tiers WHERE contract_id='new'").fetchone()[0] == 1200000
    assert con.execute("PRAGMA schema_version").fetchone()[0] == schema
    acmi.delete_draft(con, "new")
    assert records(con) == before
    print("ok  changing the hourly range preserves old rates without schema changes")


def development_upgrade(mode):
    with closing(sqlite3.connect(":memory:")) as con:
        con.execute(f"PRAGMA foreign_keys={mode}")
        con.execute("BEGIN IMMEDIATE")
        acmi.migrate(con)
        # Reproduce the original constraint and blanket retention triggers in
        # an empty synthetic logbook, without depending on Git at test time.
        con.execute("DROP TABLE acmi_tiers")
        con.execute("""CREATE TABLE acmi_tiers (
            contract_id TEXT NOT NULL, version INTEGER NOT NULL, ordinal INTEGER NOT NULL,
            name TEXT NOT NULL, target_minutes INTEGER NOT NULL,
            rate_cents INTEGER NOT NULL CHECK(typeof(rate_cents)='integer'
                AND rate_cents BETWEEN 900000 AND 1050000),
            PRIMARY KEY(contract_id,version,ordinal),
            FOREIGN KEY(contract_id,version) REFERENCES acmi_contract_terms(contract_id,version)
        ) WITHOUT ROWID""")
        con.execute("DROP TRIGGER acmi_no_return_to_draft")
        con.execute("DROP TRIGGER acmi_discard_draft")
        for table in TABLES - {"acmi_customers"}:
            con.execute(f"DROP TRIGGER IF EXISTS {table}_retain")
            con.execute(f"""CREATE TRIGGER {table}_retain BEFORE DELETE ON {table}
                            BEGIN SELECT RAISE(ABORT,'Retain ACMI records'); END""")
        con.execute("INSERT INTO acmi_customers(id,code,name) VALUES ('customer','EX','Example Express')")
        draft(con, "old")
        draft(con, "discard")
        con.execute("UPDATE acmi_contracts SET status='awarded' WHERE id='old'")
        con.commit()
        before = records(con)
        con.execute("BEGIN IMMEDIATE")
        acmi.migrate(con)
        con.rollback()
        assert records(con) == before
        with rejected(sqlite3.IntegrityError):
            con.execute("DELETE FROM acmi_contracts WHERE id='discard'")
        con.rollback()
        with con:
            con.execute("BEGIN IMMEDIATE")
            acmi.migrate(con)
            acmi.migrate(con)
            assert con.execute("PRAGMA defer_foreign_keys").fetchone()[0] == 0
        assert records(con) == before
        assert con.execute("PRAGMA foreign_keys").fetchone()[0] == (mode == "ON")
        acmi.delete_draft(con, "discard")
        with rejected(sqlite3.IntegrityError):
            con.execute("UPDATE acmi_contracts SET status='draft' WHERE id='old'")
        with rejected(sqlite3.IntegrityError):
            con.execute("DELETE FROM acmi_contracts WHERE id='old'")
        draft(con, "wider", 1250000)
        assert not con.execute("PRAGMA foreign_key_check").fetchall()
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        print(f"ok  pre-review schema upgrade, rollback and retained terms with foreign_keys={mode}")


def exercise(app):
    assert app.DEFAULT_SETTINGS["acmi_enabled"] is False and not acmi.enabled(app.settings())
    for value in ("true", 1, False, None, "false"):
        assert not acmi.enabled({"acmi_enabled": value})
    assert not acmi.enabled({}) and acmi.enabled({"acmi_enabled": True})
    private = dict(acmi_enabled=True, acmi_min_rate_cents=1, acmi_max_rate_cents=2)
    assert private.keys().isdisjoint(app.public_settings(private))
    with app.app.test_request_context("/api/settings", method="POST", json=private):
        with patch("auth.is_staff", return_value=True):
            assert private.keys().isdisjoint(app.save_settings().get_json())
    assert not acmi.enabled(app.settings())
    assert acmi.rate_limits(app.settings()) == (900000, 1050000)
    with closing(app.db()) as con:
        empty(con)
        assert con.execute("SELECT name FROM pilots WHERE id='PAC0001'").fetchone()[0] == app.DEFAULT_PROFILE["name"]
    print("ok  fresh logbook, no seeds and private opt-in only")
    fresh_start(app)
    migration(app, app.DATA / "existing.db")
    for mode in ("OFF", "ON"):
        development_upgrade(mode)
        with closing(sqlite3.connect(":memory:")) as con:
            con.execute(f"PRAGMA foreign_keys={mode}")
            con.execute("BEGIN IMMEDIATE")
            acmi.migrate(con)
            empty(con, application=False)
            configuration(app, con)
            constraints(con)
            deletion(con)
            rate_change(app, con)
            con.rollback()
            assert not tables(con)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="pac-acmi-") as data:
        os.environ.update(PAC_DATA_DIR=data, PAC_STAGING="1")
        shutil.copy2(ROOT / "data" / "runways.json", data)
        import app

        exercise(app)
