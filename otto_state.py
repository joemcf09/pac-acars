"""Durable Staff-directed system flight records shared by dispatch and reporting."""

ACTIVE = "status IN ('Committed','Enroute','Settling')"
LIVE = "status IN ('Enroute','Settling')"
LIVE_GROUND = "j.flight IS NULL AND j.status IN ('ground','hold') AND j.sector>0"
HISTORY_TIME = "COALESCE(completed_at,committed_at)"
SOC_HELD = "network='soc' AND status!='Cancelled'"


def migrate(con):
    con.execute("""CREATE TABLE IF NOT EXISTS otto_flights (
        id TEXT PRIMARY KEY NOT NULL, actor TEXT NOT NULL, request_key TEXT NOT NULL,
        network TEXT NOT NULL CHECK(network IN ('legacy','soc')), source_id TEXT NOT NULL,
        flight_number TEXT NOT NULL, asset_id TEXT NOT NULL, registration TEXT NOT NULL,
        aircraft TEXT NOT NULL, dep TEXT NOT NULL, arr TEXT NOT NULL,
        committed_at REAL NOT NULL, out_at REAL NOT NULL, in_at REAL NOT NULL,
        block_min REAL NOT NULL, flight_min REAL NOT NULL, distance_nm REAL NOT NULL,
        payload_lbs REAL NOT NULL, fuel_used_lbs INTEGER NOT NULL,
        status TEXT NOT NULL CHECK(status IN ('Committed','Enroute','Settling','Completed','Cancelled')),
        next_at REAL, departed_at REAL, arrived_at REAL, completed_at REAL,
        attempts INTEGER NOT NULL DEFAULT 0, issue TEXT, revenue REAL, cost REAL,
        detail TEXT NOT NULL, settlement TEXT,
        UNIQUE(actor,request_key)
    )""")
    con.execute(f"""CREATE UNIQUE INDEX IF NOT EXISTS otto_held_tail ON otto_flights(asset_id)
        WHERE {ACTIVE}""")
    con.execute(f"""CREATE UNIQUE INDEX IF NOT EXISTS otto_held_sector ON otto_flights(source_id)
        WHERE {SOC_HELD}""")
    con.execute(f"""CREATE INDEX IF NOT EXISTS otto_due ON otto_flights(next_at,id) WHERE {ACTIVE}""")
    con.execute(f"""CREATE INDEX IF NOT EXISTS otto_live_order ON otto_flights(id) WHERE {LIVE}""")
    con.execute("""CREATE INDEX IF NOT EXISTS otto_history ON otto_flights(completed_at,id)
        WHERE status='Completed'""")
    con.execute(f"""CREATE INDEX IF NOT EXISTS otto_history_period ON otto_flights({HISTORY_TIME} DESC,id DESC)
        WHERE NOT ({ACTIVE})""")
    con.execute("""CREATE INDEX IF NOT EXISTS otto_recent ON otto_flights(committed_at DESC,id)""")
    con.execute("""CREATE TABLE IF NOT EXISTS otto_policy (
        id INTEGER PRIMARY KEY CHECK(id=1), enabled INTEGER NOT NULL CHECK(enabled IN (0,1)),
        maximum INTEGER NOT NULL CHECK(maximum BETWEEN 1 AND 100), revision INTEGER NOT NULL
    )""")
    con.execute("INSERT OR IGNORE INTO otto_policy(id,enabled,maximum,revision) VALUES (1,0,10,0)")
    existing = {column[1] for column in con.execute("PRAGMA table_info(otto_flights)")}
    for name, definition in (
        ("loading_mode", "TEXT NOT NULL DEFAULT 'commercial' CHECK(loading_mode IN ('commercial','positioning'))"),
        ("planning_method", "TEXT NOT NULL DEFAULT 'estimated' CHECK(planning_method IN ('estimated','simbrief'))"),
        ("expedited_at", "REAL"), ("expedited_by", "TEXT"), ("expedite_reason", "TEXT"),
    ):
        if name not in existing:
            con.execute(f"ALTER TABLE otto_flights ADD COLUMN {name} {definition}")
    con.execute("""CREATE TABLE IF NOT EXISTS otto_simbrief_clock (
        id INTEGER PRIMARY KEY CHECK(id=1), timestamp INTEGER NOT NULL
    )""")
    con.execute("INSERT OR IGNORE INTO otto_simbrief_clock VALUES (1,0)")

    con.execute("""CREATE TABLE IF NOT EXISTS otto_audit (
        id INTEGER PRIMARY KEY, flight_id TEXT REFERENCES otto_flights(id), actor TEXT, event TEXT NOT NULL,
        occurred_at REAL NOT NULL, processed_at REAL NOT NULL, detail TEXT NOT NULL
    )""")
    con.execute("CREATE INDEX IF NOT EXISTS otto_audit_flight ON otto_audit(flight_id,id)")
    con.execute("""CREATE TABLE IF NOT EXISTS otto_rotation_dispatch(
        instance TEXT PRIMARY KEY REFERENCES soc_rotation_instance(id), actor TEXT NOT NULL,
        request_key TEXT NOT NULL, options TEXT NOT NULL CHECK(json_valid(options)), sector INTEGER NOT NULL,
        flight TEXT REFERENCES otto_flights(id), status TEXT NOT NULL
        CHECK(status IN ('flight','ground','hold','completed','interrupted')),
        next_at REAL, issue TEXT, caution TEXT, updated REAL NOT NULL, UNIQUE(actor,request_key))""")
    con.execute("""CREATE INDEX IF NOT EXISTS otto_rotation_due ON otto_rotation_dispatch(next_at,instance)
        WHERE status='ground'""")
    con.execute("""CREATE INDEX IF NOT EXISTS otto_live_ground_order ON otto_rotation_dispatch(updated DESC)
        WHERE flight IS NULL AND status IN ('ground','hold') AND sector>0""")
    con.execute("""CREATE TABLE IF NOT EXISTS otto_preferred_route(
        id TEXT PRIMARY KEY, origin TEXT NOT NULL, destination TEXT NOT NULL,
        types TEXT NOT NULL CHECK(json_valid(types)), data TEXT NOT NULL CHECK(json_valid(data)),
        status TEXT NOT NULL CHECK(status IN ('active','inactive','archived')),
        is_default INTEGER NOT NULL CHECK(is_default IN (0,1)), version INTEGER NOT NULL,
        created REAL NOT NULL, updated REAL NOT NULL, validated REAL NOT NULL, actor TEXT NOT NULL)""")
    con.execute("""CREATE INDEX IF NOT EXISTS otto_preferred_pair ON otto_preferred_route(origin,destination,status,is_default)""")

    import aircraft_turnaround
    import otto_queue
    aircraft_turnaround.migrate(con)
    otto_queue.migrate(con)
