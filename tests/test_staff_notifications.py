"""Exercise the consolidated Staff queue with isolated operational fixtures."""
from contextlib import closing
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parent.parent
PASSWORD = "Synthetic-Staff-Badges-2026"
ROUTE = "/api/staff/notifications"
if len(sys.argv) == 1:
    with tempfile.TemporaryDirectory(prefix="pac-staff-counts-") as temp:
        shutil.copy2(ROOT / "data/runways.json", Path(temp) / "runways.json")
        sys.exit(subprocess.run([sys.executable, __file__, "--isolated"], cwd=ROOT,
                                env=dict(os.environ, PAC_DATA_DIR=temp, PAC_STAGING="1")).returncode)
sys.path.insert(0, str(ROOT))

import app as A
import activity
import auth
import company

now = time.time()
owner = A.app.test_client()
assert owner.post("/api/auth/setup", json={"password": PASSWORD}).status_code == 200
roles = {"PAC0002": "staff_observer", "PAC0003": "scheduler", "PAC0004": None, "PAC0005": "fleet_mgr"}
with closing(A.db()) as con, con:
    con.execute("UPDATE pilots SET joined=?", (now,))
    for pid, role in roles.items():
        con.execute("INSERT INTO pilots(id,name,status,staff,hub,joined) VALUES(?,?,'Active',0,'KCVG',?)",
                    (pid, f"Synthetic {pid}", now))
        if role:
            company.assign(con, pid, role)
    con.execute("UPDATE pilots SET joined=? WHERE id='PAC0004'", (now - 90 * 86400,))
    con.executemany("INSERT INTO complaints(shipper,status) VALUES('Synthetic shipper',?)",
                    [(status,) for status in ("open", "answered", "withdrawn")])
    con.executemany("INSERT INTO applications(name,submitted,status) VALUES('Synthetic applicant',?,?)",
                    [(now, status) for status in ("Pending", "Pending", "Approved", "Rejected")])
    con.executemany("""INSERT INTO pireps(pilot_id,filed_at,demo,source,review_status,detail)
                       VALUES('PAC0004',?,?,?,?, '{}')""",
                    [(now - 60 * 86400, 0, "Manual" if i % 2 else "ACARS", "Pending") for i in range(102)]
                    + [(now, 1, "ACARS", "Pending"), (now - 60 * 86400, 0, "ACARS", "Accepted"),
                       (now, 0, "Manual", "Rejected")])
    con.executemany("INSERT INTO transfer_requests(pilot_id,status) VALUES('PAC0004',?)",
                    [(status,) for status in ("Pending", "Approved", "Rejected")])
    con.execute("INSERT INTO airframes(reg,type,location,status) VALUES('PACMX1','A306F','KCVG','Available')")
    asset = con.execute("SELECT asset_id FROM airframes WHERE reg='PACMX1'").fetchone()[0]
    con.executemany("INSERT INTO maint(reg,asset_id,status) VALUES('PACMX1',?,?)",
                    [(asset, "open"), (asset, "cleared"), ("retired-asset", "open")])
    for status in ("review", "review", "processed"):
        inbox_id = con.execute("""INSERT INTO hoppie_inbox(received_at,sender,kind,body,status,updated_at)
                                  VALUES(?,'PAC4321','CPDLC','Synthetic incoming message',?,?)""",
                               (now, status, now)).lastrowid
        if status == "review" and con.execute("SELECT COUNT(*) FROM hoppie_review").fetchone()[0] == 0:
            con.execute("INSERT INTO hoppie_review VALUES('inbox',?,'PAC0001','Reviewed',?)", (str(inbox_id), now))
    con.executemany("""INSERT INTO native_communications(id,at,direction,origin,station,kind,body,status,pilot_id,booking_at)
                       VALUES(?, ?, ?, 'pilot','PACOPS','telex','Synthetic native message',?,'PAC0004',?)""",
                    [(key, now, direction, status, now) for key, direction, status in (
                        ("native-open", "in", "available"), ("native-done", "in", "available"),
                        ("native-routine", "in", "transmitted"), ("native-outbound", "out", "available"))])
    con.execute("INSERT INTO hoppie_review VALUES('native','native-done','PAC0001','Reviewed',?)", (now,))
with closing(sqlite3.connect(Path(A.DB_PATH).parent / "problem_reports.sqlite3")) as con, con:
    con.executemany("""INSERT INTO reports(pilot,created,updated,status,description,expected,page,version,browser,token)
                       VALUES('PAC0004',?,?,?,'Synthetic report','Expected result','Home','test','Chromium',?)""",
                    [(now, now, status, status) for status in ("New", "Investigating", "Fixed")])


def sign_in(pid):
    auth._set_password(pid, PASSWORD)
    client = A.app.test_client()
    assert client.post("/api/auth/login", json={"pilot_id": pid, "password": PASSWORD}).status_code == 200
    return client


def counts(client):
    response = client.get(ROUTE)
    assert response.status_code == 200, response.json
    assert response.headers["Cache-Control"] == "private, no-store"
    assert set(response.json) == {"counts"}
    for entry in response.json["counts"].values():
        assert set(entry) == {"count", "description"} and type(entry["count"]) is int
        assert entry["description"] and "Synthetic" not in entry["description"]
    return {key: value["count"] for key, value in response.json["counts"].items()}


expected = {"airspace": 0, "applications": 2, "reviews": 102, "transfers": 1, "hoppie": 2, "exceptions": 0,
            "mx": 1, "reports": 2, "complaints": 1}
assert counts(owner) == expected, counts(owner)
observer = sign_in("PAC0002")
assert counts(observer) == {**expected, "hoppie": 1}
assert observer.post("/api/staff/applications/1", json={"action": "reject"}).status_code == 403
assert counts(sign_in("PAC0003")) == {}
pilot = sign_in("PAC0004")
assert pilot.get(ROUTE).status_code == 403
fleet = sign_in("PAC0005")
assert counts(fleet) == {"mx": 1}, counts(fleet)
assert A.app.test_client().get(ROUTE).status_code == 401
assert owner.get(ROUTE, headers={"Sec-Fetch-Site": "cross-site", "Origin": "https://other.invalid"}).status_code == 403
with closing(A.db()) as con, con:
    con.execute("DELETE FROM roles WHERE pilot_id='PAC0005'")
assert fleet.get(ROUTE).status_code == 403

assert owner.post("/api/staff/applications/1", json={"action": "reject", "email_it": False}).status_code == 200
assert owner.post("/api/staff/problem-reports/1", headers={"X-PAC-Report": "1"},
                  json={"status": "Fixed"}).status_code == 200
assert counts(owner) == {**expected, "applications": 1, "reports": 1}
settings = A.settings()
A.save_json(A.SETTINGS_PATH, {**settings, "activity_rule_on": True, "acmi_enabled": True})
assert counts(owner)["activity"] == 1
assert sum(row["state"] == "overdue" for row in activity.sweep(apply_changes=False)) == 1
assert counts(owner)["acmi"] == 0
assert counts(observer)["activity"] == 1 and "acmi" not in counts(observer)
print("ok  Staff notification states, authorization, feature gates, and live workflow updates")
