"""Staff evidence, forecast comparison and operational permissions."""
from contextlib import closing
import time

from otto_fixtures import otto_accounts
from test_cargo_intelligence import CARGO, PRIORITIES, setup, seed_advice, state
from test_staff_schedules import PASSWORD, json_ok


def test_operational_advice_financial_comparison_and_permissions():
    import app as A
    import cargo_advice
    import cargo_intelligence as ci
    admin, _ = setup(A)
    waiting = seed_advice(A)
    before = state(A)
    data = json_ok(admin.get(CARGO+"/recommendations"))
    card = next((r for r in data["cards"] if r["action"]=="increase"),None)
    assert card and card["scope"]=="KCLT" and card["proposed"]==110,data
    forecast = dict(id=card["id"],revision=data["revision"])
    impact = json_ok(admin.get(CARGO+"/recommendations/forecast",query_string=forecast))["forecast"]
    assert impact["difference"]["demand"]>0 and impact["difference"]["transported"] is not None,impact["missing"]
    assert impact["finance"]["sample_flights"]==10 and impact["conditional"]["contribution"]<0,impact
    assert impact["difference"]["transported"]==0 and impact["difference"]["revenue"]==0,impact
    assert admin.get(CARGO+"/recommendations/forecast",query_string=dict(forecast,revision="stale")).status_code==409
    days = [json_ok(admin.get(CARGO+f"/performance?detail=1&days={d}")) for d in (1,7,30)]
    assert [d["traffic"]["flights"] for d in days]==[0,6,10]
    assert days[2]["scheduled"]["recognized_awb_usd"]==82000
    assert days[2]["delivered"]["awbs"]==10 and days[2]["operating_result"]==15000
    scope = json_ok(admin.get(CARGO+"/performance?detail=1&region=AS"))
    assert scope["traffic"]["flights"]==6 and not scope["breakdown"]["directions"] and not scope["inventory"]
    scoped = json_ok(admin.get(CARGO+"/performance?detail=1&region=NA"))
    assert scoped["breakdown"]["directions"][0]["key"]=="KCVG → KCLT"
    assert state(A)==before
    # A retained low-rate profile exposes real spare compatible lift for the same planned sectors.
    saved = json_ok(admin.get(CARGO+"/management"))
    json_ok(admin.post(CARGO+"/management",json=dict(action="save",revision=saved["revision"],edits={"fields":{"global_pct":5}}),
                      headers={"X-Cargo-Confirmation":saved["confirmation"]}))
    with closing(A.db()) as con,con:
        con.execute("UPDATE staff_role_audit SET timestamp=? WHERE action='cargo_demand_configuration'",(time.time()-8*86400,))
    data = json_ok(admin.get(CARGO+"/recommendations"))
    adjustable = next(row for row in data["cards"] if row["action"]=="increase")
    lift = json_ok(admin.get(CARGO+"/recommendations/forecast",query_string=dict(id=adjustable["id"],revision=data["revision"])))["forecast"]
    assert lift["difference"]["transported"]>0 and lift["difference"]["revenue"]>0,lift
    assert lift["difference"]["expense"]<lift["difference"]["revenue"],lift
    accounts = otto_accounts(A,PASSWORD)
    def sign_in(name):
        client = A.app.test_client()
        json_ok(client.post("/api/auth/login",json={"pilot_id":accounts[name],"password":PASSWORD}))
        return client
    observer, pilot = sign_in("observer"), sign_in("pilot")
    assert observer.get(PRIORITIES).status_code==200
    assert observer.post("/api/staff/otto/dispatch",json={"action":"preview"}).status_code==403
    assert pilot.get(PRIORITIES).status_code==403 and pilot.get(CARGO+"/recommendations").status_code==403
    with closing(A.db()) as con,con:
        # Retained cargo rights are independent of the very same workspace's Finance permissions.
        con.execute("INSERT INTO staff_role_permissions VALUES('otto_expedite_test','cargo.demand.manage')")
    view = sign_in("expeditor")
    redacted = json_ok(view.get(CARGO+"/performance?detail=1"))
    assert not redacted["financial_access"] and "revenue" not in redacted["scheduled"]
    assert view.get(CARGO+"/recommendations/forecast",query_string=forecast).status_code==403
    assert not json_ok(view.get(PRIORITIES+"?dep=KCVG&arr=KCLT"))["money"]
    base = json_ok(admin.get(CARGO+"/management"))
    json_ok(admin.post(CARGO+"/management",json=dict(action="save",revision=base["revision"],edits={"fields":{"global_pct":101}}),
                      headers={"X-Cargo-Confirmation":base["confirmation"]}))
    assert "seven days" in json_ok(admin.get(CARGO+"/recommendations"))["message"]
    print("Financial sensitivity as lift saturates",impact["difference"],impact["conditional"])
    print("Financial sensitivity with compatible spare lift",lift["difference"],lift["finance"])
    assert cargo_advice.quantity(1000,1000,1000,1000)["transported"] == cargo_advice.quantity(900,1000,1000,1000)["transported"]
    assert cargo_advice.modeled_finance({}, {}, [], "B738F", 3, A.__dict__) is None
    metrics = {("A","B"):dict(flights=8,observed_days=5,covered=8,utilization=70,priced=8,contribution=-10,admitted=20,unique_departed=10,expired=5)}
    prior = {("A","B"):dict(flights=6,covered=6,utilization=50,admitted=20,unique_departed=10,expired=1)}
    assert ci.operation_groups(metrics,prior,{},time.time(),None)[0][0][2]=="finance"
    metrics["A","B"]["contribution"]=10
    local=dict(occupancy_pct=80,admission_pct=85,local_lbs=90,transfer_lbs=10)
    assert ci.operation_groups(metrics,prior,{"A":local},time.time(),None)[0][0][2]=="decrease"
    assert ci.operation_groups(metrics,prior,{"A":dict(local,transfer_lbs=200)},time.time(),None)[0][0][2]=="transport"
