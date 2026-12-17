"""Persistent tour/rotation migration, lifecycle and staff boundary."""
from contextlib import closing
import io
import json
import os
import shutil
import sqlite3
import sys
import tempfile
from threading import Event, Thread
from types import SimpleNamespace
from unittest.mock import patch
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

def run(app):
    import auth, va, programme_seed
    from programme_catalogue import catalogue, migrate
    staff=app.app.test_client(); assert staff.post('/api/auth/setup',json={'password':'Programme-Test-123'}).status_code==200
    with closing(app.db()) as con, con: con.execute("INSERT INTO pilots(id,name,status) VALUES('PAC0098','Fixture pilot','Active')")
    auth._set_password('PAC0098','Programme-Test-123')
    pilot=app.app.test_client(); assert pilot.post('/api/auth/login',json={'pilot_id':'PAC0098','password':'Programme-Test-123'}).status_code==200
    assert pilot.get('/api/staff/programmes').status_code==403
    listing=staff.get('/api/staff/programmes'); assert listing.status_code==200 and listing.headers['Cache-Control']=='private, no-store'
    rows=listing.json['programmes']; assert len([p for p in rows if p['kind']=='tour'])==4 and len([p for p in rows if p['kind']=='rotation'])==18
    assert {p['id'] for p in rows if p['kind']=='tour'}=={p['id'] for p in va.TOURS}
    assert {p['id'] for p in rows if p['kind']=='rotation'}=={p['id'] for p in va.ROTATIONS}
    legacy_tours={x['id']:x for x in programme_seed.tours()}; legacy_rotations={x['id']:x for x in programme_seed.rotations()}
    for p in rows:
        legacy=(legacy_tours if p['kind']=='tour' else legacy_rotations)[p['id']]
        fields=('id','name','description','bonus','series','legs','aircraft') if p['kind']=='tour' else ('id','name','description','bonus','series','legs','types','cargo')
        assert all(p[k]==legacy[k] for k in fields), (p['id'],fields)
    with closing(app.db()) as con, con:
        con.execute("INSERT INTO pireps(pilot_id,filed_at,demo,review_status,mission_id,category,status) VALUES('PAC0001',1,0,'Accepted','PAC9101','Tour','Delivered')")
        con.executemany("INSERT INTO pireps(pilot_id,filed_at,demo,review_status,mission_id,category,status) VALUES('PAC0001',?,0,'Accepted',?,'Rotation','Delivered')",
                        [(i+2,f'PAC{9001+i}') for i in range(4)])
    before=(va.tour_progress('PAC0001')['ATW'],va.rotation_progress('PAC0001')['R1'])
    with closing(app.db()) as con:
        migrate(con); con.commit(); assert len(catalogue(con,True))==22
    after=(va.tour_progress('PAC0001')['ATW'],va.rotation_progress('PAC0001')['R1'])
    assert before==after and before[0]['completed']==1 and before[1]['laps']==1
    csrf=listing.json['csrf']; url='/api/staff/programmes'
    def command(**body): return staff.post(url,json=body,headers={'X-Programme-CSRF':csrf})
    terms={'name':'Fixture circuit','description':'Test route','bonus':0,'legs':['KCVG','KMIA','KCVG'],'aircraft':['B738F']}
    assert command(action='create',id='TST',kind='tour',series=8100,position=100,terms=terms).status_code==200
    assert 'TST' not in {p['id'] for p in va.TOURS}
    assert pilot.get('/api/bootstrap').status_code==200
    for series, mission_id in ((9409, "PAC9410"), (9599, "PAC9600"), (8799, "PAC8800")):
        blocked = command(action="preview", id="TST", kind="tour", series=series, terms=terms)
        assert blocked.status_code == 400 and mission_id in blocked.json["error"], blocked.json
    with closing(app.db()) as con, con:
        con.execute("INSERT INTO pireps(pilot_id,mission_id,category) VALUES('PAC0098','PAC8102','Cargo')")
    assert command(action='publish',id='TST',expected=1,position=100,terms=terms).status_code==400
    with closing(app.db()) as con, con:
        con.execute("DELETE FROM pireps WHERE mission_id='PAC8102'")
    assert command(action='publish',id='TST',expected=1,position=100,terms=terms).status_code==200
    with closing(app.db()) as con:
        class CollisionRandom:
            numbers = iter([8101, 8102, 8103])
            def randint(self, *_):
                return next(self.numbers)
        assert va._new_live_id(con, CollisionRandom()) == 'PAC8103'
    assert 'TST' in {p['id'] for p in va.TOURS} and 'PAC8101' in va.TOUR_LEGS
    assert command(action='publish',id='TST',expected=1,position=100,terms=terms).status_code==409
    with closing(app.db()) as con, con:
        con.execute("INSERT INTO pireps(pilot_id,filed_at,demo,review_status,mission_id,category,status) VALUES('PAC0098',1,0,'Accepted','PAC8101','Tour','Delivered')")
    with closing(app.db()) as con, con:
        con.execute("""INSERT INTO pireps(pilot_id,filed_at,demo,review_status,mission_id,category,status)
                       VALUES('PAC0098',2,0,'Accepted','PAC8102','Cargo','Delivered')""")
    assert va.tour_progress("PAC0098")["TST"]["next"] == "PAC8102"
    with closing(app.db()) as con, con:
        con.execute("DELETE FROM pireps WHERE mission_id='PAC8102'")
    assert staff.post("/api/settings", json={"enforce_pilot_location": False, "require_type_ratings": False,
                                             "enforce_airframes": False, "enforce_ranks": False}).status_code == 200
    booked = pilot.post("/api/booking", json={"mission_id":"PAC8102", "aircraft":"B738F", "programme_revision":2})
    assert booked.status_code == 200, booked.json
    assert booked.json["mission"]["programme_bonus"] == 0
    changed={**terms,'legs':['KCVG','KSEA','KCVG']}
    assert command(action='save',id='TST',expected=2,position=100,terms=changed).status_code==400
    descriptive={**terms,'description':'Updated without changing the permanent route.', 'bonus':175}
    assert command(action='save',id='TST',expected=2,position=100,terms=descriptive).status_code==200
    assert next(p for p in va.TOURS if p['id']=='TST')['description']==terms['description']
    assert command(action='publish',id='TST',expected=3,position=100,terms=descriptive).status_code==200
    assert next(p for p in va.TOURS if p['id']=='TST')['description']==descriptive['description']
    assert va.TOUR_LEGS['PAC8101']['programme_revision']==4
    assert command(action='retire',id='TST',expected=4,position=100,terms=descriptive).status_code==200
    assert 'TST' not in {p['id'] for p in va.TOURS}
    assert pilot.get("/api/bootstrap").json["booking"]["mission"]["programme_revision"] == 2
    with app.app.test_request_context():
        from flask import session
        session["pid"] = "PAC0098"
        result = {"points": 100, "score": 100, "status": "Delivered"}
        va.enrich_pirep(result, booked.json, SimpleNamespace(events=[]))
        assert result["bonuses"] == [["Tour complete: Fixture circuit", 0, "tour"]], result
    with closing(app.db()) as con: assert con.execute("SELECT count(*) FROM operational_programme_revision WHERE programme_id='TST'").fetchone()[0]==5
    assert command(action='restore',id='TST',expected=5,position=100,terms=descriptive).status_code==200
    assert 'TST' in {p['id'] for p in va.TOURS}
    collision={**terms,'legs':['KCVG','KMIA','KCVG']}
    assert command(action='create',id='COL',kind='tour',series=9100,position=102,terms=collision).status_code==200
    blocked=command(action='publish',id='COL',expected=1,position=102,terms=collision)
    assert blocked.status_code==400 and 'PAC9101' in blocked.json['error']
    source=next(p for p in rows if p['id']=='ATW')
    duplicate_terms={k:source[k] for k in ('name','description','bonus','legs','aircraft')}
    assert command(action='duplicate',id='DUP',source='ATW',expected=1,kind='tour',series=8200,position=103,terms=duplicate_terms).status_code==200
    assert command(action='publish',id='DUP',expected=1,position=103,terms=duplicate_terms).status_code==200
    assert 'DUP' in {p['id'] for p in va.TOURS} and 'PAC8201' in va.TOUR_LEGS
    rotation={'name':'Fixture loop','description':'Test route','bonus':100,'legs':['KCVG','KMIA','KCVG'],'types':['B738F'],'cargo':['outbound','return']}
    assert command(action='create',id='DRF',kind='rotation',series=8300,position=101,terms=rotation).status_code==200
    assert command(action='delete',id='DRF',expected=1).status_code==200
    for cargo in (["", "return"], [None, "return"], ["x"*251, "return"], ["only one"]):
        assert command(action="create", id="BAD", kind="rotation", series=8300,
                       terms={**rotation, "cargo":cargo}).status_code == 400
    assert command(action="create", id="BAD", kind="rotation", series=8300,
                   terms={**rotation, "legs":["KCVG","KMIA","KJFK"]}).status_code == 400
    assert command(action="create", id="RNEW", kind="rotation", series=8300, terms=rotation).status_code == 200
    preview = command(action="preview", id="RNEW", kind="rotation", series=8300, terms=rotation)
    assert preview.status_code == 200 and all(leg["aircraft"] == ["B738F"] for leg in preview.json["legs"])
    assert command(action="publish", id="RNEW", expected=1, terms=rotation).status_code == 200
    with closing(app.db()) as con, con:
        con.executemany("""INSERT INTO pireps(pilot_id,filed_at,demo,review_status,mission_id,category,status)
                           VALUES('PAC0001',?,0,'Accepted',?,'Rotation','Delivered')""",
                        [(20+i, mid) for i, mid in enumerate(("PAC8302","PAC8301","PAC8302","PAC8301","PAC8302"))])
    assert va.rotation_progress("PAC0001")["RNEW"]["laps"] == 2

    # The programme is retired in a different request after the offer was resolved.
    # A pinned request snapshot stays consistent, but the booking writer must reject it.
    reached, retired = Event(), Event()
    actual_commit = app.commit_booking
    outcome = []
    def pause_before_commit(*args, **kwargs):
        reached.set()
        assert retired.wait(timeout=10)
        return actual_commit(*args, **kwargs)

    worker = Thread(target=lambda: outcome.append(staff.post("/api/booking",
                    json={"mission_id":"PAC8201","aircraft":"B77F","programme_revision":2})))
    # Use an independently authenticated client for the concurrent retirement.
    manager = app.app.test_client()
    assert manager.post("/api/auth/login", json={"pilot_id":"PAC0001","password":"Programme-Test-123"}).status_code == 200
    manager_token = manager.get(url).json["csrf"]
    with patch.object(app, "commit_booking", side_effect=pause_before_commit):
        worker.start()
        try:
            assert reached.wait(timeout=10), outcome
            response = manager.post(url,json={"action":"retire","id":"DUP","expected":2},
                                    headers={"X-Programme-CSRF":manager_token})
            assert response.status_code == 200, response.json
        finally:
            retired.set()
            worker.join(timeout=10)
    assert len(outcome)==1 and outcome[0].status_code==409 and "changed while planning" in outcome[0].json["error"], outcome

    with closing(app.db()) as con, con:
        con.executemany("""INSERT INTO pireps(pilot_id,filed_at,demo,review_status,mission_id,category,status)
                           VALUES('PAC0001',?,0,'Accepted',?,'Tour','Delivered')""",
                        [(30+i, f"PAC{9102+i}") for i in range(4)])
    exercise_restore(app, staff, command, catalogue, legacy_tours)
    print("ok number reservation, revision race, booking bonus, retired awards, validation and staged restores")


def exercise_restore(app, staff, command, catalogue, legacy_tours):
    import va
    def restore(archive):
        response = staff.post("/api/staff/backup/restore", data={"backup":(io.BytesIO(archive), "backup.zip")})
        assert response.status_code == 200, response.json

    with tempfile.TemporaryDirectory() as scratch:
        scratch = Path(scratch)
        # Start from a real backup container and remove just the feature's schema
        # and synthetic programme flights to represent the pre-feature schema.
        import zipfile
        before = app.full_backup_zip(scratch / "before.zip")
        legacy_db = scratch / "logbook.db"
        with zipfile.ZipFile(before) as archive:
            legacy_db.write_bytes(archive.read("logbook.db"))
        with closing(sqlite3.connect(legacy_db)) as con, con:
            con.execute("DELETE FROM bookings")
            con.execute("DELETE FROM pireps WHERE mission_id LIKE 'PAC8%'")
            for table in ("leg","audit","revision","schema",""):
                con.execute("DROP TABLE operational_programme" + ("_" + table if table else ""))
            # A booking made before revisions existed still carries its original mission.
            mission = dict(va.TOUR_LEGS["PAC9101"])
            for key in ("programme_revision", "programme_bonus", "programme_name", "programme_state"):
                mission.pop(key)
            con.execute("INSERT INTO bookings(pilot_id,data,requested_at) VALUES(?,?,?)",
                        ("PAC0001", json.dumps({"mission":mission,"aircraft":"B77F","requested_at":50}), 50))
        with zipfile.ZipFile(scratch/"legacy.zip","w") as archive:
            archive.write(legacy_db,"logbook.db")
            archive.writestr(app.BACKUP_MARK,"{}")

        # Retire with a type removed and forged retirement terms. Retirement
        # copies the published revision without revalidating its aircraft.
        aircraft = app.FLEET.pop("B77F")
        try:
            response = command(action="retire",id="ATW",expected=1,terms={"legs":[]})
            assert response.status_code == 200, response.json
        finally:
            app.FLEET["B77F"] = aircraft
        with closing(app.db()) as con:
            edited = catalogue(con)
        assert not any(row["id"]=="ATW" for row in va.TOURS)
        assert next(b for b in va.badges("PAC0001") if b["id"]=="tour_ATW")["earned"]
        assert staff.get("/api/va/career").status_code == 200
        edited_zip = app.full_backup_zip(scratch / "edited.zip").read_bytes()

        restore((scratch/"legacy.zip").read_bytes())
        with closing(app.db()) as con:
            seeded = catalogue(con)
            assert len(seeded) == 22 and all(row["revision"]==1 and row["state"]=="published" for row in seeded)
            assert next(row for row in seeded if row["id"]=="ATW")["description"] == legacy_tours["ATW"]["description"]
            booking = json.loads(con.execute("SELECT data FROM bookings WHERE pilot_id='PAC0001'").fetchone()[0])
        assert booking["mission"]["id"] == "PAC9101"
        assert va.programmes.booking_terms(app.db, booking["mission"], "tour")[1] == legacy_tours["ATW"]["bonus"]
        assert va.tour_progress("PAC0001")["ATW"]["completed"] == 5
        assert va.rotation_progress("PAC0001")["R1"]["laps"] == 1
        assert next(b for b in va.badges("PAC0001") if b["id"]=="tour_ATW")["earned"]

        restore(edited_zip)
        with closing(app.db()) as con:
            assert catalogue(con) == edited
            booking = json.loads(con.execute("SELECT data FROM bookings WHERE pilot_id='PAC0098'").fetchone()[0])
        assert booking["mission"]["id"] == "PAC8102" and booking["mission"]["programme_bonus"] == 0
        assert va.rotation_progress("PAC0001")["RNEW"]["laps"] == 2
        assert next(b for b in va.badges("PAC0001") if b["id"]=="tour_ATW")["earned"]

if __name__=='__main__':
    with tempfile.TemporaryDirectory() as data:
        os.environ.update(PAC_DATA_DIR=data,PAC_STAGING='1')
        shutil.copy2(ROOT/'data/runways.json',data)
        import app
        run(app)
