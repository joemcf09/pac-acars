"""Matched ADM-03A benchmark on synthetic PAC databases in a disposable directory."""

from argparse import ArgumentParser
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import random
import resource
import sys
import tempfile
import time
from uuid import uuid4
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import database_compaction as offline
import database_maintenance as maintenance
import finance_reporting as finance
from maintenance_lock import hold, workspace
import pirep_storage_audit as storage
import pirep_telemetry as telemetry
from tools.benchmark_database_maintenance import evidence, seed
from tools.benchmark_finance_telemetry import ECONOMY, PERIODS, emit, metrics, report, writer


def document(i):
    rng = random.Random(i * 17239 + 103)
    n = 35 + i % 40 if i % 3 else 135 + i % 50
    base_lat = 30 + rng.random() * 30
    base_lon = -120 + rng.random() * 50
    navlog = [dict(ident=f"FX{rng.randrange(10000):04}", pos_lat=f"{base_lat+j*.06:.7f}",
                   pos_long=f"{base_lon+j*.12:.7f}", distance=f"{rng.uniform(10,50):.3f}", time_total=str(j*140),
                   time_leg="140", fuel_plan_onboard=f"{95000-j*207.14:.3f}") for j in range(n)]
    cargo = [dict(awb=f"901-{i*31+j:08}", weight_lbs=round(rng.uniform(100, 2600), 3), pieces=rng.randrange(2, 450),
                  contents="Consolidated express cargo", shc=["GEN"], position=f"M{j%12+1}",
                  shipper={"name":"Fixture logistics","address":"Synthetic warehouse"},
                  consignee={"name":"Fixture freight","address":"Synthetic consignee"})
             for j in range(rng.randrange(12, 48))]
    runway = [dict(identifier=f"{j+1:02}", rwy_length=f"{rng.uniform(2000,4000):.3f}",
                   runway_condition="DRY", takeoff_limit=f"{rng.uniform(75000,160000):.3f}",
                   wind_component=f"{rng.uniform(-10,20):.3f}", v1="142", vr="148", v2="153")
              for j in range(6)]
    phases = {phase: dict(conditions={"planned_runway":"01"}, runways=runway, selected_runway=runway[0],
                          raw={"conditions":{"planned_runway":"01"}, "runway":runway})
              for phase in ("takeoff", "landing")}
    notams = [dict(notam_id=f"{rng.randrange(9999):04}/26", location_icao=code, part="1", date_effective="20260620",
                   notam_raw=f"RWY WORK IN PROGRESS SEGMENT {rng.randrange(500)}. " +
                             " ".join(rng.choices(["VERIFY", "HOLD", "APRON", "TAXIWAY", "LIGHTS", "AIRCRAFT",
                                                   "CONTACT", "DEPARTURES", "CLOSED", "UNTIL", "MAXIMUM"], k=rng.randrange(18, 50))))
              for code in ("KCVG", "KSEA") for _ in range(rng.randrange(6, 25))]
    ofp = dict(request_id=f"fixture-{i}", source_units="kgs" if i % 2 else "lbs", units="lbs",
               route=" ".join(fix["ident"] for fix in navlog), payload_lbs=32000,
               zfw_lbs=240321, route_points=[[float(f["pos_lat"]), float(f["pos_long"]), f["ident"]] for f in navlog],
               fuel_plan=[[float(f["pos_lat"]), float(f["pos_long"]), round(float(f["fuel_plan_onboard"]))] for f in navlog],
               briefing=dict(navlog=navlog, notams=dict(entries=notams), performance=dict(phases=phases)))
    active_ofp = ofp if i % 5 else None
    dispatch = dict(shipments=cargo, positions=[dict(pos=unit["position"], awb=unit["awb"],
                    weight_lbs=unit["weight_lbs"], shc=unit["shc"]) for unit in cargo],
                    weights={"payload_lbs":32000, "zfw_lbs":240321})
    # Match the signed release and archived paper structure emitted by PAC.
    signed = dict(dispatch=dict(dispatch), ofp=active_ofp,
                  paper=dict(loadsheet={"payload":32000,"zfw":240321,"mac_zfw":24.35},
                             briefing=active_ofp["briefing"] if active_ofp else None))
    if i % 7:
        dispatch["signed_snapshot"] = signed
    return dict(v=2, ofp=active_ofp, dispatch=dispatch, economics=ECONOMY,
                oooi=dict(out=1760000000+i*181, **{"in":1760012000+i*181}),
                breakdown=[["Smooth landing",0]], soc=dict(service=f"sector-{i}"))


def recorder(i):
    rng = random.Random(i * 51343 + 139)
    n = 170 + i % 140 if i % 3 else 950 + i % 521
    lat, lon, base = 38 + rng.random() * 12, -116 + rng.random() * 14, 1760000000 + i * 800
    track = []
    for j in range(n):
        fraction = j/(n-1)
        track.append([round(lat + fraction * 3 + rng.uniform(-.001,.001), 5),
                      round(lon + fraction * 12 + rng.uniform(-.001,.001), 5),
                      round(34000 * min(1, fraction/.14, (1-fraction)/.2) + rng.uniform(-8,8)),
                      "CLIMB" if fraction < .14 else "DESCENT" if fraction > .8 else "CRUISE",
                      round(base + j*17.25 + rng.random(), 3)])
    return dict(track=track, profile=[row[:3]+row[-1:] for row in track[-80:]],
                events=[dict(kind="landing", t=track[-1][-1])], timeline=[dict(phase="OUT", t=base)])


class Documents:
    def __init__(self, count, factory=document, compact=False):
        self.count = count
        self.factory = factory
        self.serialize = telemetry.serialize_detail if compact else json.dumps

    def __len__(self):
        return self.count

    def __getitem__(self, i):
        return self.serialize(self.factory(i))


def initialize(app, db, count, *, document_factory=document, compact=False):
    app.DB_PATH = db
    seed(app, count, Documents(count, document_factory, compact))
    with closing(app.db()) as con:
        for first in range(1, count + 1, 128):
            encoded = [(i, telemetry.encode(telemetry.serialize_detail(recorder(i))))
                       for i in range(first, min(first+128, count+1))]
            with con:
                for i, payload in encoded:
                    telemetry.store(con, i, payload)
                # Model both short and long flights with the same finance fixture.
                con.execute("UPDATE pireps SET block_min=420 WHERE id>=? AND id<? AND id%3=0", (first, first+128))
        con.execute("PRAGMA wal_checkpoint(TRUNCATE)")


def detail_digest(con, *, already_compact=False):
    fingerprint = sha256()
    for row in con.execute("""SELECT p.id,p.detail,t.digest FROM pireps p
        JOIN pirep_telemetry t ON t.pirep_id=p.id ORDER BY p.id"""):
        fingerprint.update(row[0].to_bytes(8, "little"))
        fingerprint.update((row[1] if already_compact else storage.compact_tokens(row[1])).encode())
        fingerprint.update(row[2])
    return fingerprint.hexdigest()


def compact_replay(con, count, path):
    fingerprint = sha256()
    locks = []
    original_bytes = compacted_bytes = 0
    peak_wal = 0
    for first in range(1, count+1, 32):
        changes = []
        for key, raw, digest in con.execute("""SELECT p.id,p.detail,t.digest FROM pireps p
            JOIN pirep_telemetry t ON t.pirep_id=p.id WHERE p.id>=? AND p.id<? ORDER BY p.id""", (first, first+32)):
            compacted = storage.compact_tokens(raw)
            fingerprint.update(key.to_bytes(8, "little"))
            fingerprint.update(compacted.encode())
            fingerprint.update(digest)
            original_bytes += len(raw.encode())
            compacted_bytes += len(compacted.encode())
            changes.append((compacted, key, raw))
        with con:
            con.execute("BEGIN IMMEDIATE")
            entered = time.perf_counter()
            updated = con.executemany("UPDATE pireps SET detail=? WHERE id=? AND detail IS ?", changes)
            assert updated.rowcount == len(changes)
        locks.append((time.perf_counter()-entered)*1000)
        peak_wal = max(peak_wal, storage.file_sizes(path)["wal"]["bytes"])
    assert detail_digest(con, already_compact=True) == fingerprint.hexdigest()
    return original_bytes, compacted_bytes, peak_wal, metrics(locks)


def benchmark_reads(con):
    result = {}
    details, finance_ms = [], []
    for trial in range(11):
        start = time.perf_counter()
        row = con.execute(f"SELECT p.detail,{telemetry.COLUMNS} FROM pireps p {telemetry.JOIN} WHERE p.id=?",
                          (19+trial,)).fetchone()
        telemetry.full_detail(row)
        details.append((time.perf_counter()-start)*1000)
        start = time.perf_counter()
        report(finance, con, "overview", PERIODS["quarter"])
        finance_ms.append((time.perf_counter()-start)*1000)
    result.update(detail_ms=metrics(details[1:]), finance_ms=metrics(finance_ms[1:]))
    return result


def codec_and_write(con):
    samples = [document(i) | recorder(i) for i in range(1, 37)]
    output = {}
    for level in (1, 3, 6, 9):
        raw_sum = packed_sum = 0
        encode_ms, decode_ms = [], []
        for item in samples:
            raw = telemetry.serialize_detail({key: item[key] for key in item if key in telemetry.FIELDS}).encode()
            raw_sum += len(raw)
            start = time.perf_counter()
            packed = zlib.compress(raw, level)
            encode_ms.append((time.perf_counter()-start)*1000)
            packed_sum += len(packed)
            start = time.perf_counter()
            assert zlib.decompress(packed) == raw
            decode_ms.append((time.perf_counter()-start)*1000)
        output[str(level)] = dict(raw=raw_sum, compressed=packed_sum, encode_ms=metrics(encode_ms), decode_ms=metrics(decode_ms))
    filing = {}
    for label, serialize in ("baseline", json.dumps), ("compact", telemetry.serialize_detail):
        timings = []
        for item in samples:
            start = time.perf_counter()
            detail = dict(item)
            packed = telemetry.split_filing(detail)
            con.execute("BEGIN IMMEDIATE")
            key = con.execute("INSERT INTO pireps(detail,score,pilot_id) VALUES(?,98,'PAC0001')", (serialize(detail),)).lastrowid
            telemetry.store(con, key, packed)
            con.rollback()
            timings.append((time.perf_counter()-start)*1000)
        filing[label] = metrics(timings)
    return output, filing


def snapshot(con, db):
    stamp = time.monotonic()
    result = maintenance.archive_snapshot(con, db, storage.measure_pages(con)["allocated_bytes"],
                                          workspace(db), f"backup-{uuid4().hex}.zip")
    return result, round(time.monotonic()-stamp, 2)


def run(work, target):
    os.environ["PAC_DATA_DIR"] = str(work)
    os.environ["SQLITE_TMPDIR"] = str(work)
    import app

    calibration = work / "calibrate.sqlite"
    app.DB_PATH = calibration
    with closing(app.db()) as con:
        empty = storage.measure_pages(con)["allocated_bytes"]
    initialize(app, calibration, 768)
    with closing(storage.readonly(calibration)) as con:
        base = storage.measure_pages(con)["allocated_bytes"]
    count = max(96, round((target * 1024**2 - empty) / ((base-empty)/768) / 96) * 96)
    db = work / "logbook.db"
    start_cpu, start_wall = time.process_time(), time.monotonic()
    initialize(app, db, count)
    actor = "PAC0001"
    with hold(db), closing(maintenance.control(db)) as control, closing(maintenance.connect(db)) as con:
        before = evidence(con, app)
        fk_before = con.execute("SELECT COUNT(*) FROM pragma_foreign_key_check").fetchone()[0]
        codec, filing = codec_and_write(con)
        if target == 250:
            audit = storage.audit(db, cuts={"fixture midpoint": 1760000000})
            emit(mib=target, stage="forensics", report=audit)
        con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        baseline = dict(pages=storage.measure_pages(con), objects=storage.object_pages(con),
                        physical=storage.file_sizes(db)["main"]["physical"], performance=benchmark_reads(con))
        receipt, backup_time = snapshot(con, db)
        emit(mib=target, stage="baseline", rows=count, pages=baseline["pages"],
             backup_bytes=receipt["bytes"], backup_seconds=backup_time)
        with control:
            maintenance.record(control, "verified_backup", "complete", actor, receipt)
        started = time.monotonic()
        with writer(db) as (waits, errors):
            raw, compacted, wal, locks = compact_replay(con, count, db)
        replay_time = time.monotonic() - started
        post = storage.measure_pages(con)
        assert evidence(con, app) == before
        con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        with control:
            maintenance.record(control, "compaction", "approved", actor,
                               dict(starts=time.time()-1, ends=time.time()+1800, identity=maintenance.identity(db)))
        started = time.monotonic()
        if post["reusable_pages"]:
            offline.compact(control, con, db)
        compact_time = time.monotonic()-started
    with hold(db), closing(maintenance.connect(db)) as con:
        after = dict(pages=storage.measure_pages(con), objects=storage.object_pages(con),
                     physical=storage.file_sizes(db)["main"]["physical"], performance=benchmark_reads(con))
        compact_receipt, compact_backup_time = snapshot(con, db)
        assert evidence(con, app) == before
        assert con.execute("SELECT COUNT(*) FROM pragma_foreign_key_check").fetchone()[0] == fk_before
        counts = con.execute("SELECT COUNT(*),SUM(length(payload)) FROM pirep_telemetry").fetchone()
        assert counts[0] == count and con.execute("SELECT COUNT(*) FROM pireps").fetchone()[0] == count
        maintenance.check_integrity(con)
    emit(mib=target, stage="passed", rows=count, baseline=baseline, after_replay=post, after_compaction=after,
         raw_inline_bytes=raw, compact_inline_bytes=compacted, recorder_bytes=counts[1], foreign_key_findings=fk_before,
         backup_bytes=receipt["bytes"], backup_seconds=backup_time, compact_backup_bytes=compact_receipt["bytes"],
         compact_backup_seconds=compact_backup_time, replay_seconds=round(replay_time,2), compact_seconds=round(compact_time,2),
         wal_peak_bytes=wal, writer_ms=metrics(waits), writer_busy=len(errors), writer_transactions=len(waits),
         write_lock_ms=locks, filing_ms=filing, codec=codec,
         cpu_utilization=round(100*(time.process_time()-start_cpu)/(time.monotonic()-start_wall),1),
         peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--mib", required=True, type=int)
    args = parser.parse_args()
    if args.mib < 4:
        parser.error("Use a target of at least 4 MiB.")
    with tempfile.TemporaryDirectory(prefix="adm03a-replay-", dir=args.workspace.resolve()) as folder:
        run(Path(folder), args.mib)
