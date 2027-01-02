"""The versioned SQLite preparation boundary. Existing migrations own their DDL."""
import sqlite3

LOGICAL_VERSION = 1
SQLITE_COMPONENTS = (("shop_schema", 1), ("operational_programme_schema", 2), ("soc_schema", 6), ("enterprise_schema", 1))


def component_versions(connection):
    names = [table for table, _ in SQLITE_COMPONENTS]
    placeholders = ",".join("?" for _ in names)
    tables = {row[0] for row in connection.execute(
        f"SELECT name FROM sqlite_schema WHERE type='table' AND name IN ({placeholders})", names
    )}
    return {table: connection.execute(f"SELECT MAX(version) FROM {table}").fetchone()[0]
            for table, _ in SQLITE_COMPONENTS if table in tables}


def require_supported_sqlite(connection):
    versions = component_versions(connection)
    for table, supported in SQLITE_COMPONENTS:
        installed = versions.get(table)
        if installed is not None and (not isinstance(installed, int) or installed > supported):
            raise sqlite3.DatabaseError(f"Unsupported PAC schema version for {table}")


def require_ready_sqlite(connection):
    if component_versions(connection) != dict(SQLITE_COMPONENTS):
        raise sqlite3.DatabaseError("PAC schema preparation is incomplete")
    # The owning preparation runs as one transaction. These queries also
    # catch a missing or incomplete primary store at the HTTP readiness gate.
    connection.execute("SELECT p.id, b.requested_at FROM pilots p "
                       "LEFT JOIN bookings b ON b.pilot_id=p.id LIMIT 0")
    connection.execute("SELECT id, booking_key, asset_id FROM pireps LIMIT 0")
    connection.execute("SELECT p.ledger_id, c.revision FROM enterprise_postings p "
                       "JOIN enterprise_contracts c ON c.id=p.contract LIMIT 0")
