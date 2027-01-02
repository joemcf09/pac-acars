"""Native connections for PAC's operational SQLite database.

Connection ownership belongs to the caller. The application coordinates schema
preparation and file identity; administrative tools have their own policies.
"""
from pathlib import Path
import sqlite3

BACKEND = "sqlite"


def connect(path):
    """Open an operational connection with the existing SQLite defaults."""
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    return connection


def connect_readonly(path, *, timeout):
    """Open an existing logbook for a read, without preparing its schema."""
    uri = Path(path).resolve().as_uri() + "?mode=ro"
    connection = sqlite3.connect(uri, uri=True, timeout=timeout)
    connection.row_factory = sqlite3.Row
    return connection


def select_rows(connection, statement, parameters=()):
    """Materialize a bounded, owned read as named fields, closing its DB-API cursor."""
    from contextlib import closing

    with closing(connection.cursor()) as cursor:
        cursor.execute(statement, parameters)
        names = tuple(column[0] for column in cursor.description)
        return [dict(zip(names, row)) for row in cursor.fetchall()]
