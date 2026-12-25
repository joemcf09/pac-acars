"""Synthetic PAC Cargo Transfer stock for Otto acceptance and browser tests."""
from copy import deepcopy
import json
from uuid import uuid4


def stock(app, count, *, now, origin="VHHH", destination="PANC", aircraft="B77F", weight_lbs=4000):
    with app.db() as con:
        result = []
        for _ in range(count):
            sid = uuid4().hex
            awb = "901-" + str(10_000_000 + con.execute("SELECT COUNT(*) FROM cargo_shipments").fetchone()[0])
            registration = "OT-" + sid[:8].upper()
            shipment = {
                "awb": awb, "shipment_id": sid, "contents": "Synthetic station freight", "parts": [],
                "weight_lbs": weight_lbs, "pieces": 20, "shc": ["GEN"], "handling": ["GEN"], "service": "GENERAL",
                "shipper": {"name": "Synthetic Sender"}, "consignee": {"name": "Synthetic Recipient"},
                "origin": {"icao": origin}, "destination": {"icao": destination},
                "unit_details": [{"weight_lbs": weight_lbs, "pieces": 20, "contents": "Synthetic freight", "shc": ["GEN"]}],
                "deadline": now + 14 * 86400, "order": True, "awb_doc": {"vol_m3": 9, "chg_kg": round(weight_lbs / 2.20462)},
            }
            con.execute("""INSERT INTO cargo_shipments(id,awb,booking_key,source_awb,origin,destination,current_station,
                status,shipper,consignee,commodity,pieces,gross_weight_lbs,handling,security_status,data,created_at,updated_at)
                VALUES(?,?,?,?,?,?,?,'AT_STATION','Synthetic Sender','Synthetic Recipient','Synthetic station freight',
                       20,?,'["GEN"]','SCO',?,?,?)""",
                (sid, awb, "ORDER:" + sid, awb, origin, destination, origin, weight_lbs, json.dumps(shipment), now, now))
            con.execute("""INSERT INTO cargo_movements(shipment_id,event_key,event_type,event_time,to_station,status,details)
                VALUES(?,?,'ORDER_RECEIVED',?,?,'AT_STATION',?)""",
                (sid, "order:" + sid, now, origin, json.dumps({"deadline": shipment["deadline"]})))
            con.execute("INSERT INTO airframes(reg,type,location,status) VALUES(?,?,?,'Available')",
                        (registration, aircraft, origin))
            result.append((registration, sid, awb))
        return result


def policy(client, enabled, maximum):
    endpoint = "/api/staff/otto-policy"
    current = client.get(endpoint).get_json()
    response = client.post(endpoint, headers={"X-Otto-Confirmation": current["confirmation"]},
                           json=dict(enabled=enabled, maximum=maximum, revision=current["revision"],
                                     confirmed=True, reason="Isolated acceptance"))
    assert response.status_code == 200, response.get_json()
    return response.get_json()["confirmation"]


def dispatch_body(source, frame, *, departure=None, network="legacy"):
    registration, sid, _ = frame
    return dict(network=network, source_id=source, registration=registration, cargo_ids=[sid], departure=departure)


def submit(client, confirmation, body, *, commit=True):
    headers = {"X-Otto-Confirmation": confirmation}
    endpoint = "/api/staff/otto/dispatch"
    response = client.post(endpoint, json=dict(body, action="preview"), headers=headers)
    assert response.status_code == 200, response.get_json()
    reviewed = response.get_json()
    release = dict(deepcopy(body), action="commit", request_key=uuid4().hex, review=reviewed["review"])
    if not commit:
        return release, reviewed
    response = client.post(endpoint, json=release, headers=headers)
    assert response.status_code == 200, response.get_json()
    return response.get_json()["id"], release, reviewed
