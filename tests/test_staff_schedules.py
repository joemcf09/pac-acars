"""Isolated calendar, permissions, persistence and publication regressions for SOC-01."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import io
import csv
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import zipfile
import time
from itsdangerous.timed import TimestampSigner
from threading import Barrier

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
URL = "/api/staff/schedules"
SIM_TIME = int(datetime(2027, 1, 3, 18, tzinfo=timezone.utc).timestamp())
PASSWORD = "Scheduling-Integration-123"


def example(name="Twilight loop", namespace="SOC", number=410):
    return dict(name=name, namespace=namespace, basis="local", start="2027-01-04", end="2027-01-31",
                numbers={"0": number, "2": number + 2, "4": number}, legs=[
                    dict(origin="KCVG", destination="KORD", departure="22:30", block=75, types=["B738F"]),
                    dict(origin="KORD", destination="KCVG", departure="23:30", block=75, turn=30, types=["B738F"]),
                ])


def json_ok(result, code=200):
    assert result.status_code == code, (result.status_code, result.data[:2000])
    return result.get_json()


def resource_snapshot(db):
    with closing(db()) as con:
        return {table: list(map(tuple, con.execute(f"SELECT * FROM {table}"))) for table in (
            "bookings", "pireps", "pirep_effects", "airframes",
            "cargo_shipments", "company_ledger", "wallet", "system_flights",
        )}


def exercise(app, folder):
    import auth
    import company
    import schedule_admin
    import schedule_calendar as cal
    import schedule_csv
    import schedules as store
    from staff_capabilities import SCHEDULE_VIEW

    staff = app.app.test_client()
    json_ok(staff.post("/api/auth/setup", json={"password": PASSWORD}))
    with closing(app.db()) as con, con:
        for number in range(2, 7):
            con.execute("INSERT INTO pilots(id,name,status) VALUES(?,?,'Active')",
                        (f"PAC{number:04d}", f"Scheduling test {number}"))
        con.execute("""INSERT INTO bookings(pilot_id,data,requested_at) VALUES('PAC0006',?,777)""",
                    (json.dumps(dict(mission=app.ROUTES["PAC1022"], aircraft="B733F", requested_at=777)),))
        company.assign(con, "PAC0004", "staff_observer")
    for number in range(2, 7):
        auth._set_password(f"PAC{number:04d}", PASSWORD)

    def sign_in(number):
        client = app.app.test_client()
        json_ok(client.post("/api/auth/login", json={"pilot_id": f"PAC{number:04d}", "password": PASSWORD}))
        return client

    # Exercise the real role editor, including prerequisite grants.
    roles = json_ok(staff.get("/api/staff/roles"))
    role_headers = {"X-Role-CSRF": roles["csrf_token"]}
    for number, label, grants in (
        (2, "Schedule planner", [SCHEDULE_VIEW, "schedules.flights.create", "schedules.flights.edit", "schedules.flights.import", "schedules.flights.discard"]),
        (3, "Schedule publisher", [SCHEDULE_VIEW, "schedules.flights.publish", "schedules.flights.retire"]),
        (5, "Schedule export clerk", [SCHEDULE_VIEW, "schedules.flights.export"]),
    ):
        payload = dict(operation="create", title=label, grants=grants, stipend_cents=0)
        response = staff.post("/api/staff/roles/catalogue", json=payload,
                              headers=role_headers)
        assert response.status_code == 201 or response.status_code == 200, response.data[:1400]
        key = response.get_json()["role_id"]
        json_ok(staff.post("/api/staff/roles", headers=role_headers, json={"pilot_id": f"PAC{number:04d}", "role": key}))

    planner, publisher, observer, exporter, pilot = [sign_in(n) for n in range(2, 7)]
    actors = [staff, planner, publisher, exporter]
    headers = {client: {"X-Schedule-CSRF": json_ok(client.get(URL + "/workspace"))["csrf"]} for client in actors}

    def post(client, path, data, code=200):
        return json_ok(client.post(URL + path, json=data, headers=headers.get(client, {})), code)

    assert pilot.get(URL).status_code == 403
    assert observer.get(URL + "/workspace").status_code == 403
    assert observer.get(URL + "/export").status_code == 403
    assert observer.get(URL + "/template").status_code == 403
    assert publisher.get(URL + "/export").status_code == 403
    assert exporter.get(URL + "/export").status_code == 200
    post(observer, "/drafts", {"terms": example()}, 403)
    post(publisher, "/edits", {}, 403)
    post(planner, "/publish", {}, 403)
    assert staff.post(URL + "/drafts", json={"terms": example()}).status_code == 403

    boot = json_ok(pilot.get("/api/bootstrap"))
    operational = resource_snapshot(app.db)
    assert len(boot["routes"]) == len(app.ROUTES) == 1078
    terms = dict(example(), customer="Example Cargo", contract_id="acmi-test-001")
    with patch.object(schedule_admin, "time", SimpleNamespace(time=lambda: SIM_TIME)):
        first = post(planner, "/drafts", {"terms": terms}, 201)
        assert json_ok(observer.get(URL))["services"] == []
        assert observer.get(URL + "/service/" + first["id"]).status_code == 404
        selected = [first]
        payload = {"selection": selected, "effective": "2027-01-04", "action": "publish"}
        plan = post(planner, "/validate", payload)
        assert not plan["errors"] and plan["total"] == 24 and plan["counts"]["add"] == 24, plan
        assert [datetime.fromtimestamp(row["dep"], timezone.utc).isoformat() for row in plan["projected"][:2]] == [
            "2027-01-05T03:30:00+00:00", "2027-01-05T05:30:00+00:00"]
        assert not json_ok(publisher.get(URL + "/timetable?start=2027-01-04&end=2027-01-12"))["sectors"]
        token = post(publisher, "/publication-preview", payload)["token"]
        assert token
        with patch.object(store, "_apply_sectors", side_effect=ValueError("Synthetic write failure")):
            post(publisher, "/publish", dict(payload, token=token), 400)
        assert not json_ok(observer.get(URL))["services"]
        result = post(publisher, "/publish", dict(payload, token=token))
        assert result["counts"]["add"] == 24
        policy = json_ok(staff.get(URL + "/workspace"))
        custom = post(staff, "/policy", dict(mode="zone", airport="KJFK", zone="America/New_York", epoch=policy["epoch"]))
        assert custom["zones"]["KJFK"] == "America/New_York"
        for airport in ("KCVG", "PANC", "KMIA", "LIMC", "VHHH", "OMDW"):
            assert cal.validate_zone(custom["zones"][airport])
        assert result == post(publisher, "/publish", dict(payload, token=token))
        visible = json_ok(observer.get(URL))
        assert visible["coverage"] == "2027-02-01"
        assert visible["services"][0]["version"] is None and "customer" not in visible["services"][0]["terms"]
        assert "contract_id" not in visible["services"][0]["terms"]
        assert not json_ok(observer.get(URL + "?q=acmi-test-001"))["services"]
        dated_csv = exporter.get(URL + "/export?format=timetable&start=2027-01-04&end=2027-01-07")
        assert dated_csv.status_code == 200
        sectors_csv = list(csv.DictReader(io.StringIO(dated_csv.get_data(as_text=True))))
        assert sectors_csv and all(r["contract_id"] == "acmi-test-001" and r["customer"] == "Example Cargo"
                                   for r in sectors_csv)
        published = json_ok(observer.get(URL + "/timetable?start=2027-01-04&end=2027-01-31"))["sectors"]
        assert len(published) == 24
        current = resource_snapshot(app.db)
        assert current == operational, [name for name in current if current[name] != operational[name]]
        assert json_ok(pilot.get("/api/bootstrap"))["routes"] == boot["routes"]
        booking_after = json_ok(pilot.get("/api/bootstrap"))["booking"]
        assert booking_after["mission"]["id"] == boot["booking"]["mission"]["id"] == "PAC1022"

        # Legitimate seasonal reuse and incompatible overlapping use.
        duplicate = post(planner, "/drafts", {"terms": dict(terms, name="Overlap")}, 201)
        collides = post(publisher, "/publication-preview", dict(payload, selection=[duplicate]))
        assert not collides["token"] and "conflicts with" in collides["errors"][0]["message"]
        seasonal = post(planner, "/copy", {"selection": [dict(id=first["id"], version=2)], "mode": "season", "days": 35}, 201)
        different = post(publisher, "/publication-preview", dict(payload, selection=[seasonal], effective="2027-02-08"))
        assert different["token"], different["errors"]
        reversed_item = post(planner, "/copy", {"selection": [seasonal], "mode": "reverse"}, 201)
        for copied in (seasonal, reversed_item):
            copied_terms = json_ok(planner.get(URL + "/service/" + copied["id"]))["draft"]
            assert copied_terms["customer"] == "Example Cargo" and copied_terms["contract_id"] == "acmi-test-001"
        assert copied_terms["legs"][0]["origin"] == "KCVG"
        post(planner, "/edits", {"selection": [duplicate, seasonal], "days": 7})
        post(planner, "/edits", {"selection": [duplicate, seasonal], "days": 7}, 409)

        # Policy, weekday suggestion and customer-specific reservations.
        ws = json_ok(staff.get(URL + "/workspace"))
        for block in [dict(first=700, last=720, reserved=False), dict(first=700, last=703, reserved=True)]:
            post(staff, "/policy", dict(block, mode="range", epoch=ws["epoch"], namespace="SOC", parity="any"))
            ws = json_ok(staff.get(URL + "/workspace"))
        gen = post(planner, "/numbers", {"selection": [reversed_item], "weekday": 0, "parity": "odd"})
        assert gen["number"] == 705 and gen["return_number"] == 706
        # Keep existing services redeemable by explicitly broadening policy around earlier values.
        post(staff, "/policy", dict(mode="range", epoch=ws["epoch"], namespace="SOC", first=400, last=500,
                                    parity="any", reserved=False))

        terms["exceptions"] = [dict(date="2027-01-06", action="skip")]
        terms["legs"][0]["departure"] = "22:20"
        older_client = {key: value for key, value in terms.items() if key not in ("customer", "contract_id")}
        saved = post(planner, "/edits", {"selection": [dict(id=first["id"], version=2)], "terms": older_client})["schedules"][0]
        post(planner, "/edits", {"selection": [dict(id=first["id"], version=2)], "terms": terms}, 409)
        revision = dict(payload, selection=[saved], effective="2027-01-06")
        preview = post(publisher, "/publication-preview", revision)
        assert preview["counts"]["withdraw"] == 2 and preview["counts"]["revise"] > 0
        post(publisher, "/publish", dict(revision, token=preview["token"]))
        updated = json_ok(observer.get(URL + "/timetable?start=2027-01-04&end=2027-01-31"))["sectors"]
        old_by_id = {r["id"]: r for r in published}
        assert {r["id"] for r in updated} == set(old_by_id)
        assert all(row["dep"] == old_by_id[row["id"]]["dep"] for row in updated if row["service_day"] < "2027-01-06")
        assert sum(row["state"] == "withdrawn" for row in updated) == 2

        rota = dict(name="Night turn", start="2027-01-04", end="2027-01-09", weekdays=[0], aircraft="B738F",
                    legs=[dict(service=first["id"], leg=1), dict(service=first["id"], leg=2, turn=60)])
        view = post(planner, "/rotation", {"action": "preview", "terms": rota})
        assert view["sectors"][1]["ground"] == 45 and "45 ground minutes" in view["warnings"][0]
        assert view["metrics"]["calendar_days"] == 6 and view["metrics"]["block_hours_per_day"] == 0.42
        overnight = dict(rota, end="2027-01-04", legs=[rota["legs"][0], dict(rota["legs"][1],offset=4)])
        stats = post(planner,"/rotation",{"action":"preview","terms":overnight})["metrics"]
        assert stats["through_utc"]=="2027-01-09" and stats["calendar_days"]==6, stats
        assert stats["block_hours_per_day"]==round(2.5/6,2)
        post(planner, "/rotation", {"action": "save", "terms": rota})
        assert "asset" not in json_ok(observer.get(URL + "/rotations"))["rotations"][0]["terms"]

        alt = dict(example(name="Alternate type", namespace="TYPES", number=64), basis="utc",
                   start="2027-01-05", end="2027-01-05", numbers={"1": 64},
                   aircraft_assignment="restricted",
                   legs=[dict(origin="KORD", destination="KCVG", departure="06:00", block=75, types=["B733F"])])
        other = post(planner, "/drafts", {"terms": alt}, 201)
        alt_cmd = dict(payload, selection=[other], effective="2027-01-05")
        alt_preview = post(publisher, "/publication-preview", alt_cmd)
        post(publisher, "/publish", dict(alt_cmd, token=alt_preview["token"]))
        mixed = dict(rota, aircraft="", legs=[dict(service=first["id"], leg=1),
                                            dict(service=other["id"], leg=1, offset=1, turn=60)])
        warning = post(planner, "/rotation", {"action": "preview", "terms": mixed})["warnings"]
        assert any("No common aircraft type" in item for item in warning), warning

        # CSV dry run is all-or-nothing and applies exactly once.
        aircraft = app.programme_fleet()
        valid = cal.definition(example(name="=CSV fixture", namespace="TEST", number=65), app.AIRPORTS,
                               app.ROUTES, aircraft, {row["name"] for row in app.DIVISIONS})
        valid_source = schedule_csv.write([("fixture", valid)])
        old_template = io.StringIO(newline="")
        csv.writer(old_template).writerows(row[:len(schedule_csv.LEGACY_FIELDS)] for row in csv.reader(io.StringIO(valid_source)))
        assert post(planner, "/import", {"action": "preview", "csv": old_template.getvalue()})["token"]
        invalid_source = valid_source.replace("B738F", "MISSING", 1)
        rejected = post(planner, "/import", {"action": "preview", "csv": invalid_source})
        assert rejected["errors"][0]["field"] == "types/divisions" and not rejected["token"]
        preview = post(planner, "/import", {"action": "preview", "csv": valid_source})
        assert preview["token"] and preview["count"] == 1, preview
        command = dict(action="apply", csv=valid_source, token=preview["token"])
        applied = post(planner, "/import", command)
        assert applied["count"] == 1 and post(planner, "/import", command) == applied
        assert json_ok(planner.get(URL + "/service/" + applied["drafts"][0]["id"]))["draft"]["name"] == "=CSV fixture"

        second = dict(valid, namespace="EXTRA", name="Second imported service")
        pair_csv = schedule_csv.write([("owner-a", dict(valid, namespace="OWNER")), ("owner-b", second)])
        first_dry = post(planner, "/import", {"action": "preview", "csv": pair_csv})
        first_import = post(planner, "/import", dict(action="apply", csv=pair_csv, token=first_dry["token"]))
        assert first_import["count"] == 2
        old_cookie = planner.get_cookie("pac_session")
        with patch.object(TimestampSigner, "get_timestamp", return_value=int(time.time()) + 2):
            next_dry = post(planner, "/import", {"action": "preview", "csv": pair_csv})
            assert next_dry["token"] != first_dry["token"]
            repeated = post(planner, "/import", dict(action="apply", csv=pair_csv, token=next_dry["token"]))
        planner.set_cookie("pac_session", old_cookie.value)
        assert repeated["count"] == 0 and repeated["summary"]["unchanged"] == 2, repeated
        modified_csv = schedule_csv.write([("owner-a", dict(valid, namespace="OWNER", name="Updated label"))])
        modified = post(planner, "/import", dict(action="preview", csv=modified_csv))
        assert modified["rows"][0]["status"] == "modified" and modified["summary"]["skipped"] == 1
        drafts_to_discard = first_import["drafts"]
        post(observer, "/discard", dict(selection=drafts_to_discard, confirmed=True), 403)
        post(publisher, "/discard", dict(selection=drafts_to_discard, confirmed=True), 403)
        post(planner, "/discard", dict(selection=drafts_to_discard), 400)
        post(planner, "/discard", dict(selection=[drafts_to_discard[0], dict(drafts_to_discard[1], version=3)], confirmed=True), 409)
        assert json_ok(planner.get(URL + "/service/" + drafts_to_discard[0]["id"]))["draft"]
        discarded = post(planner, "/discard", dict(selection=drafts_to_discard, confirmed=True))
        assert len(discarded["discarded"]) == 2
        assert planner.get(URL + "/service/" + drafts_to_discard[0]["id"]).status_code == 404

        current_release = json_ok(planner.get(URL + "/service/" + first["id"]))
        pending = post(planner, "/edits", dict(selection=[dict(id=first["id"], version=current_release["version"])],
                                             terms=terms))["schedules"][0]
        old_sectors = json_ok(planner.get(URL + "/timetable?start=2027-01-04&end=2027-01-31&service=" + first["id"]))["sectors"]
        result = post(planner, "/discard", dict(selection=[pending], confirmed=True))
        assert result["discarded"][0]["retained_revision"] == 2
        detail = json_ok(planner.get(URL + "/service/" + first["id"]))
        assert detail["draft"] is None and detail["history"][0]["action"] == "discard_draft"
        assert all(row["terms"]["contract_id"] == "acmi-test-001" and row["terms"]["customer"] == "Example Cargo"
                   for row in detail["revisions"])
        new_sectors = json_ok(planner.get(URL + "/timetable?start=2027-01-04&end=2027-01-31&service=" + first["id"]))["sectors"]
        assert old_sectors == new_sectors
        exact = schedule_csv.write([(first["id"], detail["revisions"][0]["terms"])])
        assert post(planner, "/import", dict(action="preview", csv=exact))["rows"][0]["status"] == "identical_published"
        commercial = dict(valid, namespace="ACMITEST", customer="Example Cargo", contract_id="acmi-test-001")
        unsafe_csv = schedule_csv.write([("acmi-import", commercial)])
        unsafe_preview = post(planner, "/import", dict(action="preview", csv=unsafe_csv))
        assert not unsafe_preview["token"] and "Restricted aircraft assignment" in unsafe_preview["errors"][0]["message"]
        commercial_csv = schedule_csv.write([("acmi-import", dict(commercial, aircraft_assignment="restricted"))])
        commercial_preview = post(planner, "/import", dict(action="preview", csv=commercial_csv))
        imported = post(planner, "/import", dict(action="apply", csv=commercial_csv, token=commercial_preview["token"]))
        imported_id = imported["drafts"][0]["id"]
        exported = exporter.get(URL + "/export?ids=" + imported_id)
        assert exported.status_code == 200
        row = next(csv.DictReader(io.StringIO(exported.get_data(as_text=True))))
        assert row["service_key"] == imported_id and row["contract_id"] == "acmi-test-001" and row["customer"] == "Example Cargo"
        assert post(planner, "/import", dict(action="preview", csv=exported.get_data(as_text=True)))["rows"][0]["status"] == "identical_draft"
        issued = dict(payload, selection=imported["drafts"])
        post(publisher, "/publish", dict(issued, token=post(publisher, "/publication-preview", issued)["token"]))
        selector = f"/export?format=timetable&service={imported_id}&start=2027-01-04&end=2027-01-17"

        def commercial_sectors():
            data = exporter.get(URL + selector)
            assert data.status_code == 200
            return {row["id"]: row for row in csv.DictReader(io.StringIO(data.get_data(as_text=True)))}

        before_contract = commercial_sectors()
        issued_detail = json_ok(planner.get(URL + "/service/" + imported_id))
        amendment = dict(issued_detail["revisions"][0]["terms"], contract_id="acmi-test-002")
        updated_draft = post(planner, "/edits", dict(selection=[issued_detail], terms=amendment))["schedules"]
        amendment_cmd = dict(payload, selection=updated_draft, effective="2027-01-08")
        amendment_preview = post(publisher, "/publication-preview", amendment_cmd)
        assert amendment_preview["counts"]["revise"] > 0 and amendment_preview["token"]
        post(publisher, "/publish", dict(amendment_cmd, token=amendment_preview["token"]))
        after_contract = commercial_sectors()
        assert before_contract and before_contract.keys() == after_contract.keys()
        for key, value in after_contract.items():
            assert value["departure_utc"] == before_contract[key]["departure_utc"]
            assert value["contract_id"] == ("acmi-test-001" if value["service_day"] < "2027-01-08" else "acmi-test-002")

        # Independent staff previews racing on the same file cannot create duplicate drafts.
        race_csv = schedule_csv.write([("race-csv", dict(valid, namespace="CSVRACE"))])
        csv_commands = [(client, dict(action="apply", csv=race_csv, token=post(
            client, "/import", dict(action="preview", csv=race_csv))["token"])) for client in (staff, planner)]
        import_gate = Barrier(2)

        def apply_csv(entry):
            client, command = entry
            import_gate.wait()
            return post(client, "/import", command)["count"]

        with ThreadPoolExecutor(2) as workers:
            assert sorted(workers.map(apply_csv, csv_commands)) == [0, 1]

        # Two previews on one generation. Only one overlapping publication wins.
        racers = [post(planner, "/drafts", {"terms": example(name=f"Race {i}", namespace="RACE")}, 201) for i in range(2)]
        cmds = [dict(payload, selection=[row]) for row in racers]
        for cmd in cmds:
            cmd["token"] = post(publisher, "/publication-preview", cmd)["token"]
        barrier = Barrier(2)

        def submit(cmd):
            session = app.app.test_client()
            cookie = publisher.get_cookie("pac_session")
            session.set_cookie("pac_session", cookie.value)
            barrier.wait()
            return session.post(URL + "/publish", json=cmd, headers=headers[publisher]).status_code

        with ThreadPoolExecutor(2) as workers:
            assert sorted(workers.map(submit, cmds)) == [200, 409]
        retire = dict(payload, action="retire", effective="2027-01-12", reason="Winter coverage", selection=[dict(id=first["id"], version=6)])
        post(planner, "/withdrawal-preview", retire, 403)
        retired = post(publisher, "/withdrawal-preview", retire)
        assert retired["counts"]["withdraw"] > 0
        post(publisher, "/withdraw", dict(retire, token=retired["token"]))
        restore = dict(retire, action="restore", selection=[dict(id=first["id"], version=7)])
        retirement = post(publisher, "/publication-preview", restore)
        assert retirement["counts"]["reinstate"] > 0
        post(publisher, "/publish", dict(restore, token=retirement["token"]))
        far = post(planner, "/drafts", {"terms": dict(example(namespace="OTHER"), start="2027-03-22", end="2027-04-30")}, 201)
        far_command = dict(payload, selection=[far], effective="2027-03-22")
        token = post(publisher, "/publication-preview", far_command)["token"]
        assert post(publisher, "/publish", dict(far_command, token=token))["counts"]["add"] == 0
        assert post(publisher, "/extend", {})["added"] == 0

    with patch.object(schedule_admin, "time", SimpleNamespace(time=lambda: SIM_TIME + 50 * 86400)):
        extension = post(publisher, "/extend", {})
        assert extension["added"] > 0
        assert post(publisher, "/extend", {})["added"] == 0
    current = resource_snapshot(app.db)
    assert current == operational, [name for name in current if current[name] != operational[name]]
    assert json_ok(staff.get(URL + "/service/" + first["id"]))["revisions"][0]["rev"] == 4

    # Backup/restore preserves all dated IDs. Existing backup schema is additive.
    extra = folder / "reopened.sqlite"
    with closing(app.db()) as source, closing(sqlite3.connect(extra)) as restored:
        source.backup(restored)
        restored.row_factory = sqlite3.Row
        original_sectors = [tuple(row) for row in restored.execute(
            "SELECT * FROM soc_sector WHERE service=? ORDER BY id", (first["id"],))]
        # Re-create the owner-tested schema in this disposable copy.
        with restored:
            for operation in ("insert", "update", "delete"):
                restored.execute(f"DROP TRIGGER soc_draft_generation_{operation}")
            restored.execute("DROP TABLE soc_draft_generation")
            restored.execute("DROP TABLE soc_import_source")
            restored.execute("DROP TABLE soc_cancellation")
            restored.execute("DELETE FROM soc_schema WHERE version>1")
        app.prepare_database(restored)
        assert store.generation(restored)[1] == extension["coverage"]
        migrated = [tuple(row) for row in restored.execute(
            "SELECT * FROM soc_sector WHERE service=? ORDER BY id", (first["id"],))]
        assert len(migrated) == 24 and migrated == original_sectors
        assert store.draft_generation(restored) == 0
        assert restored.execute("PRAGMA foreign_key_check").fetchall() == []

    backup = folder / "soc-backup.zip"
    app.full_backup_zip(backup)
    json_ok(staff.post("/api/staff/backup/restore", data={"backup": (io.BytesIO(backup.read_bytes()), backup.name)}))
    assert json_ok(staff.get(URL + "/service/" + first["id"]))["revisions"][0]["rev"] == 4
    with closing(app.db()) as con:
        assert store.generation(con)[1] == extension["coverage"]

    with patch.object(schedule_admin, "time", SimpleNamespace(
            time=lambda: int(datetime(2027, 1, 5, 5, tzinfo=timezone.utc).timestamp()))):
        latest = json_ok(staff.get(URL + "/service/" + first["id"]))
        protected_terms = deepcopy(latest["revisions"][0]["terms"])
        protected_terms["legs"][1]["departure"] = "23:40"
        protected = post(staff, "/edits", dict(terms=protected_terms,
                         selection=[dict(id=first["id"], version=latest["version"])]))["schedules"][0]
        preview = post(staff, "/publication-preview", dict(selection=[protected], effective="2027-01-04"))
        assert not preview["token"] and preview["counts"]["protected"] > 0

    with closing(app.db()) as con, con:
        key = next(row[0] for row in con.execute("SELECT role FROM roles WHERE pilot_id='PAC0002'"))
        company.unassign(con, "PAC0002", key)
    post(planner, "/drafts", {"terms": example()}, 403)

    with closing(app.db()) as con:
        staff_password_hash = con.execute("SELECT password_hash FROM pilots WHERE id='PAC0001'").fetchone()[0]
    legacy_backup = folder / "pre-soc.sqlite"
    for foreign_keys in (False, True):
        legacy = folder / f"legacy-{foreign_keys}.sqlite"

        def connect():
            con = sqlite3.connect(legacy, timeout=10)
            con.row_factory = sqlite3.Row
            con.execute(f"PRAGMA foreign_keys={'ON' if foreign_keys else 'OFF'}")
            return con

        # Build the pre-SOC fixture without claiming current-schema readiness.
        with (closing(connect()) as con, patch.object(store, "migrate"),
              patch.object(app.database_schema, "require_ready_sqlite"),
              patch.object(app.acmi_numbers, "migrate"), patch.object(app.acmi_operations, "migrate")):
            app.prepare_database(con)
            assert not con.execute("SELECT 1 FROM sqlite_master WHERE name='soc_schema'").fetchone()
            if not foreign_keys:
                with con:
                    con.execute("UPDATE pilots SET password_hash=? WHERE id='PAC0001'", (staff_password_hash,))
                with closing(sqlite3.connect(legacy_backup)) as dest:
                    con.backup(dest)
        def migrate(_):
            with closing(connect()) as con:
                app.prepare_database(con)
                assert con.execute("SELECT COUNT(*) FROM soc_airport_zone").fetchone()[0] >= 6
                assert con.execute("SELECT COUNT(*) FROM soc_service").fetchone()[0] == 0

        with ThreadPoolExecutor(2) as workers:
            list(workers.map(migrate, range(2)))

    old_archive = io.BytesIO()
    with zipfile.ZipFile(old_archive, "w") as zf:
        zf.write(legacy_backup, "logbook.db")
        zf.writestr(app.BACKUP_MARK, "{}")
    old_archive.seek(0)
    json_ok(staff.post("/api/staff/backup/restore", data={"backup": (old_archive, "legacy.zip")}))
    json_ok(staff.post("/api/auth/login", json={"pilot_id": "PAC0001", "password": PASSWORD}))
    assert json_ok(staff.get(URL))["services"] == []
    assert len(app.ROUTES) == 1078

    # The standalone worker starts and catches up with no Staff session.
    epoch = datetime(2027, 1, 1, tzinfo=timezone.utc).timestamp()
    def at(days):
        return epoch + days * 86400

    assert store.maintain_timetable(app.db, lambda: at(0))
    headers[staff] = {"X-Schedule-CSRF": json_ok(staff.get(URL + "/workspace"))["csrf"]}
    fx = dict(name="Thirty-day planning", namespace="GROW", validity="indefinite", start="2027-01-01",
              end="", basis="utc", customer_ref="charter:dhl", numbers={str(day):200 for day in range(7)},
              legs=[dict(origin="KCVG", destination="KMIA", departure="18:10", block=150, types=["B738F"])],
              exceptions=[dict(date="2027-01-31", action="skip")],
              suspensions=[dict(start="2027-02-02", end="2027-02-03")])
    with patch.object(schedule_admin, "time", SimpleNamespace(time=lambda: at(0))):
        choice = post(staff, "/drafts", {"terms":fx}, 201)
        args = dict(selection=[choice], effective="2027-01-01", action="publish")
        preview = post(staff, "/publication-preview", args)
        assert preview["counts"]["add"] == 30 and preview["token"], preview["errors"]
        post(staff, "/publish", dict(args, token=preview["token"]))
        dst = dict(fx, name="Indefinite local clock", basis="local", numbers={str(day):250 for day in range(7)},
                   legs=[dict(fx["legs"][0], departure="02:30")],
                   exceptions=[dict(date="2027-03-14",action="skip")], suspensions=[])
        new_dst = post(staff,"/drafts",dict(terms=dst),201)
        cmd = dict(args,selection=[new_dst])
        approval = post(staff,"/publication-preview",cmd)
        assert approval["token"], approval["errors"]
        post(staff,"/publish",dict(cmd,token=approval["token"]))
        frozen = json_ok(staff.get(URL + "/service/" + choice["id"]))["revisions"][0]["terms"]
        assert frozen["end"] is None and frozen["customer_ref"] == "charter:dhl"
        assert frozen["customer"] == "DHL Global Forwarding"
        csv_round_trip = schedule_csv.write([(choice["id"],frozen)])
        assert post(staff,"/import",dict(action="preview",csv=csv_round_trip))["rows"][0]["status"] == "identical_published"
        finite = dict(fx, name="Future conflicting use", validity="seasonal", start="2045-06-07", end="2045-06-08",
                      exceptions=[], suspensions=[])
        far = post(staff, "/drafts", {"terms":finite}, 201)
        assert not post(staff,"/publication-preview",dict(args,selection=[far],effective=finite["start"]))["token"]
        finite.update(name="Future one time", validity="once", start="2027-03-15", end=None, numbers={"0":201})
        one = post(staff,"/drafts",{"terms":finite},201)
        command = dict(args,selection=[one],effective=finite["start"])
        assert post(staff,"/publish",dict(command,token=post(staff,"/publication-preview",command)["token"]))["counts"]["add"] == 0
        seasonal_terms = dict(finite,name="Far seasonal",start="2027-03-15",end="2027-03-17",validity="seasonal",
                              numbers={str(day):202 for day in range(7)})
        seasonal = post(staff,"/drafts",{"terms":seasonal_terms},201)
        command = dict(args,selection=[seasonal],effective=seasonal_terms["start"])
        assert post(staff,"/publish",dict(command,token=post(staff,"/publication-preview",command)["token"]))["counts"]["add"] == 0
        copied = post(staff, "/copy", dict(selection=[dict(id=choice["id"],version=2)], mode="season",
                                             start="2027-07-01",end="2027-07-31"), 201)
        new = json_ok(staff.get(URL+"/service/"+copied["id"]))["draft"]
        assert new["end"]=="2027-07-31" and new["customer_ref"]==frozen["customer_ref"] and frozen["end"] is None
        clocks = post(staff, "/editor-check", dict(clock=dict(basis="local", date="2027-11-07",
                      legs=[dict(origin="KCVG",departure="01:30")])))
        assert [val["utc"][11:16] for val in clocks["folds"][0]] == ["05:30","06:30"]
        conversion = post(staff, "/editor-check", dict(clock=dict(basis="local",date="2027-01-04",convert=True,
                          legs=[dict(origin="KCVG",departure="23:30")])))
        assert conversion == dict(basis="utc",shift=1,legs=[dict(departure="04:30",offset=0)])
        legacy_zip = staff.get(URL+"/export?format=legacy&start=2027-01-02")
        assert legacy_zip.status_code == 200
        with zipfile.ZipFile(io.BytesIO(legacy_zip.data)) as archive:
            rows = [list(csv.DictReader(io.StringIO(archive.read(name).decode()))) for name in archive.namelist()]
            assert all(0 < len(batch) <= cal.MAX_BATCH for batch in rows)
            assert any(row["legacy_route"]=="PAC1022" and row["validity"]=="indefinite" and not row["departure"]
                       for batch in rows for row in batch)
            source = archive.read(archive.namelist()[0]).decode()
            plan = post(staff,"/import",dict(action="preview",csv=source))
            assert plan["token"] and plan["count"]==len(rows[0]), plan["errors"]
            assert post(staff,"/import",dict(action="apply",csv=source,token=plan["token"]))["count"]==len(rows[0])

    def materialized(service):
        with closing(app.db()) as con:
            return {row[0]:row[1] for row in con.execute(
                "SELECT service_day,dep FROM soc_sector WHERE service=?", (service,))}

    initial = materialized(choice["id"])
    assert len(initial)==30 and max(initial)=="2027-01-30"
    weekly = dict(name="Seven-day window", start="2027-01-04", end="2027-01-10", aircraft="B738F",
                  legs=[dict(service=choice["id"],leg=1),dict(service=choice["id"],leg=1,offset=1)])
    for days, completed in ((list(range(7)),7),(list(range(6)),6),([0],1)):
        report = post(staff,"/rotation",dict(action="preview",terms=dict(weekly,weekdays=days)))
        stats = report["metrics"]
        span = 8 if completed==7 else 7
        assert report["days"]==completed and stats["calendar_days"]==span
        assert stats["block_hours_per_day"]==round(5*completed/span,2)
    assert store.maintain_timetable(app.db, lambda:at(1))
    assert materialized(choice["id"])==initial  # The newly covered Jan 31 is explicitly skipped.
    with ThreadPoolExecutor(2) as workers:
        assert any(workers.map(lambda _:store.maintain_timetable(app.db,lambda:at(5)),range(2)))
    assert {"2027-02-01","2027-02-04"} <= materialized(choice["id"]).keys()
    assert not {"2027-02-02","2027-02-03"} & materialized(choice["id"]).keys()
    assert not materialized(one["id"])
    assert store.maintain_timetable(app.db,lambda:at(55))
    assert list(materialized(one["id"]))==["2027-03-15"]
    assert set(materialized(seasonal["id"]))=={"2027-03-15","2027-03-16","2027-03-17"}
    assert max(materialized(choice["id"]))=="2027-03-26"
    assert all(materialized(choice["id"])[day]==dep for day,dep in initial.items())
    with patch.object(cal, "HORIZON_DAYS", 90):
        assert store.maintain_timetable(app.db,lambda:at(56))
    inherited = materialized(choice["id"])
    assert store.maintain_timetable(app.db,lambda:at(57))
    assert materialized(choice["id"])==inherited
    assert set(materialized(seasonal["id"]))=={"2027-03-15","2027-03-16","2027-03-17"}
    with closing(app.db()) as con:
        assert store.generation(con)[1] == store.expected_coverage(at(57)).isoformat()
        assert not store.coverage_health(store.generation(con)[1],at(57))["message"]
    with patch.object(schedule_admin, "time", SimpleNamespace(time=lambda: at(100))):
        assert json_ok(staff.get(URL+"?expiry=expired"))["services"]

    # A later DST gap needs a dated correction but does not stall the healthy schedule.
    assert store.maintain_timetable(app.db,lambda:at(415))
    affected = materialized(new_dst["id"])
    assert {"2028-03-11","2028-03-13"} <= affected.keys() and "2028-03-12" not in affected
    assert "2028-03-12" in materialized(choice["id"])
    with closing(app.db()) as con:
        assert "invalid local departure" in store.coverage_health(store.generation(con)[1],at(415),con)["message"]
        assert con.execute("SELECT COUNT(*) FROM soc_audit WHERE service=? AND action='extension_issue'",
                           (new_dst["id"],)).fetchone()[0] == 1

    # Calendar primitive checks use representative DST and date-line dates.
    assert cal.resolve_clock(cal.local_date("2027-11-07"), "01:30", "America/New_York", 1) - cal.resolve_clock(
        cal.local_date("2027-11-07"), "01:30", "America/New_York", 0) == 3600
    for day, clock, message in (("2027-03-14", "02:30", "does not exist"), ("2027-11-07", "01:30", "ambiguous")):
        try:
            cal.resolve_clock(cal.local_date(day), clock, "America/New_York")
        except ValueError as exc:
            assert message in str(exc)
        else:
            raise AssertionError(day)
    start = cal.resolve_clock(cal.local_date("2027-01-08"), "01:00", "Asia/Tokyo")
    assert cal.local_label(start + 540 * 60, "America/Los_Angeles").startswith("2027-01-07 17:00")
    print("ok scheduling calendar, 24 dated sectors, concurrency, revisions, CSV, scoped roles, restart and legacy migration")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="pac-soc-integration-") as folder:
        os.environ.update(PAC_DATA_DIR=folder, PAC_STAGING="1")
        shutil.copy2(ROOT / "data/runways.json", folder)
        import app
        exercise(app, Path(folder))
