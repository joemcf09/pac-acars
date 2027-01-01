"""The failed-attempt indicator must clear after successful planned recovery."""
from contextlib import closing
from unittest.mock import patch
import time

from test_planned_admission import NOW, stock_fixture  # pytest fixture

import sqlite3

import pytest

from otto_fixtures import stock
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


@pytest.mark.parametrize("planned", (False, True), ids=("integrated", "planned"))
def test_retained_export_is_credited(stock_fixture, monkeypatch, planned):
    app = stock_fixture
    monkeypatch.delenv("PAC_STAGING")
    monkeypatch.delenv("PAC_WAREHOUSE_EXPERIMENT")
    if not planned:
        monkeypatch.delenv("PAC_CARGO_ADMISSION")
    app.save_json(app.SETTINGS_PATH, app.settings() | {"soft_warehouse_capacity": True})
    _, retained, awb = stock(app, 1, now=NOW-1900, origin="VHHH", destination="PANC", weight_lbs=4000)[0]
    with closing(app.db()) as con, con:
        con.execute("""UPDATE cargo_shipments SET data=json_set(data,'$.organic_export_path',json('["PANC"]'),
                       '$.generation_source','strategic_export','$.unified_persistent_cargo',json('true')) WHERE id=?""",
                    (retained,))
        ready, _ = app.cargo_daily.stock(con, "VHHH", [app.ROUTES["PAC7001"]], NOW)
        assert ready["PANC"] == 4000  # The read-only preview already sees this cargo.
    with patch.object(time, "time", return_value=NOW+41):
        result = app.stock_cargo_orders(background=True)
        assert result is not None and result["created"] > 0
        assert app.stock_cargo_orders(background=True) == {"created": 0, "withdrawn": 0}
        with closing(app.db()) as con:
            state = app.cargo_daily.market_state(con, "VHHH", "PANC", NOW)
            assert state["diagnostics"]["initial_ready_lbs"] == 4000
            assert state["allowance_lbs"] == state["target_lbs"] - 4000
            assert tuple(con.execute("SELECT awb,status,gross_weight_lbs FROM cargo_shipments WHERE id=?",
                                     (retained,)).fetchone()) == (awb,"AT_STATION",4000)
            assert not con.execute("SELECT 1 FROM cargo_stock_batches").fetchall()


def test_committed_work_survives_midnight(stock_fixture):
    app = stock_fixture
    day = NOW // 86400
    before = (day + 1) * 86400 - 1800
    midnight = (day + 1) * 86400
    def interrupt(stage, _):
        if stage=="batch_committed":
            raise RuntimeError("synthetic end of process after commit")
    with patch.object(time,"time",return_value=before + 41):
        assert app.stock_cargo_orders(background=True, progress=interrupt) is None
    with closing(app.db()) as con:
        pending = con.execute("SELECT cycle,COUNT(*) FROM cargo_stock_batches GROUP BY cycle").fetchall()
        assert [tuple(row) for row in pending]==[(before,1)]
        kept = set(tuple(row) for row in con.execute("SELECT id,awb FROM cargo_shipments WHERE created_at=?",(before,)))
        assert kept
        before_ledger = set(tuple(row) for row in con.execute("""SELECT origin,destination,generated_lbs FROM cargo_daily_markets
            WHERE period=?""",(day,)))
    with patch.object(time,"time",return_value=midnight + 31):
        result = app.stock_cargo_orders(background=True)
        assert result["cycle"] == midnight
        assert app.stock_cargo_orders(background=True) == {"created":0,"withdrawn":0}
    with closing(app.db()) as con:
        assert kept <= set(tuple(row) for row in con.execute("SELECT id,awb FROM cargo_shipments"))
        assert before_ledger==set(tuple(row) for row in con.execute("""SELECT origin,destination,generated_lbs FROM cargo_daily_markets
            WHERE period=?""",(day,)))
        count, unique = con.execute("SELECT COUNT(*), COUNT(DISTINCT awb) FROM cargo_shipments").fetchone()
        assert count == unique
        assert con.execute("SELECT COUNT(*) FROM cargo_daily_markets WHERE generated_lbs>allowance_lbs").fetchone()[0] == 0
        assert not con.execute("SELECT 1 FROM cargo_stock_batches").fetchall()
