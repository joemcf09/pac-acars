"""Acceptance for the narrowed reads and offline inventory added by PAC-OPT-01."""
from contextlib import closing
from pathlib import Path
import sqlite3
import sys
from unittest.mock import patch

from flask import Flask
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))


def test_inventory_is_read_only_and_accounts_for_indexes(tmp_path):
    from pac_db_inventory import inspect, readonly

    path = tmp_path / "logbook.db"
    with closing(sqlite3.connect(path)) as con, con:
        con.executescript('''
            CREATE TABLE "quoted""name"(id INTEGER PRIMARY KEY, data BLOB);
            CREATE INDEX tracked ON "quoted""name"(data) WHERE data IS NOT NULL;
            INSERT INTO "quoted""name" VALUES (1, X'1234');
        ''')
    original = path.read_bytes()
    report = inspect(path)
    table = report["tables"]['quoted"name']
    assert table["rows"] == 1
    assert table["indexes"][0]["partial"] and table["indexes"][0]["columns"] == ["data"]
    if report["dbstat_available"]:
        assert table["index_bytes"] > 0 and table["bytes"] > 0
    assert path.read_bytes() == original
    with closing(readonly(path)) as con, pytest.raises(sqlite3.OperationalError, match="readonly"):
        con.execute('DELETE FROM "quoted""name"')


def test_otto_deadlines_share_inventory_read():
    import app
    import cargo_network
    import otto_cargo
    from otto_fixtures import stock

    now = 1819368000
    rows = stock(app, 5, now=now)
    first, tied, invalid, legacy, missing = [sid for _, sid, _ in rows]
    with closing(app.db()) as con, con:
        con.execute("""UPDATE cargo_movements SET details='{"deadline":100}' WHERE shipment_id=?""", (first,))
        con.execute("""UPDATE cargo_movements SET details='{"deadline":200}' WHERE shipment_id=?""", (tied,))
        con.execute("""UPDATE cargo_movements SET details='broken JSON' WHERE shipment_id=?""", (invalid,))
        con.execute("UPDATE cargo_shipments SET booking_key=lower(booking_key) WHERE id=?", (legacy,))
        con.execute("DELETE FROM cargo_movements WHERE shipment_id=?", (missing,))
        con.executemany("""INSERT INTO cargo_movements
            (shipment_id,event_key,event_type,event_time,status,details)
            VALUES (?,?,'ORDER_RECEIVED',?,'AT_STATION','{"deadline":50}')""",
                        [(first, "older", now-1), (tied, "same-time", now)])
        trace = []
        con.set_trace_callback(trace.append)
        options = otto_cargo.shipments(con, "VHHH", "PANC", [], now, otto_cargo.ALL_AVAILABLE)
        con.set_trace_callback(None)
        deadlines = {item["id"]: item["customer_deadline"] for item in options}
        recorded = now + 14 * 86400
        assert deadlines == {first: 50, tied: 200, invalid: recorded, legacy: recorded, missing: recorded}
        assert not any("receipt" in item for item in options)
        assert sum("FROM cargo_movements" in query for query in trace) == 1
        selected = otto_cargo.shipments(con, "VHHH", "PANC", [], now, otto_cargo.ALL_AVAILABLE,
                                        shipment_ids=[missing, first])
        assert [item["id"] for item in selected] == [missing, first]


def test_maintenance_view_reuses_snapshot_evidence():
    import app
    import maintenance as mx

    import va

    client = app.app.test_client()
    assert client.post("/api/auth/setup", json={"password": "Test-Only-PAC-Performance-123"}).status_code == 200
    with closing(app.db()) as con, con:
        con.execute("UPDATE mx_control SET enabled=1 WHERE id=1")
        con.execute("""INSERT INTO airframes(reg,type,location,status,hours_since_check)
            VALUES('OPT-A','B738F','KCVG','Available',899),('OPT-B','B738F','KCVG','Available',0)""")
        va.create_item(con, "OPT-B", 42, "Synthetic grounding defect", "grounding")
    with patch.object(mx, "program", wraps=mx.program) as select:
        response = client.get("/api/staff/mx?q=OPT-")
    assert response.status_code == 200 and select.call_count == 1
    first, second = response.json["aircraft"]
    assert [first["reg"], second["reg"]] == ["OPT-A", "OPT-B"]
    for item in (first, second):
        with closing(app.db()) as con:
            frame = con.execute("SELECT * FROM airframes WHERE reg=?", (item["reg"],)).fetchone()
            assert item["restrictions"] == mx.restrictions(con, frame, response.json["as_of"], expanded=True)
        assert all("blocking" not in defect for defect in item["defects"])
    assert "Grounding or overdue maintenance write-up." in second["restrictions"]


def test_api_logging_is_bounded_and_excludes_request_values(caplog):
    import operations_health

    app = Flask(__name__)
    app.add_url_rule("/api/record/<identity>", "record", lambda identity: ("ok", 200))
    app.add_url_rule("/page", "page", lambda: "ok")
    operations_health.log_slow_api(app, 10)
    client = app.test_client()
    with patch.object(operations_health.time, "monotonic", side_effect=[
        value for pair in [(100+i/10, 100+i/10+.025) for i in range(12)] + [(200, 200.025), (201, 201.001)]
        for value in pair
    ]):
        for _ in range(14):
            assert client.get("/api/record/SENSITIVE?token=SECRET").status_code == 200
        assert client.get("/page").status_code == 200
    warnings = [m for m in caplog.messages if m.startswith("Slow API")]
    assert len(warnings) == 11
    assert all("endpoint=record status=200" in message for message in warnings)
    assert all("SENSITIVE" not in message and "SECRET" not in message for message in warnings)


def test_overlapping_fleet_reads_share_housekeeping_and_next_read_rechecks():
    from concurrent.futures import Future, ThreadPoolExecutor
    from threading import Event

    import app
    import va

    running, join, release = Event(), Event(), Event()

    class Observed(Future):
        def result(self, timeout=None):
            join.set()
            return super().result(timeout)

    def overdue():
        running.set()
        assert release.wait(5)

    with patch.object(va, "Future", Observed), patch.object(va, "enforce_overdue", side_effect=overdue) as tick, \
            ThreadPoolExecutor(2) as pool:
        first = pool.submit(va.refresh_fleet_state)
        try:
            assert running.wait(5)
            second = pool.submit(va.refresh_fleet_state)
            assert join.wait(5)
            assert tick.call_count == 1
        finally:
            release.set()
        first.result(timeout=5)
        second.result(timeout=5)
        va.refresh_fleet_state()
        assert tick.call_count == 2

    with patch.object(va, "enforce_overdue", side_effect=RuntimeError("isolated failure")):
        with pytest.raises(RuntimeError, match="isolated failure"):
            va.refresh_fleet_state()
    with patch.object(va, "enforce_overdue") as tick:
        client = app.app.test_client()
        response = client.get("/api/va/home")
        assert response.status_code == 200
        with closing(app.db()) as con:
            assert response.json["totals"]["airframes"] == con.execute("SELECT COUNT(*) FROM airframes").fetchone()[0]
        tick.assert_called_once()
