"""Policy precedence, departure boundaries and authoritative unoperated cancellation."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import shutil
import tempfile
import time
from unittest.mock import Mock, patch

from test_soc_operations import change_policy, publish, setup, switch
from test_staff_schedules import URL, json_ok

HOUR = 3600
DAY = 24 * HOUR
MODE = "/api/staff/scheduled-mode"
NETWORK = "/api/scheduled-network"


def exercise(app):
    staff, pilot, other, observer, frames = setup(app)
    default = dict(advance_hours=24, early_hours=12, late_hours=12, expire_at_next=True)
    assert json_ok(staff.get(MODE))["policy"] == default
    assert json_ok(observer.get(MODE))["policy"] == default
    change_policy(observer,403,policy=dict(advance_hours=72))
    assert pilot.post(MODE,json={"policy":{"advance_hours":72}}).status_code == 403
    json_ok(staff.post("/api/settings",json={app.dated.POLICY_SETTING:{"advance_hours":100}}))
    assert json_ok(staff.get(MODE))["policy"] == default
    for body in ({"advance_hours":0},{"early_hours":True},{"late_hours":-1},{"expire_at_next":1},{"suspect":5}):
        change_policy(staff,400,policy=body)
    with patch.dict(os.environ,{app.dated.BOOKING_ENV:"invalid"}):
        assert json_ok(staff.get(MODE))["policy"] == default
    with patch.dict(os.environ,{app.dated.BOOKING_ENV:"48"}):
        assert json_ok(staff.get(MODE))["policy"]["advance_hours"] == 48
        change_policy(staff,policy=dict(advance_hours=60,late_hours=16))
        change_policy(staff,policy=dict(early_hours=11))
        assert json_ok(staff.get(MODE))["policy"] == dict(default,advance_hours=60,early_hours=11,late_hours=16)
        assert change_policy(staff,restore_policy_defaults=True)["policy"] == dict(default,advance_hours=48)
    assert json_ok(staff.get(MODE))["policy"] == default

    day = datetime.now(timezone.utc).date()+timedelta(days=1)
    service, _ = publish(staff,day,numbers={str(i):1702+i for i in range(7)})
    extra, _ = publish(staff,day,numbers={str(i):1902+i for i in range(7)})
    with closing(app.db()) as con, con:
        # Represent another published service flying the same route three hours later.
        con.execute("UPDATE soc_sector SET dep=dep+?,arr=arr+? WHERE service=?",(3*HOUR,3*HOUR,extra))
    departure = datetime.combine(day,datetime.min.time(),timezone.utc).timestamp()+12*HOUR
    first = f"{service}:{day}:1"
    second_day = day+timedelta(days=1)
    second = f"{service}:{second_day}:1"
    clock = Mock(wraps=time)
    clock.time.return_value = departure-DAY

    def reserve(client, identity, tail, status=200):
        return json_ok(client.post("/api/booking",json={
            "mission_id":"SOC:"+identity,"aircraft":"B733F","airframe":tail,"soc_revision":1}),status)

    def start(client, booking, status=200, **extra):
        return json_ok(client.post("/api/acars/app/start",json=dict(
            requested_at=booking["requested_at"],source="MSFS",**extra)),status)

    with patch.object(app,"time",clock):
        switch(staff,"soc", source=())
        future = json_ok(pilot.get(NETWORK+f"/sector/{second}"))
        assert future["booking_opens"] == departure
        assert "24 hours" in reserve(pilot,second,frames[0],400)["error"]
        change_policy(staff,policy={"advance_hours":48})
        distant = reserve(pilot,second,frames[0])
        assert distant["mission"]["soc"]["dep"]-clock.time() == 48*HOUR
        assert "can start tracking" in start(pilot,distant,409)["error"]
        change_policy(staff,restore_policy_defaults=True)
        assert json_ok(pilot.get("/api/acars/app/hello"))["booking"]["requested_at"] == distant["requested_at"]
        json_ok(pilot.delete("/api/booking",json={"requested_at":distant["requested_at"]}))
        assert pilot.get(NETWORK+f"/sector/{second}").status_code == 200
        assert not any(f["soc"]["id"]==second for f in json_ok(pilot.get(NETWORK+"?ready=1"))["flights"])

        held = reserve(pilot,first,frames[0])
        assert held["mission"]["soc"]["dep"]-clock.time() == DAY
        json_ok(pilot.get("/api/dispatch"))
        with patch.object(app,"simbrief_api_key",return_value="simbrief-test-fixture"):
            planned = json_ok(pilot.post("/api/simbrief/apicode",json=dict(
                orig="KCVG",dest="KCLT",type="B733",timestamp=clock.time())))
            assert planned["ofp_id"]
        clock.time.return_value = departure-12*HOUR-1
        assert start(pilot,held,409)["departure_window"]["earliest"] == departure-12*HOUR
        assert pilot.post("/api/acars/app/checkpoint",json=dict(requested_at=held["requested_at"],
            record=dict(oooi=dict(out=clock.time())))).status_code == 409
        change_policy(staff,policy={"early_hours":None})
        start(pilot,held)
        change_policy(staff,restore_policy_defaults=True)
        assert start(pilot,held,409)["departure_window"]["state"] == "too_early"
        clock.time.return_value = departure-12*HOUR
        start(pilot,held)
        json_ok(pilot.delete("/api/booking",json={"requested_at":held["requested_at"]}))
        assert pilot.get(NETWORK+f"/sector/{first}").status_code == 200

        clock.time.return_value = departure+10*HOUR
        held = reserve(pilot,first,frames[0])
        start(pilot,held)
        json_ok(pilot.post("/api/acars/app/checkpoint",json=dict(requested_at=held["requested_at"],
            record=dict(phase="PREFLIGHT",oooi=dict(out=None,off=None)))))
        with closing(app.db()) as con, con:
            con.execute("""INSERT INTO cargo_shipments
                (id,awb,booking_key,source_awb,origin,destination,current_station,status,shipper,consignee,
                commodity,pieces,gross_weight_lbs,handling,reserved_booking_key,reserved_previous_status,data,created_at,updated_at)
                VALUES ('transfer-test','901-12345678','earlier','901-12345678','KCVG','KCLT','KCVG','BOOKED',
                        'Shipper','Consignee','General cargo',1,100,'[]',?,'AT_STATION','{}',?,?)""",
                        (f"PAC0002:{held['requested_at']}",clock.time(),clock.time()))
        change_policy(staff,policy={"late_hours":36})
        window = json_ok(pilot.get("/api/acars/app/hello"))["departure_window"]
        assert window["expires"] == departure+DAY
        change_policy(staff,policy={"expire_at_next":False})
        assert json_ok(pilot.get("/api/acars/app/hello"))["departure_window"]["expires"] == departure+36*HOUR
        change_policy(staff,policy={"expire_at_next":True})
        clock.time.return_value = departure+12*HOUR
        rows = json_ok(other.get(NETWORK+"?operational=1"))["flights"]
        assert sum(f["soc"]["id"] == second for f in rows) == 1
        assert next(f for f in rows if f["soc"]["id"]==second)["departure_window"]["state"]=="early"
        upcoming = reserve(other,second,frames[1])
        assert upcoming["flight_number"] != held["flight_number"]
        assert json_ok(pilot.get("/api/acars/app/hello"))["booking"] is not None
        clock.time.return_value = departure+DAY
        assert start(pilot,held,409)["departure_window"]["state"] == "expired"
        app.maintain_dated_bookings()
        app.maintain_dated_bookings()
        assert json_ok(pilot.get("/api/acars/app/hello"))["booking"] is None
        assert json_ok(other.get("/api/acars/app/hello"))["booking"]["mission"]["soc"]["id"] == second
        assert pilot.get(NETWORK+f"/sector/{first}").status_code == 404
        reserve(pilot,first,frames[0],400)
        with closing(app.db()) as con, con:
            cancelled = dict(con.execute("SELECT * FROM soc_cancellation WHERE id=?",(first,)).fetchone())
            assert cancelled["reason"]=="BOOKING_EXPIRED" and cancelled["pilot_id"]=="PAC0002"
            assert cancelled["flight"]==held["flight_number"] and cancelled["airframe"]==frames[0]
            assert con.execute("SELECT status FROM airframes WHERE reg=?",(frames[0],)).fetchone()[0]=="Available"
            shipment = con.execute("SELECT status,reserved_booking_key FROM cargo_shipments WHERE id='transfer-test'").fetchone()
            assert tuple(shipment) == ("AT_STATION",None)
            assert con.execute("SELECT COUNT(*) FROM cargo_movements WHERE shipment_id='transfer-test'").fetchone()[0]==1
            assert con.execute("SELECT COUNT(*) FROM pireps").fetchone()[0]==0
            assert con.execute("SELECT COUNT(*) FROM soc_cancellation WHERE id=?",(first,)).fetchone()[0]==1
        with patch.object(app.manual_pireps,"time",clock):
            declined = pilot.post("/api/manual-pireps",json=dict(flight=held["flight_number"],dep="KCVG",arr="KCLT",
                aircraft="B733F",tail=frames[0],minutes=90,reason="A request against an already cancelled reservation.",
                departed=datetime.fromtimestamp(departure+11*HOUR,timezone.utc).isoformat(timespec="minutes")))
            assert "cancelled dated booking" in json_ok(declined,409)["error"]

        clock.time.return_value = departure+DAY+10*HOUR
        change_policy(staff,policy={"early_hours":2})
        manual = dict(flight=upcoming["flight_number"],dep="KCVG",arr="KCLT",aircraft="B733F",tail=frames[1],
                      minutes=90,reason="Recorder unavailable, submit for staff review.")
        def manual_at(instant):
            return other.post("/api/manual-pireps",json=dict(manual,
                departed=datetime.fromtimestamp(instant,timezone.utc).isoformat(timespec="minutes")))
        with patch.object(app.manual_pireps,"time",clock):
            assert "can start tracking from" in json_ok(manual_at(departure+DAY-3*HOUR),409)["error"]
            report = json_ok(manual_at(departure+DAY-HOUR),201)
        assert json_ok(other.get("/api/acars/app/hello"))["departure_window"]["state"]=="pending_review"
        clock.time.return_value = departure+2*DAY
        app.maintain_dated_bookings()
        with closing(app.db()) as con, con:
            first_return = f"{service}:{day}:2"
            assert con.execute("SELECT reason FROM soc_cancellation WHERE id=?",(first_return,)).fetchone()[0]=="NO_PILOT_ASSIGNED"
            assert not con.execute("SELECT 1 FROM soc_cancellation WHERE id=?",(second,)).fetchone()
            assert con.execute("SELECT review_status FROM pireps WHERE id=?",(report["id"],)).fetchone()[0]=="Pending"
            con.execute("BEGIN IMMEDIATE")
            assert app.dated.prune(con,departure+45*DAY)>0
            assert con.execute("SELECT dep FROM soc_cancellation WHERE id=?",(first_return,)).fetchone()
            assert con.execute("SELECT SUM(sectors) FROM soc_retention WHERE state='cancelled'").fetchone()[0]>0
            assert con.execute("SELECT COUNT(*) FROM soc_audit WHERE action='departure_policy'").fetchone()[0]>=6
    print("ok 24-hour default and 48-hour override, independent start limits, overlap, durable cancellations and resource release")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="pac-soc-departure-") as folder:
        os.environ["PAC_DATA_DIR"] = folder
        os.environ.pop("PAC_SOC_BOOKING_HOURS",None)
        shutil.copy2(Path(__file__).resolve().parents[1]/"data/runways.json",folder)
        import app
        exercise(app)
