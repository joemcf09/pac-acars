"""Staff API for persistent PAC tours and rotations."""
import json, re, time
from flask import Blueprint, jsonify, request, session
from itsdangerous import BadData, URLSafeTimedSerializer
import auth
import programme_catalogue as store


def register(app, db, context):
    bp=Blueprint('programme_admin',__name__,url_prefix='/api/staff/programmes')
    signer=lambda: URLSafeTimedSerializer(app.secret_key,salt='pac-programmes-v1')
    scope=lambda: [auth.current_id(),session.get('hoppie_csrf_scope')]
    @bp.before_request
    def authorize():
        if not auth.is_staff() or session.get('pid') != auth.current_id(): return jsonify(error='Full staff sign-in required.'),403
        if request.method=='POST':
            try:
                token=request.headers.get('X-Programme-CSRF','')
                if len(token)<=400 and request.headers.get('Sec-Fetch-Site')!='cross-site' and signer().loads(token,max_age=3600)==scope(): return None
            except BadData: pass
            return jsonify(error='Reload Tours & Rotations and try again.'),403
    @bp.after_request
    def no_cache(response): response.headers['Cache-Control']='private, no-store'; return response
    @bp.get('')
    def listing():
        with db() as con:
            rows=store.catalogue(con,True)
            token=signer().dumps(scope())
        return jsonify(programmes=rows,csrf=token,aircraft=[dict(id=k,name=v.get('name',k),retired=bool(v.get('retired'))) for k,v in context['FLEET'].items()])
    @bp.post('')
    def change():
        body=request.get_json(silent=True) or {}; action=body.get('action'); actor=auth.current_id()
        try:
            with db() as con:
                con.execute('BEGIN IMMEDIATE')
                pid=body.get('id')
                if action=='preview':
                    item={'id':pid or 'PREVIEW','kind':body.get('kind'),'series':body.get('series')}
                    terms=store.validate(item,body.get('terms'),context,con,True)
                    candidate={**terms,'id':item['id'],'series':item['series'],'state':'published'}
                    import va
                    legs=(va.build_tour_legs([candidate]) if item['kind']=='tour' else va.build_rotation_legs([candidate]))
                    con.rollback()
                    return jsonify(legs=[dict(id=m['id'],leg=m['leg'],origin=m['origin']['icao'],destination=m['destination']['icao'],
                        distance_nm=m['distance_nm'],cargo=m['cargo'],aircraft=m['aircraft']) for m in legs.values()],
                        permitted_aircraft=terms.get('aircraft',terms.get('types',[])),bonus=terms['bonus'],errors=[])
                if action in ('create','duplicate'):
                    if not isinstance(pid,str) or not re.fullmatch(r'[A-Z][A-Z0-9]{1,7}',pid): raise ValueError('Use a 2–8 character uppercase programme ID.')
                    if con.execute('SELECT 1 FROM operational_programme WHERE id=? UNION ALL SELECT 1 FROM operational_programme_audit WHERE programme_id=? LIMIT 1',(pid,pid)).fetchone(): raise store.Conflict('That programme ID is reserved.')
                    source = next((p for p in store.catalogue(con,False) if p['id']==body.get('source')),None) if action=='duplicate' else None
                    if action=='duplicate' and not source: raise ValueError('Choose an existing published programme to duplicate.')
                    kind=source['kind'] if source else body.get('kind')
                    if kind not in ('tour','rotation'): raise ValueError('Choose Tour or Rotation.')
                    series=body.get('series')
                    if type(series) is not int or not 6000<=series<=9998: raise ValueError('Mission series must be 6000–9998.')
                    position=body.get('position',100)
                    if type(position) is not int or not 0<=position<=100000: raise ValueError('Display order must be a whole number from 0 to 100000.')
                    item={'id':pid,'kind':kind,'series':series}
                    terms=store.validate(item,body.get('terms',source),context,con)
                    now=time.time(); con.execute('INSERT INTO operational_programme(id,kind,created,created_by,current_revision,reserved_series) VALUES(?,?,?,?,NULL,?)',(pid,item['kind'],now,actor,series))
                    con.execute('INSERT INTO operational_programme_revision VALUES(?,1,\'draft\',?,?,?,?)',(pid,position,json.dumps(terms,allow_nan=False),actor,now)); rev=1
                    con.execute('INSERT INTO operational_programme_audit(programme_id,revision,action,actor,occurred) VALUES(?,?,?,?,?)',(pid,rev,'duplicate' if action=='duplicate' else 'create',actor,now))
                else:
                    old=next((p for p in store.catalogue(con,True) if p['id']==pid),None)
                    if not old or old['revision'] != body.get('expected'): raise store.Conflict('This programme changed. Reload before editing.')
                    if action=='delete':
                        if old['state']!='draft' or con.execute('SELECT 1 FROM operational_programme_revision WHERE programme_id=? AND state!=\'draft\'',(pid,)).fetchone() or store.references(con,old): raise ValueError('Only an unused draft can be deleted.')
                        con.execute('DELETE FROM operational_programme_revision WHERE programme_id=?',(pid,)); con.execute('DELETE FROM operational_programme WHERE id=?',(pid,)); rev=old['revision']
                        con.execute('INSERT INTO operational_programme_audit(programme_id,revision,action,actor,occurred) VALUES(?,?,?,?,?)',(pid,rev,'delete',actor,time.time()))
                    else:
                        allowed={'save':('draft','published'),'publish':('draft',),'retire':('published',),'restore':('retired',)}
                        if action not in allowed or old['state'] not in allowed[action]:
                            raise ValueError('That lifecycle transition is not allowed. Reload the programme and try again.')
                        state={'save':'draft','publish':'published','retire':'retired','restore':'published'}.get(action)
                        if not state: raise ValueError('Unknown programme action.')
                        published=next((p for p in store.catalogue(con,False) if p['id']==pid),None)
                        if published and body.get('terms',old).get('legs') != published['legs']:
                            raise ValueError('Published sector identity is permanent. Duplicate the programme to change its route.')
                        terms=store.validate(old,body.get('terms',old),context,con, state=='published')
                        pos=body.get('position',old['position'])
                        if type(pos) is not int or not 0<=pos<=100000: raise ValueError('Display order must be a whole number from 0 to 100000.')
                        rev=old['revision']+1; now=time.time()
                        con.execute('INSERT INTO operational_programme_revision VALUES(?,?,?,?,?,?,?)',(pid,rev,state,pos,json.dumps(terms,allow_nan=False),actor,now))
                        if state in ('published','retired'):
                            con.execute('UPDATE operational_programme SET current_revision=? WHERE id=?',(rev,pid))
                        con.execute('INSERT INTO operational_programme_audit(programme_id,revision,action,actor,occurred) VALUES(?,?,?,?,?)',(pid,rev,action,actor,now))
                con.commit()
            import va; va.refresh_programmes()
            import app as application
            application._STATIC_ESTIMATES.pop('tour_legs',None)
            return jsonify(ok=True,revision=rev)
        except store.Conflict as e: return jsonify(error=str(e)),409
        except (ValueError,TypeError,KeyError) as e: return jsonify(error=str(e)),400
    app.register_blueprint(bp)
