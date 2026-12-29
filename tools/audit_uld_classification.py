"""Count historical DG classifications in a local, authorized PAC database copy.

Read-only. Outputs aggregate counts, never AWB numbers, cargo parties or text
from NOTOC entries. A classification is evidence of a recorded marking, not
evidence that a consignment was ordinary or that its marking was correct.
"""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import shipments
from tools.cargo_capacity_baseline import read_backup
from uld_load import DG_CODES


def prevalence(database):
    breakdown = {
        key: defaultdict(lambda: dict(awbs=0, id8000=0, rmd=0, rmd_without_id8000=0,
                                     ecc_without_dg=0, other_dg=0, dg_groups=0, unreadable=0))
        for key in ("commodity", "origin", "current_station", "origin_region", "origin_commodity")
    }
    with read_backup(database) as con:
        for origin, station, commodity, handling, raw in con.execute(
                "SELECT origin,current_station,commodity,handling,data FROM cargo_shipments"):
            origin = origin or "Unknown"
            commodity = commodity or "Unknown"
            buckets = dict(commodity=commodity, origin=origin, current_station=station or "Unknown",
                           origin_region=shipments.region(origin, default="Unknown"),
                           origin_commodity=f"{origin} / {commodity}")
            counts = [breakdown[key][value] for key, value in buckets.items()]
            for row in counts:
                row["awbs"] += 1
            try:
                data = json.loads(raw or "{}")
                codes = set(json.loads(handling or "[]") or ()) | set(data.get("shc") or ())
                sources = [group for group in data.get("unit_details") or () if isinstance(group, dict)]
                entries = [group["dg_entry"] for group in sources if isinstance(group.get("dg_entry"), dict)]
                if isinstance(data.get("dg_entry"), dict):
                    entries.append(data["dg_entry"])
                for group in sources:
                    codes.update(group.get("shc") or ())
                    if isinstance(group.get("dg"), str):
                        codes.add(group["dg"])
                codes.update(entry.get("imp") for entry in entries if isinstance(entry.get("imp"), str))
            except (ValueError, TypeError, AttributeError):
                for row in counts:
                    row["unreadable"] += 1
                continue
            id8000 = any(entry.get("un") == "ID8000" for entry in entries)
            rmd = "RMD" in codes
            dg = bool(entries or codes & DG_CODES or data.get("dg"))
            for row in counts:
                row["id8000"] += id8000
                row["rmd"] += rmd
                row["rmd_without_id8000"] += rmd and not id8000
                row["ecc_without_dg"] += "ECC" in codes and not dg
                row["other_dg"] += dg and not (id8000 or rmd)
                row["dg_groups"] += len(entries)
    return breakdown


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path, help="Path to an authorized local PAC SQLite diagnostic copy.")
    args = parser.parse_args()
    print(json.dumps(prevalence(args.database), sort_keys=True, indent=2))
