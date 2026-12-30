"""The Crew Room keeps the VATSIM/IVAO publication scope and member directory separate."""
import time

from ux_04_fixtures import client_for, fixtures


def seed_log(app, accounts):
    pilot, other = accounts["pilot"], accounts["observer"]
    now = time.time()
    with app.db() as con:
        con.execute("UPDATE pilots SET name='Morgan Example',hub='KCVG',location='KJFK' WHERE id=?", (pilot,))
        con.execute("UPDATE pilots SET name='Alex Example' WHERE id=?", (other,))
        con.executemany("""INSERT INTO pireps(pilot_id,flight_number,filed_at,dep,arr,aircraft,block_min,
                            review_status,demo,status,source,detail,revenue)
            VALUES(?, ?, ?, 'KCVG', 'KJFK', 'B738F', 60, ?, ?, 'Delivered', 'Manual',
                   '{"manual":{"departed":1700000000,"reason":"Synthetic report"},"private_audit":"staff note"}', 99999)""", [
            (other if index != 54 else pilot, f"PAC{8100 + index}", now - 100 + index, "Accepted", 0)
            for index in range(55)
        ] + [("EX-private", "PAC8197", now - 1, "Accepted", 0),
             (pilot, "PAC8198", now, "Pending", 0), (pilot, "PAC8199", now, "Accepted", 1)])
        con.execute("""INSERT INTO otto_flights(id,actor,request_key,network,source_id,flight_number,
            asset_id,registration,aircraft,dep,arr,committed_at,out_at,in_at,block_min,flight_min,distance_nm,
            payload_lbs,fuel_used_lbs,status,detail)
            VALUES('crew-otto',?,'crew','legacy','crew','PAC8200','crew-asset','UX-OTTO','B738F',
                   'KCVG','KJFK',?,?,?,60,50,507,0,1000,'Completed','{}')""", (other, now-3600, now-3600, now))


def test_crew_projections_preserve_publication_and_access():
    import app as A

    accounts = fixtures(A)
    seed_log(A, accounts)
    visitor, member = A.app.test_client(), client_for(A, accounts["pilot"])
    public = visitor.get("/api/public/roster").json
    guest_roster = visitor.get("/api/public/roster?part=pilots").json
    assert guest_roster == {"pilots": public["pilots"]}
    guest_pilot = next(item for item in guest_roster["pilots"] if item["id"] == accounts["pilot"])
    assert guest_pilot["name"] == "Morgan E."
    assert {"location", "photo", "email", "finance"}.isdisjoint(guest_pilot)
    assert visitor.get("/api/pilots").status_code == 401
    assert visitor.get("/api/pilots/" + accounts["pilot"]).status_code == 401
    roster = member.get("/api/pilots").json["pilots"]
    row = next(item for item in roster if item["pilot_id"] == accounts["pilot"])
    assert row["name"] == "Morgan Example" and row["base"] == "KCVG" and row["location"] == "KJFK"
    assert member.get("/api/pilots/" + accounts["observer"]).status_code == 200

    guest_log = visitor.get("/api/public/roster?part=flights").json
    assert not guest_log["pilots"]
    assert guest_log["flights"] == public["flights"]
    assert guest_log["totals"] == public["totals"]
    assert guest_log["totals"]["flights"] == 56
    assert len(guest_log["flights"]) == 50
    assert guest_log["flights"][0]["pilot"] == "Former pilot"
    assert guest_log["flights"][0]["pilot_id"] == ""
    assert guest_log["flights"][-1]["flight_number"] == "PAC8106"
    response = member.get("/api/public/roster?part=flights")
    assert response.headers["Cache-Control"] == "private, no-store"
    linked = [item for item in response.json["flights"] if "own_report" in item]
    assert [item["flight_number"] for item in linked] == ["PAC8154"]
    assert member.get(f"/api/logbook/{linked[0]['own_report']}").status_code == 200
    assert "private_audit" not in response.get_data(as_text=True) and "99999" not in response.get_data(as_text=True)
    assert not {"PAC8198", "PAC8199", "PAC8200"} & {item["flight_number"] for item in response.json["flights"]}
    assert member.get("/api/staff/personnel/directory").status_code in (401, 403)
    assert member.get("/api/staff/engagement/roster").status_code == 403
    assert member.get("/api/staff/roster.csv").status_code == 403
    csv = client_for(A, accounts["site"]).get("/api/staff/roster.csv")
    assert csv.headers["Content-Disposition"] == 'attachment; filename="pac-roster.csv"'
    assert csv.get_data(as_text=True).splitlines()[0] == "pilot_id,name,vatsim_cid,ivao_vid,status,joined"
