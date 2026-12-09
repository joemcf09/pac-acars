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
