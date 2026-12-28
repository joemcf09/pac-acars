"""Rehearse capture, separate-copy recovery and clean PAC boot using synthetic data."""

import argparse
import base64
from contextlib import closing
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

from pac_opt_fixture import seed

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests"), str(ROOT / "tests" / "fixtures"), str(ROOT / "deploy")]
import recovery
from pac_opt_operations import book_human, check, partner_sync, prepare_commercial

PASSWORD = "Synthetic recovery benchmark 01A"
PERIOD = "2025-Q1"
PUBLICATION = "/api/staff/finance/publications"
TABLES = ("pireps", "otto_flights", "otto_audit", "cargo_shipments", "cargo_movements", "bridge_inbound",
          "wallet", "company_ledger", "mx_movements", "maint", "bookings", "soc_revision",
          "soc_sector", "acmi_contracts", "acmi_aircraft_commitments")


def no_network(*args, **kwargs):
    raise OSError("Synthetic recovery forbids external connections")


def snapshot(app):
    with closing(app.db()) as con:
        rows = {}
        for name in TABLES:
            data = con.execute(f"SELECT * FROM {name}").fetchall()
            identity = hashlib.sha256()
            for row in sorted(json.dumps(tuple(row), sort_keys=True, default=str) for row in data):
                identity.update(row.encode())
                identity.update(b"\n")
            rows[name] = {"count": len(data), "digest": identity.hexdigest()}
        assert not con.execute("""SELECT 1 FROM cargo_movements m LEFT JOIN cargo_shipments s ON s.id=m.shipment_id
            WHERE s.id IS NULL LIMIT 1""").fetchone()
        assert not con.execute("""SELECT 1 FROM cargo_shipments s LEFT JOIN otto_flights o
            ON s.reserved_booking_key='OTTO:' || o.id WHERE s.reserved_booking_key LIKE 'OTTO:%'
            AND o.id IS NULL LIMIT 1""").fetchone()
        assert not con.execute("""SELECT 1 FROM otto_audit a LEFT JOIN otto_flights o ON o.id=a.flight_id
            WHERE a.flight_id IS NOT NULL AND o.id IS NULL LIMIT 1""").fetchone()
        return rows


def prepare(app, owner):
    from datetime import datetime, timezone

    from fin02_data import seed as finance_seed
    from otto_fixtures import dispatch_body, policy, stock, submit
    from PIL import Image
    import otto

    check(owner.post("/api/auth/setup", json={"password": PASSWORD}))
    check(owner.post("/api/settings", json={"enforce_ranks": False, "enforce_pilot_location": False,
            "require_type_ratings": False, "require_release_signature": False, "cargo_orders_enabled": False}))
    app.save_json(app.SETTINGS_PATH, {**app.settings(), "acmi_enabled": True})
    seed(app, 20000, 5000)
    with closing(app.db()) as con, con:
        finance_seed(con)
    token = check(owner.get(PUBLICATION))["csrf"]
    route = f"{PUBLICATION}/{PERIOD}"
    draft = check(owner.post(route, headers={"X-PAC-Publication": token},
                             json={"action": "generate", "token": None}))["draft"]
    check(owner.post(route, headers={"X-PAC-Publication": token}, json={
        "action": "publish", "token": draft["token"], "confirm": PERIOD, "revision": 1}))
    png = io.BytesIO()
    Image.new("RGB", (16, 16), "blue").save(png, format="PNG")
    check(owner.post("/api/problem-reports", headers={"X-PAC-Report": "1"}, json={
        "description": "Synthetic recovery issue", "expected": "Synthetic support geometry",
        "token": "recovery-01a", "screenshot": base64.b64encode(png.getvalue()).decode()}), 201)
    photo = app.DATA / "fleet_photos"
    photo.mkdir(exist_ok=True)
    (photo / "synthetic.png").write_bytes(png.getvalue())
    now = int(time.time())
    assert partner_sync(1)["ok"]
    prepare_commercial(app, owner, now)
    frame = stock(app, 1, now=now, origin="KCVG", destination="KCLT", aircraft="B738F")[0]
    book_human(owner, frame)
    nonce = policy(owner, True, 5)
    departure = datetime.fromtimestamp(now+900, timezone.utc).isoformat()
    completed_frame, active_frame = stock(app, 2, now=now)
    completed, _, _ = submit(owner, nonce, dispatch_body("PAC7001", completed_frame, departure=departure))
    with closing(app.db()) as con:
        arrival = con.execute("SELECT in_at FROM otto_flights WHERE id=?", (completed,)).fetchone()[0]
    assert otto.advance(app.db, app.app.logger, clock=lambda: arrival+120) == (3, 0)
    with closing(app.db()) as con:
        assert con.execute("SELECT COUNT(*) FROM mx_movements WHERE flight_id=?", (completed,)).fetchone()[0] == 1
    active, _, _ = submit(owner, nonce, dispatch_body("PAC7001", active_frame, departure=departure))
    return active, hashlib.sha256(png.getvalue()).hexdigest()


def restore_check(app, identity):
    import otto

    client = app.app.test_client()
    check(client.post("/api/auth/login", json={"pilot_id": "PAC0001", "password": PASSWORD}))
    assert app.settings()["acmi_enabled"] and not app.settings()["enforce_ranks"]
    report = client.get("/investor-relations/" + PERIOD)
    assert report.status_code == 200
    staff_reports = check(client.get("/api/staff/problem-reports"))["reports"]
    assert len(staff_reports) == 1 and staff_reports[0]["has_screenshot"]
    screenshot = client.get(f"/api/problem-reports/{staff_reports[0]['id']}/screenshot")
    assert screenshot.status_code == 200
    photo = recovery.digest(app.DATA / "fleet_photos/synthetic.png")
    assert photo == hashlib.sha256(screenshot.data).hexdigest()
    before = snapshot(app)
    with closing(app.db()) as con:
        row = con.execute("SELECT status,in_at FROM otto_flights WHERE id=?", (identity,)).fetchone()
        assert row["status"] == "Committed"
    assert otto.advance(app.db, app.app.logger, clock=lambda: row["in_at"]+120) == (3, 0)
    assert otto.advance(app.db, app.app.logger, clock=lambda: row["in_at"]+120) == (0, 0)
    with closing(app.db()) as con:
        assert con.execute("SELECT status FROM otto_flights WHERE id=?", (identity,)).fetchone()[0] == "Completed"
        assert con.execute("SELECT COUNT(*) FROM bookings").fetchone()[0] == 1
    return {"snapshot": before, "publication": report.status_code, "private_reports": len(staff_reports),
            "photo_sha256": photo, "restarted_transitions": 3, "replayed_transitions": 0}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--restored", type=Path)
    parser.add_argument("--flight-id")
    parser.add_argument("--wal", action="store_true", help="Use WAL only on the disposable source logbook")
    args = parser.parse_args()
    socket.socket.connect = no_network
    socket.socket.connect_ex = no_network
    os.environ["PAC_STAGING"] = "1"
    if args.restored:
        started = time.monotonic()
        os.environ["PAC_DATA_DIR"] = str(args.restored)
        import app
        assert app.app.test_client().get("/up").status_code == 200
        available = time.monotonic()
        result = restore_check(app, args.flight_id)
        result["startup_to_health_seconds"] = round(available-started, 3)
        result["startup_and_verification_seconds"] = round(time.monotonic()-started, 3)
    else:
        with TemporaryDirectory(prefix="pac-opt-recovery-") as work:
            base = Path(work)
            data = base / "source"
            data.mkdir()
            shutil.copyfile(ROOT / "data/runways.json", data / "runways.json")
            os.environ["PAC_DATA_DIR"] = str(data)
            import app
            identity, photo = prepare(app, app.app.test_client())
            if args.wal:
                recovery.set_logbook_journal(app.DB_PATH, "wal")
            before = snapshot(app)
            assert before["bookings"]["count"] == 1 and before["acmi_aircraft_commitments"]["count"] == 1
            revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
            archive = base / "recovery.zip"
            captured = recovery.capture(data, archive, revision=revision)
            destination = base / "simulated-private-destination"
            destination.mkdir(mode=0o700)
            copy = destination / archive.name
            shutil.copyfile(archive, copy)
            assert recovery.digest(copy) == recovery.digest(archive)
            restore_path = destination / "restored"
            restored = recovery.restore(copy, restore_path)
            child = base / "restarted.json"
            subprocess.run([sys.executable, __file__, str(child), "--restored", str(restore_path),
                            "--flight-id", identity], cwd=ROOT, check=True)
            startup = json.loads(child.read_text())
            assert startup["photo_sha256"] == photo and startup["snapshot"] == before
            result = {"capture": captured, "restore": restored, "restarted": startup,
                      "transfer": "synthetic copy to a separate private directory on the same host"}
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True)+"\n")


if __name__ == "__main__":
    main()
