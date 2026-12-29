"""Report aggregate PIREP storage on an authorized isolated logbook."""

from argparse import ArgumentParser
from collections import Counter
from contextlib import closing
import json
from pathlib import Path
from statistics import mean, median
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pirep_telemetry import members, unpack
from tools.pac_db_inventory import identifier, readonly

COLUMNS = {
    "identification": "id filed_at pilot_id flight_number registration airframe asset_id source",
    "operations": "mission_id mission_title category aircraft dep arr planned_arr block_min flight_min "
                  "distance_nm fuel_used_lbs payload_lbs status relief_event_id",
    "financial": "revenue cost profit",
    "cargo": "booking_key",
    "scoring": "landing_rate landing_g score grade points bonus_points",
    "review": "demo remarks review_status review_note reviewed_at flags",
}
COMPONENTS = {
    "identification": "v aircraft_name pilot_rank heritage",
    "operations": "oooi ofp trip_burn_lbs planned_trip_lbs target_block_min max_alt flight_configuration "
                  "online time_checks engine_review soc soc_basic occ_flight urgent job manual route",
    "financial": "economics pay",
    "cargo": "dispatch cargo_manifest_exclusions cargo_settlement loaded_lbs mission_payload_lbs payload_room_lbs",
    "scoring": "breakdown bounces bonuses base_points checkride type_checkride training landing_weight_lbs "
               "mlw_lbs landing landing_analysis takeoff_analysis debrief load_factors",
    "review": "messages integrity conflict reviewed_by",
    "telemetry": "track profile timeline events",
}
GROUPS = {key: group for group, names in COMPONENTS.items() for key in names.split()}


def distribution(values):
    return {"average_bytes": round(mean(values), 1), "median_bytes": median(values), "max_bytes": max(values)} if values else {}


def inspect(con):
    columns = {row[1] for row in con.execute("PRAGMA table_info(pireps)")}
    if not {"id", "detail", "review_status", "status", "demo"} <= columns:
        raise ValueError("Expected a PAC PIREP schema")
    tables = {r[0] for r in con.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
    if "diagnostic_snapshot" in tables:
        raise ValueError("Sanitized archives exclude the original telemetry sizes")
    field_bytes, component_bytes, category_bytes = Counter(), Counter(), Counter()
    row_sizes, completed = [], []
    unclassified = 0
    has_telemetry = "pirep_telemetry" in tables
    known = {name: label for label, names in COLUMNS.items() for name in names.split()}
    fields = sorted(columns - {"detail"})
    lengths = ",".join(f"COALESCE(length(CAST(p.{identifier(name)} AS BLOB)),0)" for name in fields)
    join = "LEFT JOIN pirep_telemetry t ON t.pirep_id=p.id" if has_telemetry else ""
    recorder = ",t.version,t.encoding,t.raw_bytes,t.digest,t.payload" if has_telemetry else ""
    encoded_total = 0
    for row in con.execute(f"""SELECT p.detail AS detail,p.demo=0 AND p.review_status='Accepted' AND
            p.status IN ('Delivered','Delivered late','Diverted') AS completed,{lengths}{recorder}
            FROM pireps p {join}"""):
        detail = row["detail"] or ""
        raw_size = len(detail.encode("utf-8")) if isinstance(detail, str) else len(detail)
        row_size = raw_size
        for key, size in zip(fields, row[2:2 + len(fields)]):
            field_bytes[key] += size
            category_bytes[known.get(key, "other")] += size
            row_size += size
        field_bytes["detail"] += raw_size
        try:
            values = members(detail) if detail else {}
        except (TypeError, ValueError, RecursionError):
            unclassified += 1
            category_bytes["other"] += raw_size
            values = {}
        if has_telemetry and row["version"] is not None:
            separate = unpack(row)
            row_size += len(separate.encode("utf-8"))
            encoded_total += len(row["payload"])
            values |= members(separate)
        for key, value in values.items():
            size = len(value.encode("utf-8"))
            component_bytes[key if key in GROUPS else "(other JSON members)"] += size
            category_bytes[GROUPS.get(key, "other")] += size
        row_sizes.append(row_size)
        if row["completed"]:
            completed.append(row_size)
    names = sorted(name for name in tables if name in ("pireps", "pirep_telemetry"))
    try:
        active = dict(con.execute("SELECT name,SUM(pgsize) FROM dbstat GROUP BY name").fetchall())
    except sqlite3.OperationalError:
        active = {}
    page = con.execute("PRAGMA page_size").fetchone()[0]
    return {
        "pireps": len(row_sizes), "completed_pireps": len(completed), "unclassified_detail_rows": unclassified,
        "logical_pirep": distribution(row_sizes), "logical_completed": distribution(completed),
        "logical_bytes_per_1000_completed": round(mean(completed) * 1000) if completed else None,
        "field_bytes": dict(field_bytes.most_common()), "component_value_bytes": dict(component_bytes.most_common()),
        "category_value_bytes": dict(category_bytes.most_common()),
        "track_bytes": component_bytes["track"], "compressed_telemetry_bytes": encoded_total,
        "active_object_bytes": {name: active.get(name) for name in names},
        "allocated_bytes": page * con.execute("PRAGMA page_count").fetchone()[0],
        "freelist_bytes": page * con.execute("PRAGMA freelist_count").fetchone()[0],
    }


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    args = parser.parse_args()
    snapshot = args.snapshot.resolve(strict=True)
    with closing(readonly(snapshot)) as con:
        con.execute("BEGIN")
        result = inspect(con)
    wal = snapshot.with_name(snapshot.name + "-wal")
    result["wal_bytes"] = wal.stat().st_size if wal.exists() else 0
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
