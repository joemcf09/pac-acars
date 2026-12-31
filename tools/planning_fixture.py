"""Start an isolated PAC Planning API installation with synthetic planning records.

Use a fresh data directory. The operator sets up the local Staff account, enables
the API and creates a key through the normal Staff workspace.
"""

import argparse
from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import shutil
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def initialize(directory):
    directory.mkdir(parents=True, exist_ok=True)
    if any(directory.iterdir()):
        raise SystemExit("Choose an empty directory for the synthetic PAC installation.")
    shutil.copyfile(ROOT / "data/runways.json", directory / "runways.json")
    os.environ.update(PAC_DATA_DIR=str(directory), PAC_STAGING="1", PAC_PUBLIC="0",
                      PAC_PLANNING_ALLOW_LOCAL_HTTP="1")
    import app as A

    return A


def seed(A, *, tails=12, routes=None, flights=40, cargo=120, services=6):
    import airspace_policy
    import airspace_reference
    import schedule_calendar
    import schedules

    now = time.time()
    today = datetime.now(timezone.utc).date()
    A.save_json(A.SETTINGS_PATH, {**A.settings(), "va_name": "Synthetic Planning Fixture", "conflict_zones_enabled": True})
    lanes = [("KCVG", "KLAX"), ("KLAX", "KCVG"), ("KCVG", "KORD"), ("KORD", "KCVG"), ("KCVG", "KMIA"), ("KMIA", "KCVG")]
    if routes is not None:
        examples = tuple(A.ROUTES.values())
        A.ROUTES.clear()
        for idx in range(routes):
            code = f"PAC{10000 + idx}"
            A.ROUTES[code] = {**examples[idx % len(examples)], "id": code}
    with closing(A.db()) as con, con:
        con.execute("UPDATE mx_control SET enabled=1")
        con.execute("UPDATE soc_operating_mode SET mode='soc'")
        con.executemany("INSERT INTO airframes(reg,type,location,status,hours,cycles) VALUES (?,'B738F','KCVG',?,?,?)",
                        [(f"NFX{idx:04d}", "Maintenance" if idx % 29 == 0 else "Available", idx * 9, idx * 2)
                         for idx in range(tails)])
        zone_map = schedules.zone_map(con)
        divisions = {item["name"] for item in A.DIVISIONS}
        for idx in range(services):
            basic = idx % 2 == 0
            key = f"fixture-service-{idx:04d}"
            origin, destination = lanes[idx % len(lanes)]
            start = (today - timedelta(days=28)).isoformat()
            linked = {"scheduling_model": "basic" if basic else "advanced", "start": start,
                      "end": None, "validity": "indefinite", "namespace": "FIX", "name": f"Fixture service {idx}", "basis": "utc",
                      "numbers": {"basic": 6000 + idx} if basic else {"0": 6000 + idx, "2": 6500 + idx},
                      "category": "Scheduled", "group": "Synthetic network",
                      "legs": [{"origin": origin, "destination": destination, "route": "", "turn": 0,
                                "types": ["B738F"], "divisions": [], "departure": "" if basic else "19:00",
                                "offset": 0, "block": 150}]}
            linked = schedule_calendar.definition(linked, A.AIRPORTS, A.ROUTES, A.FLEET, divisions)
            release = {"zones": {code: zone_map.get(code) for code in (origin, destination)}, "eligible": [["B738F"]]}
            con.execute("INSERT INTO soc_service VALUES (?,1,NULL,?,'fixture')", (key, int(now)))
            con.execute("""INSERT INTO soc_revision VALUES (?,?,?,'','published',?,?,'fixture',?,'fixture')""",
                        (key, 1, start, json.dumps(linked), json.dumps(release), int(now)))
        rotation = {"name": "Fixture out and back", "start": today.isoformat(),
                    "end": (today+timedelta(days=30)).isoformat(), "weekdays": [0, 2], "status": "published",
                    "aircraft": "B738F", "asset": None, "tail": "", "legs": [{"service": f"fixture-service-{i:04d}", "leg": 1, "offset": 0,
                                                 "turn": 0 if not i else 40, "stop": "commercial"} for i in (0, 1)]}
        con.execute("INSERT INTO soc_rotation VALUES('fixture-rotation',1,?,'fixture',?)", (json.dumps(rotation), int(now)))
        library = airspace_reference.library(A.RESOURCE_DATA, A.RESOURCE_DATA, {})
        shape = next(row for row in library.values() if row["kind"] == "country" and row.get("geometry")
                     and len(json.dumps(row["geometry"])) < 8000)
        zone = airspace_policy.validate({"name": "Synthetic advisory", "level": "caution",
            "boundaries": [shape["id"]]}, library, now=now)
        airspace_policy.append(con, dict(zone, id="fixture-zone"), "published", "fixture", "fixture")
        con.execute("INSERT INTO soc_number_block(namespace,first,last,reserved,parity,customer,label) VALUES ('FIX',6000,6999,0,'any','','Synthetic services')")
        con.executemany("""INSERT INTO pireps(filed_at,aircraft,dep,arr,block_min,payload_lbs,fuel_used_lbs,
            demo,review_status,category,revenue,cost) VALUES (?,'B738F',?,?,150,4000,10000,0,'Accepted','Scheduled',2000,1000)""",
            [(now - 900 - idx % 130 * 86400, *lanes[idx % len(lanes)]) for idx in range(flights)])
        con.executemany("""INSERT INTO otto_flights(id,actor,request_key,network,source_id,flight_number,asset_id,
            registration,aircraft,dep,arr,committed_at,out_at,in_at,block_min,flight_min,distance_nm,payload_lbs,
            fuel_used_lbs,status,completed_at,detail,revenue,cost)
            VALUES (?,'fixture',?,'soc',?,?,'fixture-asset','NFX0000','B738F',?,?,?,?,?,150,140,950,4000,10000,
            'Completed',?,'{}',2000,1000)""",
            [(f"fx-otto-{idx}", f"fx-otto-{idx}", f"fx-sector-{idx}", f"FIX{10000+idx}",
              *lanes[idx % len(lanes)], now-3600, now-2700, now-1200, now-900-idx%130*86400) for idx in range(flights)])
        con.executemany("""INSERT INTO cargo_shipments(id,awb,booking_key,source_awb,origin,destination,current_station,status,
            shipper,consignee,commodity,pieces,gross_weight_lbs,handling,data,created_at,updated_at)
            VALUES (?,?,?,?,?,?,?,'DELIVERED','Synthetic shipper','Synthetic consignee','Fixture freight',1,450,'{}','{}',?,?)""",
            [(f"fx-cargo-{idx}", f"fx-awb-{idx}", f"fx-order-{idx}", f"fx-source-{idx}", *lanes[idx % len(lanes)],
              lanes[idx % len(lanes)][1], now-3600-idx%130*86400, now-1800-idx%130*86400) for idx in range(cargo)])
        con.executemany("""INSERT INTO cargo_movements(shipment_id,event_key,event_type,event_time,from_station,to_station,status,details)
            VALUES (?,?,'FLIGHT_ARRIVAL',?,?,?,'DELIVERED',?)""",
            [(f"fx-cargo-{idx}", f"OTTO:fx-otto-{idx%flights}:arrival:fx-cargo-{idx}", now-1800-idx%130*86400,
              *lanes[idx % len(lanes)], json.dumps({"otto_id": f"fx-otto-{idx%flights}"})) for idx in range(cargo)])
    return now


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", required=True, type=Path)
    parser.add_argument("--port", type=int, default=5058)
    args = parser.parse_args()
    A = initialize(args.data_dir.resolve())
    seed(A)
    A.app.run(host="127.0.0.1", port=args.port, use_reloader=False)


if __name__ == "__main__":
    main()
