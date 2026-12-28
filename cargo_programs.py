"""Cargo passport, campaign management and campaign closure."""
from contextlib import closing
from datetime import datetime, timezone, timedelta
import json
from pathlib import Path
import sqlite3
import time
from flask import jsonify, request

import campaign_progress as progress
from campaign_progress import QUALIFY

COLLECTIONS = (
    ('express_triangle', 'Express Triangle', 'Connect three PAC cargo gateways.', ('KCVG','KATL','KMIA')),
    ('great_lakes', 'Great Lakes Express', 'Deliver to four Great Lakes freight stations.', ('KORD','KDTW','KCLE','KBUF')),
    ('caribbean', 'Caribbean Supply Chain', 'Bring cargo to these island gateways.', ('MYNN','TJSJ','TNCM')),
    ('pacific', 'Pacific Freight Bridge', 'Connect the mainland, Alaska and Hawaii.', ('KLAX','PANC','PHNL')),
)

def migrate(con):
    con.execute('''CREATE TABLE IF NOT EXISTS cargo_campaigns (
        id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, description TEXT NOT NULL,
        starts REAL NOT NULL, ends REAL NOT NULL, target_lbs INTEGER NOT NULL,
        destinations TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'draft',
        created_at REAL NOT NULL, created_by TEXT NOT NULL, archived_at REAL)''')
    cols={r[1] for r in con.execute('PRAGMA table_info(cargo_campaigns)')}
    for col,typ in (('patch','TEXT'),('reward_cash','REAL DEFAULT 0'),('baseline_lbs','INTEGER DEFAULT 0'),('launch_at','REAL'),('rules','TEXT')):
        if col not in cols:con.execute(f'ALTER TABLE cargo_campaigns ADD COLUMN {col} {typ}')
    con.execute('''CREATE TABLE IF NOT EXISTS cargo_campaign_wrapups (campaign_id INTEGER PRIMARY KEY, at REAL NOT NULL,
        cargo_lbs REAL, flights INTEGER, pilots INTEGER, goal_met INTEGER, paid INTEGER DEFAULT 0)''')
    if 'summary' not in {r[1] for r in con.execute('PRAGMA table_info(cargo_campaign_wrapups)')}:
        con.execute('ALTER TABLE cargo_campaign_wrapups ADD COLUMN summary TEXT')
    con.execute("""CREATE TABLE IF NOT EXISTS cargo_campaign_deliveries (
        campaign_id INTEGER NOT NULL, id INTEGER NOT NULL, pilot_id TEXT NOT NULL, filed_at REAL NOT NULL,
        dep TEXT NOT NULL, arr TEXT NOT NULL, aircraft TEXT, payload_lbs REAL NOT NULL,
        PRIMARY KEY(campaign_id,id)) WITHOUT ROWID""")
    con.execute('CREATE INDEX IF NOT EXISTS idx_campaign_delivery_report ON cargo_campaign_deliveries(id)')
    con.execute('CREATE INDEX IF NOT EXISTS idx_campaign_deliveries_pilot ON cargo_campaign_deliveries(campaign_id,pilot_id)')
    con.execute('CREATE INDEX IF NOT EXISTS idx_cargo_pilot_reports ON pireps(pilot_id,review_status,demo,filed_at)')
    con.execute('CREATE INDEX IF NOT EXISTS idx_cargo_campaign_reports ON pireps(review_status,demo,filed_at,arr)')


def passport(con, airports, pid):
    # SQL aggregates the logbook once. Airport metadata is the existing site dataset.
    rows = con.execute(f'''WITH deliveries AS (
        SELECT id,arr,filed_at,payload_lbs,
        ROW_NUMBER() OVER(PARTITION BY arr ORDER BY filed_at,id) AS position
        FROM pireps WHERE pilot_id=? AND {QUALIFY})
        SELECT arr,COUNT(*) AS deliveries,SUM(payload_lbs) AS cargo_lbs,MIN(filed_at) AS first,
        MAX(CASE WHEN position=1 THEN id END) AS first_pirep
        FROM deliveries GROUP BY arr ORDER BY first,arr''', (pid,)).fetchall()
    stamps = []
    unknown = 0
    for r in rows:
        a = airports.get(r['arr'])
        if not a:
            unknown += r['deliveries']
            continue
        stamps.append(dict(icao=r['arr'], name=a.get('name',''), city=a.get('city',''),
                           country=a.get('country',''), continent=a.get('continent',''),
                           lat=a.get('lat'), lon=a.get('lon'), first=r['first'], first_pirep=r['first_pirep'],
                           deliveries=r['deliveries'], cargo_lbs=round(r['cargo_lbs'],2)))
    lookup = {s['icao']:s for s in stamps}
    collections = []
    for key,title,description,required in COLLECTIONS:
        have = [i for i in required if i in lookup]
        earned = len(have)==len(required)
        collections.append(dict(id=key,title=title,description=description,required=list(required),
                                stamped=have,earned=earned,
                                earned_at=max(lookup[i]['first'] for i in required) if earned else None))
    return dict(stamps=stamps,collections=collections,unknown_deliveries=unknown,
                totals=dict(airports=len(stamps),countries=len({s['country'] for s in stamps if s['country']}),
                            deliveries=sum(s['deliveries'] for s in stamps),cargo_lbs=round(sum(s['cargo_lbs'] for s in stamps),2)))


def month_summary(con, airports, pid, month):
    start=datetime.strptime(month,'%Y-%m').replace(tzinfo=timezone.utc)
    end=(start.replace(day=28)+timedelta(days=4)).replace(day=1)
    p=passport(con,airports,pid)
    lo,hi=start.timestamp(),end.timestamp()
    return dict(stamps=[s['icao'] for s in p['stamps'] if lo<=s['first']<hi],
                collections=[s['title'] for s in p['collections'] if s['earned_at'] and lo<=s['earned_at']<hi])


def campaign_input(b, airports, *, destination_required=True):
    if not isinstance(b,dict): raise ValueError('Enter the campaign details.')
    title=b.get('title');description=b.get('description','')
    if not isinstance(title,str) or not 3<=len(title.strip())<=80: raise ValueError('Use a title of 3–80 characters.')
    if not isinstance(description,str) or len(description)>1000: raise ValueError('Description must be 1000 characters or fewer.')
    target=b.get('target_lbs')
    if type(target) is not int or not 1<=target<=1000000000: raise ValueError('Cargo target must be 1–1,000,000,000 whole pounds.')
    destinations = progress.airports_input(b.get('destinations', []), airports, 'destination',
                                           required=destination_required)
    try:
        starts=datetime.strptime(b.get('start_date',''),'%Y-%m-%d').replace(tzinfo=timezone.utc)
        ends=datetime.strptime(b.get('end_date',''),'%Y-%m-%d').replace(tzinfo=timezone.utc)+timedelta(days=1)
    except (ValueError,TypeError,OverflowError): raise ValueError('Use valid start and end dates.')
    if not 2000<=starts.year<=2100 or not 2000<=ends.year<=2101 or ends<=starts or (ends-starts).days>366:
        raise ValueError('Use a campaign period of 1–366 days between 2000 and 2100.')
    return (title.strip(),description.strip(),starts.timestamp(),ends.timestamp(),target,json.dumps(destinations))


def campaign_catalog(fleet, rating_family):
    families = {}
    for code in fleet:
        families.setdefault(rating_family(code), []).append(code)
    return dict(aircraft={code: item['name'] for code, item in fleet.items()},
                families=families, operations=list(progress.OPERATIONS), max_tiers=progress.MAX_TIERS)


def _summary(con, campaign, closed):
    if closed and closed['summary']:
        return json.loads(closed['summary'])
    if closed:
        cargo = closed['cargo_lbs']
        baseline = campaign['baseline_lbs'] or 0
        paid = closed['paid']
        return dict(cargo_lbs=cargo, flown_lbs=None if cargo is None else cargo - baseline,
                    flights=closed['flights'], pilots=closed['pilots'],
                    pct=None if cargo is None else min(100, round(cargo / campaign['target_lbs'] * 100, 1)),
                    goal_met=None if closed['goal_met'] is None else bool(closed['goal_met']),
                    tiers=[], airports=[], top=[], next_lbs=None, eligible_count=None,
                    liability=dict(earned=round(paid * (campaign['reward_cash'] or 0),2) if paid is not None else None))
    source = progress.credit_query(campaign)
    return progress.progress(con, campaign, source, progress.contributors(con, source))


def campaign_badge(con, campaign, pid, closed):
    frozen = bool(closed and closed['summary'])
    rules = progress.config(campaign)
    if (frozen and not closed['goal_met']) or (rules and not frozen):
        return False
    source = progress.credit_query(campaign, frozen=frozen)
    own = progress.personal(con, source, pid)
    if not progress.participant(rules, own['flights'], own['cargo_lbs']):
        return False
    if frozen:
        return True
    # Legacy patches were derived from the logbook, including on old
    # archives without saved participant details. Keep that behavior.
    sql, args = source
    total = con.execute(f'SELECT COALESCE(SUM(payload_lbs),0) FROM ({sql})', args).fetchone()[0]
    return total + (campaign['baseline_lbs'] or 0) >= campaign['target_lbs']


def campaigns(con, pid, staff=False, *, artwork_roots=None):
    condition = "state!='discarded'" if staff else "state IN ('published','archived')"
    rows = con.execute(f"""SELECT * FROM cargo_campaigns WHERE {condition}
        ORDER BY CASE WHEN state IN ('draft','published') THEN 0 ELSE 1 END,created_at DESC,id DESC LIMIT 100""").fetchall()
    from achievement_art import image_url, public_url, resolve, stored_assets
    assets = stored_assets(con, "campaign", (r['id'] for r in rows))
    results = []
    now = time.time()
    for row in rows:
        c = dict(row)
        c.pop('created_by')
        closed = progress.wrapup(con, c['id'])
        summary = _summary(con, c, closed)
        rules = progress.config(c)
        c.pop('rules')
        c.update(summary)
        if not staff:
            for key in ('liability', 'eligible_count'):
                c.pop(key, None)
            frozen = bool(closed and closed['summary'])
            source = progress.credit_query(row, frozen=frozen)
            own = progress.personal(con, source, pid)
            eligible = progress.participant(rules, own['flights'], own['cargo_lbs'])
            badge = bool(eligible and c['goal_met'] and (frozen or not rules))
            if eligible and closed and not frozen:
                badge = campaign_badge(con, row, pid, closed)
            c.update(personal_lbs=own['cargo_lbs'], personal_flights=own['flights'],
                     personal_eligible=eligible, contributor_badge=badge)
        c['state_detail'] = progress.objective_status(progress.phase(c, now), c)
        c['phase'] = progress.phase(c, now)
        c['settled'] = bool(closed)
        c['destinations'] = json.loads(c['destinations'])
        c['rules'] = rules
        stored = assets.get(str(c['id']))
        draft = c['state'] == 'draft'
        c['artwork'] = image_url('campaign', c['id'], staff=draft)
        if not draft:
            c['custom_patch'] = public_url('campaign', c['id'], stored[0] if stored else None)
        else:
            c['top'] = []
        if artwork_roots:
            c['artwork_source'] = resolve(*artwork_roots, c['patch'], stored).source
        c['year'] = time.strftime('%Y', time.gmtime(c['starts']))
        results.append(c)
    return results


def analytics(con, c, sort, reverse, page, size=25):
    closed = progress.wrapup(con, c['id'])
    detail_available = bool(closed and closed['summary']) or (not closed and c['state'] != 'archived')
    source = progress.credit_query(c, frozen=bool(closed and closed['summary']))
    people = progress.contributors(con, source) if detail_available else []
    if detail_available:
        summary = (json.loads(closed['summary']) if closed else progress.progress(con, c, source, people))
    elif closed:
        summary = _summary(con, c, closed)
    else:
        summary = dict(cargo_lbs=None, flown_lbs=None, goal_met=None, flights=None, pilots=None, pct=None,
                       eligible_count=None, next_lbs=None, tiers=[], airports=[])
    rules = progress.config(c)
    for person in people:
        eligible = progress.participant(rules, person['flights'], person['cargo_lbs'])
        person.update(eligible=eligible,
                      reward=summary['earned_cash'] if eligible else 0,
                      avg=person['cargo_lbs'] / person['flights'],
                      share=100 * person['cargo_lbs'] / summary['flown_lbs'])
    people.sort(key=lambda person: person[sort].casefold() if sort == 'name' else person[sort], reverse=reverse)
    start = (page - 1) * size
    return dict(id=c['id'], title=c['title'], starts=c['starts'], ends=c['ends'],
                state_detail=progress.objective_status(progress.phase(c, time.time()), summary),
                target_lbs=c['target_lbs'], baseline_lbs=c['baseline_lbs'] or 0,
                chart_end=min(time.time(),c['ends'],c['archived_at'] or c['ends']),
                summary={key: value for key, value in summary.items() if key != 'top'},
                settled=bool(closed), detail_available=detail_available,
                contributors=people[start:start+size], pages=max(1, (len(people)+size-1)//size),
                origins=progress.groups(con, source, 'dep') if detail_available else [],
                destinations=progress.groups(con, source, 'arr') if detail_available else [],
                aircraft=progress.groups(con, source, 'aircraft') if detail_available else [],
                daily=progress.groups(con, source, "date(filed_at,'unixepoch')") if detail_available else [])


def history(con, page, size=25):
    rows = con.execute("""SELECT c.id,c.title,c.starts,c.ends,c.archived_at,c.target_lbs,COALESCE(c.baseline_lbs,0) baseline_lbs,
        w.cargo_lbs,w.flights,w.pilots,w.summary,w.paid,c.reward_cash FROM cargo_campaigns c
        LEFT JOIN cargo_campaign_wrapups w ON w.campaign_id=c.id
        WHERE c.state='archived' OR (c.state='published' AND c.ends<=?)
        ORDER BY COALESCE(c.archived_at,c.ends) DESC,c.id DESC LIMIT ? OFFSET ?""",
        (time.time(), size+1, (page-1)*size)).fetchall()
    result = []
    for row in rows[:size]:
        r = dict(row)
        end = min(r['ends'], r['archived_at'] or r['ends'])
        r['days'] = max(0, (end - r['starts']) / 86400)
        r['pct'] = None if r['cargo_lbs'] is None else round(r['cargo_lbs'] / r['target_lbs'] * 100, 1)
        saved = json.loads(r.pop('summary') or '{}')
        flown = None if r['cargo_lbs'] is None else r['cargo_lbs'] - r['baseline_lbs']
        r['flown_lbs'] = saved.get('flown_lbs',flown)
        paid, reward = r.pop('paid'), r.pop('reward_cash') or 0
        r['bonuses'] = saved.get('liability', {}).get('earned', round(paid * reward, 2) if paid is not None else None)
        result.append(r)
    return dict(campaigns=result, more=len(rows)>size)


LAUNCH_DUE = "state='draft' AND launch_at IS NOT NULL AND launch_at<=?"


def auto_launch(con, now=None, cid=None):
    """Publishes drafts set to launch themselves once their launch time comes, with a news post for the crews."""
    now=now or time.time();done=[]
    for row in con.execute(f"SELECT * FROM cargo_campaigns WHERE {LAUNCH_DUE} AND (? IS NULL OR id=?)",
                           (now, cid, cid)).fetchall():
        c = dict(row)
        dest = ' · '.join(json.loads(c['destinations'])) or 'any eligible airport'
        changed = con.execute("UPDATE cargo_campaigns SET state='published' WHERE id=? AND state='draft'", (c['id'],))
        if not changed.rowcount:
            continue
        reward = c['reward_cash'] or 0
        finish = datetime.fromtimestamp(c['ends'] - 1, timezone.utc).strftime('%b %d')
        reward_text = f' and a ${reward:,.0f} base bonus' if reward else ''
        body = (f"{c['description']} Goal: {c['target_lbs']:,} lb to {dest} by {finish} UTC. "
                f"Eligible participants earn the campaign patch{reward_text} when the base objective is met. "
                "See Cargo Campaigns for flight eligibility and reward requirements.")
        con.execute('INSERT INTO news (time, kind, title, body, important, expires, author) VALUES (?,?,?,?,?,?,?)',
                    (now,'event',f"{c['title']} is live",body,1,c['ends'],'PAC Operations'))
        # and the Discord announcement (posted by the PAC bot), written into the same transaction
        try:
            import botlink
            if botlink.enabled():
                text = body + '\n\nTrack progress under **Operations → Cargo campaigns**.'
                con.execute('INSERT INTO bot_events (time, kind, data) VALUES (?,?,?)',(now,'site_news',json.dumps(
                    {'kind':'news','title':f"{c['title'].upper()} IS LIVE!",'body':text,'important':True,'author':'PAC Operations','updated':False,'number':None})))
        except Exception as e:print('campaign launch post:',e)
        done.append(c['id'])
    return done


def wrap_up(con, add_tx, now=None, *, cid=None):
    """Settle due campaigns under the caller's write transaction."""
    now = time.time() if now is None else now
    rows = con.execute("""SELECT * FROM cargo_campaigns c
        WHERE ((state='published' AND ends<=?) OR (state='archived' AND id=?))
        AND (? IS NULL OR id=?)
        AND NOT EXISTS (SELECT 1 FROM cargo_campaign_wrapups w WHERE w.campaign_id=c.id)""",
        (now, cid, cid, cid)).fetchall()
    done = []
    for c in rows:
        # Each campaign's ledger entries, snapshot and wrap-up commit together.
        # A caller may catch an exception and retry without inheriting partial work.
        con.execute('SAVEPOINT campaign_settlement')
        try:
            _settle(con, c, add_tx, now)
        except Exception:
            con.execute('ROLLBACK TO campaign_settlement')
            raise
        finally:
            con.execute('RELEASE campaign_settlement')
        done.append(c['id'])
    return done


def _settle(con, c, add_tx, now):
    sql, args = progress.credit_query(c)
    con.execute(f"""INSERT INTO cargo_campaign_deliveries(campaign_id,{progress.LEG_FIELDS})
        SELECT ?,d.* FROM ({sql}) d""", (c['id'], *args))
    source = progress.credit_query(c, frozen=True)
    people = progress.contributors(con, source)
    summary = progress.progress(con, c, source, people)
    rules = progress.config(c)
    paid = 0
    if summary['earned_cash']:
        for person in people:
            if progress.participant(rules, person['flights'], person['cargo_lbs']):
                add_tx(person['id'], 'campaign', summary['earned_cash'],
                       f"{c['title']}: contributor reward (campaign #{c['id']})", None, con)
                paid += 1
    met = summary['goal_met']
    total = summary['cargo_lbs']
    lines = [f"{'Target reached' if met else 'Final total'}: {total:,.0f} of {c['target_lbs']:,} lb.",
             f"{summary['flights']} deliveries by {summary['pilots']} pilots."]
    if people:
        lines.append('Top contributors: '+', '.join(f"{p['name']} ({p['cargo_lbs']:,.0f} lb)" for p in people[:5])+'.')
    if met:
        reward = summary['earned_cash']
        lines.append(f"{summary['eligible_count']} eligible pilots earned the campaign patch"
                     + (f' and ${reward:,.2f} each in bonuses.' if reward else '.'))
    con.execute('INSERT INTO news (time,kind,title,body,important,expires,author) VALUES (?,?,?,?,?,?,?)',
                (now,'event',f"{c['title']}: {'mission accomplished' if met else 'operation closed'}",
                 ' '.join(lines),1,now+21*86400,'PAC Operations'))
    con.execute("""INSERT INTO cargo_campaign_wrapups (campaign_id,at,cargo_lbs,flights,pilots,goal_met,paid,summary)
        VALUES (?,?,?,?,?,?,?,?)""",
        (c['id'],now,total,summary['flights'],summary['pilots'],int(met),paid,json.dumps(summary)))


def maintain(db, add_tx, logger, now=None):
    now = time.time() if now is None else now
    try:
        with closing(db()) as con, con:
            if con.execute(f"SELECT 1 FROM cargo_campaigns WHERE {LAUNCH_DUE} LIMIT 1", (now,)).fetchone():
                con.execute('BEGIN IMMEDIATE')
                auto_launch(con, now)
            due = con.execute("""SELECT id FROM cargo_campaigns c WHERE state='published' AND ends<=?
                AND NOT EXISTS (SELECT 1 FROM cargo_campaign_wrapups w WHERE w.campaign_id=c.id)""", (now,)).fetchall()
    except Exception:
        logger.exception('Campaign publication check failed')
        return False
    complete = True
    for row in due:
        try:
            with closing(db()) as con, con:
                con.execute('BEGIN IMMEDIATE')
                wrap_up(con, add_tx, now, cid=row['id'])
        except Exception:
            logger.exception('Campaign settlement failed for %s', row['id'])
            complete = False
    return complete


def register(app,context):
    from shop_art import DIRECTORY
    artwork_roots = (context["DATA"] / DIRECTORY, Path(app.static_folder).resolve())

    def catalog():
        return campaign_catalog(context['FLEET'], context['va'].rating_family)

    def draft_values(body, prior=None):
        values = campaign_input(body, context['AIRPORTS'], destination_required=False)
        options = catalog()
        current = progress.config(prior) if prior else {}
        # Older forms omit the enhancement fields. Preserve what was already saved.
        raw = body.get('rules', {key: value for key, value in current.items() if key in progress.RULES})
        rules = progress.rules_input(raw, context['AIRPORTS'], options['aircraft'], options['families'],
                                     json.loads(values[-1]), values[-2])
        reward = progress.cash(body.get('reward_cash', (prior['reward_cash'] or 0) if prior else 0))
        baseline = progress.whole(body.get('baseline_lbs', (prior['baseline_lbs'] or 0) if prior else 0),
                                  'Starting cargo balance')
        if prior and values[3] != prior['ends'] and prior['launch_at'] and prior['launch_at'] >= values[3]:
            raise ValueError('Cancel or adjust auto-launch before moving the end date before the scheduled launch.')
        return (*values, json.dumps(rules) if rules else None, reward, baseline)

    def db():
        con=sqlite3.connect(context['DB_PATH'],timeout=2);con.row_factory=sqlite3.Row;return con
    def reply(body,status=200):
        r=jsonify(body);r.status_code=status;r.headers['Cache-Control']='private, no-store';return r
    def user(staff=False):
        import auth
        p=auth.current()
        if not p:return None,reply({'error':'Please sign in.'},401)
        if staff and not p.get('staff'):return None,reply({'error':'Staff access required.'},403)
        return p,None

    def staff_or(cap):
        """Site Administrator, or a non-admin role-holder scoped to `cap` (Operations for cargo campaigns)."""
        import auth,company,observer_access
        p=auth.current()
        if not p:return None,reply({'error':'Please sign in.'},401)
        if p.get('staff'):return p,None
        try:
            with closing(db()) as con:
                if cap in company.grants_of(con,p['id']):return p,None
                if (company.is_observer(con, p['id']) and
                        observer_access.observer_read_allowed(request.url_rule.rule, request.method)):
                    return p,None
        except Exception:pass
        return None,reply({'error':'Staff access required.'},403)

    @app.get('/api/pilot/cargo-passport')
    def cargo_passport():
        p,error=user()
        if error is not None:return error
        with closing(db()) as con:
            data=passport(con,context['AIRPORTS'],p['id'])
        return reply(data)

    @app.get('/api/pilot/cargo-campaigns')
    def cargo_campaigns():
        p,error=user()
        if error is not None:return error
        with closing(db()) as con, con:
            con.execute('BEGIN')
            return reply({'campaigns': campaigns(con, p['id'])})

    @app.route('/api/staff/cargo-campaigns', methods=['GET','POST'])
    def staff_cargo_campaigns():
        p,error=staff_or('cargo.campaigns.manage')
        if error is not None:return error
        if request.method == 'GET':
            with closing(db()) as con, con:
                con.execute('BEGIN')
                data = campaigns(con,p['id'],True,artwork_roots=artwork_roots)
            return reply({'campaigns':data, 'catalog':catalog()})
        try:
            values = draft_values(request.get_json(silent=True))
        except ValueError as exc:
            return reply({'error':str(exc)},400)
        with closing(db()) as con, con:
            con.execute('BEGIN IMMEDIATE')
            if con.execute("SELECT COUNT(*) FROM cargo_campaigns WHERE state IN ('draft','published')").fetchone()[0] >= 20:
                return reply({'error':'Archive an old campaign before adding another (20 open campaigns maximum).'},409)
            cur = con.execute("""INSERT INTO cargo_campaigns
                (title,description,starts,ends,target_lbs,destinations,rules,reward_cash,baseline_lbs,created_at,created_by)
                VALUES(?,?,?,?,?,?,?,?,?,?,?)""", (*values,time.time(),p['id']))
            cid = cur.lastrowid
        return reply({'id':cid},201)

    @app.get('/api/staff/cargo-campaigns/history')
    def campaign_history():
        _, error = staff_or('cargo.campaigns.manage')
        if error is not None:return error
        page = request.args.get('page', 1, type=int)
        if not 1 <= page <= 100000:
            return reply({'error':'Invalid page.'},400)
        with closing(db()) as con:
            return reply(history(con,page))

    @app.get('/api/staff/cargo-campaigns/<int:cid>/analytics')
    def campaign_analytics(cid):
        _, error = staff_or('cargo.campaigns.manage')
        if error is not None:return error
        if not 1 <= cid < 2**63:
            return reply({'error':'Campaign not found.'},404)
        page = request.args.get('page', 1, type=int)
        sort = request.args.get('sort', 'cargo_lbs')
        order = request.args.get('order', 'desc')
        if (not 1 <= page <= 100000 or order not in ('asc','desc')
                or sort not in ('name','cargo_lbs','flights','share','avg','eligible','reward')):
            return reply({'error':'Invalid contributor sort or page.'},400)
        with closing(db()) as con, con:
            con.execute('BEGIN')
            row = con.execute("SELECT * FROM cargo_campaigns WHERE id=? AND state!='discarded'",(cid,)).fetchone()
            if row is None:
                return reply({'error':'Campaign not found.'},404)
            return reply(analytics(con,row,sort,order=='desc',page))

    @app.post('/api/staff/cargo-campaigns/<int:cid>')
    def campaign_action(cid):
        _,error=staff_or('cargo.campaigns.manage')
        if error is not None:return error
        if not 1 <= cid < 2**63:
            return reply({'error':'Campaign not found.'},404)
        b=request.get_json(silent=True)
        action=b.get('action') if isinstance(b,dict) else None
        if action not in ('edit','extras','schedule','unschedule','publish','archive'):
            return reply({'error':'Choose a valid campaign action.'},400)
        now = time.time()
        try:
            with closing(db()) as con, con:
                con.execute('BEGIN IMMEDIATE')
                row = con.execute('SELECT * FROM cargo_campaigns WHERE id=?',(cid,)).fetchone()
                if row is None or row['state']=='discarded':
                    return reply({'error':'Campaign not found.'},404)
                if action != 'archive' and row['state'] != 'draft':
                    return reply({'error':'Only drafts can be changed. Published campaigns keep their rules.'},409)
                if action == 'edit':
                    values = draft_values(b, row)
                    con.execute("""UPDATE cargo_campaigns SET title=?,description=?,starts=?,ends=?,target_lbs=?,
                        destinations=?,rules=?,reward_cash=?,baseline_lbs=? WHERE id=?""",(*values,cid))
                elif action == 'extras':
                    from achievement_art import legacy_target
                    patch = str(b.get('patch') or '').strip()[:300]
                    if patch and not legacy_target(patch):
                        raise ValueError('Patch must be an image link (PNG, JPG, SVG or WebP).')
                    reward = progress.cash(b.get('reward_cash', row['reward_cash'] or 0))
                    baseline = progress.whole(b.get('baseline_lbs', row['baseline_lbs'] or 0), 'Starting cargo balance')
                    con.execute('UPDATE cargo_campaigns SET reward_cash=?,baseline_lbs=? WHERE id=?',(reward,baseline,cid))
                elif action in ('schedule','unschedule'):
                    when = None
                    if action == 'schedule':
                        try:
                            when = (datetime.strptime(b['launch_date'],'%Y-%m-%d').replace(tzinfo=timezone.utc).timestamp()
                                    if b.get('launch_date') else row['starts'])
                        except (ValueError,TypeError,OverflowError):
                            raise ValueError('Use a valid launch date.')
                        if max(now, when) >= row['ends']:
                            raise ValueError('Auto-launch must be before the campaign ends.')
                    con.execute('UPDATE cargo_campaigns SET launch_at=? WHERE id=?',(when,cid))
                    if when is not None and when <= now:
                        auto_launch(con,now,cid)
                elif action == 'publish':
                    if row['ends'] <= now:
                        raise ValueError('Choose a campaign end date that has not passed.')
                    con.execute("UPDATE cargo_campaigns SET state='published' WHERE id=?",(cid,))
                elif row['state'] == 'draft':
                    con.execute("UPDATE cargo_campaigns SET state='discarded',archived_at=? WHERE id=?",(now,cid))
                elif row['state'] == 'published':
                    con.execute("UPDATE cargo_campaigns SET state='archived',archived_at=? WHERE id=?",(now,cid))
                    wrap_up(con, context['va'].add_tx, now, cid=cid)
        except ValueError as exc:
            return reply({'error':str(exc)},400)
        except sqlite3.Error:
            app.logger.exception('Campaign action failed for %s', cid)
            return reply({'error':'The campaign update could not be saved. Try again.'},503)
        return reply({'ok':True})
