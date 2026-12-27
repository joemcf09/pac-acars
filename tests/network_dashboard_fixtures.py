"""Disposable synthetic network dashboard records for API and browser tests."""
import json


def otto(con, ident, now, *, status="Completed", mode="commercial", weight=4250, block=171,
         dep="KCVG", arr="KMIA", tail="N-OTTO", asset=None, expedited=False, revenue=500, cost=200):
    con.execute("""INSERT INTO otto_flights
        (id,actor,request_key,network,source_id,flight_number,asset_id,registration,aircraft,dep,arr,
         committed_at,out_at,in_at,block_min,flight_min,distance_nm,payload_lbs,fuel_used_lbs,status,
         completed_at,expedited_at,loading_mode,revenue,cost,detail,settlement)
        VALUES (?,'PAC0001',?,'legacy',?,?,?,?,'B738F',?,?,?,?,?,?,?,?,?,5000,?,?,?,?,?,?,'{}',?)""",
        (ident, ident, ident, f"TST{ident}", asset or ident, tail, dep, arr, now-3600, now-3000,
         now, block, block-25, 870, weight, status, now if status == "Completed" else None,
         now-100 if expedited else None, mode, revenue if status == "Completed" else None,
         cost if status == "Completed" else None, "{}" if status == "Completed" else None))


def shipment(con, ident, now, status, *, station="KCVG", weight=500, deadline=None, interline=False, reserved=None):
    key = ("INTERLINE:" if interline else "FIXTURE:") + ident
    con.execute("""INSERT INTO cargo_shipments
        (id,awb,booking_key,source_awb,origin,destination,current_station,status,shipper,consignee,commodity,
         pieces,gross_weight_lbs,handling,data,created_at,updated_at,reserved_booking_key)
        VALUES (?,?,?,?,'KCVG','KMIA',?,?,'Fixture','Fixture','Freight',2,?,'[]',?,?,?,?)""",
        (ident, "AWB-" + ident, key, ident, station, status, weight, json.dumps({"deadline": deadline}),
         now-3600, now, reserved))


def movement(con, ident, key, now, status, *, pirep=None, event="FLIGHT_ARRIVAL"):
    con.execute("""INSERT INTO cargo_movements
        (shipment_id,event_key,event_type,event_time,from_station,to_station,pirep_id,status,details)
        VALUES (?,?,?,?,'KCVG','KMIA',?,?,'{}')""", (ident, key, event, now, pirep, status))
