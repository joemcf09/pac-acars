"""Commit-only departure capture through the normal pilot workflow."""
from contextlib import closing
from datetime import datetime, timezone
from unittest.mock import patch

from otto_fixtures import policy, submit
from test_daily_cargo import switch
from test_soc_operations import setup
from test_staff_schedules import json_ok


def test_departure_capture_only_at_commit_and_retry():
    import app as A
    import cargo_departures
    import cargo_orders

    instant = datetime(2026, 11, 10, 2, tzinfo=timezone.utc).timestamp()
    with patch.object(A.time, "time", return_value=instant) as clock:
        staff, pilot, *_ = setup(A, volumetric_loading=True)
        switch(staff, cargo_orders.SETTING, True)
        switch(staff, cargo_departures.SETTING, True)
        body = {"mission_id": "PAC1094", "aircraft": "B752F"}
        assert json_ok(pilot.post("/api/plan/loadsheet", json=body))["cargo_transfer_ids"] == []
        with closing(A.db()) as con:
            assert con.execute("SELECT COUNT(*) FROM cargo_departure_opportunities").fetchone()[0] == 0
        booked = json_ok(pilot.post("/api/booking", json=body))
        assert booked["cargo_transfer_ids"]
        with closing(A.db()) as con:
            assert con.execute("SELECT COUNT(*) FROM cargo_departure_opportunities").fetchone()[0] == 1
            count = con.execute("SELECT COUNT(*) FROM cargo_shipments").fetchone()[0]
        assert pilot.post("/api/booking", json=body).status_code == 409
        json_ok(pilot.delete("/api/booking"))
        clock.return_value += 60
        json_ok(pilot.post("/api/booking", json=body))
        with closing(A.db()) as con:
            assert con.execute("SELECT COUNT(*) FROM cargo_departure_opportunities").fetchone()[0] == 1
            assert con.execute("SELECT COUNT(*) FROM cargo_shipments").fetchone()[0] == count

        with closing(A.db()) as con, con:
            con.execute("INSERT INTO airframes(reg,type,location,status) VALUES('DC7A-77','B77F','VHHH','Available')")
        confirmation = policy(staff, True, 6)
        release, preview = submit(staff, confirmation, dict(network="legacy", source_id="PAC7001",
            registration="DC7A-77", cargo_ids=None), commit=False)
        assert not preview["loadsheet"]["shipments"]
        with closing(A.db()) as con:
            assert con.execute("SELECT COUNT(*) FROM cargo_departure_opportunities").fetchone()[0] == 1
        headers = {"X-Otto-Confirmation": confirmation}
        endpoint = "/api/staff/otto/dispatch"
        dispatch = json_ok(staff.post(endpoint, headers=headers, json=release))
        assert json_ok(staff.post(endpoint, headers=headers, json=release))["id"] == dispatch["id"]
        with closing(A.db()) as con:
            assert con.execute("SELECT COUNT(*) FROM cargo_departure_opportunities").fetchone()[0] == 2
            assert con.execute("SELECT COUNT(*) FROM cargo_shipments WHERE origin='VHHH' AND status='BOOKED'").fetchone()[0]
