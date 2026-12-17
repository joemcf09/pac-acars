"""Persistent tour/rotation migration, lifecycle and staff boundary."""
from contextlib import closing
import json, os, shutil, sys, tempfile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

def run(app):
    import auth, va
    staff=app.app.test_client(); assert staff.post('/api/auth/setup',json={'password':'Programme-Test-123'}).status_code==200
    with closing(app.db()) as con, con: con.execute("INSERT INTO pilots(id,name,status) VALUES('PAC0098','Fixture pilot','Active')")
    auth._set_password('PAC0098','Programme-Test-123')
    pilot=app.app.test_client(); assert pilot.post('/api/auth/login',json={'pilot_id':'PAC0098','password':'Programme-Test-123'}).status_code==200
    assert pilot.get('/api/staff/programmes').status_code==403
    listing=staff.get('/api/staff/programmes'); assert listing.status_code==200 and listing.headers['Cache-Control']=='private, no-store'
    rows=listing.json['programmes']; assert len([p for p in rows if p['kind']=='tour'])==4 and len([p for p in rows if p['kind']=='rotation'])==18
    assert {p['id'] for p in rows if p['kind']=='tour'}=={p['id'] for p in va.TOURS}
    assert {p['id'] for p in rows if p['kind']=='rotation'}=={p['id'] for p in va.ROTATIONS}
    legacy_tours={x['id']:x for x in va.TOURS}; legacy_rotations={x['id']:x for x in va.ROTATIONS}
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
        from programme_catalogue import migrate, catalogue
        migrate(con); con.commit(); assert len(catalogue(con,True))==22
    after=(va.tour_progress('PAC0001')['ATW'],va.rotation_progress('PAC0001')['R1'])
    assert before==after and before[0]['completed']==1 and before[1]['laps']==1
    csrf=listing.json['csrf']; url='/api/staff/programmes'
    def command(**body): return staff.post(url,json=body,headers={'X-Programme-CSRF':csrf})
    terms={'name':'Fixture circuit','description':'Test route','bonus':100,'legs':['KCVG','KMIA','KCVG'],'aircraft':['B738F']}
    assert command(action='create',id='TST',kind='tour',series=9800,position=100,terms=terms).status_code==200
    assert 'TST' not in {p['id'] for p in va.TOURS}
    assert pilot.get('/api/bootstrap').status_code==200
    assert command(action='publish',id='TST',expected=1,position=100,terms=terms).status_code==200
    assert 'TST' in {p['id'] for p in va.TOURS} and 'PAC9801' in va.TOUR_LEGS
    assert command(action='publish',id='TST',expected=1,position=100,terms=terms).status_code==409
    with closing(app.db()) as con, con:
        con.execute("INSERT INTO pireps(pilot_id,filed_at,demo,review_status,mission_id,category,status) VALUES('PAC0098',1,0,'Accepted','PAC9801','Tour','Delivered')")
    changed={**terms,'legs':['KCVG','KSEA','KCVG']}
    assert command(action='save',id='TST',expected=2,position=100,terms=changed).status_code==400
    descriptive={**terms,'description':'Updated without changing the permanent route.'}
    assert command(action='save',id='TST',expected=2,position=100,terms=descriptive).status_code==200
    assert next(p for p in va.TOURS if p['id']=='TST')['description']==terms['description']
    assert command(action='publish',id='TST',expected=3,position=100,terms=descriptive).status_code==200
    assert next(p for p in va.TOURS if p['id']=='TST')['description']==descriptive['description']
    assert va.TOUR_LEGS['PAC9801']['programme_revision']==4
    assert command(action='retire',id='TST',expected=4,position=100,terms=descriptive).status_code==200
    assert 'TST' not in {p['id'] for p in va.TOURS}
    with closing(app.db()) as con: assert con.execute("SELECT count(*) FROM operational_programme_revision WHERE programme_id='TST'").fetchone()[0]==5
    assert command(action='restore',id='TST',expected=5,position=100,terms=descriptive).status_code==200
    assert 'TST' in {p['id'] for p in va.TOURS}
    collision={**terms,'legs':['KCVG','KMIA','KCVG']}
    assert command(action='create',id='COL',kind='tour',series=9100,position=102,terms=collision).status_code==200
    blocked=command(action='publish',id='COL',expected=1,position=102,terms=collision)
    assert blocked.status_code==400 and 'PAC9101' in blocked.json['error']
    source=next(p for p in rows if p['id']=='ATW')
    duplicate_terms={k:source[k] for k in ('name','description','bonus','legs','aircraft')}
    assert command(action='duplicate',id='DUP',source='ATW',kind='tour',series=9600,position=103,terms=duplicate_terms).status_code==200
    assert command(action='publish',id='DUP',expected=1,position=103,terms=duplicate_terms).status_code==200
    assert 'DUP' in {p['id'] for p in va.TOURS} and 'PAC9601' in va.TOUR_LEGS
    rotation={'name':'Fixture loop','description':'Test route','bonus':100,'legs':['KCVG','KMIA','KCVG'],'types':['B738F'],'cargo':['outbound','return']}
    assert command(action='create',id='DRF',kind='rotation',series=9850,position=101,terms=rotation).status_code==200
    assert command(action='delete',id='DRF',expected=1).status_code==200
    print('ok migration seeds all 22 programmes once; staff boundary, draft visibility, immediate publish, stale edit, history guard and retirement')

if __name__=='__main__':
    with tempfile.TemporaryDirectory() as data:
        os.environ.update(PAC_DATA_DIR=data,PAC_STAGING='1')
        shutil.copy2(ROOT/'data/runways.json',data)
        import app
        run(app)
