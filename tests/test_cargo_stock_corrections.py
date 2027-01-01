"""Verify the existing Staff controls against persisted cargo custody and generation."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
import json
import time
from unittest.mock import patch

from otto_fixtures import stock
from test_staff_schedules import PASSWORD, json_ok


def test_rollover_prefilter_keeps_legacy_receipt_authority(tmp_path, monkeypatch):
    import app
    import cargo_orders as orders

    monkeypatch.setattr(app, "DB_PATH", tmp_path / "rollover.sqlite")
    now = int(time.time())
    old = now - 2 * orders.ROLLOVER_GRACE_S
    fresh = now - orders.ROLLOVER_GRACE_S
    cases = (
        (json.dumps({"deadline": fresh}), old, False),
        (f'{{"deadline":{fresh},"deadline":{old}}}', old, True),
        (f'{{"deadline":{fresh},"measurement":NaN}}', old, False),
        ("{invalid", old, True),
        (json.dumps({"deadline": False}), old, True),
        (json.dumps({"deadline": old}), old, True),
        ("{}", fresh, False),
        ("{}", old, True),
        ("{}", None, False),
        (json.dumps({"deadline": old}), None, True),
    )
    expected = set()
    for receipt, deadline, expires in cases:
        _, shipment, _ = stock(app, 1, now=now)[0]
        if expires:
            expected.add(shipment)
        with closing(app.db()) as con, con:
            con.execute("UPDATE cargo_shipments SET data=json_remove(data,'$.deadline') WHERE id=?", (shipment,))
            if deadline is not None:
                con.execute("UPDATE cargo_shipments SET data=json_set(data,'$.deadline',?) WHERE id=?", (deadline, shipment))
            con.execute("UPDATE cargo_movements SET details=? WHERE shipment_id=?", (receipt, shipment))
    with closing(app.db()) as con, con:
        assert orders.withdraw_stale(con, now) == len(expected)
        assert {row[0] for row in con.execute(
            "SELECT id FROM cargo_shipments WHERE status='WITHDRAWN'")} == expected
        assert orders.withdraw_stale(con, now) == 0


def test_cross_mode_stocking_and_rollover():
    import app
    import cargo_network
    import cargo_orders as orders
    import cargo_management
    import lanes

    owner = app.app.test_client()
    json_ok(owner.post("/api/auth/setup", json={"password": PASSWORD}))
    settings = "/api/staff/features"

    def control(key, enabled):
        snapshot = json_ok(owner.get(settings))
        feature = next(f for f in snapshot["features"] if f["id"] == key)
        result = owner.post(settings, headers={"X-Staff-Feature-Confirmation": snapshot["confirmation"]},
                            json={"id": key, "enabled": enabled, "revision": feature["revision"],
                                  "confirmed": True, "reason": "Isolated stock and custody acceptance"})
        assert json_ok(result)["feature"]["effective"] is enabled

    route = app.ROUTES["PAC1022"]
    route_id = route["id"]
    base = time.time()
    worker_clock = [base]

    def stock_state():
        with closing(app.db()) as con:
            return (con.execute("SELECT last,unified FROM cargo_orders_state").fetchone()[:],
                    con.execute("SELECT COUNT(*) FROM cargo_shipments").fetchone()[0])

    def manual():
        client = app.app.test_client()
        json_ok(client.post("/api/auth/login", json={"pilot_id": "PAC0001", "password": PASSWORD}))
        return json_ok(client.post("/api/staff/cargo-stock/restock"))

    def topup():
        with closing(app.db()) as con, con:
            con.execute("BEGIN IMMEDIATE")
            return orders.ensure_route(con, route, app.FLEET, {"name": "PAC Operations"},
                                       "B738F", app.settings(), routes=[route])

    with (patch.object(app.time, "time", side_effect=lambda: worker_clock[0]),
          patch.object(app, "ROUTES", {route_id: route}), patch.dict(cargo_management.FIELDS, baseline=replace(cargo_management.FIELDS["baseline"], default=4_000_000))):
        # A retained legacy route top-up can be newer than the global stock tick.
        assert manual()["created"] > 0
        worker_clock[0] += 120
        with closing(app.db()) as con, con:
            con.execute("UPDATE cargo_shipments SET status='DELIVERED' WHERE status='AT_STATION'")
        assert topup() > 0
        last_route = worker_clock[0]
        saved = stock_state()

        for enabled in (True, False, True, False, True):
            worker_clock[0] += 30
            control(orders.SETTING, enabled)
            with ThreadPoolExecutor(3) as workers:
                attempts = [workers.submit(fn) for fn in
                            (manual, lambda: app.stock_cargo_orders(background=True), topup)]
                assert all((r["created"] if isinstance(r, dict) else r) == 0 for r in (f.result() for f in attempts))
            assert stock_state() == saved

        # The most recent producer was still the legacy route. A new connection
        # (such as a restarted worker) must observe its persisted timestamp.
        worker_clock[0] = base + orders.TICK_S
        assert app.stock_cargo_orders(background=True)["created"] == 0
        assert stock_state() == saved
        worker_clock[0] = last_route + orders.TICK_S
        with ThreadPoolExecutor(2) as workers:
            queued = [workers.submit(fn) for fn in (manual, lambda: app.stock_cargo_orders(background=True))]
            assert sum(result["created"] > 0 for result in (f.result() for f in queued)) == 1
        new = stock_state()
        assert new[0] == (worker_clock[0], 1)
        worker_clock[0] += 1
        control(orders.SETTING, False)
        assert manual()["created"] == topup() == 0
        assert stock_state() == new
        worker_clock[0] += orders.TICK_S
        manual()
        assert stock_state()[0] == (worker_clock[0], 0)
        # Recent first legacy stock stays protected for its own interval.
        worker_clock[0] += 1
        again = stock_state()
        assert manual()["created"] == topup() == 0 and stock_state() == again

    with closing(app.db()) as con, con:
        con.execute("""INSERT INTO pireps(pilot_id,dep,arr,filed_at,category,status,payload_lbs,review_status,demo)
            VALUES('PAC0001','KCVG','KCLT',?,'Scheduled','Delivered',0,'Accepted',0)""", (base-60,))
        con.execute("""INSERT INTO pireps(pilot_id,dep,arr,filed_at,category,status,payload_lbs,review_status,demo)
            VALUES('PAC0001','KCLT','KCVG',?,'Scheduled','Delivered',0,'Pending',0)""", (base-60,))
        performance = lanes.compute(con, base, include_otto=True)
        assert performance["KCVG", "KCLT"]["service_flights"] == 1
        assert ("KCLT", "KCVG") not in performance

    when = worker_clock[0] + 1
    overdue = when - 2*86400
    eligible, protected = {}, {}
    for unified in (False, True):
        for operator in ("human", "otto"):
            for hold in ("", "claimed", "reserved", "active", "recovery", "contract", "partner", "unconfirmed"):
                _, shipment, awb = stock(app, 1, now=when-4*86400, destination="KCVG")[0]
                operation = f"OTTO:cal-{shipment}" if operator == "otto" else f"CAL:{shipment}"
                with closing(app.db()) as con, con:
                    row = con.execute("SELECT data FROM cargo_shipments WHERE id=?", (shipment,)).fetchone()
                    data = json.loads(row[0]) | {orders.SETTING: unified, "deadline": overdue}
                    if hold == "recovery":
                        data["recovery"] = True
                    if hold == "contract":
                        data["contract_id"] = "synthetic"
                    if hold == "partner":
                        con.execute("INSERT INTO bridge_inbound(bridge_id,shipment_id,status) VALUES (?,?, 'taken')",
                                    (f"cal-{shipment}", shipment))
                    con.execute("""UPDATE cargo_shipments SET data=?,status='BOOKED',reserved_booking_key=? WHERE id=?""",
                                (json.dumps(data), operation, shipment))
                    con.execute("""UPDATE cargo_movements SET details=json_set(details,'$.deadline',?)
                                   WHERE shipment_id=? AND event_type='ORDER_RECEIVED'""", (overdue, shipment))
                    if operator == "human":
                        pirep = con.execute("INSERT INTO pireps(pilot_id,review_status,demo) VALUES('PAC0001',?,0)",
                                            ("Pending" if hold == "unconfirmed" else "Accepted",)).lastrowid
                        arrival = f"pirep:{pirep}"
                    else:
                        pirep = None
                        arrival = f"{operation}:arrival"
                        con.execute("""INSERT INTO otto_flights(id,actor,request_key,network,source_id,flight_number,
                            asset_id,registration,aircraft,dep,arr,committed_at,out_at,in_at,block_min,flight_min,
                            distance_nm,payload_lbs,fuel_used_lbs,status,detail)
                            VALUES(?,'CAL',?,'legacy','PAC7001','PAC7001',?,?,'B77F','VHHH','PANC',0,0,0,120,
                                   100,4408,4000,20000,?,'{}')""",
                                    (operation[5:], shipment, shipment, shipment,
                                     "Settling" if hold == "unconfirmed" else "Completed"))
                    cargo_network.record_arrival(con, {"dispatch": {"destination": {"icao": "PANC"}, "flight": "PAC7001"}},
                                                [dict(data, shipment_id=shipment)], {"arr": "PANC", "status": "Delivered"},
                                                operation, arrival, when-1, pirep_id=pirep)
                    if hold == "claimed":
                        cargo_network.claim(con, shipment, f"CAL-{shipment}", when)
                    elif hold == "reserved":
                        con.execute("UPDATE cargo_shipments SET reserved_booking_key='other',status='BOOKED' WHERE id=?",
                                    (shipment,))
                    elif hold == "active":
                        con.execute("INSERT INTO bookings(pilot_id,data,requested_at) VALUES(?,?,?)",
                                    (f"CAL-{shipment}", json.dumps({"dispatch": {"shipments": [data]}}), when))
                    (protected if hold else eligible)[shipment] = (awb, data)

    # Exercise the real Staff switch and tick in both producer modes.
    for unified in (True, False):
        worker_clock[0] = when + (0 if unified else 3*orders.TICK_S)
        with patch.object(app.time, "time", side_effect=lambda: worker_clock[0]):
            control(orders.SETTING, unified)
            control("cargo_intermediate_rollover_enabled", False)
        with closing(app.db()) as con, con:
            orders.tick(con, [], app.FLEET, {}, app.settings(), now=worker_clock[0]+orders.TICK_S, force=True)
            assert con.execute("SELECT COUNT(*) FROM cargo_movements WHERE event_type='ORDER_WITHDRAWN'").fetchone()[0] == 0
    with patch.object(app.time, "time", return_value=worker_clock[0] + orders.TICK_S):
        control("cargo_intermediate_rollover_enabled", True)
    with closing(app.db()) as con, con:
        stamp = worker_clock[0] + 2*orders.TICK_S
        assert orders.tick(con, [], app.FLEET, {}, app.settings(), now=stamp, force=True)["withdrawn"] == 4
        assert orders.tick(con, [], app.FLEET, {}, app.settings(), now=stamp, force=True)["withdrawn"] == 0
        for shipment, (awb, data) in eligible.items():
            row = con.execute("SELECT awb,status,data FROM cargo_shipments WHERE id=?", (shipment,)).fetchone()
            assert (row["awb"], row["status"], json.loads(row["data"])) == (awb, "WITHDRAWN", data)
            assert con.execute("SELECT COUNT(*) FROM cargo_movements WHERE shipment_id=?", (shipment,)).fetchone()[0] == 3
        for shipment in protected:
            assert con.execute("SELECT status FROM cargo_shipments WHERE id=?", (shipment,)).fetchone()[0] != "WITHDRAWN"
