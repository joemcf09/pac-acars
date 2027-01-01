"""Seed, reconcile and time disposable PAC SQLite installations for DB-01."""

import argparse
from contextlib import closing
import gc
import hashlib
import json
from math import ceil
import os
from pathlib import Path
import shutil
import sqlite3
from statistics import median
import sys
import time
from unittest.mock import patch


def encoded(value):
    return json.dumps(value, ensure_ascii=True, separators=(",", ":"),
                      default=lambda blob: {"bytes": blob.hex()}).encode()


def digest(value):
    return hashlib.sha256(encoded(value)).hexdigest()


def snapshot(path):
    uri = path.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as con:
        con.execute("BEGIN")
        objects = con.execute("SELECT type,name,tbl_name,sql FROM sqlite_schema ORDER BY type,name").fetchall()
        tables = {}
        for kind, name, *_ in objects:
            if kind != "table":
                continue
            identifier = '"' + name.replace('"', '""') + '"'
            hashes = sorted(digest(row) for row in con.execute(f"SELECT * FROM {identifier}"))
            tables[name] = {"rows": len(hashes), "digest": digest(hashes)}
        return {
            "objects": {kind: sum(obj[0] == kind for obj in objects)
                        for kind in ("table", "index", "trigger", "view")},
            "schema": digest(objects),
            "tables": tables,
            "integrity": con.execute("PRAGMA integrity_check").fetchall(),
            "foreign_key_check": con.execute("PRAGMA foreign_key_check").fetchall(),
        }


def state(directory):
    stores = ["logbook.db", "problem_reports.sqlite3", "usage.db"]
    settings = directory / "settings.json"
    return {
        "databases": {name: snapshot(directory / name) for name in stores if (directory / name).is_file()},
        "settings": digest(json.loads(settings.read_text())) if settings.is_file() else None,
    }


def no_external_io(event, args):
    if event in {"socket.connect", "socket.getaddrinfo"}:
        raise RuntimeError("Network calls are excluded from this in-process fixture")


def seed(directory):
    import app
    import benchmark_pac_recovery as recovery
    from pac_opt_fixture import seed as seed_history
    from flightgen import fly
    from tracker import FlightRecorder

    shutil.copyfile(app.RESOURCE_DATA / "runways.json", directory / "runways.json")
    with patch.object(recovery, "seed", lambda app, count, awbs: seed_history(app, 512, 160)):
        recovery.prepare(app, app.app.test_client())
    with closing(app.db()) as con, con:
        # The generator's projected recorder data has the current units and
        # shape, but no version marker. Mark it as current for startup.
        con.execute("UPDATE pireps SET detail=json_set(detail,'$.v',2) WHERE json_valid(detail)")
        pirep = con.execute("SELECT id,detail FROM pireps WHERE json_type(detail,'$.track')='array' ORDER BY id LIMIT 1").fetchone()
        detail = json.loads(pirep["detail"])
        encoded_track = app.pirep_telemetry.split_filing(detail)
        assert encoded_track is not None
        app.pirep_telemetry.store(con, pirep["id"], encoded_track)
        con.execute("UPDATE pireps SET detail=? WHERE id=?", (json.dumps(detail), pirep["id"]))

        booking = app.load_booking("PAC0001", con=con)
        recorder = FlightRecorder(booking)
        runways = app.analysis.runways(directory)
        dep, arr = (booking["mission"][end]["icao"] for end in ("origin", "destination"))
        for position in fly(dep, runways[dep][0][0], arr, runways[arr][0][0]):
            recorder.update(position)
            if not position.on_ground and position.alt_ft > 1600:
                break
        assert not recorder.complete
        assert app.acars_checkpoints.save(con, "PAC0001", {
            "requested_at": booking["requested_at"], "flight": booking["flight_number"],
            "source": "X-Plane", "phase": "CLIMB", "saved_at": time.time(), "record": recorder.export(),
        })
    # Normalize both copies through the existing startup repair and backpay before comparison.
    app.repair_logbook()
    app.migrate_booking_file()
    app.va.backpay()
    (directory / ".db01-fixture").touch()
    return state(directory)


def distribution(action, count):
    action()
    times = []
    for _ in range(count):
        now = time.perf_counter_ns()
        action()
        times.append((time.perf_counter_ns() - now) / 1_000_000)
    return {"samples": count, "median_ms": round(median(times), 6),
            "p95_ms": round(sorted(times)[ceil(.95 * count) - 1], 6)}


def logbook_descriptors(logbook):
    fd = Path("/proc/self/fd")
    if not fd.is_dir():
        return None
    count = 0
    for path in fd.iterdir():
        try:
            target = os.readlink(path)
        except FileNotFoundError:
            continue
        if target in {str(logbook), str(logbook) + "-wal", str(logbook) + "-shm"}:
            count += 1
    return count


def sample():
    started = time.perf_counter()
    import app

    anonymous = app.app.test_client()
    up = anonymous.get("/up")
    assert up.status_code == 200
    startup_ms = round((time.perf_counter() - started) * 1000, 3)
    assert anonymous.get("/api/pilot/dashboard").status_code == 401
    client = app.app.test_client()
    with client.session_transaction() as session:
        session["pid"] = "PAC0001"

    def response(route):
        result = client.get(route)
        assert result.status_code == 200, (route, result.status_code)
        return result

    path = "/api/pilot/dashboard"
    dashboard = response(path)
    assert dashboard.get_json()["pilot"]["id"] == "PAC0001"

    def open_close():
        app.db().close()

    def read():
        with closing(app.db()) as con:
            row = con.execute("SELECT id FROM pilots WHERE id=?", ("PAC0001",)).fetchone()
            assert row[0] == row["id"] == "PAC0001"

    def write():
        with closing(app.db()) as con:
            con.execute("BEGIN IMMEDIATE")
            con.execute("UPDATE pilots SET location=location WHERE id=?", ("PAC0001",))
            con.rollback()

    def worker_tick():
        assert app.booking_expiration.run(vars(app)).state == "idle"

    gc.collect()
    descriptors_before = logbook_descriptors(app.DB_PATH)
    timings = {
        "open_close": distribution(open_close, 800),
        "parameterized_read": distribution(read, 400),
        "write_and_rollback": distribution(write, 180),
        "pilot_dashboard": distribution(lambda: response(path), 20),
        "staff_operations_health": distribution(lambda: response("/api/staff/operations-health"), 15),
        "disabled_booking_expiration_tick": distribution(worker_tick, 30),
    }
    gc.collect()
    descriptors_after = logbook_descriptors(app.DB_PATH)
    assert descriptors_before == descriptors_after
    with closing(app.db()) as locked, closing(app.db()) as contender:
        modes = {pragma: locked.execute("PRAGMA " + pragma).fetchone()[0]
                 for pragma in ("journal_mode", "synchronous", "foreign_keys", "busy_timeout")}
        modes["isolation_level"] = locked.isolation_level
        modes["row_factory"] = locked.row_factory.__name__
        modes["autocommit"] = getattr(locked, "autocommit", "legacy")
        contender.execute("PRAGMA busy_timeout=25")
        locked.execute("BEGIN IMMEDIATE")
        busy = time.perf_counter()
        try:
            contender.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as error:
            assert error.sqlite_errorcode == sqlite3.SQLITE_BUSY
            wait_ms = round((time.perf_counter() - busy) * 1000, 3)
        else:
            raise AssertionError("A competing writer should receive SQLITE_BUSY")
        locked.rollback()
        write()
    return {
        "python": sys.version.split()[0], "sqlite": sqlite3.sqlite_version, "startup_import_and_up_ms": startup_ms,
        "connection": modes, "timings": timings, "busy_wait_ms": wait_ms,
        "busy_error": "SQLITE_BUSY", "open_logbook_descriptors": [descriptors_before, descriptors_after],
        "dashboard": {"digest": digest(dashboard.get_json()), "cache_control": dashboard.headers["Cache-Control"]},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("seed", "snapshot", "sample"))
    parser.add_argument("data", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    directory = args.data.resolve()
    if args.action == "seed":
        directory.mkdir(parents=True, exist_ok=True)
        if any(directory.iterdir()):
            parser.error("seed needs an empty disposable directory")
    elif args.action == "sample" and not (directory / ".db01-fixture").is_file():
        parser.error("sample needs a DB-01 synthetic fixture")
    os.environ.update(PAC_DATA_DIR=str(directory), PAC_STAGING="1", PAC_PUBLIC="0")
    root = Path.cwd()
    sys.path[:0] = [str(root / part) for part in ("", "tools", "tests", "tests/fixtures", "deploy")]
    sys.addaudithook(no_external_io)
    if args.action == "seed":
        result = seed(directory)
    elif args.action == "sample":
        result = sample()
    else:
        result = state(directory)
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
