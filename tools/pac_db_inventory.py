"""Measure an authorized offline PAC snapshot without opening it for writing."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3

DATABASES = ("logbook.db", "problem_reports.sqlite3", "usage.db")


def identifier(name):
    return '"' + name.replace('"', '""') + '"'


def readonly(path):
    con = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA query_only=ON")
    return con


def inspect(path):
    with closing(readonly(path)) as con, con:
        con.execute("BEGIN")
        page_size = con.execute("PRAGMA page_size").fetchone()[0]
        page_count = con.execute("PRAGMA page_count").fetchone()[0]
        free_pages = con.execute("PRAGMA freelist_count").fetchone()[0]
        journal = con.execute("PRAGMA journal_mode").fetchone()[0]
        try:
            sizes = dict(con.execute("SELECT name, SUM(pgsize) FROM dbstat GROUP BY name").fetchall())
        except sqlite3.OperationalError as exc:
            if "no such table: dbstat" not in str(exc):
                raise
            sizes = None
        tables = {}
        for name, in con.execute("SELECT name FROM sqlite_schema WHERE type='table' ORDER BY name"):
            table = identifier(name)
            indexes = [
                {"name": row["name"], "bytes": sizes.get(row["name"], 0) if sizes is not None else None,
                 "unique": bool(row["unique"]), "origin": row["origin"], "partial": bool(row["partial"]),
                 "columns": [value["name"] for value in con.execute(
                     "PRAGMA index_xinfo(" + identifier(row["name"]) + ")") if value["key"]]}
                for row in con.execute("PRAGMA index_list(" + table + ")")
            ]
            tables[name] = {
                "rows": con.execute("SELECT COUNT(*) FROM " + table).fetchone()[0],
                "bytes": sizes.get(name, 0) if sizes is not None else None,
                "index_bytes": sum(idx["bytes"] for idx in indexes) if sizes is not None else None,
                "indexes": indexes,
                "foreign_keys": [dict(row) for row in con.execute("PRAGMA foreign_key_list(" + table + ")")],
            }
    return {
        "file_bytes": path.stat().st_size,
        "wal_bytes": sidecar_bytes(path, "-wal"),
        "rollback_journal_bytes": sidecar_bytes(path, "-journal"),
        "journal_mode": journal, "page_size": page_size, "page_count": page_count,
        "free_bytes": free_pages * page_size, "dbstat_available": sizes is not None, "tables": tables,
    }


def sidecar_bytes(path, suffix):
    try:
        return path.with_name(path.name + suffix).stat().st_size
    except FileNotFoundError:
        return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path, help="Directory containing a quiescent SQLite backup")
    args = parser.parse_args()
    if not args.snapshot.is_dir():
        parser.error("snapshot directory does not exist")
    inventory = {name: inspect(args.snapshot / name) for name in DATABASES if (args.snapshot / name).is_file()}
    if not inventory:
        parser.error("no known PAC databases found in the snapshot")
    print(json.dumps({"databases": inventory, "missing": sorted(set(DATABASES) - inventory.keys())}, indent=2))


if __name__ == "__main__":
    main()
