#!/usr/bin/env python3
"""Inventory schema and allocated SQLite pages in an authorized offline backup."""

import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3


# Include related operational and accounting tables even where custody is an application-level join.
FAMILIES = ("cargo_", "bridge_", "interline_", "otto_", "soc_", "acmi_", "legacy_partner", "airframes",
            "pireps", "pirep_", "manual_pirep_", "bookings", "acars_checkpoint", "wallet", "treasury",
            "staff_role", "flight_effect", "operational_programme", "relief_", "company_ledger")
RELATED = {"runtime_state", "settings", "settings_history", "pilot_prefs", "pilot_state", "sqlite_sequence", "jobs"}


def identifier(name):
    return '"' + name.replace('"', '""') + '"'


def inspect(con, include_all=False):
    objects = [dict(row) for row in con.execute("""
        SELECT type,name,tbl_name AS owner,sql FROM sqlite_schema ORDER BY owner,type,name""")]
    included = {row["name"] for row in objects if row["type"] in ("table", "view")
                and (include_all or row["name"].startswith(FAMILIES) or row["name"] in RELATED)}
    # Include formal foreign-key endpoints, including references from outside the cargo families.
    dependencies = {row["name"]: [dict(fk) for fk in con.execute(f"PRAGMA foreign_key_list({identifier(row['name'])})")]
                    for row in objects if row["type"] == "table"}
    edges = [(table, relation["table"]) for table, relations in dependencies.items() for relation in relations]
    while True:
        related = {name for edge in edges if included.intersection(edge) for name in edge}
        if related <= included:
            break
        included.update(related)
    try:
        pages = {row[0]: [row[1], row[2], row[3]] for row in con.execute("""
            SELECT name,COUNT(*),SUM(pgsize),SUM(ncell) FILTER(WHERE pagetype='leaf')
            FROM dbstat GROUP BY name""")}
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc):
            raise
        pages = None
    inventory = []
    for obj in objects:
        if obj["name"] not in included and obj["owner"] not in included:
            continue
        name, kind = obj["name"], obj["type"]
        if pages is not None:
            obj["pages"], obj["allocated_bytes"], obj["leaf_cells"] = pages.get(name, [0, 0, 0])
        reference = identifier(name)
        if kind in ("table", "view"):
            obj["columns"] = [dict(col) for col in con.execute(f"PRAGMA table_xinfo({reference})")]
        if kind == "table":
            obj["record_count"] = con.execute(f"SELECT COUNT(*) FROM {reference}").fetchone()[0]
            obj["foreign_keys"] = dependencies[name]
        if kind == "index":
            obj["columns"] = [dict(col) for col in con.execute(f"PRAGMA index_xinfo({reference})")]
        inventory.append(obj)
    return {"page_size": con.execute("PRAGMA page_size").fetchone()[0],
            "page_count": con.execute("PRAGMA page_count").fetchone()[0],
            "free_pages": con.execute("PRAGMA freelist_count").fetchone()[0],
            "sqlite_version": sqlite3.sqlite_version, "dbstat_available": pages is not None,
            "scope": "all" if include_all else "cargo and connected operational, finance and audit families",
            "objects": inventory}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("--all", action="store_true", help="Include every SQLite schema object")
    args = parser.parse_args()
    with closing(sqlite3.connect(args.database.resolve(strict=True).as_uri() + "?mode=ro", uri=True)) as con:
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA query_only=ON")
        con.execute("BEGIN")
        result = inspect(con, args.all)
    # One line per object keeps the catalog searchable and makes schema diffs readable.
    objects = result.pop("objects")
    header = json.dumps(result, ensure_ascii=False)[:-1]
    print(header + ',\n"objects": [')
    print(",\n".join(json.dumps(obj, ensure_ascii=False) for obj in objects))
    print("]}")


if __name__ == "__main__":
    main()
