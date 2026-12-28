"""Deterministic PAC load shapes for the PAC-OPT-01 benchmark."""
from contextlib import closing
import json
import random

DAY = 86400
EPOCH = 1819368000  # Fixed UTC reporting cutoff.
SEED = 24301
SCENARIOS = {"normal": (20000, 5000, 5, 10), "growth": (100000, 25000, 10, 25),
             "stress": (250000, 100000, 20, 50)}


def seed(app, count, awbs):
    rng = random.Random(SEED)
    routes = sorted({(r["origin"]["icao"], r["destination"]["icao"]) for r in app.ROUTES.values()})
    pilots = [f"PAC{i+1000}" for i in range(64)]
    # Several bounded recorder shapes avoid identical blobs while keeping dataset generation repeatable.
    tracks = [json.dumps({"track": [[38.0 + i / 100, -84.0 + j / 100, 25000, 400 + j]
                                   for j in range(60 + i)]}) for i in range(64)]
    with closing(app.db()) as con, con:
        con.executemany("INSERT INTO pilots(id,name,status,checkride) VALUES (?,?,'Active','Passed')",
                        [(pid, "Synthetic " + pid) for pid in pilots])
        con.executemany("""INSERT INTO pireps
            (filed_at,flight_number,pilot_id,dep,arr,demo,review_status,status,block_min,payload_lbs,
             distance_nm,detail,aircraft,score,revenue,cost,source)
            VALUES (?,?,?,?,?,0,?,'Delivered',?,?,?,?, 'B738F',?,?,?,'X-Plane')""",
            ((EPOCH - (count-i)*365*DAY/count, f"PGI{i}", pilots[i % len(pilots)], *rng.choice(routes),
              "Pending" if i % 33 == 0 else "Rejected" if i % 87 == 0 else "Accepted",
              120 + i % 150, 10000 + i % 50000, 900 + i % 740, tracks[i % len(tracks)],
              65 + i % 36, 15000 + i % 20000, 9000 + i % 6000) for i in range(count)))
        otto_count = count // 2
        con.executemany("""INSERT INTO otto_flights
            (id,actor,request_key,network,source_id,flight_number,asset_id,registration,aircraft,dep,arr,
             committed_at,out_at,in_at,block_min,flight_min,distance_nm,payload_lbs,fuel_used_lbs,
             status,completed_at,loading_mode,revenue,cost,detail,settlement)
            VALUES (?,'PAC0001',?,'legacy',?,?,'synthetic','TST738','B738F',?,?,?,?,?,180,155,1100,28000,5000,
                    'Completed',?,'commercial',14000,8500,'{}',?)""",
            ((f"history-{i}", f"history-{i}", f"hist-src-{i}", f"OTTO{i}", *rng.choice(routes),
              stamp-14400, stamp-10800, stamp, stamp,
              '{"aircraft_allocation":1800,"cargo_revenue":{"shipments":[]}}' if i % 2 else '{}')
             for i in range(otto_count) for stamp in [EPOCH-(otto_count-i)*365*DAY/otto_count]))
        con.execute("""INSERT INTO otto_audit(flight_id,event,occurred_at,processed_at,detail)
            SELECT id,'completed',completed_at,completed_at,'{}' FROM otto_flights""")
        con.executemany("""INSERT INTO cargo_shipments(id,awb,source_awb,booking_key,origin,destination,current_station,
            status,shipper,consignee,commodity,pieces,gross_weight_lbs,handling,security_status,data,created_at,updated_at)
            VALUES (?,?,?,?, 'KCVG','KCLT',?,?, 'Fixture','Fixture','Express parcels',12,?,'["GEN"]','SCO',?,?,?)""",
            shipment_rows(awbs, count))
        con.execute("""INSERT INTO cargo_movements(shipment_id,event_key,event_type,event_time,to_station,status,details)
            SELECT id,'receipt:'||id,CASE WHEN booking_key LIKE 'INTERLINE:%' THEN 'INTERLINE_RECEIVED'
                ELSE 'ORDER_RECEIVED' END,created_at,'KCVG','AT_STATION',json_object('deadline',created_at+1209600)
            FROM cargo_shipments""")
        con.execute("""INSERT INTO bridge_inbound(bridge_id,shipment_id,awb,gateway,dest,lb,status)
            SELECT 'bridge:'||id,id,awb,'KCVG','KCLT',gross_weight_lbs,'taken'
            FROM cargo_shipments WHERE booking_key LIKE 'INTERLINE:%'""")
        con.execute("""INSERT INTO cargo_movements(shipment_id,event_key,event_type,event_time,from_station,to_station,
            pirep_id,status,details) SELECT id,'arrival:'||id,'FLIGHT_ARRIVAL',updated_at,'KCVG','KCLT',
                CAST(substr(id,11) AS INTEGER)+1,'DELIVERED','{}' FROM cargo_shipments WHERE status='DELIVERED'""")
    return pilots


def shipment_rows(awbs, delivered):
    for i in range(awbs + delivered):
        active = i < awbs
        number = i if active else i-awbs
        sid = f"active-{number}" if active else f"delivered-{number}"
        awb = f"901-{27000000+i}"
        external = active and i % 17 == 0
        key = ("INTERLINE:" if external else "ORDER:") + sid
        weight = 3100 + i % 1000
        stamp = EPOCH - (i % (10 if active else 365)) * DAY
        data = {"awb": awb, "shipment_id": sid, "weight_lbs": weight, "pieces": 12,
                "contents": "Express parcels", "origin": {"icao": "KCVG"}, "destination": {"icao": "KCLT"},
                "shc": ["GEN"], "unit_details": [{"weight_lbs": weight, "pieces": 12}],
                "awb_doc": {"vol_m3": 9, "chg_kg": 1500}, "deadline": stamp + 12 * DAY}
        if external:
            data["interline"] = {"bridge_id": "bridge:" + sid, "original_pieces": 12}
        yield (sid, awb, sid, key, "KCVG" if active else "KCLT", "AT_STATION" if active else "DELIVERED",
               weight, json.dumps(data, separators=(",", ":")), stamp, stamp + 3600)
