"""Shadow inventory. Each row follows the airframe's immutable asset ID."""
import logging
import math

from economics import LB_PER_GAL

LOG = logging.getLogger(__name__)
COLUMNS = {
    "fuel_onboard_lbs": "REAL",
    "fuel_value_usd": "REAL",
    "fuel_updated_at": "REAL",
    "fuel_observation_pirep_id": "INTEGER",
    "fuel_inventory_note": "TEXT",
}


def migrate(con):
    existing = {row[1] for row in con.execute("PRAGMA table_info(airframes)")}
    for name, sql_type in COLUMNS.items():
        if name not in existing:
            con.execute(f"ALTER TABLE airframes ADD COLUMN {name} {sql_type}")


def _quantity(value, ceiling):
    if type(value) in (int, float) and 0 <= value <= ceiling and math.isfinite(value):
        return value
    return None


def reconcile(previous, value, departure, arrival, price_gal):
    """Return informational arrival value in dollars and a diagnostic."""
    if arrival is None:
        return None, "Missing or invalid IN fuel"
    if departure is None or arrival > departure:
        return None, "Missing or inconsistent OUT fuel"
    if arrival == 0:
        return 0.0, "Empty tanks"
    if previous is None:
        previous, value = 0, 0
        note = "Estimated opening value"
    else:
        note = "Estimated weighted average value" if departure >= previous else "Estimated value after defueling"
    uplift = max(0, departure - previous)
    if previous > 0 and value is None:
        return None, "Retained fuel has unknown acquisition value"
    price = _quantity(price_gal, math.inf)
    if uplift and not price:
        return None, "No departure price for uplift"
    retained = value * min(1, departure / previous) if previous else 0
    value_at_arrival = (retained + uplift * (price or 0) / LB_PER_GAL) * (arrival / departure)
    return (round(value_at_arrival, 2), note) if math.isfinite(value_at_arrival) else (None, "Invalid acquisition value")


def _store(con, asset_id, at, quantity, value, pirep_id, note):
    con.execute("SAVEPOINT aircraft_fuel")
    try:
        con.execute("""UPDATE airframes SET fuel_onboard_lbs=?, fuel_value_usd=?, fuel_updated_at=?,
                    fuel_observation_pirep_id=?, fuel_inventory_note=? WHERE asset_id=?
                    AND (fuel_updated_at IS NULL OR fuel_updated_at<=?)""",
                    (quantity, value, at, pirep_id, note, asset_id, at))
    except Exception:
        con.execute("ROLLBACK TO aircraft_fuel")
        LOG.exception("Could not update fuel inventory for asset %s", asset_id)
    finally:
        con.execute("RELEASE aircraft_fuel")


def invalidate(con, asset_id, now, reason, pirep_id=None):
    _store(con, asset_id, now, None, None, pirep_id, reason)


def observe(con, row, p, rec, pirep_id, now, destination, ceiling):
    """Use recorder observations and the settled PIREP's departure price."""
    asset = row["asset_id"]
    try:
        if not asset or dict(row).get("ownership") not in (None, "", "owned"):
            return
        recorded = getattr(rec, "booking", {})
        if (recorded.get("airframe") != row["reg"] or recorded.get("asset_id") not in (None, asset)):
            invalidate(con, asset, now, "Recorder aircraft does not match filed aircraft", pirep_id)
            return
        times = getattr(rec, "oooi", {})
        arrived = _quantity(times.get("in"), now)
        departed = _quantity(times.get("out"), now)
        prior_at = row["fuel_updated_at"]
        if arrived and prior_at and arrived <= prior_at:
            if destination != row["location"]:
                invalidate(con, asset, now, "Movement with stale IN observation", pirep_id)
            return
        if not arrived:
            invalidate(con, asset, now, "Missing or invalid IN event", pirep_id)
            return
        fuel = getattr(rec, "fuel", {})
        # MTOW is a gross upper bound, including on types with no published fuel capacity in PAC.
        limit = _quantity(ceiling, math.inf) or 1_000_000
        arrival = _quantity(fuel.get("in"), limit)
        departure = _quantity(fuel.get("out"), limit) if departed and departed < arrived else None
        continuous = (row["location"] == p.get("dep") and (not prior_at or (departed and departed >= prior_at)))
        previous = row["fuel_onboard_lbs"] if continuous else None
        snapshot = (p.get("economics") or {}).get("fuel_pricing") or {}
        value, note = reconcile(previous, row["fuel_value_usd"], departure, arrival, snapshot.get("price"))
        _store(con, asset, arrived, arrival, value, pirep_id, note)
    except Exception:
        LOG.exception("Could not reconcile fuel inventory for asset %s, PIREP %s", asset, pirep_id)
        invalidate(con, asset, now, "Inventory reconciliation failed", pirep_id)
