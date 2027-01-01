"""The diagnostic profile is a distinct authorized release, never the backup."""

from contextlib import closing
from datetime import datetime
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import sqlite3
import time
from zipfile import ZipFile

import diagnostic_backups as D
from test_dc03b_manifest import pieces, warehouse
from test_soc_operations import setup
from test_staff_schedules import PASSWORD
import cargo_reconciliation


SECRET = "PRI-VATE-password-token-api-private-key@example.invalid"
UNITS = pieces([20_000.5, 21_298.5])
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


def test_full_backup_download_owns_and_closes_its_archive(tmp_path, monkeypatch):
    import app as A

    owner, *_ = clients(A, tmp_path, monkeypatch)
    archives = []
    write_backup = A.full_backup_zip

    def record_archive(archive):
        archives.append(archive)
        return write_backup(archive)

    monkeypatch.setattr(A, "full_backup_zip", record_archive)
    with closing(owner.get("/api/staff/backup/download", buffered=False)) as first:
        with closing(owner.get("/api/staff/backup/download", buffered=False)) as second:
            assert first.status_code == second.status_code == 200
            assert archives[0] is not archives[1]
            for response, archive in zip((first, second), archives, strict=True):
                assert not archive.closed
                assert response.cache_control.private and response.cache_control.no_store
                assert response.content_length == len(response.data)
                with ZipFile(BytesIO(response.data)) as output:
                    assert output.testzip() is None
                    assert A.BACKUP_MARK in output.namelist()
    assert all(archive.closed for archive in archives)


def test_projected_download_omits_auth_and_preserves_operational_joins(tmp_path, monkeypatch):
    import app as A

    from tools.audit_station_uld import audit
    from tools.audit_uld_classification import prevalence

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
        dg = dict(un="ID8000", cls="9", sub="", imp="RMD", pieces=4, net="12 kg", cao=False, name=SECRET)
        units = [
            dict(pos="M01", unit="PMC22222PC", uld="PMC", pieces=181, weight_lbs=20000, shc=["ECC", "RMD"],
                 dg="RMD", dg_entry=dg, verified_piece_dimensions_cm=[[115, 140, 92]], contents=SECRET),
            dict(pos="M02", unit="PMC33333PC", uld="PMC", pieces=200, weight_lbs=21299, shc=["ECC", "RMD", SECRET]),
        ]
        packing_evidence = dict(contents="E-commerce parcels", shc=["ECC", "RMD"], unit_details=units,
                                units=["M01", "M02"], packaging_state="repackable", commodity_version="dc04-1")
        position = dict(pos="M01", uld="PMC", unit="PMC22222PC", weight_lbs=20000, tare_lbs=265,
                        loaded_weight_lbs=20265, volume_limit_m3=18.7, consolidation_restriction="dangerous_goods",
                        allocations=[dict(awb=item["awb"], pieces=181, weight_lbs=20000, shc=["ECC", "RMD"])])
        document["dispatch"].update(positions=[position], dg=[dict(dg, pos="M01", awb=item["awb"])],
                                    uld_catalogue_version="2026.12.1",
                                    uld_position_limits={"M01": {"compartment": "main_deck", "height_in": 96,
                                                                "equipment": {"PMC": {"gross_lbs": 15000, "tare_lbs": 265, "cube_m3": 18.7}}}})
        con.execute("UPDATE bookings SET data=? WHERE pilot_id='PAC0002'", (json.dumps(document),))
        con.execute("UPDATE cargo_shipments SET commodity='E-commerce parcels',handling=?,"
                    "data=json_patch(data, ?) WHERE id='fixture-awb'",
                    (json.dumps(["ECC", "RMD"]), json.dumps(packing_evidence)))

        con.execute("""UPDATE cargo_shipments SET reserved_booking_key='PAC0002:100',reserved_previous_status='AT_STATION',
            consignee=?,data=json_patch(data,?) WHERE id='fixture-awb'""", (SECRET,json.dumps(SCRIPT)))
        route_reason = ("The commercial unloading point cannot serve this destination under "
                        "the current route and cargo rules.")
        route_exclusion = dict(awb="901-29148254", origin="KCVG", destination="KAFW", gross_weight_lbs=41_299,
                               kind="route", reason=route_reason)
        con.execute("INSERT INTO pireps(filed_at,pilot_id,status,detail) VALUES (101,'PAC0002','Delivered',?)",
                    (json.dumps({"dispatch":{"shipments":[item]},
                        "cargo_manifest_exclusions":[route_exclusion, route_exclusion | {"reason": SECRET}], **SCRIPT}),))
        warehouse(con, "waiting-awb", "901-29148255", UNITS, gross=50_000)
        con.execute("""UPDATE cargo_shipments SET commodity='Automotive components', handling='["GEN"]',
            data=json_patch(data,?) WHERE id='waiting-awb'""", (json.dumps(
                {"awb_doc": {"packaging": "RETURNABLE STEEL STILLAGES", "dims": [{"n": 381, "l": 61, "w": 58, "h": 49, "notes": SECRET}]},
                 "contents": "Automotive components", "packaging_state": "repackable"}),))
        warehouse(con, "stale-awb", "901-29148256", UNITS, status="BOOKED", source="PAC0002:50")
        warehouse(con, "partner-awb", "901-29148257", UNITS, status="AWAITING_PARTNER")
        pirep, = con.execute("SELECT id FROM pireps").fetchone()
        arrival = (f"PIREP:{pirep}:arrival:partner-awb", pirep)
        con.execute("""INSERT INTO cargo_movements(shipment_id,event_key,event_type,event_time,to_station,status,details,pirep_id)
            VALUES ('partner-awb',?,'FLIGHT_ARRIVAL',101,'KDFW','AWAITING_PARTNER','{}',?)""", arrival)
        con.execute("""INSERT INTO bridge_handoffs(shipment_id,ref,arrival_key,pirep_id,partner,piece,arrived_at)
            VALUES ('partner-awb','AWB-901-29148257',?,?,'PRA',?,101)""",
                    (*arrival, json.dumps({"lb": 41299, "pcs": 381, "note": SECRET})))
        con.execute("""INSERT INTO bridge_pieces(id,pirep_id,ref,status,delivered_at)
            VALUES ('PAC-AWB-901-29148257',?,'AWB-901-29148257','delivered','2026-12-28T10:00:00Z')""", (pirep,))
        con.execute("""INSERT INTO cargo_commercial_terms VALUES
            ('partner-awb','partner-awb','native','KDFW','PANC',300,1,18500,41299,900, 'tariff',100)""")
        con.execute("""INSERT INTO cargo_commercial_effects(operation,shipment_id,lower_bound,upper_bound,amount_cents,recorded_at)
            VALUES (?,'partner-awb',0,1000000,900,101)""", (f"PIREP:{pirep}",))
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
        assert manifest["projection_version"] == 2
        datetime.fromisoformat(manifest["captured_at"])
        for member in archive.namelist():
            contents = archive.read(member)
            assert SECRET.encode() not in contents
            if member in manifest["members_sha256"]:
                assert sha256(contents).hexdigest() == manifest["members_sha256"][member]
        assert json.loads(archive.read("settings.json")) == {"unified_persistent_cargo": True}
        (tmp_path / "settings.json").write_bytes(archive.read("settings.json"))
        (tmp_path / "diagnostic-manifest.json").write_bytes(archive.read("diagnostic-manifest.json"))
        db = tmp_path / "review.sqlite"
        db.write_bytes(archive.read("diagnostic.sqlite"))
    with closing(D.readonly(db)) as con:
        tables = cargo_reconciliation.tables_in(con)
        assert not ({"pilots","api_keys","sessions","old_recovery","cargo_manifest_repairs"} & tables)
        assert con.execute("PRAGMA freelist_count").fetchone()[0] == 0
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        owner, stamp = con.execute("SELECT pilot_id,requested_at FROM bookings").fetchone()
        reserved, awb = con.execute("SELECT reserved_booking_key,awb FROM cargo_shipments WHERE awb='901-29148254'").fetchone()
        assert reserved.split(":") == [owner, str(int(stamp))]
        assert awb == "901-29148254"
        cargo = con.execute("SELECT commodity,handling,data FROM cargo_shipments WHERE awb=?", (awb,)).fetchone()
        assert cargo["commodity"] == "E-commerce parcels"
        assert json.loads(cargo["handling"]) == ["ECC", "RMD"]
        evidence = json.loads(cargo["data"])
        assert evidence["units"] == ["M01", "M02"]
        assert evidence["commodity_version"] == "dc04-1"
        assert evidence["packaging_state"] == "repackable"
        assert evidence["unit_details"][0]["verified_piece_dimensions_cm"] == [[115, 140, 92]]
        assert evidence["unit_details"][0]["dg_entry"] == {k: v for k, v in dg.items() if k != "name"}
        assert evidence["unit_details"][1]["shc"] == ["ECC", "RMD", "Other"]
        assert "contents" not in evidence["unit_details"][0]
        packed = json.loads(con.execute("SELECT data FROM bookings").fetchone()[0])["dispatch"]
        assert packed["uld_catalogue_version"] == "2026.12.1"
        assert packed["uld_position_limits"]["M01"]["equipment"]["PMC"]["tare_lbs"] == 265
        assert packed["positions"][0]["allocations"][0]["awb"] == awb
        assert packed["positions"][0]["consolidation_restriction"] == "dangerous_goods"
        assert packed["dg"][0]["un"] == "ID8000"
        assert owner != "PAC0002" and con.execute("SELECT pilot_id FROM acars_checkpoints").fetchone()[0] == owner
        exclusions = json.loads(con.execute("SELECT detail FROM pireps").fetchone()[0])["cargo_manifest_exclusions"]
        assert exclusions == [route_exclusion, route_exclusion | {"reason": "Review original eligibility evidence"}]
        when = datetime.fromisoformat(manifest["captured_at"]).timestamp()
        report = cargo_reconciliation.inspect(con, when)
        assert report["summary"]["examined"] == 4
        partner = con.execute("""SELECT s.awb, p.delivered_at, e.amount_cents FROM cargo_shipments s
            JOIN bridge_handoffs h ON s.id=h.shipment_id
            JOIN cargo_movements m ON m.event_key=h.arrival_key AND m.shipment_id=s.id
            JOIN bridge_pieces p ON p.id='PAC-AWB-' || s.awb AND p.ref=h.ref
            JOIN cargo_commercial_effects e ON s.id=e.shipment_id AND e.operation='PIREP:' || m.pirep_id""").fetchone()
        assert tuple(partner) == ("901-29148257", "2026-12-28T10:00:00Z", 900)
    recorded_parcels = prevalence(db)["commodity"]["E-commerce parcels"]
    assert recorded_parcels["id8000"] == recorded_parcels["rmd"] == 1
    assert recorded_parcels["legacy_template_candidate"] == 0
    assert "E-commerce parcels" not in prevalence(db, waiting_only=True)["commodity"]
    review_path = tmp_path / "cargo-audit.zip"
    review_path.write_bytes(response.data)
    station = audit(review_path, "KDFW", "PANC")
    assert station["ledger"]["awbs"] == 4
    assert station["observed_on_hand"]["awbs"] == 1
    assert station["on_hand_handling_combinations"] == {"GEN": 1}
    rows = {row["awb"]: row for row in station["records"]}
    assert rows["901-29148254"]["dg_evidence"] == "historical_template_match_review_required"
    assert rows["901-29148254"]["source_groups"][0]["consolidation_restriction"] == "dangerous_goods"
    ordinary = rows["901-29148255"]
    assert ordinary["available_at_station"] and ordinary["integrity"]
    assert ordinary["commodity"] == "Automotive components"
    assert ordinary["shipper_packaging"] == "RETURNABLE STEEL STILLAGES"
    assert ordinary["illustrative_dimensions_cm"] == [{"n": 381, "l": 61, "w": 58, "h": 49}]
    assert ordinary["source_groups"][0]["verified_dimensions_cm"] is None
    assert rows["901-29148256"]["reserved"] and not rows["901-29148256"]["on_hand"]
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
    for client in (fleet, pilot, observer, A.app.test_client()):
        assert client.get(D.BASE).status_code in (401,403)
        assert download(client, "bad").status_code in (401,403)


def test_export_preserves_operational_data_and_reports_absent_optional_evidence(tmp_path, monkeypatch):
    import app as A

    _, admin, *_ = clients(A, tmp_path, monkeypatch)
    config = tmp_path / "operational-settings.json"
    monkeypatch.setattr(A, "SETTINGS_PATH", config)
    A.save_json(config, {"unified_persistent_cargo": True})
    saved = config.read_bytes()
    with closing(A.db()) as con, con:
        warehouse(con, "existing-awb", "901-29148254", UNITS)
        con.execute("DROP TABLE manual_pirep_booking_snapshots")
    tracked = ("cargo_shipments", "cargo_movements", "cargo_commercial_terms", "cargo_commercial_effects",
               "bookings", "otto_flights", "cargo_orders_state", "company_ledger")

    def evidence():
        with closing(D.readonly(A.DB_PATH)) as con:
            existing = cargo_reconciliation.tables_in(con)
            return {table: list(map(tuple, con.execute(f"SELECT * FROM {table}"))) for table in tracked if table in existing}

    before = evidence()
    expired = D.export_directory(A.DATA) / "pac-diagnostic-expired"
    expired.mkdir()
    (expired / "source.sqlite").touch()
    old = time.time() - D.EXPORT_SECONDS - D.TRANSFER_SECONDS - 120
    os.utime(expired, (old, old))
    confirmation = token(admin)
    assert admin.post(D.BASE + "/analysis", headers={"X-Diagnostic-Confirmation": confirmation}).status_code == 200
    response = download(admin, confirmation, buffered=True)
    assert response.status_code == 200
    with ZipFile(BytesIO(response.data)) as archive:
        manifest = json.loads(archive.read("diagnostic-manifest.json"))
        assert "manual_pirep_booking_snapshots" in manifest["unavailable_tables"]
        assert "manual_pirep_booking_snapshots" not in manifest["projected_rows"]
    assert evidence() == before and config.read_bytes() == saved
    assert not list(expired.parent.iterdir())
    with closing(D.readonly(A.DB_PATH)) as con:
        outcomes = con.execute("""SELECT json_extract(after_state, '$.result') FROM staff_role_audit
            WHERE action='diagnostic_snapshot' ORDER BY audit_id""")
        assert [row[0] for row in outcomes] == ["started", "prepared", "downloaded"]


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
            if statement != "BEGIN":
                raise sqlite3.OperationalError("no such table: dbstat")

        def close(self):
            pass

    assert D.analyze("ignored", connect=lambda _: WithoutDbstat())["available"] is False


def test_wal_capture_and_finance_allow_human_and_otto_and_stock_writes(tmp_path, monkeypatch):
    import app as A
    import acars_checkpoints
    import cargo_orders
    import finance_reporting
    import otto
    from otto_fixtures import dispatch_body, stock, submit
    from test_cargo_intelligence import setup as stock_setup

    monkeypatch.setattr(A, "DB_PATH", tmp_path / "concurrent.sqlite")
    monkeypatch.setattr(A, "DATA", tmp_path)
    monkeypatch.setattr(A, "SETTINGS_PATH", tmp_path / "settings.json")
    staff, confirmation = stock_setup(A)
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
    original_summary = finance_reporting.flight_summary

    def summarize_during_capture(con, period):
        D.online_snapshot(A.DB_PATH, captured, time.monotonic() + 30)
        assert con.execute("SELECT status FROM otto_flights WHERE id=?", (identity,)).fetchone()[0] == "Committed"
        return original_summary(con, period)

    monkeypatch.setattr(finance_reporting, "flight_summary", summarize_during_capture)
    response = staff.get("/api/staff/finance/overview?compare=none")
    assert response.status_code == 200, response.get_json()
    assert response.get_json()["metrics"]["flights"] == 0
    with closing(D.readonly(captured)) as con:
        assert con.execute("SELECT status FROM otto_flights WHERE id=?", (identity,)).fetchone()[0] == "Committed"
        assert acars_checkpoints.load(con, "PAC0150", now) is None
        assert cargo_orders._stock_clock(con)[0] == 0
    with closing(D.readonly(A.DB_PATH)) as con:
        assert con.execute("SELECT status FROM otto_flights WHERE id=?", (identity,)).fetchone()[0] == "Enroute"
        assert acars_checkpoints.load(con, "PAC0150", now)
        assert cargo_orders._stock_clock(con)[0] > 0


def test_finance_diagnostics_reproduce_reports_without_recorder_or_personal_data(tmp_path, monkeypatch):
    import app as A
    import finance_reporting as F
    from finance_periods import requested
    from finance_api import report_data
    from staff_capabilities import FINANCE_REPORTS

    _, admin, ceo, fleet, *_ = clients(A, tmp_path, monkeypatch)
    monkeypatch.setattr(A, "settings", lambda: {"starting_capital": 5000, "acmi_enabled": True, **SCRIPT})
    now = datetime.fromisoformat("2025-03-30T12:00:00+00:00")
    period, prior = requested({"compare": "none"}, now)
    date = period.start.timestamp() + 3600
    with closing(A.db()) as con, con:
        pid = con.execute("""INSERT INTO pireps(filed_at,pilot_id,demo,review_status,status,aircraft,dep,arr,category,
            airframe,asset_id,revenue,cost,profit,payload_lbs,detail,remarks)
            VALUES(?,'PAC0002',0,'Accepted','Delivered','B763F','KCVG','KSEA','Scheduled',
            'TEST1','asset1',1000.50,400.25,620.75,1000,?,?)""",
            (date, json.dumps({"track": [[1,2,3], SECRET], "profile": [SECRET], "events": [SECRET],
                               "economics": {"aircraft_allocation": 110, "costs": {"fuel": 230.5},
                                             "operating_terms": {"ownership": "owned", "aircraft": {"max_payload_lbs": 2000}}},
                               "private": SECRET}), SECRET)).lastrowid
        con.execute("INSERT INTO wallet(time,kind,amount,pirep_id,description) VALUES(?,'profit_share',22.5,?,?)",
                    (date, pid, SECRET))
        con.execute("INSERT INTO company_ledger(time,kind,amount,description) VALUES(?,'lease',-42.25,?)", (date, SECRET))
        con.execute("INSERT INTO pirep_telemetry VALUES(?,1,'zlib',3,X'00',?)", (pid, SECRET.encode()))
    with F.snapshot(A.DB_PATH) as (con, _):
        original = F.summary(con, period, prior, 5000, now.timestamp())
    for client in (admin, ceo):
        response = download(client, token(client), "finance", buffered=True)
        assert response.status_code == 200, response.get_json()
    assert download(fleet, "bad", "finance").status_code in (401,403)
    with ZipFile(BytesIO(response.data)) as archive:
        settings = json.loads(archive.read("settings.json"))
        assert settings == {"starting_capital": 5000, "acmi_enabled": True}
        assert json.loads(archive.read("diagnostic-manifest.json"))["profile"] == "finance"
        clean = tmp_path / "finance.sqlite"
        clean.write_bytes(archive.read("diagnostic.sqlite"))
        assert SECRET.encode() not in clean.read_bytes()
    with closing(D.readonly(clean)) as con:
        objects = {row[0] for row in con.execute("SELECT name FROM sqlite_schema")}
        assert not {"pirep_telemetry", "pilots", "staff_role_permissions", "sessions"} & objects
        projected = json.loads(con.execute("SELECT detail FROM pireps WHERE id=?", (pid,)).fetchone()[0])
        assert projected.keys() == {"economics"}
        assert F.summary(con, period, prior, 5000, now.timestamp()) == original
        for name in FINANCE_REPORTS:
            with A.app.test_request_context():
                assert report_data(con, objects, name, period, prior, settings, now.timestamp(), {},
                                   grants=FINANCE_REPORTS) is not None
        assert F.transaction_ledger(con, period, {}, detail=("human", str(pid)))["transaction"]["amount"] == 620.75
    from tools.replay_finance_diagnostic import replay

    recorded = tmp_path / "finance.zip"
    recorded.write_bytes(response.data)
    result = replay(recorded, tmp_path, ("overview", "ledger"), "quarter=2025-Q1&compare=none")
    assert result["reports"]["overview"]["treasury"]["current_legacy_treasury"] == 5556
    assert result["reports"]["ledger"]["totals"]["treasury_total"] == 556


def test_electronics_evidence_is_retained_and_historical_flags_are_read_only(tmp_path, monkeypatch):
    import app as A
    from tools.audit_station_uld import audit

    owner, admin, *_ = clients(A, tmp_path, monkeypatch)
    with closing(A.db()) as con, con:
        old = warehouse(con, "electronics-old", "901-29148260", UNITS)
        new = warehouse(con, "electronics-new", "901-29148261", UNITS)
        dg = {"un": "UN3481", "imp": "RLI", "cls": "9", "pieces": 1, "net": "8 kg"}
        evidence = {"version": "2027.1.1", "variant": "mains_displays", "battery": "none",
                    "source": "generated_catalogue", "security": "standard", "product": SECRET}
        for row, shc, unit_extra in ((old, ["ELI", "RLI", "VAL"], {"dg": "RLI", "dg_entry": dg}),
                                     (new, ["GEN"], {"electronics_classification": evidence})):
            data = row["data"]
            data.update(contents="Consumer electronics", commodity_id="electronics", commodity_version="dc04-1",
                        shc=shc, packaging_state="repackable",
                        unit_details=[dict(unit, shc=shc, **unit_extra) for unit in data["unit_details"]])
            data.update(unit_extra)
            con.execute("UPDATE cargo_shipments SET commodity=?,handling=?,data=? WHERE id=?",
                        ("Consumer electronics", json.dumps(shc), json.dumps(data), row["id"]))
        before = list(map(tuple, con.execute("SELECT awb,handling,data FROM cargo_shipments ORDER BY awb")))
    response = download(admin, token(admin), buffered=True)
    assert response.status_code == 200
    filename = tmp_path / "electronics.zip"
    filename.write_bytes(response.data)
    with ZipFile(filename) as zipfile:
        assert SECRET.encode() not in zipfile.read("diagnostic.sqlite")
    report = audit(filename, "KDFW", "PANC")
    historical, current = report["records"]
    assert historical["electronics_review"]["finding"] == "legacy_broad_template_signature"
    assert historical["electronics_review"]["candidate"] is None
    assert historical["electronics_review"]["owner_review_required"]
    assert all(group["consolidation_restriction"] == "dangerous_goods" for group in historical["source_groups"])
    assert current["electronics_review"]["provenance"] == {key: value for key, value in evidence.items() if key != "product"}
    assert not current["electronics_review"]["owner_review_required"]
    assert current["consolidation"] == "eligible"
    with closing(A.db()) as con:
        assert list(map(tuple, con.execute("SELECT awb,handling,data FROM cargo_shipments ORDER BY awb"))) == before
