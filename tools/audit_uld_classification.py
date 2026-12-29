"""Count historical DG classifications in a local, authorized PAC database copy.

Read-only. Outputs aggregate counts, never AWB numbers, cargo parties or text
from NOTOC entries. A classification is evidence of a recorded marking, not
evidence that a consignment was ordinary or that its marking was correct.
"""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import shipments


def prevalence(database):
    breakdown = {key: defaultdict(lambda: dict(awbs=0, id8000=0, rmd=0, rmd_without_id8000=0, dg_groups=0))
                 for key in ("commodity", "origin", "current_station", "origin_region", "origin_commodity")}
    with sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True) as con:
        for origin, station, commodity, handling, raw in con.execute(
                "SELECT origin,current_station,commodity,handling,data FROM cargo_shipments"):
            try:
                data = json.loads(raw or "{}")
                codes = set(json.loads(handling or "[]") or ()) | set(data.get("shc") or ())
            except (ValueError, TypeError, AttributeError):
                continue
            sources = [group for group in data.get("unit_details") or () if isinstance(group, dict)]
            entries = [group["dg_entry"] for group in sources if isinstance(group.get("dg_entry"), dict)]
            if isinstance(data.get("dg_entry"), dict):
                entries.append(data["dg_entry"])
            id8000 = any(entry.get("un") == "ID8000" for entry in entries)
            codes.update(code for group in sources for code in (group.get("shc") or ()))
            rmd = ("RMD" in codes or any(group.get("dg") == "RMD" for group in sources)
                   or any(entry.get("imp") == "RMD" for entry in entries))
            origin = origin or "Unknown"
            for key, value in dict(commodity=commodity or "Unknown", origin=origin, current_station=station or "Unknown",
                                   origin_region=shipments.region(origin, default="Unknown"),
                                   origin_commodity=f"{origin} / {commodity or 'Unknown'}").items():
                counts = breakdown[key][value]
                counts["awbs"] += 1
                counts["id8000"] += id8000
                counts["rmd"] += rmd
                counts["rmd_without_id8000"] += rmd and not id8000
                counts["dg_groups"] += len(entries)
    return breakdown


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path, help="Path to an authorized local PAC SQLite diagnostic copy.")
    args = parser.parse_args()
    print(json.dumps(prevalence(args.database), sort_keys=True, indent=2))
