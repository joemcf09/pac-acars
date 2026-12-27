"""Compare equivalent paths using a synthetic fixture and SQLite trace counts."""
from contextlib import closing
import json
import os
from pathlib import Path
import shutil
import sqlite3
from statistics import median
import sys
import tempfile
from time import perf_counter

repo = Path(sys.argv[1])
version = sys.argv[2]
with tempfile.TemporaryDirectory() as data:
    shutil.copy2(repo / "data/runways.json", data)
    os.environ.update(PAC_DATA_DIR=data, PAC_STAGING="1")
    sys.path.insert(0,str(repo))
    import app as A
    client = A.app.test_client()
    assert client.post("/api/auth/setup",json={"password":"Synthetic-Personnel-Benchmark"}).status_code == 200
    target = "PAC0002"
    detail = json.dumps({"track":[[38+(i/1000), -84+i/1000, 25000] for i in range(80)],
        "ofp":{"route":"FICTIONAL"},"economics":{"revenue":4321,"cost":100},"events":[{"text":"Synthetic recorded event"}]})
    with closing(A.db()) as con, con:
        pilots=[f"PAC{i:04}" for i in range(2,102)]
        con.executemany("INSERT INTO pilots(id,name,joined,hub,status,prefs,checkride) VALUES(?,'Synthetic pilot',1600000000,'KCVG','Active','{}','Passed')",
                        [(pid,) for pid in pilots])
        con.executemany("""INSERT INTO pireps(pilot_id,filed_at,flight_number,dep,arr,aircraft,review_status,block_min,score,source,detail,demo,status)
            VALUES(?,?,'PAC7410','KCVG','KMIA','A306F','Accepted',116,95,'X-Plane',?,0,'Delivered')""",
            [(pilots[i%len(pilots)], 1700000000+i*86400/len(pilots), detail) for i in range(20000)])
        subject=con.execute("SELECT subject FROM shop_subject WHERE pilot_id=?",(target,)).fetchone()[0]
    original = sqlite3.connect
    statements = []
    def traced(*args, **kwargs):
        connection = original(*args, **kwargs)
        connection.set_trace_callback(statements.append)
        return connection
    sqlite3.connect = traced
    base = f"/api/staff/personnel/record/{subject}"
    paths = ([
        ("Roster","/api/staff/overview"),("Existing Support lookup","/api/staff/pilot-support/"+target),
        ("Pilot-facing logbook lookup","/api/logbook?pilot="+target),("Legacy PIREP detail","/api/logbook/1")
    ] if version == "baseline" else [
        ("Roster","/api/staff/personnel/directory"),("Pilot Record",base),
        ("Flight History (25)",base+"/flights"),("Detailed audit",base+"/flights/1"),
        ("Filtered Flight History",base+"/flights?aircraft=A306F&status=Accepted")
    ]) + [("Audit CSV","/api/staff/roster.csv")]
    for title,path in paths:
        assert client.get(path).status_code == 200,path
        times=[]
        counts=[]
        for _ in range(5):
            statements.clear()
            start=perf_counter()
            response=client.get(path)
            times.append((perf_counter()-start)*1000)
            assert response.status_code == 200,(path,response.status_code)
            counts.append(sum(statement.lstrip().upper().startswith(("SELECT","WITH")) for statement in statements))
        print(title, "median_ms",round(median(times),1),"bytes",len(response.data),"read_statements",int(median(counts)),flush=True)
