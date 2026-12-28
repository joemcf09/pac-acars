"""Staff API for persistent PAC tours and rotations."""
from contextlib import closing
import json
import re
import time
from flask import Blueprint, g, jsonify, request, session
from itsdangerous import BadData, URLSafeTimedSerializer
import auth
import legacy_otto_rotations
import schedule_operations
import programme_catalogue as store


def register(app, db, context):
    bp=Blueprint('programme_admin',__name__,url_prefix='/api/staff/programmes')
    signer=lambda: URLSafeTimedSerializer(app.secret_key,salt='pac-programmes-v1')
    scope=lambda: [auth.current_id(),session.get('hoppie_csrf_scope')]
    @bp.before_request
    def authorize():
        pilot = auth.current()
        if not pilot or session.get("pid") != pilot["id"]:
            return jsonify(error="Staff sign-in required."), 403
        with closing(db()) as con:
            g.programme_manage = auth.scheduling_administrator(con, pilot)
            if not g.programme_manage and (request.method != "GET"
                    or not auth.may_staff_path(con, pilot, request.path, "GET")):
                return jsonify(error="Programme administration permission is required."), 403
        if request.method == "POST":
            try:
                token=request.headers.get('X-Programme-CSRF','')
                if len(token)<=400 and request.headers.get('Sec-Fetch-Site')!='cross-site' and signer().loads(token,max_age=3600)==scope(): return None
            except BadData: pass
            return jsonify(error='Reload Tours & Rotations and try again.'),403
    @bp.after_request
    def no_cache(response): response.headers['Cache-Control']='private, no-store'; return response
    @bp.get('')
    def listing():
        with closing(db()) as con, con:
            con.execute("BEGIN")
            rows = store.catalogue(con, True)
            active = {row["id"]: row for row in store.catalogue(con)}
            fleet = context["programme_fleet"]()
            mode = schedule_operations.mode(con)["mode"]
            import va
            for row in rows:
                published = active.get(row["id"])
                row["current_state"] = published["state"] if published else None
                row["published_revision"] = published["revision"] if published and published["state"] == "published" else None
                if row["kind"] == "rotation":
                    row["operation_review"] = legacy_otto_rotations.saved_review(con, row)
                    if row["published_revision"] is not None:
                        row["programme_only_sectors"] = [list(pair) for pair, routes in
                            legacy_otto_rotations.route_sources(context, published).items() if not routes]
                types = row.get("aircraft", row.get("types", []))
                eligible = va.programme_aircraft(row["legs"], types, legacy_aircraft=row.get("legacy_aircraft", ()), fleet=fleet)
                distances = []
                for origin, destination in zip(row["legs"], row["legs"][1:]):
                    a, b = context["airport_obj"](origin), context["airport_obj"](destination)
                    distances.append(round(context["gc_distance_nm"](a["lat"], a["lon"], b["lat"], b["lon"])) if a and b else None)
                cargo = row.get("cargo") or ["Tour freight"] * len(distances)
                row["sector_details"] = [dict(id=number, distance_nm=distance, cargo=description, aircraft=eligible)
                    for number, distance, description in zip(store.mission_ids(row["series"], len(distances)), distances, cargo)]
                row["revisions"] = [dict(item) for item in con.execute("""SELECT revision,state,occurred FROM
                    operational_programme_revision WHERE programme_id=? ORDER BY revision DESC LIMIT 20""", (row["id"],))]

            if not g.programme_manage:
                return jsonify(programmes=rows)
            busy = store.occupied_numbers(con, context)
            for row in rows:
                busy.update(store.mission_ids(row["series"], len(row["legs"])-1))
            suggestions = {count: store.available_series(count, busy)
                           for count in range(2, 30)}
            token = signer().dumps(scope())
        return jsonify(programmes=rows,mode=mode,series_suggestions=suggestions,csrf=token,aircraft=[dict(id=k,name=v.get('name',k),retired=bool(v.get('retired'))) for k,v in context['programme_fleet']().items()])
    @bp.post('')
    def change():
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return jsonify(error="Expected a programme command."), 400
        action = body.get("action")
        actor = auth.current_id()
        try:
            with closing(db()) as con, con:
                con.execute("BEGIN" if action == "preview" else "BEGIN IMMEDIATE")
                pid=body.get('id')
                if action == "operational_review":
                    legacy_otto_rotations.review(con, context, body, actor, time.time())
                    return jsonify(ok=True)
                if action=='preview':
                    item = {"id": pid, "kind": body.get("kind"), "series": body.get("series")}
                    existing = next((p for p in store.catalogue(con) if p["id"] == pid), None)
                    if existing and not body.get("source"):
                        if item["kind"] != existing["kind"] or item["series"] != existing["series"]:
                            raise ValueError("The programme kind and series are fixed.")
                        item = existing
                    terms=store.validate(item,body.get('terms'),context,con,True)
                    candidate={**terms,'id':item['id'],'series':item['series'],'state':'published','legacy_aircraft':item.get('legacy_aircraft',())}
                    import va
                    legs=(va.build_tour_legs([candidate]) if item['kind']=='tour' else va.build_rotation_legs([candidate]))
                    con.rollback()
                    return jsonify(legs=[dict(id=m['id'],leg=m['leg'],origin=m['origin']['icao'],destination=m['destination']['icao'],
                        distance_nm=m['distance_nm'],cargo=m['cargo'],aircraft=m['aircraft']) for m in legs.values()],
                        permitted_aircraft=terms.get('aircraft',terms.get('types',[])),bonus=terms['bonus'],errors=[])
                if action in ('create','duplicate'):
                    if not isinstance(pid,str) or not re.fullmatch(r'[A-Z][A-Z0-9]{1,7}',pid): raise ValueError('Use a 2–8 character uppercase programme ID.')
                    if con.execute('SELECT 1 FROM operational_programme WHERE id=? UNION ALL SELECT 1 FROM operational_programme_audit WHERE programme_id=? LIMIT 1',(pid,pid)).fetchone(): raise store.Conflict('That programme ID is reserved.')
                    source = next((p for p in store.catalogue(con,True) if p['id']==body.get('source')),None) if action=='duplicate' else None
                    if action == "duplicate" and (not source or source["revision"] != body.get("expected")):
                        raise store.Conflict("The source programme changed. Reload before duplicating.")
                    kind=source['kind'] if source else body.get('kind')
                    if kind not in ('tour','rotation'): raise ValueError('Choose Tour or Rotation.')
                    series=body.get('series')
                    if type(series) is not int or not 6000<=series<=9998: raise ValueError('Mission series must be 6000–9998.')
                    position=body.get('position',100)
                    if type(position) is not int or not 0<=position<=100000: raise ValueError('Display order must be a whole number from 0 to 100000.')
                    item={'id':pid,'kind':kind,'series':series}
                    terms = store.validate(item, body.get("terms", store.definition_terms(source) if source else None), context, con)
                    if action == "duplicate":
                        store.require_available_numbers(con, context, item, terms["legs"])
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
                        allowed={'save':('draft','published'),'publish':('draft',),'retire':('published','draft'),'restore':('retired',)}
                        if action not in allowed or old['state'] not in allowed[action]:
                            raise ValueError('That lifecycle transition is not allowed. Reload the programme and try again.')
                        state={'save':'draft','publish':'published','retire':'retired','restore':'published'}.get(action)
                        if not state: raise ValueError('Unknown programme action.')
                        published=next((p for p in store.catalogue(con,False) if p['id']==pid),None)
                        if action == "retire":
                            if not published or published["state"] != "published":
                                raise ValueError("Only a published programme can be retired.")
                            terms, pos = store.definition_terms(published), published["position"]
                        else:
                            if body.get("series", old["series"]) != old["series"]:
                                raise ValueError("The programme series is fixed. Duplicate it to allocate new mission numbers.")
                            terms = store.validate(old, body.get("terms", store.definition_terms(old)),
                                                   context, con, state == "published")
                            if published and terms["legs"] != published["legs"]:
                                raise ValueError("Published sector identity is permanent. Duplicate the programme to change its route.")
                            pos = body.get("position", old["position"])
                            if state == "published":
                                store.reserve_legs(con, old, terms["legs"])
                        if type(pos) is not int or not 0<=pos<=100000: raise ValueError('Display order must be a whole number from 0 to 100000.')
                        rev=old['revision']+1; now=time.time()
                        con.execute('INSERT INTO operational_programme_revision VALUES(?,?,?,?,?,?,?)',(pid,rev,state,pos,json.dumps(terms,allow_nan=False),actor,now))
                        if state in ('published','retired'):
                            con.execute('UPDATE operational_programme SET current_revision=? WHERE id=?',(rev,pid))
                        con.execute('INSERT INTO operational_programme_audit(programme_id,revision,action,actor,occurred) VALUES(?,?,?,?,?)',(pid,rev,action,actor,now))
                con.commit()
            return jsonify(ok=True,revision=rev)
        except store.Conflict as e: return jsonify(error=str(e)),409
        except (ValueError,TypeError,KeyError) as e: return jsonify(error=str(e)),400
    app.register_blueprint(bp)
