"""Run one DC-03B inventory benchmark in an isolated temporary PAC data directory."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import os
from pathlib import Path
import resource
import shutil
import sqlite3
import sys
from tempfile import TemporaryDirectory
from threading import Event, Thread
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]


def seed(con, count, now):
    from cargo_revenue import frozen_terms, remember

    stations = ("KCVG", "KDFW", "PANC", "KSFO", "VHHH", "KSEA")
    for i in range(count):
        origin = stations[i % len(stations)]
        awb, sid = f"901-{27000000 + i}", f"{i+1:032x}"
        status = "DELIVERED" if i % 13 == 0 else "BOOKED" if i % 11 == 0 else "AT_STATION"
        external = i % 17 == 0
        key = ("INTERLINE:" if external else "ORDER:") + sid
        weight = 12500.5 if i < 780 else 3120.25 + i % 21
        units = {"weight_lbs": weight, "pieces": 1 if i < 780 else 12}
        data = dict(awb=awb, shipment_id=sid, cargo_source_awb=sid, weight_lbs=weight, pieces=units["pieces"],
                    contents="Express parcels", service="EXPRESS", destination={"icao": "KCLT"},
                    shipper={"name": "Synthetic"}, consignee={"name": "Synthetic"}, shc=["GEN"],
                    awb_doc={"vol_m3": 9, "chg_kg": 1500}, unit_details=[units],
                    order=not external, unified_persistent_cargo=not external and i % 2 == 0)
        if external:
            data["interline"] = {"bridge_id": sid, "original_pieces": units["pieces"]}
        if i % 19 == 0:
            data["weight_lbs"] -= 1
        con.execute("""INSERT INTO cargo_shipments(id,awb,source_awb,booking_key,origin,destination,current_station,status,
            shipper,consignee,commodity,pieces,gross_weight_lbs,chargeable_weight_kg,handling,data,created_at,updated_at,reserved_booking_key)
            VALUES (?,?,?,?,?,'KCLT',?,?, 'Synthetic','Synthetic','Express parcels',?,?,1500,'[]',?,?,?,?)""",
            (sid, awb, sid, key, origin, "KCLT" if status == "DELIVERED" else origin, status, units["pieces"], weight,
             json.dumps(data), now-1000, now-1000, "FIXTURE:hold" if status == "BOOKED" else None))
        con.execute("""INSERT INTO cargo_movements(shipment_id,event_key,event_type,event_time,to_station,status,details)
            VALUES(?,?,?,?,?,'AT_STATION',?)""", (sid, "receipt:" + sid, "INTERLINE_RECEIVED" if external else "ORDER_RECEIVED",
            now-1000, origin, json.dumps(dict(weight_lbs=weight,pieces=units["pieces"],deadline=now-2000+i))))
        if external:
            con.execute("""INSERT INTO bridge_inbound(bridge_id,shipment_id,awb,gateway,dest,lb,status)
                VALUES(?,?,?,?,'KCLT',?,'taken')""", (sid, sid, awb, origin, weight))
            if i % 3 == 0:
                remember(con, frozen_terms(sid, key, "tariff", origin, "KCLT", 400, .2, 1500, weight, 30000, "fixture"))


def run(count, *, without_audit=False):
    import analysis
    import app as A
    import bridge
    import cargo_integrity_api
    import otto
    from flightgen import fly
    from otto_fixtures import dispatch_body, stock, submit
    from test_cargo_intelligence import setup
    from test_staff_schedules import PASSWORD, json_ok
    from tracker import FlightRecorder

    staff, confirmation = setup(A)
    json_ok(staff.post("/api/settings", json={"enforce_ranks": False, "enforce_pilot_location": False,
        "require_release_signature": False, "directional_cargo_demand": False}))
    human = A.app.test_client()
    json_ok(human.post("/api/auth/login", json={"pilot_id": "PAC0001", "password": PASSWORD}))
    dispatcher = A.app.test_client()
    json_ok(dispatcher.post("/api/auth/login", json={"pilot_id": "PAC0001", "password": PASSWORD}))
    dispatch_token = json_ok(dispatcher.get("/api/staff/otto"))["confirmation"]
    now = time.time()
    cargo = A.cargo_orders.empty_offer(A.ROUTES["PAC1022"])
    frame, pilot_frame = stock(A, 2, now=now, origin="KCVG", destination="KCLT", aircraft="B738F")
    next_frame = stock(A, 1, now=now, origin="KCVG", destination="KLAX", aircraft="B763F")[0]
    with closing(A.db()) as con, con:
        seed(con, count, now)
    metrics = {"seeded_awbs": count, "database_mib": round(Path(A.DB_PATH).stat().st_size / 1024**2, 1)}
    elapsed = lambda started: round((time.monotonic()-started)*1000, 1)
    started = time.monotonic()
    with closing(A.db()) as con:
        selected = A.automatic_cargo(con, cargo, "B738F", room=42000, now=now)
    metrics["allocation_ms"] = elapsed(started)
    assert selected
    metrics["allocated"] = len(selected)
    metrics["last_selected_awb"] = selected[-1]["awb"]
    booking = dict(mission=cargo, aircraft="B738F", flight_number=cargo["id"], requested_at=now, manifest_seed="benchmark")
    started = time.monotonic()
    A.build_dispatch_with_transfers(booking, selected, room_lbs=42000, captain={"name": "Synthetic"})
    metrics["human_manifest_ms"] = elapsed(started)
    started = time.monotonic()
    _, review = submit(staff, confirmation, dispatch_body("PAC1022", frame), commit=False)
    metrics["otto_preview_ms"] = elapsed(started)
    flight_id, _, review = submit(staff, confirmation, dispatch_body("PAC1022", frame))

    base = "/api/staff/cargo-demand/integrity"
    token = staff.get(base).json["confirmation"]
    scan = {"audit_enabled": not without_audit}
    stop, processing = Event(), Event()
    original = A.cargo_reconciliation.inspect
    backup = cargo_integrity_api.copy_snapshot
    publish = A.cargo_reconciliation.publish
    phase = "before_scan"

    def capture(*args):
        nonlocal phase
        phase = "snapshot"
        started = time.monotonic()
        backup(*args)
        scan["snapshot_ms"] = elapsed(started)

    def trace(*args, **kwargs):
        nonlocal phase
        phase = "inspection"
        processing.set()
        started = time.monotonic()
        try:
            return original(*args, **kwargs)
        finally:
            scan["inspection_ms"] = elapsed(started)
            phase = "publication"

    def scan_inventory():
        nonlocal phase
        started = time.monotonic()
        result = staff.post(base + "/scan", headers={"X-Cargo-Confirmation": token})
        scan.update(audit_ms=elapsed(started), audit_status=result.status_code)
        phase = "after_scan"
        processing.set()

    def write_findings(*args, **kwargs):
        started = time.monotonic()
        try:
            return publish(*args, **kwargs)
        finally:
            scan.setdefault("publication_write_ms", []).append(elapsed(started))

    probes = []
    def contention():
        while not stop.is_set():
            started = time.monotonic()
            label = phase
            try:
                with closing(sqlite3.connect(A.DB_PATH, timeout=.5)) as db, db:
                    db.execute("INSERT OR REPLACE INTO bridge_meta VALUES ('benchmark','{}')")
                probes.append((label, elapsed(started), False))
            except sqlite3.OperationalError:
                probes.append((label, elapsed(started), True))
            stop.wait(.025)

    def stocking():
        started = time.monotonic()
        result = A.stock_cargo_orders(background=True, force=True, release_reservations=False)
        assert result is not None
        return {"stock_ms": elapsed(started), "stock_created": result["created"]}

    def settle_otto():
        started = time.monotonic()
        transitions = errors = 0
        for attempt in range(1, 9):
            moved, failed = otto.advance(A.db, A.app.logger, lambda: review["planned_in"] + attempt * 60)
            transitions += moved
            errors += failed
            with closing(A.db()) as con:
                if con.execute("SELECT status FROM otto_flights WHERE id=?", (flight_id,)).fetchone()[0] == "Completed":
                    break
        assert transitions == 3 and not errors
        settlement_ms = elapsed(started)
        started = time.monotonic()
        submit(dispatcher, dispatch_token, dispatch_body("PAC1001", next_frame))
        return {"otto_ms": settlement_ms, "otto_transitions": transitions, "otto_attempts": attempt,
                "otto_dispatch_ms": elapsed(started)}

    def bridge_sync():
        started = time.monotonic()
        piece = dict(id="BENCH-PARTNER", gateway="KCVG", dest="KCLT", lb=400, pcs=3, from_va="BENCH")
        with patch.object(bridge, "_cfg", return_value=(True, "https://isolated.invalid", "fixture")), patch.object(
                bridge, "_call", side_effect=lambda method, path, body=None: (
                    {"shipments": [piece]} if path.endswith("/waiting") else {"ok": True})):
            for attempt in range(1, 9):
                result = bridge.sync()
                error = result.get("error") or bridge.STATUS.get("last_error") or ""
                if "database is locked" not in error:
                    break
                time.sleep(.05)
        assert not error, (result, error)
        return {"bridge_ms": elapsed(started), "bridge_attempts": attempt}

    def human_post(url, data):
        for attempt in range(1, 9):
            result = human.post(url, json=data)
            if result.status_code != 500 or b"database is locked" not in result.data:
                break
            time.sleep(.05)
        return json_ok(result), attempt

    def file_pirep():
        started = time.monotonic()
        registration, sid, _ = pilot_frame
        booking, booking_attempts = human_post("/api/booking", dict(mission_id="PAC1022", aircraft="B738F",
            airframe=registration, cargo_transfer_ids=[sid], ofp={"payload_lbs": 4000}))
        booking_ms = elapsed(started)
        human_post("/api/acars/app/start", {"source": "MSFS", "requested_at": booking["requested_at"]})
        runways = analysis.runways(A.DATA)
        recorder = FlightRecorder(booking)
        for sample in fly("KCVG", runways["KCVG"][0][0], "KCLT", runways["KCLT"][0][0],
                          zfw=round(A.FLEET["B738F"]["mtow_lbs"] * .55), fuel0=25_000):
            recorder.update(sample)
        _, acars_attempts = human_post("/api/acars/app/complete", {"source": "MSFS", "record": recorder.export(),
                                                                    "requested_at": booking["requested_at"]})
        started = time.monotonic()
        report, pirep_attempts = human_post("/api/pirep", {})
        if report["review_status"] == "Pending":
            json_ok(human.post(f"/api/staff/reviews/{report['id']}", json={"action": "accept"}))
        return {"human_booking_ms": booking_ms, "human_booking_attempts": booking_attempts,
                "acars_complete_attempts": acars_attempts, "pirep_ms": elapsed(started),
                "pirep_attempts": pirep_attempts, "pirep_id": report["id"]}

    probe = Thread(target=contention)
    with patch.object(A.cargo_reconciliation, "inspect", trace), patch.object(cargo_integrity_api, "copy_snapshot", capture), \
            patch.object(A.cargo_reconciliation, "publish", write_findings):
        probe.start()
        worker = Thread(target=scan_inventory)
        if without_audit:
            phase = "control"
            processing.set()
        else:
            worker.start()
        try:
            assert processing.wait(15)
            with ThreadPoolExecutor(4) as pool:
                jobs = [pool.submit(work) for work in (stocking, settle_otto, bridge_sync, file_pirep)]
                for job in jobs:
                    metrics.update(job.result())
        finally:
            if not without_audit:
                worker.join()
            stop.set()
            probe.join()
    assert without_audit or scan["audit_status"] == 200, scan
    with closing(A.db()) as con:
        assert con.execute("SELECT status FROM otto_flights WHERE id=?", (flight_id,)).fetchone()[0] == "Completed"
        assert con.execute("SELECT 1 FROM bridge_inbound WHERE bridge_id='BENCH-PARTNER'").fetchone()
        assert con.execute("SELECT review_status,status FROM pireps WHERE id=?", (metrics.pop("pirep_id"),)).fetchone()[:] == (
            "Accepted", "Delivered")
    stop.clear()
    probe = Thread(target=contention)
    probe.start()
    try:
        for name, url in (("search_page", base + "?sort=weight&q=KCVG&page=2"), ("inventory_csv", base + "?format=csv"),
                          ("history_csv", "/api/staff/otto?tab=history&format=csv")):
            phase = name
            started = time.monotonic()
            response = staff.get(url)
            assert response.status_code == 200, (name, response.status_code)
            if name.endswith("_csv"):
                metrics[name + "_bytes"] = len(response.data)
            metrics[name + "_ms"] = elapsed(started)
    finally:
        stop.set()
        probe.join()
    metrics.update(scan, probes=len(probes), busy=sum(error for _, _, error in probes),
                   probe_phases={label: {"busy": sum(error for _, error in group),
                                         "max_ms": max(ms for ms, _ in group), "count": len(group)}
                                 for label in sorted({label for label, _, _ in probes})
                                 if (group := [(ms, error) for start_phase, ms, error in probes if start_phase == label])})
    metrics["peak_rss_mib"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024, 1)
    return metrics


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("awbs", type=int, choices=(1000, 10000, 50000))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--without-audit", action="store_true")
    args = parser.parse_args()
    with TemporaryDirectory(prefix="pac-dc03b-", dir=args.output.resolve().parent) as directory:
        os.environ["PAC_DATA_DIR"] = directory
        shutil.copyfile(ROOT / "data/runways.json", Path(directory) / "runways.json")
        result = run(args.awbs, without_audit=args.without_audit)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
