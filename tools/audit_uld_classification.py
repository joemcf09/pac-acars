"""Count historical DG classifications in a local, authorized PAC database copy.

Read-only. Outputs aggregate counts, never AWB numbers, cargo parties or text
from NOTOC entries. A classification is evidence of a recorded marking, not
evidence that a consignment was ordinary or that its marking was correct.
A legacy-template candidate still needs independent provenance evidence.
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


PARCEL_LABELS = {"E-commerce parcels", "E-commerce parcels in containers"}


def prevalence(database, *, waiting_only=False):
    breakdown = {
        key: defaultdict(lambda: dict(awbs=0, id8000=0, rmd=0, rmd_without_id8000=0,
                                     ecc_without_dg=0, other_dg=0, dg_groups=0, unreadable=0,
                                     unverified_classification=0, external_custody=0, legacy_template_candidate=0))
        for key in ("commodity", "origin", "current_station", "origin_region", "origin_commodity")
    }
    with read_backup(database) as con:
        query = """SELECT origin,current_station,commodity,handling,data,booking_key,status,reserved_booking_key,claimed_by
                   FROM cargo_shipments"""
        if waiting_only:
            query += " WHERE status IN ('AT_STATION','HELD_AT_STATION') AND reserved_booking_key IS NULL"
        for origin, station, commodity, handling, raw, booking_key, status, reserved, claimed in con.execute(query):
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
            unknown = "Other" in codes or (not entries and bool(codes & (DG_CODES | {"ELI", "ELM"})))
            external = ((booking_key or "").startswith(("INTERLINE:", "ACMI:"))
                        or bool(data.get("interline") or data.get("acmi")))
            native = (booking_key or "").startswith("ORDER:") and data.get("order") is True
            packages = (data.get("packaging_state"), *(group.get("packaging_state") for group in sources))
            verified_packaging = all(state in (None, "repackable") for state in packages)
            candidate = (native and verified_packaging and not (external or reserved or claimed or unknown)
                         and status in ("AT_STATION", "HELD_AT_STATION")
                         and (commodity in PARCEL_LABELS or data.get("contents") in PARCEL_LABELS)
                         and (codes & {"ECC", "RMD"}) == {"ECC", "RMD"} and bool(sources)
                         and len(entries) == len(sources) and all(entry.get("un") == "ID8000" for entry in entries))
            for row in counts:
                row["id8000"] += id8000
                row["rmd"] += rmd
                row["rmd_without_id8000"] += rmd and not id8000
                row["ecc_without_dg"] += "ECC" in codes and not (dg or unknown)
                row["other_dg"] += dg and not (id8000 or rmd)
                row["dg_groups"] += len(entries)
                row["unverified_classification"] += unknown
                row["external_custody"] += external
                row["legacy_template_candidate"] += candidate
    return breakdown


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path, help="Path to an authorized local PAC SQLite diagnostic copy.")
    parser.add_argument("--waiting-only", action="store_true", help="Limit the report to waiting, unreserved freight.")
    args = parser.parse_args()
    print(json.dumps(prevalence(args.database, waiting_only=args.waiting_only), sort_keys=True, indent=2))
