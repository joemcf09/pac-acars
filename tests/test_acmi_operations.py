"""Synthetic API and SQLite coverage for staff-only ACMI operational preparation."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from threading import Barrier
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__" and len(sys.argv) == 1:
    with tempfile.TemporaryDirectory(prefix="pac-acmi-operations-") as data:
        shutil.copy2(ROOT / "data/runways.json", data)
        sys.exit(subprocess.run([sys.executable, __file__, "--isolated"], cwd=ROOT,
                                env=dict(os.environ, PAC_DATA_DIR=data, PAC_STAGING="1")).returncode)
sys.path.insert(0, str(ROOT))

from test_acmi_admin import A, URL, csrf, expect, post, settings, staff_users, terms
from test_acmi_schema import rejected
import acmi_numbers
import acmi_operations
import company
import schedule_calendar as cal
import schedules
from staff_capabilities import ACMI_APPROVE, ACMI_NUMBERS, ACMI_PREPARE, ACMI_VIEW

TODAY = datetime.now(timezone.utc).date()
START = TODAY + timedelta(days=2)
END = START + timedelta(days=78)
FIXED = START + timedelta(days=2)
WEEK = START + timedelta(days=7 - START.weekday())
NEXT_MONTH = (START.replace(day=1) + timedelta(days=32)).replace(day=1)
SCHED = "/api/staff/schedules"
FIELDS = ("airframes", "bookings", "soc_sector", "soc_revision", "pireps", "cargo_shipments", "company_ledger", "wallet")


def stamp(day):
    return int(datetime.combine(day, datetime.min.time(), timezone.utc).timestamp())


def awarded(owner, customer, kind, fleet="dedicated", *, title=None, start=START, end=END):
    p = dict(terms(customer), name=title or f"{kind} {fleet}", starts_at=stamp(start), ends_at=stamp(end),
             base="KCVG", service_model=kind, aircraft_commitment=fleet, approved_aircraft_count=1)
    p["routes"] = [dict(route_id="east", origin="KCVG", destination="KCLT", planned_minutes=90),
                   dict(route_id="west", origin="KCLT", destination="KCVG", planned_minutes=90)]
    if fleet == "shared_fleet":
        p.pop("approved_aircraft_count")
        p["operating_divisions"] = ["PAC Mainline"]
    for i,tier in enumerate(p["tiers"]):
        tier["routes"] = []
        if kind == "fixed_timetable":
            tier["routes"] = [dict(route_id=r["route_id"], frequency=1, operating_days=127,
                                   start_minute=0, end_minute=1440) for r in p["routes"]]
        elif kind == "on_demand":
            tier["routes"] = [{"route_id":r["route_id"]} for r in p["routes"]]
        else:
            tier["commitments"] = [
                dict(commitment_id="weekly", unit="round_trip", period="weekly", required_count=3+i, route_ids=["east","west"]),
                dict(commitment_id="daily", unit="sector", period="daily", required_count=2, route_ids=["east"]),
                dict(commitment_id="monthly", unit="sequence", period="monthly", required_count=1,
                     route_ids=["east","west","east"]),
            ]
    draft = post(owner, "/drafts", dict(action="create", proposal=p))
    path = "/contracts/" + draft["id"]
    post(owner, path + "/award", dict(revision=draft["revision"], confirmed=True, reason="Synthetic award"))
    return path


def inspect(client, path, plan=None):
    return expect(client.get(URL + path + ("?operational_plan="+plan if plan else "")))


def blocks(client, path, operation="allocate", status=200, **kwargs):
    fields = dict(revision=inspect(client,path)["revision"], operation=operation, **kwargs)
    preview = post(client, path+"/numbers", dict(fields, action="validate"), status)
    if status != 200:
        return preview
    return post(client, path+"/numbers", dict(fields, action="apply", token=preview["token"], confirmed=True, reason="Number review"))


def proposal(client, path, spec, request_key, status=200, *, preview_only=False):
    fields = dict(proposal=spec, request_key=request_key, revision=inspect(client,path)["revision"])
    preview = post(client, path+"/operations", dict(fields, action="validate"), status)
    if status != 200 or preview_only:
        return preview
    return post(client, path+"/operations", dict(fields, action="prepare", token=preview["token"], confirmed=True,
                                                reason="Proposal reviewed"))["id"]


def approve(client, path, plan, status=200):
    return post(client, path+"/operations/approve", dict(id=plan, confirmed=True, reason="Approve staff preparation"), status)


def number(n):
    return dict(namespace="PAC", number=n)


def schedule(owner, path, customer, name, *, first=FIXED, numbers_by_day=None, legs=None):
    header = {"X-Schedule-CSRF":expect(owner.get(SCHED+"/workspace"))["csrf"]}
    terms = dict(name=name, namespace="PAC", customer_ref="acmi:"+customer, contract_id=path.split("/")[-1],
                 start=first.isoformat(), end=first.isoformat(), validity="once", basis="utc",
                 numbers=numbers_by_day or {str(first.weekday()):20100},
                 legs=legs or [dict(origin="KCVG",destination="KCLT",block=90,types=["A306F"],departure="10:00")])
    return expect(owner.post(SCHED+"/drafts", headers=header, json={"terms":terms}),201), header


def protected_rows():
    with closing(A.db()) as con:
        return {t:list(map(tuple,con.execute(f"SELECT * FROM {t}"))) for t in FIELDS}


def run():
    settings(acmi_enabled=True, enforce_airframes=False, enforce_pilot_location=False, enforce_ranks=False)
    owner, observer, viewer, scheduler, pilot, _ = staff_users()
    customer = post(owner, "/customers", dict(code="OP4", name="Synthetic Operations", active=True))["id"]
    fixed = awarded(owner, customer, "fixed_timetable")
    flex = awarded(owner, customer, "flexible_frequency", "shared_fleet")
    demand = awarded(owner, customer, "on_demand")
    for kind, fleet in (("fixed_timetable","shared_fleet"), ("flexible_frequency","dedicated"), ("on_demand","shared_fleet")):
        tmp = awarded(owner, customer, kind, fleet)
        assert inspect(observer,tmp)["proposal"]["aircraft_commitment"] == fleet
    assert "dynamic" in blocks(owner, fixed, status=400, namespace="PAC",first=8400,last=8499)["error"]
    assert "route" in blocks(owner, fixed, status=400, namespace="PAC",first=1022,last=1022)["error"]
    first = blocks(owner, fixed, namespace="PAC", first=20100,last=20119)["id"]
    blocks(owner, fixed, namespace="PAC",first=20120,last=20129,parity="even")
    blocks(owner, fixed, status=400, namespace="PAC",first=20112,last=20121)
    blocks(owner, flex, namespace="PAC",first=20200,last=20219)
    blocks(owner, demand, namespace="PAC",first=20300,last=20329)
    spare = blocks(owner, demand, namespace="PAC",first=20400,last=20409)["id"]
    amended = blocks(owner, demand, "amend", block_id=spare,namespace="PAC",first=20410,last=20419)["id"]
    blocks(owner, demand, "release", block_id=amended)
    with closing(A.db()) as con, con:
        con.execute("""INSERT INTO airframes(reg,type,location,status,hours_since_heavy,ownership)
                       VALUES ('PACOP4','A306F','KCLT','Available',0,'owned')""")
        asset = con.execute("SELECT asset_id FROM airframes WHERE reg='PACOP4'").fetchone()[0]
    assigned = post(owner, fixed+"/aircraft", dict(action="assign",asset_id=asset,revision=inspect(owner,fixed)["revision"],
                                                  confirmed=True,reason="Synthetic fleet capacity"))["assignment_id"]

    outbound, headers = schedule(owner,fixed,customer,"Dedicated through flight",legs=[
        dict(origin="KCVG",destination="KCLT",block=90,types=["A306F"],departure="10:00"),
        dict(origin="KCLT",destination="KCVG",block=90,types=["A306F"],departure="13:00",turn=30),
    ])
    selection = [outbound]
    normal_publication = owner.post(SCHED+"/publication-preview", headers=headers, json=dict(selection=selection,effective=FIXED.isoformat()))
    assert normal_publication.status_code == 400 and "Managed ACMI" in normal_publication.json["error"]
    original = protected_rows()
    spec = dict(kind="fixed_timetable",start=FIXED.isoformat(),end=FIXED.isoformat(),services=selection,preferred_asset=asset)
    preview = proposal(owner,fixed,spec,"fixed:first",preview_only=True)
    assert [(r["ordinal"],r["number"]) for r in preview["result"]["rows"]] == [(1,20100),(2,20100)]
    assert sum(r["proposed"] for r in preview["result"]["coverage"]["routes"]) == 2
    assert any("positioning" in text for text in preview["result"]["warnings"])
    plan = proposal(owner,fixed,spec,"fixed:first")
    assert proposal(owner,fixed,spec,"fixed:first") == plan
    notifications = "/api/staff/notifications"
    assert owner.get(notifications).json["counts"]["acmi"]["count"] == 1
    assert "acmi" not in observer.get(notifications).json["counts"]
    approve(owner,fixed,plan)
    assert owner.get(notifications).json["counts"]["acmi"]["count"] == 0
    assert inspect(observer,fixed,plan)["operational_planning"]["detail"]["approval"]
    assert "exceeds" in proposal(owner,fixed,spec,"fixed:twice",status=400)["error"]
    revised = proposal(owner,fixed,dict(spec,supersedes=plan),"fixed:revised")
    approve(owner,fixed,revised)
    past = {r["id"]:r for r in inspect(observer,fixed)["operational_planning"]["plans"]}
    assert past[plan]["successor"] == revised

    positioning = dict(kind="positioning",start=FIXED.isoformat(),assignment_id=assigned,purpose="Position to contract base")
    pos = proposal(owner,fixed,positioning,"position")
    approve(owner,fixed,pos)
    movement = inspect(owner,fixed,pos)["operational_planning"]["detail"]["result"]["rows"][0]
    assert (movement["origin"],movement["destination"],movement["asset_id"]) == ("KCLT","KCVG",asset)
    assert "block_id" not in movement
    release_preview = post(owner,fixed+"/numbers",dict(action="validate",operation="release",block_id=first,
                                                       revision=inspect(owner,fixed)["revision"]))
    post(owner,fixed+"/numbers",dict(action="apply",operation="release",block_id=first,token=release_preview["token"],
                                     revision=inspect(owner,fixed)["revision"],confirmed=True,reason="Test retained block"),400)

    for key, start, count, legs in (("weekly",WEEK,3,2),("daily",FIXED,2,1),("monthly",NEXT_MONTH,1,3)):
        flexible = dict(kind="flexible_frequency",start=start.isoformat(),commitment_id=key,
                        numbers=[number(20200+i) for i in range(legs)])
        item = proposal(owner,flex,flexible,key)
        assert proposal(owner,flex,flexible,key) == item
        approve(owner,flex,item)
        rows = inspect(observer,flex,item)["operational_planning"]["detail"]["result"]["rows"]
        assert len({r["obligation_id"] for r in rows}) == count
        assert len({r["id"] for r in rows}) == count * legs
        assert [r["ordinal"] for r in rows] == list(range(1,legs+1))*count
    partial = dict(kind="flexible_frequency",start=START.isoformat(),commitment_id="weekly",numbers=[number(20200),number(20201)])
    if START.weekday() != 0:
        proposal(owner,flex,partial,"partial-invalid",400)
        part = proposal(owner,flex,dict(partial,partial_confirmed=True,count=1,partial_reason="Reviewed remaining days"),"partial")
        approve(owner,flex,part)

    demand_spec = dict(kind="on_demand",start=FIXED.isoformat(),route_id="east",minutes=90,**number(20300))
    proposal(owner,demand,dict(demand_spec,route_id="forged"),"wrong-route",400)
    proposal(owner,demand,dict(demand_spec,number=20415),"unowned-number",400)
    req = proposal(owner,demand,demand_spec,"request-1")
    assert proposal(owner,demand,demand_spec,"request-1") == req
    approve(owner,demand,req)
    proposal(owner,demand,demand_spec,"competing-window",400)
    second = proposal(owner,demand,dict(demand_spec,number=20302),"request-2")
    new_tier = inspect(owner,demand)["revision"]
    tier_preview = post(owner, demand + "/tier", dict(action="validate", tier=2, revision=new_tier))
    assert tier_preview["impact"]["superseded"]
    post(owner,demand+"/tier",dict(tier=2,revision=new_tier,token=tier_preview["token"],confirmed=True,reason="Tier changed"))
    approve(owner,demand,second,409)
    assert any(p["needs_review"] for p in inspect(observer,demand)["operational_planning"]["plans"])

    assert original == protected_rows()
    with closing(A.db()) as con, closing(sqlite3.connect(":memory:")) as restored:
        con.backup(restored)
        restored.row_factory = sqlite3.Row
        restored.execute("PRAGMA foreign_keys=ON")
        A.prepare_database(restored)
        assert restored.execute("SELECT COUNT(*) FROM acmi_prepared_sector WHERE plan_id=?", (revised,)).fetchone()[0] == 2
        assert restored.execute("SELECT replaces FROM acmi_plan_approval WHERE plan_id=?", (revised,)).fetchone()[0] == plan
        assert not restored.execute("PRAGMA foreign_key_check").fetchall()
    ordinary_publication_rejected(owner, FIXED)
    assert not expect(owner.get("/api/scheduled-network"))["flights"]
    expect(pilot.post("/api/booking",json={"mission_id":"SOC:"+movement["id"],"aircraft":"A306F"}),400)
    verify_dated_isolation(owner, pilot, movement)
    with closing(A.db()) as con, con:
        con.execute("INSERT INTO company_ledger(time,kind,amount) VALUES (?, 'aircraft_purchase', -500000)",
                    (stamp(TODAY),))

    def configuration_snapshot():
        with closing(A.db()) as con:
            tables = con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name GLOB 'acmi_*'")
            return {row["name"]: list(map(tuple, con.execute(f'SELECT * FROM "{row["name"]}"'))) for row in tables}

    def toggle(previous, enabled):
        endpoint = URL + "/settings"
        token = expect(owner.get(endpoint))["csrf_token"]
        assert expect(owner.post(endpoint, headers={"X-ACMI-Settings-CSRF": token},
                                 json=dict(previous=previous, enabled=enabled, confirmed=True)))["enabled"] == enabled

    commercial_snapshot, operational_snapshot = configuration_snapshot(), protected_rows()
    toggle(True, False)
    expect(owner.get(URL+fixed),404)
    with closing(A.db()) as con:
        assert acmi_numbers.reserved(con,"PAC20100")
        assert not acmi_numbers.reserved(con,"PAC20415")
        assert not list(con.execute("PRAGMA foreign_key_check"))
    assert configuration_snapshot() == commercial_snapshot and protected_rows() == operational_snapshot
    toggle(False, True)
    assert configuration_snapshot() == commercial_snapshot and protected_rows() == operational_snapshot
    authorization(owner,observer,scheduler,pilot,demand,demand_spec)
    races(owner,demand,flex)
    parallel_preparation(owner,demand,flex)
    approval_race(owner,demand)
    print("ok  ACMI preparation, exclusive number allocation, revision binding, six models, authorization, concurrency and operational isolation")


def ordinary_publication_rejected(owner, first):
    header = {"X-Schedule-CSRF":expect(owner.get(SCHED+"/workspace"))["csrf"]}
    terms = dict(name="Ordinary service", namespace="PAC", start=first.isoformat(),end=first.isoformat(),basis="utc",
                 numbers={str(first.weekday()):20100},
                 legs=[dict(origin="KCVG",destination="KCLT",block=90,types=["A306F"],departure="11:00")])
    draft = expect(owner.post(SCHED+"/drafts",headers=header,json={"terms":terms}),201)
    result = owner.post(SCHED+"/publication-preview",headers=header,json=dict(selection=[draft],effective=first.isoformat()))
    assert result.status_code in (200,400)
    assert "reserved" in result.get_data(as_text=True)


def verify_dated_isolation(owner, pilot, movement):
    import time
    from test_soc_operations import publish, switch

    tomorrow = TODAY + timedelta(days=1)
    publish(owner, tomorrow)
    clock = Mock(wraps=time)
    clock.time.return_value = stamp(tomorrow) - 8 * 3600
    with patch.object(A, "time", clock):
        switch(owner, "soc", source=("PAC1022",))
        flights = expect(pilot.get("/api/scheduled-network"))["flights"]
        assert flights and all(r["soc"]["number"] == "SOC1702" for r in flights)
        expect(pilot.post("/api/booking",json={"mission_id":"SOC:"+movement["id"],"aircraft":"A306F"}),400)


def authorization(owner,observer,scheduler,pilot,path,demand):
    for client in (observer,scheduler,pilot):
        expect(client.post(URL+path+"/operations",json={}),403)
    expect(owner.post(URL+path+"/operations",json={},headers={"X-ACMI-CSRF":"bad"}),403)
    expect(owner.post(URL+path+"/operations",json={},headers={**csrf(owner),"Origin":"https://foreign.example"}),403)
    heads = {"X-Role-CSRF":expect(owner.get("/api/staff/roles"))["csrf_token"]}
    role = expect(owner.post("/api/staff/roles/catalogue", headers=heads,json=dict(operation="create",title="Prepare ACMI",
        grants=[ACMI_VIEW,ACMI_PREPARE],stipend_cents=0)))["role_id"]
    approver = expect(owner.post("/api/staff/roles/catalogue", headers=heads,json=dict(operation="create",title="Approve ACMI",
        grants=[ACMI_VIEW,ACMI_APPROVE],stipend_cents=0)))["role_id"]
    with closing(A.db()) as con, con:
        company.assign(con,"PAC0004",role)
        company.assign(con,"PAC0005",approver)
    item = proposal(scheduler,path,dict(demand,number=20304),"delegated")
    approve(scheduler,path,item,403)
    approve(pilot,path,item)
    with closing(A.db()) as con, con:
        company.unassign(con,"PAC0004",role)
    expect(scheduler.post(URL+path+"/operations",json={}),403)


def races(owner,a,b):
    from test_acmi_admin import connect
    clients = [owner,connect("PAC0001")]
    control = Barrier(2)
    candidates = []
    for client,path in zip(clients,(a,b)):
        fields = dict(operation="allocate",namespace="PAC",first=20450,last=20455,revision=inspect(client,path)["revision"])
        preview = post(client,path+"/numbers",dict(fields,action="validate"))
        candidates.append((client,path,csrf(client),dict(fields,action="apply",token=preview["token"],confirmed=True,reason="Race")))

    def confirm(item):
        client,path,header,body = item
        control.wait(10)
        return client.post(URL+path+"/numbers",headers=header,json=body).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        result = sorted(pool.map(confirm,candidates))
    assert result == [200,400] or result == [200,409], result


def parallel_preparation(owner, demand, flexible):
    from test_acmi_admin import connect

    clients = [owner, connect("PAC0001")]
    slots = [
        (demand, dict(kind="on_demand", start=(FIXED+timedelta(days=4)).isoformat(), route_id="east", **number(20309))),
        (flexible, dict(kind="flexible_frequency", start=(WEEK+timedelta(days=7)).isoformat(),
                        commitment_id="weekly", numbers=[number(20200),number(20201)])),
    ]
    for index,(path,spec) in enumerate(slots):
        revision = inspect(owner,path)["revision"]
        key = f"parallel-request-{index}"
        tokens = [csrf(client) for client in clients]
        body = dict(proposal=spec,request_key=key,revision=revision)
        previews = [post(client,path+"/operations",dict(body,action="validate"),headers=tokens[i])
                    for i,client in enumerate(clients)]
        ready = Barrier(2)

        def apply(i):
            ready.wait(10)
            reply = clients[i].post(URL+path+"/operations",headers=tokens[i],
                json=dict(body,action="prepare",token=previews[i]["token"],confirmed=True,reason="Duplicate request"))
            return expect(reply)

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(apply,(0,1)))
        assert len({r["id"] for r in results}) == 1
        assert sorted(r["replay"] for r in results) == [False,True]


def approval_race(owner, path):
    from test_acmi_admin import connect

    period = FIXED + timedelta(days=3)
    spec = dict(kind="on_demand", start=period.isoformat(), route_id="east", **number(20308))
    item = proposal(owner,path,spec,"race-on-demand-1")
    proposal(owner,path,spec,"race-on-demand-2",status=409)
    clients = [owner,connect("PAC0001")]
    tokens = [csrf(client) for client in clients]
    ready = Barrier(2)

    def apply(i):
        ready.wait(10)
        return clients[i].post(URL+path+"/operations/approve",headers=tokens[i],
                               json=dict(id=item,confirmed=True,reason="Approval race")).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(apply,(0,1))) == [200,200]


def migration():
    for foreign_keys in (0,1):
        with closing(sqlite3.connect(":memory:")) as con:
            con.row_factory = sqlite3.Row
            con.execute(f"PRAGMA foreign_keys={foreign_keys}")
            with patch.object(acmi_operations,"migrate"), patch.object(acmi_numbers,"migrate"):
                A.prepare_database(con)
            before = dict(con.execute("SELECT name,sql FROM sqlite_master"))
            with patch.object(A,"_hoppie_inbox_init",side_effect=RuntimeError("Injected rollback")):
                with rejected(RuntimeError):
                    A.prepare_database(con)
            assert before == dict(con.execute("SELECT name,sql FROM sqlite_master"))
            A.prepare_database(con)
            A.prepare_database(con)
            assert not list(con.execute("PRAGMA foreign_key_check"))
            assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


if __name__ == "__main__":
    migration()
    run()
