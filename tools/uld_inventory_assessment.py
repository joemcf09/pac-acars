"""Export ULD-01C restrictions from an authorized SQLite snapshot without writes."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cargo_integrity_api import classification_rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("--station", type=str.upper)
    args = parser.parse_args()
    if args.station and not re.fullmatch("[A-Z0-9]{4}", args.station):
        parser.error("station must be a four-character airport code")
    if not args.snapshot.is_file():
        parser.error("provide an existing, consistent SQLite snapshot")
    with closing(sqlite3.connect(args.snapshot.resolve().as_uri() + "?mode=ro", uri=True)) as con:
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA query_only=ON")
        con.execute("BEGIN")
        for row in classification_rows(con, args.station):
            print(json.dumps(row, ensure_ascii=False))


if __name__ == "__main__":
    main()
