"""Filtered reporting and CSV acceptance at retained Otto history scale."""
from contextlib import closing
import csv
from datetime import datetime, timezone
from io import StringIO
import json
import time

from test_cargo_intelligence import setup
from test_staff_schedules import json_ok


def test_large_otto_history_filters_and_export():
    import app

    client, _ = setup(app)
    now = time.time()
    fixed_day = datetime.fromtimestamp(now, timezone.utc).date().isoformat()
    with closing(app.db()) as con, con:
        con.executemany("""INSERT INTO otto_flights(id,actor,request_key,network,source_id,flight_number,asset_id,
            registration,aircraft,dep,arr,committed_at,out_at,in_at,completed_at,block_min,flight_min,distance_nm,
            payload_lbs,fuel_used_lbs,status,revenue,cost,detail,settlement)
            VALUES(?,'PAC0001',?,'legacy','PAC1022','PAC1022','fixture',?,'B738F','KCVG','KCLT',?,?,?,?,60,50,340,
                1000,5000,'Completed',?,?, '{}',?)""",
            ((str(i), str(i), "=sheet-function" if i == 0 else "N700PAC", at-4500, at-3600, at-20, at, revenue,
              125.25 if revenue is not None else None, json.dumps({"final": True}) if revenue is not None else None)
             for i in range(10_001)
             for at in (now-1-i if i < 101 else now-200*86400-i,)
             for revenue in (None if i == 0 else 0 if i % 2 else 500,)))
        con.execute("""INSERT INTO otto_audit(flight_id,actor,event,occurred_at,processed_at,detail)
            VALUES('10','PAC0001','retry_required',?,?, '{}')""", (now, now))

    endpoint = "/api/staff/otto?tab=history"
    start = time.monotonic()
    all_rows = json_ok(client.get(endpoint+"&period=all&size=10"))
    assert time.monotonic()-start < 5
    assert len(all_rows["flights"]) == 10 and all_rows["total"] == 10_001
    assert all_rows["history"]["completed"] == 10_001
    assert all_rows["history"]["priced"] == 10_000
    assert all_rows["history"]["freight_lbs"] == 10_001_000
    assert all_rows["history"]["net"] == 1_247_500
    assert all_rows["flights"][0]["contribution"] is None
    recent = json_ok(client.get(endpoint+"&period=7&size=25"))
    assert recent["history"]["completed"] == 101 and len(recent["flights"]) == 25
    assert json_ok(client.get(endpoint+f"&period=custom&date_start={fixed_day}&date_end={fixed_day}"))["total"] <= 101
    assert client.get(endpoint+"&period=custom&date_start=2030-01-01&date_end=2020-01-01").status_code == 400
    assert json_ok(client.get(endpoint+"&period=7&result=revenue"))["total"] == 50
    assert json_ok(client.get(endpoint+"&period=all&result=recovery"))["total"] == 1
    assert json_ok(client.get(endpoint+"&period=all&result=failed"))["total"] == 0
    assert json_ok(client.get(endpoint+"&q=KCLT+n700pac"))["total"] == 10_000

    start = time.monotonic()
    response = client.get(endpoint+"&period=all&size=10&format=csv")
    assert response.status_code == 200 and response.is_streamed
    exported = list(csv.DictReader(StringIO(response.get_data(as_text=True))))
    assert time.monotonic()-start < 5
    assert len(exported) == 10_001
    assert exported[0]["registration"] == "'=sheet-function"
    assert exported[0]["contribution"] == ""
    audit = next(r for r in exported if r["id"] == "10")
    assert audit["last_audit_event"] == "retry_required" and audit["last_audit_actor"] == "PAC0001"
    assert audit["contribution"] == "374.75"
    assert app.app.test_client().get(endpoint+"&format=csv").status_code in (401, 403)
