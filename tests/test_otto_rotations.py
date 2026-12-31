"""Rotation dispatch uses real reservations and one Otto lifecycle across stops."""
from contextlib import closing
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

from otto_fixtures import simbrief_document, stock
from test_otto import policy
from test_soc_operations import setup
from test_soc_rotations import definitions, services
from test_staff_schedules import json_ok


def test_rotation_dispatch_through():
    import app as A
    import cargo_network
    import cargo_revenue
    import otto
    import otto_navigation
    import lanes
    import schedule_rotations
    import warehouses

    utc = timezone.utc
    day = datetime.now(utc).date()
    at = datetime.combine(day, datetime.min.time(), utc).timestamp()+60
    with patch.object(A.time, "time", return_value=at) as clock:
        staff, pilot, _, observer, _ = setup(A)
        nonce = policy(staff, True, 20)
        headers = {"X-Otto-Confirmation": nonce}
        features = json_ok(staff.get("/api/staff/features"))
        flag = next(item for item in features["features"] if item["id"] == "unified_persistent_cargo")
        json_ok(staff.post("/api/staff/features", headers={"X-Staff-Feature-Confirmation":features["confirmation"]},
                           json=dict(id=flag["id"], revision=flag["revision"], enabled=True, confirmed=True,
                                     reason="Rotation lifecycle fixture")))
        refs, schedule_headers = services(A, staff, day, "basic")
        (a, _), (b, _) = definitions(staff, refs, schedule_headers, day)
        (tail, sid, awb), = stock(A, 1, now=at, destination="KCVG")
        (other, other_sid, other_awb), = stock(A, 1, now=at, destination="KLAX")
        (_, local_sid, _), = stock(A, 1, now=at, origin="PANC", destination="KCVG")
        with closing(A.db()) as con, con:
            con.execute("""UPDATE cargo_shipments SET data=json_set(data,'$.unified_persistent_cargo',json('true'),
                '$.organic_export_path',json('["PANC","KCVG"]')) WHERE id=?""", (sid,))
        routing = "/api/staff/otto/routings"
        user_route = dict(origin="VHHH", destination="PANC", fixes=[[41.1,168.1,"PACFIX"]],
                          name="Pacific authored route", source="Staff-authored", source_ref="Synthetic test coordinates",
                          permission_confirmed=True, default=True, aircraft=["B77F"])
        assert staff.post(routing, json=dict(user_route, action="save")).status_code == 403
        reviewed_route = json_ok(staff.post(routing, headers=headers, json=dict(user_route, action="preview")))
        assert reviewed_route["route"]["points"][1][2] == "PACFIX"
        from nav_store import Store
        from test_nav_reference import declaration
        source = Path(A.DATA) / "reference-fixture"
        source.mkdir()
        points_csv = source / "waypoints.csv"
        points_csv.write_text("key,ident,lat,lon,scope,region\npac,PACFIX,41.1,168.1,enroute,\n")
        store = Store(A.DATA / "navigation")
        store.stage([(source,declaration())],"PAC0001",0)
        first_dataset = store.status()["staged"]["id"]
        store.change("activate","PAC0001",1,first_dataset)
        reference_route = dict(user_route,route_string="PACFIX")
        resolved = json_ok(staff.post(routing,headers=headers,json=dict(reference_route,action="resolve")))
        assert resolved["complete"]
        reference_route["dataset"] = first_dataset
        approved = json_ok(staff.post(routing,headers=headers,json=dict(reference_route,action="preview")))
        route = json_ok(staff.post(routing,headers=headers,json=dict(reference_route,action="save",
                                                                   validation=approved["validation"])))["id"]
        denied = staff.post(routing, headers=headers, json=dict(user_route, action="save", permission_confirmed=False))
        assert denied.status_code == 409
        invalid = staff.post(routing, headers=headers, json=dict(user_route, action="preview",
                             fixes=[*user_route["fixes"], [91, 165, "INVALID"]]))
        assert invalid.status_code == 409 and "Waypoint 2" in invalid.json["error"]
        with patch.object(A, "flight_zone", return_value={"level":"restricted", "text":"Synthetic restricted airspace"}):
            restricted = json_ok(staff.post(routing, headers=headers, json=dict(user_route, action="preview")))
            assert restricted["assessment"]["level"] == "restricted"
            assert staff.post(routing, headers=headers, json=dict(user_route, action="save")).status_code == 409
        generic = json_ok(staff.post(routing, headers=headers, json=dict(user_route, action="save",
                          name="All-aircraft Pacific route", aircraft=[], enroute_min=575, block_min=600)))["id"]
        library = json_ok(staff.get(routing + "?view=library"))
        assert "B77F" in library["fleet"] and "Anchorage" in library["airports"]["PANC"]
        projected = {row["id"]: row for row in library["routings"]}
        assert projected[route]["types"] == ["B77F"] and projected[generic]["types"] == []
        assert projected[generic]["waypoint_count"] == 1 and "fixes" not in projected[generic]
        assert projected[generic]["distance_nm"] > 0 and projected[generic]["updated"] == at
        detail = json_ok(staff.get(routing + "?id=" + generic))
        assert detail["routing"]["data"]["reference"] == {"enroute_min":575, "block_min":600}
        assert detail["route"]["points"][1][2] == "PACFIX"
        assert A.app.test_client().get(routing + "?view=library").status_code == 401
        with closing(A.db()) as con:
            mission = A.ROUTES["PAC7001"]
            assert otto_navigation.lookup(con, vars(A), mission, "B77F")["identity"] == route
            assert otto_navigation.lookup(con, vars(A), mission, "B748F")["identity"] == generic
        json_ok(staff.post(routing, headers=headers, json=dict(id=generic, version=1, action="archive")))

        path = "/api/staff/otto/rotations"
        a_id, b_id = (f"{row['id']}:{day}" for row in (a,b))
        body = dict(rotation=a_id, registration=tail, planning_method="auto", confirmed=True, request_key="rotation-a")
        assert observer.post(path, headers=headers, json=dict(body, action="review")).status_code == 403
        review = json_ok(staff.post(path, headers=headers, json=dict(body, action="review")))
        assert review["release"]["planning_method"] == "preferred"
        assert [line["awb"] for line in review["release"]["shipments"]] == [awb]
        assert review["release"]["payload_reconciliation"]["new_lbs"] == 4000
        a_dispatch = dict(body, action="dispatch", review=review["review"])
        json_ok(staff.post(path, headers=headers, json=a_dispatch))
        json_ok(staff.post(path, headers=headers, json=a_dispatch))
        points_csv.write_text("key,ident,lat,lon,scope,region\npac,PACFIX,42.1,168.1,enroute,\n")
        store.stage([(source,declaration(version="fixture-2"))],"PAC0001",2)
        second_dataset = store.status()["staged"]["id"]
        store.change("activate","PAC0001",3,second_dataset)
        unchanged = json_ok(staff.get(routing + "?id=" + route))
        assert unchanged["route"]["points"][1][:2] == [41.1,168.1]
        assert unchanged["routing"]["data"]["navigation_reference"]["dataset"]["id"] == first_dataset
        store.change("rollback","PAC0001",4,first_dataset)
        json_ok(staff.post(routing, headers=headers, json=dict(id=route, version=1, action="archive")))
        blocked = staff.post(path, headers=headers, json=dict(body, action="review", rotation=b_id))
        assert blocked.status_code == 409
        other_body = dict(body, rotation=b_id, registration=other, request_key="rotation-b", first_plan="simbrief")
        assert staff.post(path, headers=headers, json=dict(other_body, action="review")).status_code == 409
        estimated = json_ok(staff.post(path, headers=headers, json=dict(other_body, action="review", first_plan=None)))
        gross = estimated["release"]["loadsheet"]["totals"]["loaded_payload_lbs"]
        document = simbrief_document(A, "PAC7001", other, "B77F", gross, at, points=[[41.1,168.1]])
        document["general"]["flight_number"] = "5100"
        imported = json_ok(staff.post("/api/staff/otto/plan", headers=headers,
                            json=dict(other_body, action="import", raw=json.dumps(document))))
        other_body["first_plan_token"] = imported["plan_token"]
        second = json_ok(staff.post(path, headers=headers, json=dict(other_body, action="review")))
        assert [line["awb"] for line in second["release"]["shipments"]] == [other_awb]
        assert second["release"]["planning_method"] == "simbrief"
        json_ok(staff.post(path, headers=headers, json=dict(other_body, action="dispatch", review=second["review"])))

        def tick(when):
            clock.return_value = when
            return otto.advance(A.db, A.app.logger, clock=clock, context=vars(A))

        assert tick(at) == (2,0)
        with closing(A.db()) as con:
            jobs = {row["instance"]:row for row in con.execute("SELECT * FROM otto_rotation_dispatch")}
            first_id = jobs[a_id]["flight"]
            flight = con.execute("SELECT * FROM otto_flights WHERE id=?", (first_id,)).fetchone()
            first_detail = json.loads(flight["detail"])
            assert first_detail["nav_plan"]["identity"] == route
            original_units = first_detail["booking"]["dispatch"]["positions"]
            assert original_units[0]["tare_lbs"] > 0
            assert otto.live_plans(con, [first_id])[first_id]["points"][1][:3] == [41.1,168.1,"PACFIX"]
            assert con.execute("SELECT reserved_booking_key FROM cargo_shipments WHERE id=?", (sid,)).fetchone()[0] == "OTTO:"+first_id
            assert not A.va.claim_airframe(con, tail, "B77F", "VHHH")
        clock.return_value += 600
        json_ok(staff.post(f"/api/staff/otto/{first_id}/expedite", headers=headers,
                           json={"confirmed":True,"reason":"Exercise shortened arrival lifecycle"}), 202)
        assert tick(clock.return_value) == (2,0)
        with closing(A.db()) as con:
            row = con.execute("SELECT * FROM otto_rotation_dispatch WHERE instance=?", (a_id,)).fetchone()
            ready = row["next_at"]
            assert row["status"] == "ground" and ready == clock.return_value+90*60
            record = cargo_revenue.diagnostic(con, sid)
            assert (record["awb"],record["status"],record["station"],record["recognized_cents"]) == (awb,"BOOKED","PANC",0)
            assert con.execute("SELECT reserved_booking_key FROM cargo_shipments WHERE id=?", (sid,)).fetchone()[0] == "ROT:"+a_id
            assert warehouses.onboard_cargo(con)[sid]["station"] == "PANC"
            available = warehouses.physical_inventory(con)["PANC"]
            assert available[1] >= 4000  # Local freight remains on the shed floor.
            assert warehouses.admission_inventory(con, "PANC")["PANC"] == available
            assert warehouses.admission_inventory(con)["PANC"] == available
            assert local_sid in {row["id"] for row in cargo_network.waiting_transfers(con, "PANC", clock.return_value)}
            assert not A.va.claim_airframe(con, tail, "B77F", "PANC")
        assert tick(ready-1) == (0,0)
        # Staff publishes a restriction after the first sector; the unflown
        # sector must hold without moving, offloading or recognizing its AWB.
        import airspace_policy
        json_ok(staff.post("/api/staff/airspace/enforcement", json={"enabled": True}))
        zone = dict(id="through-cargo-fixture", name="Isolated technical stop", effective=ready, expires=None,
                    level="restricted", pct=0, airports=["PANC"], prefixes=[])
        assert not A.cargo_network.dispatch_enabled(A.settings())
        assert not A.cargo_supply.allocation_enabled(A.settings())
        with closing(A.db()) as con, con:
            airspace_policy.append(con, zone, "published", "test", "publish")
        assert tick(ready) == (1,0)
        with closing(A.db()) as con, con:
            held = con.execute("SELECT status,issue FROM otto_rotation_dispatch WHERE instance=?", (a_id,)).fetchone()
            assert held["status"] == "hold" and "restrict" in held["issue"].lower()
            assert warehouses.onboard_cargo(con)[sid]["station"] == "PANC"
            assert cargo_revenue.diagnostic(con, sid)["recognized_cents"] == 0
            airspace_policy.append(con, zone, "disabled", "test", "disable")
        json_ok(staff.post(path, headers=headers, json=dict(rotation=a_id, action="retry", confirmed=True,
                                                            reason="Isolated policy cleared")))
        # Simulate an operational failure between releases. The committed through
        # AWB remains aboard until the hold is explicitly resolved.
        with closing(A.db()) as con, con:
            con.execute("UPDATE otto_policy SET enabled=0")
        assert tick(ready) == (1,0)
        with closing(A.db()) as con, con:
            assert con.execute("SELECT status FROM otto_rotation_dispatch WHERE instance=?", (a_id,)).fetchone()[0] == "hold"
            assert con.execute("SELECT reserved_booking_key FROM cargo_shipments WHERE id=?", (sid,)).fetchone()[0] == "ROT:"+a_id
            con.execute("UPDATE otto_policy SET enabled=1")
        json_ok(staff.post(path, headers=headers, json=dict(rotation=a_id, action="retry", confirmed=True,
                                                            reason="Isolated recovery")))
        from test_daily_cargo import switch

        for key in ("ordinary_cargo_enabled", "strategic_cargo_enabled", "departure_backed_cargo",
                    "unified_persistent_cargo"):
            switch(staff, key, False)
        restart = """
import sys
from unittest.mock import patch
import app as A
with patch.object(A.time, 'time', return_value=float(sys.argv[1])) as clock:
    result = A.otto.advance(A.db, A.app.logger, clock=clock, context=vars(A))
    assert result == (2, 0), result
"""
        subprocess.run([sys.executable, "-c", restart, str(ready)], check=True,
                       env={**os.environ, "PAC_DATA_DIR":str(A.DATA), "PAC_STAGING":"1"})
        with closing(A.db()) as con:
            state = dict(con.execute("SELECT * FROM otto_rotation_dispatch WHERE instance=?", (a_id,)).fetchone())
            assert state["status"] == "flight", state["issue"]
            next_id = con.execute("SELECT flight FROM otto_rotation_dispatch WHERE instance=?", (a_id,)).fetchone()[0]
            onward = con.execute("SELECT * FROM otto_flights WHERE id=?", (next_id,)).fetchone()
            assert onward["registration"] == tail
            continued = json.loads(onward["detail"])
            assert continued["booking"]["cargo_transfer_ids"] == [sid]
            assert continued["booking"]["dispatch"]["positions"] == original_units
            assert continued["booking"]["dispatch"]["retained_buildup"] is True
            assert continued["payload_reconciliation"]["through_lbs"] == 4000
        tick(onward["in_at"])
        with closing(A.db()) as con:
            due = con.execute("SELECT in_at FROM otto_flights WHERE registration=?", (other,)).fetchone()[0]
        tick(due)
        with closing(A.db()) as con, con:
            next_departure = con.execute("SELECT next_at FROM otto_rotation_dispatch WHERE instance=?", (b_id,)).fetchone()[0]
            con.execute("UPDATE airframes SET status='Maintenance' WHERE reg=?", (other,))
        tick(next_departure)
        with closing(A.db()) as con:
            held = con.execute("SELECT status,issue FROM otto_rotation_dispatch WHERE instance=?", (b_id,)).fetchone()
            assert held["status"] == "hold" and "available" in held["issue"]
            assert con.execute("SELECT reserved_booking_key FROM cargo_shipments WHERE id=?", (other_sid,)).fetchone()[0] == "ROT:"+b_id
        json_ok(staff.post(path, headers=headers, json=dict(rotation=b_id, action="cancel", confirmed=True,
                                                            reason="Synthetic tail maintenance")))
        with closing(A.db()) as con:
            record = cargo_revenue.diagnostic(con, sid)
            assert record["status"].startswith("DELIVERED")
            assert (record["station"], record["awb"], record["remaining_cents"]) == ("KCVG", awb, 0)
            assert len(record["effects"]) == 1
            recent = lanes.compute(con, clock.return_value, include_otto=True, rotation_history=True)
            assert recent[("VHHH","KCVG")]["service_flights"] == 1
            assert ("VHHH","PANC") not in recent and ("PANC","KCVG") not in recent
            assert schedule_rotations.instance(con, a_id)["status"] == "completed"
            values = json_ok(staff.get(path))["rotations"]
            report = next(row for row in values if row["instance"] == a_id)["results"]
            assert report["sectors"] == 2 and report["cost"] > 0
            assert schedule_rotations.instance(con, b_id)["status"] == "interrupted"
            restored = con.execute("SELECT status,reserved_booking_key,current_station FROM cargo_shipments WHERE id=?",
                                   (other_sid,)).fetchone()
            assert tuple(restored) == ("HELD_AT_STATION", None, "PANC")
            assert con.execute("SELECT COUNT(*) FROM cargo_movements WHERE shipment_id=? AND event_type='ROTATION_OFFLOADED'",
                               (other_sid,)).fetchone()[0] == 1

def test_estimated_holds_when_detour_cannot_clear():
    import pytest
    import otto_navigation
    from otto_planning import AirspaceError

    a = dict(icao="VHHH", lat=22.31, lon=113.92)
    b = dict(icao="PANC", lat=61.18, lon=-149.99)
    blocked = dict(level="restricted", restricted_airport=False, zones=[], text="Synthetic restricted crossing.")
    context = {"flight_zone":lambda mission, route, **timing:blocked}
    with pytest.raises(AirspaceError, match="No compliant"):
        otto_navigation.estimated(context, dict(origin=a,destination=b), lambda route: True)
    direct = otto_navigation.geometry(a,b,[],method="estimated")
    assert 4000 < direct["distance_nm"] < 5000
