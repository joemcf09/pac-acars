"""Audit terminal native cargo in a read-only PAC snapshot."""
from argparse import ArgumentParser
from collections import Counter, defaultdict
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import cargo_retention


def audit(db, now):
    counts, groups = Counter(), defaultdict(lambda: [0, 0, 0])
    detail_bytes, cursor = 0, ""
    with closing(sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)) as con:
        con.row_factory = sqlite3.Row
        con.execute("BEGIN")
        baseline = {key: con.execute(f"PRAGMA {key}").fetchone()[0] for key in (
            "page_count", "page_size", "freelist_count")}
        while True:
            rows, cursor = cargo_retention.inspect(con, now, after=cursor, limit=256)
            if not rows:
                break
            for _, reason, summary, bytes_read in rows:
                counts[reason] += 1
                if summary:
                    detail_bytes += bytes_read
                    identity = "|".join(str(part) for part in summary[:7])
                    values = groups[identity]
                    values[0] += 1
                    values[1] += summary[9]
                    values[2] += summary[11]
    return dict(read_only=True, as_of=now, reasons=counts, estimated_shipment_json_bytes=detail_bytes,
                sqlite=baseline, aggregate_columns=["count", "pounds", "foregone_cents"], aggregates=groups)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("--at", type=float, default=time.time())
    args = parser.parse_args()
    print(json.dumps(audit(args.database, args.at), indent=2))
