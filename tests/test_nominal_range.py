"""Nominal range at SOC import and simulated pilot release on the same sector."""

from contextlib import closing
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import shutil
import tempfile
from unittest.mock import patch

from test_soc_operations import setup, switch
from test_staff_schedules import URL, json_ok


def csv_fixture(app):
    import schedule_calendar
    import schedule_csv

    day = datetime.now(timezone.utc).date() + timedelta(days=2)
    leg = dict(origin="EDDK", destination="KCVG", block=540, types=["B763F"])
    common = dict(namespace="RNG", start="", legs=[leg])
    terms = [dict(common, scheduling_model="basic", numbers={"basic": 510}),
             dict(common, basis="utc", validity="indefinite", start=day.isoformat(),
                  numbers={str(i): 511 for i in range(7)}, legs=[dict(leg, departure="09:00")])]
    return schedule_csv.write([(f"edkk-{index}", schedule_calendar.definition(row, app.AIRPORTS, app.ROUTES, app.FLEET, set()))
                               for index, row in enumerate(terms)])


def prepare_policy(app):
    with closing(app.db()) as con, con:
        con.execute("""INSERT INTO soc_number_block(namespace,first,last,reserved,parity,customer,label)
                       VALUES('RNG',500,599,0,'any','','Range acceptance')""")


def exercise(app):
    import cargo_demand

    owner, pilot, *_ = setup(app, enforce_airframes=True, directional_cargo_demand=False)
    prepare_policy(app)
    headers = {"X-Schedule-CSRF": json_ok(owner.get(URL + "/workspace"))["csrf"]}
    b763 = app.FLEET["B763F"]
    assert b763["range_nm"] == 3250
    profile_before = dict(b763)
    day = datetime.now(timezone.utc).date().isoformat()

    def post(path, body):
        return json_ok(owner.post(URL + path, json=body, headers=headers))

    source = csv_fixture(app)
    preview = post("/import", dict(action="preview", csv=source))
    assert preview["summary"]["new"] == 2 and not preview["errors"] and preview["token"]
    assert {item["row"] for item in preview["warnings"] if "3,708 NM" in item["message"] and "3,250 NM" in item["message"]} == {2, 3}
    drafts = post("/import", dict(action="apply", csv=source, token=preview["token"]))["drafts"]
    terms = dict(selection=drafts, effective=day)
    plan = post("/publication-preview", terms)
    assert not plan["errors"] and plan["token"] and any("Range advisory (B763F)" in w for w in plan["warnings"])
    assert len(post("/publish", dict(terms, token=plan["token"]))["revisions"]) == 2

    with patch.object(app, "ROUTES", {}):
        assert switch(owner, "soc")["mode"] == "soc"
    offers = "/api/scheduled-network?number=RNG510"
    (basic,) = json_ok(pilot.get(offers))["flights"]
    assert "B763F" in basic["aircraft"] and basic["distance_nm"] > b763["range_nm"]
    with closing(app.db()) as con, con:
        tail = con.execute("SELECT reg FROM airframes WHERE type='B763F' ORDER BY reg LIMIT 1").fetchone()[0]
        con.execute("UPDATE airframes SET location='EDDK', status='Available' WHERE reg=?", (tail,))
    booking_url = "/api/booking"
    book_basic = dict(mission_id=basic["id"], soc_revision=basic["soc_basic"]["rev"], aircraft="B763F", airframe=tail)
    held = json_ok(pilot.post(booking_url, json=book_basic))
    assert held["performance_plan"]["range_advisory"] and held["flight_number"] == "RNG510"
    json_ok(pilot.delete(booking_url, json={"requested_at": held["requested_at"]}))

    charter = dict(origin="EDDK", destination="KCVG", aircraft="B763F", payload_lbs=b763["max_payload_lbs"],
                   cargo="General freight", flight_number="PAC8991")
    request = dict(charter=charter, aircraft="B763F", airframe=tail)
    sheet = json_ok(pilot.post("/api/plan/loadsheet", json=request))
    assert sheet["range_advisory"] and sheet["ok"] and 0 < sheet["totals"]["weight_lbs"] <= sheet["cargo_room_lbs"] < charter["payload_lbs"]
    assert sheet["fuel"]["block"] <= b763["usable_fuel_lbs"]
    booked = json_ok(pilot.post(booking_url, json=dict(request, manifest_seed=sheet["seed"])))
    assert booked["dispatch"]["totals"]["weight_lbs"] == sheet["totals"]["weight_lbs"]
    release_size = booked["dispatch"]["totals"]["weight_lbs"]
    json_ok(pilot.delete(booking_url, json={"requested_at": booked["requested_at"]}))

    with patch.dict(b763, usable_fuel_lbs=sheet["fuel"]["block"] - 1):
        refused = json_ok(pilot.post(booking_url, json=request), 409)
        assert "tank capacity" in refused["error"]
    with patch.dict(b763, mtow_lbs=sheet["loadsheet"]["tow"] - release_size - 1):
        refused = json_ok(pilot.post(booking_url, json=request), 409)
        assert "weight limit" in refused["error"]
    impossible = dict(request, charter=dict(charter, origin="VHHH"))
    assert not json_ok(pilot.post("/api/plan/loadsheet", json=impossible))["ok"]
    with closing(app.db()) as con, con:
        con.execute("UPDATE airframes SET location='VHHH' WHERE reg=?", (tail,))
    assert "tank capacity" in json_ok(pilot.post(booking_url, json=impossible), 409)["error"]
    with closing(app.db()) as con, con:
        con.execute("UPDATE airframes SET location='EDDK' WHERE reg=?", (tail,))

    payload, taxi, trip, block = 60_000, 800, 83_000, 96_000
    zfw = sheet["loadsheet"]["dow"] + payload
    ofp = dict(origin=basic["origin"], destination=basic["destination"], aircraft_icao="B763", distance_nm=3800,
               block_fuel_lbs=block, taxi_fuel_lbs=taxi, trip_fuel_lbs=trip, reserve_fuel_lbs=4500,
               zfw_lbs=zfw, tow_lbs=zfw + block - taxi, ldw_lbs=zfw + block - taxi - trip, payload_lbs=payload)
    with patch.dict(b763, usable_fuel_lbs=block + 200):
        reviewed = json_ok(pilot.post("/api/plan/loadsheet", json=dict(request, ofp=ofp)))
        assert reviewed["performance_method"] == "simbrief" and reviewed["ok"]
        assert reviewed["fuel"]["block"] == block and reviewed["totals"]["weight_lbs"] <= payload
        approved = json_ok(pilot.post(booking_url, json=dict(request, ofp=ofp)))
        assert approved["performance_plan"]["method"] == "simbrief"
        assert approved["dispatch"]["fuel"]["block_fuel_lbs"] == block
        assert 0 < approved["dispatch"]["totals"]["weight_lbs"] <= payload
        json_ok(pilot.delete(booking_url, json={"requested_at": approved["requested_at"]}))
        assert "tank capacity" in json_ok(pilot.post(booking_url, json=dict(request, ofp=dict(ofp, block_fuel_lbs=block+201))), 409)["error"]
    assert "reserve fuel" in json_ok(pilot.post(booking_url, json=dict(request, ofp=dict(ofp, reserve_fuel_lbs=0))), 409)["error"]

    candidate = dict(basic, id="PACK7890", payload_lbs=b763["max_payload_lbs"], aircraft=["B763F"], cargo="General freight")
    market = cargo_demand.parse_policy(dict(version="synthetic", seed_version=1, multipliers={}))
    capacity = app.scheduled_payload_limit(candidate, "B763F")
    assert 0 < capacity < candidate["payload_lbs"]
    offer = cargo_demand.scheduled_offer(candidate, market, day, app.FLEET, app.AIRPORTS, app.scheduled_payload_limit)
    assert offer["scheduled_demand"]["operational_cap_lbs"] == capacity and offer["payload_lbs"] <= capacity
    assert b763 == profile_before
    print("ok  3,708 NM Basic and Advanced import and publication with B763F range advisories")
    print("ok  pilot booking with reduced payload and reviewed OFP, fuel and weight rejection, cargo capacity")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="pac-nominal-range-") as folder:
        os.environ["PAC_DATA_DIR"] = folder
        shutil.copy2(Path(__file__).resolve().parents[1] / "data/runways.json", folder)
        import app
        exercise(app)
