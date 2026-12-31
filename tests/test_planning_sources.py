"""Acceptance of Planning API source projections independent of their wire format."""

from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def operational_state(con):
    return {name: tuple(map(tuple, con.execute('SELECT * FROM "' + name.replace('"', '""') + '"')))
            for (name,) in con.execute("""SELECT name FROM sqlite_master WHERE type='table'
                AND name NOT LIKE 'sqlite_%' AND name NOT LIKE 'planning_api_%' ORDER BY name""")}


def test_all_projections_keep_operational_state():
    import app as A
    import planning_data
    import planning_history
    from planning_snapshots import read_transaction

    now = time.time()
    with closing(A.db()) as con, con:
        con.execute("INSERT INTO airframes(reg,type,location,status) VALUES('NPLANN','B738F','KCVG','Booked')")
        con.execute("INSERT INTO airframes(reg,type,location,status) VALUES('NPLMX','B738F','KORD','Maintenance')")
        con.execute("UPDATE mx_control SET enabled=1")
        con.execute("UPDATE soc_operating_mode SET mode='soc'")
        for service, model in (("synthetic-basic", "basic"), ("synthetic-advanced", "advanced")):
            terms = {"scheduling_model": model, "namespace": "PAC", "name": service, "group": "Synthetic corridor",
                     "category": "Scheduled", "basis": "utc", "start": "2020-01-01", "end": None,
                     "legs": [{"origin": "KCVG", "destination": "KLAX", "route": "PAC1001", "block": 265,
                               "divisions": ["PAC Feeder"], "types": ["B738F"], "turn": 0, "offset": 0,
                               "departure": "22:00" if model == "advanced" else ""}],
                     "numbers": {"0": 123} if model == "advanced" else {"basic": 456}}
            con.execute("INSERT INTO soc_service VALUES(?,1,NULL,?,'SYNTHETIC')", (service, int(now)))
            con.execute("""INSERT INTO soc_revision VALUES
                (?,1,'2020-01-01','','published',?,?,'SYNTHETIC',?,'fixture')""",
                (service, json.dumps(terms), json.dumps({"eligible": [["B738F"]], "zones": {"KCVG": "America/New_York"}}),
                 int(now)))
        seed_history(con, now)
    with closing(A.db()) as con:
        before = operational_state(con)

    def take(con, check):
        for sql in ("UPDATE airframes SET status='Available'", "CREATE TABLE impossible(id INTEGER)"):
            try:
                con.execute(sql)
            except sqlite3.OperationalError as exc:
                assert exc.sqlite_errorcode == sqlite3.SQLITE_READONLY
            else:
                raise AssertionError("The planning connection allowed a business-data write.")
        cfg = con.execute("SELECT installation_id FROM planning_api_config").fetchone()
        source = planning_data.Source(con, vars(A), now, (now-3600, now+1), cfg["installation_id"])
        docs = {method: list(getattr(source, method)()) for method in (
            "organization", "airports", "stations", "fleet_types", "subfleets", "airframes", "routes",
            "schedules", "schedule_groups", "rotations", "flight_number_policy", "economics", "maintenance", "airspace")}
        check()
        return docs, list(planning_history.cargo(con, now-3600, now+1)), list(planning_history.operations(con, now-3600, now+1))

    docs, cargo, operations = read_transaction(A.DB_PATH, [A.SETTINGS_PATH, A.FLEET_CUSTOM_PATH], take)
    with closing(A.db()) as con:
        assert before == operational_state(con)
    frames = {item["registration"]: item for item in docs["airframes"]}
    assert frames["NPLANN"]["availability"] == "reserved"
    assert frames["NPLANN"]["observed_position"] == "unknown"
    assert frames["NPLMX"]["maintenance_state"] == "maintenance"
    assert set(frames["NPLANN"]) & {"note", "last_pilot", "booking", "reserved_by"} == set()
    assert any(row["airframe_id"] == frames["NPLMX"]["id"] and row["checks"] for row in docs["maintenance"])
    assert any(row["airport_id"] == "KCVG" and row["hub_classification"] == "founding" for row in docs["stations"])
    assert any(row["id"] == "PAC1001" and not row["active"] for row in docs["routes"])
    assert any(row["legacy_route_id"] == "PAC1001" and row["active"] for row in docs["routes"])
    basic, advanced = [next(row for row in docs["schedules"] if row["operating_model"] == model)
                       for model in ("basic", "advanced")]
    assert basic["flight_number"] == 456 and basic["sectors"][0]["departure_clock"] is None
    assert advanced["sectors"][0]["departure_clock"] == "22:00" and advanced["weekday_flight_numbers"] == [
        {"weekday": 0, "number": 123}]
    lane = next(row for row in operations if row["origin"] == "KCVG" and row["destination"] == "KLAX")
    assert lane["human_count"] == lane["otto_count"] == 1 and lane["completed_count"] == 2
    assert sum(row["shipment_count"] for row in cargo if row["measure"] == "delivered_shipment_records") == 1
    assert sum(row["shipment_count"] for row in cargo if row["measure"] == "sector_shipment_movements") == 2


def seed_history(con, now):
    human = con.execute("""INSERT INTO pireps(filed_at,aircraft,dep,arr,block_min,payload_lbs,
        fuel_used_lbs,demo,review_status,category) VALUES (?,'B738F','KCVG','KLAX',233,1100,15000,0,'Accepted','Scheduled')""",
                        (now-300,)).lastrowid
    con.execute("""INSERT INTO otto_flights(id,actor,request_key,network,source_id,flight_number,asset_id,
        registration,aircraft,dep,arr,committed_at,out_at,in_at,block_min,flight_min,distance_nm,payload_lbs,
        fuel_used_lbs,status,completed_at,detail)
        VALUES ('fixture-otto','SYNTHETIC','fixture','soc','fixture-sector','PAC9898','extra-asset','F-TEST',
        'B738F','KCVG','KLAX',?,?,?,?,200,1800,900,13000,'Completed',?,'{}')""",
                (now-900, now-800, now-250, 220, now-200))
    con.execute("""INSERT INTO cargo_shipments(id,awb,booking_key,source_awb,origin,destination,current_station,
        status,shipper,consignee,commodity,pieces,gross_weight_lbs,handling,data,created_at,updated_at)
        VALUES ('fixture-shipment','synthetic-awb','fixture-order','fixture-awb','KCVG','KLAX','KLAX','DELIVERED',
        'TEST SHIPPER','TEST CONSIGNEE','SYNTHETIC',1,500,'{}','{}',?,?)""", (now-600, now-200))
    con.executemany("""INSERT INTO cargo_movements(shipment_id,event_key,event_type,event_time,
        from_station,to_station,pirep_id,status,details) VALUES ('fixture-shipment',?,'FLIGHT_ARRIVAL',?,?,?,?,?,?)""",
                    [("human-synthetic-arrival", now-300, "KCVG", "KORD", human, "AT_STATION", "{}"),
                     ("OTTO:fixture-otto:arrival:fixture-shipment", now-200, "KORD", "KLAX", None, "DELIVERED",
                      json.dumps({"otto_id": "fixture-otto"}))])
