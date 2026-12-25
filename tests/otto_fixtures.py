"""Synthetic PAC Cargo Transfer stock for Otto acceptance and browser tests."""
from copy import deepcopy
import json
from unittest.mock import patch
from uuid import uuid4


def bring_home_offer(app, con, registration):
    import va

    route = dict(origin=app.airport_obj("YSSY"), destination=app.airport_obj("YBBN"), aircraft=["MD11F"])
    with patch.dict(va.C, scheduled_connectivity=lambda _con: [route]):
        return next(job for job in va._bring_home_jobs(con, set()) if job["fixed_airframe"] == registration)


def otto_accounts(app, password):
    import auth
    import company

    accounts = {name: f"PAC{index:04d}" for index, name in enumerate(
        ("site_observer", "site", "ceo", "dispatcher", "observer_dispatcher",
         "expeditor", "observer", "pilot"), start=201)}
    with app.db() as con:
        for role, grant in (("otto_dispatch_test", "operations.otto.dispatch"),
                            ("otto_expedite_test", "operations.otto.expedite")):
            con.execute("""INSERT INTO staff_role_definitions VALUES
                (?,?,'','','',0,0,0,'active',1,0,0,0)""", (role, role))
            con.executemany("INSERT INTO staff_role_permissions VALUES (?,?)",
                            [(role, "operations.otto.view"), (role, grant)])
        for name, pid in accounts.items():
            con.execute("INSERT INTO pilots(id,name,status,staff) VALUES (?,?,'Active',?)",
                        (pid, pid, int(name in {"site", "site_observer"})))
        company.assign(con, accounts["ceo"], "ceo")
        for name in ("site_observer", "observer", "observer_dispatcher"):
            company.assign(con, accounts[name], "staff_observer")
        for name in ("dispatcher", "observer_dispatcher"):
            company.assign(con, accounts[name], "otto_dispatch_test")
        company.assign(con, accounts["expeditor"], "otto_expedite_test")
    for pid in accounts.values():
        auth._set_password(pid, password)
    return accounts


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


def simbrief_document(app, route, registration, aircraft, payload, now, departure=None, points=None, *, mission=None):
    """Synthetic, internally consistent OFP; no external request or human profile is needed."""
    mission = mission if mission is not None else app.ROUTES[route]
    dep, arr = mission["origin"], mission["destination"]
    if points is None:
        points = [[(dep["lat"] + arr["lat"])/2 + 1, (dep["lon"] + arr["lon"])/2]]
    line = [[dep["lat"], dep["lon"]], *points, [arr["lat"], arr["lon"]]]
    distance = round(sum(app.gc_distance_nm(*a, *b) for a, b in zip(line, line[1:])))
    profile = app.FLEET[aircraft]
    original = app.plan_estimate(mission, aircraft)["fuel"]
    trip, taxi = original["trip"], original["taxi"]
    reserve = 5000
    block = trip + taxi + reserve + 5000
    zfw = round(profile["mtow_lbs"]*.54 + payload)
    tow = zfw + block - taxi
    airborne = round(distance/profile["cruise_ktas"] * 3600)
    return {
        "params": {"units":"lbs", "request_id":"synthetic-"+registration, "time_generated":now},
        "general": {"icao_airline":app.filing_icao(), "flight_number":route.lstrip("PAC"),
                    "route_distance":distance, "route":"DCT " + " ".join(f"FIX{i}" for i in range(len(points)))},
        "aircraft": {"icaocode":profile["simbrief_type"], "reg":registration},
        "origin": {"icao_code":dep["icao"], "pos_lat":dep["lat"], "pos_long":dep["lon"]},
        "destination": {"icao_code":arr["icao"], "pos_lat":arr["lat"], "pos_long":arr["lon"]},
        "times": {"sched_out":departure or now, "est_block":airborne+1200, "est_time_enroute":airborne,
                  "taxi_out":900, "taxi_in":300},
        "fuel": {"plan_ramp":block, "enroute_burn":trip, "taxi":taxi, "reserve":reserve},
        "weights": {"payload":payload, "cargo":payload, "est_zfw":zfw, "est_tow":tow, "est_ldw":tow-trip},
        "navlog": {"fix":[{"pos_lat":lat,"pos_long":lon,"ident":f"FIX{i}","time_total":round(airborne*(i+1)/(len(points)+1))}
                         for i,(lat,lon) in enumerate(points)]}
    }
