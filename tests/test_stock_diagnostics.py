"""The failed-attempt indicator must clear after successful planned recovery."""
from contextlib import closing
from unittest.mock import patch
import time

from test_planned_admission import NOW, stock_fixture  # pytest fixture

import sqlite3

import stock_diagnostics


def test_recovered_planned_window_updates_attempt_status(stock_fixture):
    app = stock_fixture
    clock = NOW + 41  # later than the start of the durable cycle
    failed = False

    def interrupt(stage, cycle):
        nonlocal failed
        if not failed and stage == "batch_committed":
            failed = True
            raise RuntimeError("synthetic interruption after commit")

    with patch.object(time, "time", return_value=clock):
        assert app.stock_cargo_orders(background=True, progress=interrupt) is None
        attempt = app.stock_attempt()
        assert attempt["result"] == "error"
        failure = attempt["failure"]
        assert failure["mode"] == "integrated" and failure["admission_mode"] == "planned"
        assert failure["stage"] == "admission" and failure["cycle"] == NOW
        assert failure["failed_at"] == clock
        assert failure["completed_batches"] == 1
        assert "synthetic interruption" not in str(failure)
        with closing(app.db()) as con:
            committed = con.execute("SELECT ordinary_awbs+strategic_awbs FROM cargo_stock_batches").fetchone()[0]
            assert failure["committed_awbs"] == committed > 0
            assert app.cargo_orders._stock_clock(con)[0] == 0
    with patch.object(time, "time", return_value=clock+15):
        result = app.stock_cargo_orders(background=True)
        assert result["created"] > 0 and result["cycle"] == NOW
        with closing(app.db()) as con:
            rules = app.settings()
            config, _, _ = app.cargo_management.runtime(con, rules, app.cargo_orders.policy(rules))
            status = app.cargo_management_api.stock_status(con, config, {"enabled": True}, clock+15, True, app.stock_attempt())
        assert status["last_stocked"] == NOW
        assert status["last_attempt"]["result"] == "success", status["last_attempt"]
        assert status["state"] != "error"
        with closing(app.db()) as con:
            assert con.execute("SELECT COUNT(*) FROM cargo_stock_batches").fetchone()[0] == 0
            count, distinct = con.execute("SELECT COUNT(*),COUNT(DISTINCT awb) FROM cargo_shipments").fetchone()
            assert count == distinct
        assert app.stock_cargo_orders(background=True) == {"created": 0, "withdrawn": 0}
        assert app.stock_attempt()["result"] == "success"


def test_compatibility_checkpoint_failure_is_atomic_and_retried(stock_fixture, monkeypatch):
    app = stock_fixture
    monkeypatch.delenv("PAC_CARGO_ADMISSION")
    checkpoint = app.cargo_orders._record_stock

    def fail(con, *_):
        con.execute("SELECT * FROM missing_fixture_table")

    with patch.object(time, "time", return_value=NOW + 41):
        with monkeypatch.context() as settings:
            settings.setattr(app.cargo_orders, "_record_stock", fail)
            assert app.stock_cargo_orders(background=True) is None
        failure = app.stock_attempt()["failure"]
        assert failure["stage"] == "checkpoint"
        assert failure["category"] == "database_schema"
        assert "missing_fixture_table" not in str(failure)
        with closing(app.db()) as con:
            assert con.execute("SELECT COUNT(*) FROM cargo_daily_markets").fetchone()[0] == 0
            assert app.cargo_orders._stock_clock(con)[0] == 0
        assert app.cargo_orders._record_stock is checkpoint
        assert app.stock_cargo_orders(background=True)["created"] > 0
        assert app.stock_attempt()["result"] == "success"


def test_busy_categorization_uses_sqlite_error_code():
    import cargo_admission

    error = sqlite3.OperationalError("private fixture detail")
    error.sqlite_errorcode = sqlite3.SQLITE_BUSY_SNAPSHOT
    try:
        raise cargo_admission.StalePlan("retries exhausted") from error
    except cargo_admission.StalePlan as rejected:
        assert stock_diagnostics.category(rejected) == "database_busy"
    assert stock_diagnostics.category(cargo_admission.WriterBudget("timeout")) == "writer_budget"
