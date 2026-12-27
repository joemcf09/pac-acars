"""Run one DC-03B inventory benchmark in an isolated temporary PAC data directory."""

import argparse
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


def run(count):
    import app as A
    import bridge
    import otto
    from otto_fixtures import dispatch_body, stock, submit
    from test_cargo_intelligence import setup

    staff, confirmation = setup(A)
    now = time.time()
    cargo = A.cargo_orders.empty_offer(A.ROUTES["PAC1022"])
    frame = stock(A, 1, now=now, origin="KCVG", destination="KCLT", aircraft="B738F")[0]
    with closing(A.db()) as con, con:
        seed(con, count, now)
    metrics = {"seeded_awbs": count}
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
    scan = {}
    stop, processing = Event(), Event()
    original = A.cargo_reconciliation.inspect

    def trace(*args, **kwargs):
        processing.set()
        return original(*args, **kwargs)

    def scan_inventory():
        started = time.monotonic()
        result = staff.post(base + "/scan", headers={"X-Cargo-Confirmation": token})
        scan.update(audit_ms=elapsed(started), audit_status=result.status_code)

    probes = []
    def contention():
        while not stop.is_set():
            started = time.monotonic()
            try:
                with closing(sqlite3.connect(A.DB_PATH, timeout=.5)) as db, db:
                    db.execute("INSERT OR REPLACE INTO bridge_meta VALUES ('benchmark','{}')")
                probes.append((elapsed(started), False))
            except sqlite3.OperationalError:
                probes.append((elapsed(started), True))
            stop.wait(.025)

    probe = Thread(target=contention)
    with patch.object(A.cargo_reconciliation, "inspect", trace):
        probe.start()
        worker = Thread(target=scan_inventory)
        worker.start()
        try:
            assert processing.wait(30)
            started = time.monotonic()
            with patch.dict(A.ROUTES, clear=True, PAC1022=A.ROUTES["PAC1022"]):
                result = A.stock_cargo_orders(background=True, force=True, release_reservations=False)
            metrics.update(stock_during_scan_ms=elapsed(started), stock_completed=result is not None)
            started = time.monotonic()
            transitions, errors = otto.advance(A.db, A.app.logger, lambda: review["planned_in"] + 60)
            metrics.update(otto_during_scan_ms=elapsed(started), otto_transitions=transitions, otto_errors=errors)
            started = time.monotonic()
            piece = dict(id="BENCH-PARTNER", gateway="KCVG", dest="KCLT", lb=400, pcs=3, from_va="BENCH")
            with patch.object(bridge, "_cfg", return_value=(True, "https://isolated.invalid", "fixture")), patch.object(
                    bridge, "_call", side_effect=lambda method, path, body=None: (
                        {"shipments": [piece]} if path.endswith("/waiting") else {"ok": True})):
                result = bridge.sync()
            metrics.update(bridge_during_scan_ms=elapsed(started), bridge_completed="error" not in result)
        finally:
            worker.join()
            stop.set()
            probe.join()
    assert scan["audit_status"] == 200 and metrics["stock_completed"] and not errors and transitions
    with closing(A.db()) as con:
        assert con.execute("SELECT status FROM otto_flights WHERE id=?", (flight_id,)).fetchone()[0] == "Completed"
        assert con.execute("SELECT 1 FROM bridge_inbound WHERE bridge_id='BENCH-PARTNER'").fetchone()
    metrics.update(scan, probes=len(probes), busy=sum(error for _,error in probes),
                   max_probe_ms=max((ms for ms,_ in probes), default=0))
    for name, query in (("search_page", "?sort=weight&q=KCVG&page=2"), ("csv", "?format=csv")):
        started = time.monotonic()
        response = staff.get(base+query)
        assert response.status_code == 200
        metrics[name + "_ms"] = elapsed(started)
        if name == "csv":
            metrics["csv_bytes"] = len(response.data)
    metrics["peak_rss_mib"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024, 1)
    return metrics


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("awbs", type=int, choices=(1000, 10000, 50000))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    with TemporaryDirectory(prefix="pac-dc03b-", dir=args.output.resolve().parent) as directory:
        os.environ["PAC_DATA_DIR"] = directory
        shutil.copyfile(ROOT / "data/runways.json", Path(directory) / "runways.json")
        result = run(args.awbs)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
