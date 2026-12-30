"""Replay ADM-03 on a disposable operational schema with realistic synthetic recorder data."""

from argparse import ArgumentParser
from contextlib import closing
from pathlib import Path
import os
import resource
import sys
import tempfile
import time
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import cargo_reconciliation
import database_maintenance as maintenance
import database_compaction as offline
import finance_reporting as finance
from maintenance_lock import hold, workspace
import pirep_telemetry as telemetry
from tools.benchmark_finance_telemetry import (
    NOW, PERIODS, emit, fixture_documents, metrics, populate, report, writer,
)


def seed(app, count, docs):
    with closing(app.db()) as con:
        populate(con, count, docs)
        with con:
            finance.migrate(con)
            con.execute("""INSERT INTO pilots(id,name,status,staff,password_hash)
                VALUES('PAC0001','Synthetic administrator','Active',1,'benchmark-only')
                ON CONFLICT(id) DO UPDATE SET password_hash='benchmark-only',staff=1""")
            con.execute("""INSERT INTO cargo_shipments(id,awb,source_awb,booking_key,origin,destination,current_station,status,
                shipper,consignee,commodity,pieces,gross_weight_lbs,handling,data,created_at,updated_at)
                VALUES('bench','901-01234567','bench','ORDER:bench','KCVG','KSEA','KSEA','DELIVERED',
                       'Fixture','Fixture','Express parcels',30,3000,'[]','{}',1,101)""")
            con.execute("""INSERT INTO cargo_commercial_terms VALUES
                ('bench','bench','native','KCVG','KSEA',25,1,1200,3000,1800,'tariff',100)""")
            con.execute("""INSERT INTO cargo_commercial_effects(operation,shipment_id,lower_bound,upper_bound,amount_cents,recorded_at)
                VALUES('PIREP:19','bench',0,1000000,1800,101)""")
            con.execute("""INSERT INTO mx_events(id,asset_id,recorded,kind,actor,data)
                VALUES('bench','asset-a',101,'inspection','PAC0001','{}')""")
        con.execute("PRAGMA wal_checkpoint(TRUNCATE)")


def evidence(con, app):
    flight = con.execute(f"""SELECT p.detail,p.score,{telemetry.COLUMNS}
        FROM pireps p {telemetry.JOIN} WHERE p.id=19""").fetchone()
    ui = app.va.stats("PAC0001")
    reports = {tab: report(finance, con, tab, PERIODS["quarter"]) for tab in
               ("overview", "statements", "fleet", "network", "costs", "ledger", "trends", "commercial")}
    assert reports["overview"]["bridge_difference"] == 0
    return (telemetry.full_detail(flight), flight["score"], ui, reports,
            cargo_reconciliation.inspect(con, NOW.timestamp()),
            tuple(map(tuple, con.execute("SELECT * FROM cargo_commercial_effects ORDER BY operation"))),
            tuple(map(tuple, con.execute("SELECT * FROM mx_events ORDER BY id"))))


def run(work, target):
    os.environ["PAC_DATA_DIR"] = str(work)
    os.environ["SQLITE_TMPDIR"] = str(work)
    import app

    docs = tuple(fixture_documents())
    # Estimate overflow pages and index overhead from the same schema and fixture.
    app.DB_PATH = work / "calibrate.sqlite"
    with closing(app.db()) as con:
        empty = maintenance.storage(con, app.DB_PATH)["allocated"]
        populate(con, 768, docs)
        finance.migrate(con)
        measured = maintenance.storage(con, app.DB_PATH)["allocated"]
    db = app.DB_PATH = work / "logbook.db"
    count = round((target * 1_000_000 - empty) / ((measured - empty) / 768) / len(docs)) * len(docs)
    seed(app, count, docs)
    with hold(db), closing(maintenance.control(db)) as control, closing(maintenance.connect(db)) as con:
        baseline = evidence(con, app)
        initial = maintenance.storage(con, db)
        stamp = time.monotonic()
        receipt = maintenance.archive_snapshot(con, db, initial["allocated"], workspace(db), f"backup-{uuid4().hex}.zip")
        backup_seconds = time.monotonic() - stamp
        actor = "PAC0001"
        with control:
            maintenance.record(control, "verified_backup", "complete", actor, receipt)
        scan = maintenance.scan(con, control, db, "preview", actor, lambda *_: True)
        assert scan["candidates"] == count
        details = dict(identity=maintenance.identity(db), end_id=scan["end_id"], total=count)
        with control:
            maintenance.record(control, "migration", "running", actor, details)
        emit(target_mb=target, stage="ready", rows=count, initial_bytes=initial["allocated"],
             backup_bytes=receipt["bytes"], backup_seconds=round(backup_seconds, 2))
        with writer(db) as (waits, errors):
            assert maintenance.migrate(con, control, db, actor, details, lambda *_: True) == "complete"
        state = maintenance.migration(con)
        assert state["moved"] == count and state["skipped"] == 0
        assert state["before_bytes"] == scan["before_bytes"] and state["after_bytes"] == scan["after_bytes"]
        assert evidence(con, app) == baseline
        con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        plan = dict(starts=time.time()-1, ends=time.time()+1800, identity=maintenance.identity(db), backup=receipt["name"])
        with control:
            maintenance.record(control, "compaction", "approved", actor, plan)
        stamp = time.monotonic()
        result = offline.compact(control, con, db)
        compact_seconds = time.monotonic() - stamp
    with closing(maintenance.connect(db, readonly=True)) as con:
        assert evidence(con, app) == baseline
    emit(target_mb=target, stage="passed", rows=count, initial_bytes=initial["allocated"],
         backup_bytes=receipt["bytes"], backup_seconds=round(backup_seconds, 2),
         migration_seconds=round(details["elapsed"], 2), compact_seconds=round(compact_seconds, 2),
         compression_ratio=round(state["before_bytes"]/state["after_bytes"], 3),
         writer_transactions=len(waits), writer_ms=metrics(waits), writer_errors=errors,
         physical_before=result["before"], physical_after=result["after"],
         peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--mb", required=True, type=int)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="adm03-", dir=args.workspace.resolve()) as folder:
        run(Path(folder), args.mb)
