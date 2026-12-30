"""Verify the fleet projections and transactional release with synthetic PAC operations."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import hashlib
import json
import statistics
import time

from ux_04_fixtures import OTTO, PILOT_LOCATIONS, client_for, fixtures, nonce, plan


def test_fleet_locations_and_positioning_integrity():
    import app as A
    import fleet_locations

    accounts = fixtures(A)
    pilot = client_for(A, accounts["pilot"])
    observer = client_for(A, accounts["observer"])
    dispatcher = client_for(A, accounts["dispatcher"])
    dispatcher_two = client_for(A, accounts["observer_dispatcher"])
    visitor = A.app.test_client()
    pilot_url = PILOT_LOCATIONS + "?type=A332F"
    staff_url = OTTO + "/fleet-locations"
    options_url = OTTO + "/options?network=positioning"
    assert visitor.get(pilot_url).status_code in (401, 403)
    assert pilot.get(staff_url).status_code == 403
    assert pilot.get(options_url).status_code == 403
    assert observer.get(options_url).status_code == 403
    assert observer.get(staff_url).json["can_plan"] is False
    assert dispatcher.get(staff_url).json["can_plan"] is True
    response = visitor.get("/api/fleet")
    assert response.headers["Cache-Control"] == "private, no-store"
    catalogue = response.json
    assert set(catalogue["fleet"]) == set(json.loads((A.BASE / "data/fleet.json").read_text()))
    assert catalogue["active_counts"]["A332F"] == 5
    assert catalogue["fleet"]["A332F"]["icao"] == "A333"
    assert catalogue["fleet"]["A332F"]["max_payload_lbs"] == A.schedule_fleet()["A332F"]["max_payload_lbs"]
    assert "maint_per_bh" not in catalogue["fleet"]["A332F"]
    cargo = catalogue["cargo"]["A332F"]
    assert cargo["main"] + cargo["lower"] == len(cargo["positions"])
    assert all(row["equipment"][0]["limit"] > 0 for row in cargo["positions"])

    response = pilot.get(pilot_url)
    assert response.headers["Cache-Control"] == "private, no-store"
    member_rows = {row["reg"]:row for row in response.json["aircraft"]}
    staff_rows = {row["reg"]:row for row in dispatcher.get(staff_url).json["aircraft"]}
    for reg, row in member_rows.items():
        assert set(row) == {"reg", "type", "location", "position", "availability"}
        assert row == {key:staff_rows[reg][key] for key in row}
    assert member_rows["UX-AIR"]["position"] == "airborne" and member_rows["UX-AIR"]["location"] is None
    assert member_rows["UX-UNK"]["position"] == "unknown"
    assert member_rows["UX-MX"]["availability"] == "maintenance"
    assert member_rows["UX-RES"]["availability"] == "reserved"
    assert staff_rows["UX-RES"]["assignment"] == "PAC9981"
    options = dispatcher.get(options_url).json
    assert {row["reg"] for row in options["aircraft"] if row["type"] == "A332F"} == {"UX-A330"}
    for station in options["origins"]:
        assert station["available"] == sum(row["location"] == station["icao"] for row in options["aircraft"])
    assert options["origins"] and all(row["available"] for row in options["origins"])

    moved = plan(dispatcher, "UX-MOVE")
    with A.db() as con:
        con.execute("UPDATE airframes SET location='KLAX' WHERE reg='UX-MOVE'")
    response = dispatcher.post(OTTO + "/dispatch", headers=nonce(dispatcher), json=moved)
    assert response.status_code == 409 and "location" in response.json["error"]
    assert next(row for row in dispatcher.get(options_url).json["aircraft"] if row["reg"] == "UX-MOVE")["location"] == "KLAX"

    # A read-only availability lookup can run while two Staff sessions compete to release the same tail.
    packet_a = plan(dispatcher, "UX-RACE")
    packet_b = plan(dispatcher_two, "UX-RACE")
    header_a, header_b = nonce(dispatcher), nonce(dispatcher_two)
    with ThreadPoolExecutor(3) as pool:
        read = pool.submit(observer.get, staff_url)
        first = pool.submit(dispatcher.post, OTTO + "/dispatch", headers=header_a, json=packet_a)
        second = pool.submit(dispatcher_two.post, OTTO + "/dispatch", headers=header_b, json=packet_b)
        assert read.result().status_code == 200
        assert sorted([first.result().status_code, second.result().status_code]) == [200, 409]
    with A.db() as con:
        assert con.execute("SELECT registration FROM otto_flights").fetchone()[0] == "UX-RACE"
        assert con.execute("SELECT COUNT(*) FROM otto_flights").fetchone()[0] == 1
        assert con.execute("SELECT status FROM airframes WHERE reg='UX-MOVE'").fetchone()[0] == "Available"
        con.executemany("INSERT INTO airframes(reg,type,location,status) VALUES (?,? ,?,'Available')", [
            (f"UX-SCALE-{i:04d}", list(A.FLEET)[i % len(A.FLEET)], ["PANC","KCVG","VHHH","KLAX"][i % 4])
            for i in range(240)
        ])

    def query_counts():
        counts, times = [], []
        for _ in range(8):
            sql = []
            with closing(A.db()) as con:
                con.set_trace_callback(sql.append)
                start = time.perf_counter()
                con.execute("BEGIN")
                result = fleet_locations.snapshot(con, vars(A), time.time(), staff=True)
                times.append((time.perf_counter() - start) * 1000)
            counts.append(sum(statement.startswith("SELECT") for statement in sql))
        return result, counts, times

    result, counts, times = query_counts()
    assert len(result["aircraft"]) >= 250
    assert len(set(counts)) == 1 and counts[0] <= 12, counts
    print(f"Fleet snapshot: {len(result['aircraft'])} tails, {counts[0]} SELECTs, median {statistics.median(times):.1f} ms")


def test_profile_assets_and_manifest():
    import app as A

    client = A.app.test_client()
    url = "/static/fleet/profiles/"
    manifest = client.get(url + "manifest.json").json["profiles"]
    assert set(manifest) == set(json.loads((A.BASE / "data/fleet.json").read_text()))
    assert all(manifest.values())
    assert set(manifest) == set(client.get("/api/fleet").json["artwork"])
    for code, entry in manifest.items():
        assert entry["master"] == f"{code}.png"
        response = client.get(url + entry["master"])
        assert response.status_code == 200 and response.mimetype == "image/png"
        assert hashlib.sha256(response.data).hexdigest() == entry["sha256"]
        for name in entry["webp"]:
            response = client.get(url + name)
            assert response.status_code == 200 and response.mimetype == "image/webp"
