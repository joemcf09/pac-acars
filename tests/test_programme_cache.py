"""Programme cache, Staff Observer authorization, and page timing on a synthetic logbook."""
from contextlib import closing
import io
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from time import perf_counter
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
URL = "/api/staff/programmes"
PASSWORD = "Synthetic-Programme-Cache-123"
TERMS = dict(name="Cache fixture", description="A short synthetic run.", bonus=0,
             legs=["KCVG","KMIA","KCVG"], aircraft=["B738F"])


def exercise(app, scratch):
    import auth
    import company
    import va

    staff, observer, pilot, guest = (app.app.test_client() for _ in range(4))
    assert staff.post("/api/auth/setup", json={"password":PASSWORD}).status_code == 200
    for client, pid in ((observer, "PAC0002"), (pilot, "PAC0003")):
        with closing(app.db()) as con, con:
            con.execute("INSERT INTO pilots(id,name,status) VALUES(?,?,'Active')",(pid,pid))
            if client is observer:
                company.assign(con, pid, "staff_observer")
        auth._set_password(pid,PASSWORD)
        assert client.post("/api/auth/login",json={"pilot_id":pid,"password":PASSWORD}).status_code == 200

    token = staff.get(URL).json["csrf"]

    def command(action, expected=None, **fields):
        return staff.post(URL,json=dict(action=action,id="CCH",expected=expected,**fields),
                          headers={"X-Programme-CSRF":token})

    assert pilot.get(URL).status_code == 403
    read = observer.get(URL)
    assert read.status_code == 200 and set(read.json) == {"programmes"}
    assert read.headers["Cache-Control"] == "private, no-store"
    for action in ("create","duplicate","save","preview","publish","retire","restore","delete"):
        response = observer.post(URL,json={"id":"ATW","action":action},
                                 headers={"X-Programme-CSRF":token})
        assert response.status_code == 403, (action,response.json)

    trace = []
    original = va.C["db"]

    def traced_db():
        con = original()
        con.set_trace_callback(trace.append)
        return con

    def request(client, path):
        start = perf_counter()
        response = client.get(path)
        assert response.status_code == 200, response.get_data(as_text=True)[:200]
        return response, (perf_counter()-start)*1000

    def counts():
        scalar = sum("SELECT generation FROM operational_programme_cache" in sql for sql in trace)
        full = sum("p.reserved_series,r.revision" in sql for sql in trace)
        return scalar, full

    with patch.dict(va.C, {"db":traced_db}), patch.object(va, "_programme_cache", None), \
            patch.object(va, "_build_programme_snapshot", wraps=va._build_programme_snapshot) as builds, \
            patch.object(va, "build_tour_legs", wraps=va.build_tour_legs) as tours, \
            patch.object(va, "build_rotation_legs", wraps=va.build_rotation_legs) as rotations:
        _, home_cold = request(guest,"/")
        _, home_warm = request(guest,"/")
        _, home_api_cold = request(guest,"/api/va/home")
        _, home_api_warm = request(guest,"/api/va/home")
        assert builds.call_count == 0 and counts() == (0,0)
        with patch.object(app,"scheduled_context",side_effect=AssertionError("guest scheduled cargo work")):
            _, guest_cold = request(guest,"/api/bootstrap")
            _, guest_warm = request(guest,"/api/bootstrap")
        original_snapshot = va._programme_cache
        _, signed_cold = request(observer,"/api/bootstrap")
        _, signed_warm = request(observer,"/api/bootstrap")
        assert observer.get("/api/auth/me").json["pilot"]["staff_observer"]
        assert counts() == (4,1), counts()
        assert va._programme_cache is original_snapshot
        assert builds.call_count == tours.call_count == rotations.call_count == 1
        print(f"Homepage HTML cold/warm {home_cold:.1f}/{home_warm:.1f} ms, home API {home_api_cold:.1f}/{home_api_warm:.1f} ms, both zero catalogue queries")
        print(f"Bootstrap guest cold/warm {guest_cold:.1f}/{guest_warm:.1f} ms, signed-in first/repeat {signed_cold:.1f}/{signed_warm:.1f} ms")
        print("Four bootstrap requests: 4 scalar reads, 1 catalogue query, 1 tour build, 1 rotation build, no catalogue hashing")

        with closing(app.db()) as con, con:
            company.unassign(con,"PAC0002","staff_observer")
        assert observer.get(URL).status_code == 403
        assert observer.get("/api/bootstrap").headers.get("X-PAC-Cache") != "hit"
        assert not observer.get("/api/auth/me").json["pilot"]["staff_observer"]
        assert builds.call_count == 1

        # Drafts and rolled back writes leave the currently built snapshot alone.
        assert command("create", kind="tour", series=8400, terms=TERMS).status_code == 200
        assert command("publish",1,terms={**TERMS,"name":""}).status_code == 400
        assert va.programme_snapshot() is original_snapshot
        archive = app.full_backup_zip(scratch/"cache-before.zip").read_bytes()

        # Publish through the actual API in a second Python process sharing SQLite.
        code = """
import app
c = app.app.test_client()
assert c.post('/api/auth/login',json={'pilot_id':'PAC0001','password':sys.argv[1]}).status_code == 200
path = '/api/staff/programmes'
data = c.get(path).json
row = next(row for row in data['programmes'] if row['id']=='CCH')
terms = {k:row[k] for k in ('name','description','bonus','legs','aircraft')}
r = c.post(path,json={'action':'publish','id':'CCH','expected':1,'terms':terms},
           headers={'X-Programme-CSRF':data['csrf']})
assert r.status_code == 200, r.json
"""
        subprocess.run([sys.executable,"-c","import sys\n"+code,PASSWORD],cwd=ROOT,check=True,timeout=30)
        assert any(t["id"]=="CCH" for t in guest.get("/api/bootstrap").json["tours"])
        assert builds.call_count == 2
        assert command("save",2,terms={**TERMS,"name":"Revised fixture"}).status_code == 200
        assert command("publish",3,terms={**TERMS,"name":"Revised fixture"}).status_code == 200
        assert va.programme_snapshot().legs["PAC8401"]["programme_revision"] == 4
        assert builds.call_count == 3

        with closing(app.db()) as con, con:
            # Trigger fires inside this transaction, so rollback must undo it.
            con.execute("UPDATE operational_programme SET current_revision=1 WHERE id='CCH'")
            con.rollback()
        assert va.programme_snapshot().legs["PAC8401"]["programme_revision"] == 4 and builds.call_count == 3

        assert command("retire",4).status_code == 200
        assert not any(t["id"]=="CCH" for t in guest.get("/api/bootstrap").json["tours"])
        assert command("restore",5,terms=TERMS).status_code == 200
        assert "PAC8401" in va.programme_snapshot().legs and builds.call_count == 5
        # Simulate another worker changing the fleet file.
        app.save_json(app.FLEET_CUSTOM_PATH, {"B738F":{"retired":True}})
        assert "PAC8401" not in va.programme_snapshot().legs and builds.call_count == 6
        app.save_json(app.FLEET_CUSTOM_PATH, {})
        assert "PAC8401" in va.programme_snapshot().legs and builds.call_count == 7

        restored = staff.post("/api/staff/backup/restore",data={"backup":(io.BytesIO(archive),"cache-before.zip")})
        assert restored.status_code == 200, restored.json
        assert "PAC8401" not in va.programme_snapshot().legs and builds.call_count == 8
        assert va.programme_snapshot() is va.programme_snapshot() and builds.call_count == 8
        assert all(row["id"]!="CCH" for row in va.programme_snapshot().tours)
    print("Observer revocation, transactional cache invalidation, cross-process publication, fleet changes and backup replacement passed.")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        scratch = Path(directory)
        data = scratch / "data"
        data.mkdir()
        os.environ.update(PAC_DATA_DIR=str(data), PAC_STAGING="1")
        shutil.copy2(ROOT/"data/runways.json", data)
        import app
        exercise(app, scratch)
