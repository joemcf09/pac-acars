"""Campaign rules, indexed pilot PIREP attribution and closure reporting."""

import json
import re

from finance_reporting import MISSION_CATEGORIES

QUALIFY = """demo=0 AND review_status='Accepted' AND status!='Failed'
    AND payload_lbs>0 AND payload_lbs<10000000 AND filed_at>0
    AND pilot_id IS NOT NULL AND dep IS NOT NULL AND arr IS NOT NULL AND dep!=arr
    AND COALESCE(category,'') NOT IN ('Checkride','Type checkride','Ferry')
    AND (planned_arr IS NULL OR planned_arr='' OR planned_arr=arr)"""

OPERATIONS = {
    'Scheduled': ('Scheduled',),
    'ACMI': (),
    'Charter': ('Charter',),
    'Mission': MISSION_CATEGORIES,
    'Tour': ('Tour',),
    'Contract': ('Contract',),
}
MAX_TIERS = 5
RULES = frozenset(('origins', 'aircraft', 'families', 'operations', 'min_cargo_lbs',
                   'min_distance_nm', 'revenue_only', 'min_deliveries', 'min_participant_lbs',
                   'airport_targets', 'tiers'))
LEG_FIELDS = 'id,pilot_id,filed_at,dep,arr,aircraft,payload_lbs'


def airports_input(raw, airports, label, *, required=False):
    if (not isinstance(raw, list) or len(raw) > 40 or (required and not raw)
            or any(not isinstance(code, str) for code in raw)):
        raise ValueError(f'Choose {"1–40" if required else "up to 40"} {label} ICAO codes.')
    codes = sorted({code.strip().upper() for code in raw})
    if any(not re.fullmatch('[A-Z0-9]{3,4}', code) or code not in airports for code in codes):
        raise ValueError(f'Every {label} must be a known airport ICAO code.')
    return codes


def whole(value, label, maximum=10**9, minimum=0):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError(f'{label} must be a whole number from {minimum:,} to {maximum:,}.')
    return value


def cash(value):
    if type(value) not in (int, float) or not 0 <= value <= 10**6:
        raise ValueError('Each bonus must be between $0 and $1,000,000.')
    if round(value, 2) != value:
        raise ValueError('Use at most two decimal places for each bonus.')
    return value


def options_input(raw, options, label):
    if not isinstance(raw, list) or any(not isinstance(x, str) or x not in options for x in raw):
        raise ValueError(f'Choose supported {label} from the list.')
    return sorted(set(raw))


def rules_input(raw, airports, aircraft, families, dest, target):
    if not isinstance(raw, dict) or raw.keys() - RULES:
        raise ValueError('Use the supported campaign rules.')
    origins = airports_input(raw.get('origins', []), airports, 'origin')
    types = options_input(raw.get('aircraft', []), aircraft, 'aircraft types')
    selected_families = options_input(raw.get('families', []), families, 'aircraft families')
    operations = options_input(raw.get('operations', []), OPERATIONS, 'operations')
    airport_targets = raw.get('airport_targets', [])
    if not isinstance(airport_targets, list) or len(airport_targets) > 40:
        raise ValueError('Use at most 40 destination objectives.')
    targets = {}
    for entry in airport_targets:
        if not isinstance(entry, dict) or not isinstance(entry.get('airport'), str):
            raise ValueError('Enter an airport and a cargo target for each destination objective.')
        code = entry['airport'].strip().upper()
        if code not in dest or code in targets:
            raise ValueError('Each destination objective needs a different eligible destination.')
        targets[code] = whole(entry.get('target_lbs'), f'{code} target', minimum=1)
    if sum(targets.values()) > target:
        raise ValueError('Combined destination objectives cannot exceed the base objective.')
    raw_tiers = raw.get('tiers', [])
    if not isinstance(raw_tiers, list) or len(raw_tiers) > MAX_TIERS:
        raise ValueError(f'Use at most {MAX_TIERS} stretch objectives.')
    tiers, names, previous = [], set(), target
    for entry in raw_tiers:
        if not isinstance(entry, dict):
            raise ValueError('Enter a name, target and bonus for each stretch objective.')
        name, description = entry.get('name'), entry.get('description', '')
        if (not isinstance(name, str) or not 1 <= len(name.strip()) <= 60
                or name.strip().casefold() in names):
            raise ValueError('Use a unique stretch objective name of 1–60 characters.')
        if not isinstance(description, str) or len(description) > 300:
            raise ValueError('Stretch descriptions must be 300 characters or fewer.')
        pounds = whole(entry.get('target_lbs'), 'Stretch cargo target', minimum=previous + 1)
        tiers.append(dict(name=name.strip(), description=description.strip(), target_lbs=pounds,
                          reward_cash=cash(entry.get('reward_cash', 0))))
        names.add(name.strip().casefold())
        previous = pounds
    revenue_only = raw.get('revenue_only', False)
    if type(revenue_only) is not bool:
        raise ValueError('Choose whether to require recognized flight revenue.')
    eligible_types = set(types)
    for family in selected_families:
        eligible_types.update(families[family])
    settings = dict(origins=origins, aircraft=types, families=selected_families,
                    aircraft_codes=sorted(eligible_types), operations=operations,
                    min_cargo_lbs=whole(raw.get('min_cargo_lbs', 0), 'Minimum flight cargo', 9999999),
                    min_distance_nm=whole(raw.get('min_distance_nm', 0), 'Minimum flight distance', 100000),
                    revenue_only=revenue_only,
                    min_deliveries=whole(raw.get('min_deliveries', 0), 'Minimum deliveries', 100000),
                    min_participant_lbs=whole(raw.get('min_participant_lbs', 0), 'Minimum pilot cargo'),
                    airport_targets=[dict(airport=code, target_lbs=lbs) for code, lbs in targets.items()],
                    tiers=tiers)
    return {key: value for key, value in settings.items() if value}


def config(campaign):
    return json.loads(campaign['rules'] or '{}')


def wrapup(con, cid):
    return con.execute('SELECT * FROM cargo_campaign_wrapups WHERE campaign_id=?', (cid,)).fetchone()


def credit_query(campaign, *, frozen=False):
    if frozen:
        return f'SELECT {LEG_FIELDS} FROM cargo_campaign_deliveries WHERE campaign_id=?', [campaign['id']]
    # PIREPs are the persisted human-operation source. Otto releases and system
    # movements are recorded in separate tables even when a pilot acts as dispatcher.
    end = min(campaign['ends'], campaign['archived_at'] or campaign['ends'])
    terms = [QUALIFY, 'filed_at>=?', 'filed_at<?']
    params = [campaign['starts'], end]
    rules = config(campaign)
    for column, values in (('arr', json.loads(campaign['destinations'])), ('dep', rules.get('origins')),
                           ('aircraft', rules.get('aircraft_codes'))):
        if values:
            terms.append(f"{column} IN ({','.join('?' for _ in values)})")
            params.extend(values)
    ops = rules.get('operations', [])
    if ops:
        # The filed dated-sector snapshot identifies ACMI even though the
        # report category for that sector is also Scheduled.
        contract = "CASE WHEN json_valid(detail) THEN NULLIF(json_extract(detail,'$.soc.contract_id'),'') END"
        categories = [category for op in ops for category in OPERATIONS[op]]
        op_terms = []
        if 'ACMI' in ops:
            op_terms.append(f'{contract} IS NOT NULL')
        if categories:
            marks = ','.join('?' for _ in categories)
            op_terms.append(f'(category IN ({marks}) AND {contract} IS NULL)')
            params.extend(categories)
        terms.append(f"({' OR '.join(op_terms)})")
    for column, key in (('payload_lbs', 'min_cargo_lbs'), ('distance_nm', 'min_distance_nm')):
        if rules.get(key):
            terms.append(f'{column}>=?')
            params.append(rules[key])
    if rules.get('revenue_only'):
        terms.append('revenue>0')
    return f"SELECT {LEG_FIELDS} FROM pireps WHERE {' AND '.join(terms)}", params


def participant(rules, flights, pounds):
    return (flights > 0 and flights >= rules.get('min_deliveries', 0)
            and pounds >= rules.get('min_participant_lbs', 0))


def personal(con, source, pid):
    sql, args = source
    return con.execute(f'''SELECT COUNT(*) AS flights,COALESCE(SUM(payload_lbs),0) AS cargo_lbs
        FROM ({sql}) WHERE pilot_id=?''', (*args, pid)).fetchone()


def contributors(con, source):
    sql, args = source
    return [dict(row) for row in con.execute(f'''SELECT d.pilot_id AS id, COALESCE(p.name,d.pilot_id) AS name,
        d.cargo_lbs,d.flights FROM (
            SELECT pilot_id,SUM(payload_lbs) AS cargo_lbs,COUNT(*) AS flights
            FROM ({sql}) GROUP BY pilot_id
        ) d LEFT JOIN pilots p ON p.id=d.pilot_id ORDER BY d.cargo_lbs DESC,d.pilot_id''', args)]


def groups(con, source, dimension):
    sql, args = source
    return [dict(row) for row in con.execute(f'''SELECT {dimension} AS label,
        SUM(payload_lbs) AS cargo_lbs,COUNT(*) AS flights FROM ({sql})
        GROUP BY label ORDER BY label''', args)]


def progress(con, campaign, source, people):
    rules = config(campaign)
    flown = sum(p['cargo_lbs'] for p in people)
    baseline = campaign['baseline_lbs'] or 0
    total = flown + baseline
    target = campaign['target_lbs']
    airport_targets = rules.get('airport_targets', [])
    by_arr = {r['label']: r['cargo_lbs'] for r in groups(con, source, 'arr')} if airport_targets else {}
    airports = []
    for a in airport_targets:
        pounds = by_arr.get(a['airport'], 0)
        airports.append(dict(a, cargo_lbs=pounds, remaining_lbs=max(0, a['target_lbs'] - pounds),
                             achieved=pounds >= a['target_lbs']))
    goal = total >= target and all(a['achieved'] for a in airports)
    tiers = [dict(tier, achieved=goal and total >= tier['target_lbs']) for tier in rules.get('tiers', [])]
    count = sum(participant(rules, p['flights'], p['cargo_lbs']) for p in people)
    cash_base = campaign['reward_cash'] or 0
    cash_stretch = sum(t['reward_cash'] for t in tiers if t['achieved'])
    earned_cash = round((cash_base if goal else 0) + cash_stretch, 2)
    next_tier = next((t for t in tiers if not t['achieved']), None) if goal else None
    remaining = max(target - total, sum(a['remaining_lbs'] for a in airports), 0) if not goal else (
        next_tier['target_lbs'] - total if next_tier else 0)
    next_objective = 'Base objective' if not goal else (next_tier['name'] if next_tier else None)
    flights = sum(p['flights'] for p in people)
    return dict(cargo_lbs=total, flown_lbs=flown, flights=flights, pilots=len(people),
                avg_cargo_lbs=flown / flights if flights else 0,
                pct=min(100, round(total / target * 100, 1)), goal_met=goal,
                next_lbs=remaining, next_objective=next_objective, airports=airports, tiers=tiers, eligible_count=count,
                earned_cash=earned_cash, top=people[:5],
                liability=dict(base=round(cash_base * count, 2), stretch=round(cash_stretch * count, 2),
                               earned=round(earned_cash * count, 2),
                               maximum=round((cash_base + sum(t['reward_cash'] for t in tiers)) * count, 2)))


def phase(campaign, now):
    if campaign['state'] == 'draft':
        return 'Draft'
    if campaign['state'] == 'archived':
        return 'Archived'
    if now < campaign['starts']:
        return 'Upcoming'
    if now >= campaign['ends']:
        return 'Ended'
    return 'Active'


def objective_status(state, summary):
    if state in ('Draft', 'Upcoming'):
        return state
    if state in ('Archived', 'Ended'):
        if summary['goal_met'] is None:
            return 'Closed · Result unavailable'
        return 'Closed · Successful' if summary['goal_met'] else 'Closed · Objective not achieved'
    if not summary['goal_met']:
        return 'Active · Objective in progress'
    if not summary['tiers']:
        return 'Active · Base objective achieved'
    if all(t['achieved'] for t in summary['tiers']):
        return 'Active · All objectives achieved'
    if any(t['achieved'] for t in summary['tiers']):
        return 'Active · Stretch objective achieved'
    return 'Active · Base objective achieved'
