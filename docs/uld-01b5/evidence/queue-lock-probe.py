"""Compare Otto queue acquisition and idempotent recovery with a held WAL writer."""
from contextlib import closing, redirect_stdout
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

root = Path(sys.argv[1]).resolve()
sys.path[:0] = [str(root), str(root / "tests")]
with TemporaryDirectory(prefix="uld-otto-writer-") as directory, redirect_stdout(sys.stderr):
    os.environ.update(PAC_DATA_DIR=directory, PAC_STAGING="1", PAC_PUBLIC="0", PAC_OTTO_EXECUTION="queued")
    shutil.copy2(root / "data/runways.json", directory)
    import app
    from otto_fixtures import dispatch_body, policy, stock, submit
    from test_otto_loadsheet import enable_unified_cargo
    from test_otto_queue import find, run_one
    from test_soc_operations import setup
    from test_staff_schedules import json_ok

    staff, *_ = setup(app)
    enable_unified_cargo(staff)
    with closing(app.db()) as con:
        assert con.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
    now = time.time()
    frame = stock(app, 1, now=now)[0]
    confirmation = policy(staff, True, 4)
    request, preview = submit(staff, confirmation, dispatch_body("PAC7001", frame), commit=False)
    headers = {"X-Otto-Confirmation": confirmation}
    url = "/api/staff/otto/dispatch"

    def rows():
        with closing(app.db()) as con:
            return (con.execute("SELECT COUNT(*) FROM otto_dispatch_queue").fetchone()[0],
                    con.execute("SELECT COUNT(*) FROM otto_flights").fetchone()[0],
                    con.execute("SELECT reserved_booking_key FROM cargo_shipments WHERE id=?", (frame[1],)).fetchone()[0])

    assert rows() == (0, 0, None)
    with closing(sqlite3.connect(app.DB_PATH)) as blocker:
        blocker.execute("BEGIN IMMEDIATE")
        begun = time.perf_counter()
        busy = staff.post(url, json=request, headers=headers)
        elapsed = (time.perf_counter() - begun) * 1000
        assert busy.status_code == 503 and rows() == (0, 0, None), (busy.status_code, busy.get_json(), rows())
        blocker.rollback()
    first = json_ok(staff.post(url, json=request, headers=headers), 202)["queue_id"]
    second = json_ok(staff.post(url, json=request, headers=headers), 202)["queue_id"]
    assert first == second and rows() == (1, 0, None)
    run_one(app, time.time())
    job = find(app, first)
    assert job["state"] == "released" and rows() == (1, 1, "OTTO:" + job["result"]), (job["state"], rows())
    result = dict(revision=subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip(),
                  busy_status=busy.status_code, busy_body=busy.get_json(), retry_after=busy.headers.get("Retry-After"),
                  busy_ms=round(elapsed, 1), queued_once=True, released_once=True, reviewed_awbs=len(preview["shipments"]))
print(json.dumps(result, indent=2))
