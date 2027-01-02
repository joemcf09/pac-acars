"""Exercise DB-02 in disposable sqlite files and randomly named MariaDB schemas."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager, nullcontext
from decimal import Decimal
import json
from pathlib import Path
import secrets
import sqlite3
from statistics import median
from threading import Barrier
import time
from unittest.mock import patch

import database_provider
from database_reads import MARIADB_READS, SQLITE_READS, read_projection
from . import fixtures, lab

P = fixtures.PARAMETERS
MONEY = {"amount", "revenue", "operating_expense", "contribution"}


def format_value(key, value):
    if value is None:
        return None
    if key in MONEY:
        return str(Decimal(str(value)).quantize(Decimal(".01")))
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, bytes):
        return value.hex()
    return value


def serialize(rows):
    return [{key: format_value(key, val) for key, val in row.items()} for row in rows]


def timed(action):
    started = time.perf_counter_ns()
    result = action()
    return result, (time.perf_counter_ns() - started) / 1_000_000


def distribution(values):
    order = sorted(values)
    return {"n": len(order), "median_ms": round(median(order), 4),
            "p95_ms": round(order[(95 * len(order) - 1)//100], 4)}


def repeat(action, n=20):
    return distribution([timed(action)[1] for _ in range(n)])


@contextmanager
def ephemeral(admin, *, collation=lab.COLLATION):
    database = "pac_db02_" + secrets.token_hex(6)
    assert lab.allowed_database(database)
    with admin.cursor() as cur:
        cur.execute(f"CREATE DATABASE `{database}` CHARACTER SET utf8mb4 COLLATE {collation}")
    try:
        yield database
    finally:
        with admin.cursor() as cur:
            cur.execute(f"DROP DATABASE `{database}`")


@contextmanager
def read_account(admin, database):
    user = "db02_" + secrets.token_hex(5)
    password = secrets.token_urlsafe(24)
    with admin.cursor() as cur:
        cur.execute("CREATE USER %s@'localhost' IDENTIFIED BY %s", (user, password))
        cur.execute(f"GRANT SELECT ON `{lab.allowed_database(database)}`.* TO %s@'localhost'", (user,))
    try:
        yield user, password
    finally:
        with admin.cursor() as cur:
            cur.execute("DROP USER %s@'localhost'", (user,))


def must_fail(action, errors):
    try:
        action()
    except errors as e:
        return type(e).__name__
    raise AssertionError("An invalid operation unexpectedly succeeded")


def readiness_experiments(admin, socket, user, password):
    import pymysql

    res = {}
    res["missing_socket"] = must_fail(
        lambda: open_and_close(socket.parent / "missing.sock", "pac_db02_missing", user, password),
        lab.LabError)
    assert not lab.supported("11.7.4-MariaDB") and not lab.supported("8.4.2 MySQL")
    with ephemeral(admin, collation="utf8mb4_general_ci") as name:
        res["unsupported_collation"] = must_fail(lambda: open_and_close(socket, name, user, password), lab.LabError)
    with ephemeral(admin) as name, lab.connect(socket, name, user, password) as con:
        res["empty_not_ready"] = must_fail(lambda: lab.require_ready(con, name), lab.LabError)
        original = lab.apply_step

        def fault(cursor, database, phase, step_name, sql):
            original(cursor, database, phase, step_name, sql)
            if phase == "table" and step_name == "acmi_customers":
                raise RuntimeError("test interruption after implicitly committed DDL")

        with patch.object(lab, "apply_step", fault):
            res["interrupted"] = must_fail(lambda: lab.initialize(con, name), RuntimeError)
        assert lab.applied(con)["table"][2] == "failed"
        assert ("acmi_customers",) in lab.rows(con, "SELECT TABLE_NAME FROM information_schema.TABLES "
                                               "WHERE TABLE_SCHEMA=%s", (name,))
        res["partial_not_ready"] = must_fail(lambda: lab.require_ready(con, name), lab.LabError)
    # Recover in a new connection before the disposable database is dropped.
    with ephemeral(admin) as name:
        with lab.connect(socket, name, user, password) as con:
            with patch.object(lab, "apply_step", fault):
                must_fail(lambda: lab.initialize(con, name), RuntimeError)
        with lab.connect(socket, name, user, password) as con:
            _, res["resume_ms"] = timed(lambda: lab.initialize(con, name))
            assert all(row[2] == "complete" for row in lab.applied(con).values())
            with con.cursor() as cur:
                cur.execute(f"UPDATE {lab.JOURNAL} SET version=999 WHERE migration='table'")
            res["unsupported_schema_version"] = must_fail(lambda: lab.require_ready(con, name), lab.LabError)
            with con.cursor() as cur:
                cur.execute(f"UPDATE {lab.JOURNAL} SET version=%s WHERE migration='table'", (lab.VERSION,))
                cur.execute("ALTER TABLE pilots ADD COLUMN drift INT")
            res["catalog_drift"] = must_fail(lambda: lab.require_ready(con, name), lab.LabError)
        with read_account(admin, name) as reader:
            res["incorrect_credentials"] = must_fail(
                lambda: open_and_close(socket, name, reader[0], "wrong-password"), pymysql.MySQLError)
            with lab.connect(socket, name, *reader) as con:
                res["insufficient_grants"] = must_fail(lambda: lab.initialize(con, name), pymysql.MySQLError)
    with ephemeral(admin) as name, lab.connect(socket, name, user, password) as con:
        with con.cursor() as cur:
            cur.execute("CREATE TABLE unrelated(id INT)")
        res["unrecognized_target"] = must_fail(lambda: lab.initialize(con, name), lab.LabError)
        assert lab.rows(con, "SELECT COUNT(*) FROM unrelated") == ((0,),)
    return res


def open_and_close(socket, name, user, password):
    with lab.connect(socket, name, user, password):
        pass


def validate_constraints(connection, backend):
    import pymysql

    maria = backend == "mariadb"
    marker = "%s" if maria else "?"
    errors = pymysql.MySQLError if maria else sqlite3.IntegrityError
    checks = {}

    def reject(cursor, name, statement, parameters):
        try:
            cursor.execute(statement, parameters)
        except errors as error:
            if maria:
                assert error.args[0] in {1062, 1264, 1406, 1452, 4025}, (name, error.args[0])
                checks[name] = error.args[0]
            else:
                assert error.sqlite_errorcode & 0xFF == sqlite3.SQLITE_CONSTRAINT
                checks[name] = error.sqlite_errorname
        else:
            raise AssertionError(f"Constraint failed to reject {name}")

    with closing(connection.cursor()) as cur:
        if not maria:
            cur.execute("PRAGMA foreign_keys=ON")
        cur.execute("BEGIN")
        try:
            reject(cur, "duplicate_pilot", f"INSERT INTO pilots(id) VALUES ({marker})", (fixtures.PILOT,))
            reject(cur, "held_soc_sector", f"INSERT INTO bookings(pilot_id,data) VALUES ({marker},{marker})",
                   ("other", '{"mission":{"soc":{"id":"sector-a"}}}'))
            reject(cur, "unique_live_commitment",
                   f"INSERT INTO acmi_aircraft_commitments(id,contract_id,version,asset_id,registration,assigned_at,assigned_by,assignment_reason) "
                   f"SELECT {marker},contract_id,version,asset_id,registration,assigned_at,assigned_by,assignment_reason "
                   "FROM acmi_aircraft_commitments WHERE id='assignment'", ("duplicate",))
            reject(cur, "pirep_document_fk",
                   f"INSERT INTO pirep_documents(pirep_id,component,version,encoding,raw_bytes,compressed_bytes,digest,payload) "
                   f"SELECT {marker},component,version,encoding,raw_bytes,compressed_bytes,digest,payload "
                   "FROM pirep_documents", (999999,))
            reject(cur, "invalid_checked_json", f"UPDATE soc_revision SET terms={marker}", ("{invalid",))
            reject(cur, "invalid_check", "UPDATE cargo_commercial_effects SET amount_cents=-1", ())
            cur.execute(f"INSERT INTO holiday_logos(id,name,image) VALUES ({marker},{marker},{marker})",
                        ("first", "Écho", b"\x00\xff"))
            reject(cur, "ascii_nocase_identity",
                   f"INSERT INTO holiday_logos(id,name,image) VALUES ({marker},{marker},{marker})",
                   ("second", "ÉCHO", b"x"))
            cur.execute(f"INSERT INTO holiday_logos(id,name,image) VALUES ({marker},{marker},{marker})",
                        ("third", "écho", b"x"))
            cur.execute("INSERT INTO pireps(status) VALUES ('Delivered')")
            assert cur.lastrowid > 43
            if maria:
                reject(cur, "oversized_identifier", f"INSERT INTO pilots(id) VALUES ({marker})", ("a"*161,))
                reject(cur, "integer_overflow", f"UPDATE airframes SET cycles={marker} WHERE reg='N-DB02'",
                       (2**63,))
                cur.execute("UPDATE bookings SET requested_at=requested_at+1 WHERE pilot_id='LAB0001'")
                cur.execute("SELECT COUNT(*) FROM acars_checkpoints WHERE pilot_id='LAB0001'")
                assert cur.fetchone()[0] == 0
            cur.execute("DELETE FROM pireps WHERE id=41")
            cur.execute("SELECT COUNT(*) FROM pirep_documents WHERE pirep_id=41")
            assert cur.fetchone()[0] == 0
        finally:
            connection.rollback()
    return checks


def payload_evidence(connection, backend):
    result = {}
    for name, query in {
        "account_identifiers": "SELECT id,name,location FROM pilots ORDER BY id",
        "airframe_limits": "SELECT reg,asset_id,cycles,fuel_onboard_lbs FROM airframes ORDER BY reg",
        "bookings": "SELECT pilot_id,requested_at,data FROM bookings ORDER BY pilot_id",
        "checkpoints": "SELECT pilot_id,booking_at,data FROM acars_checkpoints ORDER BY pilot_id",
        "retained_pireps": "SELECT id,pilot_id,filed_at,booking_key,detail FROM pireps ORDER BY id",
        "awb_identities": "SELECT id,awb,source_awb,pieces,gross_weight_lbs FROM cargo_shipments ORDER BY id",
        "aircraft_commitments": "SELECT id,contract_id,version,asset_id,registration FROM acmi_aircraft_commitments ORDER BY id",
        "pirep_evidence": "SELECT pirep_id,component,digest,payload FROM pirep_documents ORDER BY pirep_id,component",
        "recorder": "SELECT pirep_id,digest,payload FROM pirep_telemetry ORDER BY pirep_id",
        "ledger_lines": "SELECT id,kind,amount,ref,time FROM company_ledger ORDER BY id",
        "wallet_lines": "SELECT id,pilot_id,kind,amount,pirep_id,time FROM wallet ORDER BY id",
    }.items():
        records = database_provider.select_rows(connection, query)
        if name in {"pirep_evidence", "recorder"}:
            # Compare raw binary round trips without embedding a recorder blob in the report.
            result[name] = [lab.fingerprint(row) for row in serialize(records)]
        elif name.endswith("_lines"):
            # Ensure currency normalization cannot hide a rounded stored entry.
            result[name] = [{**row, "amount": None if row["amount"] is None else float(row["amount"]).hex()}
                            for row in records]
        else:
            result[name] = serialize(records)
    if backend == "mariadb":
        assert lab.rows(connection, "SELECT %s", ("a' b",))[0][0] == "a' b"
        assert lab.rows(connection, "SELECT %(value)s", {"value": "a' b"})[0][0] == "a' b"
    return result


def reconcile(connection, backend):
    marker = ":pilot" if backend == "sqlite" else "%(pilot)s"
    wallet = database_provider.select_rows(connection, "SELECT COALESCE(SUM(amount),0) AS balance "
                                           f"FROM wallet WHERE pilot_id={marker}", {"pilot": fixtures.PILOT})[0]
    treasury = database_provider.select_rows(connection, "SELECT COALESCE(SUM(amount),0) AS balance FROM company_ledger")[0]
    reports = {key: read_projection(connection, backend, key, P)[0]
               for key in ("operating_finance", "cargo_revenue", "maintenance", "commercial")}
    return {
        "pilot_wallet_balance": Decimal(str(wallet["balance"])),
        "treasury_balance": Decimal(str(treasury["balance"])),
        "accepted_flight_revenue": Decimal(str(reports["operating_finance"]["revenue"])),
        "accepted_flight_operating_expenses": Decimal(str(reports["operating_finance"]["operating_expense"])),
        "cargo_revenue": Decimal(reports["cargo_revenue"]["cargo_revenue_cents"]) / 100,
        "maintenance_liabilities": Decimal(reports["maintenance"]["quoted_cents"]) / 100,
        "pending_commercial_obligations": Decimal(reports["commercial"]["pending_cents"]) / 100,
    }


def explain(connection, backend, name, parameters):
    queries = SQLITE_READS if backend == "sqlite" else MARIADB_READS
    prefix = "EXPLAIN QUERY PLAN " if backend == "sqlite" else "EXPLAIN FORMAT=JSON "
    return database_provider.select_rows(connection, prefix + queries[name], parameters)


def parallel(factory, backend):
    barrier = Barrier(4, timeout=15)

    def reader():
        with factory() as connection:
            barrier.wait()
            return [timed(lambda: read_projection(connection, backend, "planning", P))[1] for _ in range(20)]

    with ThreadPoolExecutor(4) as executor:
        futures = [executor.submit(reader) for _ in range(4)]
        return distribution([sample for future in futures for sample in future.result()])


def snapshot_visibility(sqlite_file, maria, server_reader):
    evidence = {}
    for engine, connection, marker in (("sqlite", None, "?"), ("mariadb", maria, "%s")):
        if engine == "sqlite":
            with closing(sqlite3.connect(sqlite_file)) as setup:
                assert setup.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
            write = closing(sqlite3.connect(sqlite_file))
            read = closing(database_provider.connect_readonly(sqlite_file, timeout=2))
        else:
            write = nullcontext(connection)
            read = server_reader()
        with write as writer, read as reader:
            if engine == "sqlite":
                reader.execute("BEGIN")
            query = "SELECT COUNT(*) AS n FROM wallet"
            initial = database_provider.select_rows(reader, query)[0]
            with closing(writer.cursor()) as cur:
                cur.execute(f"INSERT INTO wallet(pilot_id,time,kind,amount) VALUES ({marker},{marker},{marker},{marker})",
                            (fixtures.PILOT, fixtures.START, "snapshot-proof", .01))
            writer.commit()
            assert database_provider.select_rows(reader, query)[0] == initial
        with (closing(database_provider.connect_readonly(sqlite_file, timeout=2))
              if engine == "sqlite" else server_reader()) as reader:
            assert database_provider.select_rows(reader, query)[0]["n"] == initial["n"] + 1
        evidence[engine] = "committed update invisible to existing snapshot and visible to next snapshot"
    return evidence


def benchmark(admin, socket, user, password, db_file):
    import pymysql

    result = {"read_results": {}, "data_matches": {}, "plans": {}, "timings": {}}
    _, result["timings"]["sqlite_schema_and_fixture_ms"] = timed(lambda: fixtures.create_sqlite(db_file))
    result["sqlite_database_bytes"] = db_file.stat().st_size
    with ephemeral(admin) as name, lab.connect(socket, name, user, password) as maria, closing(sqlite3.connect(db_file)) as lite:
        result["server_version"] = lab.verify_server(maria, name)
        settings = lab.rows(maria, "SELECT @@time_zone,@@sql_mode,@@collation_database,@@skip_networking")[0]
        result["server_settings"] = dict(zip(("time_zone","sql_mode","collation","skip_networking"), settings))
        _, result["timings"]["mariadb_initialize_ms"] = timed(lambda: lab.initialize(maria, name))
        _, result["timings"]["mariadb_reinitialize_ms"] = timed(lambda: lab.initialize(maria, name))
        _, result["timings"]["mariadb_fixture_ms"] = timed(lambda: fixtures.load_fixture(maria, "mariadb"))
        result["phase_ms"] = dict(lab.rows(maria, f"SELECT migration,TIMESTAMPDIFF(MICROSECOND,started_at,finished_at)/1000 "
                                           f"FROM {lab.JOURNAL} ORDER BY migration"))
        result["phase_ms"] = {key: float(val) for key, val in result["phase_ms"].items()}
        result["catalog_counts"] = {k: len(v) for k, v in lab.catalog(maria, name).items()}
        with closing(maria.cursor()) as cur:
            cur.execute("ANALYZE TABLE pilots,bookings,pireps,soc_sector,cargo_shipments,company_ledger")
        result["mariadb_allocated_table_and_index_bytes"] = int(lab.rows(
            maria, "SELECT SUM(DATA_LENGTH+INDEX_LENGTH) FROM information_schema.TABLES WHERE TABLE_SCHEMA=%s",
            (name,))[0][0])
        result["constraint_checks"] = {"sqlite": validate_constraints(lite, "sqlite"),
                                       "mariadb": validate_constraints(maria, "mariadb")}
        with read_account(admin, name) as reader:
            with lab.connect(socket, name, *reader) as read, lab.read_snapshot(read, name):
                try:
                    a = payload_evidence(lite, "sqlite")
                    b = payload_evidence(read, "mariadb")
                    assert a == b
                    result["data_matches"] = {key: {"rows": len(value), "digest": lab.fingerprint(value)}
                                              for key, value in a.items()}
                    amounts = {"sqlite": reconcile(lite, "sqlite"), "mariadb": reconcile(read, "mariadb")}
                    expected = ("122.40", "84.11", "203.15", "102.12", "123.45", "45.71", "20.01")
                    result["reconciliation"] = {}
                    for key, amount in zip(amounts["sqlite"], expected, strict=True):
                        a, b = (amounts[engine][key].quantize(Decimal(".01")) for engine in ("sqlite", "mariadb"))
                        assert a == b == Decimal(amount), (key, a, b)
                        result["reconciliation"][key] = {"sqlite": str(a), "mariadb": str(b), "difference": str(b - a)}
                    for key in SQLITE_READS:
                        queries = {"sqlite": lite, "mariadb": read}
                        projected = {engine: serialize(read_projection(con, engine, key, P))
                                     for engine, con in queries.items()}
                        assert projected["sqlite"] == projected["mariadb"], (key, projected)
                        result["read_results"][key] = projected["sqlite"]
                        result["timings"][key] = {
                            engine: repeat(lambda: read_projection(con, engine, key, P))
                            for engine, con in queries.items()}
                        result["timings"][key]["json_serialization"] = repeat(
                            lambda: lab.packed(projected["sqlite"]))
                        result["plans"][key] = {"sqlite": explain(lite, "sqlite", key, P),
                                                "mariadb": explain(maria, "mariadb", key, P)}
                    for offset in (1, 2, 3):
                        args = {**P, "offset": offset}
                        for key in ("flight_history", "planning", "soc_board"):
                            assert read_projection(lite, "sqlite", key, args) == read_projection(read, "mariadb", key, args)
                    result["read_only_mariadb"] = must_fail(
                        lambda: lab.rows(read, "DELETE FROM pilots"), pymysql.MySQLError)
                finally:
                    lite.rollback()
            with lab.read_snapshot(maria, name):
                result["read_only_admin_transaction"] = must_fail(
                    lambda: lab.rows(maria, "DELETE FROM pilots"), pymysql.MySQLError)
            @contextmanager
            def server_read():
                with lab.connect(socket, name, *reader) as connection, lab.read_snapshot(connection, name):
                    yield connection

            def sqlite_read():
                return closing(database_provider.connect_readonly(db_file, timeout=2))

            def sqlite_open():
                with sqlite_read():
                    pass

            with sqlite_read() as read:
                result["read_only_sqlite"] = must_fail(lambda: read.execute("DELETE FROM pilots"), sqlite3.DatabaseError)
            result["timings"]["concurrent_planning"] = {
                "sqlite": parallel(sqlite_read, "sqlite"), "mariadb": parallel(server_read, "mariadb"),
            }
            result["timings"]["connect_close"] = {
                "sqlite": repeat(sqlite_open), "mariadb": repeat(lambda: open_and_close(socket, name, *reader)),
            }
            lite.rollback()
            result["snapshot_visibility"] = snapshot_visibility(db_file, maria, server_read)
    return result


def main():
    import pymysql
    import platform
    from importlib.metadata import version

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--socket", type=Path, required=True)
    parser.add_argument("--user", default="root")
    parser.add_argument("--password-prompt", action="store_true")
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    if args.password_prompt:
        import getpass
        password = getpass.getpass()
    else:
        password = None
    if not args.socket.is_socket():
        parser.error("Use a private Unix socket from a disposable lab.")
    args.output_dir.mkdir(parents=True, exist_ok=False)
    with closing(pymysql.connect(unix_socket=str(args.socket.resolve()), user=args.user,
                                 password=password, autocommit=True)) as admin:
        local, server = lab.rows(admin, "SELECT @@skip_networking, @@version")[0]
        if not local or not lab.supported(server):
            parser.error("Use the isolated socket-only MariaDB 11.8 lab.")
        report = benchmark(admin, args.socket, args.user, password, args.output_dir / "fixture.sqlite")
        report["lifecycle"] = readiness_experiments(admin, args.socket, args.user, password)
        report["python"] = platform.python_version()
        report["platform"] = platform.platform()
        report["sqlite"] = sqlite3.sqlite_version
        report["pymysql"] = version("PyMySQL")
    (args.output_dir / "evidence.json").write_text(json.dumps(report, indent=2, default=str) + "\n", encoding="utf-8")
    print(f"Verified {len(report['read_results'])} read projections and lifecycle. See {args.output_dir / 'evidence.json'}.")


if __name__ == "__main__":
    main()
