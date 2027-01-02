"""Socket-only DB-02 initialisation and read readiness for a disposable MariaDB lab."""
import argparse
from contextlib import closing, contextmanager
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

from .compile_schema import COLLATION, VERSION, cols, ident

HERE = Path(__file__).resolve().parent
DATABASE = re.compile(r"pac_db02_[a-z0-9_]{1,40}\Z")
JOURNAL = "pac_db02_migrations"
SQL_MODE = "STRICT_ALL_TABLES,NO_ENGINE_SUBSTITUTION,ONLY_FULL_GROUP_BY,NO_AUTO_VALUE_ON_ZERO"
PHASES = {
    "table": (),
    "foreign_key": ("table",),
    "view": ("table",),
    "trigger": ("table", "foreign_key"),
    "seed": ("table", "foreign_key", "view", "trigger"),
}
METADATA = {
    "tables": ("TABLES", "TABLE_NAME,TABLE_TYPE,ENGINE,TABLE_COLLATION"),
    "columns": ("COLUMNS", "TABLE_NAME,ORDINAL_POSITION,COLUMN_NAME,COLUMN_TYPE,IS_NULLABLE,"
                "COLUMN_DEFAULT,COLLATION_NAME,EXTRA,GENERATION_EXPRESSION"),
    "indexes": ("STATISTICS", "TABLE_NAME,INDEX_NAME,SEQ_IN_INDEX,COLUMN_NAME,NON_UNIQUE,COLLATION,SUB_PART"),
    "constraints": ("TABLE_CONSTRAINTS", "TABLE_NAME,CONSTRAINT_NAME,CONSTRAINT_TYPE"),
    "targets": ("KEY_COLUMN_USAGE", "TABLE_NAME,CONSTRAINT_NAME,ORDINAL_POSITION,COLUMN_NAME,"
                "REFERENCED_TABLE_NAME,REFERENCED_COLUMN_NAME"),
    "actions": ("REFERENTIAL_CONSTRAINTS", "TABLE_NAME,CONSTRAINT_NAME,UPDATE_RULE,DELETE_RULE"),
    "checks": ("CHECK_CONSTRAINTS", "TABLE_NAME,CONSTRAINT_NAME,CHECK_CLAUSE"),
    "views": ("VIEWS", "TABLE_NAME,VIEW_DEFINITION"),
    "triggers": ("TRIGGERS", "TRIGGER_NAME,EVENT_OBJECT_TABLE,ACTION_TIMING,EVENT_MANIPULATION,ACTION_STATEMENT"),
}


class LabError(RuntimeError):
    pass


def packed(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def fingerprint(value):
    return sha256(packed(value)).hexdigest()


def load_plan():
    return json.loads((HERE / f"mariadb-v{VERSION}.json").read_text(encoding="utf-8"))


def supported(version):
    return bool(re.match(r"11\.8\.\d+[-\w.+]*-MariaDB(?:\b|-)", version))


def allowed_database(database):
    if not DATABASE.fullmatch(database):
        raise LabError("Use a disposable pac_db02_ database.")
    return database


def rows(connection, sql, parameters=()):
    with closing(connection.cursor()) as cursor:
        cursor.execute(sql, parameters)
        return cursor.fetchall()


def verify_server(connection, database):
    name, version, local, collation = rows(
        connection, "SELECT DATABASE(), @@version, @@skip_networking, @@collation_database")[0]
    if name != allowed_database(database) or not local:
        raise LabError("DB-02 requires the named laboratory database on a socket-only server.")
    if not supported(version):
        raise LabError("DB-02 supports MariaDB 11.8 lab servers.")
    if collation != COLLATION:
        raise LabError(f"The laboratory database must use {COLLATION}.")
    return version


@contextmanager
def connect(socket, database, user, password=None):
    """Open a new caller-scoped connection. Import the optional driver here."""
    allowed_database(database)
    socket = Path(socket).resolve()
    if not socket.is_socket():
        raise LabError("Supply a local MariaDB Unix socket.")
    import pymysql

    with closing(pymysql.connect(
        unix_socket=str(socket), user=user, password=password, database=database,
        charset="utf8mb4", autocommit=True, connect_timeout=3, read_timeout=15, write_timeout=15,
    )) as connection:
        verify_server(connection, database)
        with connection.cursor() as cursor:
            cursor.execute("SET SESSION time_zone='+00:00', sql_mode=%s", (SQL_MODE,))
            cursor.execute("SET SESSION TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        yield connection


def catalog(connection, database):
    result = {}
    prefix = ident(database) + "."
    for label, (table, columns) in METADATA.items():
        scope = {"actions": "CONSTRAINT_SCHEMA", "checks": "CONSTRAINT_SCHEMA",
                 "triggers": "TRIGGER_SCHEMA"}.get(label, "TABLE_SCHEMA")
        found = rows(connection, f"SELECT {columns} FROM information_schema.{table} WHERE {scope}=%s",
                     (database,))
        result[label] = sorted([
            [value.replace(prefix, "") if isinstance(value, str) else value for value in row]
            for row in found
        ], key=packed)
    return result


def validate_catalog(connection, database, *, administrative):
    expected = json.loads((HERE / f"mariadb-v{VERSION}-catalog.json").read_text(encoding="utf-8"))
    observed = catalog(connection, database)
    kinds = METADATA if administrative else ("tables", "columns", "indexes")
    mismatched = [kind for kind in kinds if fingerprint(observed[kind]) != expected[kind]]
    if mismatched:
        raise LabError("Laboratory catalog differs from the reviewed schema in " + ", ".join(mismatched))


def applied(connection):
    return {name: (version, digest, status, step) for name, version, digest, status, step in rows(
        connection, f"SELECT migration,version,definition,state,last_step FROM {JOURNAL}")}


def check_ledger(records, plan):
    if plan["version"] != VERSION or set(records) - PHASES.keys():
        raise LabError("Unsupported laboratory migration.")
    for phase, (version, digest, status, step) in records.items():
        if (version != VERSION or digest != fingerprint(plan[phase]) or not 0 <= step <= len(plan[phase])
                or status not in {"running", "complete", "failed"}
                or status == "complete" and step != len(plan[phase])
                or any(records.get(dep, (None, None, None))[2] != "complete" for dep in PHASES[phase])):
            raise LabError("Unsupported migration version, definition, or dependency order.")


def require_ready(connection, database, plan=None, *, administrative=False):
    plan = load_plan() if plan is None else plan
    verify_server(connection, database)
    names = rows(connection, "SELECT TABLE_NAME FROM information_schema.TABLES WHERE TABLE_SCHEMA=%s",
                 (database,))
    if (JOURNAL,) not in names:
        raise LabError("Laboratory initialization is incomplete.")
    records = applied(connection)
    check_ledger(records, plan)
    if set(records) != PHASES.keys() or any(record[2] != "complete" for record in records.values()):
        raise LabError("Laboratory initialization is incomplete.")
    validate_catalog(connection, database, administrative=administrative)


def apply_step(cursor, database, phase, name, step):
    if phase == "foreign_key":
        cursor.execute("SELECT 1 FROM information_schema.TABLE_CONSTRAINTS WHERE CONSTRAINT_SCHEMA=%s "
                       "AND TABLE_NAME=%s AND CONSTRAINT_NAME=%s", (database, step["table"], name))
        if cursor.fetchone() is None:
            cursor.execute(step["sql"])
    elif phase == "seed":
        # The key is the first field. Seed retries do not overwrite existing rows.
        key = ident(next(iter(step)))
        marker = ",".join("%s" for _ in step)
        cursor.execute(f"INSERT INTO {ident(name)} ({cols(step)}) VALUES ({marker}) "
                       f"ON DUPLICATE KEY UPDATE {key}={key}", tuple(step.values()))
        cursor.execute(f"SELECT {cols(step)} FROM {ident(name)} WHERE {key}=%s", (next(iter(step.values())),))
        if cursor.fetchone() != tuple(step.values()):
            raise LabError(f"Baseline row changed in {name}.")
    else:
        cursor.execute(step)


def create_journal(cursor):
    cursor.execute(f"""CREATE TABLE IF NOT EXISTS {JOURNAL} (
        migration VARCHAR(24) PRIMARY KEY, version BIGINT NOT NULL,
        definition CHAR(64) NOT NULL, state VARCHAR(12) NOT NULL,
        last_step BIGINT NOT NULL DEFAULT 0, started_at DATETIME(6) NOT NULL,
        finished_at DATETIME(6), failure VARCHAR(120),
        CHECK (state IN ('running','complete','failed')), CHECK (last_step>=0)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE={COLLATION}""")


def initialize(connection, database):
    """Resume additive DDL under one advisory lock. DDL commits independently."""
    plan = load_plan()
    verify_server(connection, database)
    lock = "pac-schema:" + database
    with connection.cursor() as cursor:
        cursor.execute("SELECT GET_LOCK(%s,0)", (lock,))
        if cursor.fetchone()[0] != 1:
            raise LabError("Laboratory initialization is already running.")
        try:
            cursor.execute("SELECT TABLE_NAME FROM information_schema.TABLES WHERE TABLE_SCHEMA=%s", (database,))
            existing = {name for (name,) in cursor.fetchall()}
            if existing and (JOURNAL not in existing or existing - (plan["table"].keys() | plan["view"].keys() | {JOURNAL})):
                raise LabError("Laboratory initialization requires an empty or recognized database.")
            create_journal(cursor)
            records = applied(connection)
            check_ledger(records, plan)
            for phase in PHASES:
                prior = records.get(phase)
                if prior and prior[2] == "complete":
                    continue
                cursor.execute(f"INSERT INTO {JOURNAL}(migration,version,definition,state,started_at) "
                               "VALUES (%s,%s,%s,'running',UTC_TIMESTAMP(6)) "
                               "ON DUPLICATE KEY UPDATE state='running',failure=NULL,finished_at=NULL",
                               (phase, VERSION, fingerprint(plan[phase])))
                try:
                    for index, (name, step) in enumerate(plan[phase].items(), 1):
                        if prior and index <= prior[3]:
                            continue
                        apply_step(cursor, database, phase, name, step)
                        cursor.execute(f"UPDATE {JOURNAL} SET last_step=%s WHERE migration=%s", (index, phase))
                    if phase == "seed":
                        validate_catalog(connection, database, administrative=True)
                    cursor.execute(f"UPDATE {JOURNAL} SET state='complete',finished_at=UTC_TIMESTAMP(6) WHERE migration=%s",
                                   (phase,))
                except Exception as error:
                    # Keep the first failure class without SQL, paths or credentials.
                    cursor.execute(f"UPDATE {JOURNAL} SET state='failed',failure=%s,finished_at=UTC_TIMESTAMP(6) "
                                   "WHERE migration=%s", (type(error).__name__, phase))
                    raise
            require_ready(connection, database, plan, administrative=True)
        finally:
            cursor.execute("SELECT RELEASE_LOCK(%s)", (lock,))


@contextmanager
def read_snapshot(connection, database):
    require_ready(connection, database)
    with connection.cursor() as cursor:
        cursor.execute("START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY")
    try:
        yield connection
    finally:
        connection.rollback()


def main():
    from getpass import getpass

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("initialize", "ready"))
    parser.add_argument("--socket", required=True)
    parser.add_argument("--database", required=True)
    parser.add_argument("--user", required=True)
    parser.add_argument("--password-prompt", action="store_true")
    args = parser.parse_args()
    try:
        with connect(args.socket, args.database, args.user, getpass() if args.password_prompt else None) as connection:
            (initialize if args.action == "initialize" else require_ready)(connection, args.database)
    except (LabError, ImportError) as error:
        print(str(error), file=sys.stderr)
        return 1
    except Exception as error:
        print(f"Laboratory operation failed ({type(error).__name__}). Check local credentials, grants and migration state.",
              file=sys.stderr)
        return 1
    print(f"DB-02 laboratory schema v{VERSION} ready.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
