"""Measure the legacy and marketplace PAC reads using the same isolated cache."""
import argparse
import json
import os
from pathlib import Path
import shutil
import sqlite3
import statistics
import sys
import tempfile
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


def run(repo, legacy, count):
    sys.path[:0] = [str(repo), str(ROOT / "tests")]
    import app
    import bridge
    from test_ux_04_interline_marketplace import MARKET, seed_marketplace
    from ux_04_fixtures import client_for, fixtures

    accounts = fixtures(app)
    seed_marketplace(app, accounts, count=count)
    pilot = client_for(app, accounts["pilot"])
    endpoint = "/api/interline" if legacy else MARKET + "&summary=1"
    statements = []
    connection = sqlite3.connect

    def traced(*args, **kwargs):
        con = connection(*args, **kwargs)
        con.set_trace_callback(statements.append)
        return con

    samples = []
    with patch.object(bridge, "_call", side_effect=AssertionError("Unexpected external Bridge traffic")) as network:
        with patch.object(sqlite3, "connect", traced):
            assert pilot.get(endpoint).status_code == 200
            for _ in range(12):
                statements.clear()
                started = time.perf_counter()
                response = pilot.get(endpoint)
                elapsed = 1000 * (time.perf_counter() - started)
                assert response.status_code == 200
                results = response.json
                samples.append((elapsed, len(response.data), sum(sql.lstrip().upper().startswith(("SELECT", "WITH")) for sql in statements),
                                len(results["waiting"] if legacy else results["rows"]), results.get("total")))
    return dict(synthetic_available=count + 3, median_ms=round(statistics.median(row[0] for row in samples), 2),
                response_bytes=samples[-1][1], max_db_reads=max(row[2] for row in samples),
                displayed_rows=samples[-1][3], total_matching=samples[-1][4], bridge_requests=network.call_count)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=ROOT)
    parser.add_argument("--legacy", action="store_true")
    parser.add_argument("--shipments", type=int, default=600)
    args = parser.parse_args()
    checkout = args.repo.resolve()
    with tempfile.TemporaryDirectory(prefix="pac-ux04-interline-benchmark-") as folder:
        shutil.copyfile(checkout / "data/runways.json", Path(folder) / "runways.json")
        os.environ.update(PAC_DATA_DIR=folder, PAC_STAGING="1")
        print(json.dumps(run(checkout, args.legacy, args.shipments), indent=2))
