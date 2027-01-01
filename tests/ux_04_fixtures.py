"""Isolated fleet and pilot fixtures shared by the UX-04 checks."""
import json

from otto_fixtures import otto_accounts, policy

PASSWORD = "Synthetic-Fleet-Locations-2026!"
OTTO = "/api/staff/otto"
PILOT_LOCATIONS = "/api/va/fleet-locations"


def client_for(app, pilot):
    client = app.app.test_client()
    assert client.post("/api/auth/login", json={"pilot_id": pilot, "password": PASSWORD}).status_code == 200
    return client


def fixtures(app):
    owner = app.app.test_client()
    assert owner.post("/api/auth/setup", json={"password": PASSWORD}).status_code == 200
    accounts = otto_accounts(app, PASSWORD)
    now = app.time.time()
    with app.db() as con:
        con.executemany("INSERT INTO airframes(reg,type,location,status) VALUES (?,?,?,?)", [
            ("UX-A330", "A332F", "PANC", "Available"), ("UX-737", "B738F", "PANC", "Available"),
            ("UX-737B", "B738F", "KCVG", "Available"), ("UX-RES", "A332F", "PANC", "Available"),
            ("UX-MX", "A332F", "PANC", "Maintenance"), ("UX-AIR", "A332F", "VHHH", "Booked"),
            ("UX-UNK", "A332F", "ZZZZ", "Available"), ("UX-OLD", "A332F", "PANC", "Retired"),
            ("UX-RACE", "B77F", "KCVG", "Available"), ("UX-MOVE", "B77F", "KCVG", "Available")
        ])
        con.executemany("INSERT INTO bookings VALUES (?,?,?)", [
            (accounts["observer_dispatcher"], json.dumps({"airframe":"UX-RES", "flight_number":"PAC9981"}), now),
            (accounts["expeditor"], json.dumps({"airframe":"UX-AIR", "flight_number":"PAC9982"}), now)
        ])
    app.SESSIONS[accounts["expeditor"]] = {
        "remote":{"requested_at":now}, "remote_seen":now,
        "remote_status":{"live":{"on_ground":False}, "oooi":{"off":now}}
    }
    policy(owner, True, 10)
    return accounts


def nonce(client):
    return {"X-Otto-Confirmation":client.get(OTTO).json["confirmation"]}


def plan(client, reg, origin="KCVG", destination="KJFK"):
    result = client.post(OTTO + "/plan", headers=nonce(client), json=dict(
        action="route", network="positioning", registration=reg, origin=origin,
        destination=destination, planning_method="estimated"))
    assert result.status_code == 200, result.json
    body = dict(network="positioning", route_token=result.json["token"], confirm_empty=True)
    preview = client.post(OTTO + "/dispatch", json=dict(body, action="preview"), headers=nonce(client))
    assert preview.status_code == 200, preview.json
    return dict(body, action="commit", review=preview.json["review"], request_key=reg)
