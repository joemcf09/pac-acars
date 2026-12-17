"""Read-only, on-demand network snapshots for full Staff."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from threading import Lock
import time

from flask import jsonify, request

import heavy_check
import network_stats
import training
import va

DAY = network_stats.DAY
PERIODS = (7, 30, 90)
TTL = 30 * 60
RETRY = 30
BUSY_TIMEOUT = 0.075
BUDGET = 0.5
WRITER_CHECK_INTERVAL = 0.025
# Older SQLite builds support CTEs and let the query planner decide their evaluation strategy.
MATERIALIZED = 'MATERIALIZED' if sqlite3.sqlite_version_info >= (3, 35) else ''

# Match the official career and leaderboards. The completed subset also excludes incidents.
OFFICIAL = "demo=0 AND review_status='Accepted' AND filed_at>=? AND filed_at<?"
COMPLETED = "status IN ('Delivered','Delivered late','Diverted','Manual')"
WAITING = "status IN ('AT_STATION','HELD_AT_STATION') AND reserved_booking_key IS NULL"
DELIVERED = "status IN ('DELIVERED','DELIVERED_LATE')"
MAINTENANCE = ('Maintenance', 'Inspection', 'A-check due', 'Damaged', heavy_check.DUE, heavy_check.IN_CHECK)
ACTIVE = "status IS NOT 'Retired'"


def known_station(field):
    return f"length({field})=4 AND {field} NOT GLOB '*[^A-Z0-9]*'"


def history_and_stations(con, tables, start, now, days):
    step = 7 if days == 90 else 1
    has_history = 'pireps' in tables
    ctes, movements, sections, params = [], [], [], []
    if has_history:
        nonfreight = ('ferry', *sorted(training.TRAINING_CATEGORIES))
        marks = ','.join('?' for _ in nonfreight)
        # Read the indexed PIREP range once. Reuse compact completed legs for the four groupings.
        ctes.extend([f"""reports AS {MATERIALIZED} (
            SELECT pilot_id, block_min, dep, arr, {COMPLETED} completed,
                CAST((filed_at-?) / ? AS INTEGER) bucket,
                CASE WHEN lower(trim(COALESCE(category,''))) IN ({marks})
                    OR mission_id=? OR mission_id GLOB 'TR-*' THEN 0 ELSE payload_lbs END freight
            FROM pireps WHERE {OFFICIAL})""",
            f"legs AS {MATERIALIZED} (SELECT dep, arr, bucket, freight FROM reports WHERE completed)",
            f"""lanes AS (SELECT dep, arr, COUNT(*) flights, SUM(freight) lbs FROM legs
                WHERE freight>0 AND dep!=arr AND {known_station('dep')} AND {known_station('arr')}
                GROUP BY dep, arr ORDER BY lbs DESC, dep, arr LIMIT 10)"""])
        params.extend((start, step * DAY, *nonfreight, va.CHECKRIDE_ID, start, now))
        sections.extend([
            """SELECT 'history' section, json_object('accepted_reports',COUNT(*), 'pilots',COUNT(DISTINCT pilot_id),
                'missing_block',COUNT(*)-COUNT(block_min), 'minutes',SUM(block_min),
                'flights',COUNT(CASE WHEN completed THEN 1 END),
                'missing_payload',COUNT(CASE WHEN completed AND freight IS NULL THEN 1 END),
                'freight_lbs',SUM(CASE WHEN completed THEN freight END)) data FROM reports""",
            """SELECT 'activity', json_object('bucket',bucket,'flights',COUNT(*)) FROM legs GROUP BY bucket""",
            """SELECT 'lane', json_object('dep',dep, 'arr',arr, 'flights',flights, 'lbs',lbs) FROM lanes""",
        ])
        movements.extend(["SELECT dep, COUNT(*), 0, 0, 0, 0 FROM legs GROUP BY dep",
                          "SELECT arr, 0, COUNT(*), 0, 0, 0 FROM legs GROUP BY arr"])
    if 'airframes' in tables:
        movements.append(f"SELECT location, 0, 0, COUNT(*), 0, 0 FROM airframes WHERE {ACTIVE} GROUP BY location")
    if 'cargo_shipments' in tables:
        movements.append(f"""SELECT current_station, 0, 0, 0, COUNT(*), SUM(gross_weight_lbs)
            FROM cargo_shipments WHERE {WAITING} GROUP BY current_station""")
    if movements:
        ctes.extend([f"movements(icao,dep,arr,tails,shipments,lbs) AS ({' UNION ALL '.join(movements)})",
                     f"""stations AS (SELECT icao, SUM(dep) departures, SUM(arr) arrivals, SUM(tails) aircraft,
                         SUM(shipments) waiting_shipments, SUM(lbs) waiting_lbs FROM movements WHERE {known_station('icao')}
                         GROUP BY icao ORDER BY waiting_lbs DESC, SUM(dep)+SUM(arr) DESC, aircraft DESC, icao LIMIT 20)"""])
        sections.append("""SELECT 'station', json_object('icao',icao, 'departures',departures, 'arrivals',arrivals,
            'aircraft',aircraft, 'waiting_shipments',waiting_shipments, 'waiting_lbs',waiting_lbs) FROM stations""")
    if not sections:
        return None, [], [], []

    grouped = {'history': [], 'activity': [], 'lane': [], 'station': []}
    query = f"WITH {', '.join(ctes)} {' UNION ALL '.join(sections)}"
    for section, data in con.execute(query, params):
        grouped[section].append(json.loads(data))
    rows = grouped['station']
    for row in rows:
        for table, fields in (('pireps', ('departures', 'arrivals')), ('airframes', ('aircraft',)),
                              ('cargo_shipments', ('waiting_shipments', 'waiting_lbs'))):
            if table not in tables:
                row.update(dict.fromkeys(fields))
    if not has_history:
        return None, [], [], rows

    totals = grouped['history'][0]
    minutes = totals.pop('minutes')
    totals['block_hours'] = round(minutes / 60, 2) if minutes is not None else (0 if totals['accepted_reports'] == 0 else None)
    if not totals['flights']:
        totals['freight_lbs'] = 0
    counts = {entry['bucket']: entry['flights'] for entry in grouped['activity']}
    activity = [{'start': start + offset * DAY, 'days': min(step, days - offset),
                 'flights': counts.get(offset // step, 0)} for offset in range(0, days, step)]
    return totals, activity, grouped['lane'], rows


def cargo(con, start, now):
    # The ledger has one row per shipment, independent of the number of flight legs.
    counts = dict(con.execute(f"""SELECT COUNT(CASE WHEN {DELIVERED} AND updated_at>=? AND updated_at<? THEN 1 END) delivered,
        COUNT(CASE WHEN status='DELIVERED' AND updated_at>=? AND updated_at<? THEN 1 END) on_time,
        COUNT(CASE WHEN {WAITING} THEN 1 END) waiting_shipments,
        COALESCE(SUM(CASE WHEN {WAITING} THEN gross_weight_lbs END),0) waiting_lbs
        FROM cargo_shipments WHERE {DELIVERED} OR {WAITING}""", (start, now, start, now)).fetchone())
    delivered = counts['delivered']
    on_time = counts.pop('on_time')
    return counts | {'on_time_pct': round(100 * on_time / delivered, 1) if delivered else None}


def fleet(con, has_aog):
    marks = ','.join('?' for _ in MAINTENANCE)
    aog = ''
    join = ''
    if has_aog:
        aog = "WHEN cases.reg IS NOT NULL THEN 'aog'"
        join = "LEFT JOIN (SELECT DISTINCT reg FROM aog_cases WHERE status IN ('awaiting_parts','repairing')) cases ON cases.reg=a.reg"
    counts = dict(con.execute(f"""SELECT CASE {aog} WHEN a.status='Available' THEN 'available'
        WHEN a.status='Booked' THEN 'assigned' WHEN a.status IN ({marks}) THEN 'maintenance'
        ELSE 'other' END bucket, COUNT(*) FROM airframes a {join} WHERE a.{ACTIVE} GROUP BY bucket""", MAINTENANCE))
    return {'total': sum(counts.values()), 'aog': counts.get('aog', 0) if has_aog else None,
            **{key: counts.get(key, 0) for key in ('available', 'assigned', 'maintenance', 'other')}}


def observations(rows, cargo_counts, aircraft):
    items = []
    if rows and cargo_counts and cargo_counts['waiting_lbs'] and rows[0]['waiting_lbs']:
        items.append({'kind': 'cargo', 'icao': rows[0]['icao'],
                      'share': round(100 * rows[0]['waiting_lbs'] / cargo_counts['waiting_lbs'], 1)})
    if aircraft and (aircraft['maintenance'] or aircraft['aog']):
        items.append({'kind': 'maintenance', 'maintenance': aircraft['maintenance'], 'aog': aircraft['aog']})
    if rows:
        imbalance = max(rows, key=lambda row: abs((row['arrivals'] or 0) - (row['departures'] or 0)))
        if imbalance['arrivals'] != imbalance['departures']:
            items.append({'kind': 'imbalance', 'icao': imbalance['icao'], 'arrivals': imbalance['arrivals'],
                          'departures': imbalance['departures']})
        concentration = max(rows, key=lambda row: row['aircraft'] or 0)
        if aircraft and concentration['aircraft']:
            items.append({'kind': 'fleet', 'icao': concentration['icao'], 'aircraft': concentration['aircraft'],
                          'total': aircraft['total']})
    return items


def collect(path, days):
    now = time.time()
    start = int(now // DAY) * DAY - (days - 1) * DAY
    deadline = time.monotonic() + BUDGET
    uri = Path(path).resolve().as_uri() + '?mode=ro'
    with closing(sqlite3.connect(uri, uri=True, timeout=BUSY_TIMEOUT)) as con, \
            closing(sqlite3.connect(uri, uri=True, timeout=0)) as probe:
        check_at = time.monotonic() + WRITER_CHECK_INTERVAL

        def interrupted():
            nonlocal check_at
            clock = time.monotonic()
            if clock >= deadline:
                return True
            if clock < check_at:
                return False
            check_at = clock + WRITER_CHECK_INTERVAL
            # A pending commit in rollback-journal mode blocks new readers, but lets this read continue.
            # Release our transaction promptly so it does not hold up a booking or another write.
            try:
                probe.execute('PRAGMA schema_version').fetchone()
            except sqlite3.OperationalError:
                return True
            return False

        con.row_factory = sqlite3.Row
        con.set_progress_handler(interrupted, 1000)
        con.execute('BEGIN')  # Keep all aggregates on the same SQLite read snapshot.
        tables = {r[0] for r in con.execute("""SELECT name FROM sqlite_master WHERE type='table'
            AND name IN ('pireps','cargo_shipments','airframes','aog_cases')""")}
        totals, activity, lanes, rows = history_and_stations(con, tables, start, now, days)
        cargo_counts = cargo(con, start, now) if 'cargo_shipments' in tables else None
        aircraft = fleet(con, 'aog_cases' in tables) if 'airframes' in tables else None
    attention = observations(rows, cargo_counts, aircraft)
    if time.monotonic() >= deadline:
        raise TimeoutError('Dashboard analytics deadline exceeded')
    return {'days': days, 'snapshot_at': now, 'since': start, 'history': totals, 'activity': activity,
            'lanes': lanes, 'cargo': cargo_counts, 'fleet': aircraft, 'stations': rows, 'attention': attention}


class SnapshotCache:
    def __init__(self, load, logger):
        self.load = load
        self.logger = logger
        self.snapshots = {}
        self.refresh = Lock()
        self.retry_at = 0

    def get(self, days):
        now = time.monotonic()
        expires, snapshot = self.snapshots.get(days, (0, None))
        if now < expires:
            return snapshot, 'fresh'
        if now < self.retry_at:
            return snapshot, 'retry'
        if not self.refresh.acquire(blocking=False):
            return snapshot, 'refreshing'
        try:
            # A winning refresh can finish between our first read and acquiring the lock.
            now = time.monotonic()
            expires, snapshot = self.snapshots.get(days, (0, None))
            if now < expires:
                return snapshot, 'fresh'
            if now < self.retry_at:
                return snapshot, 'retry'
            try:
                result = self.load(days)
            except Exception as exc:
                self.retry_at = time.monotonic() + RETRY
                self.logger.warning('Network dashboard refresh failed (%s)', type(exc).__name__)
                return snapshot, 'retry'
            self.snapshots[days] = (time.monotonic() + TTL, result)
            return result, 'fresh'
        finally:
            self.refresh.release()


def register(app, context):
    import auth

    endpoint = '/api/staff/network-dashboard'
    cache = SnapshotCache(lambda days: collect(context['DB_PATH'], days), app.logger)

    @app.after_request
    def private_dashboard(response):
        if request.path == endpoint:
            response.headers['Cache-Control'] = 'private, no-store'
        return response

    @app.get(endpoint)
    def staff_network_dashboard():
        if not auth.is_staff():
            from contextlib import closing
            with closing(context['db']()) as con:
                if not auth.may_staff_path(con, auth.current(), request.path, request.method):
                    return jsonify(error='Staff access required.'), 403
        values = request.args.getlist('days') or ['30']
        if len(values) != 1 or values[0] not in ('7', '30', '90'):
            return jsonify(error='Choose a reporting period of 7, 30 or 90 days.'), 400
        snapshot, state = cache.get(int(values[0]))
        if snapshot is None:
            return jsonify(error='Network snapshot temporarily unavailable. Try again shortly.', state=state), 503
        return jsonify(snapshot | {'stale': state != 'fresh', 'state': state})
