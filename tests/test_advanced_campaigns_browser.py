"""Exercise Staff campaign configuration, historical analytics and pilot progress in Chromium."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from threading import Thread
import time

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

ROOT = Path(__file__).resolve().parents[1]
if len(sys.argv) == 1:
    with tempfile.TemporaryDirectory(prefix='pac-campaign-chromium-') as data:
        shutil.copy2(ROOT / 'data/runways.json', data)
        sys.exit(subprocess.run([sys.executable, __file__, '--isolated'], cwd=ROOT,
                                env=dict(os.environ, PAC_DATA_DIR=data, PAC_STAGING='1')).returncode)
sys.path.insert(0, str(ROOT))

import app as A
import auth
import company
import weather

PASSWORD = 'Synthetic-Campaign-Chromium'
URL = '/api/staff/cargo-campaigns'
TITLE = 'Alaska airlift'
weather.metars = lambda *_args, **_kwargs: {}
admin = A.app.test_client()
assert admin.post('/api/auth/setup', json={'password':PASSWORD}).status_code == 200
today = datetime.now(timezone.utc).date()
with closing(A.db()) as con, con:
    con.execute("INSERT INTO pilots (id,name,status,checkride) VALUES ('PAC0002','Fixture Pilot','Active','Passed')")
    con.execute("INSERT INTO pilots (id,name,status) VALUES ('PAC0003','Fixture Observer','Active')")
    company.assign(con,'PAC0003','staff_observer')
auth._set_password('PAC0002', PASSWORD)
auth._set_password('PAC0003', PASSWORD)
simple = admin.post(URL,json={'title':'Basic airlift','start_date':today.isoformat(),'end_date':today.isoformat(),
                              'target_lbs':50000,'destinations':['PANC']}).json['id']
assert admin.post(f'{URL}/{simple}',json={'action':'publish'}).status_code == 200
server = make_server('127.0.0.1',0,A.app,threaded=True)
Thread(target=server.serve_forever,daemon=True).start()
base = f'http://127.0.0.1:{server.server_port}'
expect.set_options(timeout=20000)


def session(browser, who, width=1440):
    context = browser.new_context(base_url=base,viewport={'width':width,'height':900})
    context.add_init_script("localStorage.setItem('pac-consent','1')")
    context.route('**/*',lambda route:route.continue_() if route.request.url.startswith(base) else route.abort())
    assert context.request.post('/api/auth/login',data={'pilot_id':who,'password':PASSWORD}).ok
    page = context.new_page()
    page.on('dialog', lambda dialog: dialog.accept())
    return context,page


try:
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        staff,page = session(browser,'PAC0001')
        errors = []
        page.on('pageerror',lambda error: errors.append(str(error)))
        page.goto('/#staff/campaigns')
        page.get_by_text('Create a campaign',exact=True).click()
        create = page.locator('form[data-campaign-form=""]')
        create.get_by_label('Campaign title').fill(TITLE)
        create.get_by_label('Description',exact=True).fill('Deliver cargo to both Alaska stations.')
        create.get_by_label('Last day (UTC, inclusive)').fill((today+timedelta(days=2)).isoformat())
        create.get_by_label('Origin ICAOs').fill('ksea, kpdx')
        create.get_by_label('Destination ICAOs').fill('PANC, PAFA')
        create.get_by_text('Aircraft and operation restrictions',exact=True).click()
        create.get_by_role('checkbox',name='B737 (',exact=False).check()
        create.get_by_role('checkbox',name='Scheduled',exact=True).check()
        create.get_by_label('Minimum flight cargo (lb)').fill('10000')
        create.get_by_label('Minimum flight distance (nm)').fill('100')
        create.get_by_label('Require recognized flight revenue').check()
        create.get_by_label('Base cargo objective (lb)').fill('60000')
        create.get_by_label('Base bonus per eligible pilot ($)').fill('125')
        create.get_by_label('Minimum deliveries per pilot').fill('2')
        create.get_by_label('Minimum cargo per pilot (lb)').fill('50000')
        create.get_by_text('Add destination objective',exact=True).click()
        airport = create.locator('[data-campaign-rows=airport] [data-campaign-row]')
        airport.get_by_label('Airport ICAO').fill('KSEA')
        airport.get_by_label('Destination objective (lb)').fill('20000')
        create.get_by_text('Add stretch objective',exact=True).click()
        create.get_by_label('Tier name').fill('Second wave')
        create.get_by_label('Cumulative cargo (lb)').fill('75000')
        create.get_by_label('Additional bonus ($)').fill('30')
        create.get_by_role('button',name='Save private draft').click()
        expect(create.get_by_role('status')).to_contain_text('eligible destination')
        airport.get_by_label('Airport ICAO').fill('PANC')
        create.get_by_text('Add destination objective',exact=True).click()
        airport.last.get_by_label('Airport ICAO').fill('PAFA')
        airport.last.get_by_label('Destination objective (lb)').fill('10000')
        create.get_by_role('button',name='Save private draft').click()

        card = page.locator('.cargo-campaign').filter(has_text=TITLE)
        expect(card).to_contain_text('Second wave')
        cid = int(card.locator('[data-campaign-action=publish]').get_attribute('data-campaign-id'))
        page.locator(f'[data-launch-date="{cid}"]').fill((today+timedelta(days=1)).isoformat())
        card.get_by_role('button',name='Set auto-launch').click()
        expect(card.get_by_role('button',name='Cancel auto-launch')).to_be_visible()
        card.get_by_text('Edit draft',exact=True).click()
        card.get_by_label('Description',exact=True).fill('Northern cargo with a second wave.')
        card.get_by_role('button',name='Save changes').click()
        expect(card).to_contain_text('Northern cargo with a second wave.')
        expect(card.get_by_role('button',name='Cancel auto-launch')).to_be_visible()
        card.get_by_role('button',name='Publish now').click()
        expect(card).to_contain_text('Active · Objective in progress')
        expect(card.get_by_text('Edit draft',exact=True)).to_have_count(0)

        with closing(A.db()) as con, con:
            for arr, lbs in (('PANC',40000),('PAFA',40000)):
                con.execute("""INSERT INTO pireps(pilot_id,dep,arr,category,aircraft,filed_at,demo,status,review_status,
                    payload_lbs,distance_nm,revenue) VALUES('PAC0002','KSEA',?,'Scheduled','B738F',?,0,'Delivered',
                    'Accepted',?,1500,50)""",(arr,time.time(),lbs))
        page.reload()
        card.get_by_text('Analytics',exact=True).click()
        expect(card.get_by_role('img',name='Chart of daily and cumulative cargo and campaign targets')).to_be_visible()
        expect(card.get_by_role('table',name='Campaign contributors')).to_contain_text('Fixture Pilot')
        card.get_by_role('button',name='Sort by Pilot').click()
        expect(card.get_by_role('button',name='Sort by Pilot, currently descending')).to_be_visible()
        expect(card.get_by_role('table',name='Aircraft')).to_contain_text('B738F')
        assert card.locator('canvas').evaluate('(c) => c.getContext("2d").getImageData(0,0,c.width,c.height).data.some(x => x > 0)')

        pilot,mobile = session(browser,'PAC0002',390)
        mobile.goto('/#stats')
        mobile.get_by_role('button',name='Cargo Campaigns',exact=True).click()
        advanced = mobile.locator('.cargo-campaign').filter(has_text=TITLE)
        basic = mobile.locator('.cargo-campaign').filter(has_text='Basic airlift')
        expect(advanced).to_contain_text('Active · All objectives achieved')
        expect(advanced).to_contain_text('KPDX · KSEA')
        expect(advanced).to_contain_text('Qualified for rewards achieved at closure')
        expect(advanced).to_contain_text('2 of 2 deliveries')
        expect(advanced).to_contain_text('$155.00 per eligible pilot')
        expect(basic).to_contain_text('Base objective')
        expect(basic.get_by_text('Stretch objectives',exact=True)).to_have_count(0)
        assert advanced.bounding_box()['width'] <= 390
        assert pilot.request.get(f'{URL}/{cid}/analytics').status == 403

        card.get_by_role('button',name='Archive and stop credit').click()
        expect(card).to_contain_text('Closed · Successful')
        observer,narrow = session(browser,'PAC0003',390)
        narrow.goto('/#staff/campaigns')
        expect(narrow.get_by_text('Create a campaign',exact=True)).to_have_count(0)
        narrow.get_by_text('Historical comparison',exact=True).click()
        table = narrow.get_by_role('table',name='Historical campaign comparison')
        expect(table).to_contain_text('$155.00')
        table.get_by_role('button',name=TITLE).click()
        expect(narrow.locator('[data-history-report]')).to_contain_text('Settled bonuses')
        assert observer.request.post(f'{URL}/{cid}',data={'action':'archive'}).status == 403
        assert not errors, errors
        browser.close()
finally:
    server.shutdown()
print('ok  advanced campaign review, analytics, history, observer access and mobile pilot progress')
