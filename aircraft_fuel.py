"""Aircraft fuel orders and acquisition costs by immutable asset ID."""
import logging
import math

from economics import LB_PER_GAL

LOG = logging.getLogger(__name__)
ACCOUNTING_SETTING = "fuel_inventory_accounting_enabled"
COLUMNS = {
    "fuel_onboard_lbs": "REAL",
    "fuel_value_usd": "REAL",
    "fuel_updated_at": "REAL",
    "fuel_observation_pirep_id": "INTEGER",
    "fuel_observation_otto_id": "TEXT",
    "fuel_inventory_note": "TEXT",
    "fuel_continuity": "INTEGER NOT NULL DEFAULT 0",
}


def migrate(con):
    existing = {row[1] for row in con.execute("PRAGMA table_info(airframes)")}
    for name, sql_type in COLUMNS.items():
        if name not in existing:
            con.execute(f"ALTER TABLE airframes ADD COLUMN {name} {sql_type}")

    # A movement clears eligibility even if the subsequent shadow inventory write fails.
    con.execute("""CREATE TRIGGER IF NOT EXISTS clear_fuel_continuity
        AFTER UPDATE OF location,type,cycles ON airframes
        WHEN OLD.location IS NOT NEW.location OR OLD.type IS NOT NEW.type OR OLD.cycles IS NOT NEW.cycles
        BEGIN UPDATE airframes SET fuel_continuity=0 WHERE asset_id=NEW.asset_id; END""")


def _quantity(value, ceiling):
    if type(value) in (int, float) and 0 <= value <= ceiling and math.isfinite(value):
        return value
    return None


def blend(previous, value, departure, price_gal):
    """Shared acquisition calculation for planning, shadow stock and settlement."""
    retained = min(previous, departure)
    uplift = departure - retained
    price = _quantity(price_gal, math.inf)
    value = _quantity(value, math.inf)
    if (retained and value is None) or (uplift and not price):
        return None
    retained_value = value * (retained / previous) if retained else 0
    uplift_value = uplift * (price or 0) / LB_PER_GAL
    total = retained_value + uplift_value
    if not math.isfinite(total):
        return None
    return dict(retained_lbs=retained, retained_value_usd=retained_value,
                uplift_lbs=uplift, uplift_value_usd=uplift_value,
                blended_usd_per_lb=total / departure if departure else 0)


def reconcile(previous, value, departure, arrival, price_gal):
    """Return informational arrival value in dollars and a diagnostic."""
    if arrival is None:
        return None, "Missing or invalid IN fuel"
    if departure is None or arrival > departure:
        return None, "Missing or inconsistent OUT fuel"
    if arrival == 0:
        return 0.0, "Empty tanks"
    mixed = blend(previous or 0, value, departure, price_gal)
    if mixed is None:
        return None, "Acquisition value unavailable"
    if previous is None:
        note = "Estimated opening value"
    else:
        note = "Estimated weighted average value" if departure >= previous else "Estimated value after defueling"
    return round(arrival * mixed["blended_usd_per_lb"], 2), note


def _store(con, asset_id, at, quantity, value, pirep_id, note, *, trusted=False):
    con.execute("SAVEPOINT aircraft_fuel")
    try:
        con.execute("""UPDATE airframes SET fuel_onboard_lbs=?, fuel_value_usd=?, fuel_updated_at=?,
                    fuel_observation_pirep_id=?, fuel_observation_otto_id=NULL, fuel_inventory_note=?, fuel_continuity=? WHERE asset_id=?
                    AND (fuel_updated_at IS NULL OR fuel_updated_at<=?)""",
                    (quantity, value, at, pirep_id, note, int(trusted and pirep_id is not None), asset_id, at))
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
        continuous = (row["fuel_continuity"] and row["location"] == p.get("dep")
                      and departed is not None and prior_at is not None and departed >= prior_at)
        previous = row["fuel_onboard_lbs"] if continuous else None
        snapshot = (p.get("economics") or {}).get("fuel_pricing") or {}
        settlement = (p.get("economics") or {}).get("fuel_settlement") or {}
        if settlement.get("method") == "weighted_average":
            value, note = settlement["resulting_value_usd"], "Estimated weighted average value"
        else:
            value, note = reconcile(previous, row["fuel_value_usd"], departure, arrival, snapshot.get("price"))
        paired = arrival is not None and departure is not None and arrival <= departure
        _store(con, asset, arrived, arrival, value, pirep_id, note, trusted=paired)
    except Exception:
        LOG.exception("Could not reconcile fuel inventory for asset %s, PIREP %s", asset, pirep_id)
        invalidate(con, asset, now, "Inventory reconciliation failed", pirep_id)


def observe_otto(con, row, report, observation, flight_id, processed, destination):
    """Store a modeled observation in the same atomic arrival as its completed operation."""
    if dict(row).get("ownership") not in (None, "", "owned"):
        return
    departure, arrival = observation.fuel["out"], observation.fuel["in"]
    at = observation.oooi["in"]
    if (not 0 <= arrival <= departure or not 0 < at <= processed or report["arr"] != destination
            or row["fuel_updated_at"] is not None and row["fuel_updated_at"] > at):
        raise ValueError("The modeled arrival fuel conflicts with a newer or invalid fuel observation.")
    economy = report["economics"]
    settlement = economy.get("fuel_settlement") or {}
    value = settlement.get("resulting_value_usd")
    if value is None:
        continuous = row["fuel_continuity"] and row["location"] == report["dep"]
        previous = row["fuel_onboard_lbs"] if continuous else None
        value, _ = reconcile(previous, row["fuel_value_usd"], departure, arrival,
                             economy["fuel_pricing"]["price"])
    con.execute("""UPDATE airframes SET fuel_onboard_lbs=?,fuel_value_usd=?,fuel_updated_at=?,
        fuel_observation_pirep_id=NULL,fuel_observation_otto_id=?,fuel_inventory_note=?,fuel_continuity=1
        WHERE asset_id=?""", (arrival, value, at, flight_id, "Modeled Otto arrival fuel", row["asset_id"]))


def retained_inventory(con, row, airport, capacity, before):
    """Trust only an observation from a completed movement of this exact asset."""
    if row is None or not row["asset_id"] or dict(row).get("ownership") not in (None, "", "owned"):
        return None, "No eligible company aircraft"
    if not _quantity(capacity, math.inf):
        return None, "Usable fuel capacity unavailable"
    if row["location"] != airport:
        return None, "Aircraft is at another station"
    if not row["fuel_continuity"] or not _quantity(row["fuel_updated_at"], before):
        return None, "No continuous prior fuel observation"
    fob = _quantity(row["fuel_onboard_lbs"], capacity)
    if fob is None:
        return None, "Prior observation is invalid or has no filed movement"
    prior = row["fuel_observation_pirep_id"]
    automated = row["fuel_observation_otto_id"]
    if prior is not None:
        applied = con.execute("""SELECT 1 FROM pireps p JOIN pirep_effects e ON e.pirep_id=p.id
            WHERE p.id=? AND p.asset_id=? AND p.demo=0""", (prior, row["asset_id"])).fetchone()
    elif automated is not None:
        applied = con.execute("""SELECT 1 FROM otto_flights WHERE id=? AND asset_id=? AND status='Completed'""",
                              (automated, row["asset_id"])).fetchone()
    else:
        applied = None
    if not applied:
        return None, "Prior observation is invalid or has no filed movement"
    return fob, None


def settlement(con, row, booking, report, rec, capacity, enabled, now):
    snapshot = report["economics"].get("fuel_pricing")
    mission = booking["mission"]
    if not snapshot or report.get("demo") or mission.get("contract") or mission.get("training"):
        return None
    if row is not None and dict(row).get("ownership") not in (None, "", "owned"):
        return None
    result = dict(method="departure_price", policy_enabled=enabled, departure_pricing=snapshot,
                  recognized_expense_usd=report["economics"]["costs"].get("fuel", 0))
    if not enabled:
        return dict(result, fallback_reason="Inventory settlement disabled")
    if not row or not booking.get("asset_id") or booking["asset_id"] != row["asset_id"]:
        return dict(result, fallback_reason="Aircraft identity unavailable")
    recorded = rec.booking
    if recorded.get("asset_id") != row["asset_id"] or recorded.get("airframe") != row["reg"]:
        return dict(result, fallback_reason="Recorder aircraft identity mismatch")
    times, recorded_fuel = rec.oooi, rec.fuel
    out_at, in_at = _quantity(times.get("out"), now), _quantity(times.get("in"), now)
    if not out_at or not in_at or out_at >= in_at:
        return dict(result, fallback_reason="Missing or inconsistent OUT and IN events")
    result.update(out_fob_lbs=_quantity(recorded_fuel.get("out"), math.inf),
                  in_fob_lbs=_quantity(recorded_fuel.get("in"), math.inf))
    previous, reason = retained_inventory(con, row, report.get("dep"), capacity, out_at)
    if reason:
        return dict(result, fallback_reason=reason)
    departure = _quantity(recorded_fuel.get("out"), capacity)
    arrival = _quantity(recorded_fuel.get("in"), capacity)
    if departure is None or arrival is None or arrival > departure:
        return dict(result, fallback_reason="Invalid OUT or IN fuel for this aircraft")
    consumed = departure - arrival
    if round(consumed) != report.get("fuel_used_lbs"):
        return dict(result, fallback_reason="Observed consumption differs from the filed burn")
    value = _quantity(row["fuel_value_usd"], math.inf)
    if value is None or (previous == 0 and value != 0):
        return dict(result, fallback_reason="Previous acquisition value unavailable")
    mixed = blend(previous, value, departure, snapshot.get("price"))
    if mixed is None:
        return dict(result, fallback_reason="Uplift acquisition price unavailable")
    average = mixed["blended_usd_per_lb"]
    return dict(result, **mixed, method="weighted_average", previous_fob_lbs=previous,
                previous_value_usd=value, out_fob_lbs=departure, in_fob_lbs=arrival, consumed_lbs=consumed,
                recognized_expense_usd=round(consumed * average), resulting_value_usd=round(arrival * average, 2))


def fuel_order(con, row, airport, block, capacity, snapshot, now, registration):
    previous, reason = retained_inventory(con, row, airport, capacity, now)
    price = snapshot["price"]
    value = _quantity(row["fuel_value_usd"], math.inf) if previous is not None else None
    order = dict(registration=registration, existing_fob_lbs=previous, planned_block_lbs=block,
                 departure_usd_per_gal=price, departure_usd_per_lb=price / LB_PER_GAL,
                 inventory_note=reason, retained_value_usd=value)
    if _quantity(block, math.inf) is None or (capacity and block > capacity):
        return dict(order, inventory_note="Planned block fuel unavailable or exceeds verified capacity")
    if previous is None:
        return dict(order, estimated_uplift_lbs=block, uplift_value_usd=round(block * price / LB_PER_GAL, 2))
    uplift = max(0, block - previous)
    mixed = blend(previous, value, previous + uplift, price)
    return dict(order, required_uplift_lbs=uplift, surplus_lbs=max(0, previous - block),
                uplift_value_usd=round(uplift * price / LB_PER_GAL, 2),
                blended_usd_per_lb=mixed["blended_usd_per_lb"] if mixed else None)
