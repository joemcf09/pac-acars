"""Campaign compatibility, contribution rules, roles and atomic settlement."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
import logging
import sqlite3
import time
from unittest.mock import patch

from test_staff_schedules import PASSWORD, json_ok

URL = '/api/staff/cargo-campaigns'


def test_rules_and_settlement():
    import app as A
    import cargo_experience
    import cargo_programs as campaigns
    import company

    def client(pid):
        http = A.app.test_client()
        with http.session_transaction() as session:
            session['pid'] = pid
        return http

    admin = A.app.test_client()
    json_ok(admin.post('/api/auth/setup', json={'password': PASSWORD}))
    with closing(A.db()) as con, con:
        for pid in ('PAC0006', 'PAC0007', 'PAC0008', 'PAC0009', 'PAC0010'):
            con.execute("""INSERT INTO pilots(id,name,password_hash,status)
                SELECT ?,?,password_hash,'Active' FROM pilots WHERE id='PAC0001'""", (pid,pid))
        company.assign(con, 'PAC0009', 'staff_observer')
        company.assign(con, 'PAC0010', 'dir_ops')
    pilot = client('PAC0006')
    observer = client('PAC0009')
    delegated = client('PAC0010')
    anon = A.app.test_client()
    start = datetime.now(timezone.utc).replace(hour=0,minute=0,second=0,microsecond=0) - timedelta(days=1)
    now = time.time()
    settings = {
        'title':'Northern destinations', 'start_date':start.date().isoformat(), 'end_date':(start + timedelta(days=2)).date().isoformat(),
        'target_lbs':100000, 'baseline_lbs':10000, 'reward_cash':1000.25, 'destinations':['panc',' PAFA ','PABR'],
        'rules':{
            'origins':[' ksea ', 'KPDX'], 'families':['B737'], 'operations':['Scheduled'], 'revenue_only':True,
            'min_distance_nm':300, 'min_cargo_lbs':10000, 'min_deliveries':2, 'min_participant_lbs':40000,
            'airport_targets':[{'airport':'panc','target_lbs':25000},{'airport':'pafa','target_lbs':25000}],
            'tiers':[{'name':'Stretch one','target_lbs':150000,'reward_cash':250},
                     {'name':'Stretch two','target_lbs':190000,'reward_cash':400}],
        }
    }
    for invalid in (
        {'origins':['LALA']},{'aircraft':['DOESNOTEXIST']},{'families':['Missing']},{'operations':['Otto']},
        {'revenue_only':1},{'min_cargo_lbs':-1},{'min_distance_nm':1.1},{'min_deliveries':True},
        {'airport_targets':[{'airport':'PHNL','target_lbs':1}]},
        {'airport_targets':[{'airport':'PANC','target_lbs':0}]},
        {'airport_targets':[{'airport':'PANC','target_lbs':100001}]},
        {'airport_targets':[{'airport':'panc','target_lbs':1},{'airport':'PANC','target_lbs':2}]},
        {'tiers':[{'name':'Same','target_lbs':120000},{'name':'same','target_lbs':130000}]},
        {'tiers':[{'name':'Near','target_lbs':120000},{'name':'Far','target_lbs':110000}]},
        {'tiers':[{'name':'Negative','target_lbs':120000,'reward_cash':-1}]},
        {'tiers':[{'name':str(n),'target_lbs':120000 + n} for n in range(6)]}
    ):
        json_ok(admin.post(URL,json=dict(settings,rules={**settings['rules'],**invalid})),400)
    for bad in (-1, 1.001, '100', True):
        json_ok(admin.post(URL,json=dict(settings,reward_cash=bad)),400)
    json_ok(admin.post(URL,json=dict(settings,end_date='2000-01-01')),400)
    cid = json_ok(delegated.post(URL,json=settings),201)['id']
    path = f'{URL}/{cid}'
    report = path + '/analytics'
    assert not json_ok(pilot.get('/api/pilot/cargo-campaigns'))['campaigns']
    for unprivileged, code in ((anon,401),(pilot,403),(observer,403)):
        assert unprivileged.post(URL,json=settings).status_code == code
        for action in ('edit','extras','schedule','unschedule','publish','archive'):
            assert unprivileged.post(path,json={'action':action}).status_code == code
    for read in (URL,report,URL+'/history'):
        for who in (admin,delegated,observer):
            assert who.get(read).status_code == 200
        assert pilot.get(read).status_code == 403 and anon.get(read).status_code == 401
    assert admin.get(report+'?sort=unknown').status_code == 400
    assert admin.get(URL+'/99999999999999999999999/analytics').status_code == 404

    json_ok(admin.post(path,json={'action':'schedule','launch_date':settings['end_date']}))
    json_ok(delegated.post(path,json={**settings,'action':'edit','description':'Carry freight to Alaska'}))
    with closing(A.db()) as con:
        row = con.execute('SELECT * FROM cargo_campaigns WHERE id=?',(cid,)).fetchone()
        assert row['launch_at'] == row['ends'] - 86400 and row['state'] == 'draft'
    json_ok(admin.post(path,json={'action':'publish'}))
    for action in ('edit','extras','schedule','unschedule','publish'):
        assert admin.post(path,json={'action':action}).status_code == 409

    def other(title, **overrides):
        item = json_ok(admin.post(URL,json={**settings,'title':title,**overrides}),201)['id']
        json_ok(admin.post(f'{URL}/{item}',json={'action':'publish'}))
        return item

    overlap = other('Another lift',rules={},reward_cash=0)
    acmi = other('ACMI only',rules={'operations':['ACMI']},reward_cash=0)
    shorter = other('Early closure',rules=dict(settings['rules'], tiers=settings['rules']['tiers']),
                    reward_cash=10)

    def flight(con, **fields):
        row = dict(pilot_id='PAC0006', dep='KSEA',arr='PABR',category='Scheduled',aircraft='B738F',
                   filed_at=start.timestamp(), demo=0, status='Delivered', review_status='Accepted',
                   payload_lbs=95000,distance_nm=300,revenue=200,detail='{}')
        row.update(fields)
        cols = ','.join(row)
        marks = ','.join('?' for _ in row)
        return con.execute(f'INSERT OR IGNORE INTO pireps({cols}) VALUES ({marks})',tuple(row.values()))

    with closing(A.db()) as con, con:
        original = flight(con, booking_key='sample-booking').lastrowid
        assert flight(con, booking_key='sample-booking').rowcount == 0
        for fields in (
            {'dep':'KMIA'}, {'arr':'KCVG'}, {'aircraft':'B77F'}, {'category':'Charter'},
            {'distance_nm':299}, {'distance_nm':None}, {'revenue':0}, {'payload_lbs':9999},
            {'filed_at':start.timestamp()-1}, {'filed_at':row['ends']},
            {'status':'Failed'}, {'review_status':'Pending'}, {'demo':1}, {'planned_arr':'PAFA'},
        ):
            flight(con, **fields)
        acmi_report = flight(con, detail=json.dumps({'soc':{'contract_id':'synthetic'}})).lastrowid
        receipt = cargo_experience.receipt(con, original, 'PAC0006')
        assert {c['id'] for c in receipt['campaigns']} == {cid, overlap, shorter}
        receipt = cargo_experience.receipt(con, acmi_report, 'PAC0006')
        assert {c['id'] for c in receipt['campaigns']} == {overlap,acmi}

    def view(who=pilot):
        result = json_ok(who.get('/api/pilot/cargo-campaigns'))
        return next(c for c in result['campaigns'] if c['id'] == cid)

    result = view()
    assert result['destinations'] == ['PABR','PAFA','PANC'] and result['rules']['origins'] == ['KPDX','KSEA']
    assert result['cargo_lbs'] == 105000 and result['flown_lbs'] == 95000
    assert result['flights'] == 1 and not result['goal_met'] and result['next_lbs'] == 50000
    assert not result['personal_eligible'] and not result['contributor_badge']
    assert 'liability' not in result and 'eligible_count' not in result

    with closing(A.db()) as con, con:
        # Each objective minimum is achieved. A larger base still holds success back.
        flight(con, pilot_id='PAC0007', dep='KPDX', arr='PAFA', payload_lbs=30000)
        flight(con, pilot_id='PAC0007', arr='PANC', payload_lbs=30000)
        larger = dict(con.execute('SELECT * FROM cargo_campaigns WHERE id=?',(cid,)).fetchone(), target_lbs=200000)
        source = campaigns.progress.credit_query(larger)
        overview = campaigns.progress.progress(con,larger,source,campaigns.progress.contributors(con,source))
        assert all(a['achieved'] for a in overview['airports']) and not overview['goal_met']
    result = view()
    assert result['goal_met'] and result['tiers'][0]['achieved'] and not result['tiers'][1]['achieved']
    assert result['state_detail'] == 'Active · Stretch objective achieved'
    assert not result['contributor_badge']
    snap = json_ok(observer.get(report+'?sort=name&order=asc'))
    assert snap['summary']['eligible_count'] == 1
    assert snap['summary']['liability'] == dict(base=1000.25,stretch=250,earned=1250.25,maximum=1650.25)
    assert snap['daily'] == [{'label':start.date().isoformat(),'flights':3,'cargo_lbs':155000}]
    assert snap['aircraft'] == [{'label':'B738F','flights':3,'cargo_lbs':155000}]
    assert [p['eligible'] for p in snap['contributors']] == [False, True]

    json_ok(delegated.post(f'{URL}/{shorter}',json={'action':'archive'}))
    early = json_ok(admin.get(f'{URL}/{shorter}/analytics'))
    assert early['settled'] and early['summary']['liability']['earned'] == 260
    with closing(A.db()) as con, con:
        flight(con, pilot_id='PAC0008', payload_lbs=20000)
        flight(con, payload_lbs=15000)
        assert not cargo_experience.awards(con, 'PAC0007') or all(x['id'] != cid for x in cargo_experience.awards(con, 'PAC0007'))

    writer = A.va.add_tx
    def failing_write(pid, *args):
        writer(pid, *args)
        if pid == 'PAC0007':
            raise sqlite3.OperationalError('synthetic interrupted closure')

    with patch.object(A.va,'add_tx',failing_write):
        json_ok(admin.post(path,json={'action':'archive'}),503)
    with closing(A.db()) as con:
        assert con.execute('SELECT state FROM cargo_campaigns WHERE id=?',(cid,)).fetchone()[0] == 'published'
        assert con.execute('SELECT COUNT(*) FROM cargo_campaign_deliveries WHERE campaign_id=?',(cid,)).fetchone()[0] == 0
        assert con.execute("SELECT COUNT(*) FROM wallet WHERE kind='campaign'").fetchone()[0] == 1

    assert view()['state_detail'] == 'Active · All objectives achieved'
    with ThreadPoolExecutor(2) as workers:
        assert list(workers.map(lambda _: client('PAC0001').post(path,json={'action':'archive'}).status_code,range(2))) == [200,200]
    result = view()
    assert result['state_detail'] == 'Closed · Successful' and result['contributor_badge'] and result['earned_cash'] == 1650.25
    with closing(A.db()) as con, con:
        paid = con.execute("SELECT pilot_id,amount FROM wallet WHERE description LIKE ? ORDER BY pilot_id",(f'%campaign #{cid})',)).fetchall()
        assert [tuple(p) for p in paid] == [('PAC0006',1650.25),('PAC0007',1650.25)]
        assert len([a for a in cargo_experience.awards(con,'PAC0007') if a['id']==cid]) == 1
        assert all(a['id']!=cid for a in cargo_experience.awards(con,'PAC0008'))
        con.execute("UPDATE pireps SET review_status='Rejected' WHERE id=?",(original,))
        receipt = cargo_experience.receipt(con,original,'PAC0006')
        assert any(c['id']==cid for c in receipt['campaigns'])
        assert any(a['id']==cid for a in receipt['awards'])
    assert view()['cargo_lbs'] == 200000
    past = json_ok(observer.get(URL+'/history'))['campaigns']
    final = next(c for c in past if c['id']==cid)
    assert (final['flown_lbs'],final['baseline_lbs'],final['cargo_lbs'],final['bonuses']) == (190000,10000,200000,3300.50)


def test_existing_legacy_records_survive_migration():
    import app as A
    import cargo_experience
    import cargo_programs as campaigns
    now = time.time()
    with closing(A.db()) as con, con:
        con.execute("""INSERT INTO cargo_campaigns(id,title,description,starts,ends,target_lbs,destinations,state,
            created_at,created_by,reward_cash,baseline_lbs,patch,launch_at,archived_at)
            VALUES(301,'Legacy closed','Archive',?,?,1000,'["PANC"]','archived',?,'PAC0001',50,500,
            '/static/patches/legacy.png',NULL,?)""",(now-7200,now-10,now-10000,now-10))
        con.execute("""INSERT INTO cargo_campaigns(id,title,description,starts,ends,target_lbs,destinations,state,
            created_at,created_by,reward_cash,baseline_lbs,patch,launch_at)
            VALUES(302,'Legacy draft','Existing draft',?,?,1000,'["PANC"]','draft',?,'PAC0001',90,60,
            '/static/patches/draft.png',?)""",(now+86400,now+172800,now,now+86400))
        con.execute("""INSERT INTO cargo_campaigns(id,title,description,starts,ends,target_lbs,destinations,state,
            created_at,created_by,reward_cash,baseline_lbs,archived_at)
            VALUES(303,'Legacy missing settlement','Archive',?,?,1000,'["PANC"]','archived',?,'PAC0001',90,500,?)""",
                    (now-7200,now-10,now-10000,now-10))
        con.execute("""INSERT INTO pireps(pilot_id,dep,arr,filed_at,payload_lbs,review_status,demo,status)
            VALUES('PAC0001','KSEA','PANC',?,800,'Accepted',0,'Delivered')""",(now-1000,))
        con.execute("INSERT INTO cargo_campaign_wrapups(campaign_id,at,cargo_lbs,flights,pilots,goal_met,paid) VALUES(301,?,1300,1,1,1,1)",(now,))
        A.va.add_tx('PAC0001','campaign',50,'Legacy closed: contributor reward',None,con)
        tables = ('cargo_campaigns','cargo_campaign_wrapups','pireps','wallet')
        before = [con.execute(f'SELECT * FROM {table}').fetchall() for table in tables]
        for _ in range(2):
            campaigns.migrate(con)
        assert before == [con.execute(f'SELECT * FROM {table}').fetchall() for table in tables]
        assert any(a['id']==301 and a['patch']=='/static/patches/legacy.png' for a in cargo_experience.awards(con,'PAC0001'))
    assert campaigns.maintain(A.db,A.va.add_tx,logging.getLogger(__name__),now)
    with closing(A.db()) as con:
        assert before == [con.execute(f'SELECT * FROM {table}').fetchall() for table in tables]
        comparison = {c['id']:c for c in campaigns.history(con,1)['campaigns']}
        assert comparison[301]['cargo_lbs'] == 1300 and comparison[301]['bonuses'] == 50
        assert comparison[303]['cargo_lbs'] is None and comparison[303]['bonuses'] is None
