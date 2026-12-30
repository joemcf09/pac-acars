"""Compact positively identified, unused native cargo under the existing maintenance worker."""
from collections import Counter
import json
import math

import cargo_network

SETTING = "unused_native_cargo_retention"
RETENTION = 7 * 86400
BATCH = 32
# All listed tables are optional for historical databases. Column names are
# fixed by their owning migrations.
REFERENCES = {
    "bridge_inbound": ("shipment_id",),
    "bridge_handoffs": ("shipment_id",),
    "cargo_commercial_effects": ("shipment_id",),
    "cargo_commercial_reviews": ("shipment_id",),
    "cargo_commercial_review_decisions": ("shipment_id",),
    "cargo_integrity_findings": ("shipment_id",),
    "cargo_notes": ("shipment_id",),
    "cargo_bulk_records": ("shipment_id",),
}
PROTECTED_FIELDS = ("interline", "contract", "contract_id", "customer_ref", "recovery",
                    "campaign_id", "special_program", "manual_stock", "departure_cargo")


def migrate(con):
    con.execute("""CREATE TABLE IF NOT EXISTS cargo_unused_native_daily (
        generated_day INTEGER NOT NULL, withdrawn_day INTEGER NOT NULL, origin TEXT NOT NULL,
        destination TEXT NOT NULL, source TEXT NOT NULL, commodity TEXT NOT NULL, service TEXT NOT NULL,
        shipments INTEGER NOT NULL, pieces INTEGER NOT NULL, pounds REAL NOT NULL, chargeable_kg REAL NOT NULL,
        foregone_cents INTEGER NOT NULL, PRIMARY KEY(generated_day,withdrawn_day,origin,destination,source,commodity,service))""")
    con.execute("""CREATE TABLE IF NOT EXISTS cargo_retention_state (
        id INTEGER PRIMARY KEY CHECK(id=1), cursor TEXT NOT NULL, last_run REAL NOT NULL, last_count INTEGER NOT NULL)""")
    con.execute("""CREATE INDEX IF NOT EXISTS cargo_retention_terminal
        ON cargo_shipments(id) WHERE status='WITHDRAWN'""")


def clock(con):
    return con.execute("SELECT cursor,last_run,last_count FROM cargo_retention_state WHERE id=1").fetchone()


def candidates(con, now, *, after="", limit=BATCH, current_only=False):
    source_filter = """AND CASE WHEN json_valid(data) THEN json_extract(data,'$.generation_source')
        IN ('daily_scheduled','strategic_export') END""" if current_only else ""
    hint = "INDEXED BY cargo_retention_terminal" if con.execute(
        "SELECT 1 FROM sqlite_master WHERE type='index' AND name='cargo_retention_terminal'").fetchone() else ""
    return list(con.execute(f"""SELECT * FROM cargo_shipments {hint}
        WHERE id>? AND status='WITHDRAWN' AND updated_at<=? AND booking_key='ORDER:'||id
        {source_filter} ORDER BY id LIMIT ?""", (after, now - RETENTION, limit)))


def assess(con, row, tables, held, now):
    if row["reserved_booking_key"] or row["reserved_previous_status"] or row["claimed_by"]:
        return "Reservation or claim", None
    if row["id"] in held[0] or row["awb"] in held[1] or row["current_station"] != row["origin"]:
        return "Manifest or transfer reference", None
    data = cargo_network.shipment_data(row["data"])
    if not data.get("order") or any(data.get(key) for key in PROTECTED_FIELDS):
        return "Unproven native freight or protected programme", None
    if data.get("generation_source") not in ("daily_scheduled", "strategic_export", None):
        return "Protected generation source", None
    moves = list(con.execute("""SELECT event_type,event_time,status,from_station,to_station,details,pirep_id,flight_number
        FROM cargo_movements WHERE shipment_id=? ORDER BY id LIMIT 3""", (row["id"],)))
    if [move["event_type"] for move in moves] != ["ORDER_RECEIVED", "ORDER_WITHDRAWN"]:
        return "Movement or unresolved history", None
    received, withdrawn = moves
    ledger = cargo_network.shipment_data(withdrawn["details"])
    if (received["status"] != "AT_STATION" or received["to_station"] != row["origin"]
            or withdrawn["status"] != "WITHDRAWN" or withdrawn["from_station"] != row["origin"]
            or ledger.get("disposition") != "origin" or withdrawn["event_time"] > now - RETENTION
            or any(move["pirep_id"] is not None or move["flight_number"] for move in moves)):
        return "Withdrawal or custody evidence", None
    for table, columns in REFERENCES.items():
        for column in set(columns).intersection(tables.get(table, ())):
            if con.execute(f"SELECT 1 FROM {table} WHERE {column}=? LIMIT 1", (row["id"],)).fetchone():
                return "Historical reference", None
    if con.execute("""SELECT 1 FROM cargo_commercial_terms WHERE root_id=? AND shipment_id!=root_id
            UNION ALL SELECT 1 FROM cargo_commercial_terms WHERE shipment_id=? AND root_id!=shipment_id""",
            (row["id"], row["id"])).fetchone():
        return "Linked commercial terms", None
    foregone = ledger.get("lost_revenue", 0)
    if not isinstance(foregone, (int, float)) or not math.isfinite(foregone) or foregone < 0:
        return "Unverified commercial value", None
    source = data.get("generation_source") or ("strategic_export" if data.get("organic_export_path") else "historic_native")
    summary = (int(received["event_time"] // 86400), int(withdrawn["event_time"] // 86400),
               row["origin"], row["destination"], source, row["commodity"], row["priority"] or "",
               1, row["pieces"], row["gross_weight_lbs"], row["chargeable_weight_kg"] or 0, round(foregone * 100))
    return "Eligible", summary


def reference_tables(con):
    present = {row[0] for row in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    return {table: {row[1] for row in con.execute(f"PRAGMA table_info({table})")}
            for table in REFERENCES if table in present}


def inspect(con, now, *, after="", limit=BATCH, current_only=False):
    """Read-only census page. Historical records without positive proof stay intact."""
    rows = candidates(con, now, after=after, limit=limit, current_only=current_only)
    if not rows:
        return [], ""
    held, tables = cargo_network.current_manifest_refs(con), reference_tables(con)
    output = []
    for row in rows:
        reason, summary = assess(con, row, tables, held, now)
        output.append((row["id"], reason, summary, len(row["data"] or "")))
    return output, rows[-1]["id"]


def advance(con, now):
    """The caller's writer transaction commits aggregate and deletion together."""
    if not con.in_transaction:
        raise ValueError("Cargo retention requires an active maintenance transaction.")
    state = clock(con)
    rows, cursor = inspect(con, now, after=state["cursor"] if state else "", current_only=True)
    reasons = Counter(reason for _, reason, _, _ in rows)
    for identity, _, summary, _ in rows:
        if summary is None:
            continue
        # The issued number is already protected by the native serial sequence.
        # Only receipt and ordinary expiry records were admitted above.
        con.execute("""INSERT INTO cargo_unused_native_daily VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(generated_day,withdrawn_day,origin,destination,source,commodity,service) DO UPDATE SET
            shipments=shipments+excluded.shipments,pieces=pieces+excluded.pieces,pounds=pounds+excluded.pounds,
            chargeable_kg=chargeable_kg+excluded.chargeable_kg,foregone_cents=foregone_cents+excluded.foregone_cents""", summary)
        con.execute("DELETE FROM cargo_commercial_terms WHERE shipment_id=?", (identity,))
        con.execute("DELETE FROM cargo_movements WHERE shipment_id=?", (identity,))
        con.execute("DELETE FROM cargo_shipments WHERE id=?", (identity,))
    con.execute("""INSERT INTO cargo_retention_state VALUES (1,?,?,?) ON CONFLICT(id) DO UPDATE SET
        cursor=excluded.cursor,last_run=excluded.last_run,last_count=excluded.last_count""",
        (cursor, now, reasons["Eligible"]))
    return dict(reasons)
