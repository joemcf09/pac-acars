"""Persistent, revisioned tour and rotation definitions."""
import json
import re
import time


class Conflict(ValueError):
    pass


def migrate(con):
    con.execute("""CREATE TABLE IF NOT EXISTS operational_programme(
        id TEXT PRIMARY KEY, kind TEXT NOT NULL CHECK(kind IN ('tour','rotation')),
        created REAL NOT NULL, created_by TEXT NOT NULL, current_revision INTEGER,
        reserved_series INTEGER NOT NULL)""")
    con.execute("""CREATE TABLE IF NOT EXISTS operational_programme_revision(
        programme_id TEXT NOT NULL REFERENCES operational_programme(id), revision INTEGER NOT NULL,
        state TEXT NOT NULL CHECK(state IN ('draft','published','retired')),
        position INTEGER NOT NULL, terms TEXT NOT NULL CHECK(json_valid(terms)),
        actor TEXT NOT NULL, occurred REAL NOT NULL,
        PRIMARY KEY(programme_id,revision))""")
    columns={r[1] for r in con.execute("PRAGMA table_info(operational_programme)")}
    if 'current_revision' not in columns:
        con.execute("ALTER TABLE operational_programme ADD COLUMN current_revision INTEGER")
        con.execute("""UPDATE operational_programme SET current_revision=(SELECT max(revision)
            FROM operational_programme_revision WHERE programme_id=operational_programme.id AND state!='draft')""")
    con.execute("""CREATE TABLE IF NOT EXISTS operational_programme_audit(
        id INTEGER PRIMARY KEY, programme_id TEXT NOT NULL, revision INTEGER NOT NULL,
        action TEXT NOT NULL, actor TEXT NOT NULL, occurred REAL NOT NULL)""")
    con.execute("CREATE INDEX IF NOT EXISTS operational_programme_state ON operational_programme_revision(programme_id,state,revision)")
    con.execute("""CREATE TRIGGER IF NOT EXISTS programme_revision_immutable_update
        BEFORE UPDATE ON operational_programme_revision WHEN OLD.state!='draft'
        BEGIN SELECT RAISE(ABORT,'Published programme revisions are immutable'); END""")
    con.execute("""CREATE TRIGGER IF NOT EXISTS programme_revision_immutable_delete
        BEFORE DELETE ON operational_programme_revision WHEN OLD.state!='draft'
        BEGIN SELECT RAISE(ABORT,'Published programme revisions are immutable'); END""")
    con.execute("DROP TRIGGER IF EXISTS programme_identity_immutable")
    con.execute("""CREATE TRIGGER programme_identity_immutable
        BEFORE UPDATE OF id,kind,reserved_series ON operational_programme
        BEGIN SELECT RAISE(ABORT,'Programme identity is immutable'); END""")
    con.execute("""CREATE TRIGGER IF NOT EXISTS programme_audit_immutable_update
        BEFORE UPDATE ON operational_programme_audit
        BEGIN SELECT RAISE(ABORT,'Programme audit is immutable'); END""")
    con.execute("""CREATE TRIGGER IF NOT EXISTS programme_audit_immutable_delete
        BEFORE DELETE ON operational_programme_audit
        BEGIN SELECT RAISE(ABORT,'Programme audit is immutable'); END""")
    if con.execute("SELECT 1 FROM operational_programme LIMIT 1").fetchone():
        return
    import va
    now = time.time()
    for kind, items in (("tour", va.TOURS), ("rotation", va.ROTATIONS)):
        for position, item in enumerate(items):
            terms = dict(item)
            con.execute("INSERT INTO operational_programme(id,kind,created,created_by,current_revision,reserved_series) VALUES(?,?,?,?,?,?)",
                        (item['id'], kind, now, 'migration', 1, item['series']))
            con.execute("INSERT INTO operational_programme_revision VALUES(?,1,'published',?,?,?,?)",
                        (item['id'], position, json.dumps(terms, allow_nan=False), 'migration', now))
            con.execute("INSERT INTO operational_programme_audit(programme_id,revision,action,actor,occurred) VALUES(?,1,'seed','migration',?)",
                        (item['id'], now))


def catalogue(con, include_drafts=False):
    latest = "max(revision)" if include_drafts else "max(revision) FILTER (WHERE state!='draft')"
    predicate = "" if include_drafts else "AND r.state!='draft'"
    rows = con.execute(f"""SELECT p.id,p.kind,p.reserved_series,r.revision,r.state,r.position,r.terms
        FROM operational_programme p JOIN operational_programme_revision r ON r.programme_id=p.id
        WHERE r.revision=(SELECT {latest} FROM operational_programme_revision WHERE programme_id=p.id)
        {predicate} ORDER BY r.position,p.id""").fetchall()
    result=[]
    for r in rows:
        terms=json.loads(r[6])
        terms.update(id=r[0],kind=r[1],series=r[2],revision=r[3],state=r[4],position=r[5])
        result.append(terms)
    return result


def references(con, item):
    ids = [f"PAC{item['series'] + i + 1}" for i in range(len(item['legs']) - 1)]
    marks = ','.join('?' for _ in ids)
    return bool(con.execute(f"SELECT 1 FROM bookings WHERE json_extract(data,'$.mission.id') IN ({marks}) LIMIT 1", ids).fetchone() or
                con.execute(f"SELECT 1 FROM pireps WHERE mission_id IN ({marks}) LIMIT 1", ids).fetchone())


def validate(item, terms, context, con, publishing=False):
    if not isinstance(terms, dict):
        raise ValueError('Programme definition must be an object.')
    allowed={'id','kind','series','name','description','bonus','legs'} | ({'aircraft'} if item['kind']=='tour' else {'types','cargo'})
    if terms.keys()-allowed:
        raise ValueError('Unexpected programme fields.')
    required = ('name','description','bonus','legs')
    if any(not terms.get(k) for k in required):
        raise ValueError('Name, description, bonus and route stops are required.')
    if not isinstance(terms['name'], str) or len(terms['name']) > 100 or len(terms['description']) > 1000:
        raise ValueError('Name or description is too long.')
    bonus = terms['bonus']
    if type(bonus) is not int or not 0 <= bonus <= 100000:
        raise ValueError('Bonus must be a whole number from 0 to 100000.')
    stops = terms['legs']
    if not isinstance(stops,list) or len(stops)<3 or len(stops)>30 or any(not isinstance(x,str) for x in stops):
        raise ValueError('Enter 3 to 30 ordered airport stops.')
    if type(item.get('series')) is not int or item['series'] < 6000 or item['series'] + len(stops)-1 > 9999:
        raise ValueError('The mission-number series must generate PAC6001 through PAC9999.')
    if any(a == b for a,b in zip(stops,stops[1:])):
        raise ValueError('Consecutive airport stops must be different.')
    if any(not re.fullmatch(r'[A-Z0-9]{4}',icao) for icao in stops):
        raise ValueError('Airport stops must be four-character ICAO codes.')
    if any(not context['airport_obj'](icao) for icao in stops):
        raise ValueError('Every stop must be a valid PAC airport ICAO.')
    aircraft = terms.get('aircraft') if item['kind']=='tour' else terms.get('types')
    if not isinstance(aircraft,list) or not aircraft or any(a not in context['FLEET'] for a in aircraft):
        raise ValueError('Select at least one aircraft type currently in the fleet.')
    if item['kind']=='rotation' and (not isinstance(terms.get('cargo'),list) or len(terms['cargo']) != len(stops)-1):
        raise ValueError('A rotation needs one cargo description per sector.')
    if publishing:
        if any(context['FLEET'][a].get('retired') for a in aircraft):
            raise ValueError('Remove retired aircraft types before publishing.')
        if not any(a in context['FLEET'] and not context['FLEET'][a].get('retired') for a in aircraft):
            raise ValueError('At least one selected type must be active in the fleet.')
        import va
        sectors=[(context['airport_obj'](a),context['airport_obj'](b)) for a,b in zip(stops,stops[1:])]
        distances=[context['gc_distance_nm'](o['lat'],o['lon'],d['lat'],d['lon']) for o,d in sectors]
        capable=[]
        for ac in aircraft:
            if ac not in context['FLEET'] or context['FLEET'][ac].get('retired'): continue
            if all(va._fit_types(o,d,0,dist,[ac]) for (o,d),dist in zip(sectors,distances)): capable.append(ac)
        if not capable:
            raise ValueError('At least one active aircraft type must be able to operate every sector.')
        mission_ids = [f"PAC{item['series']+i+1}" for i in range(len(stops)-1)]
        collisions=[]
        for mid in mission_ids:
            if mid in context['ROUTES'] or mid in context['MISSIONS']:
                collisions.append(mid)
        for table in ('live_missions','jobs','urgent'):
            if con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(table,)).fetchone():
                collisions.extend(r[0] for r in con.execute(f"SELECT id FROM {table} WHERE id IN ({','.join('?' for _ in mission_ids)})",mission_ids))
        if con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='bookings'").fetchone():
            collisions.extend(r[0] for r in con.execute(f"SELECT json_extract(data,'$.mission.id') FROM bookings WHERE json_extract(data,'$.mission.id') IN ({','.join('?' for _ in mission_ids)})",mission_ids))
        other = {x for p in catalogue(con) if p['id'] != item['id'] for x in
                 (f"PAC{p['series']+i+1}" for i in range(len(p['legs'])-1))}
        collisions += [x for x in mission_ids if x in other]
        if collisions:
            raise ValueError('Mission number collision: ' + ', '.join(sorted(set(collisions))))
    return dict(terms)
