#!/usr/bin/env python3
"""Audit every AWB in an authorized sanitized SQLite backup without writing to it."""

import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import cargo_reconciliation
from cargo_integrity import timestamp

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("--captured-at", type=timestamp, required=True)
    parser.add_argument("--json", type=Path, required=True)
    parser.add_argument("--csv", type=Path, required=True)
    args = parser.parse_args()
    if args.csv.resolve() == args.json.resolve():
        parser.error("Choose distinct CSV and JSON output paths.")
    for output in (args.csv, args.json):
        if output.exists():
            parser.error(f"Choose a new output path. {output} already exists.")
    uri = args.snapshot.resolve(strict=True).as_uri() + "?mode=ro"
    try:
        with closing(sqlite3.connect(uri, uri=True)) as con, con:
            con.row_factory = sqlite3.Row
            con.execute("PRAGMA query_only=ON")
            con.execute("PRAGMA trusted_schema=OFF")
            con.execute("BEGIN")
            diagnostic = cargo_reconciliation.diagnostic_evidence(con, cargo_reconciliation.tables_in(con))
            report = cargo_reconciliation.inspect(con, args.captured_at)
            report["summary"].update(diagnostic)
    except ValueError as error:
        parser.exit(2, f"{error}\n")
    report["summary"]["completed_at"] = time.time()
    with args.json.open("x", encoding="utf-8") as target:
        json.dump(report, target, indent=2, ensure_ascii=False)
    with args.csv.open("x", newline="", encoding="utf-8") as target:
        cargo_reconciliation.write_csv(target, (row for row in report["rows"] if row["findings"]))
    print(json.dumps(report["summary"], indent=2))


if __name__ == "__main__":
    main()
