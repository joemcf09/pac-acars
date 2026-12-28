"""Measure diagnostic export with synthetic recorder-heavy flight history."""

from argparse import ArgumentParser
from contextlib import closing
import json
import os
from pathlib import Path
import resource
import shutil
import sqlite3
import statistics
import sys
import threading
import time
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--mb", required=True, type=int, choices=(100, 300, 500, 1000))
    args = parser.parse_args()
    with TemporaryDirectory(prefix="pac-diagnostic-benchmark-") as directory:
        workspace = Path(directory)
        os.environ.update(PAC_DATA_DIR=directory, PAC_STAGING="1")
        shutil.copy2(ROOT / "data" / "runways.json", workspace)
        import app as A
        import diagnostic_backups as D

        with closing(A.db()) as con, con:
            con.execute("PRAGMA journal_mode=WAL")
            con.execute("CREATE TABLE fixture_writer (id INTEGER PRIMARY KEY, passes INTEGER)")
            con.execute("INSERT INTO fixture_writer VALUES (1,0)")
            # The retained flight fields stay small. Large recorder content
            # exercises parsing and omission without a single giant row.
            detail = json.dumps({"track":[{"generated": index, "note":"synthetic recorder payload"} for index in range(270)]})
            target = args.mb * 1_000_000
            while con.execute("PRAGMA page_count").fetchone()[0] * 4096 < target:
                con.executemany("""INSERT INTO pireps(filed_at,dep,arr,aircraft,flight_number,status,review_status,demo,detail)
                    VALUES (100,'KCVG','KONT','B738F','PAC1002','Delivered','Accepted',0,?)""",
                                ((detail,) for _ in range(250)))
        phase = {}
        elapsed = []
        workspace_peak = [0]
        failed_writes = []
        stop = threading.Event()

        def writer():
            with closing(sqlite3.connect(A.DB_PATH, timeout=1)) as con:
                while not stop.is_set():
                    tick = time.monotonic()
                    try:
                        with con:
                            con.execute("UPDATE fixture_writer SET passes=passes+1 WHERE id=1")
                        elapsed.append(1000*(time.monotonic()-tick))
                    except sqlite3.OperationalError as exc:
                        failed_writes.append(type(exc).__name__)
                    for folder in (workspace / ".diagnostic-exports").glob("pac-diagnostic-*"):
                        try:
                            current = sum(item.stat().st_size for item in folder.iterdir() if item.is_file())
                            workspace_peak[0] = max(workspace_peak[0], current)
                        except FileNotFoundError:
                            pass
                    stop.wait(.05)

        thread = threading.Thread(target=writer)
        begin = time.monotonic()
        thread.start()
        try:
            handle, written, info = D.archive(A.DB_PATH, workspace, A.settings, A.AIRPORTS, A.FLEET,
                                              A.ROUTES, "cargo", ROOT,
                                              lambda stage: phase.setdefault(stage, time.monotonic()))
            handle.close()
        finally:
            stop.set()
            thread.join()
        total = time.monotonic()-begin
        analysis_at = time.monotonic()
        try:
            storage = D.analyze(A.DB_PATH)
            analysis_state = "completed" if storage["available"] else "dbstat unavailable"
        except sqlite3.OperationalError:
            analysis_state = "read budget exceeded"
        print(json.dumps(dict(
            requested_mb=args.mb, source_bytes=info["source_database_bytes"], output_bytes=written,
            capture_s=round(phase["sanitizing"]-phase["capturing"], 3),
            projection_s=round(phase["compressing"]-phase["sanitizing"], 3),
            package_s=round(total-(phase["compressing"]-begin), 3), elapsed_s=round(total, 3),
            rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            peak_workspace_sample_bytes=workspace_peak[0], writes=len(elapsed), write_errors=len(failed_writes),
            writer_median_ms=round(statistics.median(elapsed), 3), writer_max_ms=round(max(elapsed), 3),
            analysis_s=round(time.monotonic()-analysis_at, 3), analysis_state=analysis_state), sort_keys=True))


if __name__ == "__main__":
    main()
