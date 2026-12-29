"""Advisory API coverage against isolated cargo, fleet and finance records."""
from contextlib import closing
import json
import time
from unittest.mock import patch

from otto_fixtures import policy, stock, submit
from test_staff_schedules import PASSWORD, json_ok

PRIORITIES = "/api/staff/otto/priorities"
CARGO = "/api/staff/cargo-demand"


def state(app):
    tables = ("cargo_shipments","cargo_movements","otto_flights","cargo_commercial_effects","bookings","wallet",
              "airframes","company_ledger","cargo_orders_state","staff_role_audit","otto_simbrief_clock")
    with closing(app.db()) as con:
        present = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        return {table:[tuple(row) for row in con.execute(f"SELECT * FROM {table} ORDER BY rowid")]
                for table in tables if table in present}


def setup(app):
    admin = app.app.test_client()
    json_ok(admin.post("/api/auth/setup",json={"password":PASSWORD}))
    json_ok(admin.post("/api/settings",json={"volumetric_loading":True,"enforce_airframes":True,
        "fuel_price_gal":3.25,"require_type_ratings":False,"conflict_zones_enabled":False}))
    feature = json_ok(admin.get("/api/staff/features"))
    mode = next(r for r in feature["features"] if r["id"]==app.cargo_orders.SETTING)
    json_ok(admin.post("/api/staff/features",json=dict(id=mode["id"],enabled=True,revision=mode["revision"],
        reason="Isolated DC-03 intelligence",confirmed=True),headers={"X-Staff-Feature-Confirmation":feature["confirmation"]}))
    fresh = json_ok(admin.get(CARGO+"/recommendations"))
    assert "seven days" in fresh["message"]
    with closing(app.db()) as con,con:
        con.execute("UPDATE staff_role_audit SET timestamp=? WHERE action='staff_feature_setting'",(time.time()-8*86400,))
    return admin, policy(admin,True,30)


def seed_quotes(app):
    now = time.time()-60
    full = stock(app,7,now=now,origin="KCVG",destination="KCLT",aircraft="B738F",weight_lbs=5100)
    integrated = getattr(app, "otto_cargo_consolidation", False)
    loss = stock(app,1,now=now,origin="VHHH",destination="PANC",weight_lbs=4000,
                 **({"aircraft": "MD11F"} if integrated else {}))[0]
    remote = stock(app,1,now=now,origin="PANC",destination="KCVG",aircraft="B77F",weight_lbs=3500)[0]
    oversized = stock(app,1,now=now,origin="KCLT",destination="KCVG",aircraft="B738F",weight_lbs=120000)[0]
    further = stock(app,1,now=now,origin="VHHH",destination="KCVG",weight_lbs=4400)[0]
    secured = stock(app,1,now=now,origin="KCVG",destination="KCLT",aircraft="B738F",weight_lbs=6100)[0]
    inbound = stock(app,1,now=now,origin="PANC",destination="KSEA",aircraft="B77F",weight_lbs=510000)[0]
    with closing(app.db()) as con,con:
        con.execute("UPDATE airframes SET location='KSEA' WHERE reg IN (?,?)",(remote[0],inbound[0]))
        con.execute("UPDATE airframes SET status='Grounded' WHERE location='PANC'")
        if integrated:
            con.execute("UPDATE airframes SET status='Grounded' WHERE location='VHHH' AND type='MD11F' AND reg<>?", (loss[0],))
            import cargo_revenue
            import interline_commercial

            sid = loss[1]
            bridge_id = "TEST-DC03-INTERLINE"
            shipment = json.loads(con.execute("SELECT data FROM cargo_shipments WHERE id=?", (sid,)).fetchone()[0])
            shipment["cargo_source_awb"] = bridge_id
            shipment["interline"] = {"from_va": "TEST", "bridge_id": bridge_id}
            con.execute("UPDATE cargo_shipments SET booking_key=?,source_awb=?,data=? WHERE id=?",
                        ("INTERLINE:" + bridge_id, bridge_id, json.dumps(shipment), sid))
            con.execute("""INSERT INTO bridge_inbound(bridge_id,shipment_id,awb,from_va,gateway,dest,status,taken_at)
                VALUES (?,?,?,'TEST','VHHH','PANC','taken',?)""", (bridge_id, sid, loss[2], now))
            cargo_revenue.remember(con, interline_commercial.terms(shipment, bridge_id, "VHHH", "PANC", app._airport_nm,
                                                                   interline_commercial.DEFAULT))
        con.execute("UPDATE cargo_shipments SET reserved_booking_key='synthetic-hold' WHERE id=?",(secured[1],))
        con.execute("UPDATE cargo_movements SET details=? WHERE shipment_id=?",(json.dumps({"deadline":now+22000}),further[1]))
    return full, loss, remote, oversized, further, secured


def test_priorities_reuse_real_otto_dispatch_and_leave_no_reservations():
    import app as A
    import otto
    from cargo_revenue import diagnostic
    admin, token = setup(A)
    full, loss, remote, oversized, further, secured = seed_quotes(A)
    def priority(dep,arr,outcome="all"):
        return json_ok(admin.get(PRIORITIES,query_string={"dep":dep,"arr":arr,"outcome":outcome}))

    baseline = state(A)
    with patch.object(A.cargo_orders,"tick",side_effect=AssertionError("Advisory ran the stocking worker")):
        good = priority("KCVG","KCLT","positive")
        assert good["rows"], good
        option = good["rows"][0]
        assert option["profit"]>0 and option["competing"] and option["payload_lbs"]<=option["room_lbs"]
        assert secured[1] not in option["cargo_ids"]
        assert option["eligible_lbs"]==35_700, option
        bad = priority("VHHH","PANC")["rows"][0]
        assert bad["profit"]<0 and bad["connecting_lbs"]==4400 and bad["due_soon_lbs"]==4400, bad
        assert bad["destination_pressure"] and bad["stranded"], bad
        if getattr(A, "otto_cargo_consolidation", False):
            long_haul = json_ok(admin.get(PRIORITIES, query_string={
                "dep": "VHHH", "arr": "PANC", "type": "MD11F", "outcome": "all",
            }))["rows"][0]
            assert long_haul["registration"] == loss[0]
            advisory = long_haul["range_advisory"]
            assert advisory["distance_nm"] > advisory["nominal_nm"] == A.FLEET["MD11F"]["range_nm"]
            _, long_review = submit(admin, token, dict(network="legacy", source_id=long_haul["schedule"]["id"],
                registration=loss[0], cargo_ids=long_haul["cargo_ids"]), commit=False)
            assert long_review["range_advisory"] == advisory
            assert loss[1] in long_haul["cargo_ids"]
            assert long_haul["interline_revenue_cents"] == long_review["cargo_revenue"]["interline_revenue_cents"] > 0
            assert long_review["revenue"] == long_haul["revenue"] and long_haul["profit"] < 0
        assert priority("KCLT","KCVG")["blocked"]
        missing = priority("PANC","KCVG")
        assert any(r["positioning_dependent"] for r in missing["blocked"]),missing
        body = dict(network="legacy",source_id=option["schedule"]["id"],registration=option["registration"],cargo_ids=option["cargo_ids"])
        release, comparison = submit(admin,token,body,commit=False)
        for metric in ("payload_lbs","revenue","cost","profit","review"):
            assert option[metric] == comparison[metric], (metric,option[metric],comparison[metric])
        report = json_ok(admin.get(CARGO+"/performance?days=1&detail=1"))
        assert report["inventory_totals"]["physical_awbs"]>=13 and report["inventory_totals"]["due_awbs"]==1
        assert report["warehouse_history_available"] is False and report["utilization"] is None
        import cargo_advice
        with closing(A.db()) as con:
            estimate = cargo_advice.evidence(con,A.__dict__,time.time(),"KCVG","KCLT","PAC0001",want_quote=True,
                                             preferred=["B738F"])
            if getattr(A, "otto_cargo_consolidation", False):
                long_evidence = cargo_advice.evidence(con, A.__dict__, time.time(), "VHHH", "PANC", "PAC0001",
                                                      preferred=["MD11F"])
                assert long_evidence["registration"] == loss[0]
        recovery = estimate["conditional"]
        _, check = submit(admin,token,dict(network="legacy",source_id=estimate["source"],
                    registration=estimate["registration"],cargo_ids=[r["id"] for r in estimate["matched"]]),commit=False)
        assert recovery["revenue"]==check["revenue"] and recovery["cost"]==check["cost"] and recovery["contribution"]>0
        assert state(A)==baseline
    # Human reservation keys preserve the exact original fractional timestamp.
    named_booking = dict(requested_at=1798261123.0217502, mission={"destination":{"icao":"PABE"}})
    with closing(A.db()) as con,con:
        key = A.cargo_network.booking_cargo_key(named_booking,"PAC0001")
        con.execute("INSERT INTO bookings(pilot_id,data,requested_at) VALUES (?,?,?)",
                    ("PAC0001",json.dumps(named_booking),named_booking["requested_at"]))
        con.execute("UPDATE cargo_shipments SET status='BOOKED',reserved_booking_key=? WHERE id=?",(key,remote[1]))
    booked = json_ok(admin.get(CARGO+"/performance?detail=1&airport=PABE"))
    assert booked["inventory"][0]["human_committed_lbs"]==3500 and booked["inventory"][0]["physical_lbs"]==0
    with closing(A.db()) as con,con:
        con.execute("DELETE FROM bookings WHERE pilot_id='PAC0001'")
    # Competing release operations use the normal confirmation and reservation path.
    flight = json_ok(admin.post("/api/staff/otto/dispatch",json=release,headers={"X-Otto-Confirmation":token}))["id"]
    assert admin.post("/api/staff/otto/dispatch",json=dict(release,request_key="competing-request-231"),
        headers={"X-Otto-Confirmation":token}).status_code==409
    with closing(A.db()) as con:
        assert con.execute("SELECT COUNT(*) FROM cargo_shipments WHERE reserved_booking_key=?",("OTTO:"+flight,)).fetchone()[0]==option["awbs"]
    assert otto.advance(A.db,A.app.logger,lambda:comparison["planned_in"]+2)==(3,0)
    with closing(A.db()) as con:
        operation = "OTTO:"+flight
        revenue = sum(con.execute("SELECT amount_cents FROM cargo_commercial_effects WHERE operation=?",(operation,)).fetchone() or ())
        assert revenue>0 and diagnostic(con,option["cargo_ids"][0])["status"]=="DELIVERED"
        # Isolate the returned AWBs from any other freight left at the station.
        con.execute("UPDATE cargo_shipments SET status='WITHDRAWN' WHERE current_station='KCVG' AND status='AT_STATION'")
        # Recognized freight returned to the lane carries no second eligible sector charge.
        con.execute("UPDATE cargo_shipments SET current_station='KCVG',status='AT_STATION' WHERE id IN (SELECT value FROM json_each(?))",
                    (json.dumps(option["cargo_ids"]),))
        con.commit()
    zero = priority("KCVG","KCLT")["rows"][0]
    assert zero["revenue"]==0 and zero["profit"]<0,zero
    print("Shortlist values",{k:(option[k],bad[k],zero[k]) for k in ("payload_lbs","revenue","cost","profit")})


def seed_advice(app):
    """Retained evidence for a synthetic recurring, underloaded feeder lane."""
    now = time.time()
    waiting = stock(app,1,now=now-200,origin="KCVG",destination="KCLT",aircraft="B738F",weight_lbs=3900)[0]
    loads = stock(app,10,now=now-4*86400,origin="KCVG",destination="KCLT",aircraft="B738F",weight_lbs=12000)
    with closing(app.db()) as con,con:
        for n, (_,sid,_) in enumerate(loads):
            ts = now-(n+1.3)*86400
            report = json.dumps({"payload_room_lbs":41000,"economics":{"costs":{"handling":653.2}}})
            pid = con.execute("""INSERT INTO pireps (pilot_id,flight_number,aircraft,dep,arr,category,review_status,status,
                payload_lbs,filed_at,block_min,revenue,cost,profit,mission_id,detail,demo)
                VALUES ('PAC0001','PAC1022','B738F','KCVG','KCLT','Scheduled','Accepted','Delivered',
                    12000,?,75,8200,6700,1500,'PAC1022',?,0)""",(ts,report)).lastrowid
            con.execute("UPDATE cargo_shipments SET created_at=?,current_station='KCLT',status='DELIVERED' WHERE id=?",(ts-4000,sid))
            con.execute("INSERT INTO cargo_commercial_effects(operation,shipment_id,lower_bound,upper_bound,amount_cents,recorded_at) VALUES(?,?,0,1000000,820000,?)",
                        (f"PIREP:{pid}",sid,ts))
            con.execute("""INSERT INTO cargo_movements(shipment_id,event_key,event_type,event_time,from_station,to_station,pirep_id,status,details)
                VALUES(?,?,'FLIGHT_ARRIVAL',?,'KCVG','KCLT',?,'DELIVERED','{}')""",(sid,"fixture:"+sid,ts,pid))
    return waiting
