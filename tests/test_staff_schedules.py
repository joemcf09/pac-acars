"""Isolated calendar, permissions, persistence and publication regressions for SOC-01."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import io
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import zipfile
from threading import Barrier

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
URL = "/api/staff/schedules"
SIM_TIME = int(datetime(2026, 12, 21, 18, tzinfo=timezone.utc).timestamp())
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
    for number, label, grants in (
        (2, "Schedule planner", [SCHEDULE_VIEW, "schedules.flights.create", "schedules.flights.edit", "schedules.flights.import"]),
        (3, "Schedule publisher", [SCHEDULE_VIEW, "schedules.flights.publish", "schedules.flights.retire"]),
        (5, "Schedule export clerk", [SCHEDULE_VIEW, "schedules.flights.export"]),
    ):
        payload = dict(operation="create", title=label, grants=grants, stipend_cents=0)
        response = staff.post("/api/staff/roles/catalogue", json=payload,
                              headers={"X-Role-CSRF": roles["csrf_token"]})
        assert response.status_code == 201 or response.status_code == 200, response.data[:1400]
        key = response.get_json()["role_id"]
        json_ok(staff.post("/api/staff/roles", json={"pilot_id": f"PAC{number:04d}", "role": key}))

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
    terms = example()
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
        assert visible["coverage"] == "2027-03-20"
        assert visible["services"][0]["version"] is None and "customer" not in visible["services"][0]["terms"]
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
        assert json_ok(planner.get(URL + "/service/" + reversed_item["id"]))["draft"]["legs"][0]["origin"] == "KCVG"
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
        saved = post(planner, "/edits", {"selection": [dict(id=first["id"], version=2)], "terms": terms})["schedules"][0]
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
        post(planner, "/rotation", {"action": "save", "terms": rota})
        assert "asset" not in json_ok(observer.get(URL + "/rotations"))["rotations"][0]["terms"]

        alt = dict(example(name="Alternate type", namespace="TYPES", number=64), basis="utc",
                   start="2027-01-05", end="2027-01-05", numbers={"1": 64},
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
        invalid_source = valid_source.replace("B738F", "MISSING", 1)
        rejected = post(planner, "/import", {"action": "preview", "csv": invalid_source})
        assert rejected["errors"][0]["field"] == "types/divisions" and not rejected["token"]
        preview = post(planner, "/import", {"action": "preview", "csv": valid_source})
        assert preview["token"] and preview["count"] == 1, preview
        command = dict(action="apply", csv=valid_source, token=preview["token"])
        applied = post(planner, "/import", command)
        assert applied["count"] == 1 and post(planner, "/import", command) == applied
        assert json_ok(planner.get(URL + "/service/" + applied["drafts"][0]["id"]))["draft"]["name"] == "=CSV fixture"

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
        retire = dict(payload, action="retire", effective="2027-01-12", reason="Winter coverage", selection=[dict(id=first["id"], version=4)])
        post(planner, "/withdrawal-preview", retire, 403)
        retired = post(publisher, "/withdrawal-preview", retire)
        assert retired["counts"]["withdraw"] > 0
        post(publisher, "/withdraw", dict(retire, token=retired["token"]))
        restore = dict(retire, action="restore", selection=[dict(id=first["id"], version=5)])
        retirement = post(publisher, "/publication-preview", restore)
        assert retirement["counts"]["reinstate"] > 0
        post(publisher, "/publish", dict(restore, token=retirement["token"]))
        far = post(planner, "/drafts", {"terms": dict(example(namespace="OTHER"), start="2027-03-22", end="2027-04-30")}, 201)
        far_command = dict(payload, selection=[far], effective="2027-03-22")
        token = post(publisher, "/publication-preview", far_command)["token"]
        assert post(publisher, "/publish", dict(far_command, token=token))["counts"]["add"] == 0
        assert post(publisher, "/extend", {})["added"] == 0

    with patch.object(schedule_admin, "time", SimpleNamespace(time=lambda: SIM_TIME + 10 * 86400)):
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
        app.prepare_database(restored)
        assert store.generation(restored)[1] == extension["coverage"]
        assert restored.execute("SELECT COUNT(*) FROM soc_sector WHERE service=?", (first["id"],)).fetchone()[0] == 24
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

        with closing(connect()) as con, patch.object(store, "migrate"):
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
