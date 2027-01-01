"""Staff-reviewed untracked flights. No telemetry or score. On approval, staff may also complete the flight:
deliver its booked cargo, move the aircraft and pilot to the arrival airport and close the booking."""
import base64, binascii, json, re, time
from datetime import datetime, timezone
import pirep_telemetry

from flask import request, jsonify, Response

import acmi_fleet
import relief


class ManualReportValidationError(ValueError):
    """A report field the pilot can correct before submitting again."""


def migrate(con):
    con.execute('CREATE TABLE IF NOT EXISTS manual_pirep_evidence (pirep_id INTEGER PRIMARY KEY, mime TEXT NOT NULL, image BLOB NOT NULL)')
    con.execute('''CREATE TABLE IF NOT EXISTS manual_pirep_booking_snapshots (
        pilot_id TEXT NOT NULL, booking_key TEXT NOT NULL, flight TEXT NOT NULL,
        dep TEXT NOT NULL, arr TEXT NOT NULL, aircraft TEXT NOT NULL, tail TEXT,
        booked_at REAL NOT NULL, PRIMARY KEY (pilot_id, booking_key))''')
    con.execute('CREATE INDEX IF NOT EXISTS idx_manual_booking_recent ON manual_pirep_booking_snapshots(pilot_id, booked_at DESC)')


def booking_summary(booking):
    mission = booking.get('mission') or {}
    dep = (mission.get('origin') or {}).get('icao')
    arr = (mission.get('destination') or {}).get('icao')
    booked_at = booking.get('requested_at')
    if not all((booking.get('flight_number'), dep, arr, booking.get('aircraft'), booked_at)):
        return None
    return dict(flight=booking['flight_number'], dep=dep, arr=arr,
                aircraft=booking['aircraft'], tail=booking.get('airframe') or '',
                booked_at=float(booked_at), booking_key=str(booked_at))


def remember_booking(con, pilot_id, booking):
    """Retain only the booked route and aircraft, never telemetry or claimed flight times."""
    summary = booking_summary(booking)
    if summary:
        con.execute('''INSERT OR REPLACE INTO manual_pirep_booking_snapshots
            (pilot_id, booking_key, flight, dep, arr, aircraft, tail, booked_at)
            VALUES (?,?,?,?,?,?,?,?)''',
            (pilot_id, summary['booking_key'], summary['flight'], summary['dep'],
             summary['arr'], summary['aircraft'], summary['tail'], summary['booked_at']))
        if booking['mission'].get('soc') or booking['mission'].get('soc_basic'):
            import schedule_operations
            schedule_operations.remember(con, pilot_id, booking)


def review(va, report_id, body):
    import auth
    if not auth.is_staff():
        return jsonify(error='Staff only.'), 403
    with va.C['db']() as con:
        con.execute('BEGIN IMMEDIATE')
        r = con.execute('SELECT * FROM pireps WHERE id=?', (report_id,)).fetchone()
        if not r or r['source'] != 'Manual':
            return None
        if r['review_status'] != 'Pending':
            return jsonify(error='This manual report has already been reviewed.'), 409
        action = body.get('action')
        note = str(body.get('note') or '').strip()
        if action not in ('accept', 'reject') or not 5 <= len(note) <= 500:
            return jsonify(error='Choose accept or reject and enter a review note (5–500 characters).'), 400
        d = json.loads(r['detail'])
        d['manual']['reviewer'] = va.current_pilot_id()
        if action == 'accept':
            if (d.get('soc') or d.get('soc_rotation')) and not body.get('complete_flight'):
                return jsonify(error='Confirm completion of the booked dated sector before accepting.'), 400
            rank = va.career(r['pilot_id'], con)['rank']
            pay = va.flight_pay(r['block_min'], rank, 0)
            va.add_tx(r['pilot_id'], 'flight_pay', pay['flight_pay'], 'Manual flight approved: '+r['flight_number'], report_id, con)
            d['manual']['basic_pay'] = pay['flight_pay']
            if body.get('complete_flight'):
                completed = complete(con, r)
                if completed.get("aircraft_restriction"):
                    con.rollback()
                    return jsonify(error=completed["aircraft_restriction"]), 409
                if d.get('soc_rotation') and not completed['booking_closed']:
                    con.rollback()
                    return jsonify(error="The rotation sector no longer matches its booking."), 409
                d['manual']['completed'] = completed
        con.execute('UPDATE pireps SET review_status=?,review_note=?,reviewed_at=?,detail=? WHERE id=?',
                    ('Accepted' if action=='accept' else 'Rejected',note,time.time(),pirep_telemetry.serialize_detail(d),report_id))
        if action == 'reject' and (d.get('soc') or d.get('soc_rotation')):
            con.execute("UPDATE pireps SET booking_key=NULL WHERE id=?", (report_id,))
    return jsonify(ok=True)


def complete(con, r):
    """Staff ticked "deliver the cargo and move the aircraft": what the flight would have done had ACARS been running."""
    import cargo_network
    import maintenance as mx
    import maintenance_planning as planning
    import va
    r = dict(r)
    pilot, dep, arr, now = r['pilot_id'], r['dep'], r['arr'], time.time()
    out = {'cargo': 0, 'booking_closed': False, 'aircraft_moved': False, 'pilot_moved': False}
    row = con.execute('SELECT data FROM bookings WHERE pilot_id=?', (pilot,)).fetchone()
    booking = json.loads(row['data']) if row else None
    m = (booking or {}).get('mission') or {}
    manual = (json.loads(r.get('detail') or '{}').get('manual') or {})
    matching_at = manual.get('booking_at')
    if r.get('booking_key') is not None and (not booking or str(booking.get('requested_at')) != r['booking_key']):
        return out
    if matching_at is not None and (not booking or booking.get('requested_at') != matching_at):
        return out
    matches = (booking and (m.get('origin') or {}).get('icao') == dep and (m.get('destination') or {}).get('icao') == arr
               and booking.get('flight_number') == r['flight_number'] and booking.get('aircraft') == r['aircraft']
               and booking.get('airframe') in (None, r['registration'])
               and (booking.get('requested_at') or 0) <= r['filed_at'])
    if booking and not matches:
        return out
    frame = con.execute("""SELECT * FROM airframes WHERE reg=? AND type=? AND location=?
        AND (asset_id=? OR (? IS NULL AND legacy_history=1))""",
                        (r['registration'], r['aircraft'], dep, r['asset_id'], r['asset_id'])).fetchone()
    if frame:
        held = bool(matches and booking.get("airframe") == frame["reg"])
        leg = dict(m, target_block_min=r["block_min"], origin={"icao": dep}, destination={"icao": arr})
        expected = ("Available", "Booked") if held else ("Available",)
        problem = "The reported aircraft is " + frame["status"].lower() + "." if frame["status"] not in expected else None
        if not problem and (not held and va.airframe_has_booking(con, frame["reg"])):
            problem = "An existing booking or Otto operation holds this aircraft."
        if not problem:
            problem = planning.dispatch_problem(con, dict(frame), leg, va.C, va.C["settings"](), now, held=held)
        if problem:
            return dict(out, aircraft_restriction=problem)
    if matches:
        event_id = relief.event_key(m)
        if event_id and (matching_at != booking["requested_at"] or manual.get("departed", 0) < matching_at):
            return out
        if matching_at is None and r.get('booking_key') is None:
            # Legacy manual requests had no booking identity. Only complete a held commitment if
            # its own saved snapshot is the sole matching booking known before the report.
            history = con.execute("""SELECT booking_key FROM manual_pirep_booking_snapshots
                WHERE pilot_id=? AND flight=? AND dep=? AND arr=? AND aircraft=? AND (tail IS NULL OR tail='' OR tail=?)
                AND booked_at<=? LIMIT 2""",
                                  (pilot, r['flight_number'], dep, arr, r['aircraft'], r['registration'],
                                   r['filed_at'])).fetchall()
            if len(history) != 1 or history[0]['booking_key'] != str(booking['requested_at']):
                return out
        filed = con.execute("SELECT 1 FROM pireps WHERE pilot_id=? AND booking_key=? AND id!=?",
                            (pilot, str(booking.get('requested_at') or ''), r['id'])).fetchone()
        if filed:
            return out
        remember_booking(con, pilot, booking)
        if (booking.get('dispatch') or {}).get('shipments'):
            cargo_network.record_flight(con, booking, {'arr': arr, 'status': 'Delivered', 'flight_number': r['flight_number']}, r['id'], pilot)
            out['cargo'] = con.execute("SELECT COUNT(*) FROM cargo_movements WHERE pirep_id=? AND event_type='FLIGHT_ARRIVAL'", (r['id'],)).fetchone()[0]
        if cargo_network.booking_retains_cargo(con, cargo_network.booking_cargo_key(booking, pilot)):
            raise ValueError("Booked cargo remains in this booking's custody. Review cargo before closing it.")
        if event_id:
            import economics
            con.execute("UPDATE pireps SET payload_lbs=? WHERE id=?",
                        (economics.manifested_payload_lbs(booking, 0), r["id"]))
            relief.record_flight(con, r["id"], m)
        if rotation := m.get("soc_rotation"):
            import schedule_rotations
            payload = sum(line["weight_lbs"] for line in (booking.get("dispatch") or {}).get("shipments", ()))
            actual_arrival = manual.get("departed", r["filed_at"]) + r["block_min"]*60
            schedule_rotations.settle(con, rotation["id"], rotation["index"], r["id"], "completed",
                                      int(actual_arrival), payload=round(payload))
            con.execute("UPDATE pireps SET payload_lbs=? WHERE id=?", (round(payload), r["id"]))
        con.execute('DELETE FROM bookings WHERE pilot_id=? AND requested_at=?', (pilot, booking['requested_at']))
        out['booking_closed'] = True
    rotation_id = (m.get("soc_rotation") or {}).get("id") if matches else None
    if frame and not va.airframe_has_booking(con, r['registration'], rotation=rotation_id):
        # Only the supplied block duration is historical. Estimate airborne time
        # using the same 25-minute taxi allowance as estimated Otto flights.
        minutes = max(0, r['block_min'] - 25)
        va.apply_airframe_movement(con, frame, arr, minutes, r['flight_number'], now,
                                  pilot_id=pilot, pirep_id=r['id'], manual=True,
                                  legacy_ferry=bool(m.get("heavy_check")))
        out['aircraft_moved'] = True
        out['estimated_airborne_min'] = minutes
    out['pilot_moved'] = bool(con.execute("UPDATE pilots SET location=? WHERE id=? AND (location=? OR location IS NULL OR location='')", (arr, pilot, dep)).rowcount)
    return out


def register(app, va):
    import auth
    import schedule_operations as dated

    @app.get('/api/manual-pireps/latest-flight')
    def latest_flight():
        if not auth.current():
            return jsonify(error='Please sign in.'), 401
        pilot_id = va.current_pilot_id()
        cutoff = time.time() - 30 * 86400
        with va.C['db']() as con:
            candidates = []
            current = con.execute('SELECT data FROM bookings WHERE pilot_id=?', (pilot_id,)).fetchone()
            if current:
                summary = booking_summary(json.loads(current['data']))
                if summary:
                    summary['source'] = 'current PAC booking'
                    candidates.append(summary)
            for row in con.execute('''SELECT * FROM manual_pirep_booking_snapshots
                    WHERE pilot_id=? AND booked_at>=? ORDER BY booked_at DESC LIMIT 20''', (pilot_id, cutoff)):
                summary = dict(row)
                summary['source'] = 'recent PAC booking'
                candidates.append(summary)
            for summary in sorted(candidates, key=lambda item: item['booked_at'], reverse=True):
                if summary['booked_at'] < cutoff:
                    continue
                filed = con.execute('''SELECT id FROM pireps WHERE pilot_id=? AND flight_number=?
                    AND dep=? AND arr=? AND aircraft=? AND filed_at>=?
                    AND review_status!='Rejected' LIMIT 1''',
                    (pilot_id, summary['flight'], summary['dep'], summary['arr'],
                     summary['aircraft'], summary['booked_at'])).fetchone()
                if not filed:
                    return jsonify({key: summary[key] for key in
                                    ('flight', 'dep', 'arr', 'aircraft', 'tail', 'booked_at', 'source')})
        return jsonify(error='No recent unreported PAC booking was found. You can still enter the flight details manually.'), 404

    @app.post('/api/manual-pireps')
    def submit():
        if not auth.current():
            return jsonify(error='Please sign in.'),401
        if request.content_length and request.content_length > 3000000:
            return jsonify(error='Screenshot must be under 2 MB.'),413
        b=request.get_json(silent=True)
        if not isinstance(b,dict): return jsonify(error='Invalid report.'),400
        try:
            def field(k,lo,hi):
                v=b.get(k,'')
                if not isinstance(v,str) or not lo<=len(v.strip())<=hi: raise ManualReportValidationError('Check '+k.replace('_',' ')+'.')
                return v.strip()
            flight=field('flight',2,12).upper();dep=field('dep',4,4).upper();arr=field('arr',4,4).upper()
            if not re.fullmatch('[A-Z0-9-]+',flight): raise ManualReportValidationError('Use letters and numbers for the flight number.')
            if dep==arr or dep not in va.C['AIRPORTS'] or arr not in va.C['AIRPORTS']: raise ManualReportValidationError('Choose two different known ICAO airports.')
            aircraft=field('aircraft',2,20);tail=field('tail',2,20).upper()
            if aircraft not in va.C['FLEET']: raise ManualReportValidationError('Choose a PAC aircraft type.')
            reason=field('reason',10,2000);evidence_note=field('evidence_note',0,2000)
            try: minutes=float(b.get('minutes',0))
            except (TypeError,ValueError): raise ManualReportValidationError('Enter block time in whole minutes (5–1440).')
            if not 5<=minutes<=1440 or not minutes.is_integer(): raise ManualReportValidationError('Enter block time in whole minutes (5–1440).')
            try: start=datetime.fromisoformat(field('departed',16,25).replace('Z','+00:00'))
            except ValueError: raise ManualReportValidationError('Enter a valid UTC departure date and time.')
            if start.tzinfo is None: start=start.replace(tzinfo=timezone.utc)
            start=start.timestamp();now=time.time()
            if not now-30*86400<=start<=now or start+minutes*60>now: raise ManualReportValidationError('Enter a completed flight within the last 30 days, in UTC.')
            image=None;mime=None
            raw=b.get('screenshot') or ''
            if raw:
                if not isinstance(raw,str) or len(raw)>2800000: raise ManualReportValidationError('Screenshot must be under 2 MB.')
                try:
                    head,encoded=raw.split(',',1)
                    if not head.startswith('data:') or not head.endswith(';base64'): raise ValueError()
                    image=base64.b64decode(encoded,validate=True)
                except (ValueError,binascii.Error): raise ManualReportValidationError('Use a valid PNG, JPEG or WebP screenshot.')
                if len(image)>2*1024*1024: raise ManualReportValidationError('Screenshot must be under 2 MB.')
                # FileReader may not know the file's MIME type. Verify the bytes instead.
                if image.startswith(b'\x89PNG\r\n\x1a\n'): mime='image/png'
                elif image.startswith(b'\xff\xd8\xff'): mime='image/jpeg'
                elif image.startswith(b'RIFF') and image[8:12]==b'WEBP': mime='image/webp'
                else: raise ManualReportValidationError('Use a PNG, JPEG or WebP screenshot.')
        except ManualReportValidationError as exc:
            return jsonify(error=str(exc)),400
        except (ValueError,TypeError,OverflowError,binascii.Error):
            return jsonify(error='Check the flight details: valid airports/type, UTC departure within 30 days, completed block time (5–1440 minutes), a reason of 10–2000 characters, and optional PNG/JPEG under 2 MB.'),400
        pid=va.current_pilot_id()
        with va.C['db']() as con:
            con.execute('BEGIN IMMEDIATE')
            frame=con.execute('SELECT type,asset_id FROM airframes WHERE reg=?',(tail,)).fetchone()
            if not frame or frame['type']!=aircraft: return jsonify(error='Tail number must match the selected PAC aircraft type.'),400
            if acmi_fleet.committed(con, frame['asset_id']):
                return jsonify(error=acmi_fleet.RESTRICTED), 409
            if con.execute("SELECT COUNT(*) FROM pireps WHERE pilot_id=? AND source='Manual' AND review_status='Pending'",(pid,)).fetchone()[0]>=5:
                return jsonify(error='You already have five manual reports awaiting review.'),409
            for r in con.execute('SELECT detail,filed_at FROM pireps WHERE pilot_id=? AND dep=? AND arr=? AND aircraft=?',(pid,dep,arr,aircraft)):
                d=json.loads(r['detail'] or '{}');out=(d.get('manual') or {}).get('departed') or (d.get('oooi') or {}).get('out')
                if out and abs(float(out)-start)<1800: return jsonify(error='A report already exists for this flight. Ask staff to review it.'),409
            detail={'manual':{'departed':start,'submitted':now,'reason':reason,'evidence_note':evidence_note,'has_screenshot':bool(image)},'oooi':{},'breakdown':[]}
            data=dict(filed_at=now,mission_id='MANUAL',mission_title='Manual flight report',category='Manual',flight_number=flight,aircraft=aircraft,registration=tail,airframe=tail,asset_id=frame['asset_id'],dep=dep,arr=arr,planned_arr=arr,block_min=minutes,flight_min=None,distance_nm=None,fuel_used_lbs=None,payload_lbs=0,landing_rate=None,landing_g=None,score=None,grade='Unscored',status='Manual',points=0,demo=0,source='Manual',remarks=reason,detail=pirep_telemetry.serialize_detail(detail),pilot_id=pid,review_status='Pending',flags=json.dumps(['Manual report: no ACARS telemetry. Staff review required.']),bonus_points=0,revenue=None,cost=None,profit=None)
            held = con.execute("SELECT data FROM bookings WHERE pilot_id=?", (pid,)).fetchone()
            booking = json.loads(held[0]) if held else {}
            mission = booking.get("mission") or {}
            sector = mission.get("soc")
            match = (flight, dep, arr, aircraft, tail)
            # A report may reach PAC after its reservation was automatically released. Keep it
            # out of the ordinary settlement path until Staff reconcile the flight evidence.
            current_at = booking.get("requested_at")
            if con.execute("""SELECT 1 FROM flight_interventions i
                JOIN manual_pirep_booking_snapshots h ON h.pilot_id=i.pilot_id
                  AND h.booked_at=json_extract(i.detail,'$.booking_key')
                WHERE i.pilot_id=? AND i.action='automatically_expired' AND json_valid(i.detail)
                  AND (h.flight,h.dep,h.arr,h.aircraft)=(?,?,?,?)
                  AND COALESCE(NULLIF(h.tail,''),?)=? AND h.booked_at<=? AND i.at>=?
                  AND h.booked_at>=COALESCE(?,0) LIMIT 1""",
                (pid, flight, dep, arr, aircraft, tail, tail, start, start,
                 current_at if current_at is not None and current_at <= start else None)).fetchone():
                return jsonify(error="This report matches an expired booking. Contact Flight Support to review the flight evidence."), 409
            if (sector and match ==
                    (sector["number"], sector["origin"], sector["destination"], booking["aircraft"], booking["airframe"])):
                if booking["requested_at"] > start:
                    return jsonify(error="The recorded departure precedes this dated booking."),409
                window = dated.departure_window(con, sector, dated.policy(va.C["settings"]()), start)
                if error := dated.departure_error(sector, window):
                    return jsonify(error=error),409
                key = str(booking["requested_at"])
                if con.execute("SELECT 1 FROM pireps WHERE pilot_id=? AND booking_key=?", (pid,key)).fetchone():
                    return jsonify(error="A report already exists for this dated flight."),409
                detail["soc"] = sector
                data.update(mission_id=mission["id"], mission_title=mission["title"],
                            detail=pirep_telemetry.serialize_detail(detail), booking_key=key)
            elif (basic := mission.get("soc_basic")) and match == (
                    booking["flight_number"], mission["origin"]["icao"], mission["destination"]["icao"],
                    booking["aircraft"], booking.get("airframe")):
                if booking["requested_at"] > start:
                    return jsonify(error="The recorded departure precedes this Basic booking."),409
                key = str(booking["requested_at"])
                if con.execute("SELECT 1 FROM pireps WHERE pilot_id=? AND booking_key=?", (pid,key)).fetchone():
                    return jsonify(error="A report already exists for this Basic booking."),409
                detail["soc_basic"] = basic
                data.update(mission_id=mission["id"], mission_title=mission["title"],
                            detail=pirep_telemetry.serialize_detail(detail), booking_key=key)
            elif not (booking and not sector and match == (
                    booking["flight_number"], mission["origin"]["icao"], mission["destination"]["icao"],
                    booking["aircraft"], booking.get("airframe"))):
                if con.execute("""SELECT 1 FROM manual_pirep_booking_snapshots h JOIN soc_cancellation c
                    ON h.soc IS NOT NULL AND json_extract(h.soc,'$.id')=c.id
                    WHERE h.pilot_id=? AND (h.flight,h.dep,h.arr,h.aircraft,h.tail)=(?,?,?,?,?)
                    AND h.booked_at<=? AND c.dep BETWEEN ? AND ? LIMIT 1""",
                    (pid,*match,start,start-dated.MAX_DEPARTURE_HOURS*3600,start+dated.MAX_BOOKING_HOURS*3600)).fetchone():
                    return jsonify(error="This matches a cancelled dated booking. Ask Staff to review the flight evidence."),409
            if data.get("booking_key") and mission.get("soc_rotation"):
                detail["soc_rotation"] = mission["soc_rotation"]
            if (booking.get("requested_at") is not None and booking.get("airframe") in (None, tail)
                    and match[:4] == (booking.get("flight_number"), (mission.get("origin") or {}).get("icao"),
                                      (mission.get("destination") or {}).get("icao"), booking.get("aircraft"))):
                detail["manual"]["booking_at"] = booking["requested_at"]
                data["detail"] = pirep_telemetry.serialize_detail(detail)
            keys=list(data);cur=con.execute('INSERT INTO pireps ('+','.join(keys)+') VALUES ('+','.join('?' for _ in keys)+')',list(data.values()));rid=cur.lastrowid
            if image: con.execute('INSERT INTO manual_pirep_evidence VALUES (?,?,?)',(rid,mime,image))
        return jsonify(ok=True,id=rid),201

    @app.get('/api/manual-pireps/<int:rid>/evidence')
    def evidence(rid):
        if not auth.current(): return jsonify(error='Please sign in.'),401
        with va.C['db']() as con:
            r=con.execute('SELECT p.pilot_id,e.mime,e.image FROM manual_pirep_evidence e JOIN pireps p ON p.id=e.pirep_id WHERE p.id=?',(rid,)).fetchone()
        if not r or (r['pilot_id']!=va.current_pilot_id() and not auth.is_staff()): return jsonify(error='Not found.'),404
        return Response(r['image'],mimetype=r['mime'],headers={'Cache-Control':'private, no-store','X-Content-Type-Options':'nosniff','Content-Disposition':'inline; filename="flight-evidence"'})
