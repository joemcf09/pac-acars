"""The diagnostic profile is a distinct authorized release, never the backup."""

from contextlib import closing
from datetime import datetime
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import sqlite3
from zipfile import ZipFile

import pytest

import diagnostic_backups as D
from test_cargo_legacy_reconciliation import UNITS, warehouse
from test_soc_operations import setup
from test_staff_schedules import PASSWORD
from tools import cargo_inventory_audit, cargo_integrity, cargo_schema_audit
import cargo_reconciliation
import cargo_legacy


SECRET = "PRI-VATE-password-token-api-private-key@example.invalid"
SCRIPT = {"password": SECRET, "api_key": SECRET, "webhook": {"token": SECRET}}


def clients(app, tmp_path, monkeypatch):
    import auth
    import company

    monkeypatch.setattr(app, "DB_PATH", tmp_path / "operational.sqlite")
    monkeypatch.setattr(app, "DATA", tmp_path)
    monkeypatch.setattr(app, "BACKUP_DIR", tmp_path / "backups")
    owner, ordinary, _, observer, _ = setup(app)
    with closing(app.db()) as con, con:
        for callsign, staff in [("PAC0101", 1), ("PAC0102", 0), ("PAC0103", 0)]:
            con.execute("INSERT INTO pilots(id,name,status,staff) VALUES (?,?,'Active',?)", (callsign, SECRET, staff))
        company.assign(con, "PAC0102", "ceo")
        company.assign(con, "PAC0103", "fleet_mgr")
    visitors = []
    for pid in ("PAC0101", "PAC0102", "PAC0103"):
        auth._set_password(pid, PASSWORD)
        client = app.app.test_client()
        assert client.post("/api/auth/login", json={"pilot_id": pid, "password": PASSWORD}).status_code == 200
        visitors.append(client)
    return owner, *visitors, ordinary, observer


def token(client):
    response = client.get(D.BASE)
    assert response.status_code == 200, response.get_json()
    return response.get_json()["confirmation"]


def download(client, confirmation, profile="cargo", **kwargs):
    return client.post(D.BASE + "/download",
                       data={"profile": profile, "confirmation": confirmation, "reviewed": "yes"}, **kwargs)


def test_projected_download_omits_auth_and_preserves_operational_joins(tmp_path, monkeypatch):
    import app as A

    combined, admin, ceo, fleet, pilot, observer = clients(A, tmp_path, monkeypatch)
    monkeypatch.setattr(A, "settings", lambda: {"unified_persistent_cargo": True, "bridge_url": SECRET, **SCRIPT})
    with closing(A.db()) as con, con:
        warehouse(con, "fixture-awb", "901-29148254", UNITS, status="BOOKED")
        item = dict(awb="901-29148254", shipment_id="fixture-awb", weight_lbs=41_299, pieces=381,
                    unit_details=UNITS, consignee={"contact": SECRET}, **SCRIPT)
        document = {"requested_at": 100, "mission":{"destination":{"icao":"PANC","address":SECRET}},
                    "dispatch": {"shipments":[item],"secret":SCRIPT}, **SCRIPT}
        con.execute("INSERT INTO bookings(pilot_id,requested_at,data) VALUES ('PAC0002',100,?)", (json.dumps(document),))
        con.execute("INSERT INTO acars_checkpoints VALUES ('PAC0002',100,?)", (json.dumps({"requested_at":100,**SCRIPT}),))
        con.execute("""UPDATE cargo_shipments SET reserved_booking_key='PAC0002:100',reserved_previous_status='AT_STATION',
            consignee=?,data=json_patch(data,?) WHERE id='fixture-awb'""", (SECRET,json.dumps(SCRIPT)))
        route_reason = ("The commercial unloading point cannot serve this destination under "
                        "the current route and cargo rules.")
        route_exclusion = dict(awb="901-29148254", origin="KCVG", destination="KAFW", gross_weight_lbs=41_299,
                               kind="route", reason=route_reason)
        con.execute("INSERT INTO pireps(filed_at,pilot_id,status,detail) VALUES (101,'PAC0002','Delivered',?)",
                    (json.dumps({"dispatch":{"shipments":[item]},
                        "cargo_manifest_exclusions":[route_exclusion, route_exclusion | {"reason": SECRET}], **SCRIPT}),))
        con.execute("CREATE TABLE old_recovery (value TEXT)")
        con.execute("INSERT INTO old_recovery VALUES (?)", (SECRET * 400,))
        con.execute("DROP TABLE old_recovery")
    response = download(admin, token(admin), buffered=True)
    assert response.status_code == 200, response.get_json()
    assert "no-store" in response.headers["Cache-Control"]
    with ZipFile(BytesIO(response.data)) as archive:
        assert set(archive.namelist()) == {"diagnostic.sqlite", "diagnostic-manifest.json", "settings.json", "network.json"}
        manifest = json.loads(archive.read("diagnostic-manifest.json"))
        assert manifest["profile"] == "cargo" and manifest["notice"] == D.TITLE
        datetime.fromisoformat(manifest["captured_at"])
        for member in archive.namelist():
            contents = archive.read(member)
            assert SECRET.encode() not in contents
            if member in manifest["members_sha256"]:
                assert sha256(contents).hexdigest() == manifest["members_sha256"][member]
        assert json.loads(archive.read("settings.json")) == {"unified_persistent_cargo": True}
        db = tmp_path / "review.sqlite"
        db.write_bytes(archive.read("diagnostic.sqlite"))
    with closing(D.readonly(db)) as con:
        tables = cargo_reconciliation.tables_in(con)
        assert not ({"pilots","api_keys","sessions","old_recovery"} & tables)
        assert con.execute("PRAGMA freelist_count").fetchone()[0] == 0
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        owner, stamp = con.execute("SELECT pilot_id,requested_at FROM bookings").fetchone()
        reserved, awb = con.execute("SELECT reserved_booking_key,awb FROM cargo_shipments").fetchone()
        assert cargo_legacy.owner_identity(reserved) == cargo_legacy.owner_identity(f"{owner}:{stamp}")
        assert awb == "901-29148254"
        assert owner != "PAC0002" and con.execute("SELECT pilot_id FROM acars_checkpoints").fetchone()[0] == owner
        exclusions = json.loads(con.execute("SELECT detail FROM pireps").fetchone()[0])["cargo_manifest_exclusions"]
        assert exclusions == [route_exclusion, route_exclusion | {"reason": "Review original eligibility evidence"}]
        when = datetime.fromisoformat(manifest["captured_at"]).timestamp()
        inventory = cargo_inventory_audit.reconcile(con, ["KDFW"], when, settings={"unified_persistent_cargo":True})
        assert inventory["stations"]["KDFW"]["inventory"]["physical_lbs"] == 41_299
        assert inventory["diagnostic_export"]["profile"] == "cargo"
        assert cargo_reconciliation.inspect(con, when)["summary"]["examined"] == 1
        assert not any(item["issue"] == "booked_without_owning_booking" for item in cargo_integrity.inspect(con,when)["findings"])
        assert cargo_schema_audit.inspect(con)["objects"]
    assert list((tmp_path / ".diagnostic-exports").iterdir()) == []
    for client in (ceo, admin):
        assert client.get("/api/staff/backup/download").status_code == 403
        assert client.post("/api/staff/backup/restore").status_code == 403
    assert combined.post("/api/staff/backup/restore",
                         data={"backup": (BytesIO(response.data),"diagnostic.zip")}).status_code == 400
    system = download(ceo, token(ceo), "system", buffered=True)
    assert system.status_code == 200
    with ZipFile(BytesIO(system.data)) as archive:
        assert json.loads(archive.read("diagnostic-manifest.json"))["profile"] == "system"
        assert b"cargo_shipments" not in archive.read("diagnostic.sqlite")
        system_db = tmp_path / "system.sqlite"
        system_db.write_bytes(archive.read("diagnostic.sqlite"))
    with closing(D.readonly(system_db)) as con, pytest.raises(ValueError, match="Use the Cargo Integrity"):
        cargo_integrity.inspect(con, when)
    for client in (fleet, pilot, observer, A.app.test_client()):
        assert client.get(D.BASE).status_code in (401,403)
        assert download(client, "bad").status_code in (401,403)


def test_export_and_storage_leave_cargo_and_activation_unchanged(tmp_path, monkeypatch):
    import app as A

    _, admin, *_ = clients(A, tmp_path, monkeypatch)
    monkeypatch.setattr(A, "SETTINGS_PATH", tmp_path / "settings.json")
    A.save_json(A.SETTINGS_PATH, {"unified_persistent_cargo": True})
    saved = A.SETTINGS_PATH.read_bytes()
    tracked = ("cargo_shipments", "cargo_movements", "cargo_commercial_terms",
               "cargo_commercial_effects", "cargo_manifest_repairs", "company_ledger")

    def evidence():
        with closing(D.readonly(A.DB_PATH)) as con:
            return {table: list(map(tuple, con.execute(f"SELECT * FROM {table}"))) for table in tracked}

    with closing(A.db()) as con, con:
        warehouse(con, "existing-awb", "901-29148254", UNITS, status="BOOKED")
    before = evidence()
    allocation, dispatch = A.cargo_supply.ALLOCATION_SETTING, A.cargo_network.DISPATCH_SETTING
    assert A.settings()[allocation] is A.settings()[dispatch] is False
    confirmation = token(admin)
    analysis = admin.post(D.BASE + "/analysis", headers={"X-Diagnostic-Confirmation": confirmation})
    assert analysis.status_code == 200
    response = download(admin, confirmation, buffered=True)
    assert response.status_code == 200
    with ZipFile(BytesIO(response.data)) as archive:
        config = json.loads(archive.read("settings.json"))
        assert config[allocation] is config[dispatch] is False
    assert evidence() == before
    assert A.SETTINGS_PATH.read_bytes() == saved
    assert A.settings()[allocation] is A.settings()[dispatch] is False


def test_authorization_is_current_and_the_download_has_no_retrieval_url(tmp_path, monkeypatch):
    import app as A
    combined, admin, ceo, *_ = clients(A, tmp_path, monkeypatch)
    first = token(admin)
    assert download(ceo, first).status_code == 403
    assert download(admin, first, headers={"Origin":"https://elsewhere.invalid"}).status_code == 403
    assert download(admin, "invalid").status_code == 403
    assert admin.get(D.BASE+"/download").status_code == 405
    assert admin.get(D.BASE+"/download/../../operational.sqlite").status_code == 404
    assert A.app.test_client().get(D.BASE,headers={"Authorization":"Bearer fake-token"}).status_code == 401
    with monkeypatch.context() as context:
        context.setattr(D, "PREVIEW_SECONDS", -1)
        assert download(admin, first).status_code == 403
    revoke = token(ceo)
    with closing(A.db()) as con, con:
        con.execute("DELETE FROM roles WHERE pilot_id='PAC0102' AND role='ceo'")
    assert download(ceo, revoke).status_code == 403

    active = download(admin, token(admin), buffered=False)
    assert active.status_code == 200
    assert download(combined, token(combined)).status_code == 409
    assert combined.get(D.BASE+"/progress").get_json() == {}
    active.close()
    assert list((tmp_path / ".diagnostic-exports").iterdir()) == []
    assert download(combined, token(combined), buffered=True).status_code == 200


def test_wal_storage_and_fail_closed_schema_and_disk(tmp_path, monkeypatch):
    import app as A
    _, admin, *_ = clients(A, tmp_path, monkeypatch)
    A.BACKUP_DIR.mkdir()
    history = A.BACKUP_DIR / "20261227-180000-startup"
    history.mkdir()
    (history / "backup-complete.json").write_text("{}")
    (history / "logbook.db").write_bytes(b"0"*1024)
    with closing(A.db()) as connection:
        assert connection.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
        with connection:
            connection.execute("CREATE TABLE unused_large (raw)")
            connection.execute("INSERT INTO unused_large VALUES (zeroblob(300000))")
        usage = admin.get(D.BASE).get_json()
        assert usage["files"]["main"]["bytes"] == A.DB_PATH.stat().st_size
        assert usage["files"]["-wal"]["bytes"] == Path(str(A.DB_PATH)+"-wal").stat().st_size > 0
        assert usage["backup_bytes"] == 1026
        assert usage["reusable_bytes"] == usage["pages"]["freelist_count"]*usage["pages"]["page_size"]
        headers = {"X-Diagnostic-Confirmation":usage["confirmation"]}
        analysis = admin.post(D.BASE+"/analysis", headers=headers)
        assert analysis.status_code == 200
        if analysis.json["available"]:
            assert any(row["name"] == "unused_large" and row["bytes"] >= 300000 for row in analysis.json["objects"])
        with connection:
            connection.execute("ALTER TABLE cargo_movements RENAME COLUMN event_key TO unexpected")
        result = download(admin, token(admin), buffered=True)
        assert result.status_code == 503
    assert list((tmp_path / ".diagnostic-exports").iterdir()) == []
    with monkeypatch.context() as context:
        disk = D.shutil.disk_usage
        context.setattr(D.shutil, "disk_usage", lambda path: disk(path)._replace(free=1))
        assert download(admin, token(admin)).status_code == 503
    assert list((tmp_path / ".diagnostic-exports").iterdir()) == []


def test_dbstat_fallback_is_explicit():
    class WithoutDbstat:
        def set_progress_handler(self, *args):
            pass

        def execute(self, statement):
            raise sqlite3.OperationalError("no such table: dbstat")

        def close(self):
            pass

    assert D.analyze("ignored", connect=lambda _: WithoutDbstat())["available"] is False


def test_wal_capture_allows_human_and_otto_and_stock_writes(tmp_path, monkeypatch):
    import app as A
    import acars_checkpoints
    import cargo_orders
    import otto
    from otto_fixtures import dispatch_body, stock, submit
    from test_cargo_intelligence import setup as stock_setup

    monkeypatch.setattr(A, "DB_PATH", tmp_path / "concurrent.sqlite")
    staff, confirmation = stock_setup(A)
    import time
    now = time.time()
    frame, = stock(A, 1, now=now, origin="KCVG", destination="KCLT", aircraft="B738F")
    identity, _, release = submit(staff, confirmation, dispatch_body("PAC1022", frame))
    with closing(A.db()) as con, con:
        assert con.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
        con.execute("INSERT INTO pilots(id,name,joined,status) VALUES ('PAC0150','Fixture pilot',?,'Active')", (now-60,))
        con.execute("INSERT INTO bookings(pilot_id,requested_at,data) VALUES ('PAC0150',?,'{}')", (now,))
    original_guard = D.guard
    writes = []

    def exercise_during_capture(*args, **kwargs):
        if not writes:
            with closing(A.db()) as con, con:
                assert acars_checkpoints.save(con, "PAC0150", {"requested_at":now,"record":{"phase":"TAXI_OUT"}})
            assert otto.advance(A.db, A.app.logger, clock=lambda: release["planned_out"] + 1)[0] == 1
            assert A.stock_cargo_orders(background=True, release_reservations=False) is not None
            writes.append(True)
        return original_guard(*args, **kwargs)

    monkeypatch.setattr(A, "ROUTES", {"PAC1022":A.ROUTES["PAC1022"]})
    monkeypatch.setattr(D, "guard", exercise_during_capture)
    captured = tmp_path / "capture.sqlite"
    import time as clock
    D.online_snapshot(A.DB_PATH, captured, clock.monotonic() + 30)
    with closing(D.readonly(captured)) as con:
        assert con.execute("SELECT status FROM otto_flights WHERE id=?", (identity,)).fetchone()[0] == "Committed"
        assert acars_checkpoints.load(con, "PAC0150", now) is None
        assert cargo_orders._stock_clock(con)[0] == 0
    with closing(D.readonly(A.DB_PATH)) as con:
        assert con.execute("SELECT status FROM otto_flights WHERE id=?", (identity,)).fetchone()[0] == "Enroute"
        assert acars_checkpoints.load(con, "PAC0150", now)
        assert cargo_orders._stock_clock(con)[0] > 0
