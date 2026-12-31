"""The planned stock window is deterministic, atomic and safe to retry."""
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
import json
import os
import subprocess
import sys
import time

import pytest

NOW = 1796040000


@pytest.fixture
def stock_fixture(tmp_path, monkeypatch):
    import app
    import cargo_management
    from otto_fixtures import stock

    monkeypatch.setenv("PAC_CARGO_ADMISSION", "planned")
    monkeypatch.setenv("PAC_STAGING", "1")
    monkeypatch.setenv("PAC_WAREHOUSE_EXPERIMENT", "1")
    monkeypatch.setattr(app, "DATA", tmp_path)
    monkeypatch.setattr(app, "DB_PATH", tmp_path/"logbook.db")
    monkeypatch.setattr(app, "SETTINGS_PATH", tmp_path/"settings.json")
    app.save_json(app.SETTINGS_PATH, app.settings() | dict(unified_persistent_cargo=True,
                 simplified_daily_cargo=True, departure_backed_cargo=False, unused_native_cargo_retention=False))
    with closing(app.db()) as con, con:
        current = cargo_management.current(con, app.settings(), app.cargo_orders.policy(app.settings()))[0]
        proposed = cargo_management.proposed(current, {"warehouse_pressure": {"mode": "soft"}, "overrides": {"VHHH": {
            "capacity_lbs": 23000, "organic_export_enabled": True, "organic_export_lbs_day": 150000,
            "organic_export_distribution": dict.fromkeys(app.cargo_management.EXPORT_REGIONS, 0) | {"NA": 100},
            "reason": "Isolated admission test"}}}, app.AIRPORTS)
        cargo_management.persist(con, "PAC0001", current, proposed, "save", "Admission fixture")
    stock(app, 1, now=NOW-1800, origin="PANC", destination="KCVG", weight_lbs=3000)
    monkeypatch.setattr(app, "ROUTES", {key: app.ROUTES[key] for key in ("PAC7001", "PAC7003", "PAC1022")})
    return app


def ledger(app):
    with closing(app.db()) as con:
        return [tuple(r) for r in con.execute("""SELECT id,awb,gross_weight_lbs,status,data
                      FROM cargo_shipments ORDER BY awb""")]


@pytest.mark.parametrize(("ordinary", "strategic", "capacity", "expected"), [
    (450_000, 150_000, 300_000, (225_000, 75_000)),
    (450_000, 150_000, 900_000, (450_000, 150_000)),
    (450_000, 0, 300_000, (300_000, 0)),
    (0, 150_000, 30_000, (0, 30_000)),
    (0, 0, 300_000, (0, 0)),
    (450_000, 150_000, 0, (0, 0)),
])
def test_proportional_budget(ordinary, strategic, capacity, expected):
    from cargo_admission import proportional

    assert proportional(ordinary, strategic, capacity) == expected


def test_only_whole_awbs_consume_released_capacity():
    from cargo_admission import fit

    tenders = [({"weight_lbs": pounds}, {"id": number}) for number, pounds in enumerate((720, 225, 375))]
    accepted, held, remaining = fit(tenders, 600)
    assert accepted == tenders[1:] and held == tenders[:1] and remaining == 0
    assert fit(held, 700) == ([], held, 700)
    assert fit(held, 720) == (held, [], 0)


def test_interrupted_checkpoint_resumes_without_duplicate_awbs(stock_fixture, monkeypatch):
    import cargo_admission
    app = stock_fixture
    initial = ledger(app)
    results = []

    class Interrupt(Exception):
        pass

    def rollback(con, *args):
        results.append([tuple(row) for row in con.execute("""SELECT id,awb,gross_weight_lbs,status,data
                      FROM cargo_shipments ORDER BY awb""")])
        raise Interrupt

    with patch.object(time, "time", return_value=NOW):
        original = app.cargo_orders._record_stock
        with monkeypatch.context() as m:
            m.setattr(app.cargo_orders, "_record_stock", rollback)
            monkeypatch.setattr(app.cargo_daily, "PLAN_CPU_S", 0)
            monkeypatch.setattr(app.cargo_daily, "PLAN_ELAPSED_S", 0)
            with pytest.raises(Interrupt):
                cargo_admission.stock(app)
        assert ledger(app) == results[0]
        assert len(ledger(app)) > len(initial)
        with closing(app.db()) as con:
            assert con.execute("SELECT COUNT(*) FROM cargo_stock_batches").fetchone()[0] > 0
        assert app.cargo_orders._record_stock is original
        answer = cargo_admission.stock(app)
        assert answer["created"] > 0
        for source, budget in answer["proportional_allowances"].items():
            assert budget["ordinary_initial_lbs"] + budget["strategic_initial_lbs"] <= budget["capacity_lbs"], source
            assert budget["ordinary_admitted_lbs"] + budget["strategic_admitted_lbs"] <= budget["capacity_lbs"], source
        assert ledger(app) == results[0]
        with closing(app.db()) as con:
            assert con.execute("SELECT COUNT(*) FROM cargo_stock_batches").fetchone()[0] == 0
        assert cargo_admission.stock(app) == {"created": 0, "withdrawn": 0}


def test_snapshot_change_replans_before_admission(stock_fixture):
    import cargo_admission
    app = stock_fixture
    attempts = []

    def change(stage, _):
        attempts.append(stage)
        if stage == "admission" and attempts.count(stage) == 1:
            from otto_fixtures import stock
            stock(app, 1, now=NOW-300, origin="VHHH", destination="PANC", weight_lbs=8000)

    with patch.object(time, "time", return_value=NOW):
        result = cargo_admission.stock(app, change)
    assert "retry" in attempts and attempts.count("admission") == 2
    assert result["created"] > 0
    assert result["scoped_replans"] == 1 and result["discarded_plans"] == 0


def test_crashed_child_rolls_back_and_next_process_owns_the_window(stock_fixture):
    app = stock_fixture
    initial = ledger(app)
    bootstrap = """import os, sys
from contextlib import redirect_stdout
with redirect_stdout(sys.stderr):
    import app, cargo_worker
app.ROUTES = {key: app.ROUTES[key] for key in ("PAC7001", "PAC7003", "PAC1022")}
sys.argv.append('--clocked')
"""
    program = bootstrap + """
original = app.cargo_orders.receive_order
def terminate(*args, **kwargs):
    original(*args, **kwargs)
    os._exit(127)
app.cargo_orders.receive_order = terminate
raise SystemExit(cargo_worker.main())
"""
    env = os.environ | {"PAC_CARGO_WORKER": "dedicated", "PAC_DATA_DIR": str(app.DATA)}
    cwd = Path(app.__file__).resolve().parent
    failed = subprocess.run([sys.executable, "-c", program], input=f"{NOW}\n", capture_output=True,
                            env=env, cwd=cwd, text=True, timeout=40)
    assert failed.returncode == 127, failed.stderr
    assert ledger(app) == initial
    recovered = subprocess.run([sys.executable, "-c", bootstrap + "raise SystemExit(cargo_worker.main())"],
                               input=f"{NOW}\n{NOW}\n",
                               capture_output=True, env=env, cwd=cwd, text=True, timeout=40, check=True)
    first, duplicate = map(json.loads, recovered.stdout.splitlines())
    assert first["created"] > 0
    assert duplicate == {"created": 0, "withdrawn": 0}
    assert len(ledger(app)) - len(initial) == first["created"]
