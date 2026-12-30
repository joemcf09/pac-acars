"""Cargo eligibility, custody and accounting through scheduled and unscheduled Otto routes."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
import time
from unittest.mock import Mock, patch

from otto_fixtures import dispatch_body, otto_accounts, policy, simbrief_document, stock, submit
from test_soc_operations import setup, switch
from test_staff_schedules import PASSWORD, URL, json_ok


API = "/api/staff/otto"
ALL = "all_available"


def test_consolidation_and_unscheduled_cargo():
    import app as A
    import cargo_network
    import cargo_reconciliation
    import cargo_revenue
    import otto
    import warehouses
    from finance_periods import Period
    from finance_reporting import transaction_ledger

    staff, pilot, *_ = setup(A, enforce_airframes=True, volumetric_loading=True, directional_cargo_demand=False)
    # Keep this custody test's three air sectors distinct. The road feeder test covers final delivery from KCVG.
    demand = json_ok(staff.get("/api/staff/cargo-demand/management"))
    json_ok(staff.post("/api/staff/cargo-demand/management", headers={"X-Cargo-Confirmation":demand["confirmation"]},
                      json=dict(action="save", revision=demand["revision"], edits={"fields":{"road_max_nm":0}})))
    accounts = otto_accounts(A, PASSWORD)
    nonce = policy(staff, True, 20)
    auth = {"X-Otto-Confirmation": nonce}
    now = int(time.time())
    clock = Mock(wraps=time)
    clock.time.return_value = now

    def get_options(source, network="legacy", cargo_scope=ALL):
        return json_ok(staff.get(API + "/options", query_string=dict(
            network=network, source_id=source, cargo_scope=cargo_scope)))["cargo"]

    def packet(route, frame, sid=None, network="legacy"):
        return dict(dispatch_body(route, (frame[0], sid or frame[1], frame[2]), network=network), cargo_scope=ALL)

    def dispatch(body):
        return submit(staff, nonce, body)

    def inventory(sid):
        with closing(A.db()) as con:
            return dict(con.execute("SELECT * FROM cargo_shipments WHERE id=?", (sid,)).fetchone())

    def movement(sid):
        with closing(A.db()) as con:
            rows = con.execute("SELECT * FROM cargo_movements WHERE shipment_id=? AND event_type='FLIGHT_ARRIVAL' ORDER BY id",
                               (sid,)).fetchall()
            return [dict(row, details=json.loads(row["details"])) for row in rows]

    def stored(flight):
        with closing(A.db()) as con:
            return dict(con.execute("SELECT * FROM otto_flights WHERE id=?", (flight,)).fetchone())

    def due(at, count):
        clock.time.return_value = at
        assert otto.advance(A.db, A.app.logger, clock.time) == (count, 0)
        assert otto.advance(A.db, A.app.logger, clock.time) == (0, 0)

    def finish(flight, *, expedite=False):
        row = stored(flight)
        due(row["out_at"], 1)
        if expedite:
            clock.time.return_value = row["out_at"] + 60
            json_ok(staff.post(f"{API}/{flight}/expedite", headers=auth,
                               json=dict(reason="Synthetic arrival acceptance", confirmed=True)), 202)
            due(clock.time() + 1, 2)
        else:
            due(row["in_at"] + 1, 2)
        return stored(flight)

    direct = stock(A, 1, now=now, destination="PANC")[0]
    far, onward = stock(A, 2, now=now, destination="KCLT")
    blocked = stock(A, 8, now=now, destination="KCLT")
    released_partner, blocked_partner = stock(A, 2, now=now, destination="KCLT")
    with closing(A.db()) as con, con:
        for tail, update in zip(blocked, (
                "status='DELIVERED'", "status='BOOKED'", "reserved_booking_key='another-release'",
                "claimed_by='PAC0002',claimed_until=9999999999", "security_status='UNSCREENED'",
                "current_station='PANC'", "data='{}'", "data=json_set(data,'$.contract_id','fixture-contract')")):
            con.execute(f"UPDATE cargo_shipments SET {update} WHERE id=?", (tail[1],))
        for partner in (released_partner, blocked_partner):
            con.execute("UPDATE cargo_shipments SET booking_key=?, data=json_set(data,'$.interline',json('{}')) WHERE id=?",
                        ("INTERLINE:" + partner[1], partner[1]))
        con.execute("""INSERT INTO bridge_inbound(bridge_id,shipment_id,awb,status,gateway,dest,taken_at)
                       VALUES(?,?,?,'taken','VHHH','KCLT',?)""", (released_partner[1], *released_partner[1:], now))

    with patch.object(otto, "time", clock):
        all_options = {row["id"]: row for row in get_options("PAC7001")}
        route_options = {row["id"] for row in get_options("PAC7001", cargo_scope="route_compatible")}
        assert direct[1] in route_options and far[1] not in route_options
        assert all_options[far[1]]["routing"]["classification"] == "consolidation"
        assert all_options[far[1]]["customer_deadline"] == now + 14 * 86400
        assert released_partner[1] in all_options and blocked_partner[1] not in all_options
        assert all(tail[1] not in all_options for tail in blocked)
        observer = A.app.test_client()
        json_ok(observer.post("/api/auth/login", json=dict(pilot_id=accounts["observer"], password=PASSWORD)))
        assert observer.get(API + "/options?network=legacy&source_id=PAC7001&cargo_scope=all_available").status_code == 403
        query = json_ok(staff.get(API + "/schedules?flight=PAC7001&freight=all"))["schedules"][0]
        assert query["freight_lbs"] == 4000 and query["consolidation_lbs"] == 12000
        assert query["station_freight_lbs"] == 16000
        overweight = stock(A, 1, now=now, destination="KCLT", weight_lbs=400_000)[0]
        oversize = stock(A, 1, now=now, destination="KCLT")[0]
        with closing(A.db()) as con, con:
            con.execute("UPDATE cargo_shipments SET data=json_set(data,'$.awb_doc.vol_m3',5000) WHERE id=?", (oversize[1],))
        for tail, message in ((overweight, "payload limit"), (oversize, "usable cargo volume")):
            rejected = json_ok(staff.post(API + "/dispatch", headers=auth,
                json=dict(packet("PAC7001", tail), action="preview")), 409)
            assert message in rejected["error"]

        assert pilot.post("/api/booking", json=dict(mission_id="PAC7001", aircraft="B77F", airframe=far[0],
            cargo_transfer_ids=[far[1]], ofp={"payload_lbs":4000})).status_code == 409
        for denied in (blocked[2][1], blocked[3][1], blocked[4][1], blocked[7][1], blocked_partner[1]):
            json_ok(staff.post(API + "/dispatch", headers=auth, json=dict(packet("PAC7001", far, denied),
                                                                         action="preview")), 409)
        _, preview = submit(staff, nonce, packet("PAC7001", far), commit=False)
        assert preview["shipments"][0]["routing"]["classification"] == "consolidation"
        assert preview["revenue"] > 0 and preview["cost"] > 0
        with closing(A.db()) as con, con:
            con.execute("UPDATE cargo_shipments SET claimed_by='PAC0002',claimed_until=? WHERE id=?", (now+900, far[1]))
        request, _ = submit(staff, nonce, packet("PAC7001", onward), commit=False)
        assert staff.post(API + "/dispatch", headers=auth, json=dict(request, cargo_ids=[far[1]],
                           review=preview["review"])).status_code == 409
        with closing(A.db()) as con, con:
            con.execute("UPDATE cargo_shipments SET claimed_by=NULL,claimed_until=NULL WHERE id=?", (far[1],))

        duplicate = A.app.test_client()
        json_ok(duplicate.post("/api/auth/login", json=dict(pilot_id="PAC0001", password=PASSWORD)))
        duplicate_token = json_ok(duplicate.get(API))["confirmation"]
        first, first_review = submit(staff, nonce, packet("PAC7001", far), commit=False)
        second, _ = submit(duplicate, duplicate_token, packet("PAC7001", onward, far[1]), commit=False)
        with ThreadPoolExecutor(2) as pool:
            outcomes = [job.result() for job in (
                pool.submit(staff.post, API + "/dispatch", headers=auth, json=first),
                pool.submit(duplicate.post, API + "/dispatch", headers={"X-Otto-Confirmation": duplicate_token}, json=second))]
        assert sorted(r.status_code for r in outcomes) == [200, 409]
        first_flight = next(r.json["id"] for r in outcomes if r.status_code == 200)
        assert finish(first_flight)["revenue"] == first_review["revenue"]
        assert inventory(far[1])["current_station"] == "PANC" and inventory(far[1])["status"] == "AT_STATION"

        onward_tail = stock(A, 1, now=now, origin="PANC", destination="KCVG")[0]
        second_flight, _, second_review = dispatch(packet("PAC7008", onward_tail, far[1]))
        assert finish(second_flight, expedite=True)["revenue"] == second_review["revenue"] > 0
        row = inventory(far[1])
        assert (row["current_station"], row["origin"], row["destination"], row["awb"], row["status"]) == (
            "KCVG", "VHHH", "KCLT", far[2], "AT_STATION")
        arrivals = movement(far[1])
        assert [row["to_station"] for row in arrivals] == ["PANC", "KCVG"]
        assert all(row["status"] == "AT_STATION" and row["details"]["aircraft"] == "B77F" for row in arrivals)
        with closing(A.db()) as con:
            entry = cargo_revenue.diagnostic(con, far[1])
            assert 0 < entry["recognized_cents"] < entry["terms"]["maximum_cents"]
            assert len(entry["effects"]) == 2

        human_tail = stock(A, 1, now=now, origin="KCVG", destination="KCLT", aircraft="B738F")[0]
        booked = json_ok(pilot.post("/api/booking", json=dict(mission_id="PAC1022", aircraft="B738F", airframe=human_tail[0],
            cargo_transfer_ids=[far[1]], ofp={"payload_lbs":4000})))
        assert any(s["awb"] == far[2] for s in booked["dispatch"]["shipments"])
        assert inventory(far[1])["status"] == "BOOKED"
        assert staff.get(API + "/options?network=legacy&source_id=PAC1022&cargo_scope=all_available").status_code == 409
        assert far[1] not in {item["id"] for item in get_options("PAC1001")}
        json_ok(pilot.delete("/api/booking", json={"requested_at": booked["requested_at"]}))

        # A backward movement neither revalues a frozen AWB nor records the same interval twice.
        backward_tail = stock(A, 1, now=now, origin="KCVG", destination="PANC")[0]
        reverse_route = next(route["id"] for route in A.ROUTES.values()
                             if route["origin"]["icao"] == "KCVG" and route["destination"]["icao"] == "PANC")
        backward, _, backward_review = dispatch(packet(reverse_route, backward_tail, far[1]))
        assert backward_review["shipments"][0]["sector_revenue"]["reason"] == "no_forward_progress"
        assert finish(backward)["revenue"] == 0 and stored(backward)["cost"] > 0
        with closing(A.db()) as con:
            assert cargo_revenue.diagnostic(con, far[1])["recognized_cents"] == entry["recognized_cents"]

        def commercial_route(tail, destination, method="estimated", extra=()):
            selection = dict(cargo_scope=ALL, cargo_ids=[tail[1], *extra], loading_mode="commercial", network="positioning")
            planned = json_ok(staff.post(API + "/plan", headers=auth, json=dict(selection, action="route",
                registration=tail[0], destination=destination, planning_method=method)))
            return planned, dict(selection, route_token=planned["token"], planning_method=method)

        first_tail = stock(A, 1, now=now, origin="YBBN", destination="VHHH", aircraft="MD11F")[0]
        unloaded = stock(A, 1, now=now, origin="YBBN", destination="KCLT", aircraft="MD11F")[0]
        with patch.dict(A.FLEET["MD11F"], usable_fuel_lbs=150_000):
            planned, itinerary = commercial_route(first_tail, "VHHH", extra=[unloaded[1]])
        assert planned["route"]["payload_lbs"] == 8000 and len(planned["route"]["sectors"]) > 1
        itinerary["cargo_unloads"] = {unloaded[1]: 0}
        assert staff.post(API + "/dispatch", headers=auth, json=dict(itinerary, cargo_ids=[far[1]], action="preview")).status_code == 409
        original, _, reviewed = dispatch(itinerary)
        retained = next(item["sector_revenue"] for item in reviewed["shipments"] if item["shipment_id"] == first_tail[1])
        assert retained["reason"] == "retained_aboard" and retained["amount_cents"] is None
        expected = {sector["flight_number"]: sector for sector in reviewed["positioning"]["sectors"]}
        assert reviewed["positioning"]["revenue"] > reviewed["revenue"] > 0
        prior_id, labels = original, []
        while prior_id:
            row = stored(prior_id)
            due(row["out_at"], 1)
            with closing(A.db()) as con:
                live = next(f for f in otto.live_descriptors(con, A.AIRPORTS, False) if f["id"] == prior_id)
                assert live["unscheduled_cargo"] and not live["positioning"] and "payload_lbs" not in live
            if prior_id == original:
                clock.time.return_value = row["in_at"] + 1
                with patch.object(otto, "save_sector", side_effect=RuntimeError("Synthetic continuation failure")):
                    assert otto.advance(A.db, A.app.logger, clock.time) == (1, 1)
                assert inventory(first_tail[1])["current_station"] == row["dep"]
                assert inventory(first_tail[1])["reserved_booking_key"] == "OTTO:" + original
                assert not movement(first_tail[1])
                with closing(A.db()) as con:
                    assert warehouses.onboard_cargo(con)[first_tail[1]]["station"] == row["arr"]
                    assert unloaded[1] not in warehouses.onboard_cargo(con)
                    assert warehouses.admission_inventory(con)[row["arr"]][1] - warehouses.physical_inventory(con)[row["arr"]][1] == 4000
                due(row["in_at"] + 61, 1)
            else:
                due(row["in_at"]+1, 2)
            labels.append(stored(prior_id)["flight_number"])
            current = inventory(first_tail[1])
            with closing(A.db()) as con:
                next_sector = con.execute("""SELECT id FROM otto_flights WHERE source_id=? AND status='Committed'""",
                                          (row["source_id"],)).fetchone()
            assert current["current_station"] == row["arr"]
            if next_sector:
                assert current["status"] == "BOOKED" and current["reserved_booking_key"] == "OTTO:" + next_sector[0]
                assert movement(first_tail[1])[-1]["details"]["otto_routing"]["technical_stop"]
                with closing(A.db()) as con, con:
                    deferred = cargo_revenue.diagnostic(con, first_tail[1])
                    assert not deferred["effects"] and deferred["terms"]["maximum_cents"] > 0
                    tables = cargo_reconciliation.tables_in(con)
                    stored_awb = dict(con.execute("SELECT * FROM cargo_shipments WHERE id=?", (first_tail[1],)).fetchone())
                    census = cargo_reconciliation.describe(con, stored_awb, tables, cargo_reconciliation.held_manifests(con, tables), clock.time())
                    assert census["commercial_movement"] == deferred["movement"] == "retained_aboard"
                    assert census["remaining_cents"] == deferred["remaining_cents"]
                    onboard = warehouses.onboard_cargo(con)
                    assert onboard[first_tail[1]]["registration"] == first_tail[0]
                    assert onboard[first_tail[1]]["next_station"] == stored(next_sector[0])["arr"]
                    assert unloaded[1] not in onboard
                    config = A.cargo_management.current(con, A.settings(), A.cargo_orders.policy(A.settings()))[0]
                    snapshot = warehouses.station_inventory(con, config, now=clock.time())[row["arr"]]
                    assert snapshot["onboard_lbs"] == 4000
                    assert snapshot["admission_used_lbs"] - snapshot["physical_lbs"] == 4000
                    assert first_tail[1] not in {item["id"] for item in A.cargo_network.waiting_transfers(con, row["arr"], clock.time())}
                    con.execute("SAVEPOINT tail_reconciliation")
                    con.execute("UPDATE airframes SET location='KCVG' WHERE reg=?", (first_tail[0],))
                    assert first_tail[1] not in warehouses.onboard_cargo(con)
                    assert warehouses.admission_inventory(con) == warehouses.physical_inventory(con)
                    con.execute("ROLLBACK TO tail_reconciliation")
                    con.execute("RELEASE tail_reconciliation")
                tracking = json_ok(staff.get("/api/cargo/shipments", query_string={"q":first_tail[2]}))["shipments"][0]
                assert tracking["onboard"]["station"] == row["arr"] and tracking["reserved"]
                if prior_id == original:
                    stock_at_stop = inventory(unloaded[1])
                    assert stock_at_stop["status"] == "AT_STATION" and stock_at_stop["reserved_booking_key"] is None
                    assert stock_at_stop["current_station"] == row["arr"]
            else:
                assert current["status"] == "DELIVERED" and current["reserved_booking_key"] is None
            completed = stored(prior_id)
            assert completed["revenue"] == expected[row["flight_number"]]["revenue"]
            prior_id = next_sector[0] if next_sector else None
        assert len(labels) == len(expected)
        assert any(p["status"] == "ARRIVED" and not p["remark"] and p["flight"] in labels
                   for p in json_ok(A.app.test_client().get("/api/va/board"))["arrivals"])
        with closing(A.db()) as con:
            entry = cargo_revenue.diagnostic(con, first_tail[1])
            assert entry["status"] == "DELIVERED" and entry["awb"] == first_tail[2] and entry["remaining_cents"] == 0
            assert entry["recognized_cents"] == entry["terms"]["maximum_cents"]
            assert len(entry["effects"]) == 1
            period_date = datetime.fromtimestamp(stored(original)["completed_at"], timezone.utc).replace(
                hour=0, minute=0, second=0, microsecond=0)
            period = Period(period_date, period_date + timedelta(days=1), period_date + timedelta(days=1), "Synthetic")
            tx = transaction_ledger(con, period, {}, detail=("otto",original))["transaction"]
            assert tx["kind"] == "otto_unscheduled_cargo" and tx["treasury_amount"] == stored(original)["revenue"]-stored(original)["cost"]
            assert tx["cargo_allocation"]["deferred_awbs"] == 1

        interrupted = stock(A, 1, now=now, origin="YBBN", destination="VHHH", aircraft="MD11F")[0]
        with patch.dict(A.FLEET["MD11F"], usable_fuel_lbs=150_000):
            _, interrupted_plan = commercial_route(interrupted, "VHHH")
        first, _, _ = dispatch(interrupted_plan)
        row = stored(first)
        due(row["out_at"], 1)
        due(row["in_at"]+1, 2)
        with closing(A.db()) as con:
            continuation = con.execute("SELECT id FROM otto_flights WHERE source_id=? AND status='Committed'",
                                       (row["source_id"],)).fetchone()[0]
            assert interrupted[1] in warehouses.onboard_cargo(con)
        json_ok(staff.post(f"{API}/{continuation}/recovery", headers=auth,
                           json={"action":"cancel","reason":"Test warehouse offload after interrupted continuation"}))
        assert inventory(interrupted[1])["status"] == "AT_STATION"
        assert inventory(interrupted[1])["current_station"] == row["arr"]
        with closing(A.db()) as con:
            assert interrupted[1] not in warehouses.onboard_cargo(con)
            assert warehouses.physical_inventory(con)[row["arr"]][1] >= 4000

        # Optional SimBrief uses the same checked physical cargo on an off-network direct flight.
        airframe = stock(A, 1, now=now, origin="YPAD", destination="YSCB", aircraft="MD11F")[0]
        planned, itinerary = commercial_route(airframe, "YSCB", "simbrief")
        sector, = planned["route"]["sectors"]
        raw = simbrief_document(A, sector["filing_number"], airframe[0], "MD11F", 4000, int(clock.time()),
                                 mission={key:A.airport_obj(sector[key]) for key in ("origin","destination")})
        imported = json_ok(staff.post(API + "/plan", headers=auth, json=dict(
            itinerary, action="import", sector=0, raw=json.dumps(raw))))
        flight, _, review = dispatch(dict(itinerary, plan_tokens={"0":imported["plan_token"]}))
        actual = finish(flight, expedite=True)
        assert actual["revenue"] == review["revenue"] and actual["cost"] == review["cost"]
        assert inventory(airframe[1])["status"] == "DELIVERED"

        json_ok(staff.post("/api/settings", json={"volumetric_loading":False}))
        cost_plus = stock(A, 1, now=now, origin="YPAD", destination="YSCB", aircraft="MD11F")[0]
        _, release = commercial_route(cost_plus, "YSCB")
        flight, _, review = dispatch(release)
        settled = finish(flight)
        assert review["pricing"] == "Cost-plus" and review["shipments"][0]["sector_revenue"]["reason"] == "flight_contract"
        assert settled["revenue"] == review["revenue"] > 0
        json_ok(staff.post("/api/settings", json={"volumetric_loading":True}))

        # Flexible Basic and dated Advanced use the same station inventory and exact release path.
        day = datetime.now(timezone.utc).date()
        dep_at = datetime.now(timezone.utc).replace(second=0, microsecond=0) + timedelta(hours=4)
        clock.time.return_value = int(time.time())
        headers = {"X-Schedule-CSRF": json_ok(staff.get(URL + "/workspace"))["csrf"]}
        leg = dict(origin="KCVG", destination="KCLT", types=["B763F"], divisions=["PAC Mainline"], block=95)
        services = []
        for terms in (
            dict(scheduling_model="basic", numbers={"basic": 3901}, legs=[leg], start=day.isoformat()),
            dict(numbers={str(dep_at.weekday()):3902}, basis="utc", validity="once", start=dep_at.date().isoformat(),
                 legs=[dict(leg, departure=dep_at.strftime("%H:%M"))]),
        ):
            terms.update(name="Consolidation fixture", namespace="SOC", aircraft_assignment="flexible")
            draft = json_ok(staff.post(URL + "/drafts", headers=headers, json={"terms":terms}), 201)
            release = dict(selection=[draft], effective=terms["start"])
            preview = json_ok(staff.post(URL + "/publication-preview", headers=headers, json=release))
            assert preview["token"], preview
            json_ok(staff.post(URL + "/publish", headers=headers, json=dict(release, token=preview["token"])))
            services.append(draft["id"])
        switch(staff, "soc", source=())
        with closing(A.db()) as con:
            dated_id = con.execute("SELECT id FROM soc_sector WHERE service=?", (services[1],)).fetchone()[0]
        for source_id in ("BSC-" + services[0], dated_id):
            tail = stock(A, 1, now=now, origin="KCVG", destination="YPAD", aircraft="MD11F")[0]
            assert not cargo_network.reachable(A.scheduled_connectivity(), "KCLT", "YPAD")[0]
            assert tail[1] in {item["id"] for item in get_options(source_id, "soc")}
            flight, _, review = dispatch(packet(source_id, tail, network="soc"))
            assert review["aircraft"] == "MD11F" and not review["shipments"][0]["routing"]["route_compatible"]
            finish(flight)
            assert inventory(tail[1])["current_station"] == "KCLT" and inventory(tail[1])["status"] == "AT_STATION"
