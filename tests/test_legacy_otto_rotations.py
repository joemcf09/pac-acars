"""Exercise the packaged Pacific gateway programme through the shared Otto engine."""

from contextlib import closing
from datetime import datetime, timezone
import json
import os
import sqlite3
import subprocess
import sys
from unittest.mock import patch

from otto_fixtures import otto_accounts, policy, simbrief_document, stock
from test_soc_operations import setup
from test_staff_schedules import PASSWORD, URL, json_ok


PROGRAMMES = "/api/staff/programmes"
ROTATIONS = "/api/staff/otto/rotations"
PACIFIC = ["VHHH", "PANC", "KCVG", "PANC", "VHHH"]


def enable(app, staff):
    features = json_ok(staff.get("/api/staff/features"))
    flag = next(item for item in features["features"] if item["id"] == "unified_persistent_cargo")
    json_ok(staff.post("/api/staff/features", headers={"X-Staff-Feature-Confirmation":features["confirmation"]},
                       json=dict(id=flag["id"], revision=flag["revision"], enabled=True, confirmed=True,
                                 reason="Synthetic legacy Otto acceptance")))
    return {"X-Otto-Confirmation": policy(staff, True, 12)}


def review_body(programme):
    return dict(action="operational_review", id=programme, revision=1, expected_review=None,
                stops=[dict(kind=kind, minutes=minutes) for kind, minutes in
                       (("technical", 90), ("commercial", 120), ("technical", 75))],
                types=["B77F"], programme_only=False)


def soc_services(app, staff, day, *, ambiguous=False, timed=False):
    headers = {"X-Schedule-CSRF": json_ok(staff.get(URL + "/workspace"))["csrf"]}
    refs = []
    routes = ["PAC7001", "PAC7008", "PAC1469", "PAC7014", *(["PAC7001"] if ambiguous else [])]
    if timed:
        routes.append("PAC7001")
    for index, route in enumerate(routes):
        source = app.ROUTES[route]
        leg = dict(route=route, origin=source["origin"]["icao"], destination=source["destination"]["icao"],
                   block=source["target_block_min"], types=["B77F"])
        terms = dict(name=source["title"], namespace="SOC", basis="utc", start=day.isoformat(),
                     scheduling_model="basic", aircraft_assignment="restricted", legs=[leg],
                     numbers={"basic": 5200+index})
        # A second candidate may use the same airports under its own independently published service.
        if index >= 4:
            terms["name"] += " · Extra" if index == 4 else " · Timed"
            leg["route"] = ""
        if timed and index == len(routes) - 1:
            leg["departure"] = "00:30"
            terms.update(scheduling_model="advanced", end=day.isoformat(), numbers={str(day.weekday()):5200+index})
        refs.append(json_ok(staff.post(URL + "/drafts", json={"terms":terms}, headers=headers), 201))
    publication = dict(selection=refs, effective=day.isoformat())
    result = json_ok(staff.post(URL + "/publication-preview", json=publication, headers=headers))
    assert result.get("token"), result
    json_ok(staff.post(URL + "/publish", json=dict(publication, token=result["token"]), headers=headers))
    return refs, headers


def test_pacific_duty_custody_cutover_and_conversion():
    import airspace_policy
    import app as A
    import cargo_revenue
    import otto
    import schedule_rotations

    day = datetime.now(timezone.utc).date()
    at = datetime.combine(day, datetime.min.time(), timezone.utc).timestamp() + 600
    with patch.object(A.time, "time", return_value=at) as clock:
        staff, pilot, _, observer, _ = setup(A)
        headers = enable(A, staff)
        accounts = otto_accounts(A, PASSWORD)
        dispatcher = A.app.test_client()
        json_ok(dispatcher.post("/api/auth/login", json=dict(pilot_id=accounts["dispatcher"], password=PASSWORD)))
        dheaders = {"X-Otto-Confirmation":json_ok(dispatcher.get("/api/staff/otto"))["confirmation"]}
        catalog = json_ok(staff.get(PROGRAMMES))
        pheaders = {"X-Programme-CSRF":catalog["csrf"]}
        programmes = {row["id"]: row for row in catalog["programmes"]}
        assert programmes["R1"]["legs"] == PACIFIC and programmes["R1"]["series"] == 9000
        assert programmes["ATW"]["kind"] == "tour" and "csrf" not in json_ok(observer.get(PROGRAMMES))
        assert staff.post(PROGRAMMES, headers=pheaders, json=review_body("ATW")).status_code == 400
        assert observer.post(PROGRAMMES, headers=pheaders, json=review_body("R1")).status_code == 403
        original = json_ok(staff.get(ROTATIONS))
        assert original["mode"] == "legacy" and not original["opportunities"]
        assert {row["id"] for row in original["blocked"]} >= {"R1", "R2"}

        _, sheaders = soc_services(A, staff, day, ambiguous=True, timed=True)
        convert = dict(action="legacy_preview", programme="R1", start=day.isoformat())
        assert observer.post(URL + "/rotation", headers=sheaders, json=convert).status_code == 403
        assert staff.post(URL + "/rotation", headers=sheaders, json=convert).status_code == 400
        invalid = review_body("R1")
        invalid["stops"][1]["kind"] = ""
        assert staff.post(PROGRAMMES, headers=pheaders, json=invalid).status_code == 400
        json_ok(staff.post(PROGRAMMES, headers=pheaders, json=review_body("R1")))
        with patch.object(A, "settings", return_value=A.settings() | {"simplified_daily_cargo": True}), \
                closing(A.db()) as con:
            projected = [item for item in A.commercial_connectivity(con, at, days=1)
                         if item.get("id", "").startswith("ROT-LANE:R1:")]
            assert {(item["origin"]["icao"], item["destination"]["icao"]) for item in projected} == {
                ("VHHH", "KCVG"), ("KCVG", "VHHH"),
            }
            assert all([sector["destination"]["icao"] for sector in item["rotation_path"]][0] == "PANC"
                       for item in projected)
            rules = A.settings()
            config = A.cargo_management.current(con, rules, A.cargo_orders.policy(rules))[0]
            supply = A.cargo_daily.build(con, projected, A.FLEET, config, at,
                lambda route, code: A.stock_payload_limit(route, code, con=con))
            assert set(supply) == {("VHHH", "KCVG"), ("KCVG", "VHHH")}
            con.execute("BEGIN IMMEDIATE")
            A.cargo_daily.replenish(con, supply, projected, A.FLEET,
                {"id": A.cargo_orders.ORDER_PILOT, "name": "PAC Operations", "rank": "Dispatch"}, rules, config, at)
            assert {tuple(row) for row in con.execute("SELECT DISTINCT origin,destination FROM cargo_shipments")} == {
                ("VHHH", "KCVG"), ("KCVG", "VHHH"),
            }
            con.rollback()
        open_mapping = json_ok(staff.post(URL + "/rotation", headers=sheaders, json=convert))
        options = open_mapping["mappings"][0]["choices"]
        assert len(options) == 3 and "review" not in open_mapping
        mixed_choice = next(row["id"] for row in options if row["model"] == "advanced")
        mixed = json_ok(staff.post(URL + "/rotation", headers=sheaders, json=dict(convert, mappings={"0":mixed_choice})))
        assert mixed["operating_days"] == 1 and not mixed["warnings"], mixed
        assert mixed["mappings"][3]["resolved_offset"] == 1
        mapping = {"0":next(row["id"] for row in options if row["model"] == "basic")}
        checked = json_ok(staff.post(URL + "/rotation", headers=sheaders, json=dict(convert, mappings=mapping)))
        assert checked["operating_days"] == 1 and not checked["warnings"], checked
        cmd = dict(convert, action="legacy_convert", review=checked["review"], mappings=mapping)
        saved = json_ok(staff.post(URL + "/rotation", headers=sheaders, json=cmd))
        assert json_ok(staff.post(URL + "/rotation", headers=sheaders, json=cmd))["existing"]["id"] == saved["id"]
        with closing(A.db()) as con:
            assert con.execute("SELECT COUNT(*) FROM soc_service").fetchone()[0] == 6
            terms = json.loads(con.execute("SELECT terms FROM soc_rotation WHERE id=?", (saved["id"],)).fetchone()[0])
            assert terms["status"] == "draft" and terms["aircraft_types"] == ["B77F"]
            assert [leg["stop"] for leg in terms["legs"]] == ["technical","commercial","technical","commercial"]
            assert [leg["turn"] for leg in terms["legs"]] == [0,90,120,75]
            assert not con.execute("SELECT 1 FROM soc_rotation_instance").fetchone()
            human_before = dict(con.execute("SELECT mission_id,leg FROM operational_programme_leg WHERE programme_id='R1'"))
            original_counts = {table: con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                               for table in ("pireps", "wallet", "operational_programme_leg")}

        tail, outbound, awb = stock(A, 1, now=at, destination="KCVG")[0]
        _, return_id, _ = stock(A, 1, now=at, origin="KCVG", destination="VHHH")[0]
        _, panc_final, _ = stock(A, 1, now=at, destination="PANC")[0]
        _, panc_local, _ = stock(A, 1, now=at, origin="PANC", destination="KCVG")[0]
        duty = json_ok(dispatcher.get(ROTATIONS))["opportunities"][0]
        assert duty["legacy_source"]["id"] == "R1" and duty["routing"] == PACIFIC
        assert tail in {row["reg"] for row in duty["tails"]}
        body = dict(rotation=duty["id"], registration=tail, planning_method="estimated")
        preview = lambda **fields: dispatcher.post(ROTATIONS, headers=dheaders, json=dict(body, action="review", **fields))
        assert observer.post(ROTATIONS, headers=headers, json=dict(body, action="review")).status_code == 403
        # A restriction that starts after the first departure still applies to
        # the projected PANC–KCVG sector. Preview must fail before any commitment.
        enforcement = "/api/staff/airspace/enforcement"
        json_ok(staff.post(enforcement, json={"enabled": True}))
        zone = dict(id="legacy-duty-test", name="Test KCVG restriction", level="restricted", pct=0,
                    effective=at + 3600, airports=["KCVG"], prefixes=[])
        with closing(A.db()) as con, con:
            airspace_policy.append(con, zone, "published", "test", "publish")
        restricted = preview()
        assert restricted.status_code == 409 and "Sector 2" in restricted.json["error"], restricted.json
        assert zone["name"] in restricted.json["error"], restricted.json
        with closing(A.db()) as con:
            assert not con.execute("SELECT 1 FROM otto_flights").fetchone()
        json_ok(staff.post(enforcement, json={"enabled": False}))
        with patch("acmi_fleet.committed", return_value=True):
            assert b"commercially committed" in preview().data
        with closing(A.db()) as con, con:
            con.execute("UPDATE airframes SET status='Maintenance' WHERE reg=?", (tail,))
        assert preview().status_code == 409
        with closing(A.db()) as con, con:
            con.execute("UPDATE airframes SET status='Available' WHERE reg=?", (tail,))
        assert preview(first_plan="simbrief").status_code == 409
        loaded = json_ok(preview())["release"]["loadsheet"]["totals"]["loaded_payload_lbs"]
        ofp = simbrief_document(A, "PAC7001", tail, "B77F", loaded, at, points=[[41.1,168.1]])
        ofp["general"]["flight_number"] = "9001"
        accepted = json_ok(dispatcher.post("/api/staff/otto/plan", headers=dheaders,
            json=dict(body, action="import", first_plan="simbrief", raw=json.dumps(ofp))))
        reviewed = json_ok(preview(first_plan="simbrief", first_plan_token=accepted["plan_token"]))
        assert reviewed["release"]["planning_method"] == "simbrief"
        assert [row["number"] for row in reviewed["duty"]] == list(human_before)
        assert [row["awb"] for row in reviewed["release"]["shipments"]] == [awb]
        order = dict(body, action="dispatch", review=reviewed["review"], confirmed=True, request_key="pacific-demo",
                     first_plan="simbrief", first_plan_token=accepted["plan_token"])
        assert json_ok(dispatcher.post(ROTATIONS, headers=dheaders, json=order))["instance"] == duty["id"]
        assert json_ok(dispatcher.post(ROTATIONS, headers=dheaders, json=order))["instance"] == duty["id"]

        def tick(value):
            clock.return_value = value
            result = otto.advance(A.db, A.app.logger, clock, context=vars(A))
            assert result[1] == 0
            return result[0]

        def state():
            with closing(A.db()) as con:
                return dict(con.execute("SELECT * FROM otto_rotation_dispatch WHERE instance=?", (duty["id"],)).fetchone())

        def current():
            with closing(A.db()) as con:
                return dict(con.execute("SELECT * FROM otto_flights WHERE id=?", (state()["flight"],)).fetchone())

        delivered = []
        for step in range(4):
            row = current()
            assert row["registration"] == tail and row["flight_number"] == f"PAC{9001+step}"
            assert (row["dep"], row["arr"]) == tuple(PACIFIC[step:step+2])
            assert tick(max(clock.return_value, row["out_at"])) == 1 or row["status"] == "Enroute"
            tick(row["in_at"])
            with closing(A.db()) as con:
                item = cargo_revenue.diagnostic(con, outbound if step < 2 else return_id)
                if step % 2 == 0:
                    assert item["status"] == "BOOKED" and item["recognized_cents"] == 0
                    assert con.execute("SELECT reserved_booking_key FROM cargo_shipments WHERE id=?", (outbound if step < 2 else return_id,)).fetchone()[0] == "ROT:"+duty["id"]
                    assert {panc_final, panc_local}.isdisjoint({ship["shipment_id"] for ship in json.loads(row["detail"])["booking"]["dispatch"]["shipments"]})
                else:
                    assert item["status"] == "DELIVERED" and item["recognized_cents"] > 0
                    delivered.append(item["recognized_cents"])
            if step == 3:
                break
            parked = state()
            assert parked["status"] == "ground" and parked["next_at"] == row["in_at"] + [90,120,75][step]*60
            assert tick(parked["next_at"] - 1) == 0
            if step == 0:
                # Cutover while the aircraft still holds the sealed AWB.
                with closing(A.db()) as con, con:
                    con.execute("UPDATE soc_operating_mode SET mode='soc' WHERE id=1")
                    con.execute("UPDATE otto_policy SET enabled=0")
                assert json_ok(dispatcher.get(ROTATIONS))["mode"] == "soc"
                rejected = preview(rotation=duty["id"].replace("-1:", "-2:"))
                assert rejected.status_code == 409 and b"SOC is authoritative" in rejected.data
                fresh = {"X-Programme-CSRF":json_ok(staff.get(PROGRAMMES))["csrf"]}
                json_ok(staff.post(PROGRAMMES, headers=fresh,
                    json=dict(action="retire", id="R1", expected=1)))
                assert not any(r["id"] == "R1" for r in json_ok(pilot.get("/api/bootstrap"))["rotations"])
                assert tick(parked["next_at"]) == 1 and state()["status"] == "hold"
                with closing(A.db()) as con, con:
                    con.execute("UPDATE otto_policy SET enabled=1")
                json_ok(dispatcher.post(ROTATIONS, headers=dheaders,
                    json=dict(action="retry", rotation=duty["id"], reason="Synthetic restart recovery", confirmed=True)))
                subprocess.run([sys.executable, "-c", """
import sys
from unittest.mock import patch
import app
with patch.object(app.time, 'time', return_value=float(sys.argv[1])) as clock:
    assert app.otto.advance(app.db, app.app.logger, clock, context=vars(app)) == (2, 0)
""", str(parked["next_at"])], check=True, env={**os.environ, "PAC_DATA_DIR":str(A.DATA), "PAC_STAGING":"1"})
            else:
                assert tick(parked["next_at"]) == 2
        assert state()["status"] == "completed"
        with closing(A.db()) as con:
            assert dict(con.execute("SELECT mission_id,leg FROM operational_programme_leg WHERE programme_id='R1'")) == human_before
            physical = con.execute("SELECT * FROM otto_flights ORDER BY out_at").fetchall()
            assert len(physical) == 4
            assert sum(json.loads(row["settlement"])["cargo_revenue"]["revenue_cents"] for row in physical) == sum(delivered)
            assert sum(row["revenue"] for row in physical) == sum(round(value/100) for value in delivered)
            assert all(row["cost"] > 0 for row in physical)
            assert con.execute("SELECT revision FROM legacy_rotation_review WHERE programme='R1'").fetchone()[0] == 1
            assert not con.execute("PRAGMA foreign_key_check").fetchall()
            markets = schedule_rotations.commercial_reports(con, at, clock.return_value)
            assert list(markets.values()).count((None,None)) == 2
            assert {value for value in markets.values() if value != (None,None)} == {("VHHH","KCVG"),("KCVG","VHHH")}
            for table, size in original_counts.items():
                assert con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == size
            assert con.execute("SELECT status FROM cargo_shipments WHERE id=?", (panc_final,)).fetchone()[0] == "AT_STATION"
        history = json_ok(staff.get(ROTATIONS))
        assert any(job["instance"] == duty["id"] and job["results"]["sectors"] == 4 for job in history["rotations"])
        with closing(A.db()) as con, con:
            con.execute("UPDATE soc_operating_mode SET mode='legacy' WHERE id=1")
        assert json_ok(staff.get(ROTATIONS))["mode"] == "legacy"
        assert not json_ok(staff.get(ROTATIONS))["opportunities"]


def test_instance_upgrade_preserves_existing_execution():
    import schedule_rotations as rotations

    with closing(sqlite3.connect(":memory:")) as con, con:
        con.executescript("""
            CREATE TABLE soc_rotation(id TEXT PRIMARY KEY);
            CREATE TABLE operational_programme(id TEXT PRIMARY KEY);
            CREATE TABLE soc_rotation_instance(
                id TEXT PRIMARY KEY, rotation TEXT NOT NULL REFERENCES soc_rotation(id), service_day TEXT NOT NULL,
                version INTEGER NOT NULL, plan TEXT NOT NULL, asset TEXT NOT NULL, aircraft TEXT NOT NULL, pilot TEXT,
                status TEXT NOT NULL, updated INTEGER NOT NULL, UNIQUE(rotation,service_day));
            CREATE TABLE soc_rotation_execution(
                instance TEXT NOT NULL REFERENCES soc_rotation_instance(id), sector INTEGER NOT NULL,
                status TEXT, booking TEXT, report INTEGER, arrived INTEGER, payload INTEGER, PRIMARY KEY(instance,sector)
            ) WITHOUT ROWID;
            INSERT INTO soc_rotation VALUES('fixture');
            INSERT INTO soc_rotation_instance VALUES('fixture:2027-01-01','fixture','2027-01-01',1,'{}','asset','B77F',NULL,'active',1);
            INSERT INTO soc_rotation_execution VALUES('fixture:2027-01-01',0,'booked','flight',NULL,NULL,NULL);
        """)
        rotations.migrate(con)
        rotations.migrate(con)
        assert con.execute("SELECT rotation FROM soc_rotation_instance").fetchone() == ("fixture",)
        assert con.execute("SELECT instance,booking FROM soc_rotation_execution").fetchone() == ("fixture:2027-01-01","flight")
        assert not con.execute("PRAGMA foreign_key_check").fetchall()
