"""Daily commercial stock, physical loading and retention use isolated PAC state."""
from contextlib import closing
from datetime import datetime, timezone
from unittest.mock import patch

from test_soc_operations import setup
from test_staff_schedules import json_ok


def switch(staff, key, enabled):
    current = json_ok(staff.get("/api/staff/features"))
    state = next(row for row in current["features"] if row["id"] == key)
    return json_ok(staff.post("/api/staff/features", headers={
        "X-Staff-Feature-Confirmation": current["confirmation"]
    }, json={"id": key, "enabled": enabled, "reason": "Isolated DC-07A validation",
             "confirmed": True, "revision": state["revision"]}))


def test_daily_without_history_and_one_click_fill():
    import app as A
    import cargo_daily
    import cargo_orders

    clock = datetime(2026, 11, 10, 2, tzinfo=timezone.utc).timestamp()
    with patch.object(A.time, "time", return_value=clock) as now:
        staff, pilot, *_ = setup(A, volumetric_loading=True)
        switch(staff, cargo_orders.SETTING, True)
        switch(staff, cargo_daily.SETTING, True)
        sources = ("PAC1146", "PAC2046", "PAC2051", "PAC2048", "PAC1094")
        routes = {key: A.ROUTES[key] for key in sources}
        with patch.object(A,"ROUTES", routes):
            for hour in range(5):
                now.return_value = clock + hour * 3600
                result = A.stock_cargo_orders(background=True)
                assert result is not None
            with closing(A.db()) as con:
                rolls = dict(con.execute("SELECT destination,target_lbs FROM cargo_daily_markets WHERE origin='MPTO'"))
                assert set(rolls) == {"KMIA", "SKBO", "SPJC", "MROC"}
                assert all(lbs > 0 for lbs in rolls.values())
                before = list(map(tuple, con.execute("""SELECT origin,destination,roll,target_lbs FROM cargo_daily_markets
                    ORDER BY origin,destination""")))
                shipment_count = con.execute("SELECT COUNT(*) FROM cargo_shipments").fetchone()[0]
                assert shipment_count > 0
            body = {"mission_id":"PAC1146", "aircraft":"B752F"}
            plan = json_ok(pilot.post("/api/plan/loadsheet", json=body))
            assert plan["cargo_transfer_ids"]
            picked = plan["cargo_transfer_ids"][:1]
            filled = json_ok(pilot.post("/api/plan/loadsheet", json=dict(body,
                cargo_transfer_ids=picked, fill_available=True)))
            assert filled["cargo_transfer_ids"][:1] == picked
            assert filled["totals"]["loaded_payload_lbs"] > filled["totals"]["weight_lbs"]
            switch(staff, cargo_daily.ORDINARY, False)
            final = json_ok(pilot.post("/api/booking", json=dict(body,
                cargo_transfer_ids=filled["cargo_transfer_ids"])))
            assert final["cargo_transfer_ids"] == filled["cargo_transfer_ids"]
            with closing(A.db()) as con:
                after = list(map(tuple, con.execute("""SELECT origin,destination,roll,target_lbs FROM cargo_daily_markets
                    ORDER BY origin,destination""")))
                assert before == after
                assert con.execute("SELECT COUNT(*) FROM cargo_shipments").fetchone()[0] == shipment_count


def test_retention_is_atomic_and_protects_references():
    import sqlite3

    import cargo_network
    import cargo_retention
    import cargo_revenue

    with closing(sqlite3.connect(":memory:")) as con:
        con.row_factory = sqlite3.Row
        cargo_network.migrate(con)
        cargo_revenue.migrate(con)
        cargo_retention.migrate(con)
        issued = cargo_network._next_awb(con,set())
        for identifier, awb in (("good", issued), ("protected", cargo_network._next_awb(con,set()))):
            con.execute("""INSERT INTO cargo_shipments(id,awb,booking_key,source_awb,origin,destination,
               current_station,status,shipper,consignee,commodity,pieces,gross_weight_lbs,handling,data,created_at,updated_at)
               VALUES(?,?,?,?,'MPTO','KMIA','MPTO','WITHDRAWN','PAC','Customer','General',5,1000,'[]',
                      '{"order":true,"generation_source":"daily_scheduled"}',100,200)""",
               (identifier,awb,"ORDER:"+identifier,awb))
            for kind, stamp, status, origin, destination, details in (
                ("ORDER_RECEIVED",100,"AT_STATION",None,"MPTO","{}"),
                ("ORDER_WITHDRAWN",200,"WITHDRAWN","MPTO",None,'{"disposition":"origin","lost_revenue":123}'),
            ):
                con.execute("""INSERT INTO cargo_movements(shipment_id,event_key,event_type,event_time,status,from_station,
                    to_station,details) VALUES(?,?,?,?,?,?,?,?)""",
                    (identifier,f"{identifier}:{kind}",kind,stamp,status,origin,destination,details))
        con.execute("UPDATE cargo_shipments SET claimed_by='PAC0999' WHERE id='protected'")
        con.commit()
        con.execute("BEGIN")
        assert cargo_retention.advance(con, cargo_retention.RETENTION+300)["Eligible"] == 1
        con.rollback()
        assert con.execute("SELECT COUNT(*) FROM cargo_shipments").fetchone()[0] == 2
        with con:
            con.execute("BEGIN")
            cargo_retention.advance(con,cargo_retention.RETENTION+300)
        assert con.execute("SELECT id FROM cargo_shipments").fetchone()[0] == "protected"
        assert tuple(con.execute("SELECT shipments,pounds,foregone_cents FROM cargo_unused_native_daily").fetchone()) == (1,1000,12300)
        assert cargo_network._next_awb(con,set()) != issued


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
