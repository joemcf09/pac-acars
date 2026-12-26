"""DC-03 custody, lift, shared warehouse admission and read-only CLI contracts."""

from contextlib import closing
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import cargo_network
import otto_state
from tools import cargo_capacity_baseline as baseline, cargo_capacity_replay as replay, cargo_health as health

FIXTURES = ROOT / "tests/fixtures/dc03"
NOW = replay.utc_time("2026-06-08T12:00:00Z")
DAY = health.DAY


def fixture(folder):
    db = folder / "synthetic cargo.sqlite"
    refs = folder / "reference"
    refs.mkdir()
    for name in ("airports", "fleet", "cargo_markets", "cargo_demand"):
        shutil.copyfile(ROOT / "data" / f"{name}.json", refs / f"{name}.json")
    routes = json.loads((ROOT / "data/routes.json").read_text())
    airports = json.loads((refs / "airports.json").read_text())
    airport = {r[0]: dict(zip(airports["fields"], r)) for r in airports["rows"]}
    template = next(r for r in routes if r["origin"]["icao"] == "KCVG" and r["destination"]["icao"] == "KMIA")
    corridors = (("KCVG", "KMIA"), ("KCVG", "KJFK"), ("KMIA", "KCVG"), ("KCVG", "RJAA"), ("KCVG", "KATL"))
    routes = [dict(template, id=f"FIX-{o}-{d}", category="Scheduled", aircraft=["B738F"],
                   cargo="General cargo", payload_lbs=6000, origin=dict(airport[o], icao=o),
                   destination=dict(airport[d], icao=d), distance_nm=800) for o, d in corridors]
    (refs / "routes.json").write_text(json.dumps(routes))

    with closing(sqlite3.connect(db)) as con, con:
        con.row_factory = sqlite3.Row
        cargo_network.migrate(con)
        otto_state.migrate(con)
        con.executescript("""
            CREATE TABLE bookings (pilot_id TEXT, requested_at REAL, data TEXT);
            CREATE TABLE acars_checkpoints (pilot_id TEXT, booking_at REAL, data TEXT);
            CREATE TABLE pireps (id INTEGER, pilot_id TEXT, booking_key TEXT, filed_at REAL, review_status TEXT,
              demo INT, dep TEXT, arr TEXT, status TEXT, payload_lbs REAL, category TEXT, aircraft TEXT, detail TEXT);
            CREATE TABLE bridge_inbound (shipment_id TEXT, status TEXT);
            CREATE TABLE soc_sector (id TEXT, origin TEXT, destination TEXT, dep REAL, arr REAL, types TEXT, state TEXT,
              service TEXT,rev INTEGER);
            CREATE TABLE soc_revision (service TEXT, rev INTEGER, terms TEXT);
            CREATE TABLE soc_operating_mode (id INTEGER, mode TEXT, changed_at INT, actor TEXT);
            INSERT INTO soc_operating_mode VALUES (1,'legacy',NULL,NULL);
            CREATE TABLE soc_cancellation (id TEXT);
            CREATE TABLE news (time REAL, kind TEXT, title TEXT, body TEXT, important INT, expires REAL, author TEXT);
        """)

        def shipment(sid, origin, dest, station, status, lb, m3, owner=None, key=None, late=False):
            data = {"shipment_id": sid, "shc": ["GEN"], "weight_lbs": lb, "pieces": 2,
                    "awb_doc": {"vol_m3": m3}, "deadline": NOW + DAY,
                    "unit_details": [{"weight_lbs": lb, "pieces": 2, "shc": ["GEN"]}]}
            con.execute("""INSERT INTO cargo_shipments(id,awb,booking_key,source_awb,origin,destination,current_station,
                status,shipper,consignee,commodity,pieces,gross_weight_lbs,handling,data,created_at,updated_at,reserved_booking_key)
                VALUES (?,?,?,?,?,?,?,?,'private-fixture-shipper','fixture consignee','General cargo',2,?,'[]',?,?,?,?)""",
                        (sid, "fixture-awb-" + sid, key or "ORDER:" + sid, sid, origin, dest, station,
                         status, lb, json.dumps(data), NOW - 3*DAY, NOW - 10, owner))
            con.execute("""INSERT INTO cargo_movements(shipment_id,event_key,event_type,event_time,to_station,status,details)
                VALUES(?,?,'ORDER_RECEIVED',?,?,'AT_STATION',?)""",
                        (sid, f"origin-{sid}", NOW - 3*DAY, origin,
                         json.dumps({"deadline": NOW - 600 if late else NOW + DAY})))
            return data

        booked_at = NOW - 60.0
        shipment("local", "KCVG", "KMIA", "KCVG", "AT_STATION", 1800, 10, late=True)
        shipment("transfer", "KORD", "KJFK", "KCVG", "HELD_AT_STATION", 1200, 8)
        shipment("volume-unknown", "KATL", "KMIA", "KATL", "AT_STATION", 500, None)
        shipment("ambiguous", "KATL", "KCVG", "KATL", "BOOKED", 300, None)
        shipment("external", "KATL", "KCVG", "KATL", "WITHDRAWN", 100, 1, key="INTERLINE:external")
        con.execute("INSERT INTO bridge_inbound VALUES ('external','released')")
        for sid, lb, dest, phase in (("reserved", 2000, "KATL", None), ("airborne", 1000, "KORD", "CRUISE")):
            data = shipment(sid, "KCVG", dest, "KCVG", "BOOKED", lb, 3, owner=f"{sid}:{booked_at}")
            mission = {"id": f"mission-{sid}", "category": "Scheduled", "origin": {"icao": "KCVG"},
                       "destination": {"icao": dest}, "payload_lbs": lb, "contract": sid == "reserved",
                       "soc": {"id": sid, "dep": NOW + DAY, "arr": NOW + DAY + 7200}}
            booking = {"requested_at": booked_at, "aircraft": "B738F", "mission": mission,
                       "dispatch": {"shipments": [data]}}
            con.execute("INSERT INTO bookings VALUES(?,?,?)", (sid, booked_at, json.dumps(booking)))
            if phase:
                con.execute("INSERT INTO acars_checkpoints VALUES(?,?,?)",
                            (sid, booked_at, json.dumps({"phase": phase, "saved_at": NOW - 10})))

        connected = shipment("connecting", "KCVG", "KMIA", "KMIA", "DELIVERED", 4000, 12)
        con.execute("""INSERT INTO pireps VALUES(1,'pilot','old',?,'Accepted',0,'KCVG','KATL','Delivered',
                    4000,'Scheduled','B738F',?)""", (NOW - DAY, json.dumps({
                        "dispatch": {"shipments": [connected], "destination": {"icao": "KATL"}}})))
        con.execute("""INSERT INTO pireps VALUES(2,'pilot','mid',?,'Rejected',0,'KMIA','KCVG','Delivered',
                    3000,'Scheduled','B738F','{}')""", (NOW - DAY,))
        con.execute("""INSERT INTO pireps VALUES(3,'pilot','position',?,'Accepted',0,'KMIA','KCVG','Delivered',
                    0,'Ferry','B738F','{}')""", (NOW - 2*DAY,))
        con.execute("""INSERT INTO pireps VALUES(4,'pilot','earlier',?,'Accepted',0,'KMIA','KCVG','Delivered',
                    2300,'Scheduled','B738F','{}')""", (NOW - 20*DAY,))
        for key, origin, dest, at, pid, status in (
                ("pirep:1:connecting", "KCVG", "KATL", NOW - DAY, 1, "AT_STATION"),
                ("OTTO:fixture-connection:arrival:connecting", "KATL", "KMIA", NOW - 100, None, "DELIVERED")):
            con.execute("""INSERT INTO cargo_movements(shipment_id,event_key,event_type,event_time,from_station,to_station,
                        pirep_id,status,details) VALUES ('connecting',?,'FLIGHT_ARRIVAL',?,?,?,?,?,'{}')""",
                        (key, at, origin, dest, pid, status))
        for identifier, mode, payload, origin, dest, sh in (
            ("fixture-connection", "commercial", 4000, "KATL", "KMIA", [connected]),
            ("fixture-ferry", "positioning", 0, "KCVG", "KORD", []),
        ):
            detail = {"booking": {"mission": {"origin": {"icao": origin}, "destination": {"icao": dest}},
                                  "dispatch": {"shipments": sh}}}
            con.execute("""INSERT INTO otto_flights(id,actor,request_key,network,source_id,flight_number,asset_id,
                registration,aircraft,dep,arr,committed_at,out_at,in_at,block_min,flight_min,distance_nm,payload_lbs,
                fuel_used_lbs,status,completed_at,arrived_at,detail,loading_mode)
                VALUES(?,'operator',?,'legacy',?,'FIX','asset','FIX','B738F',?,?,?,?,?,120,105,900,?,8000,
                'Completed',?,?,?,?)""",
                        (identifier, identifier, identifier, origin, dest, NOW - DAY, NOW - 7200, NOW - 100,
                         payload, NOW - 100, NOW - 100, json.dumps(detail), mode))
        for identifier, dest in (("reserved", "KATL"), ("future", "KMIA"), ("cancelled", "KJFK"),
                                 ("contract-sector", "KATL")):
            con.execute("INSERT INTO soc_sector VALUES(?,'KCVG',?,?,?,'[\"B738F\"]','planned',?,1)",
                        (identifier, dest, NOW + DAY, NOW + DAY + 7200, identifier))
        con.execute("INSERT INTO soc_revision VALUES('contract-sector',1,'{\"contract_id\":\"fixture-contract\"}')")
        con.execute("INSERT INTO soc_cancellation VALUES('cancelled')")
    return db, refs


def run(folder, db, refs, stem, *, prior=None, options=None, success=True):
    path = folder / f"{stem}.json"
    settings = FIXTURES / "settings.json"
    subcommand = "baseline" if prior is None else "replay"
    args = [sys.executable, str(ROOT / "tools/cargo_capacity.py"), subcommand, str(db), "--json", str(path),
            "--settings", str(settings), "--reference-dir", str(refs)]
    if prior is None:
        args += ["--snapshot-at", health.utc(NOW), "--source-revision", "synthetic",
                 "--history-from", health.utc(NOW - 30*DAY)]
    else:
        args += ["--baseline", str(prior), "--until", health.utc(NOW + 14*DAY), "--assumptions",
                 str(options or FIXTURES / "assumptions.json")]
    run = subprocess.run(args, capture_output=True, text=True, timeout=60)
    if success:
        assert run.returncode == 0, run.stderr
        return path, json.loads(path.read_text()), run.stdout
    assert run.returncode == 2, run
    return run.stderr


def exercise(folder):
    db, refs = fixture(folder)
    checksum = baseline.digest(db)
    path, result, summary = run(folder, db, refs, "baseline")
    custody = result["inventory"]["custody"]
    assert {key: value["awbs"] for key, value in custody.items()} == {
        "delivered": 1, "external_or_closed": 1, "observed_airborne": 1, "reserved_on_hand": 1,
        "unreserved": 3, "unresolved": 1}
    assert sum(item["awbs"] for item in custody.values()) == result["reconciliation"]["distinct_awbs"]
    stations = result["inventory"]["stations"]
    assert stations["KCVG"]["physical"]["lb"] == 5000
    assert stations["KCVG"]["transfer"]["lb"] == 1200
    assert stations["KCVG"]["physical_minus_cargo_stock_lb"] == 2000
    assert stations["KCVG"]["promise_late"]["awbs"] == 1
    assert stations["KCVG"]["station_dwell"]["buckets"]["unknown"]["rows"] == 1
    assert stations["KATL"]["physical"]["unknown_volume_awbs"] == 1
    windows = result["historical_lift"]["windows"]
    assert windows["7"]["by_awb_market"]["KCVG>KMIA"] == {
        "awb_movements": 2, "final_deliveries": 1, "actual_sectors": {"KCVG>KATL": 1, "KATL>KMIA": 1}}
    assert windows["7"]["by_actual_sector"]["KMIA>KCVG"]["human"]["recorded_freight_lb"] == 0
    assert windows["30"]["by_actual_sector"]["KMIA>KCVG"]["human"]["flights"] == 2
    assert windows["7"]["by_actual_sector"]["KCVG>KORD"]["otto"]["empty_positioning_flights"] == 1
    assert windows["7"]["by_actual_sector"]["KCVG>KORD"]["otto"]["recorded_freight_lb"] == 0
    assert windows["30"]["operator_attested_full_window"] and not windows["90"]["operator_attested_full_window"]
    assert {r["id"]: r["linked_commitment"] for r in result["forward"]["materialized_soc_next_90d"]} == {
        "reserved": True, "future": False, "contract-sector": False}
    assert next(r for r in result["forward"]["materialized_soc_next_90d"] if r["id"] == "contract-sector")["protected_contract"]
    assert any(r["protected"] for r in result["forward"]["active_commitments"])
    assert result["coverage"]["schedule_mode"] == "legacy"
    assert "fixture-awb-" not in path.read_text() and "private-fixture-shipper" not in summary
    assert baseline.digest(db) == checksum

    report_path, report, _ = run(folder, db, refs, "replay", prior=path)
    _, again, _ = run(folder, db, refs, "again", prior=path)
    assert report == again
    assert report["reconstructed_legacy"]["weeks"][0]["legacy_diagnostic_lines"] == 0
    first, second = report["proposed"]["weeks"]
    lanes = first["lanes"]
    assert lanes["KCVG>RJAA"]["status"] == "excluded"
    assert lanes["KCVG>KATL"]["status"] == "deferred"
    assert lanes["KMIA>KCVG"]["status"] == "admitted"
    assert lanes["KCVG>KMIA"]["status"] == "admitted"
    assert lanes["KCVG>KJFK"]["limiting_constraint"] == "shared_station_weight"
    assert lanes["KCVG>KMIA"]["lift"][0]["backlog"]["lb"] == 1800
    assert lanes["KCVG>KJFK"]["lift"][0]["backlog"]["lb"] == 1200
    assert all(x["ordinary_before_backlog_lb"] == 0 for x in lanes["KCVG>KATL"]["lift"])
    assert report["including_possible_otto"]["weeks"][0]["lanes"]["KCVG>KATL"]["lift"][1]["ordinary_before_backlog_lb"] > 0
    assert report["reduced_lift"]["weeks"][0]["lanes"]["KCVG>KMIA"]["proposed"]["lb"] < lanes["KCVG>KMIA"]["proposed"]["lb"]
    assert report["excluded_demand"]["weeks"][0]["lanes"]["KCVG>KMIA"]["status"] == "excluded"
    assert sum(r["proposed"]["lb"] for w in (first, second) for k, r in w["lanes"].items()
               if k.startswith("KCVG>")) <= report["proposed"]["stations"]["KCVG"]["effective_headroom_lb"]
    for week in (first, second):
        for lane in week["lanes"].values():
            assert lane["proposed"]["lb"] <= lane["demand_budget_lb"]
            assert lane["proposed"]["unknown_volume_awbs"] == 0
            assert lane["proposed"]["lb"] <= sum(slot["remaining_before_admissions_lb"] for slot in lane["lift"])
            assert lane["proposed"]["known_m3"] <= sum(slot["remaining_before_admissions_m3"] for slot in lane["lift"])
    assert report["reconstructed_legacy"]["weeks"][0]["new_orders_by_origin"]
    assert report["measured_historical_native_receipts_prior_7d"]
    assert baseline.digest(db) == checksum
    assert not list(folder.glob("*.sqlite-*"))
    error = run(folder, db, refs, "replay", prior=path, success=False)
    assert "create a new report" in error and baseline.digest(db) == checksum and report_path.exists()
    config = json.loads((FIXTURES / "assumptions.json").read_text())
    config["lift"].append(config["lift"][0])
    bad = folder / "bad.json"
    bad.write_text(json.dumps(config))
    assert "unique" in run(folder, db, refs, "invalid", prior=path, options=bad, success=False)
    assert baseline.digest(db) == checksum

    # Retired or wrong-type assumed lift cannot consume the station's backlog.
    config = json.loads((FIXTURES / "assumptions.json").read_text())
    config["lift"][0]["aircraft"] = "B733F"
    bad.write_text(json.dumps(config))
    _, mismatch, _ = run(folder, db, refs, "incompatible", prior=path, options=bad)
    slot = mismatch["proposed"]["weeks"][0]["lanes"]["KCVG>KMIA"]["lift"][0]
    assert slot["ordinary_before_backlog_lb"] == slot["backlog"]["lb"] == 0

    # A modeled arrival can precede the planned IN while settlement is still pending.
    with closing(sqlite3.connect(db)) as con, con:
        con.row_factory = sqlite3.Row
        row = con.execute("SELECT detail FROM otto_flights WHERE id='fixture-connection'").fetchone()
        detail = json.loads(row["detail"])
        con.execute("""UPDATE otto_flights SET status='Settling',completed_at=NULL,in_at=?,detail=?
            WHERE id='fixture-connection'""", (NOW + DAY, json.dumps(detail)))
        con.execute("""UPDATE cargo_shipments SET status='BOOKED',current_station='KATL',
            reserved_booking_key='OTTO:fixture-connection' WHERE id='connecting'""")
    _, expedited, _ = run(folder, db, refs, "expedited-baseline")
    station = expedited["inventory"]["stations"]["KMIA"]
    assert station["physical"]["lb"] == station["reserved_on_hand"]["lb"] == 4000
    commitment = next(r for r in expedited["forward"]["active_commitments"] if r["source_id"] == "fixture-connection")
    assert commitment["phase"] == "observed_arrived" and commitment["arrival_utc"] == health.utc(NOW - 100)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--sample-dir":
        folder = Path(sys.argv[2]).resolve()
        db, refs = fixture(folder)
        path, _, baseline_text = run(folder, db, refs, "baseline")
        _, _, replay_text = run(folder, db, refs, "replay", prior=path)
        (folder / "baseline.md").write_text(baseline_text, encoding="utf-8")
        (folder / "replay.md").write_text(replay_text, encoding="utf-8")
    else:
        with TemporaryDirectory() as temp:
            exercise(Path(temp))
        print("ok · DC-03 inventory, lift, shadow comparison and read-only CLI")
