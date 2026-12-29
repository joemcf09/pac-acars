"""PAC position-allocation exercise. Not an aircraft weight-and-balance approval."""
import copy
import time

import uld_load

SOURCE = 'https://www.boeing.com/content/dam/boeing/boeingdotcom/commercial/airports/acaps/737NG_REV_B.pdf'
MAIN_COUNTS = {'B738F': 10, 'B722F': 12}
PRESET_NAMES = {'B738F': '737 BCF simulation', 'B722F': '727-200F simulation'}

def main_positions(booking):
    """The movable main-deck positions: the verified 737/727 layouts, or the main deck PAC's dispatcher built for any
    other freighter."""
    a = booking.get('aircraft')
    if a in MAIN_COUNTS:
        return [f'M{i:02}' for i in range(1, MAIN_COUNTS[a] + 1)]
    return [str(x) for x in (((booking.get('dispatch') or {}).get('deck') or {}).get('main') or [])]


def describe(booking, revision):
    d = booking.get('dispatch') or {}
    return {'revision': revision, 'requested_at': booking['requested_at'],
            'flight': booking['flight_number'], 'airframe': booking.get('airframe'),
            'aircraft': booking.get('aircraft'), 'positions': d.get('positions', []),
            'source': SOURCE if booking.get('aircraft') == 'B738F' else None,
            'saved': d.get('load_plan'), 'signed': bool(booking.get('signed')),
            'main': main_positions(booking), 'aircraft_name': d.get('aircraft_name') or booking.get('aircraft'),
            'max_payload_lbs': (d.get('weights') or {}).get('max_payload_lbs'), 'deck': d.get('deck')}

def rearrange(booking, assignments):
    """Only reposition existing units, preserving weight, identity and all references."""
    aircraft = booking.get('aircraft')
    main = main_positions(booking)
    if not main:
        raise ValueError('This flight has no main-deck positions to plan.')
    d = copy.deepcopy(booking['dispatch'])
    units = d.get('positions', [])
    old = {p['pos']: p for p in units}
    if not isinstance(assignments, dict) or set(assignments) != set(old):
        raise ValueError('Submit exactly one assignment for every existing unit.')
    values = list(assignments.values())
    if any(not isinstance(v, str) for v in values) or len(set(values)) != len(values):
        raise ValueError('Each position can hold only one unit.')
    standard = set(main)
    for origin, target in assignments.items():
        # Compact and bulk units lack verified geometry: preserve their existing placement.
        if origin not in standard and target != origin:
            raise ValueError('Compact and lower-hold placements are fixed in this version.')
        if origin in standard and target not in standard:
            raise ValueError(f'Main-deck units must stay in positions {main[0]}–{main[-1]}.')
    if d.get("uld_position_limits") and any(
            not uld_load.position_allows(d, old[origin], target) for origin, target in assignments.items()):
        raise ValueError('A proposed position exceeds the frozen ULD contour or weight envelope.')
    if all(k == v for k, v in assignments.items()):
        return None
    for p in units:
        p['pos'] = assignments[p['pos']]
        limits = (d.get('uld_position_limits') or {}).get(p['pos'], {}).get('equipment', {}).get(p['uld'])
        if limits and 'allocations' in p:
            p.update(gross_limit_lbs=limits['gross_lbs'], volume_limit_m3=limits['cube_m3'])
    units.sort(key=lambda p:(not p['pos'].startswith('M'), p['pos']))
    for item in d.get('dg', []): item['pos'] = assignments.get(item['pos'], item['pos'])
    for item in d.get('onward', []): item['pos'] = assignments.get(item['pos'], item['pos'])
    for shipment in d.get('shipments', []):
        shipment['units'] = [assignments.get(pos, pos) for pos in shipment['units']]
        for unit in shipment.get('unit_details') or []:
            if not any(unit is p for p in units):
                unit['pos'] = assignments.get(unit['pos'], unit['pos'])
    d['load_plan'] = {'saved_at': time.time(), 'preset': PRESET_NAMES.get(aircraft, f'{aircraft} main-deck plan'),
                      'note': 'Position allocation only. CG, trim, contour, restraint, floor loading and DG segregation are not verified.'}
    return d


def ordered_positions(booking):
    """The units in loading order for a pilot copying them into an aircraft's own loader: main deck front to back
    (M01, M02…), then the lower holds forward to aft."""
    units = list(((booking or {}).get('dispatch') or {}).get('positions') or [])
    main = main_positions(booking or {})
    rank = {p: i for i, p in enumerate(main)}
    lower = {'FWD': 0, 'FWD BULK': 0, 'MID': 1, 'AFT': 2, 'AFT BULK': 2, 'BULK': 3}

    def key(u):
        pos = str(u.get('pos') or '')
        if pos in rank:
            return (0, rank[pos], pos)
        if pos.startswith('M'):
            return (0, len(rank) + int(''.join(c for c in pos if c.isdigit()) or 0), pos)
        return (1, lower.get(pos.upper(), 9), pos)
    return sorted(units, key=key)
