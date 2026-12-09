"""Company-operated aircraft movements and their immutable operating estimates."""
from __future__ import annotations

import json
from uuid import uuid4

REPOSITION = "REPOSITION"


def migrate(con):
    """Add operational identity and provenance without fabricating historical flights."""
    cols = {r[1] for r in con.execute("PRAGMA table_info(airframes)")}
    if "asset_id" not in cols:
        con.execute("ALTER TABLE airframes ADD COLUMN asset_id TEXT")
        con.execute("ALTER TABLE airframes ADD COLUMN legacy_history INTEGER NOT NULL DEFAULT 0")
        con.execute("UPDATE airframes SET asset_id=lower(hex(randomblob(16))), legacy_history=1")
    con.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_airframes_asset ON airframes(asset_id)")
    con.execute("""CREATE TRIGGER IF NOT EXISTS assign_airframe_asset AFTER INSERT ON airframes
        WHEN NEW.asset_id IS NULL BEGIN
            UPDATE airframes SET asset_id=lower(hex(randomblob(16))) WHERE reg=NEW.reg;
        END""")
    if "asset_id" not in {r[1] for r in con.execute("PRAGMA table_info(pireps)")}:
        con.execute("ALTER TABLE pireps ADD COLUMN asset_id TEXT")
    con.execute("CREATE INDEX IF NOT EXISTS idx_pireps_asset_filed ON pireps(asset_id, filed_at)")
    con.execute("CREATE INDEX IF NOT EXISTS idx_pireps_tail_filed ON pireps(airframe, filed_at)")
    if "system_flight_id" not in {r[1] for r in con.execute("PRAGMA table_info(maint)")}:
        con.execute("ALTER TABLE maint ADD COLUMN system_flight_id TEXT")
    con.execute("""CREATE TABLE IF NOT EXISTS system_flights (
        id TEXT PRIMARY KEY NOT NULL, flight_number TEXT UNIQUE NOT NULL, operation_type TEXT NOT NULL,
        request_key TEXT UNIQUE NOT NULL, asset_id TEXT NOT NULL, registration TEXT NOT NULL,
        aircraft TEXT NOT NULL, operator TEXT NOT NULL, requester TEXT NOT NULL,
        dep TEXT NOT NULL, arr TEXT NOT NULL, distance_nm REAL NOT NULL, modeled_nm REAL NOT NULL,
        block_min REAL NOT NULL, flight_min REAL NOT NULL, fuel_used_lbs REAL NOT NULL,
        cycles INTEGER NOT NULL CHECK(cycles>0), payload_lbs REAL NOT NULL CHECK(payload_lbs=0),
        revenue REAL NOT NULL CHECK(revenue=0), cost REAL NOT NULL CHECK(cost>=0),
        wallet_fee REAL NOT NULL CHECK(wallet_fee>=0), wallet_discount REAL NOT NULL CHECK(wallet_discount>=0),
        requested_at REAL NOT NULL, completed_at REAL NOT NULL, execution_mode TEXT NOT NULL,
        status TEXT NOT NULL, method_version INTEGER NOT NULL, detail TEXT NOT NULL
    )""")
    con.execute("CREATE INDEX IF NOT EXISTS idx_system_flight_asset ON system_flights(asset_id, completed_at, id)")
    con.execute("CREATE INDEX IF NOT EXISTS idx_system_flight_time ON system_flights(completed_at, id)")

    con.execute("""CREATE VIEW IF NOT EXISTS flight_operations AS
        SELECT 'human' AS source, p.id, p.asset_id, p.airframe AS registration, p.filed_at,
               p.flight_number, p.mission_title, p.category, p.aircraft, p.dep, p.arr, p.block_min,
               p.flight_min, p.distance_nm, p.fuel_used_lbs, p.payload_lbs, p.landing_rate,
               p.grade, p.status, p.pilot_id, p.revenue, p.cost, p.profit, p.demo, p.review_status, p.detail
        FROM pireps p
        UNION ALL
        SELECT 'system', s.id, s.asset_id, s.registration, s.completed_at,
               s.flight_number, 'Automatic ferry', 'Automatic ferry', s.aircraft, s.dep, s.arr, s.block_min,
               s.flight_min, s.distance_nm, s.fuel_used_lbs, s.payload_lbs, NULL,
               NULL, s.status, NULL, s.revenue, s.cost, -s.cost, 0, NULL, s.detail
        FROM system_flights s WHERE s.status='Completed'""")


def insert(con, terms):
    """Insert a completed leg using the caller's transaction and quote snapshot."""
    flight_id = uuid4().hex
    flight = {
        **terms,
        "id": flight_id,
        "flight_number": "AF-" + flight_id[:12].upper(),
        "operation_type": REPOSITION,
        "status": "Completed",
        "execution_mode": "instant",
        "cycles": 1,
        "payload_lbs": 0,
        "revenue": 0,
        "detail": json.dumps(terms["detail"], allow_nan=False),
    }
    cols = """id flight_number operation_type request_key asset_id registration aircraft operator requester dep arr distance_nm
              modeled_nm block_min flight_min fuel_used_lbs cycles payload_lbs revenue cost wallet_fee wallet_discount requested_at
              completed_at execution_mode status method_version detail""".split()
    names = ", ".join(cols)
    params = ", ".join(":" + col for col in cols)
    con.execute(f"INSERT INTO system_flights ({names}) VALUES ({params})", flight)
    return flight_id, flight["flight_number"]


def detail_record(row):
    flight = dict(row)
    flight["detail"] = json.loads(flight["detail"])
    flight["profit"] = flight["revenue"] - flight["cost"]
    return flight


def estimate_reposition(code, airframe_type, distance_nm, settings):
    """Estimate a zero-payload flight with PAC's existing performance and cost model."""
    import economics

    fuel_price = float(settings.get("fuel_price_gal") or economics.DEFAULT_FUEL_PRICE)
    multiplier = float(settings.get("auto_ferry_cost_multiplier", 1))
    block_min = economics.planned_block(airframe_type, distance_nm)
    airborne_min = block_min - 45
    modeled_nm = airborne_min * max(250, airframe_type["cruise_ktas"]) / 60
    fuel_lbs = economics.planned_fuel(airframe_type, block_min)
    lines = economics.cost_lines(code, airframe_type, distance_nm, block_min, fuel_lbs, 0, fuel_price)
    costs = {k: round(v * multiplier) for k, v in lines.items()}
    inputs = {k: airframe_type.get(k) for k in ("cruise_ktas", "fuel_burn_pph", "range_nm", "min_rwy_ft", "mtow_lbs",
                                               "maint_per_bh", "ownership_per_bh", "max_payload_lbs", "division")}
    inputs.update(fuel_usd_per_gal=fuel_price, cost_multiplier=multiplier, block_allowance_min=45,
                  routing_factor=1.05, navigation_distance="great_circle")
    return dict(distance_nm=distance_nm, modeled_nm=modeled_nm, block_min=block_min, flight_min=airborne_min,
                fuel_used_lbs=fuel_lbs, cost=sum(costs.values()), costs=costs, inputs=inputs, method_version=1)


def analytics(con, since):
    """Operating counts and the attributable automatic ferry cost for a reporting window."""
    out = dict(con.execute("""SELECT COUNT(*) AS ferries, COALESCE(SUM(cost),0) AS cost,
        COALESCE(AVG(cost),0) AS average_cost, COALESCE(SUM(block_min),0) AS block_min,
        COALESCE(SUM(flight_min),0) AS flight_min, COALESCE(SUM(cycles),0) AS cycles,
        COALESCE(SUM(fuel_used_lbs),0) AS fuel_lbs FROM system_flights
        WHERE status='Completed' AND completed_at>=?""", (since,)).fetchone())
    all_ops = con.execute("""SELECT COUNT(*) AS flights, COALESCE(SUM(CASE WHEN revenue IS NOT NULL THEN cost END),0) AS cost
        FROM flight_operations WHERE filed_at>=? AND (source='system' OR (demo=0 AND review_status='Accepted'))""", (since,)).fetchone()
    out["operations"] = all_ops["flights"]
    out["operations_pct"] = 100 * out["ferries"] / all_ops["flights"] if all_ops["flights"] else 0
    out["operating_expenses_pct"] = 100 * out["cost"] / all_ops["cost"] if all_ops["cost"] else 0
    out["by_airframe"] = [dict(r) for r in con.execute("""SELECT
        COALESCE(a.reg, (SELECT registration FROM system_flights WHERE asset_id=s.asset_id
                          ORDER BY completed_at DESC,id DESC LIMIT 1)) AS label,
        s.asset_id, COUNT(*) AS ferries, SUM(s.cost) AS cost
        FROM system_flights s LEFT JOIN airframes a ON a.asset_id=s.asset_id
        WHERE s.status='Completed' AND s.completed_at>=?
        GROUP BY s.asset_id ORDER BY cost DESC,label""", (since,))]
    for name, expression in (("aircraft", "aircraft"), ("origin", "dep"), ("destination", "arr"), ("route", "dep || '–' || arr")):
        out["by_" + name] = [dict(r) for r in con.execute(f"""SELECT {expression} AS label, COUNT(*) AS ferries, SUM(cost) AS cost
            FROM system_flights WHERE status='Completed' AND completed_at>=?
            GROUP BY label ORDER BY cost DESC,label""", (since,))]
    return out
