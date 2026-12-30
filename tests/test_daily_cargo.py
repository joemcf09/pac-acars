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
    import bridge
    import cargo_daily
    import cargo_orders

    clock = datetime(2026, 11, 10, 2, tzinfo=timezone.utc).timestamp()
    with patch.object(A.time, "time", return_value=clock) as now:
        staff, pilot, *_ = setup(A, volumetric_loading=True)
        switch(staff, cargo_orders.SETTING, True)
        switch(staff, cargo_daily.SETTING, True)
        with closing(A.db()) as con, con:
            bridge._record_intake(con, dict(id="DC07A-BRIDGE-TEST", gateway="MPTO", dest="KMIA", lb=1000, pcs=10,
                from_va="FIXTURE", description="Synthetic electronic accessories"), clock)
        sources = {
            "PAC1146": "B752F", "PAC2046": "B752F", "PAC2051": "B752F", "PAC2048": "B752F",
            "PAC1094": "B738F", "PAC1093": "B763F", "PAC7020": "B763F",
        }
        routes = {key: A.ROUTES[key] for key in sources}
        routes["PAC1069"] = A.ROUTES["PAC1069"]
        preview_path = "/api/staff/cargo-demand/preview"
        preview_query = {"origin": "PANC", "destination": "PASC", "date": "2026-11-10"}
        with patch.object(A,"ROUTES", routes):
            before_stock = json_ok(staff.get(preview_path, query_string=preview_query))["daily"]["market"]
            assert before_stock["completion"] == "unvisited"
            for hour in range(5):
                now.return_value = clock + hour * 3600
                result = A.stock_cargo_orders(background=True)
                assert result is not None
            after_stock = json_ok(staff.get(preview_path, query_string=preview_query))["daily"]["market"]
            assert before_stock["reference_lbs"] == after_stock["reference_lbs"]
            assert before_stock["target_lbs"] == after_stock["target_lbs"]
            with closing(A.db()) as con:
                rolls = dict(con.execute("SELECT destination,target_lbs FROM cargo_daily_markets WHERE origin='MPTO'"))
                assert set(rolls) == {"KMIA", "SKBO", "SPJC", "MROC"}
                assert all(lbs > 0 for lbs in rolls.values())
                before = list(map(tuple, con.execute("""SELECT origin,destination,roll,target_lbs FROM cargo_daily_markets
                    ORDER BY origin,destination""")))
                shipment_count = con.execute("SELECT COUNT(*) FROM cargo_shipments").fetchone()[0]
                assert shipment_count > 0
                assert cargo_daily.market_state(con, "MPTO", "KMIA", clock)["diagnostics"]["initial_ready_lbs"] >= 1000
            for mission, aircraft in sources.items():
                preview = json_ok(pilot.post("/api/plan/loadsheet", json={"mission_id": mission, "aircraft": aircraft}))
                assert preview["cargo_transfer_ids"], (mission, aircraft)
            from otto_fixtures import policy

            confirmation = policy(staff, True, 6)
            with closing(A.db()) as con, con:
                con.execute("INSERT INTO airframes(reg,type,location,status) VALUES('DC7A-FILL','B752F','MPTO','Available')")
            otto = json_ok(staff.post("/api/staff/otto/loadsheet", headers={"X-Otto-Confirmation": confirmation},
                json=dict(network="legacy", source_id="PAC2046", registration="DC7A-FILL", cargo_ids=None)))
            assert otto["cargo_ids"]
            assert otto["loadsheet"]["totals"]["loaded_payload_lbs"] > otto["loadsheet"]["totals"]["weight_lbs"]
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


def test_additional_exports_keep_their_own_stock_credit(tmp_path, monkeypatch):
    import app as A
    import cargo_daily
    from otto_fixtures import stock

    now = datetime(2026, 11, 10, 2, tzinfo=timezone.utc).timestamp()
    monkeypatch.setattr(A, "DB_PATH", tmp_path / "additional-export.sqlite")
    seeded = stock(A, 2, now=now, origin="ZSPD", destination="PANC")
    route = A.ROUTES["PAC7005"]
    with closing(A.db()) as con, con:
        con.execute("""UPDATE cargo_shipments SET data=json_set(data,'$.generation_source','strategic_export',
            '$.organic_export_path',json('["PANC"]')) WHERE id=?""", (seeded[0][1],))
        ready, committed = cargo_daily.stock(con, "ZSPD", [route], now)
        assert ready["PANC"] == 8000 and committed["PANC"] == 0
        ordinary, committed = cargo_daily.stock(con, "ZSPD", [route], now, separate_strategic=True)
        assert ordinary["PANC"] == 4000 and committed["PANC"] == 0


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


def test_reference_uses_assigned_aircraft_and_independent_through_departures():
    import app as A
    import cargo_daily

    when = datetime(2026, 11, 10, tzinfo=timezone.utc).timestamp()
    day = "2026-11-10"
    trunk = dict(A.ROUTES["PAC7001"], aircraft=["B77F", "B748F"])
    through = []
    for index, (route, aircraft) in enumerate((("PAC7008", "B748F"), ("PAC7009", "B77F"))):
        onward = dict(A.ROUTES[route], aircraft=[aircraft])
        identity = f"fixture-{index}"
        through.append(dict(trunk, id=identity, destination=onward["destination"],
            rotation_path=[trunk, onward], rotation_opportunities=[dict(id=identity, day=day,
                published=True, assigned=aircraft, departure=when+3600, types=[aircraft],
                path=[trunk["destination"]["icao"], onward["destination"]["icao"]], sectors=["same-source", route])]))
    ordinary = dict(trunk, cargo_legacy_available=True)
    rules = {**A.settings(), cargo_daily.SETTING: True, A.cargo_orders.SETTING: True}
    with closing(A.db()) as con:
        config, _, _ = A.cargo_management.current(con, rules, A.cargo_orders.policy(rules))
        config["fields"].update(global_pct=100, hub_pct=100, station_pct=100, daily_variation_pct=0,
                                daily_directional=0, daily_seasonal=0)
        routes = [ordinary, *through]
        payload_limit = lambda route, code: 240_000 if code == "B748F" else 170_000
        baseline = cargo_daily.build(con, routes, A.FLEET, config, when, payload_limit)
        assert set(baseline) == {("VHHH", "PANC"), ("VHHH", "KCVG"), ("VHHH", "KLAX")}
        for route, code in zip(through, ("B748F", "B77F")):
            market = baseline["VHHH", route["destination"]["icao"]]
            assert market.references[0]["aircraft"] == code
            assert market.references[0]["rationale"] == "Assigned aircraft"
            assert market.references[0]["net_lbs"] == market.reference
        config["overrides"]["VHHH"] = {"origin_pct":175}
        config["fields"]["global_pct"] = 80
        changed = cargo_daily.build(con, routes, A.FLEET, config, when, payload_limit)
    for key, market in changed.items():
        assert market.factors["origin"] == 1.75
        assert abs(market.target - baseline[key].target * 1.4) <= 2
