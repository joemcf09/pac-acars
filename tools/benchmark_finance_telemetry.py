"""Benchmark FIN-03/FIN-03A on disposable, realistic-width synthetic logbooks."""

from argparse import ArgumentParser
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import random
import resource
import sqlite3
from statistics import median
import subprocess
import sys
import tempfile
from threading import Event, Thread
from time import perf_counter, process_time
import tracemalloc
from types import ModuleType
from zipfile import ZIP_DEFLATED, ZipFile
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import finance_reporting as candidate
from finance_periods import requested
import pirep_telemetry as telemetry
from tools.migrate_pirep_telemetry import begin, step
from tools.pirep_storage import inspect

NOW = datetime(2026, 12, 28, 12, tzinfo=timezone.utc)
SETTINGS = {"starting_capital": 10_000_000, "acmi_enabled": True}
PERIODS = {
    "month": {"period": "custom", "start": "2026-11-01", "end": "2026-11-30"},
    "quarter": {},
    "annual": {"period": "year", "year": "2025"},
    "historical": {"quarter": "2025-Q1"},
}
ECONOMY = {"operating_terms": {"ownership": "owned", "aircraft": {"max_payload_lbs": 95000}},
           "costs": {"fuel": 7201.5, "crew": 2100, "maintenance": 1991.3, "ownership": 512.8},
           "aircraft_allocation": 2670.4, "fuel_settlement": {"method": "weighted_average", "policy_enabled": True}}


def fixture_documents():
    rng = random.Random(303)
    for i in range(24):
        n = 120 + 37 * i
        track = []
        for j in range(n):
            fraction = j / (n - 1)
            phase = "CLIMB" if fraction < .12 else "DESCENT" if fraction > .82 else "CRUISE"
            alt = round(35000 * min(1, fraction / .12, (1 - fraction) / .18) + rng.uniform(-5, 5))
            track.append([round(39 + i / 8 + .9 * fraction + rng.uniform(-.0001, .0001), 5),
                          round(-84 - i / 9 - 25 * fraction + rng.uniform(-.0001, .0001), 5),
                          alt, phase, 1760000000 + i * 18000 + j * 13.021])
        profile = [[sample[0], sample[1], sample[2], sample[-1]] for sample in track[-70:]]
        yield json.dumps({"v": 2, "track": track, "profile": profile, "events": [{"kind": "landing", "t": track[-1][-1]}],
                          "timeline": [{"phase": "OUT", "t": track[0][-1]}],
                          "breakdown": [["Smooth landing", 0]], "economics": ECONOMY if i % 3 else {"costs": ECONOMY["costs"]},
                          "dispatch": {"shipments": [{"awb": "901-01234567", "weight_lbs": 3000}]}})


def populate(con, count, docs):
    start = datetime(2025, 1, 1, tzinfo=timezone.utc).timestamp()
    stride = (NOW.timestamp() - start) / count
    con.execute("PRAGMA journal_mode=WAL")
    with con:
        for name in ("idx_pireps_finance_summary", "idx_pireps_report_reference", "idx_finance_otto_cash",
                     "idx_finance_wallet_time", "idx_finance_company_time"):
            con.execute("DROP INDEX IF EXISTS " + name)
        con.executemany("""INSERT INTO pireps(filed_at,pilot_id,review_status,demo,aircraft,asset_id,airframe,dep,arr,
            category,mission_id,status,flight_number,block_min,distance_nm,payload_lbs,fuel_used_lbs,revenue,cost,profit,score,detail)
            VALUES (?,?,?,?, 'B763F',?,?,'KCVG','KSEA','Scheduled',?,'Delivered','PAC101',
            120,900,32000,12300,25000.5,18000.25,7000.25,98,?)""",
            ((start+i*stride, f"PAC{i%200+1:04}", "Pending" if i%19==0 else "Accepted", int(i%53==0),
              f"asset-{i%65}", f"TEST{i%65}", f"SOC:sector-{i}", docs[i%len(docs)]) for i in range(count)))
        con.executemany("""INSERT INTO wallet(time,kind,amount,pilot_id,pirep_id) VALUES(?, ?,14.25,'PAC0001',?)""",
            ((start+i*stride, ("profit_share","base_pay","per_diem","role_stipend")[i%4], i+1) for i in range(count)))
        con.executemany("INSERT INTO company_ledger(time,kind,amount) VALUES(?,'lease',-450.25)",
                        ((start+i*stride*50,) for i in range(count//50)))
        con.executemany("""INSERT INTO otto_flights(id,actor,request_key,network,source_id,flight_number,asset_id,registration,
            aircraft,dep,arr,committed_at,out_at,in_at,block_min,flight_min,distance_nm,payload_lbs,fuel_used_lbs,
            status,completed_at,revenue,cost,detail,settlement)
            VALUES(?,'PAC0001',?,?,?,'PAC102','asset-otto','N123X','B763F','KCVG','KSEA',1,2,3,90,80,800,31000,10000,
            'Completed',?,24000.50,16000.25,'{"booking":{"mission":{"soc":{"service":"service-1"}}}}',?)""",
            ((f"otto-{i}", f"request-{i}", "soc" if i%2 else "legacy", f"sector-{i}",
              start+i*stride*3, json.dumps(ECONOMY)) for i in range(count//3)))
        con.executemany("""INSERT INTO system_flights(id,flight_number,operation_type,request_key,asset_id,registration,aircraft,
            operator,requester,dep,arr,distance_nm,modeled_nm,block_min,flight_min,fuel_used_lbs,cycles,payload_lbs,revenue,cost,
            wallet_fee,wallet_discount,requested_at,completed_at,execution_mode,status,method_version,detail)
            VALUES(?,?,'REPOSITION',?,'asset-a','N321S','B763F','system','PAC0001','KSEA','KCVG',500,500,60,55,2100,1,0,
            0,500.25,0,0,1,?,'instant','Completed',1,'{"costs":{"fuel":200}}')""",
            ((f"ferry-{i}", f"AF-{i}", f"ferry-req-{i}", start+i*stride*50) for i in range(count//50)))
    con.execute("PRAGMA wal_checkpoint(TRUNCATE)")


def codec_measure(docs):
    raw = [telemetry.document({key: value for key, value in telemetry.members(document).items()
                               if key in telemetry.FIELDS}).encode() for document in docs]
    results = []
    for level in (None, 1, 3, 6):
        tracemalloc.start()
        start = perf_counter()
        payloads = [zlib.compress(value, level) if level is not None else bytes(value) for value in raw]
        encoded = (perf_counter()-start)*1000
        start = perf_counter()
        assert [zlib.decompress(value) if level is not None else value for value in payloads] == raw
        decoded = (perf_counter()-start)*1000
        _, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        results.append(dict(level=level, raw_bytes=sum(map(len, raw)), encoded_bytes=sum(map(len, payloads)),
                            encode_ms=round(encoded/len(raw), 3), decode_ms=round(decoded/len(raw), 3), peak_bytes=peak))
    return results


def emit(**data):
    print(json.dumps(data, sort_keys=True), flush=True)


def metrics(values):
    p95 = sorted(values)[math.ceil(.95*len(values))-1]
    return {"p50": round(median(values), 2), "p95": round(p95, 2)}


@contextmanager
def writer(path):
    stop, ready = Event(), Event()
    durations, failures = [], []

    def writes():
        with closing(sqlite3.connect(path, timeout=.08)) as con:
            ready.set()
            while not stop.is_set():
                start = perf_counter()
                try:
                    with con:
                        con.execute("UPDATE wallet SET amount=amount WHERE id=1")
                        con.execute("UPDATE otto_flights SET attempts=attempts+1 WHERE id='otto-1'")
                except sqlite3.Error as exc:
                    failures.append(getattr(exc, "sqlite_errorname", "error"))
                durations.append((perf_counter()-start)*1000)
                stop.wait(.012)

    thread = Thread(target=writes)
    thread.start()
    ready.wait()
    try:
        yield durations, failures
    finally:
        stop.set()
        thread.join()


def report(r, con, name, args):
    period, prior = requested(dict(compare="none", **args), NOW)
    if name == "overview":
        result = r.summary(con, period, prior, SETTINGS["starting_capital"], NOW.timestamp())
        legacy = result["treasury"]["current_legacy_treasury"]
        return {**{k: result["metrics"][k] for k in ("revenue", "flight_cost", "flights", "fully_allocated_profit")},
                "balance": legacy, "bridge_difference": result["treasury"]["bridge_difference"]}
    if name == "statements":
        return r.summary(con, period, prior, SETTINGS["starting_capital"], NOW.timestamp(), check_orphans=True)["metrics"] | {
            "position": r.fleet_position(con, NOW.timestamp())}
    if name in ("fleet", "network"):
        return r.grouped(con, period, {}, group="route" if name == "network" else "asset", cargo=name == "network")
    if name == "costs":
        return r.cost_report(con, period, prior)
    if name == "ledger":
        return r.transaction_ledger(con, period, {})
    if name == "trends":
        return r.trends(con, period, NOW.timestamp(), SETTINGS["starting_capital"])["rows"]
    return r.grouped(con, period, {"category": "Contract"}, group="activity")


def read_detail(con, name, separate):
    if name == "logbook":
        con.execute("""SELECT id,flight_number,filed_at,aircraft,dep,arr,score,block_min,status FROM pireps
                       WHERE pilot_id='PAC0001' ORDER BY filed_at DESC""").fetchall()
    elif separate:
        row = con.execute(f"SELECT p.detail,{telemetry.COLUMNS} FROM pireps p {telemetry.JOIN} WHERE p.id=19").fetchone()
        telemetry.full_detail(row)
    else:
        json.loads(con.execute("SELECT detail FROM pireps WHERE id=19").fetchone()[0])


def timed(path, r, label, names, repeat, count, expected):
    for name, period in names:
        wall, cpu, states = [], [], []
        captured_sql = []
        for i in range(repeat+1):
            # Linux advisory eviction, which leaves all other databases alone.
            if i == 0 and hasattr(os, "posix_fadvise"):
                with path.open("rb") as file:
                    os.posix_fadvise(file.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
            start = perf_counter()
            started_cpu = process_time()
            try:
                with r.snapshot(path) as (con, _):
                    if i == 0 and name == "overview" and period == "quarter":
                        con.set_trace_callback(captured_sql.append)
                    if name in ("logbook", "detail"):
                        read_detail(con, name, label == "separated")
                    else:
                        result = report(r, con, name, PERIODS[period])
                        if name == "overview":
                            assert result["bridge_difference"] == 0
                        key = (name, period)
                        assert expected.setdefault(key, result) == result, key
                states.append("ok")
            except (sqlite3.Error, r.Unavailable) as exc:
                states.append(getattr(exc, "reason", getattr(exc, "sqlite_errorname", type(exc).__name__)))
            wall.append((perf_counter()-start)*1000)
            cpu.append((process_time()-started_cpu)*1000)
        emit(count=count, phase=label, report=name, period=period, first_ms=round(wall[0], 2),
             warm_ms=metrics(wall[1:]), cpu_ms=metrics(cpu[1:]), statuses=sorted(set(states)),
             rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
        if captured_sql:
            with closing(sqlite3.connect(path)) as con:
                for sql in captured_sql:
                    if not sql.lstrip().startswith(("WITH ops", "SELECT 'human' source", "SELECT kind")):
                        continue
                    plan = [r[3] for r in con.execute("EXPLAIN QUERY PLAN " + sql)]
                    start = perf_counter()
                    con.execute(sql).fetchall()
                    emit(count=count, phase=label, plan=plan, query_ms=round((perf_counter()-start)*1000, 2))


def backup_measure(path, work, label, count):
    filename = work / "backup.sqlite"
    zipped = work / "backup.zip"
    started = perf_counter()
    with closing(sqlite3.connect(path)) as con, closing(sqlite3.connect(filename)) as copy:
        con.backup(copy, pages=1024)
        allocated = copy.execute("PRAGMA page_count").fetchone()[0]*copy.execute("PRAGMA page_size").fetchone()[0]
        freelist = copy.execute("PRAGMA freelist_count").fetchone()[0]*copy.execute("PRAGMA page_size").fetchone()[0]
        active = dict(copy.execute("SELECT name,SUM(pgsize) FROM dbstat WHERE name IN ('pireps','pirep_telemetry') GROUP BY name"))
    copy_ms = (perf_counter()-started)*1000
    started = perf_counter()
    with ZipFile(zipped, "w", compression=ZIP_DEFLATED, compresslevel=3) as out:
        out.write(filename, "backup.sqlite")
    emit(count=count, phase=label, allocated=allocated, freelist=freelist, active=active, copy_ms=round(copy_ms, 2),
         zip_ms=round((perf_counter()-started)*1000, 2), zip_bytes=zipped.stat().st_size)
    zipped.unlink()
    filename.unlink()


def diagnostic_measure(path, data, label, count):
    from diagnostic_backups import archive

    start = perf_counter()
    file, archive_bytes, manifest = archive(path, data, lambda: SETTINGS,
        ("KCVG", "KSEA"), ("B763F",), {}, "finance", ROOT, lambda _stage: None)
    file.close()
    emit(count=count, phase=label, diagnostic_zip_bytes=archive_bytes,
         diagnostic_database_bytes=manifest["diagnostic_database_bytes"],
         diagnostic_ms=round((perf_counter()-start)*1000, 2))


def run(options, work):
    # Prepare the real schema without starting background services.
    data = work / "app"
    data.mkdir()
    os.environ["PAC_DATA_DIR"] = str(data)
    import app

    baseline = ModuleType("baseline")
    source = subprocess.check_output(["git", "show", f"{options.baseline}:finance_reporting.py"], cwd=ROOT)
    exec(compile(source, "baseline/finance_reporting.py", "exec"), baseline.__dict__)
    docs = tuple(fixture_documents())
    emit(sqlite=sqlite3.sqlite_version, cpus=len(os.sched_getaffinity(0)), codec=codec_measure(docs))
    matrix = [("overview", period) for period in PERIODS] + [(tab, "quarter") for tab in
              ("statements", "fleet", "network", "costs", "ledger", "trends", "commercial", "logbook", "detail")]
    for count in options.counts:
        app.DB_PATH = work / f"synthetic-{count}.sqlite"
        path = app.DB_PATH
        expected = {}
        with closing(app.db()) as con:
            populate(con, count, docs)
            if count == min(options.counts):
                emit(count=count, storage=inspect(con))
        if not options.overview_only:
            timed(path, baseline, "upstream", matrix, options.repeat, count, expected)
            backup_measure(path, work, "upstream", count)
            if count == min(options.counts):
                diagnostic_measure(path, data, "upstream", count)
        start = perf_counter()
        with closing(app.db()) as con, con:
            candidate.migrate(con)
        emit(count=count, index_build_ms=round((perf_counter()-start)*1000, 2))
        overview = [("overview", key) for key in PERIODS]
        timed(path, candidate, "query-only", overview, options.repeat, count, expected)
        if options.overview_only:
            for journal in ("WAL", "DELETE"):
                with closing(sqlite3.connect(path)) as con:
                    con.execute("PRAGMA journal_mode=" + journal).fetchone()
                with writer(path) as (writes, failures):
                    timed(path, candidate, "query-only-with-writer-" + journal.lower(),
                          overview, options.repeat, count, expected)
                emit(count=count, journal=journal, writer_ms=metrics(writes), writer_errors=failures,
                     writer_transactions=len(writes))
            path.unlink()
            continue
        start = perf_counter()
        with closing(app.db()) as con:
            begin(con, False)
            while step(con, 16):
                pass
            assert telemetry.status(con)["separated"] == count
            con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        emit(count=count, migration_ms=round((perf_counter()-start)*1000, 2))
        timed(path, candidate, "separated", matrix, options.repeat, count, expected)
        with writer(path) as (writes, failures):
            timed(path, candidate, "separated-with-writer", [("overview", key) for key in PERIODS],
                  options.repeat, count, expected)
        emit(count=count, writer_ms=metrics(writes), writer_errors=failures, writer_transactions=len(writes))
        backup_measure(path, work, "separated", count)
        if count == min(options.counts):
            diagnostic_measure(path, data, "separated", count)
        for file in work.glob(path.name + "*"):
            file.unlink()


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True, help="Directory for disposable SQLite files")
    parser.add_argument("--baseline", required=True, help="Git revision to compare")
    parser.add_argument("--counts", type=int, nargs="+", default=(1000, 10000, 50000, 100000))
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--overview-only", action="store_true", help="Rerun only current query/index performance with inline telemetry")
    options = parser.parse_args()
    if options.repeat < 1 or any(count < 50 for count in options.counts):
        parser.error("Use positive repetitions and at least 50 PIREPs per dataset")
    with tempfile.TemporaryDirectory(prefix="pac-finance-benchmark-", dir=options.workspace.resolve()) as work:
        run(options, Path(work))


if __name__ == "__main__":
    main()
