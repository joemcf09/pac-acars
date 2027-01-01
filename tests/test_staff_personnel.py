"""Personnel reads, staff authority, immutable links and frozen audit data."""
from contextlib import closing
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
if len(sys.argv) == 1:
    with tempfile.TemporaryDirectory(prefix="pac-personnel-") as data:
        shutil.copy2(ROOT / "data/runways.json", data)
        sys.exit(subprocess.run([sys.executable, __file__, "--isolated"], cwd=ROOT,
                                env=dict(os.environ, PAC_DATA_DIR=data, PAC_STAGING="1")).returncode)
sys.path.insert(0, str(ROOT))

import app as A
import auth
import company
import staff_capabilities
import staff_roles
import va
import pirep_documents

API = "/api/staff/personnel"
PASSWORD = "Synthetic-Personnel-Audit"
owner = A.app.test_client()
assert owner.post("/api/auth/setup", json={"password": PASSWORD}).status_code == 200
now = time.time()
with closing(A.db()) as con, con:
    role = staff_roles.role_change(con, "PAC0001", {"operation":"create", "title":"Synthetic audit",
         "grants":[staff_capabilities.PERSONNEL_AUDIT], "stipend_cents":0})["role_id"]
    for number, permission in [(2,"staff_observer"), (3,role), (4,None), (5,None), (6,"fleet_mgr")]:
        pid = f"PAC{number:04}"
        con.execute("""INSERT INTO pilots(id,name,email,hub,joined,status,location,checkride,prefs)
            VALUES(?,?,'person@example.invalid','KCVG',?,'Active','KMIA','Passed','{"vatsim_cid":"12345","ivao_vid":"65432"}')""",
            (pid, f"Synthetic {number}", now-86400*450))
        if permission:
            company.assign(con, pid, permission)
    subjects = dict(con.execute("SELECT pilot_id,subject FROM shop_subject"))
    detail = {"v":2,"events":[{"t":now-100,"text":"Fictional ACARS event"}],
        "oooi":{"out":now-500,"off":now-450,"on":now-100,"in":now-55},"track":[[39,-85],[30,-82]],
        "breakdown":[["Synthetic delay",-4]],"ofp":{"route":"SYNTHETIC ROUTE","secret":"private", "briefing":"Synthetic route advisory " * 130},
        "dispatch":{"shipments":[{"awb":"901-10000123","gross_weight_lbs":900,"description":"Synthetic boxes"}]},
        "economics":{"fuel_cost":18,"revenue":1234,"costs":152},"reviewed_by":"PAC0001"}
    accepted = con.execute("""INSERT INTO pireps(pilot_id,filed_at,flight_number,dep,arr,aircraft,registration,review_status,
         block_min,payload_lbs,score,source,detail,demo,review_note,reviewed_at)
         VALUES('PAC0005',?,'PAC7400','KCVG','KMIA','A306F','PACMX1','Accepted',120,900,96,'X-Plane',?,0,'Synthetic private note',?)""",
         (now, json.dumps(detail), now)).lastrowid
    con.executemany("""INSERT INTO pireps(pilot_id,filed_at,flight_number,dep,arr,aircraft,review_status,block_min,score,source,detail,demo)
         VALUES('PAC0005',?,'PAC7500','KCVG','LEMD','B77LF',?,90,90,?,'{}',?)""",
         [(now-i*86400, "Pending" if i % 2 else "Rejected", "Manual" if i % 2 else "MSFS", int(i == 30))
          for i in range(1,31)])
    con.execute("INSERT INTO wallet(pilot_id,time,kind,amount,description,pirep_id) VALUES('PAC0005',?,'flight_pay',48.5,'Recorded payout',?)",
                (now, accepted))
    con.execute("INSERT INTO wallet(pilot_id,time,kind,amount,description) VALUES('PAC0005',?,'adjustment',7,'Recorded adjustment')", (now,))
    con.execute("""INSERT INTO cargo_shipments(id,awb,booking_key,source_awb,origin,destination,current_station,status,
        shipper,consignee,commodity,pieces,gross_weight_lbs,priority,handling,data,created_at,updated_at)
        VALUES('test-ux01d','901-10000123','booking','901-10000123','KCVG','KMIA','KMIA','DELIVERED',
        'Synthetic sender','Synthetic recipient','Synthetic boxes',3,900,'Normal','[]','{}',?,?)""", (now, now))
    con.execute("""INSERT INTO cargo_movements(shipment_id,event_key,event_type,event_time,from_station,to_station,
        pilot_id,flight_number,pirep_id,status,details) VALUES('test-ux01d', 'test-arrival','FLIGHT_ARRIVAL',?,
        'KCVG','KMIA','PAC0005','PAC7400',?,'DELIVERED','{}')""", (now, accepted))


def login(pid):
    auth._set_password(pid, PASSWORD)
    client = A.app.test_client()
    assert client.post("/api/auth/login", json={"pilot_id":pid,"password":PASSWORD}).status_code == 200
    return client


def get(client, path, status=200):
    result = client.get(path)
    assert result.status_code == status, (status,result.status_code,result.json)
    if path.startswith(API):
        assert result.headers["Cache-Control"] == "private, no-store"
    return result.json


observer = login("PAC0002")
reviewer = login("PAC0003")
pilot = login("PAC0004")
fleet = login("PAC0006")
record = API + "/record/" + subjects["PAC0005"]
assert get(A.app.test_client(), record, 401)
assert get(pilot, record, 403)
assert get(fleet, API + "/links?id=PAC0005", 403)
assert owner.get(record, headers={"Sec-Fetch-Site":"cross-site","Origin":"https://other.invalid"}).status_code == 403
directory = get(owner, API + "/directory")
entry = next(p for p in directory["pilots"] if p["id"] == "PAC0005")
assert entry["subject"] == subjects["PAC0005"] and "email" not in entry and "vatsim_cid" not in entry and entry["ivao_linked"]
career = va.career("PAC0005")
assert all(entry[field] == career[field] for field in ("flights","rank","hours","avg_score"))
assert directory["export"] and not get(observer, API + "/directory")["export"]
assert observer.get("/api/staff/roster.csv").status_code == 403
for client in (owner, observer, reviewer):
    profile = get(client, record)
    assert profile["pilot"]["id"] == "PAC0005" and "password_hash" not in profile["pilot"]
    assert {"overview","flights"} <= set(profile["sections"])
assert get(owner, record)["pilot"]["email"] == "person@example.invalid"
assert "email" not in get(observer, record)["pilot"]
assert set(get(reviewer, record)["sections"]) == {"overview","flights"}
get(reviewer, record + "/qualifications", 403)
get(observer, record + "/account", 403)
assert set(get(observer, record + "/finance")) == {"balance","balance_only"}
assert get(owner, record + "/qualifications")["checkride"] == "Passed"
assert get(owner, record + "/finance")["balance"] == 55.5
assert get(owner, record + "/account")["status"] == "Active"

history = get(owner, record + "/flights")
assert history["total"] == 30 and len(history["rows"]) == 25 and history["rows"][0]["id"] == accepted
assert len(get(owner, record + "/flights?page=2")["rows"]) == 5
assert get(owner, record + "/flights?source=Manual&status=Pending&arr=LEMD&aircraft=B77LF&min_score=90")["total"] == 15
assert get(owner, record + "/flights?flight=PAC7400&dep=KCVG&registration=PACMX1&min_score=96")["total"] == 1
assert get(owner, record + "/flights?status=Rejected&direction=asc&sort=filed_at")["total"] == 14
get(owner, record + "/flights?start=invalid", 400)

audit_path = record + f"/flights/{accepted}"
inline_audit = get(owner, audit_path)
with closing(A.db()) as con, con:
    packed, payloads = pirep_documents.prepare_filing(detail)
    assert "ofp" in payloads
    con.execute("UPDATE pireps SET detail=? WHERE id=?", (json.dumps(detail | packed), accepted))
    pirep_documents.store(con, accepted, payloads)
with closing(A.db()) as con:
    before = [tuple(row) for row in con.execute("SELECT * FROM pireps WHERE id=?", (accepted,))]
report = get(owner, audit_path)
assert report == inline_audit
assert report["review_note"] == "Synthetic private note" and report["reviewer"] == "PAC0001"
assert report["financial"]["fuel_cost"] == 18 and report["compensation"][0]["amount"] == 48.5
assert report["manifest"][0]["awb"] == "901-10000123"
assert report["movements"][0]["status"] == "DELIVERED" and report["movements"][0]["to_station"] == "KMIA"
assert len(report["recorded"]["track"]) == 2 and report["plan"] == {"route":"SYNTHETIC ROUTE"}
observed = get(observer, audit_path)
assert "financial" not in observed and "review_note" not in observed and observed["plan"] == report["plan"]
get(owner, API + "/record/" + subjects["PAC0004"] + f"/flights/{accepted}", 404)
assert owner.post(audit_path, json={"score":0}).status_code in (403,405)
assert observer.post("/api/staff/wallet/PAC0005", json={"amount":100}).status_code == 403
assert reviewer.post(f"/api/staff/reviews/{accepted}", json={"action":"reject"}).status_code == 403
with closing(A.db()) as con, con:
    assert before == [tuple(row) for row in con.execute("SELECT * FROM pireps WHERE id=?", (accepted,))]
    con.execute("DELETE FROM roles WHERE pilot_id='PAC0003'")
assert get(reviewer, record, 403)
links = get(owner, API + "/links?id=PAC0005&id=PAC9999&id=OTTO")["pilots"]
assert links == {"PAC0005": subjects["PAC0005"]}
headers = {"X-PAC-Pilot-Record":subjects["PAC0005"]}
assert owner.post("/api/staff/roster/PAC0005", json={"hub":"KMIA"}, headers=headers).status_code == 200
assert get(owner, record)["pilot"]["hub"] == "KMIA"
with closing(A.db()) as con, con:
    con.execute("DELETE FROM pilots WHERE id='PAC0005'")
    con.execute("INSERT INTO pilots(id,name,status,joined) VALUES('PAC0005','Reused number','Active',?)",(now+10,))
get(owner, record, 404)
new = get(owner, API + f"/links?id=PAC0005&id=PAC0005@current&id=PAC0005@{now}")["pilots"]
assert set(new) == {"PAC0005@current"} and new["PAC0005@current"] != subjects["PAC0005"]
new_record = API + "/record/" + new["PAC0005@current"]
assert get(owner, new_record)["pilot"]["flights"] == 0
assert get(owner, new_record + "/flights")["total"] == 0
get(owner, new_record + f"/flights/{accepted}", 404)
for path, data in (("/api/staff/roster/PAC0005", {"transfer_hours":100}),
                   ("/api/staff/wallet/PAC0005", {"amount":90}),
                   ("/api/staff/pilots/PAC0005/signin-link",{})):
    assert owner.post(path,json=data,headers=headers).status_code == 404
print("ok  personnel sections, authorization, retained audit, and immutable account resolution")
