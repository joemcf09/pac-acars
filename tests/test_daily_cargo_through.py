"""The normal Otto review can allocate generated AWBs across a technical stop."""
from contextlib import closing
from datetime import datetime, timezone
from unittest.mock import patch

import pytest

from test_daily_cargo import switch
from test_legacy_otto_rotations import PROGRAMMES, ROTATIONS, enable, review_body
from test_soc_operations import setup
from test_staff_schedules import json_ok


@pytest.mark.parametrize("soft", (False, True))
def test_legacy_747_review_loads_only_commercial_through_stock(soft, tmp_path, monkeypatch):
    import app as A

    monkeypatch.setattr(A, "DB_PATH", tmp_path/"through.sqlite")
    at = datetime(2026, 11, 10, 2, tzinfo=timezone.utc).timestamp()
    with patch.object(A.time, "time", return_value=at), patch.object(A, "ROUTES", {
            key: A.ROUTES[key] for key in ("PAC7001", "PAC7008", "PAC1469", "PAC7014", "PAC7005")}):
        staff, *_ = setup(A, volumetric_loading=True)
        headers = enable(A, staff)
        switch(staff, A.cargo_daily.SETTING, True)
        if soft:
            monkeypatch.setenv("PAC_STAGING", "1")
            monkeypatch.setenv("PAC_WAREHOUSE_EXPERIMENT", "1")
            with closing(A.db()) as con, con:
                st = A.settings()
                config, _, _ = A.cargo_management.current(con, st, A.cargo_orders.policy(st))
                updated = A.cargo_management.proposed(config, {"warehouse_pressure":{"mode":"soft"}}, A.AIRPORTS)
                A.cargo_management.persist(con, "PAC0001", config, updated, "save", "Isolated through-cargo check")
        catalogue = json_ok(staff.get(PROGRAMMES))
        json_ok(staff.post(PROGRAMMES, headers={"X-Programme-CSRF": catalogue["csrf"]},
                           json=review_body("R1") | {"types":["B748F"]}))
        with closing(A.db()) as con, con:
            con.execute("UPDATE airframes SET location='VHHH',status='Available' WHERE reg='N748PC'")
        assert A.stock_cargo_orders(background=True)["created"] > 0
        duty = next(row for row in json_ok(staff.get(ROTATIONS))["opportunities"] if row["legacy_source"]["id"] == "R1")
        review = json_ok(staff.post(ROTATIONS, headers=headers, json={"rotation":duty["id"], "registration":"N748PC",
            "planning_method":"estimated", "action":"review"}))["release"]
        assert review["shipments"] and review["payload_reconciliation"]["new_lbs"] > 0
        with closing(A.db()) as con:
            finals = dict(con.execute("SELECT awb,destination FROM cargo_shipments"))
            assert {finals[row["awb"]] for row in review["shipments"]} == {"KCVG"}
            assert not con.execute("SELECT 1 FROM cargo_departure_opportunities").fetchone()
