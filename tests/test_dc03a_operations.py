"""Inventory and retained Otto reporting acceptance on isolated PAC data."""
from contextlib import closing
import time
from unittest.mock import patch

from otto_fixtures import dispatch_body, stock, submit
from test_cargo_intelligence import setup
from test_staff_schedules import json_ok


def test_warehouse_views_follow_the_same_custody_snapshot():
    import app
    import otto
    import warehouses

    client, token = setup(app)
    now = int(time.time())
    observations = {
        "PANC": (18, 364), "LIMC": (33, 291), "KLAX": (39, 225),
        "HAAB": (31, 181), "EDDP": (81, 118),
    }
    for code, (shelf_pct, physical_pct) in observations.items():
        capacity = warehouses.capacity(code)
        stock(app, 1, now=now, origin=code, destination="KCVG", weight_lbs=capacity*shelf_pct//100)
        _, held, _ = stock(app, 1, now=now, origin=code, destination="KCVG",
                            weight_lbs=capacity*(physical_pct-shelf_pct)//100)[0]
        _, closed, _ = stock(app, 1, now=now, origin=code, destination="KCVG", weight_lbs=400000)[0]
        with closing(app.db()) as con, con:
            con.execute("UPDATE cargo_shipments SET status='BOOKED',reserved_booking_key='old-hold' WHERE id=?", (held,))
            con.execute("UPDATE cargo_shipments SET status='WITHDRAWN' WHERE id=?", (closed,))

    load = stock(app, 1, now=now, destination="PANC", weight_lbs=5000)[0]
    flight, _, preview = submit(client, token, dispatch_body("PAC7001", load))
    _, claim, _ = stock(app, 1, now=now, origin="PANC", destination="KCVG", weight_lbs=1000)[0]
    _, transfer, _ = stock(app, 1, now=now, origin="PANC", destination="KCVG", weight_lbs=2000)[0]
    with closing(app.db()) as con, con:
        con.execute("UPDATE cargo_shipments SET claimed_by='PAC0001',claimed_until=? WHERE id=?", (now+3600, claim))
        con.execute("UPDATE cargo_shipments SET origin='RJAA',status='HELD_AT_STATION' WHERE id=?", (transfer,))
        # A separate movement must never duplicate the physical AWB.
        con.execute("""INSERT INTO cargo_movements(shipment_id,event_key,event_type,event_time,to_station,status,details)
            VALUES(?,'duplicate-observation','FLIGHT_ARRIVAL',?,'PANC','HELD_AT_STATION','{}')""", (transfer, now))

    def station(code):
        args = {"q": code, "page": 1}
        pilot = json_ok(client.get("/api/cargo/stations", query_string={**args, "warehouse": "1"}))["stations"][0]
        staff = json_ok(client.get("/api/staff/cargo-stock", query_string=args))["stations"][0]
        assert pilot == staff
        return pilot

    with patch.object(app, "stock_cargo_orders", return_value=None):
        for code, (shelf, physical) in observations.items():
            row = station(code)
            drift = 0.5 if code == "PANC" else 0
            assert row["occupancy_pct"] == physical + drift
            assert row["waiting_lbs"] == warehouses.capacity(code)*shelf//100 + (3000 if code == "PANC" else 0)
            assert row["admission_headroom_lbs"] == 0
        panc = station("PANC")
        assert panc["inbound_lbs"] == panc["otto_committed_lbs"] == 5000
        assert panc["projected_pct"] > panc["occupancy_pct"]
        assert panc["available_lbs"] == panc["waiting_lbs"] - 1000
        assert panc["transfer_lbs"] == 2000
        assert otto.advance(app.db, app.app.logger, lambda: preview["planned_out"]+1) == (1, 0)
        assert station("PANC")["airborne_inbound_lbs"] == 5000
        assert station("VHHH")["physical_lbs"] == 0
        tracking = json_ok(client.get("/api/cargo/shipments", query_string={"q": load[2], "page":1}))["shipments"][0]
        assert tracking["in_transit"] and tracking["custody_station"] is None
        assert otto.advance(app.db, app.app.logger, lambda: preview["planned_in"]+1) == (2, 0)
        assert station("PANC")["inbound_lbs"] == 0
        history = json_ok(client.get("/api/staff/otto?tab=history"))
        record = json_ok(client.get(f"/api/staff/otto/{flight}"))
        listed = history["flights"][0]
        assert listed["revenue"] == record["settlement"]["revenue"]
        assert record["movements"][0]["awb"] == load[2]
        assert record["movements"][0]["to_station"] == "PANC"
        assert listed["contribution"] == listed["revenue"]-listed["cost"]

    first = json_ok(client.get("/api/cargo/stations?warehouse=1&per_page=10"))
    second = json_ok(client.get("/api/cargo/stations?warehouse=1&per_page=10&page=2"))
    assert first["total"] == second["total"] > 10
    assert len(first["stations"]) == len(second["stations"]) == 10
    assert first["network_physical_lbs"] == second["network_physical_lbs"]
    assert set(r["icao"] for r in first["stations"]).isdisjoint(r["icao"] for r in second["stations"])
    assert json_ok(client.get("/api/cargo/stations?warehouse=1&q=Anchorage&scope=hub"))["stations"][0]["icao"] == "PANC"
    with closing(app.db()) as con, con:
        assert warehouses.fill(con)["PANC"]["pct"] == 18
        config = app.cargo_management.current(con, app.settings(), app.cargo_orders.policy(app.settings()))[0]
        legacy = warehouses.station_inventory(con, config, now=now, unified=False)["PANC"]
        assert legacy["physical_lbs"] == panc["physical_lbs"]
        assert legacy["admission_pct"] == 85
        assert legacy["admission_headroom_lbs"] > 0

    with closing(app.db()) as con, con:
        con.executemany("""INSERT INTO cargo_shipments(id,awb,booking_key,source_awb,origin,destination,current_station,
            status,shipper,consignee,commodity,pieces,gross_weight_lbs,handling,security_status,data,created_at,updated_at)
            VALUES(?,?,?,?,'KLAX','KCVG','KLAX','AT_STATION','Scale','Test','Cargo',1,200,'[]','SPX','{}',?,?)""",
            ((f"{i:032x}", f"SCALE-{i}", f"ORDER:scale{i}", f"SCALE-{i}", now, now) for i in range(12000)))

    start = time.monotonic()
    page = json_ok(client.get("/api/cargo/shipments?view=opportunities&station=KLAX&size=25&page=30&station_counts=1"))
    stock_page = json_ok(client.get("/api/cargo/stations?warehouse=1&q=KLAX"))
    assert time.monotonic()-start < 5
    assert page["total"] == 12001 and len(page["shipments"]) == 25 and page["page"] == 30
    assert next(station for station in page["station_counts"] if station["icao"] == "KLAX")["shipments"] == 12001
    assert stock_page["stations"][0]["waiting_awbs"] == 12001
