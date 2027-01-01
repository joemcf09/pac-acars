"""Keep core planning data available when a historical aggregate exceeds its budget."""

from contextlib import closing
from datetime import datetime, timedelta, timezone
import json

from test_planning_contract import BASE, CONTRACT, assert_schema, response_schema, setup
from test_planning_credentials import ADMIN


def test_large_flight_history_preserves_network_snapshot(monkeypatch):
    import app as A
    import planning_snapshots

    document = json.loads(CONTRACT.read_bytes())
    admin, full, _, _, now = setup(A, document, monkeypatch)
    # Daily buckets include both Human and Combined. This representative history exceeds
    # the record limit even with fewer than 12,000 retained flights.
    lanes = sorted({(route["origin"]["icao"], route["destination"]["icao"]) for route in A.ROUTES.values()
                    if route["origin"]["icao"] != route["destination"]["icao"]})[:110]
    assert len(lanes) == 110
    with closing(A.db()) as con, con:
        con.executemany("""INSERT INTO pireps(filed_at,aircraft,dep,arr,block_min,payload_lbs,
            fuel_used_lbs,demo,review_status,category) VALUES (?,'B738F',?,?,150,4000,10000,0,'Accepted','Scheduled')""",
                        [(now - 3600 - day * 86400, *lane) for day in range(70) for lane in lanes])
    client = A.app.test_client()
    auth = {"Authorization": "Bearer " + full["token"]}

    manifest = client.get(BASE + "/manifest", headers=auth)
    assert manifest.status_code == 200, manifest.json
    assert_schema(document, response_schema(document, "/manifest", 200), manifest.json)
    capabilities = {item["dataset"]: item for item in manifest.json["capabilities"]}
    assert capabilities["schedules"]["status"] == "available"
    assert capabilities["operations-aggregates"]["status"] == "unavailable"
    assert capabilities["operations-aggregates"]["record_count"] is None
    assert capabilities["operations-aggregates"]["reason"]
    assert capabilities["cargo-aggregates"]["status"] == "available"

    query = {"snapshot_id": manifest.json["snapshot_id"]}
    schedules = client.get(BASE + "/schedules", headers=auth, query_string=query)
    assert schedules.status_code == 200
    assert {"fixture-basic", "fixture-advanced:weekday:1"} <= {row["source_id"] for row in schedules.json["records"]}
    assert schedules.json["source_revision"] == manifest.json["source_revision"]
    day = datetime.fromtimestamp(now, timezone.utc).date()
    dates = {"from": (day - timedelta(days=1)).isoformat(), "to": (day + timedelta(days=1)).isoformat()}
    skipped = client.get(BASE + "/operations-aggregates", headers=auth, query_string=query | dates)
    assert skipped.status_code == 404 and skipped.json["error"]["code"] == "dataset_unavailable"
    assert_schema(document, response_schema(document, "/operations-aggregates", 404), skipped.json)
    cargo = client.get(BASE + "/cargo-aggregates", headers=auth, query_string=query | dates)
    assert cargo.status_code == 200 and cargo.json["records"]

    monkeypatch.setattr(planning_snapshots, "MAX_RECORDS", 1)
    limited = client.get(BASE + "/manifest", headers=auth)
    assert limited.status_code == 503 and limited.headers["Retry-After"] == "2"
    summary = admin.get(ADMIN).json["request_summary"]
    assert summary["history_limited"] == 1 and summary["snapshot_limited"] == 1


def test_history_sql_budget_keeps_the_same_read_transaction(tmp_path, monkeypatch):
    import sqlite3
    import planning_snapshots as snapshots

    database = tmp_path / "planning.sqlite3"
    with closing(sqlite3.connect(database)) as writer, writer:
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute("CREATE TABLE schedule (id TEXT)")
        writer.execute("INSERT INTO schedule VALUES ('original')")
    monkeypatch.setattr(snapshots, "CAPTURE_SQL_STEPS", 12_000)

    def collect(con, budget):
        def expensive_history():
            with closing(sqlite3.connect(database)) as writer, writer:
                writer.execute("UPDATE schedule SET id='after capture began'")
            count = con.execute("""WITH RECURSIVE series(n) AS (
                SELECT 1 UNION ALL SELECT n+1 FROM series WHERE n<50000) SELECT sum(n) FROM series""").fetchone()[0]
            yield {"source_id": str(count)}

        def other_history():
            assert con.in_transaction
            yield {"source_id": con.execute("SELECT id FROM schedule").fetchone()[0]}

        return snapshots.materialize([
            ("schedules", [{"source_id": con.execute("SELECT id FROM schedule").fetchone()[0]}]),
            ("operations-aggregates", expensive_history()), ("cargo-aggregates", other_history()),
        ], budget, [], optional_history={"operations-aggregates", "cargo-aggregates"})

    frozen, _, _ = snapshots.read_transaction(database, [], collect)
    assert set(frozen) == {"schedules", "cargo-aggregates"}
    assert frozen["schedules"].records == frozen["cargo-aggregates"].records == (b'{"source_id":"original"}',)
