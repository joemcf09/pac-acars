"""Finance Center source grain, reconciliation, isolation and real Flask authorization."""
import csv
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import io
import json
import logging
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if len(sys.argv) == 1:
    with tempfile.TemporaryDirectory(prefix="pac-finance-") as tmp:
        data = Path(tmp)
        shutil.copy2(ROOT / "data" / "runways.json", data)
        sys.exit(subprocess.run([sys.executable, __file__, "--isolated"], cwd=ROOT,
                                env=dict(os.environ, PAC_DATA_DIR=tmp)).returncode)
sys.path.insert(0, str(ROOT))

import app as A
import auth
import company
import finance_api
import finance_reporting as F
from finance_periods import requested
import staff_capabilities as caps

PREFIX = "/api/staff/finance/"
Q = "?quarter=2025-Q1"
PASSWORD = "Synthetic-Finance-2026"


def timestamp(value):
    return datetime.fromisoformat(value).replace(tzinfo=timezone.utc).timestamp()


def client(pid=None):
    result = A.app.test_client()
    if pid:
        assert result.post("/api/auth/login", json={"pilot_id": pid, "password": PASSWORD}).status_code == 200
    return result


def response(actor, path, code=200):
    result = actor.get(PREFIX + path)
    assert result.status_code == code, (path, result.status_code, result.get_json())
    assert "no-store" in result.headers["Cache-Control"] and "private" in result.headers["Cache-Control"]
    assert "X-PAC-Cache" not in result.headers
    return result


def assign(role, pid):
    assert owner.post("/api/staff/roles", json={"role": role, "pilot_id": pid}, headers=csrf).status_code == 200


def create_role(title, grants):
    result = owner.post("/api/staff/roles/catalogue", json={
        "operation": "create", "title": title, "description": "Synthetic fixture.", "watch": "", "action": "",
        "stipend_cents": 0, "grants": grants}, headers=csrf)
    assert result.status_code == 200, result.get_json()
    return result.json["role_id"]


def flight(con, when, *, asset="historic-asset", origin="KCVG", dest="KSEA", revenue=1000, cost=400, profit=610,
           minutes=60, lbs=1000, ceiling=2000, distance=100, status="Delivered", review="Accepted", demo=0,
           category="Scheduled", mission=None, raw=None):
    detail = {"economics": {"operating_terms": {"aircraft": {"max_payload_lbs": ceiling}, "ownership": "owned"},
                             "costs": {"fuel": 100, "crew": 100, "unknown_rate": 50},
                             "fuel_settlement": {"method": "departure_price", "policy_enabled": True,
                                                 "uplift_value_usd": 999999}}, "soc": {"service": "service-1"},
              "track": ["private flight track"]}
    return con.execute("""INSERT INTO pireps(filed_at,pilot_id,asset_id,airframe,aircraft,dep,arr,category,mission_id,
        block_min,distance_nm,fuel_used_lbs,payload_lbs,revenue,cost,profit,status,review_status,demo,detail)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (timestamp(when), "PAC0002", asset, "N123TEST", "B763F",
        origin, dest, category, mission, minutes, distance, 50, lbs, revenue, cost, profit, status, review, demo,
        raw if raw is not None else json.dumps(detail))).lastrowid


def ferry(con, suffix, cost, source_asset="historic-asset"):
    from system_flights import insert
    tx = timestamp("2025-02-04T12:00:00")
    insert(con, dict(asset_id=source_asset, request_key=f"request-{suffix}", registration="N123TEST", aircraft="B763F",
        operator="system", requester="PAC0002", dep="KSEA", arr="KCVG", distance_nm=100, modeled_nm=100, block_min=60,
        flight_min=52, fuel_used_lbs=72, cost=cost, wallet_fee=0, wallet_discount=0, requested_at=tx, completed_at=tx,
        method_version=1, operation_id="two-legs", leg_sequence=suffix, detail={"costs": {"fuel": 30}}))


def seed(con):
    before = flight(con, "2024-12-31T23:59:59", revenue=500, cost=300, profit=200)
    a = flight(con, "2025-01-01T00:00:00", mission="SOC:sector-1")
    b = flight(con, "2025-01-06", minutes=180, lbs=9000, ceiling=10000, distance=300, revenue=3000, cost=1500,
               profit=None, category="Charter", asset="new-asset")
    flight(con, "2025-02-02", asset=None, raw="{}", revenue=None, cost=None, profit=None, minutes=None,
           lbs=None, category="Training", status="Failed")
    flight(con, "2025-03-06", revenue=50000, review="Pending")
    flight(con, "2025-03-06", revenue=50000, review="Rejected")
    flight(con, "2025-03-06", revenue=50000, demo=1)
    flight(con, "2025-04-01T00:00:00", revenue=500, cost=250, profit=250)
    ferry(con, 1, 120)
    ferry(con, 2, 80)
    tx = timestamp("2025-02-05")
    con.executemany("INSERT INTO wallet(time,kind,amount,pilot_id,pirep_id) VALUES(?,?,?,'PAC0002',?)",
                    [(tx, "profit_share", 50, a), (tx, "base_pay", 100, None), (tx, "role_stipend", -10, 99999),
                     (tx, "per_diem", 20, b), (tx, "campaign", 30, b), (tx, "flight_pay", 700, a)])
    con.executemany("INSERT INTO company_ledger(time,kind,amount,description,ref,by_pilot) VALUES(?,?,?,'private note','private ref','PAC0002')",
                    [(tx, "lease", -300), (tx, "aog_repair", -200), (tx, "aog_overlap", 40),
                     (tx, "aircraft_purchase", -2000), (tx, "aircraft_sale", 500), (tx, "=unknown", -15)])
    con.execute("""INSERT INTO airframes(reg,type,status,asset_id,fuel_onboard_lbs,fuel_value_usd,fuel_updated_at,fuel_continuity)
        VALUES('N123TEST','B763F','Available','new-asset',300,100,?,1)""", (tx,))
    con.execute("UPDATE soc_operating_mode SET mode='soc',lifecycle_since=? WHERE id=1", (timestamp("2024-10-01"),))
    con.execute("INSERT INTO soc_service VALUES('service-1',1,NULL,0,'PAC0001')")
    con.execute("""INSERT INTO soc_revision VALUES('service-1',1,'2025-01-01','2025-03-31','published','{}','{}',
                   'PAC0001',0,'synthetic')""")
    con.executemany("""INSERT INTO soc_sector(id,service,service_day,leg,rev,namespace,number,origin,destination,dep,arr,types,state)
        VALUES(?,'service-1',?,1,1,'PAC',401,'KCVG','KSEA',?,?,'[]',?)""",
        [(key, day, timestamp(day), timestamp(day) + 7200, state) for key, day, state in (
            ("sector-1", "2025-01-01", "planned"), ("sector-2", "2025-01-03", "planned"), ("sector-3", "2025-01-04", "withdrawn"))])
    con.execute("INSERT INTO soc_retention VALUES('service-1','2025-01-05','planned',1)")
    con.execute("""INSERT INTO cargo_shipments(id,awb,booking_key,source_awb,origin,destination,current_station,
        status,gross_weight_lbs,shipper,consignee,commodity,pieces,handling,data,created_at,updated_at)
        VALUES('order','ORDER-A','ORDER:KCVG','ORDER-A','KCVG','KSEA','KCVG','AT_STATION',800,'A','B','test',1,'[]',?,?,?)""",
        (json.dumps({"deadline": timestamp("2030-01-01")}), timestamp("2025-02-01"), timestamp("2025-02-01")))
    con.execute("""INSERT INTO cargo_movements(shipment_id,event_key,event_type,event_time,to_station,status,details)
        VALUES('order','order-receipt','ORDER_RECEIVED',?,'KCVG','AT_STATION',?)""",
        (timestamp("2025-02-01"), json.dumps({"deadline": timestamp("2025-02-06")})))
    con.execute("""INSERT INTO cargo_shipments(id,awb,booking_key,source_awb,origin,destination,current_station,
        status,gross_weight_lbs,shipper,consignee,commodity,pieces,handling,data,created_at,updated_at)
        VALUES('arrived','ARR-A','synthetic','ARR-A','KCVG','KSEA','KSEA','DELIVERED',500,'A','B','test',1,'[]','{}',?,?)""", (timestamp("2025-01-01"), timestamp("2025-01-01")))
    con.executemany("""INSERT INTO cargo_movements(shipment_id,event_key,event_type,event_time,to_station,status,details,pirep_id)
        VALUES('arrived',?,'FLIGHT_ARRIVAL',?,'KSEA','DELIVERED','{}',?)""",
        [("arrival", timestamp("2025-01-01"), a), ("repeat", timestamp("2025-01-06"), b)])
    return before


now = datetime(2024, 2, 29, 12, tzinfo=timezone.utc)
period, prior = requested({"compare": "yoy"}, now)
assert period.metadata()["incomplete"] and period.start.month == 1
assert (period.end - period.start) == (prior.end - prior.start)
ttm, _ = requested({"period": "ttm", "compare": "none"}, now)
assert (ttm.start.year, ttm.start.month, ttm.start.day) == (2023, 2, 28)
custom, _ = requested({"period": "custom", "start": "2024-02-29", "end": "2024-02-29"}, now)
assert custom.bounds[1] - custom.bounds[0] == 43200 and custom.end < custom.planned_end

owner = client()
assert owner.post("/api/auth/setup", json={"password": PASSWORD}).status_code == 200
csrf = {"X-Role-CSRF": owner.get("/api/staff/roles").json["csrf_token"]}
with closing(A.db()) as con, con:
    con.executemany("INSERT INTO pilots(id,name,hub,status,checkride,staff) VALUES(?,?,'KCVG','Active','Passed',0)",
                    [(f"PAC{i:04}", f"Finance fixture {i}") for i in range(2, 8)])
    previous_flight = seed(con)
for i in range(2, 8):
    auth._set_password(f"PAC{i:04}", PASSWORD)
assign("staff_observer", "PAC0003")
assign("ceo", "PAC0007")
restricted_role = create_role("Finance Overview", [caps.finance_grant("overview"), caps.finance_grant("trends"), caps.FINANCE_EXPORT])
assign(restricted_role, "PAC0004")
full_finance = create_role("Finance Manager", [caps.finance_grant(key) for key in caps.FINANCE_REPORTS] +
                           [caps.FINANCE_EXPORT, caps.FINANCE_SCENARIOS])
assign(full_finance, "PAC0005")
assign(full_finance, "PAC0006")
A.save_json(A.SETTINGS_PATH, {**A.settings(), "starting_capital": 10000})
ordinary, observer, limited, finance, suspended, ceo = [client(f"PAC{i:04}") for i in range(2, 8)]

digest = lambda: hashlib.sha256(A.DB_PATH.read_bytes()).hexdigest()
before = digest()
real_snapshot = F.snapshot
with patch.object(F, "snapshot", side_effect=AssertionError("finance query outside Finance Center")):
    assert ordinary.get("/api/bootstrap").status_code == 200
    assert ordinary.get("/api/finance").status_code == 200
    assert ordinary.get("/api/va/my").status_code in (200, 404)
    assert owner.get("/api/staff/overview").status_code == 200
assert F.snapshot is real_snapshot
with closing(A.db()) as con, con:
    con.execute("UPDATE pireps SET detail='broken JSON' WHERE category='Training'")
before = digest()  # existing bootstrap/overview paths have their own operational work
statements = response(finance, "statements" + Q).json
m, cash = statements["metrics"], statements["treasury"]
assert (m["revenue"], m["flight_cost"], m["contribution"], m["stored_profit"], m["profit_variance"]) == (4000, 2100, 1900, 1910, 10)
assert (m["treasury_wallet"], m["monthly_only_wallet"], m["operating_ledger"], m["investing"], m["unclassified"]) == (-140, -50, -460, -1500, -15)
assert (m["operating_result"], m["treasury_movement"], m["legacy_monthly_basis"]) == (1300, -205, -265)
assert (cash["opening"], cash["closing"], cash["period_movement"], cash["bridge_difference"]) == (10200, 9995, -205, 0)
assert statements["orphaned_payroll"] == 1
assert statements["position"]["fuel_value"] == 100
assert sum(x["system_operations"] for x in statements["operations"]) == 1
assert sum(x["ferry_legs"] for x in statements["operations"]) == 2
assert response(finance, "statements" + Q + "&detail=costs").json["flight_costs"][0]["fuel_fallbacks"] == 2
assert m["flights"] == 5 and m["priced"] == 4
assert abs(m["cost_per_bh"] - 350) < 0.01
assert digest() == before

fleet = response(finance, "fleet" + Q).json
assert {r["key"] for r in fleet["rows"]} == {None, "historic-asset", "new-asset"}
assert [(r["reg"], r["asset_id"]) for r in fleet["current"]["rows"] if r["reg"] == "N123TEST"] == [("N123TEST", "new-asset")]
network = response(finance, "network" + Q).json
row = next(r for r in network["rows"] if r["key"] == "KCVG/KSEA")
assert (row["cargo_lbs"], row["capacity_lbs"], row["cargo_ton_nm"], row["available_ton_nm"]) == (10000, 12000, 1400, 1600)
assert abs(row["load_factor"] - 83.3333) < .001
assert abs(row["yield_per_ton_nm"] - 4000 / 1400) < .001
assert abs(row["cost_per_available_ton_nm"] - 1900 / 1600) < .001
assert network["schedule"]["rows"][0]["mature"] == 3 and network["schedule"]["rows"][0]["completed"] == 1
assert network["schedule"]["rows"][0]["pruned"] == 1
assert network["stock"] == [{"status": "AT_STATION", "shipment_records": 1, "stock_lbs": 800,
                             "recorded_promises": 1, "overdue_promises": 1, "dwell_covered": 1,
                             "dwell_hours": network["stock"][0]["dwell_hours"], "dwell_over_72h": 1}]
assert network["retained_deliveries"] == {"shipment_records": 1, "delivered_weight_lbs": 500, "late_awbs": 0, "late_weight_lbs": 0}
assert response(finance, "network" + Q + "&origin=KSEA").json["schedule"]["status"] == "unavailable"
detail = response(finance, "network" + Q + "&compare=qoq&group=route&origin=KCVG&destination=KSEA&drill=1").json
assert detail["rows"][0]["revenue"] == 4000 and detail["drill_comparison"][0]["revenue"] == 500
response(finance, "network" + Q + "&group=route&origin=KCVG&drill=1", 400)
assert response(finance, "commercial" + Q).json["status"] == "unavailable"
assert response(finance, "overview?quarter=2001-Q4").json["metrics"]["revenue"] is None
assert len(response(finance, "trends" + Q).json["rows"]) == 8
assert len(response(finance, "trends" + Q + "&cost_trend=1").json["rows"]) == 2
cargo_trend = response(finance, "trends" + Q + "&cargo_trend=1").json
assert cargo_trend["rows"][-1]["cargo_lbs"] == 10000 and cargo_trend["dataset"] == "network"

legacy = ordinary.get("/api/finance").json
assert legacy["cash"] == round(cash["current_legacy_treasury"]), (legacy["cash"], cash)
assert owner.get("/api/staff/ceo").json["cash"] == legacy["cash"]
response(client(), "overview", 401)
response(ordinary, "overview", 403)
response(observer, "overview")
response(observer, "ledger", 403)
response(observer, "commercial", 403)
response(observer, "export?report=overview", 403)
response(ceo, "statements" + Q)
response(limited, "overview")
response(limited, "statements", 403)
response(limited, "export?report=ledger", 403)
response(limited, "trends" + Q + "&cost_trend=1", 403)
response(finance, "network" + Q + "&group=asset", 400)
response(finance, "ledger" + Q + "&cursor={}", 400)
response(finance, "overview?quarter=2099-Q1", 400)
response(finance, "overview?period=custom&start=2024-02-01&end=2025-02-02", 400)
headers = {"X-PAC-Finance": "scenario"}
assert finance.post(PREFIX + "scenario" + Q, json={"fuel_pct": 10}, headers=headers).json["changes"]["operating_expense"] == 26
assert finance.post(PREFIX + "scenario" + Q, json={"capital_outlay": 10}, headers={**headers, "Origin": "https://unsafe.invalid"}).status_code == 403
assert finance.post(PREFIX + "scenario" + Q, json={"fuel_pct": float("inf")}, headers=headers).status_code == 400
assert finance.post(PREFIX + "scenario" + Q, json={"fuel_pct": 10}).status_code == 403
assert observer.post(PREFIX + "scenario" + Q, json={"capital_outlay": 10}, headers=headers).status_code == 403

first = response(finance, "ledger" + Q + "&limit=2").json
second = response(finance, "ledger" + Q + "&limit=2&cursor=" + json.dumps(first["cursor"])).json
assert first["totals"]["treasury_total"] == second["totals"]["treasury_total"] == -205
assert len({(r["source"], r["id"]) for r in first["rows"] + second["rows"]}) == 4
entry = first["rows"][0]
drill = response(finance, f"ledger/{entry['source']}/{entry['id']}" + Q).json["transaction"]
assert "description" not in drill and "pilot_id" not in drill
response(finance, f"ledger/{entry['source']}/{entry['id']}?quarter=2024-Q1", 404)
export = response(finance, "export" + Q + "&report=ledger&memo=1")
rows = list(csv.DictReader(io.StringIO(export.get_data(as_text=True))))
assert any(r["kind"] == "'=unknown" for r in rows)
assert any(r["kind"] == "flight_pay" and not r["treasury_amount"] for r in rows)
assert "private" not in export.get_data(as_text=True)
assert all(r["calculation_version"] == F.VERSION for r in rows)

for endpoint, method in (("/api/staff/roles/catalogue", "POST"), ("/api/staff/backup/download", "GET"),
                         ("/api/staff/backup/restore", "POST"), ("/api/staff/acmi/contracts/test/award", "POST"),
                         ("/api/staff/wallet/PAC0002", "POST"), ("/api/staff/acars/build", "GET")):
    assert finance.open(endpoint, method=method, json={}).status_code == 403, endpoint
with F.snapshot(A.DB_PATH) as (con, _):
    try:
        con.execute("DELETE FROM wallet")
        raise AssertionError("writer allowed")
    except sqlite3.OperationalError as exc:
        assert "readonly" in str(exc)
native = client()
token = native.post("/api/auth/token", json={"pilot_id": "PAC0005", "password": PASSWORD}).json["token"]
assert native.get(PREFIX + "overview", headers={"Authorization": "Bearer " + token}).status_code == 401
with closing(A.db()) as con, con:
    company.unassign(con, "PAC0004", restricted_role)
    con.execute("UPDATE pilots SET status='Suspended' WHERE id='PAC0006'")
    con.execute("UPDATE pireps SET review_status='Rejected' WHERE id=?", (previous_flight,))
response(limited, "overview", 403)
response(suspended, "overview", 401)
assert response(finance, "statements" + Q).json["treasury"]["opening"] == 10000

# Availability of the commercial feature is independent of other sections.
A.save_json(A.SETTINGS_PATH, {**A.settings(), "acmi_enabled": True})
with closing(A.db()) as con, con:
    begin, end = int(timestamp("2025-01-01")), int(timestamp("2025-04-01"))
    con.execute("INSERT INTO acmi_customers(id,code,name) VALUES('customer','CUST','Synthetic Cargo')")
    con.execute("""INSERT INTO acmi_contracts(id,customer_id,name,starts_at,ends_at,base)
                   VALUES('deal','customer','Fixture agreement',?,?,'KCVG')""", (begin, end))
    con.execute("""INSERT INTO acmi_contract_terms(contract_id,version,effective_at,eligible_types,cost_policy)
                   VALUES('deal',1,?,'["B763F"]','{}')""", (begin,))
    con.execute("INSERT INTO acmi_tiers VALUES ('deal',1,1,'Base',600,900000)")
    con.execute("INSERT INTO acmi_routes VALUES ('deal','east','KCVG','KSEA','EX1',90,NULL)")
    con.execute("INSERT INTO acmi_tier_routes VALUES ('deal',1,1,'east',1,31,0,1440)")
    con.execute("UPDATE acmi_contracts SET status='awarded',current_version=1,current_tier=1 WHERE id='deal'")
    con.execute("UPDATE soc_operating_mode SET mode='legacy' WHERE id=1")
commercial = response(finance, "commercial" + Q + "&customer=CUST").json
assert commercial["status"] == "partial" and commercial["rows"][0]["planned_target_value"] == 90000
assert commercial["customers"][0]["planned_share"] == 100
assert response(finance, "network" + Q).json["schedule"]["mode"] == "legacy"

# Rollback-journal exclusive writer locks fail within the report budget without
# switching journal mode or attempting a migration. A new request can recover.
with closing(sqlite3.connect(A.DB_PATH)) as locked:
    locked.execute("BEGIN EXCLUSIVE")
    locked.execute("UPDATE wallet SET amount=999999 WHERE id=1")
    assert response(finance, "overview" + Q, 503).json["code"] == "database_busy"
    locked.rollback()
assert response(finance, "overview" + Q).json["treasury"]["period_movement"] == -205


def run_sql(sql):
    def query(con, *_args, **_kwargs):
        F.query_stage(con, "flight_summary")
        con.execute(sql).fetchall()
    return query


logs = io.StringIO()
handler = logging.StreamHandler(logs)
A.app.logger.addHandler(handler)
try:
    for sql, category in (("SELECT finance_private_column FROM pireps", "schema"),
                          ("SELECT * FROM finance_private_table", "schema"),
                          ("SELECT FROM finance_private_table", "invalid_sql"),
                          ("SELECT json_extract('private_payload', '$.test')", "report_data")):
        with patch.object(finance_api, "report_data", side_effect=run_sql(sql)):
            payload = response(finance, "overview" + Q, 503).json
            assert payload["code"] == ("report_unavailable" if category == "report_data" else "report_schema")
            assert "private" not in payload["error"]
        assert f"stage=flight_summary category={category}" in logs.getvalue()

    long_query = """WITH RECURSIVE n(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM n WHERE i<10000000)
                    SELECT SUM(i) FROM n"""
    with patch.object(F, "SQL_DEADLINE", .2), patch.object(finance_api, "report_data", side_effect=run_sql(long_query)):
        assert response(finance, "overview" + Q, 503).json["code"] == "report_deadline"
    assert "stage=flight_summary category=deadline" in logs.getvalue()
    with patch.object(F, "identity", side_effect=[(0, 1), (0, 2)]):
        assert response(finance, "overview" + Q, 503).json["code"] == "logbook_changed"
    assert "stage=verify_snapshot category=replaced" in logs.getvalue()
    with patch.object(F, "identity", side_effect=PermissionError(13, "private filename")):
        assert response(finance, "overview" + Q, 503).json["code"] == "report_database"
    assert "stage=open category=file_access" in logs.getvalue() and "errno=13" in logs.getvalue()
    assert "private" not in logs.getvalue() and "sql_deadline_ms=200" in logs.getvalue()
finally:
    A.app.logger.removeHandler(handler)


def report_with_concurrent_request(*args, **kwargs):
    assert response(finance, "overview" + Q, 429).json["code"] == "report_running"
    return original_report(*args, **kwargs)


original_report = finance_api.report_data
with patch.object(finance_api, "report_data", side_effect=report_with_concurrent_request):
    response(finance, "overview" + Q)

with F.snapshot(A.DB_PATH) as (con, _):
    trace = []
    con.set_trace_callback(trace.append)
    F.flight_summary(con, requested({"quarter": "2025-Q1", "compare": "none"}, datetime.now(timezone.utc))[0])
    con.set_trace_callback(None)
    statement = next(sql for sql in trace if "WITH ops AS" in sql)
    plan = [r[3] for r in con.execute("EXPLAIN QUERY PLAN " + statement)]
    assert any("idx_pireps_finance_summary" in row and "filed_at>?" in row for row in plan), plan
print("ok — Finance calendars, authoritative reconciliation, coverage, ledger and scoped authorization")
