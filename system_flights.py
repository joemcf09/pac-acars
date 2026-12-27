"""Company-operated aircraft movements and their immutable operating estimates."""
from __future__ import annotations

import datetime as dt
import json
from uuid import uuid4

from otto_state import migrate as migrate_otto

REPOSITION = "REPOSITION"
MIN_COST_MULTIPLIER = 0.10
MAX_COST_MULTIPLIER = 5.0


def migrate(con):
    """Add operational identity and provenance without fabricating historical flights."""
    cols = {r[1] for r in con.execute("PRAGMA table_info(airframes)")}
    if "asset_id" not in cols:
        con.execute("ALTER TABLE airframes ADD COLUMN asset_id TEXT")
    if "legacy_history" not in cols:
        con.execute("ALTER TABLE airframes ADD COLUMN legacy_history INTEGER NOT NULL DEFAULT 0")
    con.execute("UPDATE airframes SET asset_id=lower(hex(randomblob(16))), legacy_history=1 WHERE asset_id IS NULL")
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
    if "asset_id" not in {r[1] for r in con.execute("PRAGMA table_info(maint)")}:
        con.execute("ALTER TABLE maint ADD COLUMN asset_id TEXT")
        # System write-ups already have a reliable historical identity even after a registration has been reused.
        con.execute("""UPDATE maint SET asset_id=COALESCE(
            (SELECT asset_id FROM system_flights WHERE id=maint.system_flight_id),
            (SELECT asset_id FROM airframes WHERE reg=maint.reg))""")
    con.execute("CREATE INDEX IF NOT EXISTS idx_maint_asset_status ON maint(asset_id,status)")
    con.execute("CREATE INDEX IF NOT EXISTS idx_maint_open ON maint(reg,asset_id) WHERE status='open'")
    con.execute("""CREATE TRIGGER IF NOT EXISTS assign_maintenance_asset AFTER INSERT ON maint
        WHEN NEW.asset_id IS NULL BEGIN
            UPDATE maint SET asset_id=(SELECT asset_id FROM airframes WHERE reg=NEW.reg) WHERE id=NEW.id;
        END""")
    con.execute("CREATE INDEX IF NOT EXISTS idx_system_flight_asset ON system_flights(asset_id, completed_at, id)")
    con.execute("CREATE INDEX IF NOT EXISTS idx_system_flight_time ON system_flights(completed_at, id)")
    con.execute("""CREATE TABLE IF NOT EXISTS system_flight_operations (
        id TEXT PRIMARY KEY NOT NULL, request_key TEXT UNIQUE NOT NULL, requester TEXT NOT NULL,
        asset_id TEXT NOT NULL, origin TEXT NOT NULL, destination TEXT NOT NULL,
        leg_count INTEGER NOT NULL CHECK(leg_count BETWEEN 1 AND 6),
        wallet_fee REAL NOT NULL, wallet_discount REAL NOT NULL, requested_at REAL NOT NULL,
        completed_at REAL NOT NULL, quote_snapshot TEXT NOT NULL, receipt TEXT NOT NULL
    )""")
    flight_cols = {r[1] for r in con.execute("PRAGMA table_info(system_flights)")}
    if "operation_id" not in flight_cols:
        con.execute("ALTER TABLE system_flights ADD COLUMN operation_id TEXT REFERENCES system_flight_operations(id)")
    if "leg_sequence" not in flight_cols:
        con.execute("ALTER TABLE system_flights ADD COLUMN leg_sequence INTEGER")
    con.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_system_flight_leg ON system_flights(operation_id,leg_sequence)")

    migrate_otto(con)
    current = con.execute("SELECT sql FROM sqlite_master WHERE type='view' AND name='flight_operations'").fetchone()
    if current and "Unscheduled Cargo" not in current[0]:
        con.execute("DROP VIEW flight_operations")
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
        FROM system_flights s WHERE s.status='Completed'
        UNION ALL
        SELECT 'otto', o.id, o.asset_id, o.registration, o.completed_at,
               o.flight_number,
               CASE WHEN o.source_id LIKE 'positioning:%' AND o.loading_mode='commercial' THEN 'Unscheduled Cargo'
                    WHEN o.expedited_at IS NOT NULL THEN 'Expedited Otto flight' ELSE 'Otto flight' END,
               CASE WHEN o.loading_mode='positioning' THEN 'Otto positioning'
                    WHEN o.source_id LIKE 'positioning:%' THEN 'Unscheduled Cargo' ELSE 'Otto cargo' END,
               o.aircraft, o.dep, o.arr, o.block_min,
               o.flight_min, o.distance_nm, o.fuel_used_lbs, o.payload_lbs, NULL,
               NULL, o.status, NULL, o.revenue, o.cost, o.revenue-o.cost, 0, NULL, o.settlement
        FROM otto_flights o WHERE o.status='Completed'""")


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
        "operation_id": terms.get("operation_id"),
        "leg_sequence": terms.get("leg_sequence"),
        "detail": json.dumps(terms["detail"], allow_nan=False),
    }
    cols = """id flight_number operation_type request_key asset_id registration aircraft operator requester dep arr distance_nm
              modeled_nm block_min flight_min fuel_used_lbs cycles payload_lbs revenue cost wallet_fee wallet_discount requested_at
              completed_at execution_mode status method_version detail operation_id leg_sequence""".split()
    names = ", ".join(cols)
    params = ", ".join(":" + col for col in cols)
    con.execute(f"INSERT INTO system_flights ({names}) VALUES ({params})", flight)
    return flight_id, flight["flight_number"]


def detail_record(row):
    flight = dict(row)
    flight["detail"] = json.loads(flight["detail"])
    flight["profit"] = flight["revenue"] - flight["cost"]
    return flight


def estimate_reposition(code, airframe_type, distance_nm, settings, *, fuel=None, ownership=None, terms=None):
    """Estimate a zero-payload flight with PAC's existing performance and cost model."""
    import economics

    fuel_price = fuel["price"] if fuel else float(settings.get("fuel_price_gal") or economics.DEFAULT_FUEL_PRICE)
    multiplier = float(settings.get("auto_ferry_cost_multiplier", 1))
    block_min = economics.planned_block(airframe_type, distance_nm)
    airborne_min = block_min - economics.PLANNED_BLOCK_ALLOWANCE_MIN
    modeled_nm = distance_nm * economics.PLANNED_ROUTE_FACTOR
    fuel_lbs = economics.planned_fuel(airframe_type, block_min)
    calibrated = terms is not None and terms.get("version") == 2
    lines = (economics.operation_costs(code, terms, distance_nm, block_min, fuel_lbs, 0, fuel_price)
             if calibrated else economics.cost_lines(code, airframe_type, distance_nm, block_min, fuel_lbs, 0,
                                                      fuel_price, ownership=ownership))
    costs = {k: round(v * multiplier) for k, v in lines.items()}
    inputs = {k: airframe_type.get(k) for k in ("cruise_ktas", "fuel_burn_pph", "range_nm", "min_rwy_ft", "mtow_lbs",
                                               "maint_per_bh", "ownership_per_bh", "max_payload_lbs", "division")}
    if calibrated:
        inputs.update(terms["aircraft"])
    if ownership is not None:
        inputs.update(ownership=ownership, cost_policy_version=1)
        if not calibrated and "crew_per_bh" in airframe_type:
            inputs["crew_per_bh"] = airframe_type["crew_per_bh"]
    if fuel:
        inputs["fuel_pricing"] = fuel
    inputs.update(fuel_usd_per_gal=fuel_price, cost_multiplier=multiplier,
                  block_allowance_min=economics.PLANNED_BLOCK_ALLOWANCE_MIN,
                  routing_factor=economics.PLANNED_ROUTE_FACTOR, navigation_distance="great_circle")
    basis = {"operating_terms": terms, "aircraft_allocation": economics.aircraft_allocation(terms, block_min)} if calibrated else {}
    return dict(distance_nm=distance_nm, modeled_nm=modeled_nm, block_min=block_min, flight_min=airborne_min,
                fuel_used_lbs=fuel_lbs, cost=sum(costs.values()), costs=costs, inputs=inputs, method_version=1,
                **basis)


def analytics(con, since):
    """Operating counts and the attributable automatic ferry cost for a reporting window."""
    out = dict(con.execute("""SELECT COUNT(*) AS ferries, COALESCE(SUM(cost),0) AS cost,
        COALESCE(AVG(cost),0) AS average_cost, COALESCE(SUM(block_min),0) AS block_min,
        COALESCE(SUM(flight_min),0) AS flight_min, COALESCE(SUM(cycles),0) AS cycles,
        COALESCE(SUM(fuel_used_lbs),0) AS fuel_lbs FROM system_flights
        WHERE status='Completed' AND completed_at>=?""", (since,)).fetchone())
    grouped = con.execute("""SELECT COUNT(*) AS repositionings,
           COALESCE(SUM(legs=1),0) AS single_leg, COALESCE(SUM(legs>1),0) AS multi_leg
        FROM (SELECT COUNT(*) AS legs FROM system_flights
              WHERE status='Completed' AND completed_at>=? GROUP BY COALESCE(operation_id,id))""", (since,)).fetchone()
    out.update(dict(grouped))
    out["average_operation_cost"] = out["cost"] / out["repositionings"] if out["repositionings"] else 0
    out["average_legs"] = out["ferries"] / out["repositionings"] if out["repositionings"] else 0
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


def staff_list(con, filters):
    where = ["s.status='Completed'"]
    args = []
    aircraft = filters.get("aircraft", "").strip().upper()[:24]
    if aircraft:
        pattern = f"%{aircraft}%"
        where.append("(s.registration LIKE ? OR s.aircraft LIKE ? OR a.reg LIKE ?)")
        args.extend((pattern, pattern, pattern))
    for field, column in (("route_from", "s.dep"), ("route_to", "s.arr"),
                          ("requester", "s.requester"), ("operation", "s.operation_type")):
        value = filters.get(field, "").strip().upper()[:32]
        if value:
            if field in ("route_from", "route_to"):
                leg_column = column[2:]
                where.append(f"""({column}=? OR EXISTS (SELECT 1 FROM system_flights match
                    WHERE match.operation_id=s.operation_id AND match.{leg_column}=?))""")
                args.extend((value, value))
            else:
                where.append(f"{column}=?")
                args.append(value)
    dates = {}
    for field, comparison, days in (("from_date", ">=", 0), ("through_date", "<", 1)):
        if filters.get(field):
            try:
                date = dt.date.fromisoformat(filters[field])
                dates[field] = date
                boundary = dt.datetime.combine(date + dt.timedelta(days=days), dt.time(), tzinfo=dt.timezone.utc)
            except (ValueError, OverflowError):
                raise ValueError("Enter valid start and end dates.") from None
            where.append(f"s.completed_at{comparison}?")
            args.append(boundary.timestamp())
    if "from_date" in dates and "through_date" in dates and dates["from_date"] > dates["through_date"]:
        raise ValueError("The end date must be on or after the start date.")
    condition = " AND ".join(where)
    join = "FROM system_flights s LEFT JOIN airframes a ON s.asset_id=a.asset_id"
    total = con.execute(f"SELECT COUNT(DISTINCT COALESCE(s.operation_id,s.id)) {join} WHERE {condition}", args).fetchone()[0]
    limit = 25
    requested = filters.get("page", 1, type=int)
    pages = max(1, (total + limit - 1) // limit)
    page = max(1, min(pages, requested))
    direction = "ASC" if filters.get("sort") == "oldest" else "DESC"
    rows = [dict(row) for row in con.execute(f"""SELECT s.id,s.flight_number,s.operation_type,s.registration,s.aircraft,
        COALESCE(o.origin,s.dep) AS dep, COALESCE(o.destination,s.arr) AS arr, s.completed_at,s.requester,
        s.operation_id, COALESCE(o.leg_count,1) AS leg_count, s.block_min,s.cost,
        COALESCE(p.name,s.requester) AS requester_name {join}
        LEFT JOIN pilots p ON p.id=s.requester LEFT JOIN system_flight_operations o ON o.id=s.operation_id
        WHERE {condition} GROUP BY COALESCE(s.operation_id,s.id)
        ORDER BY s.completed_at {direction},COALESCE(s.operation_id,s.id) {direction} LIMIT ? OFFSET ?""",
        (*args, limit, (page-1)*limit))]
    groups = {r["operation_id"]: r for r in rows if r["leg_count"] > 1}
    if groups:
        marks = ",".join("?" for _ in groups)
        for leg in con.execute(f"""SELECT id,operation_id,flight_number,leg_sequence,dep,arr,block_min,cost
                FROM system_flights WHERE operation_id IN ({marks}) ORDER BY operation_id,leg_sequence""", tuple(groups)):
            groups[leg["operation_id"]].setdefault("legs", []).append(dict(leg))
        for operation in groups.values():
            for key in ("block_min", "cost"):
                operation[key] = sum(leg[key] for leg in operation["legs"])
    return dict(rows=rows, total=total, page=page, pages=pages)
