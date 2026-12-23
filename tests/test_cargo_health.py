"""Synthetic, read-only DC-00 reporting contract."""

from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import cargo_network
from tools import cargo_health as health


NOW = health.parse_time("2026-12-23T12:00:00Z")
DAY = health.DAY


def fixture(path):
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    cargo_network.migrate(con)
    con.executescript("""
        CREATE TABLE bookings (pilot_id TEXT, requested_at REAL, data TEXT);
        CREATE TABLE acars_checkpoints (pilot_id TEXT, booking_at REAL, data TEXT);
        CREATE TABLE pireps (id INTEGER, pilot_id TEXT, booking_key TEXT, filed_at REAL, review_status TEXT,
                             demo INT, dep TEXT, arr TEXT, status TEXT, payload_lbs REAL);
        CREATE TABLE bridge_inbound (shipment_id TEXT, status TEXT);
        CREATE TABLE soc_sector (id TEXT, origin TEXT, destination TEXT, dep REAL, state TEXT);
        CREATE TABLE soc_cancellation (id TEXT);
        CREATE TABLE fake_credentials (secret TEXT);
        INSERT INTO fake_credentials VALUES ('private-token-never-output');
    """)

    def shipment(sid, state, lbs, age, *, key=None, awb=None, station="KCVG", data=None, reserved=None):
        at = NOW - age * DAY
        con.execute("""INSERT INTO cargo_shipments(id,awb,booking_key,source_awb,origin,destination,current_station,
            status,shipper,consignee,commodity,pieces,gross_weight_lbs,handling,data,created_at,updated_at,reserved_booking_key)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,'[]',?,?,?,?)""",
                    (sid, awb or f"awb-{sid}", key or f"ORDER:{sid}", f"source-{sid}", "KCVG", "KMIA", station,
                     state, "private-customer", "private-consignee", "electronics", 2, lbs,
                     json.dumps(data or {"order": True}), at, at, reserved))

    def event(sid, kind, age, status, frm=None, to=None, pirep=None):
        at = NOW - age * DAY
        con.execute("""INSERT INTO cargo_movements(shipment_id,event_key,event_type,event_time,status,from_station,
            to_station,pirep_id,details) VALUES(?,?,?,?,?,?,?,?,'{}')""",
                    (sid, f"{sid}:{kind}:{pirep}:{at}", kind, at, status, frm, to, pirep))

    active_at = NOW - 0.5 * DAY
    stale_at = NOW - 5 * DAY
    active_key, stale_key = f"P1:{active_at}", f"P2:{stale_at}"
    shipment("parent", "DELIVERED", 600, 4, key="P3:123", awb="parent-awb")
    shipment("split", "AT_STATION", 400, 4, key="RECOVERY:P3:123",
             data={"recovery_source_awbs": ["parent-awb"], "recovery_for": "PAC001"})
    shipment("mid", "AT_STATION", 300, 46, station="KATL", data={"deadline": NOW - DAY})
    shipment("external", "WITHDRAWN", 500, 2)
    shipment("active", "BOOKED", 700, 1, reserved=active_key)
    shipment("stale", "BOOKED", 800, 6, reserved=stale_key)
    shipment("orphan", "BOOKED", 900, 8, key="P4:123")
    shipment("interline", "WITHDRAWN", 100, 0.25, key="INTERLINE:partner")
    shipment("dated", "AT_STATION", 450, 0.25, data={"deadline": NOW - 2 * DAY})
    shipment("no_due", "AT_STATION", 350, 4)
    shipment("final", "DELIVERED_LATE", 600, 1)
    shipment("rejected", "AT_STATION", 270, 2)
    shipment("corrupt", "UNKNOWN", 0, 2, key="unknown")
    for sid in ("mid", "external", "active", "stale", "dated", "no_due", "final", "rejected"):
        event(sid, "ORDER_RECEIVED", 46 if sid == "mid" else 1.5, "AT_STATION", None, "KCVG")
    event("parent", "BOOKED", 4, "BOOKED")
    event("parent", "FLIGHT_ARRIVAL", 4, "DELIVERED", "KCVG", "KMIA", 1)
    event("split", "SPLIT_LOAD_WAITING", 4, "AT_STATION")
    event("mid", "FLIGHT_ARRIVAL", 0.8, "AT_STATION", "KCVG", "KATL", 2)
    event("final", "FLIGHT_ARRIVAL", 0.9, "AT_STATION", "KCVG", "KATL", 3)
    event("final", "FLIGHT_ARRIVAL", 0.2, "DELIVERED_LATE", "KATL", "KMIA", 4)
    event("rejected", "FLIGHT_ARRIVAL", 0.2, "DELIVERED", "KCVG", "KMIA", 9)
    event("rejected", "FLIGHT_REJECTED", 0.1, "AT_STATION", "KMIA", "KCVG", 9)
    event("external", "ORDER_WITHDRAWN", 0.1, "WITHDRAWN")
    event("active", "TRANSFER_BOOKED", 0.5, "BOOKED")
    event("stale", "TRANSFER_BOOKED", 5, "BOOKED")
    event("interline", "INTERLINE_RECEIVED", 11, "AT_STATION")
    event("missing", "CLAIMED", 1, "AT_STATION")
    con.execute("INSERT INTO bridge_inbound VALUES ('interline','released')")
    for pilot, at, sid, weight in [("P1", active_at, "active", 700), ("P2", stale_at, "stale", 800)]:
        data = {"requested_at": at, "dispatch": {"shipments": [{"shipment_id": sid, "weight_lbs": weight}]}}
        con.execute("INSERT INTO bookings VALUES (?,?,?)", (pilot, at, json.dumps(data)))
    con.execute("INSERT INTO acars_checkpoints VALUES ('P1',?, '{}')", (active_at,))
    con.execute("INSERT INTO pireps VALUES (5,'P2',?,?,'Accepted',0,'KCVG','KMIA','Delivered',950)", (str(stale_at), NOW - 1))
    con.execute("INSERT INTO soc_sector VALUES ('sector','KCVG','KMIA',?,'planned')", (NOW + DAY,))
    con.execute("INSERT INTO soc_sector VALUES ('cancel','KCVG','KMIA',?,'planned')", (NOW + DAY,))
    con.execute("INSERT INTO soc_cancellation VALUES ('cancel')")
    # Larger population exercises count and mass beyond the API's page limit.
    for n in range(300):
        shipment(f"extra-{n}", "AT_STATION", 10, 10)
    con.commit()
    con.close()


with TemporaryDirectory() as folder:
    db = Path(folder) / "test ?cargo.sqlite"
    fixture(db)
    before = sha256(db.read_bytes()).digest()
    path = Path(folder) / "aggregate.json"
    args = [sys.executable, str(ROOT / "tools/cargo_health.py"), str(db),
            "--snapshot-at", health.utc(NOW), "--reference-dir", str(ROOT / "data"), "--json", str(path)]
    proc = subprocess.run(args, check=True, capture_output=True, text=True)
    raw = path.read_text()
    result = json.loads(raw)
    assert "private-" not in raw + proc.stdout
    assert "parent-awb" not in raw and "P1:" not in raw
    assert result["distinct_awbs"] == 313
    assert result["overview_counts"]["waiting"] == 305
    assert result["first_300_waiting"]["waiting_rows"]["rows"] == 300
    assert result["inventory"]["outstanding_known"]["lb"] == 7170
    assert result["overview_counts"]["transit"] == 3
    assert result["overview_counts"]["delivered"] == 2
    assert result["overview_counts"]["overdue"] == 304
    assert result["waiting_ages"]["record_creation"]["buckets"][">45d"]["rows"] == 1
    assert result["waiting_ages"]["station_dwell_proxy"]["buckets"]["<24h"]["rows"] == 2
    assert result["reservations"]["booked_with_checkpoint"]["lb"] == 700
    assert result["reservations"]["booked_with_filed_pirep"]["lb"] == 800
    assert result["reservations"]["booked_72h_or_older_no_checkpoint_evidence"]["rows"] == 1
    assert result["reservations"]["booked_without_current_bid"]["lb"] == 900
    assert result["split_links"] == {"child_rows": 1, "distinct_linked_parent_awbs": 1}
    week = result["flow"]["windows_days"]["7"]
    assert week["split_recovery_created"]["lb"] == 400
    assert week["intermediate_standing_arrivals"]["rows"] == 2
    assert week["first_standing_pickups"]["rows"] == 3
    assert week["final_standing_arrivals"]["lb"] == 1200
    assert week["competing_carrier"]["rows"] == 1
    assert week["interline_release_inferred"]["lb"] == 100
    assert result["flow"]["windows_days"]["30"]["external_inbound"]["rows"] == 1
    assert result["flow"]["overview_activity"]["FLIGHT_ARRIVAL"] == 4
    assert result["flow"]["net_inventory_change"] is None
    assert result["network"]["soc_next_30d_materialized_planned_sectors"]["KCVG>KMIA"] == 1
    assert result["network"]["accepted_flown_sectors_90d"]["KCVG>KMIA"]["flights"] == 1
    assert subprocess.run(args, capture_output=True).returncode == 2
    assert path.read_text() == raw and sha256(db.read_bytes()).digest() == before
    missing = Path(folder) / "missing.db"
    assert subprocess.run([*args[:2], str(missing), *args[3:]], capture_output=True).returncode == 2
    assert not missing.exists()

print("ok: cargo inventory, aging, movement, split, interline and reservations on an unchanged SQLite snapshot")
